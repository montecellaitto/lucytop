import json
import time
import threading
import types

import pytest

import lucytop.core.config as lucy_config
import lucytop.llm.gateway as lucy_llm
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
from lucytop.llm.adapters.http import Ollama, OpenAICompatible
from fake_server import FakeServer


@pytest.fixture
def fake_server():
    server = FakeServer()
    yield server
    server.close()


@pytest.fixture
def use(monkeypatch):
    """use("ollama", adapter): put this adapter under a registry id for one test."""
    return lambda pid, adapter: monkeypatch.setitem(lucy_llm.ADAPTERS, pid, adapter)


def outcomes():
    lucy_journal.flush(2)
    with lucy_store.connect() as db:
        return [r[0] for r in db.execute("SELECT outcome FROM llm_calls ORDER BY rowid")]


def test_owner_endpoint_override_and_removal_update_existing_adapter(settings, monkeypatch, use):
    adapter = Ollama("http://127.0.0.1:1")
    use("ollama", adapter)
    monkeypatch.setattr(adapter, "available", lambda:(True, ""))
    settings(**{"models.server_bases":{"ollama":"http://127.0.0.1:24881"}})
    assert lucy_llm.available("ollama")[0]
    assert adapter.base == "http://127.0.0.1:24881"
    settings(**{"models.server_bases":{}})
    assert lucy_llm.available("ollama")[0]
    assert adapter.base == "http://127.0.0.1:1"


@pytest.mark.parametrize("function,accepted", [
    ({"name":"models", "arguments":{}}, True),
    ({"name":"models", "arguments":{"command":"touch forbidden"}}, False),
    ({"name":"run", "arguments":{}}, False),
])
def test_profile_probe_dispatches_only_exact_read_only_tool(function, accepted, monkeypatch, use):
    from lucytop.plane import api
    from lucytop.llm import tools
    def absent(*args, **kwargs):
        raise FileNotFoundError("no test daemon")
    monkeypatch.setattr(api, "Client", absent)
    use("ollama", Ollama("http://127.0.0.1:1"))
    monkeypatch.setattr(lucy_llm.lucy_http, "fetch", lambda *args: (200, {"message":{"tool_calls":[{"function":function}]}}))
    ran = []
    monkeypatch.setitem(tools.CATALOG, "models", tools.Tool("models", "test", "read", frozenset({"task"}), lambda:ran.append(True) or "OK"))
    assert lucy_llm.tool_probe("ollama", "test") is accepted
    assert ran == ([True] if accepted else [])
    assert outcomes() == ["ok"]


def test_registry_ids_unique_and_valid():
    reg = lucy_llm.registry()
    ids = [e["id"] for e in reg]
    assert ids == ["claude", "codex", "gemini", "ollama", "lmstudio", "llamacpp", "vllm"] and len(set(ids)) == len(ids)
    for e in reg:
        assert e["kind"] in ("cli", "http") and e["billing"] in ("subscription", "local", "metered", "unknown")
        if e["kind"] == "http":
            assert e["api"] in ("ollama", "openai") and e["probe"].startswith(e["base"])
            if e["api"] == "openai":
                assert isinstance(e["tools"], bool)
    assert set(lucy_llm.ADAPTERS) == set(ids)
    assert type(lucy_llm.ADAPTERS["claude"]).__name__ == "ClaudeCLI" and isinstance(lucy_llm.ADAPTERS["ollama"], Ollama)
    assert all(isinstance(lucy_llm.ADAPTERS[i], OpenAICompatible) for i in ("lmstudio", "llamacpp", "vllm"))
    assert all(a.caps <= lucy_llm.CAPS for a in lucy_llm.ADAPTERS.values())
    # Settings name registry ids; nothing defaults to an HTTP provider (the beta is Claude only).
    choices = lucy_config.schema()["lucytop.yaml:llm.profiles.*.provider"]["choices"]
    assert sorted(choices) == sorted(ids)
    assert {lucy_llm.profile(n)["provider"] for n in lucy_config.get("llm.profiles")} == {"claude"}
    bad = [{"id": "x", "name": "X", "kind": "cli", "billing": "local"}]*2
    with pytest.raises(ValueError, match="duplicate"):
        lucy_llm.registry(bad)
    for entry in ({"id": "x", "name": "X", "kind": "rpc", "billing": "local"},
                  {"id": "x", "name": "X", "kind": "http", "api": "grpc", "base": "http://127.0.0.1:1", "billing": "local"},
                  {"id": "x", "name": "X", "kind": "cli", "billing": "free"}):
        with pytest.raises(ValueError):
            lucy_llm.registry([entry])


def test_ollama_call_ok(fake_server, use):
    use("ollama", Ollama(fake_server.base))
    assert lucy_llm.available("ollama") == (True, "")
    r = lucy_llm.call("lazy_answer", "sys", "q " + "ghp_" + "a"*36, provider="ollama", model="llama3", source="lazy")
    assert r.ok and r.text == "OK" and (r.provider, r.model) == ("ollama", "llama3")
    chat = fake_server.chats()[-1]
    assert chat["path"] == "/api/chat" and chat["body"]["model"] == "llama3" and chat["body"]["stream"] is False
    assert chat["body"]["messages"][0] == {"role": "system", "content": "sys"} and "ghp_" not in json.dumps(chat["body"])
    assert not any(h.lower() in ("authorization", "x-api-key", "cookie") for h in chat["headers"])
    assert outcomes() == ["ok"]
    with lucy_store.connect() as db:
        assert [tuple(x) for x in db.execute("SELECT tokens_in, tokens_out, tokens_cache_read FROM llm_calls")] == [(11, 7, None)]


def test_openai_compatible_call_ok(fake_server, use):
    use("lmstudio", OpenAICompatible(fake_server.base+"/v1", tools=False))
    r = lucy_llm.call("lazy_answer", "sys", "q", provider="lmstudio", model="qwen3", source="lazy")
    assert r.ok and r.text == "OK" and not r.usage["truncated"]
    chat = fake_server.chats()[-1]
    assert chat["path"] == "/v1/chat/completions" and chat["body"]["model"] == "qwen3"
    assert chat["body"]["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "q"}]
    fake_server.reply = "x"*5000
    r = lucy_llm.call("test", "sys", "", provider="lmstudio", source="control")   # model None: the server's first model
    assert r.ok and r.text == "x"*1024 and r.usage["truncated"] and r.usage["out_bytes"] == 1024
    assert fake_server.chats()[-1]["body"]["model"] == "llama3"
    lucy_journal.flush(2)
    with lucy_store.connect() as db:
        assert [tuple(x) for x in db.execute("SELECT tokens_in, tokens_out, tokens_cache_read FROM llm_calls ORDER BY id")][0] == (13, 5, 4)


def test_http_caps_local_and_catalog(fake_server):
    ollama = Ollama(fake_server.base)
    assert ollama.available() == (True, "") and ollama.models == ["llama3", "qwen3"]
    assert ollama.caps_for("llama3") == {"notools", "json", "stream", "local"}
    assert ollama.caps_for("qwen3") == {"notools", "json", "stream", "local", "catalog"}
    assert OpenAICompatible(fake_server.base+"/v1", tools=True).caps_for("m") == {"notools", "json", "stream", "local", "catalog"}
    assert OpenAICompatible(fake_server.base+"/v1", tools=False).caps_for("m") == {"notools", "json", "stream", "local"}
    remote = OpenAICompatible("http://192.0.2.7:8000/v1", tools=False)   # TEST-NET: never contacted here
    assert "local" not in remote.caps_for("m")


def test_http_capability_reaches_check(fake_server, use, settings):
    use("ollama", Ollama(fake_server.base))
    settings(**{"llm.profiles.lazy_answer.provider": "ollama", "llm.profiles.lazy_answer.model": "llama3",
                "llm.profiles.lazy_answer.needs": ["notools", "catalog"]})
    assert lucy_llm.check("lazy_answer") == ["ollama lacks catalog (needed by lazy_answer)"]
    settings(**{"llm.profiles.lazy_answer.model": "qwen3"})
    lucy_llm.reset()
    assert lucy_llm.check("lazy_answer") == []


def test_http_needs_auth_unavailable(fake_server, use):
    fake_server.auth = True
    use("vllm", OpenAICompatible(fake_server.base+"/v1", tools=False))
    assert lucy_llm.available("vllm") == (False, "needs auth — not supported")
    r = lucy_llm.call("lazy_answer", "p", "{}", provider="vllm", source="lazy")
    assert r.outcome == "unavailable" and "needs auth — not supported" in r.error
    fake_server.auth = False
    lucy_llm.reset()
    assert lucy_llm.available("vllm") == (True, "")
    fake_server.auth = True   # the probe passed, the chat answers 401
    r = lucy_llm.call("lazy_answer", "p", "{}", provider="vllm", source="lazy")
    assert r.outcome == "unavailable" and r.error == "needs auth — not supported"
    assert not any(h.lower() == "authorization" for s in fake_server.seen for h in s["headers"])


def test_http_cancel_and_timeout(fake_server, use):
    use("ollama", Ollama(fake_server.base))
    fake_server.hang = 30
    handle = lucy_llm.start("lazy_answer", "p", "{}", provider="ollama", model="llama3", source="lazy")
    assert handle.poll() is None
    end = time.monotonic()+3
    while not any("chat" in s["path"] for s in fake_server.seen) and time.monotonic() < end:
        time.sleep(.01)   # the chat request has reached the server (and hangs there)
    began = time.monotonic()
    handle.cancel()
    r = handle.wait(3)
    assert r is not None and r.outcome == "cancelled" and time.monotonic()-began < 2
    began = time.monotonic()
    r = lucy_llm.call("lazy_answer", "p", "{}", provider="ollama", model="llama3", source="lazy", timeout=.5)
    assert r.outcome == "timeout" and time.monotonic()-began < 3
    handle = lucy_llm.start("lazy_answer", "p", "{}", provider="ollama", model="llama3", source="lazy")
    handle.cancel()   # before the connection is made: still cancelled
    assert handle.wait(3).outcome == "cancelled"
    assert outcomes() == ["cancelled", "timeout", "cancelled"]


def test_start_never_waits_on_a_hung_probe(fake_server, use, settings, fake_cli):
    """Route choice (availability and capability probes) runs on the Call's thread: start() returns at once."""
    fake_server.probe_hang = 30
    use("ollama", Ollama(fake_server.base))
    settings(**{"llm.probe_seconds": .5, "llm.profiles.lazy_answer.provider": "ollama",
                "llm.profiles.lazy_answer.fallbacks": ["claude"]})

    def start():
        began = time.monotonic()
        handle = lucy_llm.start("lazy_answer", "p", "{}", source="lazy")
        assert time.monotonic()-began < .05 and handle.poll() is None
        return handle
    r = start().wait(5)
    assert r.ok and r.provider == "claude" and r.text.strip() == "OK"   # the fallback, once the probe gave up
    lucy_llm.reset()
    settings(**{"llm.profiles.lazy_answer.fallbacks": []})
    r = start().wait(5)
    assert r.outcome == "unavailable" and r.provider == "ollama"
    lucy_llm.reset()
    handle = start()
    handle.cancel()   # while the route is still being chosen
    assert handle.wait(5).outcome == "cancelled" and not fake_server.chats()
    assert outcomes() == ["ok", "unavailable", "cancelled"]


def test_metered_fallback_refused(fake_server, use, settings, fake_cli, monkeypatch):
    down = FakeServer()
    down.close()   # nothing listens on its port any more
    use("ollama", Ollama(down.base))
    settings(**{"llm.profiles.lazy_answer.provider": "ollama", "llm.profiles.lazy_answer.fallbacks": ["claude:haiku"]})
    assert lucy_llm.billing("claude") == "subscription" and lucy_llm.billing("ollama") == "local"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert lucy_llm.billing("claude") == "metered"
    r = lucy_llm.call("lazy_answer", "p", "{}", source="lazy")
    assert r.outcome == "refused" and "fallback claude is metered; the profile must allow_metered" in r.error
    assert not fake_cli.stdin_seen() and outcomes() == ["refused"]
    settings(**{"llm.profiles.lazy_answer.fallbacks": [{"provider": "claude", "model": "haiku", "allow_metered": True}]})
    assert lucy_llm.route("lazy_answer") == [("ollama", None), ("claude", "haiku")]
    r = lucy_llm.call("lazy_answer", "p", "{}", source="lazy")
    assert r.ok and r.provider == "claude"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert lucy_llm.billing("vllm") == "metered" and lucy_llm.billing("claude") == "subscription"
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.setitem(lucy_llm.ADAPTERS, "vllm", OpenAICompatible("http://192.0.2.7:8000/v1", tools=False))
    assert lucy_llm.billing("vllm") == "metered"   # a non-loopback base
    assert lucy_llm.billing("codex") == "unknown" and lucy_llm.billing("nobody") == "unknown"


def test_metered_fallback_setting_validated():
    key = "lucytop.yaml:llm.profiles.lazy_answer.fallbacks"
    ok = ["ollama", "lmstudio:qwen3", {"provider": "claude", "model": "haiku", "allow_metered": True}]
    assert lucy_settings.validate(key, ok) == ok
    for bad in ([{"provider": "nobody"}], [{"provider": "claude", "model": "-x"}], [{"provider": "claude", "extra": 1}],
                [{"provider": "claude", "allow_metered": "yes"}], [3]):
        with pytest.raises(ValueError):
            lucy_settings.validate(key, bad)


def test_paused_source_refused(fake_cli, monkeypatch):
    import lucytop.plane.pause as lucy_pause
    import lucytop.plane.store as lucy_store
    with lucy_store.connect() as db:
        lucy_pause.on(db, "control")
    seen = []
    real = lucy_pause.blocks
    monkeypatch.setattr(lucy_pause, "blocks", lambda db, source: seen.append(source) or real(db, source))
    r = lucy_llm.call("log_summary", "p", "{}", source="task")
    assert r.outcome == "paused" and "paused" in r.error and not fake_cli.stdin_seen()
    r = lucy_llm.call("lazy_answer", "p", "{}", source="lazy")
    assert r.ok and seen == ["task"]   # a source the pause never covers reads nothing
    assert outcomes() == ["paused", "ok"]
    with lucy_store.connect() as db:
        lucy_pause.off(db, "control")
    assert lucy_llm.call("log_summary", "p", "{}", source="task").ok
    gate = threading.Event()
    monkeypatch.setattr(lucy_pause, "blocks", lambda db, source: gate.wait(10) and False)
    monkeypatch.setattr(lucy_llm, "PAUSE_WAIT", 0.05)
    began = time.monotonic()
    r = lucy_llm.call("log_summary", "p", "{}", source="task")   # a pause read that hangs counts as paused, bounded
    gate.set()
    assert r.outcome == "paused" and time.monotonic()-began < 2
    monkeypatch.setattr(lucy_pause, "blocks", lambda db, source: 1/0)
    assert lucy_llm.call("log_summary", "p", "{}", source="task").outcome == "paused"   # unreadable: fail closed


def test_plugin_entry_unavailable():
    for pid in ("codex", "gemini"):
        assert lucy_llm.available(pid) == (False, "plugin not installed")
    r = lucy_llm.call("lazy_answer", "p", "{}", provider="codex", source="lazy")
    assert r.outcome == "unavailable" and "codex: plugin not installed" in r.error


def test_registry_http_providers_closed_in_tests():
    """conftest points every registry HTTP provider at a closed loopback port: no test reaches a real model server."""
    for pid in ("ollama", "lmstudio", "llamacpp", "vllm"):
        ok, why = lucy_llm.available(pid)
        assert not ok and why.startswith("no server at http://127.0.0.1:")
