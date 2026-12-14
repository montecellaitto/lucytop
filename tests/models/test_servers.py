"""Model-server adapters (models/servers.py): one full Ollama adapter and one generic OpenAI-compatible adapter whose
capabilities come from the server's replies, never from its port. Only the fake HTTP server: no real ollama, no network."""
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"llm"))
from fake_server import FakeServer, GB  # noqa: E402

import lucytop.models.servers as servers  # noqa: E402

SECRET = "ghp_" + "a"*36


@pytest.fixture
def fake():
    server = FakeServer()
    yield server
    server.close()


def test_ollama_lists_and_loaded(fake):
    fake.loaded = {"llama3": 4*GB}
    o = servers.Ollama(fake.base)
    s = o.probe()
    assert s["up"] and s["kind"] == "ollama" and s["version"] == "0.5.1" and s["id"] == "ollama"
    assert set(s["caps"]) == set(servers.CAPS)
    models = {m["name"]: m for m in o.models()}
    assert set(models) == {"llama3", "qwen3"}
    assert models["llama3"]["size"] == 4*GB and models["llama3"]["quant"] == "Q4_K_M" and models["llama3"]["family"] == "llama"
    assert models["qwen3"]["ctx"] == 40960 and models["llama3"]["loaded"] and not models["qwen3"]["loaded"]
    (m,) = o.loaded()
    assert m["name"] == "llama3" and m["mem_bytes"] == 4*GB and m["device"] == "gpu" and m["keep_alive"]


def test_ollama_load_unload_keep_alive(fake):
    o = servers.Ollama(fake.base)
    assert "loaded" in o.load("qwen3", {"keep_alive": "10m", "num_ctx": 4096})
    sent = [s["body"] for s in fake.seen if s["path"] == "/api/generate"][-1]
    assert sent["keep_alive"] == "10m" and sent["options"] == {"num_ctx": 4096} and "prompt" not in sent
    assert [m["name"] for m in o.loaded()] == ["qwen3"]
    assert "unloaded" in o.unload("qwen3")
    assert [s["body"] for s in fake.seen if s["path"] == "/api/generate"][-1]["keep_alive"] == 0
    assert o.loaded() == []
    with pytest.raises(ValueError, match="option"):
        o.load("qwen3", {"seed": 1})


def test_ollama_pull_streams_progress_and_stops(fake):
    fake.pull_lines = [{"status": "pulling manifest"}, {"status": "downloading", "total": 100, "completed": 25},
                       {"status": "downloading", "total": 100, "completed": 100}, {"status": "success"}]
    o, seen = servers.Ollama(fake.base), []
    assert "pulled" in o.pull("phi4", seen.append, threading.Event())
    assert seen == [0.25, 1.0]
    assert [s["body"] for s in fake.seen if s["path"] == "/api/pull"][-1] == {"model": "phi4", "stream": True}
    # an error line fails the pull
    fake.pull_lines = [{"error": "pull model manifest: file does not exist"}]
    with pytest.raises(RuntimeError, match="does not exist"):
        o.pull("nope", seen.append, threading.Event())
    # stop: the stream is closed between lines and the pull says so
    fake.pull_lines, fake.pull_gap = [{"status": "downloading", "total": 10, "completed": i} for i in range(1, 10)], 5
    stop, got = threading.Event(), []
    def progress(f):
        got.append(f)
        stop.set()
    assert o.pull("phi4", progress, stop) == "stopped"
    assert got == [0.1]
    # remove
    assert "removed" in o.remove("llama3")
    assert fake.paths("DELETE") == ["/api/delete"] and "llama3" not in fake.models


def test_openai_compat_lists_only(fake):
    fake.ollama = False
    c = servers.OpenAICompat(fake.base+"/v1", "vllm")
    s = c.probe()
    assert s["up"] and s["kind"] == "openai" and s["caps"] == ["list"]
    assert [m["name"] for m in c.models()] == ["llama3", "qwen3"]
    for verb, args in (("load", ("llama3", {})), ("unload", ("llama3",)), ("remove", ("llama3",)),
                       ("pull", ("llama3", lambda f: None, threading.Event())), ("loaded", ())):
        with pytest.raises(servers.Unsupported, match="not supported by vllm"):
            getattr(c, verb)(*args)


def test_llamacpp_props_sets_ctx_and_slots(fake):
    fake.ollama, fake.models = False, ["qwen3"]
    fake.props = {"default_generation_settings": {"n_ctx": 16384}, "total_slots": 4, "model_path": "/m/qwen3.gguf"}
    fake.slots = [{"id": 0, "is_processing": True}, {"id": 1, "is_processing": False}]
    c = servers.OpenAICompat(fake.base+"/v1", "llamacpp")
    s = c.probe()
    assert s["kind"] == "llamacpp" and set(s["caps"]) == {"list", "loaded"} and s["slots"] == {"total": 4, "busy": 1}
    (m,) = c.models()
    assert m["ctx"] == 16384 and m["loaded"]
    assert [x["name"] for x in c.loaded()] == ["qwen3"]


def test_lmstudio_loaded_state(fake):
    fake.ollama, fake.lmstudio = False, {"llama3": "loaded", "qwen3": "not-loaded"}
    c = servers.OpenAICompat(fake.base+"/v1", "lmstudio")
    s = c.probe()
    assert s["kind"] == "lmstudio" and set(s["caps"]) == {"list", "loaded"}
    models = {m["name"]: m for m in c.models()}
    assert models["llama3"]["loaded"] and not models["qwen3"]["loaded"] and models["qwen3"]["quant"] == "Q4_0"
    assert models["qwen3"]["ctx"] == 40960
    assert [m["name"] for m in c.loaded()] == ["llama3"]


def test_caps_from_replies_not_ports(fake):
    # an openai-only server where the registry says ollama: identify() finds what answers, flags from replies
    fake.ollama = False
    a = servers.identify({"id": "ollama", "api": "ollama", "base": fake.base})
    s = a.probe()
    assert s["kind"] == "openai" and s["caps"] == ["list"] and s["id"] == "ollama"
    with pytest.raises(servers.Unsupported, match="not supported by ollama"):
        a.load("llama3", {})
    # the Ollama adapter itself on that server: up, no caps, every verb unsupported, nothing crashes
    o = servers.Ollama(fake.base)
    assert o.probe()["caps"] == []
    with pytest.raises(servers.Unsupported, match="not supported by ollama"):
        o.unload("llama3")
    # an ollama server on an "openai" port is still ollama
    fake.ollama = True
    assert servers.identify({"id": "vllm", "api": "openai", "base": fake.base+"/v1"}).probe()["kind"] == "ollama"
    # nothing listening: down, never an exception
    fake.close()
    down = servers.identify({"id": "ollama", "api": "ollama", "base": fake.base}).probe()
    assert not down["up"] and down["error"]


def test_auth_reply_needs_auth(fake):
    fake.auth = True
    for a in (servers.Ollama(fake.base), servers.OpenAICompat(fake.base+"/v1", "lmstudio")):
        s = a.probe()
        assert not s["up"] and s["error"] == "needs auth — not supported"
    assert all("Authorization" not in s["headers"] for s in fake.seen)


def test_replies_masked(fake):
    fake.models, fake.sizes = [f"m-{SECRET}"], {}
    fake.version = SECRET
    o = servers.Ollama(fake.base)
    s = o.probe()
    assert SECRET not in str(s) and SECRET not in str(o.models())
    fake.pull_lines = [{"error": f"denied {SECRET}"}]
    with pytest.raises(RuntimeError) as exc:
        o.pull("x", lambda f: None, threading.Event())
    assert SECRET not in str(exc.value)


def test_adapter_from_registry_entry():
    assert isinstance(servers.adapter({"id": "ollama", "kind": "http", "api": "ollama", "base": "http://127.0.0.1:1"}), servers.Ollama)
    a = servers.adapter({"id": "lmstudio", "kind": "http", "api": "openai", "base": "http://127.0.0.1:1/v1"})
    assert isinstance(a, servers.OpenAICompat) and a.id == "lmstudio"
    with pytest.raises(ValueError):
        servers.adapter({"id": "claude", "kind": "cli"})
