"""Plan 42 T10: Lucy Control's section 9, Stacks, and Running's Initiative rows, and lucytop.py --stacks/--initiative.
Every write there is the owner's through a door (control in Control, cli at the command line); revert, archive and a
level change ask ⚠ first; rows are owner-only (a voice never confirms there). Real git on a scratch Stacks folder, a
scratch store; no tmux, no editor (a fake run), no provider."""
import io
import json

import pytest

import lucytop.cli as cli
import lucytop.core.keys as lucy_keys
import lucytop.knowledge.stackgit as stackgit
import lucytop.knowledge.stacks as stacks
import lucytop.knowledge.stacktidy as tidy
import lucytop.lucy.mcp as mcp
import lucytop.plane.initiative as initiative
import lucytop.plane.store as lucy_store
import lucytop.ui.leafpane as leafpane
import lucytop.ui.sources as sources
from lucytop.ui.sections import running
from lucytop.ui.sections import stacks as section
from tests.ui.test_sections_a import loaded

pytestmark = pytest.mark.real_tools("git")
BODY = "The beta plan.\n\nWe ship after the soak.\n"
FIXED = "The beta plan.\n\n```fixed\nThe owner decides the ship date.\n```\n"


@pytest.fixture
def folder(tmp_path, settings):
    settings(**{"stacks.folder": str(tmp_path/"stacks"), "initiative.levels.lucy": 2, "initiative.levels.luke": 2})
    lucy_store.open_db().close()
    stacks.write("projects/beta.md", BODY, {"title": "Beta"}, author="owner", why="seed", door="cli")
    stacks.write("ideas/other.md", "See [[stack:%s]].\n" % stacks.read("projects/beta.md").meta["id"], {}, author="lucy",
                 why="seed")
    return tmp_path/"stacks"


def counts():
    with lucy_store.connect() as db:
        return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("journal", "events", "versions")}


def events(topic):
    with lucy_store.connect() as db:
        return [(r[0], json.loads(r[1])) for r in db.execute("SELECT source, payload FROM events WHERE topic=?", (topic,))]


def press(s, key, row, value=None):
    """The console's path: the verb from the key table; ⚠ first when it asks (n cancels, nothing runs), then y."""
    verb = lucy_keys.lookup("control", key)
    if value is not None:   # a typed value (= or S): the section's act, a Confirm when it asks
        got = s.act(verb, row, value)
        if not isinstance(got, lucy_keys.Confirm):
            return None, got.result()
        assert not lucy_keys.answer(got, "n")
        box = []
        assert lucy_keys.answer(lucy_keys.Confirm(got.text, lambda: box.append(got.action().result())), "y")
        return got.text, box[0]
    asks = verb in lucy_keys.DESTRUCTIVE or s.needs_confirm(verb, row)
    if not asks:
        return None, s.act(verb, row).result()
    question = s.question(verb, row)
    assert not question.startswith("⊘"), question
    assert not lucy_keys.answer(lucy_keys.Confirm(question, lambda: s.act(verb, row)), "n")
    box = []
    assert lucy_keys.answer(lucy_keys.Confirm(question, lambda: box.append(s.act(verb, row).result())), "y")
    return question, box[0]


@pytest.mark.parametrize("case", ["revert", "cohere revert", "archive", "make set", "edit", "unasked", "level", "level off",
                                  "local change", "leaf local", "leaf in place"])
def test_stacks_section_rows_and_confirm(folder, case, monkeypatch, request):
    if case in ("local change", "leaf local", "leaf in place"):
        request.getfixturevalue("people_kept_local")   # the owner left people/ out of stacks.cloud_kinds
    if case in ("level", "level off"):
        s = running.Running()
        s.data = {"initiative": running.initiative_data()}
        row = "initiative:lucy"
        assert s.owner_only(row) and row in [k for k, _ in running.initiative_blocks(s.data["initiative"], 120)]
        before = counts()
        if case == "level":
            question, said = press(s, "=", row, "3")
        else:
            question, said = press(s, "o", row)
        assert question
        assert initiative.level("lucy") == (3 if case == "level" else 0)
        with lucy_store.connect() as db:
            body = json.loads(db.execute("SELECT body FROM versions WHERE kind='initiative-level:lucy' AND active=1").fetchone()[0])
        assert body["by"] == "control" and counts()["versions"] == before["versions"]+1
        return

    s = section.Stacks()
    data = loaded(s)
    rows = s.rows(data)
    assert {section.FOLDER, section.CHANGES, "page:projects/beta.md", "kind:projects"} <= set(rows)
    assert all(s.owner_only(r) for r in rows)
    assert all(v in lucy_keys.VOICE_REFUSED | lucy_keys.DESTRUCTIVE | {"open", "find"} for v in s.verbs)
    if case == "revert":
        stacks.write("projects/beta.md", "Lucy's rewrite.\n", {}, author="lucy", why="rewrite")
        loaded(s)
        row = next(r for r in s.rows(s.data) if r.startswith(section.CHANGE) and "projects/beta.md" in r)
        _, diff = press(s, "Enter", row)
        shown = diff.read_text()
        assert "+Lucy's rewrite." in shown.splitlines() and not stacks.fenced(shown)
        question, said = press(s, "r", row)
        assert stacks.read("projects/beta.md").body == BODY and stackgit.log("projects/beta.md", 1)[0].author == "owner"
        assert events("stack.revert")[-1][0] == "owner"
    elif case == "cohere revert":
        page = stacks.read("ideas/other.md")
        with lucy_store.connect() as db:
            tidy.write(db, "ideas/other.md", page.body+"\nMore.\n", {}, "cohere", base=page.sha)
        loaded(s)
        row = next(r for r in s.rows(s.data) if r.startswith(section.CHANGE) and "ideas/other.md" in r)
        question, said = press(s, "r", row)
        assert stacks.read("ideas/other.md").body == page.body and stackgit.log("ideas/other.md", 1)[0].author == "owner"
    elif case == "archive":
        question, said = press(s, "F", "page:projects/beta.md")
        assert (folder/"archive/projects/beta.md").exists() and not (folder/"projects/beta.md").exists()
        assert events("stack.archive")[-1][1]["to"] == "archive/projects/beta"
    elif case == "make set":
        assert s.initial("make_set", "page:projects/beta.md") == "" and s.initial("make_set", section.CHANGES) is None
        _, said = press(s, "S", "page:projects/beta.md", "Ship list")
        got = stacks.read("sets/ship-list.md")
        assert got.meta["members"] == ["stack:"+stacks.read("projects/beta.md").meta["id"]]
        assert stacks.fixed_hash("members", got.meta["members"][0]) in stacks.fixed_recorded("sets/ship-list.md")
        _, doc = press(s, "Enter", "page:projects/beta.md")
        loaded(s)
        _, doc = press(s, "Enter", "page:projects/beta.md")
        shown = doc.read_text()
        assert "sets/ship-list" in shown.split("## In sets")[1] and "ideas/other" in shown.split("## Referenced by")[1]
    elif case == "edit":
        def editor(argv):
            path = argv[-1]
            text = open(path, encoding="utf-8").read().replace("The beta plan.\n\nWe ship after the soak.", FIXED.strip())
            open(path, "w", encoding="utf-8").write(text)
        (folder/"projects/beta.md").write_text((folder/"projects/beta.md").read_text()+"hand edit\n")
        said = section.edit_page("projects/beta", "control", run=editor, env={"EDITOR": "true"})
        page = stacks.read("projects/beta.md")
        assert "hand edit" in page.body and "```fixed" in page.body
        assert set(stacks.fixed_hashes(page.meta, page.body)) <= stacks.fixed_recorded("projects/beta.md")
        assert [e.author for e in stackgit.log("projects/beta.md", 3)][:2] == ["owner", "owner"]
        assert events("stack.write")[-1][0] == "owner"
    elif case == "unasked":
        page = stacks.read("ideas/other.md")
        with stacks.unasked():
            stacks.write("ideas/other.md", page.body+"An idea.\n", {}, author="lucy", base=page.sha, why="on my own")
        assert stacks.read("ideas/other.md").meta[stacks.AUTONOMOUS] is True
        loaded(s)
        assert next(p for _, pages in s.data["pages"]["kinds"] for p in pages if p["rel"] == "ideas/other.md")["autonomous"]
        page = stacks.read("ideas/other.md")
        stacks.write("ideas/other.md", page.body, {}, author="owner", base=page.sha, why="mine", door="control")
        assert stacks.AUTONOMOUS not in stacks.read("ideas/other.md").meta
    elif case in ("local change", "leaf local", "leaf in place"):   # a kept-local kind never reaches a cloud voice: a change's diff, a scrolled leaf
        stacks.write("people/owner.md", "Private.\n", {}, author="owner", why="seed", door="cli")
        loaded(s)
        row = next(r for r in s.rows(s.data) if r.startswith(section.CHANGE) and "people/owner.md" in r)
        _, doc = press(s, "Enter", row)
        assert stacks.fenced(doc.read_text())
        if case != "local change":
            local = doc.with_name("local.md")
            local.write_text(doc.read_text())
            _, other = press(s, "Enter", "page:projects/beta.md")
            opts, seen = {"@lucy_ctl_leaf": "%9"}, []
            def fake(*args, timeout=None):
                if args[0] == "set-option":
                    seen.append((args[1], other.read_text()))
                    opts.update({args[4]: args[5]}) if args[1] == "-p" else opts.pop(args[4], None)
                elif args[0] == "show-options":
                    return opts.get(args[-1], "")
                elif args[0] == "capture-pane":
                    return "a scrolled leaf: no mark line in view"
                return ""
            leaf = leafpane.Leaf(tmux=fake, which=lambda _: None)
            monkeypatch.setattr(mcp, "tmux", lambda *a: fake(*a))
            if case == "leaf in place":   # leaf --watch reloads a rewritten document without a respawn
                plain = other.read_text()
                leaf.respawn(leafpane.command(other, leaf.which))
                leaf.shown = str(other)
                sources.write_view(other, local.read_text())
                assert seen[-1] == ("-p", plain) and mcp.read_pane("leaf").startswith("Error")   # flagged before it landed
                sources.write_view(other, plain)
                assert mcp.read_pane("leaf") == "a scrolled leaf: no mark line in view"
                other.write_text(local.read_text())   # a writer outside this process: the next show of it re-flags
                leaf.wanted = str(other)
                leaf._show()
                assert mcp.read_pane("leaf").startswith("Error")
                return
            leaf.respawn(leafpane.command(local, leaf.which))
            assert mcp.read_pane("leaf").startswith("Error")
            leaf.respawn(leafpane.command(other, leaf.which))
            assert mcp.read_pane("leaf") == "a scrolled leaf: no mark line in view"
            monkeypatch.setattr(mcp, "tmux", lambda *a: (_ for _ in ()).throw(mcp.TmuxError("gone")) if a[0] == "show-options"
                                and a[-1] == "@lucy_leaf_local" else fake(*a))
            assert mcp.read_pane("leaf").startswith("Error")
    assert all(s.question(v, section.FOLDER).startswith("⊘") for v in ("revert", "forget"))


@pytest.mark.parametrize("words,code,writes", [
    (["--stacks", "status"], 0, False), (["--stacks", "log"], 0, False), (["--stacks", "log", "projects/beta"], 0, False),
    (["--initiative", "status"], 0, False), (["--initiative", "set", "luke", "1"], 0, True),
    (["--initiative", "set", "luke", "9"], 2, False), (["--stacks", "revert", "projects/beta", "LAST"], 0, True),
    (["--stacks", "frob"], 2, False)])
def test_stacks_and_initiative_cli_contract(folder, words, code, writes):
    stacks.write("projects/beta.md", "Changed.\n", {}, author="lucy", why="change")
    last = stackgit.log("projects/beta.md", 5)[0].sha   # revert REV undoes change REV (Control's r)
    words = [last if w == "LAST" else w for w in words]
    before, heads, level = counts(), stackgit.log(None, 1), initiative.level("luke")
    out = io.StringIO()
    got = cli.stacks_cli(words[1:], out=out) if words[0] == "--stacks" else cli.initiative_cli(words[1:], out=out)
    assert got == code and out.getvalue().strip()
    if not writes:
        assert counts() == before and stackgit.log(None, 1) == heads and initiative.level("luke") == level
        return
    with lucy_store.connect() as db:
        rows = [json.loads(r[0]) for r in db.execute("SELECT refs FROM journal WHERE id>?", (before["journal"],))]
    if words[0] == "--initiative":
        assert initiative.level("luke") == 1 and any(r.get("by") == "cli" for r in rows)
    else:
        assert stacks.read("projects/beta.md").body == BODY and stackgit.log("projects/beta.md", 1)[0].author == "owner"
        assert any(r.get("door") == "cli" for r in rows)
