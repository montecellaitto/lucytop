"""Backups (Beta 3 M1b, 57 §13): snapshots, what is kept, the drill, restore."""
import contextlib
import json
import os
import sqlite3
import threading
import time
from datetime import date, timedelta

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.store as lucy_store
import lucytop.storage.backup as backup

DAY = 86400


def said(text):
    with lucy_store.connect() as db:
        lucy_store.publish(db, "stream.owner", "owner", {"text": text})


def events(file):
    with contextlib.closing(sqlite3.connect(file)) as db:
        return [json.loads(p)["text"] for (p,) in db.execute("SELECT payload FROM events WHERE topic='stream.owner' ORDER BY id")]


@pytest.fixture(autouse=True)
def room(monkeypatch, settings):
    settings(**{"backup.min_free_gb": 0})


@pytest.fixture
def settings(monkeypatch):
    real, mine = lucy_config.get, {}
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: mine[key] if key in mine else real(key, *a))
    return lambda **kw: mine.update(kw)


def test_a_wiped_folder_comes_back(tmp_path):
    said("hello")
    lucy_mind.connect().close()
    lucy_config.write_private(lucy_config.data_dir()/"settings.yaml", "a: 1\n")
    lucy_config.private_folder(lucy_config.data_dir()/"tools"/"mine")
    (lucy_config.data_dir()/"tools"/"mine"/"run").write_text("x")
    (lucy_config.data_dir()/"tools"/"env").mkdir()
    snap = backup.take()
    assert snap.name == time.strftime("%Y-%m-%d")
    assert all(not (os.lstat(p).st_mode & 0o077) for p in [snap, *snap.rglob("*")])
    said("after the backup")
    into = backup.restore(tmp_path/"back")
    assert events(into/"state.sqlite3") == ["hello"]
    assert (into/"mind.sqlite3").is_file() and (into/"settings.yaml").read_text() == "a: 1\n"
    assert (into/"tools"/"mine"/"run").is_file() and not (into/"tools"/"env").exists()
    assert events(lucy_store.path()) == ["hello", "after the backup"]     # the live one is only read


def test_it_copies_while_another_process_writes():
    stop, n = threading.Event(), [0]

    def write():
        while not stop.is_set():
            said(str(n[0]))
            n[0] += 1
    t = threading.Thread(target=write)
    t.start()
    try:
        while n[0] < 20 and t.is_alive():
            time.sleep(.01)
        snap = backup.take()
    finally:
        stop.set()
        t.join()
    got = events(snap/"state.sqlite3")
    assert got == [str(i) for i in range(len(got))] and len(got) >= 20


@pytest.mark.real_tools("git")
def test_the_stacks_come_back_with_their_history(tmp_path):
    sha = lucy_stacks.write("concepts/one", "first words\n", {"title": "One"}, author="owner", why="first", door="cli")
    lucy_stacks.write("concepts/one", "second words\n", {"title": "One"}, author="owner", base=sha, why="second", door="cli")
    backup.take()
    into = backup.restore(tmp_path/"back")
    assert "second words" in (into/"stacks"/"concepts"/"one.md").read_text()
    import subprocess
    log = subprocess.run(["git", "-C", str(into/"stacks"), "log", "--format=%an"], capture_output=True, text=True).stdout.split()
    assert log.count("owner") >= 2
    assert backup.drill()["ok"]


def test_which_days_are_kept():
    today = date(2026, 12, 16)
    days = [today-timedelta(days=n) for n in range(500)]
    stay = sorted(backup.kept(days, 7, 4, 12), reverse=True)
    assert stay[:7] == days[:7]
    assert len({d.isocalendar()[:2] for d in stay} & {d.isocalendar()[:2] for d in days[:22]}) == 4
    assert len({(d.year, d.month) for d in stay}) == 12 and len(stay) <= 7+4+12
    assert backup.kept([today], 7, 4, 12) == {today}


def test_old_snapshots_are_thinned_and_one_file_can_be_kept_once(settings):
    settings(**{"backup.daily": 2, "backup.weekly": 0, "backup.monthly": 0, "backup.latest_only": ["mind.sqlite3", "../x"]})
    said("x")
    lucy_mind.connect().close()
    now = time.time()
    for n in (3, 2, 1, 0):
        backup.take(now-n*DAY)
    snaps = backup.snapshots()
    assert [s.name for s in snaps] == [time.strftime("%Y-%m-%d", time.localtime(now-n*DAY)) for n in (0, 1)]
    assert [(s/"mind.sqlite3").exists() for s in snaps] == [True, False]
    assert "mind.sqlite3" not in backup.manifest(snaps[1])["files"]


def test_the_drill_passes_and_catches_damage():
    said("x")
    snap = backup.take()
    assert backup.drill()["ok"] and backup.problems() == []
    with contextlib.closing(sqlite3.connect(snap/"state.sqlite3")) as db, db:
        db.execute("DELETE FROM events")
    got = backup.drill()
    assert not got["ok"] and "damaged" in got["why"]
    assert any("drill failed" in p for p in backup.problems())
    about = backup.manifest(snap)                                          # a hash that matches damaged content
    about["files"]["state.sqlite3"]["sha256"] = backup.sha256(snap/"state.sqlite3")
    (snap/"manifest.json").write_text(json.dumps(about))
    assert "rows" in backup.drill()["why"]
    assert not list(backup.folder().glob(".part*"))


def test_the_audit_says_when_backups_cannot_be_relied_on(settings):
    import lucytop.plane.audit as lucy_audit
    got = lambda: next(r for r in lucy_audit.run(time.time()-60) if r.name == "backup")
    said("x")
    assert got().status == lucy_audit.FAIL and got().evidence == ["no backup yet"]
    backup.take()
    assert got().status == lucy_audit.PASS
    settings(**{"backup.enabled": False})
    assert got().status == lucy_audit.SKIP


def test_restore_never_touches_the_live_folder_or_a_full_one(tmp_path):
    said("x")
    backup.take()
    for bad in (lucy_config.data_dir(), lucy_config.data_dir()/"sub", lucy_config.data_dir().parent):
        with pytest.raises(backup.Refused, match="own data folder"):
            backup.restore(bad)
    (tmp_path/"full").mkdir()
    (tmp_path/"full"/"a").write_text("a")
    with pytest.raises(backup.Refused, match="isn't empty"):
        backup.restore(tmp_path/"full")
    with pytest.raises(backup.Refused, match="no backup from 2001-01-01"):
        backup.restore(tmp_path/"new", "2001-01-01")


def test_a_backup_that_would_fill_the_disk_is_not_made(settings):
    said("x")
    settings(**{"backup.min_free_gb": 10**6})
    with pytest.raises(backup.Refused, match="not enough room"):
        backup.take()
    assert backup.nightly()["ok"] is False
    assert any("not enough room" in p for p in backup.problems())


def test_no_snapshot_while_a_forget_is_unfinished():
    with lucy_store.connect() as db, db:
        db.execute("INSERT INTO meta VALUES('erase.job.1', '{}')")
    with pytest.raises(backup.Refused, match="still being erased"):
        backup.take()


def test_when_one_is_due(settings):
    assert backup.due() == ""                                              # no store: nothing to keep
    said("x")
    now = time.time()
    assert backup.due(now) == "due"
    backup.take(now)
    noon = now+DAY
    assert backup.due(now) == "" and backup.due(noon) == "due" and backup.due(now+3*DAY) == "late"
    settings(**{"backup.enabled": False})
    assert backup.due(noon) == ""


def test_the_thread_waits_for_an_idle_machine_unless_late(monkeypatch):
    import lucytop.knowledge.dream as lucy_dream
    idle = [False]
    monkeypatch.setattr(lucy_dream, "idle", lambda *a: (idle[0], ""))
    for state, at_rest, want in (("", True, False), ("due", False, False), ("due", True, True), ("late", False, True)):
        monkeypatch.setattr(backup, "due", lambda now=None, state=state: state)
        idle[0] = at_rest
        assert backup.Nightly.wanted() is want, (state, at_rest)


def test_a_failed_night_is_tried_again_after_an_hour(settings, monkeypatch):
    said("x")
    settings(**{"backup.min_free_gb": 10**6})
    monkeypatch.setattr(backup, "due", lambda now=None: "late")
    now = time.time()
    assert backup.Nightly.wanted() and not backup.nightly(now)["ok"] and not backup.Nightly.wanted()
    backup.nightly(now-backup.RETRY-1)
    assert backup.Nightly.wanted()


def test_how_much_is_kept_is_the_owners_to_change(monkeypatch):
    import lucytop.lucy.settings as lucy_settings
    for key, value in (("daily", 2), ("weekly", 0), ("monthly", 0), ("latest_only", ["knowledge.sqlite3"]), ("min_free_gb", 5)):
        lucy_settings.set_value(f"lucytop.yaml:backup.{key}", value)
        assert lucy_settings._current()["lucytop.yaml"]["backup"][key] == value   # the fixture fakes get()
    for key, value in (("daily", 0), ("latest_only", ["nonsense"])):
        with pytest.raises(ValueError):
            lucy_settings.set_value(f"lucytop.yaml:backup.{key}", value)
    monkeypatch.setenv("LUCY_PANE", "C")
    with pytest.raises(ValueError, match="owner-only"):
        lucy_settings.set_value("lucytop.yaml:backup.daily", 1)


def test_linux_keeps_them_in_the_state_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(backup.sys, "platform", "linux")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert backup.folder() == tmp_path/"lucytop"/"backups"


def test_a_disk_that_is_not_mounted_is_said(settings, tmp_path):
    said("x")
    settings(**{"backup.folder": str(tmp_path/"gone"/"backups")})
    with pytest.raises(backup.Refused, match="mounted"):
        backup.take()
    assert not (tmp_path/"gone").exists()


def test_the_cli(capsys, tmp_path):
    import argparse
    parser = argparse.ArgumentParser()
    backup.add_flags(parser)
    said("x")
    run = lambda *a: backup.run_cli(parser.parse_args(["--backup", *a]))
    assert run("status") == 1 and run("now") == 0 and run("drill") == 0 and run("status") == 0
    assert run("restore", str(tmp_path/"b")) == 0 and run("restore", str(tmp_path/"b")) == 1 and run("what") == 2
    assert "passed" in capsys.readouterr().out
