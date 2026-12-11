#!/usr/bin/env python3
"""LucyTop MCP server (stdio) for Lucy Claude. No tool runs caller-supplied commands; the one tool that
types text (lazy_request) only hands Lazy Terminal a request, and Lazy never runs a command without the user."""
import re
import subprocess
import sys
from pathlib import Path

import lucy_config

LUCYTOP = Path(__file__).resolve().with_name("lucytop.py")
SECTIONS = ("all", "resources", "info", "docker", "access", "network", "storage", "apps", "connections")
PANE_KEYS = ("Home", "T", "C", "B", "Rail", "Logs", "feed", "header")
MAX_LINES = lucy_config.get("limits.read_pane_lines")


def _t(name):
    return lucy_config.get(f"claude.lucytop.timeouts.{name}")


def _run(argv, timeout):
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"Error: {type(exc).__name__}: {exc}"
    return proc.stdout if proc.returncode == 0 else f"Error: exit {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:500]}"


class TmuxError(subprocess.SubprocessError):
    pass


def tmux(*args):
    proc = subprocess.run(["tmux", "-L", lucy_config.tmux_socket(), *args], capture_output=True, text=True,
                          errors="replace", timeout=_t("tmux"))
    if proc.returncode:
        raise TmuxError(f"tmux {args[0]} failed: {(proc.stderr or proc.stdout).strip()[:300] or proc.returncode}")
    return proc.stdout


def _count(lines, default):
    try:
        return max(1, min(int(lines), MAX_LINES))
    except (TypeError, ValueError):
        return default


def snapshot(section):
    """Print a read-only status snapshot: all|resources|info|docker|access|network|storage|apps|connections
    (connections: Wi-Fi, wired, VPN, Tailscale, telemetry, mic/camera/speaker, screen sharing, devices, outbound)."""
    if section not in SECTIONS:
        return f"Error: section must be one of {', '.join(SECTIONS)}"
    return _run([sys.executable, str(LUCYTOP), "--snapshot", section], _t("snapshot"))


def inspect(query):
    """Show linked records for port:N or pid:N."""
    if not isinstance(query, str) or not re.fullmatch(r"(port|pid):\d{1,7}", query):
        return "Error: query must look like port:5432 or pid:123"
    return _run([sys.executable, str(LUCYTOP), "--inspect", query], _t("inspect"))


def report(section):
    """Run one diagnostic report section by title (case-insensitive), e.g. 'Listening TCP ports'."""
    want = str(section).strip().lower()
    try:
        import lucytop
        for item in lucytop.SECTIONS:
            if item[0].lower() == want:
                return "\n".join(lucytop.section(item))
        return "Error: unknown section; choose one of " + ", ".join(t for t, _ in lucytop.SECTIONS)
    except Exception as exc:
        return f"Error: {type(exc).__name__}: {exc}"


def _pane(key):
    if key not in PANE_KEYS:
        raise ValueError("pane key must be one of " + ", ".join(PANE_KEYS))
    pane = tmux("show-options", "-qv", "-t", "main", f"@lucy_{key}").strip()
    if not pane:
        raise LookupError(f"pane {key} not found")
    return pane


def layout():
    """List the dashboard panes: key, tmux pane id and title."""
    rows = []
    for key in PANE_KEYS:
        try:
            pane = _pane(key)
            title = tmux("display-message", "-p", "-t", pane, "#{@lucy_title}").strip()
            rows.append(f"{key}: {pane} {title}".rstrip())
        except (LookupError, OSError, subprocess.SubprocessError):
            rows.append(f"{key}: (not open)")
    return "\n".join(rows)


def read_pane(key, lines=None):
    """Return the last N lines of a dashboard pane (Home,T,C,B,Rail,Logs,feed,header)."""
    try:
        n = _count(lines, lucy_config.get("claude.lucytop.tail_lines"))
        return tmux("capture-pane", "-p", "-J", "-t", _pane(key), "-S", f"-{n}")
    except (ValueError, LookupError, OSError, subprocess.SubprocessError) as exc:
        return f"Error: {exc}"


def lazy_feed(lines=50):
    """Return the last N lines of the Lazy Terminal activity log."""
    try:
        pane = _pane("B")
        folder = tmux("show-options", "-pqv", "-t", pane, "@lucy_session_dir").strip()
    except (ValueError, LookupError, OSError, subprocess.SubprocessError):
        return "Error: Lazy Terminal session not found"
    if not folder:
        return "Error: Lazy Terminal session not found"
    try:
        text = (Path(folder)/"activity.log").read_text(errors="replace")
    except OSError as exc:
        return f"Error: {exc}"
    return "\n".join(text.splitlines()[-_count(lines, 50):])


def _view(key, *cmds):
    try:
        pane = _pane(key)
        tmux("select-window", "-t", "main:LucyTop")
        for cmd in cmds:
            tmux(*cmd, "-t", pane)
    except (ValueError, LookupError, OSError, subprocess.SubprocessError) as exc:
        return f"Error: {exc}"
    return f"OK: {key}"


def focus(key):
    """Select a dashboard pane (Home,T,C,B,Rail,Logs,feed,header) so the user sees it focused."""
    return _view(key, ("select-pane",))


def zoom(key):
    """Select a dashboard pane and toggle tmux zoom on it."""
    return _view(key, ("select-pane",), ("resize-pane", "-Z"))


DASHBOARD_PANES = ("Home", "Rail", "Logs", "T")
DASHBOARD_KEYS = frozenset("1234567rVv[]asuxlHIZbqA") | {"Space", "Up", "Down", "Left", "Right", "Enter", "Escape",
                                                          "PageUp", "PageDown", "Tab", "C-v"}
RESTART = {"Home": [sys.executable, str(LUCYTOP), "--overview", "--main-pane"],
           "Rail": [sys.executable, str(LUCYTOP), "--overview", "--main-pane", "--rail"],
           "Logs": [sys.executable, str(LUCYTOP), "--system-log-pane"],
           "T": [sys.executable, str(LUCYTOP), "--connections-pane"]}


def dashboard_key(key, keys):
    """Send named keys (1-7 r V v [ ] a s u x l H I Z b q Space Up Down Left Right Enter Escape PageUp PageDown Tab C-v) to Home, Rail, Logs or T (Connections: a/A show all, Enter details). Never literal text."""
    if key not in DASHBOARD_PANES:
        return "Error: pane must be one of " + ", ".join(DASHBOARD_PANES)
    if not isinstance(keys, (list, tuple)) or not 1 <= len(keys) <= 20 or not all(isinstance(k, str) and k in DASHBOARD_KEYS for k in keys):
        return "Error: keys must be 1-20 names from: " + " ".join(sorted(DASHBOARD_KEYS))
    try:
        pane = _pane(key)
        # F3 was a shell in older layouts: only send keys once it is really the Connections viewer.
        if key == "T" and not tmux("display-message", "-p", "-t", pane, "#{@lucy_title}").startswith("Connections"):
            return "Error: F3 is not the Connections viewer yet; restart LucyTop to upgrade the layout"
        for k in keys:
            tmux("send-keys", "-t", pane, k)
    except (ValueError, LookupError, OSError, subprocess.SubprocessError) as exc:
        return f"Error: {exc}"
    return f"OK: sent {len(keys)} key(s) to {key}"


def restart_pane(key):
    """Respawn a dead Home, Rail, Logs or Connections (T) pane with its usual command. Live panes are left alone."""
    if key not in RESTART:
        return "Error: pane must be one of " + ", ".join(RESTART)
    try:
        pane = _pane(key)
        if tmux("display-message", "-p", "-t", pane, "#{pane_dead}").strip() != "1":
            return f"Error: {key} is still running; nothing restarted"
        tmux("respawn-pane", "-t", pane, *RESTART[key])
    except (ValueError, LookupError, OSError, subprocess.SubprocessError) as exc:
        return f"Error: {exc}"
    return f"OK: restarted {key}"


def _shell_idle(pane_pid):
    """True when the shell under a pane (Lazy runs zsh beneath a relay) is at its prompt:
    no program holds the terminal's foreground."""
    try:
        table = subprocess.run(["/bin/ps", "-A", "-o", "pid=,ppid=,pgid=,tpgid=,comm="], capture_output=True,
                               text=True, errors="replace", timeout=_t("tmux")).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    procs = {}
    for row in table.splitlines():
        parts = row.split(None, 4)
        if len(parts) == 5 and parts[0].isdigit():
            procs[parts[0]] = parts
    family, todo = set(), [str(pane_pid)]
    while todo:
        pid = todo.pop()
        family.add(pid)
        todo += [p for p, row in procs.items() if row[1] == pid and p not in family]
    shells = [procs[p] for p in family if p in procs and procs[p][4].rsplit("/", 1)[-1].lstrip("-") in ("zsh", "bash", "sh")]
    return bool(shells) and all(row[2] == row[3] for row in shells)


REQUEST = re.compile(r"[^\x00-\x1f\x7f]{1,500}")


def lazy_request(request, write_command=False):
    """Hand Lazy Terminal (F5) a request, as if the user typed '? request' (or '?? request' to draft a
    command). Lazy investigates with its read-only checks and answers or drafts; it never runs a drafted
    command until the user presses Enter on it. Refused while the user is typing in Lazy or Lazy is waiting
    for the user. Read the outcome with lazy_feed or read_pane('B')."""
    if not isinstance(request, str) or not REQUEST.fullmatch(request.strip()) or request.strip().startswith("?"):
        return "Error: request must be one line of plain text (1-500 characters, no leading ?)"
    try:
        pane = _pane("B")
        state = tmux("display-message", "-p", "-t", pane, "#{pane_pid} #{cursor_x} #{cursor_y}").split()
        if len(state) != 3 or not _shell_idle(state[0]):
            return "Error: Lazy Terminal is busy running a program; try again when it is back at its prompt"
        x, y = int(state[1]), int(state[2])
        line = tmux("capture-pane", "-p", "-t", pane, "-S", str(y), "-E", str(y)).rstrip("\n")
        before, after = line[:x].rstrip(), line[x:].strip()
        if "Review" in before or "Reply" in before:
            return "Error: Lazy is waiting for the user (a drafted command or a question); read_pane('B') and tell the user"
        if after or not before.endswith(("%", "#", "$")):
            return "Error: Lazy Terminal is working or the user is typing there; not interrupting. Try again shortly."
        tmux("send-keys", "-t", pane, "-l", ("?? " if write_command else "? ") + request.strip())
        tmux("send-keys", "-t", pane, "Enter")
    except (ValueError, LookupError, OSError, subprocess.SubprocessError) as exc:
        return f"Error: {exc}"
    return "OK: Lazy has the request; read lazy_feed for its plan, findings and answer"


def run_tests(pattern=""):
    """Run the LucyTop test suite (optionally -k pattern) and return the last 60 lines."""
    argv = [sys.executable, "-m", "pytest", "-q", "tests"]
    if pattern:
        if not isinstance(pattern, str) or len(pattern) > 100 or pattern.startswith("-") or not re.fullmatch(r"[\w .:\[\]-]+", pattern):
            return "Error: pattern must be a plain test-name expression"
        argv += ["-k", pattern]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=300, cwd=LUCYTOP.parent)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"Error: {type(exc).__name__}: {exc}"
    return "\n".join((proc.stdout + proc.stderr).splitlines()[-60:])


TOOLS = (snapshot, inspect, report, layout, read_pane, lazy_feed, focus, zoom, dashboard_key, restart_pane, lazy_request, run_tests)


def build():
    from mcp.server.fastmcp import FastMCP
    app = FastMCP("lucytop")
    for fn in TOOLS:
        app.tool()(fn)
    return app


if __name__ == "__main__":
    build().run()
