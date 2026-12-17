import asyncio

import pytest

import lucytop.llm.tools as tools
import lucytop.lucy.mcp as lucy_mcp
import lucytop.lucy.panes as lucy_panes
import lucytop.plane.actions as actions
import lucytop.plane.store as lucy_store

SECRET = "ghp_" + "a"*36
TODAY = ("snapshot", "inspect", "report", "layout", "brief", "summary", "changes", "events", "read_pane", "lazy_feed",
         "focus", "zoom", "dashboard_key", "dashboard_click", "restart_pane", "fix_layout", "runbook", "runbook_save",
         "propose", "drafts", "current")
WIDENED = ("decisions", "tasks", "task_run", "task_cancel", "providers", "preview")
CHAINS = ("chains", "chain_run", "chain_propose")   # plan 20 Task 12 (owner sees the security.json diff)
PLANS = ("plan_save", "plan_handoff", "plan_status", "plan_result")   # plan 36 Task 6 (owner sees the security.json diff)
MEMORY = ("recall", "mind", "facts", "remember", "pin", "forget", "note", "ideas")   # plan 29 Task 12 (owner-approved; security.json diff)
MODELS = ("models", "model_load", "model_unload")   # plan 34 Task 4 (23 §9.3: the owner approved the light model tools)
STACKS = ("stack_read", "stack_search", "stack_write", "stack_edit", "stack_link", "stack_archive")   # plan 42 T5 (read/light)
FOLDER = ("tool_list", "tool_run", "tool_draft")   # Beta 3 M1: folder tools; tool_run_heavy always asks


def test_allowed_lucy_exact():
    want = tuple("mcp__lucytop__"+n for n in TODAY+WIDENED+CHAINS+PLANS+MEMORY+MODELS+STACKS+FOLDER)
    assert tools.allowed("lucy") == want
    assert lucy_panes.ALLOWED == want


def test_allowed_exact_tuple_updated():
    """ALLOWED grows by exactly the owner-approved memory tools plus the read tool facts (design 32 §5, pre-allowed for
    lucy and luke); dismiss_ask is served but asks; recall is the one a task may be granted; the native profile and
    the task role never get note or remember."""
    before = tuple("mcp__lucytop__"+n for n in TODAY+WIDENED+CHAINS+PLANS)   # plan 36's plan tools came first in the merge
    assert lucy_panes.ALLOWED[:len(before)] == before
    assert lucy_panes.ALLOWED[len(before):] == tuple("mcp__lucytop__"+n for n in MEMORY+MODELS+STACKS+FOLDER)   # plan 34 adds MODELS, plan 42 STACKS
    assert "mcp__lucytop__dismiss_ask" not in lucy_panes.ALLOWED and tools.CATALOG["dismiss_ask"].grade == "heavy"
    grades = {n: tools.CATALOG[n].grade for n in MEMORY}
    assert grades == {"recall": "read", "mind": "read", "facts": "read", "remember": "light", "pin": "light",
                      "forget": "light", "note": "light", "ideas": "light"}
    for name in MEMORY+("dismiss_ask",):
        assert {"lucy", "luke"} <= tools.CATALOG[name].roles and "native" not in tools.CATALOG[name].roles
        assert ("task" in tools.CATALOG[name].roles) == (name == "recall"), name
        assert "mcp__lucytop__"+name in tools.allowed("luke") or name == "dismiss_ask"
    assert tools.check_grant(["recall"]) == []
    for name in ("note", "remember", "mind", "facts", "pin", "forget", "dismiss_ask"):
        assert tools.check_grant([name]), name
    assert tools.allowed("native") == tuple("mcp__lucytop__"+n for n in ("brief", "summary", "changes"))


def test_every_lucy_mcp_tool_in_catalog():
    for fn in lucy_mcp.TOOLS:
        assert "lucy" in tools.CATALOG[fn.__name__].roles, fn.__name__
    assert set(tools.GRADES) == {"read", "light", "heavy", "command"}
    assert all(t.grade in tools.GRADES and t.roles <= set(tools.ROLES) and t.purpose for t in tools.CATALOG.values())


def test_heavy_tools_not_preallowed():
    for name in ("dashboard_confirm", "lazy_request", "setting", "run_tests", "approve", "reject", "pause"):
        assert tools.CATALOG[name].grade == "heavy", name
    for role in tools.ROLES:
        held = tools.allowed(role)
        assert not [n for n in held if tools.CATALOG[n.removeprefix("mcp__lucytop__")].grade in ("heavy", "command")]
    for name in ("approve", "reject", "pause"):
        assert "mcp__lucytop__"+name not in lucy_panes.ALLOWED


def test_task_role_tools():
    for name in ("summary", "brief", "changes", "journal_slice", "events", "task_result", "decisions"):
        assert tools.CATALOG[name].grade == "read" and "task" in tools.CATALOG[name].roles, name
    assert tools.CATALOG["read_file"].grade == "heavy" and tools.CATALOG["run_command"].grade == "command"
    assert "task" not in tools.CATALOG["dashboard_key"].roles


def test_grant_only_read():
    assert tools.check_grant(["summary", "journal_slice"]) == []
    assert tools.check_grant(["read_file"])
    assert tools.check_grant(["nope"])
    assert tools.check_grant(["layout"])            # read, but not a task tool
    assert tools.check_grant(["summary"], role="nobody")


def test_command_never_granted():
    problems = tools.check_grant(["run_command"])
    assert problems and "never" in problems[0]
    for role in tools.ROLES:
        assert tools.check_grant(["run_command"], role=role)


def names(app):
    return {t.name for t in asyncio.run(app.list_tools())}


def test_task_profile_exposes_grant_only():
    assert names(lucy_mcp.build("task", grant=("summary",), run="r1")) == {"summary", "request_tool"}
    assert names(lucy_mcp.build("task", run="r1")) == {"request_tool"}
    with pytest.raises(ValueError):
        lucy_mcp.build("task", grant=("read_file",), run="r1")
    with pytest.raises(ValueError):
        lucy_mcp.build("task", grant=("summary",))
    assert lucy_mcp.parse_args(["--profile", "task", "--grant", "summary,events", "--run", "r1"]) == \
        ("task", ("summary", "events"), "r1")
    assert lucy_mcp.parse_args([]) == ("lucy", (), None)


def test_request_tool_creates_action():
    req = lucy_mcp.task_tools(("summary",), "r7")[-1]
    out = req(name="read_file", args={"path": "/etc/hosts", "k": SECRET}, why="need the hosts file")
    assert out.startswith("requested #") and out.endswith("this call will end and the run resumes when the owner decides")
    with lucy_store.connect() as db:
        a = actions.get(db, int(out.split("#")[1].split(";")[0]))
    assert (a.kind, a.risk, a.state, a.source) == ("tool", "spends", "proposed", "task:r7")
    assert a.payload["tool"] == "read_file" and a.payload["run"] == "r7" and a.payload["why"] == "need the hosts file"
    assert a.payload["args"]["path"] == "/etc/hosts" and SECRET not in str(a.payload)
    out = req(name="run_command", args={"cmd": "ls"}, why="list")
    with lucy_store.connect() as db:
        a = actions.get(db, int(out.split("#")[1].split(";")[0]))
    assert (a.kind, a.risk) == ("command", "spends")
    out = req(name="journal_slice", args={}, why="more context")
    with lucy_store.connect() as db:
        assert actions.get(db, int(out.split("#")[1].split(";")[0])).risk == "safe"


def test_request_tool_goes_through_tasks_ask(monkeypatch):
    import lucytop.plane.tasks as lucy_tasks
    seen = []
    real = lucy_tasks.ask
    monkeypatch.setattr(lucy_tasks, "ask", lambda *a: seen.append(a[1:]) or real(*a))
    with lucy_store.connect() as db:
        with db:
            db.execute("INSERT INTO tasks(id,name,state,created,input) VALUES('r9','log_summary','running',1,'{}')")
    req = lucy_mcp.task_tools((), "r9")[-1]
    first = req(name="read_file", args={"path": "/etc/hosts"}, why="hosts")
    again = req(name="read_file", args={"path": "/etc/hosts"}, why="hosts")
    assert first == again and len(seen) == 2 and seen[0][:3] == ("r9", "log_summary", "read_file")
    with lucy_store.connect() as db:
        (a,) = actions.listing(db)
    assert a.source == "task:log_summary" and a.payload["run"] == "r9"


def test_request_tool_unknown_refused():
    req = lucy_mcp.task_tools((), "r1")[-1]
    for name, args, why in (("nope", {}, "x"), ("dashboard_key", {}, "x"), ("setting", {}, "x"),
                            ("read_file", "notadict", "x"), ("read_file", {}, "")):
        assert req(name=name, args=args, why=why).startswith("Error:"), name
    with lucy_store.connect() as db:
        assert actions.listing(db) == []


def test_dispatch_masks_and_caps(monkeypatch, settings):
    big = "line " + SECRET + "\n" + "é"*50000
    monkeypatch.setitem(tools.CATALOG, "summary", tools.CATALOG["summary"]._replace(fn=lambda **kw: big))
    settings(tasks__tool_result_bytes=1000)
    out = tools.dispatch("summary", {})
    assert SECRET not in out and len(out.encode()) <= 1000
    out.encode().decode()
    assert tools.dispatch("nope", {}).startswith("Error:")
    assert tools.dispatch("run_command", {"cmd": "rm -rf /"}).startswith("Error:")
    monkeypatch.setitem(tools.CATALOG, "events", tools.CATALOG["events"]._replace(fn=lambda **kw: 1/0))
    assert tools.dispatch("events", {}).startswith("Error: ZeroDivisionError")


def test_task_result_tool():
    assert tools.dispatch("task_result", {"task": "log_summary"}).startswith("No stored result")
    with lucy_store.connect() as db:
        with db:
            db.execute("INSERT INTO task_results VALUES(?,?,?,?)", ("log_summary", "r1", 5.0,
                                                                     '{"overview": "quiet ' + SECRET + '"}'))
    out = tools.dispatch("task_result", {"task": "log_summary"})
    assert '"run": "r1"' in out and "quiet" in out and SECRET not in out


def cursors():
    with lucy_store.connect() as db:
        return {r[0]: r[1] for r in db.execute("SELECT client, last_change FROM cursors")}


def test_task_brief_never_moves_lucy_cursor(monkeypatch):
    import inspect
    monkeypatch.setattr(lucy_mcp, "_core_or_build", lambda: type("S", (), {"text": "core"})())
    lucy_mcp.brief("lucy")
    before = cursors()["lucy"]
    assert "client" not in inspect.signature(tools.CATALOG["brief"].fn).parameters
    assert "core" in tools.dispatch("brief", {})
    assert tools.dispatch("brief", {"client": "lucy"}).startswith("Error:")
    brief = next(fn for fn in lucy_mcp.task_tools(("brief",), "r1") if fn.__name__ == "brief")
    assert "client" not in inspect.signature(brief).parameters
    assert "core" in brief()
    after = cursors()
    assert after["lucy"] == before and "task" in after


def test_dispatch_refuses_tools_outside_role():
    for name in ("dashboard_key", "dashboard_confirm", "lazy_request", "setting", "layout", "approve"):
        assert tools.dispatch(name, {}).startswith("Error:"), name
        assert "not a task tool" in tools.dispatch(name, {}, role="task")
    assert tools.dispatch("summary", {}, role="nobody").startswith("Error:")


def test_ask_uses_catalog_roles_and_deletes(monkeypatch):
    import lucytop.plane.tasks as lucy_tasks
    with lucy_store.connect() as db:
        assert lucy_tasks.ask(db, "r1", "t", "setting", {}, "w") is None   # Lucy's tool: never a task's to ask for
        assert lucy_tasks.ask(db, "r1", "t", "nope", {}, "w") is None
        monkeypatch.setattr(tools, "DELETES", frozenset({"read_file"}))
        i = lucy_tasks.ask(db, "r1", "t", "read_file", {"path": "/x"}, "w")
        assert actions.get(db, i).risk == "deletes"
        assert actions.get(db, lucy_tasks.ask(db, "r1", "t", "run_command", {"cmd": "ls"}, "w")).kind == "command"
