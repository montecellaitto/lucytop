"""The one key grammar (design 28 §3): which key means which verb, per scope, from config (ui.keys), plus the key guard.

Scopes: common (every view), home, control and mind (their own keys, falling back to common; mind: the Mind window's
three panes) and fkeys (the tmux root keys).
Config only chooses keys for verbs; the verbs, which of them are destructive and the ⚠ y/n answer live here, in code:
a config edit can never bind y, n or Q, invent a verb, or make a destructive verb skip its confirmation."""
import curses
from dataclasses import dataclass
from typing import Callable

import lucytop.core.config as lucy_config

# The grammar's verbs and what help says for each. Config may bind keys only to these.
VERBS = {"open": "open / zoom", "back": "back", "quit": "back (at the top of Home: quit, it asks ⚠ and detaches)", "edit": "edit", "set": "set a value", "toggle": "on / off",
         "run": "run / test / load", "stop": "stop / unload", "approve": "approve", "always_allow": "always allow (this kind)",
         "reject": "reject", "diff": "diff", "versions": "versions", "undo": "undo (restore a version)", "find": "find",
         "ask": "ask Lucy", "hold": "hold (freeze refresh)", "window": "open in a new terminal window",
         "pin": "pin (a zoomed tile; a memory)", "forget": "forget: erase it everywhere (a Stacks page: archive it)", "section": "sections", "zoom": "zoom this pane (again: back)",
         "close": "close this pane (the others stay)", "focus": "focus (the voice on the selected thing; the Mind graph on a thing)",
         "revert": "revert (a self-modified version; a Stacks change)", "restore": "restore a self-modification checkpoint",
         "make_set": "add this page to a set (a new set when the name is new)",
         "dashboard": "the classic dashboard (the older one-page view, before the tiles)", "monitor": "Monitor: ports, processes, services, report",
         "inspect": "Inspector on the selected tile", "tree": "process tree",
         "terminate": "stop a process (SIGTERM, Inspector)", "kill": "kill a process (SIGKILL, Inspector)",
         "start_service": "start the selected service", "stop_service": "stop the selected service",
         "restart_service": "restart the selected service",
         "graph": "the attention graph (again: the card)", "all": "every event (again: the default filter)",
         "facts": "every machine fact (again: the working sets)", "raw": "raw view (again: the chat)",
         "guide": "first steps: show / hide the strip", "next_pane": "next pane (the Mind window)",
         "top": "top (first row, oldest line)",
         "bottom": "bottom (last row, newest line)",
         # plan 44 T4: the owner steering a voice from the Mind window (owner doors: VOICE_REFUSED)
         "keep": "keep in mind (the selected thing)", "let_go": "let go (set aside, never deletes)",
         "confirm": "confirm (an idea: your statement)", "wrong": "wrong (an idea: your statement against it)",
         "ignore": "ignore this kind (attenuated for this voice, never deleted)",
         "tell": "say something to both voices (@lucy or @luke: one)",
         "refile": "move your chat line into a conversation of its own (it was filed in the wrong one)",
         "unmark": "undo a voice's mark on your line (rule: yes, corrected: …)",
         "voice": "voice: Lucy / Luke (the Mind window)", "detail": "detail: Calm / Normal / Everything"}
FKEY_VERBS = {"help": "help: this table", "home": "Home", "connections": "Connections tile (zoomed)",
              "lucy": "Lucy in the AI column", "lazy": "Lazy", "grid": "the grid", "logs": "Logs tile (zoomed)",
              "control": "Lucy Control", "luke": "Luke in the AI column", "pause": "pause / resume everything",
              "mind": "the Mind window (mind, thoughts, bus)"}
SCOPES = ("common", "home", "control", "mind", "fkeys")
VIEWS = ("home", "control", "mind")   # scopes that fall back to common

# Security boundary (the key guard), in code on purpose.
DESTRUCTIVE = frozenset({"approve", "always_allow", "reject", "run", "stop", "undo", "forget", "revert", "restore",
                         "terminate", "kill", "start_service", "stop_service", "restart_service"})   # always behind the ⚠ y/n
CONFIRM_YES = frozenset({"y", "Y"})          # the only answers that confirm; any other key cancels
RESERVED = frozenset({"y", "Y", "n", "N", "Q"})   # never bindable: the ⚠ answer, and Q (quit, never sent by MCP)
# Verbs a voice never sends through MCP dashboard_key, in any scope (seam 5 I-1): an edit, a value entry or its save,
# a new terminal window on the owner's desktop. Voices change settings only through setting() (asks) or propose().
# Self-modification's revert and restore (plan 35 T12) are the owner's alone: never from a voice either.
# A process signal from the Inspector (t/K, B12) is the owner's too. So is service control (B16): a voice proposes with
# service_control (a Decision), it never presses O/X/E in a view. Nor q (quit, B40): on Home it asks to quit LucyTop.
# Steering a voice's mind (plan 44 T4: focus, keep, let go, confirm, wrong, ignore this kind) and talking back to it
# (tell) are the owner's acts: a voice never presses them, in any scope.
VOICE_REFUSED = frozenset({"edit", "set", "window", "revert", "restore", "terminate", "kill", "start_service", "stop_service",
                           "restart_service", "make_set",   # make_set (plan 42 T10): the owner's set, written by door control
                           "quit",   # quit (q, B40): back, and at Home's top the ⚠ quit (owner ruling)
                           "focus", "keep", "let_go", "confirm", "wrong", "ignore", "tell",
                           "refile",   # refile (J, "move line"): the owner moves their own chat line (plane/chat.refile)
                           "unmark"})   # unmark (U): the owner undoes a voice's rule:/corrected: mark (plane/chat.undo_mark)
# Verbs a voice never sends on an owner-only row (the Self-modification row's o: freeze/unfreeze, plan 35 T12; a Decisions
# row only the owner decides: LUCY_REFUSED kinds (hotfix) and stack drafts (plan 42 T5)): the console marks
# @lucy_owner_only while such a row is selected and MCP dashboard_key refuses these (fail closed); dashboard_confirm
# refuses any ⚠ there too.
OWNER_ROW_REFUSED = frozenset({"toggle", "approve", "always_allow", "reject"})
NAMED = ("Enter", "Esc", "Space", "Tab")
# The shipped grammar (config/lucytop.yaml ui.keys), used only when ui.keys or one of its scopes is missing or malformed:
# the views then fail closed to these keys with a notice, never to an empty table or an exception.
DEFAULTS = {"common": {"Enter": "open", "Esc": "back", "q": "quit", "e": "edit", "=": "set", "o": "toggle", "!": "run",
                       "s": "stop", "a": "approve", "A": "always_allow", "x": "reject", "d": "diff", "v": "versions",
                       "u": "undo", "/": "find", "?": "ask", "Space": "hold", "w": "window",
                       "O": "start_service", "X": "stop_service", "E": "restart_service",
                       "g": "top", "G": "bottom"},
            "home": {"p": "pin", "D": "dashboard", "M": "monitor", "I": "inspect", "H": "tree", "t": "terminate", "K": "kill",
                     "h": "guide"},
            "control": {**{str(n): "section" for n in range(10)}, "p": "pin", "F": "forget", "r": "revert", "R": "restore",
                        "L": "make_set"},   # L, not S: S is the Mind window's ignore (one key, one meaning)
            "mind": {"z": "zoom", "c": "close", "f": "focus", "m": "graph", "*": "all", "i": "facts", "T": "detail",
                     "Tab": "next_pane", "+": "keep", "-": "let_go", "C": "confirm", "W": "wrong", "S": "ignore",
                     ">": "tell", "V": "voice", "J": "refile", "U": "unmark"},
            "fkeys": {"F1": "help", "F2": "home", "F3": "connections", "F4": "lucy", "F5": "lazy", "F6": "grid",
                      "F7": "logs", "F8": "control", "F9": "luke", "F10": "mind", "F12": "pause"}}
FKEYS = tuple(f"F{n}" for n in range(1, 13))
# B8: the paging keys every scrolling view takes (not bindable: like the arrows they only move). PgUp/PgDn a page,
# Home/End the top/bottom (as the top/bottom verbs, g/G shipped).
PAGING = {curses.KEY_PPAGE: "page_up", curses.KEY_NPAGE: "page_down", curses.KEY_HOME: "top", curses.KEY_END: "bottom"}


@dataclass(frozen=True)
class Confirm:
    """A ⚠ y/n question; action runs only when answer() gets y or Y."""
    text: str
    action: Callable[[], object]


class Unguarded(Exception):
    """A destructive verb's act did not come back as a Confirm."""


def name(ch):
    """A key from read_key (curses get_wch: str or int) as the table names it, or None (arrows, mouse, unknown)."""
    if ch in ("\n", "\r", curses.KEY_ENTER):
        return "Enter"
    if isinstance(ch, str):
        return {"\x1b": "Esc", " ": "Space", "\t": "Tab"}.get(ch, ch if len(ch) == 1 and ch.isprintable() else None)
    if isinstance(ch, int) and curses.KEY_F1 <= ch <= curses.KEY_F1+11:
        return f"F{ch-curses.KEY_F1+1}"
    return None


def navigation(scope, ch):
    """B8: "top", "bottom", "page_up" or "page_down" for a paging key (PgUp/PgDn/Home/End) or a key the scope binds to
    the top/bottom verbs (g/G shipped), else None. Every scrolling view moves with it the same way."""
    if isinstance(ch, int) and ch in PAGING:
        return PAGING[ch]
    verb = lookup(scope, ch) if isinstance(ch, str) else None
    return verb if verb in ("top", "bottom") else None


def _valid(scope, key):
    if scope == "fkeys":
        return key in FKEYS
    return key in NAMED or len(key) == 1 and key.isprintable() and key != " "


def _scan(raw):
    """(clean table, problems, notice) for the ui.keys mapping; a missing or malformed scope gets the built-in keys."""
    fallback = [s for s in SCOPES if not isinstance(raw, dict) or not isinstance(raw.get(s), dict)]
    raw = {**(raw if isinstance(raw, dict) else {}), **{s: DEFAULTS[s] for s in fallback}}
    notice = None
    if fallback:
        what = "ui.keys" if len(fallback) == len(SCOPES) else ", ".join(f"ui.keys.{s}" for s in fallback)
        notice = f"{what} missing or malformed; using the built-in keys"
    out, problems = {s: {} for s in SCOPES}, [notice] if notice else []
    for scope, binds in raw.items():
        if scope not in SCOPES:
            problems.append(f"ui.keys: unknown scope {scope!r}")
            continue
        verbs = FKEY_VERBS if scope == "fkeys" else VERBS
        for key, verb in (binds if isinstance(binds, dict) else {}).items():
            key = str(key)
            if key in RESERVED:
                problems.append(f"ui.keys.{scope}: {key!r} is reserved (the ⚠ y/n answer and Q); ignored")
            elif not _valid(scope, key):
                problems.append(f"ui.keys.{scope}: {key!r} is not a key this scope can bind; ignored")
            elif verb not in verbs:
                problems.append(f"ui.keys.{scope}: {key!r} names unknown verb {verb!r}; ignored")
            else:
                out[scope][key] = verb
    for scope in VIEWS:
        for key in sorted(set(out[scope]) & set(out["common"])):
            if out[scope][key] != out["common"][key]:
                problems.append(f"ui.keys.{scope}: {key!r} is {out[scope][key]} here and {out['common'][key]} in common (collision)")
    return out, problems, notice


_cache = [None, None]


def _scanned():
    try:
        raw = lucy_config.get("ui.keys")
    except Exception:   # a missing or unreadable config: fail closed to the built-in keys, never raise into a view
        return _scan(None)
    if _cache[0] is not raw:
        _cache[:] = [raw, _scan(raw)]
    return _cache[1]


def table():
    """{scope: {key: verb}} after the guard: reserved keys, unknown verbs and bad key names dropped."""
    return {scope: dict(binds) for scope, binds in _scanned()[0].items()}


def voice_refused_keys():
    """Every key bound to a VOICE_REFUSED verb in any scope of the live table, so a new binding is covered too."""
    return frozenset(k for binds in table().values() for k, verb in binds.items() if verb in VOICE_REFUSED)


def lookup(scope, key):
    """The verb key means in scope (a view scope falls back to common), or None. key: a table name or a read_key value."""
    key = key if isinstance(key, str) and (key in NAMED or key in FKEYS) else name(key)
    if key is None or key in RESERVED:
        return None
    clean = _scanned()[0]
    verb = clean.get(scope, {}).get(key)
    return verb if verb is not None or scope not in VIEWS else clean["common"].get(key)


def check():
    """Problems with the key table (collisions within a scope, reserved keys, unknown verbs, the pause key, and a key with
    different verbs in two scopes a user moves between: crossings()); run once at start."""
    problems = list(_scanned()[1])
    try:
        pause = str(lucy_config.get("ui.pause_key"))
    except Exception:
        return problems
    bound = _scanned()[0]["fkeys"].get(pause)
    if bound not in (None, "pause"):
        problems.append(f"ui.pause_key {pause} collides with ui.keys.fkeys ({pause} is {bound})")
    return problems+crossings()


JOURNEYS = (("home", "control"), ("home", "mind"), ("control", "mind"))   # scopes a user moves between (F2, F8, F10):
# the shipped fallback of ui.key_journeys; one key keeps one meaning across each pair (B32)


def crossings(clean=None):
    """Keys bound to different verbs in two scopes a user moves between (ui.key_journeys), each as a problem line."""
    clean = clean or _scanned()[0]
    try:
        pairs = [tuple(p) for p in lucy_config.get("ui.key_journeys") if len(p) == 2]
    except Exception:
        pairs = list(JOURNEYS)
    out = []
    for a, b in pairs:
        left, right = clean.get(a, {}), clean.get(b, {})
        for key in sorted(set(left) & set(right)):
            if left[key] != right[key]:
                out.append(f"ui.keys: {key!r} is {left[key]} in {a} but {right[key]} in {b} (one key, one meaning)")
    return out


def key_for(scope, verb):
    """The key the table binds to verb in scope (a view scope falls back to common), or None."""
    clean = _scanned()[0]
    for table_ in ((clean.get(scope, {}), clean["common"]) if scope in VIEWS else (clean.get(scope, {}),)):
        found = next((k for k, v in table_.items() if v == verb), None)
        if found:
            return found
    return None


def fkey(verb):
    """The F-key the table binds to an fkeys verb (e.g. "mind"), or None when it is unbound."""
    return next((k for k, v in _scanned()[0]["fkeys"].items() if v == verb), None)


def free_fkeys():
    """F-keys neither the fkeys table nor ui.pause_key binds: where a new root key can go without a collision."""
    try:
        pause = str(lucy_config.get("ui.pause_key"))
    except Exception:
        pause = None
    taken = set(_scanned()[0]["fkeys"]) | {pause}
    return [k for k in FKEYS if k not in taken]


def notice():
    """What the views show when ui.keys (or a scope) was missing or malformed and the built-in keys are in use, else None."""
    return _scanned()[2]


def dispatch(scope, key, act, *, confirm_text):
    """The one door from a key press to an act: the verb key means in scope, then act(verb). A destructive verb returns a
    Confirm(confirm_text) without calling act; act runs only when answer(confirm, "y") is given. Unbound key: None."""
    verb = lookup(scope, key)
    if verb is None:
        return None
    if verb in DESTRUCTIVE:
        return Confirm(confirm_text, lambda: act(verb))
    return act(verb)


def guard(verb, outcome):
    """A section's act() result for verb: a destructive verb must come back as a Confirm, else Unguarded is raised."""
    if verb in DESTRUCTIVE and not isinstance(outcome, Confirm):
        raise Unguarded(f"{verb} needs a ⚠ confirmation")
    return outcome


def answer(confirm, ch):
    """Answer a ⚠ question with one key: y/Y runs its action (True); any other key cancels (False)."""
    if ch in CONFIRM_YES:
        confirm.action()
        return True
    return False
