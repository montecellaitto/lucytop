import os
import stat
import threading
import time
from concurrent.futures import Future, wait

import pytest
import yaml

import lucytop.core.config as lucy_config
import lucytop.ui.control as ctl
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.service as lucy_service
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.store as lucy_store

FLOOR = "lucytop.yaml:collector.floor_seconds"
RESTART = "lucytop.yaml:ui.layout.rail_min"


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


class Inline:
    """Runs jobs at once so a test can step the pane without threads."""
    def submit(self, fn, *a):
        f = Future()
        try:
            f.set_result(fn(*a))
        except Exception as exc:
            f.set_exception(exc)
        return f

    def shutdown(self, **kw):
        pass


def pane(kind):
    c = ctl.Control(kind, pool=Inline(), which=lambda tool: None)
    for _ in range(4):
        c.tick()
    return c


def ticks_until(c, check, timeout=3.0):
    """Tick the pane until check() holds (change events arrive from the bus Follower's thread), bounded."""
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        c.tick()
        if check():
            return True
        time.sleep(.02)
    return check()


def settled(c, timeout=3.0):
    """Wait (bounded, on the futures themselves) until every background job the pane started has finished."""
    wait([future for future, _ in c.pending.values()], timeout)


class StopView(Exception):
    pass


def drive_view(c, keys, kind=None, rounds=50):
    """Run ctl.view on a fake screen with read_key fed from keys. None stands for no key: the pane's background jobs
    settle first, then read_key times out (curses.error) so the loop ticks. After the last key the loop keeps ticking
    while jobs are pending (bounded by rounds), then stops. Returns the screen."""
    import curses
    from unittest.mock import patch
    keys, left = iter(keys), [rounds]

    def read(scr):
        try:
            key = next(keys)
        except StopIteration:
            if not c.pending or left[0] <= 0:
                raise StopView
            left[0] -= 1
            key = None
        if key is None:
            settled(c)
            raise curses.error()
        return key

    screen = Screen()
    with patch.object(ctl.curses, "curs_set", create=True):
        with pytest.raises(StopView):
            ctl.view(screen, kind or c.kind, read, None, c)
    return screen


def leaf_key(c, key):
    """Press key, then run the leaf job it queued (curses suspended) on a fake screen."""
    c.key(key)
    c.run_leaf_job(Screen())


def type_in(c, text):
    for ch in text:
        c.key(ch)
    c.tick()


def select(c, path):
    c.key("/")
    type_in(c, path)
    c.key("\n")
    c.tick()


def overrides():
    p = lucy_config.data_dir()/"settings.yaml"
    return yaml.safe_load(p.read_text()) if p.exists() else None


def test_settings_lines_show_default_and_yours():
    lucy_settings.set_value(FLOOR, 120)
    rows = ctl.settings_lines(lucy_settings.entries(), 200, "floor_seconds")
    assert len(rows) == 1 and "120" in rows[0] and "default 300" in rows[0]


def test_settings_lines_lock_uneditable():
    entries = lucy_settings.entries()
    rows = ctl.settings_lines(entries, 200, "paths.data_dir", 0)
    assert "🔒" in rows[0] and "locked" in rows[0]
    other = ctl.settings_lines(entries, 200, "paths.", 1)
    assert "🔒" in other[0] and "locked" not in other[0]
    assert "[restart]" in ctl.settings_lines(entries, 200, "read_pane_lines")[0]
    assert "[restart]" not in ctl.settings_lines(entries, 200, "rail_min")[0]


def test_services_lines_ages_and_watched():
    now = 1000.0
    reading = lucy_store.Reading("workloads", [], now-30, now-30+60, None, "collector")
    quiet = lucy_store.Reading("system_jobs", [], now-400, now-100, "boom", "collector")
    status = {"installed": True, "loaded": True, "alive": True, "beat_age": 3.0, "disabled": False}
    lines = ctl.services_lines(status, {"workloads": reading, "system_jobs": quiet}, {"workloads"}, 100,
                               {"workloads": 5, "system_jobs": 60, "gpu": 10}, {"gpu"}, 120, now)
    text = "\n".join(lines)
    assert "running" in text and "heartbeat 3s ago" in text
    work = next(l for l in lines if "workloads" in l)
    assert "every 5s" in work and "last 30s ago" in work and "watched" in work
    sysj = next(l for l in lines if "system_jobs" in l)
    assert "every 2m" in sysj and "last 6m ago" in sysj and "watched" not in sysj and "error" in sysj
    assert "idle" in next(l for l in lines if "gpu" in l) and "never" in next(l for l in lines if "gpu" in l)


def test_prompt_lines_diff_mode():
    layers = {"base": "One.\nTwo.\n", "yours": "One.\nTwo changed.\n", "effective": "One.\nTwo changed.\n"}
    lines = ctl.prompt_lines("p", layers, "diff", 40)
    assert "-Two." in lines and "+Two changed." in lines
    assert any("One." in l for l in lines)
    assert "(no personal override" in ctl.prompt_lines("p", {"base": "x", "yours": None, "effective": "x"}, "diff", 40)[1]
    assert ctl.prompt_lines("p", layers, "base", 40)[1] == "One."


def test_edit_flow_rejects_invalid_keeps_value():
    c = pane("settings")
    select(c, "collector.floor_seconds")
    c.key("=")
    for _ in range(5):
        c.key("\x7f")
    type_in(c, "abc")
    c.key("\n")
    c.tick()
    assert c.mode == "edit" and c.buf == "abc"
    assert "whole number" in c.err
    assert overrides() is None
    text = "\n".join(t for t, s in c.render(10, 80))
    assert "whole number" in text
    assert [s for t, s in c.render(10, 80) if "whole number" in t][0] == "bad"
    for _ in range(3):
        c.key("\x7f")
    type_in(c, "5")
    c.key("\n")
    c.tick()
    assert c.mode == "edit" and "at least 10" in c.err and c.buf == "5" and overrides() is None
    for _ in range(1):
        c.key("\x7f")
    type_in(c, "120")
    c.key("\n")
    c.tick()
    assert overrides() == {"lucytop.yaml": {"collector": {"floor_seconds": 120}}}


def test_restart_setting_says_so():
    c = pane("settings")
    select(c, "limits.log_lines_kept")
    c.key("=")
    for _ in range(9):
        c.key("\x7f")
    type_in(c, "3000")
    c.key("\n")
    c.tick()
    assert "restart the Logs pane to apply" in c.message[0]
    assert ctl.restart_target({"file": "lucytop.yaml", "path": "intervals.jobs.cpu"}) == "the collector"
    assert ctl.restart_target({"file": "lucytop.yaml", "path": "limits.read_pane_lines"}) == "Lucy Claude"
    assert ctl.restart_target({"file": "data/connections.yaml", "path": "groups"}) == "the Connections pane"


def test_reset_and_undo():
    lucy_settings.set_value(FLOOR, 120)
    c = pane("settings")
    select(c, "collector.floor_seconds")
    c.key("r")
    assert c.confirm and lucy_mcp.CONFIRMING.search(c.confirm[0])
    c.key("y")
    c.tick()
    assert overrides() in (None, {})
    c.key("u")
    c.tick()
    assert overrides() == {"lucytop.yaml": {"collector": {"floor_seconds": 120}}}


def test_locked_row_edit_refused():
    c = pane("settings")
    select(c, "paths.data_dir")
    c.key("=")
    assert c.mode is None and c.message[1] and "locked" in c.message[0]


def test_confirm_prompts_use_warning_form(monkeypatch):
    s = pane("settings")
    lucy_settings.set_value(FLOOR, 120)
    s.need = True
    s.tick()
    select(s, "floor_seconds")
    s.key("r")
    assert lucy_mcp.CONFIRMING.search(s.confirm[0])
    sv = pane("services")
    sv.snap = {"status": {"installed": True, "disabled": False}, "readings": {}, "watched": set(), "jobs": {}, "metric": set(), "floor": 1}
    sv.key("o")
    assert sv.confirm[0].startswith("⚠ Turn collector off?") and lucy_mcp.CONFIRMING.search(sv.confirm[0])
    p = pane("prompts")
    p.layers[p.name()]["yours"] = "x"
    p.key("r")
    assert lucy_mcp.CONFIRMING.search(p.confirm[0])
    p.key("n")
    assert p.confirm is None


@pytest.mark.slow
@pytest.mark.serial
def test_collector_off_runs_in_background_and_shows_working(monkeypatch):
    gate = threading.Event()
    calls = []
    monkeypatch.setattr(lucy_service, "remove", lambda: gate.wait(5) and calls.append("rm") or "Removed x")
    monkeypatch.setattr(lucy_service, "set_disabled", lambda f: calls.append(("off", f)))
    monkeypatch.setattr(ctl, "load_services", lambda: None)
    c = ctl.Control("services")
    c.snap = {"status": {"installed": True, "disabled": False}, "readings": {}, "watched": set(), "jobs": {}, "metric": set(), "floor": 1}
    c.due = float("inf")
    c.key("o")
    started = time.monotonic()
    c.key("y")
    assert time.monotonic()-started < .1
    assert "working" in c.render(10, 80)[0][0]
    gate.set()
    for _ in range(100):
        c.tick()
        if not c.working:
            break
        time.sleep(.02)
    assert calls == ["rm", ("off", True)] and c.message[0] == "Removed x"
    c.pool.shutdown(wait=True)


@pytest.mark.slow
@pytest.mark.serial
def test_slow_status_does_not_block_tick(monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(lucy_service, "status", lambda *a, **k: gate.wait(5) and {"alive": False})
    c = ctl.Control("services")
    started = time.monotonic()
    c.tick()
    c.render(10, 80)
    c.tick()
    assert time.monotonic()-started < .1
    assert c.snap is None and "loading" in c.render(10, 80)[1][0]
    gate.set()
    for _ in range(100):
        c.tick()
        if c.snap is not None:
            break
        time.sleep(.02)
    assert c.snap["status"] == {"alive": False}
    c.pool.shutdown(wait=True)


def test_services_pane_checks_launchctl_rarely(monkeypatch):
    """Heartbeat and job ages every refresh_seconds; launchctl only every service_seconds, on f, or after on/off."""
    prints, loads, now = [], [], [0.0]
    monkeypatch.setattr(lucy_service, "_try", lambda run, cmd: prints.append(cmd) or None)
    real = ctl.load_services
    monkeypatch.setattr(ctl, "load_services", lambda *a: loads.append(a) or real(*a))
    c = ctl.Control("services", pool=Inline(), clock=lambda: now[0])
    every = float(lucy_config.get("ui.control.refresh_seconds"))
    while now[0] < float(lucy_config.get("ui.control.service_seconds"))-every:
        c.tick()
        now[0] += every
    assert len(loads) > 5 and len(prints) == 1
    now[0] += 2*every
    c.tick()
    c.tick()
    assert len(prints) == 2
    c.key("f")
    c.tick()
    c.tick()
    assert len(prints) == 3


def test_services_pane_loads_cadence_from_settings():
    lucy_settings.set_value(FLOOR, 120)
    c = pane("services")
    text = "\n".join(t for t, s in c.render(60, 100))
    assert "Collector" in text and "every 2m" in text


def fake_editor(text):
    def run(path):
        with open(path, "w") as f:
            f.write(text)
    return run


def test_prompt_edit_refused_on_placeholder_mismatch_keeps_copy():
    c = ctl.Control("prompts", pool=Inline(), editor=fake_editor("no placeholders here"), which=lambda tool: None)
    c.tick(); c.tick()
    name = "lazy_agent"
    c.sel = c.names.index(name)
    c.tick(); c.tick()
    c.key("e")
    c.run_external()
    c.tick()
    assert "placeholders must stay the same" in c.message[0] and c.message[1]
    path = c.message[0].rsplit("kept in ", 1)[1]
    assert open(path).read() == "no placeholders here"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert not (lucy_config.data_dir()/"prompts"/f"{name}.md").exists()


def test_prompt_edit_saves_and_diff_shows_change():
    name = "lazy_agent"
    base = lucy_config.prompt_layers(name)["base"]
    edited = base.replace(base.split("\n")[0], base.split("\n")[0]+" EXTRA SENTENCE.", 1)
    c = ctl.Control("prompts", pool=Inline(), editor=fake_editor(edited), which=lambda tool: None)
    c.tick(); c.tick()
    c.sel = c.names.index(name)
    c.tick(); c.tick()
    c.key("e")
    c.run_external()
    c.tick(); c.tick()
    assert c.message == (f"saved your {name} prompt", False)
    c.key("4")
    text = "\n".join(t for t, s in c.render(80, 100))
    assert "EXTRA SENTENCE" in text
    assert any(t.startswith("+") and s == "add" for t, s in c.render(80, 100))
    c.key("v")
    c.tick()
    assert c.versions and c.versions[0]["active"]
    c.key("\n")
    c.tick()
    assert (lucy_config.data_dir()/"prompts"/f"{name}.md").exists()


def test_prompt_reset_via_versions_restore_of_reset():
    name = "lazy_intent"
    base = lucy_config.prompt_layers(name)["base"]
    lucy_settings.set_prompt(name, base+" more")
    lucy_settings.reset_prompt(name)
    c = pane("prompts")
    c.sel = c.names.index(name)
    c.tick(); c.tick()
    c.key("v")
    c.tick()
    assert [v["text"] == "" for v in c.versions] == [True, False]
    c.key("j")
    c.key("\n")
    c.tick()
    assert " ".join(lucy_config.prompt_layers(name)["yours"].split()) == " ".join((base+" more").split())


def test_bad_editor_env_is_shown_not_fatal(monkeypatch):
    monkeypatch.setenv("EDITOR", "vi 'unclosed")
    c = ctl.Control("prompts", pool=Inline(), which=lambda tool: None)
    for _ in range(4):
        c.tick()
    c.key("e")
    c.run_external()
    assert c.message[1] and "editor failed" in c.message[0] and "kept in" in c.message[0]


def test_failed_layers_load_backs_off(monkeypatch):
    now = [100.0]
    calls = []
    def boom(name):
        calls.append(name)
        raise OSError("gone")
    monkeypatch.setattr(lucy_config, "prompt_layers", boom)
    c = ctl.Control("prompts", pool=Inline(), clock=lambda: now[0])
    for _ in range(6):
        c.tick()
    assert len(calls) == 1
    now[0] += 6
    c.tick(); c.tick()
    assert len(calls) == 2


def test_restore_refuses_redacted_version():
    with pytest.raises(ValueError, match="redacted"):
        ctl._restore("lazy_agent", {"text": "x [redacted]", "redacted": True})


def test_view_drives_edit_with_fake_read_key():
    c = ctl.Control("settings")
    screen = drive_view(c, [None, None, "/", *"floor_seconds", "\n", "=", *["\x7f"]*5, *"zz", "\n", None, None])
    c.pool.shutdown(wait=True)
    assert "whole number" in "\n".join(screen.text)
    assert overrides() is None


# ---- leaf in the pane (curses suspended; a fake leaf on a scratch PATH, never the real one)
FAKE_LEAF = """#!{python}
import json, os, sys, time
plan = json.load(open(os.environ["FAKE_LEAF_PLAN"]))
path = sys.argv[-1]
def saves():
    return len(open(plan["saves"]).read().splitlines()) if os.path.exists(plan["saves"]) else 0
def await_save(n):   # until the pane's watcher has handed the n-th write of this run to on_save (bounded)
    deadline = time.monotonic()+5
    while saves() < start+n and time.monotonic() < deadline:
        time.sleep(.005)
start = saves()
with open(plan["log"], "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "mode": os.stat(path).st_mode & 0o777, "text": open(path).read()}})+"\\n")
for n, text in enumerate(plan.get("writes", []), 1):
    time.sleep(plan.get("pause", 0))
    with open(path, "w") as f:
        f.write(text)
    await_save(n)   # each write is saved while leaf still runs, as when the user saves and keeps editing
for kind, value in plan.get("steps", []):   # in-place saves as editors do them: truncate, then write
    if kind == "sleep":
        time.sleep(value)
    elif kind == "await_save":
        await_save(value)
    else:
        with open(path, "w" if kind == "write" else "a") as f:
            f.write(value)
time.sleep(plan.get("pause", 0))
sys.exit(plan.get("code", 0))
"""


class Screen:
    def __init__(s): s.text, s.cleared = [], 0
    def erase(s): s.text = []
    def clear(s): s.cleared += 1
    def getmaxyx(s): return (12, 80)
    def addnstr(s, y, x, t, n, *a): s.text.append(t)
    def refresh(s): pass
    def timeout(s, ms): pass


@pytest.fixture(autouse=True)
def outside_tmux(monkeypatch):
    monkeypatch.delenv("TMUX_PANE", raising=False)
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)


@pytest.fixture
def leaf(monkeypatch, tmp_path):
    """A fake leaf first on PATH; leaf.plan(...) sets what it does, leaf.runs() lists what it saw; curses calls are recorded."""
    import json
    import sys
    folder = tmp_path/"bin"
    folder.mkdir()
    exe = folder/"leaf"
    exe.write_text(FAKE_LEAF.format(python=sys.executable))
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    log, plan_file, saves = tmp_path/"leaf.log", tmp_path/"plan.json", tmp_path/"saves.log"
    curses_calls = []
    for name in ("def_prog_mode", "endwin", "reset_prog_mode"):
        monkeypatch.setattr(ctl.curses, name, lambda n=name: curses_calls.append(n), raising=False)
    monkeypatch.setattr(lucy_config, "get", lambda key, _real=lucy_config.get: .02 if key == "ui.control.edit_watch" else _real(key))
    real_run_leaf = ctl.run_leaf

    def run_leaf(screen, path, editor, on_save, watch, mouse=None):
        """ctl.run_leaf with each on_save call noted in saves.log as it starts, so the fake leaf waits on the
        watcher's save (an event) instead of sleeping."""
        if on_save is not None:
            def on_save(text, _inner=on_save):
                with open(saves, "a") as f:
                    f.write("save\n")
                return _inner(text)
        return real_run_leaf(screen, path, editor, on_save, watch, mouse)
    monkeypatch.setattr(ctl, "run_leaf", run_leaf)

    class Leaf:
        exe = str(folder/"leaf")
        calls = curses_calls
        def plan(self, writes=(), code=0, pause=0, steps=()):
            plan_file.write_text(json.dumps({"log": str(log), "saves": str(saves), "writes": list(writes), "code": code, "pause": pause,
                                             "steps": [list(x) for x in steps]}))
        def runs(self):
            return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    monkeypatch.setenv("FAKE_LEAF_PLAN", str(plan_file))
    found = Leaf()
    found.plan(pause=0)
    return found


def prompts_pane(name="lazy_agent", **kw):
    c = ctl.Control("prompts", pool=Inline(), tmux=FakeTmux(), **kw)
    c.tick(); c.tick()
    c.sel = c.names.index(name)
    c.tick(); c.tick()
    return c


class FakeTmux:
    def __init__(self):
        self.calls = []
    def __call__(self, *args):
        self.calls.append(args)
        return ""


def test_enter_opens_leaf_view_only(leaf):
    c = prompts_pane()
    screen = Screen()
    c.key("\n")
    assert c.leaf_job is not None
    c.run_leaf_job(screen)
    run, = leaf.runs()
    assert run["argv"][:3] == ["--watch", "--editor", "nano"] and run["argv"][3].endswith(".md")
    assert run["mode"] == 0o400
    assert run["text"] == lucy_config.prompt_layers("lazy_agent")["effective"]
    assert leaf.calls == ["def_prog_mode", "endwin", "reset_prog_mode"] and screen.cleared == 1
    assert not os.path.exists(run["argv"][3]) and not c.message[1]
    lucy_settings.set_prompt("lazy_agent", lucy_config.prompt_layers("lazy_agent")["base"]+"\nMORE.")
    c.layers.clear(); c.tick(); c.tick()
    for key in "234":
        c.key(key)
        c.run_leaf_job(screen)
    base, yours, diff = [r["text"] for r in leaf.runs()[1:]]
    assert base == lucy_config.prompt_layers("lazy_agent")["base"] and yours.endswith("MORE.")
    assert diff.count("```diff") == 1 and "+MORE." in diff
    assert ctl.fenced("diff", "+```x```") == "````diff\n+```x```\n````\n"
    assert "Ctrl-E edits in nano · q returns" in "\n".join(t for t, s in c.render(30, 120))


def test_edit_saves_on_each_write(leaf, monkeypatch):
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    saved, real = [], lucy_settings.set_prompt
    monkeypatch.setattr(lucy_settings, "set_prompt", lambda n, t: saved.append(t) or real(n, t))
    leaf.plan(writes=[base+"\nONE.", base+"\nTWO."])
    c = prompts_pane()
    leaf_key(c, "e")
    run, = leaf.runs()
    assert run["mode"] == 0o600 and run["text"] == lucy_config.prompt_layers("lazy_agent")["base"]
    assert saved == [base+"\nONE.", base+"\nTWO."]
    assert c.message == ("saved v2 · lazy_agent", False)
    assert lucy_config.prompt_layers("lazy_agent")["yours"] == base+"\nTWO."
    assert not os.path.exists(run["argv"][-1])
    assert "lazy_agent" not in c.layers


def test_invalid_save_message_and_copy_kept(leaf):
    leaf.plan(writes=["no placeholders here"])
    c = prompts_pane()
    leaf_key(c, "e")
    path = leaf.runs()[0]["argv"][-1]
    assert c.message[1] and "placeholders must stay the same" in c.message[0] and f"unsaved copy kept in {path}" in c.message[0]
    assert open(path).read() == "no placeholders here"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert not (lucy_config.data_dir()/"prompts"/"lazy_agent.md").exists()


def test_leaf_crash_restores_and_keeps_copy(leaf, tmp_path):
    path = lucy_config.data_dir()/"crash.md"
    lucy_config.write_private(path, "start")
    leaf.plan(writes=["bad"], code=1)
    def check(text):
        raise ValueError("refused")
    screen = Screen()
    message = ctl.run_leaf(screen, path, "vim", check, .05)
    assert leaf.calls == ["def_prog_mode", "endwin", "reset_prog_mode"] and screen.cleared == 1
    assert "leaf exited 1" in message and "refused" in message and f"unsaved copy kept in {path}" in message
    assert path.read_text() == "bad"
    assert not [t for t in __import__("threading").enumerate() if t.name == "leaf-watch"]


@pytest.mark.parametrize("first", ["", "half of the"])
def test_watcher_never_saves_a_write_in_progress(leaf, first):
    """An in-place save truncates (and may write part) before the rest lands; a gap of 1.5 x watch is not settled."""
    path = lucy_config.data_dir()/"inplace.md"
    lucy_config.write_private(path, "start")
    full = "half of the new text"
    leaf.plan(steps=[("sleep", .05), ("write", first), ("sleep", .075), ("append", full[len(first):]), ("await_save", 1)])
    got = []
    message = ctl.run_leaf(Screen(), path, "nano", lambda text: got.append(text) or "saved", .05)
    assert got == [full] and message == "saved"


def test_final_check_compares_text_not_mtime(leaf):
    path = lucy_config.data_dir()/"same.md"
    lucy_config.write_private(path, "start")
    leaf.plan(steps=[("write", "start")], pause=0)              # touched, same text: nothing to save
    got = []
    assert ctl.run_leaf(Screen(), path, "nano", got.append, .05) == "no change" and got == []
    leaf.plan(steps=[("write", "after")], pause=0)              # written just before exit: the final check saves it
    assert ctl.run_leaf(Screen(), path, "nano", lambda t: got.append(t) or "saved", 10) == "saved" and got == ["after"]


def test_view_only_copy_edited_anyway_says_not_saved(leaf):
    path = lucy_config.data_dir()/"view.md"
    lucy_config.write_private(path, "start")
    leaf.plan(steps=[("sleep", .05)], pause=0)
    assert ctl.run_leaf(Screen(), path, "vim", None, .05) == ""
    os.chmod(path, 0o600)
    real_chmod = os.chmod
    def keep_writable(p, mode, *a, **k):                       # vim :w! writes a 0400 file anyway
        return real_chmod(p, 0o600 if mode == 0o400 else mode, *a, **k)
    leaf.plan(steps=[("write", "changed")], pause=0)
    import unittest.mock
    with unittest.mock.patch.object(ctl.os, "chmod", keep_writable):
        message = ctl.run_leaf(Screen(), path, "vim", None, .05)
    assert message == "view only — press e to edit; your changes were not saved"


def test_unsettled_save_keeps_the_copy(leaf, monkeypatch):
    """A save still running when leaf exits (lock not free in time) must not let the caller delete the copy."""
    path = lucy_config.data_dir()/"slow.md"
    lucy_config.write_private(path, "start")
    gate = threading.Event()
    leaf.plan(steps=[("write", "new"), ("await_save", 1)])
    monkeypatch.setattr(ctl, "SAVE_WAIT", .2)
    message = ctl.run_leaf(Screen(), path, "nano", lambda t: gate.wait(3) and "saved", .05)
    gate.set()
    assert f"unsaved copy kept in {path}" in message


def test_mouse_flag_is_passed_not_guessed(leaf, monkeypatch):
    seen = []
    monkeypatch.setattr(ctl, "mouse_mode", seen.append)
    path = lucy_config.data_dir()/"m.md"
    lucy_config.write_private(path, "x")
    ctl.run_leaf(Screen(), path, "nano", None, .05, mouse=True)
    ctl.run_leaf(Screen(), path, "nano", None, .05, mouse=False)
    assert seen == [False, True]


def test_settings_enter_opens_file_and_equals_inline(leaf):
    c = ctl.Control("settings", pool=Inline(), tmux=FakeTmux())
    for _ in range(4):
        c.tick()
    select(c, "collector.floor_seconds")
    leaf_key(c, "\n")
    run, = leaf.runs()
    assert run["mode"] == 0o400 and "e edits" in run["text"] and "```yaml" in run["text"] and "floor_seconds: 300" in run["text"]
    c.key("=")
    assert c.mode == "edit" and c.target["path"] == "collector.floor_seconds"
    c.key("\x1b")
    text = lucy_settings.file_text("lucytop.yaml")
    leaf.plan(writes=[text.replace("floor_seconds: 300", "floor_seconds: 120", 1)])
    leaf_key(c, "e")
    assert c.message[0].startswith("saved v1 · lucytop.yaml") and not c.message[1]
    assert lucy_config.get("collector.floor_seconds") == 120
    assert not (lucy_config.data_dir()/"config_edit"/"lucytop.yaml").exists()


def test_file_view_bad_yaml_is_red_and_copy_kept(leaf):
    c = ctl.Control("settings", pool=Inline(), tmux=FakeTmux())
    for _ in range(4):
        c.tick()
    c.key("F")
    c.sel = c.files().index("lucytop.yaml")
    leaf.plan(writes=["intervals: [unclosed"])
    leaf_key(c, "e")
    path = lucy_config.data_dir()/"config_edit"/"lucytop.yaml"
    assert c.message[1] and "YAML" in c.message[0] and f"unsaved copy kept in {path}" in c.message[0]
    assert path.exists() and overrides() is None
    leaf.plan(writes=[lucy_settings.file_text("lucytop.yaml").replace("tmux_socket:", "tmux_socket: evil #", 1)])
    leaf_key(c, "e")
    assert c.message[1] and "paths.tmux_socket" in c.message[0] and overrides() is None


def test_versions_enter_views_in_leaf_r_restores(leaf):
    name = "lazy_intent"
    base = lucy_config.prompt_layers(name)["base"]
    lucy_settings.set_prompt(name, base+" more")
    lucy_settings.reset_prompt(name)
    c = prompts_pane(name)
    c.key("v")
    c.tick()
    c.key("j")
    leaf_key(c, "\n")
    assert leaf.runs()[0]["text"] == base+" more" and leaf.runs()[0]["mode"] == 0o400
    assert c.versions is not None
    c.key("r")
    c.tick()
    assert lucy_config.prompt_layers(name)["yours"] == base+" more"


def test_no_leaf_falls_back_to_editor(monkeypatch):
    seen = []
    monkeypatch.setattr(ctl.subprocess, "run", lambda argv, **k: seen.append(argv))
    c = prompts_pane(which=lambda tool: None)
    c.key("\n")
    assert c.leaf_job is None
    assert "lazy_agent · base" in "\n".join(t for t, s in c.render(60, 120))   # the curses text view
    c.key("e")
    assert c.external is not None and c.leaf_job is None
    c.run_external()
    assert seen and seen[0][0] == "nano"


def test_no_split_window_called(leaf):
    c = prompts_pane()
    tmux = c.tmux
    for key in ("\n", "e"):
        leaf_key(c, key)
    s = ctl.Control("settings", pool=Inline(), tmux=tmux)
    for _ in range(4):
        s.tick()
    for key in ("\n", "e"):
        leaf_key(s, key)
    assert len(leaf.runs()) == 4 and tmux.calls == []
    assert not hasattr(ctl, "open_leaf") and not hasattr(ctl, "pane_state")


def test_editor_choice_env_wins_when_allowed(monkeypatch):
    assert ctl.editor_name() == "nano"
    monkeypatch.setenv("EDITOR", "vi")
    assert ctl.editor_name() == "nano"
    monkeypatch.setenv("EDITOR", "/usr/bin/vim")
    assert ctl.editor_name() == "vim"
    monkeypatch.setenv("VISUAL", "emacs")
    assert ctl.editor_name() == "emacs"
    monkeypatch.delenv("VISUAL"); monkeypatch.delenv("EDITOR")
    lucy_settings.set_value("lucytop.yaml:ui.control.editor", "code")
    assert ctl.editor_name() == "code"
    with pytest.raises(ValueError):
        lucy_settings.set_value("lucytop.yaml:ui.control.editor", "vi")


def test_file_view_without_leaf_uses_editor_and_saves(monkeypatch):
    def edit(path):
        text = open(path).read().replace("cpu: 2", "cpu: 11", 1)
        with open(path, "w") as f:
            f.write(text)
    c = ctl.Control("settings", pool=Inline(), editor=edit, which=lambda tool: None, tmux=FakeTmux())
    for _ in range(4):
        c.tick()
    c.key("F")
    c.sel = c.files().index("lucytop.yaml")
    c.key("e")
    c.run_external()
    c.tick()
    assert c.message[0].startswith("saved v1 · lucytop.yaml") and lucy_config.get("intervals.jobs.cpu") == 11


def test_headings_name_lucy_control():
    import lucytop.ui.control as lucy_control
    c = lucy_control.Control("services")
    assert c.render(10, 80)[0][0].startswith("Lucy Control · Services & Tasks")
    assert lucy_control.restart_target({"path": "ui.control.prompts_share"}) == "Lucy Control"
    # tmux titles stay as they are, so a running Lucy Control window is found and kept on reattach
    assert lucy_control.TITLES["settings"] == "Settings     F8"


@pytest.mark.parametrize("failure", ["Failed: wrote x but launchctl bootstrap failed", OSError("read-only file system")])
def test_turn_on_restores_the_off_marker_when_install_fails(monkeypatch, failure):
    import lucytop.plane.service as lucy_service
    lucy_service.set_disabled(True)
    def install(*a, **k):
        assert not lucy_service.disabled()  # cleared before install, as before
        if isinstance(failure, Exception):
            raise failure
        return failure
    monkeypatch.setattr(lucy_service, "install", install)
    c = pane("services")
    done = c._finished()
    try:
        result, error = ctl._turn_on(), None
    except Exception as exc:
        result, error = None, exc
    done(result, error)
    assert lucy_service.disabled()
    assert c.message[1] is True and c.message[0].startswith("Failed")


def test_turn_on_success_clears_the_marker(monkeypatch):
    import lucytop.plane.service as lucy_service
    lucy_service.set_disabled(True)
    monkeypatch.setattr(lucy_service, "install", lambda *a, **k: "Installed x")
    assert ctl._turn_on() == "Installed x"
    assert not lucy_service.disabled()


# ---- Meta Prompter (drafts Lucy proposes, reviewed in leaf, applied or rejected here)
import lucytop.lucy.drafts as lucy_drafts


def base_text(name="lazy_agent"):
    return lucy_config.prompt_layers(name)["base"]


class LucyTmux:
    """A tmux with Lucy Claude · Control's pane: options and titles are dicts; display-message on a pane it does not
    know raises, as tmux does; every call's timeout is recorded."""
    def __init__(self, pane="%9", title="Lucy Claude · Control", dead="0", command="Python",
                 start="/usr/bin/python3 /repo/lucy_panes.py --launch CC", screen="╭─\n│ > \n╰─\n  ? for shortcuts", enter_fails=False):
        self.options = {"@lucy_ctl_claude": pane} if pane else {}
        self.titles = {pane: title} if pane else {}
        self.state = {"dead": dead, "command": command, "start": start}
        self.screen, self.enter_fails = screen, enter_fails
        self.calls, self.timeouts = [], []
    def __call__(self, *args, timeout=None):
        self.calls.append(args)
        self.timeouts.append(timeout)
        if args[0] == "show-options":
            return self.options.get(args[-1], "")
        if args[0] == "display-message":
            target = args[args.index("-t")+1]
            if target not in self.titles:
                raise RuntimeError("tmux display-message: can't find pane")
            fmt = args[-1]   # answers whichever of these fields the format asks for, in its order
            fields = {"#{pane_dead}": self.state["dead"], "#{pane_current_command}": self.state["command"],
                      "#{pane_start_command}": self.state["start"], "#{@lucy_title}": self.titles[target]}
            for name, value in fields.items():
                fmt = fmt.replace(name, value)
            return fmt
        if args[0] == "capture-pane":
            return self.screen
        if args[0] == "send-keys" and args[-1] == "Enter" and self.enter_fails:
            raise RuntimeError("tmux send-keys: timed out")
        return ""
    def sends(self):
        return [a for a in self.calls if a[0] == "send-keys"]


def meta_pane(tmux=None, leaf=False, **kw):
    heals = []
    c = ctl.Control("meta", pool=Inline(), tmux=tmux or LucyTmux(), which=(ctl.shutil.which if leaf else (lambda tool: None)),
                    heal=lambda: heals.append(1), **kw)
    c.heals = heals
    for _ in range(3):
        c.tick()
    return c


def shown(c, height=30, width=140):
    return "\n".join(t for t, s in c.render(height, width))


def pick(c, kind, match=lambda item: True):
    c.sel = next(i for i, item in enumerate(c.items()) if item[0] == kind and match(item))


def test_meta_lines_groups():
    old = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nOLD.", "drop me")
    lucy_drafts.reject(old.id)
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    c = meta_pane()
    text = shown(c)
    assert text.splitlines()[0].startswith("Lucy Control · Meta Prompter")
    assert text.splitlines()[-1].startswith("↑↓ item · n ask Lucy · Enter view ($EDITOR)")   # no leaf here
    assert ctl.HINTS["meta"] == "↑↓ item · n ask Lucy · Enter view in leaf · a apply · x reject · e edit draft · q back"
    head = text.index("Drafts"); metas = text.index("Meta prompts"); recent = text.index("Recent")
    assert head < metas < recent
    drafts = text[head:metas]
    assert "prompt" in drafts and "lazy_agent" in drafts and "say more" in drafts and "changed" not in drafts
    listed = text[metas:recent]
    assert all(n in listed for n in ("meta_prompter", "optimize_recipe", "optimize_sage")) and "lazy_agent" not in listed
    assert "rejected" in text[recent:] and "drop me" in text[recent:]
    # The target moved since the draft: the row says so.
    lucy_settings.set_prompt("lazy_agent", base_text()+"\nMINE.")
    c = meta_pane()
    assert "changed" in shown(c)[shown(c).index("Drafts"):shown(c).index("Meta prompts")]
    rows = ctl.meta_lines(c.data, 140, 0)
    assert rows[0][0] == "Drafts" and any(r[2] == 0 and "lazy_agent" in r[0] and "say more" in r[0] for r in rows)


def test_meta_recent_keeps_last_ten():
    for i in range(12):
        lucy_drafts.reject(lucy_drafts.create("prompt", "lazy_agent", base_text()+f"\nN{i}.", f"try {i}").id)
    c = meta_pane()
    assert len([i for i in c.items() if i[0] == "recent"]) == 10


def test_request_only_to_titled_lucy_pane():
    # Wrong title (the pane id now belongs to another pane): nothing is typed anywhere, the text is kept, a heal is asked.
    tmux = LucyTmux(title="Lucy Claude     F4")
    c = meta_pane(tmux)
    c.key("n")
    type_in(c, "tune lazy")
    c.key("\n"); c.tick()
    assert tmux.sends() == [] and c.heals == [1]
    assert c.message == ("Lucy Claude · Control is not open — reopening; press n again", True)
    c.key("n")
    assert c.mode == "ask" and c.buf == "tune lazy"
    c.key("\x1b")
    # Missing pane: no option at all, or an option naming a pane that is gone.
    for tmux in (LucyTmux(pane=None), LucyTmux()):
        if tmux.options:
            tmux.titles.clear()
        c = meta_pane(tmux)
        c.key("n"); type_in(c, "x"); c.key("\n"); c.tick()
        assert tmux.sends() == [] and c.heals == [1] and c.request == "x"
        assert "not open" in c.message[0]
    # The titled pane: literal text, then Enter, each bounded by collector.call_timeout.
    tmux = LucyTmux()
    c = meta_pane(tmux)
    c.key("n"); type_in(c, "tune lazy; C-c"); c.key("\n"); c.tick()
    title = tmux.calls.index(next(a for a in tmux.calls if a[0] == "display-message"))
    sends = tmux.sends()
    assert sends == [("send-keys", "-t", "%9", "-l", "Meta-prompt request: tune lazy; C-c — draft it with propose()."),
                     ("send-keys", "-t", "%9", "Enter")]
    assert title < tmux.calls.index(sends[0])
    timeout = float(lucy_config.get("collector.call_timeout"))
    assert all(t == timeout for a, t in zip(tmux.calls, tmux.timeouts) if a[0] in ("send-keys", "display-message", "show-options"))
    assert c.heals == [] and c.request is None and not c.message[1]
    assert ctl.request_line("a\nb\x1b[2Jc\td  ") == "a b [2Jc d"
    c.key("n"); c.key("\n"); c.tick()
    assert len(tmux.sends()) == 2 and c.message[1]   # nothing to send


@pytest.mark.parametrize("start", ["/usr/bin/python3 /repo/lucy_panes.py --launch CC",                 # before the src move (shim)
                                   "/usr/bin/python3 /repo/src/lucytop/lucy/panes.py --launch CC"])  # after it
def test_meta_types_into_cc_started_from_old_or_new_path(start):
    tmux = LucyTmux(start=start)
    assert ctl.send_request(tmux, "tune lazy") == "sent"
    assert "tune lazy" in tmux.sends()[0][-1] and tmux.sends()[1][-1] == "Enter"
    with pytest.raises(ctl.NotClaude):
        ctl.send_request(LucyTmux(start=start.replace("CC", "C")), "x")


def test_meta_refreshes_on_draft_events():
    now = [100.0]
    c = meta_pane(clock=lambda: now[0])
    assert [i for i in c.items() if i[0] == "draft"] == []
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nNEW.", "new one")
    assert ticks_until(c, lambda: [i[1].id for i in c.items() if i[0] == "draft"] == [d.id])   # from the bus, no clock


def test_enter_draft_opens_diff_in_leaf(leaf):
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    c = meta_pane(leaf=True)
    pick(c, "draft")
    leaf_key(c, "\n")
    run, = leaf.runs()
    assert run["mode"] == 0o400
    assert "say more" in run["text"] and run["text"].count("```diff") == 1 and "+MORE." in run["text"]
    last = base_text().splitlines()[-1]   # a last line with no newline keeps its own row in the diff
    assert f"\n-{last}\n\\ No newline at end of file\n+{last}\n+MORE.\n\\ No newline at end of file\n" in run["text"]
    assert not os.path.exists(run["argv"][-1])
    pick(c, "meta", lambda item: item[1] == "meta_prompter")
    leaf_key(c, "\n")
    assert leaf.runs()[1]["mode"] == 0o400 and leaf.runs()[1]["text"] == lucy_config.prompt_layers("meta_prompter")["effective"]
    assert lucy_drafts.load(d.id).text == d.text


def test_apply_confirms_then_applies():
    import lucytop.lucy.mcp as lucy_mcp
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    c = meta_pane()
    pick(c, "draft")
    c.key("a")
    assert c.confirm[0].startswith(f"⚠ Apply draft prompt lazy_agent ({d.id[-6:]}: say more)?") and lucy_mcp.CONFIRMING.search(c.confirm[0])
    assert c.confirm[0] in shown(c)
    c.key("n")
    assert c.message == ("cancelled", False) and lucy_config.prompt_layers("lazy_agent")["yours"] is None
    c.key("a"); c.key("y"); c.tick(); c.tick(); c.tick()
    assert c.message == (f"Applied draft {d.id}: prompt lazy_agent", False)
    assert lucy_config.prompt_layers("lazy_agent")["yours"] == base_text()+"\nMORE."
    assert [i for i in c.items() if i[0] == "draft"] == [] and any(i[0] == "recent" and i[1] == "applied" for i in c.items())
    # x rejects, after its own confirmation.
    other = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nLESS.", "say less")
    c.need = True; c.tick(); c.tick()
    pick(c, "draft")
    c.key("x")
    assert c.confirm[0].startswith(f"⚠ Reject draft prompt lazy_agent ({other.id[-6:]}: say less)?") and lucy_mcp.CONFIRMING.search(c.confirm[0])
    c.key("y"); c.tick(); c.tick()
    assert c.message == (f"Rejected draft {other.id}: prompt lazy_agent", False)
    assert lucy_drafts.list_drafts() == []


def test_apply_refusal_shown():
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    lucy_settings.set_prompt("lazy_agent", base_text()+"\nMINE.")
    c = meta_pane()
    pick(c, "draft")
    c.key("a"); c.key("y"); c.tick(); c.tick()
    assert c.message == (lucy_drafts.CHANGED, True)
    assert lucy_config.prompt_layers("lazy_agent")["yours"] == base_text()+"\nMINE."   # your edit wins
    assert [x.id for x in lucy_drafts.list_drafts()] == [d.id]


def test_edit_draft_revalidates(leaf):
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    leaf.plan(writes=["no placeholders here"])
    c = meta_pane(leaf=True)
    pick(c, "draft")
    leaf_key(c, "e")
    path = leaf.runs()[0]["argv"][-1]
    assert leaf.runs()[0]["text"] == d.text and leaf.runs()[0]["mode"] == 0o600
    assert c.message[1] and "placeholders" in c.message[0] and f"unsaved copy kept in {path}" in c.message[0]
    assert lucy_drafts.load(d.id).text == d.text
    leaf.plan(writes=[base_text()+"\nREVISED."])
    leaf_key(c, "e")
    again = lucy_drafts.load(d.id)
    assert again.text == base_text()+"\nREVISED." and again.base_hash == d.base_hash and again.why == d.why
    assert not c.message[1] and d.id in c.message[0]
    # e on a meta prompt: Context & Prompts' edit path (saves through lucy_settings).
    leaf.plan(writes=[lucy_config.prompt_layers("meta_prompter")["base"]+"\nTUNED."])
    pick(c, "meta", lambda item: item[1] == "meta_prompter")
    leaf_key(c, "e")
    assert lucy_config.prompt_layers("meta_prompter")["yours"].endswith("TUNED.")


def test_prompts_pane_shows_a_draft_applied_elsewhere():
    now = [100.0]
    c = ctl.Control("prompts", pool=Inline(), tmux=FakeTmux(), which=lambda tool: None, clock=lambda: now[0])
    for _ in range(3):
        c.tick()
    c.sel = c.names.index("lazy_agent"); c.tick(); c.tick()
    assert c.layers["lazy_agent"]["yours"] is None
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    lucy_drafts.apply(d.id)   # from the Meta Prompter, another process
    assert ticks_until(c, lambda: (c.layers.get("lazy_agent") or {}).get("yours") == base_text()+"\nMORE.")
    assert "✎ yours" in shown(c)


def test_heal_request_is_detached_and_bounded(monkeypatch):
    seen = {}
    class Child:
        def __init__(self, argv, **kw):
            seen["argv"], seen["kw"] = argv, kw
        def wait(self, timeout=None):
            seen["timeout"] = timeout
            raise ctl.subprocess.TimeoutExpired("lucytop", timeout)
    monkeypatch.setattr(ctl.subprocess, "Popen", Child)
    ctl.request_heal()   # a slow heal is left to finish on its own
    assert seen["argv"][-2:] == [str(lucy_config.ROOT/"lucytop.py"), "--control"]
    assert seen["kw"]["start_new_session"] and seen["timeout"] < 60


def test_request_refuses_dead_or_shell_pane():
    # remain-on-exit keeps a dead pane's title; the NO_CLAUDE fallback zsh has the same title.
    # A dead pane is reopened; a live one without Claude is covered by
    # test_request_to_a_live_pane_without_claude_does_not_promise_a_reopen.
    for tmux in (LucyTmux(dead="1"),):
        c = meta_pane(tmux)
        c.key("n"); type_in(c, "tune lazy"); c.key("\n"); c.tick()
        assert tmux.sends() == [] and c.heals == [1] and c.request == "tune lazy"
        assert c.message == ("Lucy Claude · Control is not open — reopening; press n again", True)
    # Claude Code itself, or its launcher (claude runs as the launcher's child, in its process group).
    for command in ("claude", "Python", "python3.13"):
        tmux = LucyTmux(command=command)
        c = meta_pane(tmux)
        c.key("n"); type_in(c, "x"); c.key("\n"); c.tick()
        assert len(tmux.sends()) == 2, command


def test_request_refused_while_lucy_asks_a_question():
    for screen in ("Do you want to make this edit to lucy_runbook.md?\n❯ 1. Yes\n  2. No", "Pick one\n❯ 1. propose\n  2. skip"):
        tmux = LucyTmux(screen="history\n"*40+screen+"\n\n")
        c = meta_pane(tmux)
        c.key("n"); type_in(c, "tune lazy"); c.key("\n"); c.tick()
        assert tmux.sends() == [] and c.heals == [] and c.request == "tune lazy"
        assert c.message == ("Lucy Claude · Control is waiting for an answer — answer it there first", True)
        capture = next(a for a in tmux.calls if a[0] == "capture-pane")
        assert capture[capture.index("-t")+1] == "%9"
    # An old question scrolled far above the prompt does not block.
    tmux = LucyTmux(screen="Do you want to make this edit?\n"+"done\n"*30+"> ")
    c = meta_pane(tmux)
    c.key("n"); type_in(c, "go"); c.key("\n"); c.tick()
    assert len(tmux.sends()) == 2


def test_enter_not_sent_is_not_retyped():
    tmux = LucyTmux(enter_fails=True)
    c = meta_pane(tmux)
    c.key("n"); type_in(c, "tune lazy"); c.key("\n"); c.tick()
    assert [a[3] for a in tmux.sends()][:1] == ["-l"] and c.request is None
    assert c.message == ("typed into Lucy Claude · Control; Enter not sent — press Enter there", True)
    c.key("n")
    assert c.buf == ""


def later(seconds, fn, *args):
    """fn(*args) with lucy_drafts reading a clock `seconds` ahead (a fake clock in place of a real sleep)."""
    from types import SimpleNamespace
    from unittest.mock import patch
    clock = SimpleNamespace(time=lambda: time.time()+seconds, localtime=time.localtime, strftime=time.strftime)
    with patch.object(lucy_drafts, "time", clock):
        return fn(*args)


def test_selection_follows_the_draft_not_the_row():
    a = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nAAA.", "first idea")
    c = meta_pane()
    pick(c, "draft", lambda item: item[1].id == a.id)
    b = later(1.05, lucy_drafts.create, "prompt", "lazy_agent", base_text()+"\nBBB.", "second idea")   # ids and created order by the second
    c.need = True; c.tick(); c.tick()
    assert [i[1].id for i in c.items() if i[0] == "draft"] == [b.id, a.id]   # B is now first
    assert c.item()[1].id == a.id
    c.key("a")
    assert c.confirm[0].startswith("⚠ Apply draft prompt lazy_agent") and a.id[-6:] in c.confirm[0] and "first idea" in c.confirm[0]
    import lucytop.lucy.mcp as lucy_mcp
    assert lucy_mcp.CONFIRMING.search(c.confirm[0]) and b.id[-6:] not in c.confirm[0]
    c.key("y"); c.tick(); c.tick()
    assert c.message[0] == f"Applied draft {a.id}: prompt lazy_agent"
    assert lucy_config.prompt_layers("lazy_agent")["yours"].endswith("AAA.")
    pick(c, "draft")
    c.key("x")
    assert "second idea" in c.confirm[0] and b.id[-6:] in c.confirm[0]
    long = ctl.Control("meta", pool=Inline(), tmux=LucyTmux(), which=lambda tool: None)
    long.data = {"drafts": [(lucy_drafts.Draft(b.id, "prompt", "lazy_agent", "w"*300, "", 0.0, "", ""), False)]}
    long.key("a")
    assert len(long.confirm[0]) < 160 and long.confirm[0].endswith("?  Y yes · any other key cancels")


def test_settings_pane_shows_a_draft_applied_elsewhere():
    now = [100.0]
    c = ctl.Control("settings", pool=Inline(), tmux=FakeTmux(), which=lambda tool: None, clock=lambda: now[0])
    for _ in range(4):
        c.tick()
    key = "lucytop.yaml:collector.floor_seconds"
    entry = lambda: next(e for e in c.entries if e["key"] == key)
    assert entry()["yours"] is None
    d = lucy_drafts.create("setting", key, "47", "slower floor")
    lucy_drafts.apply(d.id)   # from the Meta Prompter, another pane
    assert ticks_until(c, lambda: entry()["yours"] == 47)
    select(c, "collector.floor_seconds")
    assert entry()["yours"] == 47 and "yours→ 47" in shown(c)


def test_save_text_drops_the_newline_an_editor_adds():
    base = base_text()
    ctl.save_text("prompt", "lazy_agent", base+"\nMINE.\n")
    assert lucy_config.prompt_layers("lazy_agent")["yours"] == base+"\nMINE."
    assert ctl.save_text("prompt", "lazy_agent", base+"\nMINE.\n") == "no change"
    # A text that started with a trailing newline keeps it.
    lucy_settings.set_prompt("lazy_agent", base+"\nENDS.\n")
    ctl.save_text("prompt", "lazy_agent", base+"\nENDS2.\n")
    assert lucy_config.prompt_layers("lazy_agent")["yours"] == base+"\nENDS2.\n"


def test_request_to_a_live_pane_without_claude_does_not_promise_a_reopen():
    for tmux in (LucyTmux(command="zsh", start="/bin/zsh -c 'exec /bin/zsh -l'"), LucyTmux(command="zsh"), LucyTmux(start="/bin/zsh -l")):
        c = meta_pane(tmux)
        c.key("n"); type_in(c, "tune lazy"); c.key("\n"); c.tick()
        assert tmux.sends() == [] and c.heals == [] and c.request == "tune lazy"
        assert c.message == ("Claude Code is not running in Lucy Claude · Control", True)


def test_request_typing_timeout_is_not_retyped():
    class Slow(LucyTmux):
        def __call__(self, *args, timeout=None):
            if args[0] == "send-keys" and "-l" in args:
                self.calls.append(args)
                raise ctl.subprocess.TimeoutExpired("tmux", timeout)
            return super().__call__(*args, timeout=timeout)
    tmux = Slow()
    c = meta_pane(tmux)
    c.key("n"); type_in(c, "tune lazy"); c.key("\n"); c.tick()
    assert c.message == ("may have been typed into Lucy Claude · Control — check there before pressing n again", True)
    assert c.request is None and c.heals == [] and len(tmux.sends()) == 1
    c.key("n")
    assert c.buf == ""   # nothing kept to retype


def test_recent_age_counts_from_the_decision():
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nX.", "old one")
    lucy_drafts.reject(d.id)
    path = lucy_config.data_dir()/"drafts"/"rejected"/f"{d.id}.md"
    os.utime(path, (d.created+7200, d.created+7200))   # decided two hours after it was made
    c = meta_pane()
    rows = ctl.meta_lines(c.data, 140, -1, now=d.created+7200+120)
    row = next(t for t, s, i in rows if "old one" in t)
    assert row.rstrip().endswith("2m")


# ---- Task 8: the summary spec, the store and Claude Code access
import lucytop.plane.access as lucy_access
import lucytop.plane.summary as lucy_summary

SPEC_DOC = "summary_spec"


def spec_variant(rows):
    text = lucy_summary.SPEC.read_text()
    out = text.replace("max_rows: 8,  max_chars: 500}", f"max_rows: {rows},  max_chars: 500}}", 1)
    assert out != text
    return out


def test_context_lists_summary_spec(leaf):
    c = prompts_pane(SPEC_DOC)
    assert c.names[-1] == SPEC_DOC and c.names[:-1] == sorted(c.names[:-1])
    assert lucy_settings.doc_kind(SPEC_DOC) == "spec" and lucy_settings.doc_kind("lazy_agent") == "prompt"
    assert c.layers[SPEC_DOC]["base"] == lucy_summary.SPEC.read_text() and c.layers[SPEC_DOC]["yours"] is None
    leaf_key(c, "\n")
    run, = leaf.runs()
    assert run["mode"] == 0o400 and "```yaml" in run["text"] and "sections:" in run["text"]


def test_spec_edit_saves_through_save_spec(leaf):
    leaf.plan(writes=[spec_variant(7)])
    c = prompts_pane(SPEC_DOC)
    leaf_key(c, "e")
    run, = leaf.runs()
    assert run["argv"][-1].endswith(".yaml") and run["text"] == lucy_summary.SPEC.read_text()
    assert lucy_summary.spec_path().read_text() == spec_variant(7)
    assert c.message == (f"saved v1 · {SPEC_DOC}", False)


def test_spec_save_invalid_keeps_file(leaf):
    lucy_summary.save_spec(spec_variant(7))
    bad = spec_variant(7).replace("jobs: [hardware]", "jobs: [nosuchjob]", 1)
    leaf.plan(writes=[bad])
    c = prompts_pane(SPEC_DOC)
    leaf_key(c, "e")
    assert "unknown job nosuchjob" in c.message[0] and c.message[1] and ctl.KEPT in c.message[0]
    assert lucy_summary.spec_path().read_text() == spec_variant(7)
    assert len(lucy_settings.doc_versions(SPEC_DOC)) == 1


def test_spec_restore_version():
    lucy_summary.save_spec(spec_variant(7))
    lucy_summary.save_spec(spec_variant(6))
    c = pane("prompts")
    c.sel = c.names.index(SPEC_DOC)
    c.tick(); c.tick()
    c.key("v")
    c.tick()
    assert [v["active"] for v in c.versions] == [True, False]
    c.key("j")
    c.key("r")
    c.tick()
    assert lucy_summary.spec_path().read_text() == spec_variant(7)
    c.layers.clear(); c.tick(); c.tick()
    c.key("r")
    assert lucy_mcp.CONFIRMING.search(c.confirm[0])
    c.key("y")
    c.tick()
    assert not lucy_summary.spec_path().exists()
    assert lucy_settings.doc_versions(SPEC_DOC)[-1]["text"] == ""


def services_pane(monkeypatch, status=None):
    monkeypatch.setattr(lucy_access, "status", lambda: status or {"cli": False, "server": False, "hook": False})
    monkeypatch.setattr(lucy_service, "status", lambda **k: {"installed": False, "alive": False})
    return pane("services")


def test_services_rows_summary_store_access(monkeypatch):
    c = services_pane(monkeypatch)
    text = "\n".join(t for t, s in c.render(30, 140))
    assert "Summary" in text and "not built yet" in text
    assert "Store" in text and "Claude Code access" in text and "off" in text
    lucy_summary.build()
    monkeypatch.setattr(lucy_access, "status", lambda: {"cli": True, "server": True, "hook": True})
    c.due = c.check_due = 0.0
    c.tick(); c.tick()
    text = "\n".join(t for t, s in c.render(30, 140))
    assert "core" in text and "/1500 tokens" in text and "built" in text
    assert "used " in text and "/2048 MB" in text and "pass never" in text
    assert "Claude Code access  on" in text


def test_access_toggle_confirms(monkeypatch):
    calls = []
    monkeypatch.setattr(lucy_access, "on", lambda: calls.append("on") or lucy_access.NOT_FOUND)
    monkeypatch.setattr(lucy_access, "off", lambda: calls.append("off") or "off done")
    c = services_pane(monkeypatch)
    for _ in range(3):
        c.key("j")
    c.key("o")
    assert c.confirm[0].startswith("⚠ Turn on read-only LucyTop access for Claude Code?")
    assert lucy_mcp.CONFIRMING.search(c.confirm[0]) and calls == []
    c.key("y")
    c.tick()
    assert calls == ["on"] and c.message[0] == lucy_access.NOT_FOUND
    monkeypatch.setattr(lucy_access, "status", lambda: {"cli": True, "server": True, "hook": True})
    c.tick()   # results read before the patch swap in first
    c.due = c.check_due = 0.0
    c.tick(); c.tick()
    c.key("o")
    assert c.confirm[0].startswith("⚠ Turn off read-only LucyTop access for Claude Code?")
    c.key("n")
    assert calls == ["on"]


def test_prune_confirms(monkeypatch):
    calls = []
    real = lucy_store.prune
    monkeypatch.setattr(lucy_store, "prune", lambda db, now, **k: calls.append(now) or real(db, now, **k))
    c = services_pane(monkeypatch)
    c.key("p")
    assert c.confirm[0].startswith("⚠ Run the retention pass now?") and lucy_mcp.CONFIRMING.search(c.confirm[0])
    assert calls == []
    c.key("y")
    c.tick()
    assert len(calls) == 1 and "history 0" in c.message[0]


def test_store_row_shows_budget():
    mb = 1024*1024
    extra = {"summary": {"built": None, "chars": 0, "budget": 1500}, "size": 300*mb, "access": {"cli": True},
             "budget": {"used": 256*mb, "max": 2048*mb, "full": False, "last": {"at": 700.0},
                        "evicted": {"at": 820.0, "rows": {"history": 120, "events": 4}},
                        "top": [("history", 200*mb), ("metrics", 30*mb), ("changes", 5*mb)]}}
    line = " ".join(ctl.manage_lines(extra, 400, now=1000.0)[1:-1])
    assert line.startswith("Store      300.0 MB file · used 256/2048 MB")
    assert "history 200 MB · metrics 30 MB · changes 5.0 MB" in line
    assert "pass 5m ago" in line and "evicted 3m ago: history 120 · events 4" in line
    extra["budget"].update(full=True, top=None, counts={"history": 3, "changes": 4, "metrics": 5})
    line = " ".join(ctl.manage_lines(extra, 400, now=1000.0)[1:-1])
    assert "FULL" in line and "history 3 rows · changes 4 rows · metrics 5 rows" in line


def test_store_rows_fit_the_real_pane_width():
    """The Services pane is 69 columns in the default layout: used/max, FULL, the biggest tables, the pass age, the last
    eviction and the data folder total all stay visible (the Store row wraps onto its own lines)."""
    mb = 1024*1024
    extra = {"summary": {"built": None, "chars": 0, "budget": 1500}, "size": 2048*mb, "access": {"cli": True},
             "budget": {"used": 2048*mb, "max": 2048*mb, "full": True, "last": {"at": 700.0},
                        "evicted": {"at": 820.0, "rows": {"history": 120, "events": 4}},
                        "top": [("history", 1900*mb), ("metrics", 80*mb), ("changes", 30*mb)],
                        "data": {"total": 2200*mb, "max": 3072*mb, "baseline": 12*mb, "catalog": 3*mb}}}
    lines = ctl.manage_lines(extra, 67, now=1000.0)   # the pane's 69 columns less the "▶ " marker
    text = "\n".join(lines)
    assert all(len(l) <= 67 for l in lines)
    for part in ("used 2048/2048 MB", "FULL", "history 1.9 GB", "metrics 80 MB", "changes 30 MB", "pass 5m ago",
                 "evicted 3m ago: history 120 · events 4", "data 2.1/3.0 GB", "baseline 12 MB", "catalog 3.0 MB"):
        assert part in text, part
    assert "…" not in text
    assert lines[0].startswith("Summary") and lines[-1].startswith("Claude Code access")
    extra["budget"]["data"]["total"] = 3500*mb
    assert "over store.data_max_mb" in "\n".join(ctl.manage_lines(extra, 67, now=1000.0))


def test_services_selection_marks_each_row(monkeypatch):
    c = services_pane(monkeypatch)
    for row, label in enumerate(ctl.MANAGED):
        c.row = row
        marked = [t for t, s in c.render(40, 69) if t.startswith("▶ ")]
        assert len(marked) == 1
        assert marked[0][2:].startswith({"collector": "Collector", "summary": "Summary", "store": "Store", "access": "Claude Code access",
                                         "journal": "Journal", "bus": "Event bus", "install": "Install"}[label])


def test_install_row_shows_versions(monkeypatch):
    import lucytop.core.install as lucy_install
    state = {"installed": False, "version": None, "checkout": "0.2.0 (abc1234)", "behind": False}
    monkeypatch.setattr(lucy_install, "status", lambda: dict(state))
    c = services_pane(monkeypatch)
    text = "\n".join(t for t, s in c.render(40, 140))
    assert "Install    not installed (checkout 0.2.0 (abc1234)) · ./install.sh installs it" in text
    state.update(installed=True, version="0.2.0 (0000000)", behind=True)
    c.due = c.check_due = 0.0
    c.tick(); c.tick()
    text = "\n".join(t for t, s in c.render(40, 140))
    assert "Install    installed 0.2.0 (0000000) · checkout 0.2.0 (abc1234) · u upgrades" in text
    assert ctl.install_line({"install": {"error": "boom"}}, 80) == "Install    unavailable: boom"
    assert ctl.install_line({}, 80) == "Install    checking…"


def test_install_u_upgrades_after_a_confirmation(monkeypatch):
    import lucytop.core.install as lucy_install
    calls = []
    monkeypatch.setattr(lucy_install, "status", lambda: {"installed": False, "version": None, "checkout": "x", "behind": False})
    monkeypatch.setattr(lucy_install, "quiet_upgrade", lambda: calls.append("up") or "Upgraded")
    c = services_pane(monkeypatch)
    c.row = ctl.MANAGED.index("install")
    c.key("u")
    assert c.confirm is None and "./install.sh" in c.message[0] and calls == []
    monkeypatch.setattr(lucy_install, "status", lambda: {"installed": True, "version": "a", "checkout": "b", "behind": True})
    c.tick()
    c.due = c.check_due = 0.0
    c.tick(); c.tick()
    c.key("u")
    assert c.confirm[0].startswith("⚠ Upgrade LucyTop now?") and lucy_mcp.CONFIRMING.search(c.confirm[0]) and calls == []
    c.key("n")
    assert calls == []
    c.key("u")
    c.key("y")
    c.tick()
    assert calls == ["up"] and c.message[0] == "Upgraded"


def test_data_folder_total(monkeypatch):
    with lucy_store.connect():
        pass
    (lucy_config.data_dir()/"other.txt").write_text("x"*5000)
    got = ctl.store_budget()["data"]
    assert got["total"] >= lucy_store.path().stat().st_size+5000
    assert got["max"] == 3072*1024*1024


def test_compact_confirms(monkeypatch):
    calls = []
    monkeypatch.setattr(ctl, "_compact", lambda: calls.append(1) or "Compacted the store: 2.0 MB → 1.0 MB")
    c = services_pane(monkeypatch)
    c.key("v")
    assert c.confirm[0].startswith("⚠ Compact the store now? (VACUUM, may take a while)") and lucy_mcp.CONFIRMING.search(c.confirm[0])
    c.key("n")
    assert calls == []
    c.key("v"); c.key("y")
    c.tick()
    assert calls == [1] and "Compacted" in c.message[0]


def test_compact_runs_vacuum(monkeypatch):
    with lucy_store.connect() as db:
        db.executemany("INSERT INTO events(at,topic,source,payload) VALUES(0,'t','s',?)", [("x"*4000,)]*200)
        db.commit()
        db.execute("DELETE FROM events")
        db.commit()
    before = lucy_store.path().stat().st_size
    assert "Compacted" in ctl._compact()
    assert lucy_store.path().stat().st_size < before


def test_rebuild_summary_on_the_pool(monkeypatch):
    c = services_pane(monkeypatch)
    c.key("b")
    c.tick()
    assert lucy_summary.core() is not None and "rebuilt" in c.message[0]


def test_store_counts_only_on_the_check_cadence(monkeypatch):
    """File size and the summary row every refresh_seconds; the COUNT(*) scans only every service_seconds and after p."""
    counts, sizes, now = [], [], [0.0]
    monkeypatch.setattr(lucy_access, "status", lambda: {"cli": False, "server": False, "hook": False})
    monkeypatch.setattr(lucy_service, "status", lambda **k: {"installed": False, "alive": False})
    real_counts, real_size = ctl.store_budget, ctl.store_size
    monkeypatch.setattr(ctl, "store_budget", lambda: counts.append(1) or real_counts())
    monkeypatch.setattr(ctl, "store_size", lambda: sizes.append(1) or real_size())
    with lucy_store.connect():
        pass
    c = ctl.Control("services", pool=Inline(), clock=lambda: now[0])
    every = float(lucy_config.get("ui.control.refresh_seconds"))
    while now[0] < float(lucy_config.get("ui.control.service_seconds"))-every:
        c.tick()
        now[0] += every
    assert len(counts) == 1 and len(sizes) > 5
    now[0] += 2*every
    c.tick(); c.tick()
    assert len(counts) == 2
    c.key("p"); c.key("y")
    c.tick(); c.tick(); c.tick()
    assert len(counts) == 3 and "Pruned" in c.message[0]


def test_rows_fail_alone_and_keep_the_message(monkeypatch):
    import re
    import sqlite3
    monkeypatch.setattr(lucy_access, "status", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(lucy_service, "status", lambda **k: {"installed": False, "alive": False})
    monkeypatch.setattr(ctl, "store_budget", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    with lucy_store.connect():
        pass
    c = pane("services")
    text = "\n".join(t for t, s in c.render(30, 160))
    assert "Summary    not built yet" in text
    assert re.search(r"Store      [\d.]+ (B|KB|MB) · budget unavailable: database is locked", text)
    assert "Claude Code access  unavailable: boom" in text
    assert not c.message[0]
    c.message = ("Pruned history 3", False)
    monkeypatch.setattr(ctl, "load_rows", lambda *a: (_ for _ in ()).throw(RuntimeError("whole load failed")))
    c.due = c.check_due = 0.0
    c.tick(); c.tick()
    assert c.message == ("Pruned history 3", False)
    assert "Claude Code access  unavailable: boom" in "\n".join(t for t, s in c.render(30, 160))


def test_turn_off_refused_keeps_the_service_on_and_shows_why(monkeypatch):
    import lucytop.plane.service as lucy_service
    refused = "Failed: refusing to change the default collector service from a non-login HOME"
    monkeypatch.setattr(lucy_service, "remove", lambda *a, **k: refused)
    c = pane("services")
    c._finished()(ctl._turn_off(), None)
    assert not lucy_service.disabled()
    assert c.message == (refused, True)


def test_turn_off_sets_the_marker_when_removed(monkeypatch):
    import lucytop.plane.service as lucy_service
    monkeypatch.setattr(lucy_service, "remove", lambda *a, **k: "Removed x")
    assert ctl._turn_off() == "Removed x" and lucy_service.disabled()


import lucytop.plane.bus as lucy_bus
import lucytop.plane.journal as lucy_journal


def quiet_bus(monkeypatch, status=None):
    monkeypatch.setattr(lucy_bus, "status", lambda wait=None: status or {"up": False, "reason": "no bus server answers on x"})


def test_services_rows_journal_and_bus(monkeypatch):
    quiet_bus(monkeypatch, {"up": True, "pid": 77, "clients": 3, "last_id": 412, "started": time.time()-9})
    with lucy_store.connect() as db, db:
        lucy_journal.record_now(db, "lazy", "request", "is docker running")
        lucy_journal.record_now(db, "lazy", "reply", "yes")
        lucy_journal.record_now(db, "dashboard", "action", "opened F4")
    c = services_pane(monkeypatch)
    lines = [t for t, s in c.render(40, 140)]
    text = "\n".join(lines)
    journal = next(l for l in lines if "Journal" in l)
    assert "on" in journal and "lazy 2" in journal and "dashboard 1" in journal and "open" in journal and "last" in journal
    assert "Event bus  up · pid 77 · 3 subscribers · last #412" in text
    assert text.index("Claude Code access") < text.index("Journal") < text.index("Event bus") < text.index("Install")
    assert ctl.MANAGED[-3:] == ("journal", "bus", "install")


def test_journal_row_off_and_empty():
    assert ctl.journal_line({"journal": {"enabled": False, "counts": {}, "open": 0, "last": None}}, 100, now=100.0) == "Journal    off · no entries in 24 h"
    assert ctl.journal_line({}, 80) == "Journal    checking…"


def test_journal_toggle_confirms(monkeypatch):
    calls = []
    monkeypatch.setattr(lucy_settings, "set_value", lambda key, value: calls.append((key, value)) or {"key": key, "value": value})
    quiet_bus(monkeypatch)
    c = services_pane(monkeypatch)
    c.row = ctl.MANAGED.index("journal")
    c.key("o")
    assert c.confirm[0].startswith("⚠ Stop recording the journal?") and lucy_mcp.CONFIRMING.search(c.confirm[0]) and calls == []
    c.key("n")
    assert calls == []
    c.key("o")
    c.key("y")
    c.tick()
    assert calls == [("lucytop.yaml:journal.enabled", False)]
    c.extra["journal"]["enabled"] = False
    c.key("o")
    assert c.confirm[0].startswith("⚠ Start recording the journal?")


def test_journal_enter_opens_timeline_view_only(leaf, monkeypatch):
    quiet_bus(monkeypatch)
    with lucy_store.connect() as db, db:
        lucy_journal.record_now(db, "lazy", "request", "is docker running", key="r1", end=True)
        lucy_journal.record_now(db, "dashboard", "action", "opened F4")
    monkeypatch.setattr(lucy_access, "status", lambda: {"cli": False, "server": False, "hook": False})
    monkeypatch.setattr(lucy_service, "status", lambda **k: {"installed": False, "alive": False})
    c = ctl.Control("services", pool=Inline())
    for _ in range(4):
        c.tick()
    c.row = ctl.MANAGED.index("journal")
    c.key("\n")
    c.tick()
    assert c.leaf_job is not None
    c.run_leaf_job(Screen())
    run, = leaf.runs()
    assert run["mode"] == 0o400 and "── episode" in run["text"] and "is docker running" in run["text"]


def test_bus_enter_opens_events_view_only(leaf, monkeypatch):
    quiet_bus(monkeypatch)
    with lucy_store.connect() as db:
        lucy_store.publish(db, "demo.topic", "tester", {"n": 1})
    monkeypatch.setattr(lucy_access, "status", lambda: {"cli": False, "server": False, "hook": False})
    monkeypatch.setattr(lucy_service, "status", lambda **k: {"installed": False, "alive": False})
    c = ctl.Control("services", pool=Inline())
    for _ in range(4):
        c.tick()
    c.row = ctl.MANAGED.index("bus")
    c.key("\n")
    c.tick()
    c.run_leaf_job(Screen())
    run, = leaf.runs()
    assert run["mode"] == 0o400 and "demo.topic tester" in run["text"] and run["text"].count("#") >= 1


def test_enter_without_leaf_says_so(monkeypatch):
    quiet_bus(monkeypatch)
    c = services_pane(monkeypatch)
    c.row = ctl.MANAGED.index("bus")
    c.key("\n")
    c.tick()
    assert c.leaf_job is None and "leaf" in c.message[0]


def test_bus_down_row_says_polling():
    line = ctl.bus_line({"bus": {"up": False, "reason": "no bus server answers on /x/bus.sock"}}, 200)
    assert line == "Event bus  down — no bus server answers on /x/bus.sock (subscribers poll the store)"
    assert ctl.bus_line({}, 80) == "Event bus  checking…"


def test_rows_fail_alone(monkeypatch):
    def boom():
        raise RuntimeError("store locked")
    monkeypatch.setattr(ctl, "journal_row", boom)
    quiet_bus(monkeypatch)
    monkeypatch.setattr(lucy_access, "status", lambda: {"cli": False, "server": False, "hook": False})
    rows = ctl.load_rows(True)
    assert rows["journal"] == {"error": "store locked"} and rows["bus"]["up"] is False
    assert "Journal    unavailable: store locked" == ctl.journal_line(rows, 100)
    assert ctl.bus_line(rows, 200).startswith("Event bus  down")


def test_leaf_views_are_masked_and_hint_lists_the_rows():
    secret = "sk-ant-api03-" + "A"*40
    with lucy_store.connect() as db, db:
        db.execute("INSERT INTO journal(at,host,source,kind,episode,text,refs) VALUES(?,?,?,?,?,?,?)",
                   (time.time(), "h", "lazy", "request", "ep "+secret, "ok", None))
        db.execute("INSERT INTO events(at,topic,source,payload) VALUES(?,?,?,?)", (time.time(), "t. "+secret, "src "+secret, '{"k":"%s"}' % secret))
    assert secret not in ctl.journal_view() and secret not in ctl.bus_view()
    assert "t." in ctl.bus_view()
    assert "Journal" in ctl.HINTS["services"] and "Enter" in ctl.HINTS["services"]
