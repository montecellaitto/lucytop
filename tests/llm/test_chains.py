import json
import threading
import time

import pytest
import yaml

import lucytop.llm.chains as chains
import lucytop.llm.tools as tools
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.actions as actions
import lucytop.plane.pause as pause
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as tasks

SECRET = "ghp_" + "a"*36
LT = frozenset({"lucy", "task"})


@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


@pytest.fixture
def calls(monkeypatch):
    """Fake catalog tools (they record their calls): t_list, t_lines, t_echo, t_count (read); t_light (light, lucy);
    t_heavy (heavy); t_secret (read, a secret and more than the cap); t_pause (read, turns F12 on)."""
    seen = []

    def tool(name, fn):
        def run(**kw):
            seen.append((name, kw))
            return fn(**kw)
        run.__name__ = name
        return run
    count = [0]

    def counter():
        count[0] += 1
        return str(count[0])

    def pause_on():
        with lucy_store.connect() as db:
            pause.on(db, "cli")
        return "paused"
    for name, grade, roles, fn in (
            ("t_list", "read", LT, lambda n=3: json.dumps([{"id": i, "name": f"n{i}"} for i in range(int(n))])),
            ("t_lines", "read", LT, lambda: "alpha\nbeta\n\ngamma\n"),
            ("t_echo", "read", LT, lambda text="": str(text)),
            ("t_count", "read", LT, counter),
            ("t_light", "light", frozenset({"lucy"}), lambda: "lit"),
            ("t_heavy", "heavy", LT, lambda path="": f"heavy {path}"),
            ("t_secret", "read", LT, lambda: "token=" + SECRET + " " + "x"*50000),
            ("t_pause", "read", LT, pause_on)):
        monkeypatch.setitem(tools.CATALOG, name, tools.Tool(name, "test tool", grade, roles, tool(name, fn)))
    return seen


def make(steps, role="lucy", inputs=None, name="c1"):
    return chains.load(yaml.safe_dump({"name": name, "purpose": "test", "role": role, "inputs": inputs or {},
                                       "steps": steps}, sort_keys=False))


def run(chain, inputs=None, run_id="r1", **kw):
    with lucy_store.connect() as db:
        return chains.run(chain, inputs or {}, run_id, db=db, **kw)


def test_load_and_validate_ok(calls):
    c = make([{"tool": "t_list", "args": {"n": "${n}"}, "as": "rows"},
              {"if": "${rows} is list and ${n} > 1", "then": [{"set": "ok", "value": "yes"}], "else": [{"stop": "no rows"}]},
              {"for_each": "rows", "as": "item", "do": [{"tool": "t_echo", "args": {"text": "${item.name}"}, "as": "last"}]},
              {"while": "${k} < 2", "do": [{"tool": "t_count", "as": "k"}]},
              {"stop": "done ${last}"}], inputs={"n": 2, "k": 0})
    assert (c.name, c.role, c.inputs) == ("c1", "lucy", {"n": 2, "k": 0})
    assert chains.validate(c, "lucy") == []
    with pytest.raises(ValueError):
        chains.load("- not a mapping")
    with pytest.raises(ValueError):
        chains.load("name: [unclosed")


def test_unknown_tool_refused(calls):
    assert any("nope" in p and "catalog" in p for p in chains.validate(make([{"tool": "nope"}]), "lucy"))
    assert any("t_light" in p for p in chains.validate(make([{"tool": "t_light"}], role="task"), "task"))
    assert any("unknown variable" in p for p in chains.validate(make([{"tool": "t_echo", "args": {"text": "${ghost}"}}]), "lucy"))
    bad = chains.validate(make([{"tool": "t_echo", "bogus": 1}, {"set": "x"}, {"chain_run": "y"}]), "lucy")
    assert len(bad) >= 3
    assert any("never" in p for p in chains.validate(make([{"tool": "chain_run", "args": {"name": "c1"}}]), "lucy"))
    assert any("approve" in p for p in chains.validate(make([{"tool": "approve", "args": {"id": 1, "expect": "x"}}]), "lucy"))
    deep = [{"stop": "x"}]
    for _ in range(4):
        deep = [{"if": "1 == 1", "then": deep}]
    assert any("deeper" in p for p in chains.validate(make(deep), "lucy"))
    assert any("steps" in p for p in chains.validate(make([{"set": "x", "value": "1"}]*51), "lucy"))


def test_task_role_cannot_run_heavy_inline(calls):
    c = make([{"tool": "t_heavy", "args": {"path": "/x"}, "as": "h"}], role="task")
    assert chains.validate(c, "task") == []
    res = run(c)
    assert res.status == "waiting" and res.pending_action and calls == []
    with lucy_store.connect() as db:
        a = actions.get(db, res.pending_action)
    assert (a.kind, a.state, a.risk, a.payload["tool"], a.payload["run"]) == ("tool", "proposed", "spends", "t_heavy", "r1")
    assert any("t_light" in p for p in chains.validate(make([{"tool": "t_light"}], role="task"), "task"))
    lit = run(make([{"tool": "t_light", "as": "x"}]))   # lucy holds light tools: they run inline
    assert lit.status == "done" and lit.vars["x"] == "lit"


def test_if_else_branches(calls):
    c = make([{"if": "${n} > 5", "then": [{"set": "size", "value": "big"}], "else": [{"set": "size", "value": "small ${n}"}]}],
             inputs={"n": 0})
    assert run(c, {"n": 9}).vars["size"] == "big"
    assert run(c, {"n": 2}).vars["size"] == "small 2"
    assert run(c, {"n": "10"}).vars["size"] == "big"       # numbers compare as numbers


def test_for_each_over_json_list_and_lines(calls):
    c = make([{"tool": "t_list", "args": {"n": 3}, "as": "rows"},
              {"for_each": "rows", "as": "item", "do": [{"tool": "t_echo", "args": {"text": "${item.name}"}}]},
              {"tool": "t_lines", "as": "text"},
              {"for_each": "text", "as": "line", "do": [{"tool": "t_echo", "args": {"text": "L ${line}"}}]}])
    res = run(c)
    assert res.status == "done"
    assert [kw["text"] for n, kw in calls if n == "t_echo"] == ["n0", "n1", "n2", "L alpha", "L beta", "L gamma"]


def test_while_stops_at_max_iterations(calls, settings):
    settings(**{"chains.max_iterations": 5})
    res = run(make([{"while": "1 == 1", "do": [{"tool": "t_count", "as": "k"}]}]))
    assert res.status == "failed" and "max_iterations" in res.log[-1]
    assert len([c for c in calls if c[0] == "t_count"]) == 5
    res = run(make([{"while": "${k} < 3", "do": [{"tool": "t_count", "as": "k"}]}], inputs={"k": 0}))
    assert res.status == "done"


def test_max_seconds_ends_run(calls, settings, monkeypatch):
    settings(**{"chains.max_seconds": 120})
    now = [1000.0]

    def clock():
        now[0] += 30
        return now[0]
    monkeypatch.setattr(chains, "_clock", clock)
    res = run(make([{"tool": "t_count"}]*10))
    assert res.status == "failed" and "max_seconds" in res.log[-1]
    assert 0 < len(calls) < 10


def test_heavy_step_creates_decision_and_waits(calls):
    c = make([{"tool": "t_echo", "args": {"text": "a"}}, {"tool": "t_heavy", "args": {"path": "/etc/hosts"}, "as": "h"},
              {"tool": "t_echo", "args": {"text": "${h}"}}])
    res = run(c, run_id="w1")
    assert res.status == "waiting" and [n for n, _ in calls] == ["t_echo"]
    with lucy_store.connect() as db:
        a = actions.get(db, res.pending_action)
    assert a.kind == "tool" and a.payload["chain"] == "c1" and a.source == "chain:c1"
    again = run(c, run_id="w1", resume=res.resume)      # not decided yet: still waiting, nothing ran
    assert again.status == "waiting" and again.pending_action == res.pending_action and len(calls) == 1
    cmd = make([{"tool": "run_command", "args": {"cmd": "ls"}}], role="task")
    res = run(cmd, run_id="w2")
    with lucy_store.connect() as db:
        assert actions.get(db, res.pending_action).kind == "command"


def test_resume_after_approve(calls):
    c = make([{"for_each": "rows", "as": "item", "do": [
                  {"if": "${item} == 'b'", "then": [{"tool": "t_heavy", "args": {"path": "${item}"}, "as": "h"}]},
                  {"tool": "t_echo", "args": {"text": "${item}"}}]}], inputs={"rows": []})
    res = run(c, {"rows": ["a", "b", "c"]}, run_id="w3")
    assert res.status == "waiting" and [kw["text"] for _, kw in calls] == ["a"]
    with lucy_store.connect() as db:
        actions.decide(db, res.pending_action, "approve", "control")
    done = run(c, {"rows": ["a", "b", "c"]}, run_id="w3", resume=res.resume)
    assert done.status == "done" and done.vars["h"] == "heavy b"
    assert [(n, kw.get("text", kw.get("path"))) for n, kw in calls] == [("t_echo", "a"), ("t_heavy", "b"), ("t_echo", "b"),
                                                                      ("t_echo", "c")]
    with lucy_store.connect() as db:
        assert actions.get(db, res.pending_action).state == "done"


def test_rejected_ends_run(calls):
    c = make([{"tool": "t_heavy", "args": {"path": "/x"}}, {"tool": "t_echo", "args": {"text": "after"}}])
    res = run(c, run_id="w4")
    with lucy_store.connect() as db:
        actions.decide(db, res.pending_action, "reject", "control")
    out = run(c, run_id="w4", resume=res.resume)
    assert out.status == "rejected" and calls == []


def test_pause_stops_before_next_step(calls):
    res = run(make([{"tool": "t_echo", "args": {"text": "1"}}, {"tool": "t_pause"}, {"tool": "t_echo", "args": {"text": "2"}}]))
    assert res.status == "paused" and [n for n, _ in calls] == ["t_echo", "t_pause"]
    assert res.resume and res.resume["at"]


def test_templates_never_execute(calls):
    evil = "${__import__}`id`$(rm -rf /)${ __class__ }"
    c = make([{"set": "x", "value": evil}, {"tool": "t_echo", "args": {"text": evil + " ${x}"}, "as": "y"}])
    assert chains.validate(c, "lucy") == []
    res = run(c)
    assert res.vars["x"] == evil and calls == [("t_echo", {"text": evil + " " + evil})]
    assert chains.evaluate("'${__import__}' == '${__import__}'", {})


V = {"n": 5, "s": "Hello World", "host": "test-db1", "rows": json.dumps(["docker", "nginx"]), "obj": {"a": 1},
     "empty": "", "none": None, "t": "true", "lst": ["x", "y"]}


@pytest.mark.parametrize("expr,want", [
    ("${n} == 5", True), ("${n} != 5", False), ("${n} < 10", True), ("${n} <= 5", True), ("${n} > 5", False),
    ("${n} >= 5", True), ("'10' > '9'", True), ("'b' > 'a'", True), ("'abc' == 'ABC'", False), ("${n} == '5.0'", True),
    ("${host} like 'test-%'", True), ("${host} like 'TEST-___'", True), ("${host} like 'prod%'", False),
    ("${s} similar 'hello  world'", True), ("${s} similar 'goodbye'", False),
    ("${s} contains 'World'", True), ("${rows} contains 'docker'", True), ("${s} contains 'world'", False),
    ("${s} matches '^Hel+o'", True), ("${s} matches '^World'", False),
    ("'docker' in ${rows}", True), ("'dock' in ${rows}", False), ("'lo W' in ${s}", True), ("'a' in ${obj}", True),
    ("'b' not in ${obj}", True), ("'x' in ${lst}", True), ("'docker' not in ${rows}", False),
    ("${empty} is empty", True), ("${lst} is not empty", True), ("${none} is null", True), ("${n} is number", True),
    ("${s} is text", True), ("${n} is text", False), ("${rows} is list", True), ("${t} is true", True),
    ("${t} is false", False), ("${n} is not null", True), ("${obj.a} == 1", True), ("${obj.zz} is null", True),
])
def test_condition_ops(expr, want):
    assert chains.evaluate(expr, V) is want


def test_condition_not_and_grouping(settings):
    T, F = "1 == 1", "1 == 2"
    assert chains.evaluate(f"{F} and {T} or {T}", {}) is True
    assert chains.evaluate(f"{T} or {T} and {F}", {}) is True
    assert chains.evaluate(f"({T} or {T}) and {F}", {}) is False
    assert chains.evaluate(f"not ({T} or {F}) and {T}", {}) is False
    assert chains.evaluate(f"not {F}", {}) is True and chains.evaluate(f"not not {T}", {}) is True
    v = {"disk": {"used_pct": 91}, "host": "web1", "services": ["docker"]}
    assert chains.evaluate("not (${disk.used_pct} < 80 or ${host} like 'test-%') and 'docker' in ${services}", v) is True
    chains.parse_cond(f"(((({T}))))")
    with pytest.raises(ValueError, match="deep"):
        chains.parse_cond(f"((((({T})))))")
    settings(**{"chains.max_cond_depth": 2})
    with pytest.raises(ValueError, match="deep"):
        chains.parse_cond(f"((({T})))")
    chains.parse_cond(" and ".join([T]*20))
    with pytest.raises(ValueError, match="terms"):
        chains.parse_cond(" and ".join([T]*21))


@pytest.mark.parametrize("cond", ["(1 == 1", "1 == 1)", "1 === 1", "1 eq 1", "${x} matches '" + "a"*201 + "'",
                                  "${x} matches '(unclosed'", "${x}", "${x} ==", "`id` == 1", "$(id) == 1",
                                  "${x} was-is 'a'", "in(${x}, 'a')", "1 == 1 and", "${x} is purple",
                                  "${x} kind_of", "any(${x} where)", "count(${x} where it) > 1",
                                  "${x} kind_of 'a' in", "${x} kind_of 'a' was was", "it == 1", "${x}'s == 1",
                                  "${x} kind_of 'a' in 'b' in 'c'"])
def test_condition_parse_errors_refused_at_validate(cond):
    with pytest.raises(ValueError):
        chains.parse_cond(cond)
    problems = chains.validate(make([{"if": cond, "then": [{"stop": "x"}]}], inputs={"x": 1}), "lucy")
    assert problems and any("if" in p for p in problems)


class FakeFacts:
    """Records what the grammar operators asked; answers from a small table (subject, relation, object, in, tense)."""
    def __init__(self, rows=(), about=()):
        self.rows, self.about_hits, self.asked = list(rows), set(about), []

    def _hit(self, x, rel, y, in_=None, tense="is"):
        self.asked.append((x, rel, y, in_, tense))
        return any(r[:3] == (str(x), rel, str(y)) and (in_ is None or r[3] == in_) and r[4] == tense for r in self.rows)

    def kind_of(self, x, y, in_=None, tense="is"):
        return self._hit(x, "is_a", y, in_, tense)

    def part_of(self, x, y, in_=None, tense="is"):
        return self._hit(x, "part_of", y, in_, tense)

    def has(self, x, y, in_=None, tense="is"):
        return self._hit(x, "has", y, in_, tense)

    def about(self, x, y):
        self.asked.append((x, "about", y))
        return (str(x), str(y)) in self.about_hits

    def possession(self, x, attr, in_=None, tense="is"):
        self.asked.append((x, "'s", attr, in_, tense))
        return next((r[2].split(" ", 1)[1] for r in self.rows if r[0] == str(x) and r[1] == "has" and r[2].startswith(attr+" ")), None)


def test_grammar_operators_enabled():
    """Design 32 §5 with plan 29's store: kind_of, has, part_of, possession ('s), about, the quantifiers any/all/count
    (with `where it …`), the context `in` and the tense `was`/`is`. Parsed by hand, never eval; answered by the facts
    object (statements that may act), never by a model."""
    f = FakeFacts([("pg", "is_a", "database", None, "is"), ("redis", "is_a", "cache", None, "is"),
                   ("box", "has", "port 5432", "host:gpu", "is"), ("app.py", "part_of", "web", None, "was"),
                   ("mysql", "is_a", "database", None, "is")], about={("man:lsof", "ports")})
    v = {"x": "pg", "xs": json.dumps(["pg", "redis", "mysql"]), "c": "box", "f": "app.py", "p": "web", "lines": "pg\nredis"}
    ev = lambda e: chains.evaluate(e, v, facts=f)
    assert ev("${x} kind_of 'database'") and not ev("${x} kind_of 'cache'")
    assert ev("count(${xs} where it kind_of 'database') == 2") and ev("count(${xs}) > 2") and ev("count(${lines}) == 2")
    assert ev("any(${xs} where it kind_of 'cache')") and not ev("all(${xs} where it kind_of 'database')")
    assert ev("all(${xs} where it is text)") and ev("any(${xs})") and not ev("any(${xs} where it == 'nope')")
    assert ev("${c} has 'port 5432' in 'host:gpu'") and not ev("${c} has 'port 5432' in 'host:cpu'")
    assert ev("${c}'s port == 5432") and ev("${c}'s colour is null")
    assert ev("${f} part_of ${p} was") and not ev("${f} part_of ${p}") and not ev("${f} part_of ${p} is")
    assert ev("${f} part_of ${p} in 'x' was") is False and ("app.py", "part_of", "web", "x", "was") in f.asked
    assert ev("'man:lsof' about 'ports'") and not ev("'man:ls' about 'ports'")
    assert ev("not ${x} kind_of 'cache' and (${x} kind_of 'database' or 1 == 2)")
    assert ev("'docker' in ${xs}") is False   # membership `in` is unchanged
    assert chains.validate(make([{"if": "count(${xs} where it kind_of 'database') > 1", "then": [{"stop": "x"}]}],
                                inputs={"xs": "[]"}), "lucy") == []
    with pytest.raises(ValueError, match="it"):
        chains.parse_cond("it kind_of 'a'")   # `it` only inside a quantifier


def test_grammar_quantifier_items_bounded(settings):
    settings(**{"chains.max_iterations": 3})
    f = FakeFacts()
    with pytest.raises(ValueError, match="max_iterations"):
        chains.evaluate("any(${xs} where it kind_of 'a')", {"xs": json.dumps(list(range(10)))}, facts=f)
    assert len(f.asked) <= 3


def test_about_never_sole_guard_on_heavy_step(calls):
    heavy = [{"tool": "t_heavy", "args": {"path": "/x"}}]
    for cond in ("${x} about 'disk full'", "${x} about 'a' or 1 == 1", "not ${x} about 'a'"):
        problems = chains.validate(make([{"if": cond, "then": heavy}], inputs={"x": "a"}), "lucy")
        assert any("about" in p and "sole guard" in p for p in problems), cond
        problems = chains.validate(make([{"while": cond, "do": heavy}], inputs={"x": "a"}), "lucy")
        assert any("sole guard" in p for p in problems), cond
    for cond, steps in (("${x} about 'disk' and ${x} kind_of 'disk'", heavy), ("${x} about 'disk'", [{"tool": "t_echo"}])):
        assert chains.validate(make([{"if": cond, "then": steps}], inputs={"x": "a"}), "lucy") == [], cond


def test_chain_kind_of_from_indexed_facts(calls):
    """End to end: a fact from an indexed document (may act) drives the branch; a voice's hypothesis never does."""
    import lucytop.knowledge.library as lucy_library
    with lucy_library.connect() as kdb:
        lucy_library.upsert_doc(kdb, {"id": "lucytop:docs/x.md", "kind": "lucytop", "source": "lucytop", "ref": "x", "title": "x",
                                      "hard": 1, "version": "1", "meta": {"statements": [
                                          "postgres is_a database {from: index:docs/x.md, status: fact}",
                                          "redis is_a database {from: luke, status: hypothesis}"]}}, ["x"])
    c = make([{"if": "${x} kind_of 'database'", "then": [{"stop": "a database"}], "else": [{"stop": "not one"}]}],
             inputs={"x": ""})
    assert run(c, {"x": "postgres"}).log[-1] == "a database"
    assert run(c, {"x": "redis"}, run_id="r2").log[-1] == "not one"
    assert run(c, {"x": "mysql"}, run_id="r3").log[-1] == "not one"


def test_act_gate_only_trusted_facts_act(calls):
    """Design 33 §F act(step, Γ) (I2): a step under a grammar guard acts only when Γ is non-empty and every statement
    in it may act; about may guard alone only a step below heavy."""
    import random
    import lucytop.knowledge.grammar as g
    good = [g.parse(t) for t in ("pg is_a database {from: collector, status: fact}",
                                 "pg is_a database {from: index:apps, status: confirmed}",
                                 "pg is_a database {from: owner, status: fact}")]
    bad = [g.parse(t) for t in ("pg is_a database {from: lucy, status: hypothesis}",
                                "pg is_a database {from: luke, status: fact}", "pg is_a database {from: model, status: fact}",
                                "pg is_a database {from: doc:docs/x.md, status: fact}",
                                "pg is_a database {from: collector, status: hypothesis}", "pg is a database")]
    rng = random.Random(7)
    for _ in range(300):
        gamma = rng.sample(good, rng.randint(0, 3)) + rng.sample(bad, rng.randint(0, 2))
        assert chains.act({"tool": "t_echo"}, gamma) == (bool(gamma) and all(g.may_act(x) for x in gamma)), gamma
    assert chains.act({"tool": "t_echo"}, [], about=True) and chains.act("t_light", [], about=True)
    assert not chains.act({"tool": "t_heavy"}, [], about=True) and not chains.act({"tool": "t_echo"}, [])


def test_chain_step_under_grammar_guard_gated_by_act(calls, monkeypatch):
    """A tool step under a grammar guard runs only on statements that may act: a trusted fact runs it; a guard that
    holds on no statement (a negation) is refused; and if the facts ever answered from an untrusted statement, act()
    still refuses the step."""
    import lucytop.knowledge.facts as lucy_facts
    import lucytop.knowledge.grammar as g
    import lucytop.knowledge.library as lucy_library
    with lucy_library.connect() as kdb:
        lucy_library.upsert_doc(kdb, {"id": "apps:pg", "kind": "apps", "source": "apps", "ref": "x", "title": "x", "hard": 1,
                                      "version": "1", "meta": {"statements": [
                                          "postgres is_a database {from: index:apps, status: fact}"]}}, ["x"])
    step = [{"tool": "t_echo", "args": {"text": "go"}, "as": "out"}]
    assert run(make([{"if": "${x} kind_of 'database'", "then": step}], inputs={"x": ""}), {"x": "postgres"}).status == "done"
    assert [kw["text"] for n, kw in calls if n == "t_echo"] == ["go"]
    res = run(make([{"if": "not ${x} kind_of 'database'", "then": step}], inputs={"x": ""}), {"x": "mysql"}, run_id="r2")
    assert res.status == "failed" and "refused" in res.log[-1]
    loose = g.parse("mysql is_a database {from: lucy, status: hypothesis}")
    monkeypatch.setattr(lucy_facts.Facts, "kind_of", lambda self, x, y, in_=None, tense="is": self.used.append(loose) or True)
    res = run(make([{"if": "${x} kind_of 'database'", "then": step}], inputs={"x": ""}), {"x": "mysql"}, run_id="r3")
    assert res.status == "failed" and "refused" in res.log[-1]
    assert [kw["text"] for n, kw in calls if n == "t_echo"] == ["go"]


def test_results_masked_and_capped(calls, settings):
    settings(**{"tasks.tool_result_bytes": 1000})
    res = run(make([{"tool": "t_secret", "as": "s"}]))
    assert SECRET not in res.vars["s"] and len(res.vars["s"].encode()) <= 1000
    assert SECRET not in json.dumps(res.log)


SHORTCUT = yaml.safe_dump({"name": "disk_check", "purpose": "look", "role": "lucy", "inputs": {"text": "hi"},
                           "steps": [{"tool": "t_echo", "args": {"text": "${text}"}, "as": "out"},
                                     {"tool": "t_heavy", "args": {"path": "/x"}}]}, sort_keys=False)


def test_chain_propose_creates_shortcut_decision_never_runs(calls, db):
    out = lucy_mcp.chain_propose(SHORTCUT, "check disks")
    assert out.startswith("OK:") and calls == []
    (a,) = actions.listing(db, kinds=("shortcut",))
    assert (a.state, a.risk, a.payload["name"]) == ("proposed", "spends", "disk_check")
    assert chains.approved(db, "disk_check") is None
    assert "No approved shortcuts" in lucy_mcp.chains()
    assert lucy_mcp.chain_propose("name: x\nrole: lucy\nsteps: [{tool: nope}]", "bad").startswith("Error:")
    actions.decide(db, a.id, "approve", "control")
    got = chains.approved(db, "disk_check")
    assert got is not None and got.steps[0]["tool"] == "t_echo" and calls == []
    assert db.execute("SELECT COUNT(*) FROM versions WHERE kind='chain:disk_check' AND active=1").fetchone()[0] == 1
    assert "disk_check" in lucy_mcp.chains()
    edit = lucy_mcp.chain_propose(SHORTCUT.replace("purpose: look", "purpose: look again"), "edit")
    other = lucy_mcp.chain_propose(SHORTCUT.replace("purpose: look", "purpose: other"), "edit 2")
    ids = [x.id for x in actions.listing(db, kinds=("shortcut",))]
    actions.decide(db, ids[1], "approve", "control")           # the first edit lands; the second is stale now
    with pytest.raises(ValueError, match="Changed since"):
        actions.decide(db, ids[0], "approve", "control")
    assert edit.startswith("OK:") and other.startswith("OK:") and chains.approved(db, "disk_check").purpose == "look again"


def test_chain_run_refuses_unapproved(calls, db):
    assert lucy_mcp.chain_run("disk_check", {}).startswith("Error:")
    lucy_mcp.chain_propose(SHORTCUT, "check")
    (a,) = actions.listing(db, kinds=("shortcut",))
    assert lucy_mcp.chain_run("disk_check", {}).startswith("Error:")
    actions.decide(db, a.id, "approve", "control")
    assert lucy_mcp.chain_run("disk_check", {"bogus": 1}).startswith("Error:")
    out = lucy_mcp.chain_run("disk_check", {"text": "yo"})
    assert out.startswith("OK:") and calls == []      # queued for the task runner, never run here
    (r,) = tasks.runs(db, "chain:disk_check")
    assert r["state"] == "queued"


@pytest.fixture
def runner(monkeypatch):
    gw = []
    monkeypatch.setattr(tasks, "_start", lambda *a: gw.append(a) or (_ for _ in ()).throw(AssertionError("model call")))
    r = tasks.Runner("h")
    r.gateway = gw
    return r


def drain(runner, db, rounds=5):
    """step() until no chain is in flight: each chain runs on its own thread (chains.Call)."""
    for _ in range(rounds):
        runner.step(db)
        if not runner.inflight:
            return
        for call, _ in list(runner.inflight.values()):
            assert call.wait(10) is not None
    runner.step(db)


def approve_shortcut(db, text):
    assert lucy_mcp.chain_propose(text, "why").startswith("OK:")
    a = actions.listing(db, kinds=("shortcut",))[0]
    actions.decide(db, a.id, "approve", "control")


def test_task_with_chain_runs_without_model(calls, db, runner, monkeypatch):
    text = yaml.safe_dump({"name": "lines", "role": "task", "inputs": {"word": "x"},
                           "steps": [{"tool": "t_lines", "as": "t"},
                                     {"for_each": "t", "as": "line", "do": [{"tool": "t_echo", "args": {"text": "${word} ${line}"}}]},
                                     {"stop": "said ${word}"}]})
    approve_shortcut(db, text)
    monkeypatch.setattr(tasks, "_raw", lambda: {"lines_task": {"chain": "lines", "inputs": {"word": "hi"},
                                                               "trigger": {"demand": "lines"}, "enabled": True}})
    assert tasks.problems() == {} and "lines_task" in tasks.definitions()
    run_id = tasks.queue(db, "lines_task", "demand")
    drain(runner, db)
    r = tasks.runs(db, "lines_task")[0]
    assert r["state"] == "done" and runner.gateway == [] and r["output"]["message"] == "said hi"
    assert [kw["text"] for n, kw in calls if n == "t_echo"] == ["hi alpha", "hi beta", "hi gamma"]
    assert tasks.result(db, "lines_task")["run"] == run_id
    assert db.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0] == 0


def test_runner_chain_waits_on_decision_and_resumes(calls, db, runner):
    text = yaml.safe_dump({"name": "hv", "role": "lucy", "steps": [{"tool": "t_heavy", "args": {"path": "/p"}, "as": "h"},
                                                                  {"stop": "${h}"}]})
    approve_shortcut(db, text)
    assert lucy_mcp.chain_run("hv", {}).startswith("OK:")
    drain(runner, db)
    (r,) = tasks.runs(db, "chain:hv")
    assert r["state"] == "waiting" and calls == []
    drain(runner, db)
    assert tasks.runs(db, "chain:hv")[0]["state"] == "waiting"
    actions.decide(db, r["input"]["waiting_action"], "approve", "control")
    drain(runner, db)
    r = tasks.runs(db, "chain:hv")[0]
    assert r["state"] == "done" and r["output"]["message"] == "heavy /p" and runner.gateway == []
    assert "hv" in lucy_mcp.chains() and "done" in lucy_mcp.chains()


def test_luke_chain_runs_as_the_calling_voice(calls, db, runner, monkeypatch):
    """Seam 2 I1: chain_run carries the calling voice from the server's pane (never from args); a luke chain runs only
    from Luke's server and under luke's grades (light inline, heavy a Decision); Luke cannot run a lucy chain."""
    monkeypatch.setitem(tools.CATALOG, "t_lk", tools.Tool("t_lk", "test tool", "light", frozenset({"luke"}), lambda: "lk"))
    monkeypatch.setitem(tools.CATALOG, "t_hk", tools.Tool("t_hk", "test tool", "heavy", frozenset({"luke"}),
                                                          lambda path="": f"heavy {path}"))
    monkeypatch.setenv("LUCY_PANE", "CC")
    approve_shortcut(db, yaml.safe_dump({"name": "lk", "role": "luke", "steps": [
        {"tool": "t_lk", "as": "a"}, {"tool": "t_hk", "args": {"path": "/q"}, "as": "h"}, {"stop": "${a} ${h}"}]}))
    monkeypatch.setenv("LUCY_PANE", "C")
    assert "is a luke chain" in lucy_mcp.chain_run("lk", {})
    approve_shortcut(db, yaml.safe_dump({"name": "lc", "role": "lucy", "steps": [{"stop": "x"}]}))
    monkeypatch.setenv("LUCY_PANE", "CC")
    assert "is a lucy chain" in lucy_mcp.chain_run("lc", {})
    assert lucy_mcp.chain_run("lk", {}).startswith("OK:")
    (r,) = tasks.runs(db, "chain:lk")
    assert r["input"]["meta"]["by"] == "luke"
    drain(runner, db)
    r = tasks.runs(db, "chain:lk")[0]
    assert r["state"] == "waiting" and [n for n, _ in calls] == []   # the light luke step ran inline (not a fake), heavy waits
    actions.decide(db, r["input"]["waiting_action"], "approve", "control")
    drain(runner, db)
    r = tasks.runs(db, "chain:lk")[0]
    assert r["state"] == "done" and r["output"]["message"] == "lk heavy /q"


def test_every_step_journaled(calls, db):
    res = run(make([{"set": "a", "value": "1"}, {"if": "${a} == 1", "then": [{"tool": "t_echo", "args": {"text": SECRET}}]},
                    {"stop": "bye"}]), run_id="j1")
    assert res.status == "stopped"
    rows = db.execute("SELECT kind, text FROM journal WHERE source='chain' AND episode LIKE 'chain|j1|%' ORDER BY id").fetchall()
    texts = [r["text"] for r in rows]
    assert len(rows) >= 4 and SECRET not in json.dumps(texts)
    assert any("set a" in t for t in texts) and any("if" in t for t in texts) and any("t_echo" in t for t in texts)
    assert any("bye" in t for t in texts)


@pytest.fixture
def gate(monkeypatch):
    """t_block (read, lucy/task): blocks until gate.release is set; gate.entered is set once it is called."""
    g = type("Gate", (), {})()
    g.entered, g.release, g.ran = threading.Event(), threading.Event(), []

    def block(text=""):
        g.ran.append(text)
        g.entered.set()
        assert g.release.wait(10)
        return "unblocked " + text
    monkeypatch.setitem(tools.CATALOG, "t_block", tools.Tool("t_block", "test tool", "read", LT, block))
    yield g
    g.release.set()


BLOCKING = yaml.safe_dump({"name": "slow", "role": "lucy", "steps": [{"tool": "t_block", "args": {"text": "1"}},
                                                                    {"tool": "t_block", "args": {"text": "2"}}]})


def test_heartbeat_fresh_while_chain_runs(calls, gate, db, runner):
    """The runner's step loop (which also beats) never waits on a chain: it returns at once while a step blocks."""
    approve_shortcut(db, BLOCKING)
    assert lucy_mcp.chain_run("slow", {}).startswith("OK:")
    runner.step(db)
    assert gate.entered.wait(5)
    began = time.monotonic()
    for _ in range(3):
        runner.step(db)
        lucy_store.beat(db, "h", 1, "tasks")
    assert time.monotonic()-began < 1.0
    assert lucy_store.alive(db, "h", 15, "tasks") and tasks.runs(db, "chain:slow")[0]["state"] == "running"
    gate.release.set()
    drain(runner, db)
    r = tasks.runs(db, "chain:slow")[0]
    assert r["state"] == "done" and gate.ran == ["1", "2"]


def test_f12_stops_running_chain_within_one_check(calls, gate, db, runner):
    approve_shortcut(db, BLOCKING)
    lucy_mcp.chain_run("slow", {})
    runner.step(db)
    assert gate.entered.wait(5)
    (call, _), = runner.inflight.values()
    pause.on(db, "cli")
    runner.step(db)
    r = tasks.runs(db, "chain:slow")[0]
    assert (r["state"], r["error"]) == ("cancelled", "paused") and call.stop.is_set() and not runner.inflight
    gate.release.set()
    got = call.wait(5)
    assert got.status == "cancelled" and gate.ran == ["1"]        # the second step never started


def test_cancel_stops_running_chain(calls, gate, db, runner):
    approve_shortcut(db, BLOCKING)
    lucy_mcp.chain_run("slow", {})
    runner.step(db)
    assert gate.entered.wait(5)
    (run_id, (call, _)), = runner.inflight.items()
    assert tasks.cancel(db, run_id)
    runner.step(db)
    gate.release.set()
    assert call.wait(5).status == "cancelled" and gate.ran == ["1"]


def test_pathological_like_is_fast_or_refused():
    text = {"t": "a"*16000}
    began = time.monotonic()
    assert chains.evaluate("${t} like '%" + "a"*190 + "b'", text) is False
    assert chains.evaluate("${t} like '%" + "a_"*95 + "b%'", text) is False
    assert chains.evaluate("${t} like '%a%a%a%a%a%a%a%a%a%a%a%a%a%a%a%a%a%a%b'", text) is False
    assert time.monotonic()-began < 0.5
    with pytest.raises(ValueError, match="like"):
        chains.parse_cond("${t} like '" + "%a"*101 + "'")
    with pytest.raises(ValueError, match="like"):
        chains.evaluate("${t} like ${p}", {"t": "x", "p": "%"*201})


def test_twenty_term_condition_respects_time_cap(calls, settings, monkeypatch):
    settings(**{"chains.max_seconds": 60})
    now = [0.0]

    def clock():
        now[0] += 5
        return now[0]
    monkeypatch.setattr(chains, "_clock", clock)
    cond = " and ".join(["1 == 1"]*20)
    res = run(make([{"if": cond, "then": [{"tool": "t_echo", "args": {"text": "never"}}]}]))
    assert res.status == "failed" and "max_seconds" in res.log[-1] and calls == []


def test_deep_not_refused_at_validate():
    with pytest.raises(ValueError, match="not"):
        chains.parse_cond("not "*1500 + "1 == 1")
    problems = chains.validate(make([{"if": "not "*1500 + "1 == 1", "then": [{"stop": "x"}]}]), "lucy")
    assert problems and "not" in problems[0]
    assert chains.evaluate("not not not not 1 == 1", {}) is True


def test_multiline_values_keep_their_lines(calls, db, runner):
    text = yaml.safe_dump({"name": "lines_in", "role": "task", "inputs": {"t": ""},
                           "steps": [{"for_each": "t", "as": "line", "do": [{"tool": "t_echo", "args": {"text": "${line}"}}]},
                                     {"tool": "t_heavy", "args": {"path": "${t}"}, "as": "h"},
                                     {"for_each": "t", "as": "again", "do": [{"set": "last", "value": "${again}"}]}]})
    approve_shortcut(db, text)
    lucy_mcp.chain_run("lines_in", {"t": "a\nkey token=" + SECRET + "\nc"})
    drain(runner, db)
    (r,) = tasks.runs(db, "chain:lines_in")
    assert r["state"] == "waiting" and SECRET not in json.dumps(r)
    echoed = [kw["text"] for n, kw in calls if n == "t_echo"]
    assert len(echoed) == 3 and echoed[0] == "a" and echoed[2] == "c" and SECRET not in echoed[1]
    a = actions.get(db, r["input"]["waiting_action"])
    assert a.payload["args"]["path"].count("\n") == 2 and SECRET not in a.payload["args"]["path"]
    actions.decide(db, a.id, "approve", "control")
    drain(runner, db)
    r = tasks.runs(db, "chain:lines_in")[0]
    assert r["state"] == "done" and r["output"]["vars"]["last"] == "c"      # the resumed vars kept their lines
    (path,) = [kw["path"] for n, kw in calls if n == "t_heavy"]
    assert path.count("\n") == 2


@pytest.mark.parametrize("case", ["approved", "changed", "irreversible", "bad outcome", "f12"])
def test_habit_runs_only_what_the_owner_approved(calls, db, case):
    """Doc 51 mechanism 12 (owner 39 Q2): an approved habit, queued by its kind of surprise, runs its exact steps with no
    voice; a changed step refuses and withdraws it; an irreversible one asks every time; a bad outcome withdraws it;
    F12 holds it."""
    import lucytop.knowledge.outcomes as lucy_outcomes
    step = {"tool": "run_command", "args": {"cmd": "rm /tmp/nothing"}} if case == "irreversible" else \
        {"tool": "t_heavy", "args": {"path": "/a"}}
    text = yaml.safe_dump({"name": "habit_x", "purpose": "p", "role": "task", "inputs": {}, "steps": [step]})
    kind = "changes:x up"
    aid = chains.propose(db, text, "w", source="librarian",
                         habit={"kind": kind, "irreversible": chains.irreversible(step["tool"], step["args"])})
    assert actions.get(db, aid).payload["habit"]["irreversible"] == (["delete"] if case == "irreversible" else [])
    actions.decide(db, aid, "approve", "control")
    if case == "f12":
        pause.on(db, "cli")
        assert chains.habit_run(db, kind) is None and not tasks.runs(db, "chain:habit_x")
        pause.off(db, "cli")
    assert chains.habit_run(db, kind) == "habit_x" and chains.habit_run(db, "changes:x down") is None
    (r,) = tasks.runs(db, "chain:habit_x")
    if case == "bad outcome":
        lucy_outcomes.ensure(db)
        with db:
            db.execute("INSERT INTO outcomes(at, kind, act, ok, state) VALUES(?, 'chain', 'chain:habit_x', 0, 'closed')",
                       (time.time(),))
        assert lucy_outcomes.habits(db)["withdrawn"] == 1 and chains.habits(db) == [] and chains.habit_run(db, kind) is None
        return
    if case == "changed":
        with db:
            db.execute("UPDATE documents SET text=replace(text, '/a', '/b') WHERE id='chain:habit_x'")
    if case == "f12":
        pause.on(db, "cli")
    res = chains.run(chains.approved(db, "habit_x"), {}, r["id"], db=db)
    assert res.status == {"approved": "done", "changed": "failed", "irreversible": "waiting", "f12": "paused"}[case]
    assert [n for n, _ in calls] == (["t_heavy"] if case == "approved" else [])
    assert bool(chains.habits(db)) == (case != "changed")
    if case == "irreversible":
        assert actions.get(db, res.pending_action).kind == "command"


@pytest.mark.parametrize("case", ["waits", "waiting", "rejected", "rejected, new answers"])
def test_habit_proposal_waits_and_returns_only_on_new_answers(calls, db, case):
    """Doc 51 mechanism 12: a habit's Decision waits chains.HABIT_TTL (not actions.ttl_seconds' hour); one waiting is
    never proposed again; a rejected one comes back only from REPEATS new good answers after the rejection."""
    import lucytop.knowledge.outcomes as lucy_outcomes
    lucy_outcomes.ensure(db)

    def answer():   # a raised machine surprise, then REPEATS approved tool acts answering it well
        lucy_store.publish(db, "mind.surprise", "librarian", {"stream": "changes:x", "kind": "changes:x up", "wake": True})
        for i in range(lucy_outcomes.REPEATS):
            aid = actions.propose(db, "tool", "t_heavy /a", "safe", "task", {"tool": "t_heavy", "args": {"path": "/a"}})
            with db:
                db.execute("INSERT INTO outcomes(at, kind, act, ref, ok, jobs, state, label) VALUES(?, 'action', 'tool', ?, "
                           "1, '[\"x\"]', 'closed', 'approved')", (time.time(), f"action:{aid}"))
        return lucy_outcomes.habits(db, time.time()+60)["proposed"]
    habit = lambda: actions.listing(db, None, ("shortcut",))
    assert answer() == 1
    (a,) = habit()
    if case == "waits":
        assert a.expires-a.created == chains.HABIT_TTL
    elif case == "waiting":
        assert lucy_outcomes.habits(db, time.time()+60)["proposed"] == 0
    else:
        actions.decide(db, a.id, "reject", "control")
        assert lucy_outcomes.habits(db, time.time()+60)["proposed"] == 0
        if case == "rejected, new answers":
            time.sleep(.01)   # answers after the rejection
            assert answer() == 1


@pytest.mark.parametrize("label, habit", [("com.example.agent", True), ("com.apple.metadata.mds", False)])
def test_a_never_touch_service_never_becomes_a_habit(calls, db, label, habit):
    """Day 1's R answer (DP): good answers by restarting your own agent become a habit; the same answers on a
    never-touch service (ui/services.NEVER_TOUCH) never do, however often."""
    import lucytop.knowledge.outcomes as lucy_outcomes
    import lucytop.ui.services as lucy_services
    lucy_outcomes.ensure(db)
    lucy_store.publish(db, "mind.surprise", "librarian", {"stream": "metric:cpu:CPU", "kind": "metric:cpu up", "wake": True})
    for i in range(lucy_outcomes.REPEATS):
        aid = actions.propose(db, "service", f"restart {label}", "spends", lucy_services.SOURCES["lucy"],
                              {"label": label, "domain": lucy_services.user_domain(), "action": "restart", "expected": "running"})
        with db:
            db.execute("INSERT INTO outcomes(at, kind, act, ref, ok, jobs, state, label) VALUES(?, 'action', 'service', ?, "
                       "1, '[\"cpu\"]', 'closed', 'approved')", (time.time(), f"action:{aid}"))
    assert lucy_outcomes.habits(db, time.time()+60)["proposed"] == int(habit)


@pytest.mark.parametrize("action, domain, label, alone", [
    ("restart", "gui", "com.example.syncagent", True),
    ("stop", "gui", "com.example.syncagent", False), ("start", "gui", "com.example.syncagent", False),
    ("restart", "system", "com.example.syncagent", False), ("restart", "gui", "com.apple.WindowServer", False),
    ("restart", "gui", "com.example.gone", False)])   # the live re-check fails: not there
def test_habit_restarts_only_your_running_agent(calls, db, monkeypatch, action, domain, label, alone):
    """Day 2 P2 (DP): an approved habit's service_control runs ui/services act() alone only as a restart (launchctl
    kickstart -k) of your own agent the never-touch list allows and the live re-check finds; a stop, a start, a system
    daemon, a never-touch label or a failed re-check asks (a Decision), nothing run."""
    import types
    import lucytop.ui.services as lucy_services
    ran = []

    def launchctl(argv):
        ran.append(list(argv))
        gone = argv[1] == "print" and label == "com.example.gone"
        return types.SimpleNamespace(returncode=113 if gone else 0, stdout="\tpid = 42\n", stderr="")
    monkeypatch.setattr(lucy_services, "_run", launchctl)
    domain = lucy_services.user_domain() if domain == "gui" else domain
    args = {"label": label, "domain": domain, "action": action}
    text = yaml.safe_dump({"name": "habit_svc", "purpose": "p", "role": "lucy", "inputs": {},
                           "steps": [{"tool": "service_control", "args": args}]})
    kind = "metric:cpu up"
    actions.decide(db, chains.propose(db, text, "w", source="librarian", habit={"kind": kind, "irreversible": []}),
                   "approve", "control")
    assert chains.habit_run(db, kind) == "habit_svc"
    (r,) = tasks.runs(db, "chain:habit_svc")
    res = chains.run(chains.approved(db, "habit_svc"), {}, r["id"], db=db)
    assert res.status == ("done" if alone else "waiting")
    assert any(a[1] == "kickstart" for a in ran) is alone and not [n for n, _ in calls]


@pytest.mark.parametrize("cmd, alone", [
    ("find /tmp -mtime +30 -delete", False), ("tmutil deletelocalsnapshots /", False), ("docker system prune -af", False),
    ("git clean -fdx", False), ("git reset --hard", False), ("diskutil eraseDisk APFS X disk4", False),
    ("dd if=/dev/zero of=/dev/disk4", False), ("mv a b", False), ("cp a b", False), ("bash cleanup.sh", False),
    ("python3 cleanup.py", False), ("python3 -c 'import os; os.remove(\"x\")'", False), ("open cleanup.command", False),
    ("docker restart -t0 web", False), ("rm -rf /tmp/x", False),
    ("/bin/df -h -l", True), ("ps -axo pid=,ppid=,%cpu=,%mem=,state=,comm=", True), ("launchctl kickstart -k gui/501/com.x", True),
    ("brew services restart postgresql", True), ("docker start web", True), ("open -a Safari", True)])
def test_habit_command_runs_alone_only_in_an_undoable_shape(cmd, alone):
    """Doc 51 mechanism 12: a habit's command step runs without asking only as Lazy's read-only CHECKS or a listed
    start/restart shape; every other command, interpreters and scripts included, asks the owner every time."""
    assert chains.runs_alone("run_command", {"cmd": cmd}) is alone
