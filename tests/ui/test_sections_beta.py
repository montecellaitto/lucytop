"""The beta integration (Track R sections + Stage 4b): Knowledge shows the Mind's ideas, reflections and labels against
their caps, the anticipation hit rate and the norms; the embedding spaces (long off until an approved `model`
Decision, never a direct toggle) and each kind's route; AI shows the model tiers."""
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
    m.node("idea:a", "idea", "the port may move", status="open")
    m.node("idea:b", "idea", "old one", status="closed")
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
    assert {"space:fast", "space:long", "route:manual"} <= set(rows) and "route:memory" in rows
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
