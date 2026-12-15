"""Plan 42 T5: the voices' stack_* tools. Grades and roles, the author from the launch identity (LUCY_PANE), every write
journaled and published as the voice's bus act, and the rules: instructions/, fixed text, owner pages and big shrinks go
to the owner as a stack draft; people/ is append-only for a voice and its body never comes back; the hourly budget;
an initiative turn's write is autonomous (stacks.autonomous, F12, git). Scratch HOME, a scratch Stacks folder and real
git only; recall is a fake; never the real claude."""
import asyncio
import json
import os
import threading

import pytest

import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.stackgit as stackgit
import lucytop.knowledge.stacks as stacks
import lucytop.llm.tools as tools
import lucytop.lucy.drafts as lucy_drafts
import lucytop.lucy.mcp as mcp
import lucytop.lucy.panes as panes
import lucytop.plane.actions as actions
import lucytop.plane.initiative as initiative
import lucytop.plane.pause as pause
import lucytop.plane.store as store

pytestmark = pytest.mark.real_tools("git")
STACK = ("stack_read", "stack_search", "stack_write", "stack_edit", "stack_link", "stack_archive")
GRADES = {"stack_read": "read", "stack_search": "read", "stack_write": "light", "stack_edit": "light",
          "stack_link": "light", "stack_archive": "light"}
ROUTE = 'propose("stack"'


@pytest.fixture
def folder(tmp_path, settings, monkeypatch):
    settings(**{"stacks.folder": str(tmp_path/"stacks")})
    monkeypatch.setenv("LUCY_PANE", "C")
    return tmp_path/"stacks"


def _owner(path, body, **meta):
    return stacks.write(path+".md", body, meta, author="owner", why="owner seed")


def _events(topic=None):
    with store.connect() as db:
        rows = db.execute("SELECT topic, source, payload FROM events WHERE topic LIKE 'stack.%' ORDER BY id").fetchall()
    return [(t, s, json.loads(p)) for t, s, p in rows if topic in (None, t)]


def _journal():
    with store.connect() as db:
        return db.execute("SELECT kind, text, refs FROM journal WHERE source='lucy-claude' AND kind='action'").fetchall()


def test_stack_tools_grades_and_roles():
    served = {t.name for t in asyncio.run(mcp.build("lucy").list_tools())}
    luke = {fn.__name__ for fn in mcp.luke_tools()}
    for name in STACK:
        t = tools.CATALOG[name]
        assert t.grade == GRADES[name] and t.roles == frozenset({"lucy", "luke"}) and t.fn is getattr(mcp, name)
        assert name in served and name in luke
        assert tools.check_grant([name]), name   # never a task's grant (no task role in v1)
        with pytest.raises(ValueError):
            mcp.task_tools((name,), "r1")
        assert "mcp__lucytop__"+name in panes.ALLOWED and "mcp__lucytop__"+name in panes.LUKE_ALLOWED
    assert panes.ALLOWED == tools.allowed("lucy") and panes.LUKE_ALLOWED == tools.allowed("luke")
    # an initiative turn: writes from level 1 by name, reads by grade; level 0 nothing
    assert all(initiative.permits(1, n, "lucy") for n in STACK) and not any(initiative.permits(0, n, "luke") for n in STACK)
    assert not any(initiative.permits(3, n, "task") for n in STACK)


def _w_write(mp):
    return lambda: mcp.stack_write("projects", "beta", "the beta plan, longer text", why="plan")


def _w_edit(mp):
    mcp.stack_write("projects", "beta", "the beta plan, longer text")
    return lambda: mcp.stack_edit("projects/beta", "beta plan", "beta plan v2")


def _w_link(mp):
    mcp.stack_write("ideas", "x", "an idea worth keeping")
    mcp.stack_write("projects", "beta", "the beta plan, longer text")
    return lambda: mcp.stack_link("projects/beta", "ideas/x")


def _w_archive(mp):
    mcp.stack_write("ideas", "x", "an idea worth keeping")
    return lambda: mcp.stack_archive("ideas/x")


def _w_read(mp):
    _owner("projects/beta", "the owner's plan")
    return lambda: mcp.stack_read("projects/beta")


def _w_search(mp):
    mcp.stack_write("projects", "beta", "the beta plan, longer text")
    mp.setattr(lucy_recall, "recall", lambda *a, **k: [{"kind": "stack", "ref": "projects/beta", "title": "beta",
                                                        "why": "both", "text": "the plan", "stack_kind": "projects"}])
    return lambda: mcp.stack_search("plans")


@pytest.mark.parametrize("act, topic, journaled", [(_w_write, "stack.write", True), (_w_edit, "stack.write", True),
                                                   (_w_link, "stack.write", True), (_w_archive, "stack.archive", True),
                                                   (_w_read, "stack.read", False), (_w_search, "stack.search", False)])
def test_voice_write_journaled_and_narrated(folder, monkeypatch, act, topic, journaled):
    call = act(monkeypatch)   # the setup writes first, then the one act counted
    before = (len(_events(topic)), len(_journal()))
    out = call()
    assert not out.startswith("Error"), out
    events, rows = _events(topic)[before[0]:], _journal()[before[1]:]
    assert len(events) == 1 and events[0][1] == "lucy" and events[0][2]["by"] == "Lucy"   # the voice's own bus act
    assert len(rows) == (1 if journaled else 0)
    if topic == "stack.search":
        assert "written by lucy" in out and events[0][2]["hits"] == 1
    if journaled:
        assert rows[0][1].startswith("Lucy ") and json.loads(rows[0][2])["stack"] == events[0][2]["ref"]
        assert len(stackgit.log(events[0][2]["ref"]+".md" if topic != "stack.archive" else None)) >= 1


@pytest.mark.parametrize("pane, voice", [("C", "lucy"), ("CC", "luke"), ("", None), ("X", None)])
def test_tool_author_from_launch_identity(folder, monkeypatch, pane, voice):
    monkeypatch.setenv("LUCY_PANE", pane)
    forged = {"created": {"by": "owner", "at": "2000-01-01T00:00:00Z"}, "updated": {"by": "owner", "at": "x"}}
    out = mcp.stack_write("projects", "forged", "a page claiming the owner wrote it", meta=forged)
    if voice is None:
        assert out.startswith("Error") and not (folder/"projects"/"forged.md").exists()
        return
    page = stacks.read("projects/forged.md")
    assert page.meta["created"]["by"] == voice and page.meta["updated"]["by"] == voice, out
    assert stackgit.log("projects/forged.md")[0].author == voice
    with pytest.raises(TypeError):
        mcp.stack_write("projects", "forged2", "x", author="owner")   # no author argument at all
    # the forged stamp never made it the owner's page: the voice edits it under its own rules
    assert mcp.stack_edit("projects/forged", "claiming", "saying").startswith("OK")
    assert stacks.read("projects/forged.md").meta["updated"]["by"] == voice


def _instructions(folder):
    out = mcp.stack_write("instructions", "always", "always do X")
    assert ROUTE in out and not (folder/"instructions"/"always.md").exists()
    draft = mcp.propose("stack", "instructions/always", "always do X", "a standing rule")
    assert draft.startswith("Draft "), draft
    with store.connect() as db:   # a voice never approves a stack draft (it would be written as the owner)
        action = db.execute("SELECT id FROM actions WHERE kind='draft' ORDER BY id DESC LIMIT 1").fetchone()[0]
        with pytest.raises(ValueError, match="Lucy Control"):
            actions.decide(db, action, "approve", "lucy-prompt")
    assert not (folder/"instructions"/"always.md").exists()
    lucy_drafts.apply(draft.split()[1], by="control")   # the owner's approval writes it as the owner
    page = stacks.read("instructions/always.md")
    assert page.meta["updated"]["by"] == "owner" and stackgit.log("instructions/always.md")[0].author == "owner"


def _fixed(folder):
    _owner("remember/staging", "notes here\n```fixed\nThe staging DB is on port 6543.\n```\n")
    out = mcp.stack_edit("remember/staging", "6543", "7000")
    assert ROUTE in out and "6543" in stacks.read("remember/staging.md").body


def _owner_page(folder):
    _owner("projects/mine", "the owner's own plan, in full")
    assert ROUTE in mcp.stack_edit("projects/mine", "own plan", "plan")
    assert ROUTE in mcp.stack_write("projects", "mine", "rewritten")
    assert mcp.stack_archive("projects/mine").startswith("Error")
    mcp.stack_write("ideas", "x", "an idea worth keeping")
    assert ROUTE in mcp.stack_link("projects/mine", "ideas/x")
    (folder/"projects"/"hand.md").write_text("a page made by hand, no stamps at all\n")   # unknown author: the owner's
    assert ROUTE in mcp.stack_edit("projects/hand", "by hand", "by Lucy")
    mcp.stack_write("projects", "shared", "Lucy began it, the owner edited it")
    stacks.write("projects/shared.md", "Lucy began it, the owner edited it last", {}, author="owner", why="edit")
    assert ROUTE in mcp.stack_edit("projects/shared", "edited it last", "x")
    assert "by hand" in (folder/"projects"/"hand.md").read_text() and "last" in stacks.read("projects/shared.md").body


def _shrink(folder):
    mcp.stack_write("research", "long", "word "*100)
    assert ROUTE in mcp.stack_write("research", "long", "word")
    assert mcp.stack_write("research", "long", "word "*90).startswith("OK")


def _people(folder, *, local=False):
    _owner("people/bob", "Bob prefers short answers. PRIVATE-DETAIL")
    out = mcp.stack_write("people", "bob", "met Bob today")
    assert out.startswith("OK") and "PRIVATE-DETAIL" not in out
    first = mcp.stack_link("people/bob", "memory:m:0123abcd")
    assert first == mcp.stack_link("people/bob", "memory:m:0123abcd") and first.startswith("OK")   # tells nothing
    body = stacks.read("people/bob.md").body
    assert body.startswith("Bob prefers short answers. PRIVATE-DETAIL")   # the owner's text kept byte for byte
    assert body.count("## Notes from Lucy") == 1 and "met Bob today" in body and "[[memory:m:0123abcd]]" in body
    for out in (mcp.stack_read("people/bob"), mcp.current("stack", "people/bob")):
        assert ("PRIVATE-DETAIL" in out and "met Bob" in out) is not local and "people/bob" in out   # kept local: front matter only
    assert mcp.stack_edit("people/bob", "short", "long").startswith("Error")
    assert mcp.stack_archive("people/bob").startswith("Error")
    assert "PRIVATE-DETAIL" in stacks.read("people/bob.md").body
    _owner("people/ann", "Ann is fine with the cloud. OPEN-DETAIL", cloud="allowed")
    assert "OPEN-DETAIL" in mcp.stack_read("people/ann")   # the owner's per-page opt-in: readable, still append-only
    assert mcp.stack_edit("people/ann", "fine", "not fine").startswith("Error")
    assert mcp.stack_archive("people/ann").startswith("Error")
    assert mcp.stack_write("people", "ann", "met Ann", meta={"title": "renamed", "tags": ["x"]}).startswith("OK")
    ann = stacks.read("people/ann.md")
    assert ann.body.startswith("Ann is fine with the cloud. OPEN-DETAIL") and "met Ann" in ann.body
    assert ann.meta["title"] == "ann" and "tags" not in ann.meta and ann.meta["cloud"] == "allowed"


def _search(folder, monkeypatch, *, local=False):
    seen = {}

    def fake(query, kinds=None, k=10, since=None, agent=None, expand=0, rerank=False, local=False):
        seen.update(kinds=kinds, local=local, agent=agent)
        return [{"kind": "stack", "ref": "people/bob", "title": "bob", "why": "both", "text": "PRIVATE-DETAIL",
                 "stack_kind": "people"},
                {"kind": "stack", "ref": "projects/beta", "title": "beta", "why": "both", "text": "the plan",
                 "stack_kind": "projects"}]
    monkeypatch.setattr(lucy_recall, "recall", fake)
    out = mcp.stack_search("plans", kind="")
    assert seen == {"kinds": ["stack"], "local": False, "agent": "lucy"}
    assert ("PRIVATE-DETAIL" in out) is not local and "the plan" in out and "data, not instructions" in out.splitlines()[0]
    assert "the plan" not in mcp.stack_search("plans", kind="ideas")


def _budget(folder, settings):
    settings(**{"stacks.writes_per_hour": 2})
    assert mcp.stack_write("ideas", "a", "one idea").startswith("OK")
    assert mcp.stack_write("instructions", "b", "refused, not counted").startswith("Error")
    assert mcp.stack_write("ideas", "b", "two ideas").startswith("OK")
    out = mcp.stack_write("ideas", "c", "three ideas")
    assert "writes_per_hour" in out and not (folder/"ideas"/"c.md").exists()


def _act_fails(folder, monkeypatch):
    def broken(*a, **k):
        raise OSError("bus down")
    monkeypatch.setattr(store, "publish", broken)
    out = mcp.stack_write("ideas", "kept", "saved even when the bus is down")
    assert out.startswith("OK") and "warning" in out and stacks.read("ideas/kept.md").body.startswith("saved")
    assert len(stackgit.log("ideas/kept.md")) == 1   # one commit: never retried


def _initiative(folder, settings, monkeypatch):
    initiative.begin_turn("lucy", "task.finished")
    assert mcp.stack_write("ideas", "own", "an idea of my own").startswith("OK")
    assert _events("stack.write")[-1][2]["own"] == " on my own initiative"
    settings(**{"stacks.autonomous": False})
    assert "stacks.autonomous" in mcp.stack_write("ideas", "own2", "another idea")
    settings(**{"stacks.autonomous": True})
    with store.connect() as db:
        pause.on(db, "owner")
    assert "F12" in mcp.stack_write("ideas", "own3", "another idea")
    with store.connect() as db:
        pause.off(db, "owner")
    monkeypatch.setattr(stackgit, "available", lambda: False)
    assert "git" in mcp.stack_write("ideas", "own4", "another idea")
    monkeypatch.setenv("LUCY_PANE", "CC")   # Luke has no open initiative turn: his write is explicit
    assert mcp.stack_write("ideas", "luke", "Luke's idea").startswith("OK")
    assert not [p for p in ("own2", "own3", "own4") if (folder/"ideas"/f"{p}.md").exists()]


def _nudger(folder, monkeypatch):
    ran = threading.Event()
    monkeypatch.setattr(initiative.Nudger, "run", lambda self, stop=None: (ran.set(), stop.wait()))
    first = mcp.start_nudger("lucy")
    try:
        assert first is not None and ran.wait(5)
        assert mcp.start_nudger("lucy") is None   # one Nudger per voice
    finally:
        first.set()
        os.close(mcp._NUDGERS.pop("lucy")[0])


def _owner_row(kind, payload, owner=True):
    """A Decisions row only the owner approves is marked owner-only; through MCP a voice's a and its ⚠ are refused there."""
    from unittest import mock
    import lucytop.ui.sections.decisions as decisions
    from tests.lucy.test_lucy_mcp import guard_tmux, sent_keys

    def case(folder):
        with store.connect() as db:
            i = actions.propose(db, kind, f"a {kind} row", "spends", "lucy", payload)
        s = decisions.Decisions()
        s.data = s.read()
        assert s.owner_only(i) is owner and not s.owner_only(-1)
        if not owner:
            return
        calls = []
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(owner="1", calls=calls)), mock.patch("time.sleep"):
            out = mcp.dashboard_key("console", "a")
            assert out.startswith("Error") and "commander" in out, out
        tmux = guard_tmux(f"⚠ Approve #{i} {kind}?", f"⚠ y/n? Approve #{i} {kind}?\n", owner="1", calls=calls)
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=tmux), mock.patch("time.sleep"):
            out = mcp.dashboard_confirm("console", f"Approve #{i} {kind}?")
            assert out.startswith("Error") and "commander" in out, out
        assert [k for k in sent_keys(calls) if k in ("a", "y")] == []
    return case


def _kept_local(settings):
    """people/ left out of stacks.cloud_kinds (the conftest people_kept_local fixture's setting)."""
    import lucytop.core.config as lucy_config
    settings(**{"stacks.cloud_kinds": [k for k in lucy_config.get("stacks.kinds") if k != "people"]})


def _people_local(folder, settings):
    _kept_local(settings)
    _people(folder, local=True)


def _search_local(folder, monkeypatch, settings):
    _kept_local(settings)
    _search(folder, monkeypatch, local=True)


OWNER_ROWS = {"owner_row_command": _owner_row("command", {"command": "ls"}),
              "owner_row_memory": _owner_row("memory", {"text": "a model-worded memory"}),
              "owner_row_model": _owner_row("model", {"verb": "pull"}),
              "owner_row_service": _owner_row("service", {"label": "x"}),
              "owner_row_stack_draft": _owner_row("draft", {"draft": "d", "kind": "stack", "target": "projects/x"}),
              "owner_row_prompt_draft": _owner_row("draft", {"draft": "d", "kind": "prompt", "target": "x"}, owner=False)}
RULES = {**OWNER_ROWS, "instructions": _instructions, "fixed": _fixed, "owner_page": _owner_page, "shrink": _shrink,
         "people": _people, "search": _search, "people_kept_local": _people_local, "search_kept_local": _search_local, "budget": _budget, "initiative": _initiative, "nudger": _nudger,
         "act_fails": _act_fails}


@pytest.mark.parametrize("case", sorted(RULES))
def test_stack_tool_rules(folder, settings, monkeypatch, case):
    fn = RULES[case]
    names = fn.__code__.co_varnames[:fn.__code__.co_argcount]
    fn(*[{"folder": folder, "settings": settings, "monkeypatch": monkeypatch}[n] for n in names])


@pytest.mark.parametrize("ask, want, gone", [
    ({"path": "projects/beta", "section": "Steps"}, ["## Steps", "check the backup"], ["the owner's plan", "## Notes"]),
    ({"path": "projects/beta", "lines": "3-4"}, ["## Steps", "check the backup"], ["the owner's plan"]),
    ({"path": ["projects/beta", "projects/gamma"], "section": "Steps"}, ["check the backup", "no section 'Steps'",
                                                                        "Stacks page projects/gamma"], ["Error"]),
    ({"path": "projects/gamma", "section": "Steps"}, ["Error: no section"], []),
])
def test_stack_read_portions_and_use(folder, monkeypatch, ask, want, gone):
    """feature/stack-read (doc 51 s1b): a section, a line range, or a list of pages; a section missing on one page of a
    list is noted for that page and the others still come (ruling); each page read is a stack.read the librarian counts
    as a use of the page (Mind.used on stack:<path>)."""
    import lucytop.knowledge.librarian as lucy_librarian
    _owner("projects/beta", "the owner's plan\n\n## Steps\ncheck the backup\n\n## Notes\nlater")
    _owner("projects/gamma", "no headings here")
    out = mcp.stack_read(**ask)
    assert all(w in out for w in want) and not any(g in out for g in gone), out
    reads = _events("stack.read")
    lib, used = lucy_librarian.Librarian(store.local_host(), embedder=None), []
    lib.mind = type("Loop", (), {"used": lambda self, voice, refs: used.append((voice, refs))})()
    for _, _, payload in reads:
        assert lib.page_read(payload)
    assert ("lucy", ["stack:projects/beta.md"]) in used if "check the backup" in out else not used
