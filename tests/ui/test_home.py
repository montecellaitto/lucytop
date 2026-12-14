"""Home grid (plan 36 Task 2): tiles from config, panel_rows reuse, zoom/Esc, pin, ages without commands, goldens."""
import curses
import os
import subprocess
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

import pytest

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


def test_grid_2x3_from_config():
    names = [t["name"] for t in home.tiles()]
    assert names == ["compute", "network", "logs", "docker", "connections", "storage"]
    assert "mind" not in names   # the Mind window opens from Control's Knowledge section, never a Home tile
    h = make()
    lines = home.text(h, 40, 160)
    tops = [i for i, line in enumerate(lines) if line.lstrip().startswith(("┌", "┏"))]
    assert len(tops) == 2 and all(lines[i].count("┌")+lines[i].count("┏") == 3 for i in tops)   # two rows of three
    assert h.layout_cols == 3
    row = lines[tops[0]]
    for title in ("Compute", "Network", "Logs"):
        assert title in row
    assert all(t in lines[tops[-1]] for t in ("Docker", "Connections", "Storage · Apps"))
    custom = [{"name": "a", "title": "A", "panels": ["docker"], "source": None, "first": []},
              {"name": "b", "title": "B", "panels": ["storage"], "source": None, "first": []}]
    h2 = make(specs=custom)
    home.text(h2, 40, 160)
    assert h2.layout_cols == 1   # two tiles: one column, two rows; the shape follows the configured tiles


def test_tiles_reuse_panel_rows():
    h = make()
    with patch.object(overview, "panel_rows", wraps=overview.panel_rows) as rows:
        lines = home.tile_lines("compute", h.samples, 30, 4)
        home.tile_lines("storage", h.samples, 30, 4)
    asked = [c.args[1] for c in rows.call_args_list]
    assert asked == ["resources", "storage", "apps"]
    assert lines[0].startswith("CPU") and "23.0%" in lines[0]   # config `first` puts CPU, RAM, GPU first


def test_enter_zooms_esc_returns():
    h = make()
    h.key("\t")
    assert h.focus == "network"
    h.key("\n")
    assert h.zoomed == "network" and h.modal is None
    zoomed = home.text(h, 30, 110)
    assert "▾ Network" in zoomed[0] and not any("┌" in line for line in zoomed)
    h.key("\x1b")
    assert h.zoomed is None and any("┌" in line or "┏" in line for line in home.text(h, 30, 110))
    h.zoom("connections")   # Logs and Connections zoom into their unchanged views, run by the view loop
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
    x0, y0 = next((x, y) for name, y, x, _, _ in h.hits if name == second)
    h.key(click(x0+2, y0+1))
    assert h.focus == second and h.zoomed is None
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
