"""Home grid (plan 36 Task 2): tiles from config, panel_rows reuse, zoom/Esc, pin, ages without commands, goldens."""
import curses
import os
import subprocess
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

import pytest

import lucytop.core.config as lucy_config
import lucytop.jobs.metrics as m
import lucytop.plane.store as store
import lucytop.ui.home as home
import lucytop.ui.overview as overview
from tests.ui.helpers import drive_view

GOLDEN = Path(__file__).resolve().parents[1]/"fixtures"/"home"
SIZES = {"full": (40, 160), "laptop": (30, 110), "narrow": (14, 60), "tiny": (8, 48)}


class FakeSamples:
    """The StoreSamples surface Home uses, with fixed readings and ages; tick() counts and never reads."""
    def __init__(self, values=None, age=4.0):
        self.values, self._age, self.ticks, self.exit_seen = dict(values or {}), age, 0, {}
    def tick(self): self.ticks += 1
    def rows(self, *jobs): return store.joined([self.values.get(j, [(j.__name__, "Sampling…")]) for j in jobs])
    def age(self, job): return self._age if job in self.values else None
    def stale(self, job): return False


def readings():
    import lucytop.jobs.connections as lc
    conns = store.Records([("Wi-Fi · en0", "Connected")], [["Wi-Fi", "en0", "Connected", "home"], ["Bluetooth", "Controller", "On", ""],
                                                          ["Bluetooth", "Keyboard", "Connected", ""], ["USB", "Hub", "Connected", ""]])
    return {m.cpu: [("CPU", 23.0), ("Cores", "10"), ("Load 1/5/15", "1.2 1.0 0.9")], m.memory: [("RAM estimate", 61.0), ("Swap used", "0.5 GiB")],
            m.gpu: [("GPU", 8.0)], m.workloads: [("Processes", "412"), ("Top CPU", "41.0% python · PID 77"), ("TCP owners", "14"), ("UDP sockets", "9")],
            m.docker: [("Containers", "4 up · 1 exited"), ("db", "running · 2%"), ("web", "running · 11%")],
            m.storage: [("/", "71% · 117 GiB free")], m.applications: [("Ghostty", "Front"), ("Code", "Open")],
            lc.connections: conns}


LOGS = {"lines": ["12:00 kernel wake", "12:01 docker started", "12:01 sshd accepted"], "at": None, "overview": ""}


def make(values=None, specs=None):
    samples = FakeSamples(readings() if values is None else values)
    h = home.Home(pool=None, clock=lambda: 0.0, samples=samples, specs=specs, read=lambda: dict(LOGS))
    h.logs = dict(LOGS)
    return h


def test_grid_one_tile_per_panel_3x3_from_config():
    """B12: every original panel has its own tile (none shared, none missing), plus Connections and Logs, 3x3."""
    specs = home.tiles()
    names = [t["name"] for t in specs]
    assert names == ["compute", "machine", "network", "storage", "apps", "users", "docker", "connections", "logs"]
    assert "mind" not in names   # the Mind window opens from Control's Knowledge section, never a Home tile
    panels = [p for t in specs for p in t["panels"]]
    assert sorted(panels) == sorted(overview.PANELS) and all(len(t["panels"]) <= 1 for t in specs)
    titles = {t["panels"][0]: t["title"] for t in specs if t["panels"]}
    assert titles["info"] == "Machine & versions" and titles["access"] == "Users & services" and titles["apps"] == "Running apps"
    h = make()
    lines = home.text(h, 40, 160)
    tops = [i for i, line in enumerate(lines) if line.lstrip().startswith(("┌", "┏"))]
    assert len(tops) == 3 and all(lines[i].count("┌")+lines[i].count("┏") == 3 for i in tops)   # three rows of three
    assert h.layout_cols == 3
    for title in ("Compute & processes", "Machine & versions", "Network & listeners"):
        assert "▸ "+title in lines[tops[0]]
    assert all(t in lines[tops[-1]] for t in ("Docker", "Connections", "Logs"))
    custom = [{"name": "a", "title": "A", "panels": ["docker"], "source": None, "first": []},
              {"name": "b", "title": "B", "panels": ["storage"], "source": None, "first": []}]
    h2 = make(specs=custom)
    home.text(h2, 40, 160)
    assert h2.layout_cols == 2   # two tiles: side by side; the shape follows the configured tiles


def test_tiles_draw_the_original_cards():
    """B11: a panel tile's body is the original grid card (overview.card_lines → card_row), unchanged rows cut at the
    bottom with "+N more"; never glance's summary rewritten into sentences."""
    h = make()
    with patch.object(overview, "card_lines", wraps=overview.card_lines) as cards:
        rows = home.tile_rows("compute", h.samples, 36, 5)
        home.tile_rows("machine", h.samples, 36, 4)
    assert [c.args[1] for c in cards.call_args_list] == ["resources", "info"]
    texts = ["".join(p for p, _ in r) for r in rows]
    want = overview.card_lines(h.samples, "resources", 36, 5)
    assert all(len(t) == 36 for t in texts) and texts[0].startswith("CPU") and "23.0%" in texts[0]
    assert texts[:4] == ["".join(p for p, _ in overview.card_row("resources", k, t, j, 36)) for j, (k, t) in enumerate(want[:4])]
    assert texts[4].startswith(f"+{len(want)-4} more")
    assert rows[0][0][1] == "p_green_b"   # the CPU meter in the Compute card's colour, as overview() draws it
    assert home.tile_lines("compute", h.samples, 36, 5) == [t.rstrip() for t in texts]   # read_pane's text: the same card


def test_enter_zooms_into_the_original_overview_and_returns():
    """B12: Enter zooms a panel tile into the original overview on its panel (args.modal: leaving the zoom returns);
    Logs and Connections zoom into their unchanged views; all run by the view loop."""
    h = make()
    h.key("\t")
    assert h.focus == "machine"
    h.key("\n")
    assert h.zoomed == "machine" and h.modal.panel == "info"
    seen = []
    with patch.object(overview, "overview", lambda screen, args, read_key, open_view: seen.append(args)):
        h.modal("screen", "read")
    assert seen[0].panel == "info" and seen[0].modal
    h.modal_done()
    assert h.zoomed is None and any("┌" in line or "┏" in line for line in home.text(h, 30, 110))
    h.zoom("connections")
    import lucytop.jobs.connections as lc
    assert h.modal.func is lc.view   # with the grid's stored reading, painted at once (B6)
    assert h.modal.keywords["initial"] == (h.samples.values.get(lc.connections), getattr(h.samples, "collected", {}).get(lc.connections))
    h.modal = None
    h.zoom("logs")
    from lucytop.ui import system_log
    assert h.modal is home.logs_zoom   # the Logs view with its Live summary, following (never publishing)
    called = []
    with patch.object(system_log, "view", lambda *a, **k: called.append((a, k))):
        home.logs_zoom("screen", "read")
    assert called == [(("screen", "read", None, True), {"publish": False})]


@pytest.mark.parametrize("tile,panel", [("compute", "resources"), ("machine", "info"), ("network", "network"), ("storage", "storage"),
                                        ("apps", "apps"), ("users", "access"), ("docker", "docker")])
def test_each_tile_zooms_its_panel_and_its_keys_reach_the_detail_views(tile, panel):
    """B12: each tile zooms the overview on its own panel; inside it the stage-1 keys reach the same detail views
    through cli.open_view (M monitor: ports/processes/services and 4 the report, L logs, N connections), and C (a second
    Claude in the Home pane) is refused."""
    import lucytop.cli as cli
    h = make()
    h.zoom(tile)
    got, opened = [], []
    def fake_overview(screen, args, read_key, open_view):
        got.append(args.panel)
        for key in ("M", "D", "L", "connections", "C"):
            opened.append((key, open_view(screen, args, key)))
    with patch.object(overview, "overview", fake_overview), \
            patch.object(cli, "open_view", lambda screen, args, key: f"opened {key}"):
        h.modal("screen", "read")
    assert got == [panel]
    assert opened[:4] == [("M", "opened M"), ("D", lucy_config.get("ui.home.report_hint")), ("L", "opened L"),
                          ("connections", "opened connections")]   # B32: D is the Dashboard on Home, never the Report
    assert opened[4] == ("C", "F4 shows Lucy in the AI column")


def test_overview_modal_returns_when_its_zoom_ends():
    """args.modal: Esc (or q, or a click on the zoomed title) in the original overview returns to Home's grid
    instead of showing the old seven-panel page."""
    import argparse
    from tests.ui.helpers import Screen
    args = argparse.Namespace(panel="network", verbose=False, modal=True)
    keys_in = iter(["\x1b"])
    class Samples(FakeSamples):
        pool = type("P", (), {"shutdown": lambda *a, **k: None})()
        due = {}
    with patch.object(curses, "has_colors", lambda: False), patch.object(curses, "curs_set", create=True), \
            patch.object(overview, "samples_class", lambda v: lambda jobs, reader=None: Samples(readings())), \
            patch.object(overview, "mark_busy", lambda *a, **k: None), patch.object(os, "write", lambda fd, b: len(b)):
        overview.overview(Screen(), args, lambda s: next(keys_in))   # returns; a StopIteration would mean it kept going


def test_enter_zooms_esc_returns_in_view_loop():
    h = make()
    ran = []
    h.zoom = lambda name, z=h.zoom: (z(name), setattr(h, "modal", lambda s, r: ran.append(name)))
    h.focus = "logs"
    drive_view(h, ["\n", None], view=lambda s, r: home.view(s, r, h))
    assert ran == ["logs"] and h.zoomed is None   # the modal view returned: back to the grid


def test_fkeys_leave_a_modal_zoom_and_f7_works_after_connections():
    """e2e: F3 → F6 → Esc → F7 left the grid dead (Connections turns keypad off; F-keys then came raw). F6 now leaves
    a modal zoom for the grid, F3/F7 leave it for their tile, Esc keeps working, and F7 opens Logs after any path."""
    import lucytop.jobs.connections as lc
    ran, keypad = [], []

    def modal(name):
        def run(screen, read_key, **kw):   # a modal view: keypad off (as Connections), keys until its own Esc
            ran.append(name)
            screen.keypad(False)
            while True:
                try:
                    key = read_key(screen)
                except curses.error:
                    continue
                if key == "\x1b":
                    return
        return run
    F = {n: curses.KEY_F1+n-1 for n in range(1, 13)}
    with patch.object(lc, "view", modal("connections")), patch.object(home, "logs_zoom", modal("logs")):
        h = make()
        screen = drive_view(h, [F[3], F[6], F[3], "\x1b", F[7], "\x1b", F[3], F[7], F[6], None],
                            view=lambda s, r: home.view(s, r, h))
    assert ran == ["connections", "connections", "logs", "connections", "logs"]
    assert h.zoomed is None and h.modal is None and screen.keypad_on is True   # back on the grid, keypad restored


def test_read_key_decodes_raw_fkeys():
    """With keypad off (Connections) tmux's F-key sequences still decode to curses.KEY_F*."""
    import lucytop.cli as cli

    class Raw:
        def __init__(self, text): self.chars = list(text)
        def get_wch(self):
            if not self.chars:
                raise curses.error()
            return self.chars.pop(0)
        def timeout(self, ms): pass
    for text, n in (("\x1b[18~", 7), ("\x1b[17~", 6), ("\x1b[13~", 3), ("\x1bOP", 1), ("\x1b[24~", 12), ("\x1b[21~", 10)):
        assert cli.read_key(Raw(text)) == curses.KEY_F1+n-1, text
    assert cli.read_key(Raw("\x1b[A")) == curses.KEY_UP and cli.read_key(Raw("\x1b")) == "\x1b"


def test_pin_survives_refresh():
    h = make()
    h.zoom("docker")
    h.key("p")
    assert h.pinned
    h.samples.values[m.docker] = [("Context", "colima"), ("Daemon", "permission denied")]
    h.tick()
    h.grid()                 # F6 / a refresh back to the grid
    h.key(("mouse", 0, 3, 3))  # a click elsewhere
    assert h.zoomed == "docker" and h.samples.ticks == 1 and "colima" in "\n".join(home.text(h, 30, 110))
    h.key("p")
    h.grid()
    assert h.zoomed is None
    h.zoom("docker")
    h.key(("mouse", 0, 3, 3))
    assert h.zoomed is None  # unpinned: a click returns to the grid
    h.key("\n")
    h.key("\x1b")
    assert not h.pinned


def test_tile_shows_age_never_runs_command():
    h = make()
    def refuse(*a, **k):
        raise AssertionError("a tile ran a command")
    with patch.object(subprocess, "run", refuse), patch.object(subprocess, "Popen", refuse), \
            patch.object(m, "command", refuse), patch.object(m, "optional", refuse), patch.object(os, "system", refuse):
        for _ in range(3):
            h.tick()
        for k in ("\t", "\n", "p", "\x1b", " ", " ", curses.KEY_DOWN):
            h.key(k)
        lines = home.text(h, 40, 160)
    assert h.samples.ticks == 3
    tops = [line for line in lines if "Compute" in line]
    assert " 4s " in tops[0]   # the last reading's age, on every tile with a reading
    assert "…" in [line for line in lines if "Logs" in line][0]   # no journal entry yet: no age


def test_tick_reads_logs_on_the_pool_only():
    h = make()
    started = []
    class Pool:
        def submit(self, fn):
            started.append(fn)
            f = Future()
            f.set_result({"lines": ["x"], "at": None, "overview": "ok"})
            return f
        def shutdown(self, **k): pass
    h.pool = Pool()
    h.tick()
    assert started and "logs" in h.pending
    h.tick()
    assert h.logs["overview"] == "ok"


def test_logs_tile_reads_journal_without_logs_pane():
    """The Logs tile stays live with no Logs pane: it reads the plan 19 journal from the store, never logs.batch."""
    import time
    import lucytop.plane.journal as lucy_journal
    with store.connect() as db:
        with db:
            lucy_journal.record_now(db, "collector", "finding", "changes: docker 2")
            lucy_journal.record_now(db, "lazy", "error", "provider unavailable")
        store.publish(db, "logs.batch", "dashboard", {"lines": [{"id": 1, "text": "pane-only line"}], "pending": 0})
    got = home.read_logs()
    assert [line.split(" ", 1)[1] for line in got["lines"]] == ["collector changes: docker 2", "lazy provider unavailable"]
    assert got["at"] is not None and time.time()-got["at"] < 60
    h = make()
    h.logs = got
    text = "\n".join(home.tile_lines("logs", h.samples, 40, 4, logs=got))
    assert "provider unavailable" in text and "pane-only" not in text
    spec = next(t for t in h.specs if t["name"] == "logs")
    assert home.age_text(home.tile_age(spec, h.samples, got)).endswith("s")



def _collector_batch(db, *lines):
    """What the collector's Publisher writes: one logs.batch (source collector), its masked lines with ids."""
    return store.publish(db, "logs.batch", "collector", {"lines": [{"id": n, "text": t} for n, t in enumerate(lines, 1)],
                                                          "pending": 0})


def _run(db, state, error=None, output=None, body=None, outcome=None):
    import json
    import time
    now = time.time()
    with db:
        db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?)", (f"run-{state}", "log_summary", state, now, now, now,
                                                                     json.dumps({"events": []}), json.dumps(output), error))
        if body is not None:
            db.execute("INSERT INTO task_results VALUES(?,?,?,?)", ("log_summary", f"run-{state}", now, json.dumps(body)))
        if outcome is not None:
            db.execute("INSERT INTO llm_calls(at, role, outcome, task) VALUES(?,?,?,?)", (now, "task", outcome, f"run-{state}"))
    store.beat(db, store.local_host(), os.getpid(), "tasks")


def test_logs_tile_shows_latest_summary():
    """The Logs tile: the summary's state line and the newest summary (task_results), above the newest stream lines
    the collector published; no Logs pane involved."""
    with store.connect() as db:
        _collector_batch(db, "kernel: wake reason EC.LidOpen", "sshd: accepted key")
        _run(db, "done", body={"overview": "Woke from sleep; one SSH login.", "entries": [
            {"kind": "anomaly", "component": "sshd", "state": "FAIL", "text": "bad key", "evidence": [2]}]})
    got = home.read_logs()
    h = make()
    h.logs = got
    lines = home.tile_lines("logs", h.samples, 60, 8, logs=got)
    assert lines[0].startswith("Summary updated") and lines[1] == "Woke from sleep; one SSH login."
    assert "FAIL sshd: bad key" in lines[2] and lines[-1] == "sshd: accepted key"
    spec = next(t for t in h.specs if t["name"] == "logs")
    assert home.age_text(home.tile_age(spec, h.samples, got)).endswith("s")


def test_logs_tile_shows_unavailable_reason():
    """A failed run shows its reason; a run the novelty gate skipped (llm_calls outcome "skipped: not novel") shows
    unchanged."""
    with store.connect() as db:
        _collector_batch(db, "kernel: wake")
        _run(db, "failed", error="invalid output", output={"reason": "entries: expected an array"})
    lines = home.tile_lines("logs", make().samples, 80, 4, logs=home.read_logs())
    assert lines[0] == "Summary unavailable — entries: expected an array"
    with store.connect() as db:
        db.execute("DELETE FROM tasks")
        _run(db, "skipped", error="skipped: not novel", outcome="skipped: not novel")
    lines = home.tile_lines("logs", make().samples, 80, 4, logs=home.read_logs())
    assert lines[0].startswith("unchanged")

@pytest.mark.parametrize("size", sorted(SIZES))
def test_grid_golden_full_laptop_narrow(size):
    h = make()
    got = "\n".join(home.text(h, *SIZES[size])).rstrip()+"\n"
    path = GOLDEN/f"grid_{size}.txt"
    if os.environ.get("LUCYTOP_RECORD_GOLDEN"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(got)
    assert got == path.read_text()


def test_f3_f7_zoom_their_tiles_f6_grid_and_ask_types_into_lucy(monkeypatch):
    """Plan 36 T10: the root F3/F7 bindings send the key to the grid, which zooms Connections/Logs; F6 goes back to the
    grid; ? asks Lucy about the focused tile through ui/column.ask_lucy on the pool (never on the UI thread)."""
    import lucytop.ui.column as column
    from concurrent.futures import Future
    h = make()
    h.key(curses.KEY_F3)
    assert h.zoomed == "connections"
    h.modal = None
    h.key(curses.KEY_F7)
    assert h.zoomed == "logs"
    h.modal = None
    h.key(curses.KEY_F6)
    assert h.zoomed is None
    asked = []
    monkeypatch.setattr(column, "ask_lucy", lambda text, where: asked.append((text, where)))
    class Pool:
        def submit(self, fn, *a):
            f = Future()
            f.set_result(fn(*a))
            return f
    h.pool = Pool()
    h.focus = "network"
    h.key("?")
    assert asked == [("about the network tile: ", "home")]
    assert "ask" in h.pending


def click(x, y):
    return ("mouse", 0, x, y)


def test_click_selects_tile_double_click_zooms():
    """Plan 36 T11: a click on a tile selects it; a second click on it within ui.mouse.double_click_ms zooms it; a
    click on an unpinned zoom goes back to the grid, a pinned one stays."""
    now = [0.0]
    h = make()
    h.clock = lambda: now[0]
    home.text(h, 30, 110)                  # lays the tiles out (the click map comes from the last draw)
    second = h.names[1]
    x0, y0 = next((x, y) for name, y, x, _, _, _ in h.hits if name == second)
    h.key(click(x0+2, y0+1))
    assert h.focus == second and h.zoomed is None and h.modal is None
    now[0] += 5                            # long after: another single click, still no zoom
    h.key(click(x0+2, y0+1))
    assert h.zoomed is None
    now[0] += 0.1
    h.key(click(x0+3, y0+1))
    assert h.zoomed == second
    h.key(click(1, 1))
    assert h.zoomed is None
    h.zoom(second); h.pinned = True
    h.key(click(1, 1))
    assert h.zoomed == second
    h.unzoom()
    h.key(click(0, 0))                     # the header: nothing selected
    assert h.focus == second


def test_narrow_tiles_one_line_then_a_list_that_keeps_focus():
    """Narrow terminals: tiles stack in one column, then fall to one line each; with fewer rows than tiles the list
    scrolls so the selected tile stays on screen, and a click on a line selects its tile."""
    h = make()
    home.text(h, 40, 30)
    assert h.layout_cols == 1
    lines = home.text(h, 5, 60)            # 4 body rows, 6 tiles: one line each
    assert len(lines) == 5 and h.layout_cols == 1
    h.focus = h.names[-1]
    lines = home.text(h, 5, 60)
    assert any(line.startswith("▸") for line in lines[1:])
    y = next(i for i, line in enumerate(lines) if line.startswith("▸"))
    h.focus = h.names[0]
    home.text(h, 5, 60)                    # scrolled back to the top
    lines = home.text(h, 5, 60)
    h.key(click(4, 2))
    assert h.focus == h.names[1]
    assert y >= 1


class Raw:
    """A keypad-off screen that hands read_key raw characters."""
    def __init__(self, text): self.chars = list(text)
    def get_wch(self):
        if not self.chars:
            raise curses.error()
        return self.chars.pop(0)
    def timeout(self, ms): pass


def test_read_key_decodes_sgr_clicks():
    """B7: tmux's SGR mouse reports decode to ("mouse", button, x, y), 0-based; a release (m) is no key; modifier bits
    are dropped; the wheel keeps its button (64/65), which the grid ignores."""
    import lucytop.cli as cli
    assert cli.read_key(Raw("\x1b[<0;12;5M")) == ("mouse", 0, 11, 4)
    assert cli.read_key(Raw("\x1b[<0;12;5m")) is None
    assert cli.read_key(Raw("\x1b[<16;3;2M")) == ("mouse", 0, 2, 1)    # ctrl-click: still a left click
    assert cli.read_key(Raw("\x1b[<64;3;2M")) == ("mouse", 64, 2, 1)
    h = make()
    home.text(h, 40, 160)
    h.key(("mouse", 64, 50, 3))
    assert h.focus == "compute" and h.zoomed is None


def test_views_ask_tmux_for_the_mouse_and_again_after_a_modal(monkeypatch):
    """B7 root cause: the Home and console views never asked the terminal for mouse reports, so tmux (mouse on) kept
    every click for itself (select-pane) and the views never saw one. Both now send MOUSE_ON when stdout is a
    terminal, Home again after every modal view (Connections and the overview turn it off on their way out), and
    MOUSE_OFF when they end."""
    import sys
    import lucytop.ui.console as console
    import lucytop.ui.control as control
    sent = []
    monkeypatch.setattr(control, "mouse_mode", lambda on: sent.append(on))
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    h = make()
    h.zoom = lambda name, z=h.zoom: (z(name), setattr(h, "modal", lambda s, r: sent.append("modal")))
    drive_view(h, ["\n", None], view=lambda s, r: home.view(s, r, h))
    assert sent == [True, "modal", True, False]
    sent.clear()
    con = console.Console(pool=None, tmux=lambda *a: "", sections=[], pane=None)
    drive_view(con, [None], view=lambda s, r: console.view(s, r, con))
    assert sent == [True, False]
    sent.clear()
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False, raising=False)
    drive_view(make(), [None], view=lambda s, r: home.view(s, r, make()))
    assert sent == []   # not a terminal (a test, a pipe): nothing written


@pytest.mark.parametrize("size,guide", [((40, 160), True), ((40, 160), False), ((30, 110), True), ((14, 60), True), ((29, 55), True),
                                       ((13, 55), True)])   # Home in an 80x40 and an 80x24 terminal (the AI column at ai_min)
def test_click_map_is_exactly_what_looks_clickable(size, guide, monkeypatch):
    """B3/B14: click_map() is the truth, and it is exactly what is drawn as clickable: every ▸ title (its drawn span,
    title style) zooms its tile; the rest of a tile selects it; every button (the footer's, the first-steps strip's ✕)
    presses a key Home binds; plain and dim text (the header, the strip's words, the hint line) is on no region."""
    import lucytop.core.keys as keys
    import lucytop.ui.popout as popout
    opened = []   # B9: the footer's ⧉ never opens a real window here
    monkeypatch.setattr(popout, "open_argv", lambda argv, label, **kw: opened.append(list(argv)) or "opened")
    h = make()
    h.guide = guide
    rows = h.render(*size)
    regions = h.click_map()
    names = set(h.names)
    bound = {**keys.table()["common"], **keys.table()["home"], keys.fkey("help"): "help"}
    styled = {}   # (row, col0, col1) -> style of every drawn piece
    for y, (text, style) in enumerate(rows):
        x = 0
        for piece, st in (style if isinstance(style, list) else [(text, style)]):
            styled[y, x, x+len(piece)] = st
            x += len(piece)
    clickable = {k for k, st in styled.items() if st in ("title", "title_on", "button")}
    zooms = {(r, c0, c1) for r, c0, c1, a in regions if not a.startswith("select:")}
    for row, c0, c1, action in regions:
        kind, _, arg = action.partition(":")
        assert kind in ("select", "zoom", "key") and c0 < c1 and 0 <= row < size[0], action
        assert (arg in names) if kind != "key" else (arg in bound), action
    assert {(r, c0, c1) for r, c0, c1 in clickable} == zooms   # every title and button is a region, and nothing else
    for name in names - {n for n in names if size in ((14, 60), (13, 55)) and n not in [t for t, *_ in h.hits]}:   # a list scrolls
        assert any(a == "zoom:"+name for *_, a in regions) and any(a == "select:"+name for *_, a in regions)
    assert any(a == "key:h" for *_, a in regions) == guide           # the strip's ✕ hides it (h)
    if guide and size[1] != 60:   # the first-steps strip wraps, never cut: every step is there whole (it wins over boxes)
        strip = [t for t, st in rows[1:] if st == "yellow" or isinstance(st, list) and st[0][1] == "yellow"]
        said = " ".join(" ".join(t.replace(str(lucy_config.get("ui.home.guide_button")), "").split()) for t in strip)
        short = size == (13, 55)   # 80x24: the compact strip, at most 2 lines, so the tiles keep their rows (b2 item 2)
        assert " ".join(str(lucy_config.get("ui.home.guide_short" if short else "ui.home.guide")).split()) == said and \
            not said.endswith("…") and (len(strip) <= 2 or not short), strip
        assert (h.layout_cols == 1) == (size == (13, 55))   # 80x24: no room for boxes beside it, the tiles list one per line
    assert all(row != 0 for row, *_ in regions)                      # the header is plain
    if size[0] >= 10:   # the hint line over the footer names the selected tile, and is on no region
        assert rows[-2][0].strip().startswith(h.specs[0]["title"]) and not [r for r in regions if r[0] == size[0]-2]
    foot = [a for row, c0, c1, a in regions if row == size[0]-1]
    if size == (40, 160):
        assert foot == ["key:Enter", "key:D", "key:M", "key:I", "key:H", "key:/", "key:?", "key:w", "key:F1", "key:q"]   # w: ⧉ pop out (B9); q quit… (B40)
    # and every region does what it looks like: a title zooms its tile, a body selects it, a button presses its key
    # (D the classic dashboard, M the Monitor, I the Inspector, F1 help, the strip's ✕ hides the strip)
    effects = {"key:D": lambda: h.modal.label == "the classic dashboard", "key:M": lambda: h.modal is home.monitor_view,
               "key:I": lambda: h.modal.label == "the Inspector", "key:H": lambda: h.modal.label == "the process tree",
               "key:F1": lambda: h.help, "key:h": lambda: h.guide is False, "key:q": lambda: (h.confirm is not None, setattr(h, "confirm", None))[0],   # B40: asks ⚠, nothing runs
               "key:w": lambda: h.pending.pop("popout")[0].result(5) and opened.pop()[2] in ("--panel", "--connections", "--system-log"), "key:Enter": lambda: h.zoomed == h.focus}
    for row, c0, c1, action in [r for r in regions if not r[3].startswith(("key:/", "key:?"))]:
        h.modal, h.help, h.zoomed, h.pinned, h.guide, h.last_click = None, False, None, False, guide, (None, 0.0)
        h.render(*size)
        h.key(("mouse", 0, c1-1, row))
        kind, _, arg = action.partition(":")
        if kind == "zoom":
            assert h.zoomed == arg and h.focus == arg, action
        elif kind == "select":
            assert h.focus == arg and h.zoomed is None or (row, c1-1) in [(r, x) for r, x0, x1, a in regions
                                                                           if a.startswith("zoom:") for x in range(x0, x1)], action
        else:
            assert effects[action](), action
    h.modal, h.help, h.zoomed = None, False, None
    h.render(*size)
    h.key(("mouse", 0, 3, 0))                                        # the header: nothing happens
    assert h.zoomed is None and h.modal is None


def test_first_steps_strip_is_remembered():
    """B5: the first-steps strip's ✕ hides it, remembered in the data folder (on the pool); G brings it back."""
    h = make()
    h.pending.pop("guide")[0].result(5)
    h.guide = True
    home.text(h, 40, 160)
    row, c0, c1, _ = next(r for r in h.click_map() if r[3] == "key:h")
    h.key(("mouse", 0, c0, row))
    h.pending["guide_save"][0].result(5)
    assert h.guide is False and home.guide_shown() is False
    again = make()
    again.pending["guide"][0].result(5)
    again.tick()
    assert again.guide is False and not [r for r in (home.text(again, 40, 160) and again.click_map()) if r[3] == "key:h"]
    again.key("h")
    again.pending["guide_save"][0].result(5)
    assert again.guide and home.guide_shown()


@pytest.mark.parametrize("tile,query", [("compute", "pid:"), ("machine", "app:"), ("network", "port:"), ("users", "service:"),
                                        ("storage", "dep:"), ("apps", "app:"), ("docker", "port:"), ("connections", "connection:")])
def test_d_m_i_h_reach_the_stage1_views(tile, query):
    """B12: D runs the unchanged overview (all panels, standalone, never main-pane), M the Monitor through
    cli.open_view("M"), I the Inspector with the stage-1 query for the selected tile (pin allowed), H the tree; C
    and B are refused inside them; an Inspector pin opens the classic dashboard pinned."""
    import lucytop.cli as cli
    import lucytop.ui.explorer as ex
    h = make()
    h.focus = tile
    seen = []
    with patch.object(overview, "overview", lambda screen, args, read_key, open_view: seen.append(("ov", args.panel, getattr(args, "pinned", None), open_view(screen, args, "C"), open_view(screen, args, "B")))), \
            patch.object(cli, "open_view", lambda screen, args, key: seen.append(("open", key))), \
            patch.object(ex, "explore", lambda screen, read_key, q, typing=False, allow_pin=False, **k: (seen.append(("ex", q, allow_pin)), ("pin", "/Applications/X.app"))[1]):
        h.key("D"); h.modal("s", "r")
        h.key("M"); h.modal("s", "r")
        h.key("I"); h.modal("s", "r"); h.modal("s", "r")   # the pin: the classic dashboard, pinned
        h.key("H"); h.modal = h.modal and h.modal("s", "r") and None
    assert seen[0] == ("ov", None, None, "F4 shows Lucy in the AI column", "F5 goes to Lazy")
    assert seen[1] == ("open", "M")
    assert seen[2] == ("ex", query, True) and seen[3][:3] == ("ov", None, "/Applications/X.app")
    assert seen[4] == ("ex", "tree:", True)


def test_wheel_scrolls_the_tile_under_the_pointer():
    """The wheel over a tile with "+N more" scrolls its card by ui.mouse.wheel_lines; it stops at the last rows and at
    the top; elsewhere it does nothing."""
    h = make()
    lines = home.text(h, 30, 110)
    name, top, left, th, tw, _ = next(hit for hit in h.hits if hit[0] == "compute")
    first = lines[top+1]
    h.key(("mouse", 65, left+3, top+2))
    assert h.scroll["compute"] == 3 and home.text(h, 30, 110)[top+1] != first
    for _ in range(20):
        h.key(("mouse", 65, left+3, top+2))
        home.text(h, 30, 110)
    last = home.text(h, 30, 110)[top+th-2][left:left+tw]
    assert "more" not in last   # the end of the card is in view, not cut
    for _ in range(20):
        h.key(("mouse", 64, left+3, top+2))
    assert h.scroll["compute"] == 0 and home.text(h, 30, 110)[top+1] == first
    h.key(("mouse", 65, 1, 0))   # the header: nothing
    assert h.focus == "compute" and h.zoomed is None


def test_machine_tile_and_zoom_mask_the_serial():
    h = make({**readings(), m.hardware: [("Model", "Mac"), ("Serial", "C02SECRET1"), ("Chip", "M4")]})
    text = "\n".join(home.text(h, 40, 160)) + "\n".join(t for t, _ in home.zoom_lines("machine", h.samples, 100))
    assert "C02SECRET1" not in text and "Hidden (S to show)" in text


def test_view_marks_the_pane_while_a_modal_runs(monkeypatch):
    """B12: @lucy_modal names the modal view while it runs in the Home pane (MCP then refuses a voice's keys and
    clicks on Home: it can't see the view) and is cleared when the grid is back."""
    import lucytop.ui.control as control
    calls = []
    monkeypatch.setenv("TMUX_PANE", "%9")
    monkeypatch.setattr(control, "tmux_call", lambda *a, timeout=0: calls.append(a))
    h = make()
    drive_view(h, ["D", None], view=lambda s, r: home.view(s, r, h))
    assert ("set-option", "-p", "-t", "%9", "@lucy_modal", "the classic dashboard") in [c[:6] for c in calls]
    assert calls[-1][:6] == ("set-option", "-p", "-t", "%9", "-u", "@lucy_modal")
    assert "@lucy_live_title" in calls[0] and calls[-1][-2:] == ("-u", "@lucy_live_title")   # B69: the frame names the view


@pytest.mark.parametrize("exc", [LookupError("Lucy Claude     F4 is not open"), LookupError("Luke · plans is not open"),
                                 KeyError("internal_key"), RuntimeError("tmux display-message — no server"),
                                 PermissionError(13, "Permission denied")])
def test_no_raw_exception_reaches_a_footer(exc, monkeypatch, tmp_path):
    """Beta B23: ? ask (and every view's footer, through ui/plain.say) shows plain words, never "LookupError: …";
    an unknown error shows the generic line and its details go to the log only."""
    import lucytop.ui.column as column
    import lucytop.ui.plain as plain
    from concurrent.futures import Future
    import lucytop.core.config as lucy_config
    monkeypatch.setattr(lucy_config, "data_dir", lambda *a: tmp_path)
    def fail(*a):
        raise exc
    monkeypatch.setattr(column, "ask_lucy", fail)
    class Pool:
        def submit(self, fn, *a):
            f = Future()
            try:
                f.set_result(fn(*a))
            except Exception as e:
                f.set_exception(e)
            return f
    h = make()
    h.pool = Pool()
    h.key("?")
    h.tick()
    shown = str(h.message)
    assert shown and type(exc).__name__ not in shown and "internal_key" not in shown and "Errno" not in shown
    known = isinstance(exc, (LookupError, PermissionError)) and not isinstance(exc, KeyError)
    assert (plain.path().exists() and type(exc).__name__ in plain.path().read_text()) == (not known)


@pytest.mark.parametrize("first", [True, False])
def test_compute_zoom_puts_top_cpu_first_only_when_asked(monkeypatch, first):
    """B24: ui.home.zoom_leaders_first puts Top CPU / Top RAM ahead of the CPU grid in the zoom (the tile keeps its card)."""
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda k, *a: first if k == "ui.home.zoom_leaders_first" else real(k, *a))
    h = make({**readings(), m.workloads: [("Processes", "412"), ("Top CPU", "41.0% python · me · PID 77")]})
    text = [t for t, _ in home.zoom_lines("compute", h.samples, 100)]
    top = next(i for i, t in enumerate(text) if "TOP CPU" in t.upper())
    cpu = next(i for i, t in enumerate(text) if t.startswith("CPU"))
    assert (top < cpu) is first
