"""What the machine side publishes says what led to it: recall, model calls, background runs, decisions, the mind's loop
and the owner's doors (docs/message-protocol.md)."""
import json
import time

import pytest

import lucytop.knowledge.recall as lucy_recall
import lucytop.plane.actions as actions
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as lucy_tasks
import lucytop.storage.message as lucy_message
from talk import Talk, kept, of


@pytest.fixture
def talk(tmp_path):
    return Talk(tmp_path)


# Recall ---------------------------------------------------------------------------------------------------------------

def test_a_recall_is_asked_decided_and_answered(talk, monkeypatch):
    hits = [{"id": "memory:m:1#0", "text": "a private thing", "strength": "strong", "stack_kind": "people", "local_only": True},
            {"id": "manual:df#2", "text": "df shows", "strength": "fair"}]
    monkeypatch.setattr(lucy_recall, "ask", lambda *a, **kw: {"hits": hits, "notice": ""})

    def recall(q):
        return "\n".join(h["id"] for h in lucy_recall.recall(q, k=5, agent="lucy", local=True))
    talk.typed("lucy", "what fills the disk?")
    talk.tool("lucy", recall, q="disk")
    rows = kept()
    (query,), (decided,), (found,) = of(rows, "recall.query"), of(rows, "recall.decided"), of(rows, "response")
    assert (query["src"], query["dst"], query["body"]) == ("session:lucy", "librarian:recall", {"query": "disk", "k": 5})
    assert query["cause"] == of(rows, "tool.call")[0]["id"] and decided["cause"] == found["cause"] == query["id"]
    assert decided["body"]["rung"] == "meaning and words" and decided["body"]["hits"] == 2
    assert (found["src"], found["dst"], found["local_only"]) == ("librarian:recall", "session:lucy", 1)
    assert found["body"]["hits"] == [{"id": "memory:m:1#0", "strength": "strong", "local_only": True}, {"id": "manual:df#2", "strength": "fair"}]
    assert "a private thing" not in json.dumps(rows)                            # what was found, never a copy of its words


def test_a_recall_with_no_librarian_says_how_it_was_answered():
    lucy_store.open_db().close()
    lucy_recall.recall("disk", src="owner:cli")
    lucy_recall.recall("what to forget", quiet=True)
    rows = kept()
    assert [m["src"] for m in of(rows, "recall.query")] == ["owner:cli"]
    (decided,), (found,) = of(rows, "recall.decided"), of(rows, "response")
    assert decided["body"]["why"] == "the librarian did not answer" and found["body"]["hits"] == [] and found["src"] == "tools:recall"


# Decisions ------------------------------------------------------------------------------------------------------------

def test_a_decision_answers_the_request_and_what_it_does_answers_the_decision(talk):
    import lucytop.lucy.drafts as lucy_drafts
    talk.typed("lucy", "make it shorter")

    def propose():
        return str(lucy_drafts.create("setting", "lucytop.yaml:ui.freeze_ms", "6000", "less noise", source="lucy"))
    talk.tool("lucy", propose)
    with lucy_store.connect() as db:
        a, = actions.listing(db)
        actions.decide(db, a.id, "approve", "control")
    rows = kept()
    asked, (decide,) = of(rows, "action.proposed")[0], of(rows, "decide")
    call = of(rows, "tool.call")[0]
    assert asked["cause"] == call["id"] and asked["src"] == "session:lucy" and asked["item"] == f"action:{a.id}" == decide["item"]
    assert (decide["src"], decide["cause"]) == ("owner:control", asked["id"])
    changed, = of(rows, "settings.changed")
    applied = [m for m in of(rows, "draft") if m["topic"] == "draft.applied"][0]
    assert changed["cause"] == applied["cause"] == decide["id"] and changed["src"] == applied["src"] == "owner:control"


def test_the_owners_doors_start_chains_of_their_own():
    import lucytop.lucy.settings as lucy_settings
    import lucytop.plane.initiative as initiative
    import lucytop.plane.pause as lucy_pause
    with lucy_store.connect() as db:
        lucy_pause.on(db, "control")
        initiative.set_level("luke", 1, by="cli", db=db)
    lucy_settings.set_value("lucytop.yaml:ui.freeze_ms", 6000)
    rows = kept()
    assert [(m["kind"], m["src"], m["cause"]) for m in rows] == [
        ("pause", "owner:control", None), ("initiative", "owner:cli", None), ("settings.changed", "owner:control", None)]


# Background runs ------------------------------------------------------------------------------------------------------

def test_a_run_remembers_what_it_was_queued_for():
    with lucy_store.connect() as db:
        line = lucy_store.publish(db, "stream.owner", "owner", {"text": "sum up the logs"}, src="owner:mind")
        with lucy_message.work(line):
            run = lucy_tasks.queue_demand(db, "optimize")
        assert lucy_tasks.cause(db, run) == line
        db.execute("UPDATE tasks SET input=json_remove(input, '$.cause') WHERE id=?", (run,))
        db.commit()
        made = lucy_tasks.cause(db, run)                                          # nothing known: said once
        assert made == lucy_tasks.cause(db, run) != line
    rows = kept()
    assert of(rows, "observe", "tasks:runner")[0]["body"]["why"].startswith("the task optimize was due")


def test_a_model_call_says_who_it_was_for(monkeypatch):
    import lucytop.llm.gateway as lucy_llm
    with lucy_store.connect() as db:
        line = lucy_store.publish(db, "stream.owner", "owner", {"text": "hi"}, src="owner:mind")
    with lucy_message.work(line):
        call = lucy_llm.start("lazy_classify", "p", "x", source="lazy")
    call.wait(20)
    lucy_journal.flush(10)
    with lucy_store.connect() as db:
        row = db.execute("SELECT envelope FROM events WHERE topic='llm.call'").fetchone()
    got = json.loads(row[0])
    assert got["cause"] == line and got["dst"].startswith("engine:")
    assert not of(kept(), "llm.call")                                             # live: its record is llm_calls


# The mind's own loop --------------------------------------------------------------------------------------------------

def test_an_idea_answers_the_line_it_came_of():
    import lucytop.knowledge.ideas as lucy_ideas
    import inspect
    assert "event" in inspect.signature(lucy_ideas.Ideas.hear).parameters
    with lucy_store.connect() as db:
        with db:
            entry = lucy_journal.record_now(db, "user", "request", "the disk is slow", refs={"voice": "owner"})
            line = lucy_store.publish(db, "stream.owner", "owner", {"text": "the disk is slow", "journal": entry}, commit=False, src="owner:mind")
        assert lucy_message.line(db, entry) == line and lucy_message.line(db, entry+1) is None


def test_a_why_is_said_once_and_only_when_something_is_kept():
    with lucy_store.connect() as db:
        with lucy_message.work(why="the machine was idle (coalesce)"):
            lucy_store.publish(db, "dream.step", "librarian", {"step": "x"})
        with lucy_message.work(why="the machine was idle (fragment)"):
            for _ in range(3):
                lucy_store.publish(db, "stack.write", "librarian", {"by": "Librarian"})
    rows = kept()
    (why,) = of(rows, "observe")
    assert why["body"]["why"] == "the machine was idle (fragment)" and {m["cause"] for m in of(rows, "stack")} == {why["id"]}


# What is kept local ---------------------------------------------------------------------------------------------------

def test_kept_local_never_goes_to_a_cloud_engine():
    import lucytop.knowledge.stacks as lucy_stacks
    import lucytop.llm.gateway as lucy_llm
    lucy_store.open_db().close()
    call = lucy_llm.start("lazy_answer", "p", lucy_stacks.LOCAL_MARK+"\n> a private page", source="lazy", provider="claude")
    call.wait(20)
    lucy_journal.flush(10)
    with lucy_store.connect() as db:
        payload, envelope = db.execute("SELECT payload, envelope FROM events WHERE topic='llm.call'").fetchone()
    assert json.loads(payload)["outcome"] == "refused" and json.loads(envelope)["local_only"] and "private page" not in payload
