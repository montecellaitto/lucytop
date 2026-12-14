"""Local, bounded examples for later review. Never used for request routing."""
import json
import os
import re
from pathlib import Path

import lucytop.core.config as lucy_config

SENSITIVE=re.compile(r"(?i)(?:password|passwd|passphrase|secret|authorization|bearer\s|cookie|token|api[_-]?key|private key|\.env\b|\.ssh/|keychain|credentials|\[redacted\]|sk-|gh[pousr]_|github_pat_|AKIA[A-Z0-9]{16}|://[^/\s]+@|(?:^|[;&| ])(?:env|printenv|set|export|security|base64|pbpaste)(?:\s|$)|[A-Za-z0-9_+=-]{48,})")
OMIT="[sensitive content omitted]"


def sample(value,limit=None):
    limit=limit or lucy_config.get("limits.sample")
    if SENSITIVE.search(value):
        return OMIT
    text="".join(ch if ch.isprintable() or ch=="\n" else " " for ch in value)
    text=text.replace(str(Path.home()),"~")
    return text if len(text)<=limit else text[:limit//2]+"\n…\n"+text[-limit//2:]


def suppressed(rid):
    """True when the catalog blanked this request's content (a sensitive request or reply): its journal rows are blanked too."""
    try:
        with store() as db:
            row=db.execute("SELECT ask,reply FROM examples WHERE id=?",(rid,)).fetchone()
        return bool(row) and OMIT in tuple(row)
    except Exception:
        return False


def note(rid,kind,text,end=False,related=False):
    """One entry of this request's journal episode (the record, beside the examples row). Held to the catalog's own rule:
    text it would blank (SENSITIVE), or content of a request it blanked (related), is stored as OMIT. Queued, never blocks, never raises."""
    try:
        import lucytop.plane.journal as lucy_journal
        text=str(text)
        lucy_journal.record("lazy",kind,OMIT if related or SENSITIVE.search(text) else text,key=rid,end=end)
    except Exception:
        pass


def store():
    from lucytop.lazy.baseline import connect
    return connect(catalog=True)


def start(rid,session,ask):
    with store() as db:
        db.execute("INSERT INTO examples(id,session,ask,cwd,status) VALUES(?,?,?,?,?)",
                   (rid,session,sample(ask),sample(os.getcwd()),"working"))
    note(rid,"request",ask)


def advice(rid,stage,text):
    with store() as db:
        db.execute("INSERT INTO advice(id,stage,note) VALUES(?,?,?)",(rid,sample(stage),sample(text,1000)))


def complete(rid,status,steps,reply):
    with store() as db:
        row=db.execute("SELECT ask FROM examples WHERE id=?",(rid,)).fetchone()
        if not row:
            return
        if row["ask"]==OMIT or sample(reply)==OMIT:
            steps=[]
            reply=OMIT
        db.execute("UPDATE examples SET status=?,steps=?,reply=? WHERE id=?",
                   (status,json.dumps(steps),sample(reply),rid))
    note(rid,"reply",f"{status}: {reply}"[:lucy_config.get("limits.log_line")],end=status not in ("command","draft"),
         related=sample(reply)==OMIT or suppressed(rid))


def executed(rid,command,output,code):
    with store() as db:
        row=db.execute("SELECT ask,reply FROM examples WHERE id=?",(rid,)).fetchone()
        if not row:
            return
        cmd=OMIT if OMIT in tuple(row) else sample(command)
        db.execute("""UPDATE examples SET executed=?,output=?,exit_code=?
                      WHERE id=?""",(cmd,OMIT if cmd==OMIT else sample(output),code,rid))


def report(args):
    with store() as db:
        if not args:
            rows=db.execute("""SELECT e.*, (SELECT count(*) FROM advice WHERE id=e.id) AS notes
                FROM examples e ORDER BY rowid DESC LIMIT 20""").fetchall()
            return "\n".join(["ID        UTC       Status       Advice  Request"]+
                [f"{r['id'][:8]}  {r['created'][11:]}  {r['status']:12} {r['notes']:3}    {r['ask'].splitlines()[0][:60] if r['ask'] else ''}" for r in rows])
        if args==["advice"]:
            return "\n".join(f"{r['id'][:8]}  {r['created']}  {r['stage']}  {r['note']}"
                for r in db.execute("SELECT * FROM advice ORDER BY rowid DESC LIMIT 30")) or "No advice yet."
        if not re.fullmatch("[0-9a-f]{8,24}",args[-1]) or (len(args)>1 and args[:-1]!=["delete"]):
            return "Usage: lazy catalog [advice | ID | delete ID]"
        rows=db.execute("SELECT * FROM examples WHERE id LIKE ?",(args[-1]+"%",)).fetchall()
        if len(rows)!=1:
            return "No unique match."
        r=rows[0]
        if args[0]=="delete":
            db.execute("DELETE FROM advice WHERE id=?",(r["id"],))
            db.execute("DELETE FROM examples WHERE id=?",(r["id"],))
            return "Catalog entry deleted."
        lines=[f"{r['id']}  {r['created']} UTC  {r['status']}",f"Directory  {r['cwd']}",f"Request  {r['ask']}"]
        lines.extend(f"{kind}  {text}" for kind,text in json.loads(r["steps"]))
        for key in ("reply","executed","exit_code","output"):
            if r[key] is not None:
                lines.append(f"{key}  {r[key]}")
        lines.extend(f"Advice during {a['stage']}  {a['note']}" for a in db.execute("SELECT * FROM advice WHERE id=?",(r["id"],)))
        return "\n".join(lines)
