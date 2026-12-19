import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

# Captured before any test patches HOME: the user's real data folder, which no test may change. An xdist worker starts
# with the controller's scratch HOME, so the real HOME and PATH travel in the environment the controller sets first.
os.environ.setdefault("LUCYTOP_TESTS_REAL_HOME", os.path.expanduser("~"))
os.environ.setdefault("LUCYTOP_TESTS_ORIGINAL_PATH", os.environ.get("PATH", os.defpath))
REAL = Path(os.environ["LUCYTOP_TESTS_REAL_HOME"])/"Library/Application Support/LucyTop"
# Leftovers (owner: "make sure old processes are killed when done"): every real tmux server a test starts lives under this
# run's own TMUX_TMPDIR (short, under /tmp: a socket path stays under the AF_UNIX limit), and every process the run starts
# carries LUCYTOP_TESTS_RUN; the session end fails on a server or collector still alive (leftovers()). The first process
# (the controller) makes both; xdist workers and the serial pass inherit them.
OWN_TMUX = "LUCYTOP_TESTS_TMUX_TMPDIR" not in os.environ
os.environ.setdefault("LUCYTOP_TESTS_TMUX_TMPDIR", tempfile.mkdtemp(prefix="lt-tmux-", dir="/tmp") if OWN_TMUX else "")
os.environ["TMUX_TMPDIR"] = os.environ["LUCYTOP_TESTS_TMUX_TMPDIR"]
os.environ.setdefault("LUCYTOP_TESTS_RUN", f"{os.getpid()}-{time.time_ns()}")


_cleanup = tempfile.TemporaryDirectory.cleanup


def _cleanup_after_journal(self):
    """A temporary folder (a test's HOME) is removed only once the journal's queued entries have landed (or been dropped),
    so the background writer never writes into a folder while it is being removed."""
    journal = sys.modules.get("lucytop.plane.journal")
    if journal is not None:
        journal.flush(2)
    _cleanup(self)


tempfile.TemporaryDirectory.cleanup = _cleanup_after_journal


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

# The tool sandbox. Every test runs with PATH = [its opted-in real tools] + FAKES + BASE: failing fakes (each records its
# call in CALLS) for provider CLIs and tools that reach the network, the keychain, the GUI, login services or tmux, and a
# minimal base of real tools (sh and the coreutils the code under test needs). Any other real binary is reachable only
# through @pytest.mark.real_tools("git", ...) or the real_tools fixture. Absolute paths (/bin/zsh) are not PATH lookups;
# the in-process guard below still refuses a real provider CLI however it is named.
SANDBOX = Path(tempfile.mkdtemp(prefix="lucytop-tests-sandbox-"))
FAKES, BASE, CALLS = SANDBOX/"fakes", SANDBOX/"base", SANDBOX/"calls.log"
PROVIDERS = ("claude", "codex", "gemini", "opencode", "ollama")
FAKED = PROVIDERS+("curl", "sudo", "launchctl", "systemctl", "security", "defaults", "osascript", "open", "tmux",
                   "man", "mandoc", "mdfind", "mdls", "brew")   # plan 29: the knowledge indexers' tools
BASE_TOOLS = ("sh", "bash", "env", "cat", "echo", "printf", "sleep", "ls", "mkdir", "rm", "rmdir", "mv", "cp", "ln", "chmod",
              "touch", "head", "tail", "wc", "grep", "sed", "awk", "tr", "cut", "sort", "uniq", "date", "dirname",
              "basename", "true", "false", "test", "[", "kill", "mktemp", "tee", "xargs", "find", "readlink", "id", "uname",
              "stat", "expr", "pwd", "which")
ORIGINAL_PATH = os.environ["LUCYTOP_TESTS_ORIGINAL_PATH"]
# Where test-made fakes live (the sandbox, tmp_path, TemporaryDirectory, the scratch HOME): a provider-named binary
# there is a fake; anywhere else it is real. A path component such as claude, claude-code or ollama marks a provider
# binary, so a versioned or auto-updated one (~/.local/share/claude/versions/2.1.346) counts too.
TEMP_ROOTS = tuple(sorted({os.path.realpath(tempfile.gettempdir())+os.sep, os.path.realpath("/tmp")+os.sep}))
PROVIDER_PART = re.compile(r"(%s)(-[\w.-]*)?" % "|".join(PROVIDERS))
REAL_HITS = []


def fake_tool(folder, name, code=1, out="", err=None, log=None):
    """Write a fake `name` into folder: it records `name args` in log (default CALLS), prints out, prints err (default a
    "not available" line) to stderr and exits with code. Plan 29 adds man, mdfind, mdls and brew through this."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    err = f"LucyTop tests: {name} is not available here" if err is None else err
    path = folder/name
    path.write_text("#!/bin/sh\n"
                    f'printf "%s\\n" {shlex.quote(name)}" $*" >> {shlex.quote(str(log or CALLS))}\n'
                    + (f"printf '%s' {shlex.quote(out)}\n" if out else "")
                    + (f"printf '%s\\n' {shlex.quote(err)} >&2\n" if err else "")
                    + f"exit {int(code)}\n")
    path.chmod(0o755)
    return path


def fake_calls(name=None):
    """Recorded fake calls (lines "name args"), optionally only one tool's."""
    lines = CALLS.read_text().splitlines() if CALLS.exists() else []
    return [line for line in lines if name is None or line.split(" ", 1)[0] == name]


def _real(name):
    """The real binary for name on the PATH the session started with (launchctl/systemctl: the refusing shim)."""
    if name in CHANGES:
        return str(SHIMS/name)
    if name == "python3":
        return sys.executable
    return shutil.which(name, path=ORIGINAL_PATH)


def link_real(folder, *names):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        if name in PROVIDERS:
            raise AssertionError(f"tests never reach a real provider CLI ({name}); use the fake_cli fixture")
        real, link = _real(name), folder/name
        if real and not link.exists():
            link.symlink_to(real)


def write_sandbox():
    for name in FAKED:
        fake_tool(FAKES, name)
    link_real(BASE, *BASE_TOOLS)
    link_real(BASE, "python3")


def _text(value):
    return os.fsdecode(value) if isinstance(value, (bytes, bytearray, os.PathLike)) else str(value)


def _tokens(word):
    """A launch word split like a shell line: on spaces and on ; & | ( ) < >, so "x;/path/claude" yields the path."""
    try:
        lex = shlex.shlex(word, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        return list(lex)
    except ValueError:
        return re.split(r"[\s;&|()<>]+", word)


def real_provider(args, executable=None, env=None):
    """The real provider CLI a launch would start, resolved at launch time against the launch's own executable= and
    env PATH (else this process's): argv[0] or any word of the line (an sh -c line, env, xargs). None when every
    provider-named target is a test-made fake under TEMP_ROOTS or does not exist."""
    words = [_text(w) for w in (args if isinstance(args, (list, tuple)) else [args])]
    path = None
    if env is not None:
        path = next((_text(v) for k, v in env.items() if _text(k) == "PATH"), os.defpath)
    tokens = ([_text(executable)] if executable is not None else [])+[t for word in words for t in _tokens(word)]
    for token in tokens:
        if os.sep in token:
            found = token
        elif PROVIDER_PART.fullmatch(token):
            found = shutil.which(token, path=path)
        else:
            continue
        if not found or not os.path.exists(found):
            continue
        real = os.path.realpath(found)
        if real.startswith(TEMP_ROOTS):
            continue
        if any(PROVIDER_PART.fullmatch(part) for part in Path(found).parts+Path(real).parts):
            return found
    return None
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
    real = real_provider(args, a[0] if a else k.get("executable"), a[5] if len(a) > 5 else k.get("env"))
    if real:
        REAL_HITS.append(real)
        raise AssertionError(f"test tried to run a real provider CLI: {real}")
    return _real_execute(self, args, *a, **k)


def write_shims():
    for tool, subs in CHANGES.items():
        real = shutil.which(tool) or f"/bin/{tool}"
        shim = SHIMS/tool
        shim.write_text(f'#!/bin/sh\nfor a in "$@"; do case "$a" in {"|".join(subs)})\n'
                        f'  echo "LucyTop tests: refusing {tool} $a (a test must not change a real login service)" >&2; exit 1;;\n'
                        f'esac; done\nexec {real} "$@"\n')
        shim.chmod(0o755)


FULL = os.environ.get("LUCYTOP_FULL_TESTS") == "1"


def _selects_serial(expr):
    return "serial" in expr and "not serial" not in expr


def _parallel(config):
    """Spread the run over xdist workers (-n auto --dist loadfile) when xdist is importable and nothing asks otherwise:
    an explicit -n, -p no:xdist, --pdb, --collect-only, LUCYTOP_SERIAL=1, a run that selects the serial tests, or a
    run of named files or tests only. Never an error without xdist: the run is then serial."""
    if not config.pluginmanager.hasplugin("xdist") or getattr(config.option, "numprocesses", None) is not None:
        return False
    if config.option.usepdb or config.option.collectonly or os.environ.get("LUCYTOP_SERIAL") == "1":
        return False
    if _selects_serial(config.option.markexpr or ""):
        return False
    args = [a for a in config.args if not a.startswith("-")]
    return not args or any(os.path.isdir(a.split("::")[0]) for a in args)


def _distributed(config):
    """This run goes on xdist workers: -n auto chosen above, or an explicit -n N (N > 0)."""
    n = getattr(config.option, "numprocesses", None)
    return (config.pluginmanager.hasplugin("xdist") and n not in (None, 0) and not config.option.collectonly
            and not config.option.usepdb)


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config):
    """The default run (addopts -m "not slow") skips the slow tests; LUCYTOP_FULL_TESTS=1 runs everything. Under xdist
    the timing-sensitive tests (marked serial) never run beside the workers: the full run chains a serial pass for them
    (serial_pass); another parallel run that would select them leaves them out and says so (CLAUDE.md, Commands)."""
    if hasattr(config, "workerinput"):   # an xdist worker re-parses the command line: take the controller's choice
        if "LUCYTOP_TESTS_MARKEXPR" in os.environ:
            config.option.markexpr = os.environ["LUCYTOP_TESTS_MARKEXPR"]
        return
    if FULL and config.option.markexpr == "not slow":
        config.option.markexpr = ""
    if _parallel(config):
        config.option.numprocesses, config.option.dist = "auto", "loadfile"
    if _distributed(config) and config.option.dist == "no":
        config.option.dist = "loadfile"   # an explicit -n without --dist: whole files per worker, as -n auto
    expr = config.option.markexpr or ""
    if _distributed(config) and "not serial" not in expr and "not slow" not in expr and not _selects_serial(expr):
        config.option.markexpr = f"({expr}) and not serial" if expr else "not serial"
        config._serial_left = True
        config._serial_pass = FULL and not expr   # the full run chains the serial pass itself (sessionfinish)
    # Workers re-parse the command line (addopts brings "not slow" back): they take the controller's expression,
    # whether this run chose xdist itself or an explicit -n did.
    os.environ["LUCYTOP_TESTS_MARKEXPR"] = config.option.markexpr or ""


def pytest_report_header(config):
    if getattr(config, "_serial_pass", False):
        return ["LucyTop: full run on xdist workers; the serial (timing) tests follow in one process at the end"]
    if getattr(config, "_serial_left", False):
        return ["LucyTop: serial (timing) tests left out here: LUCYTOP_FULL_TESTS=1 python3 -m pytest -q -m serial"]


def serial_pass(config, reporter):
    """The full run's second pass: the serial tests in one process with no xdist, so their wall-clock asserts never
    run beside busy workers. Returns its exit code (bounded); "no tests collected" (5) counts as a failure unless a
    -k filter may rightly match none."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_XDIST") and k != "LUCYTOP_TESTS_MARKEXPR"}
    keyword = ["-k", config.option.keyword] if config.option.keyword else []
    argv = [sys.executable, "-m", "pytest", "-q", "-p", "no:xdist", "-m", "serial", *keyword, *config.args]
    if reporter:
        reporter.write_line("LucyTop: serial pass (timing tests, one process): " + " ".join(argv[1:]), bold=True)
        reporter.flush()
    try:
        code = subprocess.run(argv, cwd=config.invocation_params.dir, env=env, timeout=900).returncode
    except subprocess.TimeoutExpired:
        return 1
    return 0 if code == 5 and keyword else code


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: an integration test (real bash/zsh/python child processes); "
                                       "left out of the default run, in the full run (LUCYTOP_FULL_TESTS=1)")
    config.addinivalue_line("markers", "serial: asserts wall-clock timing; never run beside xdist workers "
                                       "(always also slow); its own pass: LUCYTOP_FULL_TESTS=1 python3 -m pytest -q -m serial")
    subprocess.Popen._execute_child = guarded_execute
    write_shims()
    write_sandbox()
    config.addinivalue_line("markers", "real_tools(*names): put these real binaries on the test's sandbox PATH")
    os.environ["PATH"] = str(SHIMS)+os.pathsep+os.environ.get("PATH", os.defpath)
    if os.environ.get("LUCYTOP_SOCKET", "lucytest-pytest-").startswith("lucytest-pytest-"):   # one per xdist worker too
        os.environ["LUCYTOP_SOCKET"] = f"lucytest-pytest-{os.getpid()}"
    config.addinivalue_line("markers", "real_start_collector: keep lucytop.start_collector (its spawn stays stubbed)")
    # The whole session runs under a scratch HOME, so a per-test HOME restore (or a thread that outlives its test)
    # never lands back in the real one. REAL above was captured first.
    config._scratch_home = tempfile.mkdtemp(prefix="lucytop-tests-home-")
    os.environ["HOME"] = config._scratch_home


# The owner's live collector writes its store all the time; only these files may change, and only in place.
STORE_FILES = tuple(str(REAL/"Lazy"/name) for name in ("state.sqlite3", "state.sqlite3-wal", "state.sqlite3-shm"))
# The owner's live LucyTop (librarian, mind loop, status marks, views) also rewrites these in place while it runs; a
# new or removed file there is still a failure.
LIVE_FILES = STORE_FILES+tuple(str(REAL/"Lazy"/name) for name in (
    "journal.sqlite3", "journal.sqlite3-wal", "journal.sqlite3-shm", "mind.sqlite3", "mind.sqlite3-wal", "mind.sqlite3-shm", "world.sqlite3", "world.sqlite3-wal", "world.sqlite3-shm", "knowledge.sqlite3", "knowledge.sqlite3-wal",
    "knowledge.sqlite3-shm", "knowledge-vectors.npz", "status.line", "collector.log", "views", "bus.sock", "bus.sock.path", "recall.sock"))
LIVE_DIRS = tuple(str(REAL/"Lazy"/name)+os.sep for name in ("views", "bus"))+(str(REAL/"Lazy"/"models"/"ollama.log"),)
# A folder's own mtime moves when a live atomic write (temp file + rename) passes through it; an entry that stays new
# or removed is listed on its own and still fails.
LIVE_FILES += (str(REAL/"Lazy"),)
# A live atomic write's own temp file (`.status.line.<pid>…tmp`) can be caught mid-rename: new or gone, ignored while live.
LIVE_TEMPS = tuple(str(REAL/"Lazy"/("."+name+".")) for name in ("status.line",))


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
    ignored = [p for p in changed if live and ((p in LIVE_FILES or p.startswith(LIVE_DIRS)) and p in before and p in after
                                               or p.startswith(LIVE_TEMPS) and p.endswith("tmp"))]
    return ignored, [p for p in changed if p not in ignored]


def tmux_leftovers(folder) -> list:
    """Sockets under this run's TMUX_TMPDIR that a tmux server still answers (a connect, never a tmux call); a stale
    socket file is no server. Only this run's folder is ever looked at."""
    import socket
    out = []
    for path in sorted(Path(folder).glob("tmux-*/*")) if folder else []:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1)
            try:
                s.connect(str(path))
            except OSError:
                continue
        out.append(str(path))
    return out


def collector_leftovers(run_id, real_home, run=subprocess.run) -> list:
    """Collector processes this run started that are still alive: `ps -E` (own processes, bounded, read-only) lines with
    --collector whose environment carries this run's LUCYTOP_TESTS_RUN and a HOME that is not the real one. Nothing
    else is acted on; the owner's processes never match."""
    try:
        got = run(["/bin/ps", "-E", "-x", "-o", "pid=,command="], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    for line in str(getattr(got, "stdout", "") or "").splitlines():
        if not any(flag in line for flag in ("--collector", "--daemon run", "lucytop.py --overview", "/plane/pty.py")) or f"LUCYTOP_TESTS_RUN={run_id} " not in line+" ":
            continue
        home = re.search(r"(?:^|\s)HOME=(\S+)", line)
        if home and home.group(1) != real_home:
            out.append(line.strip()[:200])
    return out


def leftovers() -> list:
    return [f"tmux server: {s}" for s in tmux_leftovers(os.environ.get("LUCYTOP_TESTS_TMUX_TMPDIR"))] + \
        [f"collector: {p}" for p in collector_leftovers(os.environ["LUCYTOP_TESTS_RUN"], os.environ["LUCYTOP_TESTS_REAL_HOME"])]


def pytest_sessionstart(session):
    session.config._real_before = listing(REAL)
    import lucytop.core.config as lucy_config
    session.config._collector_live = owner_collector_live(str(lucy_config.get("collector.label")))


WORKER_GUARDS = []   # on the xdist controller: each worker's guard results (pytest_testnodedown)


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    got = getattr(node, "workeroutput", {}).get("lucytop_guard")
    if got:
        WORKER_GUARDS.append(got)


def pytest_sessionfinish(session, exitstatus):
    deadline = time.monotonic()+5  # let pool threads that outlived their tests finish before comparing
    for thread in threading.enumerate():
        if thread is not threading.current_thread() and not thread.daemon:
            thread.join(max(0.0, deadline-time.monotonic()))
    ignored, changed = explained(session.config._real_before, listing(REAL), session.config._collector_live)
    hits, fakes, claude = list(REAL_HITS), len(fake_calls()), len(fake_calls("claude"))
    if hasattr(session.config, "workeroutput"):
        # An xdist worker's terminal output and exit status never reach the run's result: hand the controller what
        # this worker's guards saw. The controller also lists the real folder across the whole run itself.
        session.config.workeroutput["lucytop_guard"] = {"ignored": ignored, "changed": changed, "hits": hits,
                                                         "fakes": fakes, "claude": claude}
    for got in WORKER_GUARDS:
        ignored = sorted(set(ignored) | set(got["ignored"]))
        changed = sorted(set(changed) | set(got["changed"]))
        hits += got["hits"]
        fakes += got["fakes"]
        claude += got["claude"]
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if ignored and reporter:
        reporter.write_line("Note: the owner's live collector wrote its store during the run (not a test): "
                            + ", ".join(os.path.basename(p) for p in ignored), yellow=True)
    if reporter:
        reporter.write_line(f"Tool sandbox: {fakes} fake tool calls, {claude} to the fake "
                            f"claude, {len(hits)} real provider launches refused")
    if hits:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
    interrupted = exitstatus == pytest.ExitCode.INTERRUPTED or session.shouldstop or session.shouldfail
    if getattr(session.config, "_serial_pass", False) and not interrupted and serial_pass(session.config, reporter) != 0:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
    if not hasattr(session.config, "workeroutput"):   # the controller (or a run without xdist), after every pass
        left = leftovers()
        if left:
            if reporter:
                reporter.write_line("\n".join(["Processes the test run started are still alive (a real-tool test must "
                                               "stop them in its teardown):"]+[f"  {x}" for x in left]), red=True)
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
    if changed:
        lines = [f"The real data folder {REAL} changed during the test session:"] + [f"  {p}" for p in changed]
        if reporter:
            reporter.write_line("\n".join(lines), red=True)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_unconfigure(config):
    subprocess.Popen._execute_child = _real_execute
    shutil.rmtree(SHIMS, ignore_errors=True)
    shutil.rmtree(SANDBOX, ignore_errors=True)
    if OWN_TMUX:   # this run's TMUX_TMPDIR (sockets of servers already gone)
        shutil.rmtree(os.environ.get("LUCYTOP_TESTS_TMUX_TMPDIR", ""), ignore_errors=True)
    # HOME is never set back to the real one: a daemon thread still running after the guard (a collector left by a
    # failing test) would then write the real data folder. The process is ending; the scratch HOME just goes away.
    shutil.rmtree(getattr(config, "_scratch_home", ""), ignore_errors=True)


@pytest.fixture(autouse=True)
def tool_sandbox(request, tmp_path_factory, monkeypatch):
    """PATH = this test's opted-in real tools + FAKES + BASE (see SANDBOX above)."""
    real = tmp_path_factory.mktemp("real-tools")
    for mark in request.node.iter_markers("real_tools"):
        link_real(real, *mark.args)
    monkeypatch.setenv("PATH", os.pathsep.join([str(real), str(FAKES), str(BASE)]))
    import lucytop.llm.gateway as lucy_llm
    lucy_llm.reset()
    return real


@pytest.fixture
def real_tools(tool_sandbox):
    """real_tools("git", "zsh"): put these real binaries on this test's sandbox PATH (never a provider CLI)."""
    return lambda *names: link_real(tool_sandbox, *names)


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
    from lucytop.plane import api
    monkeypatch.setattr(api, "ensure", lambda: None)
    monkeypatch.setattr(lucytop, "_spawn", lambda *a, **k: None)
    if not request.node.get_closest_marker("real_start_collector"):
        monkeypatch.setattr(lucytop, "start_collector", lambda: None)


@pytest.fixture(autouse=True)
def no_task_child(request, monkeypatch):
    """A collector of scope all/service starts the task runner as a child; never in a test unless it swaps in its own."""
    import lucytop.plane.collector as lucy_collector
    monkeypatch.setattr(lucy_collector, "supervise", lambda stop: None)
    monkeypatch.setattr(lucy_collector, "start_logs", lambda stop: None)   # nor the logs.batch publisher (log stream)
    monkeypatch.setattr(lucy_collector, "start_backups", lambda stop: None)   # nor the nightly backup's child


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


@pytest.fixture
def people_kept_local(settings):
    """The owner leaves people/ out of stacks.cloud_kinds (the default carries every kind, owner Dec 14): the kept-local
    mechanism under test, on a kind the tests already write."""
    import lucytop.core.config as lucy_config
    settings(**{"stacks.cloud_kinds": [k for k in lucy_config.get("stacks.kinds") if k != "people"]})


def _closed_port():
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


CLOSED_BASE = f"http://127.0.0.1:{_closed_port()}"


@pytest.fixture(autouse=True)
def llm_fresh(monkeypatch):
    """The gateway's provider-availability cache never carries over from one test (and its fake CLI) to the next; the
    registry's HTTP providers point at a closed loopback port (never the owner's ollama or model server), and no API key
    from the owner's environment makes a provider metered."""
    import lucytop.llm.gateway as lucy_llm
    for adapter in lucy_llm.ADAPTERS.values():
        if adapter.http:
            monkeypatch.setattr(adapter, "base", CLOSED_BASE)
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    # model-server discovery (models/jobs.py) probes the same registry bases: the closed port too, never the owner's
    import lucytop.models.jobs as lucy_model_jobs
    real = lucy_model_jobs._entries
    monkeypatch.setattr(lucy_model_jobs, "_entries", lambda: [{**e, "base": CLOSED_BASE+("/v1" if e["api"] == "openai" else "")}
                                                             for e in real()])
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
    """A scratch bin first on the sandbox PATH: the sandbox's failing fakes except the provider CLIs, an optional fake
    `claude` (claude(body)), and no provider CLI (claude, codex, gemini, opencode, ollama) anywhere else on PATH."""
    PROVIDERS = ("claude", "codex", "gemini", "opencode", "ollama")

    def __init__(self, folder, monkeypatch):
        self.bin, self.seen = folder/"bin", folder/"stdin.seen"
        self.bin.mkdir()
        for tool in FAKED:
            if tool not in self.PROVIDERS:
                fake_tool(self.bin, tool)
        rest = [d for d in os.environ["PATH"].split(os.pathsep)
                if d and d != str(FAKES) and not any(os.path.exists(os.path.join(d, p)) for p in self.PROVIDERS)]
        monkeypatch.setenv("PATH", os.pathsep.join([str(self.bin), *rest]))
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
