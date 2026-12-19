"""Home: one grid view of live tiles (design 28 §2.1), plan 36 Task 2.

Tiles come from config (ui.home.tiles), built on today's panels (ui.panels) plus Logs and Connections. A tile wraps
overview.panel_rows; Enter zooms it with the unchanged detail renderers (network, docker, storage, apps, services'
process tables), or opens the unchanged Logs (system_log) and Connections views; `/` opens the explorer. Esc returns,
`p` pins a zoom so a refresh (F6, the grid) or a click elsewhere keeps it.

Never freeze: tick() and key() do no I/O. The store is read on the pool (StoreSamples, and the Logs tile's read
below, from the journal); tiles show the last reading and its age, and nothing in a tile ever runs a command."""
import curses
import math
import time
from concurrent.futures import ThreadPoolExecutor

import lucytop.core.config as lucy_config
import lucytop.ui.plain as lucy_plain
import lucytop.core.keys as keys
import lucytop.ui.scroll as lucy_scroll
import lucytop.ui.busy as lucy_busy
import lucytop.jobs.metrics as m
import lucytop.ui.help as lucy_help
import lucytop.ui.overview as overview
from lucytop.core.text import fit

SOURCES = ("logs", "connections")   # tiles that are not ui.panels; their zoom is a whole existing view
LOG_LINES = 12                      # newest log lines the Logs tile keeps from the store
# I: the Inspector's query for the selected tile, as the stage-1 overview chose it per panel (ui/overview.py's I)
QUERIES = {"resources": "pid:", "info": "app:", "docker": "port:", "access": "service:", "network": "port:",
           "storage": "dep:", "apps": "app:", "connections": "connection:", "logs": ""}
KEYS_BY_NAME = {"Enter": "\n", "Esc": "\x1b", "Space": " ", "Tab": "\t", "F1": curses.KEY_F1}   # a footer button's key


STATE_FILE = "ui_state.json"   # <data folder>/ui_state.json: the views' small private state (the first-steps strip)


def guide_shown():
    """Whether the first-steps strip shows (B5): until the owner hides it (✕ or G); read on the pool."""
    import json
    try:
        return not json.loads((lucy_config.data_dir()/STATE_FILE).read_text()).get("guide_hidden", False)
    except (OSError, ValueError, AttributeError):
        return True


def remember_guide(shown):
    """Keep the strip's state in <data folder>/ui_state.json (owner-only, atomic: lucy_config.write_private); on the pool."""
    lucy_config.ui_state("guide_hidden", not shown)   # locked read-modify-write, shared with the Mind window's legend
    return shown


def tiles():
    """[{name, title, panels, source, first}] from ui.home.tiles; unknown panels are dropped, never guessed."""
    out = []
    for t in lucy_config.get("ui.home.tiles") or []:
        panels = [p for p in t.get("panels") or [] if p in overview.PANELS]
        source = t.get("source") if t.get("source") in SOURCES else None
        if panels or source:
            title = t.get("title") or (overview.PANELS[panels[0]][0] if len(panels) == 1 else t["name"])
            out.append({"name": str(t["name"]), "title": str(title), "panels": panels,
                        "source": source, "first": list(t.get("first") or [])})
    return out


def _spec(name, specs=None):
    return next(t for t in (specs or tiles()) if t["name"] == name)


def _connections_job():
    import lucytop.jobs.connections as lucy_connections
    return lucy_connections.connections


def tile_jobs(spec):
    if spec["source"] == "connections":
        return (_connections_job(),)
    return tuple(dict.fromkeys(j for p in spec["panels"] for j in overview.PANELS[p][1]))


def age_text(seconds):
    if seconds is None:
        return "…"
    seconds = max(0, int(seconds))
    return f"{seconds}s" if seconds < 60 else f"{seconds//60}m" if seconds < 3600 else f"{seconds//3600}h"


def read_pause():
    """True while the global pause (F12) is on (the store's meta), on the pool."""
    import lucytop.plane.pause as lucy_pause
    import lucytop.plane.store as lucy_store
    with lucy_store.connect() as db:
        return bool(lucy_pause.state(db))


def read_marks():
    """(paused, AI offline) on the pool: F12's pause and the voices' provider unavailable (B48, llm/offline.py)."""
    import lucytop.llm.offline as lucy_offline
    import lucytop.plane.pause as lucy_pause
    import lucytop.plane.store as lucy_store
    with lucy_store.connect() as db:
        return bool(lucy_pause.state(db)), lucy_offline.down(db)


def stale(seconds):
    """True past ui.home.stale_seconds (owner beta B30): the tile dims and its age reads "stale · 26m"."""
    try:
        return seconds is not None and seconds > float(lucy_config.get("ui.home.stale_seconds"))
    except (KeyError, TypeError, ValueError):
        return False


def tile_stale(spec, samples, logs=None):
    """A tile is stale past ui.home.stale_seconds and past its slowest job's own cadence (samples.stale: the
    collector's stale_factor x its interval), so a slow job (the machine's hardware) never reads stale."""
    if not stale(tile_age(spec, samples, logs)):
        return False
    if spec["source"] == "logs":
        return True
    check = getattr(samples, "stale", None)
    return check is None or any(check(j) for j in tile_jobs(spec) if j in getattr(samples, "jobs", {j: 0}))


def waiting(spec, samples, logs=None):
    """B10: True while a tile has none of its readings yet (the first read is still on the pool)."""
    if spec["source"] == "logs":
        return logs is None
    values = getattr(samples, "values", {})
    return not any(j in values for j in tile_jobs(spec))


def age_mark(spec, samples, logs=None):
    seconds = tile_age(spec, samples, logs)
    return f"{lucy_config.get('ui.home.stale_word')} · {age_text(seconds)}" if tile_stale(spec, samples, logs) else age_text(seconds)


def keep_demand(samples):
    """While a modal view runs (Home's loop is not ticking), keep Home's demand alive from a daemon thread so the
    collector keeps the tiles fresh (beta B30); set the returned Event to stop it."""
    import threading
    stop = threading.Event()
    want = getattr(samples, "_want", None)
    if want is None:
        return stop
    def run():
        while not stop.is_set():
            try:
                want()
            except Exception:
                pass
            stop.wait(max(1.0, float(lucy_config.get("collector.demand_ttl"))/2))
    threading.Thread(target=run, name="lucytop-home-demand", daemon=True).start()
    return stop


def tile_age(spec, samples, logs=None):
    """The age of the tile's oldest reading (seconds), or None before the first one."""
    if spec["source"] == "logs":
        return None if not logs or logs.get("at") is None else max(0.0, time.time()-logs["at"])
    ages = [a for a in (samples.age(j) for j in tile_jobs(spec)) if a is not None]
    return max(ages) if ages else None


def _pair(label, value, w):
    label, text = overview.compact_line(label, value, w)
    return fit(label+" "*max(1, w-len(label)-len(text))+text if label else text, w)


def tile_lines(name, samples, w, h, logs=None, specs=None):
    """At most h lines of at most w characters for tile name, from the last stored readings (never a command)."""
    spec = _spec(name, specs)
    if w <= 0 or h <= 0:
        return []
    if spec["source"] == "connections":
        import lucytop.jobs.connections as lucy_connections
        rows = samples.rows(_connections_job())
        full = lucy_connections.stored(rows)
        if not full:
            return [fit(str(v), w) for _, v in rows][:h]
        return [_pair(group, text, w) for group, text, _ in lucy_connections.summary(full)][:h]
    if spec["source"] == "logs":   # the summary's state line and the summary, above the newest stream lines
        logs = logs or {}
        out = [fit(logs["status"], w)] if logs.get("status") and (logs.get("overview") or logs.get("lines")) else []
        out += [fit(line, w) for line in str(logs.get("overview") or "").splitlines() if line.strip()]
        raw = logs.get("status") and not logs.get("overview") and not logs.get("journal")   # the system log with no summary yet
        lines = [] if raw else logs.get("lines") or []   # (the AI offline): its state line alone; the raw lines on zoom (F7)
        out += [fit(t, w) for t in lines[-max(0, h-len(out)):]] if h > len(out) else []
        return (out or [fit(logs.get("status") or lucy_config.get("ui.home.empty_logs", "No log lines yet"), w)])[:h]
    return ["".join(p for p, _ in row).rstrip() for row in tile_rows(name, samples, w, h, logs, specs)]   # the cards


def more_line(n, w):
    return [(fit(f"+{n} more", w).ljust(w), "dim")]


def tile_rows(name, samples, w, h, logs=None, specs=None, scroll=None):
    """At most h rows of [(piece, style)], each w wide, for tile name: a panel tile draws its panels' original grid
    cards (overview.card_lines/card_row: the same rows, columns, values and colours), cut at the bottom with
    "+N more"; Logs and Connections their stored lines. scroll ({tile: first row}, the wheel's) starts a one-panel
    tile further down, clamped in place so the last rows stay in view. Never a command."""
    spec = _spec(name, specs)
    if w <= 0 or h <= 0:
        return []
    if spec["source"]:
        out = []
        for text in tile_lines(name, samples, w, h, logs, specs):
            style = "yellow" if overview.issue_status(text) else "dim" if "Sampling" in text else "norm"
            out.append([(fit(text, w).ljust(w), style)])
        return out
    panels = spec["panels"]
    share = [h//len(panels)+(1 if i < h % len(panels) else 0) for i in range(len(panels))]
    out = []
    for panel, room in zip(panels, share):
        if room <= 0:
            continue
        rows = [overview.card_row(panel, k, t, j, w) for j, (k, t) in enumerate(overview.card_lines(samples, panel, w, room))]
        if scroll is not None and len(panels) == 1:
            first = scroll[name] = max(0, min(int(scroll.get(name, 0)), len(rows)-room+1 if len(rows) > room else 0))
            rows = rows[first:]
        if len(panels) > 1 and room > 1:   # a tile of several panels: each under its own title
            rows = [[(fit(f"── {overview.PANELS[panel][0]} ".ljust(w, "─"), w), "grey")]]+rows
        if len(rows) > room > 1:
            rows = rows[:max(0, room-1)]+[more_line(len(rows)-max(0, room-1), w)]
        out += rows
    return out[:h]


def zoom_lines(name, samples, w, specs=None):
    """[(text, style)] for a zoomed panel tile: the panels' unchanged detail renderers, in full."""
    import lucytop.jobs.apps as lucy_apps
    import lucytop.jobs.storage as disks
    import lucytop.ui.docker as lucy_docker
    import lucytop.ui.network as lucy_network
    import lucytop.ui.services as services
    spec = _spec(name, specs)
    out = []
    for panel in spec["panels"]:
        if len(spec["panels"]) > 1:
            out += [("", "norm")] if out else []
            out.append((fit(f"── {overview.PANELS[panel][0].upper()} ".ljust(w, "─"), w), "head"))
        rows = overview.panel_rows(samples, panel, True)
        if panel == "resources":
            got = overview.resource_grid(samples.rows(m.cpu, m.memory, m.gpu), w, 40, True)
            tables = list(services.render_tables(services.process_table(samples.rows(m.workloads)), w))
            got = tables+[("", "")]+got if lucy_config.get("ui.home.zoom_leaders_first") and tables else got+tables   # B24
        elif panel == "network":
            got = lucy_network.display(tuple(rows), w)
        elif panel == "docker":
            got = lucy_docker.display(samples.rows(*overview.PANELS[panel][1]), w, True, show_exited=True)
        elif panel == "storage":
            got = disks.display(rows, w)
        elif panel == "apps":
            got = [(k, t+(" "*max(1, w-len(t)-len(k))+k if k else "")) for k, t in lucy_apps.display(samples.values.get(m.applications), w)[0]]
        elif panel == "access":
            got = services.display(tuple(rows), tuple(samples.values.get(m.exit_log, ())), tuple(getattr(samples, "exit_seen", {}).items()), w)
        else:
            rows = [(k, overview.SERIAL_HIDDEN if k == "Serial" else v) for k, v in rows]   # masked, as the overview's zoom
            got = [(k, f"{k}  {v}" if k else v) for k, v in overview.wrapped_rows(overview.grouped_details(panel, rows), w)]
        for key, text in got:
            heading = isinstance(key, str) and key.startswith("── ")
            out.append((fit(key if heading else str(text), w),
                        "head" if heading or key in ("header", "@head", "@CPU", "@RAM", "@GPU") else
                        "yellow" if key in ("alert", "exposed") or overview.issue_status(str(text)) else "norm"))   # B62: reachable from the network
    return out


def read_logs():
    """The Logs tile's store read (on the pool), whether or not a Logs view is open: the log summary's state line and
    newest summary (lucy/log_summary.py latest(), from task_results), above the newest system log lines the collector
    published; with no published lines yet, the newest entries of the plan 19 journal (errors and findings included)."""
    import lucytop.lucy.log_summary as lucy_log_summary
    import lucytop.plane.journal as lucy_journal
    import lucytop.plane.store as lucy_store
    with lucy_store.connect() as db:
        got = lucy_log_summary.latest(db, lines=LOG_LINES)
    if got["lines"]:
        return got
    items = lucy_journal.timeline(0, limit=LOG_LINES)
    lines = [f"{time.strftime('%H:%M', time.localtime(i['at']))} {i['source']} {' '.join(str(i['text'] or '').split())}"
             for i in items]
    at = max([a for a in (got["at"], items[-1]["at"] if items else None) if a is not None], default=None)
    return dict(got, lines=lines, at=at, journal=True)   # LucyTop's own readable lines: shown even with no summary


def panel_zoom(panel):
    """A panel tile's zoom (Enter, a click on its title, a double click): the original overview zoomed on the panel
    (ui/overview.overview, args.modal), in this terminal, with its keys and detail views unchanged (1-7 panels, N
    Connections, M/D the monitor and report, L logs, I / H the Inspector, Enter on a row, clicks on its links); C (a
    second Claude in this pane) is refused: F4 shows Lucy. Leaving the zoom (Esc, q, a click on its title) returns."""
    def run(screen, read_key):
        return overview.overview(screen, _stage1_args(panel=panel, modal=True,
                                                      leaders_first=bool(lucy_config.get("ui.home.zoom_leaders_first"))),
                                 read_key, _open_view)
    run.panel = panel
    run.label = f"the {overview.PANELS[panel][0]} zoom"
    return run


def _stage1_args(**more):
    """The argparse namespace the stage-1 views (overview, cli.open_view, cli.monitor) read, standalone (never the
    old main-pane mode, which drove the Rail and other panes)."""
    import argparse
    return argparse.Namespace(**{"panel": None, "verbose": False, "home": True,
                                 "view": "ports", "filter": "", "interval": lucy_config.get("intervals.default_refresh"), **more})


def _open_view(screen, args, key):
    """cli.open_view for a view run inside Home: C (a second Claude in this pane) and B (Lazy) are refused."""
    import lucytop.cli as lucy_cli
    if key in ("C", "B"):
        return "F4 shows Lucy in the AI column" if key == "C" else "F5 goes to Lazy"
    if key == "D":   # B32: D is the Dashboard on Home, never the Report inside its views (M, then 4)
        return str(lucy_config.get("ui.home.report_hint"))
    return lucy_cli.open_view(screen, args, key)


def classic_dashboard(pinned=None):
    """D: the classic dashboard, the unchanged stage-1 overview with all seven panels and every stage-1 key (1-7, Z,
    V, S, R, [ ], M monitor 1-4 (4 the report; D is the Dashboard on Home), L logs, N connections, I / H the Inspector, clicks on its links), in this
    terminal; q returns to the grid. pinned: a program pinned from Home's Inspector (F)."""
    def run(screen, read_key):
        return overview.overview(screen, _stage1_args(pinned=pinned), read_key, _open_view)
    run.label = "the classic dashboard"
    return run


def monitor_view(screen, read_key):
    """M: the stage-1 Monitor (1 ports, 2 processes, 3 services, 4 report; sort, filter, Enter or a click inspects a
    PID), embedded: Esc returns."""
    return _open_view(screen, _stage1_args(read_key=read_key), "M")   # its F3/F6/F7 leave it (beta B36)


monitor_view.label = "the Monitor"


def logs_zoom(screen, read_key):
    """The Logs tile's zoom (Enter, F7): the Logs view with its Live summary, following the collector's batches (the
    full summary and its history); it never publishes, the collector is the one source."""
    from lucytop.ui.system_log import view
    return view(screen, read_key, None, True, publish=False)
logs_zoom.label = "the Logs"


class Home:
    """State and keys for the Home grid. tick() and key() never wait on I/O; the view loop runs the modal views."""
    help_top = help_len = help_body = 0   # F1: its first visible line, its lines and its rows at the last draw

    def __init__(self, pool=None, clock=time.monotonic, samples=None, specs=None, read=read_logs):
        self.pool, self.clock, self.read = pool or ThreadPoolExecutor(max_workers=2), clock, read
        self.specs = specs or tiles()
        self.names = [t["name"] for t in self.specs]
        if samples is None:
            import lucytop.plane.readers as lucy_plane
            jobs = {j for t in self.specs for j in tile_jobs(t)}
            samples = lucy_plane.ApiSamples(jobs, reader="home", clock=clock)
        self.samples = samples
        self.pending = {}           # slot -> (future, done): background reads, swapped in by tick()
        self.focus = self.names[0] if self.names else None
        self.zoomed, self.pinned, self.held, self.help = None, False, False, False
        self.offset = 0
        self.logs, self.logs_due = None, 0.0
        self.paused = False         # the global pause (F12), read on the pool with the logs: the header's banner (B33)
        self.offline = False        # the voices' provider unavailable (B48), read with the pause: "AI offline" in the header
        self.modal = None           # fn(screen, read_key) the view loop runs next (Logs, Connections, the explorer)
        self.scroll = {}            # tile -> first card row shown (the wheel over a tile with "+N more")
        self.message = "; ".join(keys.check())   # once, at this view's start (keys.notice() shows in the header too)
        self.opened = clock()       # B10: the busy marks' clock (a tile waiting for its first reading)
        self.guide = None           # the first-steps strip: None until read (on the pool), then shown or not
        self.pending["guide"] = (self.pool.submit(guide_shown), self._guide)
        self.own, self.own_due = None, 0.0   # B57: LucyTop's own CPU and memory (ps, on the pool), in the header
        import os
        self.pane = os.environ.get("TMUX_PANE")   # @lucy_confirm is set on it while the ⚠ quit shows (B40)
        self.marks = ThreadPoolExecutor(max_workers=1)   # its writes, in order, off the curses thread
        self._confirm = None

    @property
    def confirm(self):
        """The keys.Confirm on screen (B40's ⚠ quit), or None; setting it marks or clears @lucy_confirm on this pane,
        so MCP refuses a voice's keys and clicks meanwhile (as the console does)."""
        return self._confirm

    @confirm.setter
    def confirm(self, value):
        if value is not self._confirm and self.pane:
            import lucytop.ui.console as lucy_console
            pane, text = self.pane, None if value is None else value.text

            def job():
                try:
                    import lucytop.ui.control as lucy_control
                    lucy_control.tmux_call("set-option", *(("-pu", "-t", pane, lucy_console.CONFIRM_OPTION) if text is None else
                                           ("-p", "-t", pane, lucy_console.CONFIRM_OPTION, text[:lucy_console.CONFIRM_CAP])),
                                           timeout=float(lucy_config.get("ui.marks_timeout")))
                except Exception:
                    pass   # unset: MCP still reads the never-clipped ⚠ marker on screen
            try:
                self.marks.submit(job)
            except RuntimeError:
                pass
        self._confirm = value

    def ask_quit(self):
        """B40: q at the top of Home, Q anywhere, or a modal view's Q: the ⚠ quit (y detaches; nothing closes)."""
        import lucytop.ui.control as lucy_control
        self.help = False
        self.confirm = lucy_control.quit_confirm()

    def close(self):
        self.confirm = None
        self.marks.shutdown(wait=False)
        if hasattr(self.samples, "close"):
            self.samples.close()
        for pool in {self.pool, getattr(self.samples, "pool", None)} - {None}:
            pool.shutdown(wait=False, cancel_futures=True)

    def tick(self):
        """Swap in finished reads and start due ones (on the pool). Space (hold) freezes the readings."""
        for slot, (future, done) in list(self.pending.items()):
            if future.done():
                del self.pending[slot]
                try:
                    done(future.result(), None)
                except Exception as exc:
                    done(None, exc)
        if self.held or lucy_busy.drilling(self.opened, self.clock):   # B10's drill holds the first reads back
            return
        self.samples.tick()
        now = self.clock()
        if "logs" in self.names and "logs" not in self.pending and now >= self.logs_due:
            self.logs_due = now+float(lucy_config.get("collector.beat_seconds"))
            self.pending["logs"] = (self.pool.submit(self.read), self._logs)
        if "own" not in self.pending and now >= self.own_due:   # B57: LucyTop's own use, every ui.home.own_seconds
            self.own_due = now+float(lucy_config.get("ui.home.own_seconds", 10) or 10)
            import lucytop.plane.statusline as lucy_statusline
            self.pending["own"] = (self.pool.submit(lucy_statusline.own_usage), lambda got, error: setattr(self, "own", got if error is None else None))
        if "pause" not in self.pending and now >= getattr(self, "pause_due", 0.0):
            self.pause_due = now+float(lucy_config.get("collector.beat_seconds"))
            self.pending["pause"] = (self.pool.submit(read_marks), self._pause)

    def _pause(self, got, error):
        if error is None:
            self.paused, self.offline = (got if isinstance(got, tuple) else (bool(got), False))

    def _guide(self, got, error):
        self.guide = bool(got) if error is None else self.guide

    def toggle_guide(self):
        """G or the strip's ✕: show or hide the first-steps strip, remembered on the pool (never on the key)."""
        self.guide = not self.guide
        shown = self.guide
        if "guide_save" not in self.pending:
            self.pending["guide_save"] = (self.pool.submit(remember_guide, shown),
                                          lambda got, error: setattr(self, "message", f"not remembered: {error}") if error else None)

    def _logs(self, got, error):
        if error is None:
            self.logs = got
        else:
            self.logs = dict(self.logs or {}, status=f"Logs unavailable — {type(error).__name__}")

    # ---- zoom and pin
    def zoom(self, name):
        """Zoom tile name over the grid: a panel tile in place, Logs and Connections as their own existing views."""
        if name not in self.names:
            return
        self.focus, self.zoomed, self.offset = name, name, 0
        spec = _spec(name, self.specs)
        source = spec["source"]
        if not source and spec["panels"]:
            self.modal = panel_zoom(spec["panels"][0])
        elif source == "logs":
            self.modal = logs_zoom
        elif source == "connections":
            import functools,lucytop.jobs.connections as lucy_connections
            job = lucy_connections.connections   # the view paints the grid's stored reading at once, then refreshes
            self.modal = functools.partial(lucy_connections.view, initial=(getattr(self.samples, "values", {}).get(job), getattr(self.samples, "collected", {}).get(job)))
            self.modal.label = "Connections"

    def unzoom(self):
        self.zoomed, self.pinned, self.offset = None, False, 0

    def grid(self):
        """F6 / a refresh back to the grid: a pinned zoom stays."""
        if not self.pinned:
            self.unzoom()

    def modal_done(self):
        """A modal zoom view returned (its own Esc/q): back to the grid."""
        self.unzoom()

    def key(self, ch):
        """Handle one key; returns True when the screen changed. Never does I/O."""
        self.message = ""
        if self.confirm is not None:   # the ⚠ takes the next key: y acts, any other key (a click too) cancels
            if isinstance(ch, tuple) and (tuple(ch)+(0, 0))[1] != 0:
                return True   # the wheel never answers a ⚠
            confirm, self.confirm = self.confirm, None
            self.message = "" if keys.answer(confirm, ch) else "cancelled"
            return True
        if ch == "Q":                  # B40: Q quits from anywhere on Home, behind the ⚠ (detach only)
            self.ask_quit()
            return True
        at = lucy_help.scrolled(self.help_top, ch, "home", self.help_len, self.help_body) if self.help and isinstance(ch, tuple) else None
        if at is not None:   # the wheel scrolls F1
            self.help_top = at
            return True
        if isinstance(ch, tuple):   # a mouse click: an unpinned zoom returns to the grid, a pinned one stays
            if self.zoomed:
                if not self.pinned:
                    self.unzoom()
            else:
                return self._click(ch)
            return True
        if keys.name(ch) == "F1":
            self.help, self.help_top = not self.help, 0
            return True
        if self.help:
            at = lucy_help.scrolled(self.help_top, ch, "home", self.help_len, self.help_body)
            if at is not None:
                self.help_top = at
                return True
            self.help = False
            return True
        fkey = keys.lookup("fkeys", ch) if keys.name(ch) in keys.FKEYS else None
        if fkey in ("connections", "logs"):   # F3 / F7 (sent by the root binding): zoom that tile
            name = next((t["name"] for t in self.specs if t["source"] == fkey), None)
            if name:
                self.unzoom()
                self.zoom(name)
            return True
        if fkey == "grid":                     # F6: the grid (a pinned zoom stays)
            self.grid()
            return True
        if fkey == "home":                     # F2 Home: always the grid, a pinned zoom too (B32)
            self.unzoom()
            return True
        verb = keys.lookup("home", ch)
        nav = keys.navigation("home", ch)
        if nav:                                # B8: PgUp/PgDn, Home/End, g/G in the zoom and on the focused tile
            self._nav(nav)
            return True
        if verb == "window":                   # B9: w pops the focused tile (its zoom) out in a new terminal window
            self.popout()
            return True
        if verb == "ask":                      # ?: ask Lucy about the focused tile, typed into her input (no Enter)
            self.ask(f"about the {self.zoomed or self.focus} tile: ")
            return True
        if self.zoomed:
            if verb in ("back", "quit"):
                self.unzoom()
            elif verb == "pin":
                self.pinned = not self.pinned
                self.message = "pinned: a refresh or a click keeps this zoom" if self.pinned else "unpinned"
            elif ch in (curses.KEY_DOWN, curses.KEY_UP):
                self.offset = max(0, self.offset+(1 if ch == curses.KEY_DOWN else -1))
            elif verb == "hold":
                self.held = not self.held
            elif verb == "find":
                self._find()
            return True
        if verb == "quit":                     # B40: q at the top of Home asks to quit (detach only)
            self.ask_quit()
        elif verb == "guide":
            self.toggle_guide()
        elif verb == "open" and self.focus:
            self.zoom(self.focus)
        elif verb == "hold":
            self.held = not self.held
        elif verb == "find":
            self._find()
        elif verb == "pin":
            self.message = "p pins a zoomed tile: Enter zooms first"
        elif verb == "dashboard":
            self.modal = classic_dashboard()
        elif verb == "monitor":
            self.modal = monitor_view
        elif verb == "inspect":
            self._inspect(QUERIES.get(self._panel(), ""))
        elif verb == "tree":
            self._inspect("tree:")
        elif verb in ("terminate", "kill"):
            self.message = "t stops and K kills the selected process in the Inspector (I); F3 → t / k in Connections"
        elif ch in ("\t", curses.KEY_RIGHT, curses.KEY_LEFT, curses.KEY_DOWN, curses.KEY_UP) and self.names:
            self._move(ch)
        return True

    def busy_mark(self, spec):
        """B10: "◐ reading Compute… 0.4 s" past ui.busy.notice_ms while the tile waits for its first reading, else ""."""
        return lucy_busy.mark(f"reading {spec['title']}", self.clock()-self.opened)

    def _nav(self, nav):
        """B8: top/bottom/page_up/page_down: the zoom's lines, else the focused tile's card (clamped when drawn)."""
        if self.zoomed:
            body = max(1, self.body_rows)
            self.offset = {"top": 0, "bottom": 1 << 30}.get(nav, max(0, self.offset+(lucy_scroll.page(body) if nav == "page_down" else -lucy_scroll.page(body))))
            return
        if not self.focus:
            return
        th = next((t[3] for t in self.hits if t[0] == self.focus), 3)
        step = lucy_scroll.page(max(1, th-2))
        now = self.scroll.get(self.focus, 0)
        self.scroll[self.focus] = {"top": 0, "bottom": 1 << 30, "page_up": max(0, now-step), "page_down": now+step}[nav]

    body_rows = 10   # the zoom's body height at the last draw (a page)

    def popout(self):
        """w / the footer's ⧉: the focused tile full size in a new terminal window, a second viewer on the same store
        (ui/popout.py), on the pool; what happened comes back as the message."""
        import lucytop.ui.popout as lucy_popout
        name = self.zoomed or self.focus
        spec = _spec(name, self.specs) if name in self.names else None
        if spec is None:
            self.message = "select a tile first"
            return
        target = spec["source"] or ("panel:"+spec["panels"][0] if spec["panels"] else None)
        if target is None:
            self.message = "nothing to pop out here"
            return

        def done(got, error):
            self.message = lucy_plain.say(error, "home") if error else str(got)
        if "popout" not in self.pending:
            self.pending["popout"] = (self.pool.submit(lucy_popout.open_view, target, spec["title"]), done)

    def ask(self, text):
        """`?`: bring Lucy into Home's AI column and type text into her input without Enter (ui/column.ask_lucy, after
        her pane checks), on the pool; the outcome comes back as the message."""
        import lucytop.ui.column as lucy_column

        def done(got, error):
            self.message = lucy_plain.say(error, "home") if error else "typed into Lucy (no Enter): finish the question there"
        if "ask" not in self.pending:
            self.pending["ask"] = (self.pool.submit(lucy_column.ask_lucy, text, "home"), done)

    def _click(self, ch):
        """A left click, dispatched through click_map() (the map is the truth: what is drawn as clickable is what a
        click does): select:<tile> selects it (a second click within ui.mouse.double_click_ms zooms it),
        zoom:<tile> zooms it (its ▸ title), key:<name> presses that key (a footer button). Off the map nothing
        happens."""
        _, button, x, y = (tuple(ch)+(0, 0, 0, 0))[:4]
        if button in (64, 65):   # the wheel: scroll the tile under the pointer by ui.mouse.wheel_lines a notch; a
            # trackpad burst coalesced by cli.read_key (a cli.Wheel) carries .steps notches
            under = next((a for row, c0, c1, a in self.click_map() if row == y and c0 <= x < c1), "")
            kind, _, name = under.partition(":")
            if kind in ("zoom", "select"):
                step = int(lucy_config.get("ui.mouse.wheel_lines", 3) or 3)*max(1, int(getattr(ch, "steps", 1)))
                self.scroll[name] = max(0, self.scroll.get(name, 0)+(step if button == 65 else -step))
            return True
        if button != 0:
            return True
        action = next((a for row, c0, c1, a in self.click_map() if row == y and c0 <= x < c1), None)
        if action is None:
            return True
        kind, _, arg = action.partition(":")
        if kind == "key":
            return self.key(KEYS_BY_NAME.get(arg, arg))
        now, (last, at) = self.clock(), self.last_click
        self.focus, self.last_click = arg, (arg, now)
        if kind == "zoom" or last == arg and now-at <= float(lucy_config.get("ui.mouse.double_click_ms"))/1000:
            self.last_click = (None, 0.0)
            self.zoom(arg)
        return True

    def click_map(self):
        """[(row, col0, col1, action)] for the last drawn screen: zoom:<tile> on a tile's ▸ title, select:<tile> on
        its body, key:<name> on each footer button (the shared contract with the console and the Mind window)."""
        return list(self._map)

    def hit(self, ch):
        """(tile name, on its title) under a left click, from click_map(); (None, False) off every tile."""
        _, button, x, y = (tuple(ch)+(0, 0, 0, 0))[:4]
        action = next((a for row, c0, c1, a in self.click_map() if row == y and c0 <= x < c1), "") if button == 0 else ""
        kind, _, name = action.partition(":")
        return (name, kind == "zoom") if kind in ("zoom", "select") else (None, False)

    hits = ()                 # (tile name, top, left, height, width, title width) on screen, from the last draw
    titles = {}               # tile name -> (row, col0, col1) of its drawn ▸ title, from the last draw
    _map = ()                 # click_map() of the last draw
    last_click = (None, 0.0)  # (tile, clock) of the last click, for the double click
    list_top = 0              # first tile shown when the tiles are one line each and do not all fit

    def _panel(self):
        spec = _spec(self.focus, self.specs) if self.focus in self.names else None
        return (spec["panels"][0] if spec["panels"] else spec["source"]) if spec else None

    def _inspect(self, query, typing=False):
        """I, H, /: the Inspector (ui/explorer, unchanged) with allow_pin; a program pinned there (F) opens the classic
        dashboard pinned to it, as stage 1 did."""
        home = self

        def explore(screen, read_key):
            import lucytop.ui.explorer as lucy_explorer
            got = lucy_explorer.explore(screen, read_key, query, typing, allow_pin=True)
            if isinstance(got, tuple) and got[0] == "pin":
                home.modal = classic_dashboard(got[1])
            return got
        explore.label = "the process tree" if query == "tree:" else "the Inspector"
        self.modal = explore

    def _find(self):
        self._inspect("", True)

    def _move(self, ch):
        cols = self.layout_cols or 1
        i = self.names.index(self.focus)
        step = {curses.KEY_RIGHT: 1, "\t": 1, curses.KEY_LEFT: -1, curses.KEY_DOWN: cols, curses.KEY_UP: -cols}[ch]
        self.focus = self.names[(i+step) % len(self.names)]

    layout_cols = 0

    # ---- drawing: rows of (text, style) or (text, [(piece, style)]) for control.draw
    def render(self, h, w):
        w = max(1, w-1)   # curses never writes the last column
        state = "HELD" if self.held else "LIVE"
        if self.zoomed:
            spec = _spec(self.zoomed, self.specs)
            head = f" ▾ {spec['title']} · {age_mark(spec, self.samples, self.logs)}{'  📌 pinned' if self.pinned else ''}"
            hint = self.message or "Esc back  p pin  ↑↓ scroll  / find  F1 help"
        else:
            head, hint = f" Home  {state}", self.message or keys.notice() or ""
            if self.offline:   # B48: the short form of the offline banner
                head += "  · "+str(lucy_config.get("llm.offline.short"))
            if self.own:       # B57: LucyTop's own CPU and memory, said where you look first
                import lucytop.plane.statusline as lucy_statusline
                full = "  · "+lucy_statusline.own_text(self.own)
                head += full if len(head)+len(full) <= w-1 else "  · "+lucy_statusline.own_text(self.own, short=True)   # never cut
        head, hint = overview.fit_header(head, hint, w+1, back=False)
        out = [(head.ljust(max(0, w-len(hint)))+hint, "head")]
        self._map, self.hits, self.titles = (), (), {}
        foot = self._footer(w) if h >= 3 and not self.zoomed else None
        if self.confirm is not None and h >= 2:   # B40: the ⚠ question replaces the footer; its marker is never clipped
            import lucytop.ui.console as lucy_console
            text = (lucy_console.MARK+fit(lucy_console.question(self.confirm.text).removeprefix("⚠").strip(),
                                         max(0, w-len(lucy_console.MARK))))[:w]
            foot = (text, [(text, "yellow")], [])
        tip = self._tip(w) if foot is not None and h >= int(lucy_config.get("ui.home.hint_min_rows", 10) or 10) else None
        banner = self.paused and not self.zoomed and h >= 8   # what F12 paused and what still works (beta B33)
        # the strip wraps, never cut (the newcomer's first screen wins): it takes every line it needs, the grid keeping one
        # row at least; with too few rows left for boxes the tiles fall to one line each (_grid's list)
        room = h-1-(foot is not None)-(tip is not None)-bool(banner)-1
        strip = self._strip(w, room) if self.guide and not self.zoomed and not self.help and h >= 8 else None
        body = h-1-(foot is not None)-(len(strip[3]) if strip is not None else 0)-(tip is not None)-bool(banner)
        extra = ()
        if banner:   # its own line under the header, above the first-steps strip
            out.append((fit(" "+str(lucy_config.get("ui.pause_words.banner")), w), "warn"))
        if strip is not None:   # the first-steps strip under the header: plain text, and its ✕ button (key:G)
            text, pieces, (c0, c1, name), more = strip
            extra = ((len(out), c0, c1, "key:"+name),)
            out.append((text, pieces))
            out += [(t, "yellow") for t in more[1:]]   # wrapped, never cut (B56: it says what runs and what waits)
        if self.help:
            notice = keys.notice()
            got = [(fit("  "+t, w), "norm") for t in ([notice, ""] if notice else [])+lucy_help.lines("home", w-2)]
            self.help_len, self.help_body = len(got), body
            self.help_top, got = lucy_help.window(got, self.help_top, body)
            out += got
        elif self.zoomed:
            lines = zoom_lines(self.zoomed, self.samples, w-2, self.specs) if not _spec(self.zoomed, self.specs)["source"] else []
            self.offset, self.body_rows = max(0, min(self.offset, len(lines)-body)), body
            out += [(" "+t, s) for t, s in lines[self.offset:self.offset+body]]
        else:
            shift = len(out)-1   # the grid starts under the header (and the strip)
            out += self._grid(body, w)
            self.hits = tuple((name, top+shift, left, th, tw, title_w) for name, top, left, th, tw, title_w in self.hits)
            self.titles = {name: (row+shift, c0, c1) for name, (row, c0, c1) in self.titles.items()}
            # What looks clickable is what clicks (B3): a tile's ▸ title (exactly its drawn span) zooms it, listed first
            # so the first match wins; the rest of the tile (its border, age and body) selects it.
            self._map = tuple((row, c0, c1, "zoom:"+name) for name, (row, c0, c1) in self.titles.items()) + \
                tuple((top+r, left, left+tw, "select:"+name) for name, top, left, th, tw, _ in self.hits for r in range(th))
        if foot is not None:
            while len(out) < h-1-(tip is not None):
                out.append(("", "norm"))
            text, pieces, buttons = foot
            out = out[:h-1-(tip is not None)]+([tip] if tip is not None else [])+[(text, pieces)]
            self._map += tuple((h-1, c0, c1, "key:"+name) for c0, c1, name in buttons)
        self._map = extra+self._map
        return out[:h]

    def _strip(self, w, room=0):
        """The first-steps strip (B5, ui.home.guide): (text, pieces, (col0, col1, key name), lines); only its ✕ button
        acts. It wraps at words (core/text.flow), the ✕ on the first: as many lines as it needs within room (the rows left
        over the grid's last one), at least ui.home.guide_lines; cut with … only when even that is too few."""
        from lucytop.core.text import flow
        name = next((k for k, v in {**keys.table().get("common", {}), **keys.table().get("home", {})}.items() if v == "guide"), None)
        label = f" {lucy_config.get('ui.home.guide_button', '✕ hide')} "
        if not name or w < len(label)+8:
            return None
        lines = flow(str(lucy_config.get("ui.home.guide", "")), w-len(label)-2, lead=" ", hang=3,
                     limit=max(int(lucy_config.get("ui.home.guide_lines", 3) or 3), room), more="…") or [""]
        if len(lines) > room//2 and lucy_config.get("ui.home.guide_short"):   # a short pane keeps its tiles (b2 item 2)
            lines = flow(str(lucy_config.get("ui.home.guide_short")), w-len(label)-2, lead=" ", hang=3, limit=2, more="…") or [""]
        text = fit(lines[0], w-len(label)-1).ljust(w-len(label)-1)+" "
        return text+label, [(text, "yellow"), (label, "button")], (len(text), len(text)+len(label), name), lines

    def _tip(self, w):
        """The dim line over the footer naming what the selected tile does (B3, ui.home.hint); plain, never clickable."""
        spec = _spec(self.focus, self.specs) if self.focus in self.names else None
        if spec is None:
            return None
        binds = keys.table()
        mine = {**binds.get("common", {}), **binds.get("home", {})}
        key = lambda verb: next((k for k, v in mine.items() if v == verb), "?")
        fkey = keys.fkey(spec["source"]) if spec["source"] else None
        try:
            also = str(lucy_config.get("ui.home.hint_fkey", "")).format(fkey=fkey) if fkey else ""
            text = str(lucy_config.get("ui.home.hint", "")).format(title=spec["title"], open=key("open"), inspect=key("inspect"),
                                                            ask=key("ask"), also=also)
        except (KeyError, IndexError, ValueError):
            text = spec["title"]
        return (fit(" "+text, w), "dim")

    def _footer(self, w):
        """The footer's buttons, one per Home verb in ui.home.buttons with the key the table binds to it (F1 for
        help): (text, pieces, [(col0, col1, key name)]). Each button is clickable and presses its key."""
        binds = keys.table()
        home = {**binds.get("common", {}), **binds.get("home", {})}
        out, pieces, buttons, x = "", [], [], 0
        for verb, label in (lucy_config.get("ui.home.buttons", {}) or {}).items():
            name = keys.fkey("help") if verb == "help" else next((k for k, v in home.items() if v == verb), None)
            if not name:
                continue
            text = f" {name} {label} "
            if x+len(text) > w:
                break
            pieces += [(text, "button"), (" ", "norm")]
            buttons.append((x, x+len(text), name))
            x += len(text)+1
        text = "".join(p for p, _ in pieces)
        return fit(text, w), pieces, buttons

    def _grid(self, h, w):
        n = len(self.specs)
        if not n:
            return [("No tiles: ui.home.tiles is empty", "dim")]
        min_w = int(lucy_config.get("ui.home.min_tile_w"))
        cols = max(1, min(math.ceil(math.sqrt(n)), w//max(1, min_w)))   # 6 tiles: 3x2, 9 tiles: 3x3
        rows = math.ceil(n/cols)
        th = h//rows
        self.layout_cols = cols
        if th < 3:   # too short for boxes: one line per tile, a list that scrolls to keep the selected tile shown
            self.layout_cols = 1
            at = self.names.index(self.focus) if self.focus in self.names else 0
            self.list_top = max(0, min(self.list_top, at, n-h), at-h+1)
            shown = self.specs[self.list_top:self.list_top+h]
            tw = self._title_w(w)
            self.hits = tuple((t["name"], 1+i, 0, 1, w, tw) for i, t in enumerate(shown))
            self.titles = {t["name"]: (1+i, 0, tw) for i, t in enumerate(shown)}
            return [self._line(t, w, tw) for t in shown]
        widths = [w//cols+(1 if c < w % cols else 0) for c in range(cols)]
        self.hits = tuple((t["name"], 1+r*th, sum(widths[:c]), th, widths[c], widths[c])
                          for r in range(rows) for c, t in enumerate(self.specs[r*cols:(r+1)*cols]))
        out = []
        for r in range(rows):
            boxes = [self._box(t, widths[c], th) for c, t in enumerate(self.specs[r*cols:(r+1)*cols])]
            for c, t in enumerate(self.specs[r*cols:(r+1)*cols]):   # the ▸ title's drawn span (its piece in the top border)
                top = boxes[c][0]
                if len(top) == 3:
                    x0 = sum(widths[:c])+len(top[0][0])
                    self.titles[t["name"]] = (1+r*th, x0, x0+len(top[1][0]))
            for y in range(th):
                segments = [seg for box in boxes for seg in box[y]]
                out.append(("".join(p for p, _ in segments), segments))
        return out

    def _title_w(self, w):
        return min(max(len(t["title"]) for t in self.specs)+8, max(12, w//3))

    def _line(self, spec, w, tw):
        """One tile on one line: its title (▸: it opens; highlighted when selected) then its first card row,
        truncated per column (never a summary)."""
        focus = spec["name"] == self.focus
        title = fit(f"▸ {spec['title']} {age_mark(spec, self.samples, self.logs)}", tw-1).ljust(tw-1)+" "
        rest = max(0, w-tw)
        first = tile_rows(spec["name"], self.samples, rest, 1, self.logs, self.specs) if rest else []
        mark = self.busy_mark(spec) if rest and waiting(spec, self.samples, self.logs) else ""
        if mark:   # B10
            first = [[(fit(mark, rest).ljust(rest), "yellow")]]
        pieces = [(title, "title_on" if focus else "title")]+(first[0] if first else [(" "*rest, "norm")])
        return ("".join(p for p, _ in pieces), pieces)

    def _box(self, spec, w, h):
        """A tile: its top border carries the title (▸ and underlined: a click on it zooms; reversed when selected),
        the body the original card's rows."""
        focus = spec["name"] == self.focus
        tl, tr, bl, br, side, bar = "┏┓┗┛┃━" if focus else "┌┐└┘│─"
        edge = "head" if focus else "grey"
        age, faded = f" {age_mark(spec, self.samples, self.logs)} ", tile_stale(spec, self.samples, self.logs)
        title = fit(f"▸ {spec['title']}", max(0, w-6-len(age)))
        if w >= 6+len(age) and title:
            top = [(tl+bar+" ", edge), (title, "title_on" if focus else "title"),
                   (" "+bar*max(0, w-5-len(title)-len(age))+age+tr, edge)]
        else:
            top = [((tl+bar*max(0, w-2)+tr)[:w], edge)]
        inner = max(1, w-4)
        body = tile_rows(spec["name"], self.samples, inner, h-2, self.logs, self.specs, self.scroll)
        if waiting(spec, self.samples, self.logs):   # B10: what it waits for and the time, in place of "Sampling…"
            mark = self.busy_mark(spec)
            if mark:
                body = [[(fit(mark, inner).ljust(inner), "yellow")]]+body[1:]
        rows = [top]
        for j in range(h-2):
            line = body[j] if j < len(body) else [(" "*inner, "norm")]
            if faded:   # a stale tile dims (beta B30)
                line = [(t, "dim") for t, _ in line]
            rows.append([(side+" ", edge), *line, (" "+side, edge)])
        rows.append([((bl+bar*max(0, w-2)+br)[:w], edge)])
        return rows


def text(home, h, w):
    """The rendered screen as plain lines (goldens, MCP read_pane)."""
    return [t for t, _ in home.render(h, w)]


LEAVES = ("home", "grid", "connections", "logs")   # F2, F6, F3, F7 inside a modal zoom: leave it, then act as on the grid


class _Leave(BaseException):
    """An F-key in LEAVES read inside a modal zoom (BaseException: a view's own `except Exception` never keeps it)."""
    def __init__(self, key):
        super().__init__(key)
        self.key = key


def modal_keys(read_key):
    """read_key for a modal zoom: F6 (the grid), F3 and F7 leave the modal view (raising _Leave)."""
    def read(screen):
        key = read_key(screen)
        if keys.name(key) in keys.FKEYS and keys.lookup("fkeys", key) in LEAVES:
            raise _Leave(key)
        return key
    return read


def view(screen, read_key, home=None):
    """The Home pane loop: tick, draw, one key; a modal zoom (Logs, Connections, the explorer) runs in this
    terminal and returns to the grid (its own Esc/q, or F6; F3/F7 leave it for that tile's zoom). The terminal's
    keypad mode is restored after it (Connections turns it off). home is injectable for tests."""
    import lucytop.ui.control as lucy_control
    import lucytop.plane.freeze as lucy_freeze
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    screen.timeout(200)
    home = home or Home()
    styles = lucy_control.palette()
    mouse = mouse_on()   # B7: without it tmux keeps every click (it forwards only to a pane that asked for the mouse)
    try:
        while True:
            with lucy_freeze.watch("home", "tick"):   # the freeze log (B-16): measured and recorded only
                home.tick()
            with lucy_freeze.watch("home", "draw"):
                lucy_control.draw(screen, home, styles)
            try:
                key = read_key(screen)
            except curses.error:
                continue
            with lucy_freeze.watch("home", "key"):
                home.key(key)
            while home.modal:
                job, home.modal, leave = home.modal, None, None
                mark_modal(getattr(job, "label", None) or "a view")   # MCP refuses a voice's keys and clicks on Home meanwhile
                demand = keep_demand(home.samples)   # the tiles stay fresh behind the modal (beta B30)
                try:
                    if job(screen, lucy_freeze.keys("home:"+str(getattr(job, "label", None) or "modal"), modal_keys(read_key))) == "quit":
                        home.ask_quit()   # B40: Q in a zoom, the Inspector or the classic dashboard: back here, then the ⚠
                except _Leave as got:
                    leave = got.key
                except Exception as exc:
                    home.message = lucy_plain.say(exc, "home")
                finally:
                    demand.set()
                    if home.zoomed:
                        home.modal_done()
                    try:
                        screen.keypad(True)
                    except curses.error:
                        pass
                    screen.timeout(200)
                    screen.clear()
                    if not home.modal:
                        mark_modal(None)
                    styles = lucy_control.palette()   # the stage-1 views re-initialise the colour pairs
                    if mouse:
                        lucy_control.mouse_mode(True)   # a modal view (Connections, the overview) turns it off on its way out
                if leave is not None:
                    home.key(leave)   # F6: the grid; F3/F7: that tile's zoom (the next modal)
    finally:
        if mouse:
            lucy_control.mouse_mode(False)
        home.close()


MODAL_OPTION = "@lucy_modal"   # lucy/mcp.py MODAL_OPTION: set on this pane while a modal view runs in it
LIVE_TITLE = "@lucy_live_title"   # B69: the frame's title while a modal view runs (lazy/header.LIVE_TITLE, cli.BORDER_FORMAT)


def modal_title(label):
    """B69: a modal view's name for the frame: its label without "the", first letter up ("the Logs" -> "Logs")."""
    text = str(label or "").removeprefix("the ").strip()
    return text[:1].upper()+text[1:]


def mark_modal(label):
    """Set (label) or clear (None) @lucy_modal on this pane: a voice cannot see a modal view (read_pane renders the
    grid), so MCP's dashboard_key/click on Home refuse everything while it is set or unreadable. One tmux call bounded
    by ui.marks_timeout; nothing outside tmux (no TMUX_PANE)."""
    import os
    pane = os.environ.get("TMUX_PANE")
    if not pane:
        return
    import lucytop.ui.control as lucy_control
    # B69: the pane's frame names the view on screen (@lucy_live_title, cli.BORDER_FORMAT), never "Home" over Logs
    title = str(lucy_config.get("ui.home.modal_title", "{view}")).format(view=modal_title(label)) if label else None
    try:
        lucy_control.tmux_call("set-option", "-p", "-t", pane, *((MODAL_OPTION, label) if label else ("-u", MODAL_OPTION)),
                               ";", "set-option", "-p", "-t", pane, *((LIVE_TITLE, title) if title else ("-u", LIVE_TITLE)),
                               timeout=float(lucy_config.get("ui.marks_timeout")))
    except Exception:
        pass   # best effort: a mark that could not be set leaves the grid's own guards


def mouse_on():
    """Ask the terminal (tmux) for mouse reports, SGR coordinates (ui/control.MOUSE_ON), when stdout is a terminal.
    Returns whether it did."""
    import sys
    import lucytop.ui.control as lucy_control
    try:
        if not sys.stdout.isatty():
            return False
    except (AttributeError, ValueError):
        return False
    lucy_control.mouse_mode(True)
    return True
