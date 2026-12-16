"""The readable mind (plan 44 T1): attention(voice) as plain sentences from config, its kind and trend table over the
existing activation decay, the owner's steering (a "You" stream line and a bus act, nothing deleted, honoured by the
next turn's context) refused to anyone else, and the streams everyone listens to (the librarian's written only by the
librarian). Scratch HOME (autouse); no model, no network."""
import json
import threading
import time

import pytest
import yaml

import conftest
import lucytop.knowledge.attention as lucy_attention
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.plane.journal as lucy_journal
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
def test_empty_mind_speaks_from_config(voice, state, mind, monkeypatch, tmp_path):
    """Review Focus 1: an empty mind has every list empty and a focus that says what the voice does; the sentence and
    the header are the narratives' (a changed template changes them), never code. A personal narratives copy that
    lacks the newer sentences falls back to the shipped ones, never a blank."""
    got = lucy_attention.attention(voice, state=state, mind_db=mind.db)
    assert (got.in_mind, got.total, got.brought_back, got.ideas, got.concepts, got.set_aside) == ([], 0, [], [], [], [])
    assert [f["kind"] for f in got.focus] == ["empty"] and got.focus[0]["text"] and got.header
    with monkeypatch.context() as m:   # no store at all yet: still the empty mind, never "unavailable"
        m.setattr(store, "path", lambda: tmp_path/"none"/"state.sqlite3")
        assert [f["kind"] for f in lucy_attention.attention(voice, mind_db=mind.db).focus] == ["empty"]
    shipped = yaml.safe_load((lucy_grammar.lucy_config.ROOT/lucy_grammar.NARRATIVES).read_text(encoding="utf-8"))
    shipped["sources"] = {k: v for k, v in shipped["sources"].items() if not k.startswith(("attention.", "context."))}
    lucy_grammar.personal_narratives().write_text(yaml.safe_dump(shipped, allow_unicode=True), encoding="utf-8")
    assert lucy_grammar.narratives_loaded(fresh=True)[1] == "yours"
    again = lucy_attention.attention(voice, state=state, mind_db=mind.db)
    assert (again.focus[0]["text"], again.header) == (got.focus[0]["text"], got.header)
    lucy_grammar.personal_narratives().unlink()
    lucy_grammar.narratives_loaded(fresh=True)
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
    pytest.param("page:notes", "page", {}, 0, False, "in_mind", "page", "up",                    # Stacks are here (plan 42): ▤
                 id="page:notes-page-meta7-0-False-None-None-None"),   # its id from before Stacks (collected.txt)
    ("episode:lucy-claude|CC|s", "episode", {}, 0, False, "in_mind", "episode", "up"),           # T6: narrated, as Thinking
])
def test_kind_and_trend_table(id, kind, meta, minutes, internals, where, glyph, trend, state, mind):
    t = time.time()
    with mind.db:
        mind.node(id, kind, "lucy-claude reply: tidy the logs" if kind == "episode" else f"label of {id}", now=t, **meta)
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
    if kind == "episode":   # the card, the graph and --mind show all read this label
        assert entry["label"] == entry["text"] == "Luke replied: tidy the logs"


@pytest.mark.parametrize("internals, shown", [(False, "helper"), (True, "helper runs pid 65938.")])
def test_a_service_fact_hides_its_pid_but_in_everything(internals, shown, state, mind, monkeypatch):
    """In mind says a service by its name, not "runs pid N"; Everything keeps the raw fact."""
    t = time.time()
    with mind.db:
        mind.node("entity:svc:helper", "entity", "helper", now=t)
    mind.inject("lucy", ["entity:svc:helper"], now=t)
    monkeypatch.setattr(lucy_mind.Mind, "_line", lambda self, node, label: "helper runs pid 65938.")
    got = lucy_attention.attention("lucy", internals, state=state, mind_db=mind.db, now=t)
    assert [e["text"] for e in got.in_mind] == [shown]


@pytest.mark.parametrize("kind, text, shown", [
    ("finding", "remembered m:90d6a3bedc76: State of mind", "State of mind"),
    ("reply", "I stopped pid 123", "I stopped pid 123"),                      # said: kept as said
    ("action", "forget m:90d6a3bedc76", "forget m:90d6a3bedc76")])            # what ran: verbatim
def test_activity_rows_leave_out_raw_memory_ids(kind, text, shown):
    import lucytop.ui.sections.activity as lucy_activity
    item = {"episode": "e", "at": 1.0, "source": "lucy-claude", "kind": kind, "text": text}
    row = lucy_activity.Activity().lines({"items": [item], "now": 2.0}, 120, None)[-1][0]
    assert row.split(kind, 1)[1].strip() == shown


@pytest.mark.parametrize("nodes, internals, shown", [
    ([("episode:task|a", "task action: llm memory_judge claude/default in=10194B out=0B 29ms failed")], False, []),  # an LLM call record
    ([("entity:applications:x", "Python  lucytop.py  PID 70798")], False, []),                        # a process entity by label
    ([("entity:applications:x", "Python  lucytop.py  PID 70798")], True, ["Python  lucytop.py  PID 70798"]),   # Everything: shown
    ([("episode:task|e1", "task error: mind_reflect failed"), ("episode:task|e2", "task error: mind_reflect failed")], False,
     ["a failure: mind_reflect failed"]),                                                               # in words, once
    ([("episode:lucy-claude|x", "lucy-claude finding: remembered m:02f2fa71afd3: State of mind")], False, ["State of mind"]),
])
def test_attention_hides_records_and_raw_ids_by_default(nodes, internals, shown, state, mind):
    """Calm and Normal (include_internals False) never list an LLM call record or a process entity, say a record in
    words without its raw id, and list the same words once."""
    t = time.time()
    with mind.db:
        for id, label in nodes:
            mind.node(id, "episode" if id.startswith("episode:") else "entity", label, now=t)
    mind.inject("lucy", [id for id, _ in nodes], now=t)
    got = lucy_attention.attention("lucy", internals, state=state, mind_db=mind.db, now=t)
    assert [e["text"] for e in got.in_mind] == shown


@pytest.mark.parametrize("case", ["focus", "keep", "let_go", "unreadable", "plan", "listen", "no_nudge"])
def test_steering_and_listening(case, state, mind, settings):
    """steer: one "You" line in the voice's stream and one mind.steer act from the owner, nothing deleted, honoured
    by the next wake packet (the focus and the keeps in What woke you; a let-go item out of the nearest items: see
    test_monologue) for as long as the owner leaves it (the bus may forget the act); marks that can't be read fail
    closed. Luke's open plan is his focus. Everyone listens: a Luke line raises Lucy's activation of its subject at
    share gain; a stream line alone, through the mind loop's read path,
    publishes no more than itself and the mind's own working-set note (no nudge, no wake-up, no pane touched)."""
    t = time.time()
    with mind.db:
        for i in range(3):
            mind.node(f"entity:svc:{i}", "entity", f"svc{i}", now=t, jobs=["docker"])
    mind.inject("lucy", ["entity:svc:0", "entity:svc:1", "entity:svc:2"], now=t)
    if case in ("focus", "keep", "let_go"):
        before = _counts(state, mind)
        got = lucy_attention.steer("lucy", case, "svc2", db=state, mind_db=mind.db)
        assert got["ref"] == "entity:svc:2"
        plan = " ".join(r[3] for r in mind.db.execute("EXPLAIN QUERY PLAN SELECT id FROM nodes WHERE lower(label)=lower(?) "
                                                      "ORDER BY last_seen DESC LIMIT 1", ("svc2",)))
        assert "nodes_label" in plan   # the label lookup is indexed
        line = state.execute("SELECT source, text, refs FROM journal WHERE id=?", (got["journal"],)).fetchone()
        refs = json.loads(line[2])
        assert line[0] == "user" and line[1] == got["text"] and (refs["monologue"], refs["voice"], refs["from"]) == ("stream", "lucy", "owner")
        topic, source = state.execute("SELECT topic, source FROM events WHERE id=?", (got["event"],)).fetchone()
        assert (topic, source) == ("mind.steer", "owner")
        after = _counts(state, mind)
        assert after[1] == before[1] and all(after[0][k] >= v for k, v in before[0].items())   # nothing deleted
        with state:   # the bus moves on: the act scrolls away, the mark stays
            state.execute("DELETE FROM events WHERE topic='mind.steer'")
        context = lucy_monologue.build("lucy", state=state, mind_db=mind.db, now=t)
        seen = lucy_attention.attention("lucy", state=state, mind_db=mind.db, now=t)
        if case == "focus":
            assert seen.focus[0]["kind"] == "owner" and seen.focus[0]["pending"]   # waits for her next turn
            assert lucy_attention.words("attention.context.focus", "lucy", item="svc2") in context
            for kind, pending in (("reply", True), ("request", False)):   # only a turn that STARTED after it clears it
                with state:
                    lucy_journal.record_now(state, "lucy-claude", kind, kind, key="C", at=time.time()+1)
                assert lucy_attention.attention("lucy", state=state, mind_db=mind.db).focus[0]["pending"] is pending
        elif case == "keep":
            assert seen.in_mind[0]["id"] == "entity:svc:2" and seen.in_mind[0]["kept"]
            assert "the owner keeps in mind: svc2" in context
            settings(mind__working_set=2)   # the marks row is capped: the oldest keep drops
            for item in ("svc0", "svc1"):
                lucy_attention.steer("lucy", "keep", item, db=state, mind_db=mind.db)
            assert [a["item"] for a in lucy_attention.marks(state, "lucy")["keep"]] == ["svc1", "svc0"]
        else:
            assert "entity:svc:2" not in [e["id"] for e in seen.in_mind] and seen.set_aside[0]["by"] == "owner"
    elif case == "unreadable":
        with state:
            state.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"{lucy_attention.MARKS}.lucy", "{not json"))
        context = lucy_monologue.build("lucy", state=state, mind_db=mind.db, now=t)
        assert "Working memory" not in context and lucy_attention.words("attention.context.unavailable", "lucy") in context
        assert [f["kind"] for f in lucy_attention.attention("lucy", state=state, mind_db=mind.db, now=t).focus] == ["unavailable"]
    elif case == "plan":
        import lucytop.plane.handoff as lucy_handoff
        lucy_handoff.save("disk", "- [ ] find the big folders\n- [ ] clean the cache\n")
        lucy_handoff.handoff("find the big folders", "the disk is full", "disk", 1, sender="CC")
        (focus,) = [f for f in lucy_attention.attention("luke", state=state, mind_db=mind.db).focus if f["kind"] == "plan"]
        assert focus["text"] == lucy_attention.words("attention.focus.plan", "luke", plan="disk", what="find the big folders", step="1")
        assert not [f for f in lucy_attention.attention("lucy", state=state, mind_db=mind.db).focus if f["kind"] == "plan"]
        lucy_handoff.result(lucy_handoff.pending(state)[0]["id"], 1, "done", "found them", sender="C")
        assert not [f for f in lucy_attention.attention("luke", state=state, mind_db=mind.db).focus if f["kind"] == "plan"]
    elif case == "listen":
        lucy_monologue.note("luke", "look at /usr/local/etc/nginx.conf", db=state)
        for (id,) in state.execute("SELECT id FROM journal").fetchall():
            mind.ingest({"topic": "journal.lucy-claude", "payload": {"id": id}})
        a, tag = mind.db.execute("SELECT a, tag FROM activation WHERE voice='lucy' AND node='path:/usr/local/etc/nginx.conf'").fetchone()
        assert tag == "from luke" and a == pytest.approx(float(lucy_mind.setting("share_gain")), rel=0.05)
    else:
        top, panes = state.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0], len(conftest.fake_calls("tmux"))
        lucy_monologue.note("luke", "nothing to do but think", db=state)
        lucy_monologue.note("librarian", "a quiet hour", db=state, writer="librarian")
        loop = lucy_mind.Loop(threading.Event())
        loop.mind = mind
        events = [{"id": i, "at": at, "topic": topic, "payload": json.loads(p)} for i, at, topic, p in
                  state.execute("SELECT id, at, topic, payload FROM events WHERE id>? ORDER BY id", (top,))]
        loop.cycle(events, time.monotonic()+3600)
        mine = top+len(events)
        topics = {r[0] for r in state.execute("SELECT topic FROM events WHERE id>?", (mine,))}
        assert loop.turns == set() and topics <= {"mind.working_set", "mind.now"} and len(conftest.fake_calls("tmux")) == panes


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
