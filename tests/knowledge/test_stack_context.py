"""Plan 42 T6: relevant Stacks pages in every voice turn. The librarian's answer to a turn's context request carries a
fenced "Relevant pages" section (at most stacks.context.k pages, heads within stacks.context.max_bytes, each with its
kind, path and author), chosen in the same request by its own search plus the working set; a people/ page shows its
title only; a failed search is one line. The end-to-end binding test: a sentinel body in people/ reaches no cloud-bound
surface (stack_read, stack_search, MCP recall, the turn hook's context, the Lazy recipe). Scratch HOME, a scratch Stacks
folder with real git, the librarian's socket in this process (keyword-only); no model, no network."""
import io
import json

import pytest

import lucytop.knowledge.indexers as lucy_indexers
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.mind as lucy_mind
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
    """The Relevant pages section: its header and its quoted lines."""
    lines = context.splitlines()
    at = next((i for i, l in enumerate(lines) if l.startswith("Relevant pages")), None)
    if at is None:
        return None, []
    body = []
    for line in lines[at+1:]:
        if not line.startswith("> "):
            break
        body.append(line[2:])
    return lines[at], body


@pytest.mark.parametrize("case", ["recalled", "held", "bounds", "no_librarian", "search_fails"])
def test_turn_context_carries_relevant_pages_fenced_within_wait(case, stacks, settings, monkeypatch):
    """Within knowledge.hook_wait the hook's context carries the fenced section: pages by kind, path and author, quoted;
    a people/ page like any other (owner, Dec 14: the voices learn preferences there); at most k pages with heads within max_bytes; the recalled pages that went in wake
    their page nodes. No librarian: the one notice line; a failed search: one short line."""
    if case == "no_librarian":
        assert _hook("C", "zqgarden") == lucy_monologue.NOTICE
        return
    lib = lucy_librarian.Librarian(store.local_host(), embedder=None)
    woke = []
    lib.on_recall = lambda agent, hits: woke.append((agent, [h["id"] for h in hits]))
    if case == "search_fails":
        monkeypatch.setattr(lib, "page_search", lambda q, k: (_ for _ in ()).throw(TimeoutError("late")))
    if case == "bounds":
        settings(**{"stacks.context.k": 2, "stacks.context.max_bytes": 300})
    if case == "held":   # no prompt match: the page node the voice holds comes in from the working set
        state = store.open_db()
        mind = lucy_mind.Mind(state=state)
        with mind.db:
            for rel in ("projects/beta.md", "people/sis.md"):
                mind.page({"id": f"stack:{rel}", "kind": "stack", "title": "x", "ref": rel, "text": ""})
        mind.inject("lucy", ["stack:projects/beta.md", "stack:people/sis.md"], 1.0)
        mind.close()
        state.close()
    server = lucy_recall.Server(lib.answer)
    assert server.start(), server.error
    try:
        context = _hook("C", "nothing matches this" if case == "held" else "zqgarden")
    finally:
        server.stop()
    assert context != lucy_monologue.NOTICE
    header, body = _section(context)
    assert header is not None and header.endswith(lucy_monologue.FENCE), context
    if case == "search_fails":
        assert body == [lucy_monologue.UNAVAILABLE] and not woke and SENTINEL not in context
        return
    pages = [l for l in body if " page " in l and " · " in l]
    if case == "held":
        assert any("projects/beta.md" in l for l in pages) and any("people/sis.md" in l for l in pages)
        assert not woke   # nothing recalled, nothing woken
        return
    k, most = (2, 300) if case == "bounds" else (3, 4096)
    assert 0 < len(pages) <= k
    heads = [l for l in body if l not in pages]
    assert len("\n".join(heads).encode()) <= most+len(heads)
    titles = [l for l in pages if "zqsis page" in l]
    if case == "recalled":
        assert len(pages) == 3 and titles and any("people/sis.md" in l for l in pages) and SENTINEL in "\n".join(body)
        assert any("ideas/shed.md" in l for l in pages) and any("projects/beta.md" in l for l in pages) and OPEN in context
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
