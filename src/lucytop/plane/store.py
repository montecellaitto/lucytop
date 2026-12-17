"""The shared state store (state.sqlite3): latest readings, demand, heartbeats and the later-stage tables."""
import fnmatch
import hashlib
import json
import os
import socket
import sqlite3
import stat
import sys
import time
from contextlib import closing, contextmanager, nullcontext
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.storage.log as lucy_log
import lucytop.storage.message as lucy_message
import lucytop.core.secrets as lucy_secrets
from lucytop.lazy.baseline import private

SCHEMA_VERSION = 4   # 2: plan 29 (one migration, _migrate): legacy knowledge tables out, memories redefined; 3: llm_calls token columns;
# 4: doc 51 step 2: memories.confidence and memories.valid_to (NULL on old rows: read as the prior of their sources)

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS hosts(id TEXT PRIMARY KEY, name TEXT, kind TEXT, platform TEXT, last_seen REAL);
CREATE TABLE IF NOT EXISTS latest(host TEXT, job TEXT, collected_at REAL, expires_at REAL, rows TEXT, extra TEXT,
  error TEXT, source TEXT, PRIMARY KEY(host,job));
CREATE TABLE IF NOT EXISTS history(host TEXT, job TEXT, at REAL, hash TEXT, rows TEXT, extra TEXT);
CREATE TABLE IF NOT EXISTS changes(host TEXT, job TEXT, at REAL, kind TEXT, label TEXT, before TEXT, after TEXT);
CREATE TABLE IF NOT EXISTS metrics(host TEXT, job TEXT, label TEXT, minute INTEGER, min REAL, avg REAL, max REAL);
CREATE TABLE IF NOT EXISTS demand(reader TEXT, host TEXT, job TEXT, until REAL, PRIMARY KEY(reader,host,job));
CREATE TABLE IF NOT EXISTS heartbeat(host TEXT, scope TEXT, pid INTEGER, at REAL, PRIMARY KEY(host,scope));
CREATE TABLE IF NOT EXISTS cursors(client TEXT, host TEXT, last_change REAL, PRIMARY KEY(client,host));
CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY, at REAL, host TEXT, source TEXT, kind TEXT, episode TEXT,
  text TEXT, refs TEXT);
CREATE TABLE IF NOT EXISTS episodes(id TEXT PRIMARY KEY, started REAL, ended REAL, host TEXT, source TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS memories(id TEXT PRIMARY KEY, text TEXT NOT NULL, form TEXT, hard INTEGER, pinned INTEGER,
  explicit INTEGER, strength REAL, half_life REAL, uses INTEGER, successes INTEGER, failures INTEGER, maturity TEXT,
  status TEXT, supersedes TEXT, sources TEXT, created REAL, last_used REAL, history TEXT, hints TEXT, confidence REAL,
  valid_to REAL);
CREATE TABLE IF NOT EXISTS lineage(item TEXT NOT NULL, source TEXT NOT NULL, at REAL, PRIMARY KEY(item, source));
CREATE INDEX IF NOT EXISTS lineage_source ON lineage(source);
CREATE TABLE IF NOT EXISTS memory_links(src TEXT, dst TEXT, kind TEXT, weight REAL, at REAL, roles TEXT);
CREATE TABLE IF NOT EXISTS memory_asks(id TEXT PRIMARY KEY, at REAL, text TEXT, voice TEXT, state TEXT, expires REAL);
CREATE TABLE IF NOT EXISTS versions(kind TEXT, version TEXT, created REAL, body TEXT, active INTEGER, metrics TEXT);
CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, name TEXT, state TEXT, created REAL, started REAL, ended REAL,
  input TEXT, output TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS llm_calls(id INTEGER PRIMARY KEY, at REAL, role TEXT, provider TEXT, model TEXT, ms REAL,
  in_bytes INTEGER, out_bytes INTEGER, outcome TEXT, task TEXT, tokens_in INTEGER, tokens_out INTEGER, tokens_cache_read INTEGER);
CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY, kind TEXT, ref TEXT, host TEXT, at REAL, text TEXT, meta TEXT);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, at REAL, topic TEXT, source TEXT, payload TEXT, envelope TEXT);
CREATE TABLE IF NOT EXISTS actions(id INTEGER PRIMARY KEY, kind TEXT, title TEXT, risk TEXT, source TEXT, payload TEXT,
  args_hash TEXT, target_base TEXT, created REAL, expires REAL, state TEXT, decided_at REAL, decided_by TEXT,
  result_ref TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS task_results(task TEXT, run TEXT, at REAL, body TEXT, PRIMARY KEY(task, run));
CREATE INDEX IF NOT EXISTS events_item ON events(json_extract(envelope, '$.item')) WHERE envelope IS NOT NULL;
CREATE INDEX IF NOT EXISTS history_host_job_at ON history(host,job,at);
CREATE INDEX IF NOT EXISTS changes_host_at ON changes(host,at);
CREATE INDEX IF NOT EXISTS journal_at ON journal(at);
CREATE INDEX IF NOT EXISTS actions_state_created ON actions(state, created);
CREATE INDEX IF NOT EXISTS tasks_state_created ON tasks(state, created);
CREATE INDEX IF NOT EXISTS memories_status ON memories(status);
CREATE INDEX IF NOT EXISTS memory_links_src ON memory_links(src);
CREATE INDEX IF NOT EXISTS memory_links_dst ON memory_links(dst);
"""
SCHEMA_NAMES = tuple(sorted({line.split("EXISTS ", 1)[1].split("(", 1)[0].split()[0] for line in SCHEMA.splitlines()
                             if line.startswith("CREATE")}))
CLOSED = "state NOT IN ('proposed','approved','running')"   # actions an owner no longer waits on (plane/actions.py OPEN)
LINK_ENDS_GONE = ("NOT EXISTS (SELECT 1 FROM memories m WHERE m.id=memory_links.src AND m.status='active') AND "
                  "NOT EXISTS (SELECT 1 FROM memories m WHERE m.id=memory_links.dst AND m.status='active')")   # no active end
RUNS_CLOSED = "state IN ('done','failed','cancelled','skipped')"   # task runs that are over (plane/tasks.py)
NEWEST_RESULT = "SELECT MAX(rowid) FROM task_results GROUP BY task"   # each task's latest result: never pruned or evicted


class ExitRows(list):
    """Rows of the exit_log job plus the exits already seen (so a restart does not repeat them)."""
    def __init__(self, rows=()):
        super().__init__(rows)
        self.exit_seen = {}


class Records(list):
    """Display rows ((label, value) tuples) plus structured `.records` (JSON: a list of lists or a dict of strings)
    for readers that need the data behind them (process, socket and service tables). Stored in `latest.extra`,
    masked like the rows. History and changes see only the rows: a reading whose records alone differ writes no
    history row and no change rows."""
    def __init__(self, rows=(), records=None):
        super().__init__(rows)
        self.records = [] if records is None else records


class Reading(NamedTuple):
    job: str
    rows: list
    collected_at: float
    expires_at: float
    error: str | None
    source: str


def path():
    return lucy_config.data_dir()/"state.sqlite3"


def local_host():
    return socket.gethostname()


def _current(db):
    try:
        row = db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return False
        raise
    if row is None or row[0] != str(SCHEMA_VERSION):
        return False
    # a table or index added to SCHEMA later (no column changed, so no version bump) is created on the next open
    found = db.execute(f"SELECT COUNT(*) FROM sqlite_master WHERE name IN ({','.join('?'*len(SCHEMA_NAMES))})",
                       SCHEMA_NAMES).fetchone()[0]
    return found >= len(SCHEMA_NAMES)


LEGACY = ("chunks", "vectors", "knowledge_fts")   # moved to knowledge.sqlite3 (plan 29); dropped here only when empty


def _migrate(db):
    """Bring the file to SCHEMA_VERSION in ONE write transaction (BEGIN IMMEDIATE first, so concurrent openers queue on
    the lock): the table list and the version are read inside it, the one migration to 2 (plan 29 correction 5) runs only
    from version 1, SCHEMA is created and the version written before COMMIT. An opener that finds the work done by
    another just commits. Version 1 -> 2: the legacy chunks, vectors and knowledge_fts tables are dropped when empty
    (kept otherwise); memories is dropped and recreated by SCHEMA when empty, renamed memories_v1 when it holds rows."""
    db.execute("BEGIN IMMEDIATE")
    try:
        if not _current(db):
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            row = db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone() if "meta" in names else None
            if row is not None and row[0] == "1":
                for table in LEGACY:
                    if table in names and not db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                        db.execute(f"DROP TABLE {table}")
                if "memories" in names and "text" not in {r[1] for r in db.execute("SELECT * FROM pragma_table_info('memories')")}:
                    if db.execute("SELECT 1 FROM memories LIMIT 1").fetchone():
                        db.execute("ALTER TABLE memories RENAME TO memories_v1")
                    else:
                        db.execute("DROP TABLE memories")
            if "events" in names and "envelope" not in {r[1] for r in db.execute("SELECT * FROM pragma_table_info('events')")}:
                db.execute("ALTER TABLE events ADD COLUMN envelope TEXT")   # Beta 3 M2 (storage/message.py); NULL from code before it
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            have = {r[1] for r in db.execute("SELECT * FROM pragma_table_info('llm_calls')")}   # version 3: token columns (NULL on old rows)
            for column in ("tokens_in", "tokens_out", "tokens_cache_read"):
                if column not in have:
                    db.execute(f"ALTER TABLE llm_calls ADD COLUMN {column} INTEGER")
            have = {r[1] for r in db.execute("SELECT * FROM pragma_table_info('memories')")}   # version 4 (doc 51 step 2)
            for column in ("confidence", "valid_to"):
                if column not in have:
                    db.execute(f"ALTER TABLE memories ADD COLUMN {column} REAL")
            db.execute("INSERT OR REPLACE INTO meta VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def _open(file):
    db = lucy_db.connect(file, "state", timeout=lucy_config.get("collector.busy_timeout_ms")/1000)
    try:
        db.row_factory = sqlite3.Row
        if not _current(db):  # readers must not take the write lock just to open
            _migrate(db)
        return db
    except BaseException:
        db.close()
        raise


def private_dir(root):
    """True when the folder is ours alone: a real directory (not a symlink), owned by this uid, no group/other bits."""
    try:
        st = os.lstat(root)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077


def open_db(file=None, create=True):
    """A store connection the caller closes. Each helper commits its own work, so it holds no transaction between calls.
    create=False never makes the data folder (the journal writer, for a folder that has since gone): FileNotFoundError."""
    file = file or path()
    root = file.parent
    if create:
        lucy_config.private_folder(root)
    elif not root.is_dir():
        raise FileNotFoundError(str(root))
    if not private_dir(root) or file.is_symlink():
        raise PermissionError("Expected private LucyTop data directory")
    private(file)
    try:
        db = _open(file)
    except sqlite3.DatabaseError as exc:
        if isinstance(exc, sqlite3.OperationalError) and "not a database" not in str(exc) and "malformed" not in str(exc):
            raise
        # Keep the damaged file for inspection and start a fresh store.
        file.rename(file.with_name(f"{file.name}.corrupt-{int(time.time())}"))
        for ext in ("-wal", "-shm"):
            file.with_name(file.name+ext).unlink(missing_ok=True)
        private(file)
        db = _open(file)
    return db


@contextmanager
def connect():
    """This thread's store connection, for short operations: never run jobs inside, never keep it past the block."""
    file = path()  # fixed once: HOME may change while the connection is open
    with lucy_db.pooled(file, lambda: open_db(file)) as db:
        yield db
    private(file)


def _classes():
    import lucytop.jobs.apps as lucy_apps
    import lucytop.jobs.metrics as lucy_metrics
    return {"WorkloadRows": lucy_metrics.WorkloadRows, "Inventory": lucy_apps.Inventory, "ExitRows": ExitRows, "Records": Records}


_ATTRS = ("usage", "apps", "partial", "procs", "exit_seen", "records")


def _pack_seen(seen):
    """exit_seen has (label, code) keys; JSON needs string keys."""
    return {json.dumps(list(k)) if isinstance(k, tuple) else k: v for k, v in seen.items()}


def _unpack_seen(seen):
    out = {}
    for k, v in seen.items():
        try:
            label, code = json.loads(k)
            out[label, code] = v
        except (ValueError, TypeError):
            out[k] = v
    return out


def encode(rows):
    name = type(rows).__name__
    extra = None
    if name in ("WorkloadRows", "Inventory", "ExitRows", "Records"):
        attrs = {a: getattr(rows, a) for a in _ATTRS if hasattr(rows, a)}
        if "exit_seen" in attrs:
            attrs["exit_seen"] = _pack_seen(attrs["exit_seen"])
        extra = json.dumps({"cls": name, **attrs}, default=str)
    return json.dumps(list(rows), default=str), extra


def decode(rows_json, extra_json):
    rows = json.loads(rows_json)
    if not extra_json:
        return rows
    extra = json.loads(extra_json)
    extra.pop("keys", None)  # a history row's key-scheme marker
    if "cls" not in extra:
        return rows
    cls = _classes()[extra.pop("cls")]
    out = cls() if cls.__name__ == "WorkloadRows" else cls(rows)
    if cls.__name__ == "WorkloadRows":
        out.extend(rows)
    for key, value in extra.items():
        if key == "exit_seen":
            value = _unpack_seen(value)
        setattr(out, key, value)
    return out


@lru_cache(maxsize=32768)
def _clean(text):
    """Jobs repeat most strings every run (paths, labels), so each distinct one is masked once."""
    return lucy_secrets.clean(text)


def mask(value):
    if isinstance(value, str):
        return _clean(value)
    if isinstance(value, (list, tuple)):
        return [mask(v) for v in value]
    if isinstance(value, dict):
        return {k: mask(v) for k, v in value.items()}
    return value


def mask_text(text):
    """Mask multi-line text line by line, keeping its line breaks. Returns (masked, redacted): redacted is True
    when a secret rule changed something (a tab or control character turning into a space does not count)."""
    out, hit = [], False
    for line in text.split("\n"):
        pieces = []
        for piece in line.split("\t"):  # tabs are kept too
            plain = "".join(ch if ch.isprintable() else " " for ch in piece)
            clean = _clean(piece)
            hit = hit or clean != plain
            pieces.append(clean)
        out.append("\t".join(pieces))
    return "\n".join(out), hit


def mask_lines(value):
    """mask() that keeps line breaks (and tabs): every string through mask_text, the same rules per line."""
    if isinstance(value, str):
        return mask_text(value)[0]
    if isinstance(value, (list, tuple)):
        return [mask_lines(v) for v in value]
    if isinstance(value, dict):
        return {k: mask_lines(v) for k, v in value.items()}
    return value


def row_key(row):
    """A row's identity across readings: its label, or the first two cells of a wider row."""
    row = list(row)
    return str(row[0]) if len(row) <= 2 else " · ".join(str(c) for c in row[:2])


def row_keys(rows):
    """row_key per row; a key repeated within one reading gets #2, #3, ... in order."""
    seen, out = {}, []
    for row in rows:
        key = row_key(row)
        seen[key] = seen.get(key, 0)+1
        out.append(key if seen[key] == 1 else f"{key}#{seen[key]}")
    return out


def row_value(row):
    """The value text of a row: everything after its key cells."""
    row = list(row)
    rest = row[1:] if len(row) <= 2 else row[2:]
    return " · ".join(str(c) for c in rest)


KEY_SCHEME = 2  # history rows keyed by identity (label · value for repeated labels, volatile values left out)
FIELD_SEP = " · "


def _rules(job):
    """history.volatile for a job as (whole, fields): label patterns whose value is ignored, and (label, field) patterns
    for " · " fields of a value."""
    whole, fields = [], []
    for rule in ((lucy_config.get("history.volatile") or {}).get(job) or []):
        label, sep, field = str(rule).partition("|")
        (fields.append((label.strip(), field.strip())) if sep else whole.append(label.strip()))
    return whole, fields


def stable_value(rules, label, value):
    """The part of a row's value that counts for history: volatile values and fields left out."""
    whole, fields = rules
    if any(fnmatch.fnmatchcase(label, p) for p in whole):
        return ""
    drop = [f for p, f in fields if fnmatch.fnmatchcase(label, p)]
    if not drop:
        return value
    return FIELD_SEP.join(part for part in value.split(FIELD_SEP) if not any(fnmatch.fnmatchcase(part, f) for f in drop))


def _identity(readings, rules):
    """{key: (stable value, value)} per reading. A label that repeats (in either reading) is keyed by label · value, so a
    row inserted mid-list is one change, not a shift of every later #N; exact duplicates get #2, #3."""
    counts = [{} for _ in readings]
    for seen, rows in zip(counts, readings):
        for row in rows:
            seen[row_key(row)] = seen.get(row_key(row), 0)+1
    repeated = {k for seen in counts for k, n in seen.items() if n > 1}
    out = []
    for rows in readings:
        keyed = {}
        for row in rows:
            label, value = row_key(row), row_value(row)
            stable = stable_value(rules, label, value)
            key = f"{label}{FIELD_SEP}{stable}" if label in repeated else label
            n, unique = 2, key
            while unique in keyed:
                unique, n = f"{key}#{n}", n+1
            keyed[unique] = (stable, value)
        out.append(keyed)
    return out


def _diff(before, after, cap, rules=((), ())):
    """Row-level changes between two masked readings as (kind, label, before, after), capped with one summary row.
    A changed row holds its stable values (volatile fields left out); added and removed rows hold the whole value."""
    old, new = _identity([before, after], rules)
    out = [("added", k, None, v[1]) if k not in old else ("changed", k, old[k][0], v[0]) for k, v in new.items()
           if k not in old or old[k][0] != v[0]]
    out += [("removed", k, v[1], None) for k, v in old.items() if k not in new]
    if len(out) > cap:
        out = out[:cap]+[("changed", "…", None, f"{len(out)-cap} more")]
    return out


def _history(db, host, job, now, rows, rows_json, extra_json, source):
    """Record a state reading in history and its row changes when it differs from the last one. Inside the caller's
    transaction. Returns the number of change rows written. The hash covers the stable values only (history.volatile),
    so a reading whose gauges alone moved writes nothing. A job's first reading (no history row yet) and a last row
    from an older key scheme (no "keys" marker: ordinal #N keys, whole JSON values) are not diffed: this reading
    becomes a silent baseline with no change rows."""
    rules = _rules(job)
    digest = hashlib.sha256(json.dumps([[row_key(r), stable_value(rules, row_key(r), row_value(r))] for r in rows]).encode()).hexdigest()
    last = db.execute("SELECT hash, rowid, extra FROM history WHERE host=? AND job=? ORDER BY at DESC, rowid DESC LIMIT 1",
                      (host, job)).fetchone()
    if last is not None and last[0] == digest:
        return 0
    extra = json.loads(extra_json) if extra_json else {}
    newest = db.execute("INSERT INTO history VALUES(?,?,?,?,?,?)",
                        (host, job, now, digest, rows_json, json.dumps({**extra, "keys": KEY_SCHEME}))).lastrowid
    if last is None or json.loads(last[2] or "{}").get("keys") != KEY_SCHEME:
        _latest_only(db, host, job, newest)
        publish(db, f"state.changed.{job}", source, {"count": 0, "baseline": True}, commit=False)
        return 0
    before = json.loads(db.execute("SELECT rows FROM history WHERE rowid=?", (last[1],)).fetchone()[0])
    changes = _diff(before, rows, int(lucy_config.get("history.max_changes_per_write")), rules)
    _latest_only(db, host, job, newest)
    db.executemany("INSERT INTO changes VALUES(?,?,?,?,?,?,?)", [(host, job, now, *c) for c in changes])
    # Every history row gets an event, even when only the order changed (count 0).
    publish(db, f"state.changed.{job}", source, {"count": len(changes)}, commit=False)
    return len(changes)


def _latest_only(db, host, job, newest):
    """history.latest_only jobs keep only their newest history row (the next diff's baseline, with its key-scheme
    marker); their changes rows keep the timeline. Runs after the diff, in the same transaction."""
    if job in (lucy_config.get("history.latest_only") or []):
        db.execute("DELETE FROM history WHERE host=? AND job=? AND rowid<>?", (host, job, newest))


def write(db, host, job, rows, interval, error=None, source="collector", kind=None):
    """Store the latest reading. kind "state" also keeps history and row changes (not for an error or the
    "No visible entries" placeholder); "metric" and None keep only latest. Returns the change rows written."""
    rows_json, extra_json = encode(rows)
    masked = mask(json.loads(rows_json))
    rows_json = json.dumps(masked)
    if extra_json:
        extra_json = json.dumps(mask(json.loads(extra_json)))
    now = time.time()
    with db:
        db.execute("INSERT OR REPLACE INTO latest VALUES(?,?,?,?,?,?,?,?)",
                   (host, job, now, now+interval, rows_json, extra_json, None if error is None else lucy_secrets.clean(error), source))
        if kind != "state" or error is not None or masked == [[job, "No visible entries"]]:
            return 0
        if type(rows).__name__ == "Records":
            extra_json = json.dumps({"cls": "Records"})  # history keeps the display rows only; latest keeps the records
        return _history(db, host, job, now, masked, rows_json, extra_json, source)


def joined(parts):
    """Rows of several readings as one list (a panel's jobs). Their .records are kept on a Records: lists joined, dicts
    merged. Without any records the result is a plain list."""
    rows = [row for part in parts for row in part]
    found = [p.records for p in parts if hasattr(p, "records")]
    if not found:
        return rows
    if all(isinstance(r, dict) for r in found):
        merged = {}
        for r in found:
            merged.update(r)
    else:
        merged = [x for r in found if isinstance(r, list) for x in r]
    return Records(rows, merged)


MB = 1024*1024
NEWEST = "SELECT MAX(rowid) FROM history GROUP BY host, job"   # each job's diff baseline: never thinned or evicted
TIERS = {   # evictable tiers: table, the rows that belong to the tier, oldest first. Never latest, heartbeat, demand,
            # cursors, an active version, an open episode or a job's newest history row.
    "history": ("history", f"rowid NOT IN ({NEWEST})", "at, rowid"),
    "metrics.minute": ("metrics", "minute>=?", "minute, rowid"),   # by the fold cuts (_cuts): minute, then hourly rows
    "metrics.hourly": ("metrics", "minute<? AND minute>=?", "minute, rowid"),
    "metrics.daily": ("metrics", "minute<?", "minute, rowid"),
    "events": ("events", "id<=? AND id<(SELECT MAX(id) FROM events)", "id"),   # by _passed: what the log has; the newest keeps the ids counting
    "changes": ("changes", "1", "at, rowid"),
    "versions": ("versions", "COALESCE(active,0)=0", "rowid"),
    "journal": ("journal", "1", "id"),
    "episodes": ("episodes", "ended IS NOT NULL", "ended, rowid"),
    "llm_calls": ("llm_calls", "1", "id"),
    "actions": ("actions", CLOSED, "created, id"),   # never an open (proposed, approved, running) action
    "tasks": ("tasks", RUNS_CLOSED, "created, rowid"),   # never a queued, running or waiting run
    "task_results": ("task_results", f"rowid NOT IN ({NEWEST_RESULT})", "at, rowid"),
    "memory_asks": ("memory_asks", "state!='open'", "at, rowid"),   # never an open ask
    "memory_links": ("memory_links", LINK_ENDS_GONE, "at, rowid"),   # only links with no active end
}   # memories rows are never evicted: dreaming archives them and memory.max_rows compacts archived history (_retain)


def _num(key):
    return float(lucy_config.get(key))


def _get_meta(db, key):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    try:
        return json.loads(row[0]) if row else None
    except (TypeError, ValueError):
        return None


def _set_meta(db, key, value):
    with db:
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(value)))


def used_bytes(db):
    """The store's used size: (page_count - freelist_count) * page_size. Freed pages are reused, so this, not the file
    size, is what the budget holds under max_mb. Three pragmas: cheap enough for the collector's step."""
    return (db.execute("PRAGMA page_count").fetchone()[0]-db.execute("PRAGMA freelist_count").fetchone()[0]) \
        * db.execute("PRAGMA page_size").fetchone()[0]


def table_sizes(db, names=None):
    """{table: bytes} of each table with its indexes, through the dbstat virtual table (a walk of those b-trees); None
    when this SQLite has no dbstat (then per-table soft maxes are not checked and Control shows row counts)."""
    owner = {r[0]: r[1] for r in db.execute("SELECT name, tbl_name FROM sqlite_master WHERE type IN ('table','index')")}
    trees = [n for n, t in owner.items() if names is None or t in names]
    if not trees:
        return {}
    try:
        found = db.execute(f"SELECT name, SUM(pgsize) FROM dbstat WHERE name IN ({','.join('?'*len(trees))}) GROUP BY name",
                           trees).fetchall()
    except sqlite3.OperationalError:
        return None
    out = {}
    for name, size in found:
        out[owner[name]] = out.get(owner[name], 0)+size
    return out


def is_full(db):
    """True while the store is over max_mb with nothing left to evict: the collector writes latest only."""
    return bool(_get_meta(db, "store.full"))


def budget(db):
    """The budget as Control shows it: used and max bytes, full, the last pass and the last eviction (meta)."""
    return {"used": used_bytes(db), "max": int(_num("store.max_mb")*MB), "full": is_full(db),
            "last": _get_meta(db, "store.pass"), "evicted": _get_meta(db, "store.evicted")}


class _Pass:
    """One retention pass: bounded batches, each its own transaction, until store.pass_seconds is spent. Every step runs
    at least one batch, so each pass makes progress on every step even when an earlier one used the time."""
    def __init__(self, db):
        self.db, self.batch = db, max(1, int(_num("store.evict_batch")))
        self.deadline = time.monotonic()+_num("store.pass_seconds")

    def late(self):
        return time.monotonic() >= self.deadline

    def delete(self, table, where, args=(), order="rowid", stop=None):
        """Delete rows of table matching where, oldest (order) first, one batch per transaction, until none are left,
        the pass is out of time, or stop(rows deleted so far) says enough. Returns (rows deleted, True when none are left)."""
        total = 0
        while True:
            with self.db:
                n = self.db.execute(f"DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE {where} ORDER BY {order} "
                                    "LIMIT ?)", (*args, self.batch)).rowcount
            total += n
            if n < self.batch:
                return total, True
            if self.late() or (stop is not None and stop(total)):
                return total, False


def _thin(p, lo, hi, bucket):
    """History rows with lo <= at < hi keep one per job per bucket seconds (the bucket's newest) and each job's newest."""
    if hi <= lo:
        return 0
    keep = "SELECT MAX(rowid) FROM history WHERE at>=? AND at<? GROUP BY host, job, CAST(at/? AS INTEGER)"
    return p.delete("history", f"at>=? AND at<? AND rowid NOT IN ({keep}) AND rowid NOT IN ({NEWEST})", (lo, hi, lo, hi, bucket))[0]


def _fold(p, lo, hi, size, window):
    """Fold metrics rows with lo <= minute < hi into one row per (host, job, label, size-minute bucket): min of mins,
    max of maxes, plain mean of the avgs (the table has no sample count, so each folded row weighs the same). Starts at
    the oldest unfolded row (a minute not on a bucket boundary, or two rows in one bucket); one window per transaction.
    A lone row on a boundary is already its bucket's fold, so a second pass rewrites nothing. Returns rows removed."""
    total = 0
    while True:
        first = p.db.execute(f"SELECT MIN(minute) FROM metrics WHERE minute>=? AND minute<? AND minute%{size}<>0", (lo, hi)).fetchone()[0]
        if first is None:
            first = p.db.execute(f"SELECT MIN(b) FROM (SELECT minute/{size} AS b FROM metrics WHERE minute>=? AND minute<? "
                                 f"GROUP BY host, job, label, b HAVING COUNT(*)>1)", (lo, hi)).fetchone()[0]
            if first is None:
                return total
            first *= size
        start = first//size*size
        end = min(hi, start+window)
        with p.db:
            top = p.db.execute("SELECT COALESCE(MAX(rowid),0) FROM metrics").fetchone()[0]
            p.db.execute(f"INSERT INTO metrics SELECT host, job, label, minute/{size}*{size}, MIN(min), AVG(avg), MAX(max) FROM metrics "
                         f"WHERE minute>=? AND minute<? GROUP BY host, job, label, minute/{size}", (start, end))
            added = p.db.execute("SELECT COUNT(*) FROM metrics WHERE rowid>?", (top,)).fetchone()[0]
            total += p.db.execute("DELETE FROM metrics WHERE minute>=? AND minute<? AND rowid<=?", (start, end, top)).rowcount-added
        if end >= hi or p.late():
            return total


def _cuts(now):
    full = now-_num("history.full_hours")*3600
    day = now-_num("history.days")*86400
    hour = max(day, min(full, now-_num("history.hourly_days")*86400))
    full = max(full, hour)
    m_day = int(now//60)-int(_num("history.metrics_daily_days")*1440)
    m_hourly = int((now-_num("history.metrics_hourly_days")*86400)//86400)*1440   # whole days fold
    m_minute = int((now-_num("history.metrics_minute_days")*86400)//3600)*60       # whole hours fold
    m_minute = max(m_minute, m_hourly)
    return full, hour, day, m_minute, m_hourly, m_day


def _passed(db):
    """The newest event that may go: everything up to it is on the log (storage/relay.py). None may while the log can't be
    written."""
    import lucytop.storage.relay as lucy_relay
    try:
        return lucy_relay.drain(db, whole=True)
    except (sqlite3.Error, OSError) as exc:
        print(f"the log can't be written, so no event is dropped: {mask(str(exc))}", file=sys.stderr, flush=True)
        return 0


def _retain(p, now, passed):
    """Time-based retention: thin and drop history, fold and drop metrics, drop old changes, events, expired demand and
    heartbeat rows, versions past versions_keep per kind (never the active one), journal entries and ended episodes
    older than journal.days, llm_calls older than llm.usage_days (skipped while that key is missing), and closed actions
    created before actions.retention_days, closed task runs created before tasks.run_days and task results older than
    tasks.result_days (each task's newest result always kept); closed or expired memory asks older than memory.asks_days,
    memory links with no active end older than memory.links_days, and past memory.max_rows the history (never the row)
    of the oldest archived memories."""
    full, hour, day, m_minute, m_hourly, m_day = _cuts(now)
    gone = dict.fromkeys(("history", "changes", "metrics", "events", "versions", "expired", "journal", "episodes", "llm_calls", "actions", "tasks", "task_results", "memory_asks", "memory_links", "memory_history"), 0)
    gone["history"] += _thin(p, hour, full, 3600)
    gone["history"] += _thin(p, day, hour, 86400)
    gone["history"] += p.delete("history", f"at<? AND rowid NOT IN ({NEWEST})", (day,), "at, rowid")[0]
    gone["changes"] += p.delete("changes", "at<?", (now-_num("history.changes_days")*86400,), "at, rowid")[0]
    gone["metrics"] += _fold(p, m_day, m_minute, 60, 1440)
    gone["metrics"] += _fold(p, m_day, m_hourly, 1440, 30*1440)
    gone["metrics"] += p.delete("metrics", "minute<?", (m_day,), "minute, rowid")[0]
    events = TIERS["events"][1]
    gone["events"] += p.delete("events", events+" AND at<?", (passed, now-_num("history.events_days")*86400), "id")[0]
    gone["events"] += p.delete("events", events+" AND id<=(SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?)",
                               (passed, int(_num("history.events_keep"))), "id")[0]
    expired = now-_num("history.expired_hours")*3600
    gone["expired"] += p.delete("demand", "until<?", (expired,))[0]+p.delete("heartbeat", "at<?", (expired,))[0]
    keep = "SELECT rowid FROM versions v WHERE v.kind=versions.kind ORDER BY rowid DESC LIMIT ?"
    gone["versions"] += p.delete("versions", f"COALESCE(active,0)=0 AND rowid NOT IN ({keep})", (int(_num("history.versions_keep")),))[0]
    cut = now-_num("journal.days")*86400
    gone["journal"] += p.delete("journal", "at<?", (cut,), "id")[0]
    gone["episodes"] += p.delete("episodes", "ended IS NOT NULL AND ended<?", (cut,), "ended, rowid")[0]
    try:
        usage = _num("llm.usage_days")
    except KeyError:
        usage = None
    if usage is not None:
        gone["llm_calls"] += p.delete("llm_calls", "at<?", (now-usage*86400,), "id")[0]
    gone["actions"] += p.delete("actions", f"{CLOSED} AND created<?", (now-_num("actions.retention_days")*86400,), "created, id")[0]
    gone["tasks"] += p.delete("tasks", f"{RUNS_CLOSED} AND created<?", (now-_num("tasks.run_days")*86400,), "created, rowid")[0]
    gone["task_results"] += p.delete("task_results", f"at<? AND rowid NOT IN ({NEWEST_RESULT})",
                                     (now-_num("tasks.result_days")*86400,), "at, rowid")[0]
    gone["memory_asks"] += p.delete("memory_asks", "(state!='open' OR expires<?) AND at<?",
                                    (now, now-_num("memory.asks_days")*86400), "at, rowid")[0]
    gone["memory_links"] += p.delete("memory_links", f"{LINK_ENDS_GONE} AND at<?", (now-_num("memory.links_days")*86400,),
                                     "at, rowid")[0]
    over = _count(p.db, "memories")-int(_num("memory.max_rows"))
    if over > 0:   # never a memory row: the history of the oldest archived ones is compacted
        with p.db:
            gone["memory_history"] += p.db.execute(
                "UPDATE memories SET history=NULL WHERE rowid IN (SELECT rowid FROM memories WHERE status!='active' AND "
                "history IS NOT NULL ORDER BY COALESCE(last_used, created), rowid LIMIT ?)", (over,)).rowcount
    return gone


def _count(db, table):
    return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _evict(p, now, tiers, size, target, evicted, passed):
    """Evict tiers in order (lowest priority first, oldest rows first) until size(rows evicted so far) <= target or the
    pass is out of time. Returns True when it got under the target."""
    _, _, _, m_minute, m_hourly, _ = _cuts(now)
    done = 0
    for name in tiers:
        if size(done) <= target:
            return True
        table, where, order = TIERS[name]
        cuts = {"metrics.minute": (m_minute,), "metrics.hourly": (m_minute, m_hourly), "metrics.daily": (m_hourly,),
                "events": (passed,)}.get(name, ())
        n, _ = p.delete(table, where, cuts, order, stop=lambda k: size(done+k) <= target)
        done += n
        if n:
            evicted[name] = evicted.get(name, 0)+n
        if p.late():
            break
    return size(done) <= target


def prune(db, now, source="collector"):
    """One retention pass: time-based retention (_retain), then the size budget: per-table soft maxes
    (store.table_max_mb) and the global store.max_mb, evicting store.evict_order down to store.target_pct, in bounded
    batches. Records the pass in meta (store.pass), an eviction as one store.evicted event and meta row, and
    store.full when the store stays over max_mb with nothing left to evict (the collector then writes latest only).
    After an eviction the WAL is checkpointed (TRUNCATE) with a short busy timeout. Returns deleted rows per table
    plus "evicted" ({tier: rows}), "full" and "used" (bytes)."""
    p = _Pass(db)
    passed = _passed(db)
    gone = _retain(p, now, passed)
    order = [t for t in (lucy_config.get("store.evict_order") or []) if t in TIERS]
    pct, evicted = _num("store.target_pct")/100, {}
    for table, most in sorted(((lucy_config.get("store.table_max_mb") or {})).items()):
        try:
            most = float(most)*MB
        except (TypeError, ValueError):
            continue
        tiers = [t for t in order if TIERS[t][0] == table]
        if most <= 0 or not tiers or p.late():
            continue
        # measured once (a dbstat walk of the table), then estimated per batch from the share of rows gone
        found = (table_sizes(db, [table]) or {}).get(table, 0)
        if found > most:
            count = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] or 1
            _evict(p, now, tiers, lambda n, found=found, count=count: found*max(0, count-n)/count, most*pct, evicted, passed)
    most = _num("store.max_mb")*MB
    full = False
    if used_bytes(db) > most:
        under = _evict(p, now, order, lambda n: used_bytes(db), most*pct, evicted, passed)
        full = not under and not p.late() and used_bytes(db) > most
    for name, n in evicted.items():
        gone[TIERS[name][0]] += n
    used = used_bytes(db)
    if evicted:
        publish(db, "store.evicted", source, {"rows": evicted, "used_mb": round(used/MB, 1), "full": full})
        _set_meta(db, "store.evicted", {"at": now, "rows": evicted, "used": used})
        try:
            db.execute(f"PRAGMA busy_timeout={int(_num('store.checkpoint_ms'))}")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        except sqlite3.OperationalError:
            pass   # busy: the next checkpoint gets it
        finally:
            db.execute(f"PRAGMA busy_timeout={int(lucy_config.get('collector.busy_timeout_ms'))}")
    _set_meta(db, "store.full", full)
    _set_meta(db, "store.pass", {"at": now, "used": used, "full": full, "deleted": gone, "evicted": evicted,
                                 "tables": table_sizes(db)})   # for Control's biggest tables (None without dbstat)
    return {**gone, "evicted": evicted, "full": full, "used": used}


def compact(db):
    """VACUUM (owner action only, never automatic): rewrites the file without its free pages. Returns (before, after) bytes."""
    file = Path(db.execute("PRAGMA database_list").fetchone()[2])
    before = file.stat().st_size
    db.execute("VACUUM")
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    return before, file.stat().st_size


def read(db, host, jobs, since=None):
    """since={job: collected_at} leaves out (and never decodes) readings unchanged since then."""
    jobs = list(jobs)
    if jobs and since:
        marks = ",".join("?"*len(jobs))
        jobs = [j for j, at in db.execute(f"SELECT job, collected_at FROM latest WHERE host=? AND job IN ({marks})", (host, *jobs))
                if since.get(j) != at]
    if not jobs:
        return {}
    marks = ",".join("?"*len(jobs))
    out = {}
    for r in db.execute(f"SELECT * FROM latest WHERE host=? AND job IN ({marks})", (host, *jobs)):
        out[r["job"]] = Reading(r["job"], decode(r["rows"], r["extra"]), r["collected_at"], r["expires_at"], r["error"], r["source"])
    return out


def want(db, reader, host, jobs, ttl):
    until = time.time()+ttl
    with db:
        db.executemany("INSERT OR REPLACE INTO demand VALUES(?,?,?,?)", [(reader, host, job, until) for job in jobs])


def wanted(db, host, now):
    return {r[0] for r in db.execute("SELECT DISTINCT job FROM demand WHERE host=? AND until>? AND job!='*'", (host, now))}


def want_now(db, host):
    with db:
        db.execute("INSERT OR REPLACE INTO demand VALUES('refresh',?,'*',?)", (host, time.time()))


def beat(db, host, pid, scope):
    with db:
        db.execute("INSERT OR REPLACE INTO heartbeat VALUES(?,?,?,?)", (host, scope, pid, time.time()))


def beat_and_refresh(db, host, pid, scope, beat=True):
    """A collector step's bookkeeping in one transaction: the heartbeat when due, and a pending refresh taken (True).
    Nothing is written when neither applies."""
    pending = db.execute("SELECT 1 FROM demand WHERE host=? AND job='*' LIMIT 1", (host,)).fetchone() is not None
    if beat or pending:
        with db:
            if beat:
                db.execute("INSERT OR REPLACE INTO heartbeat VALUES(?,?,?,?)", (host, scope, pid, time.time()))
            if pending:
                db.execute("DELETE FROM demand WHERE host=? AND job='*'", (host,))
    return pending


def alive(db, host, max_age, scope="all"):
    """scope "all" means any scope's heartbeat; a name or a tuple of names narrows it."""
    sql, args = "SELECT 1 FROM heartbeat WHERE host=? AND at>=?", [host, time.time()-max_age]
    if scope != "all":
        scopes = (scope,) if isinstance(scope, str) else tuple(scope)
        sql, args = sql+f" AND scope IN ({','.join('?'*len(scopes))})", args+list(scopes)
    return db.execute(sql, args).fetchone() is not None


def publish(db, topic, source, payload, commit=True, limit=None, **given):
    """Append an event, masked; its id. commit=False joins the caller's open transaction instead. A durable topic
    (storage/log.py lane) is on disk when that transaction's commit returns, goes on to the log, and is refused over
    bus.message_bytes, never cut; a live one is cut at limit (default collector.event_bytes). given: fields of its envelope
    (storage/message.py FIELDS). cause is an id of this table, or "#<id>" of the log; without one it is what the running
    work answers (message.work)."""
    keeps = lucy_log.durable(topic)
    limit = int(limit or lucy_config.get("collector.event_bytes"))
    text = lucy_log.encode(mask(payload), topic) if keeps else json.dumps(mask(payload))
    if not keeps and len(text.encode()) > limit:
        keep = text[:limit]
        while True:
            text = json.dumps({"truncated": keep})
            if len(text.encode()) <= limit:
                break
            keep = keep[:max(0, len(keep)-max(1, len(text.encode())-limit))]
    if unknown := set(given)-set(lucy_message.FIELDS):
        raise lucy_log.Refused(f"not a field of a message: {', '.join(sorted(unknown))}")
    kind, src = lucy_message.kind_of(topic), given.get("src") or lucy_message.sender(topic, source)
    lucy_message.check(topic, src)
    with (db if commit else nullcontext()):
        cause, conversation = lucy_message.lead(db, kind, src, given.get("cause"))
        given = {k: v for k, v in {**given, "cause": cause, "conversation": given.get("conversation") or conversation}.items() if v is not None}
        return _insert(db, "INSERT INTO events(at,topic,source,payload,envelope) VALUES(?,?,?,?,?)",
                       (time.time(), topic, source, text, json.dumps(mask(given), ensure_ascii=False) if given else None), keeps)


def _insert(db, sql, args, keeps):
    id = db.execute(sql, args).lastrowid
    if keeps:
        db.durable()
    return id
