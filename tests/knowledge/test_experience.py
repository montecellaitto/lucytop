"""Doc 51 step 1 (mechanism 3, knowledge/experience.py): lines, acts, episodes and collector change batches become
library items recalled by meaning, each keeping who, when and how sure exactly and its masked raw text; kept-local
stays local; a record that goes takes its item with it; passes are coalesced on bus events, bounded, and never feed
the memory candidates or the mind's associations (no new model calls). Scratch HOME, the fake embedder, no network."""
import json
import time

import pytest

import lucytop.knowledge.experience as lucy_experience
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as store

SECRET = "ghp_Zq81ExperienceSecret0123456789"
T = 1_765_000_000.0


@pytest.fixture
def lib(fake_embedder):
    state = store.open_db()
    kdb = lucy_library.connect()
    lib = lucy_librarian.Librarian(store.local_host(), registry={}, embedder=fake_embedder, clock=lambda: T+3600)
    lib._db = state
    lib._load_engine(kdb)
    yield lib, state, kdb
    kdb.close()
    state.close()
    lib._db = None


def _journal(state, source, kind, text, refs=None, at=T, key=None, end=False):
    with state:
        return lucy_journal.record_now(state, source, kind, text, refs=refs, at=at, key=key, end=end)


def _doc(kdb, id):
    row = kdb.execute("SELECT kind, title, at, meta FROM docs WHERE id=?", (id,)).fetchone()
    text = " ".join(r[0] for r in kdb.execute("SELECT text FROM chunks WHERE doc=? ORDER BY seq", (id,)))
    return (None if row is None else {"kind": row[0], "title": row[1], "at": row[2], "meta": json.loads(row[3])}), text


@pytest.mark.parametrize("record, kind, who, conf, words", [
    ({"source": "user", "kind": "finding", "text": "never update without a fresh backup",
      "refs": {"voice": "owner", "monologue": "stream", "from": "owner", "to": ["lucy", "luke"]}}, "line", "owner", "owner", "fresh backup"),
    ({"source": "lucy-claude", "kind": "finding", "text": "Spotlight indexing after a drive was mounted",
      "refs": {"voice": "lucy", "pane": "C", "monologue": "stream", "confidence": "medium"}}, "line", "lucy", "medium", "Spotlight indexing"),
    ({"source": "user", "kind": "finding", "text": "→ Lucy: shaped like a delivery",
      "refs": {"voice": "owner", "monologue": "stream", "from": "owner?"}}, "line", "owner?", "unsure who", "shaped like"),
    ({"source": "lazy", "kind": "request", "text": f"export GITHUB_TOKEN={SECRET}"}, "line", "owner", "owner", "GITHUB_TOKEN"),
    ({"source": "lucy-claude", "kind": "command", "text": "recall(query=disk slow)", "refs": {"pane": "CC"}}, "act", "luke", "unconfirmed", "disk slow"),
    ({"source": "lucy-claude", "kind": "finding", "text": "Paused indexing on Backup: done",
      "refs": {"voice": "lucy", "pane": "C", "monologue": "stream", "act": {"tool": "x", "ok": True}}}, "act", "lucy", "ok", "Paused indexing"),
])
def test_journal_records_become_items_with_who_when_and_how_sure(lib, record, kind, who, conf, words):
    lib_, state, kdb = lib
    id = _journal(state, record["source"], record["kind"], record["text"], record.get("refs"), at=T+12.5)
    got = lib_.experience(kdb)
    assert got["stored"] >= 1
    doc, text = _doc(kdb, f"{kind}:{id}")
    assert doc["kind"] == kind and doc["at"] == T+12.5 and doc["meta"]["at"] == T+12.5
    assert doc["meta"]["who"] == who and doc["meta"]["conf"] == conf and doc["meta"]["journal"] == id
    assert words in text and SECRET not in text   # raw text, masked
    hits = lucy_recall.search(kdb, words, lib_.embedder, lib_.engine, kinds=[kind], k=5)
    assert any(h["id"] == f"{kind}:{id}" for h in hits)


@pytest.mark.parametrize("what", ["event_act", "summary", "episode", "change"])
def test_bus_acts_summaries_episodes_and_change_batches_become_items(lib, what):
    lib_, state, kdb = lib
    host = store.local_host()
    if what == "event_act":
        store.publish(state, "plan.handoff", "luke", {"text": "plan the backup check before the update", "to": "lucy"})
        prefix, kind, who, words = "act:event:", "act", "luke", "backup check"
    elif what == "summary":
        store.publish(state, "librarian.summary", "librarian", {"text": "Volume Backup was unmounted for 4 days"})
        prefix, kind, who, words = "line:event:", "line", "librarian", "unmounted for 4 days"
    elif what == "episode":
        _journal(state, "lazy", "request", "why is the fan loud", key="req-1", at=T)
        _journal(state, "lazy", "reply", "the fan is loud under load", key="req-1", end=True, at=T+5)
        prefix, kind, who, words = "episode:", "episode", ["owner", "lazy"], "under load"
    else:
        for rows in ([["Volume · Data", "88% used"]], [["Volume · Data", "88% used"]], [["Volume · Data", "92% used"]]):
            store.write(state, host, "volumes", rows, 60, kind="state")
        prefix, kind, who, words = "change:", "change", "collector", "92% used"
    lib_.experience(kdb)
    id = kdb.execute("SELECT id FROM docs WHERE kind=? AND id LIKE ?", (kind, prefix+"%")).fetchone()[0]
    doc, text = _doc(kdb, id)
    assert doc["meta"]["who"] == who and words in text
    if what == "change":
        assert doc["meta"]["job"] == "volumes" and doc["meta"]["conf"] == "fact"   # norms.fold reads meta job
    if what == "episode":
        assert len(doc["meta"]["lines"]) == 2   # its lines, in order (lineage)


@pytest.mark.parametrize("mark", ["refs", "text"])
def test_kept_local_lines_stay_local(lib, mark):
    """A line from a kept-local source keeps its mark: recall's cloud view drops it, a local caller still finds it."""
    lib_, state, kdb = lib
    refs = {"voice": "lucy", "pane": "C", "monologue": "stream", **({"local_only": True} if mark == "refs" else {})}
    text = "zqgarden sister lives in quito" + (f" {lucy_stacks.LOCAL_MARK}" if mark == "text" else "")
    id = _journal(state, "lucy-claude", "finding", text, refs)
    lib_.experience(kdb)
    assert _doc(kdb, f"line:{id}")[0]["meta"]["local_only"] is True
    find = lambda local: [h["id"] for h in lucy_recall.search(kdb, "zqgarden sister quito", lib_.embedder, lib_.engine,
                                                              kinds=["line"], k=5, local=local)]
    assert f"line:{id}" in find(True) and f"line:{id}" not in find(False)


def test_a_record_that_goes_takes_its_item_and_vectors(lib):
    lib_, state, kdb = lib
    id = _journal(state, "user", "finding", "the owner is job-hunting", {"voice": "owner", "monologue": "stream"})
    lib_.experience(kdb)
    assert _doc(kdb, f"line:{id}")[0] is not None and lib_.engine.size
    with state:
        state.execute("DELETE FROM journal WHERE id=?", (id,))
    lib_.experience(kdb)
    assert _doc(kdb, f"line:{id}") == (None, "")
    assert not kdb.execute("SELECT 1 FROM chunks WHERE text LIKE '%job-hunting%'").fetchone()
    assert not any(e.startswith(lucy_library.chunk_id(f"line:{id}", 0)) for e in lib_.engine.ids())


def test_passes_are_coalesced_bounded_and_feed_no_memories_or_associations(lib, settings, monkeypatch):
    lib_, state, kdb = lib
    settings(**{"knowledge.experience.batch": 2, "knowledge.experience.coalesce_ms": 1000})
    clock = [100.0]
    lib_.monotonic = lambda: clock[0]
    lib_.experience_event("dashboard.view")
    assert lib_.experience_due is None   # not a topic that names experience
    lib_.experience_event("journal.user")
    assert not lib_.experience_ready()
    clock[0] += 1.0
    with monkeypatch.context() as m:
        m.setattr(lib_, "paused", lambda: True)
        assert not lib_.experience_ready() and lib_.experience(kdb)["stored"] == 0   # F12: the pass waits
    assert lib_.experience_ready()
    for n in range(3):
        lucy_monologue.note("lucy", f"disk slow again number {n}", db=state, now=T+n)
    first = lib_.experience(kdb)
    assert first["more"] and lib_.experience_due is not None   # bounded: the rest at the next pass
    lib_.experience(kdb)
    assert kdb.execute("SELECT COUNT(*) FROM docs WHERE kind='line'").fetchone()[0] == 3
    assert lib_.candidates(kdb) == 0   # never a memory candidate (no memory_propose, no model call)
    assert lib_.similar("disk slow again", 5) == []   # never an association of the mind (doc 51 step 5's)
