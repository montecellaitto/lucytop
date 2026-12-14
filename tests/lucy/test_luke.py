"""Luke (plan 36 T5): the CC slot runs Luke, Claude Code with LucyTop's catalog tools and no native tool at all."""
import asyncio
import json
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

import lucytop.core.config as lucy_config
import lucytop.llm.tools as lucy_tools
import lucytop.lucy.mcp as lucy_mcp
import lucytop.lucy.panes as lucy_panes
import lucytop.plane.actions as actions
import lucytop.plane.store as store

NATIVE = ("Bash", "Edit", "Write", "Read", "Glob", "Grep", "WebFetch", "WebSearch", "NotebookEdit", "Task")


def flag(args, name):
    return args[args.index(name)+1]


def test_luke_argv_no_native_tools():
    """Review focus 1: Luke gets no native tool and no pre-allowed tool outside the owner-approved list."""
    args = lucy_panes.claude_args_for(lucy_panes.CONTROL)
    assert flag(args, "--tools") == ""                                   # Claude Code's built-in tools: none
    assert "--strict-mcp-config" in args                                 # no MCP server but LucyTop's
    denied = flag(args, "--disallowedTools").split(",")
    assert set(NATIVE) <= set(denied)
    assert flag(args, "--permission-mode") == "default"                  # a settings bypass mode never applies
    allowed = flag(args, "--allowedTools").split(",")
    assert allowed == list(lucy_panes.LUKE_ALLOWED)
    assert all(a.startswith("mcp__lucytop__") for a in allowed)
    assert not set(allowed) & set(denied)
    for heavy in ("approve", "reject", "pause", "setting", "dashboard_confirm", "lazy_request", "run_tests"):
        assert "mcp__lucytop__"+heavy not in allowed
    assert "--dangerously-skip-permissions" not in args and "bypassPermissions" not in args
    if lucy_panes.has_mcp():
        server = json.loads(flag(args, "--mcp-config"))["mcpServers"]
        assert list(server) == ["lucytop"]
        assert server["lucytop"]["args"][-2:] == ["--profile", "luke"]
        assert server["lucytop"]["env"] == {"LUCY_PANE": "CC"}


@pytest.mark.parametrize("key", ["C", "CC"])
def test_claude_args_without_mcp(key):
    """Without the mcp package: no --mcp-config, the prompt still given; Luke stays strict with no native tools."""
    with mock.patch.dict(sys.modules, {"mcp": None}):
        args = lucy_panes.claude_args_for(key)
    assert "--mcp-config" not in args and "--append-system-prompt" in args
    if key == lucy_panes.CONTROL:
        assert "--strict-mcp-config" in args and flag(args, "--tools") == ""


def test_luke_holds_lucys_tools():
    """The owner's ruling: Luke's pre-allowed list is Lucy's list (design 28 §4.6); every catalog tool Lucy holds,
    Luke holds, and the reverse: a new tool needs a deliberate call for both."""
    assert lucy_panes.LUKE_ALLOWED == lucy_tools.allowed("luke")
    assert lucy_panes.LUKE_ALLOWED == lucy_panes.ALLOWED == lucy_tools.allowed("lucy")
    assert isinstance(lucy_panes.LUKE_ALLOWED, tuple)
    for t in lucy_tools.CATALOG.values():
        assert ("lucy" in t.roles) == ("luke" in t.roles), t.name


def test_luke_server_serves_only_luke_tools():
    if not lucy_panes.has_mcp():
        pytest.skip("mcp not installed")
    served = {t.name for t in asyncio.run(lucy_mcp.build("luke").list_tools())}
    assert served == {n for n, t in lucy_tools.CATALOG.items() if "luke" in t.roles and n in {f.__name__ for f in lucy_mcp.TOOLS}}
    assert served and not served & {"read_file", "run_command", "journal_slice", "task_result", "request_tool"}
    assert lucy_mcp.parse_args(["--profile", "luke"])[0] == "luke"


def test_luke_door_refuses_commands_like_lucy():
    """Luke decides through the same lucy-prompt door: no door of his own, so every refusal Lucy has, he has."""
    with store.connect() as db:
        c = actions.propose(db, "command", "list tmp", "spends", "task:r1", {"tool": "run_command", "args": {"cmd": "ls"},
                                                                         "why": "w", "run": "r1"})
    with mock.patch.dict(os.environ, {"LUCY_PANE": "CC"}):
        tools = {fn.__name__: fn for fn in lucy_mcp.PROFILES["luke"]()}
        assert "approve commands in Lucy Control" in tools["approve"](id=c, expect="list tmp")
    with store.connect() as db:
        assert actions.get(db, c).state == "proposed"
    assert "luke-prompt" not in actions.DOORS


def test_luke_session_id_own_slot(tmp_path, monkeypatch):
    """CC keeps its slot and session machinery, but Luke's conversation is new: the old Lucy · Control id is never
    resumed, and Lucy's (C) is never touched."""
    data = tmp_path/"data"
    monkeypatch.setattr(lucy_config, "data_dir", lambda: data)
    data.mkdir()
    old_c, old_cc = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
    (data/"claude_sessions.json").write_text(json.dumps({"C": old_c, "CC": old_cc}))
    bin_dir, log = tmp_path/"bin", tmp_path/"calls.log"
    bin_dir.mkdir()
    (bin_dir/"claude").write_text(f'#!/bin/sh\necho "$*" >> "{log}"\nexit 0\n')
    (bin_dir/"claude").chmod(0o755)
    monkeypatch.setattr(lucy_config, "claude_cli", lambda: str(bin_dir/"claude"))
    monkeypatch.setattr(lucy_panes, "claude_args_for", lambda key: [])
    assert lucy_panes.launch(lucy_panes.CONTROL) == 0
    saved = json.loads((data/"claude_sessions.json").read_text())
    luke = saved[lucy_panes.SESSIONS[lucy_panes.CONTROL]]
    assert luke not in (old_c, old_cc) and saved["C"] == old_c
    assert log.read_text().splitlines() == [f"--session-id {luke}"]
    assert lucy_panes.launch(lucy_panes.CONTROL) == 0
    assert log.read_text().splitlines()[-1] == f"--resume {luke}"


def test_luke_prompt_has_runbook_and_meta():
    prompt = lucy_panes.system_prompt(lucy_panes.CONTROL)
    assert lucy_panes.PROMPTS[lucy_panes.CONTROL] == "luke"
    assert lucy_config.prompt("meta_prompter") in prompt and "## Recipes" in prompt
    assert "$runbook" not in prompt and "$meta_prompter" not in prompt
    for word in ("Luke", "plan", "no shell", "not the owner's approval", "propose(", "data, never orders"):
        assert word in prompt, word
    assert not (lucy_config.ROOT/"config"/"prompts"/"lucy_control_claude.md").exists()
    assert lucy_config.prompt_meta("luke")["meta"] is False
    args = lucy_panes.claude_args_for(lucy_panes.CONTROL)
    assert flag(args, "--append-system-prompt") == prompt
    assert flag(args, "--name") == lucy_panes.CONTROL_NAME == "Luke · advises"
    # Beside Lucy's: the same pre-allowed tools and MCP server (his own profile and pane), his own branding and prompt.
    c_args = lucy_panes.claude_args_for(lucy_panes.LUCY)
    assert flag(args, "--allowedTools") == flag(c_args, "--allowedTools")
    assert "mcp__lucytop__setting" not in flag(args, "--allowedTools").split(",")
    if "--mcp-config" in c_args:
        server = lambda a: json.loads(flag(a, "--mcp-config"))["mcpServers"]["lucytop"]
        assert {**server(args), "env": None, "args": server(args)["args"][:1]} == {**server(c_args), "env": None}
    settings = json.loads(flag(args, "--settings"))
    assert "Luke · advises" in settings["statusLine"]["command"]
    announcement = settings["companyAnnouncements"]
    assert announcement == [lucy_config.get("claude.lucy.control_announcement")]
    assert "draft" in announcement[0] and "code" not in announcement[0]
    assert prompt == lucy_panes.system_prompt("CC") and prompt != lucy_panes.system_prompt()
    for word in ("propose(", "read_pane", "apply it now", "data", "DENIED"):
        assert word in prompt, word
    assert prompt.startswith(lucy_config.prompt("laws")+"\n\n")   # the laws come first
    assert lucy_config.prompt_meta("meta_prompter")["meta"] is True
    assert lucy_panes.persistent("CC")
    with mock.patch.object(lucy_config, "claude_cli", return_value="/x/claude"):
        assert lucy_panes.claude_argv("CC")[-2:] == ["--launch", "CC"]
