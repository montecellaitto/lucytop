"""The task runner: background model work defined in config/data/tasks.yaml, run as collector scope `tasks` (its own
process, lock collector-tasks.lock and heartbeat scope tasks), started and kept alive by the collector (Supervisor).

A run is a row of the store's tasks table: state queued -> running -> done | failed | cancelled | skipped, or waiting
while an elevation (a tool or command the model asked for) waits on the owner. Its input JSON is {trigger, messages,
waiting_action, calls}; its output the validated body, or the rejected output with the reason. A waiting run holds no
call: once its action is decided the runner queues a new call that replays the masked messages plus the outcome.
Nothing a task writes applies itself: destinations are `result` (task_results) or `draft` (a draft plus its action).

Wiring: _tools is llm/tools.py (the catalog: check_grant, dispatch, CATALOG); _context is llm/recipes.py assemble();
_start is the gateway call, which hands a task with a grant its task tool server, task_server(grant, run) (lucy/mcp.py
--profile task --grant a,b --run <id>: the grant plus request_tool, whose request becomes an action through ask())."""
import fnmatch
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.plane.actions as lucy_actions
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store

STATES = ("queued", "running", "waiting", "done", "failed", "cancelled", "skipped")
OPEN = ("queued", "running", "waiting")
TRIGGERS = ("event", "demand", "after", "every")
DESTINATIONS = ("result", "draft")
PRIORITIES = ("high", "normal", "low")   # who goes first among waiting runs (after a demand run); default normal
SCHEMAS = lucy_config.ROOT/"config"/"data"/"schemas"/"tasks"
FILE = "config/data/tasks.yaml"
ANSWERS = {"rejected": "not approved", "expired": "not approved in time", "stale": "not approved (changed since asked)"}
LOST = {"unknown": "outcome unknown (interrupted)", "running": "outcome unknown (interrupted)",
        "done": "approved and run, but its result was lost (interrupted)", "failed": "failed"}
NOT_COMMANDS = "not run: commands are handed to the owner"

import lucytop.llm.tools as _tools   # the tool catalog; tests swap in a fake (CATALOG, check_grant, dispatch)


def _context(d):
    """The task's context fields from its recipe (llm/recipes.py assemble)."""
    import lucytop.llm.recipes as lucy_recipes
    return lucy_recipes.assemble(d["recipe"])


def task_server(grant, run):
    """The MCP task tool server for one call: exactly the grant plus request_tool (lucy/mcp.py, Task 5)."""
    return [sys.executable, str(lucy_config.ROOT/"src"/"lucytop"/"lucy"/"mcp.py"), "--profile", "task",
            "--grant", ",".join(grant), "--run", str(run)]


def _start(d, run, prompt, payload):
    """One task call through the gateway. A task with a grant gets its task tool server (task_server): exactly the
    grant plus request_tool; without one the call has no tools at all."""
    import lucytop.llm.gateway as lucy_llm
    grant = tuple(d.get("tools") or ())
    return lucy_llm.start(d["profile"], prompt, payload, source="task", task=run, grant=grant,
                          server=task_server(grant, run) if grant else None)


# Definitions -------------------------------------------------------------------------------------------------------

def _raw():
    return lucy_config.load(FILE) or {}


def _schema(name):
    return json.loads((SCHEMAS/f"{name}.json").read_text(encoding="utf-8"))


def _check(name, d, names):
    if not isinstance(d, dict):
        return ["not a mapping"]
    why = []
    if d.get("profile") not in (lucy_config.get("llm.profiles") or {}):
        why.append(f"unknown profile {d.get('profile')!r}")
    try:
        lucy_config.prompt_layers(str(d.get("prompt")))
    except Exception:
        why.append(f"unknown prompt {d.get('prompt')!r}")
    if not isinstance(d.get("recipe"), str) or not d["recipe"]:
        why.append("recipe must name a context recipe")
    trigger = d.get("trigger")
    if not isinstance(trigger, dict) or len(trigger) != 1 or next(iter(trigger)) not in TRIGGERS:
        why.append(f"unknown trigger {trigger!r}")
    elif "after" in trigger and trigger["after"] not in names:
        why.append(f"after: unknown task {trigger['after']!r}")
    elif "every" in trigger and not (isinstance(trigger["every"], (int, float)) and trigger["every"] >= 60):
        why.append("every: seconds, at least 60")
    elif not isinstance(next(iter(trigger.values())), (str, int, float)):
        why.append(f"bad trigger {trigger!r}")
    grant = d.get("tools") or []
    if not isinstance(grant, list) or not all(isinstance(t, str) for t in grant):
        why.append("tools must be a list of tool names")
    elif grant:
        why += [str(p) for p in _tools.check_grant(grant, role="task")]
    try:
        _schema(str((d.get("output") or {})["schema"]))
    except (KeyError, TypeError, OSError, ValueError):
        why.append(f"output schema missing: {d.get('output')!r}")
    if d.get("destination") not in DESTINATIONS:
        why.append(f"unknown destination {d.get('destination')!r}")
    elif d["destination"] == "draft" and not (isinstance(d.get("draft"), dict) and d["draft"].get("kind") and
                                               isinstance(d["draft"].get("target"), str)):
        why.append("destination draft needs draft: {kind, target}")
    if d.get("priority", "normal") not in PRIORITIES:
        why.append(f"priority must be one of {', '.join(PRIORITIES)}")
    budget = d.get("budget") or {}
    if not all(isinstance(budget.get(k), int) and budget[k] >= 0 for k in ("calls_per_day", "in_bytes_per_day")):
        why.append("budget needs calls_per_day and in_bytes_per_day")
    return why


def _all():
    raw = _raw()
    out, bad = {}, {}
    for name, d in raw.items():
        if isinstance(d, dict) and d.get("enabled") is False:
            continue
        why = _check(name, d, raw)
        (bad if why else out)[name] = why or d
    return out, bad


def definitions() -> dict:
    """The enabled, valid task definitions (config/data/tasks.yaml with personal overrides)."""
    return _all()[0]


def problems() -> dict:
    """{task: [reasons]} for the entries that are not run."""
    return _all()[1]


# Output validation -------------------------------------------------------------------------------------------------

TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool,
         "null": type(None)}


def validate(value, schema, where="output"):
    """The stdlib subset of JSON schema: type, required, properties, maxLength, items. Returns a reason or None."""
    kind = schema.get("type")
    if kind and (not isinstance(value, TYPES[kind]) or (kind in ("integer", "number") and isinstance(value, bool))):
        return f"{where}: expected {kind}"
    if isinstance(value, str) and "maxLength" in schema and len(value) > schema["maxLength"]:
        return f"{where}: longer than {schema['maxLength']}"
    if isinstance(value, dict):
        for key in schema.get("required", ()):
            if key not in value:
                return f"{where}: {key} is required"
        for key, sub in (schema.get("properties") or {}).items():
            if key in value and (why := validate(value[key], sub, f"{where}.{key}")):
                return why
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            if why := validate(item, schema["items"], f"{where}[{i}]"):
                return why
    return None


def _parse(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").partition("\n")[2] if "\n" in text else text.strip("`")
    return json.loads(text)


# Runs --------------------------------------------------------------------------------------------------------------

AFTER = {"optimize": "lucytop.lazy.optimize:accept", "optimize_sage": "lucytop.lazy.optimize:accept",
         "memory_propose": "lucytop.knowledge.memory:accept", "memory_coalesce": "lucytop.knowledge.dream:accept",
         "memory_fragment": "lucytop.knowledge.dream:accept_fragment"}


def _after(name):
    """The code that takes a task's valid output further (AFTER, in code, never config): handler(db, run, body, result)
    returns a reason to reject the output, or None; it may add keys to body before it is stored."""
    import importlib
    module, _, func = AFTER[name].partition(":")
    return getattr(importlib.import_module(module), func)


def _input(db, body):
    """The run's data for the model: its input, or the payloads of the events that triggered it (oldest first)."""
    if "input" in body:
        return {"input": body["input"]}
    ids = [int(i) for i in body.get("events") or []]
    if not ids:
        return {}
    rows = db.execute(f"SELECT payload FROM events WHERE id IN ({','.join('?'*len(ids))}) ORDER BY id", ids).fetchall()
    return {"input": [_decode(r[0]) for r in rows]}


def _decode(text):
    try:
        return json.loads(text) if text else None
    except ValueError:
        return None


def _run(r):
    return {"id": r["id"], "name": r["name"], "state": r["state"], "created": r["created"], "started": r["started"],
            "ended": r["ended"], "input": _decode(r["input"]) or {}, "output": _decode(r["output"]), "error": r["error"]}


def _get(db, run):
    r = db.execute("SELECT * FROM tasks WHERE id=?", (run,)).fetchone()
    return None if r is None else _run(r)


def _event(db, topic, run, name, **more):
    lucy_store.publish(db, topic, "task", {"run": run, "name": name, **more}, commit=False)


def queue(db, name, trigger: str, now=None, *, input=None, meta=None, event=None) -> str | None:
    """Queue a run; None when the task already has a queued run (triggers coalesce: a triggering event's id joins that
    run). input is the run's own data, sent to the model (masked); meta is kept for the task's handler only (AFTER).
    Unknown task: ValueError."""
    if name not in definitions():
        raise ValueError(f"no runnable task {name!r}")
    now = time.time() if now is None else now
    with db:
        queued = db.execute("SELECT id, input FROM tasks WHERE name=? AND state='queued'", (name,)).fetchone()
        if queued:
            body = _decode(queued["input"]) or {}
            if event is not None and event not in body.get("events", []):
                body["events"] = body.get("events", [])+[int(event)]
                db.execute("UPDATE tasks SET input=? WHERE id=?", (json.dumps(body), queued["id"]))
            return None
        run = f"{name}:{int(now)}:{secrets.token_hex(3)}"
        body = {"trigger": lucy_store.mask_text(str(trigger))[0], "messages": [], "waiting_action": None, "calls": 0,
                **({"input": lucy_store.mask(input)} if input is not None else {}),
                **({"meta": lucy_store.mask(meta)} if meta is not None else {}),
                **({"events": [int(event)]} if event is not None else {})}
        db.execute("INSERT INTO tasks(id,name,state,created,input) VALUES(?,?,'queued',?,?)", (run, name, now, json.dumps(body)))
    return run


def cancel(db, run_id) -> bool:
    """A queued, running or waiting run ends cancelled (a running call is stopped by the runner on its next step)."""
    with db:
        r = _get(db, run_id)
        if r is None or db.execute("UPDATE tasks SET state='cancelled', ended=?, error='cancelled by owner' "
                                   "WHERE id=? AND state IN ('queued','running','waiting')", (time.time(), run_id)).rowcount != 1:
            return False
        _event(db, "task.finished", run_id, r["name"], state="cancelled")
        lucy_journal.record_now(db, "task", "reply", f"{r['name']} cancelled by owner", key=run_id, end=True)
    return True


def runs(db, name=None, limit=50) -> list:
    sql, args = "SELECT * FROM tasks", []
    if name is not None:
        sql, args = sql+" WHERE name=?", [name]
    return [_run(r) for r in db.execute(sql+" ORDER BY created DESC, rowid DESC LIMIT ?", (*args, int(limit)))]


def result(db, name) -> dict | None:
    r = db.execute("SELECT run, at, body FROM task_results WHERE task=? ORDER BY at DESC, rowid DESC LIMIT 1", (name,)).fetchone()
    return None if r is None else {"run": r["run"], "at": r["at"], "body": _decode(r["body"])}


def _day(now):
    t = time.localtime(now)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def _spent(db, name, d, now):
    """True when the task's (or all tasks') calls or input bytes today reached their budget."""
    day, budget = _day(now), d.get("budget") or {}
    calls, inb = db.execute("SELECT COUNT(*), COALESCE(SUM(in_bytes),0) FROM llm_calls WHERE at>=? AND task IN "
                            "(SELECT id FROM tasks WHERE name=?)", (day, name)).fetchone()
    total = db.execute("SELECT COUNT(*) FROM llm_calls WHERE at>=? AND task IN (SELECT id FROM tasks)", (day,)).fetchone()[0]
    return calls >= budget.get("calls_per_day", 0) or inb >= budget.get("in_bytes_per_day", 0) or \
        total >= int(lucy_config.get("tasks.daily_calls"))


class Runner:
    """Runs task calls one at a time (tasks.concurrency): demand runs first, nothing while paused, budgets kept."""

    def __init__(self, host, clock=time.time):
        self.host, self.clock = host, clock
        self.inflight = {}     # run id -> (Call, the newest action id when it started)
        self.cursor = 0        # the newest event id step() was given
        self.reported = None
        self.parent = os.getppid()

    def patterns(self, defs=None):
        defs = definitions() if defs is None else defs
        return sorted({d["trigger"]["event"] for d in defs.values() if "event" in d["trigger"]} | {"action.*", "pause.*"})

    def recover(self, db):
        """On start: running actions -> unknown (never retried); runs left running -> failed (interrupted)."""
        lucy_actions.reconcile(db)
        with db:
            for r in db.execute("SELECT id, name FROM tasks WHERE state='running'").fetchall():
                db.execute("UPDATE tasks SET state='failed', ended=?, error='interrupted' WHERE id=?", (self.clock(), r[0]))
                _event(db, "task.finished", r[0], r[1], state="failed")

    def _set(self, db, run, **cols):
        if "input" in cols:
            cols["input"] = json.dumps(lucy_store.mask(cols["input"]))
        if "output" in cols:
            cols["output"] = json.dumps(lucy_store.mask(cols["output"]))
        db.execute(f"UPDATE tasks SET {', '.join(k+'=?' for k in cols)} WHERE id=?", (*cols.values(), run))

    def _end(self, db, r, state, error=None, output=None):
        now = self.clock()
        with db:
            self._set(db, r["id"], state=state, ended=now, error=error, **({"output": output} if output is not None else {}))
            _event(db, "task.finished", r["id"], r["name"], state=state)
            lucy_journal.record_now(db, "task", "error" if state == "failed" else "reply",
                                    f"{r['name']} {state}" + (f": {error}" if error else ""), key=r["id"], end=True)
        if state == "done":
            for name, d in definitions().items():
                if d["trigger"].get("after") == r["name"]:
                    queue(db, name, f"after:{r['name']}", now)

    def step(self, db, events=(), now=None):
        now = self.clock() if now is None else now
        defs = definitions()
        for e in events:
            for name, d in defs.items():
                if "event" in d["trigger"] and fnmatch.fnmatchcase(e.get("topic", ""), d["trigger"]["event"]):
                    queue(db, name, f"event:{e['topic']}", now, event=e.get("id"))
        for name, d in defs.items():
            every = d["trigger"].get("every")
            if every and not db.execute("SELECT 1 FROM tasks WHERE name=? AND created>?", (name, now-every)).fetchone():
                queue(db, name, "every", now)
        lucy_actions.expire(db, now)
        paused = lucy_pause.blocks(db, "task")
        for run, (call, began) in list(self.inflight.items()):
            r = _get(db, run)
            if r is None or r["state"] != "running" or paused:
                call.cancel()
                del self.inflight[run]
                if r is not None and r["state"] == "running":
                    self._end(db, r, "cancelled", "paused")
                continue
            got = call.poll()
            if got is not None:
                del self.inflight[run]
                self._finished(db, r, defs.get(r["name"]), got, began)
        for r in [_run(x) for x in db.execute("SELECT * FROM tasks WHERE state='waiting' ORDER BY created")]:
            self._decided(db, r, paused)
        if not paused:
            self._start_next(db, defs, now)

    def _start_next(self, db, defs, now):
        most = max(1, int(lucy_config.get("tasks.concurrency")))
        rank = {name: PRIORITIES.index(d.get("priority", "normal")) for name, d in defs.items()}
        waiting = db.execute("SELECT * FROM tasks WHERE state='queued' ORDER BY "
                             "(json_extract(input,'$.trigger')='demand') DESC, created, rowid").fetchall()
        # demand first, then by priority (a low task never makes a high one wait), then oldest first (the sort is stable)
        waiting.sort(key=lambda x: (json.loads(x["input"]).get("trigger") != "demand", rank.get(x["name"], 1)))
        for row in waiting:
            if len(self.inflight) >= most:
                return
            r, d = _run(row), defs.get(row["name"])
            if d is None:
                self._end(db, r, "skipped", "task not runnable")
                continue
            if _spent(db, r["name"], d, now):
                if db.execute("SELECT 1 FROM tasks WHERE name=? AND state='skipped' AND error='budget' AND created>=?",
                              (r["name"], _day(now))).fetchone():
                    with db:
                        db.execute("DELETE FROM tasks WHERE id=?", (r["id"],))
                else:
                    self._end(db, r, "skipped", "budget")
                continue
            self._call(db, r, d, now)

    def _call(self, db, r, d, now):
        body = r["input"]
        body["calls"] = int(body.get("calls") or 0)+1
        prompt = lucy_config.prompt_layers(d["prompt"])["effective"]
        payload = json.dumps({"context": _context(d), **_input(db, body), "messages": body.get("messages") or []},
                             ensure_ascii=False)
        with db:
            self._set(db, r["id"], state="running", started=r["started"] or now, input=body)
            _event(db, "task.started", r["id"], r["name"], calls=body["calls"])
            if body["calls"] == 1:
                lucy_journal.record_now(db, "task", "request", f"{r['name']} started ({body.get('trigger')})", key=r["id"])
        newest = db.execute("SELECT COALESCE(MAX(id),0) FROM actions").fetchone()[0]   # request_tool asks come after it
        self.inflight[r["id"]] = (_start(d, r["id"], prompt, payload), newest)

    def _finished(self, db, r, d, got, began):
        if d is None:
            return self._end(db, r, "failed", "task no longer defined")
        if got.outcome != "ok":
            return self._end(db, r, "cancelled" if got.outcome == "cancelled" else "failed",
                             f"{got.outcome}: {got.error}"[:400])
        text = lucy_store.mask_text(got.text)[0]
        body = r["input"]
        body["messages"] = (body.get("messages") or [])+[{"role": "assistant", "text": text}]
        asked = [x[0] for x in db.execute("SELECT id FROM actions WHERE json_extract(payload,'$.run')=? AND id>? "
                                          "ORDER BY id", (r["id"], began))]   # any state: a decision may come first
        try:
            parsed = _parse(got.text)
        except ValueError:
            parsed = None
        if not asked and isinstance(parsed, dict) and isinstance(parsed.get("need"), dict):
            need = parsed["need"]
            aid = ask(db, r["id"], r["name"], str(need.get("tool") or ""),
                      need.get("args") if isinstance(need.get("args"), dict) else {}, str(need.get("why") or ""))
            if aid is None:   # a need block naming no catalog tool
                return self._resume(db, r, body, "unknown tool", None)
            asked = [aid]
        if asked:
            return self._wait(db, r, body, asked)
        why = "output cut at max_out_bytes" if got.usage.get("truncated") else None
        if why is None and parsed is None:
            why = "not JSON"
        why = why or validate(parsed, _schema(d["output"]["schema"]))
        if why is None and d["destination"] == "draft":
            why = self._draft(db, r, d, parsed)
        if why is None and r["name"] in AFTER:
            parsed = lucy_store.mask(parsed)
            try:
                why = _after(r["name"])(db, r, parsed, got)
            except Exception as exc:
                why = lucy_store.mask_text(f"{type(exc).__name__}: {exc}")[0][:400]
        if why:
            return self._end(db, r, "failed", "invalid output", {"rejected": text[:20000], "reason": why})
        parsed = lucy_store.mask(parsed)
        if d["destination"] == "result":
            with db:
                db.execute("INSERT OR REPLACE INTO task_results VALUES(?,?,?,?)", (r["name"], r["id"], self.clock(),
                                                                                   json.dumps(parsed, ensure_ascii=False)))
        with db:
            self._set(db, r["id"], input=body)
        self._end(db, r, "done", None, parsed)

    def _draft(self, db, r, d, body):
        import lucytop.lucy.drafts as lucy_drafts
        kind, target = d["draft"]["kind"], d["draft"]["target"]
        try:
            text = body["text"] if isinstance(body, dict) else None
            if not isinstance(text, str):
                return "draft output needs a text string"
            made = lucy_drafts.create(kind, target, text, body.get("why") or f"task {r['name']}", source=f"task:{r['name']}")
        except ValueError as exc:
            return f"draft refused: {exc}"
        lucy_actions.propose(db, "draft", f"{kind} {target}", "safe", f"task:{r['name']}", {"draft": made.id, "run": r["id"]},
                             target_base=made.base_hash)
        return None

    def _wait(self, db, r, body, ids):
        body["asked"] = list(ids)
        self._next(db, r, body)

    def _next(self, db, r, body):
        """Wait on the next action the call asked for (a command is answered at once: it goes to the owner); with none
        left the run is queued for its next call."""
        while body.get("asked"):
            aid = body["asked"].pop(0)
            a = lucy_actions.get(db, aid)
            if a is not None and a.kind == "command":
                _say(body, "handed to the owner", None)
                continue
            body["waiting_action"] = aid
            with db:
                self._set(db, r["id"], state="waiting", input=body)
                _event(db, "task.waiting", r["id"], r["name"], action=aid)
                lucy_journal.record_now(db, "task", "approval", f"{r['name']} waits on action #{aid}", key=r["id"])
            return
        body["waiting_action"] = None
        with db:
            self._set(db, r["id"], state="queued", input=body)

    def _resume(self, db, r, body, text, tool):
        _say(body, text, tool)
        self._next(db, r, body)

    def _decided(self, db, r, paused):
        """A waiting run whose action was decided: run the approved tool (never while paused, never a command), or
        resume without it. An action that ended without its result reaching the run (the runner died between start,
        finish and resume) resumes it once with that outcome: a run never waits forever."""
        body = r["input"]
        a = lucy_actions.get(db, body.get("waiting_action"))
        if a is None:
            return self._resume(db, r, body, "not approved", None)
        tool = a.payload.get("tool")
        if a.state in ANSWERS:
            return self._resume(db, r, body, ANSWERS[a.state], tool)
        if a.state in LOST:
            return self._resume(db, r, body, LOST[a.state] if a.state != "failed" else f"failed: {a.note or 'no reason'}", tool)
        if a.state != "approved" or paused:
            return
        if a.kind != "tool" or _grade(tool) == "command":
            if lucy_actions.start(db, a.id):
                lucy_actions.finish(db, a.id, False, result_ref=r["id"], note=NOT_COMMANDS)
            return self._resume(db, r, body, NOT_COMMANDS, tool)
        if not lucy_actions.start(db, a.id, check=lambda x: None if x.args_hash == lucy_actions.digest(x.payload)
                                  else "arguments changed since approval"):
            return
        try:
            out, ok = _tools.dispatch(tool, a.payload.get("args") or {}), True
        except Exception as exc:
            out, ok = f"failed: {exc}", False
        most = int(lucy_config.get("tasks.tool_result_bytes"))
        out = lucy_store.mask_text(str(out))[0].encode()[:most].decode("utf-8", "ignore")
        lucy_actions.finish(db, a.id, ok, result_ref=r["id"], note="" if ok else out[:200])
        self._resume(db, r, body, out, tool)

    def run(self, stop):
        """The tasks process: heartbeat scope tasks, recover, then step on each bus wake-up or tick until stopped or
        the parent collector is gone."""
        import lucytop.plane.bus as lucy_bus
        db = lucy_store.open_db()
        follower = None
        try:
            self.recover(db)
            beat, last_beat = float(lucy_config.get("collector.beat_seconds")), float("-inf")
            wanted = self.patterns()
            follower = lucy_bus.Follower(wanted)
            while not stop.is_set():
                if os.getppid() != self.parent:
                    print("tasks: the collector is gone; leaving", file=sys.stderr, flush=True)
                    break
                try:
                    now = self.clock()
                    if now-last_beat >= beat:
                        lucy_store.beat(db, self.host, os.getpid(), "tasks")
                        last_beat = now
                    events = follower.drain()
                    if self.patterns() != wanted:   # definitions changed: subscribe to their topics from here on
                        follower.close()
                        wanted = self.patterns()
                        follower = lucy_bus.Follower(wanted, after=follower.last)
                    self.step(db, events, now)
                    bad = problems()
                    if bad != self.reported:
                        self.reported = bad
                        for name, why in bad.items():
                            print(f"tasks: {name} not run: {'; '.join(why)}", file=sys.stderr, flush=True)
                except Exception as exc:
                    print(f"tasks step failed: {lucy_store.mask_text(str(exc))[0]}", file=sys.stderr, flush=True)
                stop.wait(.5)
        finally:
            for call, _ in self.inflight.values():
                call.cancel()
            if follower is not None:
                follower.close()
            db.close()


def _grade(tool):
    """A tool's catalog grade (read, light, heavy, command), or None for no such tool or one the task role does not
    hold (a task may never ask for Lucy's own tools)."""
    entry = _tools.CATALOG.get(tool) if isinstance(tool, str) else None
    if entry is None or "task" not in getattr(entry, "roles", ("task",)):
        return None
    return getattr(entry, "grade", entry)


def _risk(tool):
    """The risk of a requested tool from the catalog, never from the model: deletes when the catalog says so, read ->
    safe, else spends."""
    if tool in getattr(_tools, "DELETES", ()):
        return "deletes"
    return "safe" if _grade(tool) == "read" else "spends"


def _say(body, text, tool):
    body["messages"] = (body.get("messages") or [])+[{"role": "tool", **({"tool": tool} if tool else {}), "text": text}]


def ask(db, run, name, tool, args, why) -> int | None:
    """A task's request for a catalog tool (a JSON need block, or request_tool on the task tool server): the action the
    run waits on, created once per run, tool and arguments (a repeated request reuses it, whatever its state). A
    command-grade tool becomes a command action, handed to the owner. None for no such tool (or not a task's)."""
    grade = _grade(tool)
    if grade is None:
        return None
    masked = lucy_store.mask(args)
    for row in db.execute("SELECT id, payload FROM actions WHERE json_extract(payload,'$.run')=? ORDER BY id", (run,)):
        p = _decode(row["payload"]) or {}
        if p.get("tool") == tool and p.get("args") == masked:
            return row["id"]
    command = grade == "command"
    title = f"{tool} {json.dumps(args, default=str, sort_keys=True)}"[:120]
    return lucy_actions.propose(db, "command" if command else "tool", title, _risk(tool),
                                f"task:{name}", {"tool": tool, "args": args, "why": why, "run": run})


class Supervisor(threading.Thread):
    """Keeps one collector child (argv: the task runner, or the librarian with name="librarian") running in its own
    session while the collector runs: restarted <name>.restart_seconds after it exits, doubling to
    <name>.restart_max_seconds (reset after a run that long); terminated (SIGTERM, then SIGKILL) when stop is set."""

    def __init__(self, argv, stop, name="tasks"):
        super().__init__(name=f"lucytop-{name}-supervisor", daemon=True)
        self.argv, self.stop, self.proc, self.delays, self.child = list(argv), stop, None, [], name

    def run(self):
        delay = None
        what = "runner" if self.child == "tasks" else "process"
        while not self.stop.is_set():
            began = time.monotonic()
            try:
                self.proc = subprocess.Popen(self.argv, stdin=subprocess.DEVNULL, start_new_session=True)
            except OSError as exc:
                print(f"{self.child}: could not start the {what}: {exc}", file=sys.stderr, flush=True)
            while self.proc is not None and self.proc.poll() is None and not self.stop.wait(.2):
                pass
            if self.stop.is_set():
                break
            first = float(lucy_config.get(f"{self.child}.restart_seconds"))
            most = float(lucy_config.get(f"{self.child}.restart_max_seconds"))
            delay = first if delay is None or time.monotonic()-began >= most else min(most, delay*2)
            self.delays.append(delay)
            if self.proc is not None:
                print(f"{self.child}: {what} exited ({self.proc.returncode}); restarting in {delay:g}s", file=sys.stderr, flush=True)
            self.stop.wait(delay)
        self._terminate()

    def _terminate(self):
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 2)):
            try:
                os.killpg(proc.pid, sig)
            except (ProcessLookupError, PermissionError):
                return
            try:
                proc.wait(wait)
                return
            except subprocess.TimeoutExpired:
                continue
