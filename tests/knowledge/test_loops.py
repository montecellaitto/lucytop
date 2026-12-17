"""Open loops: a time, a stream or words bring an idea back to mind (Beta 3 M3; 57 §6)."""
import io
import json
import time
from types import SimpleNamespace

import pytest

import lucytop.knowledge.mind.api as ideas
import lucytop.knowledge.mind.cli as cli
import lucytop.knowledge.mind.loops as loops
import lucytop.plane.store as lucy_store
import lucytop.storage.graph as graph
import lucytop.storage.relay as lucy_relay

ME = "owner:cli"
HOUR = 3600


@pytest.fixture
def db():
    db = lucy_store.open_db()
    with db:
        db.execute("INSERT INTO latest(host, job, collected_at) VALUES('h', 'connections', 1)")
    yield db
    db.close()


def tracked(db, cue, claim="The backup disk should be checked"):
    id = ideas.form(db, claim, src=ME, about=["disk:backup"], source=[ME])
    ideas.commit(db, id, "tracked", src=ME, cue=cue)
    return id


def event(topic, **payload):
    return {"topic": topic, "at": time.time(), "payload": payload}


def test_a_time_brings_it_back_once_and_the_log_says_why(db):
    id = tracked(db, {"at": 1000.0})
    with graph.opened() as g, g:
        g.execute("UPDATE ideas SET state='dormant' WHERE id=?", (id,))   # as if it had faded
    assert loops.fire(db, now=999.0) == []
    assert loops.fire(db, now=1000.5) == [id] and loops.fire(db, now=1001.0) == []
    got = ideas.get(db, id)
    assert (got["state"], got["cued"], got["commitment"]) == ("live", 1000.5, "tracked")
    said = [m for m in lucy_relay.log_of(db).read(0) if m["kind"] in ("idea.commit", "idea.rehydrate")]
    assert said[1]["cause"] == said[0]["id"] and said[1]["src"] == "librarian:loops"
    line = db.execute("SELECT text, refs FROM journal WHERE source='librarian'").fetchone()
    assert "The backup disk should be checked" in line[0] and json.loads(line[1])["loop"] == id


def test_setting_a_new_time_brings_it_back_again(db):
    id = tracked(db, {"at": 1000.0})
    assert loops.fire(db, now=1001.0) == [id]
    ideas.commit(db, id, "tracked", src=ME, cue={"at": 2000.0})
    assert loops.fire(db, now=1500.0) == [] and loops.fire(db, now=2001.0) == [id]


def test_a_busy_stream_brings_it_back_only_after_a_quiet_spell(db):
    id = tracked(db, {"stream": "connections"})
    assert loops.fire(db, [event("state.changed.docker")], 100.0) == []
    assert loops.fire(db, [event("state.changed.connections")], 100.0) == [id]
    assert loops.fire(db, [event("state.changed.connections")], 100.0+HOUR) == []
    assert loops.fire(db, [event("mind.surprise", stream="changes:connections")], 100.0+9*HOUR) == [id]


def test_words_need_all_of_them_from_the_owner_or_a_voice(db):
    id = tracked(db, {"heard": "backup disk"})
    for line in (event("stream.owner", text="the disk is slow"), event("stream.librarian", text="backup disk"), event("stream.lucy", text="backups, diskless")):
        assert loops.fire(db, [line], 100.0) == []
    assert loops.fire(db, [event("stream.lucy", text="That Disk holds the backup.")], 100.0) == [id]


def test_a_closed_loop_stays_closed(db):
    id = tracked(db, {"at": 1000.0})
    ideas.commit(db, id, "done", src=ME)
    assert loops.fire(db, now=2000.0) == [] and loops.listing(db) == [] and loops.listing(db, closed=True)[0]["commitment"] == "done"


def test_a_graph_behind_the_log_never_brings_it_back_twice(db, monkeypatch):
    id = tracked(db, {"at": 1000.0})
    settle = ideas.settle
    monkeypatch.setattr(graph, "fold", lambda *a, **k: (_ for _ in ()).throw(OSError("busy")))
    assert loops.fire(db, now=1001.0) == []
    monkeypatch.undo()
    assert settle(db) and loops.fire(db, now=1002.0) == [id] and loops.fire(db, now=1003.0) == []


@pytest.mark.parametrize("text, want", [("in 2 min", 120), ("in 1 hour", HOUR), ("in 3 days", 3*24*HOUR), ("in 1.5 h", 1.5*HOUR)])
def test_when_says_how_long(db, text, want):
    assert loops.parse(db, text, 1000.0) == {"at": 1000.0+want}


def test_when_says_a_clock_time_a_stream_or_words(db):
    now = time.mktime((2026, 12, 17, 10, 0, 0, 0, 0, -1))
    at = lambda text: time.strftime("%d %H:%M", time.localtime(loops.parse(db, text, now)["at"]))
    assert (at("18:30"), at("9:00"), at("tomorrow 18:30"), at("tomorrow"), at("2026-12-20T09:00")) == \
        ("17 18:30", "18 09:00", "18 18:30", "18 10:00", "20 09:00")
    assert loops.parse(db, "stream:connections") == {"stream": "connections"} and loops.parse(db, 'words:"Backup Disk"') == {"heard": "backup disk"}
    for bad in ("soon", "25:00", "stream:nosuchthing", "words:", "2020-01-01", ""):
        with pytest.raises(ideas.Refused):
            loops.parse(db, bad, now)


def run(*words, about=None, when=None, what="ideas"):
    out = io.StringIO()
    args = SimpleNamespace(ideas=None, loops=None, about=about, when=when)
    setattr(args, what, list(words))
    return cli.run_cli(args, out), out.getvalue()


def test_the_owner_makes_revises_tracks_and_closes_from_the_shell(db, monkeypatch):
    monkeypatch.setattr("lucytop.plane.chat.in_voice_pane", lambda *a, **k: False)
    code, text = run("new", "The backup disk is nearly full", about=["disk:backup"])
    id = text.split()[-1]
    assert code == 0 and ideas.get(db, id)["author"] == ME and ideas.get(db, id)["may_act"]
    assert run("revise", id[2:8], "The backup disk is full")[0] == 0
    assert run("track", id, when="in 2 min", what="loops")[0] == 0
    assert "The backup disk is full" in run(what="loops")[1] and loops.fire(db, now=time.time()+121) == [id]
    shown = run("show", id)[1]
    assert "nearly full" in shown and "back to mind" in shown and "disk:backup" in shown
    assert run("done", id, what="loops")[0] == 0 and "no open loops" in run(what="loops")[1]
    assert id in run("sample", "3")[1]


def test_what_is_refused_says_why_and_a_voice_has_no_owners_door(db, monkeypatch):
    monkeypatch.setattr("lucytop.plane.chat.in_voice_pane", lambda *a, **k: False)
    assert "about" in run("new", "The backup disk is nearly full")[1]
    assert run("revise", "nope", "x")[0] == 2 and run("frobnicate")[0] == 2 and run("track", what="loops")[0] == 2
    monkeypatch.setattr("lucytop.plane.chat.in_voice_pane", lambda *a, **k: True)
    assert "voice" in run("new", "The backup disk is nearly full", about=["disk:backup"])[1]
