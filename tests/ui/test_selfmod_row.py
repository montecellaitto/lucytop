"""Plan 35 T12: the Self-modification row in Lucy Control's Knowledge section (F8 6): enabled or frozen, the trial with
its numbers, the last promotion or rollback; o freezes/unfreezes, Enter shows versions with their diffs, r reverts the
selected name's newest version, R restores a checkpoint, each behind the ⚠ y/n (Control passes by "control")."""
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.core.keys as lucy_keys
import lucytop.knowledge.selfmod as lucy_selfmod
import lucytop.knowledge.trial as lucy_trial
import lucytop.plane.store as lucy_store
from lucytop.ui.sections import knowledge
from tests.ui.test_sections_a import loaded, text

NAME = "memory.thresholds.fast.novel"


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    lucy_config.reset()
    yield
    lucy_config.reset()


def step_value(share=1.0):
    lo, hi = lucy_selfmod.TUNABLES[NAME]
    return round(lucy_selfmod.read(NAME) + share*lucy_selfmod.step_share()*(hi-lo), 6)


def press(s, key, row):
    """The console's path for a key on a row: the verb from the key table, ⚠ first when it asks (keys.dispatch, or the
    section's needs_confirm for a toggle), then act after y. Returns (question, result)."""
    verb = lucy_keys.lookup("control", key)
    asks = verb in lucy_keys.DESTRUCTIVE or s.needs_confirm(verb, row)
    if not asks:
        return None, s.act(verb, row).result()
    question = s.question(verb, row)
    got = lucy_keys.Confirm(question, lambda: s.act(verb, row))
    assert not lucy_keys.answer(got, "n")   # n cancels: nothing ran
    box = []
    got = lucy_keys.Confirm(question, lambda: box.append(s.act(verb, row).result()))
    assert lucy_keys.answer(got, "y")
    return question, box[0]


def test_selfmod_row_and_keys_confirm():
    original = lucy_selfmod._override(NAME)
    v = lucy_selfmod.apply(NAME, step_value(), {"why": "fewer near-duplicates"})
    lucy_selfmod.checkpoint("before-trial")
    now = time.time()
    with lucy_store.connect() as db, db:
        lucy_trial._put(db, lucy_trial.TRIAL, {"id": "t1", "name": "mind.eta", "kind": "tunable", "candidate": 0.12,
                                               "current": 0.1, "started": now-DAY, "measures": {}, "pairs": [{}, {}, {}],
                                               "runs": [{"id": "a", "task": "mind.eta", "variant": "candidate", "used": True,
                                                         "ok": True},
                                                        {"id": "b", "task": "mind.eta", "variant": "current", "ok": True}]})
        lucy_trial._put(db, lucy_trial.LAST, {"op": "promoted", "name": NAME, "version": v, "at": now})
    s = knowledge.Knowledge()
    rows = s.rows(loaded(s))
    assert {"selfmod", "selfmod:"+NAME, "selfmod-cp:before-trial"} <= set(rows)
    body = text(s.lines(s.data, 300, None))
    line = dict(s.blocks(s.data, 300))["selfmod"][0]
    assert "Self-modification enabled" in line and "trial mind.eta 0.1→0.12" in line and "1/2 candidate runs" in line
    assert "3 held-out pairs" in line and f"last promoted {NAME} v{v}" in line and "o freezes" not in line
    assert f"{NAME} v{v} promote" in body and "checkpoint before-trial" in body

    # every acting key asks first; the questions name self-modification (so a voice's dashboard_confirm refuses them)
    for key, row in (("o", "selfmod"), ("r", "selfmod:"+NAME), ("R", "selfmod-cp:before-trial")):
        verb = lucy_keys.lookup("control", key)
        assert verb in ("toggle", "revert", "restore")
        assert s.needs_confirm(verb, row) and s.question(verb, row).startswith("Self-modification:")
    assert {"revert", "restore"} <= lucy_keys.DESTRUCTIVE and {"revert", "restore"} <= lucy_keys.VOICE_REFUSED
    assert s.question("revert", "selfmod").startswith("⊘") and s.question("restore", "selfmod").startswith("⊘")

    # Enter: the versions with their diffs in the leaf (no ⚠: it only shows)
    question, path = press(s, "Enter", "selfmod:"+NAME)
    assert question is None and path == s.doc("selfmod:"+NAME)
    shown = path.read_text()
    assert f"v{v} promote" in shown and "->" in shown and NAME in shown

    # o freezes, then unfreezes (by "control")
    question, said = press(s, "o", "selfmod")
    assert "freeze" in question and "frozen" in said and not lucy_selfmod.enabled()
    loaded(s)
    assert "FROZEN" in dict(s.blocks(s.data, 300))["selfmod"][0]
    question, said = press(s, "o", "selfmod")
    assert "unfreeze" in question and said == "Self-modification enabled" and lucy_selfmod.enabled()

    # r reverts the selected name's newest version to the exact prior value
    loaded(s)
    question, said = press(s, "r", "selfmod:"+NAME)
    assert f"revert {NAME} v{v}" in question and said.startswith(f"Reverted {NAME}")
    assert lucy_selfmod._override(NAME) == original
    assert lucy_selfmod.versions(NAME)[-1]["op"] == "revert"

    # R restores the checkpoint (the promoted value), all or none
    loaded(s)
    question, said = press(s, "R", "selfmod-cp:before-trial")
    assert "restore checkpoint before-trial" in question and NAME in said
    assert lucy_selfmod._override(NAME) == (True, pytest.approx(step_value(0)))
    assert lucy_selfmod.versions(NAME)[-1]["op"] == "restore"


DAY = 86400


QUESTION = "Self-modification: unfreeze it? Trials may promote changes again"


def test_voice_never_reaches_unfreeze():
    """Review I1: a voice never answers a self-modification ⚠ and never presses o on the Self-modification row.
    dashboard_confirm reads @lucy_confirm FIRST (unreadable fails closed); a clipped footer or an earlier ⚠ row on screen
    never hides the marked question; @lucy_owner_only (the console's selected owner-only row) refuses o and the confirm."""
    from unittest import mock
    import lucytop.lucy.mcp as lucy_mcp
    from tests.lucy.test_lucy_mcp import guard_tmux, sent_keys
    clipped = "rows\n⚠ y/n? Self-modif…\n"                                       # a console under ~24 columns
    earlier = "⚠ approve memory m1 (a model-worded ask)?\nrows\n⚠ y/n? Self-modification: unfreeze it?\n"
    calls = []
    for tmux in (guard_tmux(QUESTION, clipped, calls=calls), guard_tmux(QUESTION, earlier, calls=calls),
                 guard_tmux("", clipped, owner="1", calls=calls),                    # mark lost, the row flag still holds
                 guard_tmux("", earlier, calls=calls)):                              # the screen's own ⚠ line names it
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=tmux), mock.patch("time.sleep"):
            out = lucy_mcp.dashboard_confirm("console", QUESTION)
            assert out.startswith("Error") and "commander" in out, out
    for tmux in (guard_tmux(QUESTION, clipped, fail=True, calls=calls), guard_tmux(QUESTION, clipped, owner_fail=True, calls=calls)):
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=tmux), mock.patch("time.sleep"):
            out = lucy_mcp.dashboard_confirm("console", QUESTION)
            assert out.startswith("Error") and "could not be read" in out, out    # fail closed
    # o on the Self-modification row: refused (and unreadable: refused); Down before it is sent, o never
    for keys in ("o", ["Down", "o"], "xo", "a", "x", "A"):   # hotfix: a/x/A on an owner-only Decision row too
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(owner="1", calls=calls)), mock.patch("time.sleep"):
            out = lucy_mcp.dashboard_key("console", keys)
            assert out.startswith("Error") and "commander" in out, (keys, out)
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(owner_fail=True, calls=calls)), mock.patch("time.sleep"):
        assert "could not be read" in lucy_mcp.dashboard_key("console", "o")
    assert [k for k in sent_keys(calls) if k in ("y", "Y", "o", "xo")] == []
    # elsewhere o and an ordinary ⚠ still work for a voice
    calls.clear()
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(calls=calls)), mock.patch("time.sleep"):
        assert lucy_mcp.dashboard_key("console", "o").startswith("OK")
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux("⚠ stop process 12?", "⚠ y/n? stop process 12?\n")), \
            mock.patch("time.sleep"):
        assert lucy_mcp.dashboard_confirm("console", "stop process 12?").startswith("OK")
    assert "toggle" in lucy_keys.OWNER_ROW_REFUSED and lucy_keys.lookup("control", "o") == "toggle"


def test_console_marks_the_owner_only_row():
    from tests.ui.test_console import Tmux, marks_done, settle
    import lucytop.ui.console as console
    s = knowledge.Knowledge()
    assert s.owner_only("selfmod") and s.owner_only("selfmod:"+NAME) and s.owner_only("selfmod-cp:x")
    assert not s.owner_only("mind") and not s.owner_only(None)
    tmux = Tmux()
    c = console.Console(clock=lambda: 0.0, tmux=tmux, sections=[s], pane="%9")
    c.show(s.index)
    settle(c)

    def marks():
        marks_done(c)
        return [a for a in tmux.calls if a[:1] == ("set-option",) and console.OWNER_OPTION in a]
    c.sel[s.index] = "selfmod"
    c.tick()
    assert marks()[-1] == ("set-option", "-p", "-t", "%9", console.OWNER_OPTION, "1")
    c.sel[s.index] = next(k for k in c.rowkeys[s.index] if not s.owner_only(k))
    c.tick()
    assert marks()[-1] == ("set-option", "-pu", "-t", "%9", console.OWNER_OPTION)
