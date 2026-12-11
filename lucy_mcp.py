#!/usr/bin/env python3
"""LucyTop MCP server (stdio): read-only tools. No tool runs caller-supplied commands."""
import re
import subprocess
import sys
from pathlib import Path

import lucy_config

LUCYTOP = Path(__file__).resolve().with_name("lucytop.py")
SECTIONS = ("all", "resources", "info", "docker", "access", "network", "storage", "apps")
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
    """Print a read-only status snapshot: all|resources|info|docker|access|network|storage|apps."""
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


DASHBOARD_PANES = ("Home", "Rail", "Logs")
DASHBOARD_KEYS = frozenset("1234567rVv[]asuxlHIZbq") | {"Space", "Up", "Down", "Left", "Right", "Enter", "Escape",
                                                          "PageUp", "PageDown", "Tab", "C-v"}
RESTART = {"Home": [sys.executable, str(LUCYTOP), "--overview", "--main-pane"],
           "Rail": [sys.executable, str(LUCYTOP), "--overview", "--main-pane", "--rail"],
           "Logs": [sys.executable, str(LUCYTOP), "--system-log-pane"]}


def dashboard_key(key, keys):
    """Send named keys (1-7 r V v [ ] a s u x l H I Z b q Space Up Down Left Right Enter Escape PageUp PageDown Tab C-v) to Home, Rail or Logs. Never literal text."""
    if key not in DASHBOARD_PANES:
        return "Error: pane must be one of " + ", ".join(DASHBOARD_PANES)
    if not isinstance(keys, (list, tuple)) or not 1 <= len(keys) <= 20 or not all(isinstance(k, str) and k in DASHBOARD_KEYS for k in keys):
        return "Error: keys must be 1-20 names from: " + " ".join(sorted(DASHBOARD_KEYS))
    try:
        pane = _pane(key)
        for k in keys:
            tmux("send-keys", "-t", pane, k)
    except (ValueError, LookupError, OSError, subprocess.SubprocessError) as exc:
        return f"Error: {exc}"
    return f"OK: sent {len(keys)} key(s) to {key}"


def restart_pane(key):
    """Respawn a dead Home, Rail or Logs pane with its dashboard command. Live panes are left alone."""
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


TOOLS = (snapshot, inspect, report, layout, read_pane, lazy_feed, focus, zoom, dashboard_key, restart_pane, run_tests)


def build():
    from mcp.server.fastmcp import FastMCP
    app = FastMCP("lucytop")
    for fn in TOOLS:
        app.tool()(fn)
    return app


if __name__ == "__main__":
    build().run()
