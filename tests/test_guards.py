import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import conftest

NEVER = "io.lucytop.never-exists-guardtest"  # nonexistent label and bogus plist: harmless even if a guard fails
PLIST = "/nonexistent/never-exists-guardtest.plist"


def test_popen_launchctl_bootstrap_refused():
    with pytest.raises(Exception, match="login service"):
        subprocess.Popen(["launchctl", "bootstrap", "gui/1", PLIST])


def test_import_bound_run_through_sh_refused():
    from subprocess import run
    with pytest.raises(Exception, match="login service"):
        run(["sh", "-c", f"launchctl bootout gui/1/{NEVER}"])


def test_shell_string_and_systemctl_refused():
    with pytest.raises(Exception, match="login service"):
        subprocess.call(f"launchctl unload {PLIST}", shell=True)
    with pytest.raises(Exception, match="login service"):
        subprocess.check_call(["systemctl", "--user", "daemon-reload"])


@pytest.mark.real_tools("launchctl")
def test_launchctl_print_is_allowed():
    shim = shutil.which("launchctl")
    if shim is None:
        pytest.skip("no launchctl")
    assert os.path.realpath(shim) == os.path.realpath(conftest.SHIMS/"launchctl")  # an opt-in still gets the refusing shim
    subprocess.run(["launchctl", "print", f"gui/1/{NEVER}"], capture_output=True, timeout=10)  # must not raise


def test_tmux_live_socket_refused():
    for argv in (["tmux", "-L", "lucytop-main", "-V"], ["tmux", "-Llucytop-main", "-V"],
                 ["tmux", "-S", "/private/tmp/tmux-501/lucytop-main", "-V"]):
        with pytest.raises(Exception, match="lucytop-main"):
            subprocess.Popen(argv)


def test_scratch_socket_is_set_and_allowed():
    assert os.environ["LUCYTOP_SOCKET"].startswith("lucytest-pytest-")
    if shutil.which("tmux"):
        subprocess.run(["tmux", "-L", os.environ["LUCYTOP_SOCKET"], "-V"], capture_output=True, timeout=10)


def test_shim_refuses_mutations_in_children(monkeypatch):
    monkeypatch.setattr(conftest, "ACTIVE", False)  # the in-process guard off, so the shim itself is what answers
    for tool, sub in (("launchctl", "bootout"), ("systemctl", "restart")):
        child = subprocess.Popen([str(conftest.SHIMS/tool), sub, NEVER], stderr=subprocess.PIPE, text=True)  # not run(): the per-test fixture
        err = child.communicate(timeout=10)[1]
        assert child.returncode == 1 and "refus" in err
    assert os.system(f"launchctl bootout gui/1/{NEVER} 2>/dev/null") != 0


def test_store_writes_by_a_live_collector_are_only_noted():
    """Only the store files, changed in place, and only while the owner's collector has a PID, are ignored."""
    db, wal, other = conftest.STORE_FILES[0], conftest.STORE_FILES[1], str(conftest.REAL/"Lazy"/"drafts"/"x.json")
    before = {db: (1, 10), wal: (1, 0), other: (1, 5)}
    assert conftest.explained(before, {db: (2, 10), wal: (2, 4096), other: (1, 5)}, True) == ([db, wal], [])
    assert conftest.explained(before, {db: (2, 10), wal: (2, 4096), other: (1, 5)}, False) == ([], [db, wal])
    assert conftest.explained(before, {db: (2, 10), wal: (1, 0), other: (2, 5)}, True) == ([db], [other])
    assert conftest.explained({db: (1, 10)}, {db: (1, 10), wal: (1, 0)}, True) == ([], [wal])   # created: never ignored
    assert conftest.explained({db: (1, 10), wal: (1, 0)}, {db: (1, 10)}, True) == ([], [wal])   # deleted: never ignored


def test_collector_running_reads_a_bounded_launchctl_list():
    def fake(out, code=0):
        def run(argv, **kw):
            assert argv[:2] == ["launchctl", "list"] and kw["timeout"] <= 2
            return subprocess.CompletedProcess(argv, code, out, "")
        return run
    assert conftest.collector_running("x", fake('{\n\t"Label" = "x";\n\t"PID" = 93711;\n};\n'))
    assert not conftest.collector_running("x", fake('{\n\t"Label" = "x";\n\t"LastExitStatus" = 0;\n};\n'))
    assert not conftest.collector_running("x", fake("", 113))

    def hang(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 2)
    assert not conftest.collector_running("x", hang)


def test_a_tmux_collector_counts_as_live_too():
    """The owner's collector may run as a tmux window (service unloaded): a bounded pgrep finds it."""
    def fake(listed, found, boom=None):
        def run(argv, **kw):
            assert kw["timeout"] <= 2
            if argv[0] == "launchctl":
                return subprocess.CompletedProcess(argv, 0 if listed else 113, '\t"PID" = 1;\n' if listed else "", "")
            assert argv == ["pgrep", "-f", "lucytop.py --collector run"]
            if boom:
                raise boom
            return subprocess.CompletedProcess(argv, 0 if found else 1, "4242\n" if found else "", "")
        return run
    assert conftest.collector_process(fake(False, True))
    assert not conftest.collector_process(fake(False, False))
    assert not conftest.collector_process(fake(False, True, subprocess.TimeoutExpired("pgrep", 2)))
    assert not conftest.collector_process(fake(False, True, OSError("no pgrep")))
    assert conftest.owner_collector_live("x", fake(True, False))
    assert conftest.owner_collector_live("x", fake(False, True))
    assert not conftest.owner_collector_live("x", fake(False, False))


def test_no_provider_calls_outside_gateway():
    """Only the LLM gateway (llm/) builds a provider argv or calls a provider CLI. Lucy Claude's interactive panes
    (lucy/panes.py), Claude Code access (plane/access.py) and the layout (cli.py) are not stateless calls; core/config.py
    may only define claude_cli()."""
    from pathlib import Path
    repo = Path(__file__).resolve().parent.parent
    package = repo/"src"/"lucytop"
    exempt = {"lucy/panes.py", "plane/access.py", "cli.py"}
    found = []
    for path in sorted([*package.rglob("*.py"), repo/"lucytop.py"]):
        rel = path.relative_to(package).as_posix() if package in path.parents else path.name
        if rel.startswith("llm/") or rel in exempt:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if rel == "core/config.py" and line.startswith("def claude_cli("):
                continue
            if any(word in line for word in ("claude_cli(", '"--system-prompt"', "claude_args")):
                found.append(f"{rel}:{number}: {line.strip()}")
    assert not found, "LLM calls outside the gateway:\n"+"\n".join(found)


def test_tool_sandbox_fakes_providers_and_records_calls():
    """With no opt-in, claude (and every other faked tool) resolves to the sandbox's failing fake, which records the
    call; a real provider CLI is refused even by absolute path, and no real tool outside the base is reachable."""
    import lucytop.core.config as lucy_config
    for name in conftest.FAKED:
        assert shutil.which(name) == str(conftest.FAKES/name), name
    assert lucy_config.claude_cli() == str(conftest.FAKES/"claude")
    before = len(conftest.fake_calls("claude"))
    got = subprocess.run(["claude", "-p", "sandbox-check"], capture_output=True, text=True, timeout=10)
    assert got.returncode != 0 and "not available here" in got.stderr
    assert conftest.fake_calls("claude")[before:] == ["claude -p sandbox-check"]
    for real in sorted(conftest.REAL_PROVIDERS):
        with pytest.raises(AssertionError, match="real provider CLI"):
            subprocess.Popen([real, "--version"])
        conftest.REAL_HITS.remove(real)   # refused, as intended: not a leak
    assert shutil.which("git") is None and shutil.which("sh") == str(conftest.BASE/"sh")


def test_fake_tool_helper(tmp_path, real_tools):
    """fake_tool writes a named fake with an exit code and output that records its calls; real_tools opts in."""
    log = tmp_path/"calls"
    conftest.fake_tool(tmp_path/"bin", "mdfind", code=0, out="/x\n", err="", log=log)
    got = subprocess.run([str(tmp_path/"bin"/"mdfind"), "-name", "a b"], capture_output=True, text=True, timeout=10)
    assert (got.returncode, got.stdout, got.stderr) == (0, "/x\n", "") and log.read_text() == "mdfind -name a b\n"
    real_tools("git")
    assert shutil.which("git") and os.path.realpath(shutil.which("git")) == os.path.realpath(conftest._real("git"))
    with pytest.raises(AssertionError, match="provider"):
        real_tools("claude")
