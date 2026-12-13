import os
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest

# Captured before any test patches HOME: the user's real data folder, which no test may change.
REAL = Path(os.path.expanduser("~"))/"Library/Application Support/LucyTop"


def listing(root):
    found = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs + files:
            path = os.path.join(folder, name)
            try:
                found[path] = os.lstat(path).st_mtime_ns
            except OSError:
                pass
    return found


SHIMS = Path(tempfile.mkdtemp(prefix="lucytop-tests-bin-"))
ACTIVE = True  # the in-process launch guard; only the shim test turns it off
LIVE_SOCKET = "lucytop-main"
CHANGES = {"launchctl": ("bootstrap", "bootout", "load", "unload", "enable", "disable", "kickstart"),
           "systemctl": ("enable", "disable", "start", "stop", "restart", "daemon-reload")}
_real_execute = subprocess.Popen._execute_child


def refusal(argv):
    """Why a launch must not happen (it would change a login service or reach the live tmux socket), else None."""
    words = [str(w) for w in (argv if isinstance(argv, (list, tuple)) else [argv])]
    tokens = []
    for word in words:  # the text after sh -c is one word holding a whole command line
        try:
            tokens += shlex.split(word) if " " in word else [word]
        except ValueError:
            tokens += word.split()
    for i, token in enumerate(tokens):
        tool, rest = os.path.basename(token), tokens[i+1:]
        if tool in CHANGES and any(w in CHANGES[tool] for w in rest):
            return f"test tried to change a real login service: {words}"
        if tool == "tmux":
            for j, w in enumerate(rest):
                socket = rest[j+1] if w in ("-L", "-S") and j+1 < len(rest) else w[2:] if w[:2] in ("-L", "-S") else ""
                if socket and os.path.basename(socket) == LIVE_SOCKET:
                    return f"test tried to reach the live tmux socket {LIVE_SOCKET}: {words}"
    return None


def guarded_execute(self, args, *a, **k):
    why = refusal(args) if ACTIVE else None
    if why:
        raise AssertionError(why)
    return _real_execute(self, args, *a, **k)


def write_shims():
    for tool, subs in CHANGES.items():
        real = shutil.which(tool) or f"/bin/{tool}"
        shim = SHIMS/tool
        shim.write_text(f'#!/bin/sh\nfor a in "$@"; do case "$a" in {"|".join(subs)})\n'
                        f'  echo "LucyTop tests: refusing {tool} $a (a test must not change a real login service)" >&2; exit 1;;\n'
                        f'esac; done\nexec {real} "$@"\n')
        shim.chmod(0o755)


def pytest_configure(config):
    subprocess.Popen._execute_child = guarded_execute
    write_shims()
    os.environ["PATH"] = str(SHIMS)+os.pathsep+os.environ.get("PATH", os.defpath)
    os.environ.setdefault("LUCYTOP_SOCKET", f"lucytest-pytest-{os.getpid()}")
    config.addinivalue_line("markers", "real_start_collector: keep lucytop.start_collector (its spawn stays stubbed)")
    # The whole session runs under a scratch HOME, so a per-test HOME restore (or a thread that outlives its test)
    # never lands back in the real one. REAL above was captured first.
    config._scratch_home = tempfile.mkdtemp(prefix="lucytop-tests-home-")
    os.environ["HOME"] = config._scratch_home


def pytest_sessionstart(session):
    session.config._real_before = listing(REAL)


def pytest_sessionfinish(session, exitstatus):
    deadline = time.monotonic()+5  # let pool threads that outlived their tests finish before comparing
    for thread in threading.enumerate():
        if thread is not threading.current_thread() and not thread.daemon:
            thread.join(max(0.0, deadline-time.monotonic()))
    before, after = session.config._real_before, listing(REAL)
    changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    if changed:
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        lines = [f"The real data folder {REAL} changed during the test session:"] + [f"  {p}" for p in changed]
        if reporter:
            reporter.write_line("\n".join(lines), red=True)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_unconfigure(config):
    subprocess.Popen._execute_child = _real_execute
    shutil.rmtree(SHIMS, ignore_errors=True)
    # HOME is never set back to the real one: a daemon thread still running after the guard (a collector left by a
    # failing test) would then write the real data folder. The process is ending; the scratch HOME just goes away.
    shutil.rmtree(getattr(config, "_scratch_home", ""), ignore_errors=True)


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    """Every test gets its own HOME, so lucy_config.data_dir() and ~ never reach the real folders."""
    home = tmp_path/"home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


@pytest.fixture(autouse=True)
def no_real_collector(request, monkeypatch):
    """main_page()/restore_main() start ensure_collector in a detached child; never let a test spawn one."""
    import lucytop.cli as lucytop
    monkeypatch.setattr(lucytop, "_spawn", lambda *a, **k: None)
    if not request.node.get_closest_marker("real_start_collector"):
        monkeypatch.setattr(lucytop, "start_collector", lambda: None)


@pytest.fixture(autouse=True)
def no_real_service_changes(monkeypatch):
    """No test may load, unload or enable a real LaunchAgent/systemd unit (a default argument once bound the real
    subprocess.run past a test's patch). Read-only queries (launchctl print, systemctl is-active) still pass through."""
    import subprocess
    real = subprocess.run

    def guarded(cmd, *a, **k):
        words = [str(w) for w in (cmd if isinstance(cmd, (list, tuple)) else [cmd])]
        if words and os.path.basename(words[0]) in ("launchctl", "systemctl") and \
                any(w in ("bootstrap", "bootout", "load", "unload", "enable", "disable", "kickstart", "daemon-reload") for w in words[1:]):
            raise AssertionError(f"test tried to change a real login service: {words}")
        return real(cmd, *a, **k)
    monkeypatch.setattr(subprocess, "run", guarded)
