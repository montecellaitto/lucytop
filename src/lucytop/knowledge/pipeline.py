"""Pipelines (Beta 3 M3; 57 §12): upkeep of the mind as small typed steps, written down in config/data/pipelines.yaml.

A step says what it takes and what it gives, by type; a pipeline connects what one gives to what another takes, and is
checked whole before anything runs (check). run() does the steps in order as one job: a row of `pipeline_runs` in the state
store, leased to this process, with what each step gave. Each step's start and end goes on the log, the pipeline's start as
their cause. A step that fails is tried again later, longer each time, from that step on; a process that died leaves its
lease to run out. So a step may be done twice and must not mind. A first step that finds nothing starts no job and says
nothing."""
import importlib
import json
import secrets
import time
from typing import NamedTuple

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

FILE = "config/data/pipelines.yaml"
TYPES = {"ids": list, "pairs": list, "items": dict, "text": str, "number": (int, float)}   # what can go from one step to the next
SRC = "librarian:pipeline"
WHERE = "lucytop.knowledge.consolidate"   # the module whose import registers the steps
STEPS = {}


class Step(NamedTuple):
    name: str
    fn: object
    takes: dict
    gives: dict
    options: dict


class Broken(ValueError):
    """A pipeline that doesn't fit together; the text says where."""


def step(name, takes=None, gives=None, **options):
    """Register fn(on, db, **takes and options) -> {what it gives}, or None when there is nothing to do."""
    def add(fn):
        STEPS[name] = Step(name, fn, dict(takes or {}), dict(gives or {}), options)
        return fn
    return add


def load(text=None):
    """{name: {why, steps: [(id, Step, {input: (step, output)}, options)]}}; Broken when one doesn't fit together."""
    importlib.import_module(WHERE)
    got = text if text is not None else lucy_config.base(FILE)
    return {name: {"why": str(p.get("why") or name), "steps": check(name, p.get("steps"))} for name, p in got.items()}


def check(name, steps):
    if not isinstance(steps, dict) or not steps:
        raise Broken(f"{name}: steps is a mapping of at least one step")
    made, out = {}, []
    for id, s in steps.items():
        at = f"{name}.{id}"
        s = s if isinstance(s, dict) else {}
        if set(s)-{"use", "from", "with"} or s.get("use") not in STEPS:
            raise Broken(f"{at}: use is one of {', '.join(sorted(STEPS))}; besides it only from and with")
        use, wires, options = STEPS[s["use"]], {}, dict(s.get("with") or {})
        if odd := set(options)-set(use.options):
            raise Broken(f"{at}: {use.name} has no option {', '.join(sorted(odd))}")
        for take, kind in use.takes.items():
            source, _, output = str((s.get("from") or {}).get(take) or "").partition(".")
            if source not in made or output not in made[source]:
                raise Broken(f"{at}: {take} needs something an earlier step gives ({', '.join(f'{a}.{o}' for a, g in made.items() for o in g) or 'there is none'})")
            if made[source][output] != kind:
                raise Broken(f"{at}: {take} takes {kind}, {source}.{output} gives {made[source][output]}")
            wires[take] = (source, output)
        if odd := set(s.get("from") or {})-set(use.takes):
            raise Broken(f"{at}: {use.name} takes no {', '.join(sorted(odd))}")
        made[id] = use.gives
        out.append((id, use, wires, {**use.options, **options}))
    return out


def setting(key):
    return lucy_config.get("pipeline."+key)


def _say(db, what, name, run, **more):
    return lucy_store.publish(db, "pipeline."+what, "librarian", {"pipeline": name, "run": run, **more}, commit=False, src=SRC)


def _count(gave):
    return {k: len(v) if isinstance(v, (list, dict, str)) else v for k, v in gave.items()}


def _lease(db, name, me, now):
    """A run of name left by a process that died or to be tried again now, leased to me: (id, what its steps gave, tries, its
    start's event); None when there is none; False while another process holds one or it waits for its next try."""
    db.execute("BEGIN IMMEDIATE")
    with db:
        row = db.execute("SELECT id, gave, tries, event, until FROM pipeline_runs WHERE pipeline=? AND state='open'", (name,)).fetchone()
        if row is None:
            return None
        if row[4] > now:
            return False
        db.execute("UPDATE pipeline_runs SET owner=?, until=? WHERE id=?", (me, now+float(setting("lease_seconds")), row[0]))
        return row[0], json.loads(row[1]), row[2], row[3]


def run(db, name, on=None, *, now=None, pipelines=None):
    """One job of a pipeline: what its last step gave, or None when there was nothing to do (or not now). on: what the steps work
    with (the dreamer)."""
    now, me = time.time() if now is None else now, secrets.token_hex(4)
    plan = (pipelines or load())[name]
    held = _lease(db, name, me, now)
    if held is False:
        return None
    id, gave, tries, event = held or (None, {}, 0, None)
    out = None
    for n, (key, use, wires, options) in enumerate(plan["steps"]):
        if key in gave:
            out = gave[key]
            continue
        began = time.monotonic()
        try:
            with lucy_message.work(event) if event else lucy_message.work(why=plan["why"]):
                if id is not None:
                    with db:
                        _say(db, "step", name, id, step=key, state="started")
                out = use.fn(on, db, **{t: gave[s][o] for t, (s, o) in wires.items()}, **options)
                if out is not None:
                    _fits(f"{name}.{key}", use, out)
        except Exception as exc:
            if id is None:   # it found nothing yet: nothing to take up again
                raise
            return _failed(db, name, id, key, tries+1, exc, event, now)
        if out is None:
            break
        ms = round((time.monotonic()-began)*1000)
        with db:
            if id is None:   # there is something to do: from here it is a job
                id = f"run:{secrets.token_hex(6)}"
                with lucy_message.work(why=plan["why"]):
                    event = _say(db, "started", name, id)
                db.execute("DELETE FROM pipeline_runs WHERE state!='open' AND at<?", (now-float(setting("keep_days"))*86400,))
                db.execute("INSERT INTO pipeline_runs(id, pipeline, state, gave, owner, until, tries, event, at) VALUES(?,?,'open','{}',?,?,0,?,?)",
                           (id, name, me, now+float(setting("lease_seconds")), event, now))
            gave[key] = out
            with lucy_message.work(event):
                _say(db, "step", name, id, step=key, state="done", ms=ms, gave=_count(out))
            db.execute("UPDATE pipeline_runs SET gave=?, until=? WHERE id=?", (json.dumps(gave), now+float(setting("lease_seconds")), id))
    if id is None:
        return None
    with db, lucy_message.work(event):
        _say(db, "done", name, id, steps=len(gave))
        db.execute("UPDATE pipeline_runs SET state='done', gave='{}', until=0 WHERE id=?", (id,))
    return out


def _fits(at, use, out):
    for k, kind in use.gives.items():
        if not isinstance(out.get(k), TYPES[kind]):
            raise Broken(f"{at}: {use.name} gave no {k} ({kind})")


def _failed(db, name, id, key, tries, exc, event, now):
    """Tried again after pipeline.backoff_seconds, doubling; after pipeline.tries it is given up."""
    over = tries >= int(setting("tries"))
    why = lucy_store.mask_text(f"{type(exc).__name__}: {exc}")[0][:200]
    with db, lucy_message.work(event):
        _say(db, "failed", name, id, step=key, why=why, tries=tries, again=not over)
        db.execute("UPDATE pipeline_runs SET state=?, tries=?, until=?, error=? WHERE id=?",
                   ("failed" if over else "open", tries, now+float(setting("backoff_seconds"))*2**(tries-1), why, id))
    return None
