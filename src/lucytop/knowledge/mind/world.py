"""The machine as the mind senses it (Beta 3 M3 part B): `<data folder>/world.sqlite3`, beside the graph of ideas and never in it.

Its own tables hold the things the collector shows, the links between them, what is learnt about them (statistics) and how
active each is for a voice. All of it can be made again from the collector's readings and from use. The ideas are attached
read-only as `graph`, and two views show both together: `nodes` (a thing, or an idea as `memory:<id>`) and `edges` (a link
between things, between live ideas, or from a live idea to what it is about). So what moves a thing reaches the ideas about
it, and reading needs no second path. Writing names `main.nodes` or `main.edges`: a view refuses a write, so nothing here can
write an idea by mistake."""
import sqlite3

import lucytop.storage.graph as lucy_graph

FILE = "world.sqlite3"
IDEA = "memory:"   # an idea's id among the nodes (knowledge/memory.py PREFIX, and the library's)
SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY, kind TEXT, label TEXT, ref TEXT, created REAL, last_seen REAL, meta TEXT);
CREATE TABLE IF NOT EXISTS edges(src TEXT NOT NULL, dst TEXT NOT NULL, kind TEXT NOT NULL, weight REAL, source TEXT,
  confidence REAL, valid_from REAL, valid_to REAL, created_by TEXT, rel TEXT, text TEXT, seen REAL, status TEXT,
  pinned INTEGER DEFAULT 0, roles TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS edges_open ON edges(src, dst, kind) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS nodes_label ON nodes(lower(label));
CREATE INDEX IF NOT EXISTS edges_src ON edges(src, valid_to, weight);
CREATE INDEX IF NOT EXISTS edges_dst ON edges(dst, valid_to, weight);
CREATE INDEX IF NOT EXISTS edges_source ON edges(source, valid_to);
CREATE INDEX IF NOT EXISTS edges_src_kind ON edges(src, kind, valid_from) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS edges_dst_kind ON edges(dst, kind, valid_from) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS edges_status ON edges(status, valid_to);
CREATE TABLE IF NOT EXISTS activation(voice TEXT, node TEXT, a REAL, t REAL, tag TEXT, PRIMARY KEY(voice, node));
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS anticipated(voice TEXT, ref TEXT, score REAL, at REAL, used INTEGER DEFAULT 0, PRIMARY KEY(voice, ref));
"""
COLUMNS = "src, dst, kind, weight, source, confidence, valid_from, valid_to, created_by, rel, text, seen, status, pinned, roles"
LIVE = "(SELECT state FROM graph.ideas WHERE id={})='live'"
NODES = f"""CREATE TEMP VIEW nodes AS SELECT id, kind, label, ref, created, last_seen, meta FROM main.nodes
UNION ALL SELECT '{IDEA}'||id, CASE json_extract(meta, '$.by') WHEN 'label' THEN 'concept' ELSE CASE WHEN json_extract(meta, '$.by')
  IS NULL THEN 'memory' ELSE 'idea' END END, text, id, created, updated, meta FROM graph.ideas"""
EDGES = f"""CREATE TEMP VIEW edges AS SELECT {COLUMNS} FROM main.edges
UNION ALL SELECT '{IDEA}'||src, '{IDEA}'||dst, type, weight, 'idea', confidence, valid_from, NULL, author, type, text,
  valid_from, NULL, 0, NULL FROM graph.links WHERE valid_to IS NULL AND {LIVE.format('src')} AND {LIVE.format('dst')}
UNION ALL SELECT '{IDEA}'||r.idea, r.target, 'about', 1.0, 'idea', i.confidence, i.created, NULL, i.author, 'about', NULL,
  i.updated, NULL, 0, NULL FROM graph.refs r JOIN graph.ideas i ON i.id=r.idea WHERE i.state='live'"""
SEEDED = "world.seeded"
NEW = "LIKE '" + IDEA + "%'"


def beside(db, folder):
    """Attach the graph to a connection on a world file and lay the two views over both. Without a graph yet, things alone."""
    file = lucy_graph.path(folder)
    if file.is_file() and not file.is_symlink():
        db.execute("ATTACH ? AS graph", (file.absolute().as_uri()+"?mode=ro",))
        if db.execute("SELECT COUNT(*) FROM graph.sqlite_master WHERE name IN ('ideas','links','refs')").fetchone()[0] == 3:
            db.execute(NODES)
            db.execute(EDGES)
            return True
        db.execute("DETACH graph")
    return False


def seed(db):
    """A new world file takes over what the mind kept in mind.sqlite3 before: the things still there, the links among them, what
    was learnt of them, and its own notes. The old tables stay as they are, only read; things long gone are left behind."""
    if db.execute("SELECT 1 FROM main.meta WHERE key=?", (SEEDED,)).fetchone():
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("SELECT 1 FROM main.meta WHERE key=?", (SEEDED,)).fetchone() is None:   # again, inside the lock
            old = {r[0] for r in db.execute("SELECT name FROM graph.sqlite_master WHERE type='table'")} if "graph" in _files(db) else set()
            if {"nodes", "edges", "meta"} <= old:
                _take(db, old)
            db.execute("INSERT INTO main.meta VALUES(?, '1')", (SEEDED,))
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def _files(db):
    return {r[1] for r in db.execute("PRAGMA database_list")}


def _take(db, old):
    db.execute("INSERT OR IGNORE INTO main.nodes SELECT id, kind, label, ref, created, last_seen, meta FROM graph.nodes WHERE "
               "kind IN ('entity', 'episode', 'page') AND json_extract(meta, '$.gone') IS NULL")
    db.execute("INSERT OR IGNORE INTO main.nodes SELECT id, 'term', label, ref, created, last_seen, meta FROM graph.nodes WHERE kind='idea' AND "
               "id IN (SELECT src FROM graph.edges WHERE kind='statement' AND valid_to IS NULL UNION SELECT dst FROM graph.edges WHERE kind='statement' AND valid_to IS NULL)")
    have = {r[1] for r in db.execute("SELECT * FROM graph.pragma_table_info('edges')")}
    cols = ", ".join(c if c in have else f"NULL AS {c}" for c in COLUMNS.split(", "))
    ends = " AND ".join(f"EXISTS (SELECT 1 FROM nodes n WHERE n.id={end})" for end in ("e.src", "e.dst"))
    db.execute(f"INSERT OR IGNORE INTO main.edges({COLUMNS}) SELECT {cols} FROM graph.edges e WHERE valid_to IS NULL AND "
               f"kind!='co_occurs' AND {ends} AND NOT (src {NEW} AND dst {NEW} AND kind!='similar')")
    db.execute("INSERT OR IGNORE INTO main.meta SELECT key, value FROM graph.meta WHERE key NOT LIKE 'now.%' AND key NOT LIKE 'bridge.%'")
    if "activation" in old:   # each voice goes on with the ideas it had in mind
        db.execute(f"INSERT OR IGNORE INTO main.activation(voice, node, a, t, tag) SELECT voice, node, a, t, tag FROM graph.activation WHERE node {NEW} AND node IN (SELECT id FROM nodes)")
    for table in old & {"need_curve", "signal_days"}:
        db.execute(db.execute("SELECT sql FROM graph.sqlite_master WHERE name=?", (table,)).fetchone()[0].replace(
            f"CREATE TABLE {table}", f"CREATE TABLE IF NOT EXISTS main.{table}", 1))
        db.execute(f"INSERT OR IGNORE INTO main.{table} SELECT * FROM graph.{table}")


def said(db, node):
    """The words of an idea among the nodes, or None."""
    try:
        row = db.execute("SELECT text FROM graph.ideas WHERE id=?", (str(node)[len(IDEA):],)).fetchone() if str(node).startswith(IDEA) else None
    except sqlite3.OperationalError:   # no graph beside it yet
        return None
    return row[0] if row else None
