"""Fast navigation (owner beta B8: "can't scroll fast enough"), shared by every scrolling view.

The wheel: cli.read_key sums a burst of wheel reports into one cli.Wheel (.notches, the reports read) and multiplies
it here by ui.mouse.acceleration: the more notches arrived within its window_ms (a fast flick, a trackpad's
momentum), the larger the multiplier from its curve ([[notches, times], ...], the last row whose notches were
reached wins), so a slow turn still moves one notch at a time and a flick crosses a long list. A view then moves
rows(ch) = ±ui.mouse.wheel_lines x .steps.
The keys: core/keys.navigation() names PgUp/PgDn/Home/End and the top/bottom verbs (g/G shipped); a view turns
"page_up"/"page_down" into its body height with page(). Pure: no I/O, nothing here waits."""
import time
from collections import deque

import lucytop.core.config as lucy_config

UP, DOWN = 64, 65   # SGR wheel buttons
CURVE = ((1, 1),)   # no acceleration: what a missing or malformed ui.mouse.acceleration.curve falls back to


def _setting(path, default):
    try:
        got = lucy_config.get(path)
        return default if got is None else got
    except Exception:
        return default


def curve():
    """ui.mouse.acceleration.curve as ((notches, times), ...) sorted by notches; CURVE when malformed."""
    try:
        got = tuple(sorted((max(0, int(n)), max(1.0, float(t))) for n, t in _setting("ui.mouse.acceleration.curve", CURVE)))
        return got or CURVE
    except (TypeError, ValueError):
        return CURVE


def times(rate, table=None):
    """The multiplier for rate notches within the window: the last curve row whose notches were reached (1 below all)."""
    out = 1.0
    for n, t in (table or curve()):
        if rate >= n:
            out = t
    return out


def accelerate(notches, rate, table=None):
    """Steps for a burst of notches when rate notches (this burst included) arrived within the window."""
    notches = max(0, int(notches))
    return max(notches, int(round(notches*times(rate, table)))) if notches else 0


class Tracker:
    """The recent wheel notches of one view process (the curses thread only): steps(n) records a burst and returns
    its accelerated steps. A change of direction starts over (a flick back is never multiplied by the one before)."""
    def __init__(self, clock=time.monotonic):
        self.clock, self.seen, self.sign = clock, deque(), 0

    def steps(self, notches, sign=1):
        now = self.clock()
        window = max(0.0, float(_setting("ui.mouse.acceleration.window_ms", 0)))/1000
        if sign != self.sign:
            self.seen.clear()
            self.sign = sign
        while self.seen and now-self.seen[0][0] > window:
            self.seen.popleft()
        self.seen.append((now, max(0, int(notches))))
        return accelerate(notches, sum(n for _, n in self.seen))


TRACKER = Tracker()


def lines():
    """ui.mouse.wheel_lines: rows one (accelerated) notch moves."""
    try:
        return max(1, int(_setting("ui.mouse.wheel_lines", 3)))
    except (TypeError, ValueError):
        return 3


def rows(ch, base=None):
    """Signed rows a wheel report moves (up negative): base (ui.mouse.wheel_lines) x its .steps; 0 for anything else."""
    if not (isinstance(ch, tuple) and len(ch) >= 2 and ch[1] in (UP, DOWN)):
        return 0
    n = (lines() if base is None else base)*max(1, int(getattr(ch, "steps", 1)))
    return -n if ch[1] == UP else n


def page(body):
    """Rows PgUp/PgDn move: the view's body height less one line kept for context, at least one."""
    return max(1, int(body or 0)-1)
