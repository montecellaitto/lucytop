"""Bridge ideas, reflection and concept labels (plan 35 T7, design 26 §4.7 and §4.11, design 33 §F.5): bridges() makes
`idea` nodes with no model; reflection and labels are plan 20 tasks (mind_reflect, mind_label, profile memory_judge) with
daily caps, paused by F12; what the model answers enters only as hypotheses created_by model, and one unknown cited id
rejects the whole answer (counted). Scratch HOME (autouse), a fake gateway; no provider."""
import json
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.reflect as reflect
import lucytop.llm.gateway as lucy_llm
import lucytop.plane.pause as pause
import lucytop.plane.store as store
import lucytop.plane.tasks as tasks

SECRET = "ghp_" + "b"*36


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


@pytest.fixture
def judge(settings):
    """The memory_judge profile (plan 35 K-f, defined in llm.profiles by another task): registered here for the test."""
    profiles = dict(lucy_config.get("llm.profiles"))
    profiles.setdefault("memory_judge", dict(profiles["memory_text"]))
    settings(**{"llm.profiles": profiles})
    return settings


class Call:
    def __init__(self, result):
        self.result = result

    def poll(self):
        return self.result

    def cancel(self):
        pass


@pytest.fixture
def gateway(monkeypatch, judge):
    calls, answer = [], [{}]

    def start(d, run, prompt, payload):
        calls.append({"run": run, "profile": d["profile"], "payload": json.loads(payload)})
        return Call(lucy_llm.Result(json.dumps(answer[0]), {"in_bytes": len(payload), "out_bytes": 10, "truncated": False},
                                    "claude", None, 5, "ok", ""))
    monkeypatch.setattr(tasks, "_start", start)
    runner = tasks.Runner("h")
    runner.calls, runner.answer = calls, lambda body: answer.__setitem__(0, body)
    return runner


def drain(runner, db):
    for _ in range(4):
        runner.step(db)


def cluster(db, cid, members):
    with db:
        lucy_memory._set_meta(db, lucy_memory.CLUSTER+cid, {"c": [1.0, 0.0], "m": list(members)})


def edges(m):
    return [dict(zip(("src", "dst", "kind", "status", "created_by", "valid_to"), r)) for r in
            m.db.execute("SELECT src, dst, kind, status, created_by, valid_to FROM edges ORDER BY rowid")]


def snapshot(m):
    return (m.db.execute("SELECT * FROM nodes ORDER BY id").fetchall(), m.db.execute("SELECT * FROM edges ORDER BY rowid").fetchall())


def test_bridge_idea_without_model(mind, state, monkeypatch):
    monkeypatch.setattr(tasks, "_start", lambda *a: pytest.fail("bridges never call a model"))
    a1, a2 = (lucy_memory.remember(f"nginx reload fails {i}", db=state) for i in range(2))
    b1, b2 = (lucy_memory.remember(f"backup disk full {i}", db=state) for i in range(2))
    cluster(state, "ca", [a1, a2])
    cluster(state, "cb", [b1, b2])
    now = time.time()
    with mind.db:
        for mid in (a1, a2, b1, b2):
            mind._memory(mid, now)
        mind.node("process:42", "entity", "postgres", now=now)
        mind.edge("process:42", f"memory:{a1}", "co_occurs", "mind", now, created_by="mind", hebbian=True)
        mind.edge("process:42", f"memory:{b1}", "co_occurs", "mind", now, created_by="mind", hebbian=True)
        mind.edge(f"memory:{a1}", f"memory:{a2}", "co_occurs", "mind", now, created_by="mind", hebbian=True)
        mind.node("port:tcp:9", "entity", "port 9", now=now)
    mind.inject("lucy", ["process:42", "port:tcp:9"], 1.0, now=now)
    made = reflect.bridges(mind, "lucy", now=now)
    assert len(made) == 2 and all(i.startswith("idea:") for i in made)
    ideas = {r[0]: (r[1], json.loads(r[2])) for r in mind.db.execute("SELECT id, kind, meta FROM nodes WHERE kind='idea'")}
    assert set(ideas) == set(made) and all(meta["status"] == "open" and meta["by"] == "bridge" for _, meta in ideas.values())
    bridge = next(i for i in made if i.startswith("idea:bridge:"))
    assert {e["dst"] for e in edges(mind) if e["src"] == bridge} == {"process:42", f"memory:{a1}", f"memory:{b1}"}
    fresh = next(i for i in made if i.startswith("idea:new:"))
    assert {e["dst"] for e in edges(mind) if e["src"] == fresh} == {"port:tcp:9"}   # highly active, little history
    assert all(e["status"] == "hypothesis" and e["created_by"] == "mind" and e["kind"] == "about"
               for e in edges(mind) if e["src"] in made)
    assert reflect.bridges(mind, "lucy", now=now) == []   # the same working set: no entrants, nothing new
    # an edge between the clusters: process:42 no longer bridges them
    with mind.db:
        mind.edge(f"memory:{a2}", f"memory:{b2}", "similar", "engine", now, created_by="engine")
        mind.db.execute("DELETE FROM meta WHERE key LIKE 'bridge.ws.%'")
        mind.db.execute("DELETE FROM nodes WHERE kind='idea'")
    assert all(not i.startswith("idea:bridge:") for i in reflect.bridges(mind, "lucy", now=now))


def test_reflect_rejects_unknown_citations(mind, state, gateway):
    now = time.time()
    with mind.db:
        mind.node("process:42", "entity", "postgres", now=now)
        mind.node("port:tcp:5432", "entity", "port 5432", now=now)
    before = snapshot(mind)
    body = {"items": [{"kind": "concept", "label": "the database stack", "edges": [{"rel": "about", "to": "process:42"}]},
                      {"kind": "idea", "label": "port moves", "edges": [{"rel": "supports", "to": "process:999"}]}]}
    why = reflect.accept_reflection(body, mind=mind, now=now)
    assert why and "process:999" in why
    assert snapshot(mind) == before and reflect.rejected_citations(mind) == 1   # nothing written, counted
    # through the task runner: the run fails with the reason, nothing written, counted again
    run = tasks.queue(state, "mind_reflect", "test", input={"nodes": [], "edges": []})
    gateway.answer(body)
    drain(gateway, state)
    r = tasks._get(state, run)
    assert r["state"] == "failed" and "process:999" in r["output"]["reason"] and gateway.calls[0]["profile"] == "memory_judge"
    assert snapshot(mind) == before and reflect.rejected_citations(mind) == 2


def test_reflect_writes_hypotheses_only(mind, state, gateway):
    now = time.time()
    with mind.db:
        mind.node("process:42", "entity", "postgres", now=now)
        mind.node("port:tcp:5432", "entity", "port 5432", now=now)
        mind.edge("process:42", "port:tcp:5432", "listens_on", "collector", now)
    facts = [e for e in edges(mind)]
    body = {"items": [{"kind": "concept", "label": f"database stack {SECRET}", "text": "postgres and its port", "status": "fact",
                       "edges": [{"rel": "about", "to": "process:42"}, {"rel": "about", "to": "port:tcp:5432"}]},
                      {"kind": "idea", "label": "the port may move", "edges": [{"rel": "contradicts", "to": "port:tcp:5432"}]}]}
    run = tasks.queue(state, "mind_reflect", "test", input={"nodes": [], "edges": []})
    gateway.answer(body)
    drain(gateway, state)
    assert tasks._get(state, run)["state"] == "done"
    new = [e for e in edges(mind) if e not in facts]
    assert len(new) == 3 and all(e["status"] == "hypothesis" and e["created_by"] == "model" for e in new)
    nodes = {r[0]: (r[1], r[2], json.loads(r[3])) for r in mind.db.execute("SELECT id, kind, label, meta FROM nodes")}
    made = {i: n for i, n in nodes.items() if n[0] in ("concept", "idea")}
    assert sorted(n[0] for n in made.values()) == ["concept", "idea"]
    assert all(n[2]["created_by"] == "model" and SECRET not in n[1] for n in made.values())
    assert edges(mind)[:len(facts)] == facts   # the collector's fact untouched
    # more than three items, an unknown relation or kind: rejected whole, nothing written (not a citation count)
    before = snapshot(mind)
    item = {"kind": "idea", "label": "x", "edges": [{"rel": "about", "to": "process:42"}]}
    assert reflect.accept_reflection({"items": [item]*4}, mind=mind)
    assert reflect.accept_reflection({"items": [{**item, "kind": "fact"}]}, mind=mind)
    assert reflect.accept_reflection({"items": [{**item, "edges": [{"rel": "is", "to": "process:42"}]}]}, mind=mind)
    assert reflect.accept_reflection({"items": []}, mind=mind) is None   # nothing worth saying is fine
    assert snapshot(mind) == before and reflect.rejected_citations(mind) == 0


def test_label_propagation_follows_links(state):
    ids = [lucy_memory.remember(f"memory number {i}", db=state) for i in range(6)]
    cluster(state, "c1", ids[:3])
    cluster(state, "c2", ids[3:5])
    lucy_memory.link(ids[5], ids[3], "about", db=state)   # an unclustered memory linked into c2 joins it
    groups = reflect.propagate(state)
    assert sorted(map(sorted, groups.values())) == sorted([sorted(ids[:3]), sorted(ids[3:])])


def test_labels_one_call_per_changed_cluster(mind, state, gateway, settings):
    settings(**{"mind.label_min": 2})
    a = [lucy_memory.remember(f"nginx reload fails {i}", db=state) for i in range(3)]
    b = [lucy_memory.remember(f"backup disk full {i}", db=state) for i in range(2)]
    cluster(state, "ca", a)
    cluster(state, "cb", b)
    first = reflect.labels(state)
    assert len(first) == 1 and reflect.labels(state) == []   # one run in flight at a time
    gateway.answer({"label": f"nginx reloads {SECRET}", "summary": "reload failures"})
    drain(gateway, state)
    second = reflect.labels(state)
    assert len(second) == 1 and second != first
    drain(gateway, state)
    assert reflect.labels(state) == [] and len(gateway.calls) == 2   # nothing changed: no call
    concepts = {r[0]: r[1] for r in mind.db.execute("SELECT id, label FROM nodes WHERE kind='concept'")}
    assert set(concepts) == {"concept:cluster:ca", "concept:cluster:cb"} and all(SECRET not in l for l in concepts.values())
    about = {(e["src"], e["dst"]) for e in edges(mind) if e["kind"] == "about"}
    assert {("concept:cluster:ca", f"memory:{m}") for m in a} <= about
    assert all(e["status"] == "hypothesis" and e["created_by"] == "model" for e in edges(mind))
    cluster(state, "ca", a+[lucy_memory.remember("nginx reload fails again", db=state)])   # changed: one more call
    assert reflect.labels(state) == ["ca"]
    drain(gateway, state)
    assert reflect.labels(state) == [] and len(gateway.calls) == 3


def test_reflection_budget_and_pause(mind, state, gateway, settings):
    d = tasks.definitions()
    for name, cap in (("mind_reflect", 20), ("mind_label", 10)):
        assert d[name]["profile"] == "memory_judge" and d[name]["budget"]["calls_per_day"] == cap and not d[name]["tools"]
        assert "every" not in d[name]["trigger"] and lucy_config.prompt_meta(name).get("meta") is True
    assert lucy_config.get("mind.reflections_per_day") == 20 and lucy_config.get("mind.labels_per_day") == 10
    now = time.time()
    with mind.db:
        mind.node("process:42", "entity", "postgres", now=now)
    mind.inject("lucy", ["process:42"], 1.0, now=now)
    assert not reflect.want_reflection(mind, now=now)          # nothing new, not idle
    assert reflect.want_reflection(mind, idle=True, now=now)   # idle with a working set not reflected on
    pause.on(state, "cli")
    assert reflect.queue_reflection(mind, state, idle=True, now=now) is None and not tasks.runs(state, "mind_reflect")
    pause.off(state, "cli")
    run = reflect.queue_reflection(mind, state, idle=True, now=now)
    assert run and tasks.runs(state, "mind_reflect")[0]["input"]["input"]["nodes"][0]["id"] == "process:42"
    assert not reflect.want_reflection(mind, idle=True, now=now)   # that working set was reflected on
    gateway.answer({"items": []})
    drain(gateway, state)
    settings(**{"mind.reflections_per_day": 1})
    with mind.db:
        mind.node("process:43", "entity", "nginx", now=now)
    mind.inject("lucy", ["process:43"], 1.0, now=now)
    assert reflect.want_reflection(mind, idle=True, now=now)
    assert reflect.queue_reflection(mind, state, idle=True, now=now) is None   # today's cap reached
    settings(**{"mind.reflections_per_day": 20})
    pause.on(state, "cli")
    run = tasks.queue(state, "mind_reflect", "test", input={"nodes": [], "edges": []})
    drain(gateway, state)
    assert len(gateway.calls) == 1 and tasks._get(state, run)["state"] == "queued"   # paused: no model call


def test_want_reflection_on_queue_and_importance(mind, state, settings):
    settings(**{"mind.reflect_queue": 2, "mind.reflect_importance": 10.0})
    now = time.time()
    with mind.db:
        for i in range(2):
            mind.node(f"process:{i}", "entity", f"p{i}", now=now)
    mind.inject("lucy", ["process:0", "process:1"], 1.0, now=now)
    assert not reflect.want_reflection(mind, now=now)
    settings(**{"mind.bridge_active": 0.5, "mind.bridge_history": 0})
    assert len(reflect.bridges(mind, "lucy", now=now)) == 2
    assert reflect.want_reflection(mind, now=now)   # a full queue of open ideas
    settings(**{"mind.reflect_queue": 10, "mind.reflect_importance": 0.5})
    assert reflect.want_reflection(mind, now=now)   # their activation sum


def test_reflect_tunables_in_schema_and_readme():
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    for key in reflect.TUNABLES:
        entry = schema[f"lucytop.yaml:mind.{key}"]
        assert lucy_config.validate_value(entry, lucy_config.get(f"mind.{key}")) == lucy_config.get(f"mind.{key}")
        assert f"`mind.{key}`" in readme, key


def test_gated_skips_count_toward_no_daily_cap(state):
    """Seam 3 M2 (correction 10): a run the novelty gate skipped does not use up mind.reflections_per_day/labels_per_day."""
    now = time.time()
    with state:
        for i, (st, err) in enumerate((("done", None), ("skipped", tasks.GATE_ERROR), ("failed", "x"))):
            state.execute("INSERT INTO tasks(id,name,state,created,input,error) VALUES(?,?,?,?,?,?)",
                          (f"r{i}", reflect.REFLECT, st, now, "{}", err))
    assert reflect._today(state, reflect.REFLECT, now) == 2
