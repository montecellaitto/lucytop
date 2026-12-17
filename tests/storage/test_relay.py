"""The outbox relay (60 §3.6 item 3): every durable event reaches the log once, in order, whatever dies when."""
import contextlib
import threading
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store
import lucytop.storage.backup as lucy_backup
import lucytop.storage.log as lucy_log
import lucytop.storage.relay as relay


@pytest.fixture
def db():
    with contextlib.closing(lucy_store.open_db()) as db:
        yield db


@pytest.fixture
def settings(monkeypatch):
    real, mine = lucy_config.get, {}
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: mine[key] if key in mine else real(key, *a))
    return lambda **kw: mine.update(kw)


def put(db, *numbers, topic="stream.owner"):
    return [lucy_store.publish(db, topic, "owner", {"n": n}) for n in numbers]


def kept():
    return [m["body"]["n"] for m in lucy_log.Log().read(limit=10**5) if "n" in m["body"]]


def test_only_durable_rows_and_in_order(db):
    put(db, 1)
    put(db, 100, 101, topic="state.changed.power")
    put(db, 2, 3)
    assert relay.drain(db) == 5 and kept() == [1, 2, 3]
    assert relay.step(db) == 0
    put(db, 102, topic="state.changed.power")
    assert relay.step(db) == 0 and relay.passed(db) == 5                  # live alone: nothing written
    assert relay.drain(db, whole=True) == 6 and kept() == [1, 2, 3]


def test_a_message_keeps_its_time_source_and_conversation(db):
    lucy_store.publish(db, "stream.lucy", "lucy", {"text": "hi", "thread": {"id": 42, "topic": "disk"}})
    at = db.execute("SELECT at FROM events").fetchone()[0]
    relay.drain(db)
    got = lucy_log.Log().query(conversation="42")[0]
    assert got["topic"] == "stream.lucy"
    assert (got["at"], got["kind"], got["src"], got["body"]["text"]) == (at, "utterance", "session:lucy", "hi")


def test_an_act_and_its_event_are_both_there_or_neither(db):
    with pytest.raises(RuntimeError), db:
        db.execute("INSERT INTO meta VALUES('act', '1')")
        lucy_store.publish(db, "action.approved", "owner", {"n": 1}, commit=False)
        raise RuntimeError
    with db:
        db.execute("INSERT INTO meta VALUES('act2', '1')")
        lucy_store.publish(db, "action.approved", "owner", {"n": 2}, commit=False)
    relay.drain(db)
    assert kept() == [2] and db.execute("SELECT key FROM meta WHERE key LIKE 'act%'").fetchall()[0][0] == "act2"


@pytest.mark.parametrize("where", ["before", "middle", "after"])
def test_a_crash_at_any_point_neither_loses_nor_doubles(db, monkeypatch, where):
    put(db, *range(10))
    real, n = lucy_log.Log.insert, [0]

    def insert(self, out, *a, **kw):
        n[0] += 1
        if where != "after" and n[0] == (1 if where == "before" else 5):
            raise RuntimeError("died")
        return real(self, out, *a, **kw)
    with monkeypatch.context() as m:
        m.setattr(lucy_log.Log, "insert", insert)
        if where == "after":
            relay.step(db)
        else:
            with pytest.raises(RuntimeError):
                relay.step(db)
            assert kept() == []
    relay.drain(db)
    assert kept() == list(range(10))


def test_several_relays_at_once(db, settings, monkeypatch):
    settings(**{"bus.roll_mb": 0.1})
    monkeypatch.setattr(relay, "BATCH", 7)
    stop, errors = threading.Event(), []

    def run():
        with contextlib.closing(lucy_store.open_db()) as mine:
            while not stop.is_set():
                try:
                    relay.step(mine)
                except Exception as exc:
                    errors.append(exc)
                    return
    threads = [threading.Thread(target=run) for _ in range(4)]
    [t.start() for t in threads]
    for i in range(300):
        lucy_store.publish(db, "stream.owner", "owner", {"n": i, "pad": "x"*900})
    stop.set()
    [t.join() for t in threads]
    relay.drain(db)
    assert errors == [] and kept() == list(range(300)) and len(lucy_log.Log().segments()) > 1


def test_retention_drops_only_what_the_log_has(db, settings, monkeypatch):
    put(db, *range(20))
    old = time.time()-5*86400
    with db:
        db.execute("UPDATE events SET at=?", (old,))
    with monkeypatch.context() as m:
        m.setattr(lucy_log.Log, "writing", lambda self: (_ for _ in ()).throw(OSError("disk")))
        lucy_store.prune(db, time.time())
    assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 20  # the log can't be written: nothing goes
    lucy_store.prune(db, time.time())
    assert [r[0] for r in db.execute("SELECT id FROM events")] == [20]    # the newest stays, so ids go on
    assert kept() == list(range(20))
    put(db, 20)
    relay.drain(db)
    assert kept() == list(range(21))


def test_a_store_put_back_by_hand_does_not_lose_its_next_events(db):
    put(db, *range(5))
    relay.drain(db)
    with db:
        db.execute("DELETE FROM events WHERE id>2")                       # the file as it was three events ago
    relay.step(db)
    put(db, 5, 6)
    relay.drain(db)
    assert kept() == [0, 1, 2, 3, 4, 5, 6]


def test_a_restored_backup_goes_on_without_doubles(db, settings, tmp_path, monkeypatch):
    settings(**{"backup.min_free_gb": 0, "bus.roll_mb": 0.05})
    for i in range(60):
        lucy_store.publish(db, "stream.owner", "owner", {"n": i, "pad": "x"*900})
        relay.step(db)
    put(db, 60)                                                           # not on the log yet
    lucy_backup.take()
    assert lucy_backup.drill()["ok"]
    into = lucy_backup.restore(tmp_path/"back")
    with contextlib.closing(lucy_store.open_db(into/"state.sqlite3")) as back:
        put(back, 61)
        relay.drain(back)
        log = lucy_log.Log(into)
        assert [m["body"]["n"] for m in log.read(limit=1000)] == list(range(62)) and len(log.segments()) > 1
