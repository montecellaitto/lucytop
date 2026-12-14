"""The one shared scratch tmux for layout tests (plan 36 Global Constraints): a real tmux server on a random
LUCYTOP_SOCKET, the session-wide scratch HOME and sandbox PATH (no claude), fake voice launchers. Never lucytop-main.
Use it with `from tests.layout.scratch import scratch_tmux  # noqa: F401` (not a tests/layout/conftest.py: with no
__init__.py files a second conftest module shadows tests/conftest.py, which tests import by name)."""
import os
import shlex
import subprocess
import uuid

import pytest


class Scratch:
    """A live scratch layout: session main with windows LucyTop (Home) and Control, each a work pane plus the AI
    column on the right; Lucy (@lucy_C) in Home's column and Luke (@lucy_ctl_claude) in Control's, as fake launchers
    (sh running sleep; their argv names --launch C / --launch CC like the real ones)."""
    def __init__(self, socket):
        self.socket = socket

    def __call__(self, *args, timeout=5):
        out = subprocess.run(["tmux", "-L", self.socket, *args], capture_output=True, text=True, timeout=timeout)
        if out.returncode:
            raise RuntimeError(f"tmux {args[0]}: {out.stderr.strip() or out.returncode}")
        return out.stdout.strip()

    def fmt(self, target, text):
        return self("display-message", "-p", "-t", target, text)

    def window_of(self, pane):
        return self.fmt(pane, "#{window_name}")

    def pid(self, pane):
        return self.fmt(pane, "#{pane_pid}")

    def active(self, window):
        return self.fmt(f"main:{window}", "#{pane_id}")


def voice(key):
    # exec keeps one process per pane (the pid is the launcher's for the pane's whole life)
    return "sh -c " + shlex.quote(f"exec sleep 600 # --launch {key}")


@pytest.fixture
def scratch_tmux(real_tools, monkeypatch):
    real_tools("tmux")
    socket = f"lucytest-layout-{uuid.uuid4().hex[:10]}"
    monkeypatch.setenv("LUCYTOP_SOCKET", socket)
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.delenv("TMUX_PANE", raising=False)
    t = Scratch(socket)
    path = None
    try:
        t("new-session", "-d", "-s", "main", "-n", "LucyTop", "-x", "200", "-y", "50", "sh -c 'exec sleep 600'")
        t("set-option", "-t", "main", "remain-on-exit", "off")
        path = t.fmt("main", "#{socket_path}")
        t.home_work = t.fmt("main:LucyTop", "#{pane_id}")
        t.lucy = t("split-window", "-d", "-h", "-l", "60", "-P", "-F", "#{pane_id}", "-t", t.home_work, voice("C"))
        t("new-window", "-d", "-t", "main", "-n", "Control", "sh -c 'exec sleep 600'")
        t.control_work = t.fmt("main:Control", "#{pane_id}")
        t.luke = t("split-window", "-d", "-h", "-l", "60", "-P", "-F", "#{pane_id}", "-t", t.control_work, voice("CC"))
        t("set-option", "-t", "main", "@lucy_C", t.lucy)
        t("set-option", "-t", "main", "@lucy_ctl_claude", t.luke)
        t("select-window", "-t", "main:LucyTop")
        yield t
    finally:
        subprocess.run(["tmux", "-L", socket, "kill-server"], capture_output=True, timeout=5)
        if path and os.path.basename(path) == socket:   # tmux leaves the socket file behind
            try:
                os.unlink(path)
            except OSError:
                pass
