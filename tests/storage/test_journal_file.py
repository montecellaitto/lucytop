"""The journal has its own file (Beta 3 M3): readings never push a line out, old lines keep their ids, damage stays there."""
import contextlib
import sqlite3
import threading

import pytest

import lucytop.core.config as lucy_config
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as store
import lucytop.storage.beside as beside

NEW = "INSERT INTO main.journal(id, at, host, source, kind, episode, text, refs) VALUES(?,?,'h','lazy','request',?,?,NULL)"


def old_store():
    """A store from before the journal's own file: its lines in the old tables."""
    with contextlib.closing(store.open_db()) as db, db:
        db.execute(NEW, (7, 1.0, "lazy|a|1.000", "the old line"))
        db.execute("INSERT INTO main.episodes VALUES('lazy|a|1.000', 1.0, NULL, 'h', 'lazy', NULL)")
    file = lucy_config.data_dir()/beside.JOURNAL
    for ext in ("", "-wal", "-shm"):
        file.with_name(file.name+ext).unlink(missing_ok=True)


def lines(db):
    return [tuple(r) for r in db.execute("SELECT id, text FROM journal ORDER BY id")]


def test_old_lines_keep_their_ids_and_open_episodes_go_on():
    old_store()
    with contextlib.closing(store.open_db()) as db:
        with db:
            lucy_journal.record_now(db, "lazy", "reply", "the new line", key="a", end=True)
        assert lines(db) == [(7, "the old line"), (8, "the new line")]
        assert [r[0] for r in db.execute("SELECT id FROM episodes WHERE ended IS NOT NULL")] == ["lazy|a|1.000"]
        assert db.execute("SELECT COUNT(*) FROM main.journal").fetchone()[0] == 1   # the old table is only read
    with contextlib.closing(store.open_db()) as db:
        assert len(lines(db)) == 2   # copied once


def test_a_pane_with_older_code_still_gets_its_lines_in():
    old_store()
    with contextlib.closing(store.open_db()) as db:
        with db:
            db.execute(NEW, (8, 2.0, "lazy|b|2.000", "from an old pane"))
        assert beside.late(db) == 1 and beside.late(db) == 0
        assert [t for _, t in lines(db)] == ["the old line", "from an old pane"]


def test_a_damaged_journal_never_costs_the_store():
    with contextlib.closing(store.open_db()) as db, db:
        db.execute("INSERT INTO meta VALUES('kept', '1')")
    file = lucy_config.data_dir()/beside.JOURNAL
    for ext in ("-wal", "-shm"):
        file.with_name(file.name+ext).unlink(missing_ok=True)
    file.write_bytes(b"not a database at all"*400)
    with contextlib.closing(store.open_db()) as db:
        assert db.execute("SELECT value FROM meta WHERE key='kept'").fetchone()[0] == "1" and lines(db) == []
    assert list(file.parent.glob(file.name+".corrupt-*")) and not list(file.parent.glob("state.sqlite3.corrupt-*"))


def test_two_writers_taking_both_files_in_either_order_never_lock_each_other_out():
    errors, gate = [], threading.Barrier(2)

    def write(first):
        try:
            with contextlib.closing(store.open_db()) as db:
                gate.wait(10)
                for i in range(60):
                    with db:
                        if first:
                            db.execute("INSERT OR REPLACE INTO meta VALUES('x', ?)", (str(i),))
                        lucy_journal.record_now(db, "lazy", "request", f"{first} {i}")
        except sqlite3.Error as exc:
            errors.append(exc)
    both = [threading.Thread(target=write, args=(f,)) for f in (True, False)]
    for t in both:
        t.start()
    for t in both:
        t.join(60)
    with contextlib.closing(store.open_db()) as db:
        assert not errors and len(lines(db)) == 120


@pytest.mark.parametrize("sql", ["SELECT MAX(id) FROM journal", "SELECT text FROM journal WHERE id=5",
                                 "SELECT text FROM journal WHERE episode='x' ORDER BY id DESC LIMIT 1"])
def test_reading_by_the_old_name_still_uses_the_indexes(sql):
    with contextlib.closing(store.open_db()) as db:
        plan = " ".join(str(r[3]) for r in db.execute("EXPLAIN QUERY PLAN "+sql))
        assert "SEARCH" in plan and "SCAN" not in plan, plan
