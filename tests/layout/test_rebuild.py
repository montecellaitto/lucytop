"""Plan 36 T10: the rebuilt Home and Lucy Control layouts on a scratch tmux server (never lucytop-main), the old pane keys
mapped for Lucy's tools, the ⚠ guard across both views, and views that never block."""
import os
import shlex
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import pytest

import lucytop.cli as app
import lucytop.lucy.mcp as lucy_mcp


def fake(tag):
    # exec keeps one process per pane, so its pid is the pane's for the pane's whole life
    return ["sh", "-c", f"exec sleep 600 # {tag}"]


class Server:
    def __init__(self, socket):
        self.socket = socket
        self.main = ["tmux", "-L", socket, "-f", "/dev/null"]

    def __call__(self, *args):
        out = subprocess.run([*self.main, *args], capture_output=True, text=True, timeout=5)
        if out.returncode:
            raise RuntimeError(f"tmux {args[0]}: {out.stderr.strip()}")
        return out.stdout.strip()

    def fmt(self, target, text):
        return self("display-message", "-p", "-t", target, text)

    def opt(self, key):
        return self("show-options", "-qv", "-t", "main", "@lucy_"+key)

    def panes(self, window):
        rows = self("list-panes", "-t", f"main:{window}", "-F", "#{pane_id}\t#{pane_pid}\t#{@lucy_title}\t#{pane_start_command}")
        return {p: (pid, title, start) for p, pid, title, start in (r.split("\t", 3) for r in rows.splitlines())}

    def geometry(self, pane):
        return tuple(int(v) for v in self.fmt(pane, "#{pane_left} #{pane_top} #{pane_width} #{pane_height}").split())


@pytest.fixture
def server(real_tools, monkeypatch):
    real_tools("tmux")
    socket = f"lucytest-rebuild-{uuid.uuid4().hex[:10]}"
    monkeypatch.setenv("LUCYTOP_SOCKET", socket)
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.delenv("TMUX_PANE", raising=False)
    t = Server(socket)
    monkeypatch.setattr(app, "MAIN", t.main)
    commands = {"Home": fake("--home"), "B": fake("--lazy")}
    monkeypatch.setattr(app, "pane_command", lambda key: commands["Home" if key in ("Home", *app.HOME_ALIASES) else key]
                        if key != "C" else app.claude_command()[0])
    monkeypatch.setattr(app.lucy_panes, "claude_argv", lambda which: fake(f"--launch {which}"))
    monkeypatch.setattr(app, "console_command", lambda: fake("--console"))
    monkeypatch.setattr(app, "leaf_start", lambda: fake("leaf"))
    for name in ("start_collector", "start_control", "install_resize_hook"):
        monkeypatch.setattr(app, name, lambda *a, **k: None)
    monkeypatch.setattr(app.lucy_statusline, "refresh_soon", lambda *a, **k: None)
    monkeypatch.setattr(app.shutil, "get_terminal_size", lambda *a: os.terminal_size((200, 50)))
    path = None
    try:
        yield t
    finally:
        try:
            path = t.fmt("main", "#{socket_path}")
        except (RuntimeError, subprocess.SubprocessError):
            pass
        subprocess.run([*t.main, "kill-server"], capture_output=True, timeout=5)
        if path and os.path.basename(path) == socket:
            try:
                os.unlink(path)
            except OSError:
                pass


def attach(t):
    with mock.patch("os.execvp") as execvp:
        app.main_page()
    assert execvp.call_args.args[1][-3:] == ["attach-session", "-t", "main"]
    app.control_page()


@pytest.mark.slow
def test_fresh_layout_home_and_control(server):
    t = server
    attach(t)
    home = t.panes("LucyTop")
    grid, lucy, lazy = t.opt("Home"), t.opt("C"), t.opt("B")
    assert set(home) == {grid, lucy, lazy}
    assert home[grid][1] == app.HOME_TITLE and "--home" in home[grid][2]
    assert "--launch C" in home[lucy][2] and "--lazy" in home[lazy][2]
    gx, gy, gw, gh = t.geometry(grid)
    lx, ly, lw, lh = t.geometry(lucy)
    zx, zy, zw, zh = t.geometry(lazy)
    assert lx > gx + gw and ly == gy and lh >= gh + zh         # the AI column: right, full height
    assert zx == gx and zy > gy + gh - 1 and zw == gw          # Lazy under the grid, the grid's width
    for key in ("T", "Rail", "Logs"):
        assert t.opt(key) == grid
    control = t.panes("Control")
    console, leaf, luke = t.opt("ctl_console"), t.opt("ctl_leaf"), t.opt("ctl_claude")
    assert set(control) == {console, leaf, luke}
    assert control[console][1] == app.CONSOLE_TITLE and "--console" in control[console][2]
    assert "--launch CC" in control[luke][2] and control[luke][1] == app.lucy_panes.CONTROL_NAME
    cx, cy, cw, ch = t.geometry(console)
    fx, fy, fw, fh = t.geometry(leaf)
    kx, ky, kw, kh = t.geometry(luke)
    assert kx > cx + cw and kh >= ch + fh and fx == cx and fy > cy
    for kind in ("settings", "services", "prompts", "meta"):
        assert t.opt("ctl_"+kind) == console
    assert "--column-voice swap" in t("list-keys", "-T", "root", "MouseDown1Border")   # a click on the AI title swaps
    for key in ("F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", str(app.lucy_config.get("ui.pause_key"))):
        assert t("list-keys", "-T", "root", key)


def old_layout(t):
    """Today's layout before the rebuild: Home with Dashboard, Connections, Lucy, Lazy (banner and feed), Rail and Logs;
    Lucy Control with Settings, Context & Prompts, Services & Tasks, Command & Decisions and the old CC column."""
    t("new-session", "-d", "-s", "main", "-n", "LucyTop", "-x", "200", "-y", "50", *fake("--overview --main-pane"))
    t("set-option", "-g", "remain-on-exit", "on")
    panes = {"Home": t.fmt("main:LucyTop", "#{pane_id}")}
    for key, flags, command in (("C", ["-h", "-f"], fake("--launch C")), ("B", ["-v"], fake("--lazy")),
                                ("T", ["-h"], fake("--connections-pane")), ("Rail", ["-h", "-b", "-f"], fake("--rail")),
                                ("Logs", ["-v"], fake("--system-log-pane")), ("header", ["-v", "-b"], fake("header")),
                                ("feed", ["-v"], fake("feed"))):
        target = panes["B"] if key in ("header", "feed") else panes["Rail"] if key == "Logs" else panes["Home"]
        panes[key] = t("split-window", "-d", *flags, "-P", "-F", "#{pane_id}", "-t", target, *command)
    titles = {"Home": "Dashboard     F2", "T": "Connections     F3", "C": "Lucy Claude     F4", "B": "Lazy Terminal     F5",
              "Rail": "Rail     F6", "Logs": "Logs     F7", "header": "Lazy   ·   F5", "feed": "Activity Feed"}
    for key, pane in panes.items():
        t("set-option", "-p", "-t", pane, "@lucy_title", titles[key])
        t("set-option", "-t", "main", "@lucy_"+key, pane)
    t("new-window", "-d", "-t", "main:", "-n", "Control", *fake("--control-pane settings"))
    ctl = {"settings": t.fmt("main:Control", "#{pane_id}")}
    for kind, flags, target in (("claude", ["-h", "-f"], "settings"), ("prompts", ["-h"], "settings"),
                                ("services", ["-v"], "settings"), ("meta", ["-v"], "prompts")):
        ctl[kind] = t("split-window", "-d", *flags, "-P", "-F", "#{pane_id}", "-t", ctl[target],
                      *fake("--launch CC" if kind == "claude" else f"--control-pane {kind}"))
    for kind, title in (("settings", "Settings     F8"), ("claude", "Lucy Claude · Control"), ("prompts", "Context & Prompts"),
                        ("services", "Services & Tasks"), ("meta", "Command & Decisions")):
        t("set-option", "-p", "-t", ctl[kind], "@lucy_title", title)
        t("set-option", "-t", "main", "@lucy_ctl_"+kind, ctl[kind])
    return panes, ctl


@pytest.mark.slow
def test_reattach_keeps_voices_and_lazy(server):
    """A reattach upgrades the old layout in place: Lucy and Lazy keep their processes, Lazy's banner and feed close
    (ui.lazy.companions off, B19); the Dashboard pane becomes the grid; Rail, Connections and Logs close; the old pane
    keys still name panes. A second reattach changes nothing."""
    t = server
    panes, ctl = old_layout(t)
    pids = {key: t.fmt(panes[key], "#{pane_pid}") for key in ("C", "B")}
    attach(t)
    home = t.panes("LucyTop")
    assert set(home) == {panes[k] for k in ("Home", "C", "B")}
    assert not t.opt("feed") and not t.opt("header")
    for key, pid in pids.items():
        assert home[panes[key]][0] == pid, key                    # never restarted
    grid = panes["Home"]
    assert t.opt("Home") == grid and home[grid][1] == app.HOME_TITLE and "--home" in home[grid][2]
    for key in ("T", "Rail", "Logs"):
        assert t.opt(key) == grid                                  # old keys: the grid
    assert t.fmt(panes["C"], "#{pane_left}") > t.fmt(grid, "#{pane_left}")
    assert t("show-options", "-qv", "-t", "main", "@lucy_upgraded") == "1"
    control = t.panes("Control")
    console, leaf, luke = t.opt("ctl_console"), t.opt("ctl_leaf"), t.opt("ctl_claude")
    assert console == ctl["settings"] and luke == ctl["claude"]
    assert set(control) == {console, leaf, luke}
    assert "--console" in control[console][2] and control[luke][1] == app.lucy_panes.CONTROL_NAME
    for kind in ("settings", "services", "prompts", "meta"):
        assert t.opt("ctl_"+kind) == console
    # Once more: nothing restarted, nothing added or removed.
    before = {**t.panes("LucyTop"), **t.panes("Control")}
    attach(t)
    after = {**t.panes("LucyTop"), **t.panes("Control")}
    assert set(after) == set(before)
    for pane in (panes["C"], panes["B"], console, leaf, luke):
        assert after[pane][0] == before[pane][0], pane
    assert t("show-options", "-qv", "-t", "main", "@lucy_upgraded") == "0"


@pytest.mark.parametrize("companions,state", [(False, "ready"), (False, "answering"), (False, "review"), (False, "reply"),
                                               (True, "ready"), (True, "answering")])
def test_home_geometry_column_then_compact_lazy(companions, state, monkeypatch):
    """Below grid_min the AI column narrows first (to ai_min). B19: Lazy is one compact pane of lazy_rows while ready,
    lazy_rows_share of the height while it answers, asks or a draft waits (always that share with its companions on);
    on a short window it gives way (down to lazy_min_rows); the width never takes Lazy's rows."""
    get = app.lucy_config.get
    monkeypatch.setattr(app.lucy_config, "get", lambda k: companions if k == "ui.lazy.companions" else get(k))
    lay = get("ui.layout")
    wide, rows = app.home_geometry(220, 50, state)
    grown = companions or state != "ready"
    assert wide == min(100, round(220*lay["ai_share"]))
    assert rows == (round(50*lay["lazy_rows_share"]) if grown else lay["lazy_rows"])
    narrow, _ = app.home_geometry(lay["grid_min"]+30, 50, state)
    assert lay["ai_min"] <= narrow < round((lay["grid_min"]+30)*lay["ai_share"])
    assert app.home_geometry(70, 50, state) == (lay["ai_min"], rows)
    _, short = app.home_geometry(200, 20, state)
    assert lay["lazy_min_rows"] <= short <= max(lay["lazy_min_rows"], 20-lay["grid_min_rows"]-1)


def test_read_pane_old_keys_map():
    """read_pane's old keys render off-screen, never through a pane: T and Logs their tiles, Rail the grid, and
    settings/services/prompts/meta the console's sections; CC is Luke's pane."""
    calls = []
    def tmux(*a):
        calls.append(a)
        if a[0] == "show-options":
            return {"@lucy_ctl_claude": "%44"}.get(a[-1], "") + "\n"
        return "screen of " + a[a.index("-t")+1]
    with mock.patch.object(lucy_mcp, "tmux", side_effect=tmux):
        for key, head in (("T", "Connections"), ("Logs", "Logs"), ("meta", "0 Decisions"), ("settings", "7 Settings"),
                          ("services", "1 Running"), ("prompts", "5 Context"), ("Plans", "8 Plans"), ("3", "3 AI")):
            got = lucy_mcp.read_pane(key, 300)
            assert got.startswith(head), (key, got[:200])
        assert not lucy_mcp.read_pane("Rail", 300).startswith("Error"), lucy_mcp.read_pane("Rail", 300)[:200]
        assert not [c for c in calls if c[0] in ("capture-pane", "send-keys")]
        assert lucy_mcp.read_pane("CC", 5) == "screen of %44"
    assert "Rail" in lucy_mcp.ALIASES and lucy_mcp.TILE_KEYS["T"] == "connections"


def test_dashboard_key_guard_on_new_views():
    """While a ⚠ confirm shows on either view (the grid or the console), y and clicks are refused on both; Q never."""
    screens = {"%1": "Home\n  network  ok", "%41": "0 Decisions\n⚠ approve #3 (draft · prompt)? y/n"}
    sent = []
    def tmux(*a):
        if a[0] == "show-options":
            return {"@lucy_Home": "%1", "@lucy_T": "%1", "@lucy_ctl_console": "%41"}.get(a[-1], "") + "\n"
        if a[0] == "capture-pane":
            return screens[a[a.index("-t")+1]]
        if a[0] == "send-keys":
            sent.append(a)
        return ""
    with mock.patch.object(lucy_mcp, "tmux", side_effect=tmux), mock.patch("time.sleep"):
        for pane in ("Home", "T", "console"):
            assert lucy_mcp.dashboard_key(pane, ["y"]).startswith("Error"), pane
            assert lucy_mcp.dashboard_click(pane, "network").startswith("Error"), pane
            assert lucy_mcp.dashboard_key(pane, ["Q"]).startswith("Error"), pane
        assert sent == []
        assert lucy_mcp.dashboard_key("console", ["n"]).startswith("OK")   # n / Escape still cancel
        screens["%41"] = "0 Decisions\n  #3 draft"
        assert lucy_mcp.dashboard_key("Home", ["y"]).startswith("OK")
        assert not lucy_mcp.dashboard_key("Home", ["Q"]).startswith("OK")
    assert all("Q" not in a for a in sent)


@pytest.mark.slow
@pytest.mark.serial
def test_views_never_block():
    """A section or a store read that hangs never holds a view or Lucy: the console draws at once with the load still
    pending, and read_pane's off-screen render gives up after its bound."""
    import lucytop.ui.console as lucy_console
    gate = threading.Event()
    class Hung:
        index, name = 1, "Running"
        def load(self, pool):
            return pool.submit(gate.wait, 30)
        def lines(self, data, w, sel):
            return ["rows"]
        def rows(self, data):
            return []
        def act(self, verb, key):
            return None
        def doc(self, key):
            return None
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        began = time.monotonic()
        con = lucy_console.Console(pool=pool, tmux=lambda *a, **k: "", sections=[Hung()])
        con.open_section()
        for _ in range(5):
            con.tick()
            con.key(ord("j"))
        assert time.monotonic() - began < 0.5
        with mock.patch.object(lucy_mcp, "render_section", lambda index: gate.wait(30) or []):
            began = time.monotonic()
            got = lucy_mcp.read_pane("services", 10)
            assert got.startswith("Error") and "timed out" in got
            assert time.monotonic() - began < lucy_mcp.READ_WAIT*2 + 1
    finally:
        gate.set()
        pool.shutdown(wait=False)


def mind_panes(t):
    import lucytop.ui.mindwindow as mw
    panes = t.panes("Mind")
    return next((p for p, (_, title, _) in panes.items() if title == mw.TITLES[mw.LAYOUT]), ""), panes


@pytest.mark.slow
def test_mind_window_three_panes(server, monkeypatch):
    """main:Mind (plan 44 T2): one pane, the window's view (the voices' header over Attention, Thinking, Happening),
    found by title; read_pane's mind, thoughts and bus name it; a second open adds nothing and restarts nothing; an
    older window of three side-by-side panes is upgraded in place; F10 is bound (the table's mind key) on every window."""
    t = server
    monkeypatch.setattr(app, "mind_command", lambda kind: fake(f"--mind-pane {kind}"))
    attach(t)
    found = app.mind_window()
    pane, panes = mind_panes(t)
    assert found == {"window": pane} and pane and len(panes) == 1 and "--mind-pane window" in panes[pane][2]
    assert t.fmt("main", "#{window_name}") == "Mind"                         # selected
    assert all(t.opt("mind_"+k) == pane for k in ("window", "mind", "thoughts", "bus"))
    pids = {p: v[0] for p, v in panes.items()}
    app.mind_window()
    _, again = mind_panes(t)
    assert {p: v[0] for p, v in again.items()} == pids                        # nothing restarted, nothing added
    assert "--mind-window" in t("list-keys", "-T", "root", "F10")
    t("new-window", "-d", "-t", "main:", "-n", "Away", *fake("away"))
    real = app._mind_window
    def moved(heal_only=False):   # the owner presses F8 while F10's background heal runs
        t("select-window", "-t", "main:Away")
        return real(heal_only)
    monkeypatch.setattr(app, "_mind_window", moved)
    app.mind_window()
    assert t.fmt("main", "#{window_name}") == "Away"                         # B2: the heal never steals the screen back
    monkeypatch.setattr(app, "_mind_window", real)
    assert t("list-keys", "-T", "root", str(app.lucy_config.get("ui.pause_key")))   # F12 and ⏸ (the status line) everywhere
    t("kill-window", "-t", "main:Mind")                                         # an older window: three titled panes
    old = t("new-window", "-d", "-P", "-F", "#{pane_id}", "-t", "main:", "-n", "Mind", *fake("--mind-pane mind"))
    t("set-option", "-p", "-t", old, "@lucy_title", "Mind · state of mind")
    for title in ("Bus · live events", "Thoughts · stream"):
        t("set-option", "-p", "-t", t("split-window", "-d", "-h", "-P", "-F", "#{pane_id}", "-t", old, *fake("--mind-pane x")), "@lucy_title", title)
    owner = t("split-window", "-d", "-v", "-P", "-F", "#{pane_id}", "-t", old, *fake("the owner's own"))   # never ours to close
    upgraded = app.mind_window(select=False)
    pane, panes = mind_panes(t)
    assert upgraded == {"window": pane} == {"window": old} and set(panes) == {old, owner} and "--mind-pane window" in panes[pane][2]


@pytest.mark.slow
def test_mind_window_heals_missing_pane(server, monkeypatch):
    """A dead view is respawned in place; restore_main heals an open Mind window and never makes one; a closed one
    is made again."""
    t = server
    monkeypatch.setattr(app, "mind_command", lambda kind: fake(f"--mind-pane {kind}"))
    attach(t)
    assert app.mind_window(select=False, heal_only=True) == {} and "Mind" not in t("list-windows", "-t", "main", "-F", "#{window_name}")
    app.mind_window()
    pane, panes = mind_panes(t)
    t("respawn-pane", "-k", "-t", pane, "sh", "-c", "exit 0")                  # dead (remain-on-exit keeps it)
    deadline = time.monotonic()+5
    while t.fmt(pane, "#{pane_dead}") != "1" and time.monotonic() < deadline:
        time.sleep(.05)
    with mock.patch("os.execvp"):
        app.main_page()                                                        # reattach: restore_main heals it
    healed, now = mind_panes(t)
    assert healed == pane and t.fmt(pane, "#{pane_dead}") == "0" and "--mind-pane window" in now[pane][2]
    t("kill-window", "-t", "main:Mind")
    again = app.mind_window(select=False)
    assert again["window"] and again["window"] != pane


@pytest.mark.slow
@pytest.mark.parametrize("width", [40, 60, 100])
def test_column_and_lazy_headers_hold_at_the_top(server, monkeypatch, width):
    """B4/B19: Lucy's column header and Lazy's one-line header are tmux border titles (pane-border-status top: fixed,
    never scrolled by the pane's output), cut to the pane's width, always starting with the voice's (or Lazy's) name."""
    import lucytop.ui.column as lucy_column
    t = server
    monkeypatch.setattr(app.shutil, "get_terminal_size", lambda *a: os.terminal_size((width, 30)))
    attach(t)
    assert t("show-options", "-gv", "pane-border-status") == "top"
    lucy, lazy = t.opt("C"), t.opt("B")
    t("set-option", "-p", "-t", lucy, lucy_column.TITLE, "Lucy · acts (F4) ─ Luke busy ●")
    for pane, name in ((lucy, "Lucy"), (lazy, "Lazy")):
        shown = t.fmt(pane, t("show-options", "-gv", "pane-border-format")).strip()
        assert shown.startswith(name) and len(shown) <= int(t.fmt(pane, "#{pane_width}")), (pane, shown)


@pytest.mark.parametrize("pressed, now, selected", [
    ("@1", "@1", True),        # nothing moved: Mind is shown
    ("@1", "@2", False),       # F8 within the Python start (B2-R1): the keypress window counts, not the one at start
    (None, "@2", True),        # no id passed (Knowledge's row): the window at start
])
def test_mind_window_compares_the_keypress_window(monkeypatch, pressed, now, selected):
    calls = []
    monkeypatch.setattr(app, "_active_window", lambda: now)
    monkeypatch.setattr(app, "_locked", lambda name, wait, fn: {"window": "%9"})
    monkeypatch.setattr(app, "main_call", lambda *a: calls.append(a) or "")
    monkeypatch.setattr(app, "bind_pause", lambda: None)
    monkeypatch.setattr(app.lucy_statusline, "refresh_soon", lambda: None)
    app.mind_window(shown=pressed)
    assert (("select-window", "-t", "main:Mind") in calls) == selected
    assert "#{window_id}" in app.mind_action()
