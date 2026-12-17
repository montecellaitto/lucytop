"""The tool catalog: a security list in code. Every LucyTop MCP tool with its grade and the roles that hold it. Lucy's
ALLOWED (lucy/panes.py, a literal tuple) must equal allowed("lucy"); a task's grant is checked by check_grant; a granted or
approved catalog tool runs through dispatch, masked and capped. Changing this table is a code change the owner approves.
A lookup that misses it finds an approved folder tool (Beta 3 M1; plane/toolhost.py): those are never iterated, counted
or pre-allowed, so the table stays the whole security list."""
import time
from typing import Callable, NamedTuple

import lucytop.core.config as lucy_config
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.store as lucy_store

GRADES = ("read", "light", "heavy", "command")
ROLES = ("lucy", "luke", "task", "native")
PREALLOWED = ("read", "light")
DELETES: frozenset[str] = frozenset({"model_remove", "server_stop"})      # tools whose elevation is risk deletes
PREFIX = "mcp__lucytop__"


class Tool(NamedTuple):
    name: str
    purpose: str
    grade: str
    roles: frozenset
    fn: Callable


class Catalog(dict):
    """The table, whose lookups fall back to the owner's approved folder tools (plane/toolhost.py catalog)."""

    def __missing__(self, name):
        import lucytop.plane.toolhost as lucy_toolhost
        found = lucy_toolhost.catalog(name)
        if found is None:
            raise KeyError(name)
        return found

    def get(self, name, default=None):
        try:
            return self[name]
        except (KeyError, TypeError):   # TypeError: a name a model made up that isn't text
            return default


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


def task_result(task: str) -> str:
    """A task's newest stored result (task_results) as JSON: its run, when, and the validated body."""
    import json
    import lucytop.plane.tasks as lucy_tasks
    name = str(task or "").strip()
    with lucy_store.connect() as db:
        got = lucy_tasks.result(db, name)
    if got is None:
        return f"No stored result for task {name!r}."
    return json.dumps({"task": name, "run": got["run"], "at": got["at"], "body": got["body"]}, ensure_ascii=False)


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


def init_step(recipe: str = "", index: str = "", job: str = "", idle: bool = False, idle_wait_minutes: int = -1,
              batch: int = 0, wait: int = 0, narrate: str = "", statement: str = "") -> str:
    """Ask the librarian to run an initialization recipe (init.<name>), one indexer or one baseline job (plan 35 T14);
    unchanged sources are skipped. Inside the librarian a recipe's steps run with their pacing and narration; here the
    request is queued as init.run and the step's own pacing comes from the recipe it names."""
    import lucytop.knowledge.init as lucy_init
    name = recipe or index or job
    try:
        with lucy_store.connect() as db:
            got = lucy_init.request(db, name, "chain")
    except ValueError as exc:
        return f"Error: {exc}"
    return f"OK: asked the librarian to run {got}"


def run_command(cmd: str) -> str:
    """A shell command a model wrote: never run by LucyTop's background code; the owner gets it in Lazy."""
    return "Error: run_command never runs here; it is handed to the owner"


# Luke holds exactly Lucy's tools (owner, design 28 §4.6: the same pre-allowed list; heavy ones still ask, decided at the
# same lucy-prompt door). _LK is kept as a name for the chain tools that already held both.
_L, _LK, _LT, _T, _N = frozenset({"lucy", "luke"}), frozenset({"lucy", "luke"}), frozenset({"lucy", "luke", "task"}), frozenset({"task"}), frozenset({"lucy", "luke", "task", "native"})
_LKT = frozenset({"lucy", "luke", "task"})
CATALOG: dict[str, Tool] = Catalog({t.name: t for t in (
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
    Tool("decisions", "the actions waiting on the owner", "read", _LT, lucy_mcp.decisions),
    Tool("tasks", "task definitions and recent runs", "read", _L, lucy_mcp.tasks),
    Tool("task_run", "queue a task run", "light", _L, lucy_mcp.task_run),
    Tool("task_cancel", "cancel a task run", "light", _L, lucy_mcp.task_cancel),
    Tool("providers", "LLM providers: availability, caps, billing, canary", "read", _L, lucy_mcp.providers),
    Tool("preview", "a context recipe's assembled payload", "read", _L, lucy_mcp.preview),
    Tool("chains", "the approved shortcuts (tool chains) and their last runs", "read", _LK, lucy_mcp.chains),
    Tool("chain_run", "queue a run of an approved shortcut (step grades still apply)", "light", _LK, lucy_mcp.chain_run),
    Tool("chain_propose", "propose a tool chain as a shortcut decision (never runs it)", "light", _LK, lucy_mcp.chain_propose),
    Tool("plan_save", "save a plan document (never runs anything)", "light", _LK, lucy_mcp.plan_save),
    Tool("plan_handoff", "hand Lucy a brief and a plan (information, not approval)", "light", _LK, lucy_mcp.plan_handoff),
    Tool("plan_status", "plans and their step states", "read", _LK, lucy_mcp.plan_status),
    Tool("plan_result", "answer a handoff with a step's state", "light", _LK, lucy_mcp.plan_result),
    # plan 29 Task 12: memories are records (owner-approved Dec 13); recall is the one a task may be granted; dismiss_ask asks
    Tool("recall", "find what LucyTop knows, by meaning and keywords", "read", _LKT, lucy_mcp.recall),
    Tool("mind", "a voice's working set from the state of mind", "read", _LK, lucy_mcp.mind),
    Tool("facts", "statements matching a role pattern (tools, recipes, docs, mind, memories)", "read", _LK, lucy_mcp.facts),
    Tool("remember", "write a memory now (a record)", "light", _LK, lucy_mcp.remember),
    Tool("pin", "pin a memory so it never fades", "light", _LK, lucy_mcp.pin),
    Tool("forget", "archive a memory (never deleted)", "light", _LK, lucy_mcp.forget),
    Tool("note", "a line in the voice's own stream or a task's focus", "light", _LK, lucy_mcp.note),
    Tool("ideas", "hand in ideas of your own: new, revise, link, commit (never acts)", "light", _LK, lucy_mcp.ideas),
    Tool("dismiss_ask", "dismiss an open remember-this ask", "heavy", _LK, lucy_mcp.dismiss_ask),
    Tool("models", "model servers, their models, the GPU and free memory (stored readings)", "read", _LKT, lucy_mcp.models),
    Tool("model_load", "load a model (a Decision when memory would run short)", "light", _L, lucy_mcp.model_load),
    Tool("model_unload", "unload a model", "light", _L, lucy_mcp.model_unload),
    Tool("model_pull", "pull (download) a model: files a Decision", "heavy", _L, lucy_mcp.model_pull),
    Tool("model_remove", "remove a model: files a Decision", "heavy", _L, lucy_mcp.model_remove),
    Tool("server_start", "start a model server: a command handed to the owner in Lazy", "heavy", _L, lucy_mcp.server_start),
    Tool("server_stop", "stop a model server: a Decision (or a command handed to the owner)", "heavy", _L, lucy_mcp.server_stop),
    # B16: a voice only proposes a service start/stop/restart (a Decision); the owner's approval runs ui/services.py act()
    Tool("service_control", "start, stop or restart a launchd service: files a Decision (never runs it)", "heavy", _L, lucy_mcp.service_control),
    # plan 42 T5: the Stacks, for the voices only (no task role in v1); the author is the calling voice, never an argument
    Tool("stack_read", "a Stacks page as data (a page kept local: front matter only)", "read", _LK, lucy_mcp.stack_read),
    Tool("stack_search", "search the Stacks (recall kind stack, cloud boundary applied)", "read", _LK, lucy_mcp.stack_search),
    Tool("stack_write", "write a Stacks page as yourself (people/: a dated note only)", "light", _LK, lucy_mcp.stack_write),
    Tool("stack_edit", "change one passage of a Stacks page (cohere rules; never a body kept local)", "light", _LK, lucy_mcp.stack_edit),
    Tool("stack_link", "add a weak reference to a Stacks page", "light", _LK, lucy_mcp.stack_link),
    Tool("stack_archive", "put a Stacks page away (moved, never deleted)", "light", _LK, lucy_mcp.stack_archive),
    # Beta 3 M1: folder tools (plane/toolhost.py); tool_run refuses a heavy one, so a heavy one always asks the owner
    Tool("tool_list", "the owner's and LucyTop's folder tools you may run", "read", _LK, lucy_mcp.tool_list),
    Tool("tool_run", "run an approved read or light folder tool", "light", _LK, lucy_mcp.tool_run),
    Tool("tool_run_heavy", "run an approved folder tool that asks the owner every time", "heavy", _LK, lucy_mcp.tool_run_heavy),
    Tool("tool_draft", "file a new or changed folder tool as a Decision (nothing is written or run)", "light", _LK, lucy_mcp.tool_draft),
    Tool("approve", "approve an action", "heavy", _L, lucy_mcp.approve),
    Tool("reject", "reject an action", "heavy", _L, lucy_mcp.reject),
    Tool("pause", "F12 pause on or off", "heavy", _L, lucy_mcp.pause),
    Tool("journal_slice", "journal entries in a window", "read", _T, journal_slice),
    Tool("task_result", "a task's last stored result", "read", _T, task_result),
    Tool("read_file", "one file's text", "heavy", _T, read_file),
    # plan 35 T14: the initialization recipes' one step (config/data/init/*.yaml); light: a task chain asks first
    Tool("init_step", "ask the librarian to run an initialization recipe, indexer or baseline job", "light", _T, init_step),
    Tool("run_command", "a shell command a model wrote (handed to the owner)", "command", _T, run_command),
)})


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
    return int(lucy_config.get("tasks.tool_result_bytes"))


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
