"""K-a (plan 35 correction 2, design 38 §3.4): length-sorted embedding slices, the per-kind cut, and the librarian's
awake/idle batch sizes that bound how long the engine lock is held. Fakes only."""
import threading

import numpy as np
import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.embed as lucy_embed
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.memory as lucy_memory
import lucytop.plane.store as lucy_store
from tests.knowledge.conftest import FakeEmbedder


def settings(monkeypatch, **values):
    real = lucy_config.get
    values = {k.replace("__", "."): v for k, v in values.items()}
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: values[key] if key in values else real(key, *a))


class Port:
    def __init__(self, name, shape=None):
        self.name, self.shape = name, shape


class Tok:
    """A stand-in tokenizer: one id per word, padded to the slice's longest text (as tokenizers pads)."""
    def encode_batch(self, texts):
        longest = max(len(t.split()) for t in texts)

        class Enc:
            def __init__(self, n):
                self.ids = [2]*n+[0]*(longest-n)
                self.attention_mask = [1]*n+[0]*(longest-n)
                self.type_ids = [0]*longest
        return [Enc(len(t.split())) for t in texts]


class Session:
    def __init__(self):
        self.widths = []   # padded width of each slice run

    def get_inputs(self):
        return [Port("input_ids"), Port("attention_mask")]

    def get_outputs(self):
        return [Port("out", ["batch", "seq", 2])]

    def run(self, names, feeds):
        ids, mask = feeds["input_ids"], feeds["attention_mask"]
        self.widths.append((ids.shape[1], [int(m.sum()) for m in mask]))
        lengths = mask.sum(axis=1, keepdims=True)[..., None].astype(np.float32)
        return [np.concatenate([np.broadcast_to(lengths, ids.shape+(1,)), np.ones(ids.shape+(1,), np.float32)], axis=-1)]


def test_batches_sorted_by_length(monkeypatch):
    settings(monkeypatch, knowledge__embed_batch=3, knowledge__sort_by_length=True)
    lengths = [40, 1, 39, 2, 38, 3, 37, 4, 36]
    texts = [" ".join(["w"]*n) for n in lengths]
    session = Session()
    rows = lucy_embed.MiniLM("minilm", session, Tok()).embed(texts)
    # each slice holds texts of about one length: the short ones together, the long ones together
    assert [sorted(real) for _, real in session.widths] == [[1, 2, 3], [4, 36, 37], [38, 39, 40]]
    padded = sum(width*len(real) for width, real in session.widths)
    # rows come back in the caller's order (the first feature is the text's length, before normalising)
    expect = np.array([[n, 1.0] for n in lengths])
    assert np.allclose(rows, expect/np.linalg.norm(expect, axis=1, keepdims=True), atol=1e-6)
    assert [i for part in lucy_embed.slices(texts, 4) for i in part] == sorted(range(9), key=lambda i: lengths[i])
    settings(monkeypatch, knowledge__embed_batch=3, knowledge__sort_by_length=False)
    unsorted = Session()
    lucy_embed.MiniLM("minilm", unsorted, Tok()).embed(texts)
    assert padded < sum(width*len(real) for width, real in unsorted.widths)   # less padding than in caller order


def test_truncate_per_kind(monkeypatch):
    settings(monkeypatch, knowledge__truncate={"statement": 4, "change": 64})
    long = "nginx listens_on port:tcp:443 in launchd because the config said so last week"
    assert lucy_embed.truncate(long, "statement") == "nginx listens_on port:tcp:443 in"[:16].rsplit(" ", 1)[0]
    assert lucy_embed.tokens(lucy_embed.truncate(long, "statement")) <= 4
    assert lucy_embed.truncate(long, "manual") == long and lucy_embed.truncate(long, None) == long
    assert lucy_embed.truncate("x"*100, "statement") == "x"*16
    emb = FakeEmbedder()
    lucy_embed.embed_texts(emb, [long, long], ["statement", "manual"])
    assert emb.calls[-1] == [lucy_embed.truncate(long, "statement"), long]
    assert lucy_config.get("knowledge.truncate") == {"statement": 4, "change": 64}


@pytest.fixture
def lib(fake_embedder):
    class Recording(FakeEmbedder):
        def __init__(self):
            super().__init__()
            self.locked = []

        def embed(self, texts):
            self.locked.append((len(list(texts)), lib.lock.locked()))
            return super().embed(texts)
    emb = Recording()
    lib = lucy_librarian.Librarian("h", registry={}, embedder=emb)
    kdb = lucy_library.connect()
    lib._load_engine(kdb)
    lib.paused = lambda: False
    yield lib, kdb, emb
    kdb.close()
    if lib._db is not None:
        lib._db.close()


def test_awake_batch_bounds_lock(lib, monkeypatch):
    lib, kdb, emb = lib
    db = lib._state()
    for i in range(20):
        lucy_memory.remember(f"memory number {i} about the archive disk", db=db)
    lib.idle = lambda: False
    assert lib.batch() == int(lucy_config.get("knowledge.spaces.fast.batch_awake")) == 8
    held = []
    real = lib.lock

    class Watch:
        """The engine lock, timing each hold: no hold spans more than one awake batch of embedding."""
        def __enter__(self):
            real.acquire()
            held.append(len(emb.locked))

        def __exit__(self, *exc):
            held[-1] = len(emb.locked)-held[-1]
            real.release()

        def locked(self):
            return real.locked()
    lib.lock = Watch()
    assert lib.memories(kdb) >= 8 and [n for n, _ in emb.locked] == [8]   # awake: one batch per upkeep
    lib.memories(kdb)
    lib.memories(kdb)
    assert [n for n, _ in emb.locked] == [8, 8, 4] and all(locked for _, locked in emb.locked)
    assert all(calls <= 1 for calls in held)   # one embed call (<= batch_awake texts) per hold of the lock
    lib.idle = lambda: True
    assert lib.batch() == 32
    for i in range(40):
        lucy_memory.remember(f"idle memory {i}", db=db)
    emb.locked.clear()
    lib.memories(kdb)
    assert [n for n, _ in emb.locked] == [32]


def test_idle_follows_the_dreaming_gate(lib, monkeypatch):
    import lucytop.knowledge.dream as lucy_dream
    lib, kdb, emb = lib
    monkeypatch.setattr(lucy_dream, "idle", lambda now=None, db=None: (True, "idle"))
    assert lib.idle() and lib.batch() == 32
    monkeypatch.setattr(lucy_dream, "idle", lambda now=None, db=None: (False, "owner active"))
    assert not lib.idle() and lib.batch() == 8

    def broken(now=None, db=None):
        raise OSError("no store")
    monkeypatch.setattr(lucy_dream, "idle", broken)
    assert not lib.idle()   # a failing check counts as awake: the small batch
