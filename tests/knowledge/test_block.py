"""Beta 3 M3 part B: what a voice hands in as ideas (knowledge/mind/block.py, the `ideas` tool): each change taken or refused
by itself, with the reason; the author and the source come from the turn, never from the block."""
import contextlib
import re
import time

import pytest

import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.mind.api as ideas
import lucytop.knowledge.mind.block as block
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.store as store
from tests.graph_help import idea


@pytest.fixture
def db():
    with contextlib.closing(store.open_db()) as got:
        yield got


def take(db, text):
    return block.take(db, text, src="session:lucy", source=["session:lucy"])


def test_new_revise_link_commit(db):
    old = idea(db, "The disk was slow during the last sync")[7:]
    (ok, said), = take(db, f'ideas:\n  - new: {{text: "Photo sync slows the disk", kind: claim, about: [ref: path:/Volumes/Photos, link: {{refines: "{old}"}}], confidence: 0.6}}')
    new = said.split()[1]
    got = ideas.get(db, new)
    assert ok and (got["author"], got["confidence"], got["refs"]) == ("session:lucy", .6, ["path:/Volumes/Photos"])
    assert [(l["src"], l["type"], l["dst"]) for l in got["links"]] == [(new, "refines", old)]
    out = take(db, f"""```yaml
- revise: {{id: "#{new}", text: "Photo sync slows the outer disk"}}
- link: {{from: {new}, type: supports, to: {old}}}
- commit: {{id: {new}, commitment: tracked, cue: {{words: "photo sync"}}}}
```""")
    assert [ok for ok, _ in out] == [True]*3, out
    got = ideas.get(db, new)
    assert (got["text"], got["rev"], got["commitment"], got["cue"]) == ("Photo sync slows the outer disk", 2, "tracked", {"heard": "photo sync"})
    assert not got["may_act"]


@pytest.mark.parametrize("change, why", [
    ('new: {text: "The fan is loud at night"}', "something it is about"),
    ('new: {text: "It is loud at night", about: [job:fan]}', "leans on something said before"),
    ('new: {text: "The fan is loud. The disk is slow.", about: [job:fan]}', "2 claims"),
    ('new: {text: "The fan is loud at night", about: [link: {supports: m:0000000000aa}]}', "there is no idea m:0000000000aa"),
    ('new: {text: "The fan is loud at night", about: [job:fan], author: owner}', "new takes about, confidence, evidence, kind, text, via"),
    ('new: {text: "the DISK is nearly full", about: [job:disk]}', "says that already"),
    ('revise: {id: OWNED, text: "The disk is quite empty"}', "the owner's words"),
    ('commit: {id: OWNED, commitment: done}', "the owner holds that loop"),
    ('erase: {id: OWNED}', "each change is one of"),
])
def test_refused_with_the_reason_and_the_rest_goes_on(db, change, why):
    own = idea(db, "The disk is nearly full", src="owner:cli")[7:]
    ideas.commit(db, own, "tracked", src="owner:cli")
    out = take(db, f'- {change.replace("OWNED", own)}\n- new: {{text: "The fan was replaced in spring", about: [job:fan]}}')
    assert [ok for ok, _ in out] == [False, True] and why in out[0][1], out
    assert ideas.get(db, own)["commitment"] == "tracked" and ideas.get(db, own)["text"] == "The disk is nearly full"


def test_unreadable_blocks(db):
    for text in ("", "just words", "ideas: [", "- new: {text: a}\n"*(block.MOST+1), "x"*(block.BYTES+1)):
        with pytest.raises(ideas.Refused):
            take(db, text)


def test_the_tool_answers_the_voice_and_the_idea_is_in_mind(db, monkeypatch):
    monkeypatch.setenv("LUCY_PANE", "CC")
    said = lucy_mcp.ideas('- new: {text: "The backup runs twice a night", about: [job:storage]}\n- new: {text: "nope", about: [job:storage]}')
    assert re.match(r"OK: new m:\w+\nRefused: new “nope”: it doesn't say anything yet", said), said
    assert lucy_mcp.ideas("just words").startswith("Error: a block is a list")
    node = "memory:"+said.split()[2]
    assert ideas.get(db, node[7:])["author"] == "session:luke"
    from lucytop.plane import bus
    with contextlib.closing(lucy_mind.Mind(state=db)) as mind:
        for e in bus.fetch(db, 0, ["idea.*"]) if hasattr(bus, "fetch") else _events(db):
            mind.ingest(e)
        assert [i["id"] for i in mind.working_set("luke")] == [node] == [i["id"] for i in mind.working_set("lucy")]
        a = {v: mind.db.execute("SELECT a FROM activation WHERE voice=?", (v,)).fetchone()[0] for v in ("lucy", "luke")}
        assert a["luke"] > a["lucy"]


def _events(db):
    import json
    return [{"topic": t, "source": s, "payload": json.loads(p), "envelope": json.loads(e or "{}"), "at": time.time()}
            for t, s, p, e in db.execute("SELECT topic, source, payload, envelope FROM events WHERE topic LIKE 'idea.%' ORDER BY id")]


def test_a_loop_whose_cue_came_is_in_mind_for_both(db):
    import lucytop.knowledge.mind.loops as loops
    a = idea(db, "The photo sync needs a second look", src="owner:cli")
    ideas.commit(db, a[7:], "tracked", src="owner:cli", cue={"at": time.time()-1})
    loops.fire(db, ())
    with contextlib.closing(lucy_mind.Mind(state=db)) as mind:
        mind.ingest(_events(db)[-1])
        assert [i["id"] for i in mind.working_set("luke")] == [a] == [i["id"] for i in mind.working_set("lucy")]
