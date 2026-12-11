#!/usr/bin/env python3
"""Claude pane launcher: per-pane persistence with saved conversation ids (--launch KEY)."""
import fcntl
import json
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import lucy_config

HERE = Path(__file__).resolve()
# Fixed in code: the MCP server name, its command and the tools F3 may use without a prompt.
ALLOWED = tuple("mcp__lucytop__"+name for name in (
    "snapshot", "inspect", "report", "layout", "read_pane", "lazy_feed",
    "focus", "zoom", "dashboard_key", "restart_pane"))
MCP_JSON = json.dumps({"mcpServers": {"lucytop": {"command": sys.executable, "args": [str(HERE.with_name("lucy_mcp.py"))]}}})
# A resume that fails this quickly means the saved Claude session is gone; start a new one.
RESUME_WINDOW = lucy_config.get("claude.resume_window")


def persistent(key):
    return bool(lucy_config.get(f"panes.{key}.persistent"))


def has_mcp():
    try:
        import mcp  # noqa: F401
        return True
    except ImportError:
        return False


def _saved():
    try:
        data = json.loads((lucy_config.data_dir()/"claude_sessions.json").read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for key, value in (data.items() if isinstance(data, dict) else ()):
        try:
            if str(uuid.UUID(value)) == value:
                out[key] = value
        except (TypeError, ValueError, AttributeError):
            pass
    return out


def session_id(key, new=False):
    folder = lucy_config.data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    # T and C start together on first launch; serialize the read-modify-write.
    with open(folder/"claude_sessions.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = _saved()
        if new or key not in data:
            data[key] = str(uuid.uuid4())
            tmp = folder/"claude_sessions.tmp"
            tmp.write_text(json.dumps(data))
            tmp.replace(folder/"claude_sessions.json")
        return data[key]


def claude_args_for(key):
    if key != "T":
        return []
    args = ["--mcp-config", MCP_JSON] if has_mcp() else []
    return [*args, "--append-system-prompt", lucy_config.prompt("lucytop_claude"), "--allowedTools", ",".join(ALLOWED)]


def claude_argv(key):
    if not lucy_config.claude_cli():
        return None
    return [sys.executable, str(HERE), "--launch", key]


def launch(key):
    cli = lucy_config.claude_cli()
    if not cli:
        print("Claude Code unavailable.")
        return 127
    if key == "T" and not has_mcp():
        print("LucyTop tools unavailable: install mcp")
    args = claude_args_for(key)
    # Ctrl-C belongs to Claude; a Python handler (not SIG_IGN) resets to default in the child.
    old = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        if not persistent(key):
            return subprocess.call([cli, *args])
        saved = _saved().get(key)
        if saved:
            start = time.monotonic()
            code = subprocess.call([cli, "--resume", saved, *args])
            if code == 0 or time.monotonic()-start >= RESUME_WINDOW:
                return code
        return subprocess.call([cli, "--session-id", session_id(key, new=bool(saved)), *args])
    finally:
        signal.signal(signal.SIGINT, old)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--launch" or sys.argv[2] not in ("T", "C"):
        sys.exit("usage: lucy_panes.py --launch T|C")
    sys.exit(launch(sys.argv[2]))
