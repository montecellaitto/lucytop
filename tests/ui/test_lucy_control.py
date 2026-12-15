import os
import threading
import time
from concurrent.futures import Future

import pytest

import lucytop.core.config as lucy_config
import lucytop.ui.control as ctl
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.service as lucy_service
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.store as lucy_store
from tests.ui.helpers import FakeTmux, Screen, drive_view, settled  # noqa: F401

FLOOR = "lucytop.yaml:collector.floor_seconds"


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


def test_settings_lines():
    """Default and yours; a locked row (🔒, "locked" on the first only); [restart] on a restart setting only."""
    entries = lucy_settings.entries()
    rows = ctl.settings_lines(entries, 200, "paths.data_dir", 0)
    assert "🔒" in rows[0] and "locked" in rows[0]
    other = ctl.settings_lines(entries, 200, "paths.", 1)
    assert "🔒" in other[0] and "locked" not in other[0]
    restart = lucy_config.get("ui.settings.words")["after_restart"]   # B44: in words, not "[restart]"
    assert restart in ctl.settings_lines(entries, 200, "read_pane_lines")[0]
    assert restart not in ctl.settings_lines(entries, 200, "grid_min")[0]
    narrow = ctl.settings_lines(entries, 42, "connections.yaml:", 0)[0]   # fw3b regression: a narrow selected row keeps its value
    assert len(narrow) <= 42 and " = " in narrow and narrow.rstrip().endswith(restart)
    lucy_settings.set_value(FLOOR, 120)
    rows = ctl.settings_lines(lucy_settings.entries(), 200, "floor_seconds")
    assert len(rows) == 1 and "120" in rows[0] and "default 300" in rows[0]


@pytest.mark.parametrize("entry, target", [
    ({"file": "lucytop.yaml", "path": "intervals.jobs.cpu"}, "the collector"),
    ({"file": "lucytop.yaml", "path": "limits.read_pane_lines"}, "Lucy Claude"),
    ({"file": "data/connections.yaml", "path": "groups"}, "the Connections pane"),
    ({"file": "lucytop.yaml", "path": "limits.log_lines_kept"}, "the Logs pane"),
    ({"path": "ui.control.leaf_share"}, "Lucy Control"),
])
def test_restart_target(entry, target):
    """Which process reads a [restart] setting once at its start (the Settings section's ⚠ restart names it)."""
    assert ctl.restart_target(entry) == target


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
    assert ctl.fenced("diff", "+```x```") == "````diff\n+```x```\n````\n"   # a fence inside the text is escaped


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


def test_restore_refuses_redacted_version():
    with pytest.raises(ValueError, match="redacted"):
        ctl._restore("lazy_agent", {"text": "x [redacted]", "redacted": True})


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


def test_turn_on_off_success_marker(monkeypatch):
    """A successful on clears the collector.off marker; a successful off sets it."""
    import lucytop.plane.service as lucy_service
    lucy_service.set_disabled(True)
    monkeypatch.setattr(lucy_service, "install", lambda *a, **k: "Installed x")
    assert ctl._turn_on() == "Installed x"
    assert not lucy_service.disabled()
    monkeypatch.setattr(lucy_service, "remove", lambda *a, **k: "Removed x")
    assert ctl._turn_off() == "Removed x" and lucy_service.disabled()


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


QUESTION = ("Do you want to make this edit to lucy_runbook.md?\n❯ 1. Yes\n  2. No", "Pick one\n❯ 1. propose\n  2. skip")
NOT_OPEN = "not open"                                                    # the pane named is not Lucy's (or gone)
DEAD = ("Lucy is not open — reattach LucyTop to reopen her", True)
NO_CLAUDE = ("Claude Code is not running in Lucy's pane", True)
WAITING = ("Lucy is waiting for an answer — answer it there first", True)


@pytest.mark.parametrize("kw, expect", [
    (dict(title="Luke · plans"), NOT_OPEN),                            # ? asks Lucy (plan 36 T10), never Luke's pane
    (dict(pane=None), NOT_OPEN),
    (dict(gone=True), NOT_OPEN),                                         # an option naming a pane that is gone
    (dict(option="@lucy_ctl_claude"), NOT_OPEN),
    (dict(dead="1"), DEAD),                                              # remain-on-exit keeps a dead pane's title
    (dict(command="claude"), "sent"), (dict(command="Python"), "sent"),  # Claude Code itself, or its launcher
    (dict(command="python3.13"), "sent"),
    (dict(command="zsh", start="/bin/zsh -c 'exec /bin/zsh -l'"), NO_CLAUDE),
    (dict(command="zsh"), NO_CLAUDE), (dict(start="/bin/zsh -l"), NO_CLAUDE),
    (dict(screen="history\n"*40+QUESTION[0]+"\n\n"), WAITING), (dict(screen="history\n"*40+QUESTION[1]+"\n\n"), WAITING),
    (dict(screen="Do you want to make this edit?\n"+"done\n"*30+"> "), "sent"),   # scrolled far above: no question
])
def test_ask_lucy_pane_checks(kw, expect):
    """The ? safety checks of handoff.type_into(enter=False): only Lucy's titled, live pane running Claude Code, and not
    while she waits on a question; a refused ask types nothing and heals nothing."""
    lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    kw = dict(kw)
    gone = kw.pop("gone", False)
    tmux = LucyTmux(**kw)
    if gone:
        tmux.titles.clear()
    c = meta_pane(tmux)
    c.key("?"); c.tick()
    if expect == "sent":
        assert len(tmux.sends()) == 1
        return
    assert tmux.sends() == []
    if expect == NOT_OPEN:
        assert c.heals == [] and c.message[1] and ("not open" in c.message[0] or "not sent" in c.message[0])
        return
    assert c.message == expect
    if expect != DEAD:
        assert c.heals == []
    if expect == WAITING:
        capture = next(a for a in tmux.calls if a[0] == "capture-pane")
        assert capture[capture.index("-t")+1] == "%9"


def test_enter_not_sent_is_not_retyped():
    """Control never sends Enter: the question is left in Lucy's input for the owner to finish and send."""
    lucy_drafts.create("prompt", "lazy_agent", base_text()+"\nMORE.", "say more")
    tmux = LucyTmux(enter_fails=True)
    c = meta_pane(tmux)
    c.key("?"); c.tick()
    assert [a[3] for a in tmux.sends()] == ["-l"] and not any(a[-1] == "Enter" for a in tmux.sends())
    assert not c.message[1]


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
    # e revises a draft through lucy_drafts.revise, validated as create() is: a refused text leaves the draft as it was.
    with pytest.raises(ValueError, match="placeholders"):
        lucy_drafts.revise(d.id, "no placeholders here")
    assert lucy_drafts.load(d.id).text == d.text


def test_recent_age_counts_from_the_decision():
    with lucy_store.connect() as db:
        i = lucy_actions.record_decided(db, "tool", "old one", "safe", "lucy", {}, "lucy-prompt", True)
        db.execute("UPDATE actions SET created=?, decided_at=? WHERE id=?", (1000.0, 1000.0+7200, i))
        db.commit()
    c = meta_pane()
    rows = ctl.meta_lines(c.data, 140, -1, now=1000.0+7200+120)
    row = next(t for t, s, n in rows if "old one" in t)
    assert row.rstrip().endswith("2m")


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

def services_pane(monkeypatch, status=None):
    monkeypatch.setattr(lucy_access, "status", lambda: status or {"cli": False, "server": False, "hook": False})
    monkeypatch.setattr(lucy_service, "status", lambda **k: {"installed": False, "alive": False})
    return pane("services")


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


def test_data_folder_total(monkeypatch):
    with lucy_store.connect():
        pass
    (lucy_config.data_dir()/"other.txt").write_text("x"*5000)
    got = ctl.store_budget()["data"]
    assert got["total"] >= lucy_store.path().stat().st_size+5000
    assert got["max"] == 3072*1024*1024


def test_compact_runs_vacuum(monkeypatch):
    with lucy_store.connect() as db:
        db.executemany("INSERT INTO events(at,topic,source,payload) VALUES(0,'t','s',?)", [("x"*4000,)]*200)
        db.commit()
        db.execute("DELETE FROM events")
        db.commit()
    before = lucy_store.path().stat().st_size
    assert "Compacted" in ctl._compact()
    assert lucy_store.path().stat().st_size < before


def test_turn_off_refused_keeps_the_service_on_and_shows_why(monkeypatch):
    import lucytop.plane.service as lucy_service
    refused = "Failed: refusing to change the default collector service from a non-login HOME"
    monkeypatch.setattr(lucy_service, "remove", lambda *a, **k: refused)
    c = pane("services")
    c._finished()(ctl._turn_off(), None)
    assert not lucy_service.disabled()
    assert c.message == (refused, True)


import lucytop.plane.bus as lucy_bus
import lucytop.plane.journal as lucy_journal


def quiet_bus(monkeypatch, status=None):
    monkeypatch.setattr(lucy_bus, "status", lambda wait=None: status or {"up": False, "reason": "no bus server answers on x"})


@pytest.mark.parametrize("line, extra, width, expected", [
    ("journal_line", {"journal": {"enabled": False, "counts": {}, "open": 0, "last": None}}, 100, "Journal    off · no entries in 24 h"),
    ("journal_line", {}, 80, "Journal    checking…"),
    ("bus_line", {"bus": {"up": False, "reason": "no bus server answers on /x/bus.sock"}}, 200,
     "Event bus  down — no bus server answers on /x/bus.sock (subscribers poll the store)"),
    ("bus_line", {}, 80, "Event bus  checking…"),
    ("install_line", {"install": {"installed": False, "version": None, "checkout": "0.2.0 (abc1234)", "behind": False}}, 140,
     "Install    not installed (checkout 0.2.0 (abc1234)) · ./install.sh installs it"),
    ("install_line", {"install": {"installed": True, "version": "0.2.0 (0000000)", "checkout": "0.2.0 (abc1234)", "behind": True}}, 140,
     "Install    installed 0.2.0 (0000000) · checkout 0.2.0 (abc1234) · u upgrades"),
    ("install_line", {"install": {"error": "boom"}}, 80, "Install    unavailable: boom"),
    ("install_line", {}, 80, "Install    checking…"),
])
def test_row_line_texts(line, extra, width, expected):
    """The Running rows' formatters, each with its "checking…" fallback before the first read."""
    kw = {"now": 100.0} if line == "journal_line" else {}
    assert getattr(ctl, line)(extra, width, **kw) == expected


def test_running_checks_on_the_service_cadence(monkeypatch):
    """Running.read: the heartbeat, job ages, the file size and the summary row on every read; launchctl, the store
    budget's COUNT(*) scans and launchctl list only every ui.control.service_seconds, and on the next read after an act."""
    from types import SimpleNamespace
    import lucytop.ui.sections.running as running
    prints, counts, sizes, lists, now = [], [], [], [], [0.0]
    monkeypatch.setattr(lucy_service, "_try", lambda run, cmd: prints.append(cmd) or None)
    monkeypatch.setattr(lucy_access, "status", lambda: {"cli": False, "server": False, "hook": False})
    real_counts, real_size = ctl.store_budget, ctl.store_size
    monkeypatch.setattr(ctl, "store_budget", lambda: counts.append(1) or real_counts())
    monkeypatch.setattr(ctl, "store_size", lambda: sizes.append(1) or real_size())
    monkeypatch.setattr(running.lucy_services, "control_entries", lambda: lists.append(1) or [])
    monkeypatch.setattr(running, "time", SimpleNamespace(monotonic=lambda: now[0], strftime=time.strftime, localtime=time.localtime))
    with lucy_store.connect():
        pass
    sec = running.Running()
    every = float(lucy_config.get("ui.control.refresh_seconds"))
    while now[0] < float(lucy_config.get("ui.control.service_seconds"))-every:
        sec.read()
        now[0] += every
    assert len(sizes) > 5 and len(prints) == 1 and len(counts) == 1 and len(lists) == 1
    now[0] += 2*every
    sec.read()
    assert len(prints) == 2 and len(counts) == 2 and len(lists) == 2
    assert sec.work(lambda: "done")() == "done"   # an act: the next read checks again at once
    sec.read()
    assert len(prints) == 3 and len(counts) == 3 and len(lists) == 3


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
    assert text.splitlines()[-1].startswith("↑↓ server or model · ! load · s unload · o start/stop server")
    c.key("q")
    assert not c.modelsview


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
    # Keyword only: the reason, and no model named.
    monkeypatch.setattr(lucy_librarian, "status", lambda wait=None: dict(UP, model=None, keyword_only=True, reason="model files missing", vectors=0))
    reload(c)
    row = line_with(c, "Librarian")
    assert "keyword only: model files missing" in row and "model all-MiniLM" not in row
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
    import shutil
    import lucytop.knowledge.attention as lucy_attention
    import lucytop.ui.mindwindow as lucy_mindwindow
    monkeypatch.setattr(lucy_mind.time, "time", lambda: now)   # plan 44 T5: the very Attention card the Mind window draws
    card = {v: lucy_mindwindow.attention_card(v, lucy_attention.attention(v, now=now).as_dict(), shutil.get_terminal_size().columns)
            for v in lucy_mind.VOICES}
    out = io.StringIO()
    assert lucy_recall.run_cli(args, out) == 0 and "\n".join(card["lucy"]) in out.getvalue() and card["luke"][0] not in out.getvalue()
    out = io.StringIO()
    assert lucy_mind.run_cli(["show"], out) == 0 and all("\n".join(card[v]) in out.getvalue() for v in lucy_mind.VOICES)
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
