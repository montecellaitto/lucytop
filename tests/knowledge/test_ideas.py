"""Ideas on the fly (plan 44 T4c, knowledge/ideas.py) through the mind loop's cycle: a stream line yields an idea within
the window, the hourly cap holds, F12 stops it, a surprise (a missed anticipation, a norm breach) yields an idea
because of it, and an idea is only ever a hypothesis. Scratch HOME (autouse); no model, no network."""
import json
import threading
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.ideas as lucy_ideas
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as store


@pytest.fixture
def state():
    db = store.open_db()
    yield db
    db.close()


def events(state, after=0):
    return [{"id": id, "topic": t, "payload": json.loads(p) if p else {}, "at": at}
            for id, t, p, at in state.execute("SELECT id, topic, payload, at FROM events WHERE id>? ORDER BY id", (after,))]


def librarian_lines(state):
    return [r[0] for r in state.execute("SELECT text FROM journal WHERE source='librarian' AND "
                                        "json_extract(refs, '$.monologue')='stream' ORDER BY id")]


def ideas(mind):
    return [(id, label, json.loads(meta)) for id, label, meta in
            mind.db.execute("SELECT id, label, meta FROM nodes WHERE kind='idea' AND json_extract(meta, '$.by')='ideas' ORDER BY created")]


@pytest.mark.parametrize("case", ["heard", "cap", "f12", "missed", "breach", "next_day", "kept_local", "borrowed"])
def test_ideas_on_the_fly(case, state, settings):
    settings(**{"ideas.per_hour": 1 if case == "cap" else 12, "ideas.per_window": 4 if case == "borrowed" else lucy_config.get("ideas.per_window")})
    if case == "kept_local":   # plan 42 x 44: recall(local=False)'s rule: a kept-local page is never an analogy
        import lucytop.knowledge.library as lucy_library
        settings(**{"stacks.cloud_kinds": [k for k in lucy_config.get("stacks.kinds") if k != "people"]})
        kdb = lucy_library.connect()
        with kdb:
            kdb.execute("INSERT INTO docs(id, kind, source, ref, title, meta) VALUES('doc:p', 'stack', 'stacks', 'people/sis.md', "
                        "'the disk cleanup notes', '{\"stack_kind\": \"people\"}')")
        kdb.close()
    loop = lucy_mind.Loop(threading.Event(), similar=lambda text, k: [("doc:p" if case == "kept_local" else "memory:m1", 0.9)])
    wall = [time.time()]
    loop.mind = lucy_mind.Mind(state=state, similar=loop.similar, clock=lambda: wall[0])
    loop.ideas = lucy_ideas.Ideas(loop.mind, loop.similar)
    with loop.mind.db:
        loop.mind.node("memory:m1", "memory", "the disk cleanup notes")
    seen = 0

    def run(now):
        nonlocal seen
        got = events(state, seen)
        seen = got[-1]["id"] if got else seen
        loop.cycle(got, now)
    if case == "f12":
        lucy_pause.on(state, "owner")
    if case == "missed":   # the mind predicted one thing, the turn used another: a surprise (ToM 5)
        with loop.mind.db:
            loop.mind.db.execute("INSERT INTO anticipated(voice, ref, score, at, used) VALUES('lucy', 'concept:fans', .9, 0, 0)")
        loop.uses.append(("lucy", ["memory:m1"]))
        run(100.0)
    elif case == "breach":   # one reading changed far more rows than the job's norm
        with loop.mind.db:
            loop.mind.node("norm:apps", "concept", "what is normal for apps", per_reading=1.0, every=60.0)
        with state:   # what changed, in its own words (the surprise's sentence)
            state.execute("INSERT INTO changes VALUES(?, 'apps', 1.0, 'changed', 'Volume · Data', '88% used', '92% used')",
                          (store.local_host(),))
        loop.cycle([{"topic": "state.changed.apps", "payload": {"count": 40}, "at": 1.0}], 100.0)
    else:
        if case == "borrowed":   # an untold bridge made earlier from perception, and an anticipated next: neither was
            with loop.mind.db:   # caused by the line heard, so neither says it was (the greeting's "new and active")
                loop.mind.node("idea:new:x", "idea", "new and active: a microphone", now=wall[0], status="open", by="bridge")
                loop.mind.node("concept:fans", "concept", "the fans")
                loop.mind.db.execute("INSERT INTO anticipated(voice, ref, score, at, used) VALUES('luke', 'concept:fans', .9, 0, 0)")
        lucy_monologue.note("luke", "the disk is filling up again", db=state)
        run(100.0)
    made = ideas(loop.mind)
    if case == "borrowed":
        told = {m[1]: m[2].get("because") for m in made}
        assert told[lucy_ideas.words("bridge", what="new and active: a microphone")] == ""
        assert told[lucy_ideas.words("next", what="the fans")] == ""
        assert not [l for l in librarian_lines(state) if ("microphone" in l or "the fans" in l) and "luke" in l]
        return
    if case == "kept_local":   # its title, "the disk cleanup notes", never comes back as an analogy
        assert not [m for m in made if "the disk cleanup notes" in m[1]]
        return
    if case == "f12":
        assert made == [] and librarian_lines(state) == [] and not loop.ideas.heard   # nothing kept for later either
        return
    assert made and all(m[2]["status"] == "open" for m in made)
    assert librarian_lines(state) and all(line.startswith("💡") for line in librarian_lines(state))   # everyone hears it
    for (status, roles), in [[r] for r in loop.mind.db.execute(
            "SELECT status, roles FROM edges WHERE src IN (SELECT id FROM nodes WHERE kind='idea')")]:
        assert status == "hypothesis" and not (roles and lucy_grammar.may_act(lucy_grammar.parse(roles)))   # never may_act
    if case in ("missed", "breach"):
        assert made[0][2]["because"].startswith(lucy_ideas.words("because_surprise", why=""))
        assert case == "missed" or "from 88% used to 92% used" in made[0][2]["because"]
        return
    analogy = lucy_ideas.words("analogy", what="the disk cleanup notes")
    assert analogy in [m[1] for m in made] and made[0][2]["because"].startswith(lucy_ideas.words("because_heard", who="luke", line=""))
    if case == "next_day":   # said again another day; once the owner calls it wrong (W), never again
        for day, wrong in ((1, False), (2, True)):
            if wrong:
                with loop.mind.db:
                    for id, label, _ in ideas(loop.mind):
                        if label == analogy:
                            loop.mind.node(id, "idea", label, status="contradicted")
            wall[0] += 86400
            lucy_monologue.note("luke", "the disk is filling up again", db=state)
            run(100.0+day*100)
            said = [m for m in ideas(loop.mind) if m[1] == analogy]
            assert len(said) == 2 and (not wrong or said[-1][2]["status"] == "contradicted")   # day 1 a second time; day 2 none
        return
    count = len(made)
    lucy_monologue.note("lucy", "which volume is it, the disk or the backup?", db=state)
    run(105.0)   # within the window: coalesced, nothing yet
    assert len(ideas(loop.mind)) == count
    run(121.0)   # the window passed: the line is heard (unless the hour's cap is spent); its analogy was said today and
    # no bridge goes through a line, so it may make nothing new
    assert (len(ideas(loop.mind)) == 1 if case == "cap" else count <= len(ideas(loop.mind)) <= count+2) and not loop.ideas.heard
