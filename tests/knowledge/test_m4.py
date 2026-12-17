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
