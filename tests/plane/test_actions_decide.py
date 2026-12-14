import pytest

import lucytop.core.config as lucy_config
import lucytop.lucy.drafts as lucy_drafts
import lucytop.lucy.mcp as lucy_mcp
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.actions as actions
import lucytop.plane.store as lucy_store


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


def draft_action(db, d):
    (a,) = [a for a in actions.listing(db, states=None, kinds="draft") if a.payload.get("draft") == d.id]
    return a


def new_draft(text="MINE "):
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    return lucy_drafts.create("prompt", "lazy_agent", text+base, "be mine")


def test_draft_create_proposes_action(db):
    d = new_draft()
    a = draft_action(db, d)
    assert (a.kind, a.state, a.risk, a.target_base) == ("draft", "proposed", "safe", d.base_hash)
    assert a.payload == {"draft": d.id, "kind": "prompt", "target": "lazy_agent"}
    out = actions.decide(db, a.id, "approve", "control")
    assert d.id in out and lucy_config.prompt_layers("lazy_agent")["effective"].startswith("MINE ")
    assert actions.get(db, a.id).state == "done"
    assert lucy_drafts.list_drafts() == []


def test_draft_apply_and_reject_close_the_action(db):
    d1, d2 = new_draft("ONE "), new_draft("TWO ")
    lucy_drafts.reject(d2.id)
    assert actions.get(db, draft_action(db, d2).id).state == "rejected"
    lucy_drafts.apply(d1.id)
    assert actions.get(db, draft_action(db, d1).id).state == "done"


def test_decide_draft_stale_refused(db):
    d = new_draft()
    a = draft_action(db, d)
    lucy_settings.set_prompt("lazy_agent", "OTHER "+lucy_config.prompt_layers("lazy_agent")["base"])
    with pytest.raises(ValueError, match="Changed since this draft"):
        actions.decide(db, a.id, "approve", "control")
    assert actions.get(db, a.id).state == "stale"
    assert lucy_config.prompt_layers("lazy_agent")["effective"].startswith("OTHER ")


def test_decide_reject_draft(db):
    d = new_draft()
    a = draft_action(db, d)
    assert "Rejected" in actions.decide(db, a.id, "reject", "lucy-prompt")
    assert actions.get(db, a.id).state == "rejected" and lucy_drafts.list_drafts() == []


def command_action(db):
    return actions.propose(db, "command", "list", "spends", "task:r1",
                           {"tool": "run_command", "args": {"cmd": "ls -la /tmp"}, "why": "look", "run": "r1"})


def test_decide_command_refused_via_lucy(db, monkeypatch):
    i = command_action(db)
    monkeypatch.setattr(lucy_mcp, "lazy_put", lambda text: pytest.fail("typed"))
    with pytest.raises(ValueError, match="approve commands in Lucy Control"):
        actions.decide(db, i, "approve", "lucy-prompt")
    assert actions.get(db, i).state == "proposed"


def test_decide_command_types_into_lazy(db, monkeypatch):
    i = command_action(db)
    sent = []
    def tmux(*args):
        sent.append(args)
        return {"show-options": "%5\n", "display-message": "123 22 4", "capture-pane": "ish@mac ~ % \n"}.get(args[0], "")
    monkeypatch.setattr(lucy_mcp, "tmux", tmux)
    monkeypatch.setattr(lucy_mcp, "_shell_idle", lambda pid: True)
    out = actions.decide(db, i, "approve", "control")
    keys = [a for a in sent if a[0] == "send-keys"]
    assert keys == [("send-keys", "-t", "%5", "-l", "ls -la /tmp")]
    a = actions.get(db, i)
    assert (a.state, a.note) == ("done", "handed to Lazy") and "Lazy" in out


def test_decide_command_lazy_busy_fails(db, monkeypatch):
    i = command_action(db)
    monkeypatch.setattr(lucy_mcp, "lazy_put", lambda text: "Error: Lazy Terminal is busy")
    with pytest.raises(ValueError, match="busy"):
        actions.decide(db, i, "approve", "control")
    assert actions.get(db, i).state == "failed"


def test_lazy_put_refuses_multiline(monkeypatch):
    monkeypatch.setattr(lucy_mcp, "tmux", lambda *a: pytest.fail("tmux called"))
    for bad in ("ls\nrm -rf ~", "", "\x1b[31m", None):
        assert lucy_mcp.lazy_put(bad).startswith("Error"), repr(bad)


def test_decide_tool_approves_only(db):
    i = actions.propose(db, "tool", "read", "spends", "task:r1", {"tool": "read_file", "args": {"path": "/x"}, "why": "w",
                                                                  "run": "r1"})
    assert "runner" in actions.decide(db, i, "approve", "lucy-prompt")
    assert actions.get(db, i).state == "approved"
    with pytest.raises(ValueError):
        actions.decide(db, i, "frobnicate", "control")
    with pytest.raises(ValueError):
        actions.decide(db, i, "approve", "somebody")


def test_owner_approval_not_paused(db, monkeypatch):
    d = new_draft()
    a = draft_action(db, d)
    monkeypatch.setattr(actions, "_blocked", lambda db: True)
    actions.decide(db, a.id, "approve", "control")
    assert actions.get(db, a.id).state == "done" and lucy_drafts.list_drafts() == []
    i = command_action(db)
    monkeypatch.setattr(lucy_mcp, "lazy_put", lambda text: "OK: typed")
    actions.decide(db, i, "approve", "control")
    assert (actions.get(db, i).state, actions.get(db, i).note) == ("done", "handed to Lazy")


def test_background_kinds_wait_while_paused(db, monkeypatch):
    import lucytop.lazy.optimize as lazy_optimize
    monkeypatch.setattr(actions, "_blocked", lambda db: True)
    calls = []
    monkeypatch.setattr(lazy_optimize, "operate", lambda args, folder: calls.append(args) or f"Version {args[1]}  active")
    o = actions.propose(db, "optimizer", "recipes v3", "safe", "optimizer", {"version": 3})
    assert actions.decide(db, o, "approve", "control") == "Version 3  active"   # the owner's own act: never paused
    assert calls == [["apply", "3"]] and actions.get(db, o).state == "done"
    t = actions.propose(db, "tool", "read", "spends", "task:r1", {"tool": "read_file", "args": {}, "why": "w", "run": "r1"})
    assert "waiting for resume" in actions.decide(db, t, "approve", "control")
    assert actions.get(db, t).state == "approved" and not actions.start(db, t)


def test_decide_optimizer(db, monkeypatch):
    import lucytop.lazy.optimize as lazy_optimize
    calls = []
    monkeypatch.setattr(lazy_optimize, "operate", lambda args, folder: calls.append(args) or f"Version {args[1]}  x")
    i = actions.propose(db, "optimizer", "recipes v3", "safe", "optimizer", {"version": 3})
    actions.decide(db, i, "approve", "control")
    j = actions.propose(db, "optimizer", "recipes v4", "safe", "optimizer", {"version": 4})
    actions.decide(db, j, "reject", "control")
    assert calls == [["apply", "3"], ["rollback", "4"]]
    assert actions.get(db, i).state == "done" and actions.get(db, j).state == "rejected"
