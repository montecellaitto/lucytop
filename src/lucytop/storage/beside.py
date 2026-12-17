"""What a state.sqlite3 connection sees beside its own tables (Beta 3 M3).

`graph`: the ideas (storage/graph.py, mind.sqlite3), attached read-only: only the fold writes them. Over it, the names
`memories`, `memory_links` and `lineage` read as they did before M3, so a query on them reads the graph. A row of the old
tables that isn't in the graph yet (before `--upgrade`, or written since by a pane running older code) still shows, from
there; knowledge/mind/carry.py brings those over. `main.lineage` goes on holding what isn't an idea's.

`record`: what was said and done, journal.sqlite3 (the journal and its episodes), so the collector's readings never compete
with it for room. Read as `journal` and `episodes`, written as `record.journal`. Its lines were copied from the old tables
once, with their ids; late() brings those a pane with older code has written there since."""
import contextlib
import sqlite3
import time
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.storage.graph as lucy_graph

JOURNAL = "journal.sqlite3"
RECORD = """
CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY, at REAL, host TEXT, source TEXT, kind TEXT, episode TEXT, text TEXT, refs TEXT);
CREATE INDEX IF NOT EXISTS journal_at ON journal(at);
CREATE INDEX IF NOT EXISTS journal_episode ON journal(episode, at);
CREATE TABLE IF NOT EXISTS episodes(id TEXT PRIMARY KEY, started REAL, ended REAL, host TEXT, source TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS copied(upto INTEGER NOT NULL)"""
READS = ("CREATE TEMP VIEW journal AS SELECT * FROM record.journal", "CREATE TEMP VIEW episodes AS SELECT e.*, e.rowid AS rowid FROM record.episodes e")

MEMORIES = """CREATE TEMP VIEW memories AS
SELECT i.id, COALESCE(i.words, i.text) AS text, i.memory AS form, COALESCE(json_extract(i.meta, '$.hard'), 0) AS hard, i.pinned,
  COALESCE(json_extract(i.meta, '$.explicit'), 0) AS explicit, i.access AS strength, i.half_life, i.uses,
  COALESCE(json_extract(i.meta, '$.successes'), 0) AS successes, COALESCE(json_extract(i.meta, '$.failures'), 0) AS failures,
  NULL AS maturity, CASE i.state WHEN 'live' THEN 'active' WHEN 'dormant' THEN 'archived' ELSE 'superseded' END AS status,
  i.superseded_by AS supersedes, (SELECT json_group_array(json_extract(s.value, '$.locator')) FROM json_each(i.source) s) AS sources,
  i.created, i.last_use AS last_used, COALESCE(json_extract(i.meta, '$.history'), '[]') AS history,
  COALESCE(json_extract(i.meta, '$.hints'), '{}') AS hints, i.confidence, i.valid_to, i.bus_first AS rowid
  FROM graph.ideas i WHERE i.memory IS NOT NULL
UNION ALL SELECT o.id, o.text, o.form, o.hard, o.pinned, o.explicit, o.strength, o.half_life, o.uses, o.successes, o.failures,
  o.maturity, o.status, o.supersedes, o.sources, o.created, o.last_used, o.history, o.hints, o.confidence, o.valid_to, o.rowid
  FROM main.memories o WHERE NOT EXISTS (SELECT 1 FROM graph.ideas i WHERE i.id=o.id)"""
LINKS = """CREATE TEMP VIEW memory_links AS
SELECT src, dst, type AS kind, weight, valid_from AS at, text AS roles, bus_id AS rowid FROM graph.links
  WHERE valid_to IS NULL AND text IS NOT NULL
UNION ALL SELECT o.src, o.dst, o.kind, o.weight, o.at, o.roles, o.rowid FROM main.memory_links o
  WHERE NOT EXISTS (SELECT 1 FROM graph.ideas i WHERE i.id=o.src)"""
LINEAGE = """CREATE TEMP VIEW lineage AS SELECT item, source, at, 0 AS rowid FROM graph.lineage
UNION ALL SELECT o.item, o.source, o.at, o.rowid FROM main.lineage o
  WHERE NOT EXISTS (SELECT 1 FROM graph.lineage g WHERE g.item=o.item AND g.source=o.source)"""


def attach(db, folder, mode="rwc"):
    """Once per connection, with no transaction open. A read-only connection to a store with no such file beside it reads the
    old tables."""
    reading = db.execute("PRAGMA query_only").fetchone()[0]
    db.execute("PRAGMA query_only=OFF")
    try:
        if _graph(db, folder, mode):
            for view in (MEMORIES, LINKS, LINEAGE):
                db.execute(view)
        if _record(db, Path(folder), mode):
            for view in READS:
                db.execute(view)
    finally:
        db.execute(f"PRAGMA query_only={reading}")


def _join(db, file, name, mode, tables, mend=False):
    """Attach file when it is there with its tables. mend: one that is damaged is put aside (kept to look at), so it never
    takes the store down with it."""
    if not file.is_file() or file.is_symlink():
        return False
    try:
        return _attach(db, file, name, mode, tables)
    except sqlite3.DatabaseError as exc:
        if not mend or not any(w in str(exc) for w in ("not a database", "malformed")):
            raise
    if name in _names(db):
        db.execute(f"DETACH {name}")
    file.rename(file.with_name(f"{file.name}.corrupt-{int(time.time())}"))
    for ext in ("-wal", "-shm"):
        file.with_name(file.name+ext).unlink(missing_ok=True)
    return False


def _attach(db, file, name, mode, tables):
    db.execute(f"ATTACH ? AS {name}", (file.absolute().as_uri()+("?mode=ro&immutable=1" if mode == "immutable" else f"?mode={mode}"),))
    if db.execute(f"SELECT COUNT(*) FROM {name}.sqlite_master WHERE name IN ({','.join('?'*len(tables))})", tables).fetchone()[0] == len(tables):
        return True
    db.execute(f"DETACH {name}")
    return False


def _graph(db, folder, mode):
    there = lambda: _join(db, lucy_graph.path(folder), "graph", "ro" if mode == "rwc" else mode, ("ideas", "links", "lineage", "fold"), mode == "rwc")
    if there() or mode != "rwc":
        return "graph" in _names(db)
    with lucy_graph.opened(folder):   # made, with its tables
        pass
    if not there():
        raise sqlite3.OperationalError(f"{lucy_graph.FILE} can't be read beside the store")
    return True


def _names(db):
    return {r[1] for r in db.execute("PRAGMA database_list")}


def _record(db, folder, mode):
    file = folder/JOURNAL
    there = lambda: _join(db, file, "record", "rw" if mode == "rwc" else mode, ("journal", "episodes", "copied"), mode == "rwc")
    if mode != "rwc":
        return there()
    if not there():
        _make(file)
        if not there():
            raise sqlite3.OperationalError(f"{JOURNAL} can't be read beside the store")
    db.execute("PRAGMA record.synchronous=NORMAL")
    if db.execute("SELECT 1 FROM record.copied").fetchone() is None:
        _copy(db)
    return True


def _make(file):
    from lucytop.lazy.baseline import private
    if file.is_symlink():
        raise PermissionError("Expected a private LucyTop data directory for the journal")
    private(file)
    with contextlib.closing(lucy_db.connect(file, "journal", timeout=lucy_config.number("storage.busy_timeout_ms", 5000)/1000)) as own:
        for line in RECORD.split(";"):
            own.execute(line)
        own.commit()
    private(file)


def _copy(db):
    """The old tables' lines, once: the ids other records name them by stay. Nothing is taken out of the old tables."""
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("SELECT 1 FROM record.copied").fetchone() is None:   # again, inside the lock
            db.execute("INSERT INTO record.journal SELECT id, at, host, source, kind, episode, text, refs FROM main.journal")
            db.execute("INSERT INTO record.episodes SELECT id, started, ended, host, source, summary FROM main.episodes")
            db.execute("INSERT INTO record.copied SELECT COALESCE(MAX(id), 0) FROM main.journal")
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def late(db):
    """Lines a pane with older code wrote to the old tables after the copy; how many. They get new ids."""
    if not db.execute("SELECT 1 FROM main.journal WHERE id>(SELECT upto FROM record.copied) LIMIT 1").fetchone():
        return 0
    with db:
        n = db.execute("INSERT INTO record.journal(at, host, source, kind, episode, text, refs) SELECT at, host, source, kind, episode, text, refs "
                       "FROM main.journal WHERE id>(SELECT upto FROM record.copied) ORDER BY id").rowcount
        db.execute("INSERT OR IGNORE INTO record.episodes SELECT id, started, ended, host, source, summary FROM main.episodes")
        db.execute("UPDATE record.copied SET upto=(SELECT MAX(id) FROM main.journal)")
    return n
