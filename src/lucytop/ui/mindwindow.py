"""The Mind window (Track K; owner: "make the bus viewer live and all three should be viewable at the same time"):
tmux window main:Mind with three panes side by side (cli.mind_window builds and heals it), each a curses view of one
live feed:
  mind      the live state of mind: a Mermaid slice of the graph drawn by leaf (the active voice's working set, or f's
            ego graph around one thing), plus Lucy's and Luke's working sets (--mind show), rewritten on mind.* events
  thoughts  the live stream of thought (as --thoughts --follow), newest at the bottom; / sets the voice filter
  bus       a live scrolling event feed (as --bus tail '*'): one masked line per event (time, topic, source, short
            payload); / sets the topic filter (fnmatch, default *), Space pauses/resumes the scroll, ↑↓ select an
            event and Enter shows its full masked JSON
Every feed is driven by bus events (lucy_bus.subscribe, whose poll fallback is the only polling): no timers and no
model calls. Reads run on the subscriber thread (or the feed's one-worker pool after a filter change), never on the
curses thread: key() and render() do no I/O. The same feeds render off-screen for MCP read_pane("mind" | "thoughts" |
"bus") (offscreen()), and the bus feed is what Lucy Control's Running → Event bus row opens in the leaf pane.
Keys: the grammar's scope `mind` (z zooms this pane, c closes it alone, f focuses the Mind graph), falling back to the
common keys; F1 help.
F12 and ⏸ are the session's (the status line shows in every window)."""
import curses
import fnmatch
import io
import json
import os
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import lucytop.core.config as lucy_config
import lucytop.core.keys as keys
import lucytop.plane.store as lucy_store
from lucytop.core.text import fit

KINDS = ("mind", "thoughts", "bus")   # left to right
TITLES = {"mind": "Mind · state of mind", "thoughts": "Thoughts · stream", "bus": "Bus · live events"}
WINDOW = "Mind"                       # tmux window main:Mind
BACKSPACE = (curses.KEY_BACKSPACE, "\x7f", "\b", 127, 8)


def command(kind):
    """A Mind window pane's start command: `lucytop.py --mind-pane KIND` (the Mind window's panes and the leaf's bus feed)."""
    import sys
    if kind not in KINDS:
        raise ValueError(f"no Mind window pane {kind!r}")
    return [sys.executable, str(lucy_config.ROOT/"lucytop.py"), "--mind-pane", kind]


def setting(key):
    return lucy_config.get("ui.mind_window."+key)


def _tmux(*args):
    import lucytop.ui.control as lucy_control
    return lucy_control.tmux_call(*args, timeout=float(lucy_config.get("ui.marks_timeout")))


def _clock(at):
    try:
        return time.strftime("%H:%M:%S", time.localtime(float(at)))
    except (TypeError, ValueError, OverflowError):
        return "--:--:--"


class Feed:
    """One pane's state. load() and event() run on the subscriber thread; key() and render() never do I/O."""
    kind, patterns = "", ("*",)
    verbs = ("find", "hold", "zoom", "close")   # the footer's key hints, in order (F1 help always last): chips a click runs
    labels = {}                                 # a verb's word in this pane's footer (default: keys.VERBS' first word)
    rows = False                                # True: body lines are selectable rows ("row:N" regions)

    def __init__(self, tmux=None, pane=None):
        self.lock = threading.RLock()
        self.tmux = tmux or _tmux
        self.pane = pane if pane is not None else os.environ.get("TMUX_PANE")
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.items = deque(maxlen=self.keep())
        self.version = 0
        self.held = None        # Space: a frozen copy of the items, shown until Space again
        self.input = None       # the typed filter while / is open
        self.message = ("", False)
        self.offset = 0         # lines scrolled back from the newest (0: follow the bottom)
        self.help = False
        self.error = None       # why the feed could not be read, shown in place of the items
        self.closable = None    # c (close) only in the Mind window's own panes, never in Control's leaf (seam 5 R-1)

    def keep(self):
        return 2000

    # ---- data (subscriber thread)
    def load(self):
        """Read what is there now; returns the bus id to subscribe after (None: from the newest)."""
        return None

    def event(self, e):
        pass

    def bump(self):
        with self.lock:
            self.version += 1

    def fail(self, exc):
        self.error = f"{type(exc).__name__}: {exc}"
        self.bump()

    # ---- filter
    def filter_text(self):
        return None

    def set_filter(self, text):
        return "no filter here"

    # ---- keys (curses thread: no I/O; tmux calls go to the pool)
    def key(self, ch):
        if ch is None:
            return None
        if isinstance(ch, tuple):
            return None if self.input is not None else self._click(ch)
        if self.input is not None:
            return self._type(ch)
        self.message = ("", False)
        if keys.name(ch) == "F1":
            self.help = not self.help
            return None
        verb = keys.lookup("mind", ch)
        if self.help:
            self.help = False
            if verb == "back":
                return None
        if ch in (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_PPAGE, curses.KEY_NPAGE, curses.KEY_HOME, curses.KEY_END):
            self.move({curses.KEY_UP: 1, curses.KEY_DOWN: -1, curses.KEY_PPAGE: 10, curses.KEY_NPAGE: -10,
                       curses.KEY_HOME: 1 << 30, curses.KEY_END: -(1 << 30)}[ch])
        elif verb == "zoom":
            self._pane("resize-pane", "-Z")
        elif verb == "close":
            if self.closable is False:
                self.message = ("c closes only in the Mind window (F10), not here", True)
            else:
                self._close()
        elif verb == "hold":
            with self.lock:
                self.held = None if self.held is not None else list(self.items)
            self.message = ("held: the scroll is paused · Space resumes", False) if self.held is not None else ("", False)
        elif verb == "find":
            start = self.filter_text()
            if start is None:
                self.message = ("no filter here", True)
            else:
                self.input = start
        elif verb == "open":
            self.open()
        elif verb == "back":
            self.back()
        elif verb is not None:
            self.message = (f"{keys.VERBS.get(verb, verb)}: not in the Mind window", False)
        return None

    # ---- the mouse (owner beta B14/B15/B16): the map of the last draw is the truth
    regions = ()                # click_map() of the last draw
    last_click = (None, 0.0)    # (row action, clock) of the last row click, for the double click

    def click_map(self):
        """[(row, col0, col1, action)] of the last draw: "row:N" (the Nth selectable row, the bus's events) and
        "key:K" (a footer hint: runs key K as typed)."""
        return list(self.regions)

    def hints(self):
        """[(key name, text)] of the footer's chips: the pane's verbs bound in scope mind, then F1 help."""
        import lucytop.ui.console as lucy_console
        out = []
        for verb in self.verbs:
            if verb == "close" and self.closable is False:
                continue   # c closes only in the Mind window's own panes
            key = lucy_console.verb_key(verb, "mind")
            if key is not None and all(k != key for k, _ in out):
                out.append((key, f"{key} {self.labels.get(verb) or keys.VERBS.get(verb, verb).split(' (')[0].split(' / ')[0]}"))
        return out+[("F1", "F1 help")]

    def click_row(self, at, double):
        """A click on selectable row at (rows only); double: a second click on it within ui.mouse.double_click_ms."""

    def _click(self, ch):
        import lucytop.ui.console as lucy_console
        _, button, x, y = (tuple(ch)+(0, 0, 0, 0))[:4]
        if button in lucy_console.WHEEL:   # wheel up scrolls back (as ↑), down toward the newest
            self.move(-lucy_console.WHEEL[button]*lucy_console.wheel_lines()*max(1, int(getattr(ch, "steps", 1))))
            return None
        if button != 0:
            return None
        action = next((a for row, c0, c1, a in self.regions if row == y and c0 <= x < c1), None)
        if action is None:
            return None
        kind, _, arg = action.partition(":")
        if kind == "key":
            return self.key(lucy_console.KEY_CHARS.get(arg, arg))
        now = time.monotonic()
        last, when = self.last_click
        double = last == action and now-when <= float(lucy_config.get("ui.mouse.double_click_ms"))/1000
        self.last_click = (None, 0.0) if double else (action, now)
        self.click_row(int(arg), double)
        return None

    def _type(self, ch):
        n = keys.name(ch)
        if n == "Esc":
            self.input = None
            self.message = ("cancelled", False)
        elif n == "Enter":
            text, self.input = self.input, None
            try:
                self.message = (self.set_filter(text.strip()), False)
            except ValueError as exc:
                self.message = (str(exc), True)
        elif ch in BACKSPACE:
            self.input = self.input[:-1]
        elif isinstance(ch, str) and len(ch) == 1 and ch.isprintable():
            self.input += ch
        return None

    def _pane(self, *args):
        """z / c: one bounded tmux call on this pane, on the pool."""
        if not self.pane:
            self.message = ("not in a tmux pane", True)
            return
        def job():
            try:
                self.tmux(*args, "-t", self.pane)
            except Exception as exc:
                self.message = (f"{type(exc).__name__}: {exc}", True)
                self.bump()
        self.pool.submit(job)

    def in_mind_window(self) -> bool:
        """True when this pane is in the Mind window (tmux main:Mind); False when not, or when it cannot be read
        (fail closed: the leaf's bus feed must never kill Control's leaf pane). One bounded tmux call: off the
        curses thread only."""
        try:
            return bool(self.pane) and self.tmux("display-message", "-p", "-t", self.pane, "#{window_name}") == WINDOW
        except Exception:
            return False

    def _close(self):
        """c: kill this pane, after checking on the pool that it is one of the Mind window's (the window heals it)."""
        if not self.pane:
            self.message = ("not in a tmux pane", True)
            return
        def job():
            try:
                self.closable = self.in_mind_window()
                if not self.closable:
                    self.message = ("c closes only in the Mind window (F10), not here", True)
                else:
                    self.tmux("kill-pane", "-t", self.pane)
            except Exception as exc:
                self.message = (f"{type(exc).__name__}: {exc}", True)
            self.bump()
        self.pool.submit(job)

    def move(self, step):
        self.offset = max(0, self.offset+step)

    def open(self):
        self.message = ("Enter: nothing to open here", False)

    def back(self):
        self.offset = 0

    # ---- drawing
    def shown(self):
        with self.lock:
            return list(self.held if self.held is not None else self.items)

    def lines(self, w):
        """[(text, style)] of the whole body, oldest first (the newest at the bottom)."""
        return [(fit(str(x), w), "norm") for x in self.shown()]

    def head(self):
        return TITLES.get(self.kind, self.kind)

    def render(self, h, w):
        w = max(1, w-1)   # curses never writes the last column
        tail = ("  HELD" if self.held is not None else "")
        text, error = self.message
        if text and self.input is None:   # said on the title line: the footer keeps its key hints to click
            out = [(fit(" "+self.head()+tail+" · "+text, w), "red" if error else "head")]
        else:
            out = [(fit(" "+self.head()+tail, w), "head")]
        body, regions = max(0, h-2), []
        if self.help:
            import lucytop.ui.help as lucy_help
            notice = keys.notice()
            got = ([notice, ""] if notice else [])+lucy_help.lines("mind", w-2)
            out += [(" "+fit(t, w-2), "norm") for t in got[:body]]
        else:
            if self.error is not None:
                got = [(fit(f"unavailable — {self.error}", w), "red")]
            else:
                got = self.lines(w)
            self.offset = max(0, min(self.offset, max(0, len(got)-body)))
            end = max(0, len(got)-self.offset)
            start = max(0, end-body)
            out += got[start:end]
            if self.rows and self.error is None:
                regions += [(1+i-start, 0, w, f"row:{i}") for i in range(start, end) if i < self.selectable()]
        while len(out) < h-1:
            out.append(("", "norm"))
        if self.input is not None:
            foot, style = "/ "+self.input+"▏  Enter keeps · Esc cancels", "yellow"
        else:
            pieces, x = [], 0
            for key, text in self.hints():
                chip = [(" "+key+" ", "select"), (text[len(key):]+"  ", "dim")]
                width = sum(len(p) for p, _ in chip)
                if x+width-2 > w:
                    break
                regions.append((len(out), x, x+width-2, f"key:{key}"))
                pieces, x = pieces+chip, x+width
            self.regions = tuple(r for r in regions if r[0] < h)
            out.append(("".join(p for p, _ in pieces)[:w], pieces))
            return out[:h]
        self.regions = tuple(r for r in regions if r[0] < h)
        out.append((fit(foot, w), style))
        return out[:h]

    def selectable(self):
        """How many of lines()' first lines are selectable rows (rows only)."""
        return 0

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)


# ---- the bus feed ---------------------------------------------------------------------------------------------------

def patterns_of(text):
    """A topic filter as fnmatch patterns ("" or None: everything)."""
    return [p for p in re.split(r"[,\s]+", str(text or "")) if p] or ["*"]


def mask_event(e):
    """An event as the feed keeps it: every field masked (lucy_store.mask), the payload decoded."""
    payload = e.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            pass
    return {"id": e.get("id"), "at": e.get("at"), "topic": lucy_store.mask(str(e.get("topic") or "")),
            "source": lucy_store.mask(str(e.get("source") or "")), "payload": lucy_store.mask(payload)}


def short(payload, most=120):
    text = payload if isinstance(payload, str) else json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str)
    text = " ".join(str(text).split())
    return text if len(text) <= most else text[:most-1]+"…"


def event_line(e, w=200):
    """One line per event: time, topic, source, short payload (already masked)."""
    return fit(f"{_clock(e.get('at'))} {e.get('topic', '')} · {e.get('source', '')} · {short(e.get('payload'), max(10, w))}", w)


def event_json(e):
    """The full masked JSON of one event (Enter)."""
    return json.dumps(mask_event(e), indent=2, ensure_ascii=False, default=str)


class BusFeed(Feed):
    kind = "bus"
    verbs = ("open", "find", "hold", "back", "zoom", "close")
    labels = {"open": "JSON", "find": "topic"}
    rows = True

    def __init__(self, tmux=None, pane=None, pattern="*"):
        super().__init__(tmux, pane)
        self.pattern = pattern or "*"
        self.sel = None      # the selected event's id (None: follow the newest)
        self.detail = None   # the event whose JSON shows (Enter), or None

    def keep(self):
        return int(setting("bus_keep"))

    def load(self):
        import lucytop.plane.bus as lucy_bus
        db = lucy_bus._open(lucy_store.path())
        if db is None:
            return None
        try:
            _, newest = lucy_bus._bounds(db)
            got = lucy_bus.events_since(db, max(0, newest-int(setting("bus_backlog"))), ["*"], lucy_bus.BATCH)
        finally:
            db.close()
        with self.lock:
            self.items.extend(mask_event(e) for e in got)
        self.bump()
        return newest

    def event(self, e):
        with self.lock:
            self.items.append(mask_event(e))
        self.bump()

    def filter_text(self):
        return self.pattern

    def set_filter(self, text):
        for p in patterns_of(text):
            if len(p) > 200:
                raise ValueError("a topic pattern is at most 200 characters")
        self.pattern = " ".join(patterns_of(text))
        self.sel, self.offset = None, 0
        return f"topic filter: {self.pattern}"

    def visible(self):
        pats = patterns_of(self.pattern)
        return [e for e in self.shown() if any(fnmatch.fnmatchcase(str(e.get("topic")), p) for p in pats)]

    def move(self, step):
        rows = self.visible()
        if not rows:
            return
        ids = [e["id"] for e in rows]
        at = ids.index(self.sel) if self.sel in ids else len(ids)
        at = at-step
        self.sel = None if at >= len(ids) else ids[max(0, at)]
        self.detail = None

    def open(self):
        rows = self.visible()
        e = next((e for e in rows if e["id"] == self.sel), None) or (rows[-1] if rows else None)
        if e is None:
            self.message = ("no events yet", False)
            return
        self.sel, self.detail, self.offset = e["id"], e, 0

    def back(self):
        if self.detail is not None:
            self.detail = None
        else:
            self.sel, self.offset = None, 0

    def selectable(self):
        return 0 if self.detail is not None else len(self.visible())

    def click_row(self, at, double):
        """A click selects the event; a second click on it opens its full JSON (Enter)."""
        rows = self.visible()
        if not 0 <= at < len(rows):
            return
        self.sel, self.detail = rows[at]["id"], None
        if double:
            self.open()

    def head(self):
        rows = self.visible()
        new = ""
        if self.held is not None:
            with self.lock:
                new = f" · +{max(0, len(self.items)-len(self.held))} new"
        return f"{TITLES['bus']} · filter {self.pattern} · {len(rows)} shown{new}"

    def lines(self, w):
        if self.detail is not None:
            text = event_json(self.detail)
            return [(fit(f"#{self.detail.get('id')} · full JSON (masked) · Esc returns", w), "yellow")] + \
                   [(fit(line, w), "norm") for line in text.splitlines()]
        rows = self.visible()
        if not rows:
            return [("no events yet" if self.pattern == "*" else f"no events match {self.pattern} yet", "dim")]
        return [(event_line(e, w), "select" if e["id"] == self.sel else "norm") for e in rows]

    def render(self, h, w):
        if self.detail is None and self.sel is not None:   # keep the selected event on screen
            rows = self.visible()
            ids = [e["id"] for e in rows]
            if self.sel in ids:
                below = len(ids)-1-ids.index(self.sel)
                body = max(1, h-2)
                if below < self.offset:
                    self.offset = below
                elif below >= self.offset+body:
                    self.offset = below-body+1
        return super().render(h, w)


# ---- the stream of thought ------------------------------------------------------------------------------------------

class ThoughtsFeed(Feed):
    kind = "thoughts"
    patterns = ("mind.*", "focus.*", "dream.*", "memory.*", "episode.ended")
    labels = {"find": "voice"}

    def __init__(self, tmux=None, pane=None, voice=None):
        super().__init__(tmux, pane)
        self.voice = voice
        self.io = threading.Lock()   # one gather at a time (the subscriber thread and a filter change)
        self.cursors = None

    def keep(self):
        return int(setting("thoughts_keep"))

    def _gather(self, fresh):
        import lucytop.knowledge.mind as lucy_mind
        import lucytop.knowledge.monologue as lucy_monologue
        if not lucy_store.path().exists():
            self.error = "no store yet: no thoughts"
            return []
        with self.io:
            if fresh or self.cursors is None:
                self.cursors = lucy_monologue._cursors()
            state = lucy_store.open_db(create=False)
            mind_db = lucy_mind.read_only()
            try:
                now = time.time()
                got = lucy_monologue._gather(state, mind_db, now-86400, self.voice, self.cursors,
                                             int(lucy_monologue.setting("thoughts_lines")))
            finally:
                state.close()
                if mind_db is not None:
                    mind_db.close()
        self.error = None
        return [lucy_store.mask_text(line)[0] for _, line in sorted(got, key=lambda t: t[0])]

    def load(self):
        lines = self._gather(True)
        with self.lock:
            self.items.clear()
            self.items.extend(lines)
        self.bump()
        return None

    def event(self, e):
        lines = self._gather(False)
        if lines:
            with self.lock:
                self.items.extend(lines)
            self.bump()

    def filter_text(self):
        return self.voice or ""

    def set_filter(self, text):
        import lucytop.knowledge.mind as lucy_mind
        voice = text.lower().strip() or None
        if voice in ("all", "both", "*"):
            voice = None
        if voice is not None and voice not in lucy_mind.VOICES:
            raise ValueError(f"voice: {' or '.join(lucy_mind.VOICES)} (empty: both)")
        self.voice, self.offset = voice, 0
        self.pool.submit(self._reload)
        return f"voice: {voice or 'both'}"

    def _reload(self):
        try:
            self.load()
        except Exception as exc:
            self.fail(exc)

    def head(self):
        return f"{TITLES['thoughts']} · voice {self.voice or 'both'} · {len(self.shown())} lines"

    def lines(self, w):
        got = self.shown()
        return [(fit(x, w), "norm") for x in got] if got else [("no thoughts yet", "dim")]


# ---- the state of mind: a Mermaid slice of the graph, drawn in the terminal by leaf ---------------------------------
# The owner: "need it in terminal, so leaf might work with mermaid; this is mainly for the mind graph". The view is
# Markdown (<data folder>/views/mind-window.md): never the whole graph, one slice: the active voice's working set (at
# most mind.graph_nodes), or in focus mode (f in the pane) the ego graph around one node, mind.graph_depth hops out.
# One subgraph per voice (Lucy, Luke, Shared: held by both or neither); --> for structural statements and trusted
# facts, -.-> for hypotheses and similarity, each edge labelled with its relation; node labels at most
# mind.graph_label_chars, masked (the id when the narrative is longer). Past mind.graph_max_draw (nodes or edges) a
# text adjacency list instead. leaf --inline plain:<width> turns the Mermaid into boxes and arrows (leaf 1.29+); without
# leaf the pane shows the Markdown. The focus lives in views/mind-focus.json; setting it publishes mind.focus, so every
# Mind view rewrites on that event (nothing on a timer, never a model).

VIEW = "mind-window.md"
FOCUS = "mind-focus.json"
GROUPS = (("lucy", "Lucy"), ("luke", "Luke"), ("shared", "Shared"))
DASHED = ("similar", "co_occurs")   # soft kinds drawn dashed beside hypotheses
SYNTAX = re.compile(r'["`<>|\[\]{};#]')   # characters Mermaid would read as syntax: a quote in a label


def mind_setting(key):
    return lucy_config.get("mind."+key)


def focus_path():
    return lucy_config.data_dir()/"views"/FOCUS


def read_focus():
    """The focus state {"focus": node name or id or None}; {} when none was set."""
    try:
        got = json.loads(focus_path().read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def write_focus(focus, publish=True):
    """Keep the focus (None clears it) in views/mind-focus.json (0600, private folder) and publish mind.focus."""
    import lucytop.knowledge.mind as lucy_mind
    focus = lucy_store.mask(str(focus).strip())[:200] if focus not in (None, "") and str(focus).strip() else None
    lucy_mind.write_view(FOCUS, json.dumps({"focus": focus, "at": time.time()}))
    if publish and lucy_store.path().exists():
        try:
            with lucy_store.connect() as db:
                lucy_store.publish(db, "mind.focus", "control", {"focus": focus})
        except Exception:
            pass
    return focus


def _clean(text):
    return " ".join(SYNTAX.sub("'", lucy_store.mask(str(text or ""))).split())


def label(node):
    """A node's label for the drawing: its narrative when it fits mind.graph_label_chars, else its id (cut when that
    is longer too); masked, with nothing Mermaid would read as syntax."""
    most = int(mind_setting("graph_label_chars"))
    text = _clean(node.get("label"))
    if not text or len(text) > most:
        text = _clean(node.get("id"))
    return text if len(text) <= most else text[:most-1]+"…"


def _resolve(db, name):
    """A node id for a focus name: the id itself, else an exact label (any case), else the first label containing it."""
    name = lucy_store.mask(str(name))
    for sql, arg in (("SELECT id FROM nodes WHERE id=?", name), ("SELECT id FROM nodes WHERE lower(label)=lower(?)", name),
                     ("SELECT id FROM nodes WHERE lower(label) LIKE lower(?) ORDER BY id LIMIT 1", f"%{name}%")):
        row = db.execute(sql, (arg,)).fetchone()
        if row:
            return row[0]
    return None


def active_voice(db):
    """The voice whose activation moved last (the one thinking now), else lucy."""
    import lucytop.knowledge.mind as lucy_mind
    row = db.execute("SELECT voice FROM activation GROUP BY voice ORDER BY MAX(t) DESC LIMIT 1").fetchone()
    return row[0] if row and row[0] in lucy_mind.VOICES else lucy_mind.VOICES[0]


def mind_slice(db, voice=None, focus=None, now=None):
    """(title, nodes, edges, groups {node id: lucy|luke|shared}) of the slice to draw: the ego graph around focus, else
    the voice's (or the active voice's) working set; at most mind.graph_nodes nodes. Reads only."""
    import lucytop.knowledge.mind as lucy_mind
    now = time.time() if now is None else now
    mind = lucy_mind.Mind(db=db, clock=lambda: now)
    n = int(mind_setting("graph_nodes"))
    if focus:
        start = _resolve(db, focus)
        if start is None:
            return f"focus {_clean(focus)}: no such thing", [], [], {}
        nodes, edges = mind.graph(None, around=start, hops=int(mind_setting("graph_depth")), n=n, now=now)
        title = f"around {label(next((x for x in nodes if x['id'] == start), {'id': start}))} · {mind_setting('graph_depth')} hop(s)"
    else:
        voice = voice or active_voice(db)
        nodes, edges = mind.graph(voice, n=n, now=now)
        title = f"{voice}'s working set"
    held = {v: {r[0] for r in db.execute("SELECT node FROM activation WHERE voice=?", (v,))} for v in lucy_mind.VOICES}
    groups = {}
    for x in nodes:
        who = [v for v in lucy_mind.VOICES if x["id"] in held[v]]
        groups[x["id"]] = who[0] if len(who) == 1 else "shared"
    return title, nodes, edges, groups


def dashed(edge):
    """A hypothesis or a similarity is dashed (-.->); a structural statement or a trusted fact is solid (-->)."""
    return edge.get("status") in ("hypothesis", "retired", "contradicted") or edge.get("kind") in DASHED


def relation(edge):
    return _clean(edge.get("rel") or edge.get("kind"))[:30]


def mermaid_slice(nodes, edges, groups):
    """The slice as a Mermaid flowchart: one subgraph per voice (Lucy, Luke, Shared), labelled edges."""
    ids = {x["id"]: f"n{i}" for i, x in enumerate(nodes)}
    out = ["flowchart LR"]
    for key, name in GROUPS:
        members = [x for x in nodes if groups.get(x["id"]) == key]
        if members:
            out.append(f"  subgraph {name}")
            out += [f'    {ids[x["id"]]}["{label(x)}"]' for x in members]
            out.append("  end")
    for e in edges:
        if e["src"] in ids and e["dst"] in ids:
            out.append(f"  {ids[e['src']]} {'-.->' if dashed(e) else '-->'}|{relation(e)}| {ids[e['dst']]}")
    return "\n".join(out)


def adjacency(nodes, edges, groups):
    """Too big to draw: one line per edge ("postgres —listens_on→ port 5432"; ┄ for a dashed one), then the nodes
    with no edge in the slice, by group."""
    names = {x["id"]: label(x) for x in nodes}
    out, linked = [], set()
    for e in edges:
        if e["src"] in names and e["dst"] in names:
            linked |= {e["src"], e["dst"]}
            dash = "┄" if dashed(e) else "—"
            out.append(f"- {names[e['src']]} {dash}{relation(e)}→ {names[e['dst']]}")
    alone = [x for x in nodes if x["id"] not in linked]
    for key, name in GROUPS:
        items = [names[x["id"]] for x in alone if groups.get(x["id"]) == key]
        if items:
            out.append(f"- {name}: " + ", ".join(items))
    return out


def mind_view(voice=None, focus=None, now=None):
    """The Mind pane's Markdown: the slice (Mermaid, or the adjacency list past mind.graph_max_draw) and both voices'
    working sets (--mind show), masked. Reads only."""
    import lucytop.knowledge.mind as lucy_mind
    focus = read_focus().get("focus") if focus is None else focus
    db = lucy_mind.read_only()
    if db is None:
        return "# Mind\n\nno state of mind yet (the librarian keeps it)\n"
    try:
        title, nodes, edges, groups = mind_slice(db, voice, focus, now)
    finally:
        db.close()
    big = mind_setting("graph_max_draw") or {}
    drawn = [e for e in edges if e["src"] in groups and e["dst"] in groups]
    lines = [f"# Mind · {title}", "", f"{len(nodes)} things, {len(drawn)} statements · solid: structural or a trusted fact · "
             "dashed: a hypothesis or similarity · f focuses on a thing (empty: the working set)", ""]
    if not nodes:
        lines.append("Nothing held right now.")
    elif len(nodes) > int(big.get("nodes", 40)) or len(drawn) > int(big.get("edges", 60)):
        lines += ["Too big to draw: as a list.", ""] + adjacency(nodes, drawn, groups)
    else:
        lines += ["```mermaid", mermaid_slice(nodes, drawn, groups), "```"]
    buf = io.StringIO()
    lucy_mind._show(["show"], buf)
    lines += ["", "## Working sets", "", "```text", buf.getvalue().replace("```", "'"*3).rstrip(), "```", ""]
    return lucy_store.mask_text("\n".join(lines))[0]


def write_mind_view(voice=None):
    """Rewrite <data folder>/views/mind-window.md (private, 0600). Returns its path."""
    import lucytop.knowledge.mind as lucy_mind
    return lucy_mind.write_view(VIEW, mind_view(voice))


def leaf_plain(path, width, which=None, run=None):
    """The view drawn by leaf (`leaf --inline plain:<width>`: Mermaid as boxes and arrows), or None without leaf or on
    a failure (bounded by ui.mind_window.render_seconds)."""
    import shutil
    import subprocess
    leaf = (which or shutil.which)("leaf")
    if not leaf:
        return None
    try:
        got = (run or subprocess.run)([leaf, "--inline", f"plain:{max(20, int(width))}", str(path)], capture_output=True,
                                      text=True, timeout=float(setting("render_seconds")), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return got.stdout if got.returncode == 0 and got.stdout.strip() else None


class MindFeed(Feed):
    kind = "mind"
    patterns = ("mind.*",)
    verbs = ("focus", "find", "hold", "zoom", "close")
    labels = {"focus": "focus", "find": "voice"}

    def __init__(self, tmux=None, pane=None, voice=None, draw=True):
        super().__init__(tmux, pane)
        self.voice, self.draw = voice, draw
        self.at, self.width, self.drawn_width, self.pending = None, 100, None, False
        self.focus = None
        self.typing = None   # "focus" or "find" while the input line is open

    def keep(self):
        return 20000

    def load(self):
        self.focus = read_focus().get("focus")
        width = self.width
        if self.draw:   # the pane: the view file, drawn by leaf
            path = write_mind_view(self.voice)
            text = leaf_plain(path, width) or path.read_text(encoding="utf-8")
        else:           # off-screen (MCP): the Markdown, nothing written
            text = mind_view(self.voice)
        with self.lock:
            self.items.clear()
            self.items.extend(lucy_store.mask_text(text)[0].splitlines())
            self.at, self.drawn_width = time.time(), width
        self.error = None
        self.bump()
        return None

    def event(self, e):
        self.load()

    def key(self, ch):
        verb = keys.lookup("mind", ch) if self.input is None and not self.help else None
        if verb == "focus":
            self.typing, self.input = "focus", self.focus or ""
            self.message = ("", False)
            return None
        if verb == "find":
            self.typing = "find"
        return super().key(ch)

    def filter_text(self):
        return self.voice or ""

    def set_filter(self, text):
        typing, self.typing = self.typing, None
        if typing == "focus":
            self.pool.submit(self._focus, text or None)
            return f"focus: {text}" if text else "focus cleared: the working set"
        return ThoughtsFeed.set_filter(self, text)

    def _focus(self, text):
        try:
            write_focus(text)   # mind.focus on the bus rewrites every Mind view; this one at once too
            self.load()
        except Exception as exc:
            self.fail(exc)

    def _reload(self):
        try:
            self.load()
        except Exception as exc:
            self.fail(exc)

    def head(self):
        what = f"focus {self.focus}" if self.focus else f"voice {self.voice or 'active'}"
        return f"{TITLES['mind']} · {what}" + (f" · {_clock(self.at)}" if self.at else "")

    def render(self, h, w):
        self.width = max(20, w-1)
        if self.draw and self.drawn_width is not None and self.drawn_width != self.width and not self.pending:
            self.pending = True   # a new width: redrawn on the pool, never here
            def job():
                try:
                    self._reload()
                finally:
                    self.pending = False
            self.pool.submit(job)
        out = super().render(h, w)
        if self.input is not None and self.typing == "focus":
            out[-1] = (fit("f focus on: "+self.input+"▏  Enter keeps (empty: the working set) · Esc cancels", max(1, w-1)), "yellow")
        return out

    def lines(self, w):
        got = self.shown()
        return [(x[:w], "head" if x.startswith("# ") or x.startswith("## ") else "norm") for x in got] if got else [("loading…", "dim")]


FEEDS = {"mind": MindFeed, "thoughts": ThoughtsFeed, "bus": BusFeed}


def make(kind, **kw):
    if kind not in FEEDS:
        raise ValueError(f"no Mind window pane {kind!r}: one of {', '.join(KINDS)}")
    return FEEDS[kind](**kw)


def run(feed, stop, subscribe=None):
    """Load the feed, then hand it each matching bus event until stop is set (lucy_bus.subscribe: the server, else its
    poll fallback; a failure waits bus.reconnect_seconds and resumes from the last id)."""
    import lucytop.plane.bus as lucy_bus
    subscribe = subscribe or lucy_bus.subscribe
    feed.closable = feed.in_mind_window()   # the hint drops "c close" outside the Mind window (Control's leaf)
    try:
        after = feed.load()
    except Exception as exc:
        feed.fail(exc)
        after = None
    while not stop.is_set():
        try:
            for e in subscribe(list(feed.patterns), after, stop):
                if stop.is_set():
                    break
                if isinstance(e.get("id"), int):
                    after = e["id"]
                try:
                    feed.event(e)
                except Exception as exc:
                    feed.fail(exc)
            return
        except Exception as exc:
            feed.fail(exc)
            stop.wait(float(lucy_config.get("bus.reconnect_seconds")))


def text(feed, h, w):
    """The rendered screen as plain lines (MCP read_pane, tests)."""
    return [t for t, _ in feed.render(h, w)]


def offscreen(kind, lines=40, width=100):
    """A Mind window pane rendered off-screen (one load, no subscription, no tmux; the mind view as Markdown, not
    leaf's drawing), for MCP read_pane."""
    feed = make(kind, tmux=lambda *a: "", pane="", **({"draw": False} if kind == "mind" else {}))
    try:
        try:
            feed.load()
        except Exception as exc:
            feed.fail(exc)
        return text(feed, max(4, int(lines)+2), width)
    finally:
        feed.close()


def view(screen, read_key, feed, stop=None, subscribe=None):
    """A Mind window pane: the feed on a daemon thread, then draw and one key at a time (screen.timeout is the key
    wait, not a data timer: the data comes only from bus events)."""
    import lucytop.ui.control as lucy_control
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    screen.timeout(100)
    stop = stop or threading.Event()
    threading.Thread(target=run, args=(feed, stop, subscribe), name=f"lucytop-mind-{feed.kind}", daemon=True).start()
    styles = lucy_control.palette()
    import lucytop.ui.console as lucy_console
    lucy_console._mouse(True)
    try:
        while True:
            lucy_control.draw(screen, feed, styles)
            lucy_console.dump_clicks(feed, feed.kind)
            try:
                key = read_key(screen)
            except curses.error:
                continue
            feed.key(key)
    finally:
        lucy_console._mouse(False)
        stop.set()
        feed.close()
