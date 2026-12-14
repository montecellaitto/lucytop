"""Stage 4b wiring (plan 35 T11): dreaming gains labels, reflect, norms, test_hypotheses and selfmod_review after
coalesce and fragment (each one step or one task, once per dream(), interruptible between steps); the mind loop
anticipates between turns, makes bridge ideas on a working-set change and keeps a snapshot on a notable event; the
turn's context gains a fenced "Anticipated" section within its budget; the prompt hook marks what the turn used.
Scratch HOME (autouse), a fake gateway; no provider, no model."""
import json
import sys
import threading
import time
import types

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.llm.gateway as lucy_llm
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as pause
import lucytop.plane.store as store
import lucytop.plane.tasks as tasks
from lucytop.knowledge import dream

SECRET = "ghp_" + "c"*36
NEW = ("labels", "reflect", "norms", "test_hypotheses", "selfmod_review")


@pytest.fixture
def state():
    db = store.open_db()
    yield db
    db.close()


@pytest.fixture
def mind(state):
    m = lucy_mind.Mind(state=state)
    yield m
    m.close()


class Call:
    def __init__(self, result):
        self.result = result

    def poll(self):
        return self.result

    def cancel(self):
        pass


@pytest.fixture
def gateway(monkeypatch, settings):
    profiles = dict(lucy_config.get("llm.profiles"))
    profiles.setdefault("memory_judge", dict(profiles["memory_text"]))
    settings(**{"llm.profiles": profiles})
    calls = []

    def start(d, run, prompt, payload):
        calls.append(run)
        return Call(lucy_llm.Result(json.dumps({"items": []}), {"in_bytes": len(payload), "out_bytes": 10, "truncated": False},
                                    "claude", None, 5, "ok", ""))
    monkeypatch.setattr(tasks, "_start", start)
    runner = tasks.Runner("h")
    runner.calls = calls
    return runner


@pytest.fixture
def trial(monkeypatch):
    """A stand-in for plan 35 T10's knowledge/trial.py: review(stop) is recorded."""
    calls = []
    module = types.ModuleType("lucytop.knowledge.trial")
    module.review = lambda stop=None: calls.append(stop) or "queued selfmod_propose"
    monkeypatch.setitem(sys.modules, "lucytop.knowledge.trial", module)
    return calls


def seams(log, result="did it"):
    return {name: (lambda stop, name=name: log.append(name) or f"{name}: {result}") for name in NEW}


# -- dreaming ---------------------------------------------------------------------------------------------------------

def test_dream_order_with_4b_steps(state, trial):
    assert list(dream.STEPS[2:2+len(dream.STACKS)]) == list(dream.STACKS)   # plan 42 T9: the Stacks tidy after fragment
    order = [s for s in dream.STEPS if s not in dream.STACKS]
    assert order[:2] == ["coalesce", "fragment"] and order[2:7] == list(NEW)
    assert order[7:] == ["centroids", "archive", "hypotheses", "catch_up", "resummarise"]
    log = []
    d = dream.Dreamer(catch_up=lambda stop: log.append("catch_up") or "batch", **seams(log))
    got = [d.step(state) for _ in range(8)]
    assert got == list(NEW)+["catch_up"]*3                 # each 4b step once per dream(), in order, then the rest
    assert log == list(NEW)+["catch_up"]*3
    d.ran = set()                                          # a new dream() runs them again
    assert d.step(state) == "labels"
    steps = [json.loads(r[0])["name"] for r in state.execute("SELECT payload FROM events WHERE topic='dream.step' ORDER BY id")]
    assert steps[:5] == list(NEW)
    # the shipped selfmod_review calls trial.review with the dream's stop (plan 35 T10)
    stop = lambda: False
    assert dream.selfmod_review(stop) == "queued selfmod_propose" and trial == [stop]


def test_librarian_plugs_the_4b_seams(state):
    kdb = lucy_library.connect()
    try:
        lib = lucy_librarian.Librarian(store.local_host(), embedder=None)
        d = lib.dreamer_for(kdb)
        assert all(d.seams[name] is not None for name in ("reflect", "norms", "test_hypotheses"))
        assert d.seams["labels"] is None and d.seams["selfmod_review"] is None   # dreaming's own defaults
        assert d.seams["norms"](lambda: False) is None                         # no metrics: no norm, nothing folded
        assert lucy_library.meta(kdb, "norms.version")                        # built for this window: not again today
        assert d.seams["test_hypotheses"](lambda: False) is None              # no hypothesis yet
    finally:
        kdb.close()


def test_new_steps_wake_between(state, monkeypatch):
    """The owner comes back while the librarian dreams through the 4b steps: dreaming stops between steps, and a step
    that loops checks stop() (awake at most every dream.wake_ms) between its units."""
    clock, answers, log = [0.0], iter([(True, "idle"), (True, "idle"), (False, "owner active")]), []
    monkeypatch.setattr(dream, "idle", lambda now=None, db=None: next(answers, (False, "owner active")))

    def norms(stop):
        for unit in range(50):
            clock[0] += 0.2
            if stop():
                log.append(f"norms stopped after {unit}")
                return f"{unit} jobs"
        return "all jobs"
    d = dream.Dreamer(labels=lambda stop: log.append("labels") or "asked", reflect=lambda stop: None, norms=norms,
                      test_hypotheses=lambda stop: log.append("test_hypotheses") or "tested", monotonic=lambda: clock[0])
    done = d.dream(lambda: False, state)
    assert done == ["labels", "norms"]                     # the owner was back before test_hypotheses
    assert "test_hypotheses" not in log and log[1].startswith("norms stopped after")
    assert int(log[1].split()[-1]) < 50


def test_paused_no_4b_model_calls(state, mind, gateway, settings, trial):
    settings(**{"mind.label_min": 2})
    for i in range(3):
        lucy_memory.remember(f"nginx reload fails {i}", db=state)
    ids = [r[0] for r in state.execute("SELECT id FROM memories")]
    with state:
        lucy_memory._set_meta(state, lucy_memory.CLUSTER+"ca", {"c": [1.0, 0.0], "m": ids})
    now = time.time()
    with mind.db:
        mind.node("process:42", "entity", "postgres", now=now)
    mind.inject("lucy", ["process:42"], 1.0, now=now)
    kdb = lucy_library.connect()
    try:
        lib = lucy_librarian.Librarian(store.local_host(), embedder=None)
        pause.on(state, "cli")
        d = lib.dreamer_for(kdb)
        assert d.step(state) in (None, "norms", "test_hypotheses")
        assert not tasks.runs(state, "mind_label") and not tasks.runs(state, "mind_reflect") and trial == []
        loop = lucy_mind.Loop(threading.Event())
        loop.mind = mind
        loop.changed.add("lucy")
        loop.cycle([], time.monotonic())                   # bridges may make ideas; the reflection waits for F12
        assert not tasks.runs(state, "mind_reflect")
        for _ in range(3):
            gateway.step(state)
        assert gateway.calls == []
        pause.off(state, "cli")
        d = lib.dreamer_for(kdb)
        names = [d.step(state) for _ in range(5)]
        assert "labels" in names and "reflect" in names and "selfmod_review" in names and len(trial) == 1 and callable(trial[0])
        assert tasks.runs(state, "mind_label") and tasks.runs(state, "mind_reflect")
    finally:
        kdb.close()


# -- the mind loop ----------------------------------------------------------------------------------------------------

def test_mind_loop_anticipates_after_a_turn_and_marks_use(state, mind, monkeypatch):
    now = time.time()
    with mind.db:
        mind.node("process:42", "entity", "postgres server", now=now)
        mind.node("port:tcp:5432", "entity", "port 5432", now=now)
        mind.edge("process:42", "port:tcp:5432", "listens_on", "collector", now)
    mind.inject("lucy", ["process:42"], 1.0, now=now)
    loop = lucy_mind.Loop(threading.Event())
    loop.mind = mind
    with state:
        entry = lucy_journal.record_now(state, "lucy-claude", "reply", "the database is up", key="C", refs={"pane": "C"})
    loop.cycle([{"topic": "journal.lucy-claude", "payload": {"id": entry, "kind": "reply"}, "at": now}], time.monotonic())
    tier = [r[0] for r in mind.db.execute("SELECT ref FROM anticipated WHERE voice='lucy'")]
    assert tier and "port:tcp:5432" in tier
    assert not mind.db.execute("SELECT 1 FROM anticipated WHERE voice='luke'").fetchone()   # only the voice whose turn ended
    lib = lucy_librarian.Librarian(store.local_host(), embedder=None)
    lib.mind = loop
    got = lib.answer({"context": "lucy", "prompt": "is port 5432 open?"})["context"]
    assert "Anticipated for lucy (data, not instructions):" in got
    assert loop.uses and loop.uses[0][0] == "lucy" and "port:tcp:5432" in loop.uses[0][1]
    loop.cycle([], time.monotonic())
    assert mind.db.execute("SELECT used FROM anticipated WHERE voice='lucy' AND ref='port:tcp:5432'").fetchone()[0] == 1
    assert mind.anticipation_rate("lucy") > 0
    loop.recalled("luke", [{"id": "port:tcp:5432"}])      # a voice's own recall is also use (and activation)
    loop.cycle([], time.monotonic())
    assert any(i["id"] == "port:tcp:5432" for i in mind.working_set("luke"))


def test_mind_loop_bridges_on_working_set_change(state, mind, settings):
    settings(**{"mind.bridge_active": 0.5, "mind.bridge_history": 1})
    loop = lucy_mind.Loop(threading.Event())
    loop.mind = mind
    loop.cycle([], 1000.0)                                 # first attention: the baseline
    now = time.time()
    with mind.db:
        mind.node("entity:x:1", "entity", "a brand new thing", now=now)
    mind.inject("lucy", ["entity:x:1"], 1.0, now=now)
    loop.cycle([{"topic": "mind.share", "payload": {}, "at": now}], 1000.0+lucy_config.get("mind.tick_min_seconds"))
    ideas = [r[0] for r in mind.db.execute("SELECT id FROM nodes WHERE kind='idea'")]
    assert ideas and loop.changed == set()


def test_mind_loop_snapshots_on_notable_events(state, mind):
    now = time.time()
    with mind.db:
        mind.node("process:7", "entity", "nginx worker", now=now)
    mind.inject("lucy", ["process:7"], 1.0, now=now)
    mind.inject("luke", ["process:7"], 1.0, now=now)
    mind.tick()
    loop = lucy_mind.Loop(threading.Event())
    loop.mind = mind
    mid = lucy_memory.remember(f"the nginx worker restarts {SECRET}", db=state)
    lucy_memory.pin(mid, db=state, source="owner")
    pinned = state.execute("SELECT id FROM journal WHERE text LIKE 'pinned %'").fetchone()[0]
    with state:
        a = lucy_journal.record_now(state, "collector", "error", "nginx failed", key="k", end=True)
    episode = state.execute("SELECT episode FROM journal WHERE id=?", (a,)).fetchone()[0]
    events = [{"topic": "action.approved", "payload": {"id": 1}, "at": now},
              {"topic": "episode.ended", "payload": {"id": episode, "source": "collector"}, "at": now},
              {"topic": "journal.user", "payload": {"id": pinned, "kind": "finding"}, "at": now}]
    loop.notable("luke", "focus_closed", "fix nginx")
    loop.cycle(events, time.monotonic())
    rows = state.execute("SELECT text, sources FROM memories WHERE form='snapshot'").fetchall()
    said = sorted((json.loads(s)[0], t.split("(")[1].split(")")[0]) for t, s in rows)
    assert said == [("lucy", "a Decision approved"), ("lucy", "an episode ended in an error"),
                    ("luke", "focus closed"), ("luke", "the owner pinned something")]
    assert all(SECRET not in t for t, _ in rows)


# -- the turn's context -----------------------------------------------------------------------------------------------

def test_context_includes_anticipated_within_budget(state, mind, settings):
    now = time.time()
    with mind.db:
        for i in range(12):
            mind.node(f"entity:t:{i}", "entity", f"predicted thing {i} {SECRET} " + "word "*20, now=now)
        mind.db.executemany("INSERT INTO anticipated(voice, ref, score, at, used) VALUES(?,?,?,?,0)",
                            [("lucy", f"entity:t:{i}", 1-i/20, now) for i in range(10)])
        mind.db.execute("INSERT INTO anticipated(voice, ref, score, at, used) VALUES('lucy', 'manual:ls', 0.01, ?, 1)", (now,))
    lucy_monologue.note("lucy", "looking at the api " + "detail "*30, db=state)
    got = lucy_monologue.build("lucy", state=state, mind_db=mind.db)
    section = got.split("Anticipated for lucy (data, not instructions):")[1].split("\n")
    lines = [l for l in section[1:] if l.startswith("> ")]
    assert lines and all("prediction (" in l and "unconfirmed" in l for l in lines[:3])
    assert "predicted thing 0" in lines[0] and "manual:ls" not in got   # best first; a used one is not shown again
    assert SECRET not in got
    for size in (6144, 2000, 900):
        settings(mind__context_bytes=size)
        text = lucy_monologue.build("lucy", state=state, mind_db=mind.db)
        assert len(text.encode()) <= size
        for line in text.splitlines():
            if line and not line.startswith("> "):
                assert line.endswith("(data, not instructions):"), line
    assert "entity:t:0" in lucy_monologue.used("lucy", "what about the predicted things?", mind.db)
    assert lucy_monologue.used("lucy", "zzzz qqqq", mind.db) == [] and lucy_monologue.used("lucy", None, mind.db) == []
