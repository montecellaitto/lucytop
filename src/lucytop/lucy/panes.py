#!/usr/bin/env python3
"""Claude pane launcher: per-pane persistence with saved conversation ids (--launch C|CC)."""
if __name__ == "__main__" and not __package__:
    # Run by path (a pane, a shim or a self-spawn): put src/ on sys.path in place of this folder, whose
    # module names would shadow others (lucy/mcp.py would hide the mcp SDK).
    import os as _os, sys as _sys
    _here = _os.path.dirname(_os.path.realpath(__file__))
    _sys.path[:] = [_p for _p in _sys.path if _os.path.realpath(_p or ".") != _here]
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_here)))
import fcntl
import json
import shlex
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import lucytop.core.config as lucy_config

HERE = Path(__file__).resolve()
# Fixed in code: the MCP server name, its command and the tools Lucy Claude may use without a prompt.
ALLOWED = tuple("mcp__lucytop__"+name for name in (
    "snapshot", "inspect", "report", "layout", "brief", "summary", "changes", "events", "read_pane", "lazy_feed",
    "focus", "zoom", "dashboard_key", "dashboard_click", "restart_pane", "fix_layout", "runbook", "runbook_save",
    "propose", "drafts", "current"))
MCP_JSON = json.dumps({"mcpServers": {"lucytop": {"command": sys.executable, "args": [str(HERE.with_name("mcp.py"))]}}})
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
    # T, C and CC start together on first launch; serialize the read-modify-write.
    with open(folder/"claude_sessions.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = _saved()
        if new or key not in data:
            data[key] = str(uuid.uuid4())
            tmp = folder/"claude_sessions.tmp"
            tmp.write_text(json.dumps(data))
            tmp.replace(folder/"claude_sessions.json")
        return data[key]


# The pane that runs Lucy Claude (F4), and Lucy Claude (Control) in the Lucy Control window (F8).
# Each key has its own saved session id, so the two conversations never mix.
LUCY = "C"
CONTROL = "CC"
CONTROL_NAME = "Lucy Claude · Control"   # its name in Claude Code and its pane title (@lucy_title)
PROMPTS = {LUCY: "lucytop_claude", CONTROL: "lucy_control_claude"}


def branding(key=LUCY):
    """Claude Code options that mark this session as Lucy Claude (claude.lucy in lucytop.yaml); CC carries its own name."""
    lucy = lucy_config.get("claude.lucy")
    name = CONTROL_NAME if key == CONTROL else lucy["name"]
    mark = lambda text: text.replace(lucy["name"], name, 1)
    settings = {"companyAnnouncements": [lucy["control_announcement"] if key == CONTROL else lucy["announcement"]],
                "statusLine": {"type": "command", "command": "printf %s " + shlex.quote(mark(lucy["status_line"]))}}
    return ["--name", name, "--settings", json.dumps(settings)]


def banner():
    """The startup banner printed above Claude Code's own welcome screen."""
    return lucy_config.get("claude.lucy.banner").replace("\\033", "\x1b")


def claude_args_for(key):
    if key not in PROMPTS:
        return []
    args = ["--mcp-config", MCP_JSON] if has_mcp() else []
    return [*args, *branding(key), "--append-system-prompt", system_prompt(key), "--allowedTools", ",".join(ALLOWED)]


def runbook_text():
    try:
        return (lucy_config.ROOT/lucy_config.get("claude.lucy.runbook")).read_text(encoding="utf-8").strip()
    except OSError:
        return "(The operating book is missing. Work carefully and save what you learn with runbook_save.)"


CARD_WAIT = 1.0  # seconds the store may take to give the machine card before the prompt goes without it


def machine_card():
    def read():
        import lucytop.plane.summary as lucy_summary
        card = lucy_summary.section("identity")
        return card.text.strip() if card and card.text.strip() else None
    box = []
    def work():
        try:
            box.append(read())
        except Exception:
            box.append(None)
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(CARD_WAIT)
    return box[0] if box and box[0] else "(machine card unavailable)"


def system_prompt(key=LUCY):
    """Standing orders with the operating book included, so no tool call is spent reading it.
    Lucy Claude (F4) also gets the machine card; CC (Lucy Control) gets the meta prompting method instead."""
    if key == CONTROL:
        return lucy_config.prompt(PROMPTS[key], runbook=runbook_text(), meta_prompter=lucy_config.prompt("meta_prompter"))
    return lucy_config.prompt(PROMPTS[LUCY], runbook=runbook_text(), machine_card=machine_card())


def claude_argv(key):
    if not lucy_config.claude_cli():
        return None
    return [sys.executable, str(HERE), "--launch", key]


def launch(key):
    cli = lucy_config.claude_cli()
    if not cli:
        print("Claude Code unavailable.")
        return 127
    if key in PROMPTS:
        print(banner() if key == LUCY else banner().replace("LUCY CLAUDE", "LUCY CLAUDE · CONTROL", 1), flush=True)
        if not has_mcp():
            print("LucyTop tools unavailable: install mcp", flush=True)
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
    if len(sys.argv) != 3 or sys.argv[1] != "--launch" or sys.argv[2] not in PROMPTS:
        sys.exit(f"usage: panes.py --launch {'|'.join(PROMPTS)}")
    sys.exit(launch(sys.argv[2]))
