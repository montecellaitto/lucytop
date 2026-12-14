"""The global pause (F12, --pause): background work waits — the task runner, task gateway calls, handoffs and execution
of approved actions. What the owner starts interactively (Lazy, Lucy, Luke, Control) never waits. Meta key `pause`
({at, by}) while paused; pause.on/pause.off events; a journal action entry; the tmux marks refreshed. Distinct from
store.is_full() (store over its cap)."""
import time

import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store

PAUSED_SOURCES = ("task", "handoff", "action")
JOURNAL_SOURCE = {"control": "control", "lucy-prompt": "lucy-claude", "lazy": "lazy"}   # anything else: the owner (user)


def state(db) -> dict | None:
    st = lucy_store._get_meta(db, "pause")
    return st if isinstance(st, dict) else None


def blocks(db, source) -> bool:
    return source in PAUSED_SOURCES and state(db) is not None


def _set(db, value, topic, by, text):
    by = lucy_store.mask_text(str(by))[0]
    with db:
        if value is None:
            db.execute("DELETE FROM meta WHERE key='pause'")
        else:
            lucy_store._set_meta(db, "pause", value)
        lucy_store.publish(db, topic, by, {"by": by}, commit=False)
        lucy_journal.record_now(db, JOURNAL_SOURCE.get(by, "user"), "action", text)
    import lucytop.core.marks as lucy_marks
    lucy_marks.refresh(db)


def on(db, by) -> None:
    if state(db) is None:
        _set(db, {"at": time.time(), "by": lucy_store.mask_text(str(by))[0]}, "pause.on", by, f"paused background work ({by})")


def off(db, by) -> None:
    if state(db) is not None:
        _set(db, None, "pause.off", by, f"resumed background work ({by})")


def _since(st):
    return f"paused since {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st['at']))} by {st['by']}"


def add_flags(parser):
    parser.add_argument("--pause", choices=("on", "off", "toggle", "status"),
                        help="Pause background work (tasks, handoffs, approved actions): on | off | toggle | status")


def wanted(args):
    return bool(getattr(args, "pause", None))


def run_cli(args, out=None):
    """One line, exit 0."""
    import sys
    out = out or sys.stdout
    with lucy_store.connect() as db:
        cmd = args.pause
        if cmd == "toggle":
            cmd = "off" if state(db) else "on"
        if cmd == "on":
            was = state(db)
            on(db, "cli")
            text = _since(was) if was else "paused: tasks, handoffs and approved actions wait (F12 or --pause off resumes)"
        elif cmd == "off":
            was = state(db)
            off(db, "cli")
            text = "running: background work resumed" if was else "running: background work is not paused"
        else:
            st = state(db)
            text = _since(st) if st else "running: background work is not paused"
    print(text, file=out, flush=True)
    return 0
