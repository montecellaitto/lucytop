"""The busy mark a view shows while background work it waits on runs: a spinner, what it waits for, the elapsed time
("◐ reading connections… 0.4 s"). Quiet below ui.busy.notice_ms, past ui.busy.slow_ms it says it is slow and that
Esc leaves. Pure text: the view draws it and keeps its own clock, so nothing here waits or does I/O."""
import time

import lucytop.core.config as lucy_config

FRAMES = "◐◓◑◒"
ASCII = "|/-\\"


def frame(elapsed, frames=FRAMES):
    """The spinner glyph for elapsed seconds (about eight steps a second)."""
    return frames[int(max(0.0, elapsed)*8) % len(frames)]


def mark(what, elapsed, quiet="", notice_ms=None, slow_ms=None, frames=FRAMES):
    """`quiet` below notice_ms; then "<spinner> <what>… 0.4 s"; past slow_ms "… · slow — Esc leaves".
    notice_ms/slow_ms default to ui.busy.notice_ms/slow_ms."""
    notice = float(lucy_config.get("ui.busy.notice_ms") if notice_ms is None else notice_ms)/1000
    slow = float(lucy_config.get("ui.busy.slow_ms") if slow_ms is None else slow_ms)/1000
    if elapsed is None or elapsed < notice:
        return quiet
    text = f"{frame(elapsed, frames)} {what}… {elapsed:.1f} s"
    return text+" · slow — Esc leaves" if elapsed >= slow else text


class Busy:
    """One wait a view tracks: start() when it asks, stop() when the answer is in, text() each paint."""
    def __init__(self, what, clock=time.monotonic):
        self.what, self.clock, self.since = what, clock, None

    def start(self):
        if self.since is None:
            self.since = self.clock()

    def stop(self):
        self.since = None

    @property
    def active(self):
        return self.since is not None

    def elapsed(self):
        return None if self.since is None else max(0.0, self.clock()-self.since)

    def text(self, quiet="", **kw):
        return mark(self.what, self.elapsed(), quiet, **kw) if self.active else ""


DRILL_ENV = "LUCYTOP_BUSY_DRILL_MS"   # wins over ui.busy.drill_ms (the e2e's busy step sets it for one copy)


def drill():
    """Seconds every view holds its first reads back (B10's drill: ui.busy.drill_ms, $LUCYTOP_BUSY_DRILL_MS wins); 0 off."""
    import os
    try:
        got = os.environ.get(DRILL_ENV)
        return max(0.0, float(got if got not in (None, "") else lucy_config.get("ui.busy.drill_ms") or 0)/1000)
    except (TypeError, ValueError):
        return 0.0


def drilling(since, clock=time.monotonic):
    """True while a view opened at since (its clock) still holds its first reads back for the drill."""
    seconds = drill()
    return bool(seconds) and since is not None and clock()-since < seconds


def running(verb, elapsed):
    """A row whose action runs (B10): "⟳ <verb> 1.2 s"."""
    return f"⟳ {verb} {max(0.0, elapsed or 0.0):.1f} s"
