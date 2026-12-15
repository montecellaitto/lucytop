"""The global pause (F12, --pause): background work waits — the task runner, task gateway calls, handoffs and execution
of approved actions, and the voices' initiative nudges. What the owner starts interactively (Lazy, Lucy, Luke, Control) never waits. Meta key `pause`
({at, by}) while paused; pause.on/pause.off events; a journal action entry; the tmux marks refreshed. Distinct from
store.is_full() (store over its cap)."""
import json
import sys
import time

import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store

PAUSED_SOURCES = ("task", "handoff", "action", "initiative")   # initiative: the voices' event nudges (plan 42 T7)
JOURNAL_SOURCE = {"control": "control", "lucy-prompt": "lucy-claude", "lazy": "lazy"}   # anything else: the owner (user)


MALFORMED = "unknown (malformed pause flag; --pause off clears it)"
_warned = set()


def state(db) -> dict | None:
    """{at, by} while paused, else None. A pause flag that cannot be read fails closed: paused, by MALFORMED (logged
    once per store)."""
    row = db.execute("SELECT value FROM meta WHERE key='pause'").fetchone()
    if row is None:
        return None
    try:
        st = json.loads(row[0])
        if isinstance(st, dict) and isinstance(st.get("at"), (int, float)) and isinstance(st.get("by"), str):
            return st
    except (TypeError, ValueError):
        pass
    file = db.execute("PRAGMA database_list").fetchone()[2]
    if file not in _warned:
        _warned.add(file)
        print("LucyTop: the stored pause flag is malformed; background work stays paused until --pause off",
              file=sys.stderr, flush=True)
    return {"at": None, "by": MALFORMED}


def blocks(db, source) -> bool:
    return source in PAUSED_SOURCES and state(db) is not None


def _change(db, want, by):
    """Read and change the flag in one write transaction (BEGIN IMMEDIATE), so two quick toggles never lose one.
    want True/False sets it, None flips it. Returns whether it is paused now."""
    by = lucy_store.mask_text(str(by))[0]
    changed = False
    with db:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        was = state(db) is not None
        now = (not was) if want is None else bool(want)
        if now != was:
            changed = True
            if now:
                db.execute("INSERT OR REPLACE INTO meta VALUES('pause',?)", (json.dumps({"at": time.time(), "by": by}),))
            else:
                db.execute("DELETE FROM meta WHERE key='pause'")
            lucy_store.publish(db, "pause.on" if now else "pause.off", by, {"by": by}, commit=False)
            lucy_journal.record_now(db, JOURNAL_SOURCE.get(by, "user"), "action",
                                    f"{'paused' if now else 'resumed'} background work ({by})")
    if changed:
        import lucytop.plane.statusline as lucy_statusline
        lucy_statusline.refresh(db)
    return now


def on(db, by) -> None:
    _change(db, True, by)


def off(db, by) -> None:
    _change(db, False, by)


def toggle(db, by) -> bool:
    """Flip the pause atomically; True when paused afterwards."""
    return _change(db, None, by)


def _since(st):
    if st["at"] is None:
        return f"paused: {st['by']}"
    return f"paused since {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st['at']))} by {st['by']}"


def add_flags(parser):
    parser.add_argument("--pause", choices=("on", "off", "toggle", "status"),
                        help="Pause background work (tasks, handoffs, approved actions): on | off | toggle | status")


def wanted(args):
    return bool(getattr(args, "pause", None))


def run_cli(args, out=None):
    """One line, exit 0."""
    out = out or sys.stdout
    with lucy_store.connect() as db:
        cmd = args.pause
        if cmd == "toggle":
            text = "paused: tasks, handoffs and approved actions wait (F12 or --pause off resumes)" if toggle(db, "cli") \
                else "running: background work resumed"
        elif cmd == "on":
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
