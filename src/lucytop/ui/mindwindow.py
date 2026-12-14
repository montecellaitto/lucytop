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
import json
import os
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import lucytop.core.config as lucy_config
import lucytop.ui.plain as lucy_plain
import lucytop.core.keys as keys
import lucytop.ui.scroll as lucy_scroll
import lucytop.ui.busy as lucy_busy
import lucytop.plane.store as lucy_store
from lucytop.core.text import fit

KINDS = ("mind", "thoughts", "bus")   # left to right
TITLES = {"mind": "Mind · state of mind", "thoughts": "Thoughts · stream", "bus": "Bus · live events"}
HOME = "main:LucyTop"   # the Home window: where Esc goes when there is no window to go back to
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
    verbs = ("find", "hold", "zoom", "window", "close")   # the footer's key hints, in order (F1 help always last): chips a click runs
    labels = {"window": "⧉ pop out"}             # a verb's word in this pane's footer (default: keys.VERBS' first word)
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
        self.raw = str(lucy_config.get("ui.mind_chat.view")) == "raw"   # t: the raw form, again: the chat (B18)
        self.busy = lucy_busy.Busy(f"reading {TITLES.get(self.kind, self.kind).split(' · ')[0].lower()}")   # B10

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
        self.error = lucy_plain.say(exc, "mind")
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
        verb = "back" if verb == "quit" else verb   # q goes back here (B40: only Home's top asks to quit)
        if self.help:
            self.help = False
            if verb == "back":
                return None
        nav = keys.navigation("mind", ch)   # B8: PgUp/PgDn a page, Home/End and g/G the oldest/newest line
        if ch in (curses.KEY_UP, curses.KEY_DOWN):
            self.move(1 if ch == curses.KEY_UP else -1)
        elif nav:
            page = lucy_scroll.page(self.body_rows)
            self.move({"page_up": page, "page_down": -page, "top": 1 << 30, "bottom": -(1 << 30)}[nav])
        elif verb == "window":   # B9: this pane full size in a new terminal window (a second viewer)
            self.popout()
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
        elif verb == "raw":
            if self.kind == "mind":
                self.message = (f"{keys.key_for('mind', 'raw') or '?'}: in the Thoughts and Bus panes", False)
            else:
                self.raw, self.offset = not self.raw, 0
                raw_key = keys.key_for("mind", "raw") or "?"   # the key from the table (B32: one meaning per key)
                self.message = (f"raw: as written · {raw_key} again: the chat" if self.raw else f"the chat · {raw_key} again: raw", False)
        elif verb == "all":
            self.message = ("* shows every event in the Bus pane", False)
        elif verb in ("graph", "facts"):
            self.message = (f"{'m' if verb == 'graph' else 'M'}: in the Mind pane (left)", False)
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
            self.move(-lucy_scroll.rows(ch, lucy_console.wheel_lines()))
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
                self.message = (lucy_plain.say(exc, "mind"), True)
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
                self.message = (lucy_plain.say(exc, "mind"), True)
            self.bump()
        self.pool.submit(job)

    def move(self, step):
        self.offset = max(0, self.offset+step)

    body_rows = 10   # the body's height at the last draw (a page)

    def popout(self):
        """w / ⧉: this pane full size in a new terminal window (`--mind-pane KIND`, ui/popout.py), on the pool."""
        import lucytop.ui.popout as lucy_popout
        def job():
            try:
                self.message = (str(lucy_popout.open_view("mind:"+self.kind, self.head())), False)
            except Exception as exc:
                self.message = (lucy_plain.say(exc, "mind"), True)
            self.bump()
        self.pool.submit(job)

    def open(self):
        self.message = ("Enter: nothing to open here", False)

    def back(self):
        """Esc: leaves the Mind window (owner beta B35)."""
        self.offset = 0
        self.leave()

    def leave(self):
        """Esc in the Mind window: back to the window the owner came from (tmux last-window), else Home; on the pool,
        bounded. Outside the Mind window (the bus feed in Control's leaf) Esc only scrolls back to the start."""
        if not self.pane or self.closable is False:
            return
        def job():
            try:
                if not self.in_mind_window():
                    return
                try:
                    self.tmux("last-window", "-t", self.pane)
                except Exception:
                    self.tmux("select-window", "-t", HOME)
            except Exception as exc:
                self.message = (lucy_plain.say(exc, "mind"), True)
                self.bump()
        self.pool.submit(job)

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
        mark = self.busy.text()   # B10: past ui.busy.notice_ms a spinner, what it reads and the time
        tail += f"  {mark}" if mark else ""
        text, error = self.message
        if text and self.input is None:   # said on the title line: the footer keeps its key hints to click
            out = [(fit(" "+self.head()+tail+" · "+text, w), "red" if error else "head")]
        else:
            out = [(fit(" "+self.head()+tail, w), "head")]
        body, regions = max(0, h-2), []
        self.body_rows = body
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
            shown = self.window(got, body)
            out += shown
            start = self.start
            if self.rows and self.error is None:
                regions += [(1+i-start, 0, w, f"row:{i}") for i in range(start, start+len(shown)) if i < self.selectable()]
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

    start = 0   # the index in lines() of the body's first visible line (window())

    def window(self, got, body):
        """The body's visible lines: the newest at the bottom, offset lines scrolled back."""
        self.offset = max(0, min(self.offset, max(0, len(got)-body)))
        end = max(0, len(got)-self.offset)
        self.start = max(0, end-body)
        return got[self.start:end]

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
    """One line per event, raw: time, topic, source, short payload (already masked); Enter's header and MCP."""
    return fit(f"{_clock(e.get('at'))} {e.get('topic', '')} · {e.get('source', '')} · {short(e.get('payload'), max(10, w))}", w)


def event_json(e):
    """The full masked JSON of one event (Enter)."""
    return json.dumps(mask_event(e), indent=2, ensure_ascii=False, default=str)


# Readable first (beta round 1, B13; owner: "why is collector activity on the bus or in the mind" -> "its not
# readable"): each event is one plain sentence from the narrators (config/data/narratives.yaml, sources bus.<topic>),
# its kind and colour from bus.kinds, routine collector readings hidden by bus.default_filter until * shows all, repeats
# collapsed (× n); the raw topic and JSON only on Enter.

def bus_setting(key):
    return lucy_config.get("bus."+key)


def kind_of(e):
    """(kind, name, style) of an event: an Error when its payload's state or outcome starts with one of
    bus.error_values, else the first bus.kinds entry whose topics match (fnmatch)."""
    kinds = [k for k in bus_setting("kinds") or () if isinstance(k, dict)]
    def entry(k):
        return str(k.get("kind")), str(k.get("name") or k.get("kind")), str(k.get("style") or "norm")
    p = e.get("payload") if isinstance(e.get("payload"), dict) else {}
    bad = tuple(str(v) for v in bus_setting("error_values") or ())
    err = next((k for k in kinds if k.get("kind") == "error"), None)
    if err is not None and bad and any(str(p.get(f) or "").startswith(bad) for f in ("state", "outcome")):
        return entry(err)
    topic = str(e.get("topic") or "")
    for k in kinds:
        if any(fnmatch.fnmatchcase(topic, str(t)) for t in k.get("topics") or ()):
            return entry(k)
    return "other", "Event", "dim"


def sentence(e):
    """One plain sentence for an event (the narrators; masked, capped); the topic when no narrator says anything."""
    import lucytop.knowledge.grammar as lucy_grammar
    topic, payload = str(e.get("topic") or ""), e.get("payload")
    record = {k: v for k, v in (payload.items() if isinstance(payload, dict) else ()) if v not in (None, "", [], {})}
    record.update(topic=topic, last=topic.rsplit(".", 1)[-1], payload=short(payload, 80))
    record.setdefault("source", str(e.get("source") or ""))
    parts, said = topic.split("."), topic
    try:
        plain = lucy_grammar.plain(record).text
        for n in range(len(parts), -1, -1):   # the most specific narrator that says something, else the topic
            name = ".".join(["bus"]+parts[:n])
            if lucy_grammar.narratives(name) is None:
                continue
            got = lucy_grammar.say(name, record)
            if got and got != plain:
                said = got
                break
    except Exception:
        said = topic
    return " ".join(lucy_store.mask_text(str(said))[0].split()) or topic


def readable(e):
    """The event with its kind and sentence worked out once (on the subscriber thread, never per frame)."""
    e = mask_event(e)
    e["kind"], e["kind_name"], e["style"] = kind_of(e)
    e["said"] = sentence(e)
    return e


def said_line(group, w=200):
    """A readable line: "10:42 · Task · log_summary skipped (unchanged input) × 3"."""
    e, n = group["e"], group["n"]
    return fit(f"{_clock(e.get('at'))} · {e.get('kind_name', 'Event')} · {e.get('said') or e.get('topic', '')}"
               + (f" × {n}" if n > 1 else ""), w)


def chat_source(e):
    """Who an event speaks as in the Bus chat: ui.mind_chat.topic_speakers' first topic pattern that matches (the
    librarian's summary lines speak as the Collector), else its publisher."""
    topic = str(e.get("topic") or "")
    for pattern, who in (lucy_config.get("ui.mind_chat.topic_speakers") or {}).items():
        if fnmatch.fnmatchcase(topic, str(pattern)):
            return str(who)
    return e.get("source")


class BusFeed(Feed):
    kind = "bus"
    verbs = ("open", "all", "find", "hold", "back", "zoom", "window", "close")   # raw (t) still works, off the footer: debugging only
    labels = {"open": "JSON", "raw": "raw", "all": "all", "find": "topic", "window": "⧉ pop out"}
    rows = True

    def __init__(self, tmux=None, pane=None, pattern="*"):
        super().__init__(tmux, pane)
        self.pattern = pattern or "*"
        self.all = False     # a: every kind, not only bus.default_filter's
        self.sel = None      # the selected line's (newest) event id (None: follow the newest)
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
            self.items.extend(readable(e) for e in got)
        self.bump()
        return newest

    def event(self, e):
        e = readable(e)
        with self.lock:
            self.items.append(e)
        self.bump()

    def key(self, ch):
        if self.input is None and not self.help and keys.lookup("mind", ch) == "all":
            self.all, self.sel, self.offset = not self.all, None, 0
            self.message = ("every event" if self.all else "the default filter: "+", ".join(self.kinds()), False)
            return None
        return super().key(ch)

    def kinds(self):
        return [str(k) for k in bus_setting("default_filter") or ()]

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
        """The events shown: the topic filter, and bus.default_filter's kinds unless * shows all; the chat never shows
        bus.chat_hidden's kinds (the collector's raw events: the librarian's summary lines speak for them), raw does."""
        pats, kinds = patterns_of(self.pattern), None if self.all else set(self.kinds())
        hidden = set() if self.raw else {str(k) for k in bus_setting("chat_hidden") or ()}
        return [e for e in self.shown() if any(fnmatch.fnmatchcase(str(e.get("topic")), p) for p in pats)
                and (kinds is None or (e.get("kind") or kind_of(e)[0]) in kinds) and (e.get("kind") or kind_of(e)[0]) not in hidden]

    def groups(self):
        """The visible events with repeats collapsed: an event saying what one of the last bus.collapse_window lines
        says joins it (× n), and that line moves down to the newest: [{id: the newest one's id, e: it, n}]."""
        # worked out once per change, never per frame (owner beta B35: re-reading every kind each frame froze the pane)
        stamp = (self.version, self.held is None, self.all, self.raw, self.pattern, tuple(self.kinds()),
                 bus_setting("collapse_window"), tuple(bus_setting("chat_hidden") or ()))
        cached = getattr(self, "_groups", None)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        out = self._fold()
        self._groups = (stamp, out)
        return out

    def _fold(self):
        if self.raw:   # raw: every event as it came, nothing folded
            return [{"id": e["id"], "e": e, "n": 1} for e in self.visible()]
        out, window = [], max(1, int(bus_setting("collapse_window")))
        for e in self.visible():
            if "said" not in e:
                e = readable(e)
            key = (e.get("kind"), e.get("said"))
            at = next((i for i in range(len(out)-1, max(-1, len(out)-1-window), -1)
                       if (out[i]["e"].get("kind"), out[i]["e"].get("said")) == key), None)
            if at is None:
                out.append({"id": e["id"], "e": e, "n": 1})
            else:
                g = out.pop(at)
                out.append({"id": e["id"], "e": e, "n": g["n"]+1})
        return out

    def move(self, step):
        rows = self.groups()
        if not rows:
            return
        ids = [g["id"] for g in rows]
        at = ids.index(self.sel) if self.sel in ids else len(ids)
        at = at-step
        self.sel = None if at >= len(ids) else ids[max(0, at)]
        self.detail = None

    def open(self):
        rows = self.groups()
        g = next((g for g in rows if g["id"] == self.sel), None) or (rows[-1] if rows else None)
        if g is None:
            self.message = ("no events yet", False)
            return
        self.sel, self.detail, self.offset = g["id"], g["e"], 0

    def back(self):
        if self.detail is not None:
            self.detail = None
        elif self.sel is not None:
            self.sel, self.offset = None, 0
        else:
            super().back()

    def selectable(self):
        return 0 if self.detail is not None else len(self.groups())

    def click_row(self, at, double):
        """A click selects the line; a second click on it opens its full JSON (Enter)."""
        rows = self.groups()
        if not 0 <= at < len(rows):
            return
        self.sel, self.detail = rows[at]["id"], None
        if double:
            self.open()

    def head(self):
        rows = self.groups()
        new = ""
        if self.held is not None:
            with self.lock:
                new = f" · +{max(0, len(self.items)-len(self.held))} new"
        what = "all" if self.all else "filtered (*: all)"
        topic = "" if self.pattern == "*" else f" · topic {self.pattern}"
        return f"{TITLES['bus']} · {'raw' if self.raw else 'chat'} · {what}{topic} · {len(rows)} shown{new}"

    def lines(self, w):
        if self.detail is not None:
            d = self.detail
            text = event_json(d)
            return [(fit(f"#{d.get('id')} · {d.get('kind_name', 'Event')} · {d.get('said', '')} · full JSON (masked) · Esc returns", w), "yellow"),
                    (fit(event_line(d, w), w), "dim")] + [(fit(line, w), "norm") for line in text.splitlines()]
        rows = self.groups()
        if not rows:
            if self.pattern != "*":
                return [(f"no events match {self.pattern} yet", "dim")]
            return [("no events yet" if self.all else "nothing yet beyond routine readings · * shows every kind", "dim")]
        if self.raw:   # as before B13: time, topic, source, short payload; every event the filters let through, unfolded
            return [(event_line(g["e"], w), "select" if g["id"] == self.sel else "norm") for g in rows]
        import lucytop.knowledge.monologue as lucy_monologue
        out, last = [], None
        for g in rows:   # the chat: who published it (ui.mind_chat.speakers), grouped; an Error stays red
            e = g["e"]
            name, style = lucy_monologue.speaker(chat_source(e))
            out.append((lucy_monologue.chat_line("" if name == last else name, e.get("at"), e.get("said") or e.get("topic", ""), g["n"], w),
                        "select" if g["id"] == self.sel else ("red" if e.get("kind") == "error" else style)))
            last = name
        return out

    def render(self, h, w):
        if self.detail is None and self.sel is not None:   # keep the selected line on screen
            ids = [g["id"] for g in self.groups()]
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
    patterns = ("mind.*", "focus.*", "stream.*", "dream.*", "memory.*", "episode.ended")
    verbs = ("raw", "find", "hold", "zoom", "window", "close")
    labels = {"raw": "raw", "find": "voice", "window": "⧉ pop out"}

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
                got = lucy_monologue._gather_items(state, mind_db, now-86400, self.voice, self.cursors,
                                                   int(lucy_monologue.setting("thoughts_lines")))
            finally:
                state.close()
                if mind_db is not None:
                    mind_db.close()
        self.error = None
        return [{**t, "line": lucy_store.mask_text(t["line"])[0], "said": lucy_store.mask_text(t["said"])[0]}
                for _, t in sorted(got, key=lambda t: t[0])]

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
        self.busy.start()
        try:
            self.load()
        except Exception as exc:
            self.fail(exc)
        finally:
            self.busy.stop()

    def head(self):
        return f"{TITLES['thoughts']} · {'raw' if self.raw else 'chat'} · voice {self.voice or 'both'} · {len(self.shown())} thoughts"

    def lines(self, w):
        """The chat (who, HH:MM, the sentence; grouped, repeats folded), or t: the raw lines as written."""
        import lucytop.knowledge.monologue as lucy_monologue
        got = self.shown()
        if not got:
            return [("no thoughts yet", "dim")]
        stamp = (self.version, self.held is None, self.raw, w, len(got))   # worked out once per change, not per frame (B35)
        cached = getattr(self, "_lines", None)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        out = self._chat(got, w)
        self._lines = (stamp, out)
        return out

    def _chat(self, got, w):
        import lucytop.knowledge.monologue as lucy_monologue
        if self.raw:
            return [(fit(x["line"] if isinstance(x, dict) else x, w), "norm") for x in got]
        return [(fit(t, w), st) for t, st in lucy_monologue.chat([x if isinstance(x, dict) else {"said": x} for x in got], w)]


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


PAREN = re.compile(r"\s*\([^()]*\)$")   # a trailing "(pid 42)": dropped first when a label is too long


def label(node, most=None):
    """A node's short label: its narrative, at most mind.graph_label_chars (or most): a trailing parenthesis goes first,
    then the rest is cut with …; the id only when there is no narrative. Masked, with nothing Mermaid would read as
    syntax (owner: "shorter labels")."""
    most = max(4, int(mind_setting("graph_label_chars") if most is None else most))
    text = _clean(node.get("label")) or _clean(node.get("id"))
    if len(text) > most:
        text = PAREN.sub("", text) or text
    return text if len(text) <= most else text[:most-1].rstrip()+"…"


def list_label(node):
    """A label in the text list (one line per statement): twice mind.graph_label_chars."""
    return label(node, 2*int(mind_setting("graph_label_chars")))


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


def mind_slice(db, voice=None, focus=None, now=None, n=None):
    """(title, nodes, edges, groups {node id: lucy|luke|shared}) of the slice to draw: the ego graph around focus, else
    the voice's (or the active voice's) working set; at most n (mind.graph_nodes) nodes. Reads only."""
    import lucytop.knowledge.mind as lucy_mind
    now = time.time() if now is None else now
    mind = lucy_mind.Mind(db=db, clock=lambda: now)
    n = int(mind_setting("graph_nodes") if n is None else n)
    if focus:
        start = _resolve(db, focus)
        if start is None:
            return f"focus {_clean(focus)}: no such thing", [], [], {}
        nodes, edges = mind.graph(None, around=start, hops=int(mind_setting("graph_depth")), n=n, now=now)
        title = f"around {list_label(next((x for x in nodes if x['id'] == start), {'id': start}))} · {mind_setting('graph_depth')} hop(s)"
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


def relation(edge, most=30):
    text = _clean(edge.get("rel") or edge.get("kind"))
    return text if len(text) <= most else text[:most-1]+"…"


def mermaid_slice(nodes, edges, groups, subgraphs=None):
    """The slice as a Mermaid flowchart, labelled edges (at most mind.graph_edge_chars); one subgraph per voice (Lucy,
    Luke, Shared) when mind.graph_subgraphs (they cost width: off by default)."""
    subgraphs = bool(mind_setting("graph_subgraphs")) if subgraphs is None else subgraphs
    ids = {x["id"]: f"n{i}" for i, x in enumerate(nodes)}
    out = ["flowchart LR"]
    if subgraphs:
        for key, name in GROUPS:
            members = [x for x in nodes if groups.get(x["id"]) == key]
            if members:
                out.append(f"  subgraph {name}")
                out += [f'    {ids[x["id"]]}["{label(x)}"]' for x in members]
                out.append("  end")
    else:
        out += [f'  {ids[x["id"]]}["{label(x)}"]' for x in nodes]
    most = int(mind_setting("graph_edge_chars"))
    for e in edges:
        if e["src"] in ids and e["dst"] in ids:
            out.append(f"  {ids[e['src']]} {'-.->' if dashed(e) else '-->'}|{relation(e, most)}| {ids[e['dst']]}")
    return "\n".join(out)


def adjacency(nodes, edges, groups):
    """Too big to draw: one line per edge ("postgres —listens_on→ port 5432"; ┄ for a dashed one), then the nodes
    with no edge in the slice, by group."""
    names = {x["id"]: list_label(x) for x in nodes}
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
    drawn = [e for e in edges if e["src"] in groups and e["dst"] in groups]
    lines = [f"# Mind · {title}", "", f"{len(nodes)} things · {len(drawn)} statements · {LEGEND}", ""]
    if not nodes:
        lines.append("Nothing held right now.")
    elif too_big(nodes, drawn):
        lines += ["Too big to draw: as a list.", ""] + adjacency(nodes, drawn, groups)
    else:
        lines += ["```mermaid", mermaid_slice(nodes, drawn, groups), "```"]
    lines += ["", "## Working sets", ""] + ["- "+x.strip() if x.startswith("  ") else x for x in working_lines(None, now)]
    return lucy_store.mask_text("\n".join(lines)+"\n")[0]


LEGEND = "─ fact · ┄ hypothesis or similar"
GRAPH = "mind-graph.md"   # the drawing's own view file: only the Mermaid block, for leaf
NOT_RENDERED = re.compile(r"not rendered(?:, needs (\d+) columns)?")


def too_big(nodes, edges):
    """Past mind.graph_max_draw (nodes or edges): listed as text, never drawn."""
    big = mind_setting("graph_max_draw") or {}
    return len(nodes) > int(big.get("nodes", 8)) or len(edges) > int(big.get("edges", 10))


def cells(text):
    """Terminal columns of a line (wide characters count two, combining marks none)."""
    import unicodedata
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def unframe(lines):
    """leaf's drawing without its ┌─ mermaid ─┐ frame (two rows and four columns back for the graph), blank edges
    dropped; lines left as they are when the frame is not the expected one."""
    while lines and not lines[0].strip():
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    if len(lines) >= 3 and lines[0].startswith("┌─ mermaid") and lines[-1].startswith("└") and \
            all(x.startswith("│ ") and x.rstrip().endswith("│") for x in lines[1:-1]):
        return [x.rstrip()[2:-1].rstrip() for x in lines[1:-1]]
    return lines


def draw_graph(mermaid, width, rows, leaf=None):
    """(lines, why): leaf's drawing of the Mermaid measured before it is shown: every line within width columns and
    at most rows lines; else (None, why it does not fit) and the caller lists the slice as text. Never wraps."""
    import lucytop.knowledge.mind as lucy_mind
    if rows < 3:
        return None, f"no room to draw ({max(0, rows)} rows free)"
    path = lucy_mind.write_view(GRAPH, "```mermaid\n"+mermaid+"\n```\n")
    got = (leaf or leaf_plain)(path, width+4)   # +4: leaf's frame, taken off again below
    if got is None:
        return None, "leaf could not draw it"
    raw = got.splitlines()
    head = next((x for x in raw if x.strip()), "")
    if "not rendered" in head:
        need = NOT_RENDERED.search(head)
        return None, f"it needs {int(need.group(1))-4} columns, the pane has {width}" if need and need.group(1) else \
            f"leaf cannot draw it in {width} columns"
    lines = unframe(raw)
    wide = max((cells(x) for x in lines), default=0)
    if wide > width:
        return None, f"it needs {wide} columns, the pane has {width}"
    if len(lines) > rows:
        return None, f"it needs {len(lines)} rows, {rows} free"
    return lines, ""


def working_lines(db=None, now=None, most=None):
    """Each voice's working set, one short line per thing (at most mind.graph_working_rows each; --mind show has the
    rest): "lucy · 11 held", then "  postgres", …, "  … 3 more"."""
    import lucytop.knowledge.mind as lucy_mind
    own = db is None
    db = lucy_mind.read_only() if own else db
    if db is None:
        return []
    try:
        now = time.time() if now is None else now
        mind = lucy_mind.Mind(db=db, clock=lambda: now)
        most = int(mind_setting("graph_working_rows") if most is None else most)
        out = []
        for voice in lucy_mind.VOICES:
            items = mind.working_set(voice, now=now)
            out.append(f"{voice} · {len(items)} held")
            out += ["  "+list_label(i) for i in items[:most]]
            if len(items) > most:
                out.append(f"  … {len(items)-most} more (--mind show)")
        return out
    finally:
        if own:
            db.close()


def pane_lines(voice=None, focus=None, width=100, rows=40, now=None, leaf=None):
    """The Mind pane's body, every line within width (owner: "issues with the mermaid render", "over verbosity"): one
    title line, then the slice (at most mind.graph_pane_nodes things) drawn by leaf when it is within
    mind.graph_max_draw and the drawing measures within the pane (width, and rows less mind.graph_reserve_rows), else
    one line per statement; the things with no statement in the slice on one line; each voice's working set one line
    per thing. Reads only (and writes the drawing's view file)."""
    import lucytop.knowledge.mind as lucy_mind
    focus = read_focus().get("focus") if focus is None else focus
    db = lucy_mind.read_only()
    if db is None:
        return ["no state of mind yet (the librarian keeps it)"]
    try:
        title, nodes, edges, groups = mind_slice(db, voice, focus, now, n=int(mind_setting("graph_pane_nodes")))
        working = working_lines(db, now)
    finally:
        db.close()
    drawn = [e for e in edges if e["src"] in groups and e["dst"] in groups]
    linked = {x for e in drawn for x in (e["src"], e["dst"])}
    out = [f"{title} · {len(nodes)} thing{'' if len(nodes) == 1 else 's'} · {len(drawn)} statement{'' if len(drawn) == 1 else 's'}"]
    if not nodes:
        out.append("nothing held right now")
    elif drawn:
        shown = [x for x in nodes if x["id"] in linked]
        if too_big(shown, drawn):
            lines, why = None, f"{len(shown)} things, {len(drawn)} statements (past mind.graph_max_draw)"
        else:
            room = rows-len(out)-2-int(mind_setting("graph_reserve_rows"))
            lines, why = draw_graph(mermaid_slice(shown, drawn, groups), width, room, leaf)
        if lines:
            out += [LEGEND] + lines
        else:
            out += [f"as a list: {why}"] + adjacency(shown, drawn, groups)
    alone = [list_label(x) for x in nodes if x["id"] not in linked]
    if alone:
        out.append("no statement: " + ", ".join(alone))
    out += [""] + working
    return [fit_cells(lucy_store.mask_text(x)[0], width) for x in out]


VIEWS = ("sets", "graph", "facts")   # the Mind pane's views: sets (first, mind.pane_view), graph (m), facts (A)
GROUP_NAMES = {"lucy": "Lucy", "luke": "Luke", "shared": "Shared"}


def short_sentence(item):
    """A working-set thing as one short readable sentence: its newest fact ("postgres (pid 42) listens on port
    5432/tcp."), else its label."""
    line, name = str(item.get("line") or ""), str(item.get("label") or item.get("id") or "")
    first = line.split(" · ")[0].strip() if line and line != name else ""
    if first.startswith(name+": "):
        first = first[len(name)+2:]
    return first or name


def sets_lines(voice=None, width=100, now=None):
    """The Mind pane's first view (beta round 1, B13; owner: "its not readable"): what Lucy and Luke think about, their
    working sets as short sentences grouped Lucy / Luke / Shared (held by both), at most mind.pane_sets_rows each.
    Collector facts stay in the mind as its trusted ground; they show here only while one of them is active."""
    import lucytop.knowledge.mind as lucy_mind
    db = lucy_mind.read_only()
    if db is None:
        return ["no state of mind yet (the librarian keeps it)"]
    try:
        now = time.time() if now is None else now
        mind = lucy_mind.Mind(db=db, clock=lambda: now)
        sets = {v: mind.working_set(v, now=now) for v in lucy_mind.VOICES}
    finally:
        db.close()
    held = {v: {i["id"] for i in items} for v, items in sets.items()}
    both = set.intersection(*held.values()) if held else set()
    groups = {"shared": [i for i in sets[lucy_mind.VOICES[0]] if i["id"] in both]}
    for v in lucy_mind.VOICES:
        groups[v] = [i for i in sets[v] if i["id"] not in both]
    order = [voice, "shared"] if voice in lucy_mind.VOICES else [*lucy_mind.VOICES, "shared"]
    most = int(mind_setting("pane_sets_rows"))
    out = [f"what they think about · {' · '.join(f'{v} {len(sets[v])}' for v in lucy_mind.VOICES)} · {len(both)} shared"]
    for g in order:   # a sentence said twice in a group (a port and its process share their fact) is said once
        seen = set()
        items = [x for x in (short_sentence(i) for i in groups.get(g) or ()) if not (x in seen or seen.add(x))]
        if not items:
            continue
        out += ["", f"{GROUP_NAMES[g]} · {len(items)} thing{'' if len(items) == 1 else 's'}"]
        out += ["  "+x for x in items[:most]]
        if len(items) > most:
            out.append(f"  … {len(items)-most} more")
    if not any(groups.values()):
        out += ["", "nothing held right now"]
    return [fit_cells(lucy_store.mask_text(x)[0], width) for x in out]


def facts_lines(width=100):
    """A (the facts view): every machine fact the mind holds (open statements from the collector), newest first, at
    most mind.pane_facts_rows, one line each."""
    import lucytop.knowledge.mind as lucy_mind
    db = lucy_mind.read_only()
    if db is None:
        return ["no state of mind yet (the librarian keeps it)"]
    try:
        most = int(mind_setting("pane_facts_rows"))
        total = db.execute("SELECT COUNT(*) FROM edges WHERE source='collector' AND valid_to IS NULL").fetchone()[0]
        rows = db.execute("SELECT e.text, e.rel, e.kind, a.label, e.src, b.label, e.dst FROM edges e "
                          "LEFT JOIN nodes a ON a.id=e.src LEFT JOIN nodes b ON b.id=e.dst "
                          "WHERE e.source='collector' AND e.valid_to IS NULL ORDER BY e.valid_from DESC LIMIT ?",
                          (most,)).fetchall()
    finally:
        db.close()
    out = [f"every machine fact · {total}" + (f" · the newest {most}" if total > most else "")]
    for text, rel, kind, sl, src, dl, dst in rows:
        said = " ".join(str(text or "").split()) or f"{sl or src} {str(rel or kind).replace('_', ' ')} {dl or dst}"
        out.append("  "+said)
    if not rows:
        out.append("no machine facts yet (the librarian perceives the collector's readings)")
    return [fit_cells(lucy_store.mask_text(x)[0], width) for x in out]


def fit_cells(text, width):
    """fit() by terminal columns: a line never wider than width (cut with …)."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(text))
    if cells(text) <= width:
        return text
    while text and cells(text) > width-1:
        text = text[:-1]
    return text+"…" if width > 0 else ""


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


def read_offline():
    """True while the voices' provider is unavailable (B48, llm/offline.py); False when unknown."""
    try:
        import lucytop.llm.offline as lucy_offline
        with lucy_store.connect() as db:
            return lucy_offline.down(db)
    except Exception:
        return False


class MindFeed(Feed):
    kind = "mind"
    patterns = ("mind.*", "llm.offline", "llm.online", "llm.call")   # llm.*: the offline banner (B48)
    verbs = ("graph", "facts", "focus", "find", "hold", "zoom", "window", "close")
    labels = {"graph": "graph", "facts": "facts", "focus": "focus", "find": "voice", "window": "⧉ pop out"}

    def __init__(self, tmux=None, pane=None, voice=None, draw=True):
        super().__init__(tmux, pane)
        self.voice, self.draw = voice, draw
        first = str(mind_setting("pane_view"))
        self.view = first if first in VIEWS else "sets"   # sets (what they think about), graph (m), facts (A)
        self.at, self.width, self.drawn_width, self.pending = None, 100, None, False
        self.rows, self.drawn_rows = 40, None   # the body's height: the drawing must fit it too
        self.focus = None
        self.typing = None   # "focus" or "find" while the input line is open
        self.offline = False   # B48: the voices' provider unavailable (read on load): the banner under the header

    def keep(self):
        return 20000

    def event(self, e):
        if str(e.get("topic") or "").startswith("llm."):   # only the banner can change: no redraw of the mind
            offline = read_offline()
            if offline != self.offline:
                self.offline = offline
                self.bump()
            return
        self.load()

    def load(self):
        self.offline = read_offline()
        self.focus = read_focus().get("focus")
        width, rows = self.width, self.rows
        if self.draw:   # the pane: one line each, never wider than the pane
            got = self.view_lines(width, rows)
        else:           # off-screen (MCP): the Markdown, nothing written
            got = lucy_store.mask_text(mind_view(self.voice))[0].splitlines()
        with self.lock:
            self.items.clear()
            self.items.extend(got)
            self.at, self.drawn_width, self.drawn_rows = time.time(), width, rows
        self.error = None
        self.bump()
        return None

    def view_lines(self, width, rows):
        """The view's lines: the working sets (sets), the slice drawn by leaf measured to fit width x rows else listed
        (graph), or every machine fact (facts)."""
        if self.view == "graph":
            return pane_lines(self.voice, None, width, rows)
        if self.view == "facts":
            return facts_lines(width)
        return sets_lines(self.voice, width)

    def show_view(self, view):
        """m / A: that view, or again: back to the working sets; redrawn on the pool."""
        self.view = "sets" if self.view == view else view
        self.offset = 0
        g, f = keys.key_for("mind", "graph") or "?", keys.key_for("mind", "facts") or "?"   # from the table (B32)
        self.message = ({"sets": f"the working sets · {g} graph · {f} facts", "graph": f"the graph · {g} again: the working sets",
                         "facts": f"every machine fact · {f} again: the working sets"}[self.view], False)
        self.pool.submit(self._reload)

    def back(self):
        if self.view != "sets":
            self.show_view(self.view)
        else:
            super().back()

    def key(self, ch):
        verb = keys.lookup("mind", ch) if self.input is None and not self.help else None
        if verb in ("graph", "facts"):
            self.show_view(verb)
            return None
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
            self.view = "graph"   # a focus is a graph around one thing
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
        self.busy.start()
        try:
            self.load()
        except Exception as exc:
            self.fail(exc)
        finally:
            self.busy.stop()

    def head(self):
        if self.view == "graph":
            what = f"graph · focus {self.focus}" if self.focus else f"graph · voice {self.voice or 'active'}"
        else:
            what = {"sets": "working sets", "facts": "machine facts"}[self.view]+(f" · voice {self.voice}" if self.voice and self.view == "sets" else "")
        return f"{TITLES['mind']} · {what}" + (f" · {_clock(self.at)}" if self.at else "")

    def render(self, h, w):
        self.width, self.rows = max(20, w-1), max(1, h-2)
        if self.draw and self.drawn_width is not None and (self.drawn_width, self.drawn_rows) != (self.width, self.rows) \
                and not self.pending:
            self.pending = True   # a new size: redrawn on the pool, never here
            def job():
                try:
                    self._reload()
                finally:
                    self.pending = False
            self.pool.submit(job)
        out = super().render(h, w)
        if self.offline and len(out) >= 3:   # B48: one line under the header, the body one shorter
            out = [out[0], (fit(" "+str(lucy_config.get("llm.offline.banner")), max(1, w-1)), "yellow")]+out[1:-2]+out[-1:]
        if self.input is not None and self.typing == "focus":
            out[-1] = (fit("f focus on: "+self.input+"▏  Enter keeps (empty: the working set) · Esc cancels", max(1, w-1)), "yellow")
        return out

    def lines(self, w):
        got = self.shown()
        return [(fit_cells(x, w), "head" if i == 0 or x.startswith(("# ", "## ")) or HELD.match(x) or GROUP.match(x) else "norm")
                for i, x in enumerate(got)] if got else [("loading…", "dim")]

    # the Mind pane reads from the top (the title, then the drawing): offset counts lines scrolled down from it
    def window(self, got, body):
        self.offset = max(0, min(self.offset, max(0, len(got)-body)))
        self.start = self.offset
        return got[self.offset:self.offset+body]

    def move(self, step):
        self.offset = max(0, self.offset-step)


HELD = re.compile(r"^(lucy|luke) · \d+ held")
GROUP = re.compile(r"^(Lucy|Luke|Shared) · \d+ things?$")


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
    feed.busy.start()
    try:
        stop.wait(lucy_busy.drill())   # B10's drill (0 off): the first read held back so the busy mark shows
        after = feed.load()
    except Exception as exc:
        feed.fail(exc)
        after = None
    finally:
        feed.busy.stop()
        feed.bump()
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
    try:   # curses holds a lone Esc for ESCDELAY (1 s by default) in case a sequence follows: Esc leaves at once (B35)
        curses.set_escdelay(int(setting("esc_ms")))
    except (AttributeError, curses.error, TypeError, ValueError):
        pass
    stop = stop or threading.Event()
    threading.Thread(target=run, args=(feed, stop, subscribe), name=f"lucytop-mind-{feed.kind}", daemon=True).start()
    styles = lucy_control.palette()
    import lucytop.ui.console as lucy_console
    import lucytop.plane.freeze as lucy_freeze
    lucy_console._mouse(True)
    try:
        while True:
            with lucy_freeze.watch(f"mind:{feed.kind}", "draw"):   # the freeze log (B-16): measured and recorded only
                lucy_control.draw(screen, feed, styles)
            lucy_console.dump_clicks(feed, feed.kind)
            try:
                key = read_key(screen)
            except curses.error:
                continue
            with lucy_freeze.watch(f"mind:{feed.kind}", "key"):
                feed.key(key)
    finally:
        lucy_console._mouse(False)
        stop.set()
        feed.close()
