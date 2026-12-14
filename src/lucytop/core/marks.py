"""The tmux status marks: global options @lucy_paused ("⏸ PAUSED" or empty) and @lucy_decisions ("⚖ n", yellow when
one expires soon, red when a deletes action waits, empty at 0) on LucyTop's socket, which the status bar shows.
Best-effort: one tmux call bounded by ui.marks_timeout; never raises, never starts a tmux server."""
import subprocess
import threading
import time
from contextlib import closing

import lucytop.core.config as lucy_config

_run = subprocess.run


def _values(db):
    import lucytop.plane.actions as lucy_actions
    import lucytop.plane.pause as lucy_pause
    n = lucy_actions.counts(db, time.time())
    colour = "red" if n["deletes"] else "yellow" if n["soon"] else None
    decisions = "" if not n["open"] else f"⚖ {n['open']}" if colour is None else f"#[fg={colour}]⚖ {n['open']}#[default]"
    return ("⏸ PAUSED" if lucy_pause.state(db) else ""), decisions


_last = {}   # tmux socket -> the marks it was last given (changed_only skips a call that would set the same)


def refresh(db=None, changed_only=False, file=None) -> None:
    """db: an open store connection; else one is opened on file (the store; never creates the data folder).
    changed_only: skip the tmux call when the marks are what this process last set (the collector's tick)."""
    try:
        if db is None:
            import lucytop.plane.store as lucy_store
            with closing(lucy_store.open_db(file, create=False)) as own:
                values = _values(own)
        else:
            values = _values(db)
        socket = lucy_config.tmux_socket()
        if changed_only and _last.get(socket) == values:
            return None
        got = _run([lucy_config.tmux(), "-L", socket, "set-option", "-g", "@lucy_paused", values[0], ";",
                    "set-option", "-g", "@lucy_decisions", values[1]], capture_output=True, text=True,
                   stdin=subprocess.DEVNULL, timeout=float(lucy_config.get("ui.marks_timeout")))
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
