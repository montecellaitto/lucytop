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
