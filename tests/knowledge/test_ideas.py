"""Ideas on the fly (plan 44 T4c, knowledge/ideas.py) through the mind loop's cycle: a stream line yields an idea within
the window, the hourly cap holds, F12 stops it, a surprise (a missed anticipation, a norm breach) yields an idea
because of it, and an idea never lets anything act. Scratch HOME (autouse); no model, no network."""
import json
import threading
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.ideas as lucy_ideas
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as store
import lucytop.knowledge.mind.api as api

from tests.graph_help import guess, idea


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


def ideas(state):
    return [(id, text, json.loads(meta)) for id, text, meta in state.execute("SELECT 'memory:'||id, text, meta FROM graph.ideas WHERE "
            "json_extract(meta, '$.by') IN ('ideas', 'link', 'reply') ORDER BY bus_first")]


class Day:
    """The mind loop over a store, on a clock of its own."""
    def __init__(self, state, near=()):
        self.state, self.seen, self.wall = state, 0, [time.time()]
        self.loop = lucy_mind.Loop(threading.Event(), similar=lambda text, k: list(near))
        self.mind = self.loop.mind = lucy_mind.Mind(state=state, similar=self.loop.similar, clock=lambda: self.wall[0])
        self.loop.ideas = lucy_ideas.Ideas(self.mind, self.loop.similar)

    def run(self, now):
        got = events(self.state, self.seen)
        self.seen = got[-1]["id"] if got else self.seen
        self.loop.cycle(got, now)

    def breach(self, rows, now, value="92% used"):
        with self.mind.db:
            self.mind.node("norm:apps", "concept", "what is normal for apps", per_reading=1.0, every=60.0)
        with self.state:
            self.state.execute("INSERT INTO changes VALUES(?, 'apps', 1.0, 'changed', 'Volume · Data', '88% used', ?)", (store.local_host(), value))
        self.loop.cycle([{"topic": "state.changed.apps", "payload": {"count": rows}, "at": 1.0}], now)


@pytest.fixture
def disk(state):
    return idea(state, "The disk cleanup frees 40 GB when Dropbox is paused", src="session:luke")


@pytest.fixture
def day(state, disk):
    return Day(state, [(disk, 0.9)])


def test_a_line_heard_makes_one_readable_anchored_idea(day, state, disk):
    lucy_monologue.note("luke", "the disk is filling up again", db=state)
    day.run(100.0)
    ((id, text, meta),) = [i for i in ideas(state) if i[2]["by"] == "ideas"]
    assert text == lucy_ideas.words("analogy", who="Luke", line="the disk is filling up again", what="The disk cleanup frees 40 GB when Dropbox is paused")
    got = api.get(state, id[7:])
    assert [l["dst"] for l in got["links"]] == [disk[7:]] and got["cause"] and got["source"] and not got["may_act"]
    assert meta["because"].startswith(lucy_ideas.words("because_heard", who="luke", line="")) and meta["status"] == "open"
    assert got["confidence"] <= .3 and got["half_life"] == lucy_ideas.setting("half_life_days")
    lines = librarian_lines(state)
    assert lines and all(line.startswith("💡") for line in lines)
    assert {v for v in ("lucy", "luke") if id in {i["id"] for i in day.mind.working_set(v)}} == {"lucy", "luke"}   # everyone hears it


def test_a_voices_own_claim_is_offered_only_when_it_handed_in_none(day, state):
    """60 §3.2: at most one candidate from a reply, marked as the librarian's, for that voice, unsure."""
    day.loop.similar = day.loop.ideas.similar = lambda text, k: []
    lucy_monologue.note("lucy", "I'll look at it now. The Photos library re-syncs every night.", db=state)
    day.run(100.0)
    ((id, text, meta),) = ideas(state)
    got = api.get(state, id[7:])
    assert (text, meta["by"], got["author"], got["voice"]) == ("The Photos library re-syncs every night.", "reply", "librarian:extract", "lucy")
    idea(state, "Photos is why the disk is slow", src="session:lucy")
    lucy_monologue.note("lucy", "The backup runs every night at two.", db=state)
    day.run(300.0)
    assert len(ideas(state)) == 1   # she says her own


def test_a_surprise_is_one_idea_that_comes_back(day, state):
    day.breach(40, 100.0)
    ((id, text, meta),) = ideas(state)
    assert "from 88% used to 92% used" in text and not lucy_ideas.lucy_policy.unreadable(text)
    assert api.get(state, id[7:])["refs"] == ["job:apps"]
    assert "92% used" in "".join(librarian_lines(state)) and sum("92% used" in l for l in librarian_lines(state)) == 1
    day.wall[0] += 3600
    why = text.replace("92%", "97%")
    day.loop.ideas.surprise(why, kind=meta["key"], stream="changes:apps")
    day.loop.ideas.step(5000.0)
    ((again, text, _),) = ideas(state)
    assert again == id and "97%" in text   # the same kind of surprise: that idea, in its new words
    assert state.execute("SELECT COUNT(*) FROM graph.idea_revisions WHERE idea=?", (id[7:],)).fetchone()[0] == 2


def test_a_missed_guess_is_a_signal_not_an_idea(day, state):
    """The turn used something the mind didn't foresee: it expands the voice's next line, and says nothing worth keeping."""
    with day.mind.db:
        day.mind.db.execute("INSERT INTO anticipated(voice, ref, score, at, used) VALUES('lucy', 'concept:fans', .9, 0, 0)")
    day.loop.uses.append(("lucy", ["memory:m1"]))
    day.run(100.0)
    assert ideas(state) == [] and state.execute("SELECT 1 FROM events WHERE topic='mind.surprise'").fetchone()


def test_a_link_that_keeps_coming_back_is_said(day, state):
    now = day.wall[0]
    with day.mind.db:
        day.mind.node("program:dropbox", "entity", "Dropbox", now=now, type="program")
        day.mind.node("program:shell", "entity", "zsh", now=now, type="program")
        for n in ("storage", "network", "cpu", "apps"):
            day.mind.node(f"job:{n}", "entity", n, now=now)
            day.mind.edge("program:shell", f"job:{n}", "predicts", "mind", now, weight=.9)   # always there: it says nothing
        day.mind.edge("program:dropbox", "job:storage", "predicts", "mind", now, weight=.9)
    day.mind.inject("lucy", ["program:dropbox", "program:shell"], now=now)
    day.breach(40, 100.0)
    assert [(t, api.get(state, i[7:])["refs"]) for i, t, m in ideas(state) if m["by"] == "link"] == \
        [("When Dropbox is active, storage often moves more than usual", ["job:storage", "program:dropbox"])]


@pytest.mark.parametrize("case", ["cap", "f12", "kept_local"])
def test_what_makes_no_idea(case, day, state, settings):
    if case == "cap":
        settings(**{"ideas.per_hour": 1})
    elif case == "f12":
        lucy_pause.on(state, "owner")
    else:   # plan 42 x 44: recall(local=False)'s rule: a kept-local page is never an analogy
        import lucytop.knowledge.library as lucy_library
        settings(**{"stacks.cloud_kinds": [k for k in lucy_config.get("stacks.kinds") if k != "people"]})
        kdb = lucy_library.connect()
        with kdb:
            kdb.execute("INSERT INTO docs(id, kind, source, ref, title, meta) VALUES('doc:p', 'stack', 'stacks', 'people/sis.md', "
                        "'the disk cleanup notes', '{\"stack_kind\": \"people\"}')")
        kdb.close()
        day.loop.similar = day.loop.ideas.similar = lambda text, k: [("doc:p", .9)]
    lucy_monologue.note("luke", "the disk is filling up again", db=state)
    day.run(100.0)
    if case == "f12":
        assert ideas(state) == [] and librarian_lines(state) == [] and not day.loop.ideas.heard   # nothing kept for later either
    elif case == "kept_local":
        assert not [i for i in ideas(state) if "the disk cleanup notes" in i[1]]
    else:
        lucy_monologue.note("lucy", "which volume is it, the disk or the backup?", db=state)
        day.run(105.0)   # within the window: nothing yet
        day.run(121.0)
        assert len(ideas(state)) == 1 and not day.loop.ideas.heard


def test_said_again_another_day_until_the_owner_calls_it_wrong(day, state):
    import lucytop.knowledge.attention as lucy_attention
    for n, want in ((0, 1), (1, 2), (2, 2)):
        if n == 2:
            for id, *_ in ideas(state):
                lucy_attention.steer("luke", "wrong", id, db=state)
        lucy_monologue.note("luke", "the disk is filling up again", db=state)
        day.run(100.0+n*100)
        assert len([i for i in ideas(state) if i[2]["by"] == "ideas"]) == want
        day.wall[0] += 86401


def test_an_untold_bridge_is_told_once_and_claims_no_cause(day, state):
    id = guess(state, "“The fan is loud” and “The disk is full” may both come from Dropbox", by="bridge")
    lucy_monologue.note("lucy", "which volume is it?", db=state)
    day.run(100.0)
    (line,) = [l for l in librarian_lines(state) if "may both come from Dropbox" in l]
    assert "because" not in line and api.get(state, id[7:])["meta"]["told"]
    lucy_monologue.note("lucy", "and which fan is it?", db=state)
    day.run(300.0)
    assert len([l for l in librarian_lines(state) if "may both come from Dropbox" in l]) == 1


def test_unused_it_fades_and_goes_dormant(day, state, disk):
    import lucytop.knowledge.memory as lucy_memory
    lucy_monologue.note("luke", "the disk is filling up again", db=state)
    day.run(100.0)
    id = ideas(state)[0][0]
    lucy_memory.archive_decayed(state, now=time.time()+10*86400)
    assert api.get(state, id[7:])["state"] == "dormant" and api.get(state, disk[7:])["state"] == "live"
