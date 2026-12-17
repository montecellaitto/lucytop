"""Embedding spaces (plan 35 K-d/K-e, design 38): route() by kind (memories stay in fast), one engine per space, recall
fused by rank across spaces with a per-space query_wait skip, the query prefix, and the long space through a fake
loopback ollama: off until a model Decision, idle only, and only when the GPU is free. Fakes only."""
import threading
import time

import numpy as np
import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.embed as lucy_embed
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.spaces as lucy_spaces
import lucytop.llm.gateway as lucy_llm
import lucytop.models.jobs as lucy_model_jobs
import lucytop.plane.actions as lucy_actions
from lucytop.knowledge.engine import NumpyEngine
from tests.knowledge.conftest import FakeEmbedder
from tests.llm.fake_server import FakeServer


class LongEmbedder(FakeEmbedder):
    model = "long-384"


def settings(monkeypatch, **values):
    real = lucy_config.get
    values = {k.replace("__", "."): v for k, v in values.items()}
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: values[key] if key in values else real(key, *a))
    return values


def put(kdb, emb, kind, id, text, at=1.0):
    doc = {"id": id, "ref": id, "kind": kind, "source": "test", "title": id, "at": at}
    missing = lucy_library.upsert_doc(kdb, doc, [text], model=emb.model)
    if missing:
        lucy_library.put_vecs(kdb, emb.model, missing, emb.embed(list(lucy_library.texts(kdb, missing).values())))


def engine_for(kdb, emb, kinds):
    eng = NumpyEngine(emb.model, emb.dim)
    rows = kdb.execute(f"SELECT c.id, c.hash, c.kind, c.at, c.archived, c.hard, v.vec FROM chunks c JOIN vecs v ON v.hash=c.hash "
                       f"AND v.model=? WHERE c.kind IN ({','.join('?'*len(kinds))})", (emb.model, *kinds)).fetchall()
    eng.add([lucy_recall.engine_id(r[0], r[1]) for r in rows], np.array([np.frombuffer(r[6], dtype=np.float32) for r in rows]),
            [{"kind": r[2], "at": r[3], "archived": r[4], "hard": r[5]} for r in rows])
    return eng


@pytest.fixture
def kdb(library_dir):
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    yield db
    db.close()


def test_route_by_kind(monkeypatch, kdb):
    assert lucy_spaces.names() == ("fast", "long") and lucy_spaces.SPACES == {"fast": "minilm", "long": "ollama"}
    assert all(lucy_spaces.route(k) == "fast" for k in ("manual", "man", "memory", "episode", "nosuch", None))
    settings(monkeypatch, knowledge__route={"manual": "long", "man": "nowhere", "memory": "long"})
    assert lucy_spaces.route("manual") == "long" and lucy_spaces.route("man") == "fast"   # no such space: fast
    assert lucy_spaces.route("memory") == "fast"   # memories stay in fast for good, whatever the config says
    assert lucy_spaces.moves(kdb, {"manual", "app"}) == {"manual": "long"}
    settings(monkeypatch, knowledge__embedder="ollama", knowledge__route={})
    assert lucy_spaces.route("app") == "long" and lucy_spaces.route("memory") == "fast"   # T3's switch, per kind
    assert lucy_spaces.serving(kdb, "manual") == "fast" and not lucy_spaces.enabled(kdb, "long")
    # the long space is turned on only by an approved Decision: Settings may not set it
    assert lucy_config.spec("lucytop.yaml:knowledge.spaces.long.enabled") is None
    assert lucy_config.spec("lucytop.yaml:knowledge.route.memory")["choices"] == ["fast"]
    assert lucy_config.spec("lucytop.yaml:knowledge.route.manual")["choices"] == ["fast", "long"]


def test_recall_fuses_spaces_by_rank(monkeypatch, kdb):
    settings(monkeypatch, knowledge__w_recency=0.0, knowledge__w_importance=0.0, knowledge__rrf_k=60)
    fast, long = FakeEmbedder(), LongEmbedder()
    put(kdb, fast, "manual", "man:a", "alpha bravo charlie")
    put(kdb, fast, "manual", "man:b", "delta echo foxtrot")
    put(kdb, long, "app", "app:c", "golf hotel india")
    put(kdb, long, "app", "app:d", "juliet kilo lima")
    spaces = [("fast", fast, engine_for(kdb, fast, ["manual"]), None),
              ("long", long, engine_for(kdb, long, ["app"]), 1.0)]
    lists, skipped = lucy_recall.meaning(spaces, "zulu yankee", None, None, 50)
    assert not skipped and [len(x) for x in lists] == [2, 2]
    hits = lucy_recall.search(kdb, "zulu yankee", None, None, spaces=spaces)   # no keyword in common: meaning only
    assert {h["id"] for h in hits} == {"man:a", "man:b", "app:c", "app:d"} and {h["why"] for h in hits} == {"meaning"}
    best = sorted(h["score"] for h in hits)[-2:]
    assert best == [round(1/61, 6)]*2   # each space's best scores the same: fused by rank, never by cosine
    # a kind picks its space: the long engine never holds a fast kind and the reverse
    assert not set(spaces[0][2].ids()) & set(spaces[1][2].ids())


def test_space_skipped_past_query_wait(kdb):
    fast, gate = FakeEmbedder(), threading.Event()

    class Hung(LongEmbedder):
        def embed(self, texts):
            gate.wait(5)
            return super().embed(texts)
    long = Hung()
    put(kdb, fast, "manual", "man:a", "nginx reloads its config")
    put(kdb, LongEmbedder(), "app", "app:c", "nginx app bundle")
    spaces = [("fast", fast, engine_for(kdb, fast, ["manual"]), None), ("long", long, engine_for(kdb, LongEmbedder(), ["app"]), 0.05)]
    start = time.monotonic()
    try:
        hits = lucy_recall.search(kdb, "nginx config", None, None, spaces=spaces)
        took = time.monotonic()-start
    finally:
        gate.set()
    assert took < 2   # bounded by the space's query_wait, never the hung embedder
    assert hits and all(h["why"].endswith("+long skipped") for h in hits)
    by = {h["id"]: h["why"] for h in hits}
    assert by["man:a"].startswith("both") and by["app:c"].startswith("keywords")   # fast and the keywords still answer


def test_query_prefix_applies_to_queries_only(monkeypatch, kdb):
    settings(monkeypatch, knowledge__spaces__fast={"batch_awake": 8, "batch_idle": 32, "query_prefix": "query: "},
             knowledge__spaces__long={"query_prefix": "search_query: ", "query_wait": 1.0})
    fast, long = FakeEmbedder(), LongEmbedder()
    put(kdb, fast, "manual", "man:a", "nginx reloads its config")
    put(kdb, long, "app", "app:c", "nginx app bundle")
    assert fast.calls == [["nginx reloads its config"]] and long.calls == [["nginx app bundle"]]
    lucy_embed.embed_texts(fast, ["a stored chunk"], ["manual"])
    assert fast.calls[-1] == ["a stored chunk"]   # the library's own embedding never carries the prefix
    fast.calls.clear()
    long.calls.clear()
    lucy_recall.search(kdb, "nginx", None, None, spaces=[("fast", fast, engine_for(kdb, fast, ["manual"]), None),
                                                         ("long", long, engine_for(kdb, long, ["app"]), 1.0)])
    assert fast.calls == [["query: nginx"]] and long.calls == [["search_query: nginx"]]


# ---- the long space through a fake loopback ollama ------------------------------------------------------------------

@pytest.fixture
def server(monkeypatch):
    s = FakeServer()
    monkeypatch.setattr(lucy_llm.ADAPTERS["ollama"], "base", s.base)
    lucy_embed.unload()
    yield s
    lucy_embed.unload()
    s.close()


@pytest.fixture
def lib(monkeypatch, fake_embedder):
    lib = lucy_librarian.Librarian("h", registry={}, embedder=fake_embedder)
    kdb = lucy_library.connect()
    lib.paused = lambda: False
    yield lib, kdb
    kdb.close()
    if lib._db is not None:
        lib._db.close()


def gpu(monkeypatch, loaded=(), free_gb=64):
    monkeypatch.setattr(lucy_model_jobs, "state", lambda db, host=None: {
        "servers": [], "gpu": {}, "models": [{"name": m, "loaded": True} for m in loaded],
        "memory": {"total": 64 << 30, "free": int(free_gb*(1 << 30)), "threshold": lucy_model_jobs.threshold()}})


def to_long(monkeypatch, lib, kdb, fake_embedder):
    settings(monkeypatch, knowledge__route={"manual": "long"})
    for i in range(3):
        put(kdb, fake_embedder, "manual", f"man:{i}", f"nginx manual page {i} about reloads")
    put(kdb, fake_embedder, "app", "app:x", "nginx app bundle")
    lib._load_engine(kdb)
    assert not lib.spaces_step(kdb, lambda: False)   # opens the Decision
    (a,) = lucy_actions.listing(lib._state(), kinds=("model",))
    assert a.payload == {"verb": "reembed", "moves": {"manual": "long"}, "enable": ["long"]} and a.state == "proposed"
    lucy_actions.decide(lib._state(), a.id, "approve", "control")
    return a


def test_long_space_idle_only(monkeypatch, server, lib, fake_embedder):
    lib, kdb = lib
    gpu(monkeypatch)
    a = to_long(monkeypatch, lib, kdb, fake_embedder)
    lib.idle = lambda: False
    for _ in range(3):
        assert not lib.spaces_step(kdb, lambda: False)
    assert not server.embeds() and lib.long_why == "waiting for idle"   # awake: nothing embedded on the GPU
    assert lucy_spaces.enabled(kdb, "long")   # the approved Decision turned it on (its build waits for idle)
    assert lucy_actions.get(lib._state(), a.id).state == "done"
    lib.idle = lambda: True
    assert lib.spaces_step(kdb, lambda: False) == "swapped"
    assert server.embeds() and lucy_spaces.served(kdb, "long") == {"manual"}
    assert all(not t.startswith("search_query") for s in server.embeds() for t in s["body"]["input"])
    assert lib.engines["long"].size == 3 and not [i for i in lib.engine.ids() if i.startswith("man:")]
    assert lib.engines["long"].model == "ollama:"+lucy_config.get("knowledge.ollama_model")
    # recall across both spaces through the librarian: the kinds pick the spaces
    assert [s[0] for s in lib.recall_spaces(["manual"])] == ["long"] and [s[0] for s in lib.recall_spaces(["app"])] == ["fast"]
    assert [s[0] for s in lib.recall_spaces(None)] == ["fast", "long"] and [s[0] for s in lib.recall_spaces(["memory"])] == ["fast"]
    got = lib.answer({"query": "nginx reloads", "kinds": ["manual"], "k": 5})
    assert got["hits"] and all(h["kind"] == "manual" for h in got["hits"]) and not any("skipped" in h["why"] for h in got["hits"])
    # a new chunk of a long kind gets its long vector only while idle
    put(kdb, fake_embedder, "manual", "man:new", "nginx manual about upstreams")
    lib.idle, before = (lambda: False), len(server.embeds())
    assert lib.spaces_step(kdb, lambda: False) == 0 and len(server.embeds()) == before
    lib.idle = lambda: True
    assert lib.spaces_step(kdb, lambda: False) == 1 and lib.engines["long"].size == 4


def test_long_space_waits_for_gpu_free(monkeypatch, server, lib, fake_embedder):
    lib, kdb = lib
    lib.idle = lambda: True
    gpu(monkeypatch, loaded=["llama3"], free_gb=1)   # an LLM loaded and little free memory: the GPU is busy
    to_long(monkeypatch, lib, kdb, fake_embedder)
    for _ in range(2):
        assert not lib.spaces_step(kdb, lambda: False)
    assert not server.embeds() and "GPU busy" in lib.long_why and lucy_spaces.served(kdb, "long") == set()
    gpu(monkeypatch, loaded=["nomic-embed-text:latest"], free_gb=1)   # only the long space's own model: free
    assert lucy_spaces.gpu_free(lib._state()) == (True, "")
    gpu(monkeypatch, loaded=["llama3"], free_gb=64)   # an LLM loaded but free memory over models.free_mb_min
    assert lib.spaces_step(kdb, lambda: False) == "swapped" and lucy_spaces.served(kdb, "long") == {"manual"}


def test_long_query_skipped_when_ollama_is_slow(monkeypatch, server, lib, fake_embedder):
    lib, kdb = lib
    gpu(monkeypatch)
    lib.idle = lambda: True
    to_long(monkeypatch, lib, kdb, fake_embedder)
    assert lib.spaces_step(kdb, lambda: False) == "swapped"
    server.embed_hang = 3
    start = time.monotonic()
    got = lib.answer({"query": "nginx reloads", "k": 5})
    assert time.monotonic()-start < 1.5 and got["hits"]
    assert all(h["why"].endswith("+long skipped") for h in got["hits"])


def test_spaces_and_models_never_in_selfmod_scope():
    """Spaces, routes, embedders and models are a security boundary: self-modification can never move a kind or change
    a space's model (design 38 §3.5). Checked against selfmod.SCOPE once it exists (plan 35 T9)."""
    selfmod = pytest.importorskip("lucytop.knowledge.selfmod")
    keys = set((getattr(selfmod, "SCOPE", {}) or {}).get("tunables") or ())
    banned = ("knowledge.spaces", "knowledge.route", "knowledge.embedder", "knowledge.ollama", "knowledge.models", "llm.", "models.")
    assert not [k for k in keys if str(k).split(":")[-1].startswith(banned)]


def test_rerank_after_fusion_stays_inside_each_space(monkeypatch, kdb):
    """Merge of K2's rerank with K4's spaces: the spaces are fused by rank first, then each hit is re-scored only on its
    own space's stored vector against that space's query vector; a space's hits move only among the places they held,
    so a cosine of one space is never compared with a cosine of another. Within the deadline, else "+rerank skipped"."""
    settings(monkeypatch, knowledge__w_recency=0.0, knowledge__w_importance=0.0, knowledge__rrf_k=60,
             knowledge__rerank__weight=1.0, knowledge__rerank__top=30)
    fast, long = FakeEmbedder(), LongEmbedder()
    for i, text in enumerate(("disk full on the root volume", "printer queue stuck", "disk quota warning", "fan noise")):
        put(kdb, fast, "manual", f"man:{i}", text)
    for i, text in enumerate(("bluetooth pairing", "disk utility app", "photo library", "disk image mounter")):
        put(kdb, long, "app", f"app:{i}", text)
    engines = {"fast": engine_for(kdb, fast, ["manual"]), "long": engine_for(kdb, long, ["app"])}
    looked = {name: [] for name in engines}
    for name, eng in engines.items():
        real = eng.vector
        monkeypatch.setattr(eng, "vector", lambda eid, real=real, name=name: looked[name].append(eid) or real(eid))
    spaces = [("fast", fast, engines["fast"], None), ("long", long, engines["long"], 1.0)]
    plain = lucy_recall.search(kdb, "zulu disk", None, None, k=8, spaces=spaces)
    again = lucy_recall.search(kdb, "zulu disk", None, None, k=8, spaces=spaces, rerank=True)
    where = lambda hits: [h["id"].split(":")[0] for h in hits]
    assert len(again) == len(plain) == 8 and where(again) == where(plain)   # each space keeps the places it held
    assert all("+rerank skipped" not in h["why"] for h in again)
    scores = [h["score"] for h in again]
    assert scores == sorted(scores, reverse=True)
    real_ids = {name: set(eng.ids()) for name, eng in engines.items()}
    assert looked["fast"] and looked["long"]
    assert set(looked["fast"]) <= real_ids["fast"] and set(looked["long"]) <= real_ids["long"]   # never the other engine
    for prefix, name, emb in (("man", "fast", fast), ("app", "long", long)):   # inside a space: by its own cosine alone
        q = np.asarray(emb.embed(["zulu disk"])[0], dtype=np.float64)
        q /= np.linalg.norm(q)
        cos = []
        for h in again:
            if h["id"].startswith(prefix):
                cid, hsh = kdb.execute("SELECT id, hash FROM chunks WHERE doc=?", (h["id"],)).fetchone()
                cos.append(float(np.dot(np.asarray(engines[name].vector(lucy_recall.engine_id(cid, hsh)), dtype=np.float64), q)))
        assert len(cos) == 4 and cos == sorted(cos, reverse=True)
    ticks = iter(range(0, 10**9, 1000))   # every read of the clock is 1000 s later: past the deadline, order kept, said so
    monkeypatch.setattr(lucy_recall, "_clock", lambda: float(next(ticks)))
    late = lucy_recall.search(kdb, "zulu disk", None, None, k=8, spaces=spaces, rerank=True)
    assert [h["id"] for h in late] == [h["id"] for h in plain] and all(h["why"].endswith("+rerank skipped") for h in late)


def test_owner_switch_matches_query_to_index_and_back(monkeypatch, lib, fake_embedder):
    from lucytop.knowledge import evals
    from lucytop.ui import sources

    class Candidate:
        name, digest, dim = "qwen3-embedding:0.6b", "a"*64, 2
        model = "ollama:"+name+"@"+digest

        def __init__(self):
            self.calls = []

        def embed(self, texts):
            self.calls.extend(texts)
            return np.array([[1., 0.] if t in ("harbor", "long: docking") else [0., 1.] for t in texts], dtype=np.float32)

    lib, kdb = lib
    candidate = Candidate()
    # Make the baseline rank pine first for this question.
    fast_row = fake_embedder._row
    monkeypatch.setattr(fake_embedder, "_row", lambda t: fast_row("pine" if t == "fast: docking" else t))
    # The separate serial test measures deadlines. Here include a cold worker startup under xdist.
    settings(monkeypatch, knowledge__recall_deadline=5, knowledge__spaces__fast={"query_prefix": "fast: "},
             knowledge__spaces__long={"query_prefix": "long: ", "query_wait": 1},
             knowledge__ollama_model=candidate.name, knowledge__qwen__digest=candidate.digest)
    gpu(monkeypatch)
    lib.idle = lambda: True
    lib.long = candidate
    # A fully built cache, reopened before this adapter has ever answered.
    for text in ("harbor", "pine"):
        put(kdb, fake_embedder, "manual", "man:"+text, text)
        put(kdb, candidate, "manual", "man:"+text, text)
    candidate.dim = 0
    (evals.folder()/"questions.yaml").write_text(
        "questions: [{id: berth, type: single, question: docking, expect: [{ref: 'man:harbor'}]}]")
    lib._load_engine(kdb)

    def check(space, emb):
        candidate.calls.clear()
        fake_embedder.calls.clear()
        engine = lib.engines[space]
        assert (engine.model, engine.dim) == (emb.model, emb.dim)
        for key in engine.ids():
            blob = kdb.execute("SELECT vec FROM vecs JOIN chunks USING(hash) WHERE model=? AND chunks.id=?", (emb.model, key.rsplit(':', 1)[0])).fetchone()[0]
            assert np.allclose(engine.vector(key), np.frombuffer(blob, np.float32))
        for result in (lib.answer({"query": "docking", "kinds": ["manual"]}), lib.packet_search("docking", 5)):
            assert result["hits"], (space, result)
            assert result["hits"][0]["ref"] == ("man:harbor" if space == "long" else "man:pine")
        assert candidate.calls == (["long: docking"]*2 if space == "long" else [])
        assert fake_embedder.calls == ([["fast: docking"]]*2 if space == "fast" else [])

    check("fast", fake_embedder)
    for space, emb in (("long", candidate), ("fast", fake_embedder)):
        sources.set_route("manual", space)
        lucy_config.reset()
        assert not lib.spaces_step(kdb, lambda: False)
        decision = lucy_embed.switching(kdb)["switch"]
        assert decision["moves"] == {"manual": space}
        assert lucy_spaces.serving(kdb, "manual") != space
        lucy_actions.decide(lib._state(), decision["action"], "approve", "control")
        assert lib.spaces_step(kdb, lambda: False) == "swapped"
        assert lucy_spaces.serving(kdb, "manual") == space
        check(space, emb)


def test_same_dimension_wrong_model_is_skipped(kdb):
    indexer, query = LongEmbedder(), LongEmbedder()
    indexer.model, query.model = ["ollama:qwen3-embedding:0.6b@"+letter*64 for letter in "ab"]
    put(kdb, indexer, "manual", "man:harbor", "harbor")
    engine = engine_for(kdb, indexer, ["manual"])
    legs, skipped = lucy_recall.meaning([("long", query, engine, None)], "docking", None, None, 5)
    assert not legs and skipped == ["long"] and not query.calls
    query.model, query.dim = indexer.model, 1024
    legs, skipped = lucy_recall.meaning([("long", query, engine, None)], "docking", None, None, 5)
    assert not legs and skipped == ["long"] and not query.calls


@pytest.mark.slow
@pytest.mark.serial
def test_slow_long_space_keeps_thoughts_and_wake_packets_moving(monkeypatch, lib, fake_embedder):
    from concurrent.futures import ThreadPoolExecutor
    from lucytop.knowledge import mind, monologue

    lib, kdb = lib
    gpu(monkeypatch)
    lib.idle = lambda: True
    to_long(monkeypatch, lib, kdb, fake_embedder)
    started, release, stop = threading.Event(), threading.Event(), threading.Event()

    class Slow(LongEmbedder):
        def embed(self, texts):
            started.set()
            assert release.wait(10)
            return super().embed(texts)

    lib.long = Slow()
    loop = mind.Loop(stop)
    loop.start()

    def demand(stage):
        assert started.wait(5)
        try:
            for ask in (lambda: lib.answer({"query": "nginx", "k": 5}), lambda: lib.packet_search("nginx", 5)):
                start = time.monotonic()
                result = ask()
                assert time.monotonic()-start < lucy_config.get("knowledge.recall_deadline")
                assert any(h["ref"] == "app:x" for h in result["hits"])
                assert any(h["ref"].startswith("man:") for h in result["hits"])
                if stage == "query":
                    assert all("+long skipped" in h["why"] for h in result["hits"])
            line = "Thoughts still move during the slow "+stage
            monologue.note("luke", line)
            view = lucy_config.data_dir()/"views"/"thoughts.md"
            until = time.monotonic()+5
            while time.monotonic() < until:
                if view.exists() and line in view.read_text():
                    return
                time.sleep(.05)
            pytest.fail("the thought stream stalled")
        finally:
            release.set()

    try:
        assert loop.ready.wait(10)
        with ThreadPoolExecutor(1) as pool:
            waiting = pool.submit(demand, "build")
            assert lib.spaces_step(kdb, lambda: False) == "swapped"
            waiting.result()
            started.clear()
            release.clear()
            waiting = pool.submit(demand, "query")
            assert lib.packet_search("nginx", 5)["hits"]
            waiting.result()
    finally:
        release.set()
        stop.set()
        loop.join(10)
