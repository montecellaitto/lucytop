"""Beta 3 recall, against the same store, graph and library the librarian opens."""
from contextlib import closing

import numpy as np
import pytest

from lucytop.knowledge import librarian, library, recall
from lucytop.knowledge.mind import api
from lucytop.plane import store
from lucytop.storage import vec


@pytest.fixture
def data():
    with closing(store.open_db()) as db, closing(library.connect()) as kdb:
        yield db, kdb


def idea(db, text, **more):
    return api.form(db, text, src="owner:cli", source=["owner"], about=["project:harbor"], **more)


def test_restart_without_snapshot(data, fake_embedder):
    db, kdb = data
    a = idea(db, "The harbor build uses a blue key")
    b = idea(db, "The spare is in the locker", related=[a])
    lib = librarian.Librarian("test", registry={}, embedder=fake_embedder)
    lib._load_engine(kdb)
    lib.memories(kdb)
    rows = dict(kdb.execute("SELECT item,vec FROM item_vecs WHERE space='fast'"))
    assert set(rows) == {"memory:"+a, "memory:"+b}
    assert kdb.execute("SELECT vec FROM item_vecs WHERE space='related' AND item=?", ("memory:"+b,)).fetchone()[0] == rows["memory:"+a]
    again = librarian.Librarian("test", registry={}, embedder=fake_embedder)
    again._load_engine(kdb)
    assert np.allclose(again.engine.vector("memory:"+a), np.frombuffer(rows["memory:"+a], np.float32))
    api.revise(db, a, "The harbor build uses a violet token", src="owner:cli")
    again.memories(kdb)
    assert not np.allclose(again.engine.vector("memory:"+a), lib.engine.vector("memory:"+a))


def test_transactional_index(data, fake_embedder):
    _, db = data
    emb = fake_embedder
    hashes = library.upsert_doc(db, {"id": "guide", "kind": "manual"}, ["blue key", "coffee cup"], emb.model)
    vectors = emb.embed(["blue key", "coffee cup"])
    library.put_vecs(db, emb.model, hashes, vectors)
    if not db.vec:
        pytest.skip("extension unavailable")
    table = vec.table(emb.model)
    assert {r[0] for r in db.execute(f"SELECT item FROM {table}")} == set(hashes)
    with pytest.raises(RuntimeError), library.write(db):
        library._drop_chunks(db, db.execute("SELECT n,id,hash FROM chunks").fetchall())
        assert not db.execute(f"SELECT 1 FROM {table}").fetchone()
        raise RuntimeError
    lib = librarian.Librarian("test", registry={}, embedder=emb)
    lib._load_engine(db)
    assert lib.engine.nearest(vectors[0], 2, {})[0][0] == lib.engine.search(vectors[0], 2)[0][0]
    assert lib.engine.worker.pid
    lib.engine.worker.close()


def test_walk_and_origin(data, fake_embedder):
    db, kdb = data
    a = idea(db, "The harbor launch needs a signoff")
    b = idea(db, "The build uses a blue key")
    c = idea(db, "The spare is in the locker")
    d = idea(db, "The receipt is in the vault", local_only=True)
    for x, y in [(a,b), (b,c), (a,d)]:
        api.link(db, x, "supports", y, src="owner:cli")
    lib = librarian.Librarian("test", registry={}, embedder=None)
    def ask(text):
        return lib.answer({"query": text})["hits"]
    hits = ask("harbor")
    assert [h["ref"] for h in hits] == [a,b,c]
    assert all(h["origin"]["log"] and h["raw"] for h in hits)
    assert hits[-1]["path"] == [a, "supports", b, "supports", c]
    assert hits[-1]["origin"]["rung"] == "walk"
    assert hits[-1]["strength"] == "weak"
    assert ask(d) == []
    api.unlink(db, b, "supports", c, src="owner:cli")
    assert [h["ref"] for h in ask("harbor")] == [a,b]
    lib.embedder = fake_embedder
    lib._load_engine(kdb)
    lib.memories(kdb)
    fake_embedder.embed = lambda _: pytest.fail("exact id should stop before embedding")
    assert [h["ref"] for h in ask(a)] == [a]


def test_local_contradiction_stays_private(data):
    db, kdb = data
    a = idea(db, "Shipping takes a day")
    b = idea(db, "Shipping takes a week", local_only=True)
    api.link(db, b, "contradicts", a, src="owner:cli")
    assert "against" not in recall._memories(["memory:"+a])["memory:"+a]


def test_fingerprint_before_fetch(data, tmp_path, monkeypatch):
    from lucytop.knowledge import fingerprint, guard
    db, kdb = data
    path = tmp_path/"notes.txt"
    path.write_text("violet key")
    reads = []
    fetch = guard.read
    monkeypatch.setattr(guard, "read", lambda p: reads.append(p) or fetch(p))
    for _ in range(2):
        assert fingerprint.look(kdb, db, str(path)) == "violet key"
    assert len(reads) == 1
    path.write_text("a new key")
    assert fingerprint.look(kdb, db, str(path)) == "a new key"
    assert len(reads) == 2
    assert fingerprint.look(kdb, db, str(tmp_path/".ssh"/"key")) is None


def test_local_recall_looks_only_at_mapped_file(data, tmp_path, monkeypatch):
    from lucytop.knowledge import guard
    db, kdb = data
    path = tmp_path/"notes.txt"
    path.write_text("violet key")
    reads, read = [], guard.read
    monkeypatch.setattr(guard, "read", lambda p: reads.append(p) or read(p))
    lib = librarian.Librarian("test", registry={}, embedder=None)
    request = {"query": str(path), "local": True}
    lib.answer(request)
    kdb.execute("INSERT INTO files(path,kind) VALUES(?, 'file')", (str(path),))
    lib.answer({**request, "local": False})
    assert not reads
    assert lib.answer(request)["hits"][0]["origin"]["rung"] == "look"
    assert lib.answer(request)["hits"][0]["origin"]["store"] == "fingerprint"
    assert reads == [str(path)]


def test_stage_before_voice_and_capture_context(data):
    from lucytop.knowledge import mind
    db, kdb = data
    a = idea(db, "The harbor deployment needs a review")
    b = idea(db, "A new release freezes the branch")
    api.link(db, a, "supports", b, src="owner:cli")
    lib = librarian.Librarian("test", registry={}, embedder=None)
    with closing(mind.Mind(state=db)) as live:
        lib.stage(live, "lucy", "harbor")  # topic from Mike, before a voice turn
        assert {"memory:"+a, "memory:"+b} <= {r["id"] for r in live.working_set("lucy")}
        assert not live.working_set("luke")
        c = idea(db, "Shipping the release takes an hour")
        assert {a,b} <= {r[0] for r in db.execute("SELECT ctx FROM graph.related WHERE idea=?", (c,))}
        assert db.execute("SELECT 1 FROM events WHERE topic='attend'").fetchone()


def test_dormant_hit_has_cause(data):
    db, kdb = data
    a = idea(db, "The harbor build needs a review")
    api.say(db, "idea.dormant", {"ids": [a], "why": "unused"}, "librarian:memory")
    hits = librarian.Librarian("test", registry={}, embedder=None).answer({"query": "harbor"})["hits"]
    assert hits[0]["status"] == "archived"
    with db:
        recall.said(db, {"query": "harbor", "k": 5}, "owner:cli", hits, "", 1.)
    assert api.get(db, a)["state"] == "live"


def test_qwen_space_needs_coverage_and_improvement(data):
    from lucytop.knowledge import spaces
    _, kdb = data
    for coverage, score, expected in [(0.8, .7, False), (1., .5, False), (1., .7, True)]:
        assert spaces.qualified(kdb, "qwen3-embedding:0.6b", "a"*64, coverage, .5, score) is expected
    assert not spaces.qualified(kdb, "qwen3-embedding:0.6b", "b"*64, 1., .5, None)
    assert kdb.execute("SELECT count(*) FROM spaces").fetchone()[0] == 2


def test_serving_needs_this_digest(data, settings):
    from lucytop.knowledge import embed, spaces
    _, kdb = data
    name = "qwen3-embedding:0.6b"
    settings(knowledge__ollama_model=name, knowledge__qwen__digest="a"*64)
    embed._put(kdb, embed.ACTIVE, {"manual": "long"})
    assert spaces.serving(kdb, "manual") == "fast"
    assert spaces.qualified(kdb, name, "a"*64, 1., .3, .4)
    assert spaces.serving(kdb, "manual") == "long"
    settings(knowledge__qwen__digest="b"*64)
    assert spaces.serving(kdb, "manual") == "fast"


def test_qwen_refuses_changed_digest(monkeypatch):
    from lucytop.knowledge.embed import OllamaEmbedder
    from lucytop.llm.adapters.http import Ollama
    adapter = Ollama("http://localhost")
    emb = OllamaEmbedder(adapter, "qwen3-embedding:0.6b")
    monkeypatch.setattr(adapter, "pinned", lambda *a: False)
    monkeypatch.setattr("lucytop.llm.adapters.http.fetch", lambda *a: pytest.fail("mixed spaces"))
    with pytest.raises(ValueError, match="digest"):
        emb.embed(["tea"])


@pytest.mark.slow
@pytest.mark.serial
def test_recall_at_100k(data, fake_embedder):
    """Time the warmed librarian, including SQL KNN, graph and provenance. No model download."""
    import time
    from lucytop.knowledge import ladder
    from lucytop.storage import message
    db, kdb = data
    emb = fake_embedder
    with db, message.work(why="synthetic day"), library.write(kdb):
        for i in range(100_000):
            key = f"m:{i}"
            text = f"The locker for shipment{i} is blue"
            api.say(db, "idea.form", dict(id=key, kind="claim", author="librarian:memory", claim=text,
                    confidence=1., memory="episode", source=[{"kind": "who", "locator": "test"}],
                    about=[{"ref": "project:shipping"}], related=[]), "librarian:memory", commit=False)
            library.put_item(kdb, "memory:"+key, "fast", emb.model, str(i), emb._row(text), time.time())
            if i and i % 4:
                api.say(db, "idea.link", {"from": f"m:{i-1}", "to": key, "type": "supports", "confidence": 1.,
                        "author": "librarian:memory"}, "librarian:memory", commit=False)
    assert db.execute("SELECT count(*) FROM graph.ideas").fetchone()[0] == 100_000
    lib = librarian.Librarian("test", registry={}, embedder=emb)
    lib._load_engine(kdb)
    times = []
    try:
        lib.answer({"query": "shipment0"})
        ladder.TIMES.clear()
        for i in range(0, 100_000, 2500):
            start = time.monotonic()
            got = lib.answer({"query": f"shipment{i}", "k": 5})
            times.append(1000*(time.monotonic()-start))
            assert got["hits"] and got["hits"][0]["ref"] == f"m:{i}" and not got.get("notice")
        p50, p95 = np.percentile(times, [50,95])
        walk = max(ladder.TIMES)
        print(f"100k ideas, ms: p50 {p50:.2f}, p95 {p95:.2f}, walk {walk:.2f}")
        assert p50 < 50 and p95 < 150 and walk < 30
    finally:
        if lib.engine.worker:
            lib.engine.worker.close()


def test_forget_rewrites_vector_backup(data, tmp_path, fake_embedder):
    from lucytop.knowledge import evals
    from lucytop.storage import db as storage
    import time
    _, db = data
    file = tmp_path/"knowledge.sqlite3"
    with library.write(db):
        library.put_item(db, "memory:g", "fast", "demo", "g", np.ones(4), 0)
        library.put_item(db, "memory:k", "fast", "demo", "k", np.ones(4), 0)
    with closing(storage.plain(file)) as backup:
        db.backup(backup)
    evals.forget_db(file, {"memories": ["g"], "needles": ["gone"]}, time.time())
    with closing(storage.plain(file)) as check:
        assert check.execute("SELECT item FROM item_vecs").fetchall() == [("memory:k",)]
        if vec.load(check)[0]:
            assert check.execute(f"SELECT item FROM {vec.table('demo')}").fetchall() == [("memory:k",)]


def test_walk_follows_visible_journal_sources_before_cutoff(data):
    _, kdb = data
    for i, (kind, text) in enumerate([("act", "harbor"), ("line", "harbor plans"), ("line", "harbor plans approved")], 1):
        library.upsert_doc(kdb, {"kind": kind, "id": f"{kind}:{i}", "meta": {"episode": 7, "journal": i}}, [text])

    def first(mode):
        return recall.search(kdb, "harbor", None, None, k=1, mode=mode)[0]

    assert first("spread")["id"] == "act:1"
    hit = first("walk")
    assert hit["path"] == ["act:1", "part_of", "episode:7", "contains", "line:2"]
    assert hit["origin"]["store"] == "journal" and hit["raw"] == ["harbor plans"]
    kdb.execute("UPDATE docs SET meta=json_set(meta,'$.local_only',1) WHERE id='line:3'")
    assert first("walk")["id"] == "act:1"


def test_source_walk_keeps_independent_top_and_replaces_archived(data):
    _, kdb = data
    for i, kind in enumerate(("manual", "line", "act", "line")):
        library.upsert_doc(kdb, {"kind": kind, "id": f"{kind}:{i}", "importance": .1 if not i else 0,
                                 "meta": {"episode": 8, "journal": i}}, ["cobalt"])
    assert recall.search(kdb, "cobalt", None, None, k=1)[0]["id"] == "manual:0"
    kdb.execute("UPDATE chunks SET archived=1 WHERE doc='manual:0'")
    assert len(recall._keywords(kdb, "cobalt", None, None, 3)) == 3


def test_voice_before_relay(data, monkeypatch):
    from lucytop.knowledge import ladder, monologue
    from lucytop.storage import message

    db, kdb = data
    lib = librarian.Librarian("test", registry={}, embedder=None)
    monkeypatch.setattr(recall, "ask", lambda req, wait: lib.answer(req))
    library.upsert_doc(kdb, {"id": "other", "kind": "manual"}, ["cobalt"])
    with message.work(conversation="port"):
        hop = idea(db, "The harbor needs a permit")
        monologue.note("luke", "The harbor uses scarlet", db=db, extra={"local_only": True})
    with message.work(conversation="elsewhere"):
        monologue.note("luke", "The harbor uses amber", db=db)
        monologue.note("luke", "The harbor uses cobalt", db=db, extra={"thread": {"id": "port"}})
    _, pending, words = ladder.follow(db, [hop])
    assert len(pending) == 1 and pending[0]["ref"].startswith("journal:")
    assert pending[0]["outbox"] and "log" not in pending[0]
    assert "cobalt" in words[-1]
    hit = recall.recall("inspection", kinds=["manual"], via=[hop], quiet=True)[0]
    assert hit["id"] == "other" and hit["origin"]["heard"] == pending
    cursor = ladder.Log.cursor

    def during_read(log, store):
        old = cursor(log, store)
        monkeypatch.setattr(ladder.Log, "cursor", cursor)
        api.settle(db)
        return old

    monkeypatch.setattr(ladder.Log, "cursor", during_read)
    _, heard, after = ladder.follow(db, [hop])
    assert len(heard) == 1 and heard[0]["log"] and heard[0]["ref"] == pending[0]["ref"]
    assert after == words == ladder.follow(db, [hop])[2]


def test_continue_at_middle_with_other_voice_and_keep(data, monkeypatch):
    import io
    from types import SimpleNamespace
    from lucytop.knowledge import monologue
    from lucytop.knowledge.mind import cli
    from lucytop.lucy import mcp
    from lucytop.storage import message

    db, kdb = data
    with message.work(why="shipping discussion", conversation="shipping"):
        a = idea(db, "Maple cargo needs a permit")
        b = api.form(db, "The harbor changes shifts", src="session:lucy", about=["job:shipping"], source=["event:7"])
        monologue.note("luke", "The harbor uses the cobalt locker", db=db)
        c = idea(db, "Later ferries use the pier")
    with message.work(why="different conversation", conversation="outside"):
        monologue.note("luke", "The harbor uses the scarlet locker", db=db)
        api.link(db, a, "supports", b, src="owner:cli")
        api.link(db, b, "supports", c, src="owner:cli")
    for key, text in [("earlier", "Maple"), ("selected", "shifts"), ("other", "cobalt"), ("wrong", "scarlet"), ("later", "ferries")]:
        library.upsert_doc(kdb, {"id": key, "kind": "manual"}, [text])
    count = lambda: db.execute("SELECT count(*) FROM graph.ideas").fetchone()[0]
    before = count()
    lib = librarian.Librarian("test", registry={}, embedder=None)
    monkeypatch.setattr(recall, "ask", lambda req, wait: lib.answer(req))
    hits = recall.recall("inspection", kinds=["manual"], via=[a,b], agent="lucy", quiet=True)
    assert {h["id"] for h in hits} == {"earlier", "selected", "other"}
    assert hits[0]["origin"]["via"] == [a,b]
    assert any(x["voice"] == "luke" and x["log"] for x in hits[0]["origin"]["heard"])
    private = idea(db, "The harbor has a private ledger", local_only=True)
    with pytest.raises(api.Refused):
        recall.recall("inspection", via=[a, private], quiet=True)
    with pytest.raises(api.Refused):
        api.form(db, "The ledger records permits", about=["job:shipping"], source=["owner"], src="owner:cli", via=[private,b])
    assert count() == before + 1
    with monkeypatch.context() as patch:
        patch.setattr(recall, "ask", lambda req, wait: None)
        assert {a, b} <= {h["ref"] for h in recall.recall("inspection", kinds=["memory"], via=[a,b], quiet=True)}
    assert not recall.recall("inspection", kinds=["manual"], quiet=True)
    with monkeypatch.context() as patch:
        patch.setenv("LUCY_PANE", "C")
        assert "cobalt" in mcp.recall("inspection", kinds="manual", via=[a,b])
        kept = mcp.ideas(f'ideas: [{{new: {{text: "The permit belongs in the cobalt locker", about: [job:shipping], via: [{a}, {b}]}}}}]')
        assert "OK: new " in kept
    saved = kept.split()[-1]
    hit = lib.answer({"query": saved})["hits"][0]
    assert hit["origin"]["via"] == [a,b]
    assert any("luke" in x for x in hit["path"])
    lineage = {r[0] for r in db.execute("SELECT source FROM graph.lineage WHERE item=?", ("memory:"+saved,))}
    assert {"memory:"+a, "memory:"+b} <= lineage and any(s.startswith("journal:") for s in lineage)
    assert [l["type"] for l in api.get(db, saved)["links"]] == ["part_of", "part_of"]
    out = io.StringIO()
    args = SimpleNamespace(ideas=["new","Maple permits expire on Monday"], about=["job:shipping"], via=[a,b])
    assert cli.run_cli(args, out) == 0
    assert lib.answer({"query": out.getvalue().split()[-1]})["hits"][0]["origin"]["via"] == [a,b]
    monkeypatch.setattr(recall, "ask", lambda req, wait: None)
    monkeypatch.setattr(recall, "library_path", lambda: store.path().with_name("missing.sqlite3"))
    assert recall.recall(saved, quiet=True)[0]["origin"]["via"] == [a,b]


def test_ingest_sourced_hypothesis_once(data):
    from lucytop.knowledge import mind
    from lucytop.plane import bus
    from lucytop.storage.log import Log
    db, kdb = data
    a = idea(db, "The harbor crane needs a zephyr permit")
    idea(db, "The harbor crane has a private inspection", local_only=True)
    b = idea(db, "The harbor crane inspection is due")
    event = next(e for e in bus.events_since(db, 0) if e["topic"] == "idea.form" and e["payload"]["id"] == b)
    with closing(mind.Mind(state=db)) as live:
        live.ingest(event)
        live.ingest(event)
    links = Log().query(kind="idea.link")
    assert len(links) == 1 and links[0]["cause"] == api.get(db, b)["bus_first"]
    assert links[0]["src"].startswith("librarian:") and links[0]["body"]["confidence"] < 1
    hit = next(h for h in librarian.Librarian("test", registry={}, embedder=None).answer({"query":"zephyr"})["hits"] if h["ref"] == b)
    assert hit["path"] == [a, "similar", b]
    assert links[0]["id"] in hit["origin"]["log"] and hit["strength"] == "weak"


@pytest.mark.slow
@pytest.mark.serial
def test_cold_vector_worker_does_not_consume_a_second_deadline(data, fake_embedder, monkeypatch):
    import subprocess
    import time

    _, kdb = data
    if not kdb.vec:
        pytest.skip("extension unavailable")
    hashes = library.upsert_doc(kdb, {"id": "blue", "kind": "manual"}, ["blue key"], fake_embedder.model)
    library.put_vecs(kdb, fake_embedder.model, hashes, fake_embedder.embed(["blue key"]))
    lib = librarian.Librarian("test", registry={}, embedder=fake_embedder)
    lib._load_engine(kdb)
    popen = subprocess.Popen

    def slow_boot(args, *a, **kw):
        if isinstance(args, list) and len(args) > 2 and "from lucytop.storage.vec import serve" in args[2]:
            args = [*args[:2], "import time; time.sleep(.5); "+args[2], *args[3:]]
        return popen(args, *a, **kw)

    monkeypatch.setattr(subprocess, "Popen", slow_boot)
    try:
        start = time.monotonic()
        answer = lib.answer({"query": "blue key"})
        assert time.monotonic()-start < recall.setting("recall_deadline")
        assert answer["hits"][0]["id"] == "blue" and not answer.get("notice")
        worker = lib.engine.worker
        assert worker.pid and not worker.ready
        assert lib.packet_search("blue key", 5)["hits"][0]["id"] == "blue"
        import select
        assert select.select([worker.process.stdout], [], [], 5)[0]
        start = time.monotonic()
        assert lib.answer({"query": "blue key"})["hits"][0]["id"] == "blue"
        assert worker.ready and time.monotonic()-start < recall.setting("recall_deadline")
    finally:
        lib.engine.worker.close()


def test_default_recall_keeps_supported_plan_and_restart(data, monkeypatch, settings):
    import time
    settings(**{"knowledge.recall_candidates": 5})
    _, kdb = data
    plan = "design:terminals"
    library.upsert_doc(kdb, {"id": plan, "kind": "lucytop", "hard": True}, [
        "### Leaving tmux", "M6 replaces tmux with a PTY session host"])
    for i in range(8):
        library.upsert_doc(kdb, {"id": f"code:{i}", "kind": "file_summary", "importance": .6,
                                 "at": time.time()}, [f"tmux tmux tmux method {i}"])
    library.upsert_doc(kdb, {"id": "line:7", "kind": "line", "meta": {"journal": 7, "voice": "owner"},
                             "at": time.time()}, ["tmux respawn-pane restart succeeded"])
    keys = [r[0] for r in kdb.execute("SELECT id FROM chunks WHERE doc=? ORDER BY seq", (plan,))]
    restart = kdb.execute("SELECT id FROM chunks WHERE doc='line:7'").fetchone()[0]

    def meaning(spaces, query, *args):
        return ([[restart] if "restart" in query else keys], [])

    monkeypatch.setattr(recall, "meaning", meaning)
    book = librarian.Librarian("test", registry={}, embedder=None)
    hits = book.answer({"query": "what happened to tmux?", "k": 5})["hits"]
    assert any(h["id"] == plan and "PTY" in h["text"] and h["origin"]["store"] == "knowledge" for h in hits)
    # Repeated incidental mentions must not displace evidence for a more specific question.
    hits = book.answer({"query": "tmux clipboard copy buffer", "k": 5})["hits"]
    assert all(h["id"] != plan for h in hits)
    kdb.execute("UPDATE chunks SET text='Leaving tmux' WHERE doc=?", (plan,))
    assert all(h["id"] != plan for h in book.answer({"query": "what happened to tmux?", "k": 5})["hits"])
    hits = book.answer({"query": "tmux pane restart", "k": 5})["hits"]
    assert any(h["id"] == "line:7" and h["origin"]["store"] == "journal" for h in hits)


def test_keep_design_decision_then_ingest(data, monkeypatch):
    import argparse
    import io
    from lucytop.knowledge import mind
    from lucytop.knowledge.mind import cli
    from lucytop.lucy import mcp
    from lucytop.plane import bus
    from lucytop.storage import message
    from lucytop.storage.log import Log

    db, kdb = data
    source = "lucytop:docs/design/56_Plan_Beta_3.md"
    claim = "The terminal session host replaces tmux with a PTY"
    ref = "docs/design/56_Plan_Beta_3.md"
    library.upsert_doc(kdb, {"id": source, "kind": "lucytop", "ref": ref}, [claim])
    book = librarian.Librarian("test", registry={}, embedder=None)
    hit = book.answer({"query": "tmux"})["hits"][0]
    assert hit["id"] == source
    assert not db.execute("SELECT 1 FROM graph.ideas").fetchone()
    cause = idea(db, "The owner requested a terminal design review")
    parser = argparse.ArgumentParser()
    cli.add_flags(parser)
    args = parser.parse_args(["--ideas", "new", claim, "--about", "project:terminal", "--evidence", hit["ref"]])
    out = io.StringIO()
    with message.work(cause=f"#{api.get(db, cause)['bus_first']}"):
        assert cli.run_cli(args, out) == 0
    kept = out.getvalue().split()[-1]
    assert [s["locator"] for s in api.get(db, kept)["source"]] == ["owner:cli", ref]
    assert Log().query(item="idea:"+kept)[0]["cause"] == api.get(db, cause)["bus_first"]
    assert any(h["ref"] == kept for h in book.answer({"query": "tmux"})["hits"])
    monkeypatch.setenv("LUCY_PANE", "C")
    block = "ideas: [{new: {text: The terminal session host keeps a shell alive, about: [project:terminal], evidence: %s}}]"
    library.upsert_doc(kdb, {"id": "secret", "kind": "lucytop", "meta": {"local_only": True}}, ["private"])
    for bad in ("secret", "missing"):
        assert "Refused" in mcp.ideas(block % bad)
    with message.work(cause=f"#{api.get(db, kept)['bus_first']}"):
        result = mcp.ideas(block % ref)
    assert "OK: new" in result
    new = result.split()[-1]
    turn, document = api.get(db, new)["source"]
    assert turn["kind"] == "turn" and turn["locator"].startswith("event:")
    assert document["locator"] == ref
    assert Log().query(item="idea:"+new)[0]["cause"] == api.get(db, kept)["bus_first"]
    event = next(e for e in bus.events_since(db, 0, ["idea.form"]) if e["payload"]["id"] == new)
    with closing(mind.Mind(state=db)) as live:
        live.ingest(event)
    link = Log().query(kind="idea.link")[0]
    assert link["cause"] == api.get(db, new)["bus_first"]
    assert link["body"]["type"] == "similar" and {link["body"]["from"], link["body"]["to"]} == {kept, new}
