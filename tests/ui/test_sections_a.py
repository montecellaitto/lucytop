"""Plan 36 Task 4a: Lucy Control sections 0-3 (Decisions, Running, Activity, AI) against the Section protocol."""
import time
from concurrent.futures import Future

import pytest

import lucytop.core.config as lucy_config
import lucytop.core.keys as keys
import lucytop.plane.actions as lucy_actions
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.ui.control as ctl
import lucytop.ui.sources as sources
from lucytop.ui.sections import activity, ai, decisions, running


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


class Inline:
    """Runs jobs at once, so a test steps a section without threads."""
    def submit(self, fn, *a):
        f = Future()
        try:
            f.set_result(fn(*a))
        except Exception as exc:
            f.set_exception(exc)
        return f

    def shutdown(self, **kw):
        pass


def loaded(section):
    return section.load(Inline()).result()


def text(lines):
    return "\n".join(t for t, _ in lines)


def seed_actions():
    with lucy_store.connect() as db:
        tool = lucy_actions.propose(db, "tool", "read_file /x", "spends", "task:log_summary",
                                    {"tool": "read_file", "args": {"path": "/x"}, "run": "r1"})
        cmd = lucy_actions.propose(db, "command", "rm -rf /tmp/x", "deletes", "task:log_summary", {"tool": "shell", "args": {}})
        gone = lucy_actions.propose(db, "optimizer", "recipe v3", "safe", "optimizer", {"version": 3})
        lucy_actions.reject(db, gone, "control")
    return tool, cmd, gone


def asked(s, verb, key):
    """What the console does for a destructive verb (Set G's keys.dispatch): it asks question(), and on y calls act().
    Returns (question, act's result)."""
    q = s.question(verb, key)
    assert s.needs_confirm(verb, key) and q
    return q, s.act(verb, key).result()


# ---- 0 Decisions
def test_sections_have_names_and_digits():
    for module, index, name in ((decisions, 0, "Decisions"), (running, 1, "Running"), (activity, 2, "Activity"), (ai, 3, "AI")):
        s = module.SECTION
        assert (s.index, s.name) == (index, name)
        for attr in ("load", "lines", "rows", "act", "doc"):
            assert callable(getattr(s, attr))


def test_decisions_rows_icons_risk_state():
    tool, cmd, gone = seed_actions()
    s = decisions.Decisions()
    data = loaded(s)
    assert s.rows(data) == [cmd, tool, gone]      # open newest first, then the recent closed ones: bound by action id
    lines = s.lines(data, 100, tool)
    body = text(lines)
    icons = lucy_config.get("ui.icons")
    assert icons["tool"] in body and icons["command"] in body
    assert "spends" in body and "deletes" in body and "rejected" in body
    chosen = [t for t, _ in lines if t.startswith("▶")]
    assert len(chosen) == 1 and "read_file /x" in chosen[0]
    risk = next(style for t, style in lines if "rm -rf" in t)
    assert ("deletes", "red") in risk               # the risk word keeps its colour


def test_decisions_approve_and_reject_through_the_control_door():
    tool, cmd, gone = seed_actions()
    s = decisions.Decisions()
    loaded(s)
    q = s.question("approve", tool)
    assert f"#{tool}" in q and "tool" in q and "read_file /x" in q and "spends" in q and "h:" in q   # the exact item
    with lucy_store.connect() as db:
        assert lucy_actions.get(db, tool).state == "proposed"   # asking acts on nothing
    asked(s, "approve", tool)
    with lucy_store.connect() as db:
        a = lucy_actions.get(db, tool)
    assert a.state == "approved" and a.decided_by == "control"
    loaded(s)
    q, said = asked(s, "approve", gone)   # closed: refused, said as the question and as the result
    assert "nothing to approve" in q and "nothing to approve" in said
    with lucy_store.connect() as db:
        assert lucy_actions.get(db, gone).state == "rejected"
    asked(s, "reject", cmd)
    with lucy_store.connect() as db:
        assert lucy_actions.get(db, cmd).state == "rejected"


def test_decisions_A_always_allow():
    """A is its own key (never a); for the beta it is refused on a task's tool request (its grant is locked in the
    schema, a security boundary) and says to approve once instead, acting on nothing."""
    assert keys.lookup("control", "A") == "always_allow" and keys.lookup("control", "a") == "approve"
    tool, cmd, gone = seed_actions()
    s = decisions.Decisions()
    loaded(s)
    q, said = asked(s, "always_allow", tool)
    assert "always-allow for task tools isn't available; approve once instead" in q and said == q
    with lucy_store.connect() as db:
        assert lucy_actions.get(db, tool).state == "proposed"
    q, said = asked(s, "always_allow", cmd)
    assert q.startswith("⊘") and "tool" in said


def console_with(monkeypatch, *secs):
    import lucytop.ui.console as console
    from tests.ui.test_console import Tmux, settle
    monkeypatch.setattr(ctl, "load_services", lambda loaded=None: running_data()["services"])
    monkeypatch.setattr(ctl, "load_rows", lambda check=True: running_data()["extra"])
    c = console.Console(pool=Inline(), clock=lambda: 0.0, tmux=Tmux(), sections=list(secs))
    settle(c)
    return c, settle


@pytest.mark.parametrize("section, index", [("running", 1), ("knowledge", 6)])
def test_librarian_enable_never_acts_before_y(monkeypatch, section, index):
    from lucytop.ui.sections import knowledge
    turned = []
    monkeypatch.setattr(sources, "set_librarian", lambda on: turned.append(on) or "librarian on")
    sec = running.Running() if section == "running" else knowledge.Knowledge()
    c, settle = console_with(monkeypatch, sec)
    c.show(index)
    settle(c)
    c.sel[index] = "librarian"
    c.key("o")
    assert turned == [] and c.confirm is not None and "librarian" in c.confirm.text
    c.key("n")
    assert turned == [] and c.confirm is None
    c.key("o")
    c.key("y")
    settle(c)
    assert turned == [not lucy_config.get("knowledge.enabled")]   # the opposite of knowledge.enabled as read


def test_running_pause_toggle_never_acts_before_y(monkeypatch):
    toggled = []
    monkeypatch.setattr(ctl, "_toggle_pause", lambda: toggled.append(1) or "Paused")
    c, settle = console_with(monkeypatch, running.Running())
    c.sel[1] = "pause"
    c.key("o")
    assert toggled == [] and "Pause background work" in c.confirm.text
    c.key("\x1b")
    assert toggled == [] and c.confirm is None
    c.key("o")
    c.key("y")
    settle(c)
    assert toggled == [1]
    sec = c.sections[1]
    for key in ("collector", "runner", "task:log_summary", "journal", "access", "librarian"):
        assert sec.needs_confirm("toggle", key), key   # every o that changes state asks first


def test_decisions_open_writes_masked_detail(tmp_path):
    with lucy_store.connect() as db:
        i = lucy_actions.propose(db, "tool", "read_file /y", "spends", "task:x",
                                 {"tool": "read_file", "args": {"token": "sk-ant-api03-" + "a"*40}})
    s = decisions.Decisions()
    loaded(s)
    path = s.act("open", i).result()
    assert path == s.doc(i) and path.exists()
    body = path.read_text()
    assert f"#{i}" in body and "a"*40 not in body


def test_decisions_enter_shows_the_summary_then_the_raw_details():
    """B27: Enter shows a readable summary first (no JSON); Enter again on the same row the raw payload. fw3b review:
    the plain-words glossary never rewrites what runs: a command's text and its list row stay verbatim."""
    with lucy_store.connect() as db:
        i = lucy_actions.propose(db, "tool", "read_file /y", "spends", "task:x", {"tool": "read_file", "args": {"path": "/y"}, "why": "check it"})
        cmd = lucy_actions.propose(db, "command", "git init ~/recall/x", "spends", "task:x", {"command": "git init ~/recall/x", "why": "init it"})
    s = decisions.Decisions()
    loaded(s)
    assert "git init ~/recall/x" in s.act("open", cmd).result().read_text()
    assert "git init ~/recall/x" in "".join(t for t, _ in s.lines(s.data, 200, None))
    first = s.act("open", i).result().read_text()
    assert "heck it" in first and "```json" not in first
    assert "```json" in s.act("open", i).result().read_text()


@pytest.mark.parametrize("verb,fail,said", [("approve", False, "approved"), ("reject", False, "rejected"), ("approve", True, "failed")])
def test_decisions_outcome_is_said_in_words(monkeypatch, verb, fail, said):
    """B27: after a / x the console gets ui.decisions.outcome's words, a failure included (never a bare "done")."""
    tool, cmd, gone = seed_actions()
    if fail:
        monkeypatch.setattr(ctl, "_decide", lambda id, verb: (_ for _ in ()).throw(ValueError("stale target")))
    s = decisions.Decisions()
    loaded(s)
    got = asked(s, verb, tool)[1]
    words = lucy_config.get("ui.decisions.outcome")[said]
    assert got.startswith(words.split("{")[0]) and ("stale target" in got) is fail


def test_decisions_ask_goes_to_lucy(monkeypatch):
    tool, cmd, gone = seed_actions()
    typed = []
    monkeypatch.setattr(sources, "ask_lucy", lambda t: typed.append(t) or "typed")
    s = decisions.Decisions()
    loaded(s)
    assert s.act("ask", tool).result() == "typed"
    assert typed == [f"about decision #{tool}: "]


# ---- 1 Running
def running_data(paused=None):
    now = time.time()
    return {"services": {"status": {"alive": True, "beat_age": 3, "installed": True, "loaded": True}, "readings": {}, "watched": set(),
                         "jobs": {"cpu": 2}, "metric": {"cpu"}, "floor": 60.0},
            "extra": {"summary": {"built": now-60, "chars": 400, "budget": 600}, "size": 2048, "budget": None,
                      "access": {"server": False, "hook": False, "cli": True},
                      "journal": {"enabled": True, "counts": {"lazy": 2}, "open": 1, "last": now, "dropped": None},
                      "bus": {"up": True, "pid": 42, "clients": 2, "last_id": 9},
                      "install": {"installed": True, "version": "a", "checkout": "a", "behind": False},
                      "running": {"enabled": True, "beat": now, "alive": 30.0, "paused": paused,
                                  "tasks": [{"name": "log_summary", "trigger": "event logs.batch", "enabled": True, "last": None,
                                             "calls": 0, "cap": 50, "problem": ""}]}},
            "knowledge": sources.knowledge_data(), "models": sources.models_gpu(),
            "own": {"cpu": 1.5, "rss": 50*1048576, "procs": 3}}


def test_running_lists_collector_librarian_runner_tasks_bus():
    s = running.Running()
    data = running_data()
    rows = s.rows(data)
    for key in ("collector", "librarian", "runner", "task:log_summary", "bus", "journal", "models", "summary", "store", "access", "install", "pause"):
        assert key in rows
    body = text(s.lines(data, 120, "bus"))
    assert "LucyTop" in body and "CPU 1.5%" in body and "store 2.0 KB" in body   # the header: its own CPU, memory, store size
    assert "Event bus  up" in body and "Librarian" in body and "log_summary" in body and "no model servers yet" in body
    assert "PAUSED" not in body
    chosen = [t for t, _ in s.lines(data, 120, "bus") if t.startswith("▶")]
    assert len(chosen) == 1 and "Event bus" in chosen[0]


def test_running_pause_banner():
    s = running.Running()
    lines = s.lines(running_data({"at": time.time(), "by": "control"}), 100, None)
    assert "⏸ PAUSED" in lines[1][0] and lines[1][1] == "bad"


def test_running_reads_on_the_pool(monkeypatch):
    monkeypatch.setattr(ctl, "load_services", lambda loaded=None: running_data()["services"])
    monkeypatch.setattr(ctl, "load_rows", lambda check=True: running_data()["extra"])
    s = running.Running()
    data = loaded(s)
    assert "runner" in s.rows(data) and ("procs" in data["own"] or "error" in data["own"])   # ps may be outside the sandbox
    assert "LucyTop" in s.lines(data, 100, None)[0][0]


def test_running_row_keys_follow_the_grammar():
    s = running.Running()
    s.data = running_data()
    for key in ("store", "summary", "install", "task:log_summary", "compact"):   # prune, rebuild, upgrade, run now, vacuum: g behind ⚠
        q = s.question("run", key)
        assert s.needs_confirm("run", key) and q and not q.startswith("⊘"), key
    assert s.needs_confirm("toggle", "journal") and "journal" in s.question("toggle", "journal")
    assert s.needs_confirm("toggle", "pause")   # o on Pause asks too (coordinator ruling: every state-changing o confirms)
    assert s.question("run", "bus").startswith("⊘")   # a row g can't run says so


# ---- 2 Activity
def test_activity_journal_timeline():
    with lucy_store.connect() as db:
        with db:
            lucy_journal.record_now(db, "lazy", "request", "is docker running", key="req-1")
            lucy_journal.record_now(db, "lazy", "reply", "yes, 4 containers", key="req-1", end=True)
            lucy_journal.record_now(db, "lazy", "request", "token sk-ant-api03-" + "b"*40, key="req-2")
    s = activity.Activity()
    data = loaded(s)
    rows = s.rows(data)
    assert rows[0] == activity.CONFIG                # config in motion (the live view) first
    rows = rows[1:]
    assert len(rows) == 2 and rows[0] != rows[1]    # one row per episode, newest first
    body = text(s.lines(data, 120, rows[1]))
    assert "is docker running" in body and "yes, 4 containers" in body and "b"*40 not in body
    assert body.index("token") < body.index("is docker running")
    path = s.act("open", rows[1]).result()
    assert path == s.doc(rows[1]) and "is docker running" in path.read_text()


# ---- 3 AI
def ai_data():
    profiles = [{"name": n, "role": r, "provider": "claude", "model": None, "fallbacks": [], "problems": []}
                for n, r in (("lazy_answer", "stateless"), ("lazy_classify", "stateless"), ("log_summary", "task"), ("optimize", "stateless"))]
    return {"ai": {"profiles": profiles, "providers": [{"id": "claude", "ok": True, "why": "", "billing": "subscription", "usage": None}],
                   "calls": []},
            "knowledge": sources.knowledge_data()}


def test_ai_role_rows_lucy_luke_lazy_librarian():
    s = ai.AI()
    data = ai_data()
    rows = s.rows(data)
    assert rows[:2] == ["role:lucy", "role:luke"]
    assert {"profile:lazy_answer", "profile:lazy_classify", "profile:log_summary", "profile:optimize", "role:librarian"} <= set(rows)
    body = text(s.lines(data, 120, "profile:lazy_answer"))
    for role in ("lucy", "luke", "lazy", "classify", "summary", "optimizer", "librarian", "Providers"):
        assert role in body
    chosen = [t for t, _ in s.lines(data, 120, "profile:lazy_answer") if t.startswith("▶")]
    assert len(chosen) == 1 and "lazy_answer" in chosen[0]


def test_ai_set_model_through_lucy_settings():
    s = ai.AI()
    s.data = ai_data()
    assert s.initial("set", "profile:lazy_answer") == "null"
    said = s.act("set", "profile:lazy_answer", "claude-test-model").result()
    assert "saved" in said and lucy_config.get("llm.profiles.lazy_answer.model") in (None, "claude-test-model")
    assert s.initial("set", "role:lucy") is None
