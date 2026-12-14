"""Generate reviewable guidance from local, filtered examples."""
import fcntl
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.lazy.baseline as baseline
import lucytop.lazy.catalog as catalog
import lucytop.llm.gateway as lucy_llm


RECIPE=lucy_config.prompt("optimize_recipe")
SAGE=lucy_config.prompt("optimize_sage")


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS optimization(
      id INTEGER PRIMARY KEY, kind TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP,
      base INTEGER, state TEXT, payload TEXT, fingerprints TEXT, elapsed_ms REAL,
      sent INTEGER, received INTEGER, source TEXT);
    CREATE TABLE IF NOT EXISTS matches(request_id TEXT PRIMARY KEY, versions TEXT);
    """)


def active(db):
    return [dict(row) for row in db.execute("SELECT * FROM optimization WHERE state='active' ORDER BY id DESC")]


def evidence(db,kind):
    with baseline.connect() as metrics:
        measures={r["id"]:dict(r) for r in metrics.execute("SELECT * FROM requests ORDER BY rowid DESC LIMIT 1000")}
        comments={}
        for row in metrics.execute("SELECT * FROM comments ORDER BY rowid DESC LIMIT 200"):
            comments.setdefault(row["request_id"],[]).append(catalog.sample(row["comment"],240))
        for row in metrics.execute("SELECT * FROM stages ORDER BY rowid DESC LIMIT 2000"):
            if row["request_id"] in measures:
                measures[row["request_id"]].setdefault("stages",[]).append([row["stage"],round(row["duration_ms"]),row["status"]])
    seen=set()
    if kind=="recipes":
        for row in db.execute("SELECT fingerprints FROM optimization WHERE kind='recipes' AND state IN ('active','pending','empty')"):
            seen.update(json.loads(row[0]))
    notes={}
    for row in db.execute("SELECT * FROM advice ORDER BY rowid DESC LIMIT 200"):
        notes.setdefault(row["id"],[]).append([row["stage"],row["note"]])
    batch={}
    for row in db.execute("SELECT * FROM examples WHERE status!='working' ORDER BY rowid DESC LIMIT 1000"):
        rid=row["id"]
        if row["ask"]==catalog.OMIT or not row["ask"]:
            continue
        item={k:catalog.sample(row[k],360) for k in ("ask","executed","reply","output") if row[k]}
        item.update(status=row["status"],exit=row["exit_code"],steps=json.loads(row["steps"])[:10],
                    advice=notes.get(rid,[])[:4],comments=comments.get(rid,[])[:3])
        fingerprint=hashlib.sha256(json.dumps(item,sort_keys=True).encode()).hexdigest()
        if fingerprint in seen or fingerprint in batch:
            continue
        m=measures.get(rid,{})
        item["metrics"]={k:v for k,v in m.items() if k not in ("id","session","started")}
        item["id"]=rid[:12]
        batch[fingerprint]=item
        if len(batch)>=24:
            break
    return batch


def validate(kind,result,ids):
    if not isinstance(result,dict):
        raise ValueError("Expected JSON object")
    def check(text,limit):
        if not isinstance(text,str) or not text.strip() or len(text)>limit or any(not (c.isprintable() or c=="\n") for c in text):
            raise ValueError("Invalid or oversized guidance")
        return text.strip()
    if kind=="sage":
        if result.get("decision") not in ("GO","BLOCK","REVISE"):
            raise ValueError("Missing SAGE decision")
        return dict(decision=result["decision"],report=check(result.get("report"),12000),
                    guidance=check(result.get("guidance"),900) if result["decision"]=="GO" else "")
    recipes=result.get("recipes")
    if not isinstance(recipes,list) or len(recipes)>12:
        raise ValueError("Invalid recipe list")
    valid=[]
    for r in recipes:
        if not isinstance(r,dict) or not all(isinstance(r.get(k),list) and 1<=len(r[k])<=24 for k in ("patterns","sources")):
            raise ValueError("Expected patterns and supporting IDs")
        if not all(isinstance(i,str) and i in ids for i in r["sources"]):
            raise ValueError("Unknown recipe source")
        valid.append(dict(title=check(r.get("title"),100),patterns=[check(x,150) for x in r["patterns"]],
                          guidance=check(r.get("guidance"),900),sources=r["sources"]))
    return {"recipes":valid}


def generate(kind,folder):
    from lucytop.lazy.terminal import claude_args, PROMPT, INTENT
    with catalog.store() as db:
        setup(db)
        previous=active(db)
        batch=evidence(db,kind)
    if not batch:
        return "No new eligible examples. Claude was not called."
    source="recipe clustering"
    prompt=RECIPE
    data={"examples":list(batch.values())}
    if kind=="sage":
        skill=next((Path.home()/base/"skills/sage-analysis/SKILL.md" for base in (".claude",".codex")
                    if (Path.home()/base/"skills/sage-analysis/SKILL.md").is_file()),None)
        if not skill:
            raise ValueError("SAGE analysis skill not found. No report generated.")
        source=f"{skill.parent.parent.parent.name} SAGE instructions via print mode"
        prompt=skill.read_text()+"\n"+SAGE
        data.update(prompts=[INTENT,PROMPT],summary=baseline.report(folder.name,"summary"),
                    flow="Classify, read session history, match recipes and machine index, plan, checks, answer or draft, human approval.",
                    active=[json.loads(row["payload"]) for row in previous[:2]])
    encoded=json.dumps(data,ensure_ascii=False)
    cli=lucy_config.claude_cli() or str(Path.home()/".local/bin/claude")
    start=time.monotonic()
    print(f"Analyzing {len(batch)} filtered examples • {source}",flush=True)
    response=subprocess.run(claude_args(cli,prompt),input=encoded,text=True,capture_output=True,
                            cwd=folder,timeout=lucy_llm.profile("optimize")["timeout"],check=True)
    result=validate(kind,json.loads(response.stdout),{x["id"] for x in batch.values()})
    state="pending"
    if kind=="sage" and result["decision"]!="GO":
        state="report"
    if kind=="recipes" and not result["recipes"]:
        state="empty"
    with catalog.store() as db:
        version=db.execute("""INSERT INTO optimization(kind,base,state,payload,fingerprints,elapsed_ms,sent,received,source)
            VALUES(?,?,?,?,?,?,?,?,?)""",(kind,previous[0]["id"] if previous else 0,state,json.dumps(result),
            json.dumps(list(batch)),(time.monotonic()-start)*1000,len(encoded.encode())+len(prompt.encode()),
            len(response.stdout.encode()),source)).lastrowid
    return display(version,state,result)


def display(version,state,result):
    lines=[f"Version {version}   {state}"]
    if "recipes" in result:
        for r in result["recipes"]:
            lines.extend([r["title"],", ".join(r["patterns"]),r["guidance"],"Sources  "+", ".join(r["sources"])])
    else:
        lines.extend([result["decision"],result["report"],result["guidance"]])
    if state=="pending":
        lines.append(f"Review before enabling with lazy optimize apply {version}")
    return "\n".join(lines)


def operate(args,folder):
    with catalog.store() as db:
        setup(db)
    with baseline.private(baseline.database().parent/"optimize.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not args or args==["sage"]:
            return generate("sage" if args else "recipes",folder)
        with catalog.store() as db:
            if args==["list"]:
                return "\n".join(f"{r['id']:4} {r['created']} UTC  {r['kind']}  {r['state']}  {r['elapsed_ms']/1000:.1f}s  {r['source']}"
                                 for r in db.execute("SELECT * FROM optimization ORDER BY id DESC LIMIT 30")) or "No versions yet."
            if len(args)!=2 or not args[1].isdigit():
                raise ValueError("Use lazy optimize [list | show ID | apply ID | rollback ID]")
            row=db.execute("SELECT * FROM optimization WHERE id=?",(args[1],)).fetchone()
            if not row:
                raise ValueError("Version not found")
            if args[0]=="show":
                return display(row["id"],row["state"],json.loads(row["payload"]))
            current=active(db)
            if args[0]=="apply" and row["state"]=="pending":
                if row["base"]!=(current[0]["id"] if current else 0):
                    raise ValueError("Active baseline changed. Roll back the pending proposal and regenerate.")
                state="active"
            elif args[0]=="rollback" and row["state"] in ("pending","active"):
                state="withdrawn"
            else:
                raise ValueError("Invalid operation for this version")
            db.execute("UPDATE optimization SET state=? WHERE id=?",(state,row["id"]))
            return f"Version {row['id']}  {state}"


def terms(text):
    return set(re.findall(r"[a-z0-9_+-]{2,}",text.lower()))-set(
        "my me show the list of and on to all what is are how do this that can please which".split())


def summary_reference(keys):
    """The stored state summary's core plus the sections that share a term with the request, or None.
    One store connection; any error means None. "matched" says whether the request found anything in it."""
    import lucytop.plane.summary as lucy_summary
    found=lucy_summary.peek(lucy_summary.everything)
    if not found or not found[0] or not found[0].text:
        return None
    core,secs=found
    scored=[]
    for sec in secs:
        labels=set()
        for line in sec.text.splitlines():
            if not line.startswith("## "):
                labels|=terms(re.split(r"[:=]|\s{2,}",line,maxsplit=1)[0])
        score=len(keys & (terms(sec.name)|labels))
        if score:
            scored.append((-score,sec.name,sec.text))
    limit=int(lucy_config.get("summary.lazy_sections"))
    return {"source":"summary","as_of":core.as_of,"core":core.text,"matched":bool(scored or keys & terms(core.text)),
            "sections":{name:text for _,name,text in sorted(scored)[:max(0,limit)]}}


def lookup(facts,trace):
    """Retrieve a bounded reference after session context has been assembled."""
    question=facts["request"]
    if re.search(r"\b(it|those|that|these|previous|again|them|one)\b",question,re.I) and facts["conversation"]:
        question+=" "+facts["conversation"][-1]["request"]
    keys=terms(question)
    trace.begin("recipes")
    selected={}
    best=.49
    with catalog.store() as db:
        setup(db)
        for row in active(db):
            payload=json.loads(row["payload"])
            if row["kind"]=="sage":
                selected.setdefault("sage",(row["id"],payload["guidance"]))
                continue
            for recipe in payload["recipes"]:
                for pattern in recipe["patterns"]:
                    words=terms(pattern)
                    score=len(keys & words)/max(1,len(keys | words))
                    if score>best:
                        selected["recipe"]=(row["id"],recipe["guidance"])
                        best=score
        if selected:
            db.execute("INSERT OR REPLACE INTO matches VALUES(?,?)",
                       (trace.rid,json.dumps({k:v[0] for k,v in selected.items()})))
    trace.end("hit" if selected else "miss")
    if selected:
        facts["reviewed_guidance"]=selected
        trace.versions=sorted({v[0] for v in selected.values()})
    trace.begin("machine")
    if keys:
        reference=summary_reference(keys)
        if reference:
            facts["machine_reference"]=reference
            trace.end("hit")
            return
    path=baseline.database().with_name("Machine.md")
    if not keys or not path.is_file():
        trace.end("miss")
        return
    matches=[]
    section=""
    lookup_keys=keys | ({"hw","cpu","macos","productversion"} if keys & {"hardware","macos","cpu","ram","model"} else set())
    with path.open(errors="replace") as stream:
        for line in stream:
            if line.startswith("## "):
                section=line[3:].strip()
                continue
            if not section or not line.strip() or line.startswith("```"):
                continue
            lower=line.lower()
            if not any(key in lower for key in lookup_keys):
                continue
            words=terms(line)
            common=lookup_keys & words
            if common:
                score=len(common)+(2 if section.startswith("Commands in") and line.split()[0].lower() in keys else 0)
                matches.append((score,section,catalog.sample(line.strip(),180)))
    if matches:
        facts["machine_reference"]={"source":"machine_md","snapshot_epoch":path.stat().st_mtime,
            "excerpts":[[s,l] for _,s,l in sorted(matches,key=lambda m:-m[0])[:7] if l!=catalog.OMIT]}
    trace.end("hit" if matches else "miss")
