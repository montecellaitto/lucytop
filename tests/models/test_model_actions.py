"""Light and heavy model actions (models/actions.py), the catalog and ALLOWED, and the task runner carrying out
approved standalone model actions. Fakes only: the fake HTTP server, a fake memory reading, no real process is
started or signalled."""
import json
import os
import signal
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"llm"))
from fake_server import FakeServer, GB  # noqa: E402
import conftest  # noqa: E402

import lucytop.core.config as lucy_config  # noqa: E402
import lucytop.llm.tools as tools  # noqa: E402
import lucytop.lucy.drafts as lucy_drafts  # noqa: E402
import lucytop.lucy.mcp as lucy_mcp  # noqa: E402
import lucytop.lucy.panes as lucy_panes  # noqa: E402
import lucytop.models.actions as model_actions  # noqa: E402
import lucytop.models.jobs as jobs  # noqa: E402
import lucytop.plane.actions as actions  # noqa: E402
import lucytop.plane.journal as lucy_journal  # noqa: E402
import lucytop.plane.pause as lucy_pause  # noqa: E402
import lucytop.plane.store as lucy_store  # noqa: E402
import lucytop.plane.tasks as lucy_tasks  # noqa: E402

CLOSED = conftest.CLOSED_BASE


def memory_rows(free_gb, inactive_gb=0.0, total_gb=48.0):
    return [("Active+wired+zip", f"20.0 / {total_gb:.1f} GiB"), ("Inactive", f"{inactive_gb:.2f} GiB"), ("Free RAM", f"{free_gb:.2f} GiB")]


@pytest.fixture
def fake(monkeypatch, settings):
    server = FakeServer()
    monkeypatch.setattr(jobs, "_entries", lambda: [{"id": "ollama", "api": "ollama", "base": server.base},
                                                   {"id": "vllm", "api": "openai", "base": CLOSED+"/v1"}])
    settings(**{"models.free_mb_min": 4096, "models.light_free_mb_min": 1024})
    monkeypatch.setattr(model_actions, "_memory_rows", lambda: memory_rows(20.0, 4.0))   # 24 GiB free + inactive
    yield server
    server.close()


@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


def model_rows(db):
    return [a for a in actions.listing(db, states=None) if a.kind == "model"]


def run_models(db, runner=None):
    """One runner step, then wait for the model threads it started and collect them with a second step."""
    runner = runner or lucy_tasks.Runner("h")
    runner.step(db)
    for thread, _ in list(runner.model_runs.values()):
        thread.join(10)
    runner.step(db)
    return runner


def test_light_load_free_for_lucy(fake, db):
    out = model_actions.light("load", "ollama", "llama3", {"num_ctx": 4096}, "lucy")
    assert out.startswith("OK: loaded llama3") and "llama3" in fake.loaded
    assert [s["body"]["options"] for s in fake.seen if s["path"] == "/api/generate"] == [{"num_ctx": 4096}]
    assert model_rows(db) == []
    assert model_actions.light("unload", "ollama", "llama3", None, "lucy").startswith("OK: unloaded") and not fake.loaded
    lucy_journal.flush(2)
    texts = [r[0] for r in db.execute("SELECT text FROM journal WHERE kind='action' AND source='lucy-claude'")]
    assert any("load llama3 on ollama" in t for t in texts)
    # not supported, not running: said, never raised
    assert model_actions.light("load", "ollama", "llama3", {"seed": 1}, "lucy").startswith("Error: unknown option seed")
    assert model_actions.light("load", "vllm", "x", None, "lucy") == "Error: server not running"


def test_load_below_threshold_becomes_decision(fake, db, monkeypatch):
    monkeypatch.setattr(model_actions, "_memory_rows", lambda: memory_rows(4.0, 3.0))   # 7 GiB; llama3 is 4, threshold 4
    out = model_actions.light("load", "ollama", "llama3", None, "lucy")
    assert out.startswith("Decision #") and "llama3" not in fake.loaded
    (a,) = model_rows(db)
    assert a.state == "proposed" and a.risk == "spends" and a.payload["verb"] == "load" and a.payload["server"] == "ollama"
    # an unknown size is a Decision too, whatever the memory
    monkeypatch.setattr(model_actions, "_memory_rows", lambda: memory_rows(40.0))
    fake.sizes["qwen3"] = 0
    assert model_actions.light("load", "ollama", "qwen3", None, "lucy").startswith("Decision #") and "qwen3" not in fake.loaded
    # an unreadable memory reading is a Decision
    monkeypatch.setattr(model_actions, "_memory_rows", lambda: [])
    assert model_actions.light("load", "ollama", "llama3", None, "lucy").startswith("Decision #")
    assert not [s for s in fake.seen if s["path"] == "/api/generate"]


def test_heavy_always_decision_with_risk(fake, db):
    pull = model_actions.heavy("pull", "ollama", "phi4", "lucy")
    remove = model_actions.heavy("remove", "ollama", "llama3", "lucy")
    a, b = actions.get(db, pull), actions.get(db, remove)
    assert (a.kind, a.risk, b.kind, b.risk) == ("model", "spends", "model", "deletes")
    assert a.args_hash == actions.digest({"verb": "pull", "server": "ollama", "model": "phi4"})
    assert not [s for s in fake.seen if s["path"] in ("/api/pull", "/api/delete")]
    with pytest.raises(ValueError):
        model_actions.heavy("load", "ollama", "llama3", "lucy")
    with pytest.raises(ValueError, match="no model server"):
        model_actions.heavy("pull", "nope", "x", "lucy")


def test_heavy_rechecks_live_before_run(fake, db):
    i = model_actions.heavy("remove", "ollama", "llama3", "lucy")
    actions.decide(db, i, "approve", "control")
    fake.close()                                    # the server dies between the Decision and its run
    runner = run_models(db)
    a = actions.get(db, i)
    assert a.state == "failed" and a.note == "server not running"
    run_models(db, runner)                          # never retried
    assert actions.get(db, i).state == "failed" and runner.model_runs == {}


def test_approved_pull_streams_progress(fake, db):
    fake.pull_lines = [{"status": "downloading", "total": 10, "completed": 5}, {"status": "success"}]
    i = model_actions.heavy("pull", "ollama", "phi4", "lucy")
    actions.decide(db, i, "approve", "control")
    run_models(db)
    a = actions.get(db, i)
    assert a.state == "done" and "pulled phi4" in a.note
    events = [json.loads(r[0]) for r in db.execute("SELECT payload FROM events WHERE topic='models.pull'")]
    assert events and events[0]["fraction"] == 0.5 and events[0]["action"] == i


def test_paused_blocks_loads_and_carry(fake, db):
    lucy_pause.on(db, "control")
    assert model_actions.light("load", "ollama", "llama3", None, "lucy").startswith("Error: paused")
    assert model_actions.light("unload", "ollama", "llama3", None, "lucy").startswith("Error: paused")
    i = model_actions.heavy("remove", "ollama", "qwen3", "lucy")
    actions.decide(db, i, "approve", "control")
    runner = run_models(db)
    assert actions.get(db, i).state == "approved" and "qwen3" in fake.models
    lucy_pause.off(db, "control")
    run_models(db, runner)
    assert actions.get(db, i).state == "done" and "qwen3" not in fake.models


def test_server_start_fixed_argv_only(fake, db, monkeypatch):
    with pytest.raises(ValueError, match="already running"):
        model_actions.heavy("start", "ollama", None, "lucy")
    fake.close()
    i = model_actions.heavy("start", "ollama", None, "lucy")
    a = actions.get(db, i)
    folder = lucy_config.data_dir()/"models"
    assert a.kind == "command" and a.risk == "spends" and a.payload["model_server"] == "ollama"
    assert a.payload["command"].startswith("ollama serve >>") and a.payload["command"].endswith(".pid'")
    assert str(folder/"ollama.log") in a.payload["command"] and str(folder/"ollama.pid") in a.payload["command"]
    assert folder.is_dir() and (folder.stat().st_mode & 0o777) == 0o700
    typed = []
    monkeypatch.setattr(lucy_mcp, "lazy_put", lambda text: typed.append(text) or "OK")
    actions.decide(db, i, "approve", "control")     # a command: handed to Lazy, never run by LucyTop
    assert typed == [a.payload["command"]]
    with pytest.raises(ValueError, match="no model server"):
        model_actions.heavy("start", "ollama; rm -rf ~", None, "lucy")
    with pytest.raises(ValueError, match="not supported"):
        model_actions.heavy("start", "vllm", None, "lucy")   # never seen up: its kind (and argv) is unknown


def started(db, pid, server="ollama"):
    """The owner started it through LucyTop's Lazy command: a done start command, then its pid file."""
    i = actions.propose(db, "command", "start model server ollama", "spends", "lucy",
                        {"command": "ollama serve", "model_server": server, "verb": "start"})
    actions.approve(db, i, "control")
    actions.start(db, i)
    actions.finish(db, i, True, note="handed to Lazy")
    folder = lucy_config.data_dir()/"models"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder/f"{server}.pid"
    path.write_text(f"{pid}\n")
    future = time.time()+1
    os.utime(path, (future, future))


def test_stop_refuses_foreign_pid(fake, db, monkeypatch):
    sent = []
    monkeypatch.setattr(model_actions, "_signal", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(model_actions, "_alive", lambda pid: True)
    # not started through LucyTop and no pid known: refused
    with pytest.raises(ValueError, match="no pid known"):
        model_actions.heavy("stop", "ollama", None, "lucy")
    # a pid known from discovery but not started through LucyTop: a command handed to the owner, never a kill here
    monkeypatch.setattr(jobs, "listening", lambda db=None: [("ollama", 4321, fake.port)])
    a = actions.get(db, model_actions.heavy("stop", "ollama", None, "lucy"))
    assert a.kind == "command" and a.payload["command"] == "kill -TERM 4321" and a.risk == "deletes"
    # started through LucyTop's Lazy command: a model action; the live argv[0] check refuses a foreign process
    started(db, 999991)
    i = model_actions.heavy("stop", "ollama", None, "lucy")
    a = actions.get(db, i)
    assert a.kind == "model" and a.risk == "deletes" and a.payload["pid"] == 999991
    actions.decide(db, i, "approve", "control")
    monkeypatch.setattr(model_actions, "_argv0", lambda pid: "/usr/bin/python3")
    run_models(db)
    a = actions.get(db, i)
    assert a.state == "failed" and "is not ollama" in a.note and sent == []
    # the same check passing: SIGTERM to that pid only
    i = model_actions.heavy("stop", "ollama", None, "lucy")
    actions.decide(db, i, "approve", "control")
    monkeypatch.setattr(model_actions, "_argv0", lambda pid: "/opt/homebrew/bin/ollama")
    run_models(db)
    assert actions.get(db, i).state == "done" and sent == [(999991, signal.SIGTERM)]
    assert not (lucy_config.data_dir()/"models"/"ollama.pid").exists()


def test_stop_refuses_a_pid_file_older_than_its_start(fake, db, monkeypatch):
    monkeypatch.setattr(model_actions, "_alive", lambda pid: True)
    started(db, 999992)
    path = lucy_config.data_dir()/"models"/"ollama.pid"
    os.utime(path, (1, 1))                             # written before the start was handed over: not proof
    with pytest.raises(ValueError, match="no pid known"):
        model_actions.heavy("stop", "ollama", None, "lucy")


def test_defaults_are_drafts(fake, db):
    draft = model_actions.defaults("ollama", "llama3", {"num_ctx": 8192, "keep_alive": "30m"})
    assert draft.kind == "setting" and draft.target == "lucytop.yaml:models.defaults"
    assert "ollama · llama3" in draft.text and "num_ctx=8192" in draft.text
    assert lucy_config.get("models.defaults") == {}
    assert [a.kind for a in actions.listing(db)] == ["draft"]
    with pytest.raises(ValueError):
        model_actions.defaults("ollama", "llama3", {"seed": 1})


def test_saved_defaults_apply_to_a_load(fake, db, settings):
    settings(**{"models.defaults": {"ollama · llama3": "num_ctx=2048 keep_alive=5m"}})
    model_actions.light("load", "ollama", "llama3", None, "lucy")
    body = [s["body"] for s in fake.seen if s["path"] == "/api/generate"][-1]
    assert body["options"] == {"num_ctx": 2048} and body["keep_alive"] == "5m"


BEFORE = ("snapshot", "inspect", "report", "layout", "brief", "summary", "changes", "events", "read_pane", "lazy_feed",
          "focus", "zoom", "dashboard_key", "dashboard_click", "restart_pane", "fix_layout", "runbook", "runbook_save",
          "propose", "drafts", "current", "decisions", "tasks", "task_run", "task_cancel", "providers", "preview",
          "chains", "chain_run", "chain_propose")


def test_allowed_gains_exactly_models_load_unload():
    gained = set(lucy_panes.ALLOWED) - {"mcp__lucytop__"+n for n in BEFORE}
    assert gained == {"mcp__lucytop__models", "mcp__lucytop__model_load", "mcp__lucytop__model_unload"}
    assert lucy_panes.ALLOWED == tools.allowed("lucy")
    assert tools.CATALOG["models"].grade == "read" and tools.CATALOG["models"].roles == {"lucy", "luke", "task"}
    for name in ("model_load", "model_unload"):
        assert tools.CATALOG[name].grade == "light" and tools.CATALOG[name].roles == {"lucy"}
    for name in ("model_pull", "model_remove", "server_start", "server_stop"):
        assert tools.CATALOG[name].grade == "heavy" and "mcp__lucytop__"+name not in lucy_panes.ALLOWED
    assert {"model_remove", "server_stop"} <= tools.DELETES


def test_lucy_tools_wired(fake, db):
    assert lucy_mcp.model_load("ollama", "llama3").startswith("OK: loaded")
    assert lucy_mcp.model_pull("ollama", "phi4").startswith("OK: decision #")
    assert "Error" in lucy_mcp.server_start("vllm")
    with lucy_store.connect() as d:
        lucy_store.write(d, lucy_store.local_host(), "model_servers", jobs.model_servers(), 30, kind="state")
    assert "ollama" in lucy_mcp.models() and "up" in lucy_mcp.models()
