"""The AI column (plan 36 T7; design 28 §4.3): two voices, one column on each window. Lucy (F4, pane @lucy_C) and
Luke (F9, pane @lucy_ctl_claude) are both always alive, one in each window's column (defaults: Lucy on Home, Luke on
Lucy Control). show() brings a voice into a window's column with `tmux swap-pane` between the two windows, so neither
conversation restarts and each is the same on both windows; the voice it displaces goes to the other window. Pressing
the shown voice's key again returns focus to the pane that had it before. The window's choice is recorded in the
session options @lucy_voice_home / @lucy_voice_control (for the status line). title() names the voice shown and the
other voice's state: busy (mid-turn), ● (a handoff waits for Lucy, or a result for Luke) or nothing; retitle()
puts it on the border (TITLE) on the status line's events.

Every function takes the tmux callable (tmux(*args, timeout=) on LucyTop's socket; plane.handoff._tmux by default),
each call bounded by ui.marks_timeout. Nothing here reads the store but title(), which callers run on their pool."""
import lucytop.core.config as lucy_config
import lucytop.plane.handoff as lucy_handoff

WINDOWS = {"home": "LucyTop", "control": "Control"}   # window key -> tmux window name in session main
VOICES = {"lucy": lucy_handoff.LUCY_KEY, "luke": lucy_handoff.LUKE_KEY}   # voice -> pane key (C, CC)
DEFAULT = {"home": "lucy", "control": "luke"}
LABELS = {"lucy": ("Lucy · acts", "Lucy", "F4"), "luke": ("Luke · plans", "Luke", "F9")}
OPTION = "@lucy_voice_{}"
PREVIOUS = "@lucy_voice_prev"   # window option: the pane that had focus before a voice key took it
MAX_WIDTH = 100
TITLE = "@lucy_column_title"   # pane option on a shown voice's pane: title() for its column; the border shows it over
                               # @lucy_title (which restore_main and type_into compare exactly, so it is never changed)


def _wait():
    return float(lucy_config.get("ui.marks_timeout"))


def _call(tmux, *args):
    return str((tmux or lucy_handoff._tmux)(*args, timeout=_wait()) or "").strip()


def _check(window, voice=None):
    if window not in WINDOWS:
        raise ValueError(f"window must be one of {', '.join(WINDOWS)}")
    if voice is not None and voice not in VOICES:
        raise ValueError(f"voice must be one of {', '.join(VOICES)}")


def other(voice):
    return "luke" if voice == "lucy" else "lucy"


def from_window(name):
    """The window key for a tmux window name (#{window_name}): home or control, else None."""
    return {v: k for k, v in WINDOWS.items()}.get(str(name or "").strip())


def pane(voice, tmux=None):
    """The voice's pane id from its session option; LookupError when it is not open."""
    found = _call(tmux, "show-options", "-qv", "-t", "main", lucy_handoff.VOICES[VOICES[voice]])
    if not found.startswith("%"):
        raise LookupError(f"{LABELS[voice][1]} is not open")
    return found


def _where(p, tmux):
    """The window key a pane is in, or None."""
    try:
        return from_window(_call(tmux, "display-message", "-p", "-t", p, "#{window_name}"))
    except RuntimeError:
        return None


def shown(window, tmux=None):
    """The voice in a window's column now (where the panes are, which is what the owner sees); the default when
    neither voice's pane can be found there."""
    _check(window)
    for voice in VOICES:
        try:
            if _where(pane(voice, tmux), tmux) == window:
                return voice
        except LookupError:
            continue
    return DEFAULT[window]


def width(columns):
    """The column's width for a window this many columns wide: ui.layout.ai_share of it, at most MAX_WIDTH."""
    return max(1, min(MAX_WIDTH, round(int(columns)*float(lucy_config.get("ui.layout.ai_share")))))


def fit(window, voice, tmux=None):
    """Size the window's column (the voice's pane there) to width()."""
    target = f"main:{WINDOWS[window]}"
    cols = _call(tmux, "display-message", "-p", "-t", target, "#{window_width}")
    _call(tmux, "resize-pane", "-t", pane(voice, tmux), "-x", str(width(cols)))


def _record(window, voice, tmux):
    _call(tmux, "set-option", "-t", "main", OPTION.format(window), voice)
    twin = next(w for w in WINDOWS if w != window)
    _call(tmux, "set-option", "-t", "main", OPTION.format(twin), other(voice))


def _bring(window, voice, tmux):
    """Put the voice in the window's column (swapping if it is in the other window), go to the window and focus it,
    remembering the pane that had focus. Returns "swapped" or "focused"."""
    _check(window, voice)
    mine, target = pane(voice, tmux), f"main:{WINDOWS[window]}"
    before = _call(tmux, "display-message", "-p", "-t", target, "#{pane_id}")
    outcome = "focused"
    if _where(mine, tmux) != window:
        theirs = pane(other(voice), tmux)
        if _where(theirs, tmux) != window:
            raise LookupError(f"{WINDOWS[window]} has no AI column to swap {LABELS[voice][1]} into")
        _call(tmux, "swap-pane", "-d", "-s", mine, "-t", theirs)   # the processes move; nothing restarts
        _record(window, voice, tmux)
        fit(window, voice, tmux)
        outcome = "swapped"
        if before == theirs:
            before = ""
    if before and before != mine:
        _call(tmux, "set-option", "-w", "-t", target, PREVIOUS, before)
    _call(tmux, "select-window", "-t", target)
    _call(tmux, "select-pane", "-t", mine)
    return outcome


def show(window, voice, tmux=None):
    """F4 (lucy) / F9 (luke) pressed on a window. The voice comes into this window's column and takes focus
    ("swapped" or "focused"); when it is already there with focus on it, focus goes back to the pane that had it
    before ("returned"). ValueError for an unknown window or voice; LookupError when a voice pane is not open."""
    _check(window, voice)
    mine, target = pane(voice, tmux), f"main:{WINDOWS[window]}"
    if _where(mine, tmux) == window and _call(tmux, "display-message", "-p", "-t", target, "#{pane_id}") == mine:
        before = _call(tmux, "show-options", "-wqv", "-t", target, PREVIOUS)
        if before.startswith("%") and _where(before, tmux) == window:
            _call(tmux, "select-pane", "-t", before)
        else:
            _call(tmux, "select-pane", "-t", target, "-l")   # tmux's own last pane
        return "returned"
    return _bring(window, voice, tmux)


def swap(window, tmux=None):
    """A click on the window's AI column title: the other voice comes into the column (show(), so nothing restarts)."""
    _check(window)
    return _bring(window, other(shown(window, tmux)), tmux)


def state(voice, db):
    """A voice's state for the other's title: "busy" while its turn is open (an open lucy-claude episode keyed by its
    pane), "●" when something waits for it (Lucy: an undelivered handoff; Luke: a plan.result newer than his last
    journal entry), else ""."""
    key = VOICES[voice]
    prefix = f"lucy-claude|{key}|"
    if lucy_handoff.busy(db, key):
        return "busy"
    if voice == "lucy":
        return "●" if lucy_handoff.pending(db) else ""
    last = db.execute("SELECT MAX(j.at) FROM journal j WHERE substr(j.episode,1,?)=?", (len(prefix), prefix)).fetchone()[0]
    newest = db.execute("SELECT MAX(at) FROM events WHERE topic='plan.result'").fetchone()[0]
    return "●" if newest is not None and (last is None or newest > last) else ""


def title(window, tmux=None, db=None, focus=None):
    """The column title for a window: "<voice label> (<key>) ─ <other name>[ busy| ●]". Reads the store (run it on a
    pool); an unreadable store leaves the other voice's state out."""
    voice = shown(window, tmux)
    label, _, key = LABELS[voice]
    them = other(voice)
    try:
        if db is None:
            import lucytop.plane.store as lucy_store
            with lucy_store.connect() as own:
                mark = state(them, own)
        else:
            mark = state(them, db)
    except Exception:
        mark = ""
    try:   # plan 44 T5: the shown voice's focus (mind.now) last, so B4's cut to the pane width takes it first
        import lucytop.knowledge.mind as lucy_mind
        focus = (lucy_mind.nows() if focus is None else focus).get(voice)
        focus = lucy_mind.cut(focus, int(lucy_config.get("ui.status.voices.focus_chars"))) if focus else ""
    except Exception:
        focus = ""
    return f"{label} ({key}) ─ {LABELS[them][1]}" + (f" {mark}" if mark else "") + \
        (str(lucy_config.get("ui.status.voices.title")).format(what=focus) if focus else "")


def retitle(tmux=None, db=None, focus=None):
    """Set TITLE on the voice shown in each window's column (the status line's subscriber calls it on events). Each
    tmux call bounded by ui.marks_timeout; a window that fails is left out. Returns {window: title}; never raises."""
    out = {}
    for window in WINDOWS:
        try:
            text = title(window, tmux, db, focus)
            _call(tmux, "set-option", "-p", "-t", pane(shown(window, tmux), tmux), TITLE, text)
            out[window] = text
        except Exception:
            continue
    return out


def ask_lucy(text, window, tmux=None):
    """`?` on a row: bring Lucy into this window's column (never toggling focus away) and type text into her input
    without Enter, after the pane checks (plane.handoff.type_into). Returns "typed"; raises as type_into does."""
    _bring(window, "lucy", tmux)
    return lucy_handoff.type_into(tmux or lucy_handoff._tmux, VOICES["lucy"], text, enter=False)


def ask(voice, text, tmux=None):
    """The Mind window's "Tell <voice> ›" (plan 44 T4) and `?`: bring the voice into the window whose column shows it
    now (else its default window: Lucy Home, Luke Lucy Control) and type text into its input without Enter, after the
    pane checks ask_lucy makes (plane.handoff.type_into: title, alive, a real launcher, not waiting on a question;
    nothing is typed when they fail, and a typing timeout is never retyped). Returns "typed"."""
    _check("home", voice)
    window = _where(pane(voice, tmux), tmux) or next(w for w, v in DEFAULT.items() if v == voice)
    _bring(window, voice, tmux)
    return lucy_handoff.type_into(tmux or lucy_handoff._tmux, VOICES[voice], text, enter=False)
