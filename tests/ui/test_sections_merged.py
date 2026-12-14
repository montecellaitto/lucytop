"""Plan 36 after merging plan 29 (knowledge, memories, mind) and Track M (model servers, GPU): Lucy Control's sections
read the real data; only Track K's Mind window stays stubbed. Old Control row behaviour (⚠ confirms) is kept through
needs_confirm."""
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.memory as lucy_memory
import lucytop.plane.actions as lucy_actions
import lucytop.plane.store as lucy_store
import lucytop.ui.control as control
import lucytop.ui.sources as sources
from lucytop.ui.sections import ai, knowledge, models_gpu, running
from tests.ui.test_lucy_control import LLAMA, MDOWN, MUP, QWEN, UP, librarian, store_models
from tests.ui.test_sections_a import asked, loaded, text


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


def test_only_track_k_stubs_remain():
    assert sources.STUBS == ("mind_window", "open_mind_window")
    assert sources.mind_window() is None and sources.NOT_AVAILABLE in sources.open_mind_window()


# ---- 4 Models·GPU (Track M)
def test_models_gpu_rows_and_keys(monkeypatch):
    store_models([MUP, MDOWN], [LLAMA, QWEN])
    s = models_gpu.ModelsGPU()
    data = loaded(s)
    rows = s.rows(data)
    assert rows[:4] == ["server:ollama", "model:ollama/llama3", "model:ollama/qwen3", "server:lmstudio"]
    body = text(s.lines(data, 160, "model:ollama/qwen3"))
    assert "llama3" in body and "not loaded" in body and "GPU memory in use" in body and "load threshold" in body
    done = []
    monkeypatch.setattr(control, "_model_light", lambda verb, server, model: done.append((verb, server, model)) or f"{verb}ed {model}")
    q, said = asked(s, "run", "model:ollama/qwen3")                 # g loads: behind ⚠ (run is destructive)
    assert "Load qwen3 on ollama" in q and said == "loaded qwen3"
    q, said = asked(s, "stop", "model:ollama/llama3")               # s unloads
    assert "Unload llama3 from ollama" in q and said == "unloaded llama3"
    assert done == [("load", "ollama", "qwen3"), ("unload", "ollama", "llama3")]
    assert s.question("run", "server:ollama").startswith("⊘") and "select a model" in s.question("run", "server:ollama")
    assert s.act("open", "model:ollama/llama3").result() == s.doc("model:ollama/llama3")


def test_models_gpu_server_start_files_a_command_after_confirm():
    store_models([dict(MUP, up=False, caps=[], error="no server at x")], [])
    s = models_gpu.ModelsGPU()
    loaded(s)
    assert s.needs_confirm("toggle", "server:ollama")              # o on a server asks first, as plan 34's view did
    q, said = asked(s, "toggle", "server:ollama")
    assert q.startswith("Start model server ollama?")
    with lucy_store.connect() as db:
        (a,) = lucy_actions.listing(db)
    assert a.kind == "command" and a.payload["command"].startswith("nohup ollama serve ") and f"#{a.id}" in said
    assert "Decisions" in said and "Command & Decisions" not in said


def test_models_gpu_no_servers_yet():
    store_models()
    s = models_gpu.ModelsGPU()
    data = loaded(s)
    assert "no model servers yet" in text(s.lines(data, 160, None)) and "GPU" in text(s.lines(data, 160, None))


# ---- 6 Knowledge (plan 29)
def test_knowledge_rows_and_librarian_keys(monkeypatch):
    librarian(monkeypatch, UP)
    s = knowledge.Knowledge()
    data = loaded(s)
    rows = s.rows(data)
    assert rows[0] == "librarian" and "index:manuals" in rows and rows.index("mind") < rows.index("thoughts")
    assert rows[-1] == "mind-window" and "memories" in rows
    body = text(s.lines(data, 160, "librarian"))
    assert "Librarian  " in body and "all-MiniLM-L6-v2" in body and "Mind window: not built" in body
    assert s.needs_confirm("toggle", "librarian") and "Turn the librarian" in s.question("toggle", "librarian")
    asks = []
    monkeypatch.setattr(control, "_reindex", lambda name: asks.append(name) or f"re-check {name or 'every indexer'}")
    monkeypatch.setattr(control, "librarian_running", lambda got, now=None: True)
    q, said = asked(s, "run", "index:manuals")
    assert "manuals" in q and asks == ["manuals"]
    asked(s, "run", "librarian")
    assert asks == ["manuals", None]
    monkeypatch.setattr(control, "librarian_running", lambda got, now=None: False)
    assert "not running" in s.question("run", "librarian")


def test_memories_and_asks(monkeypatch):
    librarian(monkeypatch)
    with lucy_store.connect() as db:
        mid = lucy_memory.remember("the NAS sleeps after 20 minutes", db=db)
        db.execute("INSERT INTO memory_asks(id, at, text, voice, state, expires) VALUES('ask:a1', ?, 'remember the backup window?', 'lucy', 'open', ?)",
                   (time.time(), time.time()+3600))
        db.commit()
    s = knowledge.Knowledge()
    data = loaded(s)
    rows = s.rows(data)
    assert "memories" in rows and "ask:a1" in rows
    body = text(s.lines(data, 160, "memories"))
    assert "1 active" in body and "remember the backup window?" in body
    doc = s.act("open", "memories").result()
    assert "the NAS sleeps after 20 minutes" in doc.read_text() and mid in doc.read_text()
    q, said = asked(s, "reject", "ask:a1")                          # x dismisses an ask, after ⚠
    assert "Dismiss" in q and "dismissed" in said
    with lucy_store.connect() as db:
        assert lucy_memory.asks(db) == []


# ---- 3 AI and 1 Running
def test_ai_librarian_role_and_running_rows(monkeypatch):
    librarian(monkeypatch, UP)
    store_models([MUP, MDOWN], [LLAMA])
    a = ai.AI()
    monkeypatch.setattr(control, "ai_data", lambda: {"profiles": [], "providers": [], "calls": []})
    data = loaded(a)
    assert "model all-MiniLM-L6-v2" in text(a.lines(data, 160, None))
    librarian(monkeypatch, dict(UP, keyword_only=True, reason="no model installed"))
    assert "keyword only: no model installed" in text(a.lines(loaded(a), 160, None))
    r = running.Running()
    monkeypatch.setattr(control, "load_services", lambda loaded=None: {"status": {}, "readings": {}, "watched": set(), "jobs": [],
                                                                         "metric": set(), "floor": 300})
    monkeypatch.setattr(control, "services_lines", lambda *a: ["Collector  x", "  y"])
    data = loaded(r)
    assert "1/2 servers up" in text(r.lines(data, 160, None))
