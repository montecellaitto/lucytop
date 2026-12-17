"""The graph of ideas (Beta 3 M3; 57 §6, 60 §3.1): tables in mind.sqlite3 that are a replay of the log's idea.* messages.

Nothing else writes them. fold() applies the messages after `folded_to`, in order, and commits what they made together
with how far it got, so a crash resumes with nothing lost or doubled. apply() is pure: it reads the message and the
tables, never the clock, a setting or a model, so replaying the log from the start makes the same graph (dump()).
A message that can't apply (an idea since forgotten) changes nothing."""
import contextlib
import json
import sqlite3
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.storage.features as lucy_features

FILE = "mind.sqlite3"
KINDS = "idea.*"
FOLDED = "folded_to"
BATCH = 500
LIVE, DORMANT, SUPERSEDED = "live", "dormant", "superseded"
OPEN = ("tracked", "planned")   # a loop that is still open
JSONS = ("cue", "source", "meta")
SCHEMA = """
CREATE TABLE IF NOT EXISTS ideas(id TEXT PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL, words TEXT, form TEXT,
  rev INTEGER NOT NULL, author TEXT NOT NULL, voice TEXT, created REAL NOT NULL, updated REAL NOT NULL,
  access REAL NOT NULL, half_life REAL, last_use REAL, uses INTEGER NOT NULL, confidence REAL NOT NULL,
  valid_from REAL, valid_to REAL, commitment TEXT NOT NULL, cue TEXT, committed INTEGER, cued REAL, holder TEXT,
  pinned INTEGER NOT NULL, state TEXT NOT NULL, superseded_by TEXT, stale INTEGER NOT NULL, local_only INTEGER NOT NULL,
  source TEXT NOT NULL, about TEXT NOT NULL, memory TEXT, meta TEXT NOT NULL, cause INTEGER, bus_first INTEGER NOT NULL,
  bus_last INTEGER NOT NULL) STRICT;
CREATE INDEX IF NOT EXISTS ideas_state ON ideas(state, created);
CREATE INDEX IF NOT EXISTS ideas_open ON ideas(commitment) WHERE commitment IN ('tracked','planned');
CREATE INDEX IF NOT EXISTS ideas_cause ON ideas(cause);
CREATE INDEX IF NOT EXISTS ideas_node ON ideas('memory:'||id);
CREATE INDEX IF NOT EXISTS ideas_by ON ideas(superseded_by) WHERE superseded_by IS NOT NULL;
CREATE TABLE IF NOT EXISTS idea_revisions(idea TEXT NOT NULL, rev INTEGER NOT NULL, text TEXT NOT NULL, author TEXT NOT NULL,
  at REAL NOT NULL, bus_id INTEGER NOT NULL, PRIMARY KEY(idea, rev)) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS links(src TEXT NOT NULL, dst TEXT NOT NULL, type TEXT NOT NULL, weight REAL NOT NULL,
  confidence REAL NOT NULL, valid_from REAL NOT NULL, valid_to REAL, author TEXT NOT NULL, text TEXT, bus_id INTEGER NOT NULL,
  PRIMARY KEY(src, dst, type, bus_id)) STRICT, WITHOUT ROWID;
CREATE UNIQUE INDEX IF NOT EXISTS links_open ON links(src, dst, type) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS links_dst ON links(dst, type) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS links_from ON links('memory:'||src) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS links_to ON links('memory:'||dst) WHERE valid_to IS NULL;
CREATE TABLE IF NOT EXISTS refs(idea TEXT NOT NULL, target TEXT NOT NULL, role TEXT, PRIMARY KEY(idea, target)) STRICT, WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS refs_target ON refs(target);
CREATE INDEX IF NOT EXISTS refs_node ON refs('memory:'||idea);
CREATE TABLE IF NOT EXISTS related(idea TEXT NOT NULL, ctx TEXT NOT NULL, weight REAL NOT NULL,
  PRIMARY KEY(idea, ctx)) STRICT, WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS lineage(item TEXT NOT NULL, source TEXT NOT NULL, at REAL NOT NULL,
  PRIMARY KEY(item, source)) STRICT, WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS lineage_source ON lineage(source);
CREATE TABLE IF NOT EXISTS fold(key TEXT PRIMARY KEY, value INTEGER NOT NULL) STRICT;
"""
TABLES = {"ideas": "id", "idea_revisions": "idea, rev", "links": "src, dst, type, bus_id", "refs": "idea, target",
          "related": "idea, ctx", "lineage": "item, source"}   # and the order each is dumped in


def path(folder=None):
    return Path(folder or lucy_config.data_dir())/FILE


def create(db):
    """The tables, where they are missing. db has no transaction open."""
    if db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name IN ('ideas','fold','lineage','refs_node')").fetchone()[0] == 4:
        return
    sql = lucy_features.of()
    for line in SCHEMA.split(";"):
        if line.strip():
            db.execute(sql.table(line.strip()))


@contextlib.contextmanager
def opened(folder=None):
    """This thread's connection for writing the graph (the fold's only)."""
    import lucytop.plane.store as lucy_store
    file = path(folder)

    def opener():
        lucy_config.private_folder(file.parent)
        if not lucy_store.private_dir(file.parent) or file.is_symlink():
            raise PermissionError("Expected a private LucyTop data directory for the graph")
        lucy_store.private(file)
        db = lucy_db.connect(file, "mind", timeout=lucy_config.number("mind.busy_timeout_ms", 5000)/1000)
        db.row_factory = sqlite3.Row
        create(db)
        return db
    with lucy_db.pooled(file, opener) as db:
        yield db


# The fold -------------------------------------------------------------------------------------------------------------

def folded_to(db):
    row = db.execute("SELECT value FROM fold WHERE key=?", (FOLDED,)).fetchone()
    return row[0] if row else 0


def messages(log, after=0, top=None):
    """Up to BATCH changes after an id. One whose claim stands for longer words (said) carries them: those of the message
    that led to it."""
    got = [m for m in log.read(after, [KINDS], BATCH) if top is None or m["id"] <= top]
    for m in got:
        if isinstance(m["body"], dict) and m["body"].get("said") and m["cause"]:
            led = log.query(since_id=m["cause"]-1, until_id=m["cause"], limit=1)
            m["said"] = led[0]["body"].get("text") if led and isinstance(led[0]["body"], dict) else None
    return got


def fold(log, folder=None, db=None, top=None):
    """Apply what the log has (up to id top) and the graph hasn't; how many messages."""
    if db is None:
        with opened(folder) as db:
            return fold(log, db=db, top=top)
    n, top = 0, log.last() if top is None else top
    if folded_to(db) >= top:
        return 0
    while True:
        db.execute("BEGIN IMMEDIATE")
        with db:
            at = folded_to(db)   # again, inside the lock: another process may have done it
            if at >= top:
                return n
            got = messages(log, at, top)
            for m in got:
                apply(db, m)
            at = got[-1]["id"] if len(got) == BATCH else top
            db.execute("INSERT OR REPLACE INTO fold VALUES(?,?)", (FOLDED, at))
            n += len(got)


def rebuild(log, folder=None, db=None):
    """The graph made again from the whole log, in one transaction: readers see the old one until it is done."""
    if db is None:
        with opened(folder) as db:
            return rebuild(log, db=db)
    db.execute("BEGIN IMMEDIATE")
    with db:
        for table in (*TABLES, "fold"):
            db.execute(f"DELETE FROM {table}")
        n, at, top = 0, 0, log.last()
        while got := messages(log, at, top):
            for m in got:
                apply(db, m)
            n, at = n+len(got), got[-1]["id"]
        db.execute("INSERT OR REPLACE INTO fold VALUES(?,?)", (FOLDED, top))
    return n


def dump(db):
    """The graph as text, the same for the same graph: rows in key order, numbers as Python writes them."""
    out = []
    for table, order in TABLES.items():
        cur = db.execute(f"SELECT * FROM {table} ORDER BY {order}")
        names = [c[0] for c in cur.description]
        out += [table+" "+json.dumps(dict(zip(names, r)), sort_keys=True, ensure_ascii=False) for r in cur]
    return "\n".join(out)


# One message ----------------------------------------------------------------------------------------------------------

def apply(db, m):
    body = m["body"]
    fn = APPLY.get(m["kind"])
    if fn is not None and isinstance(body, dict) and "forgotten" not in body:
        fn(db, m, body, float(body.get("at") or m["at"]))


def _has(db, id):
    return db.execute("SELECT 1 FROM ideas WHERE id=?", (id,)).fetchone() is not None


def _json(value):
    return None if value is None else json.dumps(value, ensure_ascii=False, sort_keys=True)


def _set(db, id, m, at, **values):
    values = {**values, "updated": at, "bus_last": m["id"]}
    db.execute(f"UPDATE ideas SET {', '.join(k+'=?' for k in values)} WHERE id=?",
               (*(_json(v) if k in JSONS else v for k, v in values.items()), id))


def _form(db, m, b, at):
    if _has(db, b["id"]):   # an id is formed once
        return
    anchors = b["about"]
    row = {"id": b["id"], "kind": b["kind"], "text": b["claim"], "words": m.get("said"), "form": b.get("form"), "rev": 1,
           "author": b["author"], "voice": b.get("for"), "created": at, "updated": at, "access": float(b.get("access", 1)),
           "half_life": b.get("half_life"), "last_use": b.get("last_use", at), "uses": b.get("uses", 0),
           "confidence": float(b["confidence"]), "valid_from": b.get("valid_from", at), "valid_to": b.get("valid_to"),
           "commitment": b.get("commitment", "none"), "committed": m["id"] if b.get("commitment", "none") != "none" else None,
           "pinned": int(b.get("pinned", False)), "state": b.get("state", LIVE), "superseded_by": b.get("by"), "stale": 0,
           "local_only": int(bool(b.get("local_only") or m.get("local_only"))), "source": _json(b["source"]),
           "about": anchors[0].get("ref") or anchors[0]["link"]["to"], "memory": b.get("memory"),
           "meta": _json(b.get("meta") or {}), "cause": m["cause"], "bus_first": m["id"], "bus_last": m["id"]}
    db.execute(f"INSERT INTO ideas({','.join(row)}) VALUES({','.join('?'*len(row))})", tuple(row.values()))
    db.execute("INSERT INTO idea_revisions VALUES(?,1,?,?,?,?)", (b["id"], m.get("said") or b["claim"], b["author"], at, m["id"]))
    for a in anchors:
        if "ref" in a:
            db.execute("INSERT OR IGNORE INTO refs VALUES(?,?,'about')", (b["id"], a["ref"]))
        else:
            if _has(db, a["link"]["to"]):
                _join(db, b["id"], a["link"]["to"], a["link"]["type"], at, b["author"], m["id"], float(b["confidence"]))
    _made_from(db, b, at)
    for ctx in b.get("related") or ():
        db.execute("INSERT OR IGNORE INTO related VALUES(?,?,1.0)", (b["id"], ctx))


def _made_from(db, b, at):
    for s in b.get("made_from") or ():
        db.execute("INSERT OR IGNORE INTO lineage VALUES(?,?,?)", ("memory:"+b["id"], s, at))


def _revise(db, m, b, at):
    old = db.execute("SELECT * FROM ideas WHERE id=?", (b["id"],)).fetchone()
    if old is None:
        return
    new = {k: b[k] for k in ("form", "half_life", "last_use", "uses", "valid_to", "source", "state") if k in b}
    new.update({k: float(b[k]) for k in ("access", "confidence") if k in b})
    new.update({k: int(b[k]) for k in ("stale", "local_only", "pinned") if k in b})
    if b.get("state") == LIVE:
        new.update(superseded_by=None, valid_to=None)
    if "meta" in b:
        kept = {**json.loads(old["meta"]), **b["meta"]}
        new["meta"] = {k: v for k, v in kept.items() if v is not None}
    if "claim" in b:
        new.update(text=b["claim"], words=m.get("said"), rev=old["rev"]+1)
        if "stale" not in b:
            new["stale"] = 0
        db.execute("INSERT OR IGNORE INTO idea_revisions VALUES(?,?,?,?,?,?)",
                   (b["id"], old["rev"]+1, m.get("said") or b["claim"], b.get("author") or m["src"], at, m["id"]))
        db.execute("UPDATE ideas SET stale=1 WHERE id IN (SELECT dst FROM links WHERE src=? AND type='part_of' AND valid_to IS NULL)",
                   (b["id"],))   # a group whose part reads otherwise now
    _set(db, b["id"], m, at, **new)
    _made_from(db, b, at)


def _join(db, src, dst, kind, at, author, bus, confidence=1.0, weight=1.0, text=None):
    if src != dst and not db.execute("SELECT 1 FROM links WHERE src=? AND dst=? AND type=? AND valid_to IS NULL", (src, dst, kind)).fetchone():
        db.execute("INSERT OR IGNORE INTO links VALUES(?,?,?,?,?,?,NULL,?,?,?)", (src, dst, kind, weight, confidence, at, author, text, bus))


def _link(db, m, b, at):
    if _has(db, b["from"]) and _has(db, b["to"]):
        _join(db, b["from"], b["to"], b["type"], at, b["author"], m["id"], float(b.get("confidence", 1)),
              float(b.get("weight", 1)), b.get("form"))


def _unlink(db, m, b, at):
    db.execute("UPDATE links SET valid_to=? WHERE src=? AND dst=? AND type=? AND valid_to IS NULL", (at, b["from"], b["to"], b["type"]))


def _commit(db, m, b, at):
    new = {"commitment": b["commitment"], "committed": m["id"], "cued": None}
    if b["commitment"] in OPEN:
        new.update(cue=b.get("cue"), holder=b.get("holder") or m["src"], state=LIVE)
    _set(db, b["id"], m, at, **new)


def _dormant(db, m, b, at):
    for id in b["ids"]:
        row = db.execute("SELECT commitment, pinned, state FROM ideas WHERE id=?", (id,)).fetchone()
        if row and row["state"] == LIVE and not row["pinned"] and row["commitment"] not in OPEN:
            _set(db, id, m, at, state=DORMANT)


def _rehydrate(db, m, b, at):
    for id in b["ids"]:
        row = db.execute("SELECT state FROM ideas WHERE id=?", (id,)).fetchone()
        if row and row["state"] != SUPERSEDED:
            _set(db, id, m, at, state=LIVE, last_use=at, **({"cued": at} if b.get("cue") else {}))


def _compose(db, m, b, at):
    if _has(db, b["id"]):
        for part in b["parts"]:
            if _has(db, part):
                _join(db, part, b["id"], "part_of", at, m["src"], m["id"])


def _supersede(db, m, b, at):
    if _has(db, b["id"]) and _has(db, b["by"]):
        _set(db, b["id"], m, at, state=SUPERSEDED, superseded_by=b["by"], valid_to=at)


def _pin(db, m, b, at):
    _set(db, b["id"], m, at, pinned=int(b["pinned"]), **{k: float(b[k]) for k in ("access", "confidence") if k in b})


APPLY = {"idea.form": _form, "idea.revise": _revise, "idea.link": _link, "idea.unlink": _unlink, "idea.commit": _commit,
         "idea.dormant": _dormant, "idea.rehydrate": _rehydrate, "idea.compose": _compose, "idea.supersede": _supersede,
         "idea.pin": _pin}
