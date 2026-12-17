"""The graph of ideas is a replay of the log (Beta 3 M3; 57 §6, 60 §3.8)."""
import json
import sqlite3

import pytest

import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind.api as ideas
import lucytop.knowledge.mind.carry as carry
import lucytop.knowledge.mind.policy as policy
import lucytop.plane.store as lucy_store
import lucytop.storage.graph as graph
import lucytop.storage.relay as lucy_relay

ME, LUCY = "owner:cli", "session:lucy"


@pytest.fixture
def db():
    db = lucy_store.open_db()
    yield db
    db.close()


def new(db, claim, src=ME, **more):
    return ideas.form(db, claim, src=src, about=more.pop("about", ["disk:Macintosh HD"]), source=more.pop("source", ["owner"]), **more)


def same_as_replay(db):
    log = lucy_relay.log_of(db)
    with graph.opened() as g:
        before = graph.dump(g)
        again = sqlite3.connect(":memory:", factory=type(g), isolation_level=None)
        again.row_factory = sqlite3.Row
        graph.create(again)
        graph.fold(log, db=again)
        assert graph.dump(again) == before and before
    return before


def test_an_idea_lives_and_its_graph_is_the_replay(db):
    a = new(db, "The disk slows down when Photos syncs", kind="claim", confidence=.6)
    b = new(db, "Dropbox syncs at the same hour", src=LUCY, about=[{"link": {"type": "refines", "to": a}}])
    ideas.revise(db, a, "The disk slows down when Photos syncs large videos", src=ME, confidence=.7)
    ideas.link(db, b, "supports", a, src=LUCY)
    ideas.unlink(db, b, "supports", a, src=LUCY)
    ideas.commit(db, a, "tracked", src=ME, cue={"heard": "photos"})
    ideas.pin(db, b, src=ME)
    c = new(db, "Photos and Dropbox fight over the disk", kind="composite")
    ideas.compose(db, c, [a, b], src=LUCY)
    ideas.supersede(db, b, a, src=LUCY)
    got = ideas.get(db, a)
    assert (got["text"], got["rev"], got["confidence"], got["commitment"], got["cue"], got["holder"]) == \
        ("The disk slows down when Photos syncs large videos", 2, .7, "tracked", {"heard": "photos"}, ME)
    assert [(l["src"], l["type"], l["dst"]) for l in got["links"]] == sorted([(a, "part_of", c), (b, "refines", a)], key=lambda x: (x[1], x[0]))
    assert got["refs"] == ["disk:Macintosh HD"] and got["bus_first"] and ideas.get(db, b)["state"] == "superseded"
    with graph.opened() as g:
        assert [r[0] for r in g.execute("SELECT text FROM idea_revisions WHERE idea=? ORDER BY rev", (a,))][0] == "The disk slows down when Photos syncs"
    same_as_replay(db)


def test_a_group_goes_stale_when_a_part_reads_otherwise(db):
    a, b, c = new(db, "The fan is loud at night"), new(db, "The backup runs at night"), new(db, "Nights are noisy here", kind="composite")
    ideas.compose(db, c, [a, b], src=LUCY)
    ideas.revise(db, a, "The fan is loud after midnight", src=ME)
    assert ideas.get(db, c)["stale"] == 1


@pytest.mark.parametrize("claim, more, why", [
    ("", {}, "needs its claim"), ("The disk is slow", {"about": []}, "something it is about"), ("The disk is slow", {"source": []}, "needs its source"),
    ("The disk is slow. Photos is syncing now.", {}, "makes 2 claims"), ("pid 40957 links power and the helper", {}, "means nothing by itself"),
    ("It links node:4412 to storage", {}, "means nothing by itself"), ("slow disk", {}, "write it as a sentence"), ("The disk is slow", {"kind": "thought"}, "kind is one of"),
    ("The disk is slow", {"about": [{"link": {"type": "refines", "to": "m:000000000000"}}]}, "there is no idea"), ("word "*100, {}, "at most 400")])
def test_what_is_not_an_idea_is_refused_and_says_why(db, claim, more, why):
    with pytest.raises(ideas.Refused, match=why):
        new(db, claim, **more)
    assert db.execute("SELECT COUNT(*) FROM graph.ideas").fetchone()[0] == 0


def test_one_claim_is_read_by_eye():
    assert policy.single("The build took 3.5 min on node v24.14.1, e.g. last night") and policy.single("Dr. Ana asked for the report")
    assert len(policy.claims("First thing happened. Then another did; nobody saw it")) == 3


def test_only_the_owner_pins_and_rewords_the_owner(db):
    a = new(db, "I want short reports")
    with pytest.raises(ideas.Refused, match="owner's words"):
        ideas.revise(db, a, "Reports can be long", src=LUCY)
    with pytest.raises(ValueError):
        ideas.pin(db, a, src=LUCY)
    with pytest.raises(ideas.Refused, match="only the owner pins"):
        new(db, "Lucy would like this kept", src=LUCY, pinned=True)


def test_acting_comes_from_where_an_idea_came_from_never_from_how_sure(db):
    assert ideas.get(db, new(db, "The disk is nearly full", src=LUCY, confidence=1.0))["may_act"] is False
    assert ideas.get(db, new(db, "The disk is nearly full", src="collector:storage", confidence=.1))["may_act"] is True
    mine = new(db, "The disk is nearly full", confidence=.1)
    assert ideas.get(db, mine)["may_act"] is True
    ideas.revise(db, mine, src=ME, stale=True)
    assert ideas.get(db, mine)["may_act"] is False


def test_a_crash_resumes_with_nothing_doubled(db, monkeypatch):
    real = graph.apply
    for die_at in range(1, 6):
        seen = []

        def apply(g, m):
            seen.append(m)
            if len(seen) == die_at:
                raise sqlite3.OperationalError("killed")
            real(g, m)
        monkeypatch.setattr(graph, "apply", apply)
        with lucy_store.connect() as s, s:   # five changes in one go: the fold dies part way and nothing of it stays
            for n in range(5):
                ideas.say(s, "idea.form", {"id": f"m:{die_at}{n}", "claim": f"The run number {n} went well", "kind": "claim", "author": LUCY,
                                           "about": [{"ref": "run:x"}], "source": [{"kind": "who", "locator": "t"}], "confidence": .5}, LUCY, commit=False)
        assert db.execute("SELECT COUNT(*) FROM graph.ideas").fetchone()[0] == 5*(die_at-1)
        monkeypatch.setattr(graph, "apply", real)
        assert ideas.settle(db) and db.execute("SELECT COUNT(*) FROM graph.ideas").fetchone()[0] == 5*die_at
    same_as_replay(db)


def test_applying_a_message_twice_changes_nothing(db):
    a = new(db, "The disk is nearly full")
    ideas.revise(db, a, confidence=.9, src=ME)
    ideas.link(db, new(db, "The trash holds forty gigabytes"), "supports", a, src=ME)
    log = lucy_relay.log_of(db)
    with graph.opened() as g:
        was = graph.dump(g)
        with g:
            for m in [m for m in graph.messages(log) if m["kind"] != "idea.revise" or "claim" not in m["body"]]:
                graph.apply(g, m)
        assert graph.dump(g) == was


def test_the_fold_reads_no_clock_no_setting_and_no_model(db, monkeypatch):
    new(db, "The disk is nearly full")
    with lucy_store.connect() as s:
        log = lucy_relay.log_of(s)
        got = graph.messages(log)
    import random
    import time
    def no(*a, **k): raise AssertionError("not pure")
    with graph.opened() as g:
        g.execute("DELETE FROM ideas")
        g.execute("DELETE FROM idea_revisions")
        for mod, name in ((time, "time"), (random, "random"), (graph.lucy_config, "get"), (graph.lucy_config, "number")):
            monkeypatch.setattr(mod, name, no)
        for m in got:
            graph.apply(g, m)
        monkeypatch.undo()
        assert g.execute("SELECT COUNT(*) FROM ideas").fetchone()[0] == 1
        g.rollback()


def test_a_change_undone_by_its_transaction_never_happened(db):
    with pytest.raises(RuntimeError), db:
        lucy_memory._insert(db, "The disk is nearly full", "episode", now=1.0)
        raise RuntimeError
    assert db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0 and lucy_relay.log_of(db).read(0, ["idea.*"]) == []


# Memories are ideas ---------------------------------------------------------------------------------------------------

def test_a_memory_of_several_claims_is_a_group_of_single_ones(db):
    text = "Ask me before you delete anything. I keep old drafts on purpose. Backups run at night."
    mid = lucy_memory.remember(text, db=db)
    got = ideas.get(db, mid)
    assert (got["kind"], got["text"], got["words"]) == ("composite", "Ask me before you delete anything.", text)
    parts = [l["src"] for l in got["links"] if l["type"] == "part_of"]
    assert sorted(ideas.get(db, p)["text"] for p in parts) == sorted(policy.claims(text))
    assert [(r["id"], r["text"]) for r in lucy_memory.listing(db)] == [(mid, text)]   # still one memory, word for word
    for id in [mid, *parts]:
        i = ideas.get(db, id)
        assert i["about"] and i["source"] and i["bus_first"]


OLD = "INSERT INTO main.memories(id,text,form,hard,pinned,explicit,strength,half_life,uses,successes,failures,status,sources,created,last_used,hints,confidence) " \
      "VALUES(?,?,?,0,?,1,.8,30,3,1,0,?,?,?,?,?,.7)"


def test_old_memories_show_before_and_after_they_are_brought_over(db):
    with db:
        db.execute(OLD, ("m:aaaaaaaaaaaa", "I like short answers", "relation", 1, "active", '["owner"]', 100.5, 200.5, '{"said":"2026-12-01"}'))
        db.execute(OLD, ("m:bbbbbbbbbbbb", "State of mind of lucy at 10:00. Working set: - process 12 - process 13", "snapshot", 0, "active", '["lucy"]', 101, 101, "{}"))
        db.execute(OLD, ("m:cccccccccccc", "The disk was full in May", "episode", 0, "archived", '["auto","journal:7"]', 102, 102, '{"auto":"small"}'))
        db.execute("INSERT INTO main.memory_links VALUES('m:bbbbbbbbbbbb','m:aaaaaaaaaaaa','about',1,101,'b about a')")
        db.execute("INSERT INTO main.lineage VALUES('memory:m:cccccccccccc','journal:7',102)")
    look = lambda: ([tuple(r) for r in db.execute("SELECT id,text,form,pinned,explicit,strength,half_life,uses,successes,sources,created,last_used,hints,confidence FROM memories ORDER BY id")],
                    [tuple(r) for r in db.execute("SELECT src,dst,kind,at,roles FROM memory_links")], [tuple(r) for r in db.execute("SELECT item,source,at FROM lineage ORDER BY 1")])
    norm = lambda rows: ([(*r[:9], json.loads(r[9]), *r[10:12], json.loads(r[12]), r[13]) for r in rows[0]], rows[1], rows[2])
    before = norm(look())
    lucy_memory.use(db, "m:aaaaaaaaaaaa", now=300.0)   # a change to one brings them all
    assert carry.waiting(db) == 0 and carry.all(db) == 0
    after = norm(look())
    assert after[1:] == before[1:] and after[0][1:] == before[0][1:]
    assert lucy_memory.get(db, "m:aaaaaaaaaaaa")["uses"] == 4
    dump = ideas.get(db, "m:bbbbbbbbbbbb")
    assert dump["state"] == "dormant" and dump["text"] == "State of mind of lucy at 10:00." and "process 13" in dump["words"]
    assert lucy_memory.get(db, "m:cccccccccccc")["status"] == "archived" and db.execute("SELECT COUNT(*) FROM main.memories").fetchone()[0] == 3
    same_as_replay(db)


def test_the_audit_replays_the_log_and_sees_a_graph_that_was_touched(db):
    import lucytop.plane.audit as lucy_audit
    new(db, "The disk slows down when Photos syncs")
    check = lambda: next(r for r in lucy_audit.run(0) if r.name == "ideas")
    assert check().status == lucy_audit.PASS, check()
    with graph.opened() as g, g:
        g.execute("UPDATE ideas SET confidence=1.0")
    assert check().status == lucy_audit.FAIL


def test_what_a_dead_process_left_is_folded_by_the_next_look(db, monkeypatch):
    monkeypatch.setattr(ideas, "settle", lambda db: False)   # it died between its commit and the fold
    id = new(db, "The disk slows down when Photos syncs")
    assert ideas.get(db, id) is None
    monkeypatch.undo()
    assert carry.up_to_date(db) == (0, True) and ideas.get(db, id)["text"].startswith("The disk")


@pytest.mark.parametrize("claim, fine", [("It doesn't lift the owner's doors", False), ("This means the disk is full", False), ("And the disk is full too", False),
                                         ("This Mac has two disks", True), ("Italy is warm in June", True), ("So far the disk holds up", True)])
def test_a_claim_that_leans_on_what_came_before_is_refused(claim, fine):
    assert (policy.unreadable(claim) is None) == fine


def test_a_memory_of_several_claims_is_split_only_where_each_reads_by_itself(db):
    with db:
        id = lucy_memory.remember("The owner decides at an owner door. It never moves. Luke plans and leads the work.", db=db, source="luke")
    parts = [ideas.get(db, l["src"])["text"] for l in ideas.get(db, id)["links"] if l["type"] == "part_of"]
    assert sorted(parts) == ["Luke plans and leads the work.", "The owner decides at an owner door."]
    assert "It never moves" in lucy_memory.get(db, id)["text"]


def test_a_memory_at_rest_is_ranked_down_by_how_far_it_has_faded(db):
    import lucytop.knowledge.recall as lucy_recall
    with db:
        fresh, faded = (lucy_memory.remember(t, db=db) for t in ("The log summary ran over its cap", "The old printer sits in the hall"))
        for id, access in ((fresh, 1.0), (faded, 0.0)):
            lucy_memory._change(db, id, state="dormant", access=access)
    rows = lucy_recall._memories(["memory:"+fresh, "memory:"+faded])
    weight = lambda id: lucy_recall._archived_weight(rows["memory:"+id])
    assert rows["memory:"+fresh]["status"] == "archived" and weight(fresh) > .99 and weight(faded) == .5
