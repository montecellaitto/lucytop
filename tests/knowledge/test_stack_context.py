"""Plan 42 T6 under doc 51 mechanism 9: Stacks pages in every voice turn's wake packet. The librarian's answer to a
turn's context request carries the fenced "Nearest in meaning" section (at most context.packet.k items, each its text
within context.packet.item_bytes, a page with its kind, path and author), chosen in the same request by its own fused
search; a failed search is one line saying finding by meaning is down. The end-to-end binding test: a sentinel body in people/ reaches no cloud-bound
surface (stack_read, stack_search, MCP recall, the turn hook's context, the Lazy recipe). Scratch HOME, a scratch Stacks
folder with real git, the librarian's socket in this process (keyword-only); no model, no network."""
import io
import json

import pytest

import lucytop.knowledge.indexers as lucy_indexers
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.mind.wake as lucy_wake
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.llm.recipes as recipes
import lucytop.lucy.mcp as lucy_mcp
import lucytop.lucy.panes as lucy_panes
import lucytop.plane.store as store

pytestmark = pytest.mark.real_tools("git")
SENTINEL = "zqsentinel-sister-lives-in-quito"
OPEN = "zqopen-beta-runs-on-the-shed"


@pytest.fixture
def stacks(tmp_path, settings, monkeypatch):
    """Owner pages in people/ (the sentinel body) and projects/, a Luke page in ideas/, indexed into the library."""
    settings(**{"stacks.folder": str(tmp_path/"stacks")})
    monkeypatch.setenv("LUCY_PANE", "C")
    for kind, slug, body, author in (("people", "sis", f"zqgarden family. {SENTINEL}", "owner"),
                                     ("projects", "beta", f"zqgarden plan. {OPEN} " + "word "*400, "owner"),
                                     ("ideas", "shed", "zqgarden shed idea " + "more "*400, "luke")):
        lucy_stacks.write(lucy_stacks.page_path(kind, slug), body, {"title": f"zq{slug} page"}, author=author, why="test")
    db = lucy_library.connect()
    try:
        lucy_indexers.run("stacks", db, None, None)
    finally:
        db.close()


@pytest.fixture
def librarian(stacks):
    """The librarian's recall socket in this process, answering context and recall requests (keyword-only)."""
    lib = lucy_librarian.Librarian(store.local_host(), embedder=None)
    server = lucy_recall.Server(lib.answer)
    assert server.start(), server.error
    yield lib
    server.stop()


def _hook(pane, prompt):
    out = io.StringIO()
    payload = {"hook_event_name": "UserPromptSubmit", "session_id": "s", "prompt": prompt}
    assert lucy_panes.journal_hook(pane, io.BytesIO(json.dumps(payload).encode()), out) == 0
    return json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]


def _section(context):
    """The Nearest in meaning section: its header and its quoted lines."""
    lines = context.splitlines()
    at = next((i for i, l in enumerate(lines) if l.startswith("Nearest in meaning")), None)
    if at is None:
        return None, []
    body = []
    for line in lines[at+1:]:
        if not line.startswith("> "):
            break
        body.append(line[2:])
    return lines[at], body


@pytest.mark.parametrize("case", ["recalled", "bounds", "no_librarian", "search_fails"])
def test_turn_packet_carries_pages_fenced_within_wait(case, stacks, settings, monkeypatch):
    """Within knowledge.hook_wait the hook's wake packet carries the fenced nearest items: pages by kind, path and
    author, quoted; a people/ page like any other (owner, Dec 14: the voices learn preferences there); at most k items,
    each within item_bytes; the items that went in wake their nodes (on_recall). No librarian: the hook's own packet, saying so; a
    failed search: one line, finding by meaning is down."""
    if case == "no_librarian":
        assert lucy_wake.DOWN in _hook("C", "zqgarden")   # degraded, said so, never blank
        return
    lib = lucy_librarian.Librarian(store.local_host(), embedder=None)
    woke = []
    lib.on_recall = lambda agent, hits: woke.append((agent, [h["id"] for h in hits]))
    if case == "search_fails":
        monkeypatch.setattr(lib, "packet_search", lambda q, k, voice: (_ for _ in ()).throw(TimeoutError("late")))
    if case == "bounds":
        settings(**{"context.packet.k": 2, "context.packet.item_bytes": 120})
    server = lucy_recall.Server(lib.answer)
    assert server.start(), server.error
    try:
        context = _hook("C", "zqgarden")
    finally:
        server.stop()
    assert context != lucy_monologue.NOTICE
    header, body = _section(context)
    assert header is not None and header.endswith(lucy_monologue.FENCE), context
    if case == "search_fails":
        assert body == [lucy_wake.DOWN] and not woke and SENTINEL not in context
        return
    pages = [l for l in body if " page " in l and " · " in l]
    k, most = (2, 120) if case == "bounds" else (5, 700)
    assert 0 < len(pages) <= k
    heads = [l for l in body if l not in pages and l != lucy_wake.DOWN]
    assert all(len(h.encode()) <= most for h in heads)
    if case == "recalled":
        assert len(pages) == 3 and any("people/sis.md" in l and "written by the owner" in l for l in pages)
        assert SENTINEL in "\n".join(body) and OPEN in context and any("ideas/shed.md" in l for l in pages)
        assert lucy_wake.DOWN in body   # keyword-only librarian: not found means not sure
        assert woke and woke[0][0] == "lucy"
        assert set(woke[0][1]) == {"stack:projects/beta.md", "stack:ideas/shed.md", "stack:people/sis.md"}


SURFACES = ["stack_read", "stack_search", "recall", "turn_hook", "lazy_recipe"]


@pytest.mark.parametrize("surface", SURFACES)
def test_cloud_bound_surfaces_never_carry_excluded_kinds(surface, people_kept_local, librarian):
    """End to end (plan 42's binding test): the sentinel body of a kept-local page (people/ here: the owner left it out
    of stacks.cloud_kinds) never reaches a cloud-bound surface,
    while a projects/ page's body does through the same surface."""
    if surface == "stack_read":
        out = lucy_mcp.stack_read("people/sis")+lucy_mcp.stack_read("projects/beta")
    elif surface == "stack_search":
        out = lucy_mcp.stack_search("zqgarden")
    elif surface == "recall":
        out = lucy_mcp.recall("zqgarden")
    elif surface == "turn_hook":
        out = _hook("C", "zqgarden")
    else:
        out = json.dumps(recipes.assemble("lazy_answer", "zqgarden"), ensure_ascii=False)
    assert OPEN in out, out
    assert SENTINEL not in out and not lucy_stacks.fenced(out)
