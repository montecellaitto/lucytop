"""Outcomes (doc 51 mechanism 11, knowledge/outcomes.py): every act gets its readings before and after as pointers to
the collector's own rows (never copies), the owner's Decisions and corrections are its labels, and facts.outcomes reads
them back read-only. Scratch HOME (autouse): every store is a scratch file."""
import json
import time

import pytest

import lucytop.knowledge.facts as lucy_facts
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.knowledge.outcomes as lucy_outcomes
import lucytop.plane.actions as lucy_actions
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store

T0 = 1_800_000_000.0
CALM = [["Safari", "3% CPU"], ["Mail", "1% CPU"]]
BURST = CALM+[["mds_stores", "160% CPU"], ["mdworker_shared", "48% CPU"]]


@pytest.fixture
def clock(monkeypatch):
    now = [T0-1200]
    monkeypatch.setattr(time, "time", lambda: now[0])
    return now


def reading(db, clock, at, rows):
    clock[0] = at
    lucy_store.write(db, lucy_store.local_host(), "processes", rows, 60, kind="state")


def _tool(db):
    lucy_monologue.act("lucy", "service_control", "restart com.apple.metadata.mds", True, db=db, now=T0)


def _approved(db):
    lucy_actions.approve(db, lucy_actions.propose(db, "tool", "service_control: restart mds", "safe", "lucy", {"x": 1}), "control")


def _rejected(db):
    lucy_actions.reject(db, lucy_actions.propose(db, "tool", "service_control: restart mds", "safe", "lucy", {"x": 2}), "control")


def _lazy(db):
    with db:
        lucy_journal.record_now(db, "lazy", "command", "mdutil -i off /Volumes/Data → exit 0", at=T0)


def _chain(db):
    with db:
        lucy_journal.record_now(db, "chain", "action", 'calm-mds: 1 tool service_control {"label": "mds"} → ok', at=T0)


def _service(db):
    lucy_store.publish(db, "service.action", "owner", {"label": "com.apple.metadata.mds", "action": "restart", "ok": True})


@pytest.mark.parametrize("make, kind, act, label", [
    (_tool, "tool", "service_control", None),
    (_approved, "action", "tool", "approved"),
    (_rejected, "action", "tool", "rejected"),
    (_lazy, "lazy", "mdutil", None),
    (_chain, "chain", "chain:calm-mds", None),
    (_service, "service", "service:restart", None),
])
def test_an_act_gets_its_readings_before_and_after_and_its_label(clock, make, kind, act, label):
    db = lucy_store.open_db()
    reading(db, clock, T0-1200, CALM)
    reading(db, clock, T0-300, BURST)    # the surprise the act answers
    clock[0] = T0
    make(db)
    with db:   # a read-only act is never an outcome
        lucy_journal.record_now(db, "lucy-claude", "finding", "read it", refs={"voice": "lucy", "act": {"tool": "recall", "ok": True}}, at=T0)
    assert lucy_outcomes.step(db, T0+1, norm_jobs={"processes"})["new"] == 1
    reading(db, clock, T0+300, CALM)     # back to normal after it
    assert lucy_outcomes.step(db, T0+5000)["closed"] == 1
    [o] = lucy_facts.outcomes(kind=kind, since=T0-1)
    assert (o["act"], o["label"], o["state"], o["jobs"]) == (act, label, "closed", ["processes"])
    before, after = o["before"]["processes"], o["after"]["processes"]
    rows = lambda span: db.execute("SELECT label FROM changes WHERE rowid BETWEEN ? AND ?", span[:2]).fetchall()
    assert before["changes"][2] == 2 and {r[0] for r in rows(before["changes"])} == {"mds_stores", "mdworker_shared"}
    assert after["changes"][2] == 2 and after["history"][1] == pytest.approx(T0+300)
    stored = db.execute("SELECT before, after FROM outcomes").fetchone()
    assert "160% CPU" not in json.dumps(list(stored))   # pointers, never a copy of the readings
    db.close()


@pytest.mark.parametrize("refs, text, label", [
    ({"voice": "lucy", "from": "owner", "steer": "wrong", "monologue": "stream"}, "wrong", "wrong"),
    ({"voice": "lucy", "from": "owner", "steer": "confirm", "monologue": "stream"}, "confirm", "confirm"),
    ({"voice": "owner", "from": "owner", "monologue": "stream", "to": ["lucy"]}, "→ Lucy: no, put it back", "corrected"),
    ({"voice": "owner", "from": "owner", "monologue": "stream", "to": ["luke"]}, "→ Luke: no, put it back", None),
    ({"voice": "owner", "from": "owner", "monologue": "stream", "to": ["lucy"]}, "→ Lucy: nothing else, thanks", None),
])
def test_the_owners_corrections_label_the_last_act(clock, refs, text, label):
    db = lucy_store.open_db()
    clock[0] = T0
    _tool(db)
    with db:
        lucy_journal.record_now(db, "user", "finding", text, refs=refs, at=T0+60)
    lucy_outcomes.step(db, T0+61)
    [o] = lucy_outcomes.read(db, act="service_control")
    assert o["label"] == label and (o["label_by"] == "owner") == (label is not None)
    db.close()


@pytest.mark.parametrize("closed, linked", [(False, True), (True, False)])
def test_an_act_in_an_open_episode_reads_its_kind(clock, closed, linked):
    """DP ruling (b): a habit learns from episodes, not wakes. An act while its kind's episode is open (raised long
    before, its later raises suppressed) reads that job; after the episode closed (bus mind.episode) it does not."""
    db = lucy_store.open_db()
    clock[0] = T0-7200   # raised two hours before the act: far outside the window
    lucy_store.publish(db, "mind.surprise", "librarian", {"stream": "metric:cpu:CPU", "kind": "metric:cpu up", "wake": True,
                                                        "episode": True})
    if closed:
        clock[0] = T0-3600
        lucy_store.publish(db, "mind.episode", "librarian", {"kind": "metric:cpu up", "closed": True})
    assert ("cpu" in lucy_outcomes.jobs_for(db, "unload the model", T0)) is linked
    db.close()
