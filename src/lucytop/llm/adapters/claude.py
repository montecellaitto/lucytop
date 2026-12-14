"""The claude adapter: `claude -p` with every tool, MCP server, slash command, saved session and settings file off.
The prompt is the system prompt; the payload goes to stdin. This argv is a security boundary (kept in code). A task
call with a grant adds exactly one MCP server, the task tool server (lucy/mcp.py --profile task), and pre-allows only
its tools: the grant plus request_tool; built-in tools stay off."""
import json

import lucytop.core.config as lucy_config
from lucytop.llm.adapters import Adapter


class ClaudeCLI(Adapter):
    name = "claude"
    # notools: the argv below disables every tool. It is a static claim in plan 19; the no-tools canary that proves it
    # at run time comes in plan 20.
    caps = frozenset({"sessions", "tools", "mcp", "json", "stream", "notools", "catalog"})
    serves_mcp = True   # takes the task tool server (argv server=, grant=)
    SERVER = "lucytop"   # the task tool server's name in --mcp-config: its tools are mcp__lucytop__<name>

    def available(self):
        try:
            return (True, "") if lucy_config.claude_cli() else (False, "claude CLI not found")
        except ValueError as exc:   # a bad claude.search_paths entry
            return False, str(exc)

    def argv(self, prompt, model, *, cli=None, server=None, grant=()):
        args = [cli or lucy_config.claude_cli() or "claude", "-p", "--tools", "", "--strict-mcp-config", "--disable-slash-commands",
                "--no-session-persistence", "--setting-sources", "", "--system-prompt", prompt]
        if server:
            config = {"mcpServers": {self.SERVER: {"type": "stdio", "command": server[0], "args": list(server[1:])}}}
            names = ",".join(f"mcp__{self.SERVER}__{n}" for n in (*grant, "request_tool"))
            args[5:5] = ["--mcp-config", json.dumps(config), "--allowedTools", names]   # after --strict-mcp-config
        return args+["--model", model] if model else args
