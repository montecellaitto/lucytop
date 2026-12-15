"""--claude-access on|off|status: opt-in read-only access to LucyTop's state for plain Claude Code sessions.

`on` registers the read-only MCP profile (`src/lucytop/lucy/mcp.py --profile native`: brief, summary, changes) as the user-scoped
server `lucytop-plane`, and adds one SessionStart hook that prints the core summary. LucyTop's hook is recognised by
its exact command (no extra keys: Claude Code validates settings.json). `off` removes only what `on` added.
The settings path is resolved from HOME at call time; every `claude` call is bounded by collector.call_timeout."""
import json
import os
import shlex
import shutil
import sys
import tempfile
from pathlib import Path

import lucytop.core.config as lucy_config

NAME = "lucytop-plane"
REPO = Path(__file__).resolve().parents[3]   # the checkout (src/lucytop/plane/access.py)
OLD_SERVER = REPO/"lucy_mcp.py"   # the pre-src path (its shim is gone): `status` reports it, `on` re-registers
NOT_FOUND = "Claude Code CLI not found; nothing changed"


def settings_path():
    return Path.home()/".claude"/"settings.json"


def hook_command(python=None):
    """python: the interpreter the hook runs (the installer passes a stable one, never a temporary environment)."""
    return shlex.join([python or sys.executable, str(REPO/"lucytop.py"), "--summary", "core", "--quiet"])


def server_argv(python=None):
    return [python or sys.executable, str(REPO/"src"/"lucytop"/"lucy"/"mcp.py"), "--profile", "native"]


def interpreters():
    """{"server": python, "hook": python} that LucyTop's registered entries run (None when absent); read only."""
    entry, hook = _server(), None
    try:
        data = _load()[0]
        hook = next((shlex.split(h["command"])[0] for g in data.get("hooks", {}).get("SessionStart", []) if isinstance(g, dict)
                     for h in (g.get("hooks") if isinstance(g.get("hooks"), list) else []) if _ours(h)), None)
    except (ValueError, IndexError):
        pass
    return {"server": entry.get("command") if entry else None, "hook": hook}


def _cli():
    return shutil.which("claude")


def _claude(cli, *args):
    """(ok, text) of a bounded `claude` call; a timeout is (False, '... timed out ...')."""
    import lucytop.plane.service as lucy_service
    try:
        got = lucy_service.timed_run([cli, *args], capture_output=True, text=True, errors="replace")
    except OSError as exc:
        return False, f"claude {' '.join(args[:2])} failed: {exc}"
    if getattr(got, "timed_out", False):
        return False, f"claude {' '.join(args[:2])} timed out; nothing more changed"
    return got.returncode == 0, ((got.stderr or "") + (got.stdout or "")).strip()


def _server():
    """Our user-scoped server entry from ~/.claude.json (read only), or None if absent or unreadable."""
    try:
        data = json.loads((Path.home()/".claude.json").read_text())
    except (OSError, ValueError):
        return None
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    entry = servers.get(NAME) if isinstance(servers, dict) else None
    return entry if isinstance(entry, dict) else ({} if entry is not None else None)


def _old_path(entry):
    """Our server registered at this checkout's pre-src path (the removed lucy_mcp.py shim)."""
    args = entry.get("args") if isinstance(entry.get("args"), list) else []
    return bool(args) and args[0] == str(OLD_SERVER)


def _registered():
    return _server() is not None


def _same_command(entry):
    args = entry.get("args") if isinstance(entry.get("args"), list) else []
    return args == server_argv()[1:]   # any interpreter: the script and its arguments name LucyTop's server


def _load():
    """(settings dict, existed) or raise ValueError naming the file when it cannot be used."""
    path = settings_path()
    try:
        text = path.read_text()
    except FileNotFoundError:
        return {}, False
    except OSError as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"{path} is not valid JSON ({exc}); left untouched") from exc
    hooks = data.get("hooks", {}) if isinstance(data, dict) else None
    if not isinstance(hooks, dict) or not isinstance(hooks.get("SessionStart", []), list):
        raise ValueError(f"{path} has an unexpected shape (hooks or SessionStart); left untouched")
    return data, True


def _ours(entry):
    if not (isinstance(entry, dict) and entry.get("type") == "command" and isinstance(entry.get("command"), str)):
        return False
    try:
        return shlex.split(entry["command"])[1:] == shlex.split(hook_command())[1:]   # recognised whatever python runs it
    except ValueError:
        return False


def _has_hook(data):
    return any(_ours(h) for g in data.get("hooks", {}).get("SessionStart", []) if isinstance(g, dict)
               for h in (g.get("hooks") if isinstance(g.get("hooks"), list) else []))


def _save(data, existed):
    """Back up once, then write atomically (temp file in the same folder, fsync, replace), keeping the file's mode."""
    target = _target()
    lucy_config.private_folder(target.parent)
    mode = target.stat().st_mode & 0o777 if existed else 0o600
    backup = target.with_name(target.name+".lucytop-bak")
    if existed and not backup.exists():
        shutil.copy2(target, backup)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(data, indent=2)+"\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _target():
    """The file to write: settings.json, or its symlink's target. A loop or unreadable link raises OSError."""
    path = settings_path()
    try:
        return path.resolve(strict=False) if path.is_symlink() else path
    except RuntimeError as exc:  # older Pythons report a symlink loop this way
        raise OSError(f"cannot resolve {path}: {exc}") from exc


def status():
    """{"cli", "server", "hook"}; reads files only, runs nothing and writes nothing."""
    try:
        hook = _has_hook(_load()[0])
    except ValueError:
        hook = False
    entry = _server()
    old = {"server_path": f"old ({OLD_SERVER}); run --claude-access on to move it"} if entry and _old_path(entry) else {}
    return {"cli": bool(_cli()), "server": entry is not None, "hook": hook, **old}


def on(python=None):
    """python: the interpreter the MCP server and the hook run (default: this one)."""
    cli = _cli()
    if not cli:
        return NOT_FOUND
    try:
        data, existed = _load()  # checked first: a bad settings file means nothing at all is changed
    except ValueError as exc:
        return f"Error: {exc}"
    try:
        _target()
    except OSError as exc:
        return f"Error: {exc}; nothing changed"
    entry = _server()
    moved = ""
    if entry and _old_path(entry):
        ok, text = _claude(cli, "mcp", "remove", "--scope", "user", NAME)
        if not ok:
            return f"Error: {text or 'claude mcp remove failed'}"
        entry, moved = None, " at its new path"
    if entry is not None:
        server = f"MCP server {NAME} already registered"
        if not _same_command(entry):
            server += " (run --claude-access off, then on, to re-register at this path)"
    else:
        ok, text = _claude(cli, "mcp", "add", "--scope", "user", NAME, "--", *server_argv(python))
        if not ok and "already exists" not in text:
            gone = f"; the old registration at {OLD_SERVER} was removed, run on again" if moved else ""
            return f"Error: {text or 'claude mcp add failed'}{gone}"
        server = f"MCP server {NAME} {'registered (user scope)' if ok else 'already registered'}{moved}"
    try:
        data, existed = _load()  # again: settings.json may have changed during the claude call
    except ValueError as exc:
        return f"Error: {server}, but {exc}"
    if _has_hook(data):
        return f"{server}; SessionStart hook already in {settings_path()}"
    data.setdefault("hooks", {}).setdefault("SessionStart", []).append(
        {"hooks": [{"type": "command", "command": hook_command(python)}]})
    try:
        _save(data, existed)
    except OSError as exc:
        return f"Error: {server}, but writing {settings_path()} failed: {exc}"
    return f"{server}; SessionStart hook added to {settings_path()}"


def off():
    cli = _cli()
    if not cli:
        return NOT_FOUND
    try:
        data, existed = _load()
    except ValueError as exc:
        return f"Error: {exc}"
    try:
        _target()
    except OSError as exc:
        return f"Error: {exc}; nothing changed"
    ok, text = _claude(cli, "mcp", "remove", "--scope", "user", NAME)
    if ok:
        server = f"MCP server {NAME} removed"
    elif "timed out" in text:
        return f"Error: {text}"
    elif "no " in text.lower() and "found" in text.lower():
        server = f"MCP server {NAME} was not registered"
    else:
        return f"Error: {text or 'claude mcp remove failed'}"
    try:
        data, existed = _load()  # again: settings.json may have changed during the claude call
    except ValueError as exc:
        return f"Error: {server}, but {exc}"
    if not _has_hook(data):
        return f"{server}; no LucyTop hook in {settings_path()}"
    hooks = data["hooks"]
    groups = []
    for group in hooks["SessionStart"]:
        inner = group.get("hooks") if isinstance(group, dict) else None
        if isinstance(inner, list) and any(_ours(h) for h in inner):
            inner = [h for h in inner if not _ours(h)]
            if not inner:
                continue  # empty only because of us
            group = {**group, "hooks": inner}
        groups.append(group)
    if groups:
        hooks["SessionStart"] = groups
    else:
        del hooks["SessionStart"]
        if not hooks:
            del data["hooks"]  # empty only because of us
    try:
        _save(data, existed)
    except OSError as exc:
        return f"Error: {server}, but writing {settings_path()} failed: {exc}"
    return f"{server}; SessionStart hook removed from {settings_path()}"


def run_cli(cmd, out=None):
    out = out or sys.stdout
    if cmd == "status":
        for key, value in status().items():
            print(f"{key}: {value}", file=out)
        return 0
    text = (on if cmd == "on" else off)()
    print(text, file=out)
    return 1 if text.startswith("Error") or text == NOT_FOUND else 0
