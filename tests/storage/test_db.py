"""The storage layer (Beta 3 M1b, 57 §3): every SQLite file opened one tuned way, and durable commits on disk."""
import sqlite3
import sys
import threading

import pytest

import lucytop.plane.store as lucy_store
import lucytop.storage.db as db_layer
import lucytop.storage.features as features


@pytest.fixture
def synced(monkeypatch):
    """The files db.sync_file put on disk, in order."""
    seen, real = [], db_layer.sync_file
    monkeypatch.setattr(db_layer, "sync_file", lambda p: (seen.append(str(p)), real(p))[1])
    return seen


def pragma(db, name):
    return db.execute(f"PRAGMA {name}").fetchone()[0]


def test_profiles_set_the_pragmas(tmp_path):
    for profile, sync in (("state", 1), ("mind", 1), ("knowledge", 1), ("lazy", 1), ("log", 2)):
        db = db_layer.connect(tmp_path/f"{profile}.sqlite3", profile)
        assert pragma(db, "journal_mode") == "wal" and pragma(db, "synchronous") == sync, profile
        assert pragma(db, "temp_store") == 2 and pragma(db, "foreign_keys") == 1
        assert pragma(db, "cache_size") == -1024*db_layer.size(profile, "cache_mb")
        assert pragma(db, "checkpoint_fullfsync") == 1
        assert pragma(db, "fullfsync") == (profile == "log")
        db.close()


def test_a_reader_cannot_write_and_never_creates(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        db_layer.connect(tmp_path/"none.sqlite3", "state", mode="ro")
    assert not (tmp_path/"none.sqlite3").exists()
    with db_layer.connect(tmp_path/"a?b#c%.sqlite3", "state") as db:
        db.execute("CREATE TABLE t(x)")
    ro = db_layer.connect(tmp_path/"a?b#c%.sqlite3", "state", mode="ro")
    assert pragma(ro, "query_only") == 1
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("INSERT INTO t VALUES(1)")


@pytest.mark.parametrize("end", ["with", "commit", "text", "autocommit"])
def test_a_durable_commit_is_on_disk_before_it_returns(tmp_path, synced, end):
    db = db_layer.connect(tmp_path/"s.sqlite3", "state", isolation_level=None if end in ("text", "autocommit") else "")
    db.execute("CREATE TABLE t(x)")
    db.commit()
    with db:
        db.execute("INSERT INTO t VALUES(0)")
    assert not synced                                    # an ordinary commit pays nothing
    if end == "with":
        with db:
            db.execute("INSERT INTO t VALUES(1)")
            db.durable()
            assert not synced                            # not before the commit
    elif end == "commit":
        db.execute("INSERT INTO t VALUES(1)")
        db.durable()
        db.commit()
    elif end == "text":
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO t VALUES(1)")
        db.durable()
        db.execute("COMMIT")
    else:
        db.execute("INSERT INTO t VALUES(1)")
        db.durable()
    assert synced == [str(tmp_path/"s.sqlite3-wal")]
    with db:
        db.execute("INSERT INTO t VALUES(2)")
    assert len(synced) == 1                              # the mark was for that commit only


def test_a_rolled_back_durable_write_asks_nothing(tmp_path, synced):
    db = db_layer.connect(tmp_path/"s.sqlite3", "state")
    db.execute("CREATE TABLE t(x)")
    with pytest.raises(ZeroDivisionError):
        with db:
            db.execute("INSERT INTO t VALUES(1)")
            db.durable()
            1/0
    with db:
        db.execute("INSERT INTO t VALUES(2)")
    assert not synced


def test_connect_keeps_one_connection_per_thread_and_file():
    with lucy_store.connect() as a:
        with lucy_store.connect() as inner:              # nested: its own, or the outer's transaction would leak into it
            assert inner is not a
    with lucy_store.connect() as b:
        assert b is inner or b is a                      # one of them was kept
    got = []

    def other():
        with lucy_store.connect() as c:
            got.append(c)
    t = threading.Thread(target=other)
    t.start()
    t.join()
    assert got[0] is not b


def test_a_returned_connection_holds_nothing_over():
    with lucy_store.connect() as db:
        db.execute("INSERT INTO meta VALUES('left', '1')")   # never committed
        db.row_factory = None
        db.execute("PRAGMA busy_timeout=1")
        held = db.execute("SELECT name FROM sqlite_master")
        held.fetchone()
    with lucy_store.connect() as again:
        assert again is db and not again.in_transaction
        assert again.row_factory is sqlite3.Row and pragma(again, "busy_timeout") > 1
        assert again.execute("SELECT 1 FROM meta WHERE key='left'").fetchone() is None
    with pytest.raises(sqlite3.ProgrammingError):
        held.fetchone()                                  # an open read would hold the WAL back


def test_a_replaced_file_is_opened_again():
    with lucy_store.connect() as db:
        with db:
            db.execute("INSERT INTO meta VALUES('old', '1')")
    file = lucy_store.path()
    for ext in ("", "-wal", "-shm"):
        file.with_name(file.name+ext).unlink(missing_ok=True)
    with lucy_store.connect() as fresh:
        assert fresh is not db and fresh.execute("SELECT 1 FROM meta WHERE key='old'").fetchone() is None


def test_only_the_storage_layer_opens_sqlite():
    import re
    from pathlib import Path
    src = Path(db_layer.__file__).parents[1]
    bad = [str(p.relative_to(src)) for p in src.rglob("*.py") if p.parent.name != "storage"
           and re.search(r"sqlite3\.connect\(|from sqlite3 import[^\n]*\bconnect\b", p.read_text(encoding="utf-8"))]
    assert bad == []


def test_old_sqlite_falls_back(monkeypatch):
    new, mid, old = features.of((3, 55, 0)), features.of((3, 40, 0)), features.of((3, 34, 1))
    assert (new.jsonb, new.strict, new.fts_delete) == (True, True, True)
    assert (mid.jsonb, mid.strict, mid.fts_delete) == (False, True, False)
    assert (old.jsonb, old.strict) == (False, False)
    assert new.table("CREATE TABLE t(x BLOB) STRICT") == "CREATE TABLE t(x BLOB) STRICT"
    assert old.table("CREATE TABLE t(x BLOB PRIMARY KEY) STRICT, WITHOUT ROWID") == "CREATE TABLE t(x BLOB PRIMARY KEY) WITHOUT ROWID"
    assert old.table("CREATE TABLE t(x BLOB) STRICT") == "CREATE TABLE t(x BLOB)"


def test_the_disk_barrier_is_the_platforms(tmp_path, monkeypatch):
    f, calls = tmp_path/"x", []
    f.write_text("x")
    import fcntl
    import os
    monkeypatch.setattr(os, "fsync", lambda fd: calls.append("fsync"))
    if hasattr(fcntl, "F_FULLFSYNC"):
        monkeypatch.setattr(fcntl, "fcntl", lambda fd, op: calls.append("full" if op == fcntl.F_FULLFSYNC else op))
    db_layer.sync_file(f)
    assert calls == ["full" if sys.platform == "darwin" else "fsync"]
    db_layer.sync_file(tmp_path/"gone")                  # nothing to put on disk
