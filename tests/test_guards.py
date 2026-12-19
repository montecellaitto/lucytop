import os
import re
import shutil
import subprocess
import sys
import tempfile

import pytest
from pathlib import Path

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
    mind, view = str(conftest.REAL/"Lazy"/"mind.sqlite3"), str(conftest.REAL/"Lazy"/"views"/"mind.md")
    assert conftest.explained({mind: (1, 1), view: (1, 1)}, {mind: (2, 1), view: (2, 1)}, True) == ([mind, view], [])
    assert conftest.explained({mind: (1, 1)}, {mind: (2, 1), view: (2, 1)}, True) == ([mind], [view])   # a new view file still fails
    tmp, near = str(conftest.REAL/"Lazy"/".status.line.20885.x.tmp"), str(conftest.REAL/"Lazy"/".status.line.x")
    assert conftest.explained({}, {tmp: (1, 1), near: (1, 1)}, True) == ([tmp], [near])   # only the live temp, only live
    assert conftest.explained({}, {tmp: (1, 1)}, False) == ([], [tmp])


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


# The "no LLM call outside the gateway" guard. A provider CLI named as a string (argv element, which()), the claude
# adapter or its package, the old helpers, or the --system-prompt flag, anywhere in src/lucytop outside llm/.
PROVIDER_CALL = re.compile(r"""["'](claude|codex|gemini|opencode|ollama)["']|\bClaudeCLI\b|llm\.adapters|"""
                           r"""from\s+lucytop\.llm\s+import\s+adapters|claude_cli\(|claude_args|["']--system-prompt["']""")
GATEWAY_EXEMPT = {"lucy/panes.py": "Lucy Claude's interactive panes are not stateless calls",
                  "plane/access.py": "Claude Code access registers the MCP server and hook (owner-run)",
                  "cli.py": "the layout starts the panes and names the Control pane kind 'claude'",
                  # plan 34: model-server management (list, load, unload, pull, remove) names its servers; it never makes
                  # a model call (test_models_never_chat) and never runs a server (START is handed to the owner in Lazy)
                  "models/servers.py": "model-server adapters: management requests only, never a chat call",
                  "models/jobs.py": "model-server discovery and collector jobs: read-only probes",
                  "models/actions.py": "model actions: a start is a command handed to the owner, never run here",
                  # plan 35 T3: the knowledge embedder names the ollama runtime and asks its loopback /api/embed for
                  # vectors (Ollama.embed refuses another base); never a chat call (test_knowledge_embed_never_chats)
                  "knowledge/embed.py": "embeddings over loopback ollama (/api/embed), never a model chat call",
                  "knowledge/spaces.py": "names the long space's runtime (fixed in code); embeds only through knowledge/embed.py"}
# (module, exact snippet on the line): why it is not a provider call. Each entry is one known line.
GATEWAY_ALLOWED = {
    ("plane/doctor.py", 'claude = config.claude_cli()'): "read-only executable lookup; no provider call",
    ("plane/doctor.py", 'elif piece == "claude":'): "selects an owner login repair proposal",
    ("plane/doctor.py", 'command = ["claude", "auth", "login"]'): "a Decision drafts an owner login command; the probe never runs it",
    ("plane/models.py", 'if kind not in ("ollama", "llamacpp", "lmstudio", "openai", "nats"):'): "server registry kinds, not inference",
    ("plane/models.py", 'if entry["kind"] == "ollama":'): "sets the managed server loopback bind; inference stays in the gateway",
    ("core/config.py", "def claude_cli("): "the CLI lookup's own definition",
    ("core/config.py", 'return (shutil.which("claude", path=os.pathsep.join(dirs)) if dirs else None) or shutil.which("claude")'):
        "the CLI lookup's own body (finds the path, runs nothing)",
    ("core/install.py", 'found = {name: shutil.which(name) for name in ("swiftc", "claude")}'):
        "installer preflight: reports whether the CLI is on PATH, never runs it",
    ("core/install.py", 'notes.append("claude: " + (found["claude"]'): "the preflight note's text and key",
    ("core/install.py", 'if entry.get("id") == "ollama":'): "--check's dependency report: finds the registry's ollama probe URL",
    ("core/install.py", 'swiftc, claude = shutil.which("swiftc"), shutil.which("claude")'):
        "--check's dependency report: looks the CLIs up on PATH",
    ("core/install.py", 'rows = [("tmux", tmux, ["-V"], True), ("claude", claude, ["--version"], False)]'):
        "--check's dependency report: a bounded version probe with no prompt and no model call (as jobs/metrics.py)",
    ("core/measure.py", "WHERE stage='claude'"): "a Lazy trace stage name in SQL",
    ("lazy/baseline.py", 'if s[0] in ("classify","claude")'): "Lazy trace stage names",
    ("lazy/terminal.py", 'self.trace.begin("claude",'): "a Lazy trace stage name",
    ("lucy/mcp.py", '"CC": "claude"'): "the Control pane kind of Lucy Claude · Control",
    ("ui/control.py", 'return command in ("claude","node")'): "checks which process a pane runs, starts nothing",
    ("jobs/metrics.py", '("Claude Code", ["claude","--version"])'):
        "toolchains job: a version probe with no prompt and no model call (flagged for a ruling: gateway or not)",
}


def provider_calls(rel, text):
    """'file:line: text' for each line of text (the module at rel, relative to src/lucytop) that calls a provider
    outside the gateway."""
    if rel.startswith("llm/") or rel in GATEWAY_EXEMPT:
        return []
    return [f"{rel}:{number}: {line.strip()}" for number, line in enumerate(text.splitlines(), 1)
            if PROVIDER_CALL.search(line) and not any(rel == f and snippet in line for f, snippet in GATEWAY_ALLOWED)]


def test_no_provider_calls_outside_gateway():
    """Only the LLM gateway (llm/) builds a provider argv or calls a provider CLI."""
    repo = Path(__file__).resolve().parent.parent
    package = repo/"src"/"lucytop"
    found = []
    for path in sorted([*package.rglob("*.py"), repo/"lucytop.py"]):
        rel = path.relative_to(package).as_posix() if package in path.parents else path.name
        found += provider_calls(rel, path.read_text(encoding="utf-8"))
    assert not found, "LLM calls outside the gateway:\n"+"\n".join(found)


def test_models_never_chat():
    """models/ manages model servers; a model call (chat, completion, a prompt) goes only through the gateway."""
    package = Path(__file__).resolve().parent.parent/"src"/"lucytop"/"models"
    bad = [f"{p.name}:{n}: {line.strip()}" for p in sorted(package.glob("*.py"))
           for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
           if re.search(r"/api/chat|chat/completions|/completions\b|[\"']prompt[\"']\s*:", line)]
    assert not bad, bad


def test_knowledge_embed_never_chats():
    """knowledge/embed.py may ask ollama for embeddings only: no chat, completion or prompt, and only the adapter's
    loopback-only embed()."""
    path = Path(__file__).resolve().parent.parent/"src"/"lucytop"/"knowledge"/"embed.py"
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"/api/chat|chat/completions|/completions\b|[\"']prompt[\"']\s*:|lucy_llm\.(start|call)\(", text)
    assert re.findall(r"adapter\.(\w+)\(", text) == ["embed"]


@pytest.mark.parametrize("line", [
    'sp.run(["claude","-p","--tools",""],input=x)', "sp.Popen([shutil.which('claude'),'-p'])", 'which("codex")',
    "subprocess.run(['gemini', prompt])", 'argv=["ollama","run",m]', "args=ClaudeCLI().argv(prompt,None)",
    "from lucytop.llm.adapters.claude import ClaudeCLI", "import lucytop.llm.adapters as a",
    "from lucytop.llm import adapters", "[cli,'-p','--system-prompt',p]", '[cli,"-p","--system-prompt",p]',
    "cli=lucy_config.claude_cli()", "claude_args(cli,p)", 'shutil.which("opencode")'])
def test_gateway_guard_catches_direct_provider_calls(line):
    assert provider_calls("jobs/new.py", f"x = 1\n{line}\n") == [f"jobs/new.py:2: {line}"]


def test_gateway_guard_exemptions_are_explicit():
    assert provider_calls("llm/gateway.py", 'sp.run(["claude"])') == []
    assert provider_calls("cli.py", 'kind = "claude"') == []
    assert provider_calls("core/config.py", "def claude_cli():") == []
    assert provider_calls("core/config.py", "x = claude_cli()") != []
    assert provider_calls("jobs/x.py", 'get("claude.search_paths"); lucy_claude = "Lucy Claude"') == []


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
    assert shutil.which("git") is None and shutil.which("sh") == str(conftest.BASE/"sh")


def _installed_providers():
    """Provider CLIs installed on this machine (the session's original PATH and the owner's ~/.local/bin), unresolved."""
    home = conftest.REAL.parents[1]
    dirs = conftest.ORIGINAL_PATH.split(os.pathsep)+[str(home/".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"]
    return sorted({os.path.join(d, name) for d in dirs for name in conftest.PROVIDERS if d and os.path.isfile(os.path.join(d, name))})


def test_provider_guard_resolves_each_launch(tmp_path, monkeypatch):
    """The in-process guard resolves the target at launch time: argv[0], executable=, the launch's own env PATH, bytes,
    a word of an sh -c line glued to ; or &&, and a versioned binary behind a link. Nothing is ever started here: the
    real launcher is replaced by one that fails the test if reached for a real provider."""
    import inspect
    names = list(inspect.signature(conftest._real_execute).parameters)
    assert names[2:8] == ["executable", "preexec_fn", "close_fds", "pass_fds", "cwd", "env"]   # guarded_execute's a[0], a[5]
    launched = []

    def stub(self, args, *a, **k):
        launched.append(args)
        raise RuntimeError("launch reached the system")
    monkeypatch.setattr(conftest, "_real_execute", stub)
    fake = conftest.fake_tool(tmp_path/"bin", "claude")
    with pytest.raises(RuntimeError, match="reached the system"):   # a test-made fake passes the guard
        subprocess.Popen([str(fake), "-p"])
    with pytest.raises(RuntimeError, match="reached the system"):   # so does the sandbox's own fake, by name
        subprocess.Popen(["claude", "-p"])
    installed = _installed_providers()
    if not installed:
        pytest.skip("no provider CLI installed on this machine")
    for link in installed:
        real, folder = os.path.realpath(link), os.path.dirname(link)
        name = os.path.basename(link)
        for args, kw in (([link, "--version"], {}), ([real, "--version"], {}), ([name, "--version"], {"env": {"PATH": folder}}),
                         ([name, "--version"], {"env": {b"PATH": folder.encode()}}), (["x"], {"executable": link}),
                         ([link.encode(), b"--version"], {}), (["/bin/sh", "-c", f"true;{link} --version"], {}),
                         (["/bin/sh", "-c", f"cd /tmp&&{real} --version"], {}), (["env", name], {"env": {"PATH": folder}})):
            before = len(launched)
            with pytest.raises(AssertionError, match="real provider CLI"):
                subprocess.Popen(args, **kw)
            assert len(launched) == before, (args, kw)
        conftest.REAL_HITS.clear()   # refused, as intended: not a leak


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


def test_collector_never_writes_memories_stacks_or_a_stream():
    """Design 23 "Who reads and writes what": the collector writes the stores and publishes; it never writes memories,
    Stacks or a voice's stream (the librarian makes its activity readable). plane/collector.py imports none of those
    modules and calls none of their writers (its librarian scope only hands over to the librarian's own main)."""
    import ast
    tree = ast.parse((Path(__file__).resolve().parent.parent/"src"/"lucytop"/"plane"/"collector.py").read_text(encoding="utf-8"))
    mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {f"{n.module}.{a.name}" if n.module else a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not [m for m in mods if re.search(r"knowledge\.(memory|monologue|stacks\w*|digest)\b|\bstacks\b", m)], mods
    calls = [n.func for n in ast.walk(tree) if isinstance(n, ast.Call)]
    receivers = {f.value.id for f in calls if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)}
    assert not [r for r in receivers if re.search(r"memory|monologue|stack|digest", r, re.I)], receivers
    assert not {getattr(f, "id", None) for f in calls} & {"remember", "pin", "forget", "auto_write", "note", "narrate"}
    sql = " ".join(n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)).casefold()
    assert not re.search(r"(insert|update|delete)[^;]*\b(memories|memory_\w+|stacks?\w*)\b", sql)


@pytest.mark.parametrize("case,tmux,collector", [("live tmux", 1, None), ("stale socket", 0, None),
                                                  ("this run's collector", None, 1), ("owner's collector", None, 0),
                                                  ("real HOME", None, 0)])
def test_session_end_finds_leftover_processes(case, tmux, collector):
    """Owner: "make sure old processes are killed when done". A tmux server answering under the run's TMUX_TMPDIR or a
    collector carrying this run's mark and a scratch HOME fails the session; the owner's processes never match."""
    import socket
    if tmux is not None:
        folder = Path(tempfile.mkdtemp(prefix="lt-", dir="/tmp"))
        try:
            (folder/"tmux-1").mkdir()
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(str(folder/"tmux-1"/"lucytest"))
                server.listen(1)
                if not tmux:
                    server.close()
                assert len(conftest.tmux_leftovers(folder)) == tmux
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        return
    home = "/Users/o" if case == "real HOME" else "/tmp/lucytop-tests-home-x"
    mark = "LUCYTOP_TESTS_RUN=" + ("R2" if case == "owner's collector" else "R1")
    ps = f" 7 /usr/bin/python3 lucytop.py --collector run --scope all {mark} HOME={home} PATH=/bin\n 8 zsh {mark} HOME={home}\n"
    got = conftest.collector_leftovers("R1", "/Users/o", run=lambda *a, **k: subprocess.CompletedProcess(a, 0, ps, ""))
    assert len(got) == collector


BY_HAND = re.compile(r"executescript\(\s*(?:lucy_)?store\.SCHEMA\b(?!_)")


def test_no_test_builds_the_store_by_hand():
    """A store is open_db(): it has its journal and the graph of ideas beside it. One made from store.SCHEMA alone would
    check tables LucyTop no longer uses. An old version's own layout, written out in a test, is another thing."""
    assert BY_HAND.search("db.executescript(" + "store.SCHEMA)") and not BY_HAND.search("db.executescript(V1)")
    found = [str(p.relative_to(ROOT)) for ROOT in [Path(__file__).parent] for p in sorted(ROOT.rglob("*.py")) if BY_HAND.search(p.read_text(encoding="utf-8"))]
    assert found == [], "open it with store.open_db()"
