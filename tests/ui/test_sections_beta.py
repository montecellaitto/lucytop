"""The beta integration (Track R sections + Stage 4b): Knowledge shows the Mind's ideas, reflections and labels against
their caps, the anticipation hit rate and the norms; the embedding spaces (long off until an approved `model`
Decision, never a direct toggle) and each kind's route; AI shows the model tiers."""
import contextlib
import json
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.mind as lucy_mind
import lucytop.plane.store as lucy_store
import lucytop.ui.control as control
import lucytop.ui.sources as sources
from lucytop.ui.sections import ai, knowledge
from tests.ui.test_lucy_control import UP, librarian
from tests.ui.test_sections_a import loaded, text
from tests.graph_help import guess, idea


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


def seed(switch=None, enabled=False):
    now = time.time()
    with lucy_store.connect() as db:
        for i, name in enumerate(("mind_reflect", "mind_reflect", "mind_label")):
            db.execute("INSERT OR IGNORE INTO tasks(id, name, state, created) VALUES(?,?,?,?)", (f"r{i}", name, "done", now))
        db.commit()
    m = lucy_mind.Mind()
    with contextlib.closing(lucy_store.open_db()) as db:
        guess(db, "the port may move")
        idea(db, "an old one, put away", state="dormant")
    m.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("anticipated.lucy", json.dumps({"made": 4, "used": 1})))
    m.db.commit()
    m.close()
    with lucy_library.connect() as kdb:
        with lucy_library.write(kdb):
            kdb.execute("INSERT OR REPLACE INTO docs(id, kind, source, ref, title, meta) VALUES(?,?,?,?,?,?)",
                        ("norm:cpu", "norm", "collector", "cpu", "cpu", json.dumps({"job": "cpu", "window": [now-86400, now]})))
            if switch:
                lucy_library.set_meta(kdb, "embed.switch", json.dumps(switch))
            if enabled:
                lucy_library.set_meta(kdb, "space.long.enabled", "1")


def test_mind_row_reads_stage_4b(monkeypatch):
    librarian(monkeypatch, UP)
    seed()
    s = knowledge.Knowledge()
    body = text(s.lines(loaded(s), 200, None))
    assert "ideas 1 open" not in body                                   # one line per row: Stage 4b is the Mind row's Enter
    body = s.act("open", "mind").result().read_text()
    assert "ideas 1 open" in body and "reflections 2/20 today" in body and "labels 1/10 today" in body
    assert "anticipation 25%" in body and "norms 1" in body
    rows = s.rows(s.data)
    assert "norms" in rows and rows.index("mind") < rows.index("norms")
    assert "cpu" in s.act("open", "norms").result().read_text()


def test_spaces_long_off_and_routes_set_through_settings(monkeypatch):
    librarian(monkeypatch, UP)
    seed()
    s = knowledge.Knowledge()
    data = loaded(s)
    rows = s.rows(data)
    assert {"space:fast", "space:long", "route:manual", "route:lucytop", "route:act", "route:line"} <= set(rows) and "route:memory" in rows
    body = text(s.lines(data, 200, None))
    assert "Space long" in body and "off" in body
    q = s.question("toggle", "space:long")
    assert q.startswith("⊘") and "model Decision" in q                 # never a direct toggle
    assert s.act("toggle", "space:long").result().startswith("⊘")
    assert s.initial("set", "route:manual") == "fast"
    said = s.act("set", "route:manual", "long").result()
    assert "knowledge.route.manual = long" in said and "model Decision" in said
    lucy_config.reset()
    assert lucy_config.get("knowledge.route.manual") == "long"
    assert s.initial("set", "route:memory") is None                     # memories stay in fast for good
    with pytest.raises(Exception):
        s.act("set", "route:manual", "fastest").result()                # the schema refuses it


def test_space_long_shows_the_decision_then_enabled(monkeypatch):
    librarian(monkeypatch, UP)
    seed(switch={"action": 7, "state": "proposed", "moves": {"manual": "long"}, "enable": ["long"]})
    s = knowledge.Knowledge()
    line = next(t for t, _ in s.lines(loaded(s), 200, None) if "Space long" in t)
    assert "Decision #7" in line and "off" in line
    seed(enabled=True)
    line = next(t for t, _ in s.lines(loaded(s), 200, None) if "Space long" in t)
    assert "enabled" in line


def test_ai_shows_model_tiers(monkeypatch):
    librarian(monkeypatch, UP)
    monkeypatch.setattr(control, "ai_data", lambda: {"profiles": [], "providers": [], "calls": []})
    a = ai.AI()
    body = text(a.lines(loaded(a), 200, None))
    assert "Model tiers" in body
    judge = next(t for t in body.splitlines() if "memory_judge" in t)
    assert "default model" in judge and "memory_coalesce" in judge and "mind_reflect" in judge
    assert "sonnet" in next(t for t in body.splitlines() if "memory_text" in t and "file_summary" in t)
    assert "haiku" in next(t for t in body.splitlines() if t.strip().startswith("log_summary"))


# ---- plan 35 T14: the Initialize row (Knowledge) -------------------------------------------------------------------

def test_initialize_rows_show_recipe_status_and_g_runs_behind_a_confirm(monkeypatch):
    import lucytop.core.keys as lucy_keys
    import lucytop.knowledge.init as lucy_init
    librarian(monkeypatch, UP)
    seed()
    with lucy_store.connect() as db:
        lucy_init.put(db, lucy_init.CURSOR, {"recipe": "init.all", "steps": [s.id for s in lucy_init.plan("all")[1]],
                                             "done": ["job:collector_pass", "job:summary_build", "job:machine_md", "index:manuals"],
                                             "by": "first-start", "at": time.time()})
    s = knowledge.Knowledge()
    rows = s.rows(loaded(s))
    assert "init" in rows and {"init:init.all", "init:init.apps", "init:init.files"} <= set(rows)
    body = text(s.lines(s.data, 200, None))
    assert "Initialize" in body and "first baseline not done" in body and "running init.all 4/10" in body
    line = lambda key: dict(s.blocks(s.data, 200))[key][0]
    assert "running 4/10 · next index:apps" in line("init:init.all")
    assert "1/2 done in init.all" in line("init:init.apps") and "0/3" in line("init:init.files")
    assert s.needs_confirm("run", "init:init.apps") and "init.apps" in s.question("run", "init:init.apps")
    assert "init.all" in s.question("run", "init")
    got = lucy_keys.dispatch("control", "!", lambda verb: s.act(verb, "init:init.apps"), confirm_text=s.question("run", "init:init.apps"))
    assert isinstance(got, lucy_keys.Confirm)                        # ⚠ first: nothing asked yet
    with lucy_store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM events WHERE topic='init.run'").fetchone()[0] == 0
    assert lucy_keys.answer(got, "y")
    with lucy_store.connect() as db:
        assert until_event(db) == {"name": "init.apps", "by": "control"}
    assert "steps" in s.act("open", "init:init.apps").result().read_text()


def test_initialize_refused_while_the_librarian_is_down(monkeypatch):
    librarian(monkeypatch, None)
    s = knowledge.Knowledge()
    loaded(s)
    assert s.question("run", "init").startswith("⊘") and "not running" in s.question("run", "init:init.apps")
    assert s.act("run", "init").result().startswith("⊘")


def until_event(db, limit=5.0):
    end = time.time()+limit
    while time.time() < end:
        row = db.execute("SELECT payload FROM events WHERE topic='init.run' ORDER BY id DESC LIMIT 1").fetchone()
        if row:
            return json.loads(row[0])
        time.sleep(.05)
    return None


# ---- automatic memories: the New automatic memories rows (Knowledge), the undo ----------------------------------------

def test_new_automatic_memories_rows_pin_and_forget(monkeypatch):
    import lucytop.core.keys as keys
    import lucytop.knowledge.memory as lucy_memory
    librarian(monkeypatch, UP)
    seed()
    with lucy_store.connect() as db:
        mid = lucy_memory.auto_write(db, "the photo library moved to the Ark disk", "small", sources=["journal:1"])
        lucy_memory.remember("the owner's own memory")
    s = knowledge.Knowledge()
    data = loaded(s)
    rows = s.rows(data)
    assert knowledge.AUTO in rows and f"auto:{mid}" in rows and rows.index(knowledge.AUTO) < rows.index(f"auto:{mid}")
    body = text(s.lines(data, 200, None))
    assert "New automatic memories  1 in 24 h" in body and "photo library moved" in body
    assert "Ark disk" in s.act("open", f"auto:{mid}").result().read_text()
    assert s.act("pin", knowledge.AUTO).result().startswith("⊘")          # p and F act on one memory's row
    assert "forget" in keys.DESTRUCTIVE and s.needs_confirm("forget", f"auto:{mid}")
    q = s.question("forget", f"auto:{mid}")
    assert mid in q and "everywhere" in q
    assert s.act("pin", f"auto:{mid}").result() == f"pinned {mid}"
    assert s.act("forget", f"auto:{mid}").result().startswith(f"forgot {mid}")   # the owner's forget: even a pinned one
    with lucy_store.connect() as db:
        assert lucy_memory.get(db, mid) is None                           # doc 51 ruling (a): erased
    assert f"auto:{mid}" not in s.rows(loaded(s))
