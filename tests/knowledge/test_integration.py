"""Plan 29 end to end, with fakes (FakeEmbedder, a scripted model answer, a fake idle): an indexed soft doc is recalled,
becomes a memory candidate, a proposed `memory` action, an approved memory (embedded, recalled, linked), a node of
the state of mind, and dreaming runs bounded with the librarian's seams (the §16 cap among them)."""
import json
import time

import lucytop.knowledge.dream as lucy_dream
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.recall as lucy_recall
import lucytop.plane.actions as lucy_actions
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as lucy_tasks

NOTE = "the photo library moved to the external archive disk last week"


class SoftWriter:
    """A registry entry that writes one soft doc and its vector, as an indexer of experience would."""
    def __init__(self, emb):
        self.emb = emb

    def run(self, db, stop):
        missing = lucy_library.upsert_doc(db, {"id": "note:photos", "ref": "note:photos", "kind": "note", "source": "manuals",
                                               "title": "photos", "hard": 0, "at": time.time()}, [NOTE], model=self.emb.model)
        if missing:
            lucy_library.put_vecs(db, self.emb.model, missing, self.emb.embed(list(lucy_library.texts(db, missing).values())))
        return {"seen": 1, "changed": 1, "removed": 0, "errors": 0}


def test_doc_to_recall_to_memory_to_mind_to_dreaming(fake_embedder, monkeypatch, settings):
    settings(memory__auto__enabled=False)   # the Decision path end to end (the auto gate has its own tests in test_memory.py)
    lib = lucy_librarian.Librarian("h", registry={"manuals": SoftWriter(fake_embedder)}, embedder=fake_embedder)
    kdb = lucy_library.connect()
    db = lucy_store.open_db()
    mind = lucy_mind.Mind(state=db, similar=lib.similar)
    try:
        lib._load_engine(kdb)
        assert lib._index(kdb, "manuals", lambda: False)
        # 1. recall finds the indexed doc by meaning and by keywords
        hits = lucy_recall.search(kdb, "photo library external disk", fake_embedder, lib.engine, lock=lib.lock)
        assert hits[0]["id"] == "note:photos" and hits[0]["why"] == "both"
        # 2. the librarian hands the new soft item to memory.candidate(): novel, so a memory_propose run is queued
        assert lib.candidates(kdb) == 1 and lib.candidates(kdb) == 0          # each item once
        (run,) = lucy_tasks.runs(db, "memory_propose")
        assert run["state"] == "queued"
        assert "photo library" in json.loads(db.execute("SELECT payload FROM events WHERE topic='memory.novel'").fetchone()[0])["text"]
        # 3. the model's answer (scripted) becomes a proposed memory action, written only when an owner door approves
        body = {"memories": [{"text": "Photos now live on the external archive disk", "form": "episode", "links": []}]}
        lucy_memory.accept(db, run, body, None)
        (action,) = lucy_actions.listing(db, kinds=("memory",))
        assert action.state == "proposed" and db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 0
        lucy_actions.decide(db, action.id, "approve", "control")
        (mem,) = lucy_memory.listing(db)
        # 4. the librarian embeds it; recall finds the memory, and expand=1 follows its links (memory.expand)
        other = lucy_memory.remember("the archive disk is a USB drive named Ark", db=db)
        lucy_memory.link(mem["id"], other, "about", roles="{in: photos}", db=db)
        assert lib.memories(kdb) == 2
        hits = lucy_recall.search(kdb, "photos external archive disk", fake_embedder, lib.engine, kinds=["memory"], k=1,
                                  expand=1, lock=lib.lock)
        # doc 51 principle 4: the owner's own words (remember) lead a model-proposed memory the owner approved
        assert hits[0]["id"] == "memory:"+other and hits[0]["kind"] == "memory"
        assert [h["id"] for h in hits[1:]] == ["memory:"+mem["id"]] and hits[1]["why"] == "link"
        # 5. the journal's record of the memory makes a memory node in the state of mind
        (jid,) = db.execute("SELECT id FROM journal WHERE refs LIKE ?", (f'%"{mem["id"]}"%',)).fetchone()
        nodes = mind.ingest({"topic": "journal.task", "payload": {"id": jid}})
        assert "memory:"+mem["id"] in nodes
        assert mind.db.execute("SELECT kind, label FROM nodes WHERE id=?", ("memory:"+mem["id"],)).fetchone() == \
            ("memory", mem["text"])
        # 6. dreaming, while (fake) idle, runs bounded and calls the uncertain-belief cap over the mind
        with mind.db:
            for dst, conf in (("x1", 0.9), ("x2", 0.3)):
                mind.node(dst, "entity", dst)
                mind.edge("memory:"+mem["id"], dst, "about", "lucy", confidence=conf, created_by="lucy", status="hypothesis")
        settings(thought__hypotheses__max=1)
        idle = iter([(True, "idle")]*20)
        monkeypatch.setattr(lucy_dream, "idle", lambda now=None, db=None: next(idle, (False, "owner active")))
        started = time.monotonic()
        steps = lib.dream(kdb, lambda: False)
        assert time.monotonic()-started < 10 and len(steps) < 20 and "hypotheses" in steps
        assert mind.hypotheses()["count"] == 1 and mind.hypotheses()["retired"] == 1
    finally:
        mind.close()
        db.close()
        kdb.close()
