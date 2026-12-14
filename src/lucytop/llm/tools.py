"""The tool catalog: a security list in code. Every LucyTop MCP tool with its grade and the roles that hold it. Lucy's
ALLOWED (lucy/panes.py, a literal tuple) must equal allowed("lucy"); a task's grant is checked by check_grant; a granted or
approved catalog tool runs through dispatch, masked and capped. Changing this table is a code change the owner approves."""
import time
from typing import Callable, NamedTuple

import lucytop.core.config as lucy_config
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.store as lucy_store

GRADES = ("read", "light", "heavy", "command")
ROLES = ("lucy", "luke", "task", "native")
PREALLOWED = ("read", "light")
DELETES: frozenset[str] = frozenset()      # tools whose elevation is risk deletes; none yet
PREFIX = "mcp__lucytop__"


class Tool(NamedTuple):
    name: str
    purpose: str
    grade: str
    roles: frozenset
    fn: Callable


def _later(name, task):
    """The seam for a tool whose backend lands in a later plan 20 task: it says so and does nothing."""
    def fn(**kwargs) -> str:
        return f"Error: {name} is not available yet (plan 20 Task {task})"
    fn.__name__ = name
    return fn


def _task_brief() -> str:
    return lucy_mcp.brief("task")   # fixed: a task never moves Lucy's (or any other client's) brief cursor


_task_brief.__name__, _task_brief.__doc__ = "brief", lucy_mcp.brief.__doc__


def journal_slice(since: str = "1h", source: str = "") -> str:
    """Journal entries since a time (30m, 6h, 2d or ISO; default 1h), optionally one source, oldest first."""
    import lucytop.plane.journal as lucy_journal
    import lucytop.plane.readers as lucy_plane
    now = time.time()
    try:
        items = lucy_journal.timeline(lucy_plane.parse_since(str(since or "1h"), now), source=str(source).strip() or None)
    except ValueError as exc:
        return f"Error: {exc}"
    return "\n".join(lucy_journal.format_timeline(items, now)) or "No journal entries in that window."


def read_file(path: str) -> str:
    """One regular file's text (approved per call by the owner)."""
    from pathlib import Path
    p = Path(str(path)).expanduser()
    if not p.is_absolute() or not p.is_file():
        return "Error: path must be an absolute path to a regular file"
    try:
        with p.open("rb") as f:
            return f.read(_cap()+1).decode("utf-8", "replace")
    except OSError as exc:
        return f"Error: {exc}"


def run_command(cmd: str) -> str:
    """A shell command a model wrote: never run by LucyTop's background code; the owner gets it in Lazy."""
    return "Error: run_command never runs here; it is handed to the owner"


_L, _LT, _T, _N = frozenset({"lucy"}), frozenset({"lucy", "task"}), frozenset({"task"}), frozenset({"lucy", "task", "native"})
CATALOG: dict[str, Tool] = {t.name: t for t in (
    Tool("snapshot", "stored dashboard reading for a section", "read", _L, lucy_mcp.snapshot),
    Tool("inspect", "linked records for a port or pid", "read", _L, lucy_mcp.inspect),
    Tool("report", "a section's report", "read", _L, lucy_mcp.report),
    Tool("layout", "the panes and their titles", "read", _L, lucy_mcp.layout),
    Tool("brief", "core summary plus changes since the client's last brief", "read", _N, _task_brief),
    Tool("summary", "one summary section, or the list", "read", _N, lucy_mcp.summary),
    Tool("changes", "row changes from the store", "read", _N, lucy_mcp.changes),
    Tool("events", "events from the store's outbox", "read", _LT, lucy_mcp.events),
    Tool("read_pane", "the last lines of a pane", "read", _L, lucy_mcp.read_pane),
    Tool("lazy_feed", "the Lazy Terminal activity log", "read", _L, lucy_mcp.lazy_feed),
    Tool("focus", "focus a pane", "light", _L, lucy_mcp.focus),
    Tool("zoom", "zoom a pane", "light", _L, lucy_mcp.zoom),
    Tool("dashboard_key", "keys to a dashboard pane (confirmations refused)", "light", _L, lucy_mcp.dashboard_key),
    Tool("dashboard_click", "a click in a dashboard pane (confirmations refused)", "light", _L, lucy_mcp.dashboard_click),
    Tool("dashboard_confirm", "answer a dashboard y/n confirmation", "heavy", _L, lucy_mcp.dashboard_confirm),
    Tool("restart_pane", "restart a dashboard pane", "light", _L, lucy_mcp.restart_pane),
    Tool("fix_layout", "re-fit the layout", "light", _L, lucy_mcp.fix_layout),
    Tool("lazy_request", "hand Lazy Terminal a request", "heavy", _L, lucy_mcp.lazy_request),
    Tool("runbook", "read the operating book", "read", _L, lucy_mcp.runbook),
    Tool("runbook_save", "save a recipe in the operating book", "light", _L, lucy_mcp.runbook_save),
    Tool("propose", "write a draft for the owner", "light", _L, lucy_mcp.propose),
    Tool("drafts", "the open drafts", "read", _L, lucy_mcp.drafts),
    Tool("current", "a draft target's effective text", "read", _L, lucy_mcp.current),
    Tool("setting", "change one personal setting", "heavy", _L, lucy_mcp.setting),
    Tool("run_tests", "run the test suite", "heavy", _L, lucy_mcp.run_tests),
    Tool("decisions", "the actions waiting on the owner", "read", _LT, _later("decisions", 9)),
    Tool("tasks", "task definitions and recent runs", "read", _L, _later("tasks", 9)),
    Tool("task_run", "queue a task run", "light", _L, _later("task_run", 9)),
    Tool("task_cancel", "cancel a task run", "light", _L, _later("task_cancel", 9)),
    Tool("providers", "LLM providers: availability, caps, billing, canary", "read", _L, _later("providers", 9)),
    Tool("preview", "a context recipe's assembled payload", "read", _L, _later("preview", 9)),
    Tool("approve", "approve an action", "heavy", _L, _later("approve", 9)),
    Tool("reject", "reject an action", "heavy", _L, _later("reject", 9)),
    Tool("pause", "F12 pause on or off", "heavy", _L, _later("pause", 9)),
    Tool("journal_slice", "journal entries in a window", "read", _T, journal_slice),
    Tool("task_result", "a task's last stored result", "read", _T, _later("task_result", 6)),
    Tool("read_file", "one file's text", "heavy", _T, read_file),
    Tool("run_command", "a shell command a model wrote (handed to the owner)", "command", _T, run_command),
)}


def allowed(role) -> tuple[str, ...]:
    """The mcp__lucytop__<name> tools pre-allowed (no prompt) for a role: its read and light tools, in catalog order."""
    return tuple(PREFIX+t.name for t in CATALOG.values() if role in t.roles and t.grade in PREALLOWED)


def check_grant(names, role="task") -> list[str]:
    """Problems with a grant: only catalog read tools the role holds; command never."""
    problems = []
    for name in names:
        t = CATALOG.get(name)
        if t is None:
            problems.append(f"{name}: not in the tool catalog")
        elif t.grade == "command":
            problems.append(f"{name}: a command tool is never granted")
        elif role not in t.roles:
            problems.append(f"{name}: not a {role} tool")
        elif t.grade != "read":
            problems.append(f"{name}: grade {t.grade}; only read tools are granted, ask with request_tool")
    return problems


def _cap():
    try:
        return int(lucy_config.get("tasks.tool_result_bytes"))
    except KeyError:   # plan 20 Task 6 adds the tasks: block
        return 16384


def cap(text, limit=None) -> str:
    """Masked text cut to at most limit bytes (tasks.tool_result_bytes), on a character boundary, with a note."""
    limit = _cap() if limit is None else int(limit)
    raw = lucy_store.mask_text(str(text))[0].encode()
    if len(raw) <= limit:
        return raw.decode()
    note = f"\n… (cut at {limit} bytes)".encode()
    return raw[:max(0, limit-len(note))].decode("utf-8", "ignore")+note.decode()


def dispatch(name, args: dict, role="task") -> str:
    """Run one catalog tool the role holds (never a command), its result masked and capped."""
    t = CATALOG.get(name)
    if t is None:
        return f"Error: {name!r} is not in the tool catalog"
    if t.grade == "command":
        return run_command("")
    if role not in t.roles:
        return f"Error: {name} is not a {role} tool"
    try:
        out = t.fn(**dict(args or {}))
    except Exception as exc:
        out = f"Error: {type(exc).__name__}: {exc}"
    return cap(out)
