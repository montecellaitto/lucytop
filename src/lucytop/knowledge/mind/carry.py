"""Bringing memories from before Beta 3 M3 into the graph (state.sqlite3's `memories`, `memory_links` and the lineage of
memories). Each keeps its id, words, numbers, dates, links and what it was made from. The old rows stay where they are for
this beta, only read; a pane that still runs older code goes on writing there, and what it writes is brought over too."""
import json

import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind.api as lucy_ideas
import lucytop.storage.beside as lucy_beside
import lucytop.storage.message as lucy_message

SRC = "lucytop:carry"
STATE = {"active": "live", "archived": "dormant", "superseded": "superseded"}
OLD = "SELECT id FROM main.memories o WHERE NOT EXISTS (SELECT 1 FROM graph.ideas i WHERE i.id=o.id)"


def waiting(db):
    """How many memories are still only in the old table."""
    return db.execute(f"SELECT COUNT(*) FROM ({OLD})").fetchone()[0]


def _untold(db):
    """Those whose idea isn't even on its way to the log."""
    return [r[0] for r in db.execute(OLD+" AND NOT EXISTS (SELECT 1 FROM events e WHERE json_extract(e.envelope, '$.item')='idea:'||o.id AND "
                                     "e.envelope IS NOT NULL AND e.topic='idea.form') ORDER BY o.created, o.rowid")]


def one(db, id):
    """In the caller's transaction, before this memory changes: when only the old table has it, all that are left there come
    over, so no link loses its other end."""
    if db.execute(OLD+" AND o.id=?", (id,)).fetchone():
        _carry(db, _untold(db))


def all(db):
    """Every memory the old table has and the graph hasn't; how many."""
    ids = _untold(db)
    if ids:
        with db:
            _carry(db, ids)
    return len(ids)


def up_to_date(db):
    """What was left undone, by a process that died or a pane with older code: its memories and journal lines brought over,
    the lists it wrote of what was in mind put away (a record, not a thought), and the graph up to the log."""
    lucy_beside.late(db)
    n = all(db)
    if lists := [r[0] for r in db.execute("SELECT id FROM graph.ideas WHERE state='live' AND memory='snapshot' AND pinned=0 AND commitment NOT IN ('tracked','planned')")]:
        with db, lucy_message.work(why="lists of what was in mind are found, never in mind themselves"):
            lucy_ideas.say(db, "idea.dormant", {"ids": lists, "why": "a list, not a thought"}, SRC, commit=False)
    return n, lucy_ideas.settle(db)


def _carry(db, ids):
    with lucy_message.work(why="memories from before ideas are brought over"):   # whatever asked for one of them formed none of them
        _tell(db, ids)


def _tell(db, ids):
    for id in ids:
        r = lucy_memory._row(db.execute("SELECT * FROM main.memories WHERE id=?", (id,)).fetchone())
        dump = r["form"] == "snapshot"   # a list of what was in mind, not a thought: a line that leads to it
        author = lucy_memory._sender(next((s for s in r["sources"] if s != lucy_memory.AUTO), ""), "install") \
            if lucy_memory.AUTO not in r["sources"] else "librarian:memory"
        body = lucy_memory.idea_of(
            id, r["text"], r["form"] or "episode", src=author, sources=r["sources"], hints=r["hints"], history=r["history"],
            confidence=lucy_memory.confidence(r), at=float(r["created"] or 0), last_use=float(r["last_used"] or r["created"] or 0),
            access=min(1.0, max(0.0, float(r["strength"] or 0))), half_life=r["half_life"], uses=int(r["uses"] or 0), pinned=bool(r["pinned"]),
            valid_to=r["valid_to"], state="dormant" if dump and r["status"] == "active" else STATE.get(r["status"], "live"), by=r["supersedes"],
            made_from=[x[0] for x in db.execute("SELECT source FROM main.lineage WHERE item=? ORDER BY at, rowid LIMIT 50", (lucy_memory.PREFIX+id,))],
            meta={"explicit": bool(r["explicit"]), "hard": bool(r["hard"]), "successes": int(r["successes"] or 0), "failures": int(r["failures"] or 0)})
        lucy_memory._publish(db, r["text"], SRC, "librarian:carry", body)   # quoted by the librarian: nobody says it now
    here = json.dumps(ids)
    for l in db.execute("SELECT * FROM main.memory_links WHERE src IN (SELECT value FROM json_each(?)) OR dst IN (SELECT value FROM json_each(?)) "
                        "ORDER BY at, rowid", (here, here)).fetchall():
        lucy_ideas.say(db, "idea.link", {"from": l["src"], "type": lucy_memory.LINK_TYPES.get(l["kind"], l["kind"]), "to": l["dst"], "author": SRC,
                                         "weight": float(l["weight"] or 1), "at": float(l["at"] or 0), "form": (l["roles"] or f"{l['src']} {l['kind']} {l['dst']}")[:400]}, SRC, commit=False)
