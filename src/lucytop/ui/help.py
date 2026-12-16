"""F1 help: the key grammar (core/keys.py, ui.keys) for one scope, as plain lines the view draws in its own colours."""
import curses

import lucytop.core.config as lucy_config
import lucytop.core.keys as keys
import lucytop.ui.scroll as lucy_scroll
from lucytop.core.text import fit, wrap

TITLES = {"common": "every view", "home": "Home", "control": "Lucy Control", "fkeys": "F-keys"}


def _keys_text(names):
    """Keys of one verb, digit runs shortened: ["0", ..., "8"] -> "0–8"."""
    digits = sorted(int(k) for k in names if k.isdigit())
    rest = [k for k in names if not k.isdigit()]
    if len(digits) > 2 and digits == list(range(digits[0], digits[-1]+1)):
        rest.append(f"{digits[0]}–{digits[-1]}")
    else:
        rest += [str(d) for d in digits]
    return ", ".join(rest)


def _entries(binds, meanings):
    """[(keys text, meaning)] grouped by verb in table order; destructive verbs end with ⚠."""
    by_verb = {}
    for key, verb in binds.items():
        by_verb.setdefault(verb, []).append(key)
    return [(_keys_text(names), meanings[verb]+(" ⚠" if verb in keys.DESTRUCTIVE else "")) for verb, names in by_verb.items()]


def _block(entries, width):
    if not entries:
        return []
    keyw = max(len(k) for k, _ in entries)
    cells = [f"{k.ljust(keyw)}  {m}" for k, m in entries]
    cell = max(map(len, cells))
    if 2*cell+3 <= width:   # two columns, filled down
        half = (len(cells)+1)//2
        left, right = cells[:half], cells[half:]
        return [fit((a.ljust(cell)+"   "+(right[i] if i < len(right) else "")).rstrip(), width) for i, a in enumerate(left)]
    keyw += 2   # one column: a long meaning wraps under itself, never cut (B34)
    return [line for k, m in entries for line in _hang(k.ljust(keyw-2)+"  ", m, width)]


def _hang(head, text, width):
    """head then text wrapped to width, the following lines indented under the text."""
    room = max(8, width-len(head))
    parts = wrap(text, room)
    return [fit(head+parts[0], width)]+[fit(" "*len(head)+p, width) for p in parts[1:]]


def empty(name, default):
    """A list's empty state (B5, ui.empty.<name>: what will appear there and how), indented as a dim row; default when
    an older config lacks it."""
    try:
        text = (lucy_config.get("ui.empty") or {}).get(name) or default
    except Exception:
        text = default
    return "  "+str(text)


def window(got, top, rows):
    """(top, the visible lines) of a help [(text, style)] longer than its rows: the last row says what is above and below."""
    if len(got) <= rows or rows < 2:
        return 0, got[:rows]
    top = max(0, min(top, len(got)-rows+1))
    shown = got[top:top+rows-1]
    return top, shown+[(f"… {top} above, {len(got)-top-len(shown)} below · ↑↓ PgUp/PgDn scroll · F1 closes", "norm")]


def scrolled(top, ch, scope, total, rows):
    """Where the help's first line goes for a moving key or the wheel (window() bounds it), or None: not a move, or it
    all fits (the key then closes help and acts, as before)."""
    if total <= rows:
        return None
    page = lucy_scroll.page(rows)
    step = {curses.KEY_UP: -1, curses.KEY_DOWN: 1}.get(ch) if isinstance(ch, int) else lucy_scroll.rows(ch) or None
    if step is None:
        step = {"page_up": -page, "page_down": page, "top": -total, "bottom": total}.get(keys.navigation(scope, ch))
    return None if step is None else max(0, min(top+step, total-rows+1))


def lines(scope, width):
    """The keys of scope (a view scope with the common keys it falls back to), then the F-keys and the ⚠ note."""
    table = keys.table()
    binds = dict(table.get(scope, {})) if scope != "fkeys" else {}
    if scope in keys.VIEWS:
        binds = {**binds, **{k: v for k, v in table["common"].items() if k not in binds}}   # the view's own keys first (b2)
    out = [fit(f"Keys · {TITLES.get(scope, scope)}   (F1)", width)]
    out += _block(_entries(binds, keys.VERBS), width)
    out += ["", fit("F-keys", width)] + _block(_entries(table["fkeys"], keys.FKEY_VERBS), width)
    try:   # a view's own lines (ui.home.help); a missing config never breaks help
        extra = lucy_config.get({"home": "ui.home.help", "control": "ui.console.help"}[scope]) if scope in ("home", "control") else None
    except Exception:
        extra = None
    out += ([""]+[p for t in extra for p in wrap(str(t), width)] if extra else [])   # wrapped, never cut (B34)
    try:   # B8/B9: moving and popping out, the same in every view
        nav = str(lucy_config.get("ui.help_nav") or "")
    except Exception:
        nav = ""
    out += [""]+wrap(nav, width) if nav else []
    try:   # never worded like a pending ⚠ question (beta B21); a missing config never breaks help
        note = str(lucy_config.get("ui.help_note"))
    except Exception:
        note = ""
    out += [""]+wrap(note, width) if note else []
    return out
