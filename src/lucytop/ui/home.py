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
import lucytop.core.keys as keys
import lucytop.jobs.metrics as m
import lucytop.ui.help as lucy_help
import lucytop.ui.overview as overview
from lucytop.core.text import fit

SOURCES = ("logs", "connections")   # tiles that are not ui.panels; their zoom is a whole existing view
LOG_LINES = 12                      # newest log lines the Logs tile keeps from the store


def tiles():
    """[{name, title, panels, source, first}] from ui.home.tiles; unknown panels are dropped, never guessed."""
    out = []
    for t in lucy_config.get("ui.home.tiles") or []:
        panels = [p for p in t.get("panels") or [] if p in overview.PANELS]
        source = t.get("source") if t.get("source") in SOURCES else None
        if panels or source:
            out.append({"name": str(t["name"]), "title": str(t.get("title") or t["name"]), "panels": panels,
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


def tile_age(spec, samples, logs=None):
    """The age of the tile's oldest reading (seconds), or None before the first one."""
    if spec["source"] == "logs":
        return None if not logs or logs.get("at") is None else max(0.0, time.time()-logs["at"])
    ages = [a for a in (samples.age(j) for j in tile_jobs(spec)) if a is not None]
    return max(ages) if ages else None


def _pair(label, value, w):
    label, text = overview.compact_line(label, value, w)
    return fit(label+" "*max(1, w-len(label)-len(text))+text if label else text, w)


def _ordered(rows, first):
    rank = {k: i for i, k in enumerate(first)}
    return sorted(rows, key=lambda r: rank.get(r[0], len(rank)))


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
        lines = logs.get("lines") or []
        out += [fit(t, w) for t in lines[-max(0, h-len(out)):]] if h > len(out) else []
        return (out or [fit(logs.get("status") or "No journal entries yet", w)])[:h]
    panels = spec["panels"]
    share = [h//len(panels)+(1 if i < h % len(panels) else 0) for i in range(len(panels))]
    out = []
    for panel, room in zip(panels, share):
        rows = overview.glance(panel, overview.panel_rows(samples, panel))
        rows = [(k, v) for k, v in _ordered(rows, spec["first"]) if k and str(v) != ""]
        out += [_pair(k, v, w) for k, v in rows[:room]]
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
            got = [(k, t) for k, t in got] + list(services.render_tables(services.process_table(samples.rows(m.workloads)), w))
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
            got = [(k, f"{k}  {v}" if k else v) for k, v in overview.wrapped_rows(overview.grouped_details(panel, rows), w)]
        for key, text in got:
            heading = isinstance(key, str) and key.startswith("── ")
            out.append((fit(key if heading else str(text), w),
                        "head" if heading or key in ("header", "@head", "@CPU", "@RAM", "@GPU") else
                        "yellow" if key == "alert" or overview.issue_status(str(text)) else "norm"))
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
    return dict(got, lines=lines, at=at)


def logs_zoom(screen, read_key):
    """The Logs tile's zoom (Enter, F7): the Logs view with its Live summary, following the collector's batches (the
    full summary and its history); it never publishes, the collector is the one source."""
    from lucytop.ui.system_log import view
    return view(screen, read_key, None, True, publish=False)


class Home:
    """State and keys for the Home grid. tick() and key() never wait on I/O; the view loop runs the modal views."""
    def __init__(self, pool=None, clock=time.monotonic, samples=None, specs=None, read=read_logs):
        self.pool, self.clock, self.read = pool or ThreadPoolExecutor(max_workers=2), clock, read
        self.specs = specs or tiles()
        self.names = [t["name"] for t in self.specs]
        if samples is None:
            import lucytop.plane.readers as lucy_plane
            jobs = {j for t in self.specs for j in tile_jobs(t)}
            samples = lucy_plane.StoreSamples(jobs, reader="home", clock=clock)
        self.samples = samples
        self.pending = {}           # slot -> (future, done): background reads, swapped in by tick()
        self.focus = self.names[0] if self.names else None
        self.zoomed, self.pinned, self.held, self.help = None, False, False, False
        self.offset = 0
        self.logs, self.logs_due = None, 0.0
        self.modal = None           # fn(screen, read_key) the view loop runs next (Logs, Connections, the explorer)
        self.message = "; ".join(keys.check())   # once, at this view's start (keys.notice() shows in the header too)

    def close(self):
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
        if self.held:
            return
        self.samples.tick()
        now = self.clock()
        if "logs" in self.names and "logs" not in self.pending and now >= self.logs_due:
            self.logs_due = now+float(lucy_config.get("collector.beat_seconds"))
            self.pending["logs"] = (self.pool.submit(self.read), self._logs)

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
        source = _spec(name, self.specs)["source"]
        if source == "logs":
            self.modal = logs_zoom
        elif source == "connections":
            import functools,lucytop.jobs.connections as lucy_connections
            job = lucy_connections.connections   # the view paints the grid's stored reading at once, then refreshes
            self.modal = functools.partial(lucy_connections.view, initial=(getattr(self.samples, "values", {}).get(job), getattr(self.samples, "collected", {}).get(job)))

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
        if isinstance(ch, tuple):   # a mouse click: an unpinned zoom returns to the grid, a pinned one stays
            if self.zoomed:
                if not self.pinned:
                    self.unzoom()
            else:
                self._click(ch)
            return True
        if keys.name(ch) == "F1":
            self.help = not self.help
            return True
        if self.help:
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
        verb = keys.lookup("home", ch)
        if verb == "ask":                      # ?: ask Lucy about the focused tile, typed into her input (no Enter)
            self.ask(f"about the {self.zoomed or self.focus} tile: ")
            return True
        if self.zoomed:
            if verb == "back":
                self.unzoom()
            elif verb == "pin":
                self.pinned = not self.pinned
                self.message = "pinned: a refresh or a click keeps this zoom" if self.pinned else "unpinned"
            elif ch in (curses.KEY_DOWN, curses.KEY_UP, curses.KEY_NPAGE, curses.KEY_PPAGE):
                step = 10 if ch in (curses.KEY_NPAGE, curses.KEY_PPAGE) else 1
                self.offset = max(0, self.offset+(step if ch in (curses.KEY_DOWN, curses.KEY_NPAGE) else -step))
            elif verb == "hold":
                self.held = not self.held
            elif verb == "find":
                self._find()
            return True
        if verb == "open" and self.focus:
            self.zoom(self.focus)
        elif verb == "hold":
            self.held = not self.held
        elif verb == "find":
            self._find()
        elif verb == "pin":
            self.message = "p pins a zoomed tile: Enter zooms first"
        elif ch in ("\t", curses.KEY_RIGHT, curses.KEY_LEFT, curses.KEY_DOWN, curses.KEY_UP) and self.names:
            self._move(ch)
        return True

    def ask(self, text):
        """`?`: bring Lucy into Home's AI column and type text into her input without Enter (ui/column.ask_lucy, after
        her pane checks), on the pool; the outcome comes back as the message."""
        import lucytop.ui.column as lucy_column

        def done(got, error):
            self.message = f"not sent: {error}" if error else "typed into Lucy (no Enter): finish the question there"
        if "ask" not in self.pending:
            self.pending["ask"] = (self.pool.submit(lucy_column.ask_lucy, text, "home"), done)

    def _click(self, ch):
        """A click on the grid: select the tile under it; a second click on the same tile within
        ui.mouse.double_click_ms zooms it. The map is the last draw's (self.hits)."""
        _, button, x, y = (tuple(ch)+(0, 0, 0, 0))[:4]
        if button != 0:
            return
        name = next((n for n, top, left, h, w in self.hits if top <= y < top+h and left <= x < left+w), None)
        if name is None:
            return
        now, (last, at) = self.clock(), self.last_click
        self.focus, self.last_click = name, (name, now)
        if last == name and now-at <= float(lucy_config.get("ui.mouse.double_click_ms"))/1000:
            self.last_click = (None, 0.0)
            self.zoom(name)

    hits = ()                 # (tile name, top, left, height, width) on screen, from the last draw
    last_click = (None, 0.0)  # (tile, clock) of the last click, for the double click
    list_top = 0              # first tile shown when the tiles are one line each and do not all fit

    def _find(self):
        def explore(screen, read_key):
            import lucytop.ui.explorer as lucy_explorer
            return lucy_explorer.explore(screen, read_key, "", True)
        self.modal = explore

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
            head = f" ▾ {spec['title']} · {age_text(tile_age(spec, self.samples, self.logs))}{'  📌 pinned' if self.pinned else ''}"
            hint = self.message or "Esc back  p pin  ↑↓ scroll  / find  F1 help"
        else:
            head, hint = f" Home  {state}", self.message or keys.notice() or "Enter zoom  arrows move  / find  F1 help"
        head, hint = overview.fit_header(head, hint, w+1, back=False)
        out = [(head.ljust(max(0, w-len(hint)))+hint, "head")]
        body = h-1
        if self.help:
            notice = keys.notice()
            out += [(fit("  "+t, w), "norm") for t in ([notice, ""] if notice else [])+lucy_help.lines("home", w-2)]
        elif self.zoomed:
            lines = zoom_lines(self.zoomed, self.samples, w-2, self.specs) if not _spec(self.zoomed, self.specs)["source"] else []
            self.offset = max(0, min(self.offset, len(lines)-body))
            out += [(" "+t, s) for t, s in lines[self.offset:self.offset+body]]
        else:
            out += self._grid(body, w)
        return out[:h]

    def _grid(self, h, w):
        n = len(self.specs)
        if not n:
            return [("No tiles: ui.home.tiles is empty", "dim")]
        min_w = int(lucy_config.get("ui.home.min_tile_w"))
        cols = max(1, min(math.ceil(n/2), w//max(1, min_w)))
        rows = math.ceil(n/cols)
        th = h//rows
        self.layout_cols = cols
        if th < 3:   # too short for boxes: one line per tile, a list that scrolls to keep the selected tile shown
            self.layout_cols = 1
            at = self.names.index(self.focus) if self.focus in self.names else 0
            self.list_top = max(0, min(self.list_top, at, n-h), at-h+1)
            shown = self.specs[self.list_top:self.list_top+h]
            self.hits = tuple((t["name"], 1+i, 0, 1, w) for i, t in enumerate(shown))
            return [self._line(t, w) for t in shown]
        widths = [w//cols+(1 if c < w % cols else 0) for c in range(cols)]
        self.hits = tuple((t["name"], 1+r*th, sum(widths[:c]), th, widths[c])
                          for r in range(rows) for c, t in enumerate(self.specs[r*cols:(r+1)*cols]))
        out = []
        for r in range(rows):
            boxes = [self._box(t, widths[c], th) for c, t in enumerate(self.specs[r*cols:(r+1)*cols])]
            for y in range(th):
                segments = [seg for box in boxes for seg in box[y]]
                out.append(("".join(p for p, _ in segments), segments))
        return out

    def _line(self, spec, w):
        focus = spec["name"] == self.focus
        title = f"{'▸' if focus else ' '} {spec['title']} {age_text(tile_age(spec, self.samples, self.logs))}"
        tw = min(max(len(t["title"]) for t in self.specs)+6, max(12, w//3))
        piece = max(8, (w-tw-4)//2)
        values = " · ".join(" ".join(t.split()) for t in tile_lines(spec["name"], self.samples, piece, 2, self.logs, self.specs))
        text = fit(fit(title, tw).ljust(tw)+" "+values, w)
        return (text, [(text, "select" if focus else "norm")])

    def _box(self, spec, w, h):
        focus = spec["name"] == self.focus
        tl, tr, bl, br, side, bar = "┏┓┗┛┃━" if focus else "┌┐└┘│─"
        edge = "head" if focus else "grey"
        age = f" {age_text(tile_age(spec, self.samples, self.logs))} "
        title = fit(f" {spec['title']} ", max(0, w-4-len(age)))
        top = tl+bar+title+bar*max(0, w-3-len(title)-len(age))+age+tr if w >= 4+len(age) else tl+bar*max(0, w-2)+tr
        top = top[:w]
        lines = tile_lines(spec["name"], self.samples, max(1, w-4), h-2, self.logs, self.specs)
        rows = [[(top, edge)]]
        for j in range(h-2):
            text = lines[j] if j < len(lines) else ""
            style = "yellow" if overview.issue_status(text) else "dim" if "Sampling" in text else "norm"
            rows.append([(side+" ", edge), (fit(text, w-4).ljust(w-4), style), (" "+side, edge)])
        rows.append([((bl+bar*max(0, w-2)+br)[:w], edge)])
        return rows


def text(home, h, w):
    """The rendered screen as plain lines (goldens, MCP read_pane)."""
    return [t for t, _ in home.render(h, w)]


LEAVES = ("grid", "connections", "logs")   # F6, F3, F7 inside a modal zoom: leave it, then act as on the grid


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
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    screen.timeout(200)
    home = home or Home()
    styles = lucy_control.palette()
    try:
        while True:
            home.tick()
            lucy_control.draw(screen, home, styles)
            try:
                key = read_key(screen)
            except curses.error:
                continue
            home.key(key)
            while home.modal:
                job, home.modal, leave = home.modal, None, None
                try:
                    job(screen, modal_keys(read_key))
                except _Leave as got:
                    leave = got.key
                except Exception as exc:
                    home.message = f"{type(exc).__name__}: {exc}"
                finally:
                    if home.zoomed and _spec(home.zoomed, home.specs)["source"]:
                        home.modal_done()
                    try:
                        screen.keypad(True)
                    except curses.error:
                        pass
                    screen.timeout(200)
                    screen.clear()
                if leave is not None:
                    home.key(leave)   # F6: the grid; F3/F7: that tile's zoom (the next modal)
    finally:
        home.close()
