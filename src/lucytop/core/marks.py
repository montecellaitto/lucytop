"""The tmux status marks: global options @lucy_paused ("⏸ PAUSED" or empty) and @lucy_decisions ("⚖ n", yellow when
one expires soon, red when a deletes action waits, empty at 0) on LucyTop's socket, which the status bar shows.
Best-effort: one tmux call bounded by ui.marks_timeout; never raises, never starts a tmux server."""
import subprocess
import time

import lucytop.core.config as lucy_config

_run = subprocess.run


def _values(db):
    import lucytop.plane.actions as lucy_actions
    import lucytop.plane.pause as lucy_pause
    n = lucy_actions.counts(db, time.time())
    colour = "red" if n["deletes"] else "yellow" if n["soon"] else None
    decisions = "" if not n["open"] else f"⚖ {n['open']}" if colour is None else f"#[fg={colour}]⚖ {n['open']}#[default]"
    return ("⏸ PAUSED" if lucy_pause.state(db) else ""), decisions


def refresh(db=None) -> None:
    try:
        if db is None:
            import lucytop.plane.store as lucy_store
            with lucy_store.connect() as own:
                paused, decisions = _values(own)
        else:
            paused, decisions = _values(db)
        _run([lucy_config.tmux(), "-L", lucy_config.tmux_socket(), "set-option", "-g", "@lucy_paused", paused, ";",
              "set-option", "-g", "@lucy_decisions", decisions],
             capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=float(lucy_config.get("ui.marks_timeout")))
    except Exception:
        pass
    return None
