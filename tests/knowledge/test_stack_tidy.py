"""Plan 42 T9: dreaming tidies the Stacks (knowledge/stacktidy.py). Every tidy write is a librarian commit, journaled,
narrated and revertable; nothing runs under F12, with stacks.autonomous or the tidy off, without git, or while the owner
is active; duplicates, owner pages, big shrinks and sets become drafts, gists go through the auto gate or a Decision.
Real git on a scratch Stacks folder; a scratch store; fake vectors; no provider."""
import time

import numpy as np
import pytest

import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.stackgit as stackgit
import lucytop.knowledge.stacks as stacks
import lucytop.knowledge.stacktidy as tidy
import lucytop.lucy.drafts as drafts
import lucytop.plane.pause as pause
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as tasks
from lucytop.knowledge import dream, memory
from lucytop.knowledge.indexers.stacks import statements

pytestmark = pytest.mark.real_tools("git")
DAY = 86400.0
BODY = "LucyTop beta plan: the Stacks hold pages.\n\nWe ship the beta after the soak, with the owner's go."


@pytest.fixture
def db(tmp_path, settings):
    settings(**{"stacks.folder": str(tmp_path/"stacks"), "stacks.cohere.min_interval": 1})
    with lucy_store.connect() as db:
        yield db


def page(rel, body=BODY, author="lucy", **meta):
    stacks.write(rel, body, meta, author=author, why="seed")
    return stacks.read(rel)


def never(*_):
    return False


def librarian_commits(rel):
    return [e for e in stackgit.log(rel, 10) if e.author == "librarian"]


def attend(db, rel, days, now):
    for i in range(days):
        with db:   # note_attention writes inside its caller's transaction (the journal writer's batch)
            tidy.note_attention(db, "lucy", [{"ref": rel}], now=now-i*DAY)


def run_for(rel, sha, local=False):
    return {"id": "stacks_refresh:1:abc", "input": {"meta": {"path": rel, "sha": sha, "local": local}}}


# 1 -------------------------------------------------------------------------------------------------------------------

def _index(db):
    page("projects/a.md")
    page("projects/b.md", "Another project page.")
    assert tidy.index(db, never) == "indexed projects"
    assert tidy.index(db, never) is None   # unchanged: no second commit
    return "projects/_index.md", None


def _cohere(db):
    old = page("projects/a.md")
    body = {"body": BODY+"\n\nThe soak passed on Dec 14.", "summary": "the soak passed"}
    assert tidy.accept(db, run_for("projects/a.md", old.sha), body, None) is None and body["applied"]
    return "projects/a.md", old


def _concept(db):
    mid = memory.remember("nginx restarted five times after a bad reload", db=db)
    other = memory.remember("a traffic jam that feeds itself", db=db)
    mind = lucy_mind.Mind(state=db)
    try:
        with mind.db:
            ex, like = mind._memory(mid, time.time()), mind._memory(other, time.time())
            mind.node("concept:loops", "concept", "restart storms", created_by="model", text="Services restart in loops.")
            mind.edge("concept:loops", ex, "example_of", "task:mind_reflect", created_by="model", status="hypothesis")
            mind.edge("concept:loops", like, "like", "task:mind_reflect", created_by="model", status="hypothesis")
        assert tidy.concepts(db, never, mind=mind)
    finally:
        mind.close()
    rel = "concepts/restart-storms.md"
    got = stacks.read(rel)
    assert f"[[memory:{mid}]]" in got.body and memory.get(db, mid) is not None   # examples resolve to real ids
    guesses, facts = statements(got.meta, got.body, rel)
    assert facts == [] and any(" like " in g for g in guesses)                    # an analogy is a hypothesis
    return rel, None


def _hand_edit_kept(db):
    """The owner edits the index page in $EDITOR, uncommitted; the next dream keeps the edit (committed as the owner's)
    and writes nothing over it."""
    rel, _ = _index(db)
    path = stacks.folder()/rel
    edited = path.read_text()+"\nMy own note on these projects.\n"
    path.write_text(edited)
    page("projects/c.md", "A third project page.")
    assert dream.Dreamer(stacks_vectors=dict)._stacks_index(db) is None
    assert path.read_text() == edited and stackgit.log(rel, 1)[0].author == "owner" and not stackgit.diff(
        stackgit.log(rel, 1)[0].sha, rel)
    return rel, None


@pytest.mark.parametrize("make", [_index, _cohere, _concept, _hand_edit_kept], ids=["index", "cohere", "concept", "hand_edit"])
def test_tidy_steps_commit_as_librarian_and_revertable(db, make):
    rel, old = make(db)
    assert len(librarian_commits(rel)) == 1 and stacks.read(rel).meta["updated"]["by"] == "librarian"
    said = db.execute("SELECT refs FROM journal WHERE source='librarian' AND refs LIKE ?", (f'%{rel[:-3]}%',)).fetchall()
    sent = db.execute("SELECT source FROM events WHERE topic='stack.write'").fetchall()
    assert said and sent and {s[0] for s in sent} == {"librarian"}
    if old is not None:   # the one-key revert puts the page back byte for byte, as an owner commit
        with pytest.raises(stacks.Refused):
            tidy.revert(rel, by="lucy")
        tidy.revert(rel, by="control")
        assert stacks.read(rel).body == old.body and stackgit.log(rel, 1)[0].author == "owner"


# 2 -------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("why", ["paused", "autonomous_off", "tidy_off", "owner_active", "no_git"])
def test_tidy_never_runs_paused_frozen_or_owner_active(db, settings, monkeypatch, why):
    page("projects/a.md")
    page("projects/b.md", BODY)
    now = time.time()
    attend(db, "projects/a.md", 3, now)
    vec = {"projects/a.md": np.ones(4)/2, "projects/b.md": np.ones(4)/2}
    if why == "paused":
        pause.on(db, "cli")
    elif why == "autonomous_off":
        settings(**{"stacks.autonomous": False})
    elif why == "tidy_off":
        settings(**{"stacks.tidy.enabled": False})
    elif why == "no_git":
        monkeypatch.setattr(stackgit, "_git", lambda: None)
    else:   # the owner is back: dreaming never starts, and inside a step stop() ends it before any write
        monkeypatch.setattr(dream, "idle", lambda now=None, db=None: (False, "owner active"))
        assert dream.Dreamer(stacks_vectors=lambda: vec).dream(lambda: False, db) == []
        assert tidy.index(db, lambda: True) is None
    if why != "owner_active":
        assert tidy.blocked(db)
        d = dream.Dreamer(stacks_vectors=lambda: vec)
        assert all(getattr(d, "_"+name)(db) is None for name in dream.STACKS)
        assert tidy.accept(db, run_for("projects/a.md", stacks.read("projects/a.md").sha), {"body": "x"*500}, None)
    assert not stacks.folder().joinpath("projects", "_index.md").exists() and not librarian_commits("projects/a.md")
    assert not drafts.list_drafts() and not tasks.runs(db, tidy.TASK) and not memory.listing(db)


# 3 -------------------------------------------------------------------------------------------------------------------

def _duplicates(db, settings):
    a, b = page("projects/a.md"), page("projects/b.md", "LucyTop beta plan, again.")
    vec = {"projects/a.md": np.ones(4)/2, "projects/b.md": np.ones(4)/2}
    assert tidy.duplicates(db, never, vec) and tidy.duplicates(db, never, vec) is None   # each pair once
    assert stacks.read("projects/a.md").sha == a.sha and stacks.read("projects/b.md").sha == b.sha
    return ["stack_merge:"]


def _owner_page(db, settings):
    old = page("projects/o.md", author="owner")
    body = {"body": BODY+"\nMore.", "summary": "more"}
    assert tidy.accept(db, run_for("projects/o.md", old.sha), body, None) is None and body["drafted"]
    assert stacks.read("projects/o.md").sha == old.sha
    return ["cohere:"]


def _shrink(db, settings):
    old = page("projects/a.md")
    body = {"body": "Beta.", "summary": "cut"}
    assert tidy.accept(db, run_for("projects/a.md", old.sha), body, None) is None and body["drafted"]
    assert stacks.read("projects/a.md").sha == old.sha
    return ["cohere:"]


def _fixed(db, settings):
    old = page("projects/f.md", BODY+"\n\n```fixed\nThe beta ships only with the owner's go.\n```", author="owner")
    body = {"body": BODY+"\n\n```fixed\nThe beta ships whenever.\n```", "summary": "x"}
    assert tidy.accept(db, run_for("projects/f.md", old.sha), body, None) is not None and "drafted" not in body
    assert stacks.read("projects/f.md").sha == old.sha
    return []


def _cohere_queue(db, settings, people=False, related=True):
    rel = "people/sam.md" if people else "projects/a.md"
    monkey = iter(["2020-01-01T00:00:00Z", "2020-01-02T00:00:00Z"])
    real = stacks._now
    stacks._now = lambda: next(monkey, None) or real()
    try:
        page(rel)
        page("projects/new.md", "The soak passed.")
    finally:
        stacks._now = real
    now = time.time()
    attend(db, rel, 1, now)
    vec = {rel: np.ones(4)/2, "projects/new.md": np.ones(4)/2 if related else np.array([1.0, 0, 0, 0])}
    assert tidy.cohere(db, never, vec, now=now) is None if (people or not related) else tidy.cohere(db, never, vec, now=now)
    got = tasks.runs(db, tidy.TASK)
    assert (len(got) == 1) == (not people and related)
    if got:
        assert got[0]["input"]["meta"]["path"] == rel and got[0]["input"]["input"]["related"][0]["ref"] == "stack:projects/new.md"
    return []


def _gist(db, settings):
    settings(**{"stacks.gist.max_chars": 150})
    page("projects/a.md")
    page("people/sam.md", "Sam prefers short answers.")
    now = time.time()
    page("ideas/x.md", "An idea used three times on one day.")
    noon = time.mktime(time.localtime(now)[:3]+(12, 0, 0, 0, 0, -1))
    for h in range(3):                                                  # 3 episodes, 1 day: under stacks.gist.min_days
        with db:
            tidy.note_attention(db, "lucy", [{"ref": "ideas/x.md"}], now=noon+h*3600)
    attend(db, "projects/a.md", 2, now)
    assert tidy.gist(db, never, now=now) is None                        # below the threshold: no gist
    attend(db, "projects/a.md", 3, now)
    import lucytop.knowledge.librarian as lucy_librarian
    import lucytop.plane.journal as lucy_journal
    lib = object.__new__(lucy_librarian.Librarian)   # the librarian's own wiring: a turn's placed pages, recorded off-thread
    for i in range(3):
        lib.clock = lambda i=i: now-i*DAY
        lib._attended("lucy", [{"ref": "people/sam.md", "title": "Sam"}])
    assert lucy_journal.flush(5) == 0
    assert tidy.gist(db, never, now=now)
    rows = memory.listing(db)
    assert len(rows) == 2 and all(r["hints"].get("auto") == "small" and any(s.startswith("stack:") for s in r["sources"])
                                  for r in rows)                        # through the auto gate, never written directly
    assert {bool(r["hints"].get("local_only")) for r in rows} == {True, False}   # the people/ gist stays local
    assert tidy.gist(db, never, now=now) is None                        # its gist is of this version
    page("projects/a.md", BODY+" The soak runs seven days with a daily audit and a token report."*4)
    settings(**{"stacks.gist.max_chars": 400})
    page("people/kim.md", "Kim, a long local page. "+"Kim likes detailed weekly notes on the beta. "*8)
    attend(db, "people/kim.md", 3, now)                                 # too long for the auto gate, local: no gist
    assert tidy.gist(db, never, now=now)                                # a page change made it stale
    assert db.execute("SELECT COUNT(*) FROM actions WHERE kind='memory'").fetchone()[0] == 1   # too long: a Decision
    assert not any("kim" in str(r["sources"]) for r in memory.listing(db))  # never a Decision carrying local text
    return []


def _hand_edit_draft(db, settings):
    page("projects/a.md")
    path = stacks.folder()/"projects"/"a.md"
    edited = path.read_text()+"\nThe owner's own line.\n"
    path.write_text(edited)
    body = {"body": BODY+"\nMore from the model.", "summary": "more"}
    assert tidy.accept(db, run_for("projects/a.md", stacks.read("projects/a.md").sha), body, None) is None
    assert body["drafted"] and path.read_text() == edited and stackgit.log("projects/a.md", 1)[0].author == "owner"
    return ["cohere:"]


def _set(db, settings):
    ids = [memory.remember(f"set member {i}", db=db) for i in range(4)]
    with db:
        memory._save(db, "c1", np.ones(4)/2, ids)
    assert tidy.sets(db, never) and tidy.sets(db, never) is None
    assert not stacks.folder().joinpath("sets").exists()                # proposed, never made
    (d,) = drafts.list_drafts()
    assert d.target == "sets/memories-c1" and all(f"memory:{i}" in d.text for i in ids)
    return ["set"]


CASES = {"duplicates": _duplicates, "owner_page": _owner_page, "shrink": _shrink, "fixed_bytes": _fixed,
         "cohere_queued": _cohere_queue, "nothing_new": lambda db, s: _cohere_queue(db, s, related=False),
         "people_no_local_model": lambda db, s: _cohere_queue(db, s, people=True), "gist": _gist, "set": _set,
         "hand_edit": _hand_edit_draft}


@pytest.mark.parametrize("case", sorted(CASES))
def test_duplicates_become_proposals_not_merges(db, settings, case, request):
    if case in ("gist", "people_no_local_model"):
        request.getfixturevalue("people_kept_local")   # the owner left people/ out of stacks.cloud_kinds
    expected = CASES[case](db, settings)
    assert [d.why.split(" ")[0] for d in drafts.list_drafts()] == expected
    assert not any(e.author == "librarian" for e in stackgit.log(None, 50))   # nothing applied itself here
