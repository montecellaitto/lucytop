"""Plan 42 T4b: weak references and sets. A [[memory:<id>]] / [[stack:<page id>]] becomes a soft mention edge at index
time and a set's members `part_of` statements (hypotheses unless an owner door recorded them; a cycle resolves to
none); recall adds one hop and one set level below the direct hits, through the cloud boundary; the librarian's idle
stat-only check finds an outside edit within one check interval."""
import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.facts as lucy_facts
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.stacks as lucy_stacks

pytestmark = pytest.mark.real_tools("git")   # a voice's set needs page history (git); scratch repos only


@pytest.fixture
def lib(fake_embedder, settings, tmp_path):
    settings(**{"stacks.folder": str(tmp_path/"Stacks")})
    lib = lucy_librarian.Librarian("h", embedder=fake_embedder)
    kdb = lucy_library.connect()
    lib._load_engine(kdb)
    lib.paused = lambda: False
    lib.idle = lambda: True
    yield lib, kdb
    kdb.close()
    if lib._db is not None:
        lib._db.close()


def page(kind, slug, body, author="owner", **meta):
    path = lucy_stacks.page_path(kind, slug)
    lucy_stacks.write(path, body, {"title": slug, **meta}, author=author, why="test",
                      door="cli" if author == "owner" else None)
    return lucy_stacks.read(path).meta["id"]


def index(lib, kdb):
    for name in ("stacks", "memories"):
        assert lib._index(kdb, name, lambda: False)


def open_edges(mind, rel):
    return {(s, d): (st, by) for s, d, st, by in mind.db.execute(
        "SELECT src, dst, status, created_by FROM edges WHERE kind='mentions' AND COALESCE(rel, kind)=? AND valid_to IS NULL",
        (rel,))}


@pytest.mark.parametrize("case", ["page reference", "memory reference", "reference removed", "voice set", "owner set",
                                  "voice set capped", "set drops member", "cycle", "people", "like", "example_of"])
def test_references_and_sets_into_the_mind(lib, monkeypatch, case, request):
    """References become soft mention edges (source the doc, no link table); a set's members `part_of` statements, a
    hypothesis unless an owner door recorded the members (then a fact the chain operators use); a hand-made cycle gives
    none; a people/ page is never an end; `like` and `example_of` are always hypotheses."""
    if case in ("people",):
        request.getfixturevalue("people_kept_local")   # the owner left people/ out of stacks.cloud_kinds
    lib, kdb = lib
    if case in ("like", "example_of"):
        line = f"shed {case} barn {{because: both hold tools, status: fact, from: owner}}"
        st = lucy_grammar.parse(line)
        assert st.rel == case and st.status == "fact" and not lucy_grammar.may_act(st)
        mind = lucy_mind.Mind(state=lib._state())
        with mind.db:
            mind.edge("shed", "barn", "statement", "owner", rel=case, created_by="owner", status="fact")
        assert mind.db.execute("SELECT status FROM edges WHERE rel=?", (case,)).fetchone() == ("hypothesis",)
        mind.close()
        return
    target = page("people" if case == "people" else "projects", "barn", "The barn holds the tractor.")
    mid = lucy_memory.remember("the shed key hangs by the door", db=lib._state())
    if case in ("page reference", "reference removed", "people"):
        page("ideas", "shed", f"The shed is near [[stack:{target}|projects/barn]].")
    elif case == "memory reference":
        page("ideas", "shed", f"See [[memory:{mid}]].")
    elif case == "set drops member":   # the member names its set too; the set later drops it
        tools = page("sets", "tools", "Tool places", members=[f"stack:{target}"])
        page("projects", "barn", f"The barn holds the tractor. [[stack:{tools}]]")
    elif case == "cycle":   # sets edited by hand (write() refuses a cycle): a ↔ b
        a, b = page("sets", "a", "set a"), page("sets", "b", "set b")
        root = lucy_stacks.folder()
        for name, other in (("a", b), ("b", a)):
            path = root/"sets"/f"{name}.md"
            path.write_text(path.read_text().replace("---\n", f"---\nmembers: [set:{other}, stack:{target}]\n", 1))
    else:
        if case == "voice set capped":
            monkeypatch.setattr(lucy_librarian, "VOICE_SET_MAX", 1)   # one big voice set can't crowd the mind
        page("sets", "tools", "Tool places", author="owner" if case == "owner set" else "lucy",
             members=[f"stack:{target}", f"memory:{mid}"])
    index(lib, kdb)
    mind = lucy_mind.Mind(state=lib._state())
    mentions, parts = open_edges(mind, "mentions"), open_edges(mind, "part_of")
    if case in ("page reference", "reference removed"):
        assert mentions == {("stack:ideas/shed.md", "stack:projects/barn.md"): (None, "librarian")}
        assert mind.backlinks("stack:projects/barn.md")["referenced_by"] == ["stack:ideas/shed.md"]
        if case == "reference removed":
            mind.close()
            page("ideas", "shed", "The shed stands alone.")
            index(lib, kdb)
            mind = lucy_mind.Mind(state=lib._state())
            assert not open_edges(mind, "mentions") and mind.db.execute(
                "SELECT COUNT(*) FROM edges WHERE kind='mentions' AND valid_to IS NOT NULL").fetchone()[0] == 1   # kept
    elif case == "memory reference":
        assert set(mentions) == {("stack:ideas/shed.md", f"memory:{mid}")}
    elif case == "people":
        assert not mentions and not parts
    elif case == "cycle":
        assert not parts
    elif case == "voice set capped":
        assert parts == {("stack:projects/barn.md", "stack:sets/tools.md"): ("hypothesis", "librarian")}
    elif case == "set drops member":
        assert set(parts) == {("stack:projects/barn.md", "stack:sets/tools.md")} and not mentions
        mind.close()
        page("sets", "tools", "Tool places", members=None)
        index(lib, kdb)   # the set changed: the member's own reference to it comes back as a mention
        mind = lucy_mind.Mind(state=lib._state())
        assert not open_edges(mind, "part_of") and set(open_edges(mind, "mentions")) == {
            ("stack:projects/barn.md", "stack:sets/tools.md")}
    else:
        owner = case == "owner set"
        want = ("fact", "owner") if owner else ("hypothesis", "librarian")
        assert parts == {("stack:projects/barn.md", "stack:sets/tools.md"): want, (f"memory:{mid}", "stack:sets/tools.md"): want}
        assert mind.backlinks("stack:projects/barn.md")["in_sets"] == ["stack:sets/tools.md"]
        facts = lucy_facts.Facts()
        try:
            assert facts.part_of("barn", "tools") is owner   # chains' part_of/any/all/count act on the owner's sets only
        finally:
            facts.close()
        mind.prune(now=lib.clock()+10*365*86400)   # long faded: the owner's set holds, a voice's hypotheses are capped
        assert set(open_edges(mind, "part_of")) == set(parts)
    assert all(k in lucy_mind.SOFT for (k,) in mind.db.execute("SELECT DISTINCT kind FROM edges WHERE source LIKE 'stack:%' "
                                                               "AND created_by IN ('librarian','owner') AND pinned=0"))
    mind.close()


@pytest.mark.parametrize("case", ["reference", "set", "bounded", "tries", "expand one hop", "people partner",
                                  "local memory member"])
def test_recall_expands_one_hop_and_one_set_below_direct_hits(lib, settings, case, request):
    """Recall adds what its direct hits reference and a direct set's members, one hop and one set level, bounded by
    stacks.recall.link_max/set_max, each below every direct hit with `via`; a people/ partner or a local-only memory
    only in a local recall."""
    if case in ("people partner", "local memory member"):
        request.getfixturevalue("people_kept_local")   # the owner left people/ out of stacks.cloud_kinds
    lib, kdb = lib
    settings(**{"stacks.recall.link_max": 1 if case == "bounded" else 3})
    kind = "people" if case == "people partner" else "projects"
    one, two = page(kind, "barn", "The barn holds the tractor."), page("projects", "mill", "The mill grinds grain.")
    mid = lucy_memory.remember("the shed key hangs by the door", db=lib._state())
    if case == "local memory member":
        mid = lucy_memory.remember("Ana keeps the spare key", source="stack:people/ana.md", db=lib._state())
    if case in ("set", "local memory member"):
        page("sets", "zqplaces", "zqplaces of the farm", members=[f"stack:{one}", f"memory:{mid}"])
    elif case == "tries":   # unresolvable references first: past TRIES x (link_max + set_max) candidates it stops
        bogus = " ".join(f"[[stack:nope-{i}]]" for i in range(lucy_recall.TRIES*(3+lucy_recall.SET_MAX)))
        page("ideas", "zqplaces", f"zqplaces: {bogus} [[stack:{one}]]")
    elif case == "expand one hop":   # a memory_links "link" hit is never a parent: its own reference stays out
        far = lucy_memory.remember(f"zqfar [[stack:{two}]]", db=lib._state())
        mid = lucy_memory.remember("zqplaces zqplaces the shed key", db=lib._state())
        lucy_memory.link(mid, far, "about", db=lib._state())
    else:
        page("ideas", "zqplaces", f"zqplaces: [[stack:{one}]] and [[stack:{two}]] and [[memory:{mid}]]")
    index(lib, kdb)
    for local in (True, False):
        hits = lucy_recall.search(kdb, "zqplaces", lib.embedder, lib.engine, k=1, lock=lib.lock, local=local,
                                  expand=int(case == "expand one hop"))
        direct, extra = hits[0], hits[1:]
        if case == "expand one hop":
            assert direct["id"] == f"memory:{mid}" and [h["why"] for h in extra] == ["link"]
            assert "stack:projects/mill.md" not in [h["id"] for h in hits]
            continue
        assert direct["ref"].endswith("zqplaces.md") and all(h["score"] < direct["score"] for h in extra)
        assert all(h["via"] == direct["cite"] and h["why"] == ("set" if "set" in direct["ref"] else "link") for h in extra)
        got = [h["id"] for h in extra]
        if case == "reference":
            assert got == ["stack:projects/barn.md", "stack:projects/mill.md", f"memory:{mid}"]
        elif case == "bounded":
            assert got == ["stack:projects/barn.md"]
        elif case == "tries":
            assert got == []
            assert lucy_recall._linked(kdb, [direct], by=float("-inf")) == []   # past the deadline: what it has
        elif case == "set":
            assert got == ["stack:projects/barn.md", f"memory:{mid}"]
        elif case == "people partner":
            assert ("stack:people/barn.md" in got) is local and "stack:projects/mill.md" in got
        else:
            assert (f"memory:{mid}" in got) is local and "stack:projects/barn.md" in got
        if not local:
            assert all(lucy_stacks.cloud_ok(h) for h in hits)


@pytest.mark.parametrize("case", ["outside edit", "new page", "unchanged", "floor"])
def test_outside_edit_found_by_recall_within_one_check_interval(lib, settings, case):
    """The librarian's idle stat-only check (stacks.index.check_seconds, floor 30 in code) finds a page edited, or
    added, outside LucyTop within one interval; the pass re-embeds only that page and recall finds the new text."""
    lib, kdb = lib
    settings(**{"stacks.index.check_seconds": 1 if case == "floor" else 60})
    clock = [100.0]
    lib.monotonic = lambda: clock[0]
    page("ideas", "shed", "first part about apples")
    page("ideas", "barn", "the barn about hay")
    index(lib, kdb)
    assert not lib.stacks_check(kdb)   # the first call only starts the clock (every start queues a pass)
    path = lucy_stacks.folder()/"ideas"/("new.md" if case == "new page" else "shed.md")
    if case != "unchanged":
        path.write_text("---\ntitle: shed\n---\nzqplums from the orchard\n")
    every = lucy_librarian.CHECK_FLOOR if case == "floor" else 60
    clock[0] += every-1
    assert not lib.stacks_check(kdb)   # at most once per interval
    clock[0] += 1
    assert lib.stacks_check(kdb) is (case != "unchanged")
    if case == "unchanged":
        return
    calls = len(lib.embedder.calls)
    assert lib._index(kdb, "stacks", lambda: False)
    assert [t for batch in lib.embedder.calls[calls:] for t in batch] == ["zqplums from the orchard"]
    assert lucy_recall.search(kdb, "zqplums", lib.embedder, lib.engine, k=1, lock=lib.lock)[0]["ref"] == \
        path.relative_to(lucy_stacks.folder()).as_posix()
    clock[0] += every
    assert not lib.stacks_check(kdb)   # indexed now: nothing changed
