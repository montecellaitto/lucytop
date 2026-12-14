"""Self-modification trials (plan 35 T10; design 26 §4.14, design 33 §F.5 I21 and §13.3): measures, held-out probes, the
trial, its decision and the watch that rolls a promotion back. knowledge/selfmod.py is the guarded write path; this module
decides what goes through it, and only after a passed trial.

- measures(since): recall p50/p95 (ms, this process's librarian answers), working-set and anticipation hit rates,
  near-duplicate and singleton share, tokens per memory, schema-valid rate, rejected-citation rate, reuse and owner
  corrections; a measure with no data is None. DIRECTION says which way is better.
- probes(): about selfmod.probe_count recall and summary probes (a query and the hit it must find), sampled across memory
  forms, library kinds and all of history; kept in store meta and rebuilt at most every selfmod.probe_refresh_days.
  score(items) is their mean reciprocal rank over recall (k = selfmod.probe_k).
- review(): the dream step selfmod_review. It watches a fresh promotion, decides a trial in progress, else compares the
  measures of the last selfmod.review_window_days with the baseline: past selfmod.review_threshold of drift it queues one
  selfmod_propose run (profile memory_judge, budget in tasks.yaml) for ONE target (prompt or tunable, in turn), never while
  frozen or paused (F12) or while a trial or a watch is in progress.
- accept(): the task's handler (plane/tasks.py AFTER). The output is a PROPOSAL: a tunable inside its code range and at most
  one selfmod.max_step of it, or a prompt text (masked). It starts a trial; nothing is applied (I21).
- prompt_for()/note_run(): the task runner routes a run of a knowledge task to the candidate on selfmod.trial_share of runs
  by a stable hash of its id and records which variant ran (a prompt trial swaps that prompt's text in its runs; a tunable
  trial's runs are only tagged: it cannot run live, so a passed one becomes an owner draft, never self-applied).
- decide(trial): promotes a PROMPT candidate (selfmod.apply) only when all hold: at least selfmod.trial_min candidate runs over
  selfmod.trial_kinds task kinds, at least selfmod.trial_days days, probes better by selfmod.margin, no guard measure worse
  (by more than selfmod.rollback_margin), selfmod.cooldown_days since the last promotion and under selfmod.max_per_week.
  A TUNABLE candidate that passes is never self-applied (it never ran live during its trial): it becomes the owner's
  draft (lucy_drafts, an ordinary draft Decision) carrying its numbers.
  Otherwise the candidate is discarded with its numbers (event selfmod.discarded; a trial short of runs waits up to
  selfmod.trial_max_days).
- watch(): for selfmod.watch_runs knowledge runs after a promotion, a probe drop or a guard drop past
  selfmod.rollback_margin rolls it back (selfmod.rollback: ↺ with the evidence).

The routing half (prompt_for, note_run, accept) never imports selfmod: the task runner's import path holds no revert,
restore or unfreeze. Going back by the owner (revert, restore, unfreeze) is selfmod's, from the CLI or Control only."""
import hashlib
import json
import math
import re
import time

import lucytop.core.config as lucy_config
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store

TASK = "selfmod_propose"
# The knowledge tasks a trial watches: each is run by the prompt of the same name (selfmod.SCOPE's prompts; a test holds
# the two lists equal, so this module need not import selfmod).
RUN_TASKS = ("memory_propose", "memory_coalesce", "memory_fragment", "file_summary", "mind_reflect", "mind_label")
TRIAL, WATCH, PROBES, BASE, LAST, CURSOR = ("selfmod.trial", "selfmod.watch", "selfmod.probes", "selfmod.baseline",
                                            "selfmod.last", "selfmod.cursor")   # store meta keys
# +1: higher is better, -1: lower is better. RATES are shares in [0, 1] (their drift is the absolute change).
DIRECTION = {"recall_p50_ms": -1, "recall_p95_ms": -1, "working_set_hit": 1, "anticipation_hit": 1,
             "near_duplicate_share": -1, "singleton_share": -1, "tokens_per_memory": -1, "schema_valid_rate": 1,
             "rejected_citation_rate": -1, "reuse": 1, "owner_corrections": -1}
RATES = ("working_set_hit", "anticipation_hit", "near_duplicate_share", "singleton_share", "schema_valid_rate",
         "rejected_citation_rate", "reuse")
GUARDS = ("schema_valid_rate", "rejected_citation_rate", "near_duplicate_share", "owner_corrections", "recall_p95_ms")
RUNS_MAX = 500          # run records one trial keeps (the newest)
PROMPT_MAX = 20000      # characters of a proposed prompt
DAY = 86400.0


def setting(key):
    return lucy_config.get("selfmod."+key)


def _meta(db, key, default=None):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    try:
        return default if row is None else json.loads(row[0])
    except ValueError:
        return default


def _put(db, key, value):
    if value is None:
        db.execute("DELETE FROM meta WHERE key=?", (key,))
    else:
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(value)))


def _pct(values, q):
    values = sorted(values)
    if not values:
        return None
    return round(values[min(len(values)-1, int(math.ceil(q*len(values)))-1 if q > 0 else 0)], 3)


# Measures -------------------------------------------------------------------------------------------------------------

def _share(a, b):
    return None if not b else round(a/b, 4)


def _norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def _ended(db, since, names=RUN_TASKS):
    marks = ",".join("?"*len(names))
    return db.execute(f"SELECT name, state, error, output FROM tasks WHERE name IN ({marks}) AND ended>=?",
                      (*names, since)).fetchall()


def _cited(output):
    try:
        reason = (json.loads(output) or {}).get("reason") if output else None
    except (ValueError, AttributeError):
        return False
    return isinstance(reason, str) and reason.startswith("unknown ids")


def measures(since, now=None, db=None, mind=None) -> dict:
    """The self-modification measures since a time (see the module doc); each None when it has no data."""
    if db is None:
        with lucy_store.connect() as own:
            return measures(since, now, own, mind)
    now = time.time() if now is None else now
    out = dict.fromkeys(DIRECTION)
    try:
        import lucytop.knowledge.recall as lucy_recall
        ms = [m for at, m in list(lucy_recall.LATENCIES) if at >= since]
        out["recall_p50_ms"], out["recall_p95_ms"] = _pct(ms, .5), _pct(ms, .95)
    except Exception:
        pass
    active = db.execute("SELECT id, text, uses, last_used FROM memories WHERE status='active'").fetchall()
    if active:
        seen, dup = {}, 0
        for r in active:
            key = _norm(r["text"])
            dup += key in seen
            seen[key] = True
        out["near_duplicate_share"] = _share(dup, len(active))
        out["reuse"] = _share(sum(1 for r in active if int(r["uses"] or 0) > 0 and float(r["last_used"] or 0) >= since),
                              len(active))
        try:
            import lucytop.knowledge.memory as lucy_memory
            members = {m for c in lucy_memory.clusters(db).values() for m in c["members"]}
            out["singleton_share"] = _share(sum(1 for r in active if r["id"] not in members), len(active))
        except Exception:
            pass
    made = db.execute("SELECT COUNT(*) FROM memories WHERE created>=?", (since,)).fetchone()[0]
    likes = " OR ".join("task LIKE ?" for _ in RUN_TASKS)
    spent = db.execute(f"SELECT COALESCE(SUM(COALESCE(tokens_out, out_bytes/4)),0), COUNT(*) FROM llm_calls WHERE at>=? "
                       f"AND ({likes})", (since, *(t+":%" for t in RUN_TASKS))).fetchone()
    if spent[1]:
        out["tokens_per_memory"] = round(float(spent[0])/max(1, made), 2)
    ended = _ended(db, since)
    judged = [r for r in ended if r["state"] == "done" or r["error"] == "invalid output"]
    if judged:
        out["schema_valid_rate"] = _share(sum(r["state"] == "done" for r in judged), len(judged))
    reflections = [r for r in judged if r["name"] == "mind_reflect"]
    if reflections:
        out["rejected_citation_rate"] = _share(sum(_cited(r["output"]) for r in reflections), len(reflections))
    out["owner_corrections"] = db.execute(
        "SELECT (SELECT COUNT(*) FROM actions WHERE kind='memory' AND state='rejected' AND decided_at>=?) + "
        "(SELECT COUNT(*) FROM journal WHERE at>=? AND (text LIKE 'forgot %' OR text LIKE 'owner forgot %'))",
        (since, since)).fetchone()[0]
    own = None
    try:
        if mind is None:
            import lucytop.knowledge.mind as lucy_mind
            if lucy_mind.path().exists():
                mind = own = lucy_mind.Mind(db=lucy_mind.connect(), state=db)
        if mind is not None:
            out["anticipation_hit"] = None if mind.anticipation_rate() is None else round(mind.anticipation_rate(), 4)
            nodes = [n["id"] for v in ("lucy", "luke") for n in mind.working_set(v, now=now) if n["id"].startswith("memory:")]
            if nodes:
                ids = [n[len("memory:"):] for n in nodes]
                used = db.execute(f"SELECT COUNT(*) FROM memories WHERE last_used>=? AND id IN ({','.join('?'*len(ids))})",
                                  (since, *ids)).fetchone()[0]
                out["working_set_hit"] = _share(used, len(ids))
    except Exception:
        pass
    finally:
        if own is not None:
            own.close()
    return out


def drift(base, now) -> dict:
    """{measure: how much worse now is than base} (rates: the absolute change; others: relative to base), worse only."""
    out = {}
    for name, sign in DIRECTION.items():
        a, b = (base or {}).get(name), (now or {}).get(name)
        if a is None or b is None:
            continue
        worse = (a-b) if sign > 0 else (b-a)
        if name not in RATES:
            worse = worse/max(abs(float(a)), 1.0)
        if worse > 0:
            out[name] = round(float(worse), 4)
    return out


# Probes ---------------------------------------------------------------------------------------------------------------

def _words(text, n=8):
    seen = []
    for w in re.findall(r"[A-Za-z0-9_.\-]{3,}", str(text or "")):
        if w.casefold() not in (s.casefold() for s in seen):
            seen.append(w)
        if len(seen) >= n:
            break
    return " ".join(seen)


def _spread(rows, n):
    """n rows evenly spaced over rows (oldest to newest): all of history, not only the recent."""
    if n <= 0 or not rows:
        return []
    if len(rows) <= n:
        return list(rows)
    return [rows[int(i*(len(rows)-1)/max(1, n-1))] for i in range(n)]


def _sample(groups, n):
    """Round-robin over groups (kinds), each spread over its own history, n in all (deterministic)."""
    out, per, i = [], {k: _spread(v, n) for k, v in sorted(groups.items())}, 0
    while len(out) < n and any(i < len(v) for v in per.values()):
        for k in sorted(per):
            if i < len(per[k]) and len(out) < n:
                out.append(per[k][i])
        i += 1
    return out


def _library_docs():
    """(kind, id, ref, title, at) of library docs (summary probes), oldest first; [] without a library."""
    try:
        import lucytop.knowledge.recall as lucy_recall
        db = lucy_recall.open_library(wait=float(lucy_config.get("knowledge.fallback_wait", 0.2)))
    except Exception:
        return []
    try:
        return [tuple(r) for r in db.execute("SELECT kind, id, ref, title, COALESCE(at, 0) FROM docs ORDER BY at")]
    except Exception:
        return []
    finally:
        db.close()


def build_probes(db, now=None, docs=None) -> list:
    """About selfmod.probe_count probes: three quarters recall probes over active memories (spread across forms and
    history), the rest summary probes over library docs (across kinds); each {kind, query, expect, ref}, masked."""
    n = int(setting("probe_count"))
    rows = db.execute("SELECT id, form, text FROM memories WHERE status='active' ORDER BY created").fetchall()
    forms = {}
    for r in rows:
        if _words(r["text"], 3):
            forms.setdefault(r["form"] or "memory", []).append(r)
    docs = _library_docs() if docs is None else docs
    kinds = {}
    for kind, id, ref, title, _at in docs:
        if _words(title or ref, 2):
            kinds.setdefault(kind or "doc", []).append((id, ref, title))
    want = n - min(len(sum(kinds.values(), [])), n//4) if kinds else n
    out = [{"kind": "recall", "query": _words(r["text"]), "expect": "memory:"+r["id"], "ref": r["id"]}
           for r in _sample(forms, want)]
    out += [{"kind": "summary", "query": _words(title or ref), "expect": id, "ref": ref}
            for id, ref, title in _sample(kinds, n-len(out))]
    return lucy_store.mask(out)


def probes(db=None, now=None, refresh=False) -> list:
    """The held-out probes, rebuilt at most every selfmod.probe_refresh_days (or with refresh)."""
    if db is None:
        with lucy_store.connect() as own:
            return probes(own, now, refresh)
    now = time.time() if now is None else now
    kept = _meta(db, PROBES)
    if not refresh and isinstance(kept, dict) and now-float(kept.get("at", 0)) < float(setting("probe_refresh_days"))*DAY:
        return kept.get("items") or []
    items = build_probes(db, now)
    with db:
        _put(db, PROBES, {"at": now, "items": items})
    return items


def _recall(query, k):
    import lucytop.knowledge.recall as lucy_recall
    return lucy_recall.recall(query, k=k)


class Woken(Exception):
    """The owner came back while probes were scored: the review stops between probes and decides nothing."""


_stop = [None]   # the dream's stop() while review() runs (scored probes check it between probes)


def score(items, search=None) -> float | None:
    """Mean reciprocal rank of the probes' expected hits (search(query, k) -> hits); None without probes. Raises Woken
    when the dream's stop() turns true between probes."""
    if not items:
        return None
    search, k, total = search or _recall, int(setting("probe_k")), 0.0
    for p in items:
        if _stop[0] is not None and _stop[0]():
            raise Woken()
        try:
            hits = search(p["query"], k) or []
        except Exception:
            hits = []
        for rank, h in enumerate(hits[:k]):
            if h.get("id") == p["expect"] or (p.get("ref") and h.get("ref") == p["ref"]):
                total += 1.0/(rank+1)
                break
    return round(total/len(items), 4)


# Routing (the task runner) ----------------------------------------------------------------------------------------------

def variant(run_id, share=None) -> str:
    """"candidate" on selfmod.trial_share of run ids, by a stable hash (the same id always gets the same answer)."""
    share = float(setting("trial_share")) if share is None else float(share)
    h = int(hashlib.sha256(str(run_id).encode()).hexdigest()[:8], 16)/0x100000000
    return "candidate" if h < share else "current"


def current(db=None):
    """The trial in progress, or None."""
    if db is None:
        with lucy_store.connect() as own:
            return current(own)
    t = _meta(db, TRIAL)
    return t if isinstance(t, dict) else None


def prompt_for(db, run_id, task, prompt, body):
    """The prompt text a knowledge task's run uses under a trial: the candidate's (a prompt trial of that prompt, on the
    candidate variant), else None (the effective prompt). The variant is picked once per run and kept in body["variant"]."""
    if task not in RUN_TASKS:
        return None
    t = current(db)
    if t is None:
        return None
    tag = body.get("variant")
    if not isinstance(tag, dict) or tag.get("trial") != t["id"]:
        tag = body["variant"] = {"trial": t["id"], "variant": variant(run_id)}
    if t["kind"] == "prompt" and t["name"] == prompt and tag["variant"] == "candidate":
        return t["candidate"]
    return None


def note_run(db, run_id, task, state, error=None, output=None):
    """A knowledge task's run ended: counted for the trial it ran under (its variant) and for the watch."""
    if task not in RUN_TASKS or state not in ("done", "failed"):
        return
    row = db.execute("SELECT input FROM tasks WHERE id=?", (run_id,)).fetchone()
    try:
        tag = (json.loads(row[0]) or {}).get("variant") if row and row[0] else None
    except ValueError:
        tag = None
    rec = {"id": run_id, "task": task, "ok": state == "done", "invalid": error == "invalid output",
           "cited": _cited(json.dumps(output)) if isinstance(output, dict) else False, "at": time.time()}
    with db:
        t = _meta(db, TRIAL)
        if isinstance(t, dict) and isinstance(tag, dict) and tag.get("trial") == t.get("id"):
            t["runs"] = (t.get("runs") or [])[-(RUNS_MAX-1):]+[{**rec, "variant": tag.get("variant")}]
            _put(db, TRIAL, t)
        w = _meta(db, WATCH)
        if isinstance(w, dict):
            w["runs"] = (w.get("runs") or [])[-(RUNS_MAX-1):]+[rec]
            _put(db, WATCH, w)


# The proposal (the task's handler) --------------------------------------------------------------------------------------

def accept(db, run, body, got):
    """selfmod_propose's valid output (plane/tasks.py AFTER): checked against the target the review asked about, then kept
    as the trial's candidate. Nothing is applied here (I21): only decide() promotes, through selfmod.apply."""
    meta = (run.get("input") or {}).get("meta") or {}
    name, kind = meta.get("target"), meta.get("kind")
    if not name or body.get("name") != name:
        return f"name must be the target {name!r}"
    if current(db) is not None:
        return "a trial is already in progress"
    if kind == "tunable":
        value = body.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return "value must be a number"
        lo, hi, cur, step = (float(meta[k]) for k in ("lo", "hi", "current", "step"))
        if not lo <= value <= hi:
            return f"value {value} is outside {lo}..{hi}"
        if abs(value-cur) > step+1e-9:
            return f"value moves more than one step ({step}) from {cur}"
        if value == cur:
            return "value is the current one"
        candidate = float(value)
    elif kind == "prompt":
        text = body.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > PROMPT_MAX:
            return f"text must be a prompt of 1..{PROMPT_MAX} characters"
        candidate = lucy_store.mask_text(text)[0]
        if candidate.strip() == str(meta.get("current") or "").strip():
            return "text is the current prompt"
    else:
        return f"unknown target kind {kind!r}"
    now = time.time()
    trial = {"id": str(run.get("id")), "name": name, "kind": kind, "candidate": candidate, "current": meta.get("current"),
             "why": lucy_store.mask_text(str(body.get("why") or ""))[0][:400], "started": now,
             "probe_base": meta.get("probe_base"), "measures": meta.get("measures") or {}, "drift": meta.get("drift") or {},
             "runs": []}
    with db:
        _put(db, TRIAL, trial)
        lucy_store.publish(db, "selfmod.trial", "task", {"name": name, "run": trial["id"]}, commit=False)
    return None


# Review, decide, watch (the librarian's dream step) ---------------------------------------------------------------------

def _targets():
    import lucytop.knowledge.selfmod as lucy_selfmod
    names = [n for n in lucy_selfmod.PROMPTS if (lucy_config.ROOT/"config"/"prompts"/f"{n}.md").exists()]
    return names+list(lucy_selfmod.TUNABLES)


def _target(db, name):
    """The input a proposal about name needs: kind, current value or text, range and step."""
    import lucytop.knowledge.selfmod as lucy_selfmod
    if name in lucy_selfmod.PROMPTS:
        return {"target": name, "kind": "prompt", "current": lucy_config.prompt_layers(name)["effective"]}
    lo, hi = lucy_selfmod.TUNABLES[name]
    return {"target": name, "kind": "tunable", "current": float(lucy_selfmod.read(name)), "lo": lo, "hi": hi,
            "step": round(lucy_selfmod.step_share()*(hi-lo), 6)}


def _promotions(db, since):
    return db.execute("SELECT COUNT(*), MAX(created) FROM versions WHERE kind LIKE 'selfmod:%' AND created>=? AND "
                      "json_extract(body, '$.op')='promote'", (since,)).fetchone()


def _variant_rate(runs, variant, key):
    rs = [r for r in runs if r.get("variant") == variant and (r.get("ok") or r.get("invalid"))]
    if not rs:
        return None
    return sum(bool(r.get(key)) for r in rs)/len(rs)


def _last(db, op, payload):
    _put(db, LAST, {"op": op, "at": time.time(), **payload})
    lucy_store.publish(db, f"selfmod.{op}", "librarian", payload, commit=False)


def decide(trial, now=None, search=None, db=None):
    """("waiting" | "promoted" | "drafted" | "discarded", numbers) for the trial in progress (see the module doc). A passed
    prompt trial is promoted (selfmod.apply); a passed tunable trial becomes an owner draft (lucy_drafts), never applied."""
    if db is None:
        with lucy_store.connect() as own:
            return decide(trial, now, search, own)
    import lucytop.knowledge.selfmod as lucy_selfmod
    now = time.time() if now is None else now
    runs = trial.get("runs") or []
    cand = [r for r in runs if r.get("variant") == "candidate"]
    age = now-float(trial["started"])
    numbers = {"name": trial["name"], "runs": len(runs), "candidate_runs": len(cand),
               "kinds": len({r["task"] for r in cand}), "days": round(age/DAY, 2)}
    why = None
    if age < float(setting("trial_days"))*DAY:
        return "waiting", {**numbers, "why": f"before {setting('trial_days')} trial days"}
    if len(cand) < int(setting("trial_min")) or numbers["kinds"] < int(setting("trial_kinds")):
        if age < float(setting("trial_max_days"))*DAY:
            return "waiting", {**numbers, "why": "too few runs or task kinds yet"}
        why = f"too few runs ({len(cand)} < {setting('trial_min')}) or task kinds ({numbers['kinds']}) in {setting('trial_max_days')} days"
    margin, back = float(setting("margin")), float(setting("rollback_margin"))
    if why is None:
        base, got = trial.get("probe_base"), score(probes(db, now), search)
        numbers.update(probe_base=base, probe=got)
        if got is None:
            why = "no probes"
        elif not (got >= base*(1+margin) if base else got >= margin):
            why = f"probes not better by {margin:.0%} ({base} -> {got})"
    if why is None:
        worse = {k: v for k, v in drift(trial.get("measures"), measures(float(trial["started"]), now, db)).items()
                 if k in GUARDS and v > back}
        for key, guard in (("invalid", "schema_valid_rate"), ("cited", "rejected_citation_rate")):
            a, b = _variant_rate(runs, "current", key), _variant_rate(runs, "candidate", key)
            if a is not None and b is not None and b-a > back:
                worse[guard] = round(b-a, 4)
        numbers["worse"] = worse
        if worse:
            why = "guard measures worse: "+", ".join(f"{k} {v}" for k, v in sorted(worse.items()))
    if why is None:
        n, newest = _promotions(db, now-7*DAY)
        cool = float(setting("cooldown_days"))*DAY
        if newest is not None and cool > 0 and now-float(newest) < cool:
            why = f"cooldown: last promotion under {setting('cooldown_days')} days ago"
        elif n >= int(setting("max_per_week")):
            why = f"weekly cap: {n} promotions in 7 days"
    if why is None and not lucy_selfmod.enabled():
        why = "frozen"
    if why is None and trial["kind"] == "tunable":
        # A tunable candidate never ran live during its trial (no per-run overlay): it is never self-applied on evidence
        # it did not produce. It becomes the owner's draft (an ordinary draft Decision) carrying its numbers.
        import lucytop.lucy.drafts as lucy_drafts
        try:
            draft = lucy_drafts.create("setting", f"lucytop.yaml:{trial['name']}", json.dumps(trial["candidate"]),
                                       f"self-modification trial {trial['id']}: {trial['name']} {trial.get('current')} -> "
                                       f"{trial['candidate']}; probes {numbers.get('probe_base')} -> {numbers.get('probe')}, "
                                       f"{numbers['candidate_runs']} candidate runs over {numbers['kinds']} kinds, "
                                       f"{numbers['days']} days", source="selfmod-trial")
        except ValueError as exc:
            why = f"not drafted: {exc}"
        else:
            with db:
                _put(db, TRIAL, None)
                _last(db, "drafted", {**numbers, "draft": draft.id})
            return "drafted", {**numbers, "draft": draft.id}
    if why is None:
        try:
            version = lucy_selfmod.apply(trial["name"], trial["candidate"], {"trial": trial["id"], **numbers})
        except ValueError as exc:
            why = f"not applied: {exc}"
        else:
            with db:
                _put(db, TRIAL, None)
                _put(db, WATCH, {"name": trial["name"], "version": version, "at": now, "probe": numbers.get("probe"),
                                 "valid": _variant_rate(runs, "candidate", "ok"), "runs": []})
                _last(db, "promoted", {**numbers, "version": version})
            return "promoted", {**numbers, "version": version}
    with db:
        _put(db, TRIAL, None)
        _last(db, "discarded", {**numbers, "why": why[:300]})
    return "discarded", {**numbers, "why": why}


def watch(now=None, search=None, db=None):
    """("watching" | "rolled back" | "over" | None, numbers) for a fresh promotion (see the module doc)."""
    if db is None:
        with lucy_store.connect() as own:
            return watch(now, search, own)
    w = _meta(db, WATCH)
    if not isinstance(w, dict):
        return None, {}
    now = time.time() if now is None else now
    runs, back = w.get("runs") or [], float(setting("rollback_margin"))
    numbers = {"name": w["name"], "version": w["version"], "runs": len(runs)}
    why = None
    if w.get("probe"):
        got = score(probes(db, now), search)
        numbers.update(probe_base=w["probe"], probe=got)
        if got is not None and got < float(w["probe"])*(1-back):
            why = f"probes dropped past {back:.0%} ({w['probe']} -> {got})"
    judged = [r for r in runs if r.get("ok") or r.get("invalid")]
    if why is None and judged and w.get("valid") is not None:
        valid = sum(bool(r.get("ok")) for r in judged)/len(judged)
        numbers["valid"] = round(valid, 4)
        if valid < float(w["valid"])-back:
            why = f"schema-valid rate dropped past {back:.0%} ({w['valid']} -> {valid:.2f})"
    if why is not None:
        import lucytop.knowledge.selfmod as lucy_selfmod
        try:
            lucy_selfmod.rollback(w["name"], int(w["version"]), {**numbers, "why": why})
        except ValueError as exc:   # changed since (the owner moved it): nothing to roll back
            why = f"not rolled back: {exc}"
            with db:
                _put(db, WATCH, None)
            return "over", {**numbers, "why": why}
        with db:
            _put(db, WATCH, None)
            _last(db, "rolled_back", {**numbers, "why": why})
        return "rolled back", {**numbers, "why": why}
    if len(runs) >= int(setting("watch_runs")):
        with db:
            _put(db, WATCH, None)
        return "over", numbers
    return "watching", numbers


def review(now=None, search=None, stop=None):
    """The dream step selfmod_review: a result line, or None with nothing done (see the module doc). stop (the dream's):
    checked between probes; when it turns true nothing is decided or queued."""
    _stop[0] = stop
    try:
        return _review(now, search)
    except Woken:
        return None
    finally:
        _stop[0] = None


def _review(now, search):
    import lucytop.knowledge.selfmod as lucy_selfmod
    import lucytop.plane.tasks as lucy_tasks
    now = time.time() if now is None else now
    with lucy_store.connect() as db:
        state, numbers = watch(now, search, db)
        if state in ("rolled back", "over"):
            return f"selfmod watch {state}: {numbers.get('name')}"+(f" ({numbers['why']})" if numbers.get("why") else "")
        t = current(db)
        if t is not None:
            verdict, numbers = decide(t, now, search, db)
            return None if verdict == "waiting" else f"selfmod {verdict} {t['name']}"+(
                f": {numbers['why']}" if numbers.get("why") else f" draft {numbers['draft']}" if numbers.get("draft")
                else f" v{numbers.get('version')}")
        if state == "watching" or not lucy_selfmod.enabled() or lucy_pause.blocks(db, "task") \
                or TASK not in lucy_tasks.definitions():
            return None
        if db.execute("SELECT 1 FROM tasks WHERE name=? AND state IN ('queued','running','waiting')", (TASK,)).fetchone():
            return None
        got = measures(now-float(setting("review_window_days"))*DAY, now, db)
        base = _meta(db, BASE)
        if not isinstance(base, dict):
            with db:
                _put(db, BASE, {"at": now, "measures": got})
            return None   # the first baseline: bookkeeping, nothing to say
        moved = drift(base.get("measures"), got)
        worst = max(moved.items(), key=lambda kv: kv[1], default=(None, 0.0))
        if worst[1] < float(setting("review_threshold")):
            return None
        names = _targets()
        i = int(_meta(db, CURSOR, 0) or 0) % len(names)
        target = _target(db, names[i])
        meta = {**target, "probe_base": score(probes(db, now), search), "measures": got, "drift": moved}
        run = lucy_tasks.queue(db, TASK, "dream", now, input={**target, "measures": got, "baseline": base.get("measures"),
                                                               "drift": moved}, meta=meta)
        if not run:
            return None
        with db:
            _put(db, CURSOR, i+1)
        return f"selfmod_propose queued for {target['target']} (drift {worst[0]} {worst[1]:.0%})"


def status(db=None) -> dict:
    """What Control and --selfmod status show: enabled, the trial (with its numbers), the watch, the last outcome, the
    self-modified names with their newest version, and the checkpoints (newest first)."""
    import lucytop.knowledge.selfmod as lucy_selfmod
    if db is None:
        with lucy_store.connect() as own:
            return status(own)
    t = current(db)
    trial = None
    if t is not None:
        runs = t.get("runs") or []
        trial = {"name": t["name"], "kind": t["kind"], "started": t["started"], "runs": len(runs),
                 "candidate_runs": sum(r.get("variant") == "candidate" for r in runs),
                 "kinds": len({r["task"] for r in runs if r.get("variant") == "candidate"}), "probe_base": t.get("probe_base"),
                 "candidate": t["candidate"] if t["kind"] == "tunable" else f"{len(str(t['candidate']))} chars",
                 "current": t.get("current") if t["kind"] == "tunable" else None}
    names = []
    for r in db.execute("SELECT kind, version, created, body FROM versions WHERE kind LIKE 'selfmod:%' AND active=1 "
                        "ORDER BY created DESC"):
        body = json.loads(r["body"])
        names.append({"name": r["kind"][len(lucy_selfmod.KIND):], "version": int(r["version"]), "created": r["created"],
                      "op": body.get("op"), "value": body.get("value")})
    cps = [{"label": r["version"], "created": r["created"]} for r in
           db.execute("SELECT version, created FROM versions WHERE kind=? ORDER BY rowid DESC", (lucy_selfmod.CHECKPOINT_KIND,))]
    return {"enabled": lucy_selfmod.enabled(), "trial": trial, "watch": _meta(db, WATCH), "last": _meta(db, LAST),
            "names": names, "checkpoints": cps}
