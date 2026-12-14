"""Local measurements for Lazy Terminal. No command or prompt text in metrics."""
import hashlib
import json
import math
import os
from pathlib import Path
import lucytop.core.config as lucy_config
import secrets
import sqlite3
import statistics
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone


def database():
    return lucy_config.data_dir()/"baseline.sqlite3"


def private(path):
    """Create or tighten a data file to owner-only. SQLite copies the mode to -wal and -shm."""
    if not path.exists():
        os.close(os.open(path,os.O_CREAT|os.O_WRONLY,0o600))
    for item in (path,path.with_name(path.name+"-wal"),path.with_name(path.name+"-shm")):
        try:
            if item.exists() and not item.is_symlink() and item.stat().st_mode & 0o077:
                os.chmod(item,0o600)
        except OSError:
            pass
    return path


@contextmanager
def connect(catalog=False):
    path=database().with_name("catalog.sqlite3") if catalog else database()
    root=path.parent
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid!=os.getuid() or root.stat().st_mode & 0o077 or path.is_symlink():
        raise PermissionError("Expected private Lazy directory")
    private(path)
    with closing(sqlite3.connect(path,timeout=2)) as db:
        db.row_factory=sqlite3.Row
        # Two fresh panes may try to switch an empty database to WAL at once.
        try:
            db.execute("PRAGMA journal_mode=WAL")
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc):
                raise
            time.sleep(.03)
            db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS examples(
          id TEXT PRIMARY KEY, session TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP,
          ask TEXT,cwd TEXT,status TEXT,steps TEXT DEFAULT '[]',reply TEXT,
          executed TEXT,output TEXT,exit_code INTEGER);
        CREATE TABLE IF NOT EXISTS advice(
          id TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP,stage TEXT,note TEXT);
        """ if catalog else """
        CREATE TABLE IF NOT EXISTS requests(
          id TEXT PRIMARY KEY, session TEXT, started TEXT, revision TEXT, outcome TEXT,
          total_ms REAL, calls INTEGER, input_bytes INTEGER, output_bytes INTEGER,
          retries INTEGER, review_ms REAL, execution_ms REAL, exit_code INTEGER);
        CREATE TABLE IF NOT EXISTS stages(
          request_id TEXT, seq INTEGER, stage TEXT, offset_ms REAL, duration_ms REAL,
          status TEXT, input_bytes INTEGER, output_bytes INTEGER, PRIMARY KEY(request_id,seq));
        CREATE TABLE IF NOT EXISTS comments(
          request_id TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP, comment TEXT);
        """)
        with db:
            yield db


class Trace:
    """One helper invocation. Relay separately measures submit through display."""
    def __init__(self):
        self.rid=secrets.token_hex(12)
        self.workflow=[]
        self.steps=[]
        self.outcome="failed"
        self.current=None
        self.retries=0

    def begin(self,name,size=0):
        self.end()
        self.current=(name,time.monotonic(),size)

    def end(self,status="ok",received=0):
        if self.current:
            name,start,size=self.current
            self.steps.append((name,start,(time.monotonic()-start)*1000,status,size,received))
            self.current=None

    def publish(self,folder):
        self.end(self.outcome if self.outcome in ("failed","timeout","cancelled") else "ok")
        tmp=folder/"metrics.tmp"
        tmp.write_text(json.dumps([self.outcome,self.steps,self.retries,time.monotonic(),self.rid,getattr(self,"versions",[])]))
        tmp.replace(folder/"metrics.json")


class Recorder:
    def __init__(self,root):
        self.root=root
        self.session=root.name
        self.active=None
        self.revision=hashlib.sha256(b"".join(Path(__file__).with_name(f).read_bytes()
            for f in ("terminal.py","terminal.zsh","baseline.py","optimize.py","machine.py"))).hexdigest()[:12]

    def mark(self,marker,now=None,excerpt=None):
        now=time.monotonic() if now is None else now
        path=self.root/"metrics.json"
        if marker=="S":
            self.active=None
            self.start=now
            self.utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            path.unlink(missing_ok=True)
        elif marker=="D" and hasattr(self,"start"):
            outcome,steps,retries,ready,rid,versions=json.loads(path.read_text()) if path.exists() else ("interrupted",[],0,None,secrets.token_hex(12),[])
            if ready is not None:
                steps.append(("handoff",ready,(now-ready)*1000,"ok",0,0))
            calls=[s for s in steps if s[0] in ("classify","claude")]
            elapsed=(now-self.start)*1000
            with connect() as db:
                db.execute("INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?,NULL,NULL,NULL)",
                    (rid,self.session,self.utc,self.revision+"".join(f"+v{v}" for v in versions),outcome,elapsed,len(calls),
                     sum(s[4] for s in calls),sum(s[5] for s in calls),retries))
                db.executemany("INSERT INTO stages VALUES(?,?,?,?,?,?,?,?)",
                    [(rid,i,name,(start-self.start)*1000,ms,status,sent,received)
                     for i,(name,start,ms,status,sent,received) in enumerate(steps)])
            del self.start
            if outcome in ("command","draft"):
                self.active=(rid,outcome,now)
        elif marker=="B" and self.active:
            self.run=now
            pending=self.root/"running.json"
            self.command=json.loads(pending.read_text())["command"] if pending.exists() else ""
            if self.command and self.active[1]=="draft":
                import lucytop.lazy.catalog as lazy_catalog
                lazy_catalog.note(self.active[0],"approval","approved: "+self.command)
        elif marker=="E" and self.active and hasattr(self,"run"):
            rid,outcome,display=self.active
            self.active=None
            code=int((self.root/"exit-code").read_text())
            wait=(self.run-display)*1000 if outcome=="draft" else None
            with connect() as db:
                db.execute("UPDATE requests SET review_ms=?, execution_ms=?, exit_code=? WHERE id=?",
                           (wait,(now-self.run)*1000,code,rid))
            del self.run
            if self.command:
                import lucytop.lazy.catalog as lazy_catalog
                lazy_catalog.executed(rid,self.command,excerpt if excerpt is not None else "[interactive output unavailable]",code)
                hidden=lazy_catalog.suppressed(rid)
                lazy_catalog.note(rid,"command",f"{self.command} → exit {code}",end=excerpt is None,related=hidden)
                if excerpt is not None:
                    lazy_catalog.note(rid,"output",excerpt,end=True,related=hidden or lazy_catalog.SENSITIVE.search(self.command) is not None)


def report(session,action,comment=""):
    with connect() as db:
        latest=db.execute("SELECT * FROM requests WHERE session=? ORDER BY rowid DESC LIMIT 1",(session,)).fetchone()
        if action=="comment":
            if not latest or not comment.strip():
                return "Submit a request first, then use lazy comment <feedback>."
            db.execute("INSERT INTO comments(request_id,comment) VALUES(?,?)",(latest["id"],comment[:1000]))
            return "Saved feedback for "+latest["id"][:8]
        if action=="summary":
            rows=db.execute("SELECT * FROM requests ORDER BY rowid DESC LIMIT 1000").fetchall()
            if not rows:
                return "No baseline data yet."
            lines=["All sessions • latest 1,000 requests","Revision     Outcome       N  Median ms    P95 ms  Calls/req"]
            for rev,kind in sorted({(r["revision"],r["outcome"]) for r in rows}):
                group=[r for r in rows if (r["revision"],r["outcome"])==(rev,kind)]
                times=sorted(r["total_ms"] for r in group)
                lines.append(f"{rev} {kind:11} {len(group):4} {statistics.median(times):10.1f} {times[math.ceil(.95*len(times))-1]:9.1f} {statistics.mean(r['calls'] for r in group):10.1f}")
            return "\n".join(lines)
        r=latest or db.execute("SELECT * FROM requests ORDER BY rowid DESC LIMIT 1").fetchone()
        if not r:
            return "No baseline data yet."
        lines=[f"{r['id'][:8]}  {r['outcome']}  {r['started']}","Stage                  ms   Status"]
        for step in db.execute("SELECT * FROM stages WHERE request_id=? ORDER BY seq",(r["id"],)):
            lines.append(f"{step['stage']:16} {step['duration_ms']:8.1f}   {step['status']}")
        lines.append(f"Response         {r['total_ms']:8.1f}")
        for key,label in [('review_ms','Approval wait'),('execution_ms','Execution')]:
            if r[key] is not None:
                lines.append(f"{label:16} {r[key]:8.1f}")
        if r['exit_code'] is not None:
            lines.append(f"Exit {r['exit_code']}")
        lines.append(f"Claude calls {r['calls']}  Retries {r['retries']}  Bytes in/out {r['input_bytes']}/{r['output_bytes']}")
        lines.extend("Comment  "+c[0] for c in db.execute("SELECT comment FROM comments WHERE request_id=?",(r['id'],)))
        return "\n".join(lines)


# Retention for Lazy's two databases, run by the collector's retention pass (and Control's Store p), never by Lazy.
# (parent table, its time column and format, child tables keyed by the parent id, the child that marks a row as referenced)
LAZY_DBS={"baseline":("requests","started","iso",(("stages","request_id"),("comments","request_id")),"comments"),
          "catalog":("examples","created","sql",(("advice","id"),),"advice")}


def _stamp(t,kind):
    return datetime.fromtimestamp(t,timezone.utc).isoformat(timespec="milliseconds") if kind=="iso" \
        else time.strftime("%Y-%m-%d %H:%M:%S",time.gmtime(t))


def _used(db):
    return (db.execute("PRAGMA page_count").fetchone()[0]-db.execute("PRAGMA freelist_count").fetchone()[0])*db.execute("PRAGMA page_size").fetchone()[0]


def _drop(db,parent,children,where,args,batch):
    """Delete one batch (oldest first) of parent rows matching where, with their child rows, in one short transaction."""
    with db:
        ids=[r[0] for r in db.execute(f"SELECT id FROM {parent} WHERE {where} ORDER BY rowid LIMIT ?",(*args,batch))]
        if ids:
            marks=",".join("?"*len(ids))
            for table,key in children:
                db.execute(f"DELETE FROM {table} WHERE {key} IN ({marks})",ids)
            db.execute(f"DELETE FROM {parent} WHERE id IN ({marks})",ids)
    return len(ids)


def prune(now,folder=None,deadline=None):
    """Age and size retention for baseline.sqlite3 and catalog.sqlite3 (only files that exist; never created here).
    Rows older than store.lazy_days go with their stages/comments/advice; over store.lazy_max_mb (used pages) the oldest
    go down to store.target_pct, unreferenced ones (no comment, no advice) before referenced ones. The newest
    store.lazy_keep requests and examples always stay (lazy_optimize reads the newest 1000), and so does every other
    table (optimization guidance, matches). Bounded batches of store.evict_batch, each its own short transaction, until
    deadline (time.monotonic). Returns {name: {deleted, evicted, used}}."""
    folder=Path(folder) if folder else database().parent
    days,keep=float(lucy_config.get("store.lazy_days")),int(lucy_config.get("store.lazy_keep"))
    cap=float(lucy_config.get("store.lazy_max_mb"))*1024*1024
    target=cap*float(lucy_config.get("store.target_pct"))/100
    batch=max(1,int(lucy_config.get("store.evict_batch")))
    deadline=time.monotonic()+float(lucy_config.get("store.pass_seconds")) if deadline is None else deadline
    out={}
    for name,(parent,column,kind,children,ref) in LAZY_DBS.items():
        path=folder/f"{name}.sqlite3"
        if not path.exists() or path.is_symlink():
            continue
        with closing(sqlite3.connect(path,timeout=float(lucy_config.get("collector.busy_timeout_ms"))/1000)) as db:
            if db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name=?",(parent,)).fetchone()[0]==0:
                continue
            young=f"rowid IN (SELECT rowid FROM {parent} ORDER BY rowid DESC LIMIT ?)"   # the newest lazy_keep: never removed
            deleted=evicted=0
            while True:
                n=_drop(db,parent,children,f"{column}<? AND NOT {young}",(_stamp(now-days*86400,kind),keep),batch)
                deleted+=n
                if n<batch or time.monotonic()>=deadline:
                    break
            with db:   # child rows whose parent is gone (stages and comments always have one; advice older than the cut)
                for table,key in children:
                    extra=" AND created<?" if table=="advice" else ""
                    db.execute(f"DELETE FROM {table} WHERE {key} NOT IN (SELECT id FROM {parent}){extra}",
                               (_stamp(now-days*86400,kind),) if extra else ())
            if _used(db)>cap:   # over the cap: down to the target, unreferenced rows first
                for referenced in (False,True):
                    mark=f"id {'IN' if referenced else 'NOT IN'} (SELECT {dict(children)[ref]} FROM {ref})"
                    while _used(db)>target:
                        n=_drop(db,parent,children,f"{mark} AND NOT {young}",(keep,),batch)
                        evicted+=n
                        if n<batch or time.monotonic()>=deadline:
                            break
                    if _used(db)<=target or time.monotonic()>=deadline:
                        break
            out[name]={"deleted":deleted,"evicted":evicted,"used":_used(db)}
    return out
