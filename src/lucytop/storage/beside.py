"""What a state.sqlite3 connection sees beside its own tables (Beta 3 M3).

`graph`: the ideas (storage/graph.py, mind.sqlite3), attached read-only: only the fold writes them. Over it, the names
`memories`, `memory_links` and `lineage` read as they did before M3, so a query on them reads the graph. A row of the old
tables that isn't in the graph yet (before `--upgrade`, or written since by a pane running older code) still shows, from
there; knowledge/mind/carry.py brings those over. `main.lineage` goes on holding what isn't an idea's."""
import sqlite3

import lucytop.storage.graph as lucy_graph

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
    """Once per connection, with no transaction open. A read-only connection to a store with no graph beside it keeps the
    old tables' names."""
    if not _attach(db, folder, mode):
        if mode != "rwc":
            return
        with lucy_graph.opened(folder):   # made, with its tables
            pass
        if not _attach(db, folder, mode):
            raise sqlite3.OperationalError(f"{lucy_graph.FILE} can't be read beside the store")
    reading = db.execute("PRAGMA query_only").fetchone()[0]
    db.execute("PRAGMA query_only=OFF")
    for view in (MEMORIES, LINKS, LINEAGE):
        db.execute(view)
    db.execute(f"PRAGMA query_only={reading}")


def _attach(db, folder, mode):
    file = lucy_graph.path(folder).absolute()
    if not file.is_file() or file.is_symlink():
        return False
    db.execute("ATTACH ? AS graph", (file.as_uri()+"?mode=ro"+("&immutable=1" if mode == "immutable" else ""),))
    try:
        if db.execute("SELECT COUNT(*) FROM graph.sqlite_master WHERE name IN ('ideas','links','lineage')").fetchone()[0] == 3:
            return True
    except sqlite3.Error:
        if mode == "rwc":
            db.execute("DETACH graph")
            raise
    db.execute("DETACH graph")
    return False
