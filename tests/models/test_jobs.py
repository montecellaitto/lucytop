"""Model-server discovery and the collector jobs (models/jobs.py): registry bases, models.extra_ports and listening
sockets (a fake, bounded lsof, loopback included); rows keyed by identity; state() is Track R's data API. Fakes only."""
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"llm"))
from fake_server import FakeServer, GB  # noqa: E402
import conftest  # noqa: E402

import lucytop.models.jobs as jobs  # noqa: E402
import lucytop.plane.collector as lucy_collector  # noqa: E402
import lucytop.plane.store as lucy_store  # noqa: E402

CLOSED = conftest.CLOSED_BASE
CLOSED2 = f"http://127.0.0.1:{conftest._closed_port()}"


@pytest.fixture
def fakes():
    made = []
    def make():
        made.append(FakeServer())
        return made[-1]
    yield make
    for f in made:
        f.close()


@pytest.fixture
def registry(monkeypatch):
    def use(*entries):
        monkeypatch.setattr(jobs, "_entries", lambda: [dict(e) for e in entries])
    return use


def test_discover_registry_and_extra_ports(fakes, registry, settings):
    ollama, llama = fakes(), fakes()
    llama.ollama, llama.props = False, {"default_generation_settings": {"n_ctx": 4096}, "total_slots": 1}
    registry({"id": "ollama", "api": "ollama", "base": ollama.base}, {"id": "vllm", "api": "openai", "base": CLOSED+"/v1"})
    settings(**{"models.extra_ports": [llama.port]})
    found = {s["id"]: s for s in jobs.discover()}
    assert set(found) == {"ollama", "vllm", f"port-{llama.port}"}
    assert found["ollama"]["up"] and found["ollama"]["kind"] == "ollama"
    assert not found["vllm"]["up"] and found["vllm"]["error"]
    assert found[f"port-{llama.port}"]["kind"] == "llamacpp" and found[f"port-{llama.port}"]["base"] == f"http://127.0.0.1:{llama.port}/v1"
    # a registry base on the same port as an extra port is probed once
    settings(**{"models.extra_ports": [ollama.port]})
    assert [s["id"] for s in jobs.discover()] == ["ollama", "vllm"]


def fake_lsof(monkeypatch, tmp_path, listeners):
    """A fake lsof on PATH printing `lsof -F pcn` records for [(pid, command, address)]."""
    out = "".join(f"p{pid}\nc{cmd}\nn{addr}\n" for pid, cmd, addr in listeners)
    conftest.fake_tool(tmp_path/"bin", "lsof", code=0, out=out, err="")
    monkeypatch.setenv("PATH", f"{tmp_path/'bin'}:{os.environ['PATH']}")


def test_discover_from_listening_process(fakes, registry, monkeypatch, tmp_path):
    """Seam 4 I1: loopback listeners (127.0.0.1, ::1) are discovered from a bounded lsof read, with their pid."""
    srv = fakes()
    registry()
    fake_lsof(monkeypatch, tmp_path, [(4242, "ollama", f"127.0.0.1:{srv.port}"), (77, "postgres", "*:5432"),
                                      (88, "helms", "127.0.0.1:1")])
    (s,) = jobs.discover()
    assert s["id"] == f"ollama-{srv.port}" and s["pid"] == 4242 and s["up"] and s["kind"] == "ollama"
    # a registry server on that port gains the pid instead of a second entry, whatever the listener's name
    registry({"id": "ollama", "api": "ollama", "base": srv.base})
    fake_lsof(monkeypatch, tmp_path, [(4243, "Ollama Helper", f"[::1]:{srv.port}"), (4243, "Ollama Helper", f"127.0.0.1:{srv.port}")])
    (s,) = jobs.discover()
    assert s["id"] == "ollama" and s["pid"] == 4243
    # no lsof answer: discovery keeps the registry and loses only the pid
    fake_lsof(monkeypatch, tmp_path, [])
    (s,) = jobs.discover()
    assert s["id"] == "ollama" and "pid" not in s


def test_listener_hosts():
    assert jobs._host("*") == jobs._host("127.0.0.1") == jobs._host("[::]") == "127.0.0.1"
    assert jobs._host("[::1]") == "[::1]" and jobs._host("192.168.1.5") == "192.168.1.5"
    assert jobs._named("lm studio helper", ["lm studio"]) and not jobs._named("helms", ["lms"]) and jobs._named("lms", ["lms"])


def test_job_rows_keyed_by_identity(fakes, registry, settings):
    srv = fakes()
    srv.loaded = {"llama3": 4*GB}
    registry({"id": "ollama", "api": "ollama", "base": srv.base})
    rows = jobs.model_list()
    labels = [r[0] for r in rows]
    assert labels == ["ollama · llama3", "ollama · qwen3"]
    assert "loaded" in rows[0][1] and "mem 4.0 GB" in rows[0][1] and "not loaded" in rows[1][1]
    assert rows.records[0]["server"] == "ollama" and rows.records[0]["name"] == "llama3" and rows.records[0]["loaded"]
    host = lucy_store.local_host()
    with lucy_store.connect() as db:
        lucy_store.write(db, host, "model_list", rows, 30, kind="state")
        srv.loaded = {"llama3": 3*GB}            # memory and keep-alive are gauges: no change
        assert lucy_store.write(db, host, "model_list", jobs.model_list(), 30, kind="state") == 0
        srv.loaded = {"qwen3": 5*GB}             # load state is a change, matched by server · model
        assert lucy_store.write(db, host, "model_list", jobs.model_list(), 30, kind="state") == 2
        keys = sorted(r[0] for r in db.execute("SELECT label FROM changes WHERE job='model_list'"))
    assert keys == ["ollama · llama3", "ollama · qwen3"]
    rows = jobs.model_servers()
    assert [r[0] for r in rows] == ["Server · ollama"] and rows[0][1].startswith("up · ollama 0.5.1")
    assert rows.records[0]["caps"] == ["list", "loaded", "load", "unload", "opts", "pull", "remove"]


def test_down_server_row_not_error(registry):
    registry({"id": "ollama", "api": "ollama", "base": CLOSED}, {"id": "lmstudio", "api": "openai", "base": CLOSED2+"/v1"})
    rows, error = lucy_collector._run("model_servers", jobs.model_servers)
    assert error is None and [r[0] for r in rows] == ["Server · ollama", "Server · lmstudio"]
    assert all("not running" in r[1] and "Error" not in r[1] for r in rows)   # B66: never the raw exception
    rows, error = lucy_collector._run("model_list", jobs.model_list)
    assert error is None and rows == [("model_list", "No visible entries")]


def test_state_api_shape(fakes, registry, settings):
    srv = fakes()
    srv.loaded = {"qwen3": 5*GB}
    registry({"id": "ollama", "api": "ollama", "base": srv.base})
    settings(**{"models.free_mb_min": 4096, "models.light_free_mb_min": 1024})
    host = lucy_store.local_host()
    with lucy_store.connect() as db:
        lucy_store.write(db, host, "model_servers", jobs.model_servers(), 30, kind="state")
        lucy_store.write(db, host, "model_list", jobs.model_list(), 30, kind="state")
        lucy_store.write(db, host, "gpu", [("GPU", 12.0), ("Renderer", 10.0), ("Tiler", 9.0), ("GPU memory in use", "6.00 GiB")], 2)
        lucy_store.write(db, host, "memory", [("RAM estimate", 50.0), ("Active+wired+zip", "24.0 / 48.0 GiB"),
                                              ("Inactive", "6.00 GiB"), ("Free RAM", "2.00 GiB")], 2)
        got = jobs.state(db)
    assert set(got) == {"servers", "models", "gpu", "memory"}
    assert [s["id"] for s in got["servers"]] == ["ollama"] and got["servers"][0]["up"]
    qwen = next(m for m in got["models"] if m["name"] == "qwen3")
    assert qwen["server"] == "ollama" and qwen["loaded"] and qwen["mem_bytes"] == 5*GB and qwen["device"] == "gpu"
    assert got["gpu"]["GPU"] == 12.0 and got["gpu"]["GPU memory in use"] == "6.00 GiB"
    assert got["memory"] == {"total": 48*GB, "free": 8*GB, "threshold": 4096 << 20}
    with lucy_store.connect() as db:   # an empty store: the same shape, nothing known
        db.execute("DELETE FROM latest")
        db.commit()
        assert jobs.state(db) == {"servers": [], "models": [], "gpu": {}, "memory": {"total": None, "free": None, "threshold": 4096 << 20}}


def test_threshold_never_below_the_floor(settings):
    settings(**{"models.free_mb_min": 100, "models.light_free_mb_min": 2048})
    assert jobs.threshold() == 2048 << 20


@pytest.mark.slow
@pytest.mark.serial
def test_probe_bounded(fakes, registry, settings):
    srv = fakes()
    srv.probe_hang = 5
    registry({"id": "ollama", "api": "ollama", "base": srv.base})
    settings(**{"models.probe_timeout": 0.3, "models.discover_seconds": 1.0})
    began = time.monotonic()
    (s,) = jobs.discover()
    assert time.monotonic()-began < 2.0
    assert not s["up"] or not s["caps"]
