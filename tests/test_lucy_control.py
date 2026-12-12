import os
import stat
import threading
import time
from concurrent.futures import Future

import pytest
import yaml

import lucy_config
import lucy_control as ctl
import lucy_mcp
import lucy_service
import lucy_settings
import lucy_store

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
    import curses

    class Screen:
        def __init__(s): s.text = []
        def erase(s): s.text = []
        def getmaxyx(s): return (12, 80)
        def addnstr(s, y, x, t, n, *a): s.text.append(t)
        def refresh(s): pass
        def timeout(s, ms): pass

    class Stop(Exception):
        pass

    keys = iter([None, None, "/", *"floor_seconds", "\n", "=", *["\x7f"]*5, *"zz", "\n", None, None])
    screen = Screen()

    def read(scr):
        try:
            key = next(keys)
        except StopIteration:
            time.sleep(.05)
            if getattr(read, "n", 0) > 20:
                raise Stop
            read.n = getattr(read, "n", 0)+1
            raise curses.error()
        if key is None:
            time.sleep(.2)
            raise curses.error()
        return key

    from unittest.mock import patch
    with patch.object(ctl.curses, "curs_set", create=True):
        c = ctl.Control("settings")
        with pytest.raises(Stop):
            ctl.view(screen, "settings", read, None, c)
    c.pool.shutdown(wait=True)
    assert "whole number" in "\n".join(screen.text)
    assert overrides() is None


# ---- leaf in the pane (curses suspended; a fake leaf on a scratch PATH, never the real one)
FAKE_LEAF = """#!{python}
import json, os, sys, time
plan = json.load(open(os.environ["FAKE_LEAF_PLAN"]))
path = sys.argv[-1]
with open(plan["log"], "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "mode": os.stat(path).st_mode & 0o777, "text": open(path).read()}})+"\\n")
for text in plan.get("writes", []):
    time.sleep(plan.get("pause", .3))
    with open(path, "w") as f:
        f.write(text)
for kind, value in plan.get("steps", []):   # in-place saves as editors do them: truncate, then write
    if kind == "sleep":
        time.sleep(value)
    else:
        with open(path, "w" if kind == "write" else "a") as f:
            f.write(value)
time.sleep(plan.get("pause", .3))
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
    log, plan_file = tmp_path/"leaf.log", tmp_path/"plan.json"
    curses_calls = []
    for name in ("def_prog_mode", "endwin", "reset_prog_mode"):
        monkeypatch.setattr(ctl.curses, name, lambda n=name: curses_calls.append(n), raising=False)
    monkeypatch.setattr(lucy_config, "get", lambda key, _real=lucy_config.get: .05 if key == "ui.control.edit_watch" else _real(key))

    class Leaf:
        exe = str(folder/"leaf")
        calls = curses_calls
        def plan(self, writes=(), code=0, pause=.3, steps=()):
            plan_file.write_text(json.dumps({"log": str(log), "writes": list(writes), "code": code, "pause": pause,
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
    c.key("e")
    c.run_leaf_job(Screen())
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
    c.key("e")
    c.run_leaf_job(Screen())
    path = leaf.runs()[0]["argv"][-1]
    assert c.message[1] and "placeholders must stay the same" in c.message[0] and f"unsaved copy kept in {path}" in c.message[0]
    assert open(path).read() == "no placeholders here"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert not (lucy_config.data_dir()/"prompts"/"lazy_agent.md").exists()


def test_leaf_crash_restores_and_keeps_copy(leaf, tmp_path):
    path = lucy_config.data_dir()/"crash.md"
    lucy_config.write_private(path, "start")
    leaf.plan(writes=["bad"], code=1, pause=.1)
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
    leaf.plan(steps=[("sleep", .2), ("write", first), ("sleep", .075), ("append", full[len(first):]), ("sleep", .3)], pause=0)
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
    leaf.plan(steps=[("write", "new"), ("sleep", .3)], pause=0)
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
    c.key("\n")
    c.run_leaf_job(Screen())
    run, = leaf.runs()
    assert run["mode"] == 0o400 and "e edits" in run["text"] and "```yaml" in run["text"] and "floor_seconds: 300" in run["text"]
    c.key("=")
    assert c.mode == "edit" and c.target["path"] == "collector.floor_seconds"
    c.key("\x1b")
    text = lucy_settings.file_text("lucytop.yaml")
    leaf.plan(writes=[text.replace("floor_seconds: 300", "floor_seconds: 120", 1)])
    c.key("e")
    c.run_leaf_job(Screen())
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
    c.key("e")
    c.run_leaf_job(Screen())
    path = lucy_config.data_dir()/"config_edit"/"lucytop.yaml"
    assert c.message[1] and "YAML" in c.message[0] and f"unsaved copy kept in {path}" in c.message[0]
    assert path.exists() and overrides() is None
    leaf.plan(writes=[lucy_settings.file_text("lucytop.yaml").replace("tmux_socket:", "tmux_socket: evil #", 1)])
    c.key("e")
    c.run_leaf_job(Screen())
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
    c.key("\n")
    c.run_leaf_job(Screen())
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
        c.key(key)
        c.run_leaf_job(Screen())
    s = ctl.Control("settings", pool=Inline(), tmux=tmux)
    for _ in range(4):
        s.tick()
    for key in ("\n", "e"):
        s.key(key)
        s.run_leaf_job(Screen())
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
    import lucy_control
    c = lucy_control.Control("services")
    assert c.render(10, 80)[0][0].startswith("Lucy Control · Services & Tasks")
    assert lucy_control.restart_target({"path": "ui.control.prompts_share"}) == "Lucy Control"
    # tmux titles stay as they are, so a running Lucy Control window is found and kept on reattach
    assert lucy_control.TITLES["settings"] == "Settings     F8"


@pytest.mark.parametrize("failure", ["Failed: wrote x but launchctl bootstrap failed", OSError("read-only file system")])
def test_turn_on_restores_the_off_marker_when_install_fails(monkeypatch, failure):
    import lucy_service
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
    import lucy_service
    lucy_service.set_disabled(True)
    monkeypatch.setattr(lucy_service, "install", lambda *a, **k: "Installed x")
    assert ctl._turn_on() == "Installed x"
    assert not lucy_service.disabled()
