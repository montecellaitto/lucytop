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
