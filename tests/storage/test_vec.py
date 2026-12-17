import sqlite3
import sys

import pytest

import lucytop.storage.vec as vec


def test_it_searches_where_it_loads():
    pytest.importorskip("sqlite_vec")
    db = sqlite3.connect(":memory:")
    version, why = vec.load(db)
    if version is None:
        pytest.skip(why)
    db.execute("CREATE VIRTUAL TABLE v USING vec0(e float[2])")
    db.executemany("INSERT INTO v(rowid, e) VALUES(?, ?)", [(1, "[0, 1]"), (2, "[1, 0]")])
    assert db.execute("SELECT rowid FROM v WHERE e MATCH '[1, 0.1]' AND k=1").fetchone()[0] == 2


def test_it_says_why_where_it_cannot(monkeypatch):
    class Built:   # a Python made without loadable extensions
        pass
    monkeypatch.setitem(sys.modules, "sqlite_vec", type(sys)("sqlite_vec"))
    assert vec.load(Built())[1] == "this Python's SQLite can't load extensions"
    monkeypatch.setitem(sys.modules, "sqlite_vec", None)
    assert vec.load(sqlite3.connect(":memory:")) == (None, "sqlite-vec isn't installed")
