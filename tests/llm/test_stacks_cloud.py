"""The cloud boundary (plan 42 T3): a Stacks page whose kind is not in stacks.cloud_kinds (people/ by default), unless
its front matter says cloud: allowed, never reaches a non-loopback route: the gateway refuses fenced text there,
recall drops it unless the caller is local, and the recipes leave it out of a cloud-bound payload. Scratch HOME; fake
claude, fake model server; no network."""
import json
import threading

import pytest

import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.llm.gateway as lucy_llm
import lucytop.llm.recipes as recipes
from lucytop.knowledge.stacks import LOCAL_FENCE
from lucytop.llm.adapters.http import Ollama, OpenAICompatible
from fake_server import FakeServer

BODY = "the owner's sister lives in Quito"


@pytest.fixture
def fake_server():
    server = FakeServer()
    yield server
    server.close()


@pytest.mark.parametrize("case", ["claude", "codex", "gemini", "remote_http", "loopback_ollama", "local_then_cloud"])
def test_gateway_refuses_local_only_on_non_loopback(case, fake_server, settings, fake_cli, monkeypatch):
    fenced = f"{LOCAL_FENCE}\n> {BODY}"
    if case == "loopback_ollama":
        monkeypatch.setitem(lucy_llm.ADAPTERS, "ollama", Ollama(fake_server.base))
        assert lucy_llm.local_route("ollama")
        r = lucy_llm.call("lazy_answer", "p", fenced, source="lazy", provider="ollama")
        assert r.ok and r.provider == "ollama" and any(BODY in json.dumps(c) for c in fake_server.chats())
        return
    if case == "local_then_cloud":
        down = FakeServer()
        down.close()   # the local primary is down: the cloud fallback must not get the fenced text
        monkeypatch.setitem(lucy_llm.ADAPTERS, "ollama", Ollama(down.base))
        settings(**{"llm.profiles.lazy_answer.provider": "ollama", "llm.profiles.lazy_answer.fallbacks": ["claude"]})
        assert not lucy_llm.local_profile("lazy_answer")
        r = lucy_llm.call("lazy_answer", "p", fenced, source="lazy")
        assert r.outcome == "refused" and lucy_llm.KEPT_LOCAL in r.error and not fake_cli.stdin_seen()
        assert lucy_llm.call("lazy_answer", "p", BODY, source="lazy").provider == "claude"   # unfenced: the fallback runs
        settings(**{"llm.profiles.lazy_answer.fallbacks": []})
        assert lucy_llm.local_profile("lazy_answer")
        return
    provider = case
    if case == "remote_http":
        provider = "vllm"
        monkeypatch.setitem(lucy_llm.ADAPTERS, "vllm", OpenAICompatible("http://192.0.2.7:8000/v1", tools=False))
    assert not lucy_llm.local_route(provider)
    prompt, payload = (fenced, "{}") if case == "claude" else ("p", fenced)   # the fence counts in either
    r = lucy_llm.call("lazy_answer", prompt, payload, source="lazy", provider=provider)
    assert r.outcome == "refused" and lucy_llm.KEPT_LOCAL in r.error and not fake_cli.stdin_seen()


def _hit(kind, ref, **extra):
    return {"id": ref, "kind": kind, "ref": ref, "title": ref, "text": f"{ref}: {BODY}", "why": "keywords", "score": 1,
            "at": 0, "hard": False, **extra}


@pytest.mark.parametrize("source", ["recall", "stacks"])
def test_recipe_drops_excluded_kinds_for_cloud_profile(source, fake_server, settings, monkeypatch):
    """A cloud-bound profile's payload never carries an excluded page, whatever recall returns (a direct hit, a one-hop
    partner or a set member); a local profile carries it under LOCAL_FENCE, and that payload is refused on claude."""
    seen = []
    hits = [_hit("stack", "people/owner.md"), _hit("stack", "people/ana.md", stack_kind="people", cloud="allowed"),
            _hit("stack", "projects/beta.md"), _hit("memory", "m1"), _hit("stack", "people/sis.md", why="link"),
            _hit("stack", "sets/family.md", meta={"local_only": True})]
    monkeypatch.setattr(lucy_recall, "recall", lambda *a, **k: seen.append(k.get("local", False)) or hits)
    monkeypatch.setattr(recipes, "recipe", lambda name: {"budget_bytes": 100000, "sources": [
        {"source": source, "field": "f", "max_bytes": 8192}]})
    cloud = recipes.assemble("lazy_answer", "who is family")["f"]
    assert seen == [False] and LOCAL_FENCE not in cloud
    for ref, there in (("people/owner.md", False), ("people/ana.md", True), ("projects/beta.md", True), ("m1", True),
                       ("people/sis.md", False), ("sets/family.md", False)):
        assert (f"{ref}: {BODY}" in cloud) is there, ref
    monkeypatch.setitem(lucy_llm.ADAPTERS, "ollama", Ollama(fake_server.base))
    settings(**{"llm.profiles.lazy_answer.provider": "ollama", "llm.profiles.lazy_answer.fallbacks": []})
    local = recipes.assemble("lazy_answer", "who is family")["f"]
    assert seen == [False, True] and f"people/owner.md: {BODY}" in local
    head, *lines = local.splitlines()
    assert LOCAL_FENCE in head and lines[lines.index("> "+LOCAL_FENCE)+2].endswith(f"people/owner.md: {BODY}")
    r = lucy_llm.call("lazy_answer", "p", json.dumps({"f": local}, ensure_ascii=False), source="lazy", provider="claude")
    assert r.outcome == "refused" and lucy_llm.KEPT_LOCAL in r.error


CASES = [   # (library kind, ref, doc meta, may a cloud model see it)
    ("stack", "people/owner.md", {"stack_kind": "people"}, False),
    ("stack", "people/ana.md", {"stack_kind": "people", "cloud": "allowed"}, True),   # the owner's per-page opt-in
    ("stack", "projects/beta.md", {"stack_kind": "projects"}, True),
    ("stack", "archive/people/old.md", {}, False),       # the kind from the ref, archive included
    ("stack", "stack:0b7c", {}, False),                  # a Stacks hit whose kind can't be told: fail closed
    ("manual", "man:secret", {"local_only": True}, False),
    ("manual", "man:ls", {}, True),
]


@pytest.mark.parametrize("kind,ref,meta,cloud", CASES, ids=[c[1] for c in CASES])
def test_recall_local_flag_filters_excluded_kinds(kind, ref, meta, cloud):
    """Applied at recall, never at indexing: the doc is in the library either way; recall(local=False), the librarian's
    answer and the keyword fallback drop it when cloud_ok refuses it; local=True keeps it. cloud_ok is the one check
    later producers call per item (a partner, a set member, link text): a local route lets anything through."""
    db = lucy_library.connect()
    try:
        lucy_library.upsert_doc(db, {"id": ref, "ref": ref, "kind": kind, "source": kind, "title": "quito sister",
                                     "meta": meta}, [f"quito sister {BODY}"], model=None)
        assert db.execute("SELECT COUNT(*) FROM chunks WHERE doc=?", (ref,)).fetchone()[0] == 1
    finally:
        db.close()
    found = lambda hits: [h["id"] for h in hits] == [ref]
    for local in (False, True):
        reply = lucy_recall.answer({"query": "quito sister", "local": local}, lucy_library.path(), None, None,
                                   threading.Lock())
        assert found(reply["hits"]) is (cloud or local), (local, reply)
        assert found(lucy_recall.recall("quito sister", local=local)) is (cloud or local), local   # keyword fallback
    hit = _hit(kind, ref, meta=meta)
    assert lucy_stacks.cloud_ok(hit) is cloud and lucy_stacks.cloud_ok(hit, route="claude") is cloud
    assert lucy_stacks.cloud_ok(hit, route=["ollama"]) and lucy_stacks.cloud_ok(hit, route=["ollama", "claude"]) is cloud
