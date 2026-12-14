"""Plan 42 T4a: every Stacks page and every memory in the library (chunks, FTS, fast vectors) and in one fused,
labelled recall; freshness by coalesced events, chunk hashes and the mtime sweep; fixed statements as hard owner facts
whose collector contradictions open one Decision; page nodes on the mind's existing soft edges; the guard's one narrow
exception for the Stacks folder."""
import json

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.guard as lucy_guard
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.stacks as lucy_stacks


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


def page(kind, slug, body, **meta):
    return lucy_stacks.write(lucy_stacks.page_path(kind, slug), body, {"title": slug, **meta}, author="owner", why="test")


def index(lib, kdb, *names):
    for name in names:
        assert lib._index(kdb, name, lambda: False)
    lib.memories(kdb)


def find(lib, kdb, query, local=True):
    return lucy_recall.search(kdb, query, lib.embedder, lib.engine, k=20, lock=lib.lock, local=local)


KINDS = tuple(lucy_config.get("stacks.kinds"))


@pytest.mark.parametrize("case", [*KINDS, "archived page", "memory owner", "memory voice pinned", "memory forgotten"])
def test_every_page_and_memory_indexed_and_recalled(lib, case):
    """Each kind, an archived page and memories of any source, pinned or forgotten: fast vectors and FTS rows, found by
    meaning and keywords in one fused, labelled list (kind, path, cite); archived ones ranked down, never dropped;
    people/ only in a local recall."""
    lib, kdb = lib
    db = lib._state()
    word = "zq"+"".join(ch for ch in case if ch.isalpha())
    if case in KINDS:
        page(case, "item", f"# About {word}\n\nThe {word} notes about the garden shed.")
        index(lib, kdb, "stacks")
        (hit,) = [h for h in find(lib, kdb, f"{word} garden shed") if h["id"] == f"stack:{case}/item.md"]
        assert hit["kind"] == "stack" and hit["ref"] == f"{case}/item.md" and hit["stack_kind"] == case
        assert hit["cite"].startswith("stack:") and hit["why"] == "both" and "status" not in hit
        assert kdb.execute("SELECT COUNT(*) FROM fts WHERE path=?", (f"{case}/item.md",)).fetchone()[0] >= 1
        cloud = [h["id"] for h in find(lib, kdb, f"{word} garden shed", local=False)]
        assert (f"stack:{case}/item.md" in cloud) is lucy_stacks.cloud_ok(case)
        return
    if case == "archived page":
        for slug in ("kept", "away"):
            page("projects", slug, f"The {word} plan for the garden shed.")
        lucy_stacks.archive(lucy_stacks.page_path("projects", "away"), author="owner")
        index(lib, kdb, "stacks")
        ids = [h["id"] for h in find(lib, kdb, f"{word} garden shed")]
        assert ids.index("stack:projects/kept.md") < ids.index("stack:archive/projects/away.md")
        return
    pinned, source = "pinned" in case, "lucy" if "voice" in case else "owner"
    kept = lucy_memory.remember(f"the {word} key hangs by the garden shed", pinned=pinned, source=source, db=db)
    other = lucy_memory.remember(f"the {word} key hangs by the garden shed door", db=db) if "forgotten" in case else None
    if other:
        lucy_memory.forget(other, db=db)
    index(lib, kdb, "memories")
    hits = {h["id"]: h for h in find(lib, kdb, f"{word} key garden shed")}
    assert hits["memory:"+kept]["why"] == "both" and hits["memory:"+kept]["cite"] == "memory:"+kept
    assert "memory:"+kept in lib.engine.ids()
    if other:
        assert hits["memory:"+other]["status"] == "archived" and hits["memory:"+other]["why"] == "both"
        assert hits["memory:"+kept]["score"] > hits["memory:"+other]["score"]
        assert "memory:"+other not in lib.engine.ids()   # its vector is its library chunk's, under its own kind


@pytest.mark.parametrize("how", ["event", "sweep"])
def test_stack_freshness_coalesced_by_hash(lib, monkeypatch, how):
    """A stack.* event opens one coalescing window (stacks.index_coalesce_ms); the pass re-embeds only chunks whose
    hash changed; an edit by hand is caught by the mtime sweep; an unchanged pass embeds nothing."""
    lib, kdb = lib
    clock = [100.0]
    lib.monotonic = lambda: clock[0]
    page("ideas", "shed", "# One\n\nfirst part about apples\n\n# Two\n\nsecond part about pears")
    index(lib, kdb, "stacks")
    calls = len(lib.embedder.calls)
    index(lib, kdb, "stacks")
    assert len(lib.embedder.calls) == calls   # nothing changed: nothing embedded
    if how == "event":
        page("ideas", "shed", "# One\n\nfirst part about apples\n\n# Two\n\nsecond part about plums")
        for _ in range(3):
            lib.stack_event("stack.write")
        assert not lib.stacks_ready()
        clock[0] += lucy_config.number("stacks.index_coalesce_ms", 2000)/1000
        assert lib.stacks_ready() and not lib.stacks_ready()   # one pass for the burst
    else:
        path = lucy_stacks.folder()/"ideas"/"shed.md"
        path.write_text(path.read_text().replace("pears", "plums"))
    index(lib, kdb, "stacks")
    embedded = [t for batch in lib.embedder.calls[calls:] for t in batch]
    assert len(embedded) == 1 and "plums" in embedded[0]
    assert [h["id"] for h in find(lib, kdb, "plums")][:1] == ["stack:ideas/shed.md"]


FIXED = "```fixed\nshedpg listens_on p5432\n```\n"
PLAIN = "```statements\nshedpg listens_on p5432\n```\n"


@pytest.mark.parametrize("body,meta,archive,acts", [
    (FIXED, {}, False, True),                       # a fixed block: an owner fact
    (PLAIN, {"fixed": True}, False, True),          # a fixed page: every statement is
    (PLAIN, {}, False, False),                      # a plain statement: a hypothesis
    (FIXED, {}, True, False),                       # archived: hypotheses only
], ids=["fixed block", "fixed page", "plain", "archived"])
def test_fixed_statements_hard_owner_facts_and_one_decision(lib, settings, body, meta, archive, acts):
    """Statements in the owner's fixed text are owner facts (may_act), pinned and hard in the mind; other page
    statements are hypotheses. A collector reading that contradicts a fixed truth opens one deduplicated Decision and
    changes nothing."""
    lib, kdb = lib
    settings(thought__functional=["listens_on"])
    page("references", "db", body, **meta)
    if archive:
        lucy_stacks.archive(lucy_stacks.page_path("references", "db"), author="owner")
    mind = lucy_mind.Mind(state=lib._state())
    with mind.db:
        for n in ("shedpg", "p5432", "p5433"):
            mind.node(n, "entity", n)
    index(lib, kdb, "stacks")
    (raw,) = [json.loads(m) for (m,) in kdb.execute("SELECT meta FROM docs WHERE source='stacks'")]
    assert [lucy_grammar.may_act(lucy_grammar.parse(s)) for s in raw["statements"]] == [acts]
    fixed = "SELECT rowid, pinned, status FROM edges WHERE src='shedpg' AND dst='p5432' AND kind='statement' AND valid_to IS NULL"
    assert bool(mind.db.execute(fixed).fetchall()) is acts
    for when in (1.0, 2.0):   # read twice: still one Decision
        with mind.db:
            mind.edge("shedpg", "p5433", "listens_on", "collector:ports", now=lib.clock()+when)
            mind.edge("shedpg", "p5432", "listens_on", "collector:ports", now=lib.clock()+when, not_=True)
        lib.fixed_truths(kdb)
    decisions = lib._state().execute("SELECT COUNT(*) FROM actions WHERE source='librarian' AND kind='memory'").fetchone()[0]
    assert decisions == (2 if acts else 0)   # one per contradicting reading (another object; the negation)
    if acts:
        ((_, pinned, status),) = mind.db.execute(fixed).fetchall()
        assert pinned == 1 and status == "fact" and "statement" not in lucy_mind.SOFT
        mind.prune(now=lib.clock()+10*365*86400)
        assert mind.db.execute(fixed).fetchall()   # hard: never faded or pruned
    mind.close()


@pytest.mark.parametrize("where,ok", [("people/ana.md", True), ("people/id_rsa.md", False), ("outside.md", False)])
def test_page_nodes_and_the_narrow_stacks_guard(lib, tmp_path, where, ok):
    """Only read_stack reads the Stacks folder (guard.read still refuses it); a page's own never-read name and anything
    outside the folder are refused. A recalled page becomes a `page` node whose links are the mind's soft, decaying
    edges."""
    lib, kdb = lib
    root = lucy_stacks.folder()
    page("people", "ana", "Ana tends the garden shed")
    target = (root/where) if where != "outside.md" else tmp_path/where
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("garden shed")
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.read(root/"people"/"ana.md")
    if not ok:
        with pytest.raises(lucy_guard.Refused):
            lucy_guard.read_stack(target)
        return
    assert b"garden shed" in lucy_guard.read_stack(target)
    mid = lucy_memory.remember("Ana tends the garden shed every spring", db=lib._state())
    index(lib, kdb, "stacks", "memories")
    mind = lucy_mind.Mind(state=lib._state(), similar=lib.similar)
    with mind.db:
        mind._memory(mid, lib.clock())
    mind.on_recall("lucy", find(lib, kdb, "Ana garden shed"))
    assert mind.db.execute("SELECT kind FROM nodes WHERE id='stack:people/ana.md'").fetchone() == ("page",)
    kinds = {r[0] for r in mind.db.execute("SELECT kind FROM edges WHERE src='stack:people/ana.md' OR dst='stack:people/ana.md'")}
    assert kinds and kinds <= set(lucy_mind.SOFT)
    mind.close()
