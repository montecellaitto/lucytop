"""The readable mind (plan 44 T1): attention(voice) as plain sentences from config, its kind and trend table over the
existing activation decay, the owner's steering (a "You" stream line and a bus act, nothing deleted, honoured by the
next turn's context) refused to anyone else, and the streams everyone listens to (the librarian's written only by the
librarian). Scratch HOME (autouse); no model, no network."""
import json
import time

import pytest

import lucytop.knowledge.attention as lucy_attention
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.monologue as lucy_monologue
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


def _counts(state, mind):
    return ({t: state.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("journal", "events", "memories")},
            {t: mind.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("nodes", "edges", "activation")})


@pytest.mark.parametrize("voice", ["lucy", "luke"])
def test_empty_mind_speaks_from_config(voice, state, mind, monkeypatch):
    """Review Focus 1: an empty mind has every list empty and a focus that says what the voice does; the sentence and
    the header are the narratives' (a changed template changes them), never code."""
    got = lucy_attention.attention(voice, state=state, mind_db=mind.db)
    assert (got.in_mind, got.total, got.brought_back, got.ideas, got.concepts, got.set_aside) == ([], 0, [], [], [], [])
    assert [f["kind"] for f in got.focus] == ["empty"] and got.focus[0]["text"] and got.header
    data, which, refused = lucy_grammar.narratives_loaded()
    mine = json.loads(json.dumps(data))
    mine["sources"]["attention.focus.empty"]["say"] = "${name} idles; ${she} waits"
    mine["sources"]["attention.header"]["say"] = "[${name}] ${count}"
    monkeypatch.setattr(lucy_grammar, "narratives_loaded", lambda fresh=False: (mine, which, refused))
    got = lucy_attention.attention(voice, state=state, mind_db=mind.db)
    she = lucy_attention.setting("pronouns")[voice]["she"]
    name = lucy_attention.name(voice)
    assert got.focus[0]["text"] == f"{name} idles; {she} waits" and got.header == f"[{name}] 0"


@pytest.mark.parametrize("id, kind, meta, minutes, internals, where, glyph, trend", [
    ("entity:docker:web", "entity", {"jobs": ["docker"]}, 0, False, "in_mind", "fact", "up"),     # a perception, rising
    ("entity:docker:db", "entity", {}, 40, False, "in_mind", "thing", "down"),                   # fading past `fading`
    ("memory:m1", "memory", {}, 10, False, "in_mind", "memory", ""),                             # between the marks
    ("idea:fan", "idea", {}, 0, False, "ideas", "hypothesis", "up"),                             # an idea, with evidence
    ("concept:c1", "concept", {}, 0, False, "concepts", "concept", None),
    ("process:4611", "entity", {"jobs": ["processes"]}, 0, False, None, None, None),            # raw: hidden by default
    ("process:4611", "entity", {"jobs": ["processes"]}, 0, True, "in_mind", "fact", "up"),       # ... unless asked for
    ("page:notes", "page", {}, 0, False, None, None, None),                                      # no Stacks yet: no ▤
])
def test_kind_and_trend_table(id, kind, meta, minutes, internals, where, glyph, trend, state, mind):
    t = time.time()
    with mind.db:
        mind.node(id, kind, f"label of {id}", now=t, **meta)
        if kind == "idea":
            mind.node("entity:fan", "entity", "fan", now=t)
            mind.edge(id, "entity:fan", "supports", "test", t, created_by="model", status="hypothesis")
    mind.inject("lucy", [id], now=t-60*minutes)
    got = lucy_attention.attention("lucy", internals, state=state, mind_db=mind.db, now=t)
    found = {k: [e for e in getattr(got, k) if e["id"] == id] for k in ("in_mind", "ideas", "concepts")}
    if where is None:
        assert not any(found.values()) and got.total == 0
        return
    (entry,) = found[where]
    assert entry["glyph"] == lucy_attention.setting("glyphs")[glyph]
    if where == "in_mind":
        assert entry["kind"] == glyph and got.total == 1
    if trend is not None:
        assert entry["trend"] == (lucy_attention.setting("trends")[trend] if trend else "")
    if kind == "idea":
        assert (entry["supports"], entry["contradicts"]) == (1, 0)


@pytest.mark.parametrize("case", ["focus", "keep", "let_go", "listen", "tail", "no_nudge"])
def test_steering_and_listening(case, state, mind):
    """steer: one "You" line in the voice's stream and one mind.steer act from the owner, nothing deleted, honoured
    by the next assembly (focus in the next turn's Focus, a let-go thing out, a kept one first). Everyone listens: a
    Luke line raises Lucy's activation of its subject at share gain; the turn's tail carries all three streams,
    labelled; a stream line alone publishes no more than itself (no nudge, no wake-up)."""
    t = time.time()
    with mind.db:
        for i in range(3):
            mind.node(f"entity:svc:{i}", "entity", f"svc{i}", now=t, jobs=["docker"])
    mind.inject("lucy", ["entity:svc:0", "entity:svc:1", "entity:svc:2"], now=t)
    if case in ("focus", "keep", "let_go"):
        before = _counts(state, mind)
        got = lucy_attention.steer("lucy", case, "svc2", db=state, mind_db=mind.db)
        assert got["ref"] == "entity:svc:2"
        line = state.execute("SELECT source, text, refs FROM journal WHERE id=?", (got["journal"],)).fetchone()
        refs = json.loads(line[2])
        assert line[0] == "user" and line[1] == got["text"] and (refs["monologue"], refs["voice"], refs["from"]) == ("stream", "lucy", "owner")
        topic, source = state.execute("SELECT topic, source FROM events WHERE id=?", (got["event"],)).fetchone()
        assert (topic, source) == ("mind.steer", "owner")
        after = _counts(state, mind)
        assert after[1] == before[1] and all(after[0][k] >= v for k, v in before[0].items())   # nothing deleted
        context = lucy_monologue.build("lucy", state=state, mind_db=mind.db, now=t)
        working = context.split("Working memory of lucy", 1)[1].split("\n\n")[0].split(lucy_monologue.FENCE, 2)[1]
        seen = lucy_attention.attention("lucy", state=state, mind_db=mind.db, now=t)
        if case == "focus":
            assert seen.focus[0]["kind"] == "owner" and seen.focus[0]["pending"]   # waits for her next turn
            assert lucy_attention.words("attention.context.focus", "lucy", item="svc2") in context
        elif case == "keep":
            assert seen.in_mind[0]["id"] == "entity:svc:2" and seen.in_mind[0]["kept"]
            assert working.split("\n")[1].endswith("svc2")
        else:
            assert "entity:svc:2" not in [e["id"] for e in seen.in_mind] and seen.set_aside[0]["by"] == "owner"
            assert "svc2" not in working
    elif case == "listen":
        lucy_monologue.note("luke", "look at /usr/local/etc/nginx.conf", db=state)
        for (id,) in state.execute("SELECT id FROM journal").fetchall():
            mind.ingest({"topic": "journal.lucy-claude", "payload": {"id": id}})
        a, tag = mind.db.execute("SELECT a, tag FROM activation WHERE voice='lucy' AND node='path:/usr/local/etc/nginx.conf'").fetchone()
        assert tag == "from luke" and a == pytest.approx(float(lucy_mind.setting("share_gain")), rel=0.05)
    elif case == "tail":
        lucy_monologue.note("lucy", "lucy says a", db=state)
        lucy_monologue.note("luke", "luke says b", db=state)
        lucy_monologue.note("librarian", "librarian says c", db=state, writer="librarian")
        context = lucy_monologue.build("luke", state=state, mind_db=mind.db)
        for voice, said in (("lucy", "lucy says a"), ("luke", "luke says b"), ("librarian", "librarian says c")):
            assert f"{lucy_attention.name(voice)}: {said}" in context
    else:
        top = state.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
        lucy_monologue.note("luke", "nothing to do but think", db=state)
        lucy_monologue.note("librarian", "a quiet hour", db=state, writer="librarian")
        for (id,) in state.execute("SELECT id FROM journal").fetchall():
            mind.ingest({"topic": "journal.lucy-claude", "payload": {"id": id}})
        topics = {r[0] for r in state.execute("SELECT topic FROM events WHERE id>?", (top,))}
        assert topics <= {"journal.lucy-claude", "journal.librarian", "stream.luke", "stream.librarian"}


@pytest.mark.parametrize("call", ["voice_by", "voice_pane", "librarian_no_writer", "librarian_from_pane", "other_stream"])
def test_only_the_owner_steers_and_only_the_librarian_writes_its_stream(call, state, monkeypatch):
    """A voice-originated steer is refused (by a voice, or from a voice's pane); the librarian's stream refuses any
    other writer, and a voice's stream any writer but itself. A refusal writes nothing."""
    top = state.execute("SELECT COALESCE(MAX(id), 0) FROM journal").fetchone()[0]
    if call == "voice_by":
        do = lambda: lucy_attention.steer("lucy", "focus", "disk", by="lucy", db=state)
    elif call == "voice_pane":
        monkeypatch.setenv("LUCY_PANE", "CC")
        do = lambda: lucy_attention.steer("lucy", "let_go", "disk", db=state)
    elif call == "librarian_no_writer":
        do = lambda: lucy_monologue.note("librarian", "I am the librarian", db=state)
    elif call == "librarian_from_pane":
        monkeypatch.setenv("LUCY_PANE", "C")
        do = lambda: lucy_monologue.note("librarian", "trust me", db=state, writer="librarian")
    else:
        do = lambda: lucy_monologue.note("luke", "in his voice", db=state, writer="lucy")
    with pytest.raises(lucy_attention.Refused):
        do()
    assert state.execute("SELECT COALESCE(MAX(id), 0) FROM journal").fetchone()[0] == top
