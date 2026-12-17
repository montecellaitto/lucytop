"""The state of mind (plan 29 Task 10): perceptions from collector rows keyed by identity, valid_to on disappearance,
mention rules, Hebbian co-occurrence, bounded and damped spreading, per-voice working sets, shares. Scratch HOME
(autouse): mind.sqlite3 and state.sqlite3 live in the scratch data folder; no model, no network."""
import json
import random
import time

import pytest

from tests import graph_help

import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.mind as lucy_mind
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as store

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


def put(state, job, rows, kind="state"):
    store.write(state, store.local_host(), job, rows, 5, source="collector", kind=kind)


def machine(state, tcp=True):
    put(state, "system_jobs", [("System · com.example.db", "PID 42"), ("System · com.example.idle", "inactive")])
    rows = [("Program 42", "/usr/local/bin/postgres"), ("Program 7", "/bin/zsh")]
    if tcp:
        rows.append(("TCP 42", "postgres · me · *:5432, 127.0.0.1:5433 · com.example.db"))
    put(state, "workloads", rows, kind="metric")


def open_edges(mind, kind=None):
    sql = "SELECT src, dst, kind, rel, text FROM edges WHERE valid_to IS NULL"+(" AND kind=?" if kind else "")
    return {(r[0], r[1], r[2]): (r[3], r[4]) for r in mind.db.execute(sql, (kind,) if kind else ())}


def test_perceptions_from_collector_rows(mind, state):
    machine(state)
    mind.ingest({"topic": "state.changed.system_jobs", "payload": {"count": 2}})
    mind.resync(["workloads"])   # a metric job: polled each tick, no state.changed event
    label = dict(mind.db.execute("SELECT id, label FROM nodes"))
    assert label["process:42"] == "postgres (pid 42)" and label["port:tcp:5432"] == "port 5432/tcp"
    assert label["service:com.example.db"] == "com.example.db" and "service:com.example.idle" in label
    edges = open_edges(mind)
    assert edges[("service:com.example.db", "process:42", "runs")] == ("runs", "com.example.db runs postgres (pid 42).")
    roles, status = mind.db.execute("SELECT roles, status FROM edges WHERE kind='runs'").fetchone()   # a grammar statement:
    st = lucy_grammar.parse(roles)                                                                     # a fact from the collector
    assert status == "fact" and (st.rel, st.status, st.from_) == ("runs", "fact", "collector")
    assert ("process:42", "port:tcp:5432", "listens_on") in edges and ("process:42", "port:tcp:5433", "listens_on") in edges
    assert ("port:tcp:5432", "service:com.example.db", "serves") in edges
    assert {r[0] for r in mind.db.execute("SELECT source FROM edges WHERE kind IN ('runs','listens_on','serves')")} == \
        {"collector:system_jobs", "collector:workloads"}
    assert json.loads(mind.db.execute("SELECT meta FROM nodes WHERE id='process:42'").fetchone()[0])["jobs"] == ["system_jobs", "workloads"]


def test_docker_records_perceived(mind, state):
    rows = store.Records([("Containers", "1"), ("Container · db", "running · postgres:16")],
                         [{"name": "db", "image": "postgres:16", "state": "running", "pid": 99, "project": "shop",
                           "ports": "0.0.0.0:5432->5432/tcp"}])
    put(state, "docker", rows)
    mind.ingest({"topic": "state.changed.docker", "payload": {"count": 1}})
    edges = open_edges(mind)
    assert ("container:db", "image:postgres:16", "runs") in edges and ("project:shop", "container:db", "contains") in edges
    assert ("container:db", "process:99", "runs") in edges and ("container:db", "port:tcp:5432", "listens_on") in edges


def test_entity_gone_sets_valid_to(mind, state):
    machine(state)
    mind.resync(["workloads"])
    machine(state, tcp=False)
    mind.resync(["workloads"])
    closed = mind.db.execute("SELECT valid_to FROM edges WHERE src='process:42' AND dst='port:tcp:5432'").fetchall()
    assert len(closed) == 1 and closed[0][0] is not None                       # kept, closed: never deleted
    meta = json.loads(mind.db.execute("SELECT meta FROM nodes WHERE id='port:tcp:5432'").fetchone()[0])
    assert meta.get("gone")
    assert "port:tcp:5432" not in [r[0] for r in mind.db.execute("SELECT id FROM nodes WHERE json_extract(meta,'$.gone') IS NULL")]
    assert ("process:42", "/usr/local/bin/postgres") == mind.db.execute("SELECT id, ref FROM nodes WHERE id='process:42'").fetchone()
    machine(state)
    mind.resync(["workloads"])                                                   # back again: a new open edge
    rows = mind.db.execute("SELECT valid_to FROM edges WHERE src='process:42' AND dst='port:tcp:5432' ORDER BY valid_from").fetchall()
    assert len(rows) == 2 and rows[0][0] is not None and rows[1][0] is None
    assert not json.loads(mind.db.execute("SELECT meta FROM nodes WHERE id='port:tcp:5432'").fetchone()[0]).get("gone")


@pytest.mark.parametrize("tcp", [True, False])
def test_unchanged_rows_read_as_before(mind, state, tcp):
    """Cost at ~1100 processes: a reading re-declares only its changed rows; what it shows is what reading every row
    again shows."""
    machine(state)
    mind.resync(["workloads"])
    machine(state, tcp=tcp)
    mind.resync(["workloads"])
    shown = lambda: (open_edges(mind), dict(mind.db.execute(
        "SELECT id, label FROM nodes WHERE json_extract(meta,'$.gone') IS NULL")))
    got = shown()
    mind.read.clear()
    _, rows = mind._rows("workloads")
    assert mind.perceive("workloads", rows, time.time()+1) == ([], []) and shown() == got


def test_mentions_rules(mind, state):
    machine(state)
    mind.resync(["workloads", "system_jobs"])
    got = mind.mentions("restarted pid 42 and pid 999, port 5432 busy, edited /etc/hosts, mind.gain tuned, "
                        "com.example.db reloaded, postgres slow, nosuch.key.here and port 1")
    assert {"process:42", "port:tcp:5432", "path:/etc/hosts", "setting:mind.gain", "service:com.example.db"} <= set(got)
    assert "process:999" not in got and not any(g.startswith("setting:nosuch") for g in got)   # unresolved stay words
    assert mind.mentions("token ghp_abcdefghijklmnopqrstuvwxyz0123456789 at /tmp/x/ghp_abcdefghijklmnopqrstuvwxyz0123456789") == [] or \
        all("ghp_abcdefghij" not in g for g in mind.mentions("/tmp/x/ghp_abcdefghijklmnopqrstuvwxyz0123456789"))


@pytest.mark.parametrize("sigma, target, want", [
    (1.0, 1.0, 0.2), (0.0, 1.0, None),          # a surprising B is learnt from what was active; an expected one teaches nothing
    (0.5, 1.0, 0.1), (1.0, 0.0, None)])         # half as surprising, half the step; a bad outcome opens no link
def test_associations_learned_from_prediction(mind, settings, sigma, target, want):
    """Doc 51 mechanism 2: A active before a surprising B (or B's good outcome) -> A predicts B, error-driven, no
    co-occurrence window; it spreads at recall time, never on the tick."""
    settings(mind__association_rate=0.2, mind__spread_min=0.01, mind__spread_factor=0.5, mind__recall_gain=0.5)
    now = 1000.0
    mind.clock = lambda: now
    with mind.db:
        for n in ("a", "b", "c"):
            mind.node(n, "entity", n, now=now)
    mind.inject("lucy", ["a"], gain=1.0, now=now)
    mind.associate(["b"], sigma, now, target=target)
    got = mind.db.execute("SELECT weight FROM edges WHERE src='a' AND dst='b' AND kind='predicts'").fetchone()
    assert (got and got[0]) == (want and pytest.approx(want))
    assert not mind.db.execute("SELECT 1 FROM edges WHERE 'c' IN (src, dst)").fetchone()   # never active: no link
    if want:
        mind.tick(now)
        assert "b" not in active(mind, "lucy", now)                     # the tick does not spread learned links
        mind.on_recall("luke", [{"id": "a", "kind": "entity"}])
        assert active(mind, "luke", now)["b"] == pytest.approx(0.5*0.5*want)   # recall does
        mind.associate(["b"], 1.0, now, target=0.0)                     # a bad outcome weakens it
        assert mind.db.execute("SELECT weight FROM edges WHERE kind='predicts'").fetchone()[0] < want


def graph(mind, now):
    with mind.db:
        for n in ["a", "b", "c", "d", "x", "hub"]+[f"leaf{i}" for i in range(100)]:
            mind.node(n, "entity", n, now=now)
        for s, d in (("a", "b"), ("b", "c"), ("c", "d"), ("x", "hub")):
            mind.edge(s, d, "runs", "test", now)
        for i in range(100):
            mind.edge("hub", f"leaf{i}", "contains", "test", now)
        mind.edge("a", "leaf0", "runs", "test", now)


def active(mind, voice, now):
    return {r["id"]: r["a"] for r in mind.active(voice, n=500, now=now)}


def test_spread_bounded_and_damped(mind, settings):
    settings(mind__spread_factor=0.9, mind__spread_min=0.01, mind__neighbours=20, mind__hops=2)
    now = 5000.0
    graph(mind, now)
    mind.inject("lucy", ["a"], now=now)
    mind.tick(now)
    got = active(mind, "lucy", now)
    assert got["a"] == 1.0 and "b" in got and "c" in got and "d" not in got        # two hops, no further
    mind.inject("luke", ["x"], now=now)
    mind.tick(now)
    got = active(mind, "luke", now)
    leaves = [n for n in got if n.startswith("leaf")]
    assert len(leaves) <= 20                                                       # top neighbours only
    assert got["hub"] > max(got[n] for n in leaves)                                # fan-out damping at the hub
    assert active(mind, "lucy", now)["leaf0"] > got.get("leaf0", 0)               # a low fan-out path spreads more
    settings(mind__stoplist=["hub"])
    mind.inject("luke", ["x"], now=now)
    before = set(active(mind, "luke", now))
    mind.db.execute("DELETE FROM activation WHERE voice='luke'")
    mind.inject("luke", ["x"], now=now)
    mind.tick(now)
    assert set(active(mind, "luke", now)) == {"x"} and len(before) > 2            # a stoplisted hub: never lit, never passed
    later = now+60*30*10                                                           # decay: exp(-10) is under the floor
    mind.tick(later)
    assert active(mind, "lucy", later) == {}


def journal(state, source, kind, text, pane=None):
    with state:
        ident = lucy_journal.record_now(state, source, kind, text, key=pane, refs={"pane": pane} if pane else None)
    return {"topic": f"journal.{source}", "payload": {"id": ident}}


def test_working_set_per_voice_differs(mind, state):
    machine(state)
    mind.resync(["workloads", "system_jobs"])
    mind.ingest(journal(state, "lucy-claude", "request", "why is postgres on port 5432 slow", pane="C"))
    mind.ingest(journal(state, "lucy-claude", "request", "plan: tidy /etc/hosts entries", pane="CC"))
    mind.tick()
    lucy, luke = mind.active("lucy"), mind.active("luke")
    assert {"process:42", "port:tcp:5432"} <= {i["id"] for i in lucy}
    assert "path:/etc/hosts" in {i["id"] for i in luke} and "path:/etc/hosts" not in {i["id"] for i in lucy}
    assert set(lucy[0]) >= {"id", "kind", "label", "line", "pointers"}
    port = next(i for i in lucy if i["id"] == "port:tcp:5432")
    assert "listens on port 5432/tcp" in port["line"]
    assert any(i["kind"] == "episode" for i in luke)
    assert mind.working_set("lucy") == mind.working_set("luke") == []   # none of it is an idea: nothing in mind
    said = graph_help.idea(state, "Postgres is slow because its volume is full", about="port:tcp:5432")
    mind.tick()
    assert said not in {i["id"] for i in mind.working_set("luke")}
    mind.ingest(journal(state, "lucy-claude", "request", "why is postgres on port 5432 slow", pane="C"))
    mind.tick()
    (held,) = mind.working_set("lucy")   # what moves a thing reaches the idea about it
    assert held["id"] == said and held["line"] == "Postgres is slow because its volume is full"
    text = mind.render("lucy", 200)
    assert len(text.encode()) <= 200 and text.startswith("- ")


def test_share_injects_reduced_gain(mind, state, settings):
    settings(mind__share_gain=0.3)
    with mind.db:
        mind.node("process:1", "entity", "launchd (pid 1)")
    mind.inject("lucy", ["process:1"])
    eid = mind.share("lucy", "luke", ["process:1"], "worth a look")
    row = state.execute("SELECT id, at, topic, source, payload FROM events WHERE id=?", (eid,)).fetchone()
    assert row[2] == "mind.share"
    mind.ingest({"id": row[0], "at": row[1], "topic": row[2], "source": row[3], "payload": json.loads(row[4])})
    item = next(i for i in mind.active("luke") if i["id"] == "process:1")
    assert item["a"] == pytest.approx(0.3, abs=1e-3) and item["tag"] == "from lucy"
    assert next(i for i in mind.active("lucy") if i["id"] == "process:1")["a"] == pytest.approx(1.0, abs=1e-3)
    with pytest.raises(ValueError):
        mind.share("lucy", "lucy", ["process:1"], "echo")
    settings(mind__gain=1.0, mind__inject_form="add")   # plan 46 T10a: a task's surprise σ scales its gain g·(0.3 + 0.7·σ)
    with mind.db:
        for pid in (2, 3):
            mind.node(f"process:{pid}", "entity", f"worker (pid {pid})")
    with mind.db:
        mind.node("process:4", "entity", "worker (pid 4)")
    for pid, extra in ((2, {"surprise": 0.0}), (3, {}), (4, {"surprise": "high"})):   # not a number: the base gain
        mind.ingest({"topic": "task.finished", "payload": {"run": "r", "name": "summ", "state": "done", "why": f"pid {pid}", **extra}})
    got = {i["id"]: i["a"] for i in mind.active("lucy")}
    assert got["process:2"] == pytest.approx(0.3, abs=1e-3) and got["process:3"] == got["process:4"] == pytest.approx(1.0, abs=1e-3)


def test_prune_keeps_the_cap(mind, settings):
    """A store over mind.max_mb shrinks under it: oldest and weakest first, what the collector shows now kept."""
    now = 1000.0
    with mind.db:
        for i in range(3000):
            mind.node(f"n{i}", "entity", f"node {i} "+"x"*80, now=now+i, jobs=["workloads"] if i < 100 else [])
            mind.edge(f"n{i}", f"n{(i+1) % 3000}", "runs", "test", now)
            mind.edge(f"n{i}", f"n{(i+7) % 3000}", "co_occurs", "mind", now, created_by="mind", hebbian=True)
        mind.db.execute("UPDATE main.edges SET valid_to=? WHERE kind='runs' AND rowid % 2 = 0", (now+1,))
    before = mind.used_mb()
    settings(mind__max_mb=0.25, mind__prune_batch=200, mind__edge_half_life_days=3650)
    assert before > 0.25
    assert mind.prune(now+2) > 0
    assert mind.used_mb() <= 0.25
    assert not mind.db.execute("SELECT 1 FROM edges WHERE valid_to IS NOT NULL").fetchone()     # closed edges went first
    shown = mind.db.execute("SELECT COUNT(*) FROM nodes WHERE json_array_length(json_extract(meta,'$.jobs'))>0").fetchone()[0]
    assert shown == 100                                                                       # what the collector shows now stays


def test_soft_edges_decay_and_are_pruned(mind, settings):
    settings(mind__edge_half_life_days=1.0, mind__prune_weight=0.1, mind__association_rate=0.2)
    day = 86400.0
    with mind.db:
        for n in ("a", "b", "c", "d"):
            mind.node(n, "entity", n, now=0.0)
        mind.edge("a", "b", "predicts", "mind", 0.0, created_by="mind", hebbian=True)   # weight 0.2, soft
        mind.edge("c", "d", "runs", "collector:x", 0.0)                # a fact: never decays
    assert mind.neighbours("a", now=day)[0][0][1] == pytest.approx(0.1)   # halved after one half-life
    with mind.db:
        mind.edge("a", "b", "predicts", "mind", day, created_by="mind", hebbian=True)   # again: decayed, then learnt
    w, seen = mind.db.execute("SELECT weight, seen FROM edges WHERE kind='predicts'").fetchone()
    assert w == pytest.approx(0.1+0.2*0.9) and seen == day
    mind.prune(day)
    assert mind.db.execute("SELECT 1 FROM edges WHERE kind='predicts'").fetchone()            # still above the floor
    mind.prune(day+2*day)                                                                     # 0.28 → 0.07 < 0.1
    assert not mind.db.execute("SELECT 1 FROM edges WHERE kind='predicts'").fetchone()
    assert mind.db.execute("SELECT 1 FROM edges WHERE kind='runs'").fetchone()


def test_gone_nodes_cleared_after_retention(mind, state, settings):
    settings(mind__gone_days=1.0)
    machine(state)
    mind.resync(["workloads"])
    machine(state, tcp=False)
    mind.resync(["workloads"])
    gone_at = json.loads(mind.db.execute("SELECT meta FROM nodes WHERE id='port:tcp:5432'").fetchone()[0])["gone"]
    mind.inject("lucy", ["port:tcp:5432"], now=gone_at)
    mind.prune(gone_at+3600)
    assert mind.db.execute("SELECT 1 FROM nodes WHERE id='port:tcp:5432'").fetchone()        # inside the retention window
    mind.prune(gone_at+2*86400)
    assert not mind.db.execute("SELECT 1 FROM nodes WHERE id='port:tcp:5432'").fetchone()
    assert not mind.db.execute("SELECT 1 FROM edges WHERE 'port:tcp:5432' IN (src, dst)").fetchone()
    assert not mind.db.execute("SELECT 1 FROM activation WHERE node='port:tcp:5432'").fetchone()
    assert mind.db.execute("SELECT 1 FROM nodes WHERE id='process:42'").fetchone()           # still shown: kept


def test_mind_file_private():
    db = lucy_mind.connect()
    db.close()
    assert oct(lucy_mind.path().stat().st_mode & 0o777) == "0o600"


@pytest.mark.slow
@pytest.mark.serial
def test_tick_under_50ms_at_10k_nodes(mind):
    rnd, now = random.Random(7), 10_000.0
    with mind.db:
        mind.db.executemany("INSERT INTO main.nodes VALUES(?,?,?,?,?,?,?)",
                            [(f"n{i}", "entity", f"node {i}", "", now, now, "{}") for i in range(10_000)])
        mind.db.executemany("INSERT OR IGNORE INTO main.edges(src, dst, kind, weight, source, confidence, valid_from, valid_to, "
                            "created_by, rel, text, seen, status, pinned) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            [(f"n{rnd.randrange(10_000)}", f"n{rnd.randrange(10_000)}", "co_occurs", rnd.random(), "test", 1.0,
                              now, None, "test", None, "", now, None, 0) for _ in range(30_000)])
    mind.inject("lucy", [f"n{i}" for i in range(10)], now=now)
    mind.inject("luke", [f"n{i}" for i in range(10, 20)], now=now)
    began = time.perf_counter()
    mind.tick(now)
    took = time.perf_counter()-began
    assert took < 0.05, took
    assert len(mind.active("lucy", now=now)) > 10


def test_mind_loop_follows_the_bus(state):
    import threading
    stop = threading.Event()
    loop = lucy_mind.Loop(stop)
    loop.start()
    try:
        assert loop.ready.wait(10)
        journal(state, "lucy-claude", "request", "check /etc/hosts please", pane="CC")
        end = time.monotonic()+15
        while time.monotonic() < end:
            db = lucy_mind.connect()
            try:
                if db.execute("SELECT 1 FROM activation WHERE voice='luke' AND node='path:/etc/hosts'").fetchone():
                    break
            finally:
                db.close()
            stop.wait(.1)
        else:
            pytest.fail("the mind loop never ingested the journal entry")
        loop.recalled("lucy", [{"id": "path:/etc/hosts"}])   # from the recall socket's thread: applied on the loop's
        end = time.monotonic()+10
        while time.monotonic() < end:
            db = lucy_mind.connect()
            try:
                if db.execute("SELECT 1 FROM activation WHERE voice='lucy' AND node='path:/etc/hosts'").fetchone():
                    break
            finally:
                db.close()
            stop.wait(.1)
        else:
            pytest.fail("a recall never reached the voice's activation")
    finally:
        stop.set()
        loop.join(10)
    assert not loop.is_alive()


def test_loop_survives_a_failing_tick(monkeypatch, settings):
    import threading
    settings(mind__tick_seconds=0.05, mind__retry_seconds=0.05, mind__retry_max_seconds=0.1)
    calls, real = [], lucy_mind.Mind.tick

    def flaky(self, now=None):
        calls.append(1)
        if len(calls) == 1:
            raise lucy_mind.sqlite3.OperationalError("database is locked")
        return real(self, now)
    monkeypatch.setattr(lucy_mind.Mind, "tick", flaky)
    stop = threading.Event()
    loop = lucy_mind.Loop(stop)
    loop.start()
    try:
        end = time.monotonic()+15
        while len(calls) < 4 and time.monotonic() < end:
            stop.wait(.05)
        assert len(calls) >= 4 and loop.is_alive()                     # later ticks ran: the error did not end the loop
        assert loop.status() == "running" and "database is locked" in loop.error
    finally:
        stop.set()
        loop.join(10)
    assert loop.status().startswith("stopped (")


def test_loop_stopped_shows_its_reason(monkeypatch):
    import threading
    monkeypatch.setattr(lucy_mind.Loop, "_start", lambda self: (_ for _ in ()).throw(KeyboardInterrupt("gone")))
    loop = lucy_mind.Loop(threading.Event())
    loop.start()
    loop.join(10)
    assert loop.status() == "stopped (KeyboardInterrupt: gone)"


def test_hypothesis_cap_retires_weakest_and_respects_config(state, settings):
    import fnmatch
    import lucytop.core.config as lucy_config
    for key, value in (("max", 2000), ("max_per_voice", 1000), ("min_conf", 0.2)):   # defaults, editable in Settings
        assert lucy_config.get(f"thought.hypotheses.{key}") == value
        entry = lucy_config.schema()[f"lucytop.yaml:thought.hypotheses.{key}"]
        assert lucy_config.validate_value(entry, value) == value
        assert not any(fnmatch.fnmatchcase(f"lucytop.yaml:thought.hypotheses.{key}", d) for d in lucy_config.DENIED)
        assert f"`thought.hypotheses.{key}`" in (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    settings(thought__hypotheses__max=4, thought__hypotheses__max_per_voice=3, thought__hypotheses__min_conf=0.2)
    held = {("h", "about", "x5")}                       # an open plan, chain or Decision refers to it
    m = lucy_mind.Mind(state=state, held=lambda: held)
    try:
        def guess(voice, dst, conf, at):
            return m.edge("h", dst, "about", voice, at, confidence=conf, created_by=voice, status="hypothesis")
        with m.db:
            for n in ("h", "x1", "x2", "x3", "x4", "x5", "y1", "y2"):
                m.node(n, "entity", n, now=0.0)
            assert not guess("lucy", "x1", 0.1, 1.0)    # under min_conf: not kept at all
            guess("lucy", "x1", 0.9, 1.0)
            guess("lucy", "x2", 0.3, 2.0)               # equal strength, older: goes first
            guess("lucy", "x3", 0.3, 3.0)
            m.pin("h", "x2", "about")                   # pinned: exempt
            guess("lucy", "x4", 0.5, 4.0)               # lucy over max_per_voice 3: the weakest unpinned, x3, retires
            guess("lucy", "x5", 0.25, 5.0)        # held by a plan: exempt; lucy over again, x4 (0.5) retires
        def open_(): return {r[0] for r in m.db.execute("SELECT dst FROM edges WHERE status='hypothesis' AND valid_to IS NULL")}
        assert open_() == {"x1", "x2", "x5"}
        retired = m.db.execute("SELECT dst, valid_to FROM edges WHERE status='retired' ORDER BY dst").fetchall()
        assert [r[0] for r in retired] == ["x3", "x4"] and all(r[1] is not None for r in retired)   # kept, never deleted
        assert "x3" not in [n for n, _ in m.neighbours("h", now=6.0)[0]]                              # out of the mind
        with m.db:
            guess("luke", "y1", 0.8, 6.0)
            guess("luke", "y2", 0.4, 7.0)               # total over max 4: the weakest unexempt across voices, y2, retires
        assert open_() == {"x1", "x2", "x5", "y1"}
        assert m.hypotheses() == {"count": 4, "max": 4, "per_voice": {"lucy": 3, "luke": 1}, "max_per_voice": 3, "retired": 3}
        settings(thought__hypotheses__max=10, thought__hypotheses__max_per_voice=10, thought__hypotheses__min_conf=0.2)
        with m.db:
            assert m.cap_hypotheses(8.0) == 0           # a larger cap retires nothing (and brings nothing back)
        settings(thought__hypotheses__max=10, thought__hypotheses__max_per_voice=10, thought__hypotheses__min_conf=0.85)
        with m.db:
            assert m.cap_hypotheses(9.0) == 1           # a raised min_conf: y1 (0.8) goes; pinned x2, held x5 stay
        assert open_() == {"x1", "x2", "x5"}
    finally:
        m.close()


def test_pruning_a_node_keeps_exempt_hypotheses(state, settings):
    settings(mind__gone_days=1.0)
    m = lucy_mind.Mind(state=state, held=lambda: {("h", "about", "b")})
    try:
        with m.db:
            for n in ("h", "a", "b", "c"):
                m.node(n, "entity", n, now=0.0, gone=1.0)   # all gone long ago: due to be pruned
            for dst in ("a", "b", "c"):
                m.edge("h", dst, "about", "lucy", 1.0, confidence=0.5, created_by="lucy", status="hypothesis")
            m.pin("h", "a", "about")
        m.prune(10*86400.0)
        rows = dict(m.db.execute("SELECT dst, status FROM edges WHERE valid_to IS NULL").fetchall())
        assert rows == {"a": "hypothesis", "b": "hypothesis"}               # pinned and held: not retired
        assert m.db.execute("SELECT status FROM edges WHERE dst='c'").fetchone()[0] == "retired"
        assert {r[0] for r in m.db.execute("SELECT id FROM nodes")} == {"h", "a", "b"}   # their nodes stay
    finally:
        m.close()


# -- the mind graph (design 32 §14, plan 29 Tasks 11-12) -------------------------------------------------------------

def graph_mind(mind, state):
    machine(state)
    mind.ingest({"topic": "state.changed.system_jobs", "payload": {"count": 2}})
    mind.resync(["workloads"])
    mind.node('idea:a "quoted" <b>|x', "idea", 'a "quoted" <b>|x')
    mind.edge("process:42", 'idea:a "quoted" <b>|x', "statement", "voice", created_by="luke", rel="slows_down",
              status="hypothesis", confidence=0.5)
    mind.inject("lucy", ["process:42", "port:tcp:5432", "service:com.example.db", 'idea:a "quoted" <b>|x'])
    mind.inject("lucy", ["port:tcp:5433"], 0.3, tag="from luke")
    return mind


def check_mermaid(text):
    """A small structural check of the flowchart Mermaid accepts: a header, node lines with quoted labels free of the
    characters that break them, and edges only between declared nodes."""
    import re
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    assert lines[0] in ("flowchart LR", "flowchart TD")
    nodes, edges = set(), []
    for line in lines[1:]:
        if m := re.fullmatch(r'(n\d+)\["([^"<>|\n]*)"\](?::::(\w+))?', line):
            nodes.add(m.group(1))
        elif m := re.fullmatch(r'(n\d+) (-->|-\.->|--x) ?\|([^|"<>\n]*)\| ?(n\d+)', line):
            edges.append((m.group(1), m.group(4)))
        elif re.fullmatch(r"classDef \w+ [\w:#;,.-]+", line):
            pass
        else:
            raise AssertionError(f"not Mermaid: {line!r}")
    assert all(a in nodes and b in nodes for a, b in edges)
    return nodes, edges


def test_mind_graph_mermaid_valid(mind, state):
    graph_mind(mind, state)
    nodes, edges = mind.graph("lucy")
    text = lucy_mind.mermaid(nodes, edges)
    declared, drawn = check_mermaid(text)
    assert len(declared) == len(nodes) and drawn
    assert "-.->|slows_down|" in text                       # a hypothesis is dashed
    assert "-->|listens_on|" in text                        # a fact is solid
    assert "from luke" in text                              # the other voice's shared item is tagged
    assert len(mind.graph("lucy", n=2)[0]) == 2             # top mind.graph_nodes
    around, _ = mind.graph(around="port:tcp:5432", hops=1)
    assert {"port:tcp:5432", "process:42"} <= {n["id"] for n in around} and \
        'idea:a "quoted" <b>|x' not in {n["id"] for n in around}
    texts = lucy_mind.compact(edges)
    assert any(t.startswith("postgres (pid 42) listens_on port 5432/tcp") for t in texts)


def test_mind_export_formats(mind, state):
    import xml.etree.ElementTree as ET
    graph_mind(mind, state)
    mind.node("entity:secret", "entity", "token ghp_" + "a"*36)
    nodes, edges = mind.graph()                             # no voice, no node: the whole graph
    assert {"process:42", "entity:secret"} <= {n["id"] for n in nodes}
    out = {fmt: "\n".join(lucy_mind.export(nodes, edges, fmt)) for fmt in lucy_mind.FORMATS}
    assert set(out) == {"mermaid", "cypher", "graphml", "json"}
    for text in out.values():
        assert "ghp_"+"a"*36 not in text
    check_mermaid(out["mermaid"])
    got = json.loads(out["json"])
    assert {n["id"] for n in got["nodes"]} == {n["id"] for n in nodes} and len(got["edges"]) == len(edges)
    root = ET.fromstring(out["graphml"])
    ns = {"g": "http://graphml.graphdrawing.org/xmlns"}
    assert len(root.findall(".//g:node", ns)) == len(nodes) and len(root.findall(".//g:edge", ns)) == len(edges)
    cypher = out["cypher"].splitlines()
    assert sum(l.startswith("CREATE (") for l in cypher) == len(nodes)
    assert sum(l.startswith("MATCH ") for l in cypher) == len(edges) and all(l.endswith(";") for l in cypher)
    assert "\\'" in out["cypher"] or '"quoted"' in out["cypher"]
    before = mind.db.total_changes
    list(lucy_mind.export(nodes, edges, "json"))
    assert mind.db.total_changes == before                 # read-only


def test_mind_cli_graph_and_export(mind, state, capsys):
    import argparse
    graph_mind(mind, state)
    mind.close()
    import lucytop.knowledge.recall as lucy_recall
    parser = argparse.ArgumentParser()
    lucy_recall.add_flags(parser)   # --mind lives with --recall and --knowledge
    lucy_mind.add_flags(parser)
    for argv, want in ((["--mind", "graph"], "flowchart"), (["--mind", "graph", "--text"], "listens_on port 5432/tcp"),
                       (["--mind", "export", "--format", "cypher"], "CREATE ("),
                       (["--mind", "graph", "--voice", "luke"], "flowchart")):
        args = parser.parse_args(argv)
        assert lucy_mind.wanted(args) and lucy_mind.run_cli(args) == 0, argv
        assert want in capsys.readouterr().out
    assert lucy_mind.run_cli(parser.parse_args(["--mind", "bogus"])) == 2


def test_mind_view_written(mind, state):
    graph_mind(mind, state)
    path = lucy_mind.write_graph_view(mind)
    text = path.read_text()
    assert path.name == "mind.md" and "## lucy" in text and "## luke" in text and "```mermaid" in text
    assert (path.stat().st_mode & 0o777) == 0o600


# Plan 35 T4: anticipation and semantic jumps (design 26 §4.7, design 33 §F.5) ------------------------------------------

def _concepts(m, names, links=()):
    with m.db:
        for name in names:
            m.node(f"concept:{name}", "concept", name)
        for a, b in links:
            m.edge(f"concept:{a}", f"concept:{b}", "co_occurs", "mind", created_by="mind")


def _activation(m, voice):
    return {n: a for n, a in m.db.execute("SELECT node, a FROM activation WHERE voice=?", (voice,))}


def test_anticipated_tier_capped_and_used_rate(state, settings):
    settings(mind__anticipate=3, mind__anticipate_hits=2)
    hits = {f"c{i}": [(f"doc:{i}:{j}", 0.9-0.1*j) for j in range(3)] for i in range(6)}
    m = lucy_mind.Mind(state=state, similar=lambda text, k: hits.get(text, [])[:k])
    try:
        _concepts(m, [f"c{i}" for i in range(6)], [("c0", f"c{i}") for i in range(1, 6)])
        m.inject("lucy", ["concept:c0"])
        before = m.db.execute("SELECT * FROM activation ORDER BY voice, node").fetchall()
        got = m.anticipate("lucy")
        assert m.db.execute("SELECT * FROM activation ORDER BY voice, node").fetchall() == before   # a prediction only
        assert got[0] == "doc:0:0" and 0 < len(got) <= 3 and all(r.startswith("doc:") for r in got)
        rows = m.db.execute("SELECT voice, ref, score, used FROM anticipated").fetchall()
        assert sorted(r[1] for r in rows) == sorted(got) and all(r[0] == "lucy" and 0 <= r[2] <= 1 and r[3] == 0 for r in rows)
        assert m.anticipation_rate("lucy") == 0.0 and m.anticipation_rate("luke") is None
        assert m.mark_used("lucy", [got[0], "doc:never"]) == 1
        assert m.mark_used("lucy", [got[0]]) == 0          # a used item counts once
        assert m.anticipation_rate("lucy") == pytest.approx(1/len(got)) and m.anticipation_rate() == pytest.approx(1/len(got))
        for _ in range(4):                                  # predictions replace the open tier, never grow it past the cap
            m.anticipate("lucy")
        assert m.db.execute("SELECT COUNT(*) FROM anticipated WHERE voice='lucy'").fetchone()[0] <= 3
        with pytest.raises(ValueError):
            m.anticipate("nobody")
    finally:
        m.close()
    plain = lucy_mind.Mind(state=state)                     # keyword only (no engine): the predicted nodes themselves
    try:
        plain.inject("luke", ["concept:c0"])
        assert plain.anticipate("luke")[0] == "concept:c0"
    finally:
        plain.close()


def test_jump_reaches_unlinked_similar_node(state, settings):
    near = {"seed": [("concept:far", 0.9), ("concept:linked", 0.95), ("concept:low", 0.3), ("concept:nowhere", 0.99),
                     ("concept:seed", 1.0)]}
    calls = []
    m = lucy_mind.Mind(state=state, similar=lambda text, k: calls.append((text, k)) or near.get(text, [])[:k])
    try:
        _concepts(m, ["seed", "far", "linked", "low"], [("seed", "linked")])
        m.inject("lucy", ["concept:seed"])
        m.tick()
        act = _activation(m, "lucy")
        assert act.get("concept:far", 0) > 0                         # reached with no recorded link
        assert "concept:low" not in act and "concept:nowhere" not in act   # under mind.thresholds.fast.jump_similar; no node
        assert set(m.jumps["lucy"]) == {"concept:far"} and not m.jumps["luke"]   # a linked node is spread to, never jumped
        assert all(k <= 5 for _, k in calls) and len(calls) <= lucy_mind.setting("jump_nodes")
        assert not _activation(m, "luke")                            # no input, no jump
        calls.clear()
        m.tick()                                                     # no new input: no jump (and no embedding)
        assert not calls
        settings(mind__jump_nodes=0)
        m.inject("luke", ["concept:seed"])
        m.tick()
        assert not calls and "concept:far" not in _activation(m, "luke")
    finally:
        m.close()


def test_used_jump_becomes_similar_edge(state):
    m = lucy_mind.Mind(state=state, similar=lambda text, k: [("concept:far", 0.9)] if text == "seed" else [])
    try:
        _concepts(m, ["seed", "far"])
        m.inject("lucy", ["concept:seed"])
        m.tick()
        assert not open_edges(m, "similar")
        m.mark_used("lucy", ["concept:far"])
        row = m.db.execute("SELECT src, dst, weight, confidence, created_by, status FROM edges WHERE kind='similar'").fetchone()
        assert row == ("concept:seed", "concept:far", pytest.approx(lucy_mind.setting("association_rate")), pytest.approx(0.9), "engine",
                       None)   # learnt (starts at the association rate, its cosine the confidence); soft, never a fact
        m.inject("lucy", ["concept:seed"])
        m.tick()                                                     # now linked: spread along the edge, not jumped
        assert "concept:far" not in m.jumps["lucy"]
        assert m.ingest({"topic": "mind.jump", "payload": {"src": "concept:seed", "dst": "concept:ghost", "score": 0.99}}) == []
        assert m.ingest({"topic": "mind.jump", "payload": {"src": "concept:seed", "dst": "concept:far", "score": 0.1}}) == []
    finally:
        m.close()


# -- design 37 R5 and R6: hubs, the hook's working memory at 100k nodes, the tick rate ---------------------------------

def test_hub_damping_and_degree_cap(mind, settings):
    settings(mind__degree_cap=5, mind__hub_damping=1.0, mind__spread_min=0.0, mind__hops=1, mind__neighbours=20)
    now = 7000.0
    with mind.db:
        for n in ["hub", "small", "t"]+[f"f{i}" for i in range(20)]:
            mind.node(n, "entity", n, now=now)
        for i in range(19):   # structural facts are never capped: a hub of 20 open edges
            mind.edge("hub", f"f{i}", "runs", "collector", now)
        mind.edge("hub", "t", "runs", "collector", now)
        mind.edge("small", "t", "runs", "collector", now)

    def spread(src):
        mind.db.execute("DELETE FROM activation")
        mind.inject("lucy", [src], gain=1.0, now=now)
        mind.tick(now, jumps=False)
        return dict((n, a) for n, a in mind._top("lucy", 100, now))["t"]
    damped = spread("hub")
    settings(mind__hub_damping=0.0)
    plain = spread("hub")
    assert damped == pytest.approx(plain*5/20)                     # (degree_cap / fan) ** hub_damping
    assert spread("small") > plain                                 # an ordinary node is untouched by hub damping
    linked = ["t"]+[f"f{i}" for i in range(10)]
    with mind.db:   # soft edges stop at degree_cap per node; learning on the old ones goes on
        for i, a in enumerate(linked):
            for b in linked[i+1:]:
                mind.edge(a, b, "predicts", "mind", now, created_by="mind", hebbian=True)
    for n in linked:
        soft = mind.db.execute(f"SELECT COUNT(*) FROM edges WHERE (src=? OR dst=?) AND kind='predicts' AND valid_to IS NULL",
                               (n, n)).fetchone()[0]
        assert 0 < soft <= 5, (n, soft)
    assert mind._degree("f0") == 5


def _big_mind(mind, nodes=100_000, hub_edges=150_000):
    """A synthetic mind: nodes (60% entity, 30% episode, 10% concept), three soft edges each, and one legacy hub
    (written before the degree cap) with hub_edges mentions and a few structural facts."""
    rnd, now = random.Random(7), time.time()
    kinds = ["entity"]*6+["episode"]*3+["concept"]
    rows = {(f"n{i}", f"n{rnd.randrange(nodes)}", "co_occurs") for i in range(nodes) for _ in range(3)}
    rows |= {("n0", f"n{i % nodes}", "mentions" if i < nodes else "co_occurs") for i in range(1, hub_edges)}
    rows |= {("n0", f"n{i}", "runs") for i in range(1, 20)}
    mind.db.execute("BEGIN")   # one transaction (the connection is in autocommit: `with db` alone would not batch)
    try:
        mind.db.executemany("INSERT INTO main.nodes VALUES(?,?,?,?,?,?,?)",
                            [(f"n{i}", kinds[i % 10], f"label {i}", "", now, now, "{}") for i in range(nodes)])
        mind.db.executemany("INSERT OR IGNORE INTO main.edges(src, dst, kind, weight, source, confidence, valid_from, created_by, "
                            "rel, text, seen, status, roles) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            [(s, d, k, 0.5, "mind", 1.0, now-rnd.random()*1000, "mind", k, f"{s} {k} {d}", now,
                              "fact" if k == "runs" else None, None) for s, d, k in rows if s != d])
        mind.db.executemany("INSERT OR REPLACE INTO activation VALUES(?,?,?,?,?)",
                            [("lucy", f"n{i}", 1.0-i/100, now, None) for i in range(40)])
        mind.db.execute("COMMIT")
    except BaseException:
        mind.db.execute("ROLLBACK")
        raise
    return now


@pytest.mark.slow
@pytest.mark.serial
def test_hub_damped_and_working_bounded_at_100k(mind, state, settings):
    import lucytop.core.config as lucy_config
    now = _big_mind(mind)
    for i in range(20):   # what is in mind: ideas, about the hub and its neighbours
        near = graph_help.idea(state, f"The hub may slow part {'abcdefghijklmnopqrst'[i]} of the machine", about=["n0", f"n{i+1}"])
        mind.db.execute("INSERT OR REPLACE INTO activation VALUES('lucy', ?, 1.0, ?, NULL)", (near, now))
    steps = [0]

    def counted(fn):
        steps[0] = 0
        mind.db.set_progress_handler(lambda: steps.__setitem__(0, steps[0]+1), 100)
        try:
            began = time.monotonic()
            got = fn()
            return got, time.monotonic()-began, steps[0]
        finally:
            mind.db.set_progress_handler(None, 0)
    lines, took, with_hub = counted(lambda: mind.render("lucy", 65536, now=now))   # the mind tool's read (doc 51: no longer a slot)
    assert lines and took < float(lucy_config.get("knowledge.hook_wait"))
    mind.db.execute("DELETE FROM activation WHERE node='n0'")
    _, _, without = counted(lambda: mind.render("lucy", 65536, now=now))   # the mind tool's read (doc 51: no longer a slot)
    assert with_hub < 3*without+2000, (with_hub, without)          # the hub's 150k edges are never all read
    near, fan = mind.neighbours("n0", now)
    assert len(near) <= int(lucy_config.get("mind.neighbours")) and fan >= 150_000


def test_tick_rate_capped(mind, settings):
    """design 37 R6: a bus storm (events every 0.5 s) ticks at most once per mind.tick_min_seconds; the events between
    are ingested and spread together on the next tick, and a quiet loop still ticks every mind.tick_seconds."""
    import threading
    settings(mind__tick_min_seconds=2, mind__tick_seconds=15)
    loop = lucy_mind.Loop(threading.Event())
    loop.mind, ticks = mind, []
    real = mind.tick
    mind.tick = lambda *a, **k: ticks.append(1) or real(*a, **k)
    with mind.db:
        mind.node("process:1", "entity", "one", now=time.time())
    now = 1000.0
    for i in range(20):   # 10 s of events
        loop.cycle([{"topic": "mind.share", "payload": {"from": "luke", "to": "lucy", "nodes": ["process:1"], "reason": "x"},
                     "at": time.time()}], now+i*0.5)
    assert 5 <= len(ticks) <= 6                                    # 10 s / 2 s, not 20
    assert not mind.inputs["lucy"] or len(ticks) < 20             # the pending inputs wait for the next tick
    loop.cycle([], now+10+1)
    assert len(ticks) <= 7                                         # the waiting inputs tick once the 2 s are up
    count = len(ticks)
    loop.cycle([], now+12)
    assert len(ticks) == count                                     # quiet: nothing until tick_seconds
    loop.cycle([], now+10+16)
    assert len(ticks) == count+1


@pytest.mark.parametrize("case", ["hysteresis", "owner"])
def test_mind_now(case, mind, state):
    """plan 44 T4d (ToM 4): a voice's current focus follows its working set's top only past mind.now.margin (no flicker
    between near-equal things); the owner's latest line wins at once, for the voices it went to; each change is one
    mind.now act."""
    import threading
    t = time.time()
    margin = float(lucy_mind.setting("now.margin"))
    one, two = (graph_help.idea(state, f"The fan {n} runs louder than usual") for n in ("in front", "behind"))
    with mind.db:
        mind.node("entity:x:loud", "entity", "a thing", now=t)
    mind.inject("lucy", ["entity:x:loud"], gain=1, now=t)   # a thing of the machine is never what a voice is on
    mind.inject("lucy", [one], gain=.5, now=t)
    assert mind.update_now("lucy", now=t) and mind.now_of("lucy")["ref"] == one
    if case == "hysteresis":
        mind.inject("lucy", [two], gain=.5+margin/2, now=t)   # ahead, but not by the margin: kept
        assert not mind.update_now("lucy", now=t) and mind.now_of("lucy")["ref"] == one
        mind.inject("lucy", [two], gain=3*margin, now=t)      # now past it: moves
        assert mind.update_now("lucy", now=t) and mind.now_of("lucy")["ref"] == two
    else:
        import lucytop.plane.chat as lucy_chat
        top = state.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
        lucy_chat.say("@luke look at the fans", "mind", tmux=lambda *a: "")
        loop = lucy_mind.Loop(threading.Event())
        loop.mind = mind
        loop.cycle([{"id": i, "at": at, "topic": tp, "payload": json.loads(p)} for i, at, tp, p in state.execute(
            "SELECT id, at, topic, payload FROM events WHERE id>? ORDER BY id", (top,))], time.monotonic())
        assert mind.now_of("luke")["what"] == "look at the fans" and mind.now_of("luke")["by"] == "owner"
        assert mind.now_of("lucy")["ref"] == one   # the line went to Luke alone
        mind.inject("luke", [two], gain=.2, now=t)
        assert not mind.update_now("luke") and mind.now_of("luke")["by"] == "owner"   # a weak thing never displaces it
    acts = [json.loads(p)["voice"] for p, in state.execute("SELECT payload FROM events WHERE topic='mind.now' ORDER BY id")]
    assert acts == (["lucy", "lucy"] if case == "hysteresis" else ["lucy", "luke"])
