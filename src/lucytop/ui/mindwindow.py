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
Keys: the grammar's scope `mind` (z zooms this pane, c closes it alone, T the detail dial, V the voice; plan 44 T4 the
owner's steering keys f + - C W S on the selected line and > the "Tell <voice> ›" line), falling back to the common
keys; F1 help.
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


LEVELS = ("calm", "normal", "everything")   # the detail dial (plan 44 T4), in T's order; words: ui.mind_window.detail


def default_level():
    level = str(setting("detail_default") or LEVELS[0])
    return level if level in LEVELS else LEVELS[0]


def dial_word(level):
    return str((setting("detail") or {}).get(level) or level)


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
        self.raw = str(lucy_config.get("ui.mind_chat.view")) == "raw"   # the raw form (B18; plan 44 T4: the dial's Everything)
        self.level = "everything" if self.raw else default_level()   # the detail dial (T): calm, normal, everything
        self.in_window = False   # a region of the Mind window's one view (its steering keys work there)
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

    help_top = help_len = help_body = 0   # F1: its first visible line, its lines and its rows at the last draw

    def help_scroll(self, ch):
        """↑↓, PgUp/PgDn, g/G and the wheel scroll an F1 longer than its rows; True when ch did."""
        import lucytop.ui.help as lucy_help
        at = lucy_help.scrolled(self.help_top, ch, "mind", self.help_len, self.help_body)
        self.help_top = self.help_top if at is None else at
        return at is not None

    def help_lines(self, got, rows):
        import lucytop.ui.help as lucy_help
        self.help_len, self.help_body = len(got), rows
        self.help_top, got = lucy_help.window([(t, "norm") for t in got], self.help_top, rows)
        return got

    # ---- keys (curses thread: no I/O; tmux calls go to the pool)
    def key(self, ch):
        if ch is None:
            return None
        if self.help and isinstance(ch, tuple) and self.help_scroll(ch):
            return None
        if isinstance(ch, tuple):
            return None if self.input is not None else self._click(ch)
        if self.input is not None:
            return self._type(ch)
        self.message = ("", False)
        if keys.name(ch) == "F1":
            self.help, self.help_top = not self.help, 0
            return None
        if self.help and self.help_scroll(ch):
            return None
        verb = keys.lookup("mind", ch)
        verb = "back" if verb == "quit" else verb   # q goes back here (B40: only Home's top asks to quit)
        if self.help:
            self.help = False
            if verb == "back":
                return None
        nav = keys.navigation("mind", ch)   # B8: PgUp/PgDn a page, Home/End and g/G the oldest/newest line
        if ch in (curses.KEY_UP, curses.KEY_DOWN):
            self.pick(1 if ch == curses.KEY_UP else -1)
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
        elif verb == "detail":   # the detail dial (plan 44 T4): Calm, Normal, Everything
            self.set_detail(LEVELS[(LEVELS.index(self.level)+1) % len(LEVELS)] if self.level in LEVELS else LEVELS[0])
            self.message = (dial_word(self.level), False)
        elif verb == "voice":
            self.next_voice()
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

    def set_detail(self, level):
        """The detail dial (plan 44 T4): everything shows the raw lines (the old raw toggle); a feed adds its own."""
        self.level = level if level in LEVELS else LEVELS[0]
        self.raw, self.offset = self.level == "everything", 0

    def next_voice(self):
        self.message = (f"{keys.key_for('mind', 'voice') or '?'}: switches the voice in Thinking and the Mind window", False)

    def card_skip(self, section=None):
        """The card_keys verbs a card leaves out here: an idea's verdicts off ideas, the steering keys outside the Mind
        window's view (they act only there)."""
        skip = {"confirm", "wrong", "ignore"}
        return skip if self.in_window else skip | {"focus", "keep", "let_go"}

    def pick(self, step):
        """↑ (step 1) / ↓ (-1): a feed with selectable entries moves its selection (Picks); else it scrolls."""
        self.move(step)

    def tones(self):
        """The palette's roles (plan 44 T8) as styles "tone:<role>" (control.draw's styles)."""
        from lucytop.core.text import tones
        return {"tone:"+k: v for k, v in tones().items()}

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
        head = fit(" "+self.head(), max(1, w-len(tail)))+tail   # the head gives way first: HELD and the busy mark stay whole
        if text and self.input is None:   # said on the title line: the footer keeps its key hints to click
            out = [(fit(head+" · "+text, w), "red" if error else "head")]
        else:
            out = [(fit(head, w), "head")]
        body, regions = max(0, h-2), []
        self.body_rows = body
        if self.help:
            import lucytop.ui.help as lucy_help
            notice = keys.notice()
            got = ([notice, ""] if notice else [])+lucy_help.lines("mind", w-2)
            out += [(" "+fit(t, w-2), s) for t, s in self.help_lines(got, body)]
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


# ---- selectable lines and the readable chat (plan 44 T3, B49/B55) ---------------------------------------------------
# Every body line of Attention, Thinking and Happening belongs to an entry: ↑↓ pick one, a click selects it, a second
# click or Enter opens its card in place (whole, never cut; Esc returns). Entries are worked out once per change
# (cached on stamp() and the width) and each entry's wrapped lines are kept by its key, so a new event flows only the
# new line: nothing on the draw path does work in proportion to the history (the Bus freeze lesson, B35).

def _hhmm(at):
    try:
        return time.strftime("%H:%M", time.localtime(float(at)))
    except (TypeError, ValueError, OverflowError):
        return "--:--"


def speaker_tone(name):
    """The style of a speaker's name: "tone:<ui.palette role>" from ui.mind_window.tones, else norm."""
    role = (setting("tones") or {}).get(str(name))
    return f"tone:{role}" if role else "norm"


def text_tone(name):
    """The style of a speaker's sentence: their tone when ui.mind_window.tone_text names them, else norm."""
    return speaker_tone(name) if str(name) in (setting("tone_text") or ()) else "norm"


def chat_entry(name, at, said, width, n=1, since=None, indent=0, mark="", limit=None, style=None, show_name=True):
    """[(text, pieces)] of one chat line of Thinking or Happening: indent, HH:MM, the speaker's name (blank when it
    continues the same speaker), a mark (▸ an act, ⚖ waiting on you), then the sentence wrapped under itself (a hanging
    indent; a word, pid, port or path never split), × n since HH:MM when it repeats; at most limit lines, then
    "… more (Enter)". Colour is never the only signal: the name, the indent and the marks stay."""
    from lucytop.core.text import cells, elide, flow, repeat_note
    width = max(1, int(width))
    most = int(setting("name_width"))
    who = str(name) if show_name else ""
    who = elide(who, most) if cells(who) > most else who
    tone, style = speaker_tone(name), style or text_tone(name)
    parts = [(" "*indent, "norm"), (_hhmm(at)+" ", "dim"), (who+" "*(most-cells(who))+" ", tone)]
    if mark:
        parts.append((mark+" ", tone))
    lead = "".join(p for p, _ in parts)
    note = repeat_note(n, _hhmm(since) if since is not None else None)
    more = str(lucy_config.get("ui.text.more") or "")
    got = flow(str(said)+(" "+note if note else ""), width, lead=lead, limit=limit)

    def tail(rest):
        for marker in (note, more):
            if marker and rest.endswith(marker) and rest != marker:
                return [(rest[:-len(marker)], style), (marker, "dim")]
        return [(rest, "dim" if rest in (note, more) else style)]
    out = []
    for i, line in enumerate(got):
        if i == 0 and line.startswith(lead):
            pieces = [p for p in parts if p[0]]+tail(line[len(lead):])
        else:
            pad = len(line)-len(line.lstrip(" "))
            pieces = ([(line[:pad], "norm")] if pad else [])+tail(line[pad:])
        out.append((line, [p for p in pieces if p[0]]))
    return out


def card_lines(title, body, rows, width, style="head", skip=()):
    """A detail card (Enter): its title, the text whole (wrapped, never cut), then (label, value) rows, the keys it
    takes (ui.mind_window.card_keys bound in scope mind) and how to go back. [(text, style)]."""
    from lucytop.core.text import flow
    words = setting("card") or {}
    out = [(x, style) for x in flow(title, width)]
    out += [(x, "norm") for x in flow(body, width)] if body else []
    out.append(("", "norm"))
    for label, value in rows:
        if value not in (None, ""):
            out += [(x, "dim") for x in flow(str(value), width, lead=f"{label}: " if label else "")]
    import lucytop.ui.console as lucy_console
    chips = []
    for verb in setting("card_keys") or ():
        key = lucy_console.verb_key(verb, "mind") if verb not in skip else None
        if key is not None:
            chips.append(f"{key} {keys.VERBS.get(verb, verb).split(' (')[0].split(' / ')[0]}")
    tail = " · ".join(x for x in chips+[str(words.get("back") or "")] if x)
    if tail:
        out += [("", "norm")]+[(x, "dim") for x in flow(tail, width)]
    return out


class Picks:
    """Selectable entries (mixed into a Feed). The feed gives entries(w): [(key, [(text, style or pieces)])] (key None:
    a spacer, never selected) and card_lines(w) for self.detail; stamp(): what the entries depend on besides the
    width. sel: the selected entry's key; detail: what the card shows (None: the list)."""
    rows = True
    sel = None
    detail = None
    from_top = False    # True: the body reads from the top (Attention); else the newest at the bottom
    follow = False      # the selection moved: window() brings it into view once
    owners = ()         # each listed line's entry key, at the last draw
    width = 80          # the width of the last draw (key() works on what was drawn)

    needle = ""         # / : the text filter (plan 44 T4: every pane), case-insensitive, over each entry's lines

    def stamp(self):
        return (self.version, self.held is None, self.raw)

    def entries(self, w):
        return []

    def text_filter(self, text):
        self.needle, self.sel, self.detail, self.offset = " ".join(str(text or "").split()), None, None, 0
        self.bump()
        return f"filter: {self.needle}" if self.needle else "filter cleared"

    def card(self, w):
        return []

    def built(self, w=None):
        """The entries for width w (the last draw's when None), worked out once per change."""
        w = self.width if w is None else w
        key = (self.stamp(), w, self.needle)
        cached = getattr(self, "_built", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        got = self.entries(w)
        if self.needle:   # / : only the entries whose lines say it (once per change, like the entries)
            from lucytop.core.text import flow
            n = self.needle.casefold()
            got = [e for e in got if e[0] is not None and n in " ".join(t for t, _ in e[1]).casefold()] or \
                [(None, [(x, "dim") for x in flow(_say((setting("empty") or {}).get("filtered"), text=self.needle), w)])]
        self._built = (key, got)
        return got

    def memo(self, key, make):
        """An entry's lines by key (its text, count, width and look): wrapped once, kept while the width holds."""
        store = getattr(self, "_memo", None)
        if store is None or len(store) > 4*max(1, self.items.maxlen or 1000):
            store = self._memo = {}
        got = store.get(key)
        if got is None:
            got = store[key] = make()
        return got

    def lines(self, w):
        self.width = w
        if self.detail is not None:   # the card, worked out once per change too
            self.owners = ()
            key = (self.stamp(), w, id(self.detail) if isinstance(self.detail, dict) else self.detail)
            cached = getattr(self, "_card", None)
            if cached is None or cached[0] != key:
                cached = self._card = (key, self.card(w))
            return cached[1]
        got = self.built(w)
        flat = getattr(self, "_flat", None)
        if flat is not None and flat[0] == (self._built[0], self.sel):
            self.owners = flat[2]
            return flat[1]
        out, owners = [], []
        for key, lines in got:
            if key is not None and key == self.sel:
                lines = [(t, [(p, st if not p.strip() else "sel:"+st) for p, st in (s if isinstance(s, list) else [(t, s)])])
                         for t, s in lines]
            out += lines
            owners += [key]*len(lines)
        self._flat = ((self._built[0], self.sel), out, owners)
        self.owners = owners
        return out

    def entry_keys(self):
        return [k for k, _ in self.built() if k is not None]

    def selected(self):
        """The selected entry's key (T4's seam: f, p, x and ? act on it), or None."""
        return self.sel

    def pick(self, step):
        """↑ (1) older, ↓ (-1) newer; from no selection ↑ takes the newest (↓ the first when the body reads from the
        top); past the newest the selection ends (the list follows the newest again)."""
        order = self.entry_keys()
        if not order:
            return
        at = order.index(self.sel) if self.sel in order else (-1 if self.from_top else len(order))
        at -= step
        if at >= len(order) and not self.from_top:
            self.sel = None
        else:
            self.sel = order[max(0, min(len(order)-1, at))]
        self.detail, self.follow = None, True

    def window(self, got, body):
        if self.follow and self.detail is None and self.sel in self.owners:
            first = self.owners.index(self.sel)
            last = len(self.owners)-self.owners[::-1].index(self.sel)
            if self.from_top or self.detail is not None:
                self.offset = min(self.offset, first) if first < self.offset else max(self.offset, last-body)
            else:
                end = len(got)-self.offset
                if first < end-body:
                    self.offset = len(got)-(first+body)
                elif last > end:
                    self.offset = len(got)-last
            self.follow = False
        if self.from_top or self.detail is not None:   # a card reads from the top
            self.offset = max(0, min(self.offset, max(0, len(got)-body)))
            self.start = self.offset
            return got[self.offset:self.offset+body]
        return Feed.window(self, got, body)

    def selectable(self):
        return 0 if self.detail is not None else len(self.owners)

    def click_row(self, at, double):
        """A click selects the line's entry; a second click on it opens its card (Enter)."""
        if not 0 <= at < len(self.owners) or self.owners[at] is None:
            return
        self.sel, self.detail = self.owners[at], None
        if double:
            self.open()

    def open(self):
        order = self.entry_keys()
        if not order:
            self.message = ("nothing to open yet", False)
            return
        if self.sel not in order:
            self.sel = order[0] if self.from_top else order[-1]
        self.detail, self.offset = self.sel, 0

    def back(self):
        if self.detail is not None:
            self.detail, self.follow = None, True
        elif self.sel is not None:
            self.sel, self.offset = None, 0
        else:
            Feed.back(self)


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
    """One plain sentence for an event (the narrators; masked, capped); the topic when no narrator says anything,
    never its JSON (Enter and the raw view show that)."""
    import lucytop.knowledge.grammar as lucy_grammar
    topic, payload = str(e.get("topic") or ""), e.get("payload")
    record = {k: v for k, v in (payload.items() if isinstance(payload, dict) else ()) if v not in (None, "", [], {})}
    record.update(topic=topic, last=topic.rsplit(".", 1)[-1])
    record.pop("payload", None)   # a narratives copy that still says ${payload} falls back to the topic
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
    t = (e.get("payload") or {}).get("thread") if isinstance(e.get("payload"), dict) else None
    if isinstance(t, dict) and t.get("id") is not None:   # a conversation's event: its name shows, and / #<name> finds it
        e["said"] = f"#{' '.join(str(t.get('topic') or t.get('id')).split())[:48]} · {e['said']}"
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
    if topic in ("action.started", "action.finished"):   # stored under the proposer: the approval carries it out, not they
        import lucytop.plane.actions as lucy_actions
        return lucy_actions.carried_by((e.get("payload") or {}).get("kind") if isinstance(e.get("payload"), dict) else None)
    for pattern, who in (lucy_config.get("ui.mind_chat.topic_speakers") or {}).items():
        if fnmatch.fnmatchcase(topic, str(pattern)):
            return str(who)
    return e.get("source")


def waiting(e):
    """True when an event waits on you (ui.mind_window.waiting: its payload state, or its topic)."""
    rule = setting("waiting") or {}
    p = e.get("payload") if isinstance(e.get("payload"), dict) else {}
    return str(p.get("state") or "") in {str(x) for x in rule.get("states") or ()} or \
        any(fnmatch.fnmatchcase(str(e.get("topic") or ""), str(t)) for t in rule.get("topics") or ())


class BusFeed(Picks, Feed):
    """Happening (plan 44 T3): the librarian's Collector lines, Lucy's and Luke's acts (▸), what waits on you (⚖) and
    You, one plain sentence each, repeats folded (× n since HH:MM); raw collector events and the streams never show in
    the chat (bus.chat_hidden), only in the raw view (debugging, off the footer). Enter opens a line's card: the
    sentence whole, who and when, then the raw topic and masked JSON."""
    kind = "bus"
    verbs = ("open", "all", "find", "hold", "back", "zoom", "window", "close")   # raw (t) still works, off the footer: debugging only
    labels = {"open": "open", "raw": "raw", "all": "all", "find": "filter", "window": "⧉ pop out"}

    def __init__(self, tmux=None, pane=None, pattern="*"):
        super().__init__(tmux, pane)
        self.pattern = pattern or "*"
        self.all = False     # a: every kind, not only bus.default_filter's
        self.sel = None      # the selected line's (newest) event id (None: follow the newest)
        self.detail = None   # the event whose card shows (Enter), or None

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

    def set_detail(self, level):
        """Calm: bus.default_filter's kinds; Normal: every kind (as *); Everything: the raw lines too."""
        super().set_detail(level)
        self.all, self.sel, self.detail = self.level != "calm", None, None

    def filter_text(self):
        return self.pattern

    def set_filter(self, text):
        for p in patterns_of(text):
            if len(p) > 200:
                raise ValueError("a topic pattern is at most 200 characters")
        self.pattern = " ".join(patterns_of(text))
        self.sel, self.offset = None, 0
        return f"filter: {self.pattern}"

    def visible(self):
        """The events shown: the topic filter, and bus.default_filter's kinds unless * shows all; the chat never shows
        bus.chat_hidden's kinds (the collector's raw events: the librarian's summary lines speak for them), raw does."""
        pats, kinds = patterns_of(self.pattern), None if self.all else set(self.kinds())
        hidden = set() if self.raw else {str(k) for k in bus_setting("chat_hidden") or ()}
        words = [p.casefold() for p in pats if not any(c in p for c in "*?[")]   # / text (plan 44 T4): a plain word matches what a line says too
        said = lambda e: f"{e.get('said') or ''} {e.get('topic') or ''}".casefold()
        return [e for e in self.shown() if (any(fnmatch.fnmatchcase(str(e.get("topic")), p) for p in pats) or
                                            any(w in said(e) for w in words))
                and (kinds is None or (e.get("kind") or kind_of(e)[0]) in kinds) and (e.get("kind") or kind_of(e)[0]) not in hidden]

    def stamp(self):
        return (self.version, self.held is None, self.all, self.raw, self.pattern, tuple(self.kinds()),
                tuple(bus_setting("chat_hidden") or ()))

    def groups(self):
        """The visible events with repeats folded (core/text.py fold_repeats: an event saying what an earlier one said
        joins it at the newest, × n since the first): [{id: the newest one's id, e: it, n, since}]."""
        # worked out once per change, never per frame (owner beta B35: re-reading every kind each frame froze the pane)
        stamp = self.stamp()
        cached = getattr(self, "_groups", None)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        out = self._fold()
        self._groups = (stamp, out)
        return out

    def _fold(self):
        from lucytop.core.text import fold_repeats
        if self.raw:   # raw: every event as it came, nothing folded
            return [{"id": e["id"], "e": e, "n": 1, "since": None} for e in self.visible()]
        import lucytop.knowledge.monologue as lucy_monologue
        got = [e if "said" in e else readable(e) for e in self.visible()]
        def key(e):   # who said what: Lucy's and Luke's same sentence stay two lines (a stable key: a repeat keeps the selection)
            return (e.get("kind"), lucy_monologue.speaker(chat_source(e))[0], e.get("said"))
        return [{"id": key(e), "e": e, "n": n, "since": since if n > 1 else None}
                for e, n, since in fold_repeats(got, key=key, when=lambda e: e.get("at"))]

    def entries(self, w):
        rows = self.groups()
        if not rows:
            if self.pattern != "*":
                return [(None, [(f"no events match {self.pattern} yet", "dim")])]
            return [(None, [("no events yet" if self.all else "nothing yet beyond routine readings · * shows every kind", "dim")])]
        if self.raw:   # as before B13: time, topic, source, short payload; every event the filters let through, unfolded
            return [(g["id"], [(event_line(g["e"], w), "norm")]) for g in rows]
        import lucytop.knowledge.monologue as lucy_monologue
        marks, acts, limit = setting("marks") or {}, set(setting("acts") or ()), int(setting("item_lines"))
        out, last, cfg = [], None, (limit, setting("name_width"))
        for g in rows:   # who published it (ui.mind_chat.speakers), a name only when it changes; an Error stays red
            e = g["e"]
            name = lucy_monologue.speaker(chat_source(e))[0]
            mark = str(marks.get("waiting") or "") if waiting(e) else str(marks.get("act") or "") if name in acts else ""
            style = "tone:error" if e.get("kind") == "error" else None
            said = e.get("said") or e.get("topic", "")
            look = (g["id"], g["n"], g["since"], w, name, name == last, mark, style, cfg)
            out.append((g["id"], self.memo(look, lambda: chat_entry(name, e.get("at"), said, w, g["n"], g["since"], mark=mark,
                                                                     limit=limit, style=style, show_name=name != last))))
            last = name
        return out

    def move(self, step):
        """↑↓ and the wheel move the selection (the newest at the bottom); past the newest it follows the newest."""
        rows = self.groups()
        if not rows:
            return
        ids = [g["id"] for g in rows]
        at = ids.index(self.sel) if self.sel in ids else len(ids)
        at = at-step
        self.sel = None if at >= len(ids) else ids[max(0, at)]
        self.detail, self.follow = None, True

    def pick(self, step):
        self.move(step)

    def entry_keys(self):
        return [g["id"] for g in self.groups()]

    def open(self):
        rows = self.groups()
        g = next((g for g in rows if g["id"] == self.sel), None) or (rows[-1] if rows else None)
        if g is None:
            self.message = ("no events yet", False)
            return
        self.sel, self.detail, self.offset = g["id"], g["id"], 0   # the group's key: a repeat arriving keeps the card open

    def selectable(self):
        return 0 if self.detail is not None else len(self.owners)

    def head(self):
        rows = self.groups()
        new = ""
        if self.held is not None:
            with self.lock:
                new = f" · +{max(0, len(self.items)-len(self.held))} new"
        what = "all" if self.all else "filtered (*: all)"
        topic = "" if self.pattern == "*" else f" · topic {self.pattern}"
        return f"{TITLES['bus']} · {'raw' if self.raw else 'chat'} · {what}{topic} · {len(rows)} shown{new}"

    def card(self, w):
        """Enter: the line whole (who, when, how often), then the raw topic and the masked JSON (only here)."""
        import lucytop.knowledge.monologue as lucy_monologue
        g = next((g for g in self.groups() if g["id"] == self.detail), None)
        if g is None:
            return [("that line is gone from the list · Esc returns", "dim")]
        d = g["e"]
        from lucytop.core.text import repeat_note
        words = setting("card") or {}
        name = lucy_monologue.speaker(chat_source(d))[0]
        top = card_lines(_say(words.get("thought"), name=name, time=_clock(d.get("at"))), d.get("said") or d.get("topic", ""),
                         [(words.get("seen") or "Seen", repeat_note(g["n"], _hhmm(g["since"]) if g["since"] else None))],
                         w, speaker_tone(name), skip=self.card_skip())
        return top+[("", "norm"), (fit(f"#{d.get('id')} · {d.get('kind_name', 'Event')} · {d.get('topic', '')} · full JSON (masked)", w), "dim"),
                    (fit(event_line(d, w), w), "dim")]+[(fit(line, w), "norm") for line in event_json(d).splitlines()]


# ---- the stream of thought ------------------------------------------------------------------------------------------

def thinking_items(cursors, voice=None, now=None):
    """THINKING's one read (plan 44 T3): the thoughts after cursors ({journal, events, edges, closed}, advanced), oldest
    first, masked: Lucy's, Luke's and the librarian's streams, your steering, focus moves (what came into a voice's
    attention and what left it), shares, ideas and dreaming, each with its diary sentence (said) and its raw line.
    None when there is no store yet. Everything the Thinking pane (and MCP read_pane "thoughts" / "window") shows comes
    through here: plan 42's cloud boundary (stacks.cloud_ok) filters it in this one place when the two plans meet."""
    import lucytop.knowledge.mind as lucy_mind
    import lucytop.knowledge.monologue as lucy_monologue
    if not lucy_store.path().exists():
        return None
    state = lucy_store.open_db(create=False)
    mind_db = lucy_mind.read_only()
    try:
        now = time.time() if now is None else now
        got = lucy_monologue._gather_items(state, mind_db, now-86400, voice, cursors, int(lucy_monologue.setting("thoughts_lines")))
    finally:
        state.close()
        if mind_db is not None:
            mind_db.close()
    return [{**t, "line": lucy_store.mask_text(t["line"])[0], "said": lucy_store.mask_text(t["said"])[0]}
            for _, t in sorted(got, key=lambda t: t[0])]


class ThoughtsFeed(Picks, Feed):
    """Thinking (plan 44 T3): Lucy's, Luke's and the librarian's streams as a dialogue, newest at the bottom: Lucy flush
    left, Luke ui.mind_window.luke_indent columns in, the librarian a third speaker in dim italic (ui.mind_window.tones,
    ui.palette); your steering and focus moves are lines too; repeats fold (× n since HH:MM). Plumbing (a collector's
    fact, a pid) stays out unless asked (internals); T the raw lines as written."""
    kind = "thoughts"
    patterns = ("mind.*", "focus.*", "stream.*", "dream.*", "memory.*", "episode.ended", "journal.librarian", "journal.user")
    verbs = ("open", "find", "hold", "zoom", "window", "close")   # raw (T) still works, off the footer: debugging only
    labels = {"open": "open", "raw": "raw", "find": "filter", "window": "⧉ pop out"}
    internals = False   # T4's dial (Everything) shows the plumbing too

    def __init__(self, tmux=None, pane=None, voice=None):
        super().__init__(tmux, pane)
        self.voice = voice
        self.io = threading.Lock()   # one gather at a time (the subscriber thread and a filter change)
        self.cursors = None

    def keep(self):
        return int(setting("thoughts_keep"))

    def _gather(self, fresh):
        with self.io:
            if fresh or self.cursors is None:
                import lucytop.knowledge.monologue as lucy_monologue
                self.cursors = lucy_monologue._cursors()
            got = thinking_items(self.cursors, self.voice)
        if got is None:
            self.error = "no store yet: no thoughts"
            return []
        self.error = None
        return got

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
        return self.needle

    def set_filter(self, text):
        """/ : the text filter (plan 44 T4: the same in every pane; the voice moved to V)."""
        return self.text_filter(text)

    def set_voice(self, voice):
        """V (standalone Thinking): whose streams show, both or one voice; read again on the pool."""
        import lucytop.knowledge.mind as lucy_mind
        if voice is not None and voice not in lucy_mind.VOICES:
            raise ValueError(f"voice: {' or '.join(lucy_mind.VOICES)} (None: both)")
        self.voice, self.offset, self.sel, self.detail = voice, 0, None, None
        self.pool.submit(self._reload)
        return f"voice: {voice or 'both'}"

    def next_voice(self):
        import lucytop.knowledge.mind as lucy_mind
        order = [None, *lucy_mind.VOICES]
        self.message = (self.set_voice(order[(order.index(self.voice)+1) % len(order)] if self.voice in order else None), False)

    def set_detail(self, level):
        """Everything shows the plumbing (a collector's fact, a pid) and the lines as written."""
        super().set_detail(level)
        self.internals, self.sel, self.detail = self.level == "everything", None, None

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

    def stamp(self):
        return (self.version, self.held is None, self.raw, self.internals)

    def groups(self):
        """The thoughts shown, repeats folded (core/text.py fold_repeats: one speaker saying the same again joins the
        line at its newest, × n since the first): [{id: (speaker, sentence), t, n, since}], once per change."""
        cached = getattr(self, "_groups", None)
        if cached is not None and cached[0] == self.stamp():
            return cached[1]
        import lucytop.knowledge.monologue as lucy_monologue
        from lucytop.core.text import fold_repeats
        got = [x if isinstance(x, dict) else {"said": str(x), "line": str(x)} for x in self.shown()]
        got = [x for x in got if not x.get("raw_only") and (self.internals or not x.get("internal"))]
        out = [{"id": (lucy_monologue.speaker(t.get("who"))[0], t.get("said")), "t": t, "n": n, "since": since if n > 1 else None}
               for t, n, since in fold_repeats(got, key=lambda t: (lucy_monologue.speaker(t.get("who"))[0], t.get("said")),
                                               when=lambda t: t.get("at"))]
        self._groups = (self.stamp(), out)
        return out

    def entries(self, w):
        """The dialogue (who, HH:MM, the sentence; Luke indented), or T: the raw lines as written."""
        got = self.shown()
        if not got:
            return [(None, [("no thoughts yet", "dim")])]
        if self.raw:
            return [(("raw", i), [(fit(x["line"] if isinstance(x, dict) else x, w), "norm")]) for i, x in enumerate(got)]
        indent = {"Luke": int(setting("luke_indent"))}
        limit, out, last = int(setting("item_lines")), [], None
        cfg = (indent["Luke"], limit, setting("name_width"))   # a live settings change flows the lines again
        for g in self.groups():
            name, said = g["id"]
            look = (g["id"], g["n"], g["since"], w, name == last, cfg)
            out.append((g["id"], self.memo(look, lambda: chat_entry(name, g["t"].get("at"), said, w, g["n"], g["since"],
                                                                     indent=indent.get(name, 0), limit=limit, show_name=name != last))))
            last = name
        return out

    def card(self, w):
        """Enter: the thought whole, where it was said, how often, and the line as written (ids only here)."""
        from lucytop.core.text import repeat_note
        import lucytop.knowledge.monologue as lucy_monologue
        words = setting("card") or {}
        if isinstance(self.detail, tuple) and self.detail[:1] == ("raw",):
            got = self.shown()
            t = got[self.detail[1]] if self.detail[1] < len(got) else {}
            t = t if isinstance(t, dict) else {"said": str(t), "line": str(t)}
            g = {"n": 1, "since": None, "t": t}
        else:
            g = next((g for g in self.groups() if g["id"] == self.detail), None)
            if g is None:
                return [("that thought is gone from the list · Esc returns", "dim")]
            t = g["t"]
        name = lucy_monologue.speaker(t.get("who"))[0]
        where = str(t.get("where") or "")
        place = next((v for k, v in (words.get("where") or {}).items() if fnmatch.fnmatchcase(where, str(k))), where)
        return card_lines(_say(words.get("thought"), name=name, time=_clock(t.get("at"))), t.get("said"),
                          [(words.get("said_in") or "Said in", _say(place, name=name, task=where.partition(": ")[2])),
                           (words.get("seen") or "Seen", repeat_note(g["n"], _hhmm(g["since"]) if g["since"] else None)),
                           (words.get("written") or "As written", t.get("line"))], w, speaker_tone(name), skip=self.card_skip())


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
DASHED = ("similar", "predicts", "co_occurs")   # soft kinds drawn dashed beside hypotheses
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
                lucy_store.publish(db, "mind.focus", "control", {"focus": focus}, src="owner:mind")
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


def presence_word(state, offline):
    """The header's word for a voice in state: while the voices' provider is unavailable an idle voice is offline
    (llm.offline.voice, as on the status line), never "idle" (B48)."""
    if offline and state == "idle":
        return str(lucy_config.get("llm.offline.voice"))
    return str((setting("presence") or {}).get(state, {}).get("word") or "")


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


# ---- the readable mind (plan 44 T2): one view, a header per voice over Attention, Thinking and Happening -------------
# The Mind window is one curses view (kind "window", `--mind-pane window`): the voices' header (Lucy, then Luke, each a
# presence dot moved by bus events) on top, then three named pane regions left to right: attention (the voice's focus
# card, In mind n of m, Brought back; T7's graph takes this region on m), thinking (the streams, T3) and happening (the
# bus, T3). Each region is filled by a Feed (pane_feed(name)); the window only lays them out, draws their title rules
# and borders (the focused one in its voice's colour, ui.palette), routes keys to the focused one and clicks through
# click_map: "voice:<v>" (a header line), "pane:<name>" (a title), "pane:<name>:row:N" (a selectable row), "legend:close"
# and "key:K". Narrow rules (layout()): below ui.mind_window.stack_cols the panes stack, below one_pane_cols one shows and
# Tab moves on; the header always shows. Every read is on the subscriber thread or a pool, never on the curses thread.

LAYOUT = "window"                                 # the Mind window's one view (--mind-pane window)
PANES = ("attention", "thinking", "happening")    # left to right (stacked: top to bottom)
TITLES[LAYOUT] = "Mind"
PRESENCE = ("journal.lucy-claude", "episode.ended")   # a voice's turn opening (each step) and closing: the dot moves
DEBUG_VERBS = ("raw",)   # debugging toggles: their keys work, never as footer hints


def mode_for(width, body=None, panes=3):
    """side (by side), stack (top to bottom) or one (one pane at a time) for a window this wide (and body rows tall)."""
    if width < int(setting("one_pane_cols")):
        return "one"
    if width < int(setting("stack_cols")):
        return "stack" if body is None or body >= panes*int(setting("pane_min_rows")) else "one"
    return "side"


def _split(total, names, gaps=0):
    """[(name, start, size)]: total cells shared by ui.mind_window.mind_share / thoughts_share (the last the rest)."""
    shares = {"attention": float(setting("mind_share")), "thinking": float(setting("thoughts_share"))}
    shares["happening"] = max(0.05, 1-sum(shares.values()))
    room = max(len(names), total-gaps*(len(names)-1))
    whole = sum(shares[n] for n in names)
    sizes = [max(1, int(room*shares[n]/whole)) for n in names]
    sizes[-1] = max(1, room-sum(sizes[:-1]))
    out, at = [], 0
    for n, size in zip(names, sizes):
        out.append((n, at, size))
        at += size+gaps
    return out


def layout(h, w, focus="attention", zoom=False, hidden=(), top=2):
    """The window's regions for h x w cells: {mode, header: rows, top: first body row, footer: its row,
    panes: [(name, y, x, rows, cols)]} (a pane's first row is its title rule). top: the header's rows (and the legend's)."""
    footer = max(top, h-1)
    body = max(0, footer-top)
    mode = mode_for(w, body)
    if zoom or mode == "one":
        shown = [focus]
    else:
        shown = [n for n in PANES if n not in hidden] or [focus]
    if mode == "side" and len(shown) > 1:
        panes = [(n, top, x, body, cols) for n, x, cols in _split(w, shown, gaps=1)]
    elif mode == "stack" and len(shown) > 1:
        panes = [(n, top+y, 0, rows, w) for n, y, rows in _split(body, shown)]
    else:
        panes = [(shown[0], top, 0, body, w)]
    return {"mode": "one" if len(shown) == 1 and mode != "side" else mode, "top": top, "footer": footer,
            "panes": [p for p in panes if p[3] > 0]}


def ui_state(key, value=None):
    """A small remembered UI fact in <data folder>/ui_state.json (lucy_config.ui_state: owner-only, locked against
    Home's writes): read when value is None, else written. Off the curses thread only."""
    return lucy_config.ui_state(key, value)


def _say(template, **values):
    import string
    return string.Template(str(template or "")).safe_substitute(**values)


def _voice_words(voice):
    """{name, she, her} of a voice for the window's own texts (mind.attention.pronouns)."""
    import lucytop.knowledge.attention as lucy_attention
    who = (lucy_config.get("mind.attention.pronouns") or {}).get(voice) or {}
    return {"name": lucy_attention.name(voice), **(who if isinstance(who, dict) else {})}


def _masked(text):
    return " ".join(lucy_store.mask_text(str(text or ""))[0].split())


def attention_card(voice, got, width=100):
    """The Attention card as plain text lines (plan 44 T5, `--mind show [voice]`): the voice's header line, then the
    same entries the Attention pane draws, from got (attention(voice).as_dict())."""
    feed = AttentionFeed(tmux=lambda *a: "", pane="", voice=voice)
    try:
        feed.got = {voice: got}
        return [feed.header(voice) or ""]+[text for _, parts in feed.entries(max(20, int(width))) for text, _ in parts]
    finally:
        feed.pool.shutdown(wait=False)


class AttentionFeed(Picks, Feed):
    """The attention region: the voice's focus card, In mind n of m and Brought back (knowledge/attention.py), read for
    both voices (the header needs each one's line) on the feed's pool, coalesced: one read per burst of events."""
    kind = "attention"
    patterns = ("mind.*", "stream.*", "focus.*", "journal.lucy-claude", "journal.user", "journal.librarian", "episode.ended")
    verbs = ("open", "graph", "focus", "find", "zoom", "window", "close")
    labels = {"open": "open", "graph": "graph", "focus": "focus", "find": "filter", "window": "⧉ pop out"}
    from_top = True   # the card reads from the top
    internals = False   # the dial's Everything: raw process entities too (attention(include_internals=True))

    def __init__(self, tmux=None, pane=None, voice=None):
        super().__init__(tmux, pane)
        import lucytop.knowledge.mind as lucy_mind
        self.voice = voice if voice in lucy_mind.VOICES else lucy_mind.VOICES[0]
        self.got = {}          # {voice: Attention.as_dict()}, masked; {} until the first read
        self.dirty = False     # a read is queued

    def load(self):
        import lucytop.knowledge.attention as lucy_attention
        import lucytop.knowledge.mind as lucy_mind
        got = {v: lucy_attention.attention(v, include_internals=self.internals).as_dict() for v in lucy_mind.VOICES}
        with self.lock:
            self.got = got
        self.error = None
        self.bump()
        return None

    def event(self, e):
        with self.lock:
            if self.dirty:
                return
            self.dirty = True
        self.pool.submit(self._refresh)

    def _refresh(self):
        with self.lock:
            self.dirty = False
        self.busy.start()
        try:
            self.load()
        except Exception as exc:
            self.fail(exc)
        finally:
            self.busy.stop()

    def filter_text(self):
        return self.needle

    def set_filter(self, text):
        return self.text_filter(text)

    def set_detail(self, level):
        """Everything lists the internals too (read again on the pool when that changes)."""
        before = self.internals
        Feed.set_detail(self, level)
        self.raw, self.internals = False, self.level == "everything"
        if self.internals != before:
            self.event({})

    def header(self, voice):
        """The voice's one header line (attention.header), masked; None before the first read."""
        got = self.got.get(voice)
        return _masked(got.get("header")) if got else None

    def stamp(self):
        return (self.version, self.voice, self.internals)

    SECTIONS = ("focus", "in_mind", "ideas", "concepts", "brought_back", "set_aside")   # top to bottom

    def section_items(self, got, name):
        return list(got.get(name) or ())

    @staticmethod
    def item_text(name, item):
        text = _masked(item.get("text"))
        if name == "ideas" and (item.get("supports") is not None or item.get("contradicts") is not None):
            words = setting("card") or {}
            text += "  ("+_say(words.get("evidence_text"), supports=item.get("supports") or 0, contradicts=item.get("contradicts") or 0)+")"
        if name == "set_aside" and item.get("at"):
            text += f" ({_hhmm(item['at'])})"
        return text

    def entries(self, w):
        """The card, every line selectable: each section's title (its card lists everything in it) and each item
        (focus sentences, In mind n of m, Ideas, Concepts, Brought back, Recently set aside; an empty Ideas, Concepts
        or set-aside section is left out), each item at most two lines, then … more (Enter)."""
        import lucytop.knowledge.attention as lucy_attention
        from lucytop.core.text import flow
        got = self.got.get(self.voice)
        empty = setting("empty") or {}
        who = _voice_words(self.voice)
        if not got:
            return [(None, [(x, "dim") for x in flow(_say(empty.get("loading"), **who), w)])]
        out = []
        for name in self.SECTIONS:
            items = self.section_items(got, name)
            if not items and name in ("ideas", "concepts", "set_aside"):
                continue
            if out:
                out.append((None, [("", "norm")]))
            title = lucy_attention.title(name, self.voice) or name.replace("_", " ").capitalize()
            if name == "in_mind":
                title += " · "+_say(setting("count"), shown=len(items), total=int(got.get("total") or 0))
            out.append((("section", name), [(title, "head")]))
            if name == "set_aside":   # one line of what was set aside, newest first
                text = ", ".join(self.item_text(name, i) for i in items)
                out.append((("set_aside", 0), [(x, "dim") for x in flow(text, w, lead="  ", limit=2)]))
                continue
            for n, i in enumerate(items):
                if name == "focus":
                    lead, style = "  • ", "norm" if i.get("kind") not in ("empty", "unavailable") else "dim"
                elif name == "in_mind":
                    lead, style = "  "+(" ".join(x for x in (i.get("glyph"), i.get("trend")) if x) or "·")+" ", "dim" if i.get("routine") else "norm"
                else:
                    lead, style = f"  {i.get('glyph') or '·'} ", "norm"
                out.append(((name, n), [(x, style) for x in flow(self.item_text(name, i), w, lead=lead, limit=2)]))
            if not items and name in ("in_mind", "brought_back"):
                out.append((None, [(x, "dim") for x in flow(_say(empty.get(name), **who), w, lead="  ")]))
        return out

    def selected(self):
        """The selected item (T4's seam: f, p, x and ? act on it): {section, item} or None (a section's title: item
        None)."""
        got = self.got.get(self.voice) or {}
        if not isinstance(self.sel, tuple):
            return None
        name, n = self.sel
        if name == "section":
            return {"section": n, "item": None}
        items = self.section_items(got, name)
        return {"section": name, "item": items[n] if isinstance(n, int) and n < len(items) else None}

    def card(self, w):
        """Enter: the item whole, what kind of thing it is and why it is here (its trend, its evidence), what it refers
        to, and the keys it takes; on a section's title, everything in the section, whole."""
        import lucytop.knowledge.attention as lucy_attention
        from lucytop.core.text import flow
        words, who = setting("card") or {}, _voice_words(self.voice)
        got = self.selected() if isinstance(self.detail, tuple) else None
        if not got:
            return [("that item has left the card · Esc returns", "dim")]
        title = lucy_attention.title(got["section"], self.voice) or got["section"]
        if got["item"] is None:
            items = self.section_items(self.got.get(self.voice) or {}, got["section"])
            out = [(x, "head") for x in flow(_say(words.get("section"), title=title), w)]
            for i in items:
                out += [(x, "norm") for x in flow(self.item_text(got["section"], i), w, lead="  • ")]
            return out+[("", "norm"), (str(words.get("back") or ""), "dim")]
        i = got["item"]
        skip = set(self.card_skip()) - ({"confirm", "wrong"} if got["section"] == "ideas" else set()) - \
            ({"ignore"} if i.get("id") and self.in_window else set())
        kind = i.get("kind") or {"in_mind": "thing", "set_aside": "set_aside", "ideas": "hypothesis", "concepts": "concept"}.get(got["section"], got["section"])
        if got["section"] == "set_aside":
            kind = "set_aside"
        marks = {str(v): k for k, v in (lucy_config.get("mind.attention.trends") or {}).items()}
        trend = (words.get("trend") or {}).get(marks.get(str(i.get("trend")))) if i.get("trend") else None
        what = _say((words.get("kinds") or {}).get(kind) or kind, **who)
        what += f" · {i.get('trend')} {trend}" if trend else ""
        rows = [(words.get("kind") or "What it is", what)]
        if got["section"] == "ideas":
            rows.append((words.get("evidence") or "Evidence", _say(words.get("evidence_text"), supports=i.get("supports") or 0,
                                                                     contradicts=i.get("contradicts") or 0)))
        rows.append((words.get("ref") or "Refers to", _masked(i.get("ref") or i.get("id") or "")))
        if i.get("pending"):
            rows.append(("", _say(words.get("pending"), **who)))
        text = self.item_text(got["section"], i) if got["section"] == "set_aside" else _masked(i.get("text"))
        return card_lines(title, text, rows, w, "tone:"+self.voice, skip=skip)

    def move(self, step):
        self.offset = max(0, self.offset-step)


def line_nodes(line):
    """The mind nodes (ids or labels) a Thinking thought or a Happening event names, when it carries them: a thought's
    nodes (a share, a focus move), an event payload's ref, node, nodes, entered or left. [] when it names none."""
    out = list(line.get("nodes") or ())
    p = line.get("payload")
    if isinstance(p, str):
        try:
            p = json.loads(p)
        except ValueError:
            p = None
    if isinstance(p, dict):
        for k in ("ref", "node", "nodes", "entered", "left"):
            v = p.get(k)
            out += [str(x) for x in (v if isinstance(v, list) else [v]) if isinstance(x, (str, int)) and str(x)]
    return list(dict.fromkeys(str(x) for x in out if str(x).strip()))[:8]


def node_label(names):
    """The label of the first of names (ids or labels) that is a node in the mind, read-only; None when none is (or
    there is no mind yet). Off the curses thread only."""
    import lucytop.knowledge.mind as lucy_mind
    db = lucy_mind.read_only()
    if db is None:
        return None
    try:
        for n in names:
            row = db.execute("SELECT label FROM nodes WHERE id=?", (n,)).fetchone() or \
                db.execute("SELECT label FROM nodes WHERE lower(label)=lower(?) LIMIT 1", (n,)).fetchone()
            if row and row[0]:
                return str(row[0])
    finally:
        db.close()
    return None


class TalkLine:
    """The talk-back line over the Mind window's footer (plan 44 T4, B47; T4b: the group chat): "Say to everyone ›".
    What the owner types goes into the stream as the owner's line and to both voices ("@lucy …" or "@luke …" for one),
    delivered in the background (plane/chat.py: handoff's rules); "approve #N" (reject, a, x) is parsed here, locally,
    and asks the ⚠ first (MindWindow.send). target is the window's voice (the `?` prefill's subject); the view only
    calls open(), key(), line() and target."""

    def __init__(self, target):
        self.target = target    # the voice it goes to (V and a header click change it with the view's voice)
        self.text = None        # None: closed (the idle line shows); else what is typed so far

    def words(self):
        return setting("tell") or {}

    def name(self):
        return _voice_words(self.target)["name"]

    def prompt(self):
        return _say(self.words().get("prompt"), name=self.name())

    def open(self, start=""):
        self.text = str(start or "")

    def key(self, ch):
        """A key while the line is open: "send" (Enter on some text: the caller sends self.text and closes it),
        "cancel" (Esc), else None (typed, or Backspace)."""
        n = keys.name(ch)
        if n == "Esc":
            self.text = None
            return "cancel"
        if n == "Enter":
            return "send" if self.text and self.text.strip() else None
        if ch in BACKSPACE:
            self.text = self.text[:-1]
        elif isinstance(ch, str) and len(ch) == 1 and ch.isprintable():
            self.text += ch
        return None

    def line(self, width):
        """[(text, style)] pieces of the line for a row this wide: the prompt, then what is typed (its end kept when
        long) or the idle hint."""
        from lucytop.core.text import cells
        prompt = self.prompt()

        def hint(key, room, lead=""):   # the longest of the configured wordings that fits whole, else none (never cut)
            got = self.words().get(key)
            for text in ([got] if isinstance(got, str) else got or ()):
                text = lead+_say(text, name=self.name())
                if cells(text) <= room:
                    return [(text, "dim")]
            return []
        if self.text is None:
            return [(prompt, "tone:you")]+hint("idle", width-cells(prompt))
        room = max(1, width-cells(prompt)-1)
        typed = self.text if cells(self.text) <= room else "…"+self.text[-(room-1):]   # the end of what is typed
        return [(prompt, "tone:you"), (typed+"▏", "yellow")]+hint("typing", width-cells(prompt)-cells(typed)-1, "  ")


STEERS = ("focus", "keep", "let_go", "confirm", "wrong", "ignore")   # the owner's steering keys (VOICE_REFUSED)


class MindWindow(Feed):
    """The Mind window's one view (see above). load() and event() run on the subscriber thread (or a feed's pool);
    key() and render() do no I/O."""
    kind = LAYOUT
    erase_list, erase_top = (), 0   # forget's ⚠ card: the lines it lists (scrolled by erase_top) while it shows
    told = ()                       # what forget did, shown over the panes until a key
    patterns = ("*",)

    def __init__(self, tmux=None, pane=None, voice=None):
        super().__init__(tmux, pane)
        import lucytop.knowledge.mind as lucy_mind
        self.voices = tuple(lucy_mind.VOICES)
        self.feeds = {"attention": AttentionFeed(self.tmux, self.pane, voice),
                      "thinking": ThoughtsFeed(self.tmux, self.pane), "happening": BusFeed(self.tmux, self.pane)}
        self.graph = None          # the Mind pane's feed (i every machine fact, f's ego graph): left "mind"
        self.atlas = None          # plan 44 T7: the attention graph (ui/mindgraph.GraphFeed), m: left "graph"
        self.left = "card"         # what the attention region shows: card (attention), graph (the atlas) or mind
        self.focus = "attention"   # the focused pane (keys go to it; its border takes the voice's colour)
        self.zoom = False          # z: the focused pane alone
        self.hidden = set()        # c: panes closed in this view (Esc brings them back)
        self.legend = None         # the legend strip: None until read (first open: shown, until a key or its ✕)
        self.presence = {v: "unknown" for v in self.voices}   # thinking | idle | off | unknown, from bus events
        self.pulse = {v: False for v in self.voices}          # flips on each event of a voice's turn (the dot pulses)
        self.queued = False
        self.mode = "side"
        self.offline = False        # B48: the voices' provider unavailable: one banner line under the header
        self.presence_reads = True  # False off-screen (MCP read_pane): no tmux, the dots stay unknown
        self.tell = TalkLine(self.voice)   # the talk-back line (plan 44 T4; T4b: "Say to everyone ›")
        self._confirm = None               # the ⚠ card of "approve #N" from the line (keys.Confirm), or None
        for f in self.feeds.values():
            f.in_window = True
        self.set_detail(self.level)

    @property
    def input(self):   # the talk-back line's text while it is open (None: closed): the view's one input
        tell = self.__dict__.get("tell")
        return tell.text if tell is not None else None

    @input.setter
    def input(self, value):
        tell = self.__dict__.get("tell")
        if tell is not None:
            tell.text = value

    @property
    def voice(self):
        return self.feeds["attention"].voice

    def set_voice(self, voice):
        """V or a click on a voice's header line: Attention and the talk-back line follow that voice."""
        if voice in self.voices:
            a = self.feeds["attention"]
            if a.voice != voice:
                a.voice, a.offset, a.sel, a.detail = voice, 0, None, None
            if self.atlas is not None:
                self.atlas.set_voice(voice)
            self.tell.target = voice

    def next_voice(self):
        self.set_voice(self.voices[(self.voices.index(self.voice)+1) % len(self.voices)])

    def set_detail(self, level):
        """The detail dial (plan 44 T4, T): every region at one level, remembered by the caller."""
        Feed.set_detail(self, level)
        self.raw = False
        for f in self.feeds.values():
            f.set_detail(self.level)
        if self.__dict__.get("atlas") is not None:
            self.atlas.set_detail(self.level)

    def pane_feed(self, name):
        """The Feed filling a named region (T3, T7 fill them)."""
        if name == "attention" and self.left == "graph" and self.atlas is not None:
            return self.atlas
        if name == "attention" and self.left == "mind" and self.graph is not None:
            return self.graph
        return self.feeds[name]

    def closeables(self):
        return [*self.feeds.values(), *[f for f in (self.graph, self.atlas) if f is not None]]

    # ---- data (subscriber thread)
    def load(self):
        after = None
        for name, feed in self.feeds.items():
            try:
                got = feed.load()
                after = got if name == "happening" else after
            except Exception as exc:
                feed.fail(exc)
        try:
            self.legend = not ui_state("mind_legend_seen")
        except Exception:
            self.legend = False
        try:   # the dial as the owner last left it (T), else ui.mind_window.detail_default; off-screen never (read_pane)
            level = ui_state("mind_detail") if self.presence_reads else None
        except Exception:
            level = None
        if level in LEVELS and level != self.level:
            self.set_detail(level)
        self.offline = read_offline()
        self._presence()
        self.bump()
        return after

    def event(self, e):
        topic = str(e.get("topic") or "")
        for name, feed in self.feeds.items():
            if any(fnmatch.fnmatchcase(topic, p) for p in feed.patterns):
                try:
                    feed.event(e)
                except Exception as exc:
                    feed.fail(exc)
        shown = self.pane_feed("attention")
        if shown in (self.graph, self.atlas) and shown is not None and any(fnmatch.fnmatchcase(topic, p) for p in shown.patterns):
            try:
                shown.event(e)
            except Exception as exc:
                shown.fail(exc)
        if topic in PRESENCE:
            self.presence_event(e)
        elif time.monotonic()-self.presence_at >= float(lucy_config.get("ui.control.refresh_seconds")):
            self.presence_soon()   # a voice that stops publishes nothing: any event, this far apart, looks again
        if topic in ("llm.offline", "llm.online", "llm.call"):   # B48: any call's outcome can change offline.state()
            self.offline = read_offline()
        self.bump()

    def presence_event(self, e):
        """A voice's turn moved: its dot pulses at once (from the event, no read), then the states are read on the pool."""
        import lucytop.plane.handoff as lucy_handoff
        p = e.get("payload")
        if isinstance(p, str):
            try:
                p = json.loads(p)
            except ValueError:
                p = {}
        p = p if isinstance(p, dict) else {}
        key = str(p.get("episode") or p.get("id") or "").split("|")
        voice = {lucy_handoff.LUCY_KEY: "lucy", lucy_handoff.LUKE_KEY: "luke"}.get(key[1] if len(key) > 2 and key[0] == "lucy-claude" else None)
        if voice in self.pulse:
            self.pulse[voice] = not self.pulse[voice]
        self.presence_soon()

    presence_at = 0.0   # when the voices' states were last read (monotonic)

    def presence_soon(self):
        with self.lock:
            if self.queued:
                return
            self.queued = True
        self.pool.submit(self._presence)

    def _presence(self):
        """Each voice's state: off when its pane is gone or dead, thinking while a turn is open, else idle; unknown
        when it cannot be read. Bounded reads (ui.marks_timeout tmux calls, one indexed query)."""
        import lucytop.plane.handoff as lucy_handoff
        with self.lock:
            self.queued = False
        if not self.presence_reads:
            return
        self.presence_at = time.monotonic()
        keys_ = {"lucy": lucy_handoff.LUCY_KEY, "luke": lucy_handoff.LUKE_KEY}
        got = {}
        db = None
        try:
            db = lucy_store.open_db(create=False) if lucy_store.path().exists() else None
        except Exception:
            db = None
        try:
            for v in self.voices:
                try:
                    pane = str(self.tmux("show-options", "-qv", "-t", "main", lucy_handoff.VOICES[keys_[v]]) or "").strip()
                    dead = str(self.tmux("display-message", "-p", "-t", pane, "#{pane_dead}#{@lucy_card}") or "").strip() if pane else "1"
                except Exception:
                    got[v] = "unknown"
                    continue
                if dead[:1] != "0":
                    got[v] = "off"
                elif dead != "0":   # its card shows (lucy/panes.py): it ended, whatever its last turn says
                    got[v] = "stopped"
                else:
                    try:
                        got[v] = "thinking" if db is not None and lucy_handoff.busy(db, keys_[v]) else "idle"
                    except Exception:
                        got[v] = "unknown"
        finally:
            if db is not None:
                db.close()
        self.presence.update(got)
        self.bump()

    # ---- keys (curses thread: no I/O)
    def shown_panes(self):
        return [p[0] for p in layout(*self.size, self.focus, self.zoom, self.hidden, self.top())["panes"]]

    size = (40, 200)

    def top(self):
        return len(self.voices)+bool(self.offline)+(self.legend_rows if self.legend else 0)

    legend_rows = 0

    def next_pane(self, step=1):
        order = [p for p in PANES if p not in self.hidden] or list(PANES)   # a closed pane comes back only by Esc
        at = order.index(self.focus) if self.focus in order else -1
        self.focus = order[(at+step) % len(order)]

    def seen_legend(self):
        if self.legend:
            self.legend = False
            self.pool.submit(lambda: ui_state("mind_legend_seen", True))

    def key(self, ch):
        if ch is None:
            return None
        feed = self.pane_feed(self.focus)
        if self.confirm is not None and self.erase_list and (keys.navigation("mind", ch) or ch in (curses.KEY_UP, curses.KEY_DOWN)):
            move = {curses.KEY_UP: -1, curses.KEY_DOWN: 1, "page_up": -10, "page_down": 10, "top": -10**6, "bottom": 10**6}
            self.erase_top = max(0, self.erase_top+move.get(ch if ch in (curses.KEY_UP, curses.KEY_DOWN) else
                                                          keys.navigation("mind", ch), 0))
            return None   # scrolling forget's list never answers the card
        if self.confirm is not None:   # the ⚠ card: y decides (owner-chat), any other key or a click cancels
            card, self.confirm, self.erase_list = self.confirm, None, ()
            if not isinstance(ch, tuple):
                keys.answer(card, ch)
            return None
        if self.told:   # forget's result: any key or click puts it away (and nothing else)
            self.told = ()
            return None
        if self.help and isinstance(ch, tuple) and self.help_scroll(ch):
            return None
        if isinstance(ch, tuple):
            return None if feed.input is not None or self.tell.text is not None else self._click(ch)
        if self.tell.text is not None:   # the talk-back line takes every key until Enter or Esc
            if self.tell.key(ch) == "send":
                self.send(self.tell.text)
            return None
        if feed.input is not None:
            return feed.key(ch)
        self.seen_legend()
        self.message = ("", False)
        if keys.name(ch) == "F1":
            self.help, self.help_top = not self.help, 0
            return None
        if self.help and self.help_scroll(ch):
            return None
        verb = keys.lookup("mind", ch)
        if self.help:
            self.help = False
            if verb == "back":
                return None
        if verb == "next_pane":
            self.next_pane()
        elif verb == "voice":
            self.next_voice()
        elif verb == "detail":
            self.set_detail(LEVELS[(LEVELS.index(self.level)+1) % len(LEVELS)])
            level = self.level
            feed.message = (dial_word(level), False)
            self.pool.submit(lambda: ui_state("mind_detail", level))   # remembered, off the curses thread
        elif verb == "tell":
            self.tell.open()
        elif verb == "ask":   # ? : the talk-back line, about the selected line
            got = self.selection()
            what = (got or {}).get("item") or {}
            name = what.get("label") or what.get("text")
            self.tell.open(_say(self.tell.words().get("about"), item=_masked(name)) if name else "")
        elif verb == "focus" and self.focus == "attention" and (self.left == "mind" or self.left == "card" and self.selection() is None):
            self.show_graph(ch)   # the Mind pane's own focus, or nothing selected on the card: focus its graph on a thing
        elif verb in STEERS:
            self.steer(verb)
        elif verb == "refile":
            self.refile()
        elif verb == "unmark":
            self.unmark()
        elif verb == "zoom":
            self.zoom = not self.zoom
        elif verb == "close":
            if self.zoom or self.mode == "one" or len(self.shown_panes()) < 2:
                self.message = ("the last pane stays · Esc brings closed panes back", False)
            else:
                closed = self.focus
                self.next_pane()
                self.hidden.add(closed)
        elif verb == "back":
            self.back()
        elif verb in ("graph", "facts", "focus") and self.focus == "attention":
            self.show_graph(ch)
        else:
            feed.key(ch)
        return None

    def selection(self):
        """The focused pane's selected line as {section, item}: Attention's item (section focus, in_mind, ideas, ...),
        else {section: thinking | happening, item: {text: the sentence}}; None when nothing (or a title) is selected."""
        feed = self.pane_feed(self.focus)
        if feed is self.atlas and feed is not None:   # T7: the attention graph's selected node
            return feed.selected()
        if not isinstance(feed, Picks) or feed.sel is None:
            return None
        if isinstance(feed, AttentionFeed):
            got = feed.selected()
            item = (got or {}).get("item")
            return got if isinstance(item, dict) and item.get("kind") not in ("empty", "unavailable") else None
        if isinstance(feed, (ThoughtsFeed, BusFeed)):
            g = next((g for g in feed.groups() if g["id"] == feed.sel), None)
            line = (g or {}).get("t") or (g or {}).get("e") or {}
            said = line.get("said")
            return {"section": self.focus, "item": {"text": _masked(said), "nodes": line_nodes(line),
                                                     **({"journal": line["journal"]} if line.get("journal") else {})}} if said else None
        return None

    def refile(self):
        """J, "move line": the owner's selected chat line leaves its conversation for one of its own (plane/chat.refile,
        door mind; a voice never: VOICE_REFUSED), on the pool; only the tag changes, never the text."""
        feed, got = self.pane_feed(self.focus), self.selection()
        jid = ((got or {}).get("item") or {}).get("journal")
        none = str((setting("steer") or {}).get("refile_none") or "")
        if not jid:
            feed.message = (none, True)
            return

        def job():
            import lucytop.plane.chat as lucy_chat
            try:
                n = lucy_chat.refile(jid, "mind")
                feed.message = (lucy_chat.words("refiled", n=n) if n else none, not n)
            except Exception as exc:
                feed.message = (f"{type(exc).__name__}: {exc}", True)
            feed.bump()
        self.pool.submit(job)

    def unmark(self):
        """U: the owner undoes a voice's mark (rule: yes, corrected: …) on the selected Thinking line (plane/chat.undo_mark,
        door mind; a voice never: VOICE_REFUSED), on the pool."""
        feed, got = self.pane_feed(self.focus), self.selection()
        jid = ((got or {}).get("item") or {}).get("journal")
        none = str((setting("steer") or {}).get("unmark_none") or "")
        if not jid:
            feed.message = (none, True)
            return

        def job():
            import lucytop.plane.chat as lucy_chat
            try:
                n = lucy_chat.undo_mark(jid, "mind")
                feed.message = (lucy_chat.words("unmarked", name="the voice") if n else none, not n)
            except Exception as exc:
                feed.message = (f"{type(exc).__name__}: {exc}", True)
            feed.bump()
        self.pool.submit(job)

    def steer(self, verb):
        """f + - C W S: the owner's act on the selected line, written on the pool (knowledge/attention.steer, by the
        owner; refused from a voice's pane); what it did, or why not, shows on the pane's title."""
        words, feed = setting("steer") or {}, self.pane_feed(self.focus)
        got = self.selection()
        item = (got or {}).get("item") or {}
        if got is None:
            feed.message = (str(words.get("none") or ""), True)
            return
        if verb in ("confirm", "wrong"):
            if got["section"] != "ideas" or not item.get("id"):
                feed.message = (str(words.get("ideas") or ""), True)
                return
            arg = item["id"]
        elif verb == "ignore":
            if not item.get("id"):
                feed.message = (str(words.get("kinds") or ""), True)
                return
            arg = item["id"]   # its kind's pattern, worked out on the pool
        elif got["section"] in ("thinking", "happening"):   # a line steers only by the mind node it names
            if not item.get("nodes"):
                feed.message = (str(words.get("attention") or ""), True)
                return
            arg = item["nodes"]
        else:
            arg = item.get("label") or ([item["id"]] if item.get("id") else item.get("text"))
        voice = self.voice

        def job():
            import lucytop.knowledge.attention as lucy_attention   # imports, reads and writes off the curses thread
            try:
                if verb == "ignore":
                    what = lucy_attention.kind_pattern(arg)
                    if what is None:
                        feed.message = (str(words.get("no_kind") or ""), True)
                        return
                elif isinstance(arg, list):   # ids or labels: the first that names a node in the mind, by its label
                    what = node_label(arg)
                    if what is None:
                        feed.message = (str(words.get("attention") or ""), True)
                        return
                else:
                    what = arg
                feed.message = (str(lucy_attention.steer(voice, verb, what)["text"]), False)
            except Exception as exc:
                feed.message = (lucy_plain.say(exc, "mind"), True)
            finally:
                feed.bump()
                self.bump()
        self.pool.submit(job)

    def send(self, text):
        """Enter on the "Say to everyone" line (plan 44 T4b), on the pool: "approve #N", "reject #N", "a #N" or "x #N"
        (parsed here, no model) reads the Decision and shows the console's ⚠ card (decide()); "forget <what>" finds
        what to erase and shows its ⚠ card (forget(), doc 51); anything else is the
        owner's line (plane/chat.say, door mind) and one delivery attempt per voice it goes to (held ones go when the
        voice is free). The window stays; a failure says why and gives the text back to the line."""
        import lucytop.plane.chat as lucy_chat
        feed = self.pane_feed(self.focus)
        self.tell.text = None
        m = lucy_chat.DECIDE.match(text)
        if m:
            verb = {"a": "approve", "x": "reject"}.get(m.group(1).lower(), m.group(1).lower())
            self.decide(int(m.group(2)), verb, text)
            return
        m = lucy_chat.FORGET.match(text)
        if m:
            self.forget(m.group(1), text)
            return

        def job():
            try:
                got = lucy_chat.say(text, "mind")
                done = lucy_chat.try_now([lucy_chat.KEY[v] for v in got["to"]], self.tmux_voice())
                names = " and ".join(lucy_chat.NAME[v] for v in got["to"])
                held = any(r != "typed" for r in done.values())
                feed.message = (lucy_chat.words("held" if held else "said", names=names), False)
            except Exception as exc:
                feed.message = (lucy_plain.say(exc, "mind"), True)
                if self.tell.text is None:
                    self.tell.text = text
            feed.bump()
            self.bump()
        self.pool.submit(job)

    def tmux_voice(self):
        """The tmux deliveries use: LucyTop's own socket (handoff._tmux), bounded per call."""
        import lucytop.plane.handoff as lucy_handoff
        return lucy_handoff._tmux

    @property
    def confirm(self):
        return self.__dict__.get("_confirm")

    @confirm.setter
    def confirm(self, value):
        """The ⚠ card; set or cleared, @lucy_confirm on this pane follows on the pool (as the console's), so MCP refuses
        y, Enter and clicks while it shows."""
        if value is not self.__dict__.get("_confirm") and self.pane:
            text, pane, tmux = None if value is None else value.text, self.pane, self.tmux

            def mark():
                try:
                    if text is None:
                        tmux("set-option", "-pu", "-t", pane, "@lucy_confirm")
                    else:
                        tmux("set-option", "-p", "-t", pane, "@lucy_confirm", _masked(text)[:200] or "⚠")
                except Exception:
                    pass   # the footer's never-clipped ⚠ marker is MCP's second layer
            self.pool.submit(mark)
        self.__dict__["_confirm"] = value

    def decide(self, id, verb, said):
        """"approve #N" from the owner's line: the Decision read on the pool, the console's checks (its state, stale,
        expired), then the ⚠ card repeating id, kind, title, risk and h: tag; y runs actions.decide(db, N, verb,
        "owner-chat") on the pool. Never without the card."""
        feed = self.pane_feed(self.focus)

        def read():
            import lucytop.plane.actions as lucy_actions
            import lucytop.ui.sections.decisions as lucy_decisions
            try:
                with lucy_store.connect() as db:
                    a = lucy_actions.get(db, id)
                    if a is None:
                        raise ValueError(f"no decision #{id}")
                    if a.state not in (("proposed",) if verb == "approve" else ("proposed", "approved")):
                        raise ValueError(f"#{a.id} is {a.state}: nothing to {verb}")
                    check = lucy_actions._check_for(db, a) if verb == "approve" else None
                    stale = check(a) if check else None
                if stale:
                    raise ValueError(f"stale: {stale}")
                if verb == "approve" and time.time() > a.expires:
                    raise ValueError(f"#{a.id} expired: it can't be approved")
                question = f"{verb.capitalize()} {lucy_decisions.Decisions.describe(a)}?"
                self.confirm = keys.Confirm(question, lambda: self.pool.submit(act))
            except Exception as exc:
                feed.message = (lucy_plain.say(exc, "mind"), True)
            feed.bump()
            self.bump()

        def act():
            import lucytop.plane.actions as lucy_actions
            try:
                with lucy_store.connect() as db:
                    feed.message = (lucy_actions.decide(db, id, verb, "owner-chat"), False)
            except Exception as exc:
                feed.message = (lucy_plain.say(exc, "mind"), True)
            feed.bump()
            self.bump()
        self.pool.submit(read)

    def forget(self, what, said):
        """"forget <what>" from the owner's line (doc 51 ruling (a), door owner-chat): the librarian finds the matching
        memories and page lines by meaning on the pool (knowledge/erase.find, bounded), the ⚠ card names what goes
        ("will erase: 3 memories, 1 summary, 2 lines in people/x.md and their history"); y erases it everywhere, on the
        pool. Never without the card; never a voice's (the line is never written to stream.owner)."""
        feed = self.pane_feed(self.focus)

        def read():
            import lucytop.knowledge.erase as lucy_erase
            try:
                found = lucy_erase.find(what)
                if not found["items"] and not found["passages"] and not found["said"]:
                    raise ValueError(f"nothing found to forget for “{found['what']}”")
                lines = lucy_erase.card(found)   # listed whole before the y, under their count in words
                self.erase_list, self.erase_top = (*lines[:1], lucy_erase.counted(lines), *lines[1:]), 0
                self.confirm = keys.Confirm(f"Forget “{found['what']}” everywhere: all that is "
                                            "listed above?", lambda: self.pool.submit(lambda: act(found)))
            except Exception as exc:
                feed.message = (lucy_plain.say(exc, "mind"), True)
            feed.bump()
            self.bump()

        def act(found):
            import lucytop.knowledge.erase as lucy_erase
            try:
                self.told = (f"Forget “{found['what']}”: "+lucy_erase.erase_found(found, by="owner-chat"), "", "any key returns")
            except Exception as exc:
                self.told = (f"Forget “{found['what']}” failed: "+str(lucy_plain.say(exc, "mind")), "", "any key returns")
            feed.bump()
            self.bump()
        self.pool.submit(read)

    def show_graph(self, ch):
        """m in the attention region: the attention graph (T7) or, again, the card; i / f: the Mind pane (every machine
        fact, f's ego graph), read on its pool; i again: the card."""
        verb = keys.lookup("mind", ch)
        if verb == "graph":
            if self.atlas is None:
                import lucytop.ui.mindgraph as lucy_mindgraph
                self.atlas = lucy_mindgraph.GraphFeed(self.tmux, self.pane, self.voice)
                self.atlas.in_window, self.atlas.closable = True, False
                self.atlas.set_detail(self.level)
            self.left = "card" if self.left == "graph" else "graph"
            if self.left == "graph":
                self.atlas.set_voice(self.voice)
                self.atlas.event({})
            return
        fresh = self.graph is None
        if fresh:
            self.graph = MindFeed(self.tmux, self.pane, draw=True)
            self.graph.closable = False
        was, self.left = self.left, "mind"
        if verb == "focus":
            if fresh:
                self.graph.pool.submit(self.graph._reload)
            self.graph.key(ch)
        elif was == "mind" and self.graph.view == verb:
            self.left = "card"
        elif self.graph.view != verb:
            self.graph.show_view(verb)
        else:
            self.graph.pool.submit(self.graph._reload)

    def back(self):
        """Esc: the focused pane's own back first (a detail, a selection, the graph's view), then a zoom, then closed
        panes, then the card; else it leaves the Mind window."""
        feed = self.pane_feed(self.focus)
        if (isinstance(feed, Picks) or feed is self.atlas) and (feed.detail is not None or feed.sel is not None):   # a card, then a selection
            feed.back()
        elif feed is self.graph and self.graph.view != "sets":
            self.graph.show_view(self.graph.view)
        elif self.zoom:
            self.zoom = False
        elif self.hidden:
            self.hidden.clear()
        elif feed is self.graph or feed is self.atlas:
            self.left = "card"
        else:
            for f in self.closeables():
                f.offset = 0
            self.leave()

    def _click(self, ch):
        import lucytop.ui.console as lucy_console
        _, button, x, y = (tuple(ch)+(0, 0, 0, 0))[:4]
        if button in lucy_console.WHEEL:   # the wheel scrolls the pane under the pointer
            for name, py, px, rows, cols in self.rects:
                if py <= y < py+rows and px <= x < px+cols:
                    self.pane_feed(name).move(-lucy_console.WHEEL[button]*lucy_console.wheel_lines()*max(1, int(getattr(ch, "steps", 1))))
            return None
        if button != 0:
            return None
        action = next((a for row, c0, c1, a in self.regions if row == y and c0 <= x < c1), None)
        if action is None:
            return None
        self.seen_legend()
        kind, _, arg = action.partition(":")
        if kind == "key":
            return self.key(lucy_console.KEY_CHARS.get(arg, arg))
        if kind == "voice":
            self.set_voice(arg)
        elif kind == "tell":   # a click on the talk-back line opens it
            self.tell.open()
        elif kind == "legend":
            pass
        elif kind == "graph" and self.atlas is not None:   # T7: a node selects (twice: its card), an edge says its statement
            self.focus = "attention"
            now = time.monotonic()
            last, when = self.last_click
            double = last == action and now-when <= float(lucy_config.get("ui.mouse.double_click_ms"))/1000
            self.last_click = (None, 0.0) if double else (action, now)
            self.atlas.click(arg, double)
        elif kind == "pane":
            name, _, row = arg.partition(":row:")
            self.focus = name if name in PANES and name not in self.hidden else self.focus
            if row:
                now = time.monotonic()
                last, when = self.last_click
                double = last == action and now-when <= float(lucy_config.get("ui.mouse.double_click_ms"))/1000
                self.last_click = (None, 0.0) if double else (action, now)
                self.pane_feed(self.focus).click_row(int(row), double)
        return None

    # ---- drawing
    rects = ()

    def render(self, h, w):
        from lucytop.core.text import cells, elide, flow, fit_hints
        W = max(1, w-1)   # curses never writes the last column
        self.size = (h-1, W)   # the panes' share: the talk-back line takes the row over the key bar
        canvas = [[] for _ in range(max(0, h))]   # per row: [(x, text, style)]
        regions = []

        def put(y, x, text, style, most):
            if 0 <= y < h and most > 0:
                text = elide(text, most, "end") if cells(text) > most else text
                canvas[y].append((x, text, style))
                return cells(text)
            return 0

        # the header: one line per voice, Lucy then Luke (always shown)
        for y, v in enumerate(self.voices):
            state = self.presence.get(v, "unknown")
            look = (setting("presence") or {}).get(state) or {}
            dot = str(look.get("pulse") if state == "thinking" and self.pulse.get(v) and look.get("pulse") else look.get("dot") or "·")
            role = v if look.get("tone") == "voice" else str(look.get("tone") or "dim")
            line = self.feeds["attention"].header(v) if state not in ("off", "stopped") else None
            name = _voice_words(v)["name"]
            text = line or name
            word = presence_word(state, self.offline)
            tail = " · "+word if word else ""
            x = put(y, 0, dot+" ", "tone:"+role, W)
            x += put(y, x, text, "tone:"+v if v == self.voice else "norm", W-x-cells(tail))   # the word keeps its room
            if tail:
                put(y, x, tail, "dim", W-x)
            regions.append((y, 0, W, f"voice:{v}"))
        top = len(self.voices)
        if self.offline:   # B48: one line under the header while the voices can't think
            put(top, 0, str(lucy_config.get("llm.offline.banner")), "yellow", W)
            top += 1
        self.legend_rows = 0
        if self.legend:   # the first open: the legend strip under the header, and its ✕
            close = " ✕ "
            lines = [x for t in setting("legend") or () for x in flow(str(t), max(1, W-cells(close)-1))]
            for i, t in enumerate(lines):
                put(top+i, 0, t, "dim", W-cells(close)-1)
            if lines:
                put(top, W-cells(close), close, "select", cells(close))
                regions.append((top, W-cells(close), W, "legend:close"))
            self.legend_rows = len(lines)
        lay = layout(h-1, W, self.focus, self.zoom, self.hidden, self.top())
        self.mode = mode_for(W, max(0, lay["footer"]-lay["top"]))
        self.rects = tuple(lay["panes"])
        colour = "tone:"+self.voice
        if self.help:   # F1: the legend, then the keys, over the panes
            import lucytop.ui.help as lucy_help
            notice = keys.notice()
            got = [str(t) for t in setting("legend") or ()]
            got = [x for t in got for x in flow(t, max(1, W-2))]+[""]+([notice, ""] if notice else [])+lucy_help.lines("mind", W-2)
            for i, (t, style) in enumerate(self.help_lines(got, max(0, lay["footer"]-lay["top"]))):
                put(lay["top"]+i, 1, t, style, W-2)
        elif self.told:   # what the owner's y on forget's card did, whole, until a key
            for i, t in enumerate([x for t in self.told for x in flow(t, max(1, W-2))][:max(0, lay["footer"]-lay["top"])]):
                put(lay["top"]+i, 1, t, "yellow" if i == 0 else "norm", W-2)
        elif self.confirm is not None and self.erase_list:   # forget's ⚠ card: every item it erases, ↑/↓ PgUp/PgDn scroll
            room = max(1, lay["footer"]-lay["top"]-1)
            items = self.erase_list
            self.erase_top = max(0, min(self.erase_top, len(items)-room+(1 if len(items) > room else 0)))
            shown = items[self.erase_top:self.erase_top+(room if len(items) <= room else room-1)]
            put(lay["top"], 1, elide("⚠ will erase (y erases, any other key cancels · ↑/↓ scroll):",
                                     W-2, "end"), "yellow", W-2)
            for i, t in enumerate(shown):
                put(lay["top"]+1+i, 1, elide(t, W-2, "end"), "norm", W-2)
            below = len(items)-self.erase_top-len(shown)
            if below > 0 or self.erase_top:
                put(lay["top"]+1+len(shown), 1, f"… {self.erase_top} above, {below} more below (↑/↓ scrolls)", "dim", W-2)
        else:
            for name, py, px, rows, cols in lay["panes"]:
                self.draw_pane(put, regions, name, py, px, rows, cols, colour, lay)
            if lay["mode"] == "side":   # the borders between panes: the focused pane's in its voice's colour
                for name, py, px, rows, cols in lay["panes"][1:]:
                    left = next(p[0] for p in lay["panes"] if p[2]+p[4]+1 == px)
                    style = colour if self.focus in (name, left) else "dim"
                    for y in range(py, py+rows):
                        put(y, px-1, "│", style, 1)
        # the talk-back line (plan 44 T4): "Tell <voice> ›", a click opens it
        if lay["footer"] < h-1 and self.confirm is not None:   # the ⚠ card's question whole: its "(risk, h:tag)?" end never cut
            card = self.confirm.text
            at = card.rfind(" (")
            tail = card[at:] if at > 0 else ""
            put(lay["footer"], 0, elide(card[:len(card)-len(tail)], max(1, W-cells(tail)), "end")+tail, "yellow", W)
        elif lay["footer"] < h-1:
            x = 0
            for piece, style in self.tell.line(W):
                x += put(lay["footer"], x, piece, style, W-x)
            regions.append((lay["footer"], 0, W, "tell"))
        # the footer: the focused pane's input line, else its key hints (never cut: dropped by priority, F1 kept)
        feed = self.pane_feed(self.focus)
        foot = h-1
        if self.confirm is not None:   # the ⚠ card (approve #N from the line): the console's never-clipped marker first
            import lucytop.ui.console as lucy_console
            whole = lucy_console.MARK+lucy_console.question(self.confirm.text).removeprefix("⚠").strip()
            put(foot, 0, whole if cells(whole) <= W else lucy_console.MARK+lucy_console.YES_HINT.strip(), "yellow", W)   # cut: the row above holds it whole
        elif feed.input is not None:
            what = "f focus on: " if getattr(feed, "typing", None) == "focus" else "/ "
            put(foot, 0, what+feed.input+"▏  Enter keeps · Esc cancels", "yellow", W)
        else:
            hints = [(f"{k} {v}", 10-i, k) for i, (k, v) in enumerate(self.footer_verbs(feed))]
            hints.append(("F1 help", 100, "F1"))
            x = 0
            for text, _, k in fit_hints(hints, W, sep="  ", cost=lambda hint: cells(hint[0])+2):   # +2: the key's chip
                n = put(foot, x, " "+k+" ", "select", W-x)
                n += put(foot, x+n, text[len(k):], "dim", W-x-n)
                regions.append((foot, x, x+n, f"key:{k}"))
                x += n+2
        self.regions = tuple(r for r in regions if r[0] < h)
        return [self._compose(row, W) for row in canvas]

    def footer_verbs(self, feed):
        """[(key, word)] of the footer: Tab and the talk-back key first, then the focused feed's verbs (a list's
        steering keys among them), the voice and the dial (its level), each bound in scope mind."""
        import lucytop.ui.console as lucy_console
        out = []
        steer = ("focus", "keep", "let_go") if isinstance(feed, Picks) else ()
        labels = {**feed.labels, "keep": "keep", "let_go": "let go", "tell": "say", "voice": "voice",
                  "detail": dial_word(self.level)}
        for verb in ("next_pane", "tell", *[v for v in feed.verbs if v == "open"], *steer,
                     *[v for v in feed.verbs if v not in ("open", *steer)], "voice", "detail"):
            if verb == "close" and (self.zoom or self.mode == "one"):
                continue   # one pane shows: nothing to close
            if verb in DEBUG_VERBS:
                continue   # raw and debug toggles work, but stay off the footer (Global Constraints)
            key = lucy_console.verb_key(verb, "mind")
            if key is not None and all(k != key for k, _ in out):
                out.append((key, labels.get(verb) or keys.VERBS.get(verb, verb).split(" (")[0].split(" / ")[0]))
        return out

    def draw_pane(self, put, regions, name, py, px, rows, cols, colour, lay):
        """One region: its title rule (all three as tabs when one pane shows), then its feed's body."""
        from lucytop.core.text import cells
        titles = setting("titles") or {}
        word = lambda n: _say(titles.get(n) or n.upper(), name=_voice_words(self.voice)["name"])
        focused = name == self.focus
        if lay["mode"] == "one" or self.zoom:   # tabs: every pane's title, the shown one in its colour
            x = px
            mark = self.pane_feed(name).busy.text() or self.busy.text()
            tabs = [n for n in PANES if n not in self.hidden]
            for n in tabs:
                label = f" {word(n)} " + (f"{mark} " if mark and n == name else "")
                got = put(py, x, label, colour if n == name else "dim", px+cols-x)
                regions.append((py, x, x+got, f"pane:{n}"))
                x += got
                if n != tabs[-1]:
                    x += put(py, x, "│", "dim", px+cols-x)
            text, _ = self.pane_feed(name).message   # what a key did (a steering act), after the tabs when it fits whole
            if text and cells(" · "+text) <= px+cols-x:
                put(py, x, " · "+text, "dim", px+cols-x)
        else:
            mark = self.pane_feed(name).busy.text() or self.busy.text()   # B10: a spinner while the region reads
            label = f"─ {word(name)} " + (f"{mark} " if mark else "")
            got = put(py, px, label, colour if focused else "dim", cols)
            text, _ = self.pane_feed(name).message
            if focused and text:
                got += put(py, px+got, "· "+text+" ", "dim", cols-got)
            put(py, px+got, "─"*max(0, cols-got), colour if focused else "dim", cols-got)
            regions.append((py, px, px+cols, f"pane:{name}"))
        body = max(0, rows-1)
        feed = self.pane_feed(name)
        if hasattr(feed, "drawn_width"):   # the graph draws for its region's size, redrawn on the pool when it changes
            feed.width, feed.rows = max(20, cols), max(1, body)
            if feed.drawn_width is not None and (feed.drawn_width, feed.drawn_rows) != (feed.width, feed.rows) and not feed.pending:
                feed.pending = True
                def job(feed=feed):
                    try:
                        feed._reload()
                    finally:
                        feed.pending = False
                feed.pool.submit(job)
        if hasattr(feed, "graph_regions"):   # T7: the graph draws for the body's rows
            feed.body_rows = body
        lines = self.body(name, feed, cols, body)
        for i, (text, style) in enumerate(lines):
            if isinstance(style, list):   # coloured pieces in order (a chat line: time, speaker, mark, sentence)
                x = px
                for piece, st in style:
                    x += put(py+1+i, x, piece, st, px+cols-x)
            else:
                put(py+1+i, px, text, style, cols)
        if feed.rows is True and feed.error is None:   # every listed line is selectable (B49); a card's lines are not
            start = feed.start
            regions += [(py+1+i, px, px+cols, f"pane:{name}:row:{start+i}") for i in range(len(lines)) if start+i < feed.selectable()]
        if hasattr(feed, "graph_regions"):   # T7: every node and edge the graph placed
            regions += feed.graph_regions(py+1, px)
        feed.body_rows = body

    def body(self, name, feed, cols, rows):
        """A region's visible lines: the feed's, or its empty state (ui.mind_window.empty) while it has nothing."""
        from lucytop.core.text import flow
        if name in ("thinking", "happening") and feed is self.feeds[name] and not feed.shown() and feed.held is None:
            empty = (setting("empty") or {}).get(name)
            got = [(x, "dim") for x in flow(_masked(empty), cols)]
            if feed.error is not None:
                got += [(x, "dim") for x in flow(str(feed.error), cols)]
            return got[:rows]
        if feed.error is not None and not (name == "attention" and self.left == "card" and feed.got):
            return [(x, "red") for x in flow(f"unavailable — {feed.error}", cols)][:rows]
        return feed.window(feed.lines(cols), rows)

    @staticmethod
    def _compose(items, W):
        """(text, [(piece, style)]) of one row's pieces, gaps filled with spaces, never wider than W cells."""
        from lucytop.core.text import cells
        pieces, x = [], 0
        for at, text, style in sorted(items, key=lambda p: p[0]):
            if at < x:
                continue
            if at > x:
                pieces.append((" "*(at-x), "norm"))
                x = at
            pieces.append((text, style))
            x += cells(text)
        while pieces and x > W:   # never past the window
            text, style = pieces.pop()
            x -= cells(text)
        return "".join(p for p, _ in pieces), pieces or [("", "norm")]

    def close(self):
        for f in self.closeables():
            f.close()
        super().close()


FEEDS = {"mind": MindFeed, "thoughts": ThoughtsFeed, "bus": BusFeed, LAYOUT: MindWindow, "attention": AttentionFeed}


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
            if kind == LAYOUT:   # the whole view: no tmux (the dots stay unknown), no first-open legend
                feed.presence_reads = False
            feed.load()
            if kind == LAYOUT:
                feed.legend = False
                for f in feed.closeables():
                    f.pool.submit(lambda: None).result(timeout=float(lucy_config.get("ui.marks_timeout"))*4)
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
    if hasattr(feed, "tones"):   # the palette's roles (plan 44 T8) as "tone:<role>" styles
        styles.update(feed.tones())
    styles.update({"sel:"+k: v | curses.A_REVERSE for k, v in list(styles.items())})   # a selected line: reversed, its tone kept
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
