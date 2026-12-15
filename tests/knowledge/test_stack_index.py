"""Plan 42 T4a: every Stacks page and every memory in the library (chunks, FTS, fast vectors) and in one fused,
labelled recall; freshness by coalesced events, chunk hashes and the mtime sweep; fixed statements as hard owner facts
whose collector contradictions open one Decision; page nodes on the mind's existing soft edges; the guard's one narrow
exception for the Stacks folder."""
import json

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.hypotest as lucy_hypotest
import lucytop.knowledge.guard as lucy_guard
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.signals as lucy_signals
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


def page(kind, slug, body, door="cli", **meta):
    return lucy_stacks.write(lucy_stacks.page_path(kind, slug), body, {"title": slug, **meta}, author="owner", why="test",
                             door=door)


def index(lib, kdb, *names):
    for name in names:
        assert lib._index(kdb, name, lambda: False)
    lib.memories(kdb)


def find(lib, kdb, query, local=True):
    return lucy_recall.search(kdb, query, lib.embedder, lib.engine, k=20, lock=lib.lock, local=local)


KINDS = tuple(lucy_config.get("stacks.kinds"))
SECRET = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"


@pytest.mark.parametrize("case", [*KINDS, "archived page", "masked secret", "media card", "memory owner",
                                  "memory voice pinned", "memory forgotten", "memory faded", "memory superseded"])
def test_every_page_and_memory_indexed_and_recalled(lib, monkeypatch, case):
    """Each kind, an archived page and memories of any source, pinned or faded: fast vectors and FTS rows, found by
    meaning and keywords in one fused, labelled list (kind, path, cite); archived pages and faded memories ranked down,
    never dropped; forgotten and superseded memories never shown; people/ only in a local recall. A page is masked
    before it is indexed; a media card is indexed and its binary never read. An active memory's library chunk gets no
    vector (the engine's memory:<id> is its vector)."""
    lib, kdb = lib
    db = lib._state()
    word = "zq"+"".join(ch for ch in case if ch.isalpha())
    if case in ("masked secret", "media card"):
        root, read = lucy_stacks.folder(), []
        real = lucy_guard.read_stack
        monkeypatch.setattr(lucy_guard, "read_stack", lambda path: read.append(str(path)) or real(path))
        (root/"media").mkdir(parents=True, exist_ok=True)
        (root/"media"/"shed.jpg").write_bytes(b"\xff\xd8\xff zqbinary "+SECRET.encode())
        (root/"media"/"shed.md").write_text(f"---\ntitle: shed\nsource: {root/'media'/'shed.jpg'}\n---\nA {word} photo "
                                            f"of the garden shed. token={SECRET}\n")
        index(lib, kdb, "stacks")
        stored = " ".join(str(r) for r in kdb.execute("SELECT c.text, f.* FROM chunks c, fts f"))+" ".join(
            r[0] for r in kdb.execute("SELECT meta FROM docs"))
        assert SECRET not in stored and "zqbinary" not in stored and word in stored
        assert read == [str(root/"media"/"shed.md")] and [h["id"] for h in find(lib, kdb, f"{word} garden shed")][:1] == \
            ["stack:media/shed.md"]
        return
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
    other = lucy_memory.remember(f"the {word} key hangs by the garden shed door", db=db) if case in (
        "memory forgotten", "memory faded", "memory superseded") else None
    if case == "memory forgotten":
        lucy_memory.forget(other, db=db)
    elif other:
        with db:
            db.execute("UPDATE memories SET status=? WHERE id=?", ("archived" if "faded" in case else "superseded", other))
    index(lib, kdb, "memories")
    hits = {h["id"]: h for h in find(lib, kdb, f"{word} key garden shed")}
    assert hits["memory:"+kept]["why"] == "both" and hits["memory:"+kept]["cite"] == "memory:"+kept
    assert "memory:"+kept in lib.engine.ids() and not lucy_library.missing(kdb, lib.embedder.model)
    assert not kdb.execute("SELECT 1 FROM chunks c JOIN vecs v ON v.hash=c.hash WHERE c.doc=?", ("memory:"+kept,)).fetchone()
    if case == "memory faded":
        assert hits["memory:"+other]["status"] == "archived" and hits["memory:"+other]["why"] == "both"
        assert hits["memory:"+kept]["score"] > hits["memory:"+other]["score"]
        assert "memory:"+other not in lib.engine.ids()   # its vector is its library chunk's, under its own kind
    elif other:
        assert "memory:"+other not in hits   # forgotten by the owner or superseded: never recalled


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


@pytest.mark.parametrize("body,meta,how,acts", [
    (FIXED, {}, None, True),                        # a fixed block: an owner fact
    (PLAIN, {"fixed": True}, None, True),           # a fixed page: every statement is
    (PLAIN, {}, None, False),                       # a plain statement: a hypothesis
    (FIXED, {}, "archive", False),                  # archived: hypotheses only
    (FIXED, {}, "hand", False),                     # a fixed block added by plain file access: a hypothesis
    (FIXED, {}, "mcp", False),                      # written as the owner but through no owner door: a hypothesis
    (FIXED, {}, "people", True),                    # a people/ page: its fact holds, its Decision stays local
    (FIXED, {}, "models", False),                   # a models/ page: hypotheses only, even its fixed text (ToM 1)
], ids=["fixed block", "fixed page", "plain", "archived", "fixed by hand", "no owner door", "people", "models"])
def test_fixed_statements_hard_owner_facts_and_one_decision(lib, settings, body, meta, how, acts, request):
    """Statements in the owner's fixed text are owner facts (may_act), pinned and hard in the mind, only where an owner
    door (the CLI, the console) recorded that text's hash; other page statements are hypotheses. A collector reading that contradicts
    a fixed truth opens one deduplicated Decision and changes nothing; a people/ page's Decision, once carried, is a
    local-only memory."""
    if how == "people":
        request.getfixturevalue("people_kept_local")   # the owner left people/ out of stacks.cloud_kinds
    lib, kdb = lib
    settings(thought__functional=["listens_on"])
    kind = how if how in ("people", "models") else "references"
    page(kind, "db", "intro\n" if how == "hand" else body, door=None if how == "mcp" else "cli", **meta)
    if how == "archive":
        lucy_stacks.archive(lucy_stacks.page_path(kind, "db"), author="owner")
    elif how == "hand":   # plain file access, no owner commit of this text
        path = lucy_stacks.folder()/kind/"db.md"
        path.write_text(path.read_text()+body)
    mind = lucy_mind.Mind(state=lib._state())
    with mind.db:
        for n in ("shedpg", "p5432", "p5433"):
            mind.node(n, "entity", n)
    index(lib, kdb, "stacks")
    (raw,) = [json.loads(m) for (m,) in kdb.execute("SELECT meta FROM docs WHERE source='stacks'")]
    assert [lucy_grammar.may_act(lucy_grammar.parse(s)) for s in raw["statements"]] == [acts]
    fixed = "SELECT rowid, pinned, status FROM edges WHERE src='shedpg' AND dst='p5432' AND kind='statement' AND valid_to IS NULL " \
            "AND status='fact'"   # a models/ page's statement is open too, as a hypothesis
    assert bool(mind.db.execute(fixed).fetchall()) is acts
    for when in (1.0, 2.0):   # read twice: still one Decision
        with mind.db:
            mind.edge("shedpg", "p5433", "listens_on", "collector:ports", now=lib.clock()+when)
            mind.edge("shedpg", "p5432", "listens_on", "collector:ports", now=lib.clock()+when, not_=True)
        lib.fixed_truths(kdb)
    decisions = lib._state().execute("SELECT payload FROM actions WHERE source='librarian' AND kind='memory'").fetchall()
    assert len(decisions) == (2 if acts else 0)   # one per contradicting reading (another object; the negation)
    for (payload,) in decisions:
        payload = json.loads(payload)
        assert bool(payload.get("local_only")) is (how == "people")
        mid = lucy_memory.carry(lib._state(), payload).split()[-1]
        assert lucy_stacks.cloud_ok({"kind": "memory", **lucy_memory.get(lib._state(), mid)}) is (how != "people")
    if how == "models":   # the real path: the page's statement -> a hypothesis -> hypotest contradicts it -> the signal
        assert lucy_hypotest.test_hypotheses(mind, now=lib.clock()+3)["contradicted"] == 1
        settings(signals__min_samples=1)
        got = lucy_signals.compute(lib.clock()+4, state=lib._state(), mind_db=mind.db, names=("model_mismatch",))
        assert (got["model_mismatch"]["value"], got["model_mismatch"]["n"]) == (1.0, 1)
    if acts:
        ((_, pinned, status),) = mind.db.execute(fixed).fetchall()
        assert pinned == 1 and status == "fact" and "statement" not in lucy_mind.SOFT
        mind.prune(now=lib.clock()+10*365*86400)
        assert mind.db.execute(fixed).fetchall()   # hard: never faded or pruned
    mind.close()


@pytest.mark.parametrize("where,ok", [("people/ana.md", True), ("people/id_rsa.md", False), ("outside.md", False),
                                      ("symlink", False), ("dotdot", False), ("people/.hidden.md", False)])
def test_page_nodes_and_the_narrow_stacks_guard(lib, tmp_path, where, ok):
    """Only read_stack reads the Stacks folder (guard.read still refuses it); a page's own never-read name and anything
    outside the folder are refused. A recalled page becomes a `page` node whose links are the mind's soft, decaying
    edges."""
    lib, kdb = lib
    root = lucy_stacks.folder()
    page("people", "ana", "Ana tends the garden shed")
    target = {"outside.md": tmp_path/"outside.md", "symlink": root/"people"/"link.md",
              "dotdot": root/"people"/".."/".."/"outside.md"}.get(where, root/where)
    if where == "symlink":
        (tmp_path/"outside.md").write_text("garden shed")
        target.symlink_to(tmp_path/"outside.md")
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("garden shed")
    with pytest.raises(lucy_guard.Refused):
        lucy_guard.read(root/"people"/"ana.md")
    if not ok:
        with pytest.raises(lucy_guard.Refused):
            lucy_guard.read_stack(target)
        index(lib, kdb, "stacks")   # the indexer never takes it either
        assert [r[0] for r in kdb.execute("SELECT id FROM docs WHERE source='stacks'")] == ["stack:people/ana.md"]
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
