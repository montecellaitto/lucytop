"""The state of mind (plan 29 Task 10): perceptions from collector rows keyed by identity, valid_to on disappearance,
mention rules, Hebbian co-occurrence, bounded and damped spreading, per-voice working sets, shares. Scratch HOME
(autouse): mind.sqlite3 and state.sqlite3 live in the scratch data folder; no model, no network."""
import json
import random
import time

import pytest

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
    assert edges[("service:com.example.db", "process:42", "runs")] == ("runs", "com.example.db runs postgres (pid 42)")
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


def test_mentions_rules(mind, state):
    machine(state)
    mind.resync(["workloads", "system_jobs"])
    got = mind.mentions("restarted pid 42 and pid 999, port 5432 busy, edited /etc/hosts, mind.eta tuned, "
                        "com.example.db reloaded, postgres slow, nosuch.key.here and port 1")
    assert {"process:42", "port:tcp:5432", "path:/etc/hosts", "setting:mind.eta", "service:com.example.db"} <= set(got)
    assert "process:999" not in got and not any(g.startswith("setting:nosuch") for g in got)   # unresolved stay words
    assert mind.mentions("token ghp_abcdefghijklmnopqrstuvwxyz0123456789 at /tmp/x/ghp_abcdefghijklmnopqrstuvwxyz0123456789") == [] or \
        all("ghp_abcdefghij" not in g for g in mind.mentions("/tmp/x/ghp_abcdefghijklmnopqrstuvwxyz0123456789"))


def test_cooccurs_hebbian(mind, settings):
    settings(mind__eta=0.2)
    with mind.db:
        for n in ("a", "b", "c"):
            mind.node(n, "entity", n)
        mind.cooccur(["a", "b"], now=1000.0)
    w = mind.db.execute("SELECT weight FROM edges WHERE src='a' AND dst='b' AND kind='co_occurs'").fetchone()[0]
    assert w == pytest.approx(0.2)
    with mind.db:
        mind.cooccur(["b", "a"], now=1001.0)
    w2 = mind.db.execute("SELECT weight FROM edges WHERE src='a' AND dst='b' AND kind='co_occurs'").fetchone()[0]
    assert w2 == pytest.approx(0.2+0.2*0.8)
    with mind.db:
        mind.cooccur(["c"], now=1000.0+10_000)                 # outside the window, no shared episode: no link
    assert not mind.db.execute("SELECT 1 FROM edges WHERE 'c' IN (src, dst)").fetchone()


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
    return {r["id"]: r["a"] for r in mind.working_set(voice, n=500, now=now)}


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
    lucy, luke = mind.working_set("lucy"), mind.working_set("luke")
    assert {"process:42", "port:tcp:5432"} <= {i["id"] for i in lucy}
    assert "path:/etc/hosts" in {i["id"] for i in luke} and "path:/etc/hosts" not in {i["id"] for i in lucy}
    assert set(lucy[0]) >= {"id", "kind", "label", "line", "pointers"}
    port = next(i for i in lucy if i["id"] == "port:tcp:5432")
    assert "listens on port 5432/tcp" in port["line"]
    assert any(i["kind"] == "episode" for i in luke)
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
    item = next(i for i in mind.working_set("luke") if i["id"] == "process:1")
    assert item["a"] == pytest.approx(0.3, abs=1e-3) and item["tag"] == "from lucy"
    assert next(i for i in mind.working_set("lucy") if i["id"] == "process:1")["a"] == pytest.approx(1.0, abs=1e-3)
    with pytest.raises(ValueError):
        mind.share("lucy", "lucy", ["process:1"], "echo")


def test_prune_keeps_the_cap(mind, settings):
    now = 1000.0
    with mind.db:
        for i in range(3000):
            mind.node(f"n{i}", "entity", f"node {i} "+"x"*80, now=now)
            mind.edge(f"n{i}", f"n{(i+1) % 3000}", "runs", "test", now)
        mind.db.execute("UPDATE edges SET valid_to=? WHERE rowid % 2 = 0", (now+1,))
    settings(mind__max_mb=0.2, mind__prune_batch=200)
    dropped = mind.prune(now+2)
    assert dropped > 0
    assert mind.db.execute("SELECT COUNT(*) FROM edges WHERE valid_to IS NULL").fetchone()[0] == 1500   # open facts kept


def test_mind_file_private():
    db = lucy_mind.connect()
    db.close()
    assert oct(lucy_mind.path().stat().st_mode & 0o777) == "0o600"


@pytest.mark.slow
@pytest.mark.serial
def test_tick_under_50ms_at_10k_nodes(mind):
    rnd, now = random.Random(7), 10_000.0
    with mind.db:
        mind.db.executemany("INSERT INTO nodes VALUES(?,?,?,?,?,?,?)",
                            [(f"n{i}", "entity", f"node {i}", "", now, now, "{}") for i in range(10_000)])
        mind.db.executemany("INSERT OR IGNORE INTO edges VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            [(f"n{rnd.randrange(10_000)}", f"n{rnd.randrange(10_000)}", "co_occurs", rnd.random(), "test", 1.0,
                              now, None, "test", None, "") for _ in range(30_000)])
    mind.inject("lucy", [f"n{i}" for i in range(10)], now=now)
    mind.inject("luke", [f"n{i}" for i in range(10, 20)], now=now)
    began = time.perf_counter()
    mind.tick(now)
    took = time.perf_counter()-began
    assert took < 0.05, took
    assert len(mind.working_set("lucy", now=now)) > 10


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


def test_mind_tunables_in_schema_and_readme():
    import lucytop.core.config as lucy_config
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    for key, value in lucy_config.get("mind").items():
        entry = schema[f"lucytop.yaml:mind.{key}"]
        assert lucy_config.validate_value(entry, value) == value
        assert f"`mind.{key}`" in readme, key
