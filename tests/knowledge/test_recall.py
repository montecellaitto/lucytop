"""recall() (plan 29 Task 7): hybrid search (vectors ∥ FTS5, RRF, recency/importance boost) in the librarian over its
socket, and the caller's keyword-only fallback when no librarian answers. Scratch HOME (autouse); fake embedders only."""
import json
import os
import socket
import threading
import time

import numpy as np
import pytest

import lucytop.knowledge.engine as lucy_engine
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.recall as lucy_recall
import lucytop.plane.bus as lucy_bus

DAY = 86400.0


class ConceptEmbedder:
    """Texts mean what their concept words mean: 'disk', 'full', 'storage' and 'low' all point one way, so a query and
    a doc can be close by meaning while sharing no keyword."""
    model, dim = "concept-384", 384
    CONCEPTS = {"disk": 0, "full": 0, "storage": 0, "low": 0, "space": 0, "volume": 0,
                "network": 1, "wifi": 1, "router": 1, "printer": 2, "paper": 2, "toner": 2}

    def __init__(self):
        self.calls = []

    def embed(self, texts):
        self.calls.append(list(texts))
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in text.lower().split():
                if word in self.CONCEPTS:
                    out[row, self.CONCEPTS[word]] += 1
            out[row, 10+(sum(map(ord, text)) % 300)] += 0.05   # a little of its own, so no two rows are equal
            out[row] /= np.linalg.norm(out[row])
        return out


def put(db, emb, id, text, kind="manual", hard=0, at=None, importance=0.0, title=None):
    doc = {"id": id, "ref": id, "kind": kind, "source": kind, "title": title or id, "hard": hard,
           "at": time.time() if at is None else at, "importance": importance}
    missing = lucy_library.upsert_doc(db, doc, [text], model=emb.model if emb else None)
    if emb and missing:
        lucy_library.put_vecs(db, emb.model, missing, emb.embed(list(lucy_library.texts(db, missing).values())))


def engine_for(db, emb):
    eng = lucy_engine.NumpyEngine(emb.model, emb.dim)
    rows = db.execute("SELECT c.id, c.hash, c.kind, c.at, c.archived, c.hard, v.vec FROM chunks c JOIN vecs v "
                      "ON v.hash=c.hash AND v.model=?", (emb.model,)).fetchall()
    eng.add([lucy_recall.engine_id(r[0], r[1]) for r in rows], np.array([np.frombuffer(r[6], dtype=np.float32) for r in rows]),
            [{"kind": r[2], "at": r[3], "archived": r[4], "hard": r[5]} for r in rows])
    return eng


@pytest.fixture
def lib():
    db = lucy_library.connect()   # <data folder>/knowledge.sqlite3 under the scratch HOME
    yield db
    db.close()


def serve(db_path, emb, eng):
    server = lucy_recall.Server(lambda request: lucy_recall.answer(request, db_path, emb, eng, threading.Lock()))
    assert server.start(), server.error
    return server


def test_recall_hybrid_rrf_order(lib):
    emb = ConceptEmbedder()
    put(lib, emb, "m:df", "df reports disk full on a volume")            # meaning and keywords ("disk")
    put(lib, emb, "m:quota", "storage low space")                          # meaning only (no query keyword)
    put(lib, emb, "m:diskutil", "diskutil lists the disk partitions table")   # keyword "disk"
    put(lib, emb, "m:lp", "printer paper toner")                           # neither
    eng = engine_for(lib, emb)
    server = serve(lucy_library.path(), emb, eng)
    try:
        hits = lucy_recall.recall("is my disk full", k=10)
    finally:
        server.stop()
    assert lucy_recall.notice() == ""
    why = {h["id"]: h["why"] for h in hits}
    assert why["m:df"] == "both" and why["m:quota"] == "meaning" and why["m:diskutil"] in ("keywords", "both")
    assert hits[0]["id"] == "m:df"                     # found both ways: RRF puts it first
    assert "m:lp" not in why or why["m:lp"] == "meaning"
    assert {"id", "kind", "ref", "title", "text", "score", "why", "at", "hard"} <= set(hits[0])
    assert [h["score"] for h in hits] == sorted((h["score"] for h in hits), reverse=True)


def test_recall_recency_boost_soft_only(lib, settings):
    settings(knowledge__w_recency=1.0, knowledge__w_importance=0.0)
    emb, now = ConceptEmbedder(), time.time()
    put(lib, emb, "s:old", "disk full disk full", kind="memory", at=now-400*DAY)       # the better match, old
    put(lib, emb, "s:new", "disk full warning today", kind="memory", at=now)            # a weaker match, fresh
    put(lib, emb, "h:old", "disk full disk full volume", kind="manual", hard=1, at=now-400*DAY)
    put(lib, emb, "h:new", "disk full manual page today", kind="manual", hard=1, at=now)
    eng = engine_for(lib, emb)
    soft = lucy_recall.search(lib, "disk full", emb, eng, kinds=["memory"], k=5, now=now)
    assert [h["id"] for h in soft][:2] == ["s:new", "s:old"]       # fresh soft overtakes
    hard = lucy_recall.search(lib, "disk full", emb, eng, kinds=["manual"], k=5, now=now)
    assert [h["id"] for h in hard][:2] == ["h:old", "h:new"]       # hard: no recency term, the match decides
    settings(knowledge__w_recency=0.0, knowledge__w_importance=1.0)
    put(lib, emb, "h:imp", "disk full manual page today too", kind="manual", hard=1, at=now, importance=1.0)
    eng = engine_for(lib, emb)
    assert lucy_recall.search(lib, "disk full", emb, eng, kinds=["manual"], k=5, now=now)[0]["id"] == "h:imp"


def test_recall_kinds_and_since_filters(lib):
    emb, now = ConceptEmbedder(), time.time()
    put(lib, emb, "a:disk", "Disk Utility disk app", kind="app", at=now-10*DAY)
    put(lib, emb, "m:disk", "disk manual", kind="manual", at=now-10*DAY)
    put(lib, emb, "e:disk", "disk full yesterday", kind="episode", at=now-DAY)
    eng = engine_for(lib, emb)
    got = lucy_recall.search(lib, "disk", emb, eng, kinds=["app"], k=10, now=now)
    assert [h["id"] for h in got] == ["a:disk"]
    got = lucy_recall.search(lib, "disk", emb, eng, since=now-2*DAY, k=10, now=now)
    assert [h["id"] for h in got] == ["e:disk"]
    lib.execute("UPDATE chunks SET archived=1 WHERE doc='e:disk'")
    assert lucy_recall.search(lib, "disk", emb, eng, since=now-2*DAY, k=10, now=now) == []   # archived never returned
    got = lucy_recall.search(lib, "disk", None, None, kinds=["manual", "app"], k=10, now=now)   # keyword-only librarian
    assert {h["id"] for h in got} == {"a:disk", "m:disk"} and {h["why"] for h in got} == {"keywords"}


def test_recall_falls_back_to_fts(lib):
    put(lib, None, "m:ls", "ls lists directory contents")
    put(lib, None, "m:cp", "cp copies files")
    lib.close()
    hits = lucy_recall.recall("list the directory contents")   # no librarian: nothing answers on recall.sock
    assert [h["id"] for h in hits] == ["m:ls"]
    assert all(h["why"] == "keywords" for h in hits)
    assert lucy_recall.notice() == "keyword search only — the librarian isn't running"


def test_recall_fallback_never_creates_the_library():
    assert lucy_recall.recall("anything") == []
    assert not lucy_library.path().exists()
    assert lucy_recall.notice() == "keyword search only — the librarian isn't running"


def test_query_terms_bounded():
    terms = lucy_recall.terms("the a of how do I find the open port AND kill NEAR process OR thing please now 5432 x")
    assert len(terms) <= 8 and "the" not in terms and "and" not in terms and "x" not in terms
    assert lucy_recall.fts_query(terms).count('"') == 2*len(terms)
    assert lucy_recall.terms("password=hunter2 secret") == lucy_recall.terms(lucy_recall.mask("password=hunter2 secret"))


def test_hits_masked(lib):
    put(lib, None, "m:tok", "export GITHUB_TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123456789 token setup")
    lib.execute("UPDATE chunks SET text='token setup ghp_abcdefghijklmnopqrstuvwxyz0123456789'")   # even if stored raw
    hits = lucy_recall.search(lib, "token setup", None, None, k=5)
    assert hits and all("ghp_abcdefghijklmnopqrstuvwxyz" not in json.dumps(h) for h in hits)


@pytest.mark.slow
@pytest.mark.serial
def test_recall_bounded_wait(lib, settings):
    settings(knowledge__recall_wait=0.3, knowledge__fallback_wait=0.2)
    put(lib, None, "m:ls", "ls lists directory contents")
    path = lucy_recall.socket_path()
    bound = path if lucy_bus.fits(path) else lucy_bus.fallback_dir(path)[0]/path.name
    if bound != path:
        lucy_bus.pointer(path).write_text(str(bound))
    mute = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)   # accepts, reads, never answers
    mute.bind(str(bound))
    mute.listen(4)
    try:
        began = time.monotonic()
        hits = lucy_recall.recall("directory contents")
        took = time.monotonic()-began
    finally:
        mute.close()
        os.unlink(bound)
    assert took < 0.3+0.2+0.25, took
    assert [h["why"] for h in hits] == ["keywords"]
    assert lucy_recall.notice().startswith("keyword search only")


# ---- plan 35 T2 (K-b): rerank on the hits' stored vectors ----------------------------------------------------------

def _rerank_library(lib, emb):
    put(lib, emb, "m:kw", "disk full printer paper toner printer paper toner")   # keywords and a little meaning
    put(lib, emb, "m:mean", "storage low space volume")                           # meaning only: the closest
    put(lib, emb, "m:lp", "printer paper toner")                                  # neither
    return engine_for(lib, emb)


def test_rerank_reorders_by_meaning(lib, settings):
    settings(knowledge__rerank__weight=0.5, knowledge__rerank__top=30)
    emb = ConceptEmbedder()
    eng = _rerank_library(lib, emb)
    plain = lucy_recall.search(lib, "disk full", emb, eng, k=3)
    assert plain[0]["id"] == "m:kw"                      # found both ways: fusion puts it first
    ranked = lucy_recall.search(lib, "disk full", emb, eng, k=3, rerank=True)
    assert ranked[0]["id"] == "m:mean"                   # the cosine of the stored vectors lifts the closest meaning
    assert [h["score"] for h in ranked] == sorted((h["score"] for h in ranked), reverse=True)
    assert all("skipped" not in h["why"] for h in ranked)
    assert {h["id"] for h in ranked} == {h["id"] for h in plain}


def test_rerank_bounded_keeps_order(lib, settings, monkeypatch):
    settings(knowledge__rerank__weight=0.5, knowledge__recall_wait=0.3)
    emb = ConceptEmbedder()
    eng = _rerank_library(lib, emb)
    plain = lucy_recall.search(lib, "disk full", emb, eng, k=3)
    clock = iter(range(0, 10**6, 10))   # every reading is 10 s later: the deadline has passed by the first check
    monkeypatch.setattr(lucy_recall, "_clock", lambda: float(next(clock)))
    late = lucy_recall.search(lib, "disk full", emb, eng, k=3, rerank=True)
    assert [h["id"] for h in late] == [h["id"] for h in plain]                  # the order is kept
    assert [h["score"] for h in late] == [h["score"] for h in plain]
    assert all(h["why"] == p["why"]+"+rerank skipped" for h, p in zip(late, plain))
    keywords = lucy_recall.search(lib, "disk full", None, None, k=3, rerank=True)   # no vectors here: skipped, said so
    assert keywords and all(h["why"].endswith("+rerank skipped") for h in keywords)


def test_rerank_uses_stored_vectors_within_wait(lib, settings):
    settings(knowledge__rerank__weight=0.5)
    emb = ConceptEmbedder()
    eng = _rerank_library(lib, emb)
    read = []
    real = eng.vector
    eng.vector = lambda id: read.append(id) or real(id)
    emb.calls.clear()
    server = serve(lucy_library.path(), emb, eng)
    try:
        began = time.monotonic()
        hits = lucy_recall.recall("disk full", k=3, rerank=True)
        took = time.monotonic()-began
    finally:
        server.stop()
    assert lucy_recall.notice() == ""
    assert hits[0]["id"] == "m:mean" and all("skipped" not in h["why"] for h in hits)
    assert emb.calls == [["disk full"]]          # only the query was embedded: no hit is re-embedded
    assert read and all(i in eng.ids() for i in read)   # the hits' stored rows were read from the engine
    assert took < 5   # within the librarian's answer (recall_wait bounds the caller; a hung rerank would fall back)


def test_rerank_request_flag():
    assert lucy_recall.request("disk")["rerank"] is False
    assert lucy_recall.request("disk", rerank=True)["rerank"] is True
    with pytest.raises(ValueError):
        lucy_recall.request("disk", rerank="yes")


# ---- design 37 R2: the librarian's answer has a hard deadline --------------------------------------------------------

def test_answer_deadline_falls_back_to_keywords(lib, settings, monkeypatch):
    settings(knowledge__recall_deadline=0.2)
    emb = ConceptEmbedder()
    put(lib, emb, "m:df", "df reports disk full on a volume")
    put(lib, emb, "m:quota", "storage low space")   # meaning only
    eng = engine_for(lib, emb)
    clock = [100.0]
    monkeypatch.setattr(lucy_recall, "_clock", lambda: clock[0])
    on_time = lucy_recall.answer({"query": "disk full", "k": 5}, lucy_library.path(), emb, eng, threading.Lock())
    assert "notice" not in on_time and {h["id"] for h in on_time["hits"]} == {"m:df", "m:quota"}

    class Slow(ConceptEmbedder):   # the query embedding takes 1 s (a busy librarian): past the 0.2 s deadline
        def embed(self, texts):
            clock[0] += 1.0
            return super().embed(texts)
    late = lucy_recall.answer({"query": "disk full", "k": 5}, lucy_library.path(), Slow(), eng, threading.Lock())
    assert late["notice"] == lucy_recall.LATE
    assert [h["id"] for h in late["hits"]] == ["m:df"] and all(h["why"] == "keywords" for h in late["hits"])
    held = threading.Lock()
    held.acquire()   # an embed batch holds the engine lock past the deadline: the vector leg is not waited for
    try:
        clock[0] = 200.0
        monkeypatch.setattr(lucy_recall, "_wait", lambda by: 0.01)
        late = lucy_recall.answer({"query": "disk full", "k": 5}, lucy_library.path(), emb, eng, held)
    finally:
        held.release()
    assert late["notice"] == lucy_recall.LATE and [h["id"] for h in late["hits"]] == ["m:df"]


def test_recall_notice_per_thread_and_from_the_librarian(lib, monkeypatch):
    put(lib, None, "m:ls", "ls lists directory contents")
    monkeypatch.setattr(lucy_recall, "ask", lambda message, wait, path=None: {"hits": [], "notice": lucy_recall.LATE})
    assert lucy_recall.recall("directory") == [] and lucy_recall.notice() == lucy_recall.LATE
    seen = []
    t = threading.Thread(target=lambda: seen.append(lucy_recall.notice()))
    t.start()
    t.join()
    assert seen == [""]   # another thread's last recall said nothing
    monkeypatch.setattr(lucy_recall, "ask", lambda message, wait, path=None: {"hits": []})
    lucy_recall.recall("directory")
    assert lucy_recall.notice() == ""


def test_calibrated_strength_against_the_librarys_own_null(lib, settings):
    """doc 51 mechanism 6: match strength is judged against what unrelated pairs of THIS library score (a measured null,
    no fixed cosine): a hit on the query's meaning is strong, an unrelated one weak; before a null is measured it is
    "unmeasured", without vectors "keywords"; a soft hit past its kind's half-life is old; the null is re-measured when
    the library moved."""
    settings(**{"knowledge.calibration.min_rows": 5})

    class Unrelated(ConceptEmbedder):   # a text with no concept word points its own random way, as unrelated text does
        def embed(self, texts):
            out = super().embed(texts)
            for row, text in enumerate(texts):
                if not any(w in self.CONCEPTS for w in text.lower().split()):
                    v = np.random.default_rng(list(text.encode())).standard_normal(self.dim)
                    out[row] = v/np.linalg.norm(v)
            return out
    emb = Unrelated()
    for i in range(40):
        put(lib, emb, f"m:noise{i}", f"filler text number {i} about nothing much", at=time.time()-400*DAY if i == 0 else None)
    put(lib, emb, "m:df", "disk full storage low space")
    put(lib, emb, "m:twin", "filler text number 1 about nothing much")   # a duplicate text: not an unrelated pair
    eng = engine_for(lib, emb)
    lucy_recall.set_null("fast", None)
    got = {h["id"]: h for h in lucy_recall.search(lib, "disk full", emb, eng, k=50)}
    assert got["m:df"]["strength"] == "unmeasured"
    null = lucy_recall.measure_null(eng, sample=64, rng=np.random.default_rng(1))
    lucy_recall.set_null("fast", null)
    try:
        got = {h["id"]: h for h in lucy_recall.search(lib, "disk full", emb, eng, k=50)}
        assert got["m:df"]["strength"] == "strong" and got["m:df"]["chance"] < 0.05
        assert {h["strength"] for i, h in got.items() if i != "m:df"} <= {"weak", "keywords"} and got["m:noise0"].get("old")
        assert all(h["strength"] == "keywords" for h in lucy_recall.search(lib, "disk full", None, None, k=50))
        assert not lucy_recall.needs_refresh(null, eng) and lucy_recall.needs_refresh(null, lucy_engine.NumpyEngine("other", 3))
    finally:
        lucy_recall.set_null("fast", None)


def test_the_same_words_said_once_are_one_hit():
    """An idea the librarian took from a line is kept in that line, at the better rank; a line that only resembles it stays."""
    line = {"id": "line:1", "kind": "line", "text": "I'll look. The backup slows the disk. More soon."}
    idea = {"id": "memory:m:1", "kind": "memory", "text": "The backup slows the disk.", "taken": True}
    own = {"id": "memory:m:2", "kind": "memory", "text": "The backup slows the disk."}
    other = {"id": "line:2", "kind": "line", "text": "The backup is done."}
    got = lucy_recall._one_voice([(3, dict(idea), "a"), (2, dict(other), "b"), (1, dict(line), "c"), (.5, dict(own), "d")])
    assert [(t, h["id"]) for t, h, _ in got] == [(3, "line:1"), (2, "line:2"), (.5, "memory:m:2")]
    assert got[0][1]["folded"] == ["memory:m:1"]
