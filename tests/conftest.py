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
                st = os.lstat(path)
                found[path] = (st.st_mtime_ns, st.st_size)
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


# The owner's live collector writes its store all the time; only these files may change, and only in place.
STORE_FILES = tuple(str(REAL/"Lazy"/name) for name in ("state.sqlite3", "state.sqlite3-wal", "state.sqlite3-shm"))


def collector_running(label, run=subprocess.run):
    """True when `launchctl list <label>` (bounded, read-only) shows a live PID for the owner's collector."""
    try:
        got = run(["launchctl", "list", label], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return False
    return got.returncode == 0 and any(line.strip().startswith('"PID" =') for line in got.stdout.splitlines())


def collector_process(run=subprocess.run):
    """True when a bounded `pgrep -f` finds a collector process (the owner's tmux collector window while the login
    service is unloaded). Read-only; never opens the real store."""
    try:
        got = run(["pgrep", "-f", "lucytop.py --collector run"], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return False
    return got.returncode == 0 and bool(got.stdout.strip())


def owner_collector_live(label, run=subprocess.run):
    """The owner's collector runs at session start: its login service (launchctl list) or a collector process."""
    return collector_running(label, run) or collector_process(run)


def explained(before, after, live):
    """(ignored, changed): store files that only changed in place while the owner's collector runs, and the rest."""
    changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    ignored = [p for p in changed if live and p in STORE_FILES and p in before and p in after]
    return ignored, [p for p in changed if p not in ignored]


def pytest_sessionstart(session):
    session.config._real_before = listing(REAL)
    import lucytop.core.config as lucy_config
    session.config._collector_live = owner_collector_live(str(lucy_config.get("collector.label")))


def pytest_sessionfinish(session, exitstatus):
    deadline = time.monotonic()+5  # let pool threads that outlived their tests finish before comparing
    for thread in threading.enumerate():
        if thread is not threading.current_thread() and not thread.daemon:
            thread.join(max(0.0, deadline-time.monotonic()))
    ignored, changed = explained(session.config._real_before, listing(REAL), session.config._collector_live)
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if ignored and reporter:
        reporter.write_line("Note: the owner's live collector wrote its store during the run (not a test): "
                            + ", ".join(os.path.basename(p) for p in ignored), yellow=True)
    if changed:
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


@pytest.fixture
def settings(monkeypatch):
    """settings(**{"journal.entry_chars": 40}) (or journal__entry_chars=40) overrides dotted lucy_config keys for one test."""
    import lucytop.core.config as lucy_config
    values, real = {}, lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda k, *a: values[k] if k in values else real(k, *a))
    return lambda **kw: values.update({k.replace("__", "."): v for k, v in kw.items()})


@pytest.fixture(autouse=True)
def llm_fresh():
    """The gateway's provider-availability cache never carries over from one test (and its fake CLI) to the next."""
    import lucytop.llm.gateway as lucy_llm
    lucy_llm.reset()
    yield
    lucy_llm.reset()


@pytest.fixture(autouse=True)
def journal_drained():
    """Journal entries queued by a test are written (or given up on) before its HOME goes."""
    yield
    import sys
    journal = sys.modules.get("lucytop.plane.journal")
    if journal is not None:
        journal.flush(2)
        journal.reset()


@pytest.fixture(autouse=True)
def bus_socket(monkeypatch):
    """A short bus.sock path per test (a scratch HOME's data folder passes the AF_UNIX path limit); every bus server
    and follower a test started is stopped after it."""
    import lucytop.plane.bus as lucy_bus
    folder = Path(tempfile.mkdtemp(prefix="lt-bus-"))
    monkeypatch.setattr(lucy_bus, "socket_path", lambda: folder/"bus.sock")
    yield folder/"bus.sock"
    for thing in list(lucy_bus._live):
        thing.close()
    shutil.rmtree(folder, ignore_errors=True)


class FakeBin:
    """A scratch bin first on PATH (shbox-style): failing curl, sudo, launchctl and systemctl, an optional fake
    `claude`, and no real provider CLI (claude, codex, gemini, opencode, ollama) anywhere on PATH."""
    PROVIDERS = ("claude", "codex", "gemini", "opencode", "ollama")

    def __init__(self, folder, monkeypatch):
        self.bin, self.seen = folder/"bin", folder/"stdin.seen"
        self.bin.mkdir()
        for tool in ("curl", "sudo", "launchctl", "systemctl"):
            self._script(tool, f'echo "LucyTop tests: {tool} is not available here" >&2\nexit 1')
        keep = [d for d in ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
                if not any(os.path.exists(os.path.join(d, p)) for p in self.PROVIDERS)]
        monkeypatch.setenv("PATH", os.pathsep.join([str(self.bin), *keep]))
        import lucytop.llm.gateway as lucy_llm
        lucy_llm.reset()

    def _script(self, name, body):
        path = self.bin/name
        path.write_text("#!/bin/sh\n"+body+"\n")
        path.chmod(0o755)
        return path

    def claude(self, body):
        return self._script("claude", body)

    def stdin_seen(self):
        return self.seen.read_text() if self.seen.exists() else ""


@pytest.fixture
def no_cli(tmp_path, monkeypatch):
    """No provider CLI on PATH."""
    return FakeBin(tmp_path, monkeypatch)


@pytest.fixture
def fake_cli(tmp_path, monkeypatch):
    """A fake `claude` that keeps its argv and stdin (fake.stdin_seen()) and prints OK, or fake.out when set."""
    fake = FakeBin(tmp_path, monkeypatch)
    fake.argv, fake.out = tmp_path/"argv.seen", tmp_path/"stdout.text"
    fake.claude(f'printf "%s\\n" "$@" > "{fake.argv}"\ncat > "{fake.seen}"\n'
                f'if [ -f "{fake.out}" ]; then cat "{fake.out}"; else echo OK; fi')
    return fake


@pytest.fixture
def slow_cli(tmp_path, monkeypatch):
    """A fake `claude` that writes its pid and a child's pid to fake.pids, then waits 30 s."""
    fake = FakeBin(tmp_path, monkeypatch)
    fake.pids = tmp_path/"pids"
    fake.claude(f'cat > /dev/null\nsleep 30 &\necho $$ $! > "{fake.pids}"\nwait')
    return fake
