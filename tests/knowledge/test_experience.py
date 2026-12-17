"""Doc 51 step 1 (mechanism 3, Librarian.experience): lines, acts, episodes and collector change batches become library
items recalled by meaning, each with who, when and how sure exactly and its masked raw text; kept-local stays local; an
item goes with its record; passes are coalesced on bus events and bounded, and never feed memories or the mind's
associations (no new model calls). Scratch HOME, the fake embedder."""
import json

import pytest

import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as store

SECRET = "ghp_Zq81ExperienceSecret0123456789"
T = 1_765_000_000.0


@pytest.fixture
def lib(fake_embedder):
    state, kdb = store.open_db(), lucy_library.connect()
    lib = lucy_librarian.Librarian(store.local_host(), registry={}, embedder=fake_embedder, clock=lambda: T+3600)
    lib._db = state
    lib._load_engine(kdb)
    yield lib, state, kdb
    lib._db = None
    kdb.close()
    state.close()


def _journal(state, source, kind, text, refs=None, **kw):
    with state:
        return lucy_journal.record_now(state, source, kind, text, refs=refs, at=kw.pop("at", T+12.5), **kw)


def _item(kdb, id):
    row = kdb.execute("SELECT kind, at, meta FROM docs WHERE id=?", (id,)).fetchone()
    return row and {"kind": row[0], "at": row[1], **json.loads(row[2])}, " ".join(
        r[0] for r in kdb.execute("SELECT text FROM chunks WHERE doc=? ORDER BY seq", (id,)))


def _find(lib, kdb, words, kind, local=True):
    return [h["id"] for h in lucy_recall.search(kdb, words, lib.embedder, lib.engine, kinds=[kind], k=5, local=local)]


@pytest.mark.parametrize("what, kind, who, conf, words", [
    ("owner", "line", "owner", "owner", "fresh backup"),
    ("voice", "line", "lucy", "medium", "Spotlight indexing"),
    ("lazy", "line", "owner", "owner", "GITHUB_TOKEN"),
    ("act", "act", "luke", "unconfirmed", "disk slow"),
    ("summary", "line", "librarian", "unconfirmed", "unmounted for 4 days"),
    ("episode", "episode", ["owner", "lazy"], "2 lines", "under load"),
    ("change", "change", "collector", "fact", "92% used"),
])
def test_experience_becomes_items_with_who_when_and_how_sure(lib, what, kind, who, conf, words):
    lib_, state, kdb = lib
    if what == "owner":
        _journal(state, "user", "finding", "never update without a fresh backup", {"voice": "owner", "monologue": "stream"})
    elif what == "voice":
        _journal(state, "lucy-claude", "finding", "Spotlight indexing after a drive was mounted",
                 {"voice": "lucy", "pane": "C", "monologue": "stream", "confidence": "medium"})
    elif what == "lazy":
        _journal(state, "lazy", "request", f"export GITHUB_TOKEN={SECRET}")
    elif what == "act":
        _journal(state, "lucy-claude", "command", "recall(query=disk slow)", {"pane": "CC"})
    elif what == "summary":
        store.publish(state, "librarian.summary", "librarian", {"text": "Volume Backup was unmounted for 4 days"})
    elif what == "episode":
        _journal(state, "lazy", "request", "why is the fan loud", key="r1", at=T)
        _journal(state, "lazy", "reply", "the fan is loud under load", key="r1", end=True, at=T+5)
    else:
        for value in ("88% used", "88% used", "92% used"):
            store.write(state, store.local_host(), "volumes", [["Volume · Data", value]], 60, kind="state")
    assert lib_.experience(kdb)["stored"]
    id = kdb.execute("SELECT id FROM docs WHERE kind=? ORDER BY at DESC", (kind,)).fetchone()[0]
    item, text = _item(kdb, id)
    assert item["who"] == who and item["conf"] == conf and words in text and SECRET not in text
    if what in ("owner", "voice", "lazy", "act"):
        assert item["at"] == T+12.5 and item["journal"] == int(id.split(":")[1])   # exactly when, and the record
    assert id in _find(lib_, kdb, words, kind, local=False)   # by meaning and keywords, for a cloud voice too


def test_kept_local_stays_local_and_an_item_goes_with_its_record(lib):
    lib_, state, kdb = lib
    marked = _journal(state, "lucy-claude", "finding", f"zqgarden sister in quito {lucy_stacks.LOCAL_MARK}",
                      {"voice": "lucy", "pane": "C", "monologue": "stream"})
    plain = _journal(state, "user", "finding", "the owner is job-hunting", {"voice": "owner", "monologue": "stream"})
    lib_.experience(kdb)
    assert f"line:{marked}" in _find(lib_, kdb, "zqgarden sister quito", "line")
    assert f"line:{marked}" not in _find(lib_, kdb, "zqgarden sister quito", "line", local=False)   # cloud_safe drops it
    with state:
        state.execute("DELETE FROM record.journal WHERE id=?", (plain,))
    assert lib_.experience(kdb)["removed"] == 1
    assert _item(kdb, f"line:{plain}") == (None, "") and f"line:{plain}" not in _find(lib_, kdb, "job-hunting", "line")
    assert not any(e.startswith(lucy_library.chunk_id(f"line:{plain}", 0)) for e in lib_.engine.ids())   # vectors too


def test_passes_coalesce_on_events_stay_bounded_and_feed_no_memories_or_associations(lib, settings, monkeypatch):
    lib_, state, kdb = lib
    settings(**{"knowledge.embed_batch": 2})
    clock = [100.0]
    lib_.monotonic = lambda: clock[0]
    lib_.experience_event("dashboard.view")
    assert lib_.experience_due is None   # an event that names no experience
    lib_.experience_event("journal.user")
    assert not lib_.experience_ready()
    clock[0] += 5
    with monkeypatch.context() as m:
        m.setattr(lib_, "paused", lambda: True)
        assert not lib_.experience_ready() and lib_.experience(kdb)["stored"] == 0   # F12: it waits
    assert lib_.experience_ready()
    for n in range(3):
        _journal(state, "lucy-claude", "finding", f"disk slow again number {n}", {"voice": "lucy", "monologue": "stream"})
    assert lib_.experience(kdb)["more"] and lib_.experience_due is not None   # bounded: the rest at the next pass
    lib_.experience(kdb)
    assert kdb.execute("SELECT COUNT(*) FROM docs WHERE kind='line'").fetchone()[0] == 3
    assert lib_.candidates(kdb) == 0 and lib_.similar("disk slow again", 5) == []   # no memory_propose, no association


@pytest.mark.slow
@pytest.mark.serial
def test_voice_intake_while_memory_embedding_is_blocked(lib, monkeypatch):
    import numpy as np
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor
    from lucytop.knowledge import monologue, erase
    from lucytop.knowledge.mind import api
    from lucytop.storage import message

    book, state, kdb = lib
    started, release, stop = threading.Event(), threading.Event(), threading.Event()
    original = book.embedder.embed

    def blocked(texts):
        if any("obsolete" in t for t in texts):
            started.set()
            assert release.wait(8)
        return original(texts)

    monkeypatch.setattr(book.embedder, "embed", blocked)
    monkeypatch.setattr(lucy_recall, "ask", lambda req, wait: book.answer(req))
    a = api.form(state, "Maple cargo needs a permit", src="owner:cli", about=["job:cargo"], source=["owner"])
    with message.work(why="shipping", conversation="port"):
        b = api.form(state, "The harbor chart is obsolete", src="session:lucy", about=["job:cargo"], source=["event:1"])

    def speak():
        try:
            assert started.wait(5)
            assert book.lock.acquire(timeout=.1)
            book.lock.release()
            with store.connect() as writer, message.work(cause=1, conversation="port"):
                monologue.note("luke", "The harbor uses the cobalt locker", db=writer)
                monologue.note("luke", "The harbor uses the scarlet locker", db=writer, extra={"local_only": True})
                api.revise(writer, b, "The harbor has a replacement chart", src="session:lucy")
            until = time.monotonic()+1.5
            while time.monotonic() < until:
                hits = lucy_recall.recall("permit", kinds=["line"], via=[a,b], quiet=True)
                if hits:
                    break
                time.sleep(.01)
            assert hits, (thread.is_alive(), len(book.lines))
            assert "cobalt" in hits[0]["text"] and hits[0]["who"] == "luke"
            assert hits[0]["origin"]["cause"] == 1 and hits[0]["origin"]["event"]
            assert not lucy_recall.recall("scarlet", kinds=["line"], quiet=True)
            assert book.packet_search("cobalt", 3)["hits"][0]["id"] == hits[0]["id"]
        finally:
            release.set()

    thread = threading.Thread(target=book.intake, args=(stop,))
    thread.start()
    try:
        with ThreadPoolExecutor(1) as pool:
            other = pool.submit(speak)
            book.memories(kdb)
            other.result()
        assert book.engine.vector("memory:"+b) is None
        book.memories(kdb)
        assert np.allclose(book.engine.vector("memory:"+b), original(["The harbor has a replacement chart"])[0])
        book.experience(kdb)
        assert book.answer({"query": "cobalt", "kinds": ["line"]})["hits"][0]["origin"]["cause"] == 1
    finally:
        stop.set()
        thread.join(5)
    assert not thread.is_alive()
    erase.erase(["memory:"+b], by="cli", db=state, library_db=kdb, engines=[book.engine])
    restarted = lucy_librarian.Librarian("test", registry={}, embedder=book.embedder)
    restarted._load_engine(kdb)
    restarted.memories(kdb)
    assert restarted.engine.vector("memory:"+b) is None
    restarted._state().close()


@pytest.mark.slow
@pytest.mark.serial
def test_voice_cursor_pause_burst_and_missing_vectors_after_restart(lib, settings):
    import threading
    import time
    from lucytop.plane import pause

    book, state, kdb = lib
    settings(**{"knowledge.embed_batch": 2})
    with lucy_library.write(kdb):
        lucy_library.set_meta(kdb, "experience.voice", 0)
    pause.on(state, "owner")
    ids = [_journal(state, "lucy-claude", "reply", f"Cargo permit {n}") for n in range(7)]
    stop = threading.Event()
    t = threading.Thread(target=book.intake, args=(stop,))
    t.start()
    try:
        time.sleep(.1)
        assert not kdb.execute("SELECT 1 FROM docs WHERE kind='line'").fetchone()
        pause.off(state, "owner")
        end = time.monotonic()+2
        while time.monotonic() < end and len(book.lines) < len(ids):
            time.sleep(.01)
        assert len(book.lines) == len(ids)
    finally:
        stop.set()
        t.join(5)
    fresh = lucy_librarian.Librarian("test", registry={}, embedder=book.embedder)
    fresh._load_engine(kdb)
    while fresh.lines:
        fresh._embed_lines(kdb)
    assert fresh.engine.size == len(ids)
    assert len(set(fresh.engine.ids())) == len(ids)
    assert lucy_library.meta(kdb, "experience.journal") is None
    fresh._state().close()


@pytest.mark.parametrize("change", ["edit", "forget"])
def test_voice_change_after_read_never_restores_old_text(lib, monkeypatch, change):
    from lucytop.plane import bus
    from lucytop.knowledge import erase

    book, state, kdb = lib
    text = "The zephyr permit number was cancelled"
    ident = _journal(state, "lucy-claude", "reply", text)
    event = bus.events_since(state, 0, ["journal.lucy-claude"])[-1]
    write = lucy_library.upsert_doc

    def race(*args, **kwargs):
        if change == "edit":
            with state:
                state.execute("UPDATE record.journal SET text=? WHERE id=?", ("A revised permit", ident))
        else:
            erase.erase([], by="cli", texts=[text], db=state, library_db=kdb, engines=[book.engine])
        return write(*args, **kwargs)

    monkeypatch.setattr(lucy_library, "upsert_doc", race)
    book._voice_line(state, kdb, event)
    assert not lucy_recall._keywords(kdb, "zephyr", None, None, 5)


def test_fresh_lines_embed_before_backlog(lib, monkeypatch):
    from lucytop.knowledge import indexers
    from lucytop.plane import bus

    book, state, kdb = lib
    _journal(state, "lucy-claude", "reply", "Priority receipt")
    event = bus.events_since(state, 0, ["journal.lucy-claude"])[-1]

    class Backlog:
        def discover(self, stop=None, report=None):
            yield {"id": "manual:test"}

        def read(self, src):
            return {"kind": "manual"}, ["backlog one", "backlog two"]

    monkeypatch.setitem(indexers.REGISTRY, "manuals", Backlog())
    book.registry = None
    book.batches["manuals"] = 1
    original = book.embedder.embed

    def embed(texts):
        if texts == ["backlog one"]:
            book._voice_line(state, kdb, event)
        return original(texts)

    monkeypatch.setattr(book.embedder, "embed", embed)
    book._index(kdb, "manuals", lambda: False)
    assert book.embedder.calls[:3] == [["backlog one"], ["Priority receipt"], ["backlog two"]]


@pytest.mark.slow
@pytest.mark.serial
@pytest.mark.needs_model
def test_mixed_intake_50_per_second(model_dir):
    """Real commits, FTS, MiniLM, worker and recall socket. Neither the bus interval nor deadlines are overridden."""
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import closing
    from queue import Queue

    import numpy as np
    from lucytop.knowledge import embed, monologue
    from lucytop.storage import message

    book = lucy_librarian.Librarian("test", registry={}, embedder=embed.load("minilm", folder=model_dir))
    assert book.embedder
    stop, committed = threading.Event(), Queue()
    thread = threading.Thread(target=book.intake, args=(stop,))
    server = lucy_recall.Server(book.answer)
    count, rate = 150, 50

    def speak():
        with closing(store.open_db()) as writer, message.work(why="cargo watch", conversation="shipping"):
            start = time.monotonic()
            for i in range(count):
                time.sleep(max(0, start+i/rate-time.monotonic()))
                word = f"manifest{i:04}"
                if i % 3 == 2:
                    _journal(writer, "user", "finding", f"Check permit {word}", {"voice": "owner", "monologue": "stream"}, at=time.time())
                else:
                    monologue.note(("lucy", "luke")[i % 3], f"The harbor permit is {word}", db=writer)
                committed.put((word, time.monotonic()))
            return count/(time.monotonic()-start)

    def read():
        visibility, latency = [], []
        with closing(lucy_recall.open_library()) as reader:
            for i in range(count):
                word, at = committed.get(timeout=5)
                while not lucy_recall._keywords(reader, word, ["line"], None, 1):
                    assert time.monotonic()-at < 3
                    time.sleep(.001)
                visibility.append(1000*(time.monotonic()-at))
                start = time.monotonic()
                hits = book.packet_search(word, 5)["hits"] if i%2 else lucy_recall.recall(word, kinds=["line"], k=5, quiet=True)
                latency.append(1000*(time.monotonic()-start))
                assert any(word in h["text"] and h["origin"]["event"] for h in hits)
        return np.percentile(visibility, [50,95]), np.percentile(latency, [50,95])

    with closing(lucy_library.connect()) as kdb:
        book._load_engine(kdb)
        book._state()
        assert server.start()
        thread.start()
        try:
            with ThreadPoolExecutor(2) as pool:
                writer, reader = pool.submit(speak), pool.submit(read)
                while not reader.done():
                    book._embed_lines(kdb)
                    time.sleep(.005)
                visible, latency = reader.result()
                actual = writer.result()
                while book.lines:
                    book._embed_lines(kdb)
                print(f"mixed {count} at {actual:.1f}/s, visibility p50/p95 ms {visible}, recall {latency}, indexed {book.engine.size}")
                assert book.engine.size == count
                assert visible[1] < 150 and latency[0] < 50 and latency[1] < 150
        finally:
            stop.set()
            thread.join(5)
            server.stop()
            if book.engine.worker:
                book.engine.worker.close()
            book._state().close()


def test_packet_keeps_matching_line_beside_older_semantic_hit(lib, monkeypatch):
    book, state, kdb = lib
    _journal(state, "lucy-claude", "reply", "Harbor permit maple")
    book.experience(kdb)
    from lucytop.plane import bus
    fresh = _journal(state, "lucy-claude", "reply", "Harbor permit cobalt")
    book._voice_line(state, kdb, bus.events_since(state, 0, ["journal.lucy-claude"])[-1])
    older = book.embedder.embed(["Harbor permit maple"])
    monkeypatch.setattr(book.embedder, "embed", lambda texts: older)
    assert "line:"+str(fresh) in [h["id"] for h in book.packet_search("cobalt", 5)["hits"]]
