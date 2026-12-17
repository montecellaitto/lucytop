"""The status line (plan 36 T9; design 28 §4.4): <data folder>/status.line and the tmux marks, refreshed by a bus
subscriber; the marks (⏸ PAUSED, ⚖ n) moved here from core/marks.py, kept best-effort and bounded."""
import inspect
import os
import stat
import subprocess
import threading

import pytest

import lucytop.core.config as lucy_config
import lucytop.plane.statusline as marks
import lucytop.lucy.panes as lucy_panes
import lucytop.plane.journal as lucy_journal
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


def options(argv, every=False):
    """{option: value} of the set-option -g commands in one tmux call (the marks; every=True adds @lucy_status)."""
    got = {argv[i+2]: argv[i+3] for i, w in enumerate(argv) if w == "set-option" and argv[i+1] == "-g"}
    return got if every else {k: v for k, v in got.items() if k not in ("@lucy_status", "@lucy_status_w", marks.WIDE_OPTION, marks.WIDE_WIDTH_OPTION,
                                                                   marks.WORK_OPTION, marks.WORK_WIDTH_OPTION, marks.COMPACT_OPTION,
                                                                   marks.COMPACT_WIDTH_OPTION, marks.MIN_OPTION, marks.MIN_WIDTH_OPTION,
                                                                   marks.BARE_OPTION, marks.BARE_WIDTH_OPTION)}   # B70


def test_marks_refresh_sets_options(db, runner, monkeypatch):
    monkeypatch.setenv("LUCYTOP_SOCKET", "lt-test-marks")
    marks.refresh(db)
    argv, kw = runner[-1]
    assert argv[:3] == [argv[0], "-L", "lt-test-marks"] and kw["timeout"] == 0.5
    assert options(argv) == {"@lucy_paused": "", "@lucy_decisions": ""}
    pause.on(db, "cli")
    actions.propose(db, "command", "rm x", "deletes", "lazy", {"cmd": "rm x"})
    actions.propose(db, "tool", "y", "safe", "lucy", {})
    db.execute("UPDATE record.episodes SET ended=started WHERE source='lazy'")   # B54 journals Lazy's proposal in a Lazy episode;
    db.commit()                                                           # its model call is over, so no "model call" here
    marks.refresh(db)
    assert options(runner[-1][0]) == {"@lucy_paused": "⏸ PAUSED", "@lucy_decisions": "#[fg=red]⚖ 2#[default]"}
    # B10: the background work in plain words (bus-driven with the marks): no collector beating, then a running task
    work = options(runner[-1][0], every=True)
    assert work[marks.WORK_OPTION] == "collector stopped · " and work[marks.WORK_WIDTH_OPTION] == str(marks.width("collector stopped")+3)
    db.execute("INSERT INTO tasks(id, name, state, created, started) VALUES('r1', 'log_summary', 'running', 1, 1)")
    db.commit()
    marks.refresh(db)
    assert options(runner[-1][0], every=True)[marks.WORK_OPTION] == "collector stopped · task log_summary running · model call: the task · "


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
    monkeypatch.setattr(collector.lucy_statusline, "refresh", slow)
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


def test_status_line_values_and_colours(db, runner):
    marks.refresh(db)
    line = marks.path().read_text()
    voice = lambda name, what: str(lucy_config.get("ui.status.voices.each")).format(name=name, what=what)
    assert lucy_store.local_host() in line and "⚖" not in line and "⏸" not in line and voice("Lucy", "idle") in line
    assert stat.S_IMODE(os.stat(marks.path()).st_mode) == 0o600
    pause.on(db, "cli")
    actions.propose(db, "command", "rm x", "deletes", "lazy", {"cmd": "rm x"})
    actions.propose(db, "tool", "y", "safe", "lucy", {})
    db.execute("INSERT INTO tasks(id, name, state, created) VALUES('r1','digest','running',1),('r2','digest','queued',2),"
               "('r3','digest','queued',3)")
    lucy_journal.record_now(db, "lucy-claude", "request", "plan it", key="CC")   # Luke mid-turn
    db.commit()
    text = marks.write(db)
    assert text == marks.path().read_text()
    assert "#[range=user|decisions]#[fg=red]⚖ 2#[default]#[norange]" in text
    assert "tasks 1▸ 2…" in text and text.endswith("⏸ PAUSED#[norange]")
    assert f"#[range=user|{marks.NOW}]{voice('Lucy', 'idle')} · {voice('Luke', 'busy')}#[norange]" in text
    assert "#[range=user|P]⏸ PAUSED" in text
    marks.refresh(db)
    assert options(runner[-1][0], every=True)["@lucy_status"] == text   # the same tmux call as the marks
    lucy_panes._note_stopped("CC", True)   # Luke's pane shows its card: neither idle nor busy, whatever his last turn says
    assert voice("Luke", "stopped") in marks.line(db) and voice("Lucy", "idle") in marks.line(db)
    lucy_panes._note_stopped("CC", False)
    assert voice("Luke", "busy") in marks.line(db)


def test_refresh_on_events_only(db, runner):
    marks._last.clear()
    def events(*items):
        def subscribe(patterns, stop=None, **kw):
            events.patterns = list(patterns)
            yield from items
        return subscribe
    marks.subscribe(threading.Event(), subscribe=events())          # start: one refresh, no event, nothing more
    sets = [a for a, _ in runner if "set-option" in a]
    assert len(sets) == 1
    assert {"action.*", "pause.*", "task.*", "episode.ended"} <= set(events.patterns)
    runner.clear()
    marks.subscribe(threading.Event(), subscribe=events({"id": 1, "topic": "task.started"}, {"id": 2, "topic": "pause.on"}),
                    initial=False)
    redraws = [a for a, _ in runner if "refresh-client" in a]
    assert redraws and all("-S" in a for a in redraws)
    src = inspect.getsource(marks.subscribe)
    assert "sleep" not in src and "Timer" not in src


def test_decisions_click_binding(monkeypatch):
    action = marks.click_action()
    assert "select-window -t main:Control" in action and "#{@lucy_ctl_console}" in action and " 0" in action
    assert "--control" in action   # no Control window yet: healed in the background
    import lucytop.cli as cli
    calls = []
    monkeypatch.setattr(cli, "main_call", lambda *a: calls.append(a) or ("%1" if a[:2] == ("show-options", "-qv") else ""))
    cli.bottom_bar(False)
    bind = next(a for a in calls if a[:3] == ("bind-key", "-n", "MouseDown1Status"))
    assert "#{==:#{mouse_status_range},decisions}" in bind[-1] and "@lucy_ctl_console" in bind[-1]
    fmt = next(a for a in calls if a[:4] == ("set-option", "-t", "main", "status-format[0]"))[-1]
    assert "#{@lucy_status}" in fmt and "#{@lucy_decisions}" not in fmt   # moved to the right end, not duplicated


def test_events_retitle_the_ai_columns(db, runner, monkeypatch):
    """final review M-3: on start and on each event the AI columns' titles are refreshed (ui/column.retitle)."""
    import lucytop.ui.column as column
    import lucytop.cli as cli
    calls = []
    monkeypatch.setattr(column, "retitle", lambda *a, **k: calls.append(1) or {})
    def events(*items):
        def subscribe(patterns, stop=None, **kw):
            yield from items
        return subscribe
    marks.subscribe(threading.Event(), subscribe=events({"id": 1, "topic": "plan.handoff"}, {"id": 2, "topic": "episode.ended"}))
    assert len(calls) == 3
    monkeypatch.setattr(column, "retitle", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("tmux gone")))
    marks.subscribe(threading.Event(), subscribe=events({"id": 3, "topic": "plan.result"}), initial=False)   # never raises
    assert column.TITLE in inspect.getsource(cli)   # the border shows it over @lucy_title when set


@pytest.mark.parametrize("label, home_is_login", [("io.lucytop.collector.test", True), (None, False), ("io.lucytop.collector.test", False)])
def test_marks_fail_closed_off_the_live_socket(db, runner, monkeypatch, label, home_is_login):
    """Without LUCYTOP_SOCKET, a copy under a non-default label or a scratch HOME never writes the default socket
    (lucytop-main): no tmux call at all, for refresh and redraw."""
    import pwd as _pwd
    monkeypatch.delenv("LUCYTOP_SOCKET", raising=False)
    if label:
        monkeypatch.setenv("LUCYTOP_COLLECTOR_LABEL", label)
    else:
        monkeypatch.delenv("LUCYTOP_COLLECTOR_LABEL", raising=False)
    login = os.path.expanduser("~") if home_is_login else "/nonexistent-login-home"
    monkeypatch.setattr(marks.pwd, "getpwuid", lambda uid: type("P", (), {"pw_dir": login})())
    assert marks.target_socket() is None
    marks.refresh(db)
    marks.refresh(db, changed_only=True)
    marks.redraw()
    assert runner == []


def test_marks_follow_the_copy_socket_or_the_login_default(db, runner, monkeypatch):
    """LUCYTOP_SOCKET always wins (even under a test label); the default socket only from the login HOME and label."""
    import lucytop.core.config as lucy_config
    monkeypatch.setenv("LUCYTOP_SOCKET", "lt-e2e-copy")
    monkeypatch.setenv("LUCYTOP_COLLECTOR_LABEL", "io.lucytop.collector.test")
    marks.refresh(db)
    assert runner[-1][0][1:3] == ["-L", "lt-e2e-copy"]
    monkeypatch.delenv("LUCYTOP_SOCKET")
    monkeypatch.delenv("LUCYTOP_COLLECTOR_LABEL")
    monkeypatch.setattr(marks.pwd, "getpwuid", lambda uid: type("P", (), {"pw_dir": os.path.expanduser("~")})())
    assert marks.target_socket() == lucy_config.tmux_socket()


def test_every_status_range_has_a_click_handler(monkeypatch):
    """Owner beta B14: each mark drawn as a status range (⚖, the voices, ⏸) and each bar button is bound in
    MouseDown1Status: ⏸ toggles the pause as F12 does, a voice's mark shows that voice (F4/F9)."""
    import re
    import lucytop.cli as cli
    calls = []
    monkeypatch.setattr(cli, "main_call", lambda *a: calls.append(a) or ("%1" if a[:2] == ("show-options", "-qv") else ""))
    cli.bottom_bar(False)
    bind = next(a for a in calls if a[:3] == ("bind-key", "-n", "MouseDown1Status"))[-1]
    handled = set(re.findall(r"#\{==:#\{mouse_status_range\},([^}]+)\}", bind))
    bars = " ".join(a[-1] for a in calls if a[:4] == ("set-option", "-t", "main") and str(a[3]).startswith("@bar_"))
    drawn = set(re.findall(r"range=user\|([^,\]]+)", bars)) | {marks.DECISIONS, marks.PAUSE, marks.NOW, *marks.VOICES}
    assert drawn <= handled, drawn - handled
    for rng, words in ((marks.PAUSE, "--pause toggle"), ("C", "--column-voice lucy"), ("CC", "--column-voice luke")):
        part = bind.split("#{==:#{mouse_status_range},"+rng+"}", 1)[1].split(" ; if-shell", 1)[0]
        assert words in part, (rng, part)


def test_status_width_leaves_room_for_the_marks(db, runner, monkeypatch):
    """B14: the bar's tier leaves room for the status line, so ⏸ and the voice marks are never cut off."""
    monkeypatch.setenv("LUCYTOP_SOCKET", "lt-test-marks")
    marks.refresh(db)
    got = options(runner[-1][0], every=True)
    assert int(got["@lucy_status_w"]) == marks.width(got["@lucy_status"])+1
    pause.on(db, "cli")   # B33: the pause never changes the width the bar's tier is picked against (it is reserved)
    paused = options(runner[-1][0], every=True)
    assert paused["@lucy_status_w"] == got["@lucy_status_w"] and "PAUSED" in paused["@lucy_status"]
    assert marks.width(" · ⏸ PAUSED") <= marks.PAUSE_CELLS
    assert marks.width("#[range=user|P]⏸ PAUSED#[norange]") == 9   # ⏸ is wide
    # bottom_bar sets the width option only when missing (a `set-option -o` on a set one failed and ended bottom_bar)
    import lucytop.cli as cli
    calls = []
    def call(*a):
        calls.append(a)
        if a[:2] == ("show-options", "-gqv"):
            return "42"
        return "%1" if a[:2] == ("show-options", "-qv") else ""
    monkeypatch.setattr(cli, "main_call", call)
    cli.bottom_bar(False)
    assert not [a for a in calls if a[0] == "set-option" and marks.WIDTH_OPTION in a]
    assert any(a[:4] == ("set-option", "-t", "main", "status-format[0]") for a in calls)


def test_decisions_in_words_only_beside_the_long_bar(db, runner, monkeypatch):
    """B26: the status line carries ⚖ n in words (ui.status.decisions_words) as @lucy_status_wide; the bar's format
    shows it only when the long bar and it fit, else ⚖ n (@lucy_status); F8's @lucy_decisions stays the short mark."""
    import lucytop.cli as app
    monkeypatch.setenv("LUCYTOP_SOCKET", "lt-test-marks")
    actions.propose(db, "tool", "y", "safe", "lucy", {})
    marks.refresh(db)
    got = options(runner[-1][0], every=True)
    assert got["@lucy_decisions"] == "⚖ 1" and "⚖ 1 to approve (F8)" in got[marks.WIDE_OPTION]
    assert "to approve" not in got["@lucy_status"] and int(got[marks.WIDE_WIDTH_OPTION]) > int(got["@lucy_status_w"])
    # The bar's format, evaluated as tmux would at several widths: a tier is chosen by the status line alone, the
    # optional ⧉ bar (B9) only where it fits as is, ⚖ in words only beside a long bar, and the work words (B10) only
    # in the room left, so neither ever drops a button or cuts the status line off.
    tiers = {"long_pop": (105, ""), "long": (100, ""), "short_pop": (55, ""), "short": (50, ""), "tiny": (20, "")}
    form = app.status_format(tiers)
    opts = {"@lucy_status_w": 40, "@lucy_status_wide_w": 55, marks.WORK_WIDTH_OPTION: 12}
    for width in range(60, 200):
        shown = render(form, {**opts, "client_width": width})
        bar = shown.split("|")[0]
        assert bar == next((t for t in ("long_pop", "long", "short_pop", "short") if tiers[t][0]+40 <= width), "tiny"), width
        wide = shown.endswith("WIDE ") and bar.startswith("long")
        line = 55 if wide else 40
        assert ("WIDE " if wide or (bar.startswith("long") and tiers[bar][0]+55 <= width) else "STATUS ") == shown.split("|")[1].split("WORK")[-1].lstrip(), (width, shown)
        assert ("WORK" in shown) == (tiers[bar][0]+line+12 <= width and not (bar.startswith("long") and not wide and tiers[bar][0]+55 <= width)), (width, shown)


def render(form, values):
    """A tmux format evaluated for the subset status_format uses: #{?c,a,b}, #{e|>=:a,b}, #{e|+:a,b}, #{name},
    #{E:@bar_x} (-> "x|"), #{@lucy_work} (-> "WORK"), the wide line (-> "WIDE") and the plain one (-> "STATUS")."""
    import re
    def split(body):
        depth, parts, cur = 0, [], ""
        for i, ch in enumerate(body):
            if body[i:i+2] == "#{":
                depth += 1
            elif ch == "}" and depth:
                depth -= 1
            if ch == "," and depth == 0:
                parts.append(cur)
                cur = ""
            else:
                cur += ch
        return parts+[cur]
    def ev(text):
        out, i = "", 0
        while i < len(text):
            if text.startswith("#{", i):
                depth, j = 1, i+2
                while depth:
                    depth += text.startswith("#{", j)
                    depth -= text[j] == "}"
                    j += 1 if not text.startswith("#{", j) else 2
                inner = text[i+2:j-1]
                if inner.startswith("?"):
                    c, a, b = split(inner[1:])
                    out += ev(a) if ev(c) not in ("", "0") else ev(b)
                elif inner.startswith(("e|>=:", "e|+:")):
                    a, b = (int(ev(x)) for x in split(inner[inner.index(":")+1:]))
                    out += str(int(a >= b)) if inner.startswith("e|>=") else str(a+b)
                elif inner.startswith("E:@bar_"):
                    out += inner[7:]+"|"
                else:
                    out += {"@lucy_work": "WORK", "@lucy_status_wide": "WIDE", "@lucy_status": "STATUS"}.get(inner, str(values.get(inner, "")))
                i = j
            elif text.startswith("#[", i):
                i = text.index("]", i)+1
            else:
                out += text[i]
                i += 1
        return out
    return re.sub(r"\s+", " ", ev(form))


@pytest.mark.parametrize("what", ["disk cleanup", "a focus far longer than the status line ever shows " * 3], ids=["short", "cut"])
def test_voices_focus_only_beside_the_long_bar(db, runner, monkeypatch, what):
    """Plan 44 T5: each voice's focus (mind.now), cut to ui.status.voices.focus_chars, is in the wide line only (the one
    beside the long bar when both fit, cli.status_format), so it never makes the bar drop a button; the plain line keeps
    the states; one range (NOW) over the voices."""
    import lucytop.knowledge.mind as lucy_mind
    monkeypatch.setenv("LUCYTOP_SOCKET", "lt-test-marks")
    lucy_mind.Mind().set_now("lucy", what)
    marks.refresh(db)
    got = options(runner[-1][0], every=True)
    shown = lucy_mind.cut(what, int(lucy_config.get("ui.status.voices.focus_chars")))
    assert len(shown) <= int(lucy_config.get("ui.status.voices.focus_chars")) and shown.rstrip("…") in what
    assert shown in got[marks.WIDE_OPTION] and shown not in got["@lucy_status"]
    assert all(f"#[range=user|{marks.NOW}]" in got[o] for o in (marks.WIDE_OPTION, "@lucy_status"))
    assert int(got[marks.WIDE_WIDTH_OPTION]) == marks.width(got[marks.WIDE_OPTION])+1 > int(got["@lucy_status_w"])
