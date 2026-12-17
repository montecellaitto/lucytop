"""Where a message's cause and conversation come from, and what the log makes of them (storage/message.py, relay.py, log.py)."""
import contextlib
import json
import os
import sqlite3
import threading

import contract
import pytest

import lucytop.plane.store as lucy_store
import lucytop.storage.log as lucy_log
import lucytop.storage.message as lucy_message
import lucytop.storage.relay as relay


@pytest.fixture
def db():
    with contextlib.closing(lucy_store.open_db()) as db:
        yield db


def said(db):
    relay.drain(db)
    return {m["id"]: m for m in lucy_log.Log().read(limit=1000)}


def one(rows, topic, n=0):
    return [m for m in rows.values() if m["topic"] == topic][n]


def test_what_is_published_inside_work_answers_it(db):
    line = lucy_store.publish(db, "stream.owner", "owner", {"text": "go", "thread": {"id": 7, "topic": "disk"}}, src="owner:mind")
    with lucy_message.work(line):
        lucy_store.publish(db, "stack.write", "lucy", {"by": "Lucy"})
        got = []
        thread = threading.Thread(target=lucy_message.carried(lambda: got.append(lucy_message.current().cause)))
        thread.start(), thread.join()
        assert got == [line]
    assert lucy_message.current() is None
    rows = said(db)
    write = one(rows, "stack.write")
    assert (write["kind"], write["src"], write["dst"], write["cause"], write["conversation"]) == ("stack", "session:lucy", "all", 1, "7")
    assert contract.broken(lucy_log.Log()) == []


def test_a_cause_that_is_not_kept_is_followed_back(db):
    line = lucy_store.publish(db, "stream.owner", "owner", {"text": "go"}, src="owner:mind")
    live = lucy_store.publish(db, "task.started", "task", {"run": "r"}, cause=line)
    live = lucy_store.publish(db, "llm.call", "task", {}, cause=live)
    lucy_store.publish(db, "draft.created", "task", {"id": 1, "kind": "prompt", "target": "x"}, cause=live)
    assert one(said(db), "draft.created")["cause"] == 1


def test_a_routine_event_something_comes_of_is_said_once(db):
    reading = lucy_store.publish(db, "logs.batch", "collector", {"lines": []})
    for _ in range(2):
        lucy_store.publish(db, "stack.write", "librarian", {"by": "Librarian"}, cause=reading)
    rows = said(db)
    assert [m["kind"] for m in rows.values()] == ["observe", "stack", "stack"] and rows[1]["body"] == {"why": "logs.batch", "event": reading}
    assert [m["cause"] for m in rows.values()] == [None, 1, 1] and {m["conversation"] for m in rows.values()} == {"m1"}


def test_what_the_clock_starts_is_said_only_when_something_comes_of_it(db):
    with lucy_message.work(why="the machine went idle"):
        lucy_store.publish(db, "dream.state", "librarian", {"state": "dreaming"})
        assert said(db) == {}
        with pytest.raises(RuntimeError), db:                             # an act that came to nothing takes it along
            lucy_store.publish(db, "stack.write", "librarian", {"by": "Librarian"}, commit=False)
            raise RuntimeError
        for _ in range(2):
            lucy_store.publish(db, "stack.write", "librarian", {"by": "Librarian"})
    rows = said(db)
    assert [(m["kind"], m["cause"]) for m in rows.values()] == [("observe", None), ("stack", 1), ("stack", 1)]
    assert rows[1]["body"] == {"why": "the machine went idle"}


def test_a_missing_cause_never_stops_an_act(db):
    lucy_store.publish(db, "stack.write", "lucy", {"by": "Lucy"})
    lucy_store.publish(db, "stack.write", "lucy", {"by": "Lucy"}, cause=99)          # later than itself: not a cause
    db.execute("INSERT INTO events(at,topic,source,payload) VALUES(1,'chain.saved','control','{\"name\": \"x\", \"action\": 1}')")   # code from before M2
    db.commit()
    rows = said(db)
    assert [m["kind"] for m in rows.values()] == ["observe", "stack", "observe", "stack", "chain.saved"]
    assert rows[1]["body"] == {"why": "cause not recorded", "topic": "stack.write"} and rows[2]["cause"] == 1
    assert (rows[5]["src"], rows[5]["cause"]) == ("owner:control", None)             # an owner's door may start
    assert len([x for x in contract.broken(lucy_log.Log()) if "cause not recorded" in x]) == 2
    assert len(lucy_log.Log().relayed(relay.store_id(db), 0, 99)) == 3               # the added ones are nobody's event


def test_one_response_revised_in_place(db):
    ask = lucy_store.publish(db, "plan.handoff", "Luke", {"what": "x"}, cause=lucy_store.publish(db, "stream.owner", "owner", {"text": "go"}, src="owner:cli"))
    for state in ("working", "done", "done"):
        lucy_store.publish(db, "plan.result", "Lucy", {"handoff": ask, "state": state}, cause=ask)
    rows = said(db)
    answers = [m for m in rows.values() if m["kind"] == "response"]
    assert [(m["rev"], m["prev"], m["dst"]) for m in answers] == [(None, None, "session:luke"), (2, 3, "session:luke"), (3, 4, "session:luke")]
    assert contract.broken(lucy_log.Log()) == []


def test_causes_hold_across_files_and_outbox_pruning(db, monkeypatch):
    import lucytop.core.config as lucy_config
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: .02 if key == "bus.roll_mb" else real(key, *a))
    ask = lucy_store.publish(db, "plan.handoff", "Luke", {"what": "x"*30000}, cause=lucy_store.publish(db, "stream.owner", "owner", {"text": "go"}, src="owner:cli"))
    lucy_store.publish(db, "plan.result", "Lucy", {"handoff": ask, "state": "working"}, cause=ask)
    for _ in range(4):
        lucy_store.publish(db, "stream.owner", "owner", {"text": "y"*30000}, src="owner:cli")
        said(db)
    db.execute("DELETE FROM events WHERE id<=?", (ask,))
    db.commit()
    lucy_store.publish(db, "plan.result", "Lucy", {"handoff": ask, "state": "done"}, cause=ask)
    rows = said(db)
    assert len(lucy_log.Log().segments()) > 2
    last = list(rows.values())[-1]
    assert (last["cause"], last["rev"], last["prev"], last["conversation"]) == (2, 2, 3, "m1")


def test_the_newest_message_about_an_item(db):
    with lucy_message.work(why="a test"):
        first = lucy_store.publish(db, "action.proposed", "lucy", {"id": 3}, item="action:3")
        lucy_store.publish(db, "action.proposed", "lucy", {"id": 33}, item="action:33")
    assert lucy_message.about(db, "action:3") == first and lucy_message.about(db, "action:4") is None
    rows = said(db)
    db.execute("DELETE FROM events")
    db.commit()
    assert lucy_message.about(db, "action:3", ("action.*",)) == f"#{one(rows, 'action.proposed')['id']}"
    assert lucy_message.about(db, "action:3", ("plan.*",)) is None


# A log and a store from before M2 ------------------------------------------------------------------------------------

def old_log(folder, n=30):
    """What M1b wrote: no topic, no marks, today's names as kinds."""
    log = lucy_log.Log(folder)
    log._make(log.folder/"bus-2025.sqlite3")
    with contextlib.closing(sqlite3.connect(log.folder/"bus-2025.sqlite3")) as db:
        db.execute("ALTER TABLE events DROP COLUMN topic")
        db.execute("DROP TABLE marks")
        for i in range(1, n+1):
            topic, src = (("stream.owner", "owner"), ("plan.handoff", "Luke"), ("mind.surprise", "librarian"))[i % 3]
            db.execute(f"INSERT INTO events(id, at, kind, src, body) VALUES(?,?,?,?,{log.sql.body})", (i, float(i), topic, src, json.dumps({"text": f"n{i}"})))
            db.execute("INSERT INTO events_fts(rowid, text) VALUES(?,?)", (i, f"n{i}"))
        db.commit()
    return log


@pytest.mark.parametrize("closed", [False, True])
def test_a_log_from_before_gets_its_kinds_and_keeps_everything(tmp_path, closed):
    log = old_log(tmp_path)
    if closed:
        path = log.segments()[0]
        lucy_log.lucy_db.close_all()
        with contextlib.closing(sqlite3.connect(path)) as raw:
            raw.execute("PRAGMA journal_mode=DELETE")
        log.close_file(path)
        log._make(log.folder/"bus-2026.sqlite3", seed=30, marks=())
    rows = log.read()
    assert [(m["id"], m["body"]["text"]) for m in rows] == [(i, f"n{i}") for i in range(1, 31)]
    assert {(m["topic"], m["kind"]) for m in rows} == {("stream.owner", "say"), ("plan.handoff", "handoff"), ("mind.surprise", "observe")}
    assert all(m["cause"] is None for m in rows)                                     # none made up
    with log._open(log.segments()[0]) as db:
        assert db.execute("SELECT id FROM marks").fetchone()[0] == 30
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert log.read() == rows and len(log.query(kind="stream.*", limit=99)) == len(log.query(kind="say", limit=99)) == 10
    if closed:
        assert os.stat(path).st_mode & 0o777 == 0o400 and not list(log.folder.glob(".*"))
    new = log.append("say", "owner:cli", {"text": "next"})
    assert new == 31 and contract.broken(log, since=30) == []
    assert log.forget(["n3"], target="memory:m:1") == [3, 30]


def test_an_old_process_goes_on_writing(db, tmp_path):
    """Its rows name no kind and no cause; they are kept, and tidy() gives them their kind."""
    log = lucy_log.Log()
    with log.writing() as out:
        log.insert(out, 1.0, "stream.owner", "owner", json.dumps({"text": "hi"}))
    log.tidy()
    assert [(m["kind"], m["topic"]) for m in log.read()] == [("say", "stream.owner")]
    assert "envelope" in {r[1] for r in db.execute("PRAGMA table_info(events)")}


def test_a_store_from_before_gets_the_column(tmp_path):
    file = tmp_path/"state.sqlite3"
    with contextlib.closing(lucy_store.open_db(file)) as db:
        lucy_store.publish(db, "stream.owner", "owner", {"text": "hi"})
    with contextlib.closing(sqlite3.connect(file)) as raw:
        raw.execute("DROP INDEX events_item")
        raw.execute("ALTER TABLE events DROP COLUMN envelope")
        raw.commit()
    with contextlib.closing(lucy_store.open_db(file)) as db:
        assert db.execute("SELECT topic, envelope FROM events").fetchone()[:] == ("stream.owner", None)
        assert lucy_store.publish(db, "stream.owner", "owner", {"text": "hi"}, item="x:1") == 2
