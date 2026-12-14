import subprocess

import pytest

import lucytop.core.marks as marks
import lucytop.plane.actions as actions
import lucytop.plane.pause as pause
import lucytop.plane.store as lucy_store


@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


@pytest.fixture
def runner(monkeypatch):
    seen = []

    def run(argv, **kw):
        seen.append((list(argv), kw))
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(marks, "_run", run)
    return seen


def options(argv):
    """{option: value} of the set-option -g commands in one tmux call."""
    return {argv[i+2]: argv[i+3] for i, w in enumerate(argv) if w == "set-option" and argv[i+1] == "-g"}


def test_marks_refresh_sets_options(db, runner, monkeypatch):
    monkeypatch.setenv("LUCYTOP_SOCKET", "lt-test-marks")
    marks.refresh(db)
    argv, kw = runner[-1]
    assert argv[:3] == [argv[0], "-L", "lt-test-marks"] and kw["timeout"] == 0.5
    assert options(argv) == {"@lucy_paused": "", "@lucy_decisions": ""}
    pause.on(db, "cli")
    actions.propose(db, "command", "rm x", "deletes", "lazy", {"cmd": "rm x"})
    actions.propose(db, "tool", "y", "safe", "lucy", {})
    marks.refresh(db)
    assert options(runner[-1][0]) == {"@lucy_paused": "⏸ PAUSED", "@lucy_decisions": "#[fg=red]⚖ 2#[default]"}


def test_marks_yellow_when_soon(db, runner, settings):
    settings(actions__soon_seconds=600)
    actions.propose(db, "tool", "y", "safe", "lucy", {}, ttl=60)
    marks.refresh(db)
    assert options(runner[-1][0])["@lucy_decisions"] == "#[fg=yellow]⚖ 1#[default]"


def test_pause_and_action_changes_refresh(db, runner):
    pause.on(db, "cli")
    assert options(runner[-1][0])["@lucy_paused"] == "⏸ PAUSED"
    i = actions.propose(db, "tool", "y", "safe", "lucy", {})
    assert options(runner[-1][0])["@lucy_decisions"] == "⚖ 1"
    actions.reject(db, i, "control")
    assert options(runner[-1][0])["@lucy_decisions"] == ""


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired("tmux", 0.5), OSError("no tmux"), RuntimeError("boom")])
def test_marks_never_raises(db, monkeypatch, error):
    def run(argv, **kw):
        raise error
    monkeypatch.setattr(marks, "_run", run)
    assert marks.refresh(db) is None
    assert marks.refresh() is None
    monkeypatch.setattr(lucy_store, "open_db", lambda *a, **k: (_ for _ in ()).throw(PermissionError("no store")))
    assert marks.refresh() is None
    assert marks.refresh_soon() is None


def test_changed_only_skips_same_marks(db, runner):
    marks._last.clear()
    marks.refresh(None, True, lucy_store.path())
    marks.refresh(None, True, lucy_store.path())
    assert len(runner) == 1
    actions.propose(db, "tool", "y", "safe", "lucy", {})   # its own refresh (not changed_only) sets ⚖ 1
    n = len(runner)
    marks.refresh(None, True, lucy_store.path())
    assert len(runner) == n
    pause.on(db, "cli")
    marks.refresh(None, True, lucy_store.path())
    assert len(runner) == n+1   # pause.on refreshed; the tick then saw the same marks (n+1, not n+2)


def test_failed_tmux_call_is_retried_by_the_tick(db, monkeypatch):
    seen = []
    monkeypatch.setattr(marks, "_run", lambda argv, **kw: seen.append(argv) or subprocess.CompletedProcess(argv, 1, "", ""))
    marks._last.clear()
    marks.refresh(None, True, lucy_store.path())
    marks.refresh(None, True, lucy_store.path())
    assert len(seen) == 2   # no tmux server yet: nothing recorded, so the next tick tries again


def test_collector_tick_refreshes_marks_coalesced(monkeypatch):
    import threading
    import lucytop.plane.collector as collector
    calls, gate = [], threading.Event()

    def slow(db=None, changed_only=False, file=None):
        calls.append((db, changed_only, file))
        gate.wait(5)
    monkeypatch.setattr(collector.lucy_marks, "refresh", slow)
    now = [1000.0]
    c = collector.Collector("h", {}, "all", clock=lambda: now[0])
    try:
        c.step()
        now[0] += 60
        c.step()   # beat again while the first refresh still runs: not a second one
        gate.set()
        c.marking.result(5)
        now[0] += 60
        c.step()
        c.marking.result(5)
        assert [(d, o) for d, o, _ in calls] == [(None, True), (None, True)] and calls[0][2] == lucy_store.path()
        quiet = collector.Collector("h", {}, "interactive", clock=lambda: now[0])
        quiet.step()
        assert quiet.marking is None
        quiet.close()
        quiet.pool.shutdown(wait=True)
    finally:
        gate.set()
        c.close()
        c.pool.shutdown(wait=True)
