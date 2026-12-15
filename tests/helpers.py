"""Test scaffolding that more than two test files repeated: a condition poll and an inline pool."""
import time
from concurrent.futures import Future


def until(test, limit=20.0, step=.05):
    """Poll test() until it is truthy or limit seconds pass; the last answer comes back."""
    end = time.monotonic()+limit
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(step)
    return bool(test())


class Inline:
    """Runs jobs at once, so a test steps a pane or section without threads."""
    def submit(self, fn, *a):
        f = Future()
        try:
            f.set_result(fn(*a))
        except Exception as exc:
            f.set_exception(exc)
        return f

    def shutdown(self, **kw):
        pass
