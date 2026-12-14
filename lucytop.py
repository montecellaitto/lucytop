#!/usr/bin/env python3
"""Lucy top — read-only macOS process and socket monitor.

Launcher: the code lives in src/lucytop (lucytop.cli). Panes, the login service and Claude Code hooks run this file."""
import os
import sys

SRC = os.path.join(os.path.dirname(os.path.realpath(__file__)), "src")   # realpath: ~/.local/bin/lucytop is a link
if __name__ != "__main__":
    # `import lucytop` with the checkout on sys.path (e.g. `python3 -c` from here) still means the package in src/.
    __path__ = [os.path.join(SRC, "lucytop")]
else:
    # Claude Code's journal hook (internal): timed from process start, and any failure exits 0 silently (2 would block
    # the prompt). The started time survives ensure()'s re-exec.
    HOOK = "--journal-hook" in sys.argv[1:]
    if HOOK:
        import time
        os.environ.setdefault("LUCYTOP_HOOK_STARTED", repr(time.time()))
    try:
        sys.path.insert(0, SRC)
        from lucytop.core.python import ensure  # kept importable by old interpreters
        ensure(__file__)
        from lucytop.jobs.account import use_invoking_account
        use_invoking_account()
        from lucytop.cli import cli_main
        cli_main()
    except BaseException:
        if not HOOK:
            raise
        os._exit(0)
