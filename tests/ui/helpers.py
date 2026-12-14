"""Shared view-test helpers (moved here in plan 36 Task 1): the fake tmux, the fake curses screen and drive_view.
Import them as `from tests.ui.helpers import ...`."""
import itertools
import time
from concurrent.futures import wait

import pytest


class FakeTmux:
    """A tmux callable that records its calls and answers "" (a Control pane's tmux=)."""
    def __init__(self):
        self.calls = []
    def __call__(self, *args):
        self.calls.append(args)
        return ""


def fake_tmux(windows, delay=0.0):
    """A tiny tmux: windows is [(id, name)]; new-window appends one. delay widens the list-then-create race.
    Returns (call, calls)."""
    ids = itertools.count(40)
    calls = []
    def call(*args):
        calls.append(args)
        if args[0] == "list-windows":
            time.sleep(delay)
            return "\n".join(f"{w} {n}" for w, n in windows)
        if args[0] == "list-panes":
            target = args[args.index("-t")+1]
            if target == "main:Control" and sum(n == "Control" for _, n in windows) != 1:
                raise RuntimeError("tmux list-panes — ambiguous or missing window")
            return ""
        if args[0] == "new-window":
            windows.append((f"@{next(ids)}", args[args.index("-n")+1]))
            time.sleep(delay)
            return f"%{next(ids)}"
        if args[0] == "kill-window":
            target = args[args.index("-t")+1]
            windows[:] = [w for w in windows if w[0] != target and not (target == "main:Control" and w[1] == "Control")]
        return f"%{next(ids)}" if args[0] == "split-window" else ""
    return call, calls


class Screen:
    """A fake curses screen: what was drawn is in .text."""
    def __init__(s): s.text, s.cleared = [], 0
    def erase(s): s.text = []
    def clear(s): s.cleared += 1
    def getmaxyx(s): return (12, 80)
    def addnstr(s, y, x, t, n, *a): s.text.append(t)
    def refresh(s): pass
    def timeout(s, ms): pass
    def keypad(s, flag): s.keypad_on = flag


def settled(c, timeout=3.0):
    """Wait (bounded, on the futures themselves) until every background job the pane started has finished."""
    wait([future for future, _ in c.pending.values()], timeout)


class StopView(Exception):
    pass


def drive_view(c, keys, kind=None, rounds=50, view=None):
    """Run a view loop (default ui.control.view(screen, kind, read, None, c)) on a fake screen with read_key fed from
    keys. None stands for no key: the pane's background jobs settle first, then read_key times out (curses.error) so
    the loop ticks. After the last key the loop keeps ticking while jobs are pending (bounded by rounds), then stops.
    Returns the screen."""
    import curses
    from unittest.mock import patch
    import lucytop.ui.control as ctl
    keys, left = iter(keys), [rounds]

    def read(scr):
        try:
            key = next(keys)
        except StopIteration:
            if not c.pending or left[0] <= 0:
                raise StopView
            left[0] -= 1
            key = None
        if key is None:
            settled(c)
            raise curses.error()
        return key

    screen = Screen()
    with patch.object(curses, "curs_set", create=True):
        with pytest.raises(StopView):
            (view or (lambda s, r: ctl.view(s, kind or c.kind, r, None, c)))(screen, read)
    return screen
