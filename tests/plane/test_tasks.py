import json
import shutil
import time
from pathlib import Path

import pytest

import lucytop.core.config as lucy_config
import lucytop.llm.gateway as lucy_llm
import lucytop.plane.actions as actions
import lucytop.plane.bus as lucy_bus
import lucytop.plane.pause as pause
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as tasks

SECRET = "ghp_" + "a"*36
SUMMARY = {"overview": "all quiet", "entries": [{"kind": "event", "component": "x", "state": "INFO", "text": "ok",
                                                 "evidence": [1]}]}


def base(**more):
    d = {"prompt": "log_summary", "profile": "log_summary", "recipe": "log_summary", "trigger": {"event": "logs.batch"},
         "tools": [], "output": {"schema": "log_summary"}, "destination": "result",
         "budget": {"calls_per_day": 200, "in_bytes_per_day": 20000000}, "enabled": True}
    d.update(more)
    return d


class FakeCall:
    def __init__(self, result):
        self.result, self.cancelled = result, False

    def poll(self):
        return None if self.result is None else self.result

    def cancel(self):
        self.cancelled = True


class Gateway:
    """Scripted gateway: each start() pops the next answer (text, or a Result, or None for a call still running)."""
    def __init__(self, answers):
        self.answers, self.calls, self.handles = list(answers), [], []

    def __call__(self, d, run, prompt, payload):
        self.calls.append({"run": run, "payload": json.loads(payload), "profile": d["profile"], "prompt": prompt})
        a = self.answers.pop(0)
        if isinstance(a, (str, dict)):
            a = lucy_llm.Result(a if isinstance(a, str) else json.dumps(a), {"in_bytes": len(payload), "out_bytes": 10,
                                "truncated": False}, "claude", None, 5, "ok", "")
        h = FakeCall(a)
        self.handles.append(h)
        return h


class Tools:
    """A stand-in for llm/tools.py (Set C): catalog names, grades, a grant check and dispatch."""
    CATALOG = {"summary": "read", "read_file": "heavy", "run_command": "command", "shell_exec": "command"}

    def __init__(self):
        self.ran = []

    def check_grant(self, names, role="task"):
        return [f"{n}: not grantable" for n in names if self.CATALOG.get(n) != "read"]

    def dispatch(self, name, args):
        self.ran.append((name, args))
        return "contents token=" + SECRET


@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


@pytest.fixture
def setup(monkeypatch, tmp_path):
    """setup(defs, answers) -> (runner, gateway): definitions and a scripted gateway, a fake clock (runner.now)."""
    folder = tmp_path/"schemas"
    shutil.copytree(tasks.SCHEMAS, folder)
    (folder/"draft_text.json").write_text(json.dumps({"type": "object", "required": ["text", "why"], "properties": {
        "text": {"type": "string", "maxLength": 20000}, "why": {"type": "string", "maxLength": 300}}}))
    monkeypatch.setattr(tasks, "SCHEMAS", folder)
    tools = Tools()
    monkeypatch.setattr(tasks, "_tools", tools)

    def make(defs, answers=()):
        monkeypatch.setattr(tasks, "_raw", lambda: defs)
        gw = Gateway(answers)
        monkeypatch.setattr(tasks, "_start", gw)
        now = [time.time()]
        monkeypatch.setattr(actions, "_now", lambda: now[0])
        r = tasks.Runner("h", clock=lambda: now[0])
        r.now, r.tools = now, tools
        return r, gw
    return make


def step(r, db, n=1):
    for _ in range(n):
        events = lucy_bus.events_since(db, r.cursor, ["*"])
        if events:
            r.cursor = events[-1]["id"]
        r.step(db, events)


def state(db, run):
    return db.execute("SELECT state FROM tasks WHERE id=?", (run,)).fetchone()[0]


def test_definitions_report_invalid(setup, db):
    r, _ = setup({"ok": base(), "bad_profile": base(profile="nope"), "bad_trigger": base(trigger={"cron": "*"}),
                  "bad_grant": base(tools=["read_file"]), "timer": base(trigger={"every": 600}),
                  "off": base(enabled=False)})
    assert sorted(tasks.definitions()) == ["ok", "timer"]
    problems = tasks.problems()
    assert set(problems) == {"bad_profile", "bad_trigger", "bad_grant"} and "read_file" in problems["bad_grant"][0]


def test_shipped_definitions_valid():
    assert tasks.problems() == {}
    shipped = tasks._raw()   # the librarian's speaking tasks carry the laws' short header
    assert [n for n, d in shipped.items() if d.get("laws") == "laws_librarian"] == ["collector_digest", "mind_reflect", "mind_label"]
    assert json.loads((tasks.SCHEMAS/"log_summary.json").read_text())["type"] == "object"


def test_event_trigger_queues_and_coalesces(setup, db, settings):
    settings(tasks__log_summary__min_interval_seconds=0)   # the interval is tested on its own
    r, gw = setup({"log_summary": base()}, [None])
    lucy_store.publish(db, "logs.batch", "control", {"lines": []})
    lucy_store.publish(db, "logs.batch", "control", {"lines": []})
    step(r, db)
    assert [x["state"] for x in tasks.runs(db)] == ["running"] and len(gw.calls) == 1
    lucy_store.publish(db, "logs.batch", "control", {})
    lucy_store.publish(db, "logs.batch", "control", {})
    step(r, db)
    assert sorted(x["state"] for x in tasks.runs(db)) == ["queued", "running"]
    assert tasks.queue(db, "log_summary", "demand") is None


def test_log_summary_budget_lasts_the_day(setup, db):
    """Batches every 10 s for an hour make at most one run per tasks.log_summary.min_interval_seconds (300), an
    unchanged batch makes none, and the held batches run once the interval is over."""
    r, gw = setup({"log_summary": base()}, [SUMMARY]*40)
    assert lucy_config.get("tasks.log_summary.min_interval_seconds") == 300
    for i in range(360):
        lucy_store.publish(db, "logs.batch", "control", {"lines": [i]})
        step(r, db)
        r.now[0] += 10
    assert 10 <= len(tasks.runs(db, "log_summary")) <= 13
    for run in tasks.runs(db, "log_summary"):
        assert state(db, run["id"]) in ("done", "running", "queued")
    r.now[0] += 400
    step(r, db, 3)   # the held batches run once, then finish
    before = len(tasks.runs(db, "log_summary"))
    r.now[0] += 400
    lucy_store.publish(db, "logs.batch", "control", {"lines": [359]})   # an older batch than the last one: held or run...
    step(r, db)
    after = len(tasks.runs(db, "log_summary"))
    assert after <= before+1
    r.now[0] += 400
    lucy_store.publish(db, "logs.batch", "control", {"lines": [359]})   # ...but the same batch again changed nothing
    step(r, db, 2)
    assert len(tasks.runs(db, "log_summary")) == after


def test_event_task_not_queued_on_demand(setup, db):
    setup({"log_summary": base(), "b": base(trigger={"demand": "b"})})
    with pytest.raises(ValueError, match="runs on its logs.batch events"):
        tasks.queue_demand(db, "log_summary")
    assert tasks.runs(db) == []
    assert tasks.queue_demand(db, "b").startswith("b:")
    with pytest.raises(ValueError, match="no runnable task"):
        tasks.queue_demand(db, "nope")


def test_demand_runs_first(setup, db):
    r, gw = setup({"a": base(trigger={"event": "x.y"}), "b": base(trigger={"demand": "b"})}, [None, None])
    tasks.queue(db, "a", "event:x.y")
    tasks.queue(db, "b", "demand")
    step(r, db)
    assert gw.calls[0]["run"].startswith("b:") and len(gw.calls) == 1


def test_budget_skip_recorded_once_per_day(setup, db, settings):
    r, gw = setup({"t": base(trigger={"demand": "t"}, budget={"calls_per_day": 1, "in_bytes_per_day": 10**9})}, [SUMMARY])
    tasks.queue(db, "t", "demand")
    step(r, db)
    first = tasks.runs(db)[0]["id"]
    with db:
        db.execute("INSERT INTO llm_calls(at,role,provider,in_bytes,outcome,task) VALUES(?,?,?,?,?,?)",
                   (r.now[0], "task", "claude", 100, "ok", first))
    for _ in range(2):
        tasks.queue(db, "t", "demand")
        step(r, db)
    got = [(x["state"], x["error"]) for x in tasks.runs(db)]
    assert got.count(("skipped", "budget")) == 1 and len(gw.calls) == 1 and "queued" not in [g[0] for g in got]
    r.now[0] += 86400
    settings(tasks__daily_calls=1)   # the global cap is spent too (yesterday's call no longer counts per task)
    with db:
        db.execute("INSERT INTO llm_calls(at,role,provider,in_bytes,outcome,task) VALUES(?,?,?,?,?,?)",
                   (r.now[0], "task", "claude", 1, "ok", first))
    tasks.queue(db, "t", "demand")
    step(r, db)
    assert [x["state"] for x in tasks.runs(db)].count("skipped") == 2


def test_invalid_output_kept_not_stored(setup, db):
    r, _ = setup({"t": base(trigger={"demand": "t"})}, ["not json at all " + SECRET, {"overview": 3}])
    for _ in range(2):
        tasks.queue(db, "t", "demand")
        step(r, db, 2)
    runs = tasks.runs(db)
    assert [x["state"] for x in runs] == ["failed", "failed"] and tasks.result(db, "t") is None
    assert "ghp_" not in json.dumps(runs) and all(x["output"]["reason"] for x in runs)
    assert "rejected" in runs[0]["output"]


def test_result_destination_writes_task_results(setup, db):
    r, gw = setup({"t": base(trigger={"demand": "t"}, laws="laws_librarian"), "after": base(trigger={"after": "t"})},
                  [{**SUMMARY, "overview": "token " + SECRET}, SUMMARY])
    run = tasks.queue(db, "t", "demand")
    step(r, db, 2)
    got = tasks.result(db, "t")
    assert got["run"] == run and got["body"]["entries"] == SUMMARY["entries"] and "ghp_" not in got["body"]["overview"]
    assert state(db, run) == "done" and [x["name"] for x in tasks.runs(db) if x["name"] == "after"]
    laws = lucy_config.prompt("laws_librarian")+"\n\n"   # the laws' header first, only where the task names it
    assert gw.calls[0]["prompt"].startswith(laws) and not gw.calls[1]["prompt"].startswith(laws)
    topics = [r_[0] for r_ in db.execute("SELECT topic FROM events WHERE topic LIKE 'task.%' ORDER BY id")]
    assert topics[:2] == ["task.started", "task.finished"]
    assert db.execute("SELECT COUNT(*) FROM journal WHERE source='task'").fetchone()[0] >= 2


def test_draft_destination_creates_draft_and_action(setup, db):
    import lucytop.core.config as lucy_config
    import lucytop.lucy.drafts as lucy_drafts
    text = "DRAFT " + lucy_config.prompt_layers("lazy_agent")["base"]
    r, _ = setup({"t": base(trigger={"demand": "t"}, output={"schema": "draft_text"}, destination="draft",
                            draft={"kind": "prompt", "target": "lazy_agent"})}, [{"text": text, "why": "tighter"}])
    run = tasks.queue(db, "t", "demand")
    step(r, db, 2)
    (a,) = actions.listing(db)   # exactly one Decision for the draft: the one drafts.create opens
    d = lucy_drafts.load(a.payload["draft"])
    assert a.kind == "draft" and a.source == "task:t" and a.target_base == d.base_hash and d.text.startswith("DRAFT")
    assert a.payload["run"] == run
    assert state(db, run) == "done" and tasks.result(db, "t") is None


def need(tool="read_file", args=None):
    return {"need": {"tool": tool, "args": args or {"path": "/x"}, "why": "to look"}}


def test_elevation_approved_resumes_with_result(setup, db):
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [need(), SUMMARY])
    run = tasks.queue(db, "t", "demand")
    step(r, db, 2)
    assert state(db, run) == "waiting" and len(gw.calls) == 1
    a = actions.listing(db)[0]
    assert (a.kind, a.payload["tool"], a.payload["run"]) == ("tool", "read_file", run)
    step(r, db)
    assert len(gw.calls) == 1   # waits for the owner, holding no slot
    actions.approve(db, a.id, "control")
    step(r, db, 3)
    assert r.tools.ran == [("read_file", {"path": "/x"})] and actions.get(db, a.id).state == "done"
    messages = gw.calls[1]["payload"]["messages"]
    assert messages[-1]["role"] == "tool" and "contents" in messages[-1]["text"] and "ghp_" not in json.dumps(messages)
    got = tasks.runs(db)[0]
    assert got["state"] == "done" and got["input"]["calls"] == 2 and got["input"]["waiting_action"] is None


def test_owner_cancel_during_dispatch_sticks(setup, db, monkeypatch):
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [need(), SUMMARY])
    run = tasks.queue(db, "t", "demand")
    step(r, db, 2)
    a = actions.listing(db)[0]
    actions.approve(db, a.id, "control")
    monkeypatch.setattr(r.tools, "dispatch", lambda name, args: tasks.cancel(db, run) and "contents")   # the owner cancels mid-tool
    step(r, db, 4)
    got = tasks.runs(db)[0]
    assert got["state"] == "cancelled" and got["error"] == "cancelled by owner" and len(gw.calls) == 1
    assert actions.get(db, a.id).state == "done"
    assert db.execute("SELECT COUNT(*) FROM events WHERE topic='task.finished'").fetchone()[0] == 1   # ended once


def test_request_tool_action_makes_the_run_wait(setup, db):
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [None, SUMMARY])
    run = tasks.queue(db, "t", "demand")
    step(r, db)
    aid = actions.propose(db, "tool", "read_file /x", "spends", f"task:t", {"tool": "read_file", "args": {"path": "/x"},
                                                                             "why": "w", "run": run})
    gw.handles[0].result = lucy_llm.Result("requested", {"in_bytes": 1, "out_bytes": 1, "truncated": False}, "claude",
                                           None, 1, "ok", "")
    step(r, db)
    assert state(db, run) == "waiting" and tasks.runs(db)[0]["input"]["waiting_action"] == aid
    actions.reject(db, aid, "control")
    step(r, db, 3)
    assert gw.calls[1]["payload"]["messages"][-1]["text"] == "not approved" and state(db, run) == "done"


def test_elevation_expires_and_run_finishes(setup, db, settings):
    settings(actions__ttl_seconds=3600)
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [need(), SUMMARY])
    run = tasks.queue(db, "t", "demand")
    step(r, db, 2)
    aid = actions.listing(db)[0].id
    r.now[0] += 3601
    step(r, db, 3)
    assert actions.get(db, aid).state == "expired" and r.tools.ran == []
    assert gw.calls[1]["payload"]["messages"][-1]["text"] == "not approved in time" and state(db, run) == "done"
    assert len(gw.calls) == 2


def test_command_request_handed_to_owner(setup, db):
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [need("run_command", {"cmd": "ls"}), SUMMARY])
    run = tasks.queue(db, "t", "demand")
    step(r, db, 3)
    a = actions.listing(db)[0]
    assert a.kind == "command" and a.state == "proposed" and r.tools.ran == []
    assert gw.calls[1]["payload"]["messages"][-1]["text"] == "handed to the owner" and state(db, run) == "done"


@pytest.mark.parametrize("ending", ["unknown", "done", "failed", "running"])
def test_waiting_run_resumes_after_a_crash_mid_action(setup, db, ending):
    """The runner died between start, finish and resume: the run resumes once with the outcome, never waits forever."""
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [need(), SUMMARY])
    run = tasks.queue(db, "t", "demand")
    step(r, db, 2)
    aid = actions.listing(db)[0].id
    actions.approve(db, aid, "control")
    actions.start(db, aid)
    if ending in ("done", "failed"):
        actions.finish(db, aid, ending == "done", note="boom" if ending == "failed" else "")
    if ending == "unknown":
        r.recover(db)   # a new runner: running -> unknown
    step(r, db, 3)
    said = gw.calls[1]["payload"]["messages"][-1]["text"]
    assert said == {"unknown": "outcome unknown (interrupted)", "running": "outcome unknown (interrupted)",
                    "done": "approved and run, but its result was lost (interrupted)", "failed": "failed: boom"}[ending]
    assert state(db, run) == "done" and r.tools.ran == []


def test_decision_before_the_call_returns_still_drives_the_run(setup, db):
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [None, SUMMARY])
    run = tasks.queue(db, "t", "demand")
    step(r, db)
    ask = lambda path: actions.propose(db, "tool", f"read_file {path}", "spends", "task:t",
                                      {"tool": "read_file", "args": {"path": path}, "why": "w", "run": run})
    first, second = ask("/a"), ask("/b")
    actions.approve(db, first, "control")   # decided while the call still runs
    actions.reject(db, second, "control")
    gw.handles[0].result = lucy_llm.Result("requested", {"in_bytes": 1, "out_bytes": 1, "truncated": False}, "claude",
                                           None, 1, "ok", "")
    step(r, db, 4)
    assert r.tools.ran == [("read_file", {"path": "/a"})] and actions.get(db, first).state == "done"
    texts = [m["text"] for m in gw.calls[1]["payload"]["messages"] if m["role"] == "tool"]
    assert "contents" in texts[0] and texts[1] == "not approved" and state(db, run) == "done"


def test_a_repeated_request_reuses_its_action(setup, db):
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [need(), need(), SUMMARY])
    run = tasks.queue(db, "t", "demand")
    step(r, db, 2)
    (a,) = actions.listing(db)
    actions.reject(db, a.id, "control")
    step(r, db, 5)
    assert [x.id for x in actions.listing(db, states=None)] == [a.id]
    assert [m["text"] for m in gw.calls[2]["payload"]["messages"] if m["role"] == "tool"] == ["not approved"]*2
    assert state(db, run) == "done"


def test_command_rule_is_by_grade(setup, db):
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [need("shell_exec", {"cmd": "rm -rf /"}), None, None])
    run = tasks.queue(db, "t", "demand")
    step(r, db, 3)
    a = actions.listing(db)[0]
    assert (a.kind, a.state) == ("command", "proposed") and r.tools.ran == []
    assert gw.calls[1]["payload"]["messages"][-1]["text"] == "handed to the owner"
    # an approved tool row naming a command-grade tool is never dispatched by the runner
    run2 = tasks.queue(db, "t", "demand")
    with db:
        db.execute("UPDATE tasks SET state='done' WHERE id=?", (run,))
    aid = actions.propose(db, "tool", "x", "spends", "task:t", {"tool": "shell_exec", "args": {"cmd": "ls"}, "run": run2})
    actions.approve(db, aid, "control")
    body = tasks.runs(db)[0]["input"]
    body["waiting_action"] = aid
    with db:
        db.execute("UPDATE tasks SET state='waiting', input=? WHERE id=?", (json.dumps(body), run2))
    step(r, db)
    assert r.tools.ran == [] and actions.get(db, aid).state == "failed"
    assert tasks.runs(db)[0]["input"]["messages"][-1]["text"] == "not run: commands are handed to the owner"


def test_pause_cancels_inflight_task(setup, db):
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [None])
    run = tasks.queue(db, "t", "demand")
    step(r, db)
    pause.on(db, "control")
    step(r, db)
    got = tasks.runs(db)[0]
    assert gw.handles[0].cancelled and (got["state"], got["error"]) == ("cancelled", "paused")
    tasks.queue(db, "t", "demand")
    step(r, db)
    assert len(gw.calls) == 1   # no new run starts while paused


def test_pause_holds_approved_actions(setup, db):
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [need(), SUMMARY])
    run = tasks.queue(db, "t", "demand")
    step(r, db, 2)
    aid = actions.listing(db)[0].id
    actions.approve(db, aid, "control")
    pause.on(db, "control")
    step(r, db, 3)
    assert actions.get(db, aid).state == "approved" and r.tools.ran == [] and state(db, run) == "waiting"
    pause.off(db, "control")
    step(r, db, 3)
    assert r.tools.ran == [("read_file", {"path": "/x"})] and actions.get(db, aid).state == "done"
    step(r, db, 2)
    assert len(r.tools.ran) == 1 and state(db, run) == "done"


def test_reconcile_running_to_unknown(setup, db):
    r, _ = setup({"t": base(trigger={"demand": "t"})})
    aid = actions.propose(db, "tool", "x", "safe", "task:t", {})
    actions.approve(db, aid, "control")
    actions.start(db, aid)
    run = tasks.queue(db, "t", "demand")
    with db:
        db.execute("UPDATE tasks SET state='running' WHERE id=?", (run,))
    r.recover(db)
    assert actions.get(db, aid).state == "unknown" and state(db, run) == "failed"


def test_cancel_queued_and_running(setup, db):
    r, gw = setup({"t": base(trigger={"demand": "t"})}, [None])
    run = tasks.queue(db, "t", "demand")
    step(r, db)
    assert tasks.cancel(db, run) is True and tasks.cancel(db, run) is False
    step(r, db)
    assert gw.handles[0].cancelled and state(db, run) == "cancelled"


def test_retention_and_eviction_keep_newest_result(db, settings):
    settings(tasks__result_days=1, tasks__run_days=1)
    old = time.time()-3*86400
    with db:
        for i, at in enumerate((old, old+1, time.time())):
            db.execute("INSERT INTO task_results VALUES('a',?,?,'{}')", (f"a:{i}", at))
        db.execute("INSERT INTO task_results VALUES('b','b:0',?,'{}')", (old,))
        db.execute("INSERT INTO tasks(id,name,state,created) VALUES('x','a','done',?)", (old,))
        db.execute("INSERT INTO tasks(id,name,state,created) VALUES('y','a','queued',?)", (old,))
    got = lucy_store.prune(db, time.time())
    assert got["task_results"] == 2 and got["tasks"] == 1
    assert sorted(r[0] for r in db.execute("SELECT run FROM task_results")) == ["a:2", "b:0"]
    assert [r[0] for r in db.execute("SELECT id FROM tasks")] == ["y"]


def test_log_summary_not_starved_by_file_summaries(setup, db):
    """Priority (plan 29 Task 6): a low task queued first never makes a high one wait; demand still goes first."""
    r, gw = setup({"file_summary": base(trigger={"event": "knowledge.summary_wanted"}, priority="low"),
                   "log_summary": base(priority="high"), "d": base(trigger={"demand": "d"}, priority="low")},
                  [None, None, None])
    lucy_store.publish(db, "knowledge.summary_wanted", "librarian", {"path": "/x", "text": "t"})
    lucy_store.publish(db, "logs.batch", "control", {"lines": []})
    step(r, db)
    assert [c["run"].split(":")[0] for c in gw.calls] == ["log_summary"]   # the older, low run waits its turn
    done = tasks.runs(db, "log_summary")[0]["id"]
    db.execute("UPDATE tasks SET state='done' WHERE id=?", (done,))
    r.inflight.clear()
    tasks.queue(db, "log_summary", "event:logs.batch")
    tasks.queue(db, "d", "demand")
    step(r, db)
    assert [c["run"].split(":")[0] for c in gw.calls] == ["log_summary", "d"]


def test_unknown_priority_reported(setup, db):
    setup({"a": base(priority="urgent"), "b": base(priority="low")})
    assert sorted(tasks.definitions()) == ["b"] and "priority" in tasks.problems()["a"][0]


def test_unavailable_provider_backs_off_then_resumes(setup, db, settings, monkeypatch):
    """B48 root cause: a provider that cannot answer (not signed in) made every background run fail at once, and the
    failure itself re-triggered reflection: ~6 calls in 2 minutes. Now the run waits queued, doubling, and resumes."""
    import lucytop.llm.offline as lucy_offline
    import lucytop.plane.statusline as lucy_statusline
    import lucytop.ui.control as control
    assert lucy_llm._signed_out("AI is not signed in on this test machine") and not lucy_llm._signed_out("exit 1")
    settings(llm__unavailable_backoff_seconds=60, llm__unavailable_backoff_max_seconds=1800)
    down = lucy_llm.Result("", {"in_bytes": 1, "out_bytes": 0, "truncated": False}, "claude", None, 5, "unavailable",
                           "AI is not signed in")
    r, gw = setup({"refl": base(trigger={"demand": "refl"})}, [down, down, SUMMARY])
    run = tasks.queue(db, "refl", "dream")   # a background trigger, as dreaming queues mind_reflect
    step(r, db, 4)
    assert state(db, run) == "queued" and len(gw.calls) == 1 and tasks.queue(db, "refl", "dream") is None
    views = lambda: (lucy_statusline.line(db), control.role_state([], lucy_offline.state(db, now=r.now[0]), now=r.now[0]))
    line, said = views()   # the views say so: "Lucy offline", never idle; F8 AI never "ready"
    assert "Lucy: offline" in line and "Lucy: idle" not in line and said.startswith("unavailable — AI is not signed in · paused until")
    for wait, calls in ((61, 2), (61, 2), (0, 3)):   # held 60 s, then 120 s (doubled); signing in ends the wait (B58)
        if not wait:
            import lucytop.lucy.panes as lucy_panes
            monkeypatch.setattr(lucy_panes, "signed_in", lambda home=None: True)
        r.now[0] += wait
        step(r, db, 2)
        assert len(gw.calls) == calls
    assert state(db, run) == "done" and lucy_offline.entries(db) == {}
    with db:   # the probe's ok call (the gateway accounts it): the voices are back
        db.execute("INSERT INTO llm_calls(at,provider,outcome) VALUES(?,?,?)", (r.now[0], "claude", "ok"))
    assert "Lucy: idle" in views()[0] and views()[1] == "available"
    topics = [e["topic"] for e in lucy_bus.events_since(db, 0, ["llm.*"])]
    assert topics == ["llm.offline", "llm.offline", "llm.online"]
    assert db.execute("SELECT COUNT(*) FROM journal WHERE source='task' AND kind='error'").fetchone()[0] == 1


@pytest.mark.parametrize("case", ["logs", "lazy", "models"])
def test_offline_reads_in_plain_words(db, case):
    """While the AI is unavailable: Logs collapses to one status line (B59), Lazy names the cause instead of "could not
    tell" (B68), and an optional model server nobody runs is "not running", never a raw exception (B66)."""
    import lucytop.llm.offline as lucy_offline
    if case == "logs":
        import lucytop.lucy.log_summary as lucy_log_summary
        import lucytop.ui.system_log as system_log
        with db:
            lucy_offline.mark(db, "claude", "not signed in")
        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(lucy_store, "alive", lambda *a, **k: True)
        try:
            status = lucy_log_summary.run_status(db, time.time())
        finally:
            monkeypatch.undo()
        summaries = type("S", (), {"status": status, "result_at": None, "enabled": True})()
        assert "not signed in" in status and system_log.quiet(summaries, []) and not system_log.quiet(summaries, [1])
        assert system_log.boxes(40, True).raw_top == 4
    elif case == "lazy":
        import lucytop.lazy.terminal as lazy_terminal
        said = lazy_terminal.unavailable_lines("AI is not signed in")
        assert "not signed in" in said and "could not tell" not in said
    else:
        import lucytop.models.jobs as lucy_model_jobs
        down = {"up": False, "base": "http://127.0.0.1:1234", "error": "no server at http://127.0.0.1:1234 (ConnectionRefusedError)"}
        said = lucy_model_jobs.server_value(down)
        assert "not running" in said and "Error" not in said


def test_held_events_over_the_input_cap_keep_the_newest(setup, db):
    """Held batches join one run; past the profile's max_in_bytes the newest that fit are sent, the rest counted."""
    r, gw = setup({"log_summary": base()}, [SUMMARY])
    for i in range(9):
        lucy_store.publish(db, "logs.batch", "collector", {"lines": [{"id": i, "text": "lorem ipsum "*1250}]}, limit=20000)
    run = tasks.queue(db, "log_summary", "event:held", event=1)
    with db:
        db.execute("UPDATE tasks SET input=json_set(input, '$.events', json(?)) WHERE id=?",
                   (json.dumps([x[0] for x in db.execute("SELECT id FROM events WHERE topic='logs.batch'")]), run))
    r.cursor = db.execute("SELECT MAX(id) FROM events").fetchone()[0]
    step(r, db)
    sent, cap = gw.calls[0], lucy_llm.profile("log_summary")["max_in_bytes"]
    got = [b["lines"][0]["id"] for b in sent["payload"]["input"]]
    assert got and got == list(range(9-len(got), 9)) and sent["payload"]["left_out"] == 9-len(got) > 0
    assert len(sent["prompt"].encode())+len(json.dumps(sent["payload"], ensure_ascii=False).encode()) <= cap
    assert len(tasks._get(db, run)["input"]["events"]) == len(got)   # the run names only what it read
