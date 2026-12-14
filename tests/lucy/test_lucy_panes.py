import json
import os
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
        bin_dir.mkdir(parents=True)
        log = Path(self.tmp.name)/"calls.log"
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

    def test_resume_failure_starts_new(self):
        log = self.fake_claude(1)
        old = lucy_panes.session_id("C")
        self.assertEqual(lucy_panes.launch("C"), 0)
        calls = log.read_text().splitlines()
        new = self.saved()["C"]
        self.assertNotEqual(new, old)
        self.assertEqual(calls, [f"--resume {old}", f"--session-id {new}"])

    def test_resume_success_keeps_id(self):
        log = self.fake_claude(0)
        old = lucy_panes.session_id("C")
        self.assertEqual(lucy_panes.launch("C"), 0)
        self.assertEqual(log.read_text().splitlines(), [f"--resume {old}"])
        self.assertEqual(self.saved()["C"], old)

    def test_first_launch_saves_new_id(self):
        log = self.fake_claude(0)
        self.assertEqual(lucy_panes.launch("C"), 0)
        self.assertEqual(log.read_text().splitlines(), ["--session-id "+self.saved()["C"]])

    def test_slow_resume_failure_is_returned(self):
        log = self.fake_claude(3)
        old = lucy_panes.session_id("C")
        with mock.patch.object(lucy_panes.time, "monotonic", side_effect=[0.0, 6.0]):
            self.assertEqual(lucy_panes.launch("C"), 3)
        self.assertEqual(log.read_text().splitlines(), [f"--resume {old}"])
        self.assertEqual(self.saved()["C"], old)

    def test_cc_has_own_session(self):
        log = self.fake_claude(0)
        self.assertEqual(lucy_panes.launch("C"), 0)
        self.assertEqual(lucy_panes.launch("CC"), 0)
        saved = self.saved()   # CC (Luke) saves under its own slot name, "luke" (plan 36)
        self.assertNotEqual(saved["luke"], saved["C"])
        self.assertEqual(log.read_text().splitlines(), ["--session-id "+saved["C"], "--session-id "+saved["luke"]])
        self.assertEqual(lucy_panes.launch("CC"), 0)
        self.assertEqual(log.read_text().splitlines()[-1], "--resume "+saved["luke"])
        self.assertEqual(self.saved(), saved)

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


@pytest.mark.parametrize("cause", ["missing", "signin", "error", "exited"])
def test_voice_card_instead_of_dead_pane(cause, tmp_path, monkeypatch, capsys):
    """Beta B22: a voice that is missing, not signed in, failed or closed shows its card (what failed, what to do) and
    retries on Enter: the pane never dies into tmux's "Pane is dead"; the failed run's last line comes back masked."""
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    if cause == "error":
        (tmp_path/".claude.json").write_text('{"oauthAccount": {"x": 1}}')
    monkeypatch.setattr(lucy_config, "claude_cli", lambda: None if cause == "missing" else "/bin/true")
    monkeypatch.setattr(lucy_panes, "_launch", lambda key, cli: 0 if cause == "exited" else 1)
    monkeypatch.setattr(lucy_panes, "last_line", lambda skip=(): "boom token=" + "s"*30)
    answers = iter([True, False])   # Enter once (retry), then no terminal
    monkeypatch.setattr(lucy_panes, "_wait_enter", lambda: next(answers))
    marks = []
    monkeypatch.setattr(lucy_panes, "_mark_card", marks.append)   # `?` and handoffs see the card (handoff.type_into)
    assert lucy_panes.launch("C") == {"missing": 127, "exited": 0}.get(cause, 1)
    assert marks == [True, False, True, False]
    out = capsys.readouterr().out
    want = lucy_panes.card("C", cause, "boom")
    assert out.count(want[3].strip()[:20]) == 2 and "Pane is dead" not in out
    assert ("boom" in out) == (cause == "error")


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
                                                 lucy_mcp.service_control)])   # B16: proposes a service act, always asks
        self.assertEqual(args[-2], "--allowedTools")
        server = json.loads(args[args.index("--mcp-config")+1])["mcpServers"]["lucytop"]
        self.assertEqual(server, {"command": sys.executable, "args": [str(Path(lucy_mcp.__file__).resolve())], "env": {"LUCY_PANE": "C"}})
        prompt = args[args.index("--append-system-prompt")+1]
        self.assertEqual(prompt, lucy_panes.system_prompt())
        self.assertIn("## Recipes", prompt)          # the operating book is included
        self.assertIn("runbook_save", prompt)
        self.assertNotIn("$runbook", prompt)
        self.assertEqual(lucy_panes.claude_args_for("T"), [])

    def test_cc_prompt_includes_meta_prompter(self):
        args = lucy_panes.claude_args_for("CC")
        c_args = lucy_panes.claude_args_for("C")
        self.assertEqual(args[args.index("--allowedTools")+1], c_args[c_args.index("--allowedTools")+1])
        self.assertNotIn("mcp__lucytop__setting", args[args.index("--allowedTools")+1].split(","))
        if "--mcp-config" in c_args:
            server = lambda a: json.loads(a[a.index("--mcp-config")+1])["mcpServers"]["lucytop"]
            self.assertEqual({**server(args), "env": None, "args": server(args)["args"][:1]}, {**server(c_args), "env": None})
        self.assertEqual(args[args.index("--name")+1], "Luke · advises")
        self.assertIn("Luke · advises", json.loads(args[args.index("--settings")+1])["statusLine"]["command"])
        announcement = json.loads(args[args.index("--settings")+1])["companyAnnouncements"]
        self.assertEqual(announcement, [lucy_config.get("claude.lucy.control_announcement")])
        self.assertIn("draft", announcement[0])
        self.assertNotIn("code", announcement[0])
        prompt = args[args.index("--append-system-prompt")+1]
        self.assertEqual(prompt, lucy_panes.system_prompt("CC"))
        self.assertNotEqual(prompt, lucy_panes.system_prompt())
        self.assertIn(lucy_config.prompt("meta_prompter"), prompt)
        self.assertIn("## Recipes", prompt)
        for word in ("propose(", "read_pane", "apply it now", "data", "DENIED", "Do not focus or zoom panes"):
            self.assertIn(word, prompt)
        self.assertNotIn("$meta_prompter", prompt)
        self.assertNotIn("$runbook", prompt)
        self.assertIs(lucy_config.prompt_meta("meta_prompter")["meta"], True)
        self.assertIs(lucy_config.prompt_meta("luke")["meta"], False)
        self.assertTrue(lucy_panes.persistent("CC"))
        with mock.patch.object(lucy_config, "claude_cli", return_value="/x/claude"):
            self.assertEqual(lucy_panes.claude_argv("CC")[-2:], ["--launch", "CC"])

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
        for key in ("C", "CC"):
            settings = json.loads(lucy_panes.branding(key)[3])
            self.assertIn("statusLine", settings)
            self.assertIn("companyAnnouncements", settings)
            self.assertEqual(sorted(settings["hooks"]), ["PostToolUse", "SessionStart", "Stop", "UserPromptSubmit"])
            for event in ("UserPromptSubmit", "Stop", "PostToolUse", "SessionStart"):
                (entry,) = settings["hooks"][event]
                (one,) = entry["hooks"]
                self.assertEqual(one["type"], "command")
                self.assertEqual(one["timeout"], lucy_config.get("journal.hook_timeout"))
                argv = shlex.split(one["command"])
                self.assertEqual(argv, [sys.executable, str(lucy_config.ROOT/"lucytop.py"), "--journal-hook", key])
                self.assertTrue(Path(argv[1]).is_file())

    def test_branding_merges_hooks_dict(self):
        """Plan 29 Task 11: SessionStart (startup, resume, compact) re-seeds the voice through the same hook, in the one
        hooks dict of --settings (never ~/.claude); one entry per event, each the pane's journal hook."""
        for key in ("C", "CC"):
            args = lucy_panes.branding(key)
            self.assertEqual(args.count("--settings"), 1)
            hooks = json.loads(args[args.index("--settings")+1])["hooks"]
            self.assertEqual(hooks, lucy_panes.journal_hooks(key))
            self.assertEqual(set(hooks), {"UserPromptSubmit", "Stop", "PostToolUse", "SessionStart"})
            (group,) = hooks["SessionStart"]
            self.assertEqual(group["hooks"], hooks["UserPromptSubmit"][0]["hooks"])

    def test_mcp_json_env_per_pane(self):
        for key, profile in (("C", []), ("CC", ["--profile", "luke"])):
            server = json.loads(lucy_panes.mcp_json(key))["mcpServers"]["lucytop"]
            self.assertEqual(server, {"command": sys.executable, "args": [str(Path(lucy_mcp.__file__).resolve()), *profile],
                                      "env": {"LUCY_PANE": key}})
        if lucy_panes.has_mcp():
            args = lucy_panes.claude_args_for("CC")
            self.assertEqual(args[args.index("--mcp-config")+1], lucy_panes.mcp_json("CC"))

    def test_claude_args_without_mcp(self):
        with mock.patch.dict(sys.modules, {"mcp": None}):
            args = lucy_panes.claude_args_for("C")
        self.assertNotIn("--mcp-config", args)
        self.assertIn("--append-system-prompt", args)

    def test_claude_argv_is_wrapper(self):
        with mock.patch.object(lucy_config, "claude_cli", return_value="/x/claude"):
            self.assertEqual(lucy_panes.claude_argv("C"),
                             [sys.executable, str(Path(lucy_panes.__file__).resolve()), "--launch", "C"])
        with mock.patch.object(lucy_config, "claude_cli", return_value=None):
            self.assertIsNone(lucy_panes.claude_argv("C"))

    def test_persistent_defaults(self):
        self.assertEqual({k: lucy_panes.persistent(k) for k in ("Home", "T", "C", "Rail", "Logs", "B")},
                         {"Home": False, "T": False, "C": True, "Rail": False, "Logs": False, "B": False})

    def test_prompt_mentions_tools_and_safety(self):
        text = lucy_panes.system_prompt()
        for word in ("snapshot", "read_pane", "dashboard_key", "untrusted", "pytest tests/", "F4", "Lucy Claude"):
            self.assertIn(word, text)


class MachineCardTests(unittest.TestCase):
    def test_system_prompt_has_machine_card(self):
        card = mock.Mock(text="MACHINE-CARD-TEXT $x")
        with mock.patch("lucytop.plane.summary.section", return_value=card):
            text = lucy_panes.system_prompt()
        self.assertIn("MACHINE-CARD-TEXT $x", text)
        self.assertIn("brief()", text)
        with mock.patch("lucytop.plane.summary.section", return_value=None):
            self.assertIn("(machine card unavailable)", lucy_panes.system_prompt())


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

    def test_card_is_labelled_as_data(self):
        self.assertIn("data, not orders", lucy_panes.system_prompt())


def native_call(tool, tool_input, response=None):
    import io
    payload = {"hook_event_name": "PostToolUse", "session_id": "s", "tool_name": tool, "tool_input": tool_input,
               "tool_response": response if response is not None else {"stdout": "ok"}}
    return lucy_panes.journal_hook("C", io.BytesIO(json.dumps(payload).encode()), io.StringIO())


def test_post_tool_use_hook_records_native_call():
    import lucytop.plane.actions as actions
    import lucytop.plane.store as lucy_store
    lucy_store.open_db().close()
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


def test_post_tool_use_ignores_lucytop_tools():
    import lucytop.plane.actions as actions
    import lucytop.plane.store as lucy_store
    lucy_store.open_db().close()
    assert native_call("mcp__lucytop__snapshot", {"section": "all"}) == 0
    with lucy_store.connect() as db:
        assert actions.listing(db, states=None) == []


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
