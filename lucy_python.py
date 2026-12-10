"""Find a Python new enough for LucyTop and Lazy Terminal.

Keep this module importable by old interpreters (macOS ships 3.9): no match
statements, no new typing syntax, no newer regex features.
"""
import os
import shutil
import sys

MINIMUM = (3, 11)
CANDIDATES = ("python3.14", "python3.13", "python3.12", "python3.11",
              "/opt/homebrew/bin/python3", "/usr/local/bin/python3", "python3")
GUARD = "LUCY_PYTHON_REEXEC"


def version_of(path):
    import subprocess
    try:
        out = subprocess.run([path, "-c", "import sys;print(*sys.version_info[:2])"],
                             capture_output=True, text=True, timeout=5).stdout.split()
        return tuple(int(part) for part in out[:2])
    except (OSError, ValueError, subprocess.SubprocessError):
        return ()


def find():
    preferred = os.environ.get("LUCY_PYTHON")
    seen = set()
    for name in ((preferred,) if preferred else ()) + CANDIDATES:
        path = shutil.which(name) if name else None
        if not path or os.path.realpath(path) in seen:
            continue
        seen.add(os.path.realpath(path))
        if version_of(path) >= MINIMUM:
            return path
    return None


def ensure(script=None):
    """Re-run the current program under Python 3.11+ or exit with a clear message."""
    if sys.version_info[:2] >= MINIMUM:
        os.environ.pop(GUARD, None)
        return
    have = ".".join(map(str, sys.version_info[:3]))
    need = ".".join(map(str, MINIMUM))
    if os.environ.get(GUARD):
        raise SystemExit(f"LucyTop needs Python {need} or newer; {sys.executable} is {have}.")
    python = find()
    if not python:
        raise SystemExit(f"LucyTop needs Python {need} or newer, but only Python {have} was found.\n"
                         "Install one (for example: brew install python) or set LUCY_PYTHON to its path.")
    os.environ[GUARD] = "1"
    target = os.path.realpath(script or sys.argv[0])
    os.execv(python, [python, target, *sys.argv[1:]])
