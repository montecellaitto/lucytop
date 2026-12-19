import fnmatch
import json
import os
import re
import shlex
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

import pytest

import lucytop.core.config as lucy_config
import lucytop.lucy.mcp as lucy_mcp
import lucytop.lucy.panes as lucy_panes


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)/"data"
        patcher = mock.patch.object(lucy_config, "data_dir", return_value=self.data)
        patcher.start()
        self.addCleanup(patcher.stop)

    def saved(self):
        return json.loads((self.data/"claude_sessions.json").read_text())

    def test_session_id_persists_across_calls(self):
        first = lucy_panes.session_id("T")
        self.assertEqual(str(uuid.UUID(first)), first)
        self.assertEqual(lucy_panes.session_id("T"), first)
        other = lucy_panes.session_id("C")
        self.assertNotEqual(other, first)
        fresh = lucy_panes.session_id("T", new=True)
        self.assertNotEqual(fresh, first)
        self.assertEqual(lucy_panes.session_id("T"), fresh)
        self.assertEqual(self.saved(), {"T": fresh, "C": other})
        self.assertEqual(sorted(p.name for p in self.data.iterdir() if p.suffix != ".lock"), ["claude_sessions.json"])

    def test_corrupt_saved_id_is_replaced(self):
        self.data.mkdir()
        (self.data/"claude_sessions.json").write_text('{"T": "--dangerous"}')
        self.assertEqual(str(uuid.UUID(lucy_panes.session_id("T"))), self.saved()["T"])

    def fake_claude(self, resume_code):
        home = Path(self.tmp.name)/"home"
        bin_dir = home/".local/bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        log = Path(self.tmp.name)/"calls.log"
        log.write_text("")
        script = bin_dir/"claude"
        script.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\ncase "$1" in --resume) exit {resume_code};; esac\nexit 0\n')
        script.chmod(0o755)
        env = mock.patch.dict(os.environ, {"HOME": str(home), "PATH": "/usr/bin:/bin"})
        env.start()
        self.addCleanup(env.stop)
        # Session handling only; the Lucy Claude options are covered in ArgsTests.
        args = mock.patch.object(lucy_panes, "claude_args_for", return_value=[])
        args.start()
        self.addCleanup(args.stop)
        return log

    def test_launch_session(self):
        """First launch saves a new id; a resume that works keeps it; a resume that fails at once starts a new one."""
        log = self.fake_claude(0)
        self.assertEqual(lucy_panes.launch("C"), 0)
        self.assertEqual(log.read_text().splitlines(), ["--session-id "+self.saved()["C"]])
        log = self.fake_claude(0)
        old = lucy_panes.session_id("C")
        self.assertEqual(lucy_panes.launch("C"), 0)
        self.assertEqual(log.read_text().splitlines(), [f"--resume {old}"])
        self.assertEqual(self.saved()["C"], old)
        log = self.fake_claude(1)
        self.assertEqual(lucy_panes.launch("C"), 0)
        calls = log.read_text().splitlines()
        new = self.saved()["C"]
        self.assertNotEqual(new, old)
        self.assertEqual(calls, [f"--resume {old}", f"--session-id {new}"])

    def test_slow_resume_failure_is_returned(self):
        log = self.fake_claude(3)
        old = lucy_panes.session_id("C")
        with mock.patch.object(lucy_panes.time, "monotonic", side_effect=[0.0, 6.0]):
            self.assertEqual(lucy_panes.launch("C"), 3)
        self.assertEqual(log.read_text().splitlines(), [f"--resume {old}"])
        self.assertEqual(self.saved()["C"], old)

    def test_launch_tells_hooks_the_pane(self):
        """Claude Code's hooks inherit LUCY_PANE, so the user-scope --summary core hook stays quiet in a Lucy pane."""
        seen = []
        with mock.patch.object(lucy_panes.subprocess, "call", side_effect=lambda argv, **kw: seen.append(kw) or 0), \
                mock.patch.object(lucy_panes.lucy_config, "claude_cli", return_value="/bin/true"), \
                mock.patch.object(lucy_panes, "claude_args_for", return_value=[]):
            self.assertEqual(lucy_panes.launch("CC"), 0)
        self.assertEqual(seen[0]["env"]["LUCY_PANE"], "CC")

    def test_nonpersistent_pane_starts_fresh(self):
        log = self.fake_claude(0)
        with mock.patch.object(lucy_panes, "persistent", return_value=False):
            self.assertEqual(lucy_panes.launch("C"), 0)
        self.assertEqual(log.read_text().splitlines(), [""])
        self.assertFalse((self.data/"claude_sessions.json").exists())


@pytest.mark.parametrize("cause, typed", [pytest.param(c, "", id=c) for c in ("missing", "signin", "error", "exited")]
                         + [pytest.param("signin", "why is my fan loud", id="kept")])   # B41: a typed question is kept
def test_voice_card_instead_of_dead_pane(cause, typed, tmp_path, monkeypatch, capsys):
    """Beta B22: a voice that is missing, not signed in, failed or closed shows its card (what failed, what to do) and
    retries on Enter: the pane never dies into tmux's "Pane is dead"; the failed run's last line comes back masked.
    B41: text typed on the card is kept (never both retried and discarded) and goes with the next start."""
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    if cause == "error":
        (tmp_path/".claude.json").write_text('{"oauthAccount": {"x": 1}}')
    monkeypatch.setattr(lucy_config, "claude_cli", lambda: None if cause == "missing" else "/bin/true")
    firsts = []
    monkeypatch.setattr(lucy_panes, "_launch", lambda key, cli, first="": firsts.append(first) or (0 if cause == "exited" else 1))
    monkeypatch.setattr(lucy_panes, "last_line", lambda skip=(): "Please run /login" if cause == "signin" else "boom token=" + "s"*30)
    answers = iter(([typed] if typed else [])+["", None])   # (a question,) Enter on an empty line (retry), then no terminal
    monkeypatch.setattr(lucy_panes, "_ask", lambda prompt: next(answers))
    marks = []
    monkeypatch.setattr(lucy_panes, "_mark_card", marks.append)   # `?` and handoffs see the card (handoff.type_into)
    assert lucy_panes.launch("C") == {"missing": 127, "exited": 0}.get(cause, 1)
    assert marks == [True, False, True, False]
    out = capsys.readouterr().out
    want = lucy_panes.card("C", cause, "boom")
    assert out.count(want[3].strip()[:20]) == 2 and "Pane is dead" not in out
    assert ("boom" in out) == (cause == "error")
    if cause != "missing":
        assert firsts == ["", typed]   # the kept question starts the next run, the retry never drops it
    assert not typed or out.count(typed) >= 1   # said back as kept (wrapped at words, B60)


@pytest.mark.parametrize("cli, code, last, want", [
    (None, 127, "", "missing"),                                   # absent: not on PATH nor in claude.search_paths
    ("/x/claude", 127, "", "missing"),                            # found but could not be run
    ("/x/claude", 1, "Not logged in · Please run /login", "signin"),   # what it said: signed out
    ("/x/claude", 1, "fake claude", "error"),                     # it said something else: that, never a sign-in guess
    ("/x/claude", 1, "", "signin"),                               # silent, and no local sign-in found
    ("/x/claude", 0, "", "exited"),
])
def test_voice_card_cause_absent_vs_signed_out(cli, code, last, want, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert lucy_panes.why_stopped(cli, code, last) == want


class ArgsTests(unittest.TestCase):
    def test_lucy_claude_args_have_mcp_and_prompt(self):
        args = lucy_panes.claude_args_for("C")
        for flag in ("--mcp-config", "--append-system-prompt", "--allowedTools"):
            self.assertIn(flag, args)
        allowed = args[args.index("--allowedTools")+1].split(",")
        self.assertNotIn("Bash", allowed)
        # Running tests and typing a request into Lazy always ask the commander first.
        self.assertNotIn("mcp__lucytop__run_tests", allowed)
        self.assertNotIn("mcp__lucytop__lazy_request", allowed)
        self.assertNotIn("mcp__lucytop__dashboard_confirm", allowed)
        self.assertNotIn("mcp__lucytop__setting", allowed)  # changing a setting always asks
        import lucytop.llm.tools as lucy_tools
        self.assertEqual(allowed, list(lucy_tools.allowed("lucy")))
        self.assertEqual(allowed, ["mcp__lucytop__"+fn.__name__ for fn in lucy_mcp.TOOLS
                                   if fn not in (lucy_mcp.run_tests, lucy_mcp.lazy_request, lucy_mcp.dashboard_confirm,
                                                 lucy_mcp.setting, lucy_mcp.approve, lucy_mcp.reject, lucy_mcp.pause,
                                                 lucy_mcp.dismiss_ask,
                                                 # plan 34: heavy model tools always ask (and only file a Decision)
                                                 lucy_mcp.model_pull, lucy_mcp.model_remove, lucy_mcp.server_start,
                                                 lucy_mcp.server_stop,
                                                 lucy_mcp.tool_run_heavy,   # Beta 3 M1: a heavy folder tool
                                                 lucy_mcp.service_control)])   # B16: proposes a service act, always asks
        self.assertEqual(args[-2], "--allowedTools")
        server = json.loads(args[args.index("--mcp-config")+1])["mcpServers"]["lucytop"]
        self.assertEqual(server, {"command": sys.executable, "args": [str(Path(lucy_mcp.__file__).resolve())], "env": {"LUCY_PANE": "C"}})
        prompt = args[args.index("--append-system-prompt")+1]
        self.assertEqual(prompt, lucy_panes.system_prompt())
        self.assertTrue(prompt.startswith(lucy_config.prompt("laws")+"\n\n"))   # the laws come first
        self.assertIn("## Recipes", prompt)          # the operating book is included
        self.assertIn("runbook_save", prompt)
        self.assertNotIn("$runbook", prompt)
        self.assertEqual(lucy_panes.claude_args_for("T"), [])
        # Lucy keeps her native tools, asked per call (design 23); only Luke is locked down.
        self.assertNotIn("--tools", args)
        self.assertNotIn("--strict-mcp-config", args)
        self.assertEqual(allowed, list(lucy_panes.ALLOWED))

    def test_lucy_claude_is_branded(self):
        lucy = lucy_config.get("claude.lucy")
        args = lucy_panes.claude_args_for("C")
        self.assertEqual(args[args.index("--name")+1], lucy["name"])
        settings = json.loads(args[args.index("--settings")+1])
        self.assertEqual(settings["companyAnnouncements"], [lucy["announcement"]])
        self.assertEqual(settings["statusLine"]["type"], "command")
        import subprocess
        shown = subprocess.run(["/bin/sh", "-c", settings["statusLine"]["command"]], capture_output=True, text=True).stdout
        self.assertEqual(shown, lucy["status_line"])
        self.assertIn("LUCY CLAUDE", lucy_panes.banner())
        self.assertIn("\x1b[", lucy_panes.banner())

    def test_branding_has_journal_hooks(self):
        """Plan 29 Task 11: SessionStart (startup, resume, compact) re-seeds the voice through the same hook, in the one
        hooks dict of --settings (never ~/.claude); one entry per event, each the pane's journal hook."""
        for key in ("C", "CC"):
            args = lucy_panes.branding(key)
            self.assertEqual(args.count("--settings"), 1)
            hooks = json.loads(args[args.index("--settings")+1])["hooks"]
            self.assertEqual(hooks, lucy_panes.journal_hooks(key))
            (group,) = hooks["SessionStart"]
            self.assertEqual(group["hooks"], hooks["UserPromptSubmit"][0]["hooks"])
            settings = json.loads(lucy_panes.branding(key)[3])
            self.assertIn("statusLine", settings)
            self.assertIn("companyAnnouncements", settings)
            self.assertEqual(sorted(settings["hooks"]), ["PostToolUse", "PreToolUse", "SessionStart", "Stop", "UserPromptSubmit"])
            for event in ("UserPromptSubmit", "Stop", "PostToolUse", "SessionStart"):
                (entry,) = settings["hooks"][event]
                (one,) = entry["hooks"]
                self.assertEqual(one["type"], "command")
                self.assertEqual(one["timeout"], lucy_config.get("journal.hook_timeout"))
                argv = shlex.split(one["command"])
                self.assertEqual(argv, [sys.executable, "-P", str(lucy_config.ROOT/"lucytop.py"), "--journal-hook", key])
                self.assertTrue(Path(argv[2]).is_file())

    def test_claude_argv_is_wrapper(self):
        with mock.patch.object(lucy_config, "claude_cli", return_value="/x/claude"):
            self.assertEqual(lucy_panes.claude_argv("C"),
                             [sys.executable, str(Path(lucy_panes.__file__).resolve()), "--launch", "C"])
        with mock.patch.object(lucy_config, "claude_cli", return_value=None):
            self.assertIsNone(lucy_panes.claude_argv("C"))

    def test_persistent_defaults(self):
        self.assertEqual({k: lucy_panes.persistent(k) for k in ("Home", "T", "C", "Rail", "Logs", "B")},
                         {"Home": False, "T": False, "C": True, "Rail": False, "Logs": False, "B": False})

class MachineCardTests(unittest.TestCase):
    def test_system_prompt_has_machine_card(self):
        card = mock.Mock(text="MACHINE-CARD-TEXT $x")
        with mock.patch("lucytop.plane.summary.section", return_value=card):
            text = lucy_panes.system_prompt()
        self.assertIn("MACHINE-CARD-TEXT $x", text)
        self.assertIn("brief()", text)
        with mock.patch("lucytop.plane.summary.section", return_value=None):
            self.assertIn("(machine card unavailable)", lucy_panes.system_prompt())
        self.assertIn("data, not orders", lucy_panes.system_prompt())   # the card is labelled as data


class MachineCardBoundTests(unittest.TestCase):
    @pytest.mark.slow
    @pytest.mark.serial
    def test_slow_store_does_not_delay_prompt(self):
        import time
        def slow(*a, **k):
            time.sleep(5)
        with mock.patch("lucytop.plane.summary.section", side_effect=slow), mock.patch.object(lucy_panes, "CARD_WAIT", 0.2):
            start = time.monotonic()
            text = lucy_panes.system_prompt()
        self.assertLess(time.monotonic()-start, 2)
        self.assertIn("(machine card unavailable)", text)

def native_call(tool, tool_input, response=None):
    import io
    payload = {"hook_event_name": "PostToolUse", "session_id": "s", "tool_name": tool, "tool_input": tool_input,
               "tool_response": response if response is not None else {"stdout": "ok"}}
    return lucy_panes.journal_hook("C", io.BytesIO(json.dumps(payload).encode()), io.StringIO())


def test_post_tool_use_hook_records_native_call():
    import lucytop.plane.actions as actions
    import lucytop.plane.store as lucy_store
    lucy_store.open_db().close()
    assert native_call("mcp__lucytop__snapshot", {"section": "all"}) == 0   # LucyTop's own tools: journaled by the server
    with lucy_store.connect() as db:
        assert actions.listing(db, states=None) == []
    secret = "ghp_" + "a"*36
    assert native_call("Bash", {"command": "ls -la " + "/tmp/a "*40}) == 0
    assert native_call("Bash", {"command": f"echo {secret}"}) == 0
    assert native_call("Read", {"file_path": "/etc/hosts"}, {"is_error": True}) == 0
    with lucy_store.connect() as db:
        rows = actions.listing(db, states=None)
    read, held, bash = rows
    assert (bash.kind, bash.risk, bash.source, bash.decided_by, bash.state) == ("command", "spends", "lucy", "lucy-prompt", "done")
    assert bash.title.startswith("Bash ls -la /tmp/a") and len(bash.title) == len("Bash ")+80
    assert secret not in held.title+json.dumps(held.payload)
    assert (read.kind, read.state) == ("tool", "failed") and read.title.startswith("Read ")


@pytest.mark.slow   # starts lucytop.py --journal-hook as a process
def test_post_tool_use_through_the_hook_process():
    import subprocess
    import lucytop.plane.actions as actions
    import lucytop.plane.store as lucy_store
    lucy_store.open_db().close()
    payload = {"hook_event_name": "PostToolUse", "session_id": "s", "tool_name": "Edit", "tool_input": {"file_path": "/tmp/x"},
               "tool_response": {"success": False}}
    got = subprocess.run([sys.executable, str(lucy_config.ROOT/"lucytop.py"), "--journal-hook", "CC"], input=json.dumps(payload).encode(),
                         capture_output=True, cwd=lucy_config.ROOT, timeout=30)
    assert (got.returncode, got.stdout) == (0, b"")
    with lucy_store.connect() as db:
        (a,) = actions.listing(db, states=None)
    assert (a.kind, a.state, a.payload["pane"]) == ("tool", "failed", "CC")



def _asks(rules, command):
    """Claude Code's documented Bash ask matching (permissions#compound-commands, #wrappers, #wildcard-patterns), modelled:
    any subcommand, past leading env assignments and wrappers; "*" is any text; "X *" also matches bare "X"."""
    globs = [r[5:-1] for r in rules if r.startswith("Bash(") and ":" not in r]
    def one(cmd, g):
        rx = ".*".join(map(re.escape, g.split("*")))
        return re.fullmatch(rx, cmd) is not None or (g.endswith(" *") and g.count("*") == 1 and cmd == g[:-2])
    for sub in re.split(r"&&|\|\||;|\|&|\||&|\n", command):
        sub = re.sub(r"^(\s*(\w+=\S*|timeout \S+|time|nice|nohup|stdbuf|command|builtin|noglob)\s+)*", "", sub.strip())
        if any(one(sub, g) for g in globs):
            return True
    return False


# (command, asks or is writable in strict, in guard): Bash ask rules, file-tool edits (Edit covers Write, MultiEdit,
# NotebookEdit), and sandboxed shell writes ("Write <path>": allowWrite covers it and no denyWrite does)
SHELL_CASES = [(c, a, a) for c, a in (
               ("git status", False), ("lazygit", False), ("grep -rn tmux src", False), ("cat ~/.tmux.conf", False),
               ("pip install lazy-loader", False), ("ls src/lucytop/lazy", False),
               ("cd x && tmux send-keys", True), ("FOO=1 /opt/homebrew/bin/tmux ls", True), ("lucytop", True),
               ("~/code/venv/bin/python -m lucytop", True), ("python3 lucytop.py --pause on", True), ("./lazy doctor", True),
               ("~/.local/bin/lazy", True), ("osascript -e 'tell app'", False),
               ("Edit ROOT/json.py", True), ("Edit ROOT/.mcp.json", True), ("Edit ~/notes.txt", False),
               ("Edit ~/.claude/settings.json", True), ("Edit ~/.claude.json", True), ("Edit DATA/lucy.db", True),
               ("Write ROOT/json.py", False), ("Write DATA/lucy.db", False), ("Write TMUX/default", False),
               ("Write ~/.claude/settings.json", False))] + [
               ("Edit ~/.zshrc", True, False), ("Edit ~/.claude/projects/x/memory/a.md", True, False),
               ("Write ~/Documents/x.txt", False, True)]


def _edits(rules, path):
    """Whether an Edit(//abs), Edit(//glob) or Edit(//abs/**) ask rule covers path (permissions#read-and-edit)."""
    return any(fnmatch.fnmatchcase(path, r[6:-1]) or r.endswith("/**)") and path.startswith(r[6:-4]+"/")
               for r in rules if r.startswith("Edit(//"))


def _writes(fs, path):
    """Whether a sandboxed command may write path: an allowWrite entry covers it and no denyWrite entry does (deny wins;
    a folder covers what is under it, a "*" is a glob on macOS: settings-reference#sandbox-filesystem)."""
    under = lambda p, e: (e := os.path.expanduser(e).rstrip("/")) == "" or p == e or p.startswith(e+"/") or fnmatch.fnmatchcase(p, e)
    return (any(under(path, e) for e in fs.get("allowWrite", ())) and not any(under(path, e) for e in fs["denyWrite"]))


@pytest.mark.parametrize("key,mode,command,asks", [
    *(pytest.param(k, m, None, None, id=f"{k}-{m}")
      for k, m in (("C", "strict"), ("C", "off"), ("CC", "strict"), ("C", "guard"), ("CC", "guard"), ("C", "default"),
                   ("C", "bogus"))),
    *(pytest.param("C", "strict", c, a, id=f"C-strict-{c}") for c, a, _ in SHELL_CASES),
    *(pytest.param("C", "guard", c, a, id=f"C-guard-{c}") for c, _, a in SHELL_CASES)])
def test_voice_shell_always_asks(key, mode, command, asks, monkeypatch, tmp_path):
    """Hotfix: a voice's shell call into tmux, LucyTop, Lazy or a LucyTop python, and any file-tool edit of code or
    config that runs unsandboxed, always prompts the owner (ask rules in --settings beat any inherited allow rule or
    bypass mode); no voice pre-allows a shell; Luke has none. Guard (the default, and any unknown value) lets Lucy's
    shell write anywhere but LucyTop, its settings and tmux's socket folder, with the network and unix sockets open;
    strict keeps hotfix 2 (allowlisted network, no unix-socket allow, more paths); off (or Luke) has no sandbox block."""
    get = lucy_config.get
    over = {"claude.lucy.sandbox_domains": ["pypi.org"]} | ({} if mode == "default" else {"claude.lucy.sandbox": mode})
    monkeypatch.setattr(lucy_config, "get", lambda k, *a, **kw: over[k] if k in over else get(k, *a, **kw))
    monkeypatch.setenv("TMUX_TMPDIR", str(tmp_path))
    effective = mode if mode in ("strict", "off") else "guard"
    assert lucy_panes.sandbox_mode() == effective
    args = lucy_panes.claude_args_for(key)
    raw = args[args.index("--settings")+1]
    settings = json.loads(raw)
    ask = settings["permissions"]["ask"]
    folder = os.path.join(os.path.realpath(tmp_path), f"tmux-{os.getuid()}")
    if command is not None and command.split()[0] in ("Edit", "Write"):
        verb, path = command.split(" ", 1)
        path = os.path.expanduser(path.replace("ROOT", os.path.realpath(lucy_config.ROOT)).replace(
            "DATA", os.path.realpath(lucy_config.data_dir())).replace("TMUX", folder))
        assert (_edits(ask, path) if verb == "Edit" else _writes(settings["sandbox"]["filesystem"], path)) is asks
        return
    if command is not None:
        assert _asks(ask, command) is asks
        return
    assert set(lucy_panes.VOICE_SHELL_ASK) <= set(ask) and _asks(ask, f"{os.path.realpath(sys.executable)} -c 1")
    root, real = os.path.realpath(lucy_config.ROOT), lambda p: os.path.realpath(os.path.expanduser(p))
    must = {root, real(sys.prefix), real(lucy_config.data_dir()), real("~/.claude.json"), real("~/.local/bin/lazy"),
            real("~/.claude")+"/settings*.json"}
    must |= {real("~/.claude"), real("~/.local/bin"), real("~/.zshrc"), real("~/Library/LaunchAgents")} if effective == "strict" else set()
    protected = [p for p, _ in lucy_panes.protected_paths()]
    assert must <= set(protected) and (effective == "strict" or real("~/.claude") not in protected)
    assert {f"Edit(/{p}/**)" if d else f"Edit(/{p})" for p, d in lucy_panes.protected_paths()} <= set(ask)
    assert f"Edit(/{root}/**)" in ask and lucy_panes.protected_paths()[0] == (root, True)
    # only LucyTop's own MCP tools (lazy_feed is one); never a native tool or a Bash rule naming tmux, lucytop or lazy
    allowed = args[args.index("--allowedTools")+1].split(",")
    names = [a.removeprefix("mcp__lucytop__") for a in allowed]
    assert all(a.startswith("mcp__lucytop__") and n.isidentifier() and not re.search("bash|tmux|lucytop", n, re.I)
               for a, n in zip(allowed, names)), allowed
    # the MCP server and the journal hooks run outside the shell sandbox, as the owner: no sandbox allow needed
    server = json.loads(args[args.index("--mcp-config")+1])["mcpServers"]["lucytop"]
    assert server == {"command": sys.executable, "env": {"LUCY_PANE": key},
                      "args": [str(Path(lucy_mcp.__file__).resolve()), *(("--profile", "luke") if key == "CC" else ())]}
    for group in (g for groups in settings["hooks"].values() for g in groups):   # PreToolUse: one group per matcher
        assert shlex.split(group["hooks"][0]["command"])[:3] == [sys.executable, "-P", str(lucy_config.ROOT/"lucytop.py")]
    assert "allowUnixSockets" not in raw and "excludedCommands" not in raw
    if key == "CC":
        assert args[args.index("--tools")+1] == "" and "Bash" in args[args.index("--disallowedTools")+1].split(",")
    if key == "CC" or effective == "off":
        assert "sandbox" not in settings
        return
    if effective == "guard":   # network open (sandbox_domains ignored), every unix socket, writes anywhere but these
        assert settings["sandbox"] == {**lucy_panes.SANDBOX_STRICT, "network": {"allowAllUnixSockets": True, "allowLocalBinding": True},
                                       "filesystem": {"allowWrite": ["/", "~"], "denyRead": [folder, real(lucy_config.data_dir()/"auth")],
                                                      "denyWrite": [folder, *protected]}}
        return
    assert "allowAllUnixSockets" not in raw and "allowLocalBinding" not in raw
    assert settings["sandbox"] == {**lucy_panes.SANDBOX_STRICT,
                                   "filesystem": {"denyRead": [folder, real(lucy_config.data_dir()/"auth")], "denyWrite": [folder, *protected]},
                                   "network": {"allowedDomains": ["pypi.org"], "strictAllowlist": True}}


@pytest.mark.parametrize("key", ["claude.lucy.sandbox", "claude.lucy.sandbox_domains"])
def test_voice_sandbox_is_owner_only(key):
    """No voice, setting, draft or self-modification changes Lucy's sandbox: the owner edits lucytop.yaml."""
    import lucytop.knowledge.selfmod as selfmod
    import lucytop.lucy.settings as lucy_settings
    assert lucy_settings.spec(f"lucytop.yaml:{key}") is None
    with pytest.raises(ValueError):
        lucy_settings.check_value(f"lucytop.yaml:{key}", "off")
    assert any(fnmatch.fnmatchcase(key, p) for p in selfmod.PROTECTED_KEYS)
    assert selfmod.violations({"tunables": {key: [0, 1]}})
