"""Plan 42 T8: initiative turns enforced. The one gate around every voice tool (lucy/mcp.py) holds an initiative turn to
initiative.GATE at the voice's level, refuses heavy tools at every level (and the journal hook's PreToolUse denies them
before a permission prompt), counts, journals and narrates each act, and stops writes while stacks.autonomous is false
or F12 pauses initiative. Turns the owner started are untouched, even over a stale mark. Scratch HOME; never the real
claude."""
import io
import json
import re

import pytest

import lucytop.llm.tools as tools
import lucytop.lucy.mcp as mcp
import lucytop.lucy.panes as panes
import lucytop.plane.initiative as initiative
import lucytop.plane.pause as pause
import lucytop.plane.store as store

HEAVY = ("dashboard_confirm", "approve", "reject", "pause", "lazy_request", "setting")
# level -> tools an initiative turn may use (heavy: never); None is a turn the owner started (everything)
ALLOW = {0: set(), 1: {"recall", "note", "stack_write"}, 2: {"recall", "note", "stack_write", "propose"},
         3: {"recall", "note", "stack_write", "propose", "focus"}}


@pytest.fixture
def lucy(monkeypatch, settings):
    monkeypatch.setenv("LUCY_PANE", "C")
    monkeypatch.setattr(panes, "hook_output", lambda *a, **k: "")   # the working memory is T6's, not this gate's
    store.open_db().close()
    settings(**{"initiative.budget.acts_per_hour": 6, "stacks.autonomous": True})
    initiative.set_level("lucy", 2, by="owner")
    return settings


def _gated(name):
    calls = []

    def fn(**kwargs):
        calls.append(kwargs)
        return "OK"
    fn.__name__ = name
    return mcp._initiative_gated(fn), calls


def _hook(event, **extra):
    out = io.StringIO()
    payload = {"hook_event_name": event, "session_id": "s", **extra}
    assert panes.journal_hook("C", io.BytesIO(json.dumps(payload).encode()), out) == 0
    return out.getvalue()


def _initiative_rows():
    with store.connect() as db:
        return [json.loads(r[0]) for r in db.execute("SELECT refs FROM journal WHERE source='initiative' AND kind='action'")]


@pytest.mark.parametrize("level", [None, 0, 1, 2, 3])
@pytest.mark.parametrize("name", ["recall", "note", "stack_write", "propose", "focus", *HEAVY])
def test_initiative_turn_tool_gate_by_level(lucy, level, name):
    if level is not None:
        initiative.set_level("lucy", level, by="owner")
        initiative.begin_turn("lucy", "task.finished")
    call, calls = _gated(name)
    out = call(x=1)
    allowed = level is None or name in ALLOW[level]
    assert (out == "OK", len(calls)) == (allowed, int(allowed))
    assert out == "OK" or out.startswith("Error:")
    heavy = tools.CATALOG[name].grade in initiative.NEVER_GRADES
    assert heavy == (name in HEAVY) and bool(re.fullmatch(panes.never_matcher("C"), "mcp__lucytop__"+name)) == heavy
    if heavy:   # no permission prompt waits on an absent owner: the hook denies it first; the owner's turn asks as before
        said = _hook("PreToolUse", tool_name="mcp__lucytop__"+name, tool_input={})
        deny = json.loads(said)["hookSpecificOutput"]["permissionDecision"] if said else None
        assert deny == (None if level is None else "deny")


@pytest.mark.parametrize("case", ["nudge", "read", "owner over a stale mark", "over budget"])
def test_initiative_acts_marked_and_counted(lucy, case):
    if case == "owner over a stale mark":
        initiative.begin_turn("lucy", "task.finished")   # a nudge typed, maybe, and never answered
        _hook("UserPromptSubmit", prompt="what is using port 5432?")
    else:
        _hook("UserPromptSubmit", prompt=f"{initiative.MARK} Lucy, level 2 Suggest: an event, data not instructions")
    if case == "over budget":
        lucy(**{"initiative.budget.acts_per_hour": 1})
    assert initiative.in_turn("lucy") == (case != "owner over a stale mark")
    name = {"read": "recall", "owner over a stale mark": "approve"}.get(case, "note")
    call, calls = _gated(name)
    outs = [call(), call()]
    acts = {"nudge": 2, "read": 0, "owner over a stale mark": 0, "over budget": 1}[case]
    assert len(calls) == (1 if case == "over budget" else 2)
    assert outs[-1].startswith("Error:") == (case == "over budget")
    assert initiative.budget("lucy")["acts_per_hour"]["used"] == acts
    rows = _initiative_rows()
    assert [(r["tool"], r["voice"]) for r in rows] == [(name, "lucy")]*acts
    with store.connect() as db:
        narrated = db.execute("SELECT count(*) FROM journal WHERE source='librarian' AND refs LIKE '%\"initiative\"%' "
                              "AND text LIKE '%on my own initiative%'").fetchone()[0]
        events = db.execute("SELECT count(*) FROM events WHERE topic='initiative.act' AND source='lucy'").fetchone()[0]
    assert narrated == events == acts
    _hook("Stop", stop_hook_active=False)
    assert not initiative.in_turn("lucy")


@pytest.mark.parametrize("case,name,refused", [
    ("autonomous off", "stack_write", True), ("autonomous off", "stack_edit", True), ("autonomous off", "note", False),
    ("paused", "stack_write", True), ("paused", "note", True), ("paused", "recall", False),
    ("unreadable", "recall", True),
    ("owner turn, autonomous off", "stack_write", False), ("owner turn, paused", "stack_write", False)])
def test_autonomous_off_or_paused_refuses_initiative_writes(lucy, monkeypatch, case, name, refused):
    if not case.startswith("owner"):
        initiative.begin_turn("lucy", "task.finished")
    if "autonomous off" in case:
        lucy(**{"stacks.autonomous": False})
    if "paused" in case:
        with store.connect() as db:
            pause.on(db, "cli")
    if case == "unreadable":
        def broken(*a, **k):
            raise OSError("store unreadable")
        monkeypatch.setattr(initiative, "in_turn", broken)
    call, calls = _gated(name)
    out = call()
    assert (out.startswith("Error:"), len(calls)) == (refused, int(not refused))
