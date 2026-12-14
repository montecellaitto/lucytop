"""The numpy vector engine (plan 29 Task 2, preflight F5): exact cosine top-k, masks as one boolean array or a small
filter dict (a callable only as the slow path), one-file atomic snapshots loaded without pickle."""
import os
import stat
import time

import numpy as np
import pytest

import lucytop.knowledge.engine as lucy_engine


def unit(rows):
    rows = np.asarray(rows, dtype=np.float32)
    return rows/np.linalg.norm(rows, axis=1, keepdims=True)


def dot(vecs, query):
    with np.errstate(all="ignore"):   # spurious FP flags from Accelerate's matmul
        return vecs @ query


def filled(n=500, dim=384, seed=7):
    rng = np.random.default_rng(seed)
    vecs = unit(rng.standard_normal((n, dim)))
    engine = lucy_engine.NumpyEngine("fake-384", dim)
    meta = [{"kind": ("manual", "episode", "file")[i % 3], "at": float(i), "archived": i % 5 == 0, "hard": i % 2 == 0}
            for i in range(n)]
    engine.add([f"c{i}" for i in range(n)], vecs, meta)
    return engine, vecs, meta


def test_engine_topk_matches_bruteforce():
    engine, vecs, _ = filled()
    query = unit(np.random.default_rng(1).standard_normal((1, 384)))[0]
    got = engine.search(query, 10)
    scores = dot(vecs, query)
    want = np.argsort(-scores)[:10]
    assert [i for i, _ in got] == [f"c{i}" for i in want]
    assert np.allclose([s for _, s in got], scores[want], atol=1e-5)
    assert engine.size == 500 and engine.search(query, 0) == []
    assert len(engine.search(query, 10_000)) == 500


def test_engine_add_replaces_and_remove(fake_embedder):
    engine = lucy_engine.NumpyEngine(fake_embedder.model, fake_embedder.dim)
    texts = ["list directory contents", "copy files", "move files"]
    engine.add(["a", "b", "c"], fake_embedder.embed(texts), [{"kind": "manual"}]*3)
    assert engine.search(fake_embedder.embed(["copy files"])[0], 1)[0][0] == "b"
    engine.add(["b"], fake_embedder.embed(["network interfaces"]), [{"kind": "manual"}])   # same id: replaced
    assert engine.size == 3 and engine.search(fake_embedder.embed(["network interfaces"])[0], 1)[0][0] == "b"
    engine.remove(["a", "missing"])
    assert engine.size == 2 and {i for i, _ in engine.search(fake_embedder.embed(["x"])[0], 5)} == {"b", "c"}
    engine.remove(["b", "c"])
    assert engine.size == 0 and engine.search(fake_embedder.embed(["x"])[0], 5) == []
    with pytest.raises(ValueError):
        engine.add(["d"], np.zeros((1, 3), dtype=np.float32), [{}])


def test_engine_mask_filters():
    engine, vecs, meta = filled()
    query = vecs[3]
    hits = engine.search(query, 50, {"kinds": ["manual"], "archived": False, "since": 100.0})
    assert hits and all(meta[int(i[1:])]["kind"] == "manual" and not meta[int(i[1:])]["archived"]
                        and meta[int(i[1:])]["at"] >= 100 for i, _ in hits)
    scores = dot(vecs, query)
    ok = [i for i in range(500) if meta[i]["kind"] == "manual" and not meta[i]["archived"] and meta[i]["at"] >= 100]
    assert [i for i, _ in hits] == [f"c{i}" for i in sorted(ok, key=lambda i: -scores[i])[:50]]
    assert all(meta[int(i[1:])]["hard"] for i, _ in engine.search(query, 20, {"hard": True}))
    # A boolean array is used as is; a callable is the slow fallback over each row's meta.
    array = engine.mask({"kinds": ["file"]})
    assert array.dtype == bool and array.shape == (500,)
    assert {i for i, _ in engine.search(query, 500, array)} == {f"c{i}" for i in range(500) if meta[i]["kind"] == "file"}
    assert {i for i, _ in engine.search(query, 500, lambda m: m["kind"] == "file")} == \
        {i for i, _ in engine.search(query, 500, array)}
    assert engine.search(query, 5, {"kinds": ["unknown-kind"]}) == []
    with pytest.raises(ValueError):
        engine.search(query, 5, np.ones(3, dtype=bool))
    with pytest.raises(ValueError):
        engine.search(query, 5, {"colour": "red"})


def test_engine_save_load_atomic(tmp_path, monkeypatch):
    engine, vecs, meta = filled(n=50)
    folder = tmp_path/"snap"
    folder.mkdir()
    file = folder/"vectors.npz"
    engine.save(file)
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert sorted(os.listdir(folder)) == ["vectors.npz"]          # no temp file left behind
    loaded = lucy_engine.NumpyEngine("fake-384", 384).load(file)
    assert loaded.size == 50
    query = vecs[7]
    assert loaded.search(query, 5, {"kinds": ["manual"]}) == engine.search(query, 5, {"kinds": ["manual"]})
    # A failed write leaves the old snapshot whole and no temp file.
    engine.remove(["c0"])
    monkeypatch.setattr(lucy_engine.np, "savez", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        engine.save(file)
    monkeypatch.undo()
    assert sorted(os.listdir(folder)) == ["vectors.npz"]
    assert lucy_engine.NumpyEngine("fake-384", 384).load(file).size == 50
    # Another model or dimension is refused, and nothing is unpickled.
    with pytest.raises(ValueError):
        lucy_engine.NumpyEngine("other", 384).load(file)
    with pytest.raises(ValueError):
        lucy_engine.NumpyEngine("fake-384", 8).load(file)
    evil = tmp_path/"evil.npz"
    np.savez(evil, vecs=np.array([object()], dtype=object))
    with pytest.raises(ValueError):
        lucy_engine.NumpyEngine("fake-384", 384).load(evil)


def test_engine_search_budget():
    """Not a benchmark: 50k vectors searched with a dict mask well inside the 10-20 ms recall goal (preflight F5)."""
    engine, vecs, _ = filled(n=50_000, seed=3)
    query = vecs[11]
    engine.search(query, 50, {"archived": False})
    best = min(_timed(engine, query) for _ in range(5))
    assert best <= 0.020, best


def _timed(engine, query):
    start = time.perf_counter()
    engine.search(query, 50, {"kinds": ["manual", "file"], "archived": False})
    return time.perf_counter()-start


@pytest.mark.parametrize("bad", ["nan", "inf", "zero", "huge"])
def test_engine_rejects_non_finite_and_zero(bad, tmp_path):
    engine, vecs, meta = filled(n=20)
    row = vecs[0].copy()
    if bad == "nan":
        row[4] = np.nan
    elif bad == "inf":
        row[4] = np.inf
    elif bad == "zero":
        row[:] = 0
    else:
        row[:] = 1e30
    # A bad query returns nothing (huge but finite is fine: it is normalised in float64).
    hits = engine.search(row, 5)
    assert hits == [] if bad != "huge" else all(np.isfinite(s) for _, s in hits)
    # A bad row is never stored; the good ones in the same call are.
    assert engine.add(["bad", "good"], np.stack([row, vecs[1]]), [{}, {}]) == (1 if bad != "huge" else 0)
    assert ("bad" in engine.ids()) == (bad == "huge") and "good" in engine.ids()
    assert all(np.isfinite(s) for _, s in engine.search(vecs[2], 100))
    # A snapshot holding a bad row loads without it.
    engine.remove(["bad"])
    engine.save(tmp_path/"v.npz")
    with np.load(tmp_path/"v.npz") as snap:
        arrays = {k: snap[k].copy() for k in snap.files}
    arrays["vecs"][0] = row
    np.savez(tmp_path/"v.npz", **arrays)
    loaded = lucy_engine.NumpyEngine("fake-384", 384).load(tmp_path/"v.npz")
    first = str(arrays["ids"][0])
    assert (first in loaded.ids()) == (bad == "huge") and loaded.size == engine.size - (bad != "huge")
    assert all(np.isfinite(s) for _, s in loaded.search(vecs[2], 100))


def test_engine_drops_non_finite_scores(monkeypatch):
    engine, vecs, _ = filled(n=10)
    engine._vecs[3] = np.nan                 # however a bad row got in, it is never returned
    assert "c3" not in {i for i, _ in engine.search(vecs[0], 10)}
