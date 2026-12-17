"""The explainer (plan 46 T4, knowledge/explain.py): every self-tuning outcome is one sentence in the librarian's
stream, a selfmod.explained bus act and a dated entry appended to Stacks journals/librarian.md. Each test runs in its
own scratch HOME; Stacks (plan 42) is a stand-in module here."""
import hashlib
import json
import sys
import types
from typing import NamedTuple

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.explain as lucy_explain
import lucytop.plane.store as lucy_store

SECRET = "ghp_" + "a"*36
NAME = "mind.tau_minutes"
FACTS = {"applied": {"old": 30, "new": 41, "prior": 30, "signal": "working_set_hit", "value": 0.41, "baseline": 0.4,
                     "rows": 120, "delta": "+0.0123", "margin": 0.02, "wait": "3 days", "back_to": "the default (30)"},
         "rejected": {"old": 30, "prior": 30, "rows": 120, "reasons": ["19: lost", "41: lost"], "wait": "6 days"},
         "rolled_back": {"old": 41, "new": "30", "why": "working_set_hit fell 0.1", "wait": "3 days"},
         "over": {"signal": "working_set_hit", "value": 0.42, "was": 0.41, "wait": "3 days", "back_to": "30"},
         "owner_changed": {"why": "owner corrections rose"},
         "unknown": {"signal": "working_set_hit", "wait": "6 days"},
         "skipped": {"why": "not enough history yet"}}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    lucy_config.data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    lucy_config.reset()
    monkeypatch.delenv("LUCY_PANE", raising=False)
    monkeypatch.setattr(lucy_explain, "_absent", [])
    yield
    lucy_config.reset()


class Page(NamedTuple):
    meta: dict
    body: str
    sha: str


def fake_stacks(monkeypatch, pages, stale=0):
    """A stand-in for plan 42's knowledge.stacks: read and write (author, base sha checked) over pages; the first
    stale writes are refused as stale."""
    mod, left = types.ModuleType(lucy_explain.STACKS), [stale]

    def sha(path):
        return hashlib.sha256(pages[path].encode()).hexdigest() if path in pages else ""

    def read(path):
        if path not in pages:
            raise FileNotFoundError(path)
        return Page({}, pages[path], sha(path))

    def write(path, body, meta, *, author, base=None, why):
        assert author == "librarian" and why
        if left[0] > 0 or base != sha(path):
            left[0] -= 1
            raise ValueError("stale")
        pages[path] = body
        return sha(path)
    mod.read, mod.write = read, write
    monkeypatch.setitem(sys.modules, lucy_explain.STACKS, mod)


def explain(kind, facts, version=3):
    with lucy_store.connect() as db, db:
        return lucy_explain.record(db, NAME, kind, facts, version)


def said(topic):
    with lucy_store.connect() as db:
        return [json.loads(p) for (p,) in db.execute("SELECT payload FROM events WHERE topic=? ORDER BY id", (topic,))]


def stream():
    with lucy_store.connect() as db:
        return [(t, json.loads(r)) for t, r in db.execute("SELECT text, refs FROM journal WHERE source='librarian' ORDER BY id")]


@pytest.mark.parametrize("kind", lucy_explain.KINDS)
def test_every_outcome_kind_explains(monkeypatch, kind):
    import lucytop.knowledge.grammar as lucy_grammar
    assert set(FACTS) == set(lucy_explain.KINDS) and lucy_grammar.narratives(lucy_explain.SOURCE+kind)   # worded in config
    text = explain(kind, FACTS[kind])
    # one sentence carrying the tunable and every fact given (old -> new, why, what to watch)
    for value in (NAME, *(v for f in FACTS[kind].values() for v in (f if isinstance(f, list) else [f]))):
        assert str(lucy_explain._term(value)) in text, value
    (line, refs), = stream()   # the librarian's stream
    assert line == text and refs["voice"] == "librarian" and refs["monologue"] == "stream"
    assert (refs["selfmod"], refs["outcome"], refs["version"]) == (NAME, kind, 3)
    (act,), (heard,) = said("selfmod.explained"), said("stream.librarian")
    assert (act["selfmod"], act["outcome"], act["version"], act["text"]) == (NAME, kind, 3, text)
    assert heard["text"] == text and heard["journal"] is not None
    with pytest.raises(ValueError):
        explain("guessed", FACTS[kind])
    monkeypatch.setenv("LUCY_PANE", "C")   # only the librarian writes its stream, never a voice's pane
    with pytest.raises(lucy_explain.Refused):
        explain(kind, FACTS[kind])
    assert len(stream()) == 1 and len(said("selfmod.explained")) == 1


@pytest.mark.parametrize("start, pruned", [("", 0), ("# Librarian\n\nThe owner's own line.\n\n\n", 0),
                                            ("# Librarian\n\nno final newline", 2)],
                         ids=["new page", "existing page", "no final newline, rows pruned first"])
def test_the_journal_is_append_only(monkeypatch, start, pruned):
    import lucytop.knowledge.trial as lucy_trial
    warned = []
    monkeypatch.setattr(lucy_config, "warn", warned.append)
    gone = [explain("skipped", {"why": f"reason {i}"}) for i in range(pruned)]
    with lucy_store.connect() as db, db:   # the store pruned them (journal.days) before Stacks existed
        db.execute("DELETE FROM record.journal WHERE source='librarian' AND json_extract(refs, '$.serial')<=?", (pruned,))
    first = [explain(k, FACTS[k], v) for k, v in (("applied", 1), ("skipped", None))]
    assert lucy_explain.journal() == 0 and lucy_explain.journal() == 0 and len(warned) == 1   # no Stacks: said once
    pages = {lucy_explain.JOURNAL: start} if start else {}
    fake_stacks(monkeypatch, pages, stale=1)
    assert lucy_explain.journal() == 0 and pages.get(lucy_explain.JOURNAL, "") == start
    assert lucy_explain.journal() == 2+bool(pruned)   # the stale write is tried again; the pruned ones said in one entry
    body = pages[lucy_explain.JOURNAL]
    marks = lucy_explain.MARK.findall(body)
    assert body.startswith(start) and all(t in body for t in first) and not any(t in body for t in gone)
    assert len(marks) == len(set(marks)) == 2+bool(pruned) and (f"pruned:1-{pruned}" in marks) == bool(pruned)
    with lucy_store.connect() as db, db:   # a crash between the Stacks write and the cursor: nothing written twice
        lucy_trial._put(db, lucy_explain.CURSOR, None)
    assert lucy_explain.journal() == 0 and pages[lucy_explain.JOURNAL] == body
    later = explain("rolled_back", FACTS["rolled_back"], 2)
    assert lucy_explain.journal() == 1 and lucy_explain.journal() == 0
    assert pages[lucy_explain.JOURNAL].startswith(body) and later in pages[lucy_explain.JOURNAL]
    assert pages[lucy_explain.JOURNAL].index(first[1]) < pages[lucy_explain.JOURNAL].index(later)   # dated, in order


@pytest.mark.parametrize("kind, field", [("skipped", "why"), ("rolled_back", "why"), ("rejected", "reasons"),
                                         ("applied", "back_to")])
def test_explanations_are_masked(monkeypatch, kind, field):
    pages = {}
    fake_stacks(monkeypatch, pages)
    facts = {**FACTS[kind], field: [f"token {SECRET}"] if field == "reasons" else f"token {SECRET} leaked"}
    text = explain(kind, facts)
    assert SECRET not in text and lucy_explain.journal() == 1
    with lucy_store.connect() as db:
        stored = [r for row in db.execute("SELECT text, refs FROM journal") for r in row] \
            + [p for (p,) in db.execute("SELECT payload FROM events")]
    assert stored and not any(SECRET in (s or "") for s in stored)
    assert pages[lucy_explain.JOURNAL] and SECRET not in pages[lucy_explain.JOURNAL]
