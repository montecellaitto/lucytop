"""The cloud boundary (plan 42 T3): a Stacks page whose kind is not in stacks.cloud_kinds (people/ here: the owner left it out), unless
its front matter says cloud: allowed, never reaches a non-loopback route: the gateway refuses fenced text there,
recall drops it unless the caller is local, and the recipes leave it out of a cloud-bound payload. Scratch HOME; fake
claude, fake model server; no network."""
import json
import threading

import pytest

import time

import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.guard as lucy_guard
import lucytop.knowledge.indexers as lucy_indexers
import lucytop.knowledge.indexers.stacks as lucy_index_stacks
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.store as lucy_store
import lucytop.plane.summary as lucy_summary
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.llm.gateway as lucy_llm
import lucytop.llm.recipes as recipes
from lucytop.knowledge.stacks import LOCAL_FENCE, LOCAL_FENCE_ASCII
from lucytop.llm.adapters.http import Ollama, OpenAICompatible
from fake_server import FakeServer

pytestmark = pytest.mark.usefixtures("people_kept_local")
BODY = "the owner's sister lives in Quito"


@pytest.fixture
def fake_server():
    server = FakeServer()
    yield server
    server.close()


@pytest.mark.parametrize("case", ["claude", "codex", "gemini", "remote_http", "loopback_ollama", "local_then_cloud",
                                  "json_escaped", "ascii"])
def test_gateway_refuses_local_only_on_non_loopback(case, fake_server, settings, fake_cli, monkeypatch):
    fenced = f"{LOCAL_FENCE}\n> {BODY}"
    if case == "loopback_ollama":
        monkeypatch.setitem(lucy_llm.ADAPTERS, "ollama", Ollama(fake_server.base))
        assert lucy_llm.local_route("ollama")
        r = lucy_llm.call("lazy_answer", "p", fenced, source="lazy", provider="ollama")
        assert r.ok and r.provider == "ollama" and any(BODY in json.dumps(c) for c in fake_server.chats())
        return
    if case == "local_then_cloud":
        down = FakeServer()
        down.close()   # the local primary is down: the cloud fallback must not get the fenced text
        monkeypatch.setitem(lucy_llm.ADAPTERS, "ollama", Ollama(down.base))
        settings(**{"llm.profiles.lazy_answer.provider": "ollama", "llm.profiles.lazy_answer.fallbacks": ["claude"]})
        assert not lucy_llm.local_profile("lazy_answer")
        r = lucy_llm.call("lazy_answer", "p", fenced, source="lazy")
        assert r.outcome == "refused" and lucy_llm.KEPT_LOCAL in r.error and not fake_cli.stdin_seen()
        assert lucy_llm.call("lazy_answer", "p", BODY, source="lazy").provider == "claude"   # unfenced: the fallback runs
        settings(**{"llm.profiles.lazy_answer.fallbacks": []})
        assert lucy_llm.local_profile("lazy_answer")
        return
    provider = "claude" if case in ("json_escaped", "ascii") else case
    if case == "json_escaped":   # json.dumps defaults write ⟦…⟧ as \u27e6…\u27e7
        fenced = json.dumps({"f": fenced})
        assert LOCAL_FENCE not in fenced
    elif case == "ascii":
        fenced = f"{LOCAL_FENCE_ASCII}\n> {BODY}"
    if case == "remote_http":
        provider = "vllm"
        monkeypatch.setitem(lucy_llm.ADAPTERS, "vllm", OpenAICompatible("http://192.0.2.7:8000/v1", tools=False))
    assert not lucy_llm.local_route(provider)
    prompt, payload = (fenced, "{}") if case == "claude" else ("p", fenced)   # the fence counts in either
    r = lucy_llm.call("lazy_answer", prompt, payload, source="lazy", provider=provider)
    assert r.outcome == "refused" and lucy_llm.KEPT_LOCAL in r.error and not fake_cli.stdin_seen()


def _hit(kind, ref, **extra):
    return {"id": ref, "kind": kind, "ref": ref, "title": ref, "text": f"{ref}: {BODY}", "why": "keywords", "score": 1,
            "at": 0, "hard": False, **extra}


SURFACES = ["facts", "mind", "recall_tool", "brief", "context", "memories", "pane_mind", "pane_thoughts", "pane_bus", "pane_window",
            "window"]   # every voice-facing read (plan 42 T4a)


@pytest.mark.parametrize("source", ["recall", "stacks", *SURFACES])
def test_recipe_drops_excluded_kinds_for_cloud_profile(source, fake_server, settings, monkeypatch):
    """A cloud-bound profile's payload never carries an excluded page, whatever recall returns (a direct hit, a one-hop
    partner, a set member, a stale opt-in, a page indexed under another library kind); a local profile carries it under
    LOCAL_FENCE, and that payload is refused on claude. The route is the payload's own profile, not the recipe name.
    The surfaces: a people/ page holding a statement (and its fixed fact, page node, gist and memory) never reaches a
    voice through facts, mind, recall, brief, the turn's context or the memories recipe; a projects/ one does."""
    if source in SURFACES:
        pages = {"people/owner.md": "zqana lives_in zqquito", "projects/beta.md": "zqbeta runs_on zqshed"}
        for rel, line in pages.items():
            kind, slug = rel[:-3].split("/")
            lucy_stacks.write(lucy_stacks.page_path(kind, slug), f"zq{slug} {line.split()[-1]} zqfamily\n\n```statements\n{line}\n```\n",
                              {"title": f"zq{slug} page"}, author="owner", why="test")
        db = lucy_library.connect()
        try:
            lucy_indexers.run("stacks", db, None, None)
        finally:
            db.close()
        state = lucy_store.open_db()
        mids = []
        for rel, line in pages.items():
            lucy_memory.auto_write(state, f"gist {line}", "small", sources=[f"stack:{rel}"])
            mids.append(lucy_memory.carry(state, {"text": f"noted {line}", "form": "episode",
                                                  "sources": [f"stack:{rel}"]}).split()[-1])
        settings(thought__functional=["lives_in"])
        mind = lucy_mind.Mind(state=state)
        mind.fixed({f"stack:{rel}": [lucy_grammar.render(st) for st in lucy_index_stacks._owner_facts([line], f"stack:{rel}")]
                    for rel, line in pages.items()})
        with mind.db:
            for rel in pages:
                mind.page({"id": f"stack:{rel}", "kind": "stack", "title": f"zq{rel[:-3].split('/')[1]} page", "ref": rel, "text": ""})
            for mid in mids:
                mind._memory(mid, time.time())   # a memory node: its label is the memory's text
        terms = [x for row in mind.db.execute("SELECT src, dst FROM edges WHERE kind='statement'") for x in row]
        assert len(terms) == 4   # each page's fact: its subject and object terms
        with mind.db:   # a collector reading against the people/ fixed truth: one Decision, kept local
            mind.node("zqelsewhere", "entity", "zqelsewhere")
            mind.edge(terms[0] if "zqana" in terms[0] else terms[2], "zqelsewhere", "lives_in", "collector:ports")
        nodes = [*terms, *(f"stack:{rel}" for rel in pages), *(f"memory:{m}" for m in mids)]
        mind.inject("lucy", nodes, 1.0)
        mind.share("lucy", "luke", nodes, "zqshed and friends")
        mind.set_now("lucy", "zqowner page", "stack:people/owner.md", "mind")   # plan 42 x 44: a focus on the kept-local page
        mind.close()
        if source == "facts":
            out = lucy_mcp.facts("{rel: lives_in}")+lucy_mcp.facts("{rel: runs_on}")
        elif source == "mind":
            out = lucy_mcp.mind("lucy")
        elif source == "recall_tool":
            out = lucy_mcp.recall("zqfamily")
        elif source == "brief":
            out = "\n".join(line for f in ("memories", "journal") for line in lucy_summary._source_lines(
                state, lucy_store.local_host(), {"from": f, "max_rows": 50, "since": ""}, time.time())[0])
        elif source == "context":
            out = lucy_monologue.build("lucy", "zqfamily")   # doc 51: the wake packet's nearest items for the cue
        elif source.startswith("pane_"):   # read_pane on the Mind window's panes, rendered off-screen
            out = lucy_mcp.read_pane(source[len("pane_"):], 200)+lucy_mcp.decisions("all")
        elif source == "window":   # the window's documents: views/mind.md and views/thoughts.md
            db = lucy_mind.read_only()
            try:
                out = lucy_mind.graph_view(lucy_mind.Mind(db=db))+lucy_monologue.view_text(state, db)
            finally:
                db.close()
        else:
            monkeypatch.setattr(recipes, "recipe", lambda name: {"budget_bytes": 100000, "sources": [
                {"source": "memories", "field": "f", "max_bytes": 8192, "k": 50}]})
            out = recipes.assemble("lazy_answer", "who is family")["f"]
        state.close()
        assert "zqshed" in out and "zqquito" not in out and "zqowner" not in out, out
        return
    seen = []
    lucy_stacks.write(lucy_stacks.page_path("people", "ana"), "Ana's page", {"title": "Ana", "cloud": "allowed"},
                      author="owner", why="test")
    folder = lucy_stacks.folder()
    hits = [_hit("stack", "people/owner.md"), _hit("stack", "people/ana.md", stack_kind="people", cloud="allowed"),
            _hit("stack", "projects/beta.md"), _hit("memory", "m1"), _hit("stack", "people/sis.md", why="link"),
            _hit("stack", "sets/family.md", meta={"local_only": True}),
            _hit("stack", "people/gone.md", stack_kind="people", cloud="allowed"),   # opted in once; no page now
            _hit("file", f"{folder}/people/raw.md")]
    monkeypatch.setattr(lucy_recall, "recall", lambda *a, **k: seen.append(k.get("local", False)) or hits)
    monkeypatch.setattr(recipes, "recipe", lambda name: {"budget_bytes": 100000, "sources": [
        {"source": source, "field": "f", "max_bytes": 8192}]})
    cloud = recipes.assemble("lazy_answer", "who is family")["f"]
    assert seen == [False] and LOCAL_FENCE not in cloud
    for ref, there in (("people/owner.md", False), ("people/ana.md", True), ("projects/beta.md", True), ("m1", True),
                       ("people/sis.md", False), ("sets/family.md", False), ("people/gone.md", False),
                       (f"{folder}/people/raw.md", False)):
        assert (f"{ref}: {BODY}" in cloud) is there, ref
    monkeypatch.setitem(lucy_llm.ADAPTERS, "ollama", Ollama(fake_server.base))
    settings(**{"llm.profiles.lazy_answer.provider": "ollama", "llm.profiles.lazy_answer.fallbacks": []})
    local = recipes.assemble("lazy_answer", "who is family")["f"]
    assert seen == [False, True] and f"people/owner.md: {BODY}" in local
    task = recipes.assemble("lazy_answer", "who is family", llm_profile="log_summary")["f"]   # a task on claude
    assert seen == [False, True, False] and f"people/owner.md: {BODY}" not in task and not lucy_stacks.fenced(task)
    head, *lines = local.splitlines()
    assert LOCAL_FENCE_ASCII in head and lines[lines.index("> "+lucy_stacks.LOCAL_MARK)+2].endswith(f"people/owner.md: {BODY}")
    for payload in (json.dumps({"f": local}, ensure_ascii=False), json.dumps({"f": local})):
        r = lucy_llm.call("lazy_answer", "p", payload, source="lazy", provider="claude")
        assert r.outcome == "refused" and lucy_llm.KEPT_LOCAL in r.error


ALLOWED = {"cloud": "allowed"}
CASES = [   # (library kind, ref, doc meta, the page's front matter on disk (None: no page), may a cloud model see it)
    ("stack", "people/owner.md", {"stack_kind": "people"}, None, False),
    ("stack", "people/ana.md", {"stack_kind": "people", **ALLOWED}, ALLOWED, True),   # the owner's per-page opt-in
    ("stack", "people/was.md", {"stack_kind": "people", **ALLOWED}, {}, False),       # opt-in removed after indexing
    ("stack", "projects/beta.md", {"stack_kind": "projects"}, None, True),
    ("stack", "people/moved.md", {"stack_kind": "projects"}, None, False),            # index and path disagree: stale
    ("stack", "archive/people/old.md", {}, None, False),       # the kind from the ref, archive included
    ("stack", "stack:0b7c", {}, None, False),                  # a Stacks hit whose kind can't be told: fail closed
    ("file", "{stacks}/people/raw.md", {}, None, False),       # under the Stacks folder, whatever the library kind
    ("manual", "man:secret", {"local_only": True}, None, False),
    ("manual", "man:ls", {}, None, True),
]


@pytest.mark.parametrize("kind,ref,meta,page,cloud", CASES, ids=[c[1] for c in CASES])
def test_recall_local_flag_filters_excluded_kinds(kind, ref, meta, page, cloud, settings, tmp_path):
    """Applied at recall, never at indexing: the doc is in the library either way; recall(local=False), the librarian's
    answer and the keyword fallback drop it when cloud_ok refuses it; local=True keeps it. cloud_ok is the one check
    later producers call per item (a partner, a set member, link text): a local route lets anything through. A hit's
    opt-in is read again from its page. The guard never lets another indexer read the Stacks folder."""
    settings(**{"stacks.folder": str(tmp_path/"Stacks")})
    folder = lucy_stacks.folder()
    assert lucy_guard.never(folder/"people"/"raw.md") == lucy_guard.STACKS and lucy_guard.never(tmp_path/"x.md") is None
    ref = ref.replace("{stacks}", str(folder))
    if page is not None:
        kind_, slug = ref.split("/")
        lucy_stacks.write(lucy_stacks.page_path(kind_, slug[:-3]), "a page", {"title": slug, **page}, author="owner",
                          why="test")
    db = lucy_library.connect()
    try:
        lucy_library.upsert_doc(db, {"id": ref, "ref": ref, "kind": kind, "source": kind, "title": "quito sister",
                                     "meta": meta}, [f"quito sister {BODY}"], model=None)
        assert db.execute("SELECT COUNT(*) FROM chunks WHERE doc=?", (ref,)).fetchone()[0] == 1
    finally:
        db.close()
    found = lambda hits: [h["id"] for h in hits] == [ref]
    for local in (False, True):
        reply = lucy_recall.answer({"query": "quito sister", "local": local}, lucy_library.path(), None, None,
                                   threading.Lock())
        assert found(reply["hits"]) is (cloud or local), (local, reply)
        assert found(lucy_recall.recall("quito sister", local=local)) is (cloud or local), local   # keyword fallback
    hit = _hit(kind, ref, meta=meta)
    assert lucy_stacks.cloud_ok(hit) is cloud and lucy_stacks.cloud_ok(hit, route="claude") is cloud
    assert lucy_stacks.cloud_ok(hit, route=["ollama"]) and lucy_stacks.cloud_ok(hit, route=["ollama", "claude"]) is cloud
