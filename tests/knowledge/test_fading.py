"""Beta 3 M3 part B: an idea nothing uses goes quiet, recall brings it back with its links, and says so when something newer
speaks against it. The owner's own ideas, pinned ones and open loops never go."""
import contextlib

import pytest

import lucytop.knowledge.memory as memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.mind.api as ideas
import lucytop.knowledge.recall as recall
import lucytop.plane.store as store
from tests.graph_help import idea

NOW = 1_800_000_000.0
DAY = 86400.0


@pytest.fixture
def db():
    with contextlib.closing(store.open_db()) as got:
        yield got


def state(db, node):
    return ideas.get(db, node[7:])["state"]


def made(db, text, **more):
    return idea(db, text, at=NOW, half_life=2.0, last_use=NOW, memory="episode", **more)


def test_unused_goes_quiet_and_recall_brings_it_back_with_its_links(db):
    a, b = made(db, "The backup slows the machine at noon"), made(db, "The backup runs at noon every day")
    ideas.link(db, b[7:], "supports", a[7:], src="session:lucy")
    assert memory.archive_decayed(db, NOW+DAY) == 0 and memory.archive_decayed(db, NOW+30*DAY) == 2
    assert state(db, a) == state(db, b) == "dormant"
    with contextlib.closing(lucy_mind.Mind(state=db, clock=lambda: NOW+31*DAY)) as mind:
        mind.inject("lucy", [a])
        assert mind.working_set("lucy") == []                        # quiet: not in mind, whatever touches it
        mind.mark_used("lucy", [a])
        assert [i["id"] for i in mind.working_set("lucy")] == [a]
    got = ideas.get(db, a[7:])
    assert got["state"] == "live" and got["links"][0]["type"] == "supports" and state(db, b) == "dormant"
    assert memory.archive_decayed(db, NOW+31*DAY+3600) == 0          # it has a fresh start


@pytest.mark.parametrize("which", ["owner", "pinned", "loop"])
def test_what_never_goes_quiet(db, which):
    more = {"owner": {"src": "owner:cli"}, "pinned": {"src": "owner:cli", "pinned": True}, "loop": {}}[which]
    kept = made(db, "The disk needs a second look in spring", **more)
    if which == "loop":
        ideas.commit(db, kept[7:], "tracked", src="session:lucy")
    assert memory.archive_decayed(db, NOW+3650*DAY) == 0 and state(db, kept) == "live"


def test_replaced_forgotten_and_wrong_ones_stay_away(db):
    old, new, gone, wrong = (made(db, t) for t in ("The disk holds one copy", "The disk holds two copies", "The fan is loud at night",
                                                   "The network drops every evening"))
    ideas.supersede(db, old[7:], new[7:], src="librarian:memory")
    memory.forget(gone[7:], source="lucy")
    ideas.revise(db, wrong[7:], src="owner:mind", state="dormant", confidence=0, valid_to=NOW)
    for node in (old, gone, wrong):
        assert memory.use(db, node[7:], NOW+DAY) is None and state(db, node) != "live"


def test_a_newer_idea_against_it_is_said(db):
    a = made(db, "The backup keeps three copies")
    memory.archive_decayed(db, NOW+30*DAY)
    b = idea(db, "The backup keeps one copy since the move", at=NOW+20*DAY, memory="episode")
    assert memory.against(db, a[7:]) is None
    ideas.link(db, b[7:], "contradicts", a[7:], src="session:luke")
    assert memory.against(db, a[7:]) == "The backup keeps one copy since the move" and memory.against(db, b[7:]) is None
    (hit,) = recall._memories([a]).values()
    assert hit["status"] == "archived" and hit["against"].startswith("The backup keeps one copy")
    import lucytop.knowledge.monologue as monologue
    assert "something newer says otherwise: The backup keeps one copy since the move" in monologue._why({**hit, "why": "keywords"}, db, NOW+31*DAY)


@pytest.mark.parametrize("strength, want", [("strong", "live"), ("keywords", "live"), ("weak", "dormant")])
def test_a_weak_match_never_wakes_one(db, strength, want):
    from lucytop.knowledge.mind.loop import Loop
    a = made(db, "The machine slows down whenever the backup runs")
    memory.archive_decayed(db, NOW+30*DAY)
    loop = Loop.__new__(Loop)
    loop.mind = lucy_mind.Mind(state=db)
    loop._recall("lucy", [{"id": a, "kind": "memory", "status": "archived", "strength": strength}])
    loop.mind.close()
    assert state(db, a) == want


def test_a_long_one_goes_and_comes_back_with_its_claims(db):
    mid = memory.remember("The backup starts at noon. The backup keeps three copies.", source="lucy", now=NOW)
    parts = [l["src"] for l in ideas.get(db, mid)["links"]]
    assert len(parts) == 2
    assert memory.archive_decayed(db, NOW+9000*DAY) == 3
    assert {ideas.get(db, i)["state"] for i in (mid, *parts)} == {"dormant"}
    memory.use(db, mid, NOW+9001*DAY)
    assert {ideas.get(db, i)["state"] for i in (mid, *parts)} == {"live"}
