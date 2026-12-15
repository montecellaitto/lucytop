"""Plan 42 T12: the seeds. The book and the owner's profile are written once through an owner door (never from a voice),
idempotently, never over an edit; the seed memories are pinned, owner-sourced and point at their page; the book is
recalled and enters a voice's attention, its fixed text the owner's facts."""
import json

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.seed as lucy_seed
import lucytop.knowledge.stackgit as lucy_stackgit
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.store as lucy_store

pytestmark = pytest.mark.real_tools("git")   # every seed write is an owner commit (scratch repo only)
BOOK, OWNER = "books/how-our-mind-works.md", "people/owner.md"
MODELS = ("models/lucy.md", "models/luke.md", "models/owner.md")   # plan 42 x 44: the voices' models, hypotheses only


@pytest.fixture
def folder(tmp_path, settings):
    settings(**{"stacks.folder": str(tmp_path/"Stacks")})
    return tmp_path/"Stacks"


def count(db):
    return db.execute("SELECT COUNT(*) FROM memories").fetchone()[0]


@pytest.mark.parametrize("case", ["again", "owner edit", "hand edit", "archived", "missing", "seed changed", "voice door"])
def test_seeding_idempotent_never_overwrites_an_edit(folder, monkeypatch, case):
    """A second run writes nothing; an edit (through a door or by hand) is kept; an archived seed stays archived; a
    missing one comes back; an unedited page takes a changed seed; a voice is never a seeding door."""
    if case == "voice door":
        with pytest.raises(ValueError):
            lucy_seed.run("lucy")
        assert not list(folder.rglob("*.md"))
        return
    first = lucy_seed.run("cli")
    assert first["pages"] == {BOOK: "wrote", OWNER: "wrote", **dict.fromkeys(MODELS, "wrote")} and first["memories"]
    assert {e.author for e in lucy_stackgit.log(root=folder)} == {"owner"}
    if case == "owner edit":
        page = lucy_stacks.read(BOOK)
        lucy_stacks.write(BOOK, page.body+"\nMine.\n", {}, author="owner", base=page.sha, why="edit", door="cli")
    elif case == "hand edit":
        (folder/OWNER).write_text((folder/OWNER).read_text()+"\nMine.\n")
    elif case == "archived":
        lucy_stacks.archive(BOOK, author="owner")
    elif case == "missing":
        (folder/OWNER).unlink()
    elif case == "seed changed":
        real = lucy_seed.pages
        monkeypatch.setattr(lucy_seed, "pages", lambda: [(rel, data+b"\nNew line.\n") for rel, data in real()])
    before = {p: p.read_bytes() for p in folder.rglob("*.md")}
    commits = len(lucy_stackgit.log(n=50, root=folder))
    with lucy_store.connect() as db:
        memories = count(db)
    again = lucy_seed.run("cli")
    with lucy_store.connect() as db:
        assert count(db) == memories and not again["memories"]
    want = {"again": {BOOK: "kept", OWNER: "kept"}, "owner edit": {BOOK: "kept", OWNER: "kept"},
            "hand edit": {BOOK: "kept", OWNER: "kept"}, "archived": {BOOK: "archived", OWNER: "kept"},
            "missing": {BOOK: "kept", OWNER: "wrote"}, "seed changed": {BOOK: "updated", OWNER: "updated"}}[case]
    assert again["pages"] == {**dict.fromkeys(MODELS, "updated" if case == "seed changed" else "kept"), **want}
    after = {p: p.read_bytes() for p in folder.rglob("*.md")}
    if case == "seed changed":
        assert all(b"New line." in lucy_stacks.read(rel).body.encode() for rel in (BOOK, OWNER))
    elif case == "missing":
        assert (folder/OWNER).is_file() and {p: b for p, b in after.items() if p != folder/OWNER} == before
    else:
        assert after == before and len(lucy_stackgit.log(n=50, root=folder)) == commits   # not one byte, not one commit


@pytest.mark.parametrize("case", ["seeded", "forgotten stays forgotten"])
def test_seed_memories_pinned_and_owner_sourced(folder, case):
    """5-8 seed memories, each pinned, explicit, source owner, with provenance naming its key and its page, and a weak
    reference to the page's id; no statements of their own; written once, so forgetting one keeps it forgotten."""
    got = lucy_seed.run("cli")["memories"]
    book = lucy_stacks.read(BOOK).meta["id"]
    with lucy_store.connect() as db:
        rows = [lucy_memory.get(db, id) for id in got]
        assert 5 <= len(rows) == len(lucy_seed.memories()) <= 8
        for row in rows:
            assert row["pinned"] and row["explicit"] and row["sources"][0] == "owner"
            assert any(s.startswith("seed:") for s in row["sources"]) and "stack:"+BOOK in row["sources"]
            assert f"[[stack:{book}]]" in row["text"] and "statements" not in row["hints"]
        if case == "forgotten stays forgotten":
            lucy_memory.forget(got[0], db=db)
    if case == "forgotten stays forgotten":
        assert not lucy_seed.run("cli")["memories"]
        with lucy_store.connect() as db:
            assert lucy_memory.get(db, got[0])["status"] == "archived"


@pytest.mark.parametrize("voice", ["lucy", "luke"])
def test_book_recallable_and_enters_attention(folder, fake_embedder, voice):
    """The seeded book is in the library and recalled (labelled stack, kind books), its fixed statements are owner facts
    (the seed ran through an owner door), and a recall by a voice brings its page node into that voice's working set."""
    lucy_seed.run("cli")
    lib = lucy_librarian.Librarian("h", embedder=fake_embedder)
    kdb = lucy_library.connect()
    try:
        lib._load_engine(kdb)
        lib.paused, lib.idle = (lambda: False), (lambda: True)
        assert lib._index(kdb, "stacks", lambda: False)
        hits = lucy_recall.search(kdb, "how our mind works attention focus stream", lib.embedder, lib.engine, k=20,
                                  lock=lib.lock, local=False)
        (hit,) = [h for h in hits if h["id"] == "stack:"+BOOK]
        assert hit["stack_kind"] == "books"
        (meta,) = [json.loads(m) for (m,) in kdb.execute("SELECT meta FROM docs WHERE id=?", ("stack:"+BOOK,))]
        facts = [s for s in meta["statements"] if lucy_grammar.may_act(lucy_grammar.parse(s))]
        assert facts and all("owner@" in s for s in facts)
        mind = lucy_mind.Mind(state=lib._state())
        try:
            mind.on_recall(voice, hits)
            assert "stack:"+BOOK in [n["id"] for n in mind.working_set(voice, n=lucy_config.number("mind.working_set", 7)+20)]
        finally:
            mind.close()
    finally:
        kdb.close()
        if lib._db is not None:
            lib._db.close()
