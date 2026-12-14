import argparse
import io
import json
import os
import subprocess
import sys

import pytest

import lucytop.plane.actions as actions
import lucytop.plane.pause as pause
import lucytop.plane.store as lucy_store
import lucytop.cli as app


@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


def test_toggle_and_state(db):
    assert pause.state(db) is None
    pause.on(db, "cli")
    st = pause.state(db)
    assert st["by"] == "cli" and st["at"] > 0
    pause.on(db, "control")   # already paused: kept as it was, no second event
    assert pause.state(db) == st
    pause.off(db, "control")
    assert pause.state(db) is None
    pause.off(db, "control")
    topics = [r[0] for r in db.execute("SELECT topic FROM events WHERE topic LIKE 'pause.%' ORDER BY id")]
    assert topics == ["pause.on", "pause.off"]
    kinds = [r[0] for r in db.execute("SELECT kind FROM journal ORDER BY id")]
    assert kinds == ["action", "action"]


def test_blocks_by_source(db):
    for source in ("task", "handoff", "action", "lazy", "lucy", "luke", "control"):
        assert pause.blocks(db, source) is False
    pause.on(db, "cli")
    assert [s for s in ("task", "handoff", "action", "lazy", "lucy", "luke", "control") if pause.blocks(db, s)] == \
        ["task", "handoff", "action"]
    assert pause.PAUSED_SOURCES == ("task", "handoff", "action", "initiative")   # plan 42 T7: F12 stops nudges


def test_paused_holds_approved_actions(db):
    i = actions.propose(db, "tool", "x", "safe", "lucy", {})
    actions.approve(db, i, "control")
    pause.on(db, "cli")
    assert actions.start(db, i) is False and actions.get(db, i).state == "approved"
    pause.off(db, "cli")
    assert actions.start(db, i) is True


def test_store_full_is_not_paused(db):
    assert not hasattr(lucy_store, "paused")
    lucy_store._set_meta(db, "store.full", True)
    assert lucy_store.is_full(db) and pause.state(db) is None and not pause.blocks(db, "task")


def run(args):
    out = io.StringIO()
    code = pause.run_cli(argparse.Namespace(pause=args), out=out)
    return code, out.getvalue()


def test_cli_pause_status():
    assert run("status") == (0, "running: background work is not paused\n")
    code, text = run("toggle")
    assert code == 0 and text.startswith("paused: tasks, handoffs and approved actions wait")
    code, text = run("status")
    assert code == 0 and text.startswith("paused since ") and text.endswith(" by cli\n") and text.count("\n") == 1
    assert run("off")[1] == "running: background work resumed\n"
    assert run("toggle")[0] == 0 and run("on")[1].startswith("paused since ")
    got = subprocess.run([sys.executable, os.path.join(app.REPO, "lucytop.py"), "--pause", "status"],
                         capture_output=True, text=True, timeout=60, env={**os.environ, "LUCYTOP_SOCKET": "lt-test-pause"})
    assert got.returncode == 0 and got.stdout.startswith("paused since ") and got.stdout.count("\n") == 1


def test_toggle_is_atomic():
    import threading
    def flip(n):
        with lucy_store.connect() as own:
            for _ in range(n):
                pause.toggle(own, "cli")
    with lucy_store.connect() as db:
        pass
    threads = [threading.Thread(target=flip, args=(5,)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    with lucy_store.connect() as db:
        assert pause.state(db) is None   # ten flips: back where it started, none lost
        assert db.execute("SELECT COUNT(*) FROM events WHERE topic IN ('pause.on','pause.off')").fetchone()[0] == 10


@pytest.mark.parametrize("value", ['"garbage"', "{not json", '{"at": "x", "by": 3}', "null"])
def test_malformed_pause_fails_closed(db, value, capsys):
    pause._warned.clear()
    with db:
        db.execute("INSERT OR REPLACE INTO meta VALUES('pause',?)", (value,))
    assert pause.state(db) is not None and pause.blocks(db, "task") and pause.blocks(db, "action")
    assert not pause.blocks(db, "lazy")
    pause.state(db)
    assert capsys.readouterr().err.count("malformed") == 1
    code, text = run("status")
    assert code == 0 and "malformed" in text and text.count("\n") == 1
    pause.off(db, "cli")
    assert pause.state(db) is None
