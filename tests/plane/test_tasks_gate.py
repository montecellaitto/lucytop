"""The local embedding gate before background model calls (plan 35, execution correction 10): a gated task's input is
embedded in the librarian's fast space and compared with the task's ring of recent inputs; an unchanged one is
skipped (the previous result kept, llm_calls outcome `skipped: not novel`, no budget spent); fail open."""
import math

import pytest

import lucytop.knowledge.recall as lucy_recall
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as tasks
from tests.plane.test_tasks import SUMMARY, base, setup, step  # noqa: F401 (fixtures)


@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


def vec(*xs):
    n = math.sqrt(sum(x*x for x in xs)) or 1
    return [x/n for x in xs]


class Embed:
    """A stand-in for the librarian's `similar` request: text -> vector from a table (default: one fixed vector)."""
    def __init__(self, table=None, default=(1.0, 0.0, 0.0)):
        self.table, self.default, self.asked = table or {}, default, []

    def __call__(self, texts, wait):
        self.asked.append(list(texts))
        return {"model": "fake", "vectors": [vec(*self.table.get(t, self.default)) for t in texts]}


def gated(**more):
    return base(trigger={"event": "x.batch"}, gate={"enabled": True, **more})


def publish(db, payload):
    lucy_store.publish(db, "x.batch", "control", payload)


def test_gate_skips_unchanged_input(setup, db, monkeypatch):
    r, gw = setup({"summ": gated()}, [SUMMARY, SUMMARY])
    monkeypatch.setattr(tasks, "_embed", Embed())
    publish(db, {"lines": [{"id": 1, "text": "disk full on /"}]})
    step(r, db, 2)
    first = tasks.runs(db, "summ")[0]
    assert first["state"] == "done" and len(gw.calls) == 1
    publish(db, {"lines": [{"id": 2, "text": "disk full on /"}]})
    step(r, db, 2)
    second = tasks.runs(db, "summ")[0]
    assert second["state"] == "skipped" and second["error"] == tasks.GATE_ERROR
    assert len(gw.calls) == 1                                    # no model call
    assert tasks.result(db, "summ")["run"] == first["id"]        # the previous result is kept


def test_gate_calls_on_novel_input(setup, db, monkeypatch):
    r, gw = setup({"summ": gated()}, [SUMMARY, SUMMARY])
    monkeypatch.setattr(tasks, "_embed", Embed({'{"id": 1, "text": "a"}': (1, 0, 0), '{"id": 2, "text": "b"}': (0, 1, 0)}))
    publish(db, {"id": 1, "text": "a"})
    step(r, db, 2)
    publish(db, {"id": 2, "text": "b"})
    step(r, db, 2)
    assert [x["state"] for x in tasks.runs(db, "summ")] == ["done", "done"] and len(gw.calls) == 2


def test_gate_batch_items_and_min_new(setup, db, monkeypatch):
    """gate.items/field name the batch inside each payload: skipped when the share of new items is under min_new."""
    r, gw = setup({"summ": gated(items="lines", field="text", min_new=0.5)}, [SUMMARY, SUMMARY])
    emb = Embed({"a": (1, 0, 0), "b": (0, 1, 0), "c": (0, 0, 1), "d": (1, 1, 0)})
    monkeypatch.setattr(tasks, "_embed", emb)
    publish(db, {"lines": [{"id": 1, "text": "a"}, {"id": 2, "text": "b"}]})
    step(r, db, 2)
    assert emb.asked[0] == ["a", "b"]
    publish(db, {"lines": [{"id": 3, "text": "a"}, {"id": 4, "text": "b"}, {"id": 5, "text": "c"}]})   # 1 of 3 new
    step(r, db, 2)
    assert tasks.runs(db, "summ")[0]["state"] == "skipped"
    publish(db, {"lines": [{"id": 6, "text": "c"}, {"id": 7, "text": "a"}]})   # 1 of 2 new: called
    step(r, db, 2)
    assert tasks.runs(db, "summ")[0]["state"] == "done" and len(gw.calls) == 2


def test_gate_open_without_librarian(setup, db, monkeypatch):
    """No librarian (nothing on recall.sock), a keyword-only one or an exception: every run is called as today."""
    r, gw = setup({"summ": gated()}, [SUMMARY]*4)
    assert lucy_recall.similar(["x"], .2) is None                 # the real client: nothing answers
    publish(db, {"text": "same"})
    step(r, db, 2)
    publish(db, {"text": "same"})
    step(r, db, 2)
    monkeypatch.setattr(tasks, "_embed", lambda texts, wait: None)   # absent, slow (past gate.wait) or keyword-only
    publish(db, {"text": "same"})
    step(r, db, 2)

    def boom(texts, wait):
        raise RuntimeError("broken")
    monkeypatch.setattr(tasks, "_embed", boom)
    publish(db, {"text": "same"})
    step(r, db, 2)
    assert [x["state"] for x in tasks.runs(db, "summ")] == ["done"]*4 and len(gw.calls) == 4


def test_gate_off_and_demand_never_gated(setup, db, monkeypatch):
    r, gw = setup({"plain": base(trigger={"event": "x.batch"}), "summ": gated(enabled=False),
                   "own": base(trigger={"demand": "own"}, gate={"enabled": True})}, [SUMMARY]*6)
    emb = Embed()
    monkeypatch.setattr(tasks, "_embed", emb)
    for _ in range(2):
        publish(db, {"text": "same"})
        tasks.queue(db, "own", "demand")
        step(r, db, 3)
    assert len(gw.calls) == 6 and emb.asked == []


def test_gate_ring_capped_and_failed_call_not_remembered(setup, db, monkeypatch):
    import lucytop.llm.gateway as lucy_llm
    failed = lucy_llm.Result("", {"in_bytes": 1, "out_bytes": 0, "truncated": False}, "claude", None, 5, "error", "boom")
    r, gw = setup({"summ": gated(window=2)}, [failed, SUMMARY, SUMMARY, SUMMARY, SUMMARY])
    monkeypatch.setattr(tasks, "_embed", Embed({'{"n": 1}': (1, 0, 0), '{"n": 2}': (0, 1, 0), '{"n": 3}': (0, 0, 1)}))
    for n in (1, 1, 2, 3, 1):   # the failed first call leaves no vector, so the same input runs again
        publish(db, {"n": n})
        step(r, db, 2)
    assert [x["state"] for x in reversed(tasks.runs(db, "summ"))] == ["failed", "done", "done", "done", "done"]
    assert len(tasks._ring(db, "summ", "fake")) == 2              # window 2: n=1 fell out, so it is novel again


def test_skipped_recorded(setup, db, monkeypatch):
    r, gw = setup({"summ": gated(), "other": base(trigger={"demand": "other"})}, [SUMMARY])
    monkeypatch.setattr(tasks, "_embed", Embed())
    for _ in range(2):
        publish(db, {"text": "same"})
        step(r, db, 2)
    run = tasks.runs(db, "summ")[0]["id"]
    row = db.execute("SELECT outcome, provider, in_bytes, out_bytes FROM llm_calls WHERE task=?", (run,)).fetchone()
    assert tuple(row) == ("skipped: not novel", "gate", 0, 0)
    d = {**gated(), "budget": {"calls_per_day": 1, "in_bytes_per_day": 10}}
    assert not tasks._spent(db, "summ", d, r.now[0])               # a skip counts toward no budget
    journal = [x[0] for x in db.execute("SELECT text FROM journal WHERE text LIKE 'summ skipped%'")]
    assert journal and "unchanged" in journal[0]
    assert tasks.gate_counts(db, 0) == {"summ": {"called": 0, "skipped": 1}}   # the fake gateway writes no llm_calls


def test_similar_request_bounded(settings):
    """The librarian's `similar` reply: masked texts, at most knowledge.similar_max, keyword-only without an embedder."""
    class E:
        model = "minilm"

        def __init__(self):
            self.seen = []

        def embed(self, texts):
            self.seen += texts
            return [[0.6, 0.8] for _ in texts]
    e = E()
    got = lucy_recall.vectors(["token=ghp_" + "a"*36, "b"], e)
    assert got == {"model": "minilm", "vectors": [[0.6, 0.8], [0.6, 0.8]]} and "ghp_" not in e.seen[0]
    assert lucy_recall.vectors(["a"], None) == {"keyword_only": True}
    settings(knowledge__similar_max=2)
    assert "error" in lucy_recall.vectors(["a", "b", "c"], e) and "error" in lucy_recall.vectors("a", e)


def test_ai_section_shows_gate_counts():
    import lucytop.ui.sections.ai as ai
    got = {"profiles": [], "providers": [], "calls": [{"at": 0, "role": "summary", "provider": "gate", "model": "m",
                                                       "ms": 3, "in_bytes": 0, "out_bytes": 0, "outcome": "skipped: not novel"}],
           "gate": {"log_summary": {"called": 3, "skipped": 7}}}
    lines = ai.SECTION.lines({"ai": got, "knowledge": {}, "tiers": []}, 120, None)
    text = [t for t, _ in lines]
    assert "Novelty gate (today)" in text and any("log_summary" in t and "called 3 · skipped 7" in t for t in text)
    assert any(style == "dim" and "skipped: not novel" in t for t, style in lines)
