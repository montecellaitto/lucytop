import os
import stat
import threading
import time
from concurrent.futures import Future

import pytest
import yaml

import lucytop.core.config as lucy_config
import lucytop.ui.control as ctl
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.service as lucy_service
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.store as lucy_store
from tests.ui.helpers import FakeTmux, Screen, drive_view, settled  # noqa: F401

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


@pytest.mark.parametrize("target", sorted({w for _, _, w in ctl.RESTART_TARGETS} | {"the dashboard panes"}))
def test_every_restart_setting_has_a_restart(target, monkeypatch):
    """Beta B37: whatever reads a [restart] setting can be restarted from it (g, behind a ⚠ naming it): the pane is
    respawned with its own command, the collector kickstarted or its window respawned."""
    import lucytop.ui.sections.settings as settings
    calls = []
    def tmux(*a):
        calls.append(a)
        return "%9" if a[0] == "show-options" else ""
    monkeypatch.setattr(lucy_service, "status", lambda *a, **k: {"installed": False, "loaded": False})
    assert ctl.restart_now(target, tmux) == f"Restarted {target}"
    assert calls[-1][:3] == ("respawn-pane", "-k", "-t")
    entry = next((e for e in lucy_settings.entries() if e.get("apply") == "restart" and ctl.restart_target(e) == target), None)
    if entry:
        sec = settings.Settings()
        sec.data = [entry]
        step = sec.step("run", entry["key"])
        assert target in step.text and step.text.startswith("⚠") and step.job is not None


def test_restart_setting_says_so():
    c = pane("settings")
    select(c, "limits.log_lines_kept")
    c.key("=")
    for _ in range(9):
        c.key("\x7f")
    type_in(c, "3000")
    c.key("\n")
    c.tick()
    assert "restarts the Logs pane" in c.message[0]   # and g does it (B37)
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
    assert lucy_control.restart_target({"path": "ui.control.leaf_share"}) == "Lucy Control"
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
    """A tmux with Lucy's pane (@lucy_C, already in Lucy Control's AI column) unless told otherwise: options and titles
    are dicts; display-message on a pane it does not know raises, as tmux does; every call's timeout is recorded.
    option="@lucy_ctl_claude" with Luke's title and --launch CC models Luke's pane (control.send_request)."""
    def __init__(self, pane="%9", title=None, dead="0", command="Python",
                 start="/usr/bin/python3 /repo/src/lucytop/lucy/panes.py --launch C", screen="╭─\n│ > \n╰─\n  ? for shortcuts",
                 enter_fails=False, option="@lucy_C"):
        self.options = {option: pane} if pane else {}
        self.titles = {pane: lucy_config.get("claude.lucy.title") if title is None else title} if pane else {}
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
            if target == "main:Control":
                return args[-1].replace("#{pane_id}", "%1")
            if target not in self.titles:
                raise RuntimeError("tmux display-message: can't find pane")
            fmt = args[-1]   # answers whichever of these fields the format asks for, in its order
            fields = {"#{pane_dead}": self.state["dead"], "#{pane_current_command}": self.state["command"],
                      "#{pane_start_command}": self.state["start"], "#{@lucy_title}": self.titles[target],
                      "#{window_name}": "Control"}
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


import lucytop.plane.actions as lucy_actions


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


def pick(c, match=lambda a: True, group=None):
    c.sel = next(i for i, (g, a) in enumerate(c.items()) if (group is None or g == group) and match(a))


def draft_action(d):
    with lucy_store.connect() as db:
        return next(a for a in lucy_actions.listing(db, states=None) if a.kind == "draft" and a.payload.get("draft") == d.id)


def row_of(c, needle, height=40, width=160):
    return next((t, s) for t, s in c.render(height, width) if needle in t)


def segs(style):
    return style if isinstance(style, list) else [(None, style)]


def test_decisions_rows_icons_risk_markers(monkeypatch):
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    with lucy_store.connect() as db:
        lucy_actions.propose(db, "tool", "read_file /x", "spends", "task:log_summary", {"tool": "read_file", "args": {"path": "/x"}, "run": "r1"})
        lucy_actions.propose(db, "command", "rm -rf /tmp/x", "deletes", "task:log_summary", {"tool": "shell", "args": {"cmd": "rm -rf /tmp/x"}}, ttl=90)
        lucy_actions.record_decided(db, "tool", "native Bash ls", "safe", "lucy", {"tool": "Bash"}, "lucy-prompt", True)
        lucy_actions.record_decided(db, "tool", "native Bash false", "safe", "lucy", {"tool": "Bash"}, "lucy-prompt", False)
        gone = lucy_actions.propose(db, "optimizer", "recipe v3", "safe", "optimizer", {"version": 3})
        lucy_actions.reject(db, gone, "control")
    c = meta_pane()
    text = shown(c, 40, 160)
    assert text.splitlines()[0].startswith("Lucy Control · Command & Decisions")
    assert text.index("Open") < text.index("Recent")
    assert text.splitlines()[-1].startswith("↑↓ item · Enter detail ($EDITOR) · a approve · x reject")
    t, s = row_of(c, "say more")
    assert "● ✎ draft" in t and "prompt lazy_agent: say more" in t and "  safe  " in t
    assert ("●", "new") in segs(s) and ("safe", "green") in segs(s)
    t, s = row_of(c, "read_file /x")
    assert "⚙ tool" in t and ("spends", "yellow") in segs(s)
    t, s = row_of(c, "rm -rf")
    assert "▶ command" in t and ("deletes", "red") in segs(s)
    soon = next(p for p, st in segs(s) if p.startswith("◷ "))
    assert t.rstrip().endswith(soon) and ("◷", "yellow") == (soon[0], dict(segs(s))[soon])
    t, s = row_of(c, "native Bash ls")
    assert t.lstrip("▶ ").startswith("✓ ⚙ tool") and "done" in t and ("✓", "green") in segs(s)
    t, s = row_of(c, "native Bash false")
    assert "✗ ⚙ tool" in t and "failed" in t and ("✗", "red") in segs(s)
    t, s = row_of(c, "recipe v3")
    assert "✗ ◆ optimizer" in t and "rejected" in t
    # A row the cursor has rested on is no longer new.
    pick(c, lambda a: a.kind == "draft")
    c.render(40, 160)
    pick(c, lambda a: a.kind == "tool")
    t, s = row_of(c, "say more")
    assert "●" not in t
    # ASCII icons when chosen, or when the terminal cannot draw the glyphs.
    lucy_settings.set_value("lucytop.yaml:ui.ascii_icons", True)
    assert "D draft" in row_of(c, "say more")[0] and "> command" in row_of(c, "rm -rf")[0]
    lucy_settings.set_value("lucytop.yaml:ui.ascii_icons", False)
    assert "✎ draft" in row_of(c, "say more")[0]
    monkeypatch.setattr(ctl.locale, "getpreferredencoding", lambda *a: "US-ASCII")
    assert "T tool" in row_of(c, "read_file /x")[0]


def test_meta_recent_keeps_last_ten():
    with lucy_store.connect() as db:
        for i in range(12):
            lucy_actions.record_decided(db, "tool", f"call {i}", "safe", "lucy", {"n": i}, "lucy-prompt", True)
    c = meta_pane()
    assert len([1 for g, a in c.items() if g == "recent"]) == 10


def test_meta_lines_groups():
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    old = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nOLD.", "drop me")
    lucy_drafts.reject(old.id)
    c = meta_pane()
    rows = ctl.meta_lines(c.data, 140, 0)
    assert [r[0] for r in rows if r[2] is None] == ["Open", "Recent"]
    assert rows[1][2] == 0 and "say more" in rows[1][0] and "drop me" in rows[3][0] and "rejected" in rows[3][0]
    empty = ctl.meta_lines({"open": [], "recent": [], "stale": {}}, 80)
    assert [(r[0].strip() != "", r[1]) for r in empty] == [(True, "head"), (True, "dim"), (True, "head"), (True, "dim")]


def test_meta_refreshes_on_draft_events():
    now = [100.0]
    c = meta_pane(clock=lambda: now[0])
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nNEW.", "new one")
    assert ticks_until(c, lambda: [a.payload.get("draft") for g, a in c.items() if g == "open"] == [d.id])   # from the bus, no clock


def test_apply_confirms_then_applies():
    import lucytop.lucy.mcp as lucy_mcp
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    c = meta_pane()
    c.key("a")
    assert lucy_mcp.CONFIRMING.search(c.confirm[0])
    c.key("y"); c.tick(); c.tick()
    assert c.message == (f"Applied draft {d.id}: prompt lazy_agent", False) and lucy_drafts.list_drafts() == []


def test_apply_refusal_shown():
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    c = meta_pane()
    lucy_settings.set_prompt("lazy_agent", base_text()+"\nMINE.")   # after the list was read
    c.key("a"); c.key("y"); c.tick(); c.tick()
    assert c.message == (lucy_drafts.CHANGED, True)
    assert lucy_config.prompt_layers("lazy_agent")["yours"] == base_text()+"\nMINE."   # your edit wins
    assert [x.id for x in lucy_drafts.list_drafts()] == [d.id]


def test_decisions_approve_confirms_exact_action(monkeypatch):
    import lucytop.lucy.mcp as lucy_mcp
    doors, real = [], lucy_actions.decide
    monkeypatch.setattr(lucy_actions, "decide", lambda db, id, verb, by: doors.append((id, verb, by)) or real(db, id, verb, by))
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    a = draft_action(d)
    c = meta_pane()
    pick(c, lambda x: x.id == a.id)
    c.key("a")
    assert c.confirm[0].startswith(f"⚠ Approve #{a.id} ✎ draft: prompt lazy_agent: say more (safe, h:{a.args_hash[:8]})?")
    assert lucy_mcp.CONFIRMING.search(c.confirm[0]) and c.confirm[0] in shown(c)
    c.key("n")
    assert c.message == ("cancelled", False) and doors == [] and lucy_config.prompt_layers("lazy_agent")["yours"] is None
    c.key("a"); c.key("y"); c.tick(); c.tick(); c.tick()
    assert doors == [(a.id, "approve", "control")]
    assert c.message == (f"Applied draft {d.id}: prompt lazy_agent", False)
    assert lucy_config.prompt_layers("lazy_agent")["yours"] == base_text()+"\nMORE."
    with lucy_store.connect() as db:
        assert lucy_actions.get(db, a.id).state == "done" and lucy_actions.get(db, a.id).decided_by == "control"
    assert not [x for g, x in c.items() if g == "open"] and any(x.id == a.id for g, x in c.items() if g == "recent")
    # x rejects, after its own confirmation that repeats the action.
    other = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nLESS.", "say less")
    b = draft_action(other)
    c.need = True; c.tick(); c.tick()
    pick(c, lambda x: x.id == b.id)
    c.key("x")
    assert c.confirm[0].startswith(f"⚠ Reject #{b.id} ✎ draft: prompt lazy_agent: say less") and lucy_mcp.CONFIRMING.search(c.confirm[0])
    c.key("y"); c.tick(); c.tick()
    assert doors[-1] == (b.id, "reject", "control") and lucy_drafts.list_drafts() == []
    # A closed row is not decided again.
    pick(c, lambda x: x.id == a.id)
    c.key("a")
    assert c.confirm is None and "done" in c.message[0]
    # A long title keeps the confirmation one bounded line.
    with lucy_store.connect() as db:
        lucy_actions.propose(db, "tool", "w"*300, "spends", "task:x", {"tool": "read_file", "args": {}})
    c.need = True; c.tick(); c.tick()
    pick(c, lambda x: x.title.startswith("www"))
    c.key("a")
    assert len(c.confirm[0]) < 200 and c.confirm[0].endswith("?  Y yes · any other key cancels")


def test_decisions_stale_cannot_approve():
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    lucy_settings.set_prompt("lazy_agent", base_text()+"\nMINE.")   # the target moved since the draft
    a = draft_action(d)
    c = meta_pane()
    t, s = row_of(c, "say more")
    assert "⊘" in t and "stale" in t and ("⊘", "grey") in segs(s)
    pick(c, lambda x: x.id == a.id)
    c.key("a")
    assert c.confirm is None and c.message == (f"⊘ stale: {lucy_drafts.CHANGED}", True)
    assert lucy_config.prompt_layers("lazy_agent")["yours"] == base_text()+"\nMINE."
    # It moves after the list was read: the door refuses, the row turns stale, nothing applied.
    e = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nNEWER.", "say newer")
    b = draft_action(e)
    c.need = True; c.tick(); c.tick()
    pick(c, lambda x: x.id == b.id)
    lucy_settings.set_prompt("lazy_agent", base_text()+"\nMINE AGAIN.")
    c.key("a"); c.key("y"); c.tick(); c.tick()
    assert c.message == (lucy_drafts.CHANGED, True)
    with lucy_store.connect() as db:
        assert lucy_actions.get(db, b.id).state == "stale"
    assert lucy_config.prompt_layers("lazy_agent")["yours"] == base_text()+"\nMINE AGAIN."


def test_question_key_types_into_lucy_without_enter():
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    a = draft_action(d)
    tmux = LucyTmux()
    c = meta_pane(tmux)
    pick(c, lambda x: x.id == a.id)
    c.key("?"); c.tick()
    assert tmux.sends() == [("send-keys", "-t", "%9", "-l", f"about decision #{a.id}: ")]   # no Enter
    assert ("select-pane", "-t", "%9") in tmux.calls                 # Lucy, in Lucy Control's AI column, has the focus
    assert c.message == ("typed into Lucy (no Enter): finish the question there", False)
    title = tmux.calls.index(next(x for x in tmux.calls if x[0] == "display-message"))
    assert title < tmux.calls.index(tmux.sends()[0])
    assert all(t is not None for t in tmux.timeouts)   # every tmux call bounded (ui.marks_timeout / collector.call_timeout)
    c.key("n"); c.tick()   # the old key, an alias for one release
    assert len(tmux.sends()) == 2 and tmux.sends()[1][-1] == f"about decision #{a.id}: "
    assert ctl.HINTS["meta"] == "↑↓ item · Enter detail in leaf · a approve · x reject · e edit draft · ? ask Lucy · q back"
    # Nothing to ask about: nothing typed.
    empty = meta_pane(LucyTmux())
    with lucy_store.connect() as db:
        assert lucy_actions.listing(db, states=None)
    empty.data = {"open": [], "recent": [], "stale": {}, "event": None}
    empty.key("?"); empty.tick()
    assert empty.tmux.sends() == [] and "no decision" in empty.message[0]


def test_request_only_to_titled_lucy_pane():
    """? asks Lucy (plan 36 T10): never another pane under her option, never Luke's (CC) pane."""
    lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    for tmux in (LucyTmux(title="Luke · advises"), LucyTmux(pane=None), LucyTmux(), LucyTmux(option="@lucy_ctl_claude")):
        if tmux.options.get("@lucy_C") and tmux.titles.get("%9") == lucy_config.get("claude.lucy.title"):
            tmux.titles.clear()   # an option naming a pane that is gone
        c = meta_pane(tmux)
        c.key("?"); c.tick()
        assert tmux.sends() == [] and c.heals == []
        assert c.message[1] and ("not open" in c.message[0] or "not sent" in c.message[0])


def test_request_refuses_dead_or_shell_pane():
    lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    tmux = LucyTmux(dead="1")   # remain-on-exit keeps a dead pane's title
    c = meta_pane(tmux)
    c.key("?"); c.tick()
    assert tmux.sends() == [] and c.message == ("Lucy is not open — reattach LucyTop to reopen her", True)
    for command in ("claude", "Python", "python3.13"):   # Claude Code itself, or its launcher
        tmux = LucyTmux(command=command)
        c = meta_pane(tmux)
        c.key("?"); c.tick()
        assert len(tmux.sends()) == 1, command


def test_request_to_a_live_pane_without_claude_does_not_promise_a_reopen():
    lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    for tmux in (LucyTmux(command="zsh", start="/bin/zsh -c 'exec /bin/zsh -l'"), LucyTmux(command="zsh"), LucyTmux(start="/bin/zsh -l")):
        c = meta_pane(tmux)
        c.key("?"); c.tick()
        assert tmux.sends() == [] and c.heals == [] and c.message == ("Claude Code is not running in Lucy's pane", True)


def test_request_refused_while_lucy_asks_a_question():
    lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    for screen in ("Do you want to make this edit to lucy_runbook.md?\n❯ 1. Yes\n  2. No", "Pick one\n❯ 1. propose\n  2. skip"):
        tmux = LucyTmux(screen="history\n"*40+screen+"\n\n")
        c = meta_pane(tmux)
        c.key("?"); c.tick()
        assert tmux.sends() == [] and c.heals == []
        assert c.message == ("Lucy is waiting for an answer — answer it there first", True)
        capture = next(a for a in tmux.calls if a[0] == "capture-pane")
        assert capture[capture.index("-t")+1] == "%9"
    tmux = LucyTmux(screen="Do you want to make this edit?\n"+"done\n"*30+"> ")   # scrolled far above: no question
    c = meta_pane(tmux)
    c.key("?"); c.tick()
    assert len(tmux.sends()) == 1


def test_enter_not_sent_is_not_retyped():
    """Control never sends Enter: the question is left in Lucy's input for the owner to finish and send."""
    lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    tmux = LucyTmux(enter_fails=True)
    c = meta_pane(tmux)
    c.key("?"); c.tick()
    assert [a[3] for a in tmux.sends()] == ["-l"] and not any(a[-1] == "Enter" for a in tmux.sends())
    assert not c.message[1]


@pytest.mark.parametrize("start", ["/usr/bin/python3 /repo/lucy_panes.py --launch CC",                 # before the src move (shim)
                                   "/usr/bin/python3 /repo/src/lucytop/lucy/panes.py --launch CC"])  # after it
def test_meta_types_into_cc_started_from_old_or_new_path(start):
    """control.send_request still types into the CC pane (Luke), the old path's checks; Control's ? no longer uses it."""
    def LucyTmux(start, **kw):
        return globals()["LucyTmux"](start=start, title="Luke · advises", option="@lucy_ctl_claude", **kw)
    tmux = LucyTmux(start=start)
    assert ctl.send_request(tmux, "about decision #3: ") == "typed"
    assert tmux.sends() == [("send-keys", "-t", "%9", "-l", "about decision #3: ")]
    with pytest.raises(ctl.NotClaude):
        ctl.send_request(LucyTmux(start.replace("CC", "C")), "x")


def test_request_typing_timeout_is_not_retyped():
    class Slow(LucyTmux):
        def __call__(self, *args, timeout=None):
            if args[0] == "send-keys" and "-l" in args:
                self.calls.append(args)
                raise ctl.subprocess.TimeoutExpired("tmux", timeout)
            return super().__call__(*args, timeout=timeout)
    lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    tmux = Slow()
    c = meta_pane(tmux)
    c.key("?"); c.tick()
    assert c.message == ("may have been typed into Lucy — check there before pressing ? again", True)
    assert c.heals == [] and len(tmux.sends()) == 1


def test_decisions_refresh_on_action_events():
    now = [100.0]
    c = meta_pane(clock=lambda: now[0])
    assert c.items() == []
    with lucy_store.connect() as db:
        i = lucy_actions.propose(db, "tool", "read_file /y", "spends", "task:x", {"tool": "read_file", "args": {"path": "/y"}})
    assert ticks_until(c, lambda: [a.id for g, a in c.items()] == [i])   # from the bus, no clock


def test_enter_draft_opens_diff_in_leaf(leaf):
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    with lucy_store.connect() as db:
        t = lucy_actions.propose(db, "tool", "read_file /x", "spends", "task:log_summary", {"tool": "read_file", "args": {"path": "/x"}, "run": "log_summary:1:aa"})
        db.execute("INSERT INTO tasks(id,name,state,created,input,output,error) VALUES(?,?,?,?,?,?,?)",
                   ("log_summary:1:aa", "log_summary", "waiting", 1.0, "{}", '{"summary": "half done"}', None))
        db.commit()
    c = meta_pane(leaf=True)
    pick(c, lambda a: a.kind == "draft")
    c.key("\n"); c.tick()
    c.run_leaf_job(Screen())
    run, = leaf.runs()
    assert run["mode"] == 0o400
    assert "say more" in run["text"] and run["text"].count("```diff") == 1 and "+MORE." in run["text"]
    last = base_text().splitlines()[-1]   # a last line with no newline keeps its own row in the diff
    assert f"\n-{last}\n\\ No newline at end of file\n+{last}\n+MORE.\n\\ No newline at end of file\n" in run["text"]
    assert not os.path.exists(run["argv"][-1])
    assert lucy_drafts.load(d.id).text == d.text
    # A tool request: its payload, then the run's last output.
    pick(c, lambda a: a.id == t)
    c.key("\n"); c.tick()
    c.run_leaf_job(Screen())
    text = leaf.runs()[1]["text"]
    assert '"path": "/x"' in text and "log_summary:1:aa" in text and "waiting" in text and "half done" in text


def test_edit_draft_revalidates(leaf):
    d = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    leaf.plan(writes=["no placeholders here"])
    c = meta_pane(leaf=True)
    pick(c, lambda a: a.kind == "draft")
    c.key("e"); c.tick()
    c.run_leaf_job(Screen())
    path = leaf.runs()[0]["argv"][-1]
    assert leaf.runs()[0]["text"] == d.text and leaf.runs()[0]["mode"] == 0o600
    assert c.message[1] and "placeholders" in c.message[0] and f"unsaved copy kept in {path}" in c.message[0]
    assert lucy_drafts.load(d.id).text == d.text
    leaf.plan(writes=[base_text()+"\nREVISED."])
    c.key("e"); c.tick()
    c.run_leaf_job(Screen())
    again = lucy_drafts.load(d.id)
    assert again.text == base_text()+"\nREVISED." and again.base_hash == d.base_hash and again.why == d.why
    assert not c.message[1] and d.id in c.message[0]
    # e on another kind says what it edits.
    with lucy_store.connect() as db:
        lucy_actions.propose(db, "tool", "read_file /x", "spends", "task:x", {"tool": "read_file", "args": {}})
    c.need = True; c.tick(); c.tick()
    pick(c, lambda a: a.kind == "tool")
    c.key("e")
    assert c.leaf_job is None and "e edits a draft" in c.message[0]


def test_selection_follows_the_draft_not_the_row():
    a = lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nAAA.", "first idea")
    first = draft_action(a)
    c = meta_pane()
    pick(c, lambda x: x.id == first.id)
    b = later(1.05, lucy_drafts.create, "prompt", "lazy_agent", base_text()+"\nBBB.", "second idea")
    c.need = True; c.tick(); c.tick()
    assert [x.id for g, x in c.items() if g == "open"][1] == first.id   # B is now first
    assert c.item()[1].id == first.id
    c.key("a")
    assert f"#{first.id} " in c.confirm[0] and "first idea" in c.confirm[0] and "second idea" not in c.confirm[0]
    c.key("y"); c.tick(); c.tick()
    assert c.message[0] == f"Applied draft {a.id}: prompt lazy_agent"


def test_recent_age_counts_from_the_decision():
    with lucy_store.connect() as db:
        i = lucy_actions.record_decided(db, "tool", "old one", "safe", "lucy", {}, "lucy-prompt", True)
        db.execute("UPDATE actions SET created=?, decided_at=? WHERE id=?", (1000.0, 1000.0+7200, i))
        db.commit()
    c = meta_pane()
    rows = ctl.meta_lines(c.data, 140, -1, now=1000.0+7200+120)
    row = next(t for t, s, n in rows if "old one" in t)
    assert row.rstrip().endswith("2m")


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


def later(seconds, fn, *args):
    """fn(*args) with lucy_drafts reading a clock `seconds` ahead (a fake clock in place of a real sleep)."""
    from types import SimpleNamespace
    from unittest.mock import patch
    clock = SimpleNamespace(time=lambda: time.time()+seconds, localtime=time.localtime, strftime=time.strftime)
    with patch.object(lucy_drafts, "time", clock):
        return fn(*args)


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


# ---- Task 10: Running rows (task runner, tasks, pause) and the AI view in Services & Tasks
import lucytop.plane.pause as lucy_pause
import lucytop.plane.tasks as lucy_tasks
import lucytop.llm.gateway as lucy_llm


def running_pane(monkeypatch):
    quiet_bus(monkeypatch)
    monkeypatch.setattr(lucy_llm, "available", lambda provider: (provider == "ollama", "claude CLI not found" if provider == "claude" else "server not running"))
    return services_pane(monkeypatch)


def line_with(c, needle, height=60, width=160):
    return next(t for t, s in c.render(height, width) if needle in t)


def to_row(c, key):
    c.row = c.managed().index(key)


def test_services_rows_task_runner_tasks_pause(monkeypatch):
    calls = []
    real = lucy_settings.set_value
    monkeypatch.setattr(lucy_settings, "set_value", lambda key, value: calls.append((key, value)) or real(key, value))
    c = running_pane(monkeypatch)
    text = "\n".join(t for t, s in c.render(60, 160))
    assert text.index("Install") < text.index("Task runner") < text.index("Pause")
    runner = line_with(c, "Task runner")
    assert "not running" in runner and "no heartbeat" in runner and runner.rstrip().endswith("on")
    names = list(lucy_config.load(lucy_tasks.FILE))
    assert {"log_summary", "optimize"} <= set(names)
    assert c.managed()[len(ctl.MANAGED):c.managed().index("ai")+1] == ("runner", *(f"task:{n}" for n in names), "pause", "ai")
    row = line_with(c, " log_summary ")
    assert "event logs.batch" in row and "last never" in row and "today 0/200 calls" in row and row.rstrip().endswith("on")
    assert "demand optimize" in line_with(c, " optimize ")
    assert "Pause      running" in line_with(c, "Pause")
    # The runner beating: alive with its heartbeat age.
    with lucy_store.connect() as db:
        lucy_store.beat(db, lucy_store.local_host(), 4242, "tasks")
    c.due = 0.0; c.tick(); c.tick()
    runner = line_with(c, "Task runner")
    assert "running" in runner and "not running" not in runner and "heartbeat" in runner and "ago" in runner
    # g on a task queues a run now (trigger demand).
    to_row(c, "task:optimize")
    c.key("g"); c.tick()
    with lucy_store.connect() as db:
        run, = lucy_tasks.runs(db, "optimize")
    assert run["state"] == "queued" and run["input"]["trigger"] == "demand" and "optimize" in c.message[0]
    c.due = 0.0; c.tick(); c.tick()
    assert "last" in line_with(c, " optimize ") and "queued" in line_with(c, " optimize ")
    # g on an event task is refused: its runs come from its events (a demand run would have no input).
    to_row(c, "task:log_summary")
    c.key("g"); c.tick()
    assert "runs on its logs.batch events" in c.message[0] and c.message[1]
    with lucy_store.connect() as db:
        assert lucy_tasks.runs(db, "log_summary") == []
    to_row(c, "task:optimize")
    # o on a task turns it off after a confirmation (its personal override), and on again.
    c.key("o")
    assert c.confirm[0].startswith("⚠ Turn off task optimize?") and lucy_mcp.CONFIRMING.search(c.confirm[0])
    c.key("y"); c.tick()
    assert calls[-1] == ("data/tasks.yaml:optimize.enabled", False) and "optimize" not in lucy_tasks.definitions()
    c.due = 0.0; c.tick(); c.tick()
    assert line_with(c, " optimize ").rstrip().endswith("off")
    c.key("o"); c.key("y"); c.tick()
    assert calls[-1] == ("data/tasks.yaml:optimize.enabled", True)
    # o on the Task runner: tasks.enabled, after a confirmation.
    to_row(c, "runner")
    c.key("o")
    assert c.confirm[0].startswith("⚠ Turn the task runner off?")
    c.key("y"); c.tick()
    assert calls[-1] == ("lucytop.yaml:tasks.enabled", False)
    # o on Pause toggles the global pause (who and since when), at once.
    to_row(c, "pause")
    c.key("o"); c.tick()
    with lucy_store.connect() as db:
        assert lucy_pause.state(db)["by"] == "control"
    c.due = 0.0; c.tick(); c.tick()
    paused = line_with(c, "Pause")
    assert "⏸ PAUSED since" in paused and "by control" in paused
    c.key("o"); c.tick()
    with lucy_store.connect() as db:
        assert lucy_pause.state(db) is None
    # Each new row gets the ▶ marker when selected.
    for key in c.managed():
        to_row(c, key)
        marked = [t for t, s in c.render(60, 160) if t.startswith("▶ ")]
        assert len(marked) == 1, key


def test_ai_view_profiles_providers_and_calls(monkeypatch, leaf):
    with lucy_store.connect() as db, db:
        db.execute("INSERT INTO llm_calls(at,role,provider,model,ms,in_bytes,out_bytes,outcome,task) VALUES(?,?,?,?,?,?,?,?,?)",
                   (time.time()-30, "stateless", "claude", "haiku", 1234.0, 4096, 1024, "ok", None))
    c = running_pane(monkeypatch)
    c.which = ctl.shutil.which   # leaf on PATH (the fixture's fake)
    ai = line_with(c, "AI ")
    profiles = list(lucy_config.get("llm.profiles"))
    assert f"{len(profiles)} profiles" in ai and "providers 1/" in ai
    to_row(c, "ai")
    c.key("\n"); c.tick()
    text = "\n".join(t for t, s in c.render(60, 160))
    assert text.splitlines()[0].startswith("Lucy Control · Services & Tasks · AI")
    assert text.index("Profiles") < text.index("Providers") < text.index("Recent calls")
    for name in profiles:
        assert name in text
    p = lucy_llm.profile("lazy_answer")
    row = line_with(c, "lazy_answer")
    assert f"{p['provider']}/{p['model'] or 'default'}" in row and "claude: claude CLI not found" in row
    assert "claude     unavailable — claude CLI not found" in text and "ollama     available" in text
    assert "claude/haiku" in line_with(c, "1.2s") and "ok" in line_with(c, "1.2s")
    assert text.splitlines()[-1].startswith("↑↓ profile · Enter context preview · = model")
    # = edits the selected profile's model; a bad name is refused with the schema message, nothing saved.
    c.sel = profiles.index("lazy_answer")
    c.key("=")
    assert c.mode == "edit" and c.target["key"] == "lucytop.yaml:llm.profiles.lazy_answer.model"
    c.buf = "-bad model"
    c.key("\n"); c.tick()
    assert c.mode == "edit" and c.err and lucy_config.get("llm.profiles.lazy_answer.model") == p["model"]
    c.buf = "haiku"
    c.key("\n"); c.tick()
    assert c.mode is None and lucy_config.get("llm.profiles.lazy_answer.model") == "haiku"
    # Enter: the profile's context preview in leaf, view only.
    c.key("\n"); c.tick()
    c.run_leaf_job(Screen())
    run, = leaf.runs()
    assert run["mode"] == 0o400 and "Context preview: lazy_answer" in run["text"]
    c.key("q")
    assert not c.aiview and c.render(60, 160)[0][0].rstrip() == "Lucy Control · Services & Tasks"


def test_services_cursor_stays_on_its_row_when_the_list_changes(monkeypatch):
    """The cursor names a row, not a position: tasks added or removed between the draw and o never move it onto Pause."""
    c = running_pane(monkeypatch)
    to_row(c, "task:optimize_sage")
    assert line_with(c, "▶ ").lstrip("▶ ").startswith("optimize_sage")
    # The list shrinks after the draw (a task gone from tasks.yaml): the cursor clamps to an informational row.
    got = c.extra["running"]
    c.extra["running"] = dict(got, tasks=[t for t in got["tasks"] if t["name"] != "optimize_sage"])
    c.key("o"); c.tick()
    with lucy_store.connect() as db:
        assert lucy_pause.state(db) is None
    assert c.confirm is None and c.managed()[c.row] == "ai"
    # The list grows (a new task before it): the cursor stays on the same task, and o asks about that task.
    to_row(c, "task:optimize")
    c.extra["running"] = dict(got, tasks=[dict(got["tasks"][0], name="extra")]+got["tasks"])
    c.key("o")
    assert c.confirm[0].startswith("⚠ Turn off task optimize?")
    c.key("n")
    with lucy_store.connect() as db:
        assert lucy_pause.state(db) is None
    assert not hasattr(ctl, "request_line")


# ---- plan 34 Task 5: the interim Models·GPU row (Track R renders the section later)
import lucytop.models.jobs as lucy_model_jobs
import lucytop.plane.actions as lucy_actions

GB = 1 << 30


def store_models(servers=(), models=(), gpu=(("GPU", 37.0), ("GPU memory in use", "6.00 GiB")), free=(20.0, 4.0)):
    host = lucy_store.local_host()
    with lucy_store.connect() as db:
        lucy_store.write(db, host, "model_servers", lucy_store.Records([(f"Server · {s['id']}", "x") for s in servers], list(servers)), 30, kind="state")
        lucy_store.write(db, host, "model_list", lucy_store.Records([(f"{m['server']} · {m['name']}", "x") for m in models], list(models)), 30, kind="state")
        lucy_store.write(db, host, "gpu", list(gpu), 2)
        lucy_store.write(db, host, "memory", [("Active+wired+zip", "24.0 / 48.0 GiB"), ("Inactive", f"{free[1]:.2f} GiB"),
                                              ("Free RAM", f"{free[0]:.2f} GiB")], 2)


MUP = {"id": "ollama", "kind": "ollama", "base": "http://127.0.0.1:11434", "version": "0.5.1", "up": True, "caps": ["list", "loaded", "load"]}
MDOWN = {"id": "lmstudio", "kind": "openai", "base": "http://127.0.0.1:1234/v1", "version": None, "up": False, "caps": [], "error": "no server"}
LLAMA = {"server": "ollama", "name": "llama3", "size": 4*GB, "quant": "Q4_K_M", "family": "llama", "ctx": 8192, "loaded": True,
         "mem_bytes": 5*GB, "device": "gpu", "keep_alive": None}
QWEN = dict(LLAMA, name="qwen3", loaded=False, mem_bytes=None, device=None)


def test_models_row_states(monkeypatch, settings):
    settings(**{"models.free_mb_min": 4096, "models.light_free_mb_min": 1024})
    store_models([MUP, MDOWN], [LLAMA, QWEN])
    c = running_pane(monkeypatch)
    assert c.managed()[c.managed().index("ai")+1] == "models"
    row = line_with(c, "Models·GPU")
    assert "1/2 servers up" in row and "1 loaded (5.0 GB)" in row and "GPU 37%" in row
    assert "free 24.0 GB" in row and "threshold 4.0 GB" in row and "Enter opens" in row
    store_models([MUP], [LLAMA], free=(2.0, 1.0))      # under the threshold: said so
    c.due = 0.0; c.tick(); c.tick()
    assert "free 3.0 GB < threshold 4.0 GB" in line_with(c, "Models·GPU")
    to_row(c, "models")
    c.key("\n"); c.tick()
    text = "\n".join(t for t, s in c.render(60, 160))
    assert text.splitlines()[0].startswith("Lucy Control · Services & Tasks · Models·GPU")
    assert "ollama" in text and "llama3" in text and "loaded" in text and "GPU memory in use      6.00 GiB" in text
    assert text.splitlines()[-1].startswith("↑↓ server or model · g load · s unload · o start/stop server")
    c.key("q")
    assert not c.modelsview


def test_models_row_no_servers_yet(monkeypatch):
    store_models()
    c = running_pane(monkeypatch)
    row = line_with(c, "Models·GPU")
    assert "no model servers yet" in row and "GPU 37%" in row


def test_row_heavy_key_creates_decision(monkeypatch):
    store_models([dict(MUP, up=False, caps=[], error="no server at x")], [])
    c = running_pane(monkeypatch)
    to_row(c, "models")
    c.key("\n"); c.tick()
    assert c.modelsview and c.models_items()[0][0] == "server"
    c.key("o")
    assert c.confirm[0].startswith("⚠ Start model server ollama?") and lucy_mcp.CONFIRMING.search(c.confirm[0])
    c.key("y"); c.tick()
    with lucy_store.connect() as db:
        (a,) = lucy_actions.listing(db)
    assert a.kind == "command" and a.payload["command"].startswith("nohup ollama serve ") and "#"+str(a.id) in c.message[0]
    # g and s act on a model row only
    c.key("g")
    assert "select a model" in c.message[0]


def test_cli_models_status(monkeypatch, capsys):
    import argparse
    store_models([MUP, MDOWN], [LLAMA])
    assert lucy_model_jobs.run_cli(argparse.Namespace(models="status")) == 0
    out = capsys.readouterr().out
    assert "ollama  up · ollama 0.5.1" in out and "lmstudio  down" in out and "GPU" in out and "load threshold" in out
    assert lucy_model_jobs.run_cli(argparse.Namespace(models="list")) == 0
    out = capsys.readouterr().out
    assert "ollama · llama3" in out and "loaded" in out and "lmstudio" not in out


# ---- Plan 29 Task 13: Librarian, indexer, Mind and Thoughts rows in Services & Tasks; --mind show, --knowledge status
import io
import json as _json
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.recall as lucy_recall

UP = {"up": True, "pid": 4711, "model": "all-MiniLM-L6-v2", "keyword_only": False, "reason": "", "vectors": 1234,
      "first_pass": True, "halted": False, "mind": "running", "queue": [],
      "hypotheses": {"count": 12, "max": 2000, "per_voice": {"lucy": 5, "luke": 7}, "max_per_voice": 1000, "retired": 3}}


def librarian(monkeypatch, status=None):
    """The librarian's socket status (bounded in production) replaced by a fixed answer."""
    monkeypatch.setattr(lucy_librarian, "status", lambda wait=None: dict(status) if status else {"up": False})


def knowledge_pane(monkeypatch, status=None):
    librarian(monkeypatch, status)
    return running_pane(monkeypatch)


def reload(c):
    """A fresh read of the rows: one already in flight (after an action) is swapped in first, then a new one."""
    for _ in range(2):
        c.due = 0.0; c.tick(); c.tick()


def library(docs=(), passes=None, access=()):
    with lucy_library.connect() as kdb:
        with lucy_library.write(kdb):
            for i, source in enumerate(docs):
                kdb.execute("INSERT INTO docs(id, kind, source, ref, title) VALUES(?,?,?,?,?)", (f"{source}:{i}", "manual", source, "r", "t"))
            for name, p in (passes or {}).items():
                lucy_library.set_meta(kdb, f"pass.{name}", _json.dumps(p))
            for folder in access:
                lucy_library.set_meta(kdb, f"access.{folder}", "needed")


def test_librarian_row_states(monkeypatch):
    calls = []
    real = lucy_settings.set_value
    monkeypatch.setattr(lucy_settings, "set_value", lambda key, value: calls.append((key, value)) or real(key, value))
    c = knowledge_pane(monkeypatch)
    keys = c.managed()
    assert keys[keys.index("ai")+1:keys.index("ai")+3] == ("models", "librarian") and keys[-2:] == ("mind", "thoughts")
    row = line_with(c, "Librarian")
    assert "not running" in row and "no heartbeat" in row and row.rstrip().endswith("on")
    # Running: heartbeat, model, vectors, awake, queue; ▶ on its row.
    with lucy_store.connect() as db:
        lucy_store.beat(db, lucy_store.local_host(), 4711, "librarian")
    monkeypatch.setattr(lucy_librarian, "status", lambda wait=None: dict(UP))
    reload(c)
    row = line_with(c, "Librarian")
    assert "running" in row and "not running" not in row and "heartbeat" in row
    assert "model all-MiniLM-L6-v2" in row and "1234 vectors" in row and "awake" in row and "queue 0" in row
    to_row(c, "librarian")
    assert line_with(c, "▶ ").lstrip("▶ ").startswith("Librarian")
    # Dreaming: the newest dream.state and the step after it.
    with lucy_store.connect() as db:
        lucy_store.publish(db, "dream.state", "librarian", {"state": "dreaming"})
        lucy_store.publish(db, "dream.step", "librarian", {"name": "coalesce", "result": "queued 3"})
    reload(c)
    assert "dreaming: coalesce" in line_with(c, "Librarian")
    with lucy_store.connect() as db:
        lucy_store.publish(db, "dream.state", "librarian", {"state": "waiting", "why": "cpu busy"})
    reload(c)
    assert "waiting for idle" in line_with(c, "Librarian")
    # Indexing: the queue and the newest knowledge.progress of the indexer in hand.
    monkeypatch.setattr(lucy_librarian, "status", lambda wait=None: dict(UP, queue=["manuals", "apps"]))
    with lucy_store.connect() as db:
        lucy_store.publish(db, "knowledge.progress", "librarian", {"indexer": "manuals", "done": 120, "total": 300})
    reload(c)
    row = line_with(c, "Librarian")
    assert "queue 2" in row and "indexing manuals 120/300" in row
    # Paused by F12.
    monkeypatch.setattr(lucy_librarian, "status", lambda wait=None: dict(UP, halted=True, queue=["apps"]))
    reload(c)
    assert "paused" in line_with(c, "Librarian")
    # o: knowledge.enabled through the settings path, after a ⚠ confirmation.
    c.key("o")
    assert c.confirm[0].startswith("⚠ Turn the librarian off?") and lucy_mcp.CONFIRMING.search(c.confirm[0])
    c.key("y"); c.tick()
    assert calls[-1] == ("lucytop.yaml:knowledge.enabled", False) and "restart the collector" in c.message[0]
    reload(c)
    assert line_with(c, "Librarian").rstrip().endswith("off")
    c.key("o"); c.key("n")
    assert calls[-1] == ("lucytop.yaml:knowledge.enabled", False) and c.message[0] == "cancelled"
    # A failed read stays on its own row.
    monkeypatch.setattr(ctl, "knowledge_row", lambda: (_ for _ in ()).throw(OSError("disk gone")))
    reload(c)
    assert "unavailable: disk gone" in line_with(c, "Librarian")


def test_librarian_row_keyword_only_reason(monkeypatch):
    c = knowledge_pane(monkeypatch, dict(UP, model=None, keyword_only=True, reason="model files missing", vectors=0))
    row = line_with(c, "Librarian")
    assert "keyword only: model files missing" in row and "model all-MiniLM" not in row


def test_access_needed_shown(monkeypatch):
    library(access=("Documents", "Desktop"))
    c = knowledge_pane(monkeypatch, UP)
    lines = [t for t, s in c.render(80, 200)]
    text = "\n".join(lines)
    at = text.index("Librarian")
    line = next(l for l in lines if "Librarian" in l)          # one line per row: the folders on the Librarian row
    assert "needs access: " in line and "Desktop" in line and "Documents" in line and "Librarian" in line
    assert not any("needs access to" in l for l in lines)       # how to grant them: the leaf (Enter, --knowledge status)
    # The Librarian row is one line: selecting it marks only it.
    to_row(c, "librarian")
    marked = [t for t, s in c.render(80, 200) if t.startswith("▶ ")]
    assert len(marked) == 1 and "Librarian" in marked[0]


def test_indexer_rows_run_now(monkeypatch):
    now = time.time()
    library(docs=("manuals", "manuals", "apps"),
            passes={"manuals": {"at": now-120, "seen": 2, "changed": 1, "removed": 0, "errors": 1},
                    "apps": {"at": now-30, "seen": 1, "changed": 0, "removed": 0, "errors": 0}})
    c = knowledge_pane(monkeypatch, UP)
    keys = c.managed()
    names = [k[6:] for k in keys if k.startswith("index:")]
    assert names == list(lucy_librarian.ORDER)
    row = line_with(c, " manuals ")
    assert "2 docs" in row and "last 2m ago" in row and "1 error" in row
    assert "1 doc ·" in line_with(c, " apps ") and "0 errors" in line_with(c, " apps ")
    assert "not run yet" in line_with(c, " filemap ")
    # g on an indexer: knowledge.reindex {name}; g on the Librarian: every indexer.
    to_row(c, "index:manuals")
    c.key("g"); c.tick()
    to_row(c, "librarian")
    c.key("g"); c.tick()
    with lucy_store.connect() as db:
        got = [_json.loads(r[0]) for r in db.execute("SELECT payload FROM events WHERE topic='knowledge.reindex' ORDER BY id")]
    assert got == [{"name": "manuals"}, {"name": None}] and "every indexer" in c.message[0]
    # Not running: g says so and asks nothing.
    monkeypatch.setattr(lucy_librarian, "status", lambda wait=None: {"up": False})
    reload(c)
    to_row(c, "index:apps")
    c.key("g"); c.tick()
    assert "not running" in c.message[0]
    with lucy_store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM events WHERE topic='knowledge.reindex'").fetchone()[0] == 2


def mind_file(now):
    m = lucy_mind.Mind(clock=lambda: now)
    try:
        for i in range(3):
            m.node(f"n{i}", "entity", f"thing {i}", now=now)
        m.edge("n0", "n1", "runs", "collector", now=now)
        m.edge("n1", "n2", "mentions", "lucy", now=now, confidence=.6, created_by="lucy", status="hypothesis")
        m.db.executemany("INSERT INTO activation(voice,node,a,t,tag) VALUES(?,?,?,?,NULL)",
                         [("lucy", "n0", .9, now), ("lucy", "n1", .5, now), ("luke", "n2", .7, now)])
    finally:
        m.close()


def test_mind_row_counts(monkeypatch, leaf):
    now = time.time()
    mind_file(now)
    with lucy_store.connect() as db:
        lucy_store.publish(db, "mind.monologue", "lucy-claude", {"voice": "lucy", "text": "checking the disk"})
        lucy_store.publish(db, "mind.monologue", "lucy-claude", {"voice": "luke", "text": "plan: clean caches"})
        lucy_store.publish(db, "focus.lucy", "lucy-claude", {"voice": "lucy", "task": "t1", "text": "step 1"})
    c = knowledge_pane(monkeypatch)   # librarian down: the hypotheses come from the mind file itself
    c.which = ctl.shutil.which
    row = line_with(c, "Mind ")
    assert "3 nodes" in row and "2 edges" in row and "held lucy 2, luke 1" in row and "2 notes today" in row
    assert "hypotheses 1/2000" in row
    # With the librarian up, its status's hypotheses value (design 32 §16: the count against the cap).
    monkeypatch.setattr(lucy_librarian, "status", lambda wait=None: dict(UP))
    reload(c)
    assert "hypotheses 12/2000" in line_with(c, "Mind ")
    # Enter: --mind show in leaf, view only.
    to_row(c, "mind")
    c.key("\n"); c.tick()
    c.run_leaf_job(Screen())
    run, = leaf.runs()
    assert run["mode"] == 0o400 and "thing 0" in run["text"] and "lucy" in run["text"] and "luke" in run["text"]


def test_mind_row_without_mind_file(monkeypatch):
    c = knowledge_pane(monkeypatch)
    assert "not started yet" in line_with(c, "Mind ")
    assert not lucy_mind.path().exists()   # never created just to show it


def test_thoughts_row_opens_the_stream(monkeypatch, leaf):
    seen, real = [], ctl.subprocess.run

    def fake_run(argv, **kw):
        if "--thoughts" not in argv:
            return real(argv, **kw)   # the fake leaf
        seen.append((argv, kw))
        return ctl.subprocess.CompletedProcess(argv, 0, "12:00:01 · lucy · disk is_a full · note\n", "")
    c = knowledge_pane(monkeypatch)
    c.which = ctl.shutil.which
    monkeypatch.setattr(ctl.subprocess, "run", fake_run)
    to_row(c, "thoughts")
    assert "Enter" not in line_with(c, "Thoughts")             # one line per row, no key hints in it
    c.key("\n"); c.tick()
    c.run_leaf_job(Screen())
    (argv, kw), = seen
    assert argv[-3:] == ["--thoughts", "--since", "24h"] and kw["timeout"] and kw["stdin"] == ctl.subprocess.DEVNULL
    run, = leaf.runs()
    assert run["mode"] == 0o400 and "disk is_a full" in run["text"]
    # A failing run: its last error line said plainly (masked), no leaf.
    monkeypatch.setattr(ctl.subprocess, "run", lambda argv, **kw: ctl.subprocess.CompletedProcess(
        argv, 1, "", "store is locked") if "--thoughts" in argv else real(argv, **kw))
    c.key("\n"); c.tick()
    assert c.leaf_job is None and "thoughts: store is locked" in c.message[0]


def test_cli_mind_show_and_status(monkeypatch):
    # --mind is parsed beside --knowledge.
    import argparse
    parser = argparse.ArgumentParser()
    lucy_recall.add_flags(parser)
    args = parser.parse_args(["--mind", "show", "lucy"])
    assert lucy_recall.wanted(args) and args.mind == ["show", "lucy"]
    # No mind yet: says so, creates nothing.
    out = io.StringIO()
    assert lucy_mind.run_cli(["show"], out) == 0 and "not started yet" in out.getvalue() and not lucy_mind.path().exists()
    now = time.time()
    mind_file(now)
    with lucy_store.connect() as db:
        lucy_store.publish(db, "mind.monologue", "lucy-claude", {"voice": "lucy", "text": "checking the disk"})
    out = io.StringIO()
    assert lucy_recall.run_cli(args, out) == 0
    text = out.getvalue()
    assert "3 nodes" in text and "2 edges" in text and "hypotheses 1 of 2000" in text and "monologue 1 today" in text
    assert "lucy · working set 2 of 40" in text and "thing 0" in text and "luke · working set" not in text
    out = io.StringIO()
    assert lucy_mind.run_cli(["show"], out) == 0 and "luke" in out.getvalue() and "thing 2" in out.getvalue()
    out = io.StringIO()
    assert lucy_mind.run_cli(["show", "bob"], out) == 2
    # --knowledge status: the same dream state and queue the Librarian row shows.
    monkeypatch.setattr(lucy_librarian, "status", lambda wait=None: dict(UP, queue=["apps"]))
    with lucy_store.connect() as db:
        lucy_store.publish(db, "dream.state", "librarian", {"state": "waiting", "why": "owner active"})
    library(access=("Documents",))
    out = io.StringIO()
    assert lucy_librarian.run_cli(["status"], out) == 0
    text = out.getvalue()
    assert "dreaming: waiting for idle" in text and "queue: apps" in text and "needs access to Documents" in text


@pytest.mark.parametrize("find,shows,hides", [
    ("collector.floor_seconds", ["300 s", "10–86400", "Cadence"], []),
    ("lazy_route.yaml:continuation", ["(Enter shows it)"], ["^(yes"]),
    ("connections.yaml:groups", ["a list of"], ["[\"Wi-Fi\""]),
])
def test_settings_rows_say_unit_range_and_keep_regex_and_json_behind_enter(find, shows, hides):
    """B29: one line per row, cut to the width: the unit and range (schema min/max) and description; a regex or JSON
    value is a phrase, its whole text is on Enter (setting_detail)."""
    entries = lucy_settings.entries()
    rows = [r for r in ctl.settings_lines(entries, 400, "") if f" {find.rpartition(':')[2]} " in r]
    entry = next(e for e in entries if e["key"].endswith(find))
    assert rows and all(s in rows[0] for s in shows) and not any(h in rows[0] for h in hides)
    assert all(len(r) <= 60 for r in ctl.settings_lines(entries, 60, ""))
    assert hides == [] or any(h in ctl.setting_detail(entry, "") for h in ("^(yes", "Wi-Fi"))
