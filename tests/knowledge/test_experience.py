"""Doc 51 step 1 (mechanism 3, Librarian.experience): lines, acts, episodes and collector change batches become library
items recalled by meaning, each with who, when and how sure exactly and its masked raw text; kept-local stays local; an
item goes with its record; passes are coalesced on bus events and bounded, and never feed memories or the mind's
associations (no new model calls). Scratch HOME, the fake embedder."""
import json

import pytest

import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as store

SECRET = "ghp_Zq81ExperienceSecret0123456789"
T = 1_765_000_000.0


@pytest.fixture
def lib(fake_embedder):
    state, kdb = store.open_db(), lucy_library.connect()
    lib = lucy_librarian.Librarian(store.local_host(), registry={}, embedder=fake_embedder, clock=lambda: T+3600)
    lib._db = state
    lib._load_engine(kdb)
    yield lib, state, kdb
    lib._db = None
    kdb.close()
    state.close()


def _journal(state, source, kind, text, refs=None, **kw):
    with state:
        return lucy_journal.record_now(state, source, kind, text, refs=refs, at=kw.pop("at", T+12.5), **kw)


def _item(kdb, id):
    row = kdb.execute("SELECT kind, at, meta FROM docs WHERE id=?", (id,)).fetchone()
    return row and {"kind": row[0], "at": row[1], **json.loads(row[2])}, " ".join(
        r[0] for r in kdb.execute("SELECT text FROM chunks WHERE doc=? ORDER BY seq", (id,)))


def _find(lib, kdb, words, kind, local=True):
    return [h["id"] for h in lucy_recall.search(kdb, words, lib.embedder, lib.engine, kinds=[kind], k=5, local=local)]


@pytest.mark.parametrize("what, kind, who, conf, words", [
    ("owner", "line", "owner", "owner", "fresh backup"),
    ("voice", "line", "lucy", "medium", "Spotlight indexing"),
    ("lazy", "line", "owner", "owner", "GITHUB_TOKEN"),
    ("act", "act", "luke", "unconfirmed", "disk slow"),
    ("summary", "line", "librarian", "unconfirmed", "unmounted for 4 days"),
    ("episode", "episode", ["owner", "lazy"], "2 lines", "under load"),
    ("change", "change", "collector", "fact", "92% used"),
])
def test_experience_becomes_items_with_who_when_and_how_sure(lib, what, kind, who, conf, words):
    lib_, state, kdb = lib
    if what == "owner":
        _journal(state, "user", "finding", "never update without a fresh backup", {"voice": "owner", "monologue": "stream"})
    elif what == "voice":
        _journal(state, "lucy-claude", "finding", "Spotlight indexing after a drive was mounted",
                 {"voice": "lucy", "pane": "C", "monologue": "stream", "confidence": "medium"})
    elif what == "lazy":
        _journal(state, "lazy", "request", f"export GITHUB_TOKEN={SECRET}")
    elif what == "act":
        _journal(state, "lucy-claude", "command", "recall(query=disk slow)", {"pane": "CC"})
    elif what == "summary":
        store.publish(state, "librarian.summary", "librarian", {"text": "Volume Backup was unmounted for 4 days"})
    elif what == "episode":
        _journal(state, "lazy", "request", "why is the fan loud", key="r1", at=T)
        _journal(state, "lazy", "reply", "the fan is loud under load", key="r1", end=True, at=T+5)
    else:
        for value in ("88% used", "88% used", "92% used"):
            store.write(state, store.local_host(), "volumes", [["Volume · Data", value]], 60, kind="state")
    assert lib_.experience(kdb)["stored"]
    id = kdb.execute("SELECT id FROM docs WHERE kind=? ORDER BY at DESC", (kind,)).fetchone()[0]
    item, text = _item(kdb, id)
    assert item["who"] == who and item["conf"] == conf and words in text and SECRET not in text
    if what in ("owner", "voice", "lazy", "act"):
        assert item["at"] == T+12.5 and item["journal"] == int(id.split(":")[1])   # exactly when, and the record
    assert id in _find(lib_, kdb, words, kind, local=False)   # by meaning and keywords, for a cloud voice too


def test_kept_local_stays_local_and_an_item_goes_with_its_record(lib):
    lib_, state, kdb = lib
    marked = _journal(state, "lucy-claude", "finding", f"zqgarden sister in quito {lucy_stacks.LOCAL_MARK}",
                      {"voice": "lucy", "pane": "C", "monologue": "stream"})
    plain = _journal(state, "user", "finding", "the owner is job-hunting", {"voice": "owner", "monologue": "stream"})
    lib_.experience(kdb)
    assert f"line:{marked}" in _find(lib_, kdb, "zqgarden sister quito", "line")
    assert f"line:{marked}" not in _find(lib_, kdb, "zqgarden sister quito", "line", local=False)   # cloud_safe drops it
    with state:
        state.execute("DELETE FROM record.journal WHERE id=?", (plain,))
    assert lib_.experience(kdb)["removed"] == 1
    assert _item(kdb, f"line:{plain}") == (None, "") and f"line:{plain}" not in _find(lib_, kdb, "job-hunting", "line")
    assert not any(e.startswith(lucy_library.chunk_id(f"line:{plain}", 0)) for e in lib_.engine.ids())   # vectors too


def test_passes_coalesce_on_events_stay_bounded_and_feed_no_memories_or_associations(lib, settings, monkeypatch):
    lib_, state, kdb = lib
    settings(**{"knowledge.embed_batch": 2})
    clock = [100.0]
    lib_.monotonic = lambda: clock[0]
    lib_.experience_event("dashboard.view")
    assert lib_.experience_due is None   # an event that names no experience
    lib_.experience_event("journal.user")
    assert not lib_.experience_ready()
    clock[0] += 5
    with monkeypatch.context() as m:
        m.setattr(lib_, "paused", lambda: True)
        assert not lib_.experience_ready() and lib_.experience(kdb)["stored"] == 0   # F12: it waits
    assert lib_.experience_ready()
    for n in range(3):
        _journal(state, "lucy-claude", "finding", f"disk slow again number {n}", {"voice": "lucy", "monologue": "stream"})
    assert lib_.experience(kdb)["more"] and lib_.experience_due is not None   # bounded: the rest at the next pass
    lib_.experience(kdb)
    assert kdb.execute("SELECT COUNT(*) FROM docs WHERE kind='line'").fetchone()[0] == 3
    assert lib_.candidates(kdb) == 0 and lib_.similar("disk slow again", 5) == []   # no memory_propose, no association
