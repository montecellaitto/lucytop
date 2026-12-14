"""The library file knowledge.sqlite3 (plan 29 Task 2, preflight F4/F7/F9): docs and chunks keyed by (doc, seq) with a
text hash, vectors shared per (hash, model), an FTS5 row per chunk that maps back to it, and a size budget. Every file is
a scratch one (library_dir / the scratch HOME's data folder), never the real data folder."""
import os
import sqlite3
import stat
import threading

import numpy as np
import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.library as lucy_library


def doc(id="man:ls", kind="manual", hard=1, version="1", title="ls(1)", ref="/usr/share/man/man1/ls.1"):
    return {"id": id, "kind": kind, "source": "manuals", "ref": ref, "title": title, "hard": hard, "version": version}


def put(db, hashes, embedder, model=None):
    """Embed outside any transaction, then write the vectors (F9)."""
    texts = lucy_library.texts(db, hashes)
    lucy_library.put_vecs(db, model or embedder.model, hashes, embedder.embed([texts[h] for h in hashes]))


def count(db, table, where="1", args=()):
    return db.execute(f"SELECT count(*) FROM {table} WHERE {where}", args).fetchone()[0]


def test_connect_private_wal_in_data_dir():
    db = lucy_library.connect()
    try:
        file = lucy_config.data_dir()/"knowledge.sqlite3"
        assert str(file).startswith(os.environ["HOME"]) and file.is_file()
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert stat.S_IMODE(file.stat().st_mode) == 0o600
        assert stat.S_IMODE(file.parent.stat().st_mode) == 0o700
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table')")}
        assert {"docs", "chunks", "vecs", "fts", "files", "meta"} <= tables
        cols = [r[1] for r in db.execute("SELECT * FROM pragma_table_info('fts')")]
        assert cols == ["title", "path", "body", "ref", "kind"]
    finally:
        db.close()


def test_connect_refuses_loose_folder(library_dir):
    os.chmod(library_dir, 0o755)
    with pytest.raises(PermissionError):
        lucy_library.connect(library_dir/"knowledge.sqlite3")


def test_upsert_only_new_hashes_need_vectors(library_dir, fake_embedder):
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    model = fake_embedder.model
    need = lucy_library.upsert_doc(db, doc(), ["list directory contents", "the -l option", "list directory contents"], model=model)
    assert len(need) == 2 and len(set(need)) == 2          # equal texts share one hash and one vector
    assert count(db, "chunks") == 3 and not db.in_transaction
    put(db, need, fake_embedder)
    assert count(db, "vecs") == 2
    assert lucy_library.upsert_doc(db, doc(), ["list directory contents", "the -l option", "list directory contents"], model=model) == []
    need = lucy_library.upsert_doc(db, doc(version="2"), ["list directory contents", "the -a option"], model=model)
    assert need == [lucy_library.text_hash("the -a option")]
    assert count(db, "chunks", "doc=?", ("man:ls",)) == 2
    assert count(db, "vecs") == 1                           # the -l vector is no longer referenced
    # Another doc sharing text reuses the vector; removing it leaves the first doc's vector alone.
    assert lucy_library.upsert_doc(db, doc(id="man:dir", title="dir"), ["list directory contents"], model=model) == []
    assert lucy_library.upsert_doc(db, doc(), ["list directory contents"], model=model) == []   # keyword-only: nothing
    assert lucy_library.upsert_doc(db, doc(id="x"), ["new text"]) == []
    assert count(db, "docs", "id='man:ls'") and db.execute("SELECT version FROM docs WHERE id='man:ls'").fetchone()[0] == "1"
    # A model change needs no chunk rewrite: the same hashes just lack vectors for the new model.
    assert set(lucy_library.missing(db, "other-384")) == {lucy_library.text_hash("list directory contents"),
                                                          lucy_library.text_hash("new text")}
    db.close()


def test_text_masked_before_storing(library_dir, fake_embedder):
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    secret = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
    need = lucy_library.upsert_doc(db, doc(title=f"token {secret}"), [f"export GH_TOKEN={secret}"], model=fake_embedder.model)
    texts = lucy_library.texts(db, need)
    assert secret not in "".join(texts.values())
    dump = "\n".join(db.iterdump())
    assert secret not in dump
    assert db.execute("SELECT count(*) FROM fts WHERE fts MATCH 'redacted'").fetchone()[0] == 1
    with pytest.raises(ValueError):    # an id or ref that masking would change is never stored raw
        lucy_library.upsert_doc(db, doc(id=f"file:/tmp/{secret}", ref=f"/tmp/{secret}"), ["x"])
    db.close()


def test_fts_hit_maps_back_to_chunk(library_dir):
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    lucy_library.upsert_doc(db, doc(), ["list directory contents", "sort by modification time"])
    ref, kind = db.execute("SELECT ref, kind FROM fts WHERE fts MATCH 'modification'").fetchone()
    assert kind == "manual"
    assert db.execute("SELECT doc, seq FROM chunks WHERE id=?", (ref,)).fetchone() == ("man:ls", 1)
    lucy_library.upsert_doc(db, doc(version="2"), ["list directory contents", "sort by size"])
    assert db.execute("SELECT count(*) FROM fts WHERE fts MATCH 'modification'").fetchone()[0] == 0
    assert db.execute("SELECT ref FROM fts WHERE fts MATCH 'size'").fetchone()[0] == ref
    lucy_library.upsert_doc(db, doc(version="3", title="ls listing"), ["list directory contents", "sort by size"])
    assert db.execute("SELECT count(*) FROM fts WHERE fts MATCH 'listing'").fetchone()[0] == 2   # relabelled in place
    db.close()


def test_remove_doc_removes_chunks_vecs_fts(library_dir, fake_embedder):
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    model = fake_embedder.model
    put(db, lucy_library.upsert_doc(db, doc(), ["shared see also", "only ls"], model=model), fake_embedder)
    put(db, lucy_library.upsert_doc(db, doc(id="man:cp", title="cp"), ["shared see also", "only cp"], model=model), fake_embedder)
    assert count(db, "vecs") == 3 and count(db, "fts") == 4
    removed = lucy_library.remove_doc(db, "man:ls")
    assert len(removed) == 2 and not db.in_transaction
    assert count(db, "docs", "id='man:ls'") == 0 and count(db, "chunks", "doc='man:ls'") == 0
    assert count(db, "fts") == 2 and count(db, "vecs") == 2      # the shared vector stays for man:cp
    assert count(db, "vecs", "hash=?", (lucy_library.text_hash("only ls"),)) == 0
    assert lucy_library.remove_doc(db, "man:ls") == []
    assert lucy_library.orphans(db, {"man:cp"}, source="manuals") == 0
    assert lucy_library.orphans(db, set(), source="manuals") == 1
    assert count(db, "chunks") == 0 and count(db, "vecs") == 0 and count(db, "fts") == 0
    db.close()


def test_no_write_transaction_while_embedding(library_dir, fake_embedder):
    """upsert_doc commits before returning; another connection can take the write lock while the caller embeds."""
    file = library_dir/"knowledge.sqlite3"
    db = lucy_library.connect(file)
    need = lucy_library.upsert_doc(db, doc(), ["a b c", "d e f"], model=fake_embedder.model)
    got = []

    def other():
        other_db = lucy_library.connect(file)
        other_db.execute("PRAGMA busy_timeout=0")
        other_db.execute("BEGIN IMMEDIATE")
        other_db.execute("ROLLBACK")
        got.append(True)
        other_db.close()

    texts = lucy_library.texts(db, need)
    thread = threading.Thread(target=other)
    thread.start()
    thread.join(5)
    assert got == [True]
    lucy_library.put_vecs(db, fake_embedder.model, need, fake_embedder.embed([texts[h] for h in need]))
    assert not db.in_transaction and count(db, "vecs") == 2
    with pytest.raises(ValueError):
        lucy_library.put_vecs(db, fake_embedder.model, need, np.zeros((1, 384), dtype=np.float32))   # rows != hashes
    db.close()


def test_prune_keeps_hard_chunks(library_dir, monkeypatch):
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    body = "x" * 3000
    for n in range(40):
        lucy_library.upsert_doc(db, doc(id=f"hard:{n}", hard=1), [f"{n} {body}"])
        lucy_library.upsert_doc(db, {**doc(id=f"soft:{n}", kind="episode", hard=0), "at": 1000.0+n}, [f"{n} {body}"])
    lucy_library.upsert_doc(db, {**doc(id="gone", hard=1), "at": 500.0}, [f"gone {body}"])
    db.execute("UPDATE chunks SET archived=1")
    db.execute("DELETE FROM docs WHERE id='gone'")         # a hard chunk whose doc is gone may go
    cap = lucy_library.used_mb(db)*0.8
    monkeypatch.setattr(lucy_library, "_setting", lambda key: {"max_mb": cap, "target_pct": 90, "evict_batch": 3,
                                                               "pass_seconds": 5}[key])
    result = lucy_library.prune(db, now=2000.0)
    assert result["evicted"] > 0 and not db.in_transaction and not result["full"]
    assert result["used_mb"] <= cap*0.9 and lucy_library.meta(db, "knowledge.full") is None
    assert count(db, "chunks", "doc LIKE 'hard:%'") == 40
    assert count(db, "chunks", "doc='gone'") == 0
    left = sorted(int(r[0].split(":")[1]) for r in db.execute("SELECT doc FROM chunks WHERE doc LIKE 'soft:%'"))
    assert 0 < len(left) < 40 and left == list(range(40-len(left), 40))   # oldest first
    assert count(db, "fts") == count(db, "chunks")
    monkeypatch.setattr(lucy_library, "_setting", lambda key: {"max_mb": 0.05, "target_pct": 50, "evict_batch": 3,
                                                               "pass_seconds": 5}[key])
    result = lucy_library.prune(db, now=2000.0)
    assert count(db, "chunks", "doc LIKE 'soft:%'") == 0 and count(db, "chunks", "doc LIKE 'hard:%'") == 40
    assert result["full"] and lucy_library.meta(db, "knowledge.full") == "1"     # hard chunks alone exceed the cap
    monkeypatch.setattr(lucy_library, "_setting", lambda key: {"max_mb": 4096, "target_pct": 90, "evict_batch": 500,
                                                               "pass_seconds": 5}[key])
    assert lucy_library.prune(db, now=2000.0) == {"evicted": 0, "used_mb": lucy_library.used_mb(db), "full": False}
    assert lucy_library.meta(db, "knowledge.full") is None
    db.close()


def test_prune_bounded_by_pass_seconds(library_dir, monkeypatch):
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    for n in range(20):
        lucy_library.upsert_doc(db, {**doc(id=f"soft:{n}", kind="episode", hard=0), "at": float(n)}, ["y"*4000])
    db.execute("UPDATE chunks SET archived=1")
    monkeypatch.setattr(lucy_library, "_setting", lambda key: {"max_mb": 0.001, "target_pct": 50, "evict_batch": 1,
                                                               "pass_seconds": 0}[key])
    assert lucy_library.prune(db, now=100.0)["evicted"] == 1    # one batch, then the time bound stops it
    db.close()


def test_knowledge_library_tunables_in_schema_and_readme():
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    for key in ("max_mb", "target_pct", "evict_batch", "pass_seconds", "busy_timeout_ms"):
        entry = schema[f"lucytop.yaml:knowledge.{key}"]
        assert lucy_config.validate_value(entry, lucy_config.get("knowledge."+key)) == lucy_config.get("knowledge."+key)
        assert f"`{key}`" in readme, key


def test_fts_rows_follow_chunks_across_vacuum(library_dir):
    """FTS rows are keyed by the chunks' INTEGER PRIMARY KEY, which VACUUM never renumbers."""
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    for n in range(30):
        lucy_library.upsert_doc(db, doc(id=f"d{n}", title=f"t{n}"), [f"alpha{n} words", f"beta{n} words"])
    for n in range(0, 30, 2):
        lucy_library.remove_doc(db, f"d{n}")                # gaps in the rowids
    db.execute("VACUUM")
    for n in range(1, 30, 2):
        ref, rowid = db.execute("SELECT ref, rowid FROM fts WHERE fts MATCH ?", (f"beta{n}",)).fetchone()
        assert db.execute("SELECT id, doc, seq FROM chunks WHERE rowid=?", (rowid,)).fetchone() == (ref, f"d{n}", 1)
    lucy_library.remove_doc(db, "d1")
    assert db.execute("SELECT count(*) FROM fts WHERE fts MATCH 'alpha1'").fetchone()[0] == 0
    assert count(db, "fts") == count(db, "chunks") == 28
    db.close()


def test_doc_fields_masked(library_dir):
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    secret = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
    lucy_library.upsert_doc(db, {**doc(kind=f"k {secret}", version=f"v {secret}"), "source": f"s {secret}"}, ["text"])
    assert secret not in "\n".join(db.iterdump())
    db.close()


def test_write_error_not_masked(library_dir):
    """A failed write rolls back and raises its own error, even when SQLite already ended the transaction."""
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    with pytest.raises(ZeroDivisionError):
        with lucy_library._write(db):
            db.execute("ROLLBACK")
            1/0
    with pytest.raises(sqlite3.IntegrityError):
        with lucy_library._write(db):
            db.execute("INSERT INTO meta VALUES('a', '1')")
            db.execute("INSERT INTO meta VALUES('a', '2')")
    assert not db.in_transaction and lucy_library.meta(db, "a") is None
    db.close()


def test_put_vecs_skips_non_finite_and_zero(library_dir, fake_embedder):
    db = lucy_library.connect(library_dir/"knowledge.sqlite3")
    need = lucy_library.upsert_doc(db, doc(), ["a", "b", "c", "d", "e"], model=fake_embedder.model)
    vecs = fake_embedder.embed(["a", "b", "c", "d", "e"])
    vecs[0, 3], vecs[1, 5], vecs[2], vecs[3] = np.nan, np.inf, 0.0, 1e30
    assert lucy_library.put_vecs(db, fake_embedder.model, need, vecs) == 3     # rejected rows, never stored
    assert count(db, "vecs") == 2 and lucy_library.meta(db, "knowledge.rejected_vecs") == "3"
    stored = [np.frombuffer(r[0], dtype=np.float32) for r in db.execute("SELECT vec FROM vecs")]
    assert all(np.isfinite(v).all() and abs(np.linalg.norm(v)-1) < 1e-5 for v in stored)
    assert set(lucy_library.missing(db, fake_embedder.model)) == set(need[:3])
    db.close()
