"""The freeze log (design 43a B-16): a view frame or key handling that takes longer than ui.freeze_ms leaves one
journal row (source dashboard, kind error, "freeze: <view> <phase> N ms") and one ui.freeze event ({view, phase, ms}).
It measures and records only: what the view does is unchanged. The record goes on the journal's background queue
(journal.later), so a frame that already froze never also waits on the store. Phases: draw, key, tick."""
import time
from contextlib import contextmanager

import lucytop.core.config as lucy_config

PHASES = ("draw", "key", "tick")
TOPIC = "ui.freeze"
_clock = time.monotonic   # tests swap in a fake clock


def limit_ms():
    """ui.freeze_ms (default 5000); an unreadable setting keeps the default."""
    try:
        return float(lucy_config.get("ui.freeze_ms", 5000))
    except (TypeError, ValueError):
        return 5000.0


def record(view, phase, ms):
    """Queue the journal row and the ui.freeze event for the journal's writer thread. Never raises, never waits."""
    try:
        import lucytop.plane.journal as lucy_journal
        import lucytop.plane.store as lucy_store
        view, ms = str(view)[:80], int(ms)
        payload = {"view": view, "phase": phase, "ms": ms}
        text = f"freeze: {view} {phase} {ms} ms (over ui.freeze_ms {int(limit_ms())})"

        def write(db):
            lucy_journal.record_now(db, "dashboard", "error", text, refs=payload)
            lucy_store.publish(db, TOPIC, "dashboard", payload, commit=False)
        lucy_journal.later(write)
    except Exception:
        pass


def check(view, phase, began):
    """Record when the time since began (a _clock() reading) is over ui.freeze_ms. Returns the milliseconds."""
    ms = (_clock()-began)*1000
    try:
        if ms > limit_ms():
            record(view, phase, ms)
    except Exception:
        pass
    return ms


@contextmanager
def watch(view, phase):
    """with watch("home", "draw"): ... — times the block, records it when it took longer than ui.freeze_ms."""
    began = _clock()
    try:
        yield
    finally:
        check(view, phase, began)


def keys(view, read_key):
    """read_key, timed: the work between one key read and the next (the handling of the key just read, or a redraw
    when the read timed out) is one frame, phase key or draw. The keys themselves are passed on unchanged."""
    state = {"began": None, "phase": "draw"}

    def read(screen):
        if state["began"] is not None:
            check(view, state["phase"], state["began"])
        try:
            key = read_key(screen)
        finally:
            state["began"] = _clock()
        state["phase"] = "draw" if key in (None, -1, "") else "key"
        return key
    return read
