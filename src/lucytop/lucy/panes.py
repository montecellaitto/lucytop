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
import os
import shlex
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.storage.message as lucy_message

HERE = Path(__file__).resolve()
# Fixed in code: the MCP server name, its command and the tools Lucy Claude may use without a prompt (a literal list; a
# test holds it equal to llm/tools.py allowed("lucy")). approve, reject, pause and dismiss_ask always ask.
ALLOWED = tuple("mcp__lucytop__"+name for name in (
    "snapshot", "inspect", "report", "layout", "brief", "summary", "changes", "events", "read_pane", "lazy_feed",
    "focus", "zoom", "dashboard_key", "dashboard_click", "restart_pane", "fix_layout", "runbook", "runbook_save",
    "propose", "drafts", "current", "decisions", "tasks", "task_run", "task_cancel", "providers", "preview",
    "chains", "chain_run", "chain_propose", "plan_save", "plan_handoff", "plan_status", "plan_result", "recall", "mind", "facts", "remember", "pin", "forget", "note", "ideas",
    "models", "model_load", "model_unload", "stack_read", "stack_search", "stack_write", "stack_edit", "stack_link",
    "stack_archive", "tool_list", "tool_run", "tool_draft"))
# Luke's pre-allowed tools (the CC slot): a literal list too, held equal to llm/tools.py allowed("luke"), which the owner
# ruled is Lucy's list (design 28 §4.6). Luke has no native tool at all: LUKE_FLAGS below.
LUKE_ALLOWED = tuple("mcp__lucytop__"+name for name in (
    "snapshot", "inspect", "report", "layout", "brief", "summary", "changes", "events", "read_pane", "lazy_feed",
    "focus", "zoom", "dashboard_key", "dashboard_click", "restart_pane", "fix_layout", "runbook", "runbook_save",
    "propose", "drafts", "current", "decisions", "tasks", "task_run", "task_cancel", "providers", "preview",
    "chains", "chain_run", "chain_propose", "plan_save", "plan_handoff", "plan_status", "plan_result", "recall", "mind", "facts", "remember", "pin", "forget", "note", "ideas",
    "models", "model_load", "model_unload", "stack_read", "stack_search", "stack_write", "stack_edit", "stack_link",
    "stack_archive", "tool_list", "tool_run", "tool_draft"))
# Claude Code's native tools, refused by name as well (belt and braces over --tools ""): shell, files, web, agents.
NATIVE_TOOLS = ("Bash", "BashOutput", "KillShell", "Edit", "MultiEdit", "Write", "Read", "Glob", "Grep", "LS",
                "NotebookEdit", "NotebookRead", "WebFetch", "WebSearch", "Task", "Agent", "Skill", "SlashCommand")
# Luke's sandbox flags (design 23: "Luke holds no native tools at all"): no built-in tool, no MCP server but LucyTop's
# (the user's other servers could carry shell or file tools), every native name disallowed, and the default permission
# mode, so a bypass mode in the user's settings never skips the heavy tools' prompt.
LUKE_FLAGS = ("--strict-mcp-config", "--tools", "", "--disallowedTools", ",".join(NATIVE_TOOLS), "--permission-mode", "default")
# Shell calls a voice may never run unprompted (hotfix: voice shell), ask rules in each voice's --settings. Lucy keeps
# her native Bash and inherits the owner's ~/.claude mode and allow rules; an explicit ask rule prompts in every mode
# (bypassPermissions and auto included). Per https://code.claude.com/docs/en/permissions#compound-commands ask rules fire
# on any subcommand (&&, ||, ;, |, &, newlines, subshells, $(...)), past any leading env assignment and the wrappers
# timeout, time, nice, nohup, stdbuf, command, builtin, noglob (#wrappers); "X *" also matches bare "X"
# (#wildcard-patterns). So each program is anchored at the command's start, by name or by a path ending in it, never
# mid-word (lazygit, lazy-loader, ~/.tmux.conf and "grep tmux" stay unprompted). Python: any venv python, LucyTop as a
# module or import, and this interpreter's real path (PYTHON, resolved once at import). dangerouslyDisableSandbox is the
# documented ask rule for unsandboxed retries (settings-reference#sandbox-allowunsandboxedcommands, permissions#match-by-
# input-parameter). Rules can't see indirection (a script, sh -c, a renamed or copied binary): those stay the owner's call.
# osascript is not asked (hotfix 3, owner: "Lucy is a control plane, it must be able to interact with the computer").
PYTHON = os.path.realpath(sys.executable)
VOICE_SHELL_ASK = ("Bash(tmux *)", "Bash(/*/tmux *)", "Bash(/*/tmux)",
                   "Bash(lucytop *)", "Bash(/*/lucytop *)", "Bash(/*/lucytop)", "Bash(~/*/lucytop *)", "Bash(~/*/lucytop)",
                   "Bash(*lucytop.py*)",
                   "Bash(lazy *)", "Bash(/*/lazy *)", "Bash(/*/lazy)", "Bash(./lazy *)", "Bash(./lazy)",
                   "Bash(~/*/lazy *)", "Bash(~/*/lazy)",
                   "Bash(*venv/bin/python*)", "Bash(*import lucytop*)", "Bash(*-m lucytop*)", f"Bash(*{PYTHON}*)",
                   "Bash(dangerouslyDisableSandbox:true)")
# What a voice must never change unprompted: code and config that run outside the sandbox. The journal hook and the MCP
# server run this checkout with the owner's rights, and a new file anywhere in it (a json.py beside lucytop.py) could be
# imported, so the whole checkout is protected (its .claude, CLAUDE.md, .mcp.json and .git included), and in a linked
# worktree the main checkout too (its .claude/settings.local.json, the shared .git). Also the venv (sys.prefix), the data
# folder, and PROTECTED_HOME: the voices' own settings, hooks and MCP config (~/.claude/settings*.json, ~/.claude.json)
# and the lazy launcher link. Lucy's memory under ~/.claude/projects stays free. Strict adds STRICT_HOME: the rest of
# ~/.claude, the launcher folder, shell startup files, login agents, git config and ssh ("/" ends a folder; a "*" is a
# glob, which Edit rules (permissions#read-and-edit) and macOS sandbox paths (settings-reference#where-wildcards-work-in-
# sandbox-paths) both take). Real paths, computed at launch; a home path that is a link counts both ways.
PROTECTED_HOME = ("~/.claude/settings*.json", "~/.claude.json", "~/.local/bin/lazy")
STRICT_HOME = ("~/.claude/", "~/.local/bin/",
               "~/.zshenv", "~/.zshrc", "~/.zprofile", "~/.zlogin", "~/.bashrc", "~/.bash_profile", "~/.profile",
               "~/Library/LaunchAgents/", "~/.gitconfig", "~/.config/git/", "~/.ssh/")
# Lucy's shell sandbox, claude.lucy.sandbox (lucytop.yaml, owner only):
#   guard (the default; any unknown value): Lucy can use the computer. No unsandboxed retries, no start without a
#     working sandbox; writes everywhere (allowWrite / and ~) except denyWrite on the protected paths and tmux's socket
#     folder (a denyWrite entry wins over any allow: settings-reference#sandbox-filesystem-denywrite, sandbox-
#     environments "denyWrite takes precedence over allowWrite"); tmux's socket folder also denyRead; network open: no
#     allowedDomains and no strictAllowlist, so each new host goes to the permission mode (sandbox-reference#hosts-
#     outside-your-allowed-domains; the docs have no "every host" entry); every unix socket (allowAllUnixSockets: the
#     docs' allowUnixSockets is a list of socket paths with no "all but" form); localhost ports (allowLocalBinding). Seatbelt's denyRead does not stop a
#     connect() to a socket inside that folder: `tmux -L` fails (it can't read the folder) but `tmux -S <path>` connects,
#     so tmux stays behind the ask rules above, not the sandbox.
#   strict (hotfix 2): the same flags, no allowWrite, no unix-socket allow, tmux's folder denyRead and denyWrite, the
#     guard and strict paths denyWrite, network only to claude.lucy.sandbox_domains with strictAllowlist.
#   off: no sandbox block. No excludedCommands, ever (tests and security.json pin it).
SANDBOX_MODES = ("guard", "strict", "off")
SANDBOX_STRICT = {"enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False}
GUARD_WRITE = ("/", "~")


def sandbox_mode():
    """claude.lucy.sandbox as the launch reads it: strict or off when set so, else guard."""
    mode = lucy_config.get("claude.lucy.sandbox")
    return mode if mode in SANDBOX_MODES else "guard"


def tmux_socket_dir():
    """tmux's per-user socket folder, as tmux finds it at this launch: $TMUX_TMPDIR (else /tmp)/tmux-<uid>, real path."""
    return os.path.join(os.path.realpath(os.environ.get("TMUX_TMPDIR") or "/private/tmp"), f"tmux-{os.getuid()}")


def main_checkout(root):
    """A linked worktree's main checkout: its .git file names a git dir whose commondir is the shared .git (two reads)."""
    try:
        with open(os.path.join(root, ".git"), encoding="utf-8") as fh:
            line = fh.readline().strip()
        if line.startswith("gitdir:"):
            gitdir = os.path.realpath(os.path.join(root, line[7:].strip()))
            with open(os.path.join(gitdir, "commondir"), encoding="utf-8") as fh:
                return os.path.dirname(os.path.realpath(os.path.join(gitdir, fh.readline().strip())))
    except OSError:   # a plain .git folder (IsADirectoryError), no commondir, or unreadable: not a linked worktree
        pass
    return None


def protected_paths(mode=None):
    """[(real path, is_dir)] a voice may not change unprompted, computed at launch: the checkout first. Guard and off
    protect LucyTop and PROTECTED_HOME; strict adds STRICT_HOME."""
    mode = mode or sandbox_mode()
    root = os.path.realpath(lucy_config.ROOT)
    found = [(root, True), (main_checkout(root), True), (os.path.realpath(sys.prefix), True),
             (os.path.realpath(lucy_config.data_dir()), True)]
    for entry in PROTECTED_HOME + (STRICT_HOME if mode == "strict" else ()):
        path = os.path.expanduser(entry.rstrip("/"))
        found += [(path, entry.endswith("/")), (os.path.realpath(path), entry.endswith("/"))]
    out = {}
    for path, is_dir in found:
        if path:
            out.setdefault(path, is_dir)
    return list(out.items())


def edit_ask():
    """Edit ask rules for the protected paths: //abs per https://code.claude.com/docs/en/permissions#read-and-edit, where
    an Edit rule covers every built-in file-editing tool (Write, MultiEdit, NotebookEdit) and dir/** what is under it."""
    return [f"Edit(/{path}/**)" if is_dir else f"Edit(/{path})" for path, is_dir in protected_paths()]


def sandbox_settings():
    """Lucy's --settings sandbox block for claude.lucy.sandbox (guard, strict), or None for off. Sandbox paths are plain
    absolute or ~/; a folder covers what is under it (settings-reference#sandbox-path-prefixes)."""
    mode = sandbox_mode()
    if mode == "off":
        return None
    folder = tmux_socket_dir()
    from lucytop.plane.auth import path as auth_path
    private_auth = str(auth_path().parent.resolve())
    deny = [folder, *(p for p, _ in protected_paths(mode))]
    if mode == "guard":
        # https://code.claude.com/docs/en/settings-reference#sandbox-network-allowallunixsockets
        return {**SANDBOX_STRICT, "filesystem": {"allowWrite": list(GUARD_WRITE), "denyRead": [folder, private_auth], "denyWrite": deny},
                # localhost services too: https://code.claude.com/docs/en/settings-reference#sandbox-network-allowlocalbinding
                "network": {"allowAllUnixSockets": True, "allowLocalBinding": True}}
    domains = [d for d in (lucy_config.get("claude.lucy.sandbox_domains") or ()) if isinstance(d, str) and d]
    return {**SANDBOX_STRICT, "filesystem": {"denyRead": [folder, private_auth], "denyWrite": deny},
            # strictAllowlist: hosts off the list are refused, not left to the permission mode (bypass would connect)
            # https://code.claude.com/docs/en/settings-reference#sandbox-network-strictallowlist
            "network": {"allowedDomains": domains, "strictAllowlist": True}}


# A resume that fails this quickly means the saved Claude session is gone; start a new one.
RESUME_WINDOW = lucy_config.get("claude.resume_window")


def mcp_json(key):
    """The --mcp-config for one voice pane: the server learns its pane from LUCY_PANE (journal key and refs); Luke's (CC)
    serves the luke profile, only the catalog tools role luke holds."""
    args = [str(HERE.with_name("mcp.py")), *(("--profile", "luke") if key == CONTROL else ())]
    return json.dumps({"mcpServers": {"lucytop": {"command": sys.executable, "args": args, "env": {"LUCY_PANE": key}}}})


def persistent(key):
    return bool(lucy_config.get(f"panes.{key}.persistent"))


def has_mcp():
    try:
        import mcp.server.fastmcp  # noqa: F401   # what the server runs on: mcp 2.x has no such module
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
    lucy_config.private_folder(folder)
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


# The two voices: Lucy (F4, key C: acts) and Luke (F9, key CC, the old Lucy Claude · Control slot: plans and leads Lucy's work).
# Each has its own saved session id (SESSIONS: the slot name in claude_sessions.json), so the two conversations never
# mix; Luke's slot is new, so the old Lucy · Control conversation (saved under "CC") ends and is never resumed.
LUCY = "C"
CONTROL = "CC"
CONTROL_NAME = "Luke · plans"   # its name in Claude Code and its pane title (@lucy_title); plan 44 T4d renamed it
OLD_TITLES = ("Luke · advises",)   # Luke's earlier pane titles: restore_main retitles such a pane in place (nothing restarts)
PROMPTS = {LUCY: "lucytop_claude", CONTROL: "luke"}
SESSIONS = {LUCY: "C", CONTROL: "luke"}


def journal_hooks(key):
    """This launch's Claude Code hooks (in --settings, never ~/.claude): each prompt and reply goes to the journal, each
    native tool call (PostToolUse) to the actions table as already decided. -P (safe path): the hook runs unsandboxed
    with the owner's rights, so a file at the checkout's top can't shadow the stdlib; lucytop.py adds src/ itself."""
    hook = {"type": "command", "command": shlex.join([sys.executable, "-P", str(lucy_config.ROOT/"lucytop.py"), "--journal-hook", key]),
            "timeout": int(lucy_config.get("journal.hook_timeout"))}
    hooks = {event: [{"hooks": [dict(hook)]}] for event in ("UserPromptSubmit", "Stop", "PostToolUse", "SessionStart")}
    # plan 42 T8: before a heavy (or command) LucyTop tool and before every other tool (Claude Code's built-in ones, the
    # owner's other MCP servers), the pre: hook denies it in an initiative turn, so no permission prompt waits on an
    # absent owner and nothing outside LucyTop's gated tools runs; it denies too when it cannot tell (fail closed). The
    # MCP server's gate holds LucyTop's own tools to the level.
    pre = {**hook, "command": shlex.join([sys.executable, "-P", str(lucy_config.ROOT/"lucytop.py"), "--journal-hook", PRE+key])}
    hooks["PreToolUse"] = [{"matcher": matcher, "hooks": [dict(pre)]} for matcher in pre_matchers(key)]
    return hooks


PRE = "pre:"   # --journal-hook pre:<key>: the PreToolUse hook, whose answer on any failure or deadline is deny
OTHER_TOOLS = "^(?!mcp__lucytop__)"   # every tool name outside LucyTop's own server


def never_names(key):
    """This voice's catalog tools an initiative turn never uses (initiative.NEVER_GRADES)."""
    import lucytop.llm.tools as lucy_tools
    import lucytop.plane.initiative as lucy_initiative
    role = {"C": "lucy", "CC": "luke"}.get(key, key)
    return [t.name for t in lucy_tools.CATALOG.values() if t.grade in lucy_initiative.NEVER_GRADES and role in t.roles]


def pre_matchers(key):
    """The PreToolUse matchers: this voice's heavy and command LucyTop tools, and every tool outside LucyTop."""
    import re
    return ("^mcp__lucytop__(?:"+"|".join(re.escape(n) for n in never_names(key))+")$", OTHER_TOOLS)


def pre_tool(key, payload):
    """PreToolUse: the deny JSON for a heavy LucyTop tool or any tool outside LucyTop while the voice is in an
    initiative turn, "" in a turn the owner started (and for LucyTop's other tools: its server gates them). A payload
    without a tool name or a store that cannot be read denies (fail closed)."""
    import lucytop.plane.initiative as lucy_initiative
    import lucytop.plane.store as lucy_store
    name = payload.get("tool_name") if isinstance(payload, dict) else None
    if not isinstance(name, str) or not name:
        return _deny("no tool name: refused")
    lucytop = name.startswith("mcp__lucytop__")
    if lucytop and name[len("mcp__lucytop__"):] not in never_names(key):
        return ""
    try:
        db = lucy_store.open_db(create=False)
        try:
            on = lucy_initiative.in_turn({"C": "lucy", "CC": "luke"}[key], db)
        finally:
            db.close()
    except Exception:
        on = True
    if not on:
        return ""
    if lucytop:
        return _deny(f"{name[len('mcp__lucytop__'):]} needs the owner, who did not start this turn: propose it instead")
    return _deny(f"{name} is not used on your own initiative (only LucyTop's tools, at your level): propose it instead")


def _deny(reason):
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                              "permissionDecisionReason": reason}})


def hook_output(key, payload, deadline=None, received=None):
    """What the journal hook prints for Claude Code: on UserPromptSubmit and SessionStart (startup, resume, compact) only
    {"hookSpecificOutput": {"hookEventName", "additionalContext"}}, the voice's working memory from the librarian
    within knowledge.hook_wait (knowledge/mind/wake.py; one line when it does not answer), else nothing. It is printed
    before the journal write, so a busy store never delays it. received: see mind/wake.py hook_output."""
    import lucytop.knowledge.mind.wake as lucy_wake
    wait = float(lucy_config.get("knowledge.hook_wait"))
    if deadline is not None:
        wait = min(wait, deadline-time.monotonic())
    return lucy_wake.hook_output(key, payload, wait, received)


def _hook_input(stream):
    """The hook's JSON object from stdin (at most journal.hook_stdin_kb), or None."""
    most = int(lucy_config.get("journal.hook_stdin_kb"))*1024
    data = stream.read(most+1)
    if len(data) > most:
        return None
    payload = json.loads(data.decode("utf-8") if isinstance(data, bytes) else data)
    return payload if isinstance(payload, dict) else None


def _text(content):
    if isinstance(content, str):
        return content.strip() or None
    for block in reversed(content if isinstance(content, list) else []):
        if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str) and block["text"].strip():
            return block["text"].strip()
    return None


def _tail(path):
    """The lines of the last journal.transcript_tail_kb of a Claude Code transcript (a regular file, not a link, owned
    by this user; read-only), and whether the file was longer; None when refused."""
    import os
    import stat
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except (OSError, TypeError, ValueError):
        return None
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
        os.close(fd)
        return None
    with os.fdopen(fd, "rb") as f:
        most = int(lucy_config.get("journal.transcript_tail_kb"))*1024
        f.seek(max(0, st.st_size-most))
        lines = f.read(most).split(b"\n")
        if st.st_size > most:
            lines = lines[1:]   # the first line was cut
    return lines, st.st_size > most


def _prompt_entry(item):
    """True for a transcript entry that is the owner's prompt (a user message with text, not a tool result)."""
    message = item.get("message") if item.get("type") == "user" else None
    content = message.get("content") if isinstance(message, dict) else None
    return isinstance(content, str) or (isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "text" for b in content))


def turn_usage(path):
    """The token usage Claude Code recorded for the last turn (every assistant message after the last prompt, each
    message counted once) from the transcript's tail, read-only: {in, out, cache_read, partial} (in = input plus cache
    creation tokens; partial: the turn's prompt was not inside the tail read, so the counts are a lower bound), or None
    when the transcript is refused or holds no usage."""
    got = _tail(path)
    if got is None:
        return None
    lines, cut = got
    seen, total, found = set(), {"in": 0, "out": 0, "cache_read": 0}, False
    for line in reversed(lines):
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        if _prompt_entry(item):
            found = True
            break
        message = item.get("message") if item.get("type") == "assistant" else None
        usage = message.get("usage") if isinstance(message, dict) else None
        if not isinstance(usage, dict):
            continue
        ident = message.get("id") or item.get("requestId") or item.get("uuid")
        if ident in seen:
            continue
        seen.add(ident)
        num = lambda k: int(usage.get(k) or 0) if isinstance(usage.get(k) or 0, (int, float)) else 0
        total["in"] += num("input_tokens")+num("cache_creation_input_tokens")
        total["out"] += num("output_tokens")
        total["cache_read"] += num("cache_read_input_tokens")
    if not seen:
        return None
    return {**total, "partial": bool(cut and not found)}


def last_reply(path):
    """The last assistant text in a Claude Code transcript: a regular file (not a link) owned by this user, of which
    only the last journal.transcript_tail_kb is read. None when there is none or the file is refused."""
    got = _tail(path)
    if got is None:
        return None
    for line in reversed(got[0]):
        try:
            item = json.loads(line)
        except ValueError:
            continue
        message = item.get("message") if isinstance(item, dict) and item.get("type") == "assistant" else None
        text = _text(message.get("content")) if isinstance(message, dict) else None
        if text:
            return text
    return None


def _hook_entry(key, payload):
    """(kind, text, end) this hook event records, or None. Held to Lazy's catalog rule: text it would blank (SENSITIVE)
    is stored as OMIT, so a secret typed to Lucy is never journaled."""
    import lucytop.lazy.catalog as lazy_catalog
    held = lambda text: lazy_catalog.OMIT if lazy_catalog.SENSITIVE.search(text) else text
    event = payload.get("hook_event_name")
    if event == "UserPromptSubmit" and isinstance(payload.get("prompt"), str) and payload["prompt"].strip():
        return "request", held(payload["prompt"]), False
    if event == "Stop" and not payload.get("stop_hook_active"):
        return "reply", held(last_reply(payload.get("transcript_path")) or "(no reply text)"), True
    return None


def _native_call(key, payload):
    """(kind, title, payload, ok) for a native Claude Code tool call (PostToolUse), or None (a LucyTop MCP tool: its
    server journals it). Held to Lazy's catalog rule like the journal: input it would blank is stored as OMIT."""
    import lucytop.lazy.catalog as lazy_catalog
    import lucytop.plane.store as lucy_store
    name = payload.get("tool_name")
    if payload.get("hook_event_name") != "PostToolUse" or not isinstance(name, str) or not name or name.startswith("mcp__lucytop__"):
        return None
    given = payload.get("tool_input")
    text = given["command"] if isinstance(given, dict) and isinstance(given.get("command"), str) else \
        json.dumps(given, default=str, sort_keys=True)
    text = lucy_store.mask_text(" ".join(text.split()))[0]
    text = lazy_catalog.OMIT if lazy_catalog.SENSITIVE.search(text) else text
    response = payload.get("tool_response")
    ok = not (isinstance(response, dict) and (response.get("is_error") or response.get("error") or response.get("success") is False))
    session = payload.get("session_id")
    return ("command" if name == "Bash" else "tool", f"{name} {text[:80]}", {"tool": name, "pane": key,
            **({"session": session} if isinstance(session, str) else {})}, ok)


def _act(db, key, payload, call):
    """An act's outcome back into the voice's stream (plan 44 T4d, ToM 6): a failure always, a done one for the
    tools in mind.inner.act_tools; in its own savepoint (the action row stays whatever happens here)."""
    import lucytop.knowledge.monologue as lucy_monologue
    tool, ok = call[2]["tool"], call[3]
    if ok and tool not in (lucy_config.get("mind.inner.act_tools") or ()):
        return
    response = payload.get("tool_response")
    why = None
    if not ok and isinstance(response, dict):
        why = next((str(response[k]) for k in ("error", "stderr", "message") if response.get(k)), None)
    db.execute("SAVEPOINT act")
    try:
        lucy_monologue.act(lucy_monologue.PANES[key], tool, call[1][len(tool)+1:], ok, why, db=db)
        db.execute("RELEASE act")
        db.commit()
    except Exception:
        db.execute("ROLLBACK TO act")
        db.execute("RELEASE act")


def _native_bus(db, key, payload, call):
    """One of Claude Code's own tools, after it ran (PostToolUse is the only hook that sees it): its tool.call, then its
    tool.result by size alone, never the text (a file it read is not LucyTop's). Returns the call's id."""
    import lucytop.plane.store as lucy_store
    import lucytop.plane.turns as lucy_turns
    tool, src = call[2]["tool"], f"session:{lucy_turns.VOICE[key]}"
    ms = payload.get("duration_ms")
    with db:
        id = lucy_store.publish(db, "tool.call", src, lucy_turns.asked(tool, payload.get("tool_input") or {}), commit=False,
                                src=src, cause=lucy_turns.cause(db, key))
        lucy_store.publish(db, "tool.result", "tools", lucy_turns.gave(
            tool, call[3], ms if isinstance(ms, (int, float)) else None, payload.get("tool_response"), keep=False),
            commit=False, src=f"tools:{tool}", dst=src, cause=id)
    return id


def _hook_write(key, payload, deadline):
    import lucytop.plane.journal as lucy_journal
    import lucytop.plane.store as lucy_store
    call = _native_call(key, payload)
    if call is not None:
        import lucytop.plane.actions as lucy_actions
        db = lucy_store.open_db(create=False)
        try:
            db.execute(f"PRAGMA busy_timeout={max(1, int((deadline-time.monotonic())*1000))}")
            if time.monotonic() < deadline:
                with lucy_message.work(_native_bus(db, key, payload, call)):
                    lucy_actions.record_decided(db, call[0], call[1], "spends", "lucy", call[2], "lucy-prompt", call[3])
                    _act(db, key, payload, call)
        finally:
            db.close()
        return
    entry = _hook_entry(key, payload)
    if entry is None:
        return
    session = payload.get("session_id")
    refs = {"pane": key, **({"session": session} if isinstance(session, str) else {})}
    if entry[0] == "reply":   # the turn's tokens as Claude Code recorded them (--tokens; read-only, the same tail)
        try:
            usage = turn_usage(payload.get("transcript_path"))
        except Exception:
            usage = None
        if usage:
            refs["tokens"] = usage
    import lucytop.plane.turns as lucy_turns
    db = lucy_store.open_db(create=False)   # a hook never makes the data folder
    try:
        db.execute(f"PRAGMA busy_timeout={max(1, int((deadline-time.monotonic())*1000))}")
        since = time.time()
        begun = _turn_mark(key, payload, entry, db) == "begun"
        cause = lucy_turns.answered(db, key, None if entry[1] == "(no reply text)" else entry[1]) if entry[0] == "reply" else None
        if entry[0] == "request":
            lucy_turns.put(db, key)   # whatever came before: this prompt starts a turn of its own, of what is found out below
        with lucy_message.work(cause):
            _hook_heard(db, key, payload, entry, begun)
        if entry[0] == "request":
            _hook_turn(db, key, payload["prompt"], entry[1], since)
        lucy_journal.record_now(db, "lucy-claude", entry[0], entry[1], key=key, end=entry[2], refs=refs)
        if time.monotonic() < deadline:
            db.commit()
        else:
            db.rollback()
    finally:
        db.close()


def _hook_turn(db, key, prompt, held, since):
    """What this prompt's turn answers (plane/turns.py), when the group chat's part (chat.prompted) didn't say: a line
    LucyTop typed, else the owner's line that was held back as sensitive."""
    import lucytop.plane.chat as lucy_chat
    import lucytop.plane.turns as lucy_turns
    if held == lazy_omit():
        lucy_chat.marked(db, key, prompt)
    mark = lucy_chat.used(db, key, prompt, since)
    if mark is not None:
        lucy_turns.delivered(db, key, mark, held)
    elif held == lazy_omit():
        lucy_turns.unsure(db, key, "a line held back as sensitive was typed into a voice's pane")
    import lucytop.knowledge.mind.wake as lucy_wake
    with lucy_message.work(lucy_turns.cause(db, key), why="a voice's turn began"):
        lucy_wake.looked(db, lucy_turns.VOICE[key])


def _hook_heard(db, key, payload, entry, begun):
    """The reply in the voice's stream, and the group chat's part of either hook."""
    if entry[0] == "reply" and entry[1] not in (lazy_omit(), "(no reply text)"):
        import lucytop.knowledge.monologue as lucy_monologue
        db.execute("SAVEPOINT reply")
        try:   # the turn's reply joins that voice's stream, condensed (plan 44 T4d), inside the turn's episode
            voice = lucy_monologue.PANES[key]
            line, extra = lucy_monologue.inner(entry[1], lucy_monologue.surprised(db, voice))
            import lucytop.plane.chat as lucy_chat
            extra = {**(extra or {}), **lucy_chat.thread_refs(db, key)}   # the conversation it joins (doc 51 mechanism 7)
            lucy_monologue.note(voice, line, db=db, extra=extra)
            for said in lucy_monologue.proposals(entry[1]):   # a plan: or agree: line shows too (plan 44 T6)
                if said not in line:
                    lucy_monologue.note(voice, said, db=db, extra={"condensed": False, "expanded": "proposal"})
        except Exception:
            db.execute("ROLLBACK TO reply")
        db.execute("RELEASE reply")
    if entry[1] != lazy_omit() and not begun:   # a silent turn ("(no reply text)") is heard as silence
        _chat(db, key, entry, payload)   # an initiative turn's own prompt (MARK and its nonce) is LucyTop's, never the owner's


def _turn_mark(key, payload, entry, db):
    """Plan 42 T8, the initiative turn mark, in the hook's transaction (initiative.on_prompt/on_stop): only the prompt
    LucyTop typed (MARK and the mark's nonce) begins the turn; any other prompt is the owner's and drops a mark older
    than the typing window (a younger one stays: the turn stays gated); Stop drops a begun mark. A hook that cannot
    write leaves the mark in place (the stricter gate)."""
    import lucytop.plane.initiative as lucy_initiative
    voice = {"C": "lucy", "CC": "luke"}.get(key)
    if voice is None:
        return None
    if entry[0] == "request":
        return lucy_initiative.on_prompt(voice, db, payload["prompt"])
    lucy_initiative.on_stop(voice, db)
    return None


def _chat(db, key, entry, payload):
    """The group chat's part of a turn (plane/chat.py, plan 44 T4b), in its own savepoint: a prompt typed into the pane
    is the owner's door (a marked delivery is skipped), a reply joins the open owner thread (spent, relayed, agreed)."""
    import lucytop.plane.chat as lucy_chat
    db.execute("SAVEPOINT chat")
    try:
        if entry[0] == "request":
            lucy_chat.prompted(db, key, payload.get("prompt"), entry[1])
        else:
            lucy_chat.heard(db, key, "" if entry[1] == "(no reply text)" else entry[1])
            lucy_chat.voice_mark(db, key, entry[1])   # rule: yes / corrected: <words> on the owner line that woke it
        db.execute("RELEASE chat")
    except Exception:
        db.execute("ROLLBACK TO chat")
        db.execute("RELEASE chat")


def lazy_omit():
    import lucytop.lazy.catalog as lazy_catalog
    return lazy_catalog.OMIT


def _within(fn, deadline):
    """fn() on a daemon thread, waited for until deadline; its result, or None when it failed or is still running."""
    box = []
    def work():
        try:
            box.append(fn())
        except Exception:
            box.append(None)
    thread = threading.Thread(target=lucy_message.carried(work), daemon=True)
    thread.start()
    thread.join(max(0.0, deadline-time.monotonic()))
    return box[0] if box else None


def journal_hook(key, stdin=None, out=None, started=None, hard=False):
    """lucytop.py --journal-hook KEY: Claude Code's UserPromptSubmit/Stop/PostToolUse/SessionStart hook for a Lucy pane. Records the prompt
    (request) or the last reply (reply, ending the episode) as source lucy-claude, keyed by the pane, and a native tool
    call (PostToolUse) as an action already decided (actions.record_decided, by lucy-prompt). Prints only
    hook_output() (the working memory on UserPromptSubmit and SessionStart, plan 29 Task 11), always returns 0 and finishes within journal.hook_timeout - 1 seconds: a slow input
    or a busy store drops the entry. The bound counts from started (the process start, time.time()) when given;
    hard=True (the --journal-hook process) also arms a timer that exits 0 at the deadline, whatever is still running.
    Hook input and the transcript are data, never instructions. KEY pre:<key> is the PreToolUse hook: its answer on any
    failure, error or deadline is deny (see _pre_hook)."""
    pre = isinstance(key, str) and key.startswith(PRE)
    key = key[len(PRE):] if pre else key
    try:
        try:
            spent = min(max(0.0, time.time()-float(started)), 60.0) if started is not None else 0.0
        except (TypeError, ValueError):
            spent = 0.0
        left = float(lucy_config.get("journal.hook_timeout"))-1-spent
        if left <= 0:
            return _pre_answer(out, None, hard) if pre else 0
        deadline = time.monotonic()+left
        if hard:
            import os
            late = _deny("the initiative state could not be read in time: refused").encode() if pre else b""
            signal.signal(signal.SIGALRM, lambda *_: (sys.stdout.flush(), late and os.write(1, late), os._exit(0)))
            signal.setitimer(signal.ITIMER_REAL, max(0.01, deadline-time.monotonic()))
        if key not in PROMPTS:
            return _pre_answer(out, None, hard) if pre else 0   # pre:<a key no voice has>: deny (fail closed)
        stdin, out = stdin or sys.stdin.buffer, out or sys.stdout
        if pre:
            return _pre_answer(out, _pre_hook(key, stdin, deadline), hard)
        payload = _within(lambda: _hook_input(stdin), deadline)
        received = []
        text = _within(lambda: hook_output(key, payload, deadline, received), deadline) if payload is not None else ""
        if text:
            out.write(text)
            out.flush()
            import lucytop.knowledge.mind.wake as lucy_wake
            for voice, token in received:   # design 37 R7: only a context really printed becomes the next turn's base
                lucy_wake.write_token(voice, token)
        if payload is not None:
            _within(lambda: _hook_write(key, payload, deadline), deadline)
    except Exception:
        if pre:
            return _pre_answer(out, None, hard)
    return 0


def _pre_hook(key, stdin, deadline):
    """The PreToolUse hook's answer: pre_tool()'s, or None when the input, the store or the time failed."""
    try:
        payload = _within(lambda: _hook_input(stdin), deadline)
        return _within(lambda: pre_tool(key, payload), deadline) if payload is not None else None
    except Exception:
        return None


def _pre_answer(out, deny, hard):
    """Print the PreToolUse answer once (the deadline timer disarmed first): deny when there is none (fail closed)."""
    if hard:
        signal.setitimer(signal.ITIMER_REAL, 0)
    if deny is None:
        deny = _deny("the initiative state could not be read: refused")
    if deny:
        out = out or sys.stdout
        out.write(deny)
        out.flush()
    return 0


def branding(key=LUCY):
    """Claude Code options that mark this session as Lucy Claude (claude.lucy in lucytop.yaml); CC carries its own name."""
    lucy = lucy_config.get("claude.lucy")
    name = CONTROL_NAME if key == CONTROL else lucy["name"]
    mark = lambda text: text.replace(lucy["name"], name, 1)
    from lucytop.plane.auth import path as auth_path
    settings = {"companyAnnouncements": [lucy["control_announcement"] if key == CONTROL else lucy["announcement"]],
                "statusLine": {"type": "command", "command": "printf %s " + shlex.quote(mark(lucy["status_line"]))},
                # Luke has no Bash or Edit (LUKE_FLAGS); his copy is belt and braces, harmless without the tools.
                "permissions": {"ask": [*VOICE_SHELL_ASK, *edit_ask()], "deny":[f"Read(/{auth_path().parent.resolve()}/**)"]}}
    settings.setdefault("hooks", {}).update(journal_hooks(key))
    sandbox = sandbox_settings() if key != CONTROL else None   # Luke has no shell to sandbox
    if sandbox:
        settings["sandbox"] = sandbox
    return ["--name", name, "--settings", json.dumps(settings)]


def banner():
    """The startup banner printed above Claude Code's own welcome screen."""
    return lucy_config.get("claude.lucy.banner").replace("\\033", "\x1b")


def claude_args_for(key):
    if key not in PROMPTS:
        return []
    args = ["--mcp-config", mcp_json(key)] if has_mcp() else []
    if key == CONTROL:
        return [*args, *LUKE_FLAGS, *branding(key), "--append-system-prompt", system_prompt(key),
                "--allowedTools", ",".join(LUKE_ALLOWED)]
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
    Lucy Claude (F4) also gets the machine card; Luke (CC) gets the meta prompting method instead. The Laws of LucyTop
    (config/prompts/laws.md, owner-only) come first, above the prompt and the book."""
    if key == CONTROL:
        text = lucy_config.prompt(PROMPTS[key], runbook=runbook_text(), meta_prompter=lucy_config.prompt("meta_prompter"))
    else:
        text = lucy_config.prompt(PROMPTS[LUCY], runbook=runbook_text(), machine_card=machine_card())
    return lucy_config.prompt("laws")+"\n\n"+text


def claude_argv(key):
    if not lucy_config.claude_cli():
        return None
    return [sys.executable, str(HERE), "--launch", key]


def launch_argv(key):
    """The pane command of a voice: launch() whether or not Claude Code is installed (missing, it shows the card)."""
    return [sys.executable, str(HERE), "--launch", key]


def signed_in(home=None):
    """A best guess, with no network, that Claude Code can sign in: an API key or token in the environment, or its
    local account record (~/.claude.json oauthAccount, ~/.claude/.credentials.json)."""
    import os
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return True
    home = Path(home or Path.home())
    try:
        if json.loads((home/".claude.json").read_text(encoding="utf-8")).get("oauthAccount"):
            return True
    except (OSError, ValueError, AttributeError):
        pass
    return (home/".claude"/".credentials.json").exists()


def last_line(skip=()):
    """The last non-empty line on this pane's screen (what a failed claude printed), masked and cut; "" when unknown."""
    import os
    pane = os.environ.get("TMUX_PANE")
    if not pane:
        return ""
    try:
        got = subprocess.run(["tmux", "capture-pane", "-p", "-t", pane], capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    lines = [line.strip() for line in got.splitlines() if line.strip() and line.strip() not in skip]
    if not lines:
        return ""
    import lucytop.plane.store as lucy_store
    from lucytop.core.text import fit
    return fit(lucy_store.mask(lines[-1]), int(lucy_config.get("claude.card.last_chars")))


def card(key, cause, last=""):
    """The friendly card for a voice that is not running (cause: missing, signin, error, exited): its intro, what
    happened and what to do, as plain lines."""
    from string import Template
    words = lucy_config.get("claude.card")
    name = words["names"].get(key, key)
    say = lambda text: Template(str(text)).safe_substitute(name=name, last=last or "(no message)")
    out = ["", "  "+say(words["intro"].get(key, "")), "", "  "+say(words[cause])]
    if cause == "error":
        out.append("  "+say(words["error_hint"]))
    return out


def why_stopped(cli, code, last=""):
    """The card's cause for a voice run that ended: missing (no claude CLI found, or it could not be run), exited (it
    ended well), signin (what it printed last says it is signed out, llm.unavailable_when; or it printed nothing and
    no local sign-in is found), else error (its own last line is shown: a guess never overrides what it said)."""
    if not cli or code in (126, 127):
        return "missing"
    if code == 0:
        return "exited"
    import lucytop.llm.gateway as lucy_gateway
    if lucy_gateway._signed_out(last) or (not str(last or "").strip() and not signed_in()):
        return "signin"
    return "error"


def setup_hint(key):
    """The card's what-to-do line when Claude Code is missing or not signed in, else "" (Lazy's failed answers too)."""
    cause = "missing" if not lucy_config.claude_cli() else "" if signed_in() else "signin"
    return card(key, cause)[3].strip() if cause else ""


def _width():
    import shutil
    return max(20, shutil.get_terminal_size((80, 24)).columns)


def flowed(text, width=None):
    """B60: text for this pane wrapped at words (core/text.flow), never split mid-word; a line's leading SGR colour
    codes (the banner's) are kept on each of its wrapped lines."""
    import re
    from lucytop.core.text import flow
    width = width or _width()
    out = []
    for line in str(text).split("\n"):
        lead = re.match(r"((?:\x1b\[[0-9;]*m)*)", line).group(1)
        plain = re.sub(r"\x1b\[[0-9;]*m", "", line)
        indent = len(plain)-len(plain.lstrip(" "))
        if not plain.strip():
            out.append("")
            continue
        for part in flow(plain.strip(), width-1, lead=" "*indent):
            out.append(lead+part+("\x1b[0m" if lead else ""))
    return "\n".join(out)


def _ask(prompt):
    """B41: the card's input line; the typed text, or None with no terminal (EOF)."""
    try:
        return input(prompt)
    except (EOFError, OSError):
        return None
    except KeyboardInterrupt:
        return ""


def launch(key):
    """Run the voice; when it is missing, fails or ends, show its card (never tmux's "Pane is dead") and retry on Enter.
    B41: the card has an input line; a typed question is kept, never discarded by the retry: Enter on an empty line
    retries, and the kept question starts the voice's conversation once it runs."""
    kept = ""
    _note_stopped(key, False)   # a card left by a killed pane
    while True:
        cli = lucy_config.claude_cli()
        code, last = (127, "") if not cli else (_launch(key, cli, kept), "")
        if cli:
            last = last_line(set(banner().splitlines()))
        if code == 0:
            kept = ""   # the voice ran: the question was its first message
        cause = why_stopped(cli, code, last)
        words = lucy_config.get("claude.card")
        name = words["names"].get(key, key)
        shown = card(key, cause, last)
        said = lambda: "\n".join(shown+(["  "+str(words["kept"]).replace("$name", name).replace("$text", kept)] if kept else []))
        prompt = str(words["ask"]).replace("$name", name)
        print(flowed(said()), flush=True)

        def redraw(*_):   # a resize (an attach at another size): the card again, wrapped at words for the new width,
            print("\x1b[H\x1b[2J"+flowed(said()), flush=True)   # never tmux's reflow of the old lines mid-word
            print(prompt, end="", flush=True)
        try:
            before = signal.signal(signal.SIGWINCH, redraw)
        except (ValueError, OSError, AttributeError):   # not the main thread, or no SIGWINCH
            before = None
        _note_stopped(key, True)
        _mark_card(True)   # `?` and handoffs see the card, never type into it (plane/handoff.type_into)
        try:
            while True:
                typed = _ask(prompt)
                if typed is None:
                    return code
                if not typed.strip():
                    break   # Enter on an empty line: retry (the kept question goes with it)
                kept = " ".join(typed.split())
                print(flowed("  "+str(words["kept"]).replace("$name", name).replace("$text", kept)), flush=True)
        finally:
            _mark_card(False)
            _note_stopped(key, False)
            if before is not None:
                signal.signal(signal.SIGWINCH, before)
        print("\x1b[H\x1b[2J", end="", flush=True)   # a retry starts on a clean pane: no banner or card twice (B41)


CARD_OPTION = "@lucy_card"   # pane option set while a voice's pane shows its card


def _note_stopped(key, on):
    """The voice's card shows (on) or went: the store's mark the status line reads (handoff.stopped), refreshed at once.
    Best effort; never makes a store."""
    import lucytop.plane.handoff as lucy_handoff
    import lucytop.plane.statusline as lucy_statusline
    import lucytop.plane.store as lucy_store
    try:
        if not lucy_store.path().exists():
            return
        with lucy_store.connect() as db:
            if on == lucy_handoff.stopped(db, key):
                return
            lucy_store._set_meta(db, lucy_handoff.STOPPED+key, bool(on))
            lucy_statusline.refresh(db)
    except Exception:
        pass


def _mark_card(on):
    import os
    pane = os.environ.get("TMUX_PANE")
    if not pane:
        return
    try:
        subprocess.run(["tmux", "set-option", "-p", "-t", pane, *((CARD_OPTION, "1") if on else ("-u", CARD_OPTION))],
                       capture_output=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        pass


def _launch(key, cli, first=""):
    """Run Claude Code for key; first (B41): the owner's kept question, its first message (a leading space keeps it
    from reading as an option)."""
    if key in PROMPTS:
        print(flowed(banner() if key == LUCY else banner().replace("LUCY CLAUDE", "LUKE · ADVISES", 1)), flush=True)
        if not has_mcp():
            print("LucyTop tools unavailable: install mcp", flush=True)
    args = claude_args_for(key)
    lead = [(" "+first) if first.startswith("-") else first] if first else []
    import os
    env = {**os.environ, "LUCY_PANE": key}   # its hooks inherit it: the user-scope --summary core hook stays quiet here
    # Ctrl-C belongs to Claude; a Python handler (not SIG_IGN) resets to default in the child.
    old = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        if not persistent(key):
            return subprocess.call([cli, *lead, *args], env=env)
        slot = SESSIONS.get(key, key)
        saved = _saved().get(slot)
        if saved:
            start = time.monotonic()
            code = subprocess.call([cli, *lead, "--resume", saved, *args], env=env)
            if code == 0 or time.monotonic()-start >= RESUME_WINDOW:
                return code
        return subprocess.call([cli, *lead, "--session-id", session_id(slot, new=bool(saved)), *args], env=env)
    finally:
        signal.signal(signal.SIGINT, old)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--launch" or sys.argv[2] not in PROMPTS:
        sys.exit(f"usage: panes.py --launch {'|'.join(PROMPTS)}")
    sys.exit(launch(sys.argv[2]))
