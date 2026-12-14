import pytest
import lucytop.ui.busy as busy


def test_mark_quiet_then_spinner_then_slow():
    kw = dict(notice_ms=300, slow_ms=5000)
    assert busy.mark("reading connections", .1, "refreshing…", **kw) == "refreshing…"
    assert busy.mark("reading connections", None, "refreshing…", **kw) == "refreshing…"
    text = busy.mark("reading connections", .4, "refreshing…", **kw)
    assert text[0] in busy.FRAMES and text[1:] == " reading connections… 0.4 s"
    slow = busy.mark("reading connections", 6.25, **kw)
    assert slow.endswith("reading connections… 6.2 s · slow — Esc leaves") or slow.endswith("6.3 s · slow — Esc leaves")


def test_mark_reads_config_thresholds(monkeypatch):
    import lucytop.core.config as lucy_config
    values = {"ui.busy.notice_ms": 1000, "ui.busy.slow_ms": 2000}
    monkeypatch.setattr(lucy_config, "get", lambda key, *a, **k: values[key])
    assert busy.mark("x", .5, "q") == "q"
    assert "slow" not in busy.mark("x", 1.5) and "slow" in busy.mark("x", 2.5)


def test_spinner_turns_with_time():
    assert {busy.frame(t/8) for t in range(4)} == set(busy.FRAMES)
    assert busy.frame(0, busy.ASCII) == "|"


def test_busy_tracks_one_wait_on_its_clock():
    now = [10.0]
    b = busy.Busy("reading connections", clock=lambda: now[0])
    assert not b.active and b.text("refreshing…") == ""
    b.start()
    now[0] = 10.1
    assert b.text("refreshing…", notice_ms=300, slow_ms=5000) == "refreshing…"
    b.start()   # a second start keeps the first time
    now[0] = 11.0
    assert "reading connections… 1.0 s" in b.text(notice_ms=300, slow_ms=5000)
    b.stop()
    assert not b.active and b.elapsed() is None


@pytest.mark.parametrize("view", ["home", "console", "console_row", "console_drill", "mind"])
def test_every_view_shows_its_wait(view, monkeypatch):
    """B10 ("i dont know if its busy"): past ui.busy.notice_ms every view says what it waits for and for how long,
    a running row action shows ⟳ and its time, and the drill (ui.busy.drill_ms) holds a first read back."""
    from concurrent.futures import Future
    import lucytop.ui.console as console
    from tests.ui.test_console import make, settle
    now = [100.0]
    clock = lambda: now[0]
    if view == "home":
        import lucytop.ui.home as home
        from tests.ui.test_home import FakeSamples
        h = home.Home(pool=None, clock=clock, samples=FakeSamples({}), read=lambda: None)
        text = lambda: "\n".join(home.text(h, 40, 160))
        assert "reading Compute" not in text()
        now[0] += 0.5
        assert "reading Compute & processes… 0.5 s" in text()
        h.close()
        return
    if view == "mind":
        import lucytop.ui.mindwindow as mw
        feed = mw.make("thoughts", tmux=lambda *a: "", pane="")
        feed.busy = busy.Busy("reading thoughts", clock=clock)
        feed.busy.start()
        now[0] += 9.0
        assert "reading thoughts… 9.0 s · slow — Esc leaves" in mw.text(feed, 20, 100)[0]
        feed.close()
        return
    if view == "console_drill":
        monkeypatch.setenv(busy.DRILL_ENV, "1000")
    c, secs = make(["d1"])
    c.clock = clock
    c.opened = now[0]
    if view == "console":
        secs[0].load = lambda pool: Future()   # a read that never answers
    c.tick()
    if view == "console_drill":
        c.pending[("load", 0)][0].result(5)
        c.tick()
        assert 0 not in c.data   # held back while the drill runs
        now[0] += 0.5
        assert "reading Decisions… 0.5 s" in "\n".join(console.text(c, 24, 90))
        now[0] += 1.0
        settle(c)
        assert 0 in c.data
        return
    if view == "console":
        now[0] += 0.5
        assert "reading Decisions… 0.5 s" in "\n".join(console.text(c, 24, 90))
        return
    settle(c)
    secs[0].answer = Future()   # the row's action runs and has not answered yet
    c.key("\n")
    now[0] += 1.2
    lines = console.text(c, 24, 90)
    assert any("row d1" in line and "⟳ open 1.2 s" in line for line in lines) and "open d1… 1.2 s" in lines[0]
    secs[0].answer.set_result("done")
    settle(c)
    assert not any("⟳" in line for line in console.text(c, 24, 90))
