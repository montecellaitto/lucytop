"""Statements across LucyTop (plan 29 Task 12, design 32 §5, §12, §15, §16): facts(pattern) over tools, recipes, docs,
the state of mind and memories; the grammar operators chains use, answered only from statements that may act and only
on resolved terms; the held() provider that exempts hypotheses an open plan, chain or Decision refers to from the cap.
Scratch HOME (autouse): every store lives in the scratch data folder; read-only opens never create one."""
import json
import time

import pytest

import lucytop.knowledge.facts as lucy_facts
import lucytop.knowledge.grammar as g
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.llm.tools as lucy_tools
import lucytop.plane.actions as actions
import lucytop.plane.store as store


def doc(id, statements, kind="lucytop"):
    with lucy_library.connect() as db:
        lucy_library.upsert_doc(db, {"id": id, "kind": kind, "source": "lucytop", "ref": id, "title": id, "hard": 1,
                                     "version": "1", "meta": {"statements": statements}}, ["text"])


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


def test_pattern_parsing():
    assert lucy_facts.pattern("{rel: acts_on, obj: service}") == {"rel": "acts_on", "obj": "service"}
    assert lucy_facts.pattern('{"rel": ["is_a", "same_as"], "not": false}') == {"rel": ["is_a", "same_as"], "not": False}
    assert lucy_facts.pattern("{when: was, from: journal}") == {"when": "was", "from": "journal"}
    for bad in ("", "x", "{}", "{rel: }", "[1]", '{"rel": {"a": 1}}', "{" + ", ".join(f"k{i}: v" for i in range(30)) + "}"):
        with pytest.raises(ValueError):
            lucy_facts.pattern(bad)


def test_facts_cover_tools_recipes_docs_mind_and_memories(mind):
    doc("lucytop:config/lucy_runbook.md", ["collector part_of lucytop {from: index:config/lucy_runbook.md, status: fact}"])
    mind.node("process:42", "entity", "postgres (pid 42)")
    mind.node("service:db", "entity", "com.example.db")
    with mind.db:
        mind.edge("service:db", "process:42", "runs", "collector")
    a = lucy_memory.remember("disk is small", source="owner")
    b = lucy_memory.remember("buy a bigger disk", source="owner")
    lucy_memory.link(b, a, "derived_from")
    got = lambda **p: [g.render(s) for s in lucy_facts.find(p)]
    assert got(subj="recall", rel="is_a") == [g.render(s) for s in g.tool_statements({"recall": lucy_tools.CATALOG["recall"]})][:1]
    assert any(line.startswith("lazy_answer has source recall") for line in got(subj="lazy_answer"))
    assert got(subj="collector", rel="part_of") == ["collector part_of lucytop {from: index:config/lucy_runbook.md, status: fact}"]
    assert got(rel="runs", subj="com.example.db") == ["com.example.db runs postgres (pid 42) {from: collector, status: fact}"]
    assert got(rel="derived_from") == [f"{b} derived_from {a}"]
    assert lucy_facts.find({"rel": "runs"}, sources=("tools",)) == []
    assert len(lucy_facts.find({"rel": "is_a"}, limit=3)) == 3


def test_facts_reads_never_create_stores():
    assert lucy_facts.find({"rel": "runs"}, sources=("docs", "mind", "memories")) == []
    assert not lucy_library.path().exists() and not lucy_mind.path().exists() and not store.path().exists()


def test_operators_only_on_acting_statements_and_resolved_terms(mind):
    doc("lucytop:docs/kinds.md", ["postgres is_a database {from: index:docs/kinds.md, status: fact}",
                                  "database is_a datastore {from: index:docs/kinds.md, status: fact}",
                                  "datastore same_as data_store {from: index:docs/kinds.md, status: fact}",
                                  "redis is_a database {from: lucy, status: hypothesis}",
                                  "a1 is_a a2 {from: index:x, status: fact}", "a2 is_a a3 {from: index:x, status: fact}",
                                  "a3 is_a a4 {from: index:x, status: fact}", "a4 is_a a5 {from: index:x, status: fact}",
                                  "a5 is_a a6 {from: index:x, status: fact}", "a6 is_a a7 {from: index:x, status: fact}",
                                  "a7 is_a a8 {from: index:x, status: fact}",
                                  "app.py part_of webapp {from: index:x, status: fact}",
                                  "webapp part_of monorepo {from: index:x, status: fact}",
                                  "box has port 5432 {from: index:x, status: fact, in: host:gpu}",
                                  "box has disk 2TB {from: index:x, status: fact, when: was}",
                                  "speed is fast {of: box, from: index:x, status: fact}"])
    mind.node("process:42", "entity", "postgres (pid 42)")
    mind.node("port:tcp:5432", "entity", "port 5432/tcp")
    with mind.db:
        mind.edge("process:42", "port:tcp:5432", "listens_on", "collector")
        mind.edge("process:42", "port:tcp:9", "listens_on", "collector")
        mind.db.execute("UPDATE main.edges SET valid_to=? WHERE dst='port:tcp:9'", (time.time(),))
    f = lucy_facts.Facts()
    try:
        assert f.kind_of("postgres", "database") and f.kind_of("postgres", "datastore") and f.kind_of("POSTGRES", "data_store")
        assert not f.kind_of("redis", "database")           # a voice's hypothesis never acts
        assert not f.kind_of("mysql", "database")           # unresolved: a plain word, never forced onto an entity
        assert f.kind_of("a1", "a7") and not f.kind_of("a1", "a8")   # at most 6 hops
        assert f.part_of("app.py", "monorepo") and not f.part_of("monorepo", "app.py")
        assert f.has("box", "port 5432", in_="host:gpu") and not f.has("box", "port 5432", in_="host:other")
        assert not f.has("box", "disk 2TB") and f.has("box", "disk 2TB", tense="was")
        assert f.possession("box", "port") == "5432" and f.possession("box", "speed") == "fast"
        assert f.possession("box", "colour") is None
        # mind perceptions: by node id or label; a closed edge only in the past tense
        assert f.relation("process:42", "listens_on", "port 5432/tcp") and f.relation("postgres (pid 42)", "listens_on", "port:tcp:5432")
        assert not f.relation("process:42", "listens_on", "port:tcp:9") and f.relation("process:42", "listens_on", "port:tcp:9", tense="was")
    finally:
        f.close()


def test_about_uses_recall(monkeypatch):
    import lucytop.knowledge.recall as lucy_recall
    monkeypatch.setattr(lucy_recall, "recall", lambda q, kinds=None, k=10, **kw: [
        {"id": "c1", "ref": "man:lsof", "title": "lsof(8)", "text": "", "kind": "manual"}] if "ports" in q else [])
    f = lucy_facts.Facts()
    assert f.about("man:lsof", "list listening ports") and f.about("lsof(8)", "which ports") and not f.about("man:ls", "ports")
    assert not f.about("man:lsof", "colours")


def test_held_exempts_hypotheses_referenced_by_decisions_chains_and_open_tasks(mind, state, settings):
    settings(**{"thought.hypotheses.max": 1, "thought.hypotheses.max_per_voice": 1000})
    for n in ("entity:a", "entity:b", "entity:c", "entity:d", "entity:e", "entity:f", "entity:g", "entity:h"):
        mind.node(n, "entity", n.split(":")[1]+" thing")
    with state:
        aid = actions.propose(state, "tool", "check a", "safe", "lucy", {"why": "a suspects b: entity:a -> entity:b"})
        state.execute("INSERT INTO documents(id,kind,ref,host,at,text,meta) VALUES('chain:x','chain','x','h',0,?,'{}')",
                      ("steps:\n- if: \"${x} has 'c thing slows_down d thing'\"\n",))
        state.execute("INSERT INTO tasks(id,name,state,created,input) VALUES('r1','plan','queued',0,?)",
                      (json.dumps({"why": "e thing slows_down f thing"}),))
        state.execute("INSERT INTO tasks(id,name,state,created,input) VALUES('r2','plan','done',0,?)",
                      (json.dumps({"why": "entity:g entity:h"}),))
    with mind.db:
        for src, dst in (("entity:a", "entity:b"), ("entity:c", "entity:d"), ("entity:e", "entity:f"), ("entity:g", "entity:h")):
            mind.edge(src, dst, "slows_down", "lucy", confidence=0.9, created_by="lucy", status="hypothesis", rel="slows_down")
    assert lucy_facts.held(mind) == {("entity:a", "slows_down", "entity:b"), ("entity:c", "slows_down", "entity:d"),
                                     ("entity:e", "slows_down", "entity:f")}
    with mind.db:
        mind.cap_hypotheses()
    open_ = {(r[0], r[1]) for r in mind.db.execute("SELECT src, dst FROM edges WHERE status='hypothesis' AND valid_to IS NULL")}
    assert open_ == {("entity:a", "entity:b"), ("entity:c", "entity:d"), ("entity:e", "entity:f")}   # g -> h retired
    with state:
        actions.decide(state, aid, "reject", "control")
    assert ("entity:a", "slows_down", "entity:b") not in lucy_facts.held(mind)   # a closed Decision holds nothing
