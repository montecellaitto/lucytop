"""Beta 3 M3 part B: the upkeep pipelines (knowledge/pipeline.py): steps checked when connected, each run a leased job on the
log, taken up where it stopped; and the first they do, two ideas that say the same become one."""
import contextlib
import json

import pytest

import lucytop.knowledge.memory as memory
import lucytop.knowledge.mind.api as ideas
import lucytop.knowledge.pipeline as pipeline
import lucytop.plane.store as store
from tests.graph_help import idea

NOW = 1_800_000_000.0


@pytest.fixture
def db():
    with contextlib.closing(store.open_db()) as got:
        yield got


@pytest.fixture
def two(monkeypatch):
    """A pipeline of two steps; the second fails as often as told."""
    pipeline.load()
    ran = {"find": 0, "act": 0, "fail": 0}
    monkeypatch.setattr(pipeline, "STEPS", dict(pipeline.STEPS))

    @pipeline.step("t.find", gives={"ids": "ids"}, most=2)
    def find(on, db, most):
        ran["find"] += 1
        return {"ids": list(range(most))} if on != "nothing" else None

    @pipeline.step("t.act", takes={"ids": "ids"}, gives={"said": "text"})
    def act(on, db, ids):
        ran["act"] += 1
        if ran["fail"] > 0:
            ran["fail"] -= 1
            raise OSError("the disk was busy")
        return {"said": f"{len(ids)} done"}
    ran["plan"] = pipeline.load({"two": {"why": "a test", "steps": {"find": {"use": "t.find", "with": {"most": 3}},
                                                                   "act": {"use": "t.act", "from": {"ids": "find.ids"}}}}})
    return ran


def said(db):
    return [(t, json.loads(p)) for t, p in db.execute("SELECT topic, payload FROM events WHERE topic LIKE 'pipeline.%' ORDER BY id")]


def test_each_step_is_on_the_log_behind_its_run(db, two):
    assert pipeline.run(db, "two", now=NOW, pipelines=two["plan"]) == {"said": "3 done"}
    got = said(db)
    assert [(t, p.get("step"), p.get("state")) for t, p in got] == [
        ("pipeline.started", None, None), ("pipeline.step", "find", "done"), ("pipeline.step", "act", "started"),
        ("pipeline.step", "act", "done"), ("pipeline.done", None, None)]
    assert got[1][1]["gave"] == {"ids": 3}                                         # how much, never what
    start, *rest = [(i, json.loads(e)["cause"]) for i, e in db.execute("SELECT id, envelope FROM events WHERE topic LIKE 'pipeline.%' ORDER BY id")]
    assert {c for _, c in rest} == {start[0]} and start[1] is not None
    assert [tuple(r) for r in db.execute("SELECT state, gave FROM pipeline_runs")] == [("done", "{}")]


def test_nothing_to_do_says_nothing(db, two):
    assert pipeline.run(db, "two", "nothing", now=NOW, pipelines=two["plan"]) is None
    assert said(db) == [] and db.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[0] == 0


def test_a_failed_step_is_tried_again_later_from_there(db, two):
    two["fail"] = 1
    run = lambda at: pipeline.run(db, "two", now=at, pipelines=two["plan"])
    assert run(NOW) is None and said(db)[-1][1]["again"] is True and "disk was busy" in said(db)[-1][1]["why"]
    assert run(NOW+30) is None and two["act"] == 1                                 # not yet
    assert run(NOW+61) == {"said": "3 done"} and (two["find"], two["act"]) == (1, 2)   # the first step isn't done again


def test_given_up_after_enough_tries(db, two, settings):
    settings(pipeline__tries=2)
    two["fail"] = 9
    for at in (NOW, NOW+100, NOW+100_000):
        assert pipeline.run(db, "two", now=at, pipelines=two["plan"]) is None
    assert [p["again"] for t, p in said(db) if t == "pipeline.failed"][:2] == [True, False]
    assert db.execute("SELECT COUNT(*) FROM pipeline_runs WHERE state='failed'").fetchone()[0] == 1


def test_a_run_whose_process_died_is_taken_up_once_its_lease_is_over(db, two, monkeypatch):
    class Died(BaseException):
        pass
    plan = two["plan"]
    real = pipeline.STEPS["t.act"]
    dead = pipeline.Step(real.name, lambda *a, **k: (_ for _ in ()).throw(Died()), *real[2:])
    broken = {"two": {**plan["two"], "steps": [plan["two"]["steps"][0], ("act", dead, *plan["two"]["steps"][1][2:])]}}
    with pytest.raises(Died):
        pipeline.run(db, "two", now=NOW, pipelines=broken)
    assert pipeline.run(db, "two", now=NOW+5, pipelines=plan) is None              # still leased
    assert pipeline.run(db, "two", now=NOW+200, pipelines=plan) == {"said": "3 done"} and two["find"] == 1


@pytest.mark.parametrize("steps, why", [
    ({"a": {"use": "nope"}}, "use is one of"),
    ({"a": {"use": "t.act"}}, "ids needs something an earlier step gives"),
    ({"a": {"use": "t.find"}, "b": {"use": "t.act", "from": {"ids": "a.said"}}}, "ids needs something"),
    ({"a": {"use": "t.find"}, "b": {"use": "ideas.replace", "from": {"pairs": "a.ids"}}}, "pairs takes pairs, a.ids gives ids"),
    ({"a": {"use": "t.find", "with": {"least": 1}}}, "no option least"),
])
def test_steps_that_do_not_fit_are_refused_before_they_run(two, steps, why):
    with pytest.raises(pipeline.Broken, match=why):
        pipeline.load({"bad": {"steps": steps}})


def test_shipped_ones_fit():
    assert list(pipeline.load()) == ["twins", "merge", "split"]


def test_two_that_say_the_same_become_one(db):
    a = idea(db, "The nightly backup slows the disk", confidence=.4)[7:]
    b = idea(db, "Nightly, the backup slows the disk", confidence=.6)[7:]
    c = idea(db, "The photo sync stops at noon")[7:]
    ideas.link(db, c, "supports", a, src="session:lucy")
    assert pipeline.run(db, "twins")["said"] == "1 said twice, now once"
    old, kept = ideas.get(db, a), ideas.get(db, b)
    assert (old["state"], old["superseded_by"], kept["state"]) == ("superseded", b, "live")
    assert [(l["src"], l["type"]) for l in kept["links"]] == [(c, "supports")]      # the tie goes with it
    assert pipeline.run(db, "twins") is None


@pytest.mark.parametrize("a, b", [
    ("The backup keeps one copy", "The backup keeps two copies"), ("The disk is full", "The disk is not full")])
def test_almost_the_same_is_not_the_same(db, a, b):
    idea(db, a), idea(db, b)
    assert pipeline.run(db, "twins") is None


def test_the_same_words_about_other_things_are_not_the_same(db):
    idea(db, "The volume is nearly full", "disk:one"), idea(db, "The volume is nearly full", "disk:two")
    assert pipeline.run(db, "twins") is None


def test_the_owners_words_stay(db):
    mine = idea(db, "The disk needs more room", src="owner:cli", confidence=.2)[7:]
    other = idea(db, "The disk needs more room", confidence=.9)[7:]
    pipeline.run(db, "twins")
    assert ideas.get(db, mine)["state"] == "live" and ideas.get(db, other)["state"] == "superseded"
    idea(db, "The disk needs more room", src="owner:cli")
    assert pipeline.run(db, "twins") is None                                       # both the owner's: theirs to settle


def test_forget_reaches_what_a_waiting_run_holds(db, two, monkeypatch):
    import lucytop.knowledge.erase as erase
    mid = memory.remember("the safe code is ninety-nine balloons", db=db)
    with db:
        db.execute("INSERT INTO pipeline_runs(id, pipeline, state, gave, until, tries, at) VALUES('run:1','split','open',?,0,0,?)",
                   (json.dumps({"find": {"items": {"memory": {"id": mid, "text": "the safe code is ninety-nine balloons"}}}}), NOW))
    erase.erase(["memory:"+mid], by="cli", db=db)
    assert not [r for r in db.execute("SELECT gave FROM pipeline_runs") if "balloons" in r[0]]
