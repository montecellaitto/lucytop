"""The task runner: background model work defined in config/data/tasks.yaml, run as collector scope `tasks` (its own
process, lock collector-tasks.lock and heartbeat scope tasks), started and kept alive by the collector (Supervisor).

A run is a row of the store's tasks table: state queued -> running -> done | failed | cancelled | skipped, or waiting
while an elevation (a tool or command the model asked for) waits on the owner. Its input JSON is {trigger, messages,
waiting_action, calls}; its output the validated body, or the rejected output with the reason. A waiting run holds no
call: once its action is decided the runner queues a new call that replays the masked messages plus the outcome.
Nothing a task writes applies itself: destinations are `result` (task_results) or `draft` (a draft plus its action).
A task may name an approved shortcut (`chain: <name>` with `inputs`) instead of a prompt: the runner runs the chain
(llm/chains.py) with no model call, recorded as a run like any other; it waits on a chain step's decision the same way.
chain_run queues an approved shortcut as run name `chain:<name>`.

The novelty gate (plan 35 correction 10, design 37 R1): before the first model call of a task with `gate` in its
definition (defaults tasks.gate), its input (or, with none, its context) is masked and embedded in the librarian's fast
space (recall.sock `similar`, bounded by gate.wait) and compared with the task's ring of recent input vectors (store meta
gate:<task>, at most gate.window, added only when a run ends done). A task whose gate names a `subject` (file_summary's
path, an item or cluster id) keeps one ring per subject instead (gate.subject_window vectors, gate.subjects rings, the
least recently used dropped), so an input is compared only with earlier inputs of the same subject; a batch is skipped
only when every subject in it is. At most gate.max_texts items are embedded; any item outside that sample counts as new
(fail open). The run is skipped as not novel when the best cosine
reaches gate.similar, or for a batch when the share of new items is under gate.min_new: the previous result stays, the
journal says unchanged, llm_calls gets outcome `skipped: not novel` (no budget). Fail open: no librarian, a slow or
keyword-only one, or any error, and the run is called as before. Demand runs (the owner's) are never gated.
Surprise as well as novelty (design 45a §3 #4, plan 46 T10a): an item close to a recent one still counts as new when
an identity field changed (gate.identity: a key of the item, or `<name> <value>` in its text, "the same line, a
different port") or a numeric field departs from its job's norm past mind.surprise_attend sd (doc 51's measured scale;
at its default, outside p10–p90; gate.norm names the item's job; the norm is
knowledge/norms.py's baselines, read once a day off the runner's thread). A run is never skipped past gate.max_skips
consecutive skips (at most GATE_MAX_SKIPS) nor when the task made no real call in GATE_CALL_EVERY. A run that passes
carries its surprise σ (0..1) on task.finished; surprise_gain(base, σ) is the attention gain for it.

Wiring: _tools is llm/tools.py (the catalog: check_grant, dispatch, CATALOG); _context is llm/recipes.py assemble();
_start is the gateway call, which hands a task with a grant its task tool server, task_server(grant, run) (lucy/mcp.py
--profile task --grant a,b --run <id>: the grant plus request_tool, whose request becomes an action through ask())."""
import base64
import contextlib
import fnmatch
import hashlib
import json
import math
import os
import re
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
import lucytop.storage.message as lucy_message

STATES = ("queued", "running", "waiting", "done", "failed", "cancelled", "skipped")
OPEN = ("queued", "running", "waiting")
TRIGGERS = ("event", "demand", "after", "every")
def coalesce_key(name):
    """The setting that spaces an event task's runs (design 37 R1): `tasks.<name>.min_interval_seconds`, for any task
    lucytop.yaml gives one (none is named in code); None for a task without it."""
    entry = lucy_config.get(f"tasks.{name}", None) if isinstance(name, str) and name.isidentifier() else None
    return f"tasks.{name}.min_interval_seconds" if isinstance(entry, dict) and "min_interval_seconds" in entry else None
HELD_MAX = 200   # most event ids held for one task (the oldest are dropped; the newest batches are the ones that matter)
DESTINATIONS = ("result", "draft")
PRIORITIES = ("high", "normal", "low")   # who goes first among waiting runs (after a demand run); default normal
SCHEMAS = lucy_config.ROOT/"config"/"data"/"schemas"/"tasks"
FILE = "config/data/tasks.yaml"
ANSWERS = {"rejected": "not approved", "expired": "not approved in time", "stale": "not approved (changed since asked)"}
LOST = {"unknown": "outcome unknown (interrupted)", "running": "outcome unknown (interrupted)",
        "done": "approved and run, but its result was lost (interrupted)", "failed": "failed"}
NOT_COMMANDS = "not run: commands are handed to the owner"
CHAIN = "chain:"   # the run name of a shortcut queued by chain_run
GATE_OUTCOME = "skipped: not novel"     # the llm_calls outcome of a call the gate skipped (counts toward no budget)
GATE_ERROR = "unchanged input (not novel)"   # the skipped run's error, journaled as "<task> skipped: unchanged ..."
GATE_PROVIDER = "gate"
SUBJECT_CHARS = 200                     # longest gate subject kept (a file path, an item or cluster id)
GATE_MAX_SKIPS = 10                     # ceiling on tasks.gate.max_skips: never more consecutive skips than this (owner, 23)
GATE_CALL_EVERY = 86400.0               # at least one real call per gated task in this many seconds (owner, 23; a floor)
GAIN_FLOOR = 0.3                        # surprise_gain: g = g_base·(0.3 + 0.7·σ) (design 45a §3 #4, Treisman attenuation)

import lucytop.llm.tools as _tools   # the tool catalog; tests swap in a fake (CATALOG, check_grant, dispatch)


def _context(d):
    """The task's context fields from its recipe (llm/recipes.py assemble), bounded by the cloud boundary of the
    task's own profile (an unknown or missing one counts as cloud)."""
    import lucytop.llm.recipes as lucy_recipes
    return lucy_recipes.assemble(d["recipe"], llm_profile=str(d.get("profile") or ""))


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


def _embed(texts, wait):
    """Fast-space vectors for texts from the librarian ({"model", "vectors"}), or None: absent, slow or keyword-only."""
    import lucytop.knowledge.recall as lucy_recall
    return lucy_recall.similar(texts, wait)


# Definitions -------------------------------------------------------------------------------------------------------

def _raw():
    return lucy_config.load(FILE) or {}


def _schema(name):
    return json.loads((SCHEMAS/f"{name}.json").read_text(encoding="utf-8"))


def _trigger(d, names):
    trigger = d.get("trigger")
    if not isinstance(trigger, dict) or len(trigger) != 1 or next(iter(trigger)) not in TRIGGERS:
        return [f"unknown trigger {trigger!r}"]
    if "after" in trigger and trigger["after"] not in names:
        return [f"after: unknown task {trigger['after']!r}"]
    if "every" in trigger and not (isinstance(trigger["every"], (int, float)) and trigger["every"] >= 60):
        return ["every: seconds, at least 60"]
    if not isinstance(next(iter(trigger.values())), (str, int, float)):
        return [f"bad trigger {trigger!r}"]
    return []


def _check_chain(d, names):
    """A chain task: chain (an approved shortcut's name, checked when it runs), inputs, trigger; destination result."""
    why = _trigger(d, names)
    if not isinstance(d.get("chain"), str) or not d["chain"]:
        why.append("chain must name an approved shortcut")
    if not isinstance(d.get("inputs", {}), dict):
        why.append("inputs must be a mapping")
    if d.get("destination", "result") != "result":
        why.append("a chain task's destination is result")
    extra = set(d)-{"chain", "inputs", "trigger", "destination", "enabled"}
    if extra:
        why.append(f"a chain task takes no {', '.join(sorted(map(str, extra)))}")
    return why


def _check(name, d, names):
    if not isinstance(d, dict):
        return ["not a mapping"]
    if "chain" in d:
        return _check_chain(d, names)
    why = []
    if d.get("profile") not in (lucy_config.get("llm.profiles") or {}):
        why.append(f"unknown profile {d.get('profile')!r}")
    try:
        lucy_config.prompt_layers(str(d.get("prompt")))
    except Exception:
        why.append(f"unknown prompt {d.get('prompt')!r}")
    if "laws" in d:
        try:
            lucy_config.prompt(str(d["laws"]))
        except Exception:
            why.append(f"unknown laws prompt {d['laws']!r}")
    if not isinstance(d.get("recipe"), str) or not d["recipe"]:
        why.append("recipe must name a context recipe")
    why += _trigger(d, names)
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
    if not isinstance(d.get("gate", {}), dict):
        why.append("gate must be a mapping")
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
         "memory_fragment": "lucytop.knowledge.dream:accept_fragment",
         "mind_reflect": "lucytop.knowledge.reflect:accept", "mind_label": "lucytop.knowledge.reflect:accept_label",
         "log_summary": "lucytop.lucy.log_summary:accept", "selfmod_propose": "lucytop.knowledge.trial:accept",
         "stacks_refresh": "lucytop.knowledge.stacktidy:accept"}


CODE_QUEUED = frozenset({"selfmod_propose", "stacks_refresh"})   # queued only by their code with a meta (knowledge/trial.py
# review, knowledge/stacktidy.py cohere): no demand runs


def _after(name):
    """The code that takes a task's valid output further (AFTER, in code, never config): handler(db, run, body, result)
    returns a reason to reject the output, or None; it may add keys to body before it is stored."""
    import importlib
    module, _, func = AFTER[name].partition(":")
    return getattr(importlib.import_module(module), func)


def _input(db, body, room=None):
    """The run's data for the model: its input, or the payloads of the events that triggered it (oldest first). room:
    the bytes they may take; past it the newest that fit are kept (the newest one always), body["events"] then names
    only those, and left_out says how many older ones were not sent (in the payload and in the run's input)."""
    if "input" in body:
        return {"input": body["input"]}
    ids = [int(i) for i in body.get("events") or []]
    if not ids:
        return {}
    rows = db.execute(f"SELECT id, payload FROM events WHERE id IN ({','.join('?'*len(ids))}) ORDER BY id", ids).fetchall()
    got, kept, size = [(r[0], _decode(r[1])) for r in rows], [], 0
    for i, value in reversed(got):
        size += len(lucy_store.mask_text(json.dumps(value, ensure_ascii=False))[0].encode())+2
        if room is not None and kept and size > room:
            break
        kept.insert(0, (i, value))
    if len(kept) < len(got):
        body["events"], body["left_out"] = [i for i, _ in kept], int(body.get("left_out") or 0)+len(got)-len(kept)
    out = {"input": [value for _, value in kept]}
    return {**out, "left_out": body["left_out"]} if body.get("left_out") else out


def _room(d, prompt, context, body):
    """The bytes the profile's max_in_bytes leaves for a run's event payloads beside its prompt, context and messages."""
    import lucytop.llm.gateway as lucy_llm
    rest = json.dumps({"context": context, "input": [], "left_out": 10**6, "messages": body.get("messages") or []}, ensure_ascii=False)
    return int(lucy_llm.profile(d["profile"])["max_in_bytes"])-sum(len(lucy_store.mask_text(t)[0].encode()) for t in (prompt, rest))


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


def cause(db, run):
    """What a run answers: what was going on when it was queued, else its newest event, else that its trigger came (said
    once, and kept with the run)."""
    row = db.execute("SELECT name, input FROM tasks WHERE id=?", (run,)).fetchone()
    body = row and _decode(row[1]) or {}
    if body.get("cause") is not None or body.get("events"):
        return body["cause"] if body.get("cause") is not None else body["events"][-1]
    if row is None:
        return None
    with db:
        made = lucy_store.publish(db, "observe", "task", {"why": f"the task {row[0]} was due ({body.get('trigger') or 'demand'})"},
                                  commit=False, src="tasks:runner", cause=None)
        db.execute("UPDATE tasks SET input=json_set(input, '$.cause', ?) WHERE id=?", (made, run))
    return made


@contextlib.contextmanager
def _answering(db, r):
    """Everything published inside answers run r's cause."""
    body = r["input"]
    if body.get("cause") is None and not body.get("events"):
        body["cause"] = cause(db, r["id"])
    with lucy_message.work(body["cause"] if body.get("cause") is not None else (body.get("events") or [None])[-1]):
        yield


def _trial_prompt(db, r, d, body):
    """A self-modification trial's candidate prompt for this run (knowledge/trial.py prompt_for: selfmod.trial_share of a
    knowledge task's runs by a stable hash; the variant is recorded in the run's input), else None. Never fails a run."""
    try:
        import lucytop.knowledge.trial as lucy_trial
        return lucy_trial.prompt_for(db, r["id"], r["name"], d.get("prompt"), body)
    except Exception:
        return None


def _trial_note(db, r, state, error, output):
    """A knowledge task's run ended: counted for the trial and the watch (knowledge/trial.py note_run). Never fails."""
    try:
        import lucytop.knowledge.trial as lucy_trial
        if r["name"] in lucy_trial.RUN_TASKS:
            lucy_trial.note_run(db, r["id"], r["name"], state, error, output)
    except Exception:
        pass


def queue(db, name, trigger: str, now=None, *, input=None, meta=None, event=None, origin=None) -> str | None:
    """Queue a run; None when the task already has a queued run (triggers coalesce: a triggering event's id joins that
    run). input is the run's own data, sent to the model (masked); meta is kept for the task's handler only (AFTER).
    origin (plan 42 T8) records who asked when it was a voice on its own initiative ({initiative: voice, ...}); it is
    never sent to the model. Unknown task: ValueError."""
    if name not in definitions() and not name.startswith(CHAIN):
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
        led = None if event is not None else lucy_message.cause_now(db)
        body = {"trigger": lucy_store.mask_text(str(trigger))[0], "messages": [], "waiting_action": None, "calls": 0,
                **({"input": lucy_store.mask_lines(input)} if input is not None else {}),
                **({"meta": lucy_store.mask_lines(meta)} if meta is not None else {}),
                **({"events": [int(event)]} if event is not None else {}),
                **({"origin": origin} if origin else {}), **({"cause": led} if led is not None else {})}
        db.execute("INSERT INTO tasks(id,name,state,created,input) VALUES(?,?,'queued',?,?)", (run, name, now, json.dumps(body)))
    return run


def queue_demand(db, name, now=None, *, origin=None) -> str | None:
    """One run now (Lucy's task_run, Control's g): trigger demand. An event task is refused (ValueError): its input is
    the events that trigger it, so a demand run would have none."""
    if name in CODE_QUEUED:
        raise ValueError(f"{name} is queued only by its own review (its handler needs that review's data), never on demand")
    d = definitions().get(name)
    topic = (d or {}).get("trigger", {}).get("event")
    if topic is not None:
        raise ValueError(f"{name} runs on its {topic} events and cannot be run on demand (it would have no input)")
    return queue(db, name, "demand", now, origin=origin)


def queue_chain(db, chain, inputs, by, now=None, *, origin=None, habit=None) -> str | None:
    """Queue a run of an approved shortcut (chain_run): run name chain:<name>, its inputs, the role that asked (by);
    habit: the kind of surprise an approved habit answers (doc 51 mechanism 12, chains.habit_run)."""
    return queue(db, CHAIN+chain, "demand", now, input=dict(inputs or {}),
                 meta={"by": by, **({"habit": habit} if habit else {})}, origin=origin)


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
    calls, inb = db.execute("SELECT COUNT(*), COALESCE(SUM(in_bytes),0) FROM llm_calls WHERE at>=? AND COALESCE(outcome,'') "
                            "NOT IN (?, 'unavailable') AND task IN (SELECT id FROM tasks WHERE name=?)", (day, GATE_OUTCOME, name)).fetchone()
    total = db.execute("SELECT COUNT(*) FROM llm_calls WHERE at>=? AND COALESCE(outcome,'') NOT IN (?, 'unavailable') AND task IN "
                       "(SELECT id FROM tasks)", (day, GATE_OUTCOME)).fetchone()[0]   # an unavailable call (B48) spends nothing
    return calls >= budget.get("calls_per_day", 0) or inb >= budget.get("in_bytes_per_day", 0) or \
        total >= int(lucy_config.get("tasks.daily_calls"))


# The novelty gate ------------------------------------------------------------------------------------------------------

def _gate_conf(d):
    """The task's gate settings (tasks.gate defaults under its own `gate` mapping), or None when it is not gated."""
    own = d.get("gate")
    if not isinstance(own, dict):
        return None
    try:
        defaults = lucy_config.get("tasks.gate") or {}
    except KeyError:
        defaults = {}
    conf = {**defaults, **own}
    return conf if conf.get("enabled") is True else None


def _identity(conf, item, text):
    """An item's identity signature (gate.identity names): the named keys of a dict item and `<name> <value>` in its
    text, as a short hash; "" when it names none. Two items with the same text and another port differ here."""
    names = [str(n) for n in conf.get("identity") or () if str(n).strip()]
    if not names:
        return ""
    found = set()
    if isinstance(item, dict):
        found |= {f"{n}={item[n]}" for n in names if isinstance(item.get(n), (str, int, float)) and not isinstance(item[n], bool)}
    pattern = r"\b(" + "|".join(re.escape(n) for n in names) + r")\b\s*[:=#]?\s*([\w./-]+)"
    found |= {f"{n.casefold()}={v}" for n, v in re.findall(pattern, text, re.I)}
    return hashlib.sha256("|".join(sorted(found)).encode()).hexdigest()[:12] if found else ""


def _outside(conf, item, norms):
    """True when a numeric field of a dict item departs from its job's norm by more than mind.surprise_attend sd of its
    p10–p90 band (knowledge/surprise.py outside; at its default, outside p10–p90) (gate.norm names the key holding the
    job; a {label, value} item is read as that label). norms() -> {job: {label: {p10, p90, ...}}}."""
    import lucytop.knowledge.surprise as lucy_surprise
    key = str(conf.get("norm") or "")
    if not key or not isinstance(item, dict) or not isinstance(item.get(key), str):
        return False
    metrics = (norms() or {}).get(item[key]) or {}
    pairs = dict(item)
    if "label" in item and "value" in item:
        pairs[str(item["label"])] = item["value"]
    for label, v in pairs.items():
        m = metrics.get(label)
        if isinstance(m, dict) and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            try:
                if lucy_surprise.outside(v, m["p10"], m["p90"]):   # doc 51: the measured scale, mind.surprise_attend sd
                    return True
            except (KeyError, TypeError, ValueError):
                continue
    return False


_NORMS = {"version": None, "jobs": {}, "busy": False}
_NORMS_LOCK = threading.Lock()


def _norms(now):
    """{job: {label: {mean, p10, p90, hours}}} of the norm window at now (knowledge/norms.py baselines over the state
    store). Read on a thread once per window (a day), a failed read as {}: until it is in, the last one ({} at first)
    answers. Never waits."""
    import lucytop.knowledge.norms as lucy_norms
    start, end, version = lucy_norms.window(now)
    with _NORMS_LOCK:
        if _NORMS["version"] == version or _NORMS["busy"]:
            return _NORMS["jobs"]
        _NORMS["busy"] = True

    def read():
        jobs = {}   # a failed read is cached for the window too: no norm (no surprise from it), never retried per check
        try:
            with lucy_store.connect() as db:
                jobs = {j: n["metrics"] for j, n in lucy_norms.baselines(db, start, end).items()}
        except Exception:
            pass
        with _NORMS_LOCK:
            _NORMS.update(version=version, jobs=jobs, busy=False)
    threading.Thread(target=read, name="gate-norms", daemon=True).start()
    return _NORMS["jobs"]


def surprise_gain(base, sigma):
    """The attention gain for input of surprise sigma (0..1): base·(0.3 + 0.7·σ), Treisman's attenuation with
    breakthrough (design 45a §3 #4); base itself when sigma is unknown (an ungated run) or not a finite number."""
    try:
        sigma = float(sigma)
    except (TypeError, ValueError):
        return float(base)
    if not math.isfinite(sigma):
        return float(base)
    return float(base)*(GAIN_FLOOR+(1-GAIN_FLOOR)*min(1.0, max(0.0, sigma)))


def _gate_texts(conf, value, norms=None):
    """The items the gate compares, as (text, identity, outside the norm): text masked and cut to gate.text_chars from
    each element of a list input (a batch), or within each element the list named by gate.items; an item's gate.field
    when it has one; else the value as one text. Every one, exact repeats once (the gate samples at most gate.max_texts
    of them: _gate)."""
    path, field, out = conf.get("items") or "", conf.get("field") or "", []
    for e in value if isinstance(value, list) else [value]:
        got = e.get(path) if path and isinstance(e, dict) else None
        for whole in got if isinstance(got, list) else [e]:
            item = whole[field] if field and isinstance(whole, dict) and field in whole else whole
            text = item if isinstance(item, str) else json.dumps(item, sort_keys=True, ensure_ascii=False, default=str)
            if text:
                masked = lucy_store.mask_text(text)[0]
                out.append((masked[:int(conf["text_chars"])], _identity(conf, whole, masked),
                            norms is not None and _outside(conf, whole, norms)))
    return list(dict.fromkeys(out))


def _dig(value, path):
    """The value at a dotted path (list indexes as numbers) as a masked, capped text, or None."""
    for part in path.split("."):
        if isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        elif isinstance(value, dict) and part in value:
            value = value[part]
        else:
            return None
    if value in (None, "") or isinstance(value, (dict, list)):
        return None
    return lucy_store.mask_text(str(value))[0][:SUBJECT_CHARS]


def _gate_groups(conf, value, meta, norms=None):
    """{subject: texts} (seam 3 I2): the gate compares an input only with earlier inputs of the same subject, named by
    the task's gate.subject (config): `item.<path>` per element of a list input (file_summary's path, memory_propose's
    item id), else a path into {input, meta} for the whole run (mind_label's meta.cluster, mind_reflect's first node).
    No gate.subject (a stream task such as log_summary): one subject, None, the task's one ring. A subject that cannot
    be read is "" (no ring: always new, never remembered)."""
    spec = str(conf.get("subject") or "")
    if not spec:
        return {None: _gate_texts(conf, value, norms)}
    if spec.startswith("item.") and isinstance(value, list):
        groups = {}
        for e in value:
            groups.setdefault(_dig(e, spec[5:]) or "", []).append(e)
        return {k: _gate_texts(conf, v, norms) for k, v in groups.items()}
    return {_dig({"input": value, "meta": meta or {}}, spec) or "": _gate_texts(conf, value, norms)}


def _ring_key(name, subject):
    if subject is None:
        return f"gate:{name}"
    return f"gate:{name}:"+hashlib.sha256(subject.encode()).hexdigest()[:16]


def _unit(v):
    n = math.sqrt(sum(x*x for x in v))
    return [x/n for x in v] if n else v


def _cosines(vecs, ring):
    """Each vector's cosine with every ring vector (rows of len(ring); a ring vector of another size is -1)."""
    vecs, ring = [_unit(v) for v in vecs], [_unit(w) for w in ring]
    if not vecs or not ring:
        return [[] for _ in vecs]
    fit = [len(w) == len(vecs[0]) for w in ring]
    try:
        import numpy as np
        got = np.asarray(vecs, dtype=np.float32) @ np.asarray([w if ok else [0.0]*len(vecs[0]) for w, ok in zip(ring, fit)],
                                                              dtype=np.float32).T
        rows = [[float(x) for x in row] for row in got]
    except ImportError:
        rows = [[sum(x*y for x, y in zip(v, w)) if ok else 0.0 for w, ok in zip(ring, fit)] for v in vecs]
    return [[c if ok else -1.0 for c, ok in zip(row, fit)] for row in rows]


def _best(vecs, ring):
    """The highest cosine each vector reaches against the ring (-1 against an empty one)."""
    return [max(row, default=-1.0) for row in _cosines(vecs, ring)]


def _ring_full(db, name, model):
    """(vectors, identities) of the ring at meta key name for this embedding model; ([], []) for another model. A ring
    saved before identities were kept has "" for each."""
    import array
    key = name if name.startswith("gate:") else f"gate:{name}"
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    got = _decode(row[0]) if row else None
    if not isinstance(got, dict) or got.get("model") != model:
        return [], []
    out = []
    for text in got.get("vecs") or []:
        a = array.array("f")
        a.frombytes(base64.b64decode(text))
        out.append(list(a))
    ids = [str(x) for x in got.get("ids") or []][:len(out)]
    return out, ids+[""]*(len(out)-len(ids))


def _ring(db, name, model) -> list:
    """The task's recent input vectors (store meta gate:<task>) for this embedding model; [] for another model."""
    return _ring_full(db, name, model)[0]


def _ring_save(db, name, model, vecs, window, task=None, subjects=None, ids=None):
    """Add vecs (with their identities, ids) to the ring at meta key name. With task and subjects (a subject's ring):
    the task's subject rings are kept in recent-use order (meta gate:<task>:subjects), the oldest past `subjects`
    deleted."""
    import array
    old, old_ids = _ring_full(db, name, model)
    ids = list(ids or [])[:len(vecs)]
    keep = max(1, int(window))
    ring, ring_ids = (old+vecs)[-keep:], (old_ids+ids+[""]*(len(vecs)-len(ids)))[-keep:]
    value = {"model": model, "vecs": [base64.b64encode(array.array("f", v).tobytes()).decode() for v in ring],
             "ids": ring_ids}
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (name, json.dumps(value)))
    if task is None or subjects is None:
        return
    index = f"gate:{task}:subjects"
    row = db.execute("SELECT value FROM meta WHERE key=?", (index,)).fetchone()
    keys = [k for k in (_decode(row[0]) if row else None) or [] if isinstance(k, str) and k != name]+[name]
    cut = max(0, len(keys)-max(1, int(subjects)))
    for old_key in keys[:cut]:
        db.execute("DELETE FROM meta WHERE key=?", (old_key,))
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (index, json.dumps(keys[cut:])))


def _overdue(db, r, conf, now):
    """True when the gate may not skip this run: the task's last gate.max_skips ended runs (at most GATE_MAX_SKIPS)
    were all the gate's skips, or it made no real call (a run that started) in GATE_CALL_EVERY."""
    most = max(1, min(GATE_MAX_SKIPS, int(conf.get("max_skips") or GATE_MAX_SKIPS)))
    last = db.execute(f"SELECT state, error FROM tasks WHERE name=? AND id<>? AND state NOT IN ({','.join('?'*len(OPEN))}) "
                      "ORDER BY created DESC, rowid DESC LIMIT ?", (r["name"], r["id"], *OPEN, most)).fetchall()
    if len(last) >= most and all(state == "skipped" and error == GATE_ERROR for state, error in last):
        return True
    return db.execute("SELECT 1 FROM tasks WHERE name=? AND id<>? AND started>=? LIMIT 1",
                      (r["name"], r["id"], float(now)-GATE_CALL_EVERY)).fetchone() is None


def gate_counts(db, since) -> dict:
    """{task: {"called", "skipped"}} since a time for the gated tasks (Control's AI section): the model calls they made
    and the calls the gate skipped as not novel."""
    out = {name: {"called": 0, "skipped": 0} for name, d in definitions().items() if _gate_conf(d) is not None}
    for name, skipped, n in db.execute("SELECT t.name, c.outcome=?, COUNT(*) FROM llm_calls c JOIN tasks t ON t.id=c.task "
                                       "WHERE c.at>=? GROUP BY 1, 2", (GATE_OUTCOME, since)):
        if name in out:
            out[name]["skipped" if skipped else "called"] += n
    return out


def _signed_in(provider):
    """B58: whether the voices' provider looks signed in (lucy/panes.py signed_in: its local account record, no
    network); None for any other provider (unknown)."""
    if provider != str(lucy_config.get("llm.offline.provider")):
        return None
    import lucytop.lucy.panes as lucy_panes
    try:
        return bool(lucy_panes.signed_in())
    except Exception:
        return None


class Runner:
    """Runs task calls one at a time (tasks.concurrency): demand runs first, nothing while paused, budgets kept."""

    def __init__(self, host, clock=time.time):
        self.host, self.clock = host, clock
        self.inflight = {}     # run id -> (Call, the newest action id when it started)
        self.model_runs = {}   # action id -> (thread, stop Event): approved standalone model actions being carried out
        self.cursor = 0        # the newest event id step() was given
        self.reported = None
        self.parent = os.getppid()
        self.held = {}         # task name -> ids of the events held back by its min interval (oldest first)
        self.seen = {}         # task name -> digest of the newest event payload it was given (an unchanged one is dropped)
        self.gated = {}        # run id -> [_ring_save args]: the gate's ring entries (per subject), kept once the run is done
        self.surprise = {}     # run id -> the surprise σ (0..1) its input passed the gate with, told on task.finished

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

    def _set(self, db, run, **cols) -> bool:
        """Update an open run (queued, running, waiting); a run that already ended (an owner's cancel landing while
        the runner worked on it) is never overwritten. True when the run was still open."""
        if "input" in cols:
            cols["input"] = json.dumps(lucy_store.mask_lines(cols["input"]))
        if "output" in cols:
            cols["output"] = json.dumps(lucy_store.mask_lines(cols["output"]))
        return db.execute(f"UPDATE tasks SET {', '.join(k+'=?' for k in cols)} WHERE id=? AND state IN "
                          f"({','.join('?'*len(OPEN))})", (*cols.values(), run, *OPEN)).rowcount == 1

    def _end(self, db, r, state, error=None, output=None):
        now = self.clock()
        pending, sigma = self.gated.pop(r["id"], None), self.surprise.pop(r["id"], None)
        with db:
            if not self._set(db, r["id"], state=state, ended=now, error=error,
                             **({"output": output} if output is not None else {})):
                return   # it ended already (cancelled by the owner): nothing more to say or trigger
            if pending is not None and state == "done":
                for entry in pending:
                    _ring_save(db, *entry)
            _event(db, "task.finished", r["id"], r["name"], state=state,   # why: the Bus pane's sentence (narratives bus.task.finished)
                   **({"why": lucy_store.mask_text(str(error))[0][:120]} if error else {}),
                   **({"surprise": sigma} if sigma is not None else {}))
            lucy_journal.record_now(db, "task", "error" if state == "failed" else "reply",
                                    f"{r['name']} {state}" + (f": {error}" if error else ""), key=r["id"], end=True)
        _trial_note(db, r, state, error, output)
        if state == "done":
            for name, d in definitions().items():
                if d["trigger"].get("after") == r["name"]:
                    queue(db, name, f"after:{r['name']}", now)

    def _due(self, db, name, now):
        """True when the task's coalescing interval (coalesce_key) is over since its newest run was created (0: always)."""
        key = coalesce_key(name)
        every = float(lucy_config.get(key, 0)) if key else 0
        if every <= 0:
            return True
        last = db.execute("SELECT MAX(created) FROM tasks WHERE name=?", (name,)).fetchone()[0]
        return last is None or now-last >= every

    def _trigger(self, db, name, e, now):
        """One triggering event: queued now, or held while the task's interval runs; an event whose payload equals the
        previous one's changed nothing and is dropped (only tasks with a coalesce_key)."""
        if coalesce_key(name) is None:
            queue(db, name, f"event:{e['topic']}", now, event=e.get("id"))
            return
        digest = json.dumps(e.get("payload"), sort_keys=True, default=str)
        if self.seen.get(name) == digest:
            return
        self.seen[name] = digest
        held = self.held.setdefault(name, [])
        if held or not self._due(db, name, now):
            held.append(e.get("id"))
            del held[:-HELD_MAX]
            return
        queue(db, name, f"event:{e['topic']}", now, event=e.get("id"))

    def step(self, db, events=(), now=None):
        now = self.clock() if now is None else now
        defs = definitions()
        for e in events:
            for name, d in defs.items():
                if "event" in d["trigger"] and fnmatch.fnmatchcase(e.get("topic", ""), d["trigger"]["event"]):
                    self._trigger(db, name, e, now)
        for name in [n for n in self.held if self.held[n]]:   # held batches run once their task's interval is over
            if name in defs and self._due(db, name, now):
                ids, self.held[name] = self.held[name], []
                for i in ids:
                    queue(db, name, "event:held", now, event=i)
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
                with _answering(db, r):
                    if began == CHAIN:
                        self._chained(db, r, got)
                    else:
                        self._finished(db, r, defs.get(r["name"]), got, began)
        for r in [_run(x) for x in db.execute("SELECT * FROM tasks WHERE state='waiting' ORDER BY created")]:
            with _answering(db, r):
                self._decided(db, r, paused)
        self._models(db, lucy_pause.blocks(db, "action"))
        if not paused:
            self._settle(db)
            self._start_next(db, defs, now)

    def _settle(self, db):
        """B48: an outage another caller's ok call ended (Lazy, a probe): cleared and said once."""
        import lucytop.llm.offline as lucy_offline
        if not lucy_offline.entries(db):
            return
        with db:
            for provider, _ in lucy_offline.settle(db):
                self._back(db, provider)

    def _models(self, db, paused):
        """Approved standalone model actions (models/actions.py: pull, remove, stop, a load over the threshold): each is
        started (the args-hash re-check) and carried out on its own thread with its own store connection, so a long pull
        never holds this loop; paused (F12), nothing new starts and a running pull is told to stop."""
        for aid, (thread, stop) in list(self.model_runs.items()):
            if not thread.is_alive():
                del self.model_runs[aid]
            elif paused:
                stop.set()
        if paused:
            return
        for a in lucy_actions.listing(db, states=("approved",), kinds=("model",)):
            if a.id in self.model_runs or a.payload.get("run") or a.payload.get("verb") in lucy_actions.LIBRARIAN_VERBS:
                continue   # a re-embed is the librarian's (knowledge/embed.py step_switch)
            if not lucy_actions.start(db, a.id, check=lucy_actions._model_check):
                continue
            stop = threading.Event()
            thread = threading.Thread(target=_carry_model, args=(a, stop), name=f"lucytop-model-{a.id}", daemon=True)
            self.model_runs[a.id] = (thread, stop)
            thread.start()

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
            r, d = _run(row), _definition(defs, row["name"])
            if d is None:
                self._end(db, r, "skipped", "task not runnable")
                continue
            if "chain" in d:
                with _answering(db, r):
                    self._chain(db, r, d, now)
                continue
            if json.loads(row["input"] or "{}").get("trigger") != "demand" and self._waits(db, d, now):
                continue   # held: stays queued (one open run per task), tried again once the wait is over
            if _spent(db, r["name"], d, now):
                if db.execute("SELECT 1 FROM tasks WHERE name=? AND state='skipped' AND error='budget' AND created>=?",
                              (r["name"], _day(now))).fetchone():
                    with db:
                        db.execute("DELETE FROM tasks WHERE id=?", (r["id"],))
                else:
                    self._end(db, r, "skipped", "budget")
                continue
            with _answering(db, r):
                self._call(db, r, d, now)

    def _chain(self, db, r, d, now, resume=None):
        """Start (or resume) a chain run with no model call: the chain runs on its own thread (chains.Call), held in
        inflight like a model call, so this loop keeps its heartbeat, F12 and cancel; _chained takes its result."""
        import lucytop.llm.chains as lucy_chains
        body = r["input"]
        try:
            chain = lucy_chains.approved(db, d["chain"])
        except ValueError as exc:
            chain, why = None, f"shortcut {d['chain']} unreadable: {exc}"
        else:
            why = f"no approved shortcut {d['chain']!r}"
        if chain is not None:
            by = (body.get("meta") or {}).get("by") if r["name"].startswith(CHAIN) else None
            if chain.role not in ("task",)+((by,) if by else ()):
                chain, why = None, f"shortcut {d['chain']} is a {chain.role} chain; this run may use task chains only"
        if chain is None:
            return self._end(db, r, "failed", why)
        with db:
            self._set(db, r["id"], state="running", started=r["started"] or now)
            if resume is None:
                _event(db, "task.started", r["id"], r["name"], calls=0)
                lucy_journal.record_now(db, "task", "request", f"{r['name']} started ({body.get('trigger')})", key=r["id"])
        self.inflight[r["id"]] = (lucy_chains.Call(chain, {**(d.get("inputs") or {}), **(body.get("input") or {})},
                                                   r["id"], resume), CHAIN)

    def _chained(self, db, r, res):
        """A chain run's result: done/stopped -> done (output {status, message, vars}), waiting -> waits on the step's
        decision, paused or rejected -> cancelled, failed -> failed; cancelled was ended by whoever cancelled it."""
        body = r["input"]
        body["chain"], body["waiting_action"] = res.resume, res.pending_action
        if res.status == "waiting":
            with db:
                self._set(db, r["id"], state="waiting", input=body)
                _event(db, "task.waiting", r["id"], r["name"], action=res.pending_action)
                lucy_journal.record_now(db, "task", "approval", f"{r['name']} waits on action #{res.pending_action}",
                                        key=r["id"])
            return
        with db:
            self._set(db, r["id"], input=body)
        if res.status == "cancelled":
            return
        message = res.log[-1] if res.log else res.status
        if res.status in ("done", "stopped"):
            out = {"status": res.status, "message": message if res.status == "stopped" else "done", "vars": res.vars}
            if not r["name"].startswith(CHAIN):
                with db:
                    db.execute("INSERT OR REPLACE INTO task_results VALUES(?,?,?,?)",
                               (r["name"], r["id"], self.clock(), json.dumps(lucy_store.mask_lines(out), ensure_ascii=False)))
            return self._end(db, r, "done", None, out)
        state = "failed" if res.status == "failed" else "cancelled"
        return self._end(db, r, state, f"{res.status}: {message}"[:400])

    def _call(self, db, r, d, now):
        body = r["input"]
        laws = lucy_config.prompt(d["laws"])+"\n\n" if d.get("laws") else ""   # a task that speaks as the librarian carries the laws' short header first (owner-only)
        prompt, context = laws+lucy_config.prompt_layers(d["prompt"])["effective"], _context(d)
        data = _input(db, body, _room(d, prompt, context, body))
        if not body.get("calls") and self._gate(db, r, d, data.get("input", context), now):
            return
        body["calls"] = int(body.get("calls") or 0)+1
        trial = _trial_prompt(db, r, d, body)
        if trial:
            prompt = laws+trial
            data = _input(db, body, _room(d, prompt, context, body))
        payload = json.dumps({"context": context, **data, "messages": body.get("messages") or []}, ensure_ascii=False)
        with db:
            self._set(db, r["id"], state="running", started=r["started"] or now, input=body)
            _event(db, "task.started", r["id"], r["name"], calls=body["calls"])
            if body["calls"] == 1:
                lucy_journal.record_now(db, "task", "request", f"{r['name']} started ({body.get('trigger')})"
                                        + (f", {body['left_out']} older batches left out (over the input cap)" if body.get("left_out") else ""), key=r["id"])
        newest = db.execute("SELECT COALESCE(MAX(id),0) FROM actions").fetchone()[0]   # request_tool asks come after it
        self.inflight[r["id"]] = (_start(d, r["id"], prompt, payload), newest)

    def _gate(self, db, r, d, value, now) -> bool:
        """The novelty gate before a run's first call (see the module doc): True when the run was skipped as not novel.
        Runs on this (the runner's) thread, bounded by gate.wait; any failure fails open (False: call as before)."""
        conf = _gate_conf(d)
        if conf is None or r["input"].get("trigger") == "demand":
            return False
        began = time.monotonic()
        try:
            groups = _gate_groups(conf, value, r["input"].get("meta"), lambda: _norms(now))
            flat = [(k, *e) for k, entries in groups.items() for e in entries]   # (subject, text, identity, outside)
            most = max(1, int(conf["max_texts"]))   # seam 3 I3: past the sample, every item counts as new (fail open)
            sample = [flat[i*len(flat)//most] for i in range(most)] if len(flat) > most else flat
            got = _embed([e[1] for e in sample], float(conf["wait"])) if sample else None
            if not got or len(got["vectors"]) != len(sample):
                return False
            model, vecs = str(got["model"])[:80], [[float(x) for x in v] for v in got["vectors"]]
            keyed, similar = bool(conf.get("subject")), float(conf["similar"])
            window = int(conf["subject_window"] if keyed else conf["window"])
            skip, pending, sigma = True, [], 0.0
            for k, entries in groups.items():
                mine = [(e, v) for e, v in zip(sample, vecs) if e[0] == k]
                ring, ids = _ring_full(db, _ring_key(r["name"], k), model) if k != "" else ([], [])
                new = len(entries)-len(mine)
                sigma = max(sigma, 1.0 if any(outside for _, _, outside in entries) else 0.0)
                for (_, _, ident, outside), row in zip([e for e, _ in mine], _cosines([v for _, v in mine], ring)):
                    best = max(row, default=-1.0)
                    same = max((c for c, i in zip(row, ids) if i == ident), default=-1.0)
                    surprised = outside or (best >= similar and same < similar)   # a norm breach; a changed identity
                    new += surprised or best < similar
                    sigma = max(sigma, 1.0 if surprised else min(1.0, max(0.0, 1.0-best)))
                skip = skip and bool(ring) and (new == 0 or (len(entries) > 1 and new/len(entries) < float(conf["min_new"])))
                if mine and k != "":
                    pending.append((_ring_key(r["name"], k), model, [v for _, v in mine], window, r["name"] if keyed else None,
                                    conf.get("subjects") if keyed else None, [e[2] for e, _ in mine]))
            if not skip or _overdue(db, r, conf, now):
                self.gated[r["id"]] = pending
                self.surprise[r["id"]] = round(sigma, 3)
                return False
            role = ((lucy_config.get("llm.profiles") or {}).get(d.get("profile")) or {}).get("role")
            with db:
                db.execute("INSERT INTO llm_calls(at,role,provider,model,ms,in_bytes,out_bytes,outcome,task) "
                           "VALUES(?,?,?,?,?,0,0,?,?)", (now, role, GATE_PROVIDER, model, int((time.monotonic()-began)*1000),
                                                         GATE_OUTCOME, r["id"]))
        except Exception:
            return False
        self._end(db, r, "skipped", GATE_ERROR)
        return True

    def _finished(self, db, r, d, got, began):
        if d is None:
            return self._end(db, r, "failed", "task no longer defined")
        if got.outcome == "unavailable":
            return self._held(db, r, got)
        if got.outcome == "ok":
            self._online(db, got.provider)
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

    def _held(self, db, r, got):
        """B48: the provider cannot answer (no CLI, not signed in). The run goes back to queued and waits out the
        provider's backoff (llm/offline.py; its next try is the probe), so nothing fails per attempt and no trigger
        queues another; one explained line per wait on the bus, and in the journal once per outage."""
        import lucytop.llm.offline as lucy_offline
        now = self.clock()
        with db:
            entry = lucy_offline.mark(db, got.provider, got.error, now, signed=_signed_in(got.provider))
            if not self._set(db, r["id"], state="queued"):   # calls kept: a retry is no new start (journal, gate)
                return
            at = time.strftime("%H:%M", time.localtime(entry["until"]))
            line = lucy_offline.words("held", doing=lucy_offline.doing(r["name"]), at=at)
            _event(db, "llm.offline", r["id"], r["name"], provider=got.provider, reason=entry["reason"], until=entry["until"],
                   streak=entry["streak"], line=line)
            if entry["streak"] == 1:
                lucy_journal.record_now(db, "task", "error", f"{line} ({entry['reason']})", key=r["id"])

    def _online(self, db, provider):
        """B48: provider answered (any caller's ok call): its outage ends, said once."""
        import lucytop.llm.offline as lucy_offline
        with db:
            if lucy_offline.clear(db, provider) is not None:
                self._back(db, provider)

    def _back(self, db, provider):
        import lucytop.llm.offline as lucy_offline
        line = lucy_offline.words("back", provider=provider)
        lucy_store.publish(db, "llm.online", "task", {"provider": provider, "line": line}, commit=False)
        lucy_journal.record_now(db, "task", "finding", line)

    def _waits(self, db, d, now):
        """B48: True while the run's provider (its profile's primary) is held after an unavailable answer."""
        import lucytop.llm.offline as lucy_offline
        import lucytop.llm.gateway as lucy_llm
        try:
            provider = lucy_llm.route(d["profile"])[0][0]
        except (KeyError, ValueError, TypeError):
            return False
        return lucy_offline.held(db, provider, now, signed_in=lambda: _signed_in(provider))

    def _draft(self, db, r, d, body):
        import lucytop.lucy.drafts as lucy_drafts
        kind, target = d["draft"]["kind"], d["draft"]["target"]
        try:
            text = body["text"] if isinstance(body, dict) else None
            if not isinstance(text, str):
                return "draft output needs a text string"
            lucy_drafts.create(kind, target, text, body.get("why") or f"task {r['name']}", source=f"task:{r['name']}",
                               run=r["id"])   # create opens the draft's one action (linked to this run)
        except ValueError as exc:
            return f"draft refused: {exc}"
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
        d = _definition(definitions(), r["name"])
        if d is not None and "chain" in d:
            a = lucy_actions.get(db, body.get("waiting_action"))
            if paused or (a is not None and a.state == "proposed") or \
                    len(self.inflight) >= max(1, int(lucy_config.get("tasks.concurrency"))):
                return
            if not body.get("chain"):
                return self._end(db, r, "failed", "the chain's resume point was lost")
            return self._chain(db, r, d, self.clock(), resume=body["chain"])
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
            import lucytop.plane.turns as lucy_turns
            args = a.payload.get("args") or {}
            out, ok = lucy_turns.called(tool, args, lambda: _tools.dispatch(tool, args), src="tasks:"+r["name"].replace(":", "-"),
                                        lead=lambda db: lucy_message.about(db, f"action:{a.id}", ("action.*",))), True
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
            for _, stop in self.model_runs.values():
                stop.set()
            if follower is not None:
                follower.close()
            db.close()


def _carry_model(a, stop):
    """One approved model action carried out (models/actions.py carry) and finished, on its own connection."""
    import lucytop.models.actions as lucy_model_actions
    with lucy_store.connect() as db:
        try:
            with lucy_message.work(lucy_message.about(db, f"action:{a.id}", ("action.*",))):
                ok, note = lucy_model_actions.carry(db, a, stop)
        except Exception as exc:
            ok, note = False, f"{type(exc).__name__}: {exc}"
        lucy_actions.finish(db, a.id, ok, note=str(note)[:500])


def _definition(defs, name):
    """A run's definition: the task's, or for chain:<name> (chain_run) the shortcut's own."""
    if name in defs:
        return defs[name]
    return {"chain": name[len(CHAIN):], "inputs": {}, "destination": "result"} if name.startswith(CHAIN) else None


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
    masked = lucy_store.mask_lines(args)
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
