"""Find a Python new enough for LucyTop and Lazy Terminal.

Keep this module importable by old interpreters (macOS ships 3.9): no match
statements, no new typing syntax, no newer regex features.
"""
import os
import shutil
import sys

MINIMUM = (3, 11)
VERSIONS = ("python3.14", "python3.13", "python3.12", "python3.11")
# On PATH first, then the usual install folders, for launches with a minimal PATH.
CANDIDATES = VERSIONS + tuple(f"{folder}/{name}" for folder in ("/opt/homebrew/bin", "/usr/local/bin")
                              for name in VERSIONS + ("python3",)) + ("python3",)
GUARD = "LUCY_PYTHON_REEXEC"


# Third-party modules LucyTop cannot start without (see requirements.txt).
REQUIRED = ("yaml",)
PROBE = ("import sys, importlib.util as u;"
         "print(*sys.version_info[:2], all(u.find_spec(m) for m in %r))" % (REQUIRED,))


def probe(path):
    """(major, minor, has required modules) for an interpreter, or () if it cannot run."""
    import subprocess
    try:
        out = subprocess.run([path, "-c", PROBE], capture_output=True, text=True, timeout=5).stdout.split()
        return (int(out[0]), int(out[1]), out[2] == "True")
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return ()


def version_of(path):
    return probe(path)[:2]


def usable(info):
    return bool(info) and info[:2] >= MINIMUM and info[2]


def has_modules():
    import importlib.util
    return all(importlib.util.find_spec(m) for m in REQUIRED)


def find():
    preferred = os.environ.get("LUCY_PYTHON")
    seen = set()
    for name in ((preferred,) if preferred else ()) + CANDIDATES:
        path = shutil.which(name) if name else None
        if not path or os.path.realpath(path) in seen:
            continue
        seen.add(os.path.realpath(path))
        if usable(probe(path)):
            return path
    return None


def ensure(script=None):
    """Re-run the current program under Python 3.11+ with PyYAML, or exit with a clear message."""
    if sys.version_info[:2] >= MINIMUM and has_modules():
        os.environ.pop(GUARD, None)
        return
    have = ".".join(map(str, sys.version_info[:3]))
    need = ".".join(map(str, MINIMUM))
    wants = f"Python {need} or newer with {', '.join(REQUIRED)} installed"
    if os.environ.get(GUARD):
        raise SystemExit(f"LucyTop needs {wants}; {sys.executable} is {have}.")
    python = find()
    if not python:
        raise SystemExit(f"LucyTop needs {wants}, and none was found ({sys.executable} is {have}).\n"
                         "Install one (for example: python3 -m pip install pyyaml) or set LUCY_PYTHON to its path.")
    os.environ[GUARD] = "1"
    target = os.path.realpath(script or sys.argv[0])
    os.execv(python, [python, target, *sys.argv[1:]])
