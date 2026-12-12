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
    c = ctl.Control(kind, pool=Inline())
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
    c.key("e")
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
    c.key("e")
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
    c.key("e")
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
    c = ctl.Control("prompts", pool=Inline(), editor=fake_editor("no placeholders here"))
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
    assert not (lucy_config.data_dir()/"prompts"/f"{name}.yaml").exists()


def test_prompt_edit_saves_and_diff_shows_change():
    name = "lazy_agent"
    base = lucy_config.prompt_layers(name)["base"]
    edited = base.replace(base.split("\n")[0], base.split("\n")[0]+" EXTRA SENTENCE.", 1)
    c = ctl.Control("prompts", pool=Inline(), editor=fake_editor(edited))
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
    assert (lucy_config.data_dir()/"prompts"/f"{name}.yaml").exists()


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
    c = ctl.Control("prompts", pool=Inline())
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

    keys = iter([None, None, "/", *"floor_seconds", "\n", "e", *["\x7f"]*5, *"zz", "\n", None, None])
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


# ---- leaf edit pane (prompts)
class FakeTmux:
    """Records tmux calls; split-window makes a live pane; display-message prints empty fields for a pane that is gone."""
    def __init__(self):
        self.calls, self.panes, self.opts, self.n = [], {}, {}, 10

    def __call__(self, *args):
        self.calls.append(args)
        cmd = args[0]
        if cmd == "show-options":
            return self.opts.get(args[-1], "")
        if cmd == "split-window":
            self.n += 1
            pane = f"%{self.n}"
            self.panes[pane] = ""
            return pane
        if cmd == "display-message":
            pane = args[args.index("-t")+1]
            if pane not in self.panes:
                return "\t\t"                        # real tmux: empty fields, exit 0, for a pane that is gone
            return f"{pane}\t0\t"+self.panes[pane]
        if cmd == "set-option":
            if "-p" in args:
                if args[-2] == "@lucy_edit":
                    self.panes[args[args.index("-t")+1]] = args[-1]
            else:
                self.opts[args[-2]] = args[-1]
        return ""

    def named(self, cmd):
        return [c for c in self.calls if c[0] == cmd]


@pytest.fixture(autouse=True)
def outside_tmux(monkeypatch):
    monkeypatch.delenv("TMUX_PANE", raising=False)
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)


def leaf_pane(monkeypatch, kind="prompts"):
    monkeypatch.setenv("TMUX_PANE", "%1")
    tmux, now = FakeTmux(), [100.0]
    c = ctl.Control(kind, pool=Inline(), clock=lambda: now[0], tmux=tmux,
                    which=lambda tool: f"/found/{tool}" if tool == "leaf" else None)
    for _ in range(4):
        c.tick()
    return c, tmux, now


def open_prompt(monkeypatch, name="lazy_agent"):
    c, tmux, now = leaf_pane(monkeypatch)
    c.sel = c.names.index(name)
    c.tick(); c.tick()
    c.key("e")
    c.tick()
    return c, tmux, now


def step(c, now, times=3):
    for _ in range(times):
        now[0] += 1
        c.tick()


def rewrite(path, text):
    before = os.stat(path).st_mtime_ns
    with open(path, "w") as f:
        f.write(text)
    os.utime(path, ns=(before+10**9, before+10**9))


def test_leaf_edit_opens_a_pane_with_the_working_copy(monkeypatch):
    c, tmux, now = open_prompt(monkeypatch)
    assert c.external is None                      # curses is never suspended
    splits = tmux.named("split-window")
    assert len(splits) == 1
    argv = splits[0]
    path = lucy_config.data_dir()/"prompts"/"edit"/"lazy_agent.md"
    assert argv[-5:] == ("/found/leaf", "--watch", "--editor", "nano", str(path))
    assert argv[argv.index("-t")+1] == "%1"
    assert path.read_text() == lucy_config.prompt_layers("lazy_agent")["effective"]
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    assert "Ctrl-E" in c.message[0] and not c.message[1]
    assert any(cl[0] == "set-option" and "remain-on-exit" in cl for cl in tmux.calls)


def test_leaf_edit_only_one_pane_e_again_focuses_it(monkeypatch):
    c, tmux, now = open_prompt(monkeypatch)
    c.key("e")
    c.tick()
    c.key("j")
    c.key("e")
    c.tick()
    assert len(tmux.named("split-window")) == 1
    assert tmux.named("select-pane") and tmux.named("select-pane")[-1][-1] == "%11"
    assert "already open" in c.message[0]


def test_leaf_edit_valid_save_then_close_removes_copy(monkeypatch):
    c, tmux, now = open_prompt(monkeypatch)
    path = c.edit["path"]
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    rewrite(path, base+"\nONE MORE LINE.")
    step(c, now)
    assert c.message == ("saved v1 · lazy_agent", False)
    assert "ONE MORE LINE." in lucy_config.prompt_layers("lazy_agent")["yours"]
    assert len(lucy_settings.prompt_versions("lazy_agent")) == 1
    del tmux.panes["%11"]                            # the user quits leaf
    step(c, now)
    assert c.edit is None and not os.path.exists(path)
    assert "watch" not in c.pending


def test_leaf_edit_invalid_placeholder_is_red_and_copy_kept(monkeypatch):
    c, tmux, now = open_prompt(monkeypatch)
    path = c.edit["path"]
    rewrite(path, "no placeholders here")
    step(c, now)
    assert c.message[1] and "placeholders must stay the same" in c.message[0] and "kept" in c.message[0]
    assert open(path).read() == "no placeholders here"
    assert not (lucy_config.data_dir()/"prompts"/"lazy_agent.yaml").exists()
    del tmux.panes["%11"]
    step(c, now)
    assert c.edit is None and os.path.exists(path)


def test_leaf_watch_is_throttled_and_never_piles_up(monkeypatch):
    c, tmux, now = open_prompt(monkeypatch)
    before = len(tmux.named("display-message"))
    for _ in range(5):
        c.tick()                                     # clock does not move: at most one check
    assert len(tmux.named("display-message")) - before <= 1


def test_leaf_missing_falls_back_to_editor_nano(monkeypatch):
    monkeypatch.setenv("TMUX_PANE", "%1")
    seen = []
    monkeypatch.setattr(ctl.subprocess, "run", lambda argv, **k: seen.append(argv))
    c = ctl.Control("prompts", pool=Inline(), which=lambda tool: None, tmux=FakeTmux())
    for _ in range(4):
        c.tick()
    c.key("e")
    assert c.external is not None
    c.run_external()
    assert seen and seen[0][0] == "nano"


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


# ---- leaf edit pane (config files, Settings file view)
def open_file(monkeypatch, name="lucytop.yaml"):
    c, tmux, now = leaf_pane(monkeypatch, "settings")
    c.key("F")
    c.tick()
    c.sel = c.files().index(name)
    c.key("e")
    c.tick()
    return c, tmux, now


def test_file_view_opens_leaf_on_the_effective_yaml(monkeypatch):
    c, tmux, now = open_file(monkeypatch)
    path = lucy_config.data_dir()/"config_edit"/"lucytop.yaml"
    assert tmux.named("split-window")[0][-1] == str(path)
    assert yaml.safe_load(path.read_text())["intervals"]["jobs"]["cpu"] == 2
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600 and stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    text = "\n".join(t for t, s in c.render(30, 120))
    assert "lucytop.yaml" in text and "data/connections.yaml" in text


def test_file_view_valid_save_shows_saved_version(monkeypatch):
    c, tmux, now = open_file(monkeypatch)
    path = c.edit["path"]
    rewrite(path, path.read_text().replace("cpu: 2", "cpu: 9", 1))
    step(c, now)
    assert c.message[0].startswith("saved v1 · lucytop.yaml") and not c.message[1]
    assert lucy_config.get("intervals.jobs.cpu") == 9


def test_file_view_bad_yaml_is_red_and_copy_kept(monkeypatch):
    c, tmux, now = open_file(monkeypatch)
    path = c.edit["path"]
    rewrite(path, "intervals: [unclosed")
    step(c, now)
    assert c.message[1] and "YAML" in c.message[0] and "kept" in c.message[0]
    del tmux.panes["%11"]
    step(c, now)
    assert path.exists() and overrides() is None


def test_file_view_locked_change_is_red_nothing_written(monkeypatch):
    c, tmux, now = open_file(monkeypatch)
    path = c.edit["path"]
    rewrite(path, path.read_text().replace("tmux_socket:", "tmux_socket: evil #", 1))
    step(c, now)
    assert c.message[1] and "paths.tmux_socket" in c.message[0]
    assert overrides() is None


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
