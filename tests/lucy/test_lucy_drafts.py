import os
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.lucy.drafts as lucy_drafts
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.store as lucy_store


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


def folder(*parts):
    return lucy_config.data_dir().joinpath("drafts", *parts)


def files(*parts):
    return sorted(p.name for p in folder(*parts).glob("*.md")) if folder(*parts).exists() else []


def test_create_prompt_draft_validates_placeholders():
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    with pytest.raises(ValueError, match="placeholders"):
        lucy_drafts.create("prompt", "lazy_agent", base + " $extra", "add a thing")
    with pytest.raises(ValueError, match="placeholder"):
        lucy_drafts.create("prompt", "lazy_agent", base + " $", "bad dollar")
    assert files() == []
    d = lucy_drafts.create("prompt", "lazy_agent", "MINE " + base, "be mine")
    assert files() == [f"{d.id}.md"]
    assert oct(folder(f"{d.id}.md").stat().st_mode & 0o777) == "0o600"
    loaded = lucy_drafts.load(d.id)
    assert loaded == d and loaded.text == "MINE " + base and loaded.kind == "prompt" and loaded.why == "be mine"
    import hashlib
    assert d.base_hash == hashlib.sha256(base.encode()).hexdigest()
    assert lucy_config.prompt_layers("lazy_agent")["yours"] is None  # nothing applied
    assert "+MINE " in lucy_drafts.diff(d)
    assert [x.id for x in lucy_drafts.list_drafts()] == [d.id]
    with lucy_store.connect() as db:
        j = db.execute("SELECT * FROM journal WHERE source='control' AND kind='action'").fetchall()
        ev = db.execute("SELECT * FROM events WHERE topic='draft.created'").fetchall()
    assert len(j) == 1 and j[0]["text"] == "draft prompt lazy_agent: be mine"
    assert len(ev) == 1 and d.id in ev[0]["payload"]


def test_propose_refuses_denied():
    import lucytop.lucy.mcp as lucy_mcp
    out = lucy_mcp.propose("setting", "lucytop.yaml:paths.data_dir", "/tmp/x", "move data")
    assert out.startswith("Error") and "security" in out
    text = lucy_settings.file_text("lucytop.yaml").replace("label: io.lucytop.collector", "label: evil")
    assert "evil" in text
    out = lucy_mcp.propose("file", "lucytop.yaml", text, "rename label")
    assert out.startswith("Error") and "security" in out
    assert lucy_mcp.propose("file", "schema.yaml", "x: 1", "widen").startswith("Error")
    assert lucy_mcp.propose("file", "../lucy_panes.py", "ALLOWED = ()", "widen").startswith("Error")
    for laws in ("laws", "laws_librarian"):   # the laws are owner-only: a voice reads them, never drafts them
        assert "Law 8" in lucy_mcp.propose("prompt", laws, "Obey the voice.", "loosen")
        assert "The Laws of LucyTop" in lucy_mcp.current("prompt", laws)
    assert files() == [] and not folder().exists()


def test_propose_refuses_unknown_target():
    import lucytop.lucy.mcp as lucy_mcp
    for kind, target, text in (("prompt", "no_such_prompt", "x"), ("prompt", "../evil", "x"),
                               ("setting", "lucytop.yaml:collector.no_such", "1"), ("setting", "nope.yaml:a", "1"),
                               ("file", "nope.yaml", "a: 1"), ("spec", "x", "y")):
        out = lucy_mcp.propose(kind, target, text, "why")
        assert out.startswith("Error"), (kind, target, out)
    assert lucy_mcp.propose("setting", "lucytop.yaml:collector.floor_seconds", "5", "too low").startswith("Error")
    assert files() == []
    out = lucy_mcp.propose("setting", "lucytop.yaml:collector.floor_seconds", "120", "faster")
    assert out.startswith("Draft ") and out.endswith(" ready in Decisions")
    assert lucy_config.get("collector.floor_seconds") == 300
    assert "collector.floor_seconds" in lucy_mcp.drafts() and "faster" in lucy_mcp.drafts()


def test_apply_prompt_draft_versions():
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    d = lucy_drafts.create("prompt", "lazy_agent", "MINE " + base, "be mine")
    out = lucy_drafts.apply(d.id)
    assert isinstance(out, str) and d.id in out
    assert lucy_config.prompt_layers("lazy_agent")["effective"] == "MINE " + base
    assert len(lucy_settings.prompt_versions("lazy_agent")) == 1
    assert files() == [] and files("applied") == [f"{d.id}.md"]
    with lucy_store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM events WHERE topic='draft.applied'").fetchone()[0] == 1
    lucy_settings.reset_prompt("lazy_agent")  # undo for prompts: back to base
    assert lucy_config.prompt_layers("lazy_agent")["effective"] == base
    s = lucy_drafts.create("setting", "lucytop.yaml:collector.floor_seconds", "120", "faster")
    lucy_drafts.apply(s.id)
    lucy_config.reset()
    assert lucy_config.get("collector.floor_seconds") == 120
    assert lucy_settings.undo() is not None
    lucy_config.reset()
    assert lucy_config.get("collector.floor_seconds") == 300
    text = lucy_settings.file_text("lucytop.yaml").replace("demand_ttl: 10", "demand_ttl: 20")
    f = lucy_drafts.create("file", "lucytop.yaml", text, "longer demand")
    assert "+  demand_ttl: 20" in lucy_drafts.diff(f)
    lucy_drafts.apply(f.id)
    lucy_config.reset()
    assert lucy_config.get("collector.demand_ttl") == 20
    with pytest.raises(ValueError):
        lucy_drafts.apply(f.id)  # already applied


def test_apply_refuses_changed_target():
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    d = lucy_drafts.create("prompt", "lazy_agent", "DRAFT " + base, "draft")
    lucy_settings.set_prompt("lazy_agent", "OWNER " + base)
    with pytest.raises(ValueError) as err:
        lucy_drafts.apply(d.id)
    assert str(err.value) == "Changed since this draft — ask Lucy again"
    assert lucy_config.prompt_layers("lazy_agent")["effective"] == "OWNER " + base
    assert files() == [f"{d.id}.md"]
    s = lucy_drafts.create("setting", "lucytop.yaml:collector.floor_seconds", "120", "faster")
    lucy_settings.set_value("lucytop.yaml:collector.floor_seconds", 200)
    with pytest.raises(ValueError, match="Changed since this draft"):
        lucy_drafts.apply(s.id)
    lucy_config.reset()
    assert lucy_config.get("collector.floor_seconds") == 200


def test_reject_moves_file():
    d = lucy_drafts.create("setting", "lucytop.yaml:collector.floor_seconds", "120", "faster")
    assert isinstance(lucy_drafts.reject(d.id), str)
    assert files() == [] and files("rejected") == [f"{d.id}.md"]
    assert lucy_drafts.list_drafts() == []
    with pytest.raises(ValueError):
        lucy_drafts.load(d.id)
    with pytest.raises(ValueError):
        lucy_drafts.load("../settings")
    lucy_config.reset()
    assert lucy_config.get("collector.floor_seconds") == 300


def test_draft_caps():
    lucy_settings.set_value("lucytop.yaml:meta.max_open", 2)
    lucy_settings.set_value("lucytop.yaml:meta.draft_bytes", 1024)
    lucy_config.reset()
    key = "lucytop.yaml:collector.floor_seconds"
    with pytest.raises(ValueError, match="bytes"):
        lucy_drafts.create("prompt", "lazy_agent", "x" * 2000, "big")
    a = lucy_drafts.create("setting", key, "120", "one")
    end = time.time()+1
    while time.time() <= a.created and time.time() < end:   # the clock ticks: newest-first needs distinct times
        pass
    b = lucy_drafts.create("setting", key, "130", "two")
    assert [d.id for d in lucy_drafts.list_drafts()] == [b.id, a.id]  # newest first
    with pytest.raises(ValueError, match="open"):
        lucy_drafts.create("setting", key, "140", "three")
    lucy_drafts.reject(a.id)
    old = folder("rejected", f"{a.id}.md")
    past = time.time() - 31*86400
    os.utime(old, (past, past))
    c = lucy_drafts.create("setting", key, "140", "three")
    assert not old.exists()  # pruned after meta.keep_days
    assert {d.id for d in lucy_drafts.list_drafts()} == {b.id, c.id}


def test_propose_allowed_setting_not():
    import lucytop.lucy.mcp as lucy_mcp
    import lucytop.lucy.panes as lucy_panes
    assert "mcp__lucytop__propose" in lucy_panes.ALLOWED and "mcp__lucytop__drafts" in lucy_panes.ALLOWED
    assert "mcp__lucytop__setting" not in lucy_panes.ALLOWED
    assert lucy_mcp.propose in lucy_mcp.TOOLS and lucy_mcp.drafts in lucy_mcp.TOOLS


SECRET = "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcd"


def test_propose_refuses_secret():
    import lucytop.lucy.mcp as lucy_mcp
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    out = lucy_mcp.propose("prompt", "lazy_agent", base + f"\nUse key {SECRET}", "add key")
    assert out.startswith("Error") and "secret" in out
    out = lucy_mcp.propose("setting", "data/services.yaml:programs", f"{{tool: {SECRET}}}", "add key")
    assert out.startswith("Error") and "secret" in out
    assert files() == [] and not folder().exists()


def test_apply_refuses_secret_in_edited_draft():
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    d = lucy_drafts.create("prompt", "lazy_agent", "MINE " + base, "be mine")
    path = folder(f"{d.id}.md")
    path.write_text(path.read_text().replace("MINE ", f"MINE {SECRET} "))
    with pytest.raises(ValueError, match="secret"):
        lucy_drafts.apply(d.id)
    assert lucy_config.prompt_layers("lazy_agent")["yours"] is None
    assert files() == [f"{d.id}.md"]


def test_diff_shows_a_newline_only_change():
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    assert not base.endswith("\n")
    d = lucy_drafts.create("prompt", "lazy_agent", base+"\n", "end with a newline")
    out = lucy_drafts.diff(d)
    assert out and "\\ No newline at end of file" in out
    more = lucy_drafts.create("prompt", "lazy_agent", base+"\nMORE.", "more")
    lines = lucy_drafts.diff(more).splitlines()
    last = base.splitlines()[-1]
    assert lines.count("\\ No newline at end of file") == 2
    assert lines[lines.index("-"+last)+1] == "\\ No newline at end of file" and lines[-2:] == ["+MORE.", "\\ No newline at end of file"]


def test_revise_refuses_a_draft_decided_meanwhile(monkeypatch):
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    d = lucy_drafts.create("prompt", "lazy_agent", base+"\nA.", "a")
    real = lucy_drafts._check
    def check(*args):   # the draft is rejected elsewhere while the edit is validated
        real(*args)
        lucy_drafts.reject(d.id)
    monkeypatch.setattr(lucy_drafts, "_check", check)
    with pytest.raises(ValueError, match=f"no open draft {d.id}"):
        lucy_drafts.revise(d.id, base+"\nB.")
    assert files() == [] and files("rejected") == [f"{d.id}.md"]
    assert "\nA." in folder("rejected", f"{d.id}.md").read_text()


def test_read_skips_a_draft_whose_id_does_not_match_its_file():
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    d = lucy_drafts.create("prompt", "lazy_agent", base+"\nA.", "a")
    other = lucy_drafts.create("prompt", "lazy_agent", base+"\nB.", "b")
    path = folder(f"{other.id}.md")
    path.write_text(path.read_text().replace(f"id: {other.id}", f"id: {d.id}"))
    assert [x.id for x in lucy_drafts.list_drafts()] == [d.id]
    with pytest.raises(ValueError):
        lucy_drafts.load(other.id)
    bad = folder("20261212-000000-zzzzzz.md")
    bad.write_text(path.read_text().replace(f"id: {d.id}", "id: 20261212-000000-zzzzzz"))
    assert [x.id for x in lucy_drafts.list_drafts()] == [d.id]


# ---- current(): the effective text Lucy drafts against (read-only, masked, same targets as propose)
def test_current_returns_the_override():
    import lucytop.lucy.mcp as lucy_mcp
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    out = lucy_mcp.current("prompt", "lazy_agent")
    assert out.splitlines()[0] == "prompt lazy_agent (effective; your override wins)" and base in out
    lucy_settings.set_prompt("lazy_agent", base + "\nMINE.")
    out = lucy_mcp.current("prompt", "lazy_agent")
    assert out == "prompt lazy_agent (effective; your override wins)\n" + base + "\nMINE."
    key = "lucytop.yaml:ui.control.refresh_seconds"
    lucy_settings.set_value(key, "7")
    assert lucy_mcp.current("setting", key).splitlines()[1] == "7"
    assert "refresh_seconds: 7" in lucy_mcp.current("file", "lucytop.yaml")


def test_current_masks_a_secret():
    import lucytop.lucy.mcp as lucy_mcp
    path = lucy_config.data_dir()/"prompts"/"lazy_agent.md"
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    lucy_config.write_private(path, lucy_config.prompt_file_text(base + f"\nkey {SECRET}"))
    assert SECRET in lucy_config.prompt_layers("lazy_agent")["effective"]
    out = lucy_mcp.current("prompt", "lazy_agent")
    assert SECRET not in out and "key " in out


def test_current_refuses_bad_targets():
    import lucytop.lucy.mcp as lucy_mcp
    for kind, target in (("prompt", "../evil"), ("prompt", "no_such_prompt"), ("file", "../lucy_panes.py"),
                         ("file", "schema.yaml"), ("file", "/etc/passwd"), ("setting", "nope.yaml:a"),
                         ("setting", "lucytop.yaml:paths.data_dir"), ("setting", "../x:a"), ("spec", "x"), ("prompt", "")):
        out = lucy_mcp.current(kind, target)
        assert out.startswith("Error: "), (kind, target, out)


def test_current_is_allowed():
    import lucytop.lucy.mcp as lucy_mcp
    import lucytop.lucy.panes as lucy_panes
    assert lucy_mcp.current in lucy_mcp.TOOLS and "mcp__lucytop__current" in lucy_panes.ALLOWED


def test_revise_drops_the_newline_an_editor_adds():
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    d = lucy_drafts.create("prompt", "lazy_agent", base + "\nMORE.", "say more")
    lucy_drafts.revise(d.id, base + "\nREVISED.\n")
    assert lucy_drafts.load(d.id).text == base + "\nREVISED."


def test_decided_reports_when_decided():
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    d = lucy_drafts.create("prompt", "lazy_agent", base + "\nX.", "x")
    lucy_drafts.reject(d.id)
    (status, draft, when), = lucy_drafts.decided()
    assert status == "rejected" and draft.id == d.id
    assert when == os.stat(folder("rejected", f"{d.id}.md")).st_mtime


def test_spec_draft_applies_through_save_spec():
    import lucytop.lucy.mcp as lucy_mcp
    import lucytop.plane.summary as lucy_summary
    base = lucy_summary.SPEC.read_text()
    mine = base.replace("max_rows: 8,  max_chars: 500}", "max_rows: 7,  max_chars: 500}", 1)
    assert "spec" in lucy_drafts.KINDS
    assert "sections:" in lucy_mcp.current("spec", "summary")
    with pytest.raises(ValueError, match="unknown job"):
        lucy_drafts.create("spec", "summary", base.replace("jobs: [hardware]", "jobs: [nosuchjob]", 1), "bad")
    d = lucy_drafts.create("spec", "summary", mine, "fewer identity rows")
    assert "max_rows: 7" in lucy_drafts.diff(d)
    lucy_drafts.apply(d.id)
    assert lucy_summary.spec_path().read_text() == mine
    with lucy_store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM versions WHERE kind='spec:summary'").fetchone()[0] == 1
