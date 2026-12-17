"""Beta 3 M3 part B: things and ideas in two files. The graph (mind.sqlite3) holds ideas only, every one of them tied to
something; the things of the machine are in world.sqlite3, which can be made again."""
import contextlib
import json
import re

import pytest

import lucytop.core.config as cfg
import lucytop.knowledge.mind as mind
import lucytop.knowledge.mind.api as ideas
import lucytop.plane.store as store
import lucytop.storage.db as files
import lucytop.storage.graph as graph
from tests.graph_help import guess, idea

NOW = 1_800_000_000.0
PORTS = [("Listen · 5432", "postgres · 127.0.0.1:5432 · pid 812"), ("Listen · 8080", "node · *:8080 · pid 4410")]


@pytest.fixture
def db():
    with contextlib.closing(store.open_db()) as got:
        yield got


def test_what_the_machine_shows_never_reaches_the_graph(db):
    guess(db, "The database may be what slows the disk", about="entity:process:postgres")
    with contextlib.closing(mind.Mind()) as m:
        for at in (NOW, NOW+60):
            m.node("entity:process:postgres", "entity", "postgres", now=at)
            m.node("entity:process:node", "entity", "node", now=at)
            m.edge("entity:process:postgres", "entity:process:node", "predicts", weight=.9, source="collector", now=at)
            m.perceive("workloads", PORTS, at)
        m.db.commit()
        assert m.db.execute("SELECT COUNT(*) FROM main.nodes WHERE kind='entity'").fetchone()[0] >= 2
    with contextlib.closing(files.connect(graph.path(), "mind", "ro")) as g:
        tables = {r[0] for r in g.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert not tables & {"nodes", "edges", "activation"}                       # a new graph file has no place for a thing
        assert [r[0] for r in g.execute("SELECT text FROM ideas")] == ["The database may be what slows the disk"]


def test_every_idea_is_tied_to_something(db):
    idea(db, "The disk fills on Mondays"), guess(db, "The backup may be why the disk fills")
    for text in ("The disk is nearly full", "Something is off"):
        with pytest.raises(ideas.Refused):
            ideas.form(db, text, about=[], src="session:lucy", source=[], confidence=.5)
    loose = "SELECT id FROM graph.ideas i WHERE NOT EXISTS (SELECT 1 FROM graph.refs WHERE idea=i.id) AND NOT EXISTS (SELECT 1 FROM graph.links WHERE src=i.id OR dst=i.id) " \
            "AND (cause IS NULL) AND COALESCE(source, '[]')='[]'"
    assert not db.execute(loose).fetchall()


def test_only_the_fold_writes_ideas():
    """An idea's tables are written by the replay (storage/graph.py) and cleaned by erase; by nothing else."""
    tables = "|".join(graph.TABLES)
    write = re.compile(rf"\b(INSERT( OR \w+)? INTO|UPDATE|DELETE FROM) (graph\.)?({tables})\b")
    found = {str(p.relative_to(cfg.ROOT/"src"/"lucytop")) for p in (cfg.ROOT/"src"/"lucytop").rglob("*.py") if write.search(p.read_text(encoding="utf-8"))}
    assert found - {"storage/log.py"} == {"storage/graph.py"}, found              # the log has a table named refs of its own


def old_mind(rows, links):
    """A mind.sqlite3 as Beta 2 kept it: things and ideas in the same tables."""
    with contextlib.closing(files.connect(graph.path(), "mind", "rw")) as g, g:
        g.execute("CREATE TABLE nodes(id TEXT PRIMARY KEY, kind TEXT, label TEXT, ref TEXT, created REAL, last_seen REAL, meta TEXT)")
        g.execute("CREATE TABLE edges(src TEXT, dst TEXT, kind TEXT, weight REAL, source TEXT, confidence REAL, valid_from REAL, valid_to REAL, "
                  "created_by TEXT, rel TEXT, text TEXT, seen REAL, status TEXT, pinned INTEGER, roles TEXT)")
        g.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        g.executemany("INSERT INTO nodes VALUES(?,?,?,NULL,?,?,?)", [(i, k, l, NOW, NOW, json.dumps(m)) for i, k, l, m in rows])
        g.executemany("INSERT INTO edges(src, dst, kind, weight, source, valid_from, valid_to) VALUES(?,?,?,?,?,?,?)", links)


def test_the_first_start_takes_over_what_is_still_there(db):
    old_mind([("entity:app:mail", "entity", "Mail", {}), ("entity:app:maps", "entity", "Maps", {}), ("entity:pid:9", "entity", "pid 9", {"gone": NOW}),
              ("idea:links", "idea", "pid 9 links power and Mail", {}), ("idea:offline", "idea", "offline", {})],
             [("entity:app:mail", "entity:app:maps", "predicts", .7, "collector", NOW, None), ("entity:app:mail", "entity:pid:9", "predicts", .9, "collector", NOW, None),
              ("entity:app:mail", "idea:offline", "statement", 1, "owner", NOW, None), ("entity:app:mail", "entity:app:maps", "similar", 1, "collector", NOW, NOW+5)])
    kept = idea(db, "The disk fills on Mondays")
    with contextlib.closing(files.connect(graph.path(), "mind", "rw")) as g, g:
        g.execute("CREATE TABLE activation(voice TEXT, node TEXT, a REAL, t REAL, tag TEXT, PRIMARY KEY(voice, node))")
        g.executemany("INSERT INTO activation VALUES('lucy', ?, .8, ?, '')", [(kept, NOW), ("entity:app:mail", NOW)])
    for _ in range(2):                                                             # a second start takes nothing more
        with contextlib.closing(mind.connect()) as w:
            assert dict(w.execute("SELECT id, kind FROM main.nodes").fetchall()) == {"entity:app:mail": "entity", "entity:app:maps": "entity", "idea:offline": "term"}
            assert {(r[0], r[1], r[2]) for r in w.execute("SELECT src, dst, kind FROM main.edges")} == {
                ("entity:app:mail", "entity:app:maps", "predicts"), ("entity:app:mail", "idea:offline", "statement")}
            assert [r[0] for r in w.execute("SELECT node FROM main.activation")] == [kept]   # what was in mind, ideas only


def test_a_list_an_older_pane_wrote_is_put_away(db):
    import lucytop.knowledge.memory as memory
    import lucytop.knowledge.mind.carry as carry
    was = memory.remember("State of mind of lucy at 2026-12-17 07:37: focus the disk", "snapshot", source="lucy", db=db)
    thought = idea(db, "The disk fills on Mondays")
    carry.up_to_date(db), carry.up_to_date(db)
    assert (ideas.get(db, was)["state"], ideas.get(db, thought[7:])["state"]) == ("dormant", "live")
    assert db.execute("SELECT COUNT(*) FROM events WHERE topic='idea.dormant'").fetchone()[0] == 1


def test_world_is_made_again_when_its_file_is_lost(db):
    kept = idea(db, "The disk fills on Mondays")
    with contextlib.closing(mind.Mind()) as m:
        m.node("job:disk", "entity", "disk"), m.db.commit()
    mind.path().unlink()
    for side in ("-wal", "-shm"):
        mind.path().with_name(mind.path().name+side).unlink(missing_ok=True)
    with contextlib.closing(mind.Mind()) as m:
        m.node("job:disk", "entity", "disk"), m.db.commit()
        assert m.db.execute("SELECT src, dst FROM edges WHERE kind='about'").fetchall()[0][:] == (kept, "job:disk")


def test_forget_cleans_both_files(db):
    import lucytop.knowledge.erase as erase
    import lucytop.knowledge.memory as memory
    mid = memory.remember("the safe code is ninety-nine balloons", db=db)
    with contextlib.closing(mind.Mind()) as m:
        m.node("episode:1", "episode", "Lucy: the safe code is ninety-nine balloons"), m.node("job:disk", "entity", "disk"), m.db.commit()
    erase.erase(["memory:"+mid], by="cli", db=db)
    with contextlib.closing(mind.connect()) as w:
        assert {r[0] for r in w.execute("SELECT id FROM nodes")} == {"job:disk"}
    for p in (graph.path(), mind.path()):
        with contextlib.closing(files.connect(p, "mind", "ro")) as f:
            assert "balloons" not in "\n".join(f.iterdump())
