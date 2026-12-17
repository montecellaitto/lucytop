"""Lucy Control: one console view with sections (design 28 §2.2), plan 36 Task 3.

The section list (0-9, from ui/sections' REGISTRY) runs full height on the left; the selected section's rows sit on
the right. Digits switch sections, ↑↓ move the selection, which is bound by row key (item id), never by position.
Every row verb goes through keys.dispatch: a destructive verb shows the ⚠ y/n first, worded by the section's
non-acting question(verb, key), and the section's act runs only after y. While a ⚠ shows, the pane option
@lucy_confirm holds the question (masked, capped; cleared when it is answered), which MCP's dashboard_key/click read
before y, Enter or a click (final review C-1); the footer starts with MARK, never clipped. F8 opens Decisions when it holds anything, else the last section used (@lucy_ctl_section).

Never freeze: tick() and key() do no I/O. Sections load on the pool; tmux (the remembered section) is one bounded
call on the pool."""
import curses
import os
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.ui.plain as lucy_plain
import lucytop.core.keys as keys
import lucytop.ui.scroll as lucy_scroll
import lucytop.ui.busy as lucy_busy
import lucytop.ui.sources as sources
import lucytop.ui.help as lucy_help
from lucytop.core.text import fit, fit_hints

OPTION = "@lucy_ctl_section"
CONFIRM_OPTION = "@lucy_confirm"   # set on this pane while a ⚠ shows: MCP refuses y, Enter and clicks (lucy/mcp.py)
CONFIRM_CAP = 200                  # characters of the question kept in it
INPUT_OPTION = "@lucy_input"       # set on this pane to the input line's verb (set, find) while one is open: MCP never
                                   # types into or saves a value line (seam 5 I-1)
OWNER_OPTION = "@lucy_owner_only"  # set on this pane while an owner-only row is selected (section.owner_only(key), the
                                   # Self-modification row): MCP refuses keys.OWNER_ROW_REFUSED and dashboard_confirm
POP = " ⧉ "                       # B9: the header's pop-out chip (a click region popout:section)
MARK = "⚠ y/n? "                   # the footer's first characters while a ⚠ shows; the question is clipped after it
YES_HINT = "  Y yes · any other key cancels"
TYPED = ("set", "find", "make_set")   # verbs that open the input line, prefilled from the section's initial(verb, key)
INPUT_LABELS = {"set": "= {key}: ", "find": "/ ", "make_set": "set name: "}   # the input line's label per verb
BACKSPACE = (curses.KEY_BACKSPACE, "\x7f", "\b", 127, 8)
SET_TAIL = "Enter saves · Esc cancels"   # the = line's footer tail: MCP reads it on screen when @lucy_input is unset
MARK_TRIES = 2                     # tries of one @lucy_input/@lucy_confirm write (each bounded by ui.marks_timeout)
# The footer's key hints (owner beta B14/B15: "the buttons should all do something"): a section lists the verbs its rows
# act on (its `verbs`, else open only); every section also takes hold and window, Esc goes back and F1 is help. Each
# hint is a chip a click runs as its key (click_map()), through the same door as the key, so a destructive verb still
# asks its ⚠ y/n. MCP dashboard_click never reaches the footer row (lucy/mcp.py): a voice presses keys by name only.
SHARED_VERBS = ("hold", "window")
LABELS = {"open": "open", "toggle": "on/off", "always_allow": "always", "versions": "versions", "undo": "undo",
          "hold": "hold", "window": "⧉ pop out", "back": "back", "help": "help", "make_set": "add to set"}
KEY_CHARS = {"Enter": "\n", "Esc": "\x1b", "Space": " ", "Tab": "\t", "F1": curses.KEY_F1}
ROWMAP_MAX = 400                   # rows a section may have for the per-row line map; past it the bottom-aligned guess
WHEEL = {64: -1, 65: 1}            # SGR wheel up / down: rows up / down (ui.mouse.wheel_lines a notch; a coalesced
                                   # burst from cli.read_key carries .steps notches); 66/67 (sideways): nothing is
                                   # wider than its pane here, so ignored


def verb_key(verb, scope="control"):
    """The key the table binds to verb (the view's scope first, then common), or None when it is unbound."""
    table = keys.table()
    for binds in (table.get(scope, {}), table.get("common", {})):
        for key, bound in binds.items():
            if bound == verb:
                return key
    return None


def chips(verbs, w, labels=None):
    """[(key name, text)] of footer hints that fit in w columns: verbs in order, Esc back and F1 help always last. labels:
    a section's own words for a verb (Stacks: forget is "archive"), over LABELS."""
    out, labels = [], {**LABELS, **(labels or {})}
    for verb in verbs:
        key = verb_key(verb)
        if key is not None and all(k != key for k, _ in out):
            out.append((key, f"{key} {labels.get(verb, verb)}"))
    tail = [(verb_key("back") or "Esc", f"{verb_key('back') or 'Esc'} back"), ("F1", "F1 help")]
    room = w-sum(len(t)+4 for _, t in tail)
    kept = []
    for key, text in out:
        if room-(len(text)+4) < 0:
            break
        kept.append((key, text))
        room -= len(text)+4
    return kept+tail


def row_hint(sec, key):
    """The selected row's one-line hint (B5, ui.console.hints.<section name>): its text, or the first row-key pattern
    (fnmatch) that matches, else "*"; "" without one."""
    import fnmatch
    try:
        hints = (lucy_config.get("ui.console.hints") or {}).get(getattr(sec, "name", ""))
    except Exception:
        return ""
    if isinstance(hints, dict):
        text = next((t for p, t in hints.items() if p != "*" and fnmatch.fnmatchcase(str(key), str(p))), hints.get("*", ""))
    else:
        text = hints or ""
    return str(text).replace("⚠ ", "⚠")   # a hint never reads as a ⚠ question to MCP's screen guard (CONFIRMING)


def hint_rows():
    try:
        return int(lucy_config.get("ui.console.hint_min_rows"))
    except Exception:
        return 10


def wheel_lines():
    try:
        return max(1, int(lucy_config.get("ui.mouse.wheel_lines")))
    except Exception:
        return 3


def _tmux(*args):
    import lucytop.ui.control as lucy_control
    return lucy_control.tmux_call(*args, timeout=float(lucy_config.get("ui.marks_timeout")))


def question(text):
    """A ⚠ line the MCP guard recognises (⚠ … ?), with the y/n hint."""
    text = str(text).strip()
    text = text if text.startswith("⚠") else "⚠ "+text
    return (text if "?" in text else text+"?")+YES_HINT


def quit_confirm():
    """B40: the ⚠ quit (detach only) as a keys.Confirm (ui/control.quit_confirm)."""
    import lucytop.ui.control as lucy_control
    return lucy_control.quit_confirm()


class Console:
    """State and keys for the console. tick() and key() never wait on I/O."""
    def __init__(self, pool=None, clock=time.monotonic, tmux=_tmux, sections=None, leaf=None, pane=None):
        self.pool, self.clock, self.tmux = pool or ThreadPoolExecutor(max_workers=2), clock, tmux
        self.pane = pane or os.environ.get("TMUX_PANE")   # this console's pane: @lucy_confirm is set on it
        self.marks = ThreadPoolExecutor(max_workers=1)    # @lucy_confirm writes, in order, off the curses thread
        self._confirm = None
        self._input = None
        self._mark(None)                                   # a stale mark from a console that died mid-question goes
        self._mark(None, INPUT_OPTION)
        self._owner = False
        self._mark(None, OWNER_OPTION)
        self.leaf = leaf            # the leaf pane (ui/leafpane.Leaf): follows the selected row's document; None in tests
        self.leaf_due = 0.0         # when tick next checks that the leaf pane exists (ui.leaf.heal_seconds)
        problems = []
        if sections is None:
            import lucytop.ui.sections as lucy_sections
            sections, problems = lucy_sections.discover()
        self.sections = {s.index: s for s in sections}
        self.order = sorted(self.sections)
        self.current = self.order[0] if self.order else None
        self.data, self.errors, self.rowkeys, self.sel, self.due = {}, {}, {}, {}, {}
        self.pending = {}           # slot -> (future, done)
        self.confirm = None         # a keys.Confirm on screen (a property: it marks @lucy_confirm)
        self.input = None           # [verb, row key, text] while = or / types in the footer (a property: marks @lucy_input)
        problems += keys.check()    # once, at this view's start: collisions and the like (keys.notice() shows too)
        self.message = ("; ".join(problems), True) if problems else ("", False)
        self.held = self.help = False
        self.offset, self.work = 0, 0
        self.last, self.opening = None, False
        self.opened = clock()       # B10: the drill holds the first reads back from here (ui.busy.drill_ms)
        self.loading = {}           # section index -> clock its load was asked (its busy mark's elapsed time)
        self.running = {}           # work slot -> (section index, row key, verb, clock): a row action running (⟳)
        self.code, self.code_due, self.outdated = None, 0.0, False   # core/fresh.py Watch: the code changed under this pane
        self.touched = clock()
        self.submit("last", lambda: self.tmux("show-options", "-qv", "-t", "main", OPTION), self._last)

    def close(self):
        self._mark(None)
        self._mark(None, INPUT_OPTION)
        self._mark(None, OWNER_OPTION)
        self.marks.shutdown(wait=False)   # the clear still runs
        self.pool.shutdown(wait=False, cancel_futures=True)

    @property
    def confirm(self):
        """The keys.Confirm on screen, or None; setting it marks or clears @lucy_confirm on the pool."""
        return self._confirm

    @confirm.setter
    def confirm(self, value):
        if value is not self._confirm:
            self._mark(None if value is None else value.text)
        self._confirm = value

    @property
    def input(self):
        """[verb, row key, text] of the open input line, or None; opening or closing it marks @lucy_input."""
        return self._input

    @input.setter
    def input(self, value):
        if (value is None) != (self._input is None) or (value is not None and value[0] != self._input[0]):
            self._mark(None if value is None else "find" if value[0] == "find" else "set", INPUT_OPTION)   # any typed value but a filter reads as "set" to MCP: a voice never types it
        self._input = value

    def _mark(self, text, option=CONFIRM_OPTION):
        """Set (text) or clear (None) option (@lucy_confirm, @lucy_input) on this pane: one bounded tmux call on the
        marks thread, never here."""
        if not self.pane:
            return
        pane, tmux = self.pane, self.tmux
        def job():
            for _ in range(MARK_TRIES):
                try:
                    if text is None:
                        tmux("set-option", "-pu", "-t", pane, option)
                    else:
                        import lucytop.plane.store as lucy_store
                        tmux("set-option", "-p", "-t", pane, option, lucy_store.mask_text(" ".join(str(text).split()))[0][:CONFIRM_CAP] or "⚠")
                    return
                except Exception:
                    pass   # still unset: MCP reads the never-clipped ⚠ marker or the = line's SET_TAIL on screen
        try:
            self.marks.submit(job)
        except RuntimeError:
            pass

    def _sync_owner(self):
        """Mark @lucy_owner_only while the selected row is owner-only (the section's owner_only(key)); no I/O here."""
        try:
            sec = self.sections.get(self.current)
            owner = bool(sec is not None and getattr(sec, "owner_only", None) and sec.owner_only(self.selected()))
        except Exception:
            owner = True   # unknown: fail closed
        if owner != self._owner:
            self._owner = owner
            self._mark("1" if owner else None, OWNER_OPTION)

    # ---- background work
    def submit(self, slot, fn, done):
        if slot in self.pending:
            return False
        self.pending[slot] = (self.pool.submit(fn), done)
        return True

    def _last(self, got, error):
        text = str(got or "").strip()
        self.last = int(text) if error is None and text.isdigit() and int(text) in self.sections else None

    def tick(self):
        """Swap in finished work, resolve an F8 opening, start due loads. Returns True when the screen changed."""
        changed = False
        for slot, (future, done) in list(self.pending.items()):
            if future.done():
                if isinstance(slot, tuple) and slot[0] == "load" and slot[1] not in self.data and lucy_busy.drilling(self.opened, self.clock):
                    continue   # B10's drill: a first read is held back so the busy mark shows
                del self.pending[slot]
                if isinstance(slot, tuple) and slot[0] == "load":
                    self.loading.pop(slot[1], None)
                try:
                    result, error = future.result(), None
                except Exception as exc:
                    result, error = None, exc
                done(result, error)
                changed = True
        if self.opening and 0 in self.sections and ("load", 0) not in self.pending and "last" not in self.pending \
                and (0 in self.data or 0 in self.errors):
            self.opening = False
            held = self.data.get(0)
            held = held.get("open") if isinstance(held, dict) else held   # Decisions: its open rows, never the recent closed ones
            self.show(0 if held else self.last if self.last is not None else self.order[0], remember=False)
            changed = True
        if self.current is not None and not self.held and self.clock() >= self.due.get(self.current, 0.0):
            changed |= self.load(self.current)
        check = getattr(self.leaf, "check", None)   # seam 5 R-1: a missing leaf pane is re-created, as restore_main would
        if check is not None and self.clock() >= self.leaf_due:
            self.leaf_due = self.clock()+float(lucy_config.get("ui.leaf.heal_seconds"))
            self.submit("leaf", check, lambda got, error: None)
        if self.code is not None and not self.outdated and self.clock() >= self.code_due:
            self.code_due = self.clock()+float(lucy_config.get("ui.console.update_seconds"))
            self.submit("code", self.code.check, lambda got, error: setattr(self, "outdated", bool(got) and error is None))
        self._sync_owner()
        return changed

    def restartable(self):
        """True when newer code waits and nothing would be lost: no ⚠, no line being typed, no action running, no
        document being edited in the leaf pane, and no key for ui.console.update_quiet_seconds."""
        return (self.outdated and self.confirm is None and self.input is None and not self.running
                and getattr(self.leaf, "editing", None) is None
                and self.clock()-self.touched >= float(lucy_config.get("ui.console.update_quiet_seconds")))

    def load(self, index):
        sec = self.sections[index]
        if ("load", index) in self.pending:
            return False
        try:
            future = sec.load(self.pool)
        except Exception as exc:
            self.errors[index] = lucy_plain.say(exc, "console")
            self.due[index] = self.clock()+float(lucy_config.get("ui.control.refresh_seconds"))
            return True
        self.pending[("load", index)] = (future, lambda got, error: self._loaded(index, got, error))
        self.loading[index] = self.clock()
        self.due[index] = float("inf")
        return True

    def _loaded(self, index, got, error):
        self.due[index] = self.clock()+float(lucy_config.get("ui.control.refresh_seconds"))
        if error is not None:
            self.errors[index] = lucy_plain.say(error, "console")
            return
        self.errors.pop(index, None)
        old = self.rowkeys.get(index, [])
        try:
            new = list(self.sections[index].rows(got))
        except Exception as exc:
            self.errors[index] = lucy_plain.say(exc, "console")
            return
        self.data[index], self.rowkeys[index] = got, new
        self.sel[index] = self._rebind(self.sel.get(index), old, new)

    @staticmethod
    def _rebind(sel, old, new):
        """The row the selection is bound to after a reload: the same key, else the next surviving row after it in
        the old order, else the one before it, else the first row."""
        if sel in new:
            return sel
        if sel in old:
            at = old.index(sel)
            for key in old[at+1:]+old[:at][::-1]:
                if key in new:
                    return key
        return new[0] if new else None

    def reload(self):
        if self.current is not None:
            self.due[self.current] = 0.0

    # ---- sections
    def show(self, index, remember=True):
        if index not in self.sections:
            self.message = (f"no section {index}", True)
            return
        self.current, self.offset = index, 0
        if index not in self.data:
            self.due[index] = 0.0
        if remember:
            self.submit(("save", index), lambda: self.tmux("set-option", "-t", "main", OPTION, str(index)), lambda r, e: None)

    def open_section(self):
        """F8: Decisions when it holds anything, else the last section used. Resolved on the tick once Decisions
        has loaded and @lucy_ctl_section was read."""
        if 0 not in self.sections:
            if self.last is not None:
                self.show(self.last, remember=False)
            return
        self.opening = True
        self.due[0] = 0.0
        if not self.data.get(0) and ("load", 0) not in self.pending:
            self.load(0)

    def selected(self):
        return self.sel.get(self.current)

    def _move(self, step):
        rows = self.rowkeys.get(self.current) or []
        if not rows:
            return
        at = rows.index(self.selected()) if self.selected() in rows else -1
        self.sel[self.current] = rows[max(0, min(len(rows)-1, at+step))]
        self.follow()

    def follow(self, path=None):
        """Show path (default: the selected row's document) in the leaf pane, debounced there. Never does I/O here."""
        if self.leaf is None or self.current is None:
            return
        try:
            path = path or self.sections[self.current].doc(self.selected())
        except Exception:
            return
        if path:
            self.leaf.follow(path)

    # ---- keys
    def key(self, ch):
        """Handle one key; returns "back" for Esc/q with nothing to close, else None. Never does I/O."""
        try:
            return self._key(ch)
        finally:
            self._sync_owner()

    def _key(self, ch):
        if ch is None:
            return None
        if self.confirm is not None:
            if isinstance(ch, tuple) and (tuple(ch)+(0, 0))[1] != 0:
                return None   # the wheel or a drag never answers a ⚠; a click cancels it like any other key
            confirm, self.confirm = self.confirm, None
            try:
                yes = keys.answer(confirm, ch)
            except Exception as exc:
                self.message = (lucy_plain.say(exc, "console"), True)
                return None
            if yes:
                self.reload()
            self.message = ("", False) if yes else ("cancelled", False)
            return None
        if self.input is not None:
            self._type(ch)
            return None
        self.message = ("", False)
        if isinstance(ch, tuple):   # mouse: a section, a row (a second click opens it), a footer hint, the wheel
            at = lucy_help.scrolled(self.help_top, ch, "control", self.help_len, self.help_body) if self.help else None
            if at is not None:
                self.help_top = at
                return None
            return self._click(ch)
        if keys.name(ch) == "F1":
            self.help, self.help_top = not self.help, 0
            return None
        verb = keys.lookup("control", ch)
        verb = "back" if verb == "quit" else verb   # q goes back here (B40: only Home's top asks to quit)
        if self.help:
            at = lucy_help.scrolled(self.help_top, ch, "control", self.help_len, self.help_body)
            if at is not None:
                self.help_top = at
                return None
            self.help = False
            if verb == "back":
                return None
        if ch == "Q":   # B40: Q quits LucyTop from anywhere, behind the ⚠ (detach only: everything keeps running)
            self.confirm = quit_confirm()
            return None
        if verb == "section":
            self.show(int(keys.name(ch)))
        elif ch in (curses.KEY_DOWN, curses.KEY_UP):
            self._move(1 if ch == curses.KEY_DOWN else -1)
        elif keys.navigation("control", ch):   # B8: PgUp/PgDn a page, Home/End and g/G the first/last row
            nav, page = keys.navigation("control", ch), lucy_scroll.page(self.drawn[2])
            self._move({"top": -(1 << 30), "bottom": 1 << 30, "page_up": -page, "page_down": page}[nav])
        elif verb == "back":
            return "back"
        elif verb == "hold":
            self.held = not self.held
            self.message = ("held: no refresh until Space", False) if self.held else ("", False)
        elif verb == "window" and self.current is not None:
            self._window()
        elif verb is not None and self.current is not None:
            self._act(verb, ch)
        return None

    def click_map(self):
        """[(row, col0, col1, action)] of the last draw: "section:N" (the list), "row:N" (the Nth row of the section),
        "key:K" (a footer hint: runs key K). The map is the truth: _click dispatches only through it."""
        return list(self.regions)

    def _click(self, ch):
        """A click on a region of click_map(): a section opens; a row is selected (the leaf follows), and a second
        click on the selected row within ui.mouse.double_click_ms opens it, as Enter does; a footer hint runs its key.
        The wheel moves the selection ui.mouse.wheel_lines rows a notch."""
        _, button, x, y = (tuple(ch)+(0, 0, 0, 0))[:4]
        if button in WHEEL:
            self._move(lucy_scroll.rows(ch, wheel_lines()))
            return None
        if button != 0:
            return None
        action = next((a for row, c0, c1, a in self.regions if row == y and c0 <= x < c1), None)
        if action is None:
            return None
        kind, _, arg = action.partition(":")
        if kind == "section":
            self.show(int(arg))
            return None
        if kind == "popout":
            self.popout()
            return None
        if kind == "key":
            return self._key(KEY_CHARS.get(arg, arg))
        rows = self.rowkeys.get(self.current) or []
        at = int(arg)
        if not 0 <= at < len(rows):
            return None
        now, key = self.clock(), rows[at]
        last, when = self.last_click
        self.last_click = (key, now)
        if key == self.selected() and last == key and now-when <= float(lucy_config.get("ui.mouse.double_click_ms"))/1000:
            self.last_click = (None, 0.0)
            self._act("open", "\n")
            return None
        self.sel[self.current] = key
        self.follow()
        return None

    help_top = help_len = help_body = 0   # F1: its first visible line, its lines and its rows at the last draw
    regions = ()               # click_map() of the last draw
    drawn = (0, 0, 0)          # (section list width, first body row, body rows) of the last draw
    body_len = 0               # lines in the current section's body at the last draw
    last_click = (None, 0.0)   # (row key, clock) of the last row click, for the double click

    # ---- the input line (= set, / find): typing is pure; the section's act saves on its pool
    def _type(self, ch):
        verb, key, text = self.input
        if isinstance(ch, tuple):
            return
        n = keys.name(ch)
        if n == "Esc":
            self.input = None
            if verb == "find":
                self._find(key, "")
                self.message = ("filter cleared", False)
            else:
                self.message = ("cancelled", False)
            return
        if n == "Enter":
            if verb == "find":
                self.input = None
                self._find(key, text)
                return
            if not text.strip():
                self.message = ("type a value · Esc cancels", True)
                return
            self.input = None
            sec = self.sections[self.current]
            try:
                got = sec.act(verb, key, text)
                if isinstance(got, keys.Confirm):   # a typed value that changes state (an initiative level) asks ⚠ first
                    self.confirm = keys.Confirm(got.text, lambda: self._took(got.action(), verb, sec, key))
                else:
                    self._took(got, verb, sec, key)
            except Exception as exc:
                self.message = (lucy_plain.say(exc, "console"), True)
            return
        if ch in BACKSPACE:
            text = text[:-1]
        elif isinstance(ch, str) and len(ch) == 1 and ch.isprintable():
            text += ch
        else:
            return
        self.input[2] = text
        if verb == "find":   # rows filter as you type
            self._find(key, text)

    def _find(self, key, text):
        """/: the section's find (pure: it keeps the filter), then its rows again from the data already loaded."""
        sec, index = self.sections[self.current], self.current
        try:
            got = sec.act("find", key, text)
            if isinstance(got, Future) and got.done() and got.exception() is None and isinstance(got.result(), str):
                self.message = (got.result(), False)
            if index in self.data:
                old, new = self.rowkeys.get(index, []), list(sec.rows(self.data[index]))
                self.rowkeys[index] = new
                self.sel[index] = self._rebind(self.sel.get(index), old, new)
                self.offset = 0
        except Exception as exc:
            self.message = (lucy_plain.say(exc, "console"), True)

    def _act(self, verb, ch):
        sec, key = self.sections[self.current], self.selected()
        if verb in TYPED:
            try:
                start = sec.initial(verb, key) if hasattr(sec, "initial") else None
            except Exception:
                start = None
            if start is not None:   # else the section's act says why (locked, nothing to set, no find here)
                self.input = [verb, key, str(start)]
                self.message = ("", False)
                return
        destructive = verb in keys.DESTRUCTIVE
        import lucytop.ui.sections as lucy_sections
        refused = lucy_sections.refusal(sec, verb, key)   # refused before any ⚠ (service control's never-touch list)
        if refused:
            self.message = (refused, True)
            return
        asks = destructive or lucy_sections.needs_confirm(sec, verb, key)   # a state-changing row act asks like a destructive verb

        def act(*_):
            got = sec.act(verb, key)
            if isinstance(got, keys.Confirm):
                if not asks:   # a row that confirms today (o on/off) without needs_confirm: its own ⚠, answered next
                    self.confirm = got
                    return got
                got = got.action()    # the owner already said y to this verb's ⚠
            self._took(got, verb, sec, key)
            return got
        try:
            text = lucy_sections.question(sec, verb, key) if asks else ""
        except Exception:
            text = lucy_sections.default_question(sec, verb, key)
        if asks and not destructive:
            self.confirm = keys.Confirm(text, lambda: act(verb))   # act runs only after y
            return
        try:
            out = keys.dispatch("control", keys.name(ch) or ch, act, confirm_text=text)
        except Exception as exc:
            self.message = (lucy_plain.say(exc, "console"), True)
            return
        if isinstance(out, keys.Confirm):
            self.confirm = out

    def _window(self):
        """w: the selected row's document in a new terminal window (ui/leafpane.open_window), on the pool."""
        import lucytop.ui.leafpane as lucy_leafpane
        try:
            path = self.sections[self.current].doc(self.selected())
        except Exception as exc:
            self.message = (lucy_plain.say(exc, "console"), True)
            return
        def opened(result, error):
            self.message = (lucy_plain.say(error, "console"), True) if error else (str(result), False)
        if path is None:   # B9: a row with no document of its own: the section pops out instead
            self.popout()
            return
        self.submit("window", lambda: lucy_leafpane.open_window(path) if path.exists() else "Enter first: nothing to open yet", opened)

    def popout(self):
        """The header's ⧉ (B9): this section in a second console, full size in a new terminal window, on the pool."""
        import lucytop.ui.popout as lucy_popout
        if self.current is None:
            return
        index = self.current
        def opened(result, error):
            self.message = (lucy_plain.say(error, "console"), True) if error else (str(result), False)
        self.submit("popout", lambda: lucy_popout.open_view(f"console:{index}", f"Lucy Control {index}"), opened)

    def _took(self, got, verb=None, sec=None, key=None):
        if isinstance(got, Future):
            self.work += 1
            index, slot = self.current, self.work
            self.running[slot] = (index, key, verb or "working", self.clock())   # B10: ⟳ and the elapsed time on its row
            def done(result, error):
                self.running.pop(slot, None)
                self.message = (lucy_plain.say(error, "console"), True) if error else (
                    str(result) if isinstance(result, str) else
                    str(lucy_config.get("ui.leaf.shown")) if isinstance(result, Path) else "done", isinstance(result, sources.Failed))   # B27: never a bare "done" after Enter
                self.due[index] = 0.0
                import lucytop.ui.leafpane as lucy_leafpane
                if error is None and isinstance(result, lucy_leafpane.Live):   # a live view (the bus feed) in the leaf pane
                    if self.leaf is None:
                        self.message = ("the leaf pane is not open", True)
                    else:
                        self.leaf.live(result.argv, result.label)
                        self.message = (str(result), False)
                if error is None and isinstance(result, Path) and self.leaf is not None:
                    self._leaf(result, verb, sec, key)
            self.pending[("work", self.work)] = (got, done)
        elif isinstance(got, str):
            self.message = (got, False)
            self.reload()

    def _leaf(self, path, verb, sec, key):
        """A row's document came back: the leaf pane shows it; for e, an edit copy the leaf pane edits, saved through
        the section's save (lucy_settings) by the stable-save watch."""
        if verb == "edit" and sec is not None and hasattr(sec, "save"):
            def save(text):
                got = sec.save(key, text)
                return got.result(float(lucy_config.get("ui.control.lock_wait"))) if isinstance(got, Future) else got
            try:
                self.leaf.edit(path, save)
                self.message = (f"editing {path.name} in the leaf pane: saved when it settles", False)
            except Exception as exc:
                self.message = (lucy_plain.say(exc, "console"), True)
        else:
            self.leaf.follow(path)

    # ---- drawing: rows of (text, style) or (text, [(piece, style)]) for control.draw
    def _body(self, w):
        index = self.current
        if index is None:
            return [("No sections found in ui/sections", "dim")]
        if index in self.errors and index not in self.data:
            return [(fit(f"unavailable — {self.errors[index]}", w), "red")]
        if index not in self.data:   # B10: past ui.busy.notice_ms a spinner, what it reads and the time
            since = self.loading.get(index)
            mark = lucy_busy.mark(f"reading {getattr(self.sections[index], 'name', 'this section')}",
                                  None if since is None else self.clock()-since, "loading…")
            return [(mark, "dim" if mark == "loading…" else "yellow")]
        try:
            got = self.sections[index].lines(self.data[index], w, self.selected())
        except Exception as exc:
            return [(fit(lucy_plain.say(exc, "console"), w), "red")]
        out = []
        for item in got:
            if isinstance(item, tuple):
                text, style = item
                if isinstance(style, list):
                    text = "".join(p for p, _ in style)
                out.append((text, style))
            else:
                out.append((str(item), "norm"))
        return out

    def render(self, h, w):
        w = max(1, w-1)   # curses never writes the last column
        sec = self.sections.get(self.current)
        head = " Lucy Control" + (f" · {sec.name}" if sec else "") + ("  HELD" if self.held else "")
        notice = keys.notice()
        hint = self.message[0] or notice or self.busy_text() or "0–9 sections  ↑↓ select"
        pop = POP if w >= 30 and sec is not None else ""   # B9: the header's ⧉ pops this section out (a second console)
        hint = fit(hint, max(0, w-len(head)-2-len(pop)))
        out = [(fit(head.ljust(max(0, w-len(hint)-len(pop)))+hint+pop, w), "red" if self.message[1] else "head")]
        tip = row_hint(sec, self.selected()) if sec is not None and not self.help and h >= hint_rows() and \
            self.input is None and self.confirm is None and self.selected() is not None else ""
        body = max(0, h-2-bool(tip))
        lw = min(18, max(12, w//6)) if w >= 50 else 4
        per = -(-len(self.order)//max(1, body))   # b2 item 2 (a): more sections than rows share a line, so all show
        lw = max(lw, 2*per+(w >= 50))
        bw = max(1, w-lw-1)
        regions = []
        if self.help:
            lines = [(t, "norm") for t in ([notice, ""] if notice else [])+lucy_help.lines("control", w-2)]
            self.help_len, self.help_body = len(lines), body
            self.help_top, lines = lucy_help.window(lines, self.help_top, body)
            out += [(" "+t, s) for t, s in lines]
        else:
            right = self._body(bw)
            self.drawn, self.body_len = (lw, 1, body), len(right)
            rows = self.rowkeys.get(self.current) or []
            starts = self._row_lines(bw, len(right))   # body line -> row index (each row's first line)
            if self.selected() in rows and len(right) > body:
                at = next((n for n, i in starts.items() if i == rows.index(self.selected())),
                          max(0, len(right)-len(rows))+rows.index(self.selected()))
                self.offset = min(max(self.offset, at-body+1), at)
            self.offset = max(0, min(self.offset, max(0, len(right)-body)))
            owner = {}   # every body line of a row (a row may wrap onto more lines) -> its row index
            for n in range(len(right)):
                if n in starts:
                    owner[n] = starts[n]
                elif n-1 in owner and n not in starts and self._continues(right[n]):
                    owner[n] = owner[n-1]
            for y in range(body):
                for j, index in enumerate(self.order[y*per:(y+1)*per]):
                    regions.append((y+1, j*(lw//per), lw if j == per-1 else (j+1)*(lw//per), f"section:{index}"))
                if y+self.offset in owner:
                    regions.append((y+1, lw+1, w, f"row:{owner[y+self.offset]}"))
            marks = self._running_marks(rows)   # B10: ⟳ <verb> 1.2 s at the end of a running row's first line
            for n, i in starts.items():
                if i in marks and 0 <= n < len(right):
                    text, style = right[n]
                    tail = "  "+marks[i]
                    text = fit(str(text), max(0, bw-len(tail))).ljust(max(0, bw-len(tail)))+tail
                    right[n] = (text, [(text[:-len(tail)], "select" if self._marked(right[n]) else "norm"), (tail, "yellow")]) \
                        if isinstance(style, list) else (text, style)
            right = right[self.offset:self.offset+body]
            for y in range(body):
                left = [self._entry(i, lw//per) for i in self.order[y*per:(y+1)*per]] or [(" "*lw, "norm")]
                left[-1] = (left[-1][0].ljust(lw-sum(len(t) for t, _ in left[:-1])), left[-1][1])
                text, style = right[y] if y < len(right) else ("", "norm")
                text = fit(text, bw)
                pieces = left+[("│", "grey")] + ([(text, style)] if not isinstance(style, list) else
                                                  [(fit(p, bw), s) for p, s in style])
                out.append(("".join(p for p, _ in pieces), pieces))
        while len(out) < h-1-bool(tip):
            out.append(("", "norm"))
        if tip:   # the selected row's hint over the footer: dim, on no region (B5); later hints drop whole, never cut
            kept = fit_hints([(t, -i) for i, t in enumerate(tip.split(" · "))], w-1, sep=" · ")
            out = out[:h-2]+[(fit(" "+(" · ".join(t for t, _ in kept) or tip), w), "dim")]
        if pop:
            regions.insert(0, (0, w-len(pop), w, "popout:section"))
        self.regions = tuple(regions)
        if self.input is not None and self.confirm is None:
            verb, key, typed = self.input
            label = INPUT_LABELS.get(verb, "= {key}: ").format(key=key)
            tail = "▏  "+("Enter keeps · Esc clears" if verb == "find" else SET_TAIL)
            room = max(1, w-len(label)-len(tail))
            foot = (label+typed[-room:])[:max(0, w-len(tail))]+tail   # the tail is clipped last: MCP's screen layer reads it
            out.append((fit(foot, w), "yellow"))
            return out[:h]
        if self.confirm is not None:   # MARK first and never clipped: the MCP guard's text layer always sees it
            foot = MARK+fit(question(self.confirm.text).removeprefix("⚠").strip(), max(0, w-len(MARK)))
        else:
            return out[:h-1]+[self._hints(sec, w, len(out[:h-1]))] if h > 1 else out[:h]
        out.append((foot[:w], "yellow" if foot else "norm"))
        return out[:h]

    def busy_text(self):
        """B10: the header's mark while this section re-reads or a row action runs past ui.busy.notice_ms, else ""."""
        now = self.clock()
        if self.current in self.loading and self.current in self.data:
            got = lucy_busy.mark(f"re-reading {getattr(self.sections.get(self.current), 'name', '')}", now-self.loading[self.current])
            if got:
                return got
        mine = [r for r in self.running.values() if r[0] == self.current]
        if mine:
            index, key, verb, since = min(mine, key=lambda r: r[3])
            return lucy_busy.mark(f"{verb} {key}", now-since)
        return ""

    def _running_marks(self, rows):
        """{row index: "⟳ verb 1.2 s"} for this section's rows whose action runs now."""
        now, out = self.clock(), {}
        for index, key, verb, since in self.running.values():
            if index == self.current and key in rows:
                out[rows.index(key)] = lucy_busy.running(verb, now-since)
        return out

    def _hints(self, sec, w, row):
        """The footer's key hints as chips (key in reverse, its label after), each a "key:K" region of click_map()."""
        verbs = tuple(getattr(sec, "verbs", ("open",)) or ()) if sec is not None else ()
        pieces, x, regions = [], 0, list(self.regions)
        for key, text in chips(verbs+SHARED_VERBS, w, getattr(sec, "labels", None)):
            name, label = text[:len(key)], text[len(key):]
            chip = [(" "+name+" ", "select"), (label+"  ", "dim")]
            width = sum(len(p) for p, _ in chip)
            if x+width > w:
                break
            regions.append((row, x, x+width-2, f"key:{key}"))
            pieces += chip
            x += width
        self.regions = tuple(regions)
        return ("".join(p for p, _ in pieces), pieces)

    @staticmethod
    def _marked(item):
        """True when a body line is drawn selected: the select style (whole or a piece) or the ▶ marker."""
        text, style = item
        return style == "select" or (isinstance(style, list) and any(s == "select" for _, s in style)) \
            or str(text).lstrip().startswith("▶")

    @staticmethod
    def _continues(item):
        """A wrapped row's next line: indented plain text, neither a heading nor dim."""
        text, style = item
        return isinstance(style, str) and style in ("norm", "select") and str(text).startswith("  ") and not str(text).strip().startswith("▶")

    def _row_lines(self, w, n):
        """{body line: row index} of each row's first line, found by drawing the section once per row with that row
        selected (where its ▶ / select line lands): rows may sit under headings, between groups or above a filter
        line, so position alone can't tell. Cached per (section, data, width, rows); pure: no I/O."""
        index = self.current
        rows = self.rowkeys.get(index) or []
        data = self.data.get(index)
        key = (index, id(data), w, tuple(rows), n)
        if self.rowmap[0] == key:
            return self.rowmap[1]
        sec, found = self.sections.get(index), {}
        if sec is not None and index in self.data and len(rows) <= ROWMAP_MAX:
            looked = getattr(sec, "looked", None)
            saved = set(looked) if isinstance(looked, set) else None   # Decisions marks a row looked at when drawn selected
            try:
                for i, k in enumerate(rows):
                    got = self._lines(sec, data, w, k)
                    line = next((m for m, item in enumerate(got) if self._marked(item)), None)
                    if line is not None and line not in found:
                        found[line] = i
            except Exception:
                found = {}
            finally:
                if saved is not None:
                    looked.clear()
                    looked.update(saved)
        if not found:   # unknown: the rows are the body's last lines (the shape most sections have)
            found = {n-len(rows)+i: i for i in range(len(rows)) if n-len(rows)+i >= 0}
        self.rowmap = (key, found)
        return found

    @staticmethod
    def _lines(sec, data, w, sel):
        out = []
        for item in sec.lines(data, w, sel):
            if isinstance(item, tuple):
                text, style = item[0], item[1]
                if isinstance(style, list):
                    text = "".join(p for p, _ in style)
                out.append((text, style))
            else:
                out.append((str(item), "norm"))
        return out

    rowmap = (None, {})

    def _entry(self, index, lw):
        sec = self.sections[index]
        held = self.data.get(index) if index == 0 else None   # Decisions: the open ones, never the recent closed rows
        count = len(held["open"]) if isinstance(held, dict) and "open" in held else \
            len(self.rowkeys.get(index) or []) if held is not None else None
        tail = f" {count}" if count else ""
        names = [n for n in (sec.name, (lucy_config.get("ui.console.short_names") or {}).get(sec.name)) if n]
        name = next((n for n in names if len(f" {index} {n}{tail}") <= lw), None)   # the short name before a cut (b2)
        if lw <= 4 or name is None:
            text = f" {index}".ljust(lw)
        else:
            text = f" {index} {name}".ljust(lw-len(tail))+tail
        return (text, "select" if index == self.current else "norm")


def text(con, h, w):
    """The rendered screen as plain lines (goldens, MCP read_pane)."""
    return [t for t, _ in con.render(h, w)]


def view(screen, read_key, con=None, back=None):
    """The console pane loop: tick, draw, one key. back() runs on Esc/q with nothing to close; con is injectable."""
    import lucytop.ui.control as lucy_control
    import lucytop.plane.freeze as lucy_freeze
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    screen.timeout(100)
    con = con or Console()
    styles = lucy_control.palette()
    mouse = _mouse(True)   # B7: clicks reach this view only once it asks tmux for mouse reports
    try:
        while True:
            with lucy_freeze.watch("console", "tick"):   # the freeze log (B-16): measured and recorded only
                con.tick()
            if con.restartable():
                return "outdated"
            with lucy_freeze.watch("console", "draw"):
                lucy_control.draw(screen, con, styles)
            dump_clicks(con, "console")
            try:
                key = read_key(screen)
            except curses.error:
                continue
            con.touched = con.clock()
            with lucy_freeze.watch("console", "key"):
                verb = con.key(key)
            if verb == "back" and back:
                try:
                    back()
                except Exception:
                    pass
    finally:
        if mouse:
            _mouse(False)
        con.close()


DUMP_ENV = "LUCYTOP_CLICK_DUMP"   # a folder: the views write their click map there after each draw that changed it (e2e)
_dumped = {}


def dump_clicks(view, kind):
    """Debug (the e2e click_audit, only when $LUCYTOP_CLICK_DUMP names an existing folder): write the view's
    click_map(), size and selection to <folder>/click-<pane>.json when it changed since the last write. Never raises."""
    folder = os.environ.get(DUMP_ENV)
    if not folder or not os.path.isdir(folder) or os.path.islink(folder):
        return
    try:
        import json
        pane = str(getattr(view, "pane", None) or os.environ.get("TMUX_PANE") or "none").lstrip("%")
        rows = getattr(view, "rowkeys", {}).get(getattr(view, "current", None)) if kind == "console" else None
        sel = getattr(view, "selected", lambda: None)() if kind == "console" else None
        text = json.dumps({"pane": "%"+pane, "kind": kind, "section": getattr(view, "current", None),
                           "selected": rows.index(sel) if rows and sel in rows else None, "rows": len(rows or []),
                           "offset": getattr(view, "offset", 0), "regions": [list(r) for r in view.click_map()]})
        path = os.path.join(folder, f"click-{pane}.json")
        if _dumped.get(path) == text:
            return
        tmp = path+".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
        _dumped[path] = text
    except Exception:
        pass


def _mouse(on):
    """The one mouse-enable path of the console and the Mind panes (as Home's): on asks the terminal (tmux) for clicks,
    drags and the wheel as SGR reports when stdout is a terminal (ui/home.mouse_on) and returns whether it did; off
    turns them off. Without it tmux keeps them to itself."""
    import lucytop.ui.control as lucy_control
    import lucytop.ui.home as lucy_home
    if on:
        return lucy_home.mouse_on()
    lucy_control.mouse_mode(False)
    return False
