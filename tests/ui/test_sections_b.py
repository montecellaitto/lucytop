"""Plan 36 Task 4b: Lucy Control sections 4-8 (Models·GPU, Context, Knowledge, Settings, Plans) and ui/sources.py."""
import inspect
from concurrent.futures import Future

import pytest

import lucytop.core.config as lucy_config
import lucytop.core.keys as keys
import lucytop.lucy.settings as lucy_settings
import lucytop.ui.sources as sources
from lucytop.ui.sections import context, knowledge, models_gpu, plans, settings
from tests.ui.test_sections_a import Inline, asked, loaded, text


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


def test_sections_have_names_and_digits():
    for module, index, name in ((models_gpu, 4, "Models·GPU"), (context, 5, "Context"), (knowledge, 6, "Knowledge"),
                                (settings, 7, "Settings"), (plans, 8, "Plans")):
        s = module.SECTION
        assert (s.index, s.name) == (index, name)
        for attr in ("load", "lines", "rows", "act", "doc"):
            assert callable(getattr(s, attr))


# ---- the stubbed data interface
def test_sources_stub_names_are_stable():
    assert sources.STUBS == ("knowledge_data", "knowledge_lines", "knowledge_view", "librarian_role", "set_librarian", "models_gpu",
                             "mind_window", "open_mind_window")
    for name in sources.STUBS:
        assert callable(getattr(sources, name)), name
    assert list(inspect.signature(sources.models_gpu).parameters) == []
    assert list(inspect.signature(sources.mind_window).parameters) == []
    assert list(inspect.signature(sources.plans).parameters) == []
    assert sources.mind_window() is None and sources.plan_steps("x.md") is None
    assert sources.NOT_AVAILABLE in str(sources.knowledge_data()) and sources.NOT_AVAILABLE in sources.open_mind_window()


# ---- 4 Models·GPU
def test_models_gpu_stub_says_no_servers():
    got = sources.models_gpu()
    assert got["servers"] == [] and got["note"] == "no model servers yet"
    s = models_gpu.ModelsGPU()
    data = loaded(s)
    assert "no model servers yet" in text(s.lines(data, 100, None))
    assert s.rows(data) == ["gpu", "memory", "servers"]
    assert s.act("open", "gpu").result() == s.doc("gpu")


# ---- 5 Context
def test_context_versions_restore_confirm():
    name = "log_summary"
    first = lucy_settings.doc_layers(name)["effective"]
    lucy_settings.set_doc(name, "version one")
    lucy_settings.set_doc(name, "version two")
    s = context.Context()
    data = loaded(s)
    assert name in s.rows(data) and "runbook" in s.rows(data)
    assert "✎ yours" in text(s.lines(data, 100, name))
    s.act("versions", name).result()
    data = loaded(s)
    found = [k for k in s.rows(data) if k.startswith(f"{name}@")]
    assert len(found) >= 2
    older = next(k for k in found if any("version one" == v["text"] for v in s.data["versions"][name] if f"{name}@v{v['version']}" == k))
    q, said = asked(s, "undo", older)
    assert name in q and "version" in q and "restored" in said
    assert lucy_settings.doc_layers(name)["effective"] == "version one"
    assert first   # the base text was there before the overrides
    path = s.act("diff", name).result()
    assert path == s.doc(name) and "version one" in path.read_text()


def test_context_save_goes_through_lucy_settings():
    s = context.Context()
    loaded(s)
    assert "saved" in s.save("log_summary", "edited in the leaf pane").result()
    assert lucy_settings.doc_layers("log_summary")["yours"] == "edited in the leaf pane"


# ---- 6 Knowledge
def test_knowledge_rows_and_mind_window_not_built():
    s = knowledge.Knowledge()
    data = loaded(s)
    assert s.rows(data) == ["librarian", "mind", "thoughts", "mind-window"]
    body = text(s.lines(data, 100, "mind-window"))
    assert "Mind window: not built" in body and "Librarian" in body
    assert sources.NOT_AVAILABLE in s.act("open", "mind-window").result()


# ---- 7 Settings
def test_settings_quick_edit_via_lucy_settings():
    s = settings.Settings()
    data = loaded(s)
    key = "lucytop.yaml:collector.floor_seconds"
    assert key in s.rows(data)
    assert s.initial("set", key) == str(lucy_config.get("collector.floor_seconds"))
    said = s.act("set", key, "123").result()
    assert "saved collector.floor_seconds = 123" in said
    lucy_config.reset()
    assert float(lucy_config.get("collector.floor_seconds")) == 123
    locked = next(e["key"] for e in data if not e["editable"])
    assert s.initial("set", locked) is None
    said = s.act("set", locked, "1").result()
    assert "locked" in said or "schema" in said
    loaded(s)
    assert "yours→ 123" in text(s.lines(s.data, 140, key))
    asked(s, "undo", key)
    lucy_config.reset()
    assert float(lucy_config.get("collector.floor_seconds")) != 123


def test_settings_find_filters_rows():
    s = settings.Settings()
    data = loaded(s)
    assert s.initial("find", None) == ""
    s.act("find", None, "floor_seconds").result()
    assert s.rows(data) == ["lucytop.yaml:collector.floor_seconds"]


# ---- 8 Plans
def test_plans_lists_luke_and_design_docs():
    folder = lucy_config.data_dir()/"plans"
    folder.mkdir(parents=True)
    (folder/"tidy-store.md").write_text("# Tidy the store\n\n- [ ] prune\n- [x] look\n")
    found = sources.plans()
    luke = [p for p in found if p["kind"] == "luke"]
    design = [p for p in found if p["kind"] == "design"]
    assert [p["name"] for p in luke] == ["tidy-store"]
    assert design and all("Plan" in p["path"].name.replace("Plane", "") for p in design)
    s = plans.Plans()
    data = loaded(s)
    assert s.rows(data)[0] == str(folder/"tidy-store.md")
    body = text(s.lines(data, 120, s.rows(data)[0]))
    assert "Luke's plans" in body and "Design docs and plans" in body and "tidy-store" in body
    assert s.doc(s.rows(data)[0]) == folder/"tidy-store.md"
    assert s.act("open", s.rows(data)[0]).result() == folder/"tidy-store.md"


# ---- merged with Set V: plans' step states and ? routing to Lucy
def test_plan_steps_and_ask_lucy_use_set_v(monkeypatch):
    import lucytop.plane.handoff as lucy_handoff
    import lucytop.ui.column as lucy_column
    lucy_handoff.save("tidy", "- [ ] one\n- [x] two\n")
    assert [s["state"] for s in sources.plan_steps(lucy_handoff.path("tidy"))] == ["waiting", "done"]
    assert [p["steps"] for p in sources.plans() if p["kind"] == "luke"][0][0]["text"] == "one"
    calls = []
    monkeypatch.setattr(lucy_column, "ask_lucy", lambda text, window, tmux=None: calls.append((text, window)) or "typed")
    assert sources.ask_lucy("about decision #3: ") == "typed" and calls == [("about decision #3: ", "control")]
