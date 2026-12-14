"""The Ollama embedding switch (plan 35 T3): Ollama.embed over loopback only and bounded, knowledge.embedder
minilm|ollama|none, and the per-kind switch that is built beside the old vectors and swaps when complete, only after the
owner's model Decision. Fakes only: FakeEmbedder, tests/llm/fake_server.py (127.0.0.1:0), a scratch store."""
import http.client
import time

import numpy as np
import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.embed as lucy_embed
import lucytop.knowledge.library as lucy_library
import lucytop.llm.gateway as lucy_llm
import lucytop.plane.actions as lucy_actions
import lucytop.plane.store as lucy_store
from lucytop.llm.adapters.http import Ollama
from tests.knowledge.conftest import FakeEmbedder
from tests.llm.fake_server import FakeServer


class OtherEmbedder(FakeEmbedder):
    """A second model: the same token hashing, another model name (its vectors never mix with fake-384's)."""
    model = "other-384"


@pytest.fixture
def server():
    s = FakeServer()
    yield s
    s.close()


@pytest.fixture
def kdb(library_dir):
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    yield db
    db.close()


@pytest.fixture
def sdb():
    db = lucy_store.open_db()
    yield db
    db.close()


def settings(monkeypatch, **values):
    real = lucy_config.get
    values = {k.replace("__", "."): v for k, v in values.items()}
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: values[key] if key in values else real(key, *a))


def add_docs(kdb, emb, kind, n, at=1.0):
    for i in range(n):
        doc = {"id": f"{kind}:{i}", "ref": f"{kind}:{i}", "kind": kind, "source": "test", "title": f"{kind} {i}", "at": at}
        missing = lucy_library.upsert_doc(kdb, doc, [f"{kind} text number {i} about ports and disks"], model=emb.model)
        if missing:
            lucy_library.put_vecs(kdb, emb.model, missing, emb.embed(list(lucy_library.texts(kdb, missing).values())))


def models_of(kdb, kind):
    return {r[0]: r[1] for r in kdb.execute("SELECT v.model, COUNT(*) FROM chunks c JOIN vecs v ON v.hash=c.hash "
                                            "WHERE c.kind=? GROUP BY v.model", (kind,))}


# ---- the adapter --------------------------------------------------------------------------------------------------

def test_ollama_embed_adapter_loopback_only(server):
    rows = Ollama(server.base).embed(["ports and disks", "ports"], "nomic-embed-text", timeout=2)
    assert len(rows) == 2 and all(len(r) == server.embed_dim for r in rows)
    seen = server.embeds()[-1]
    assert seen["method"] == "POST" and seen["body"] == {"model": "nomic-embed-text", "input": ["ports and disks", "ports"]}
    assert Ollama(server.base).embed([], "m") == [] and len(server.embeds()) == 1   # nothing to embed: no request
    before = len(server.seen)
    for base in ("http://10.0.0.5:11434", "http://example.com:11434", "https://192.168.1.2"):
        with pytest.raises(ValueError, match="loopback"):
            Ollama(base).embed(["secret text"], "m", timeout=1)
    assert len(server.seen) == before   # refused before any connection
    server.embed_hang = 5
    start = time.monotonic()
    with pytest.raises((OSError, http.client.HTTPException)):
        Ollama(server.base).embed(["slow"], "m", timeout=0.2)   # bounded: the read times out
    assert time.monotonic()-start < 3
    server.embed_hang, server.auth = 0, True
    with pytest.raises(ValueError, match="needs auth"):
        Ollama(server.base).embed(["x"], "m", timeout=2)


def test_load_reads_knowledge_embedder(monkeypatch, server):
    settings(monkeypatch, knowledge__embedder="none")
    assert lucy_embed.load() is None and "none" in lucy_embed.reason() and "keyword-only" in lucy_embed.reason()
    settings(monkeypatch, knowledge__embedder="ollama", knowledge__ollama_model="nomic-embed-text")
    monkeypatch.setattr(lucy_llm.ADAPTERS["ollama"], "base", server.base)
    emb = lucy_embed.load()
    assert isinstance(emb, lucy_embed.OllamaEmbedder) and emb.model == "ollama:nomic-embed-text" and emb.dim == 0
    rows = emb.embed(["restart the docker daemon", "docker"])
    assert emb.dim == server.embed_dim and rows.shape == (2, server.embed_dim) and rows.dtype == np.float32
    assert np.allclose(np.linalg.norm(rows, axis=1), 1.0, atol=1e-5)
    assert lucy_embed.load("ollama") is emb   # kept, so its dim stays known
    server.embed_dim = 4
    with pytest.raises(ValueError, match="dimensions"):
        emb.embed(["another size"])
    monkeypatch.setattr(lucy_llm.ADAPTERS["ollama"], "base", "http://10.1.2.3:11434")
    assert lucy_embed.load("ollama") is None and "not loopback" in lucy_embed.reason()


# ---- the switch ----------------------------------------------------------------------------------------------------

def test_switch_needs_model_decision(kdb, sdb):
    fast, other = FakeEmbedder(), OtherEmbedder()
    add_docs(kdb, fast, "manual", 3)
    i = lucy_embed.propose_switch(kdb, sdb, {"manual": "other"})
    a = lucy_actions.get(sdb, i)
    assert a.kind == "model" and a.state == "proposed" and a.payload["verb"] == "reembed" and a.risk == "spends"
    assert a.payload["moves"] == {"manual": "other"} and "manual → other" in a.title
    assert lucy_embed.propose_switch(kdb, sdb, {"manual": "other"}) == i   # the same wish: the same Decision
    assert lucy_embed.propose_switch(kdb, sdb, {"app": "other"}) is None   # one switch at a time
    for _ in range(3):   # waiting on the owner: nothing embedded, nothing swapped
        assert lucy_embed.step_switch(kdb, sdb, {"other": other}) is None
    assert models_of(kdb, "manual") == {"fake-384": 3} and lucy_embed.active(kdb) == {}
    with pytest.raises(ValueError):   # Lucy never approves a model action
        lucy_actions.decide(sdb, i, "approve", "lucy-prompt")
    lucy_actions.decide(sdb, i, "reject", "control")
    assert lucy_embed.step_switch(kdb, sdb, {"other": other}) == "declined"
    st = lucy_embed.switching(kdb)
    assert st["switch"] is None and st["declined"]["moves"] == {"manual": "other"} and st["active"] == {}
    assert lucy_embed.propose_switch(kdb, sdb, {"manual": "other"}) is None   # declined: not asked again for the same
    assert models_of(kdb, "manual") == {"fake-384": 3}


def test_embedder_switch_swaps_when_complete(kdb, sdb):
    fast, other = FakeEmbedder(), OtherEmbedder()
    add_docs(kdb, fast, "manual", 5)
    i = lucy_embed.propose_switch(kdb, sdb, {"manual": "other"})
    lucy_actions.decide(sdb, i, "approve", "control")
    calls = {"n": 0}

    def stop_after_one():
        calls["n"] += 1
        return calls["n"] > 1
    assert lucy_embed.step_switch(kdb, sdb, {"other": other}, stop_after_one, batch=2) is None
    assert lucy_actions.get(sdb, i).state == "done"   # the runner never carries it; the librarian tracks the work
    st = lucy_embed.switching(kdb, {"other": other})
    assert st["switch"]["state"] == "building" and st["progress"] == {"manual": {"have": 2, "total": 5}}
    assert lucy_embed.active(kdb) == {}   # the old vectors keep serving until the new set is complete
    assert models_of(kdb, "manual") == {"fake-384": 5, "other-384": 2}
    assert lucy_embed.step_switch(kdb, sdb, {}, batch=2) is None   # its embedder can't run now: waits
    assert lucy_embed.step_switch(kdb, sdb, {"other": other}, batch=2) == "swapped"
    assert lucy_embed.active(kdb) == {"manual": "other"} and lucy_embed.switching(kdb)["switch"] is None
    assert models_of(kdb, "manual") == {"fake-384": 5, "other-384": 5}   # built beside: the old set is still there


def test_switch_kind_reembeds_only_that_kind(kdb, sdb):
    fast, other = FakeEmbedder(), OtherEmbedder()
    add_docs(kdb, fast, "manual", 3)
    add_docs(kdb, fast, "app", 4)
    lucy_actions.decide(sdb, lucy_embed.propose_switch(kdb, sdb, {"manual": "other"}), "approve", "control")
    other.calls.clear()
    assert lucy_embed.step_switch(kdb, sdb, {"other": other}) == "swapped"
    assert sum(len(c) for c in other.calls) == 3
    assert models_of(kdb, "app") == {"fake-384": 4} and models_of(kdb, "manual") == {"fake-384": 3, "other-384": 3}
    assert lucy_embed.active(kdb) == {"manual": "other"}


def test_switch_paused_waits(kdb, sdb):
    import lucytop.plane.pause as lucy_pause
    add_docs(kdb, FakeEmbedder(), "manual", 2)
    i = lucy_embed.propose_switch(kdb, sdb, {"manual": "other"})
    lucy_actions.decide(sdb, i, "approve", "control")
    lucy_pause.on(sdb, "control")
    assert lucy_pause.blocks(sdb, "action")
    assert lucy_embed.step_switch(kdb, sdb, {"other": OtherEmbedder()}) is None   # F12 holds it
    assert lucy_actions.get(sdb, i).state == "approved"


def test_task_runner_leaves_reembed_to_the_librarian(kdb, sdb):
    import lucytop.plane.tasks as lucy_tasks
    add_docs(kdb, FakeEmbedder(), "manual", 1)
    i = lucy_embed.propose_switch(kdb, sdb, {"manual": "other"})
    lucy_actions.decide(sdb, i, "approve", "control")
    runner = lucy_tasks.Runner.__new__(lucy_tasks.Runner)
    runner.model_runs = {}
    runner._models(sdb, False)
    assert runner.model_runs == {} and lucy_actions.get(sdb, i).state == "approved"
    assert "reembed" in lucy_actions.LIBRARIAN_VERBS and "reembed" in lucy_actions.MODEL_VERBS
