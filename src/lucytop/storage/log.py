"""The log (Beta 3 M1b, 57 §5, 60 §3.6): the machine bus's durable lane, and the mind's long-term memory.

<data folder>/bus/bus-YYYY[-b].sqlite3, one file rolled by year or size. Only the newest by name is written, by any
process, under SQLite's own write lock; every commit is on disk before append() returns. Ids come from the log, go on
counting across a roll and are never used twice. A rolled file becomes read-only and never changes, but for a forget.
bus-index.sqlite3 only describes the files (the closed ones' hashes, the generation a forget moves on): it is rebuilt
when missing."""
import contextlib
import fnmatch
import json
import os
import re
import shutil
import sqlite3
import time
import uuid
from functools import lru_cache
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.storage.features as lucy_features

ACTS = ("action.*", "draft.*", "plan.*", "chain.*", "habit.*", "service.action", "settings.changed", "selfmod.*", "pause.*",
        "initiative.*", "init.run", "stack.*", "knowledge.erased", "exec.out", "app.in", "decide", "tool.*")   # a forget empties these and deletes the rest
LANES = "config/data/bus_lanes.yaml"
ROOTS = ("say", "observe")   # the only kinds that need no cause (60 §3.5)
NAME = re.compile(r"bus-(\d{4})(?:-([b-z]+))?\.sqlite3")
BATCH = 500
COLUMNS = ("id", "at", "kind", "src", "dst", "cause", "conversation", "loop", "intent", "item", "rev", "prev", "confidence",
           "local_only", "body", "outbox")
FIELDS = COLUMNS[4:14]   # append()'s optional ones
SCHEMA = ("""CREATE TABLE events(id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, src TEXT NOT NULL, dst TEXT,
  cause INTEGER, conversation TEXT, loop TEXT, intent TEXT, item TEXT, rev INTEGER, prev INTEGER, confidence REAL,
  local_only INTEGER NOT NULL DEFAULT 0, body BLOB NOT NULL, outbox TEXT UNIQUE) STRICT""",
          "CREATE INDEX events_kind ON events(kind, id)",
          "CREATE INDEX events_src ON events(src, id)",
          *(f"CREATE INDEX events_{name} ON events({column}, id) WHERE {column} IS NOT NULL" for name, column in
            (("cause", "cause"), ("conv", "conversation"), ("item", "item"), ("loop", "loop"), ("dst", "dst"))),
          """CREATE TABLE refs(event INTEGER NOT NULL, target TEXT NOT NULL, role TEXT, PRIMARY KEY(event, target))
  STRICT, WITHOUT ROWID""",
          "CREATE INDEX refs_target ON refs(target)",
          "CREATE TABLE tombstones(id INTEGER PRIMARY KEY, at REAL, by TEXT, reason TEXT) STRICT",
          "CREATE TABLE relayed(store TEXT PRIMARY KEY, first INTEGER NOT NULL, last INTEGER NOT NULL) STRICT",   # storage/relay.py
          "CREATE TABLE seed(id INTEGER NOT NULL) STRICT")   # the last id before this file
FTS = "CREATE VIRTUAL TABLE events_fts USING fts5(text, content='', tokenize='porter unicode61')"


class Refused(ValueError):
    """A message the log doesn't take; the text says why."""


# Lanes ------------------------------------------------------------------------------------------------------------------

@lru_cache(maxsize=1024)
def _lane(topic, live, kept):
    if topic in kept:
        return "durable"
    if any(fnmatch.fnmatchcase(topic, p) for p in live):
        return "live"
    return "durable" if any(fnmatch.fnmatchcase(topic, p) for p in kept) else None


def lane(topic):
    """"live", "durable", or None for a topic LANES doesn't name (kept, as durable())."""
    lanes = lucy_config.base(LANES)   # the shipped file: what is kept is not a setting
    return _lane(str(topic), tuple(lanes["live"]), tuple(lanes["durable"]))


def durable(topic):
    return lane(topic) != "live"


def encode(body, what="message"):
    """body as JSON text; refused, never cut, over bus.message_bytes."""
    text, most = json.dumps(body, ensure_ascii=False), int(lucy_config.get("bus.message_bytes"))
    if len(text.encode()) > most:
        raise Refused(f"a {what} of {len(text.encode())} bytes is over the {most} the log takes (bus.message_bytes)")
    return text


def words(body):
    """The text of a body, for search."""
    if isinstance(body, str):
        return body
    return " ".join(w for v in (body.values() if isinstance(body, dict) else body if isinstance(body, list) else ()) if (w := words(v)))


# The files --------------------------------------------------------------------------------------------------------------

def _next(suffix):
    """b, c, … z, zb, …: each sorts after the one before."""
    return "b" if not suffix else suffix[:-1]+chr(ord(suffix[-1])+1) if suffix[-1] < "z" else suffix+"b"


class Log:
    def __init__(self, data=None, wait=None):
        """wait: seconds to wait for another process's write, default storage.busy_timeout_ms."""
        self.folder = Path(data or lucy_config.data_dir())/"bus"
        self.sql, self.wait = lucy_features.of(), wait

    def segments(self):
        """The files, oldest first; the last one is written."""
        try:
            found = [(m[1], m[2] or "", self.folder/n) for n in os.listdir(self.folder) if (m := NAME.fullmatch(n))]
        except FileNotFoundError:
            return []
        return [p for _, _, p in sorted(found)]

    def _make(self, path, seed=0, relayed=()):
        """A new file, whole before it has its name; another process's is left alone."""
        lucy_config.private_folder(self.folder)
        tmp = self.folder/f".{path.name}.{uuid.uuid4().hex}"
        try:
            os.close(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with contextlib.closing(lucy_db.plain(tmp)) as db:
                for line in (*SCHEMA, FTS):
                    db.execute(self.sql.table(line))
                db.execute("INSERT INTO seed VALUES(?)", (seed,))
                db.executemany("INSERT INTO relayed VALUES(?,?,?)", relayed)
                db.execute("PRAGMA journal_mode=WAL")
            lucy_db.sync_file(tmp)
            with contextlib.suppress(FileExistsError):
                os.link(tmp, path)
            lucy_db.sync_file(self.folder)
        finally:
            for side in ("", "-wal", "-shm"):
                tmp.with_name(tmp.name+side).unlink(missing_ok=True)

    @contextlib.contextmanager
    def _open(self, path):
        closed = not path.stat().st_mode & 0o200
        with lucy_db.pooled(path, lambda: lucy_db.connect(path, "log", "immutable") if closed else self._writable(path)) as db:
            yield db

    def _writable(self, path):
        db = lucy_db.connect(path, "log", "rw", self.wait)
        lucy_db.wal(db)   # a file restored from a backup comes without it
        return db

    @contextlib.contextmanager
    def writing(self):
        """The newest file inside its write lock; committed, on disk, at the end."""
        while True:
            files = self.segments()
            if not files:
                self._make(self.folder/f"bus-{time.strftime('%Y')}.sqlite3")
                continue
            with self._open(files[-1]) as db:
                db.execute("BEGIN IMMEDIATE")
                if self.segments()[-1] == files[-1]:   # else another process rolled it while this one waited
                    new = self._due(files[-1], db)
                    if not new:
                        yield db
                        db.commit()
                        return
                    self._make(self.folder/new, self._last(db), db.execute("SELECT store, first, last FROM relayed").fetchall())
                db.rollback()
            lucy_db.drop(files[-1])
            self.settle()

    def _due(self, path, db):
        """The name of the file to go on in, or None to stay: a new year, or this one is over bus.roll_mb."""
        year, suffix = NAME.fullmatch(path.name).groups()
        if not db.execute("SELECT 1 FROM events LIMIT 1").fetchone():
            return None
        now = time.strftime("%Y")
        if now > year:
            return f"bus-{now}.sqlite3"
        size = db.execute("PRAGMA page_count").fetchone()[0]*db.execute("PRAGMA page_size").fetchone()[0]
        return f"bus-{year}-{_next(suffix)}.sqlite3" if size > float(lucy_config.get("bus.roll_mb"))*2**20 else None

    @staticmethod
    def _last(db):
        return db.execute("SELECT MAX((SELECT id FROM seed), (SELECT COALESCE(MAX(id), 0) FROM events), "
                          "(SELECT COALESCE(MAX(id), 0) FROM tombstones))").fetchone()[0]

    def settle(self):
        """Make every rolled file read-only, once no process writes or reads it through its WAL; those still in use wait
        for the next call."""
        for path in self.segments()[:-1]:
            if not path.stat().st_mode & 0o200:
                continue
            lucy_db.drop(path)
            try:
                with contextlib.closing(lucy_db.connect(path, "log", "rw", .05)) as db:
                    if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                        continue
            except sqlite3.OperationalError:
                continue
            self.close_file(path)

    def close_file(self, path):
        import lucytop.storage.backup as lucy_backup
        lucy_db.sync_file(path)
        os.chmod(path, 0o400)
        with self.index() as db, db:
            db.execute("INSERT OR REPLACE INTO segments VALUES(?,?,?)", (path.name, lucy_backup.sha256(path), path.stat().st_size))

    @contextlib.contextmanager
    def index(self):
        lucy_config.private_folder(self.folder)
        path = self.folder/"bus-index.sqlite3"
        with contextlib.suppress(FileExistsError):
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with contextlib.closing(lucy_db.connect(path, "log")) as db:
            with db:
                db.execute(self.sql.table("CREATE TABLE IF NOT EXISTS segments(name TEXT PRIMARY KEY, sha256 TEXT, bytes INTEGER) STRICT"))
                db.execute(self.sql.table("CREATE TABLE IF NOT EXISTS generation(n INTEGER NOT NULL) STRICT"))
                db.execute("INSERT INTO generation SELECT 0 WHERE NOT EXISTS(SELECT 1 FROM generation)")
            yield db

    def generation(self):
        """Moves on with every forget: whoever keeps something made from the log makes it again."""
        if not (self.folder/"bus-index.sqlite3").is_file():
            return 0
        with self.index() as db:
            return db.execute("SELECT n FROM generation").fetchone()[0]

    # Writing ------------------------------------------------------------------------------------------------------------

    def append(self, kind, src, body, *, at=None, refs=(), **fields):
        """A message on the log; its id, once it is on disk. Masked; refused over bus.message_bytes, without a src, or
        without the cause every kind but ROOTS needs (today's topics, which LANES names, may lack one until M2)."""
        import lucytop.plane.store as lucy_store
        if not kind or not src:
            raise Refused("a message needs its kind and who sent it")
        unknown = set(fields)-set(FIELDS)
        if unknown:
            raise Refused(f"not a field of a message: {', '.join(sorted(unknown))}")
        if lane(kind) == "live":
            raise Refused(f"{kind} is live: delivered, never kept")
        cause = fields.get("cause")
        if cause is None and kind not in ROOTS and lane(kind) is None:
            raise Refused(f"a {kind} needs its cause: only {' and '.join(ROOTS)} start a chain")
        text = encode(lucy_store.mask(body), kind)
        with self.writing() as db:
            if cause is not None and not 0 < cause <= self._last(db):
                raise Refused(f"there is no message #{cause} to be the cause")
            return self.insert(db, time.time() if at is None else at, kind, src, text, refs, **fields)

    def insert(self, db, at, kind, src, text, refs=(), **fields):
        """One row with its refs and words, in the caller's writing() transaction."""
        names = list(fields)
        id = self._last(db)+1
        db.execute(f"INSERT INTO events(id,at,kind,src,body{''.join(','+n for n in names)}) VALUES(?,?,?,?,{self.sql.body}"
                   f"{',?'*len(names)})", (id, at, kind, src, text, *fields.values()))
        db.executemany("INSERT OR IGNORE INTO refs VALUES(?,?,?)", [(id, *((r, None) if isinstance(r, str) else r)) for r in refs])
        if found := words(json.loads(text)):
            db.execute("INSERT INTO events_fts(rowid, text) VALUES(?,?)", (id, found))
        return id

    # Reading ------------------------------------------------------------------------------------------------------------

    def _rows(self, db, where, args, order, limit):
        picked = ", ".join(self.sql.text()+" AS body" if c == "body" else c for c in COLUMNS)
        out = []
        for row in db.execute(f"SELECT {picked} FROM events WHERE {where} ORDER BY {order} LIMIT ?", (*args, int(limit))).fetchall():
            got = dict(zip(COLUMNS, row))
            got["body"] = json.loads(got["body"])
            out.append(got)
        return out

    def last(self):
        """The newest id, 0 for an empty log."""
        files = self.segments()
        if not files:
            return 0
        with self._open(files[-1]) as db:
            return self._last(db)

    def read(self, after=0, patterns=None, limit=BATCH, direct=False):
        """Messages after an id, oldest first, whichever file they are in. direct: only those appended to the log itself,
        not those relayed from a store."""
        start = []
        for path in reversed(self.segments()):
            start.append(path)
            with self._open(path) as db:
                if db.execute("SELECT id FROM seed").fetchone()[0] <= after:
                    break
        where, args = _kinds(patterns)
        out = []
        for path in reversed(start):
            with self._open(path) as db:
                out += self._rows(db, f"id>? AND {where}"+(" AND outbox IS NULL" if direct else ""), (after, *args), "id", limit-len(out))
            if len(out) >= limit:
                break
        return out

    def query(self, kind=None, src=None, dst=None, cause=None, conversation=None, loop=None, item=None, ref=None, text=None,
              since_id=0, until_id=None, limit=100):
        """Messages matching every given filter, newest first: one file at a time, stopping at limit. kind may be a
        pattern (idea.*); text finds words."""
        where, args = _kinds([kind] if kind else None)
        for column, value in (("src", src), ("dst", dst), ("cause", cause), ("conversation", conversation), ("loop", loop), ("item", item)):
            if value is not None:
                where, args = where+f" AND {column}=?", [*args, value]
        if ref is not None:
            where, args = where+" AND id IN (SELECT event FROM refs WHERE target=?)", [*args, ref]
        if text is not None:
            asked = " ".join('"'+w.replace('"', '')+'"' for w in str(text).split() if w.strip('"'))
            if not asked:
                return []
            where, args = where+" AND id IN (SELECT rowid FROM events_fts WHERE events_fts MATCH ?)", [*args, asked]
        if until_id is not None:
            where, args = where+" AND id<=?", [*args, until_id]
        out = []
        for path in reversed(self.segments()):
            with self._open(path) as db:
                out += self._rows(db, "id>? AND "+where, [since_id, *args], "id DESC", limit-len(out))
                if len(out) >= limit or db.execute("SELECT id FROM seed").fetchone()[0] <= since_id:
                    break
        return out

    def causes(self, id, most=1000):
        """The chain that led to a message: itself first, back to what started it."""
        out = []
        while id and len(out) < most:
            got = self.query(since_id=id-1, until_id=id, limit=1)
            if not got:   # forgotten: what it led to still says where it came from
                out.append({"id": id, "kind": "forgotten"})
                break
            out += got
            id = got[0]["cause"]   # always older: append() checks it
        return out

    def relayed(self, store, after, until, patterns=None, limit=BATCH):
        """What a store's outbox rows after and up to until became, in order: (outbox id, message)."""
        start = []
        for path in reversed(self.segments()):
            with self._open(path) as db:
                if not db.execute("SELECT 1 FROM relayed WHERE store=?", (store,)).fetchone():
                    break
                start.append(path)
                if db.execute("SELECT 1 FROM events WHERE outbox>? AND outbox<=? LIMIT 1", (store+":", key(store, after))).fetchone():
                    break
        where, args = _kinds(patterns)
        out = []
        for path in reversed(start):
            with self._open(path) as db:
                out += self._rows(db, f"outbox>? AND outbox<=? AND {where}", (key(store, after), key(store, until), *args), "outbox", limit-len(out))
            if len(out) >= limit:
                break
        return [(int(m["outbox"].rsplit(":", 1)[1]), m) for m in out]

    def cursor(self, store):
        """(first, last) outbox ids of a store that are through, or None before its first."""
        files = self.segments()
        if not files:
            return None
        with self._open(files[-1]) as db:
            return db.execute("SELECT first, last FROM relayed WHERE store=?", (store,)).fetchone()


    # The owner's forget -------------------------------------------------------------------------------------------------

    def forget(self, needles=(), ids=(), by="owner", target="", now=None):
        """Every message holding one of needles (texts and refs), those with ids, and the ideas formed from either: deleted,
        or for ACTS emptied, so the record of what was done and the chains through it stay. Their words leave the search,
        the files and the WAL. A rolled file is rewritten beside and swapped. The ids; sqlite3.Error when a file is in use
        (the caller's job stays owed). Only knowledge/erase.py calls it, for an owner door."""
        now, gone = time.time() if now is None else now, set(ids)
        if self.folder.is_dir():
            for left in self.folder.glob(".*.forget*"):   # one that died: it may hold the words
                left.unlink(missing_ok=True)
        files = self.segments()
        for path in files:
            with self._open(path) as db:
                gone |= set(self._found(db, needles))
        for path in files:   # causes are older: oldest file first finds an idea's ideas too
            with self._open(path) as db:
                gone |= self._formed(db, gone)
        for path in files:
            with self._open(path) as db:
                held = self._held(db, gone) or db.execute("PRAGMA user_version").fetchone()[0]
            lucy_db.drop(path)
            if not held:
                continue
            if path.stat().st_mode & 0o200:
                self._clean_open(path, gone, by, target, now)
            else:
                tmp = path.with_name(f".{path.name}.forget")
                shutil.copyfile(path, tmp)
                os.chmod(tmp, 0o600)
                self.clean(tmp, gone, by, target, now)
                os.chmod(tmp, 0o400)
                os.replace(tmp, path)
                self.close_file(path)
        if gone:
            with self.index() as db, db:
                db.execute("UPDATE generation SET n=n+1")
        return sorted(gone)

    def _found(self, db, needles):
        out = []
        needles = list(dict.fromkeys(x for n in needles for x in (n, json.dumps(n, ensure_ascii=False)[1:-1], json.dumps(n)[1:-1])))
        for i in range(0, len(needles), 50):
            batch = needles[i:i+50]
            body, ref = (" OR ".join(f"instr({c}, ?) > 0" for _ in batch) for c in (self.sql.text(), "target"))
            out += [r[0] for r in db.execute(f"SELECT id FROM events WHERE {body} UNION SELECT event FROM refs WHERE {ref}", batch*2)]
        return out

    @staticmethod
    def _formed(db, gone):
        new = set(gone)
        for id, cause in db.execute("SELECT id, cause FROM events WHERE kind GLOB 'idea.*' AND cause IS NOT NULL ORDER BY id"):
            if cause in new:
                new.add(id)
        return new

    @staticmethod
    def _held(db, ids):
        return [i for i in sorted(ids) if db.execute("SELECT 1 FROM events WHERE id=? AND id NOT IN (SELECT id FROM tombstones)", (i,)).fetchone()]

    def _erase(self, db, ids, by, target, now):
        for id in self._held(db, ids):
            kind, body = db.execute(f"SELECT kind, {self.sql.text()} FROM events WHERE id=?", (id,)).fetchone()
            if said := words(json.loads(body)):
                db.execute("INSERT INTO events_fts(events_fts, rowid, text) VALUES('delete', ?, ?)", (id, said))
            db.execute("DELETE FROM refs WHERE event=?", (id,))
            if any(fnmatch.fnmatchcase(kind, p) for p in ACTS):
                db.execute(f"UPDATE events SET body={self.sql.body}, item=NULL WHERE id=?",
                           (json.dumps({"forgotten": target, "by": by, "at": round(now, 3)}), id))
            else:
                db.execute("DELETE FROM events WHERE id=?", (id,))
            db.execute("INSERT INTO tombstones VALUES(?,?,?,?)", (id, now, by, target))
        db.execute("INSERT INTO events_fts(events_fts) VALUES('optimize')")   # one index, without the words of what went

    def clean(self, path, ids, by, target, now):
        """_erase in a file nobody else has open (a rolled one's copy, a backup's)."""
        with contextlib.closing(lucy_db.plain(path)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("BEGIN")
            self._erase(db, ids, by, target, now)
            db.execute("COMMIT")
            db.execute("VACUUM")
        lucy_db.sync_file(path)

    def _clean_open(self, path, ids, by, target, now):
        """_erase in a file in use. user_version says the old pages are still there, so a crash or a busy file before the
        last line only means the next forget finishes it."""
        with contextlib.closing(self._writable(path)) as db:
            db.execute("PRAGMA temp_store=FILE")   # VACUUM's copy
            db.execute("BEGIN IMMEDIATE")
            self._erase(db, ids, by, target, now)
            db.execute("PRAGMA user_version=1")
            db.commit()
            db.execute("VACUUM")
            db.execute("PRAGMA user_version=0")
            if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                db.execute("PRAGMA user_version=1")
                raise sqlite3.OperationalError(f"{path.name} is in use: the forget goes on later")


def key(store, id):
    """An outbox row's name on the log; names of one store sort as its ids do."""
    return f"{store}:{int(id):015d}"


def _kinds(patterns):
    pats = [str(p) for p in (patterns or ("*",))]
    if "*" in pats:
        return "1", []
    return "("+" OR ".join("kind GLOB ?" if set(p) & set("*?[") else "kind=?" for p in pats)+")", pats
