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
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.storage.features as lucy_features
import lucytop.storage.message as lucy_message

ACTS = ("action.*", "draft.*", "plan.*", "chain.*", "habit.*", "service.action", "settings.changed", "selfmod.*", "pause.*",
        "initiative.*", "init.run", "stack.*", "knowledge.erased", "exec.out", "app.in", "decide", "tool.*", "handoff", "wake", "draft",
        "chain", "habit", "selfmod", "pause", "initiative", "stack", "forget", "steer", "act", "grant", "laws", "recall.*")   # a forget empties these kinds (and today's names for them) and deletes the rest
NAME = re.compile(r"bus-(\d{4})(?:-([b-z]+))?\.sqlite3")
BATCH = 500
COLUMNS = ("id", "at", "kind", "src", "dst", "cause", "conversation", "loop", "intent", "item", "rev", "prev", "confidence",
           "local_only", "body", "outbox", "topic")
FIELDS = COLUMNS[4:14]   # append()'s optional ones
CONTRACTS = "contracts"   # marks: the last id from before messages said what led to them (Beta 3 M2)
SCHEMA = ("""CREATE TABLE events(id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, src TEXT NOT NULL, dst TEXT,
  cause INTEGER, conversation TEXT, loop TEXT, intent TEXT, item TEXT, rev INTEGER, prev INTEGER, confidence REAL,
  local_only INTEGER NOT NULL DEFAULT 0, body BLOB NOT NULL, outbox TEXT UNIQUE, topic TEXT) STRICT""",   # topic: the name code publishes and listens by, when it isn't the kind
          "CREATE INDEX events_kind ON events(kind, id)",
          "CREATE INDEX events_src ON events(src, id)",
          *(f"CREATE INDEX events_{name} ON events({column}, id) WHERE {column} IS NOT NULL" for name, column in
            (("cause", "cause"), ("conv", "conversation"), ("item", "item"), ("loop", "loop"), ("dst", "dst"))),
          """CREATE TABLE refs(event INTEGER NOT NULL, target TEXT NOT NULL, role TEXT, PRIMARY KEY(event, target))
  STRICT, WITHOUT ROWID""",
          "CREATE INDEX refs_target ON refs(target)",
          "CREATE TABLE tombstones(id INTEGER PRIMARY KEY, at REAL, by TEXT, reason TEXT) STRICT",
          "CREATE TABLE relayed(store TEXT PRIMARY KEY, first INTEGER NOT NULL, last INTEGER NOT NULL) STRICT",   # storage/relay.py
          "CREATE TABLE seed(id INTEGER NOT NULL) STRICT",   # the last id before this file
          "CREATE TABLE marks(name TEXT PRIMARY KEY, id INTEGER NOT NULL) STRICT")
FTS = "CREATE VIRTUAL TABLE events_fts USING fts5(text, content='', tokenize='porter unicode61')"


Refused = lucy_message.Refused


# Lanes ------------------------------------------------------------------------------------------------------------------

def lane(topic):
    """"live", "durable", or None for a topic or kind the registry doesn't name (kept, as durable())."""
    kind = lucy_message.kind_of(str(topic))
    return kind.lane if kind else None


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
        self.data = Path(data or lucy_config.data_dir())
        self.folder = self.data/"bus"
        self.sql, self.wait = lucy_features.of(), wait

    def segments(self):
        """The files, oldest first; the last one is written."""
        try:
            found = [(m[1], m[2] or "", self.folder/n) for n in os.listdir(self.folder) if (m := NAME.fullmatch(n))]
        except FileNotFoundError:
            return []
        return [p for _, _, p in sorted(found)]

    def _make(self, path, seed=0, relayed=(), marks=((CONTRACTS, 0),)):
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
                db.executemany("INSERT INTO marks VALUES(?,?)", marks)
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
        with lucy_db.pooled(path, lambda: self._closed(path) if closed else self._writable(path)) as db:
            yield db

    def _closed(self, path):
        db = lucy_db.connect(path, "log", "immutable")
        if _current(db):
            return db
        db.close()
        with self._swapped(path) as tmp, contextlib.closing(lucy_db.plain(tmp)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
            self._contracts(db)
        return lucy_db.connect(path, "log", "immutable")

    @contextlib.contextmanager
    def _swapped(self, path):
        """A copy of a rolled file to change; it takes the file's place, read-only, when the block ends well."""
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.forget")
        try:
            shutil.copyfile(path, tmp)
            os.chmod(tmp, 0o600)
            yield tmp
            lucy_db.sync_file(tmp)
            os.chmod(tmp, 0o400)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        self.close_file(path)

    def _writable(self, path):
        db = lucy_db.connect(path, "log", "rw", self.wait)
        lucy_db.wal(db)   # a file restored from a backup comes without it
        if not _current(db):
            self._contracts(db)
        return db

    @staticmethod
    def _contracts(db):
        """Bring a file from before M2 up to date, in one transaction, or do nothing: every message gets its kind, its old
        name staying as the topic, and CONTRACTS marks where recorded causes begin. Nothing is made up for the old ones."""
        db.execute("BEGIN IMMEDIATE")
        try:
            if "topic" not in _columns(db):
                db.execute("ALTER TABLE events ADD COLUMN topic TEXT")
            db.execute(lucy_features.of().table(SCHEMA[-1].replace("TABLE", "TABLE IF NOT EXISTS")))
            db.execute("INSERT OR IGNORE INTO marks VALUES(?, MAX((SELECT id FROM seed), (SELECT COALESCE(MAX(id), 0) FROM events)))", (CONTRACTS,))
            _kinded(db)
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise

    def tidy(self):
        """Give what an old process appended under today's names its kind (the collector at start, --upgrade)."""
        with self.writing() as db:
            _kinded(db)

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
                    self._make(self.folder/new, self._last(db), db.execute("SELECT store, first, last FROM relayed").fetchall(),
                               db.execute("SELECT name, id FROM marks").fetchall())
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
        """A message on the log; its id, once it is on disk. Masked; refused over bus.message_bytes, without a src, of a kind
        or from a sender the registry doesn't know, or without the cause all but a root needs. kind may be a topic."""
        import lucytop.plane.store as lucy_store
        if not kind or not src:
            raise Refused("a message needs its kind and who sent it")
        unknown = set(fields)-set(FIELDS)
        if unknown:
            raise Refused(f"not a field of a message: {', '.join(sorted(unknown))}")
        known = lucy_message.kind_of(kind)
        if known is None:
            raise Refused(f"{kind} is not a kind of message ({lucy_message.REGISTRY})")
        if known.lane == "live":
            raise Refused(f"{kind} is live: delivered, never kept")
        lucy_message.check(kind, src)
        cause = fields.get("cause")
        if cause is None and not lucy_message.may_start(known, src):
            raise Refused(f"a {kind} needs its cause: only the owner or the world starts a chain")
        text = encode(lucy_store.mask(body), kind)
        with self.writing() as db:
            for name in ("cause", "prev"):
                if (n := fields.get(name)) is not None and not 0 < n <= self._last(db):
                    raise Refused(f"there is no message #{n} to be the {name}")
            return self.put(db, time.time() if at is None else at, kind, src, text, refs, **fields)

    def put(self, db, at, topic, src, text, refs=(), **fields):
        """insert(), with what the envelope says by itself: the kind and where it goes, the conversation of what led to it
        (else its own, m<id>), the next revision when its ask has a response already, and, when nothing recorded what led to
        it, an observe that says so. In the caller's writing() transaction."""
        kind = lucy_message.kind_of(topic)
        led = self._by_id(db, fields.get("cause"))
        if fields.get("cause") is None and not lucy_message.may_start(kind, src):
            body = json.dumps({"why": lucy_message.UNRECORDED, "topic": topic})
            fields["cause"] = self.insert(db, at, "observe", "lucytop:relay", body, dst=lucy_message.EVERYONE,
                                          conversation=fields.get("conversation") or f"m{self._last(db)+1}",
                                          **({"outbox": "cause/"+fields["outbox"]} if fields.get("outbox") else {}))
            led = self._by_id(db, fields["cause"])
        if kind is not None:
            fields.setdefault("dst", kind.to or (led["src"] if led else lucy_message.EVERYONE))
            if kind.name == "response" and led and fields.get("rev") is None:
                fields.update(self._revision(db, fields["cause"]))
            if kind.name != topic:
                fields["topic"] = topic
        if fields.get("conversation") is None:
            fields["conversation"] = led and led["conversation"] or f"m{self._last(db)+1}"
        return self.insert(db, at, kind.name if kind else topic, src, text, refs, **{k: v for k, v in fields.items() if v is not None})

    def _by_id(self, db, id):
        """{src, conversation} of a message, wherever it is; None for none, a forgotten or an unknown one."""
        if id is None:
            return None
        row = db.execute("SELECT src, conversation FROM events WHERE id=?", (id,)).fetchone()
        if row is None and id <= db.execute("SELECT id FROM seed").fetchone()[0]:
            got = self.query(since_id=id-1, until_id=id, limit=1)
            return got[0] if got else None
        return row and {"src": row[0], "conversation": row[1]}

    def _revision(self, db, ask):
        """{rev, prev} of the next response to an ask; {} for the first."""
        sql = "SELECT id, rev FROM events WHERE cause=? AND kind='response' ORDER BY id DESC LIMIT 1"
        row = db.execute(sql, (ask,)).fetchone()
        for path in reversed(self.segments()[:-1]) if row is None else ():
            with self._open(path) as old:
                if row or old.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0] < ask:
                    break
                row = old.execute(sql, (ask,)).fetchone()
        return {"rev": (row[1] or 1)+1, "prev": row[0]} if row else {}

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
            got["body"], got["topic"] = json.loads(got["body"]), got["topic"] or got["kind"]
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

    def at(self, store, id, db=None):
        """The log's id of a store's outbox row, or None."""
        sql, args = "SELECT id FROM events WHERE outbox=?", (key(store, id),)
        row = db.execute(sql, args).fetchone() if db is not None else None
        for path in reversed(self.segments()[:-1] if db is not None else self.segments()):
            if row:
                break
            with self._open(path) as old:
                row = old.execute(sql, args).fetchone()
                if not old.execute("SELECT 1 FROM relayed WHERE store=?", (store,)).fetchone():
                    break
        return row[0] if row else None

    def unrecorded(self):
        """How many messages since CONTRACTS were kept without anybody having recorded what led to them."""
        files, n, since = self.segments(), 0, None
        for path in reversed(files):
            with self._open(path) as db:
                if since is None:
                    since = (db.execute("SELECT id FROM marks WHERE name=?", (CONTRACTS,)).fetchone() or (0,))[0]
                n += db.execute("SELECT COUNT(*) FROM events WHERE id>? AND kind='observe' AND src='lucytop:relay'", (since,)).fetchone()[0]
                if db.execute("SELECT id FROM seed").fetchone()[0] <= since:
                    break
        return n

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
                with self._swapped(path) as tmp:
                    self.clean(tmp, gone, by, target, now)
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

    def holding(self, ids, needles):
        """Those of some messages that hold one of needles (what a forget of them would take with it)."""
        out, ids = [], sorted(i for i in set(ids) if i)
        for path in self.segments() if ids and needles else ():
            with self._open(path) as db:
                for i in range(0, len(ids), 500):
                    batch = ids[i:i+500]
                    out += [r[0] for r in db.execute(f"SELECT id, {self.sql.text()} FROM events WHERE id IN ({','.join('?'*len(batch))})", batch)
                            if any(n in r[1] or json.dumps(n, ensure_ascii=False)[1:-1] in r[1] for n in needles)]
        return out

    def _formed(self, db, gone):
        """And the ideas, or their new words, that came of what goes (knowledge/erase.py plan lists them)."""
        new = set(gone)
        for id, cause in db.execute(f"SELECT id, cause FROM events WHERE cause IS NOT NULL AND (kind='idea.form' OR (kind='idea.revise' AND "
                                    f"json_extract({self.sql.text()}, '$.claim') IS NOT NULL)) ORDER BY id"):
            if cause in new:
                new.add(id)
        return new

    @staticmethod
    def _held(db, ids):
        return [i for i in sorted(ids) if db.execute("SELECT 1 FROM events WHERE id=? AND id NOT IN (SELECT id FROM tombstones)", (i,)).fetchone()]

    def _erase(self, db, ids, by, target, now):
        for id in self._held(db, ids):
            kind, body = db.execute(f"SELECT kind, {self.sql.text()} FROM events WHERE id=?", (id,)).fetchone()
            topic = db.execute("SELECT topic FROM events WHERE id=?", (id,)).fetchone()[0] if "topic" in _columns(db) else None   # an old backup has none
            if said := words(json.loads(body)):
                db.execute("INSERT INTO events_fts(events_fts, rowid, text) VALUES('delete', ?, ?)", (id, said))
            db.execute("DELETE FROM refs WHERE event=?", (id,))
            if any(fnmatch.fnmatchcase(name, p) for name in (kind, topic or kind) for p in ACTS):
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
    """A filter on the kind or the topic: say and stream.owner both find the owner's lines."""
    pats = [str(p) for p in (patterns or ("*",))]
    if "*" in pats:
        return "1", []
    return "("+" OR ".join(f"{c} {'GLOB' if set(p) & set('*?[') else '='} ?" for p in pats for c in ("kind", "topic"))+")", [p for p in pats for _ in range(2)]


def _columns(db):
    return {r[1] for r in db.execute("SELECT * FROM pragma_table_info('events')")}


def _current(db):
    return "topic" in _columns(db) and db.execute("SELECT 1 FROM sqlite_master WHERE name='marks'").fetchone() is not None


def _kinded(db):
    for (name,) in db.execute("SELECT DISTINCT kind FROM events WHERE topic IS NULL").fetchall():
        kind = lucy_message.kind_of(name)
        if kind is not None and kind.name != name:
            db.execute("UPDATE events SET kind=?, topic=? WHERE kind=? AND topic IS NULL", (kind.name, name, name))
