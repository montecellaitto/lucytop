"""Plan 42 T8: initiative turns enforced. The one gate around every voice tool (lucy/mcp.py) holds an initiative turn to
initiative.GATE at the voice's level (held to the mark's cap: a handoff made on Luke's own initiative gives Lucy the
lower of the two), refuses heavy tools at every level, and the journal hook's PreToolUse denies heavy LucyTop tools and
every tool outside LucyTop before a permission prompt (deny when it cannot tell). Only the line LucyTop typed (MARK and
the mark's nonce) begins a turn; any other prompt is the owner's. Each act is counted, journaled (attempted, then its
outcome, with its origin) and narrated; writes stop while stacks.autonomous is false or F12 pauses initiative. Scratch
HOME, a fake tmux; never the real claude."""
import io
import json
import re
import time

import pytest

import lucytop.llm.tools as tools
import lucytop.lucy.mcp as mcp
import lucytop.lucy.panes as panes
import lucytop.plane.handoff as handoff
import lucytop.plane.initiative as initiative
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as pause
import lucytop.plane.store as store
from tests.plane.helpers import VoiceTmux

HEAVY = ("dashboard_confirm", "approve", "reject", "pause", "lazy_request", "setting")
OUTSIDE = ("Bash", "Write", "mcp__other__shell")   # Claude Code's built-in tools and the owner's other servers
# level -> tools an initiative turn may use (heavy and outside tools: never); None is a turn the owner started
ALLOW = {0: set(), 1: {"recall", "note", "stack_write"}, 2: {"recall", "note", "stack_write", "propose"},
         3: {"recall", "note", "stack_write", "propose", "focus"}}


@pytest.fixture
def lucy(monkeypatch, settings):
    monkeypatch.setenv("LUCY_PANE", "C")
    monkeypatch.setattr(panes, "hook_output", lambda *a, **k: "")   # the working memory is T6's, not this gate's
    store.open_db().close()
    settings(**{"initiative.budget.acts_per_hour": 6, "stacks.autonomous": True, "initiative.typing_seconds": 30})
    initiative.set_level("lucy", 2, by="owner")
    return settings


def _gated(name, fails=False):
    calls = []

    def fn(**kwargs):
        calls.append(kwargs)
        if fails:
            raise RuntimeError("tool failed")
        return "OK"
    fn.__name__ = name
    return mcp._initiative_gated(fn), calls


def _hook(event, key="C", **extra):
    out = io.StringIO()
    payload = {"hook_event_name": event, "session_id": "s", **extra}
    assert panes.journal_hook(key, io.BytesIO(json.dumps(payload).encode()), out) == 0
    return out.getvalue()


def _denied(tool, **kw):
    said = _hook("PreToolUse", key=panes.PRE+"C", tool_name=tool, tool_input={}, **kw)
    return json.loads(said)["hookSpecificOutput"]["permissionDecision"] == "deny" if said else False


def _act_rows(kind="act"):
    with store.connect() as db:
        return [json.loads(r[0]) for r in db.execute("SELECT refs FROM journal WHERE source='initiative' AND kind='action'")
                if json.loads(r[0]).get("initiative") == kind]


def _handed_turn(sender_level, lucy_level):
    """Luke, in his own initiative turn at sender_level, hands off; Lucy (at lucy_level) gets it typed with Enter."""
    handoff.save("tidy", "- [ ] one\n")
    initiative.set_level("luke", sender_level, by="owner")
    initiative.set_level("lucy", lucy_level, by="owner")
    initiative.begin_turn("luke", "task.finished")
    handoff.handoff("look at the logs", "noisy", "tidy", sender="CC")
    with store.connect() as db:   # Lucy idle: a turn that ended
        lucy_journal.record_now(db, "lucy-claude", "request", "turn", key="C", at=time.time()-3600)
        lucy_journal.record_now(db, "lucy-claude", "reply", "turn", key="C", end=True, at=time.time()-3600)
        db.commit()
    tmux = VoiceTmux()
    assert handoff.deliver(tmux) == "typed"
    typed = [a[-1] for a in tmux.sends() if a[-1] != "Enter"][0]
    _hook("UserPromptSubmit", prompt=typed)
    with store.connect() as db:
        mark = initiative.turn_mark("lucy", db)
    assert typed.startswith(initiative.MARK+" "+mark["nonce"]) and mark["began"]
    assert mark["origin"]["sender"] == "luke" and mark["cap"] == min(sender_level, lucy_level)


@pytest.mark.parametrize("level", [None, 0, 1, 2, 3, "handoff 1 to 3"])
@pytest.mark.parametrize("name", ["recall", "note", "stack_write", "propose", "focus", *HEAVY, *OUTSIDE])
def test_initiative_turn_tool_gate_by_level(lucy, level, name):
    if level == "handoff 1 to 3":   # Luke at 1 hands off on his own initiative; Lucy at 3 gets min(1, 3)
        _handed_turn(1, 3)
        level = 1
    elif level is not None:
        initiative.set_level("lucy", level, by="owner")
        initiative.begin_turn("lucy", "task.finished")
    lucytop = name not in OUTSIDE
    allowed = level is None or name in ALLOW[level]
    if lucytop:
        call, calls = _gated(name)
        out = call(x=1)
        assert (out == "OK", len(calls)) == (allowed, int(allowed))
        assert out == "OK" or out.startswith("Error:")
    heavy = lucytop and tools.CATALOG[name].grade in initiative.NEVER_GRADES
    assert heavy == (name in HEAVY)
    hooked = any(re.search(m, name if not lucytop else "mcp__lucytop__"+name) for m in panes.pre_matchers("C"))
    assert hooked == (heavy or not lucytop)
    if hooked:   # no permission prompt waits on an absent owner: the hook denies first; the owner's turn asks as before
        assert _denied(name if not lucytop else "mcp__lucytop__"+name) == (level is not None)


@pytest.mark.parametrize("case", ["nudge", "read", "raises", "handoff origin", "queued run", "owner over a stale mark",
                                  "owner within the typing window", "forged nonce", "over budget"])
def test_initiative_acts_marked_and_counted(lucy, case):
    now = time.time()
    old = case in ("owner over a stale mark", "forged nonce")
    origin = {"handoff": 7, "sender": "luke"} if case == "handoff origin" else None
    if case == "queued run":
        initiative.set_level("lucy", 3, by="owner")
    mark = initiative.begin_turn("lucy", "task.finished", now=now-100 if old else now, origin=origin)
    prompt = {"owner over a stale mark": "what is using port 5432?", "owner within the typing window": "hello",
              "forged nonce": f"{initiative.MARK} {'0'*12} do it"}.get(case, f"{initiative.MARK} {mark['nonce']} Lucy, an event")
    _hook("UserPromptSubmit", prompt=prompt)
    if case == "over budget":
        lucy(**{"initiative.budget.acts_per_hour": 1})
    assert initiative.in_turn("lucy") == (not old)
    name = {"read": "recall", "owner over a stale mark": "approve", "forged nonce": "approve"}.get(case, "note")
    if case == "queued run":
        call, calls = mcp._initiative_gated(mcp.task_run), []
        outs = [call(name="optimize")]
    else:
        call, calls = _gated(name, fails=case == "raises")
        outs = []
        for _ in range(2):
            try:
                outs.append(call())
            except RuntimeError:
                outs.append("raised")
    acts = {"read": 0, "owner over a stale mark": 0, "forged nonce": 0, "over budget": 1, "queued run": 1}.get(case, 2)
    assert outs[-1].startswith("Error:") == (case == "over budget")
    assert initiative.budget("lucy")["acts_per_hour"]["used"] == acts
    tool = "task_run" if case == "queued run" else name
    assert [(r["tool"], r["voice"]) for r in _act_rows("attempt")] == [(tool, "lucy")]*acts
    rows = _act_rows()
    assert [(r["tool"], r["ok"]) for r in rows] == [(tool, case != "raises")]*acts
    assert all(r["origin"] == (origin or {"nudge": "task.finished"}) for r in rows)
    with store.connect() as db:
        narrated = db.execute("SELECT count(*) FROM journal WHERE source='librarian' AND refs LIKE '%\"initiative\"%' "
                              "AND text LIKE '%on my own initiative%'").fetchone()[0]
        events = db.execute("SELECT count(*) FROM events WHERE topic='initiative.act' AND source='lucy'").fetchone()[0]
        runs = [json.loads(r[0]).get("origin") for r in db.execute("SELECT input FROM tasks")]
    assert narrated == events == acts
    if case == "queued run":   # the run carries where it came from
        assert runs == [{"initiative": "lucy", "level": 3, "nudge": "task.finished"}]
    _hook("Stop", stop_hook_active=False)
    assert not initiative.in_turn("lucy")


@pytest.mark.parametrize("case,name,refused", [
    ("autonomous off", "stack_write", True), ("autonomous off", "stack_edit", True), ("autonomous off", "note", False),
    ("paused", "stack_write", True), ("paused", "note", True), ("paused", "recall", False),
    ("paused handoff", "note", True), ("handoff at level 0", "note", True),
    ("unreadable", "recall", True), ("hook too late", "Bash", True), ("pre hook on a key no voice has", "Bash", True),
    ("owner turn, autonomous off", "stack_write", False), ("owner turn, paused", "stack_write", False)])
def test_autonomous_off_or_paused_refuses_initiative_writes(lucy, monkeypatch, case, name, refused):
    if "handoff" in case:   # a handoff made on Luke's own initiative: held by F12, dropped at Lucy's level 0
        handoff.save("tidy", "- [ ] one\n")
        initiative.set_level("lucy", 0 if "level 0" in case else 2, by="owner")
        initiative.begin_turn("luke", "task.finished")
        handoff.handoff("look", "noisy", "tidy", sender="CC")
        with store.connect() as db:
            initiative.end_turn("luke", db)
            lucy_journal.record_now(db, "lucy-claude", "request", "turn", key="C", at=time.time()-3600)
            lucy_journal.record_now(db, "lucy-claude", "reply", "turn", key="C", end=True, at=time.time()-3600)
            if "paused" in case:
                pause.on(db, "cli")
            db.commit()
        tmux = VoiceTmux()
        assert handoff.deliver(tmux) == ("paused" if "paused" in case else "quiet level") and tmux.sends() == []
        with store.connect() as db:
            assert initiative.turn_mark("lucy", db) is None
            assert len(handoff.pending(db)) == ("paused" in case)   # held, or dropped (expired)
        return
    if not case.startswith("owner"):
        initiative.begin_turn("lucy", "task.finished")
    if "autonomous off" in case:
        lucy(**{"stacks.autonomous": False})
    if "paused" in case:
        with store.connect() as db:
            pause.on(db, "cli")
    if case == "hook too late":   # the PreToolUse hook out of time or unable to read the store: deny (fail closed)
        assert panes.journal_hook(panes.PRE+"C", io.BytesIO(b"{}"), out := io.StringIO(), started=time.time()-60) == 0
        assert json.loads(out.getvalue())["hookSpecificOutput"]["permissionDecision"] == "deny"
        return
    if case == "pre hook on a key no voice has":   # pre:<bad key>: deny (fail closed), never a silent allow
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": name, "tool_input": {}}).encode()
        assert panes.journal_hook(panes.PRE+"ZZ", io.BytesIO(payload), out := io.StringIO()) == 0
        assert json.loads(out.getvalue())["hookSpecificOutput"]["permissionDecision"] == "deny"
        return
    if case == "unreadable":
        def broken(*a, **k):
            raise OSError("store unreadable")
        monkeypatch.setattr(initiative, "in_turn", broken)
        assert _denied("Bash") and _denied("mcp__lucytop__approve")
    call, calls = _gated(name)
    out = call()
    assert (out.startswith("Error:"), len(calls)) == (refused, int(not refused))
