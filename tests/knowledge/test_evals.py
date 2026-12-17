"""Beta 3 M0 (design 56): the evaluation harness (knowledge/evals.py): the questions' format and scoring, the report
and its baseline, the recorded day's replay, and the owner's forget reaching every saved copy."""
import io
import json
import os
import sqlite3
import stat
import time

import pytest
import yaml

import lucytop.core.config as lucy_config
import lucytop.knowledge.erase as lucy_erase
import lucytop.knowledge.evals as lucy_evals
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.replay_real as lucy_real
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store

SECRET = "the surprise party is at the lighthouse"


def question(**kw):
    return {"id": "q1", "question": "why is the disk slow?", "type": "single", "expect": [{"text": ["Dropbox"]}], "answer": "Dropbox", **kw}


def test_shipped_questions_validate():
    got = lucy_evals.load_questions(lucy_evals.EXAMPLES)
    assert {q["type"] for q in got} == set(lucy_evals.TYPES)


@pytest.mark.parametrize("bad", [
    {"questions": [question(type="riddle")]}, {"questions": [question(), question()]}, {"questions": [question(expect=[])]},
    {"questions": [question(type="unanswerable")]}, {"questions": [question(type="multi_hop")]},
    {"questions": [question(expect=[{}])]}, {"questions": [question(expekt=1)]}, {"questions": "none"}, []])
def test_questions_refused(tmp_path, bad):
    file = tmp_path/"q.yaml"
    file.write_text(yaml.safe_dump(bad))
    with pytest.raises(ValueError):
        lucy_evals.load_questions(file)


def test_scoring():
    hit = lambda text, strength="strong": {"id": "line:1", "ref": "", "title": "", "text": text, "strength": strength}
    asked = [question(), question(id="q2", type="multi_hop", expect=[{"text": ["Dropbox"]}, {"ref": "memory:m1"}]),
             question(id="q3", type="unanswerable", expect=[], answer=""), question(id="q4"), question(id="q5")]
    answers = {"q1": [hit("Dropbox")], "q2": [hit("x"), hit("dropbox sync"), {**hit("y"), "id": "memory:m1"}],
               "q3": [hit("x", "weak")], "q4": [hit("x")]*6+[hit("Dropbox")], "q5": [hit("Dropbox", "weak")]}
    got = lucy_evals.score([(q, answers[q["id"]]) for q in asked])
    assert got["questions"] == 5 and got["hit_at_5"] == .75 and got["all_at_5"] == .75
    assert got["mrr"] == round((1+1/2+1/7+1)/4, 4)
    assert got["dont_know"] == {"right": 1, "of": 1, "false_doubt": 1, "answerable": 4, "calibration": .875}
    assert lucy_evals.score([(question(), [])])["dont_know"]["calibration"] == 0   # finding nothing is never "sure"
    assert not any("text" in row for row in got["rows"])   # a report never quotes what was found


def run_report(**metrics):
    return {"format": lucy_evals.FORMAT, "at": 1.0, "embedder": "fake-384", "metrics": metrics, "inputs": {"day": "a"}}


def test_report_writes_the_baseline_once_then_compares():
    folder = lucy_evals.folder()
    lucy_evals.save(folder/"latest.json", {**run_report(), "partial": True})
    assert lucy_evals.main(["report"], io.StringIO()) == 2 and not (folder/"baseline.json").exists()
    lucy_evals.save(folder/"latest.json", run_report(**{"day.hit_rate": .8}))
    out = io.StringIO()
    assert lucy_evals.main(["report"], out) == 0
    base = folder/"baseline.json"
    first = base.read_bytes()
    assert json.loads(first)["metrics"] == {"day.hit_rate": .8} and stat.S_IMODE(base.stat().st_mode) == 0o600
    lucy_evals.save(folder/"latest.json", run_report(**{"day.hit_rate": .7}))
    out = io.StringIO()
    assert lucy_evals.main(["report"], out) == 1 and "worse" in out.getvalue() and base.read_bytes() == first
    lucy_evals.save(folder/"latest.json", {**run_report(**{"day.hit_rate": .9}), "inputs": {"day": "b"}})
    out = io.StringIO()
    assert lucy_evals.main(["report"], out) == 2 and "not comparable" in out.getvalue()
    assert lucy_evals.main(["rebaseline"], io.StringIO()) == 0 and base.read_bytes() != first


def seed_live():
    """A small live store: a memory, owner lines, a reading's history, events and a library chunk."""
    db, now = lucy_store.open_db(), time.time()
    mid = lucy_memory.remember(SECRET, db=db, now=now-50)
    with db:
        for i in range(6):
            lucy_journal.record_now(db, "user", "finding", f"line {i}: {SECRET}" if i == 2 else f"line {i}", at=now-40+i,
                                    refs={"voice": "owner", "monologue": "stream", "from": "owner"})
    lucy_store.write(db, lucy_store.local_host(), "volumes", [["Volume · A", "1 GB"]], 60, kind="state")
    lucy_store.write(db, lucy_store.local_host(), "volumes", [["Volume · B", "1 GB"]], 60, kind="state")
    db.close()
    kdb = lucy_library.connect()
    lucy_library.upsert_doc(kdb, {"id": "line:3", "kind": "line", "source": "experience", "ref": "x", "title": "x", "hard": 0,
                                  "at": now}, [f"You: {SECRET}", "another chunk"], None)
    kdb.close()
    lucy_mind.connect().close()
    return mid if isinstance(mid, str) else mid["id"]


def dump(file):
    db = sqlite3.connect(file)
    try:
        return "\n".join(db.iterdump())
    finally:
        db.close()


def test_record_copies_privately_and_changes_nothing_live():
    seed_live()
    before = dump(lucy_store.path())
    got = lucy_evals.record(io.StringIO())
    assert dump(lucy_store.path()) == before
    files = [p for p in got.rglob("*") if p.is_file()]
    assert {p.name for p in files} >= {"state.sqlite3", "knowledge.sqlite3", "mind.sqlite3"}
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in files) and stat.S_IMODE(got.stat().st_mode) == 0o700
    assert got.is_relative_to(lucy_config.data_dir()/"evals")


def test_owner_forget_reaches_every_copy():
    mid = seed_live()
    lucy_evals.record(io.StringIO())
    folder = lucy_evals.folder()
    lucy_evals.save(folder/"latest.json", {**run_report(), "note": SECRET})
    (folder/"questions.yaml").write_text(yaml.safe_dump({"questions": [question(), question(id="q2", question=f"where: {SECRET}?")]}))
    os.chmod(folder/"questions.yaml", 0o600)
    lucy_erase.erase(["memory:"+mid.removeprefix("memory:")], by="cli")
    for file in folder.rglob("*"):
        if file.is_file():
            assert SECRET.encode() not in file.read_bytes(), file
    assert [q["id"] for q in lucy_evals.load_questions(folder/"questions.yaml")] == ["q1"]
    with lucy_store.connect() as db:
        assert not db.execute("SELECT 1 FROM meta WHERE key LIKE ?", (lucy_erase.EVALS+"%",)).fetchone()


@pytest.mark.parametrize("text, left", [("questions: [oops", "questions: [oops"), ("", ""),
                                        (f"questions: [oops\n# {SECRET}\n", "questions: [oops\n")])
def test_forget_never_deletes_a_questions_file_being_edited(text, left):
    file = lucy_evals.folder()/"questions.yaml"
    file.write_text(text)
    lucy_evals.forget({"memories": [], "derived": [], "pages": [], "passages": [], "docs": [], "needles": [SECRET]})
    assert file.read_text() == left


def test_no_recording_while_a_forget_is_owed():
    db = lucy_store.open_db()
    with db:
        db.execute("INSERT INTO meta VALUES(?,?)", (lucy_erase.JOB+"1", json.dumps({"needles": [SECRET]})))
    db.close()
    assert lucy_evals.main(["record"], io.StringIO()) == 2 and not lucy_evals.recordings()


def test_a_copy_that_cannot_be_cleaned_is_deleted():
    mid = seed_live()
    copy = lucy_evals.record(io.StringIO())/"state.sqlite3"
    copy.write_bytes(b"not a database "+SECRET.encode())
    lucy_erase.erase(["memory:"+mid.removeprefix("memory:")], by="cli")
    assert not copy.exists()


def test_a_voice_never_runs_or_records(monkeypatch):
    monkeypatch.setenv("LUCY_PANE", "C")
    for verb in ("run", "record", "rebaseline"):
        assert lucy_evals.main([verb], io.StringIO()) == 2
    assert not (lucy_config.data_dir()/"evals").exists()


@pytest.mark.slow
def test_two_runs_same_report(tmp_path):
    """56 M0: the replay is deterministic, across processes and hash seeds."""
    got = [lucy_evals.child("day", embedder="fake", seed=s) for s in ("1", "2")]
    assert got[0]["moments"] and json.dumps(got[0], sort_keys=True) == json.dumps(got[1], sort_keys=True)


@pytest.mark.slow
def test_recorded_day_replays_the_same_twice():
    seed_live()
    copy = lucy_evals.record(io.StringIO())
    got = [lucy_evals.child("real", embedder="fake", source=copy, seed=s) for s in ("1", "2")]
    assert got[0] == got[1] and got[0]["events"] > 0 and "false_wakes_per_day" in got[0]


def test_real_day_leaves_out_what_the_mind_makes_itself():
    assert all(lucy_real.made_by_mind(t) for t in ("mind.surprise", "initiative.nudge", "idea.strong", "stream.librarian"))
    assert not any(lucy_real.made_by_mind(t) for t in ("stream.owner", "state.changed.power", "journal.lazy"))
