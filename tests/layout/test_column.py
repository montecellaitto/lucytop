"""The AI column: Lucy and Luke swapped between Home and Lucy Control by F4/F9 (plan 36 T7), on a scratch tmux."""
import pytest

import lucytop.core.config as lucy_config
import lucytop.plane.handoff as handoff
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as store
import lucytop.ui.column as column
from tests.layout.scratch import scratch_tmux  # noqa: F401  (the shared scratch tmux fixture)

pytestmark = pytest.mark.slow


def test_defaults_lucy_home_luke_control(scratch_tmux):
    t = scratch_tmux
    assert column.shown("home", t) == "lucy" and column.shown("control", t) == "luke"
    assert t("show-options", "-qv", "-t", "main", "@lucy_voice_home") == ""      # nothing written until a swap
    assert column.DEFAULT == {"home": "lucy", "control": "luke"}


def test_f4_f9_swap_never_restarts(scratch_tmux):
    t = scratch_tmux
    pids = {t.lucy: t.pid(t.lucy), t.luke: t.pid(t.luke)}
    assert column.show("home", "luke", t) == "swapped"                         # F9 on Home
    assert t.window_of(t.luke) == "LucyTop" and t.window_of(t.lucy) == "Control"
    assert column.shown("home", t) == "luke" and column.shown("control", t) == "lucy"
    assert t("show-options", "-qv", "-t", "main", "@lucy_voice_home") == "luke"
    assert t("show-options", "-qv", "-t", "main", "@lucy_voice_control") == "lucy"
    assert t.fmt("main", "#{window_name}") == "LucyTop" and t.active("LucyTop") == t.luke
    assert column.show("home", "lucy", t) == "swapped"                         # F4 brings Lucy back
    assert t.window_of(t.lucy) == "LucyTop" and t.window_of(t.luke) == "Control"
    assert column.show("control", "lucy", t) == "swapped"                      # F4 on Control
    assert t.window_of(t.lucy) == "Control" and t.fmt("main", "#{window_name}") == "Control"
    assert {p: t.pid(p) for p in pids} == pids                                 # the same processes all along
    assert t.window_of(t.home_work) == "LucyTop" and t.window_of(t.control_work) == "Control"


def test_column_width_from_ai_share(scratch_tmux):
    t = scratch_tmux
    column.show("home", "luke", t)
    want = column.width(int(t.fmt("main:LucyTop", "#{window_width}")))
    assert want == min(100, round(200*float(lucy_config.get("ui.layout.ai_share"))))
    assert int(t.fmt(t.luke, "#{pane_width}")) == want


def test_second_press_returns_focus(scratch_tmux):
    t = scratch_tmux
    t("select-pane", "-t", t.home_work)
    assert column.show("home", "lucy", t) == "focused"                         # Lucy already in Home's column
    assert t.active("LucyTop") == t.lucy
    assert column.show("home", "lucy", t) == "returned"                        # the second F4
    assert t.active("LucyTop") == t.home_work
    t("select-pane", "-t", t.home_work)
    column.show("home", "luke", t)                                             # F9 swaps Luke in and focuses him
    assert t.active("LucyTop") == t.luke
    assert column.show("home", "luke", t) == "returned"
    assert t.active("LucyTop") == t.home_work


def test_show_refuses_unknown_and_missing(scratch_tmux):
    t = scratch_tmux
    with pytest.raises(ValueError):
        column.show("home", "lazy", t)
    with pytest.raises(ValueError):
        column.show("other", "lucy", t)
    t("set-option", "-t", "main", "@lucy_ctl_claude", "")
    with pytest.raises(LookupError):
        column.show("home", "luke", t)
    assert t.window_of(t.lucy) == "LucyTop"


def test_title_shows_other_voice_state(scratch_tmux):
    t = scratch_tmux
    assert column.title("home", t) == "Lucy · acts (F4) ─ Luke"
    assert column.title("control", t) == "Luke · advises (F9) ─ Lucy"
    with store.connect() as db:   # Lucy mid-turn: an open episode keyed by her pane
        lucy_journal.record_now(db, "lucy-claude", "request", "check the disks", key="C")
        db.commit()
    assert column.title("control", t) == "Luke · advises (F9) ─ Lucy busy"
    with store.connect() as db:
        lucy_journal.record_now(db, "lucy-claude", "reply", "done", key="C", end=True)
        db.commit()
    handoff.save("p", "- [ ] one\n")
    i = handoff.handoff("do one", "because", "p", 1, sender="CC")   # journaled in Luke's turn; his Stop hook ends it
    with store.connect() as db:
        lucy_journal.record_now(db, "lucy-claude", "reply", "handed over", key="CC", end=True)
        db.commit()
    assert column.title("control", t) == "Luke · advises (F9) ─ Lucy ●"     # a handoff waits for her
    with store.connect() as db:
        db.execute("UPDATE handoffs SET state='delivered' WHERE id=?", (i,))
        db.commit()
    handoff.result(i, 1, "done", "ok", sender="C")
    assert column.title("home", t) == "Lucy · acts (F4) ─ Luke ●"            # a result waits for him
    with store.connect() as db:
        lucy_journal.record_now(db, "lucy-claude", "request", "read it", key="CC")
        db.commit()
    assert column.title("home", t) == "Lucy · acts (F4) ─ Luke busy"
    column.show("home", "luke", t)
    assert column.title("home", t).startswith("Luke · advises (F9) ─ Lucy")


def test_ask_lucy_brings_lucy_and_types_without_enter(scratch_tmux, monkeypatch):
    t = scratch_tmux
    column.show("control", "luke", t)
    typed = []
    monkeypatch.setattr(handoff, "type_into", lambda tmux, key, text, enter=False: typed.append((key, text, enter)) or "typed")
    assert column.ask_lucy("about decision #4: ", "control", t) == "typed"
    assert typed == [("C", "about decision #4: ", False)]
    assert t.window_of(t.lucy) == "Control" and t.active("Control") == t.lucy
    assert column.ask_lucy("again", "control", t) == "typed" and t.active("Control") == t.lucy   # never toggles away


def test_title_click_swaps_the_voice(scratch_tmux):
    """Plan 36 T11: a click on the AI column's title swaps the voice there (column.swap): the other voice comes in,
    nothing restarts; a second click brings the first one back."""
    t = scratch_tmux
    pids = {t.lucy: t.pid(t.lucy), t.luke: t.pid(t.luke)}
    assert column.swap("home", t) == "swapped"
    assert column.shown("home", t) == "luke" and column.shown("control", t) == "lucy"
    assert column.swap("home", t) == "swapped"
    assert column.shown("home", t) == "lucy"
    assert column.swap("control", t) == "swapped" and column.shown("control", t) == "lucy"
    assert {p: t.pid(p) for p in pids} == pids


def test_retitle_puts_title_on_each_shown_voice(scratch_tmux):
    """final review M-3: the column title (the other voice's state) is set on the shown voice's pane, as
    @lucy_column_title beside (never over) its @lucy_title."""
    t = scratch_tmux
    got = column.retitle(t)
    assert got == {"home": "Lucy · acts (F4) ─ Luke", "control": "Luke · advises (F9) ─ Lucy"}
    for voice, text in (("lucy", got["home"]), ("luke", got["control"])):
        p = column.pane(voice, t)
        assert column._call(t, "show-options", "-pqv", "-t", p, column.TITLE) == text
        assert column._call(t, "show-options", "-pqv", "-t", p, "@lucy_title") != text
    with store.connect() as db:
        lucy_journal.record_now(db, "lucy-claude", "request", "check the disks", key="C")
        db.commit()
    assert column.retitle(t)["control"] == "Luke · advises (F9) ─ Lucy busy"
