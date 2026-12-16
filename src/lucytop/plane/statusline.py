"""The status line (plan 36 T9; design 28 §4.4), with the tmux status marks it absorbed from core/marks.py.

One cached file, <data folder>/status.line, holds the right end of the status bar on both windows: the host, `⚖ n`
Decisions (yellow when one expires soon, red when a deletes action waits; a click opens Lucy Control → Decisions),
the task runner (running ▸ and queued …), Lucy and Luke busy, idle or offline (B48: their provider unavailable), and `⏸ PAUSED`. refresh() writes it and, in one
tmux call bounded by ui.marks_timeout, sets the global options @lucy_status (that text), @lucy_paused ("⏸ PAUSED" or
empty) and @lucy_decisions ("⚖ n", coloured, empty at 0; F8 reads it) on LucyTop's socket. Best-effort: never raises,
never starts a tmux server.

Who refreshes: subscribe() (a daemon thread in the Home view's process) on bus events, then `refresh-client -S` so the
bar redraws at once; the pause and action changes themselves (plane/pause.py, plane/actions.py); and the collector's
beat (changed_only), because an action that comes to expire soon is a change of time, not an event. The subscriber
also retitles the AI columns (ui/column.retitle) on the same events."""
import os
import pwd
import subprocess
import threading
import time
from contextlib import closing

import lucytop.core.config as lucy_config

_run = subprocess.run
TOPICS = ("action.*", "pause.*", "task.*", "mind.now", "episode.ended", "plan.handoff", "plan.result", "journal.lucy-claude",   # a voice's turn starts (busy)
          "journal.lazy", "dream.*", "knowledge.progress", "llm.call", "llm.offline", "llm.online")   # B10: background work in words (work())
WORK_OPTION, WORK_WIDTH_OPTION = "@lucy_work", "@lucy_work_w"   # B10: the background work in plain words, shown left of
# the status line only when the bar's chosen tier leaves room for it (cli.status_format): it never drops a button
DECISIONS = "decisions"   # the status range a click on ⚖ reports (#{mouse_status_range})
# A click on a mark runs what its key does (owner beta B14): the ranges reuse the bottom bar's button names
# (cli.bottom_bar binds each in MouseDown1Status), so ⏸ PAUSED toggles the pause as F12 does; the voices (range NOW,
# plan 44 T5) open the Mind window as F10 does. Status-line clicks are the owner's mouse only: no MCP path.
PAUSE = "P"
PAUSE_CELLS = 13   # width(" · ⏸ PAUSED") at most: the bar reserves it, so the tier it picks never changes with the pause (B33)
WIDTH_OPTION = "@lucy_status_w"   # its drawn width (+1): the bar picks a tier that leaves room for it (cli.status_format)
WIDE_OPTION, WIDE_WIDTH_OPTION = "@lucy_status_wide", "@lucy_status_wide_w"   # B26: the same line with ⚖ n in words
# (ui.status.decisions_words), shown beside the long bar when both fit; its width is "unset" (never chosen) until set
COMPACT_OPTION, COMPACT_WIDTH_OPTION = "@lucy_status_compact", "@lucy_status_compact_w"   # B70: the line without the host
# and with LucyTop's use short, for the narrowest bar when the whole line does not fit beside it (never cut mid-mark)
BARE_OPTION, BARE_WIDTH_OPTION = "@lucy_status_bare", "@lucy_status_bare_w"   # B70: compact without LucyTop's own use
MIN_OPTION, MIN_WIDTH_OPTION = "@lucy_status_min", "@lucy_status_min_w"   # B70: ⚖ n and ⏸ alone, the last resort
VOICES = {"C": "Lucy", "CC": "Luke"}   # handoff key -> the voice's name (their status range is NOW)
NOW = "now"   # plan 44 T5: the status range over the voices ("Lucy: disk cleanup · Luke: idle"): a click opens the Mind window (F10)


def own_usage():
    """LucyTop's own processes (a command line naming this checkout or lucytop): summed CPU %, resident bytes and the
    count, from one bounded ps read (collector.call_timeout); {"error": why} when ps fails. Never on a curses thread."""
    root = str(lucy_config.ROOT)
    try:
        out = subprocess.run(["ps", "-Ao", "pid=,pcpu=,rss=,command="], capture_output=True, text=True,
                             timeout=float(lucy_config.get("collector.call_timeout")), stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        return {"error": str(exc) or type(exc).__name__}
    cpu = rss = procs = 0
    for row in out.splitlines():
        parts = row.split(None, 3)
        if len(parts) < 4:
            continue
        if root in parts[3] or "lucytop" in parts[3].lower():
            try:
                cpu, rss, procs = cpu+float(parts[1]), rss+int(parts[2])*1024, procs+1
            except ValueError:
                continue
    return {"cpu": cpu, "rss": rss, "procs": procs}


def own_high(own):
    """B57: True when LucyTop's own use passes ui.status.own.warn_cpu (%) or warn_gb."""
    words = lucy_config.get("ui.status.own")
    return bool(own) and "error" not in own and (float(own.get("cpu") or 0) >= float(words["warn_cpu"])
                                                   or float(own.get("rss") or 0) >= float(words["warn_gb"])*1024**3)


def own_text(own, short=False):
    """B57: LucyTop's own use in words (ui.status.own.text, or .short: {cpu} {mem} {procs}), with the high word past
    the warn levels; "" when unknown."""
    if not own or "error" in own:
        return ""
    import lucytop.core.text as lucy_text
    words = lucy_config.get("ui.status.own")
    text = str(words["short" if short else "text"]).format(cpu=f"{float(own.get('cpu') or 0):.0f}", mem=lucy_text.size_text(own.get("rss") or 0),
                                     procs=own.get("procs", 0))
    return text+(str(words["high"]) if own_high(own) else "")


_own = [0.0, None]   # (when read, the reading): the status line reads ps at most every ui.status.own.seconds


def own_now(now=None):
    """own_usage(), cached for ui.status.own.seconds, so the status line's bus refreshes never run ps each time."""
    now = time.monotonic() if now is None else now
    if _own[1] is None or now-_own[0] >= float(lucy_config.get("ui.status.own.seconds")):
        _own[:] = [now, own_usage()]
    return _own[1]


def path():
    return lucy_config.data_dir()/"status.line"


def _values(db):
    import lucytop.plane.actions as lucy_actions
    import lucytop.plane.pause as lucy_pause
    n = lucy_actions.counts(db, time.time())
    colour = "red" if n["deletes"] else "yellow" if n["soon"] else None
    decisions = "" if not n["open"] else f"⚖ {n['open']}" if colour is None else f"#[fg={colour}]⚖ {n['open']}#[default]"
    return ("⏸ PAUSED" if lucy_pause.state(db) else ""), decisions


def words(decisions):
    """B26: the ⚖ n mark in words (ui.status.decisions_words: {n} the count, {key} Lucy Control's F-key), colour kept."""
    import re
    import lucytop.core.keys as lucy_keys
    form = str(lucy_config.get("ui.status.decisions_words"))
    key = lucy_keys.fkey("control") or "F8"
    return re.sub(r"⚖ (\d+)", lambda m: form.format(n=m.group(1), key=key), decisions)


def line(db, marks=None, wide=False, focus=None, compact=False, own=True):
    """The status line's text (tmux markup) from the store; wide: ⚖ n in words (words()) and each voice's focus (plan 44
    T5: the line beside the long bar, shown only when both fit, so a focus never makes the bar drop a button); focus:
    {voice: what} already read (mind.nows()), else read here; compact (B70): no host, and LucyTop's own use short;
    own=False: without LucyTop's own use (the bare line, B70)."""
    import lucytop.plane.handoff as lucy_handoff
    import lucytop.plane.store as lucy_store
    paused, decisions = marks or _values(db)
    if wide and decisions:
        try:
            decisions = words(decisions)
        except Exception:
            pass
    parts = [] if compact else [lucy_store.local_host()]
    if decisions:
        parts.append(f"#[range=user|{DECISIONS}]{decisions}#[norange]")
    try:
        running, queued = db.execute("SELECT SUM(state='running'), SUM(state='queued') FROM tasks").fetchone()
    except Exception:
        running = queued = None
    if running or queued:
        parts.append(f"tasks {running or 0}▸ {queued or 0}…")
    try:   # B48: while the voices' provider is unavailable they are offline, never "idle"
        import lucytop.llm.offline as lucy_offline
        offline = str(lucy_config.get("llm.offline.voice")) if lucy_offline.down(db) else None
    except Exception:
        offline = None
    import lucytop.knowledge.mind as lucy_mind
    voices = []
    try:   # plan 44 T5: beside the long bar (wide) each voice's focus (mind.now), else its state; the tiers pick it
        focus = (lucy_mind.nows() if focus is None else focus) if wide else {}
    except Exception:
        focus = {}
    form = lucy_config.get("ui.status.voices")
    for key, voice, name in ((lucy_handoff.LUCY_KEY, "lucy", "Lucy"), (lucy_handoff.LUKE_KEY, "luke", "Luke")):
        try:
            ended = lucy_handoff.stopped(db, key)   # its pane shows its card: neither idle nor busy
            busy = not ended and not offline and lucy_handoff.busy(db, key)
            what = str(form["stopped"]) if ended else offline or (lucy_mind.cut(focus[voice], int(form["focus_chars"])) if focus.get(voice) else "busy" if busy else "idle")
            voices.append(str(form["busy" if busy and focus.get(voice) else "each"]).format(name=name, what=what))
        except Exception:
            continue
    if voices:
        parts.append(f"#[range=user|{NOW}]"+" · ".join(voices)+"#[norange]")
    try:   # B57: LucyTop's own use, yellow past the warn levels
        if not own:
            raise LookupError("left out")
        own = own_now()
        text = own_text(own, short=compact)
        if text:
            parts.append(f"#[fg=yellow]{text}#[default]" if own_high(own) else text)
    except Exception:
        pass
    if paused:
        parts.append(f"#[range=user|{PAUSE}]{paused}#[norange]")
    return " · ".join(parts)


def work(db, now=None):
    """B10 (owner: "i dont know if its busy"): what runs in the background now, in plain words (ui.status.work): the
    collector, the librarian (indexing / dreaming), the task runner (which task), a model call in flight (a running task
    or Lazy asking). Empty pieces are left out; the whole is cut at ui.status.work.max_cells. Reads the store only."""
    import lucytop.plane.store as lucy_store
    words = lucy_config.get("ui.status.work")
    now = time.time() if now is None else now
    host, parts = lucy_store.local_host(), []
    try:
        alive = lucy_store.alive(db, host, float(lucy_config.get("collector.alive_age")), ("all", "service"))
        parts.append(words["collecting"] if alive else words["stopped"])
    except Exception:
        pass
    try:
        if lucy_store.alive(db, host, float(lucy_config.get("collector.alive_age")), "librarian"):
            import lucytop.knowledge.librarian as lucy_librarian
            got = lucy_librarian.activity(db)
            p = got.get("progress") or {}
            if p and now-float(p.get("at") or 0) <= float(words["recent_seconds"]) and int(p.get("done") or 0) < int(p.get("total") or 0):
                parts.append(words["indexing"].format(name=p.get("indexer") or "files"))
            elif str(got.get("dream", "")).startswith("dreaming"):
                parts.append(words["dreaming"])
    except Exception:
        pass
    try:
        names = [r[0] for r in db.execute("SELECT name FROM tasks WHERE state='running' ORDER BY started")]
        if names:
            parts.append(words["task"].format(name=names[0])+(words["more"].format(n=len(names)-1) if len(names) > 1 else ""))
        who = [n for n in names if not str(n).startswith("chain:")]
        lazy = db.execute("SELECT 1 FROM episodes WHERE ended IS NULL AND source='lazy' AND started>=? LIMIT 1",
                          (now-float(words["recent_seconds"]),)).fetchone()
        who = (["Lazy"] if lazy else [])+([words["the_task"]] if who else [])   # the task is named just before
        if who:
            parts.append(words["model"].format(who=who[0]))
    except Exception:
        pass
    text, most = " · ".join(parts), int(words["max_cells"])
    while parts and width(text) > most:
        parts.pop()
        text = " · ".join(parts)
    return text


def width(text):
    """The status line's drawn width, at most: tmux markup left out, any non-ASCII character as two cells (a symbol
    such as ⏸ or ⚖ is one or two cells depending on the terminal; too wide only picks a shorter bar sooner)."""
    import re
    plain = re.sub(r"#\[[^\]]*\]", "", str(text))
    return sum(1 if ord(ch) < 128 else 2 for ch in plain)


def write(db, marks=None):
    """Write <data folder>/status.line (0600); returns its text."""
    text = line(db, marks)
    if lucy_config.data_dir().is_dir():   # never create the data folder for it
        lucy_config.write_private(path(), text)
    return text


def target_socket():
    """The tmux socket the marks go to, or None (fail closed: no tmux call). LUCYTOP_SOCKET wins; without it the
    default socket is the owner's live session, refused to a copy running under a non-default collector label or a
    HOME that is not the login home (a scratch copy whose collector lost its socket must never write lucytop-main)."""
    explicit = os.environ.get("LUCYTOP_SOCKET")
    if explicit:
        return explicit
    label = os.environ.get("LUCYTOP_COLLECTOR_LABEL")
    if label and label != str(lucy_config.get("collector.label")):
        return None
    try:
        login = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return None
    if os.path.realpath(os.path.expanduser("~")) != os.path.realpath(login):
        return None
    return lucy_config.tmux_socket()


_last = {}   # tmux socket -> the values it was last given (changed_only skips a call that would set the same)


def refresh(db=None, changed_only=False, file=None, focus=None) -> None:
    """db: an open store connection; else one is opened on file (the store; never creates the data folder).
    changed_only: skip the tmux call when the values are what this process last set (the collector's tick).
    focus: the voices' mind.now already read (subscribe reads it once for the line and the titles)."""
    try:
        def read(conn):
            marks = _values(conn)
            return (marks, write(conn, marks), line(conn, marks, wide=True, focus=focus), work(conn), line(conn, marks, compact=True),
                    line(conn, marks, compact=True, own=False))
        if db is None:
            import lucytop.plane.store as lucy_store
            with closing(lucy_store.open_db(file, create=False)) as own:
                marks, text, wide, busy, compact, bare = read(own)
        else:
            marks, text, wide, busy, compact, bare = read(db)
        least = " · ".join(f"#[range=user|{r}]{v}#[norange]" for r, v in ((DECISIONS, marks[1]), (PAUSE, marks[0])) if v)
        values = (*marks, text, wide, busy, compact, bare, least)
        socket = target_socket()
        if socket is None:
            return None
        if changed_only and _last.get(socket) == values:
            return None
        paused_cells = width(" · "+values[0]) if values[0] else 0   # reserved by the bar's tiers (B33)
        got = _run([lucy_config.tmux(), "-L", socket, "set-option", "-g", "@lucy_paused", values[0], ";",
                    "set-option", "-g", "@lucy_decisions", values[1], ";", "set-option", "-g", "@lucy_status", text,
                    ";", "set-option", "-g", WIDTH_OPTION, str(width(text)+1-paused_cells),
                    ";", "set-option", "-g", WIDE_OPTION, wide, ";", "set-option", "-g", WIDE_WIDTH_OPTION, str(width(wide)+1-paused_cells),
                    ";", "set-option", "-g", WORK_OPTION, busy+" · " if busy else "", ";", "set-option", "-g", WORK_WIDTH_OPTION, str(width(busy)+3 if busy else 0),
                    ";", "set-option", "-g", COMPACT_OPTION, compact, ";", "set-option", "-g", COMPACT_WIDTH_OPTION, str(width(compact)+1-paused_cells),
                    ";", "set-option", "-g", BARE_OPTION, bare, ";", "set-option", "-g", BARE_WIDTH_OPTION, str(width(bare)+1-paused_cells),
                    ";", "set-option", "-g", MIN_OPTION, least, ";", "set-option", "-g", MIN_WIDTH_OPTION, str(width(least)+1-paused_cells)],
                   capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=float(lucy_config.get("ui.marks_timeout")))
        if getattr(got, "returncode", 1) == 0:
            _last[socket] = values
        else:
            _last.pop(socket, None)
    except Exception:
        pass
    return None


def refresh_soon():
    """refresh() on a daemon thread, waited for at most ui.marks_timeout: for layout code that must not wait longer."""
    try:
        t = threading.Thread(target=refresh, name="lucytop-marks", daemon=True)
        t.start()
        t.join(float(lucy_config.get("ui.marks_timeout")))
    except Exception:
        pass


def redraw():
    """`refresh-client -S` on every attached client (each call bounded by ui.marks_timeout); best-effort."""
    wait = float(lucy_config.get("ui.marks_timeout"))
    socket = target_socket()
    if socket is None:
        return None
    base = [lucy_config.tmux(), "-L", socket]
    try:
        got = _run([*base, "list-clients", "-F", "#{client_name}"], capture_output=True, text=True,
                   stdin=subprocess.DEVNULL, timeout=wait)
        clients = [c for c in str(getattr(got, "stdout", "") or "").split() if c] or [None]
        for client in clients:
            _run([*base, "refresh-client", "-S", *(("-t", client) if client else ())], capture_output=True, text=True,
                 stdin=subprocess.DEVNULL, timeout=wait)
    except Exception:
        pass


def subscribe(stop, subscribe=None, initial=True):
    """Refresh once, then on each matching bus event (the bus's own polling fallback when no server answers) until
    stop is set: write status.line, set the options, redraw the clients."""
    import lucytop.plane.bus as lucy_bus
    subscribe = subscribe or lucy_bus.subscribe
    if initial:
        focus = _nows()
        refresh(focus=focus)
        _retitle(focus)
    for event in subscribe(list(TOPICS), stop=stop):
        if stop.is_set():
            break
        focus = _nows()   # mind.sqlite3 read once for the status line and both column titles
        refresh(changed_only=True, focus=focus)
        _retitle(focus)
        redraw()


def _nows():
    try:
        import lucytop.knowledge.mind as lucy_mind
        return lucy_mind.nows()
    except Exception:
        return {}


def _retitle(focus=None):
    """The AI columns' titles (ui/column.retitle: the other voice's busy / ● state), on this daemon thread, each tmux
    call bounded; best-effort."""
    try:
        import lucytop.ui.column as lucy_column
        lucy_column.retitle(focus=focus)
    except Exception:
        pass


def start(stop):
    """subscribe() on a daemon thread; returns the thread."""
    thread = threading.Thread(target=subscribe, args=(stop,), name="lucytop-statusline", daemon=True)
    thread.start()
    return thread


def click_action():
    """The tmux command a click on ⚖ runs: Lucy Control's window, then Decisions (the digit 0 typed into the console
    pane, @lucy_ctl_console); with no Control window, heal it in the background and select it (as F8 does)."""
    import shlex
    import sys
    launcher = str(lucy_config.ROOT/"lucytop.py")
    heal = shlex.join(["run-shell", "-b", shlex.join([sys.executable, launcher, "--control", "--select"])])
    go = "select-window -t main:Control ; " + shlex.join(["run-shell", "-C", "send-keys -t #{@lucy_ctl_console} 0"])
    return shlex.join(["if-shell", "-F", "#{N/w:Control}", go, heal])
