"""Has LucyTop's own code changed since this process started? A pane lives for days, so after a git pull it would keep
answering with the code it started with (owner, Dec 16: Lucy Control refused to approve a kind of Decision it had never
heard of). ui/console.py asks on its pool and starts itself again when nothing is in progress."""
import os
import subprocess
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
CHECK = "import lucytop.cli, lucytop.ui.console, lucytop.ui.sections.decisions, lucytop.plane.actions"
IMPORT_SECONDS = 30


def stamp(root=PACKAGE):
    """Every module's path, size and modification time."""
    out = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in names:
            if n.endswith(".py"):
                try:
                    st = os.stat(os.path.join(base, n))
                except OSError:   # replaced while we look: the next check sees it
                    continue
                out.append((os.path.join(base, n), st.st_size, st.st_mtime_ns))
    return frozenset(out)


def loads():
    """True when the code on disk imports, in a process of its own: half-saved code never replaces a working pane."""
    try:
        return subprocess.run([sys.executable, "-P", "-c", CHECK], env={**os.environ, "PYTHONPATH": str(PACKAGE.parent)}, timeout=IMPORT_SECONDS,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class Watch:
    """check() is True once the code differs from the start, has settled (the same twice running) and imports."""

    def __init__(self, stamp=stamp, loads=loads):
        self._stamp, self._loads = stamp, loads
        self.start = self.last = stamp()
        self.tried = None

    def check(self):
        now, before = self._stamp(), self.last
        self.last = now
        if now == self.start or now != before or now == self.tried:
            return False
        self.tried = now   # code that doesn't import is tried again only once it changes
        return self._loads()


def again(env=None):
    """Replace this process with a new one running the same command. The terminal must be back to normal first."""
    os.environ.update(env or {})
    os.execv(sys.executable, [sys.executable, "-P", os.path.realpath(sys.argv[0]), *sys.argv[1:]])
