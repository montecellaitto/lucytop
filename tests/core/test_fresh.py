"""core/fresh.py and the console's restart (owner, Dec 16: an approval refused by a pane still running older code)."""
import lucytop.core.fresh as fresh
import lucytop.plane.actions as lucy_actions
import lucytop.ui.control as control
import lucytop.ui.sections.decisions as decisions
import lucytop.ui.sources as sources
from tests.ui.test_console import make, settle


def test_only_settled_code_that_imports_counts():
    now, good = ["a"], [False]
    w = fresh.Watch(lambda: now[0], lambda: good[0])
    assert not w.check()
    now[0] = "b"
    assert not w.check() and not w.check() and not w.check()   # still being saved, then doesn't import
    now[0], good[0] = "c", True
    assert not w.check() and w.check()


def test_a_changed_module_changes_the_stamp(tmp_path):
    (tmp_path/"m.py").write_text("x = 1\n")
    before = fresh.stamp(tmp_path)
    (tmp_path/"m.py").write_text("x = 12\n")
    assert fresh.stamp(tmp_path) != before


def test_console_restarts_only_when_nothing_is_lost():
    c, _ = make(["d1"])
    settle(c)
    c.code = type("W", (), {"check": lambda self: True})()
    settle(c)
    c.clock = lambda: 100.0
    assert c.outdated and c.restartable()
    for name, value in (("_confirm", object()), ("_input", ["set", "k", ""]), ("running", {1: ()}), ("touched", 99.0),
                        ("leaf", type("L", (), {"editing": object()})())):
        old = getattr(c, name)
        setattr(c, name, value)
        assert not c.restartable(), name
        setattr(c, name, old)
    assert c.restartable()


def test_a_refused_approval_is_shown_red(monkeypatch):
    def refuse(id, verb):
        raise ValueError("no")
    monkeypatch.setattr(control, "_decide", refuse)
    a = lucy_actions.Action(**{k: None for k in lucy_actions.Action._fields} | {"id": 1, "kind": "newtool"})
    said = decisions.outcome(a, "approve")
    assert isinstance(said, sources.Failed)
    c, secs = make(["d1"])
    settle(c)
    c._took(c.pool.submit(lambda: said))
    settle(c)
    assert c.message == (str(said), True)
