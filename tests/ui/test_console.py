"""Lucy Control console (plan 36 Task 3): sections by digit, F8 opening, rows bound by key, the shared ⚠ guard, goldens."""
import curses
import os
import sys
import threading
from concurrent.futures import Future
from pathlib import Path

import pytest

import lucytop.core.keys as keys
import lucytop.ui.console as console
import lucytop.ui.sections as sections
from tests.ui.helpers import drive_view

GOLDEN = Path(__file__).resolve().parents[1]/"fixtures"/"console"
SIZES = {"full": (30, 120), "laptop": (24, 90), "narrow": (14, 48)}
NAMES = ["Decisions", "Running", "Activity", "AI", "Models·GPU", "Context", "Knowledge", "Settings", "Plans"]


class FakeSection:
    def __init__(self, index, name, data=()):
        self.index, self.name, self.data, self.acted, self.loads = index, name, list(data), [], 0
        self.answer = None   # what act() returns
    def load(self, pool):
        self.loads += 1
        return pool.submit(lambda: list(self.data))
    def lines(self, data, w, sel):
        return [f"{len(data)} rows"]+[(("▸ " if k == sel else "  ")+f"row {k}", "select" if k == sel else "norm") for k in data]
    def rows(self, data):
        return list(data)
    def act(self, verb, key):
        self.acted.append((verb, key))
        return self.answer
    def doc(self, key):
        return Path("/dev/null")


class Tmux:
    """A tmux callable on the pool: answers show-options with the last section, records set-option."""
    def __init__(self, last=""):
        self.last, self.calls = last, []
    def __call__(self, *args):
        self.calls.append(args)
        return self.last if args[0] == "show-options" else ""


def make(decisions=(), last="", tmux=None):
    secs = [FakeSection(i, n, decisions if i == 0 else ["a", "b", "c"]) for i, n in enumerate(NAMES)]
    c = console.Console(clock=lambda: 0.0, tmux=tmux or Tmux(last), sections=secs)
    return c, secs


def settle(c, rounds=20):
    """Tick until the console's background work (loads, tmux) has finished and been swapped in."""
    from tests.ui.helpers import settled
    c.tick()
    for _ in range(rounds):
        if not c.pending:
            break
        settled(c)
        c.tick()


def test_digits_switch_sections():
    tmux = Tmux()
    c, secs = make(["d1"], tmux=tmux)
    settle(c)
    c.key("3")
    settle(c)
    assert c.current == 3 and secs[3].loads == 1
    assert ("set-option", "-t", "main", "@lucy_ctl_section", "3") in tmux.calls   # remembered for the next F8
    assert "AI" in console.text(c, 24, 90)[0]
    c2 = console.Console(clock=lambda: 0.0, tmux=Tmux(), sections=secs[:5])
    c2.key("7")   # not registered: stays, says so
    assert c2.current == 0 and "7" in c2.message[0]


def test_f8_opens_decisions_when_nonempty():
    c, _ = make(["d1", "d2"], last="5")
    c.open_section()
    settle(c)
    assert c.current == 0
    c, _ = make([], last="5")
    c.open_section()
    settle(c)
    assert c.current == 5   # Decisions empty: the last section used (@lucy_ctl_section)
    c, _ = make([], last="")
    c.open_section()
    settle(c)
    assert c.current == 0   # nothing remembered: the first section


def test_selection_bound_by_key_after_reload():
    c, secs = make(["d1"])
    c.key("2")
    settle(c)
    c.key(curses.KEY_DOWN)
    assert c.selected() == "b"
    secs[2].data = ["x", "b", "a", "c"]   # reordered and grown: the selection follows the key, not the position
    c.reload()
    settle(c)
    assert c.selected() == "b"
    secs[2].data = ["c", "x", "a"]        # b gone: the next surviving row after it in the old order (x b a c)
    c.reload()
    settle(c)
    assert c.selected() == "a"
    c.key(curses.KEY_UP)
    assert c.selected() == "x"


def test_confirm_guard_shared():
    c, secs = make(["d1", "d2"])
    settle(c)
    c.key(curses.KEY_DOWN)
    c.key("x")   # reject: destructive, so a ⚠ y/n before act runs
    assert secs[0].acted == [] and isinstance(c.confirm, keys.Confirm)
    bottom = console.text(c, 24, 90)[-1]
    import lucytop.lucy.mcp as lucy_mcp
    assert lucy_mcp.CONFIRMING.search(bottom)   # the MCP guard sees it and refuses y, clicks and Q
    c.key("n")
    assert secs[0].acted == [] and c.confirm is None
    for verb_key in ("x", "a", "A", "g", "s", "u"):
        c.key(verb_key)
        assert secs[0].acted == [] and c.confirm is not None, verb_key
        c.key("\x1b")
    c.key("x")
    c.key("y")
    assert secs[0].acted == [("reject", "d2")]
    # the section's own Confirm for a destructive verb is not asked twice: the owner already said y
    ran = []
    secs[0].answer = keys.Confirm("⚠ Reject #2?", lambda: ran.append(1))
    c.key("x")
    c.key("Y")
    assert ran == [1]
    # a non-destructive verb whose row confirms today (o on/off) still shows that Confirm and waits for y
    secs[0].answer = keys.Confirm("⚠ Turn it off?", lambda: ran.append(2))
    c.key("o")
    assert ran == [1] and c.confirm is secs[0].answer
    c.key("y")
    assert ran == [1, 2]
    # Home and Console share one guard: the same Confirm type and answer()
    assert console.keys is keys


def test_act_future_tracked_and_section_reloaded():
    c, secs = make(["d1"])
    settle(c)
    before = secs[0].loads
    done = Future()
    secs[0].answer = done
    c.key("e")   # edit: not destructive, runs at once and returns a Future
    assert any(slot[0] == "work" for slot in c.pending)
    done.set_result("saved")
    settle(c)
    assert c.message[0] == "saved" and secs[0].loads == before+1


def test_registry_discovers_section_modules(tmp_path, monkeypatch):
    pkg = tmp_path/"fake_sections"
    pkg.mkdir()
    (pkg/"__init__.py").write_text("")
    (pkg/"alpha.py").write_text("name='Alpha'\nindex=1\n"+"".join(f"def {f}(*a): pass\n" for f in ("load", "lines", "rows", "act", "doc")))
    (pkg/"beta.py").write_text("class B:\n    name='Beta'\n    index=0\n"+"".join(f"    def {f}(self,*a): pass\n" for f in ("load", "lines", "rows", "act", "doc"))+"SECTION=B()\n")
    (pkg/"_helper.py").write_text("x=1\n")
    (pkg/"broken.py").write_text("raise ImportError('nope')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    found, problems = sections.discover("fake_sections")
    assert [(s.index, s.name) for s in found] == [(0, "Beta"), (1, "Alpha")]
    assert any("broken" in p for p in problems)
    assert isinstance(sections.REGISTRY, list)   # the package's own sections (Set S modules), discovered lazily


def test_view_loop_draws_and_keys():
    c, secs = make(["d1"])
    screen = drive_view(c, [None, "1", None, curses.KEY_DOWN, None], view=lambda s, r: console.view(s, r, c))
    assert c.current == 1 and c.selected() == "b"
    assert any("Running" in t for t in screen.text)


def test_destructive_question_comes_from_the_section_without_acting():
    """The ⚠ repeats the section's exact item text (Decisions: id, kind, title, risk, h:<hash>), asked before act."""
    c, secs = make(["d1", "d2"])
    settle(c)
    asked = []
    exact = "⚠ Reject #7 draft “prompt lazy_answer” · safe · h:3f2a91?"
    secs[0].question = lambda verb, key: asked.append((verb, key)) or exact
    c.key("x")
    assert asked == [("reject", "d1")] and secs[0].acted == []
    assert c.confirm.text == exact and console.text(c, 24, 90)[-1].startswith(console.MARK+exact.removeprefix("⚠ "))
    c.key("y")
    assert secs[0].acted == [("reject", "d1")]
    c.key("o")   # not destructive: no question asked, act runs at once
    assert asked == [("reject", "d1")] and secs[0].acted[-1] == ("toggle", "d1")
    del secs[0].question   # a section without the hook: the generic text
    c.key("a")
    assert c.confirm.text == "⚠ approve: Decisions · d1?" and secs[0].acted[-1] == ("toggle", "d1")
    c.key("n")
    secs[0].question = lambda verb, key: 1/0   # a failing hook never acts and falls back to the generic text
    c.key("x")
    assert c.confirm.text == "⚠ reject: Decisions · d1?" and secs[0].acted[-1] == ("toggle", "d1")


def test_key_notice_shown(monkeypatch):
    c, _ = make(["d1"])
    monkeypatch.setattr(keys, "notice", lambda: "ui.keys is malformed: built-in keys in use")
    assert "built-in keys in use" in console.text(c, 24, 120)[0]
    c.key(curses.KEY_F1)
    assert any("built-in keys in use" in line for line in console.text(c, 24, 120)[1:4])


@pytest.mark.parametrize("size", sorted(SIZES))
def test_console_golden_sizes(size):
    c, _ = make(["d1", "d2", "d3"])
    settle(c)
    got = "\n".join(console.text(c, *SIZES[size])).rstrip()+"\n"
    path = GOLDEN/f"console_{size}.txt"
    if os.environ.get("LUCYTOP_RECORD_GOLDEN"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(got)
    assert got == path.read_text()


def test_leaf_follows_selection_and_takes_enter_and_edit_results():
    """Plan 36 T10: moving the selection makes the leaf pane follow the row's document; a verb whose result is a
    document (Enter) shows it there; e edits it there, saved through the section."""
    class Leaf:
        def __init__(self):
            self.followed, self.edits = [], []
        def follow(self, path):
            self.followed.append(path)
        def edit(self, path, save):
            self.edits.append((path, save))
    leaf = Leaf()
    secs = [FakeSection(i, n, ["a", "b", "c"]) for i, n in enumerate(NAMES)]
    c = console.Console(clock=lambda: 0.0, tmux=Tmux(), sections=secs, leaf=leaf)
    settle(c)
    c.key(curses.KEY_DOWN)
    assert leaf.followed == [Path("/dev/null")]
    for verb, answer in (("\n", Path("/tmp/view.md")), ("e", Path("/tmp/edit.md"))):
        done = Future()
        secs[0].answer = done
        secs[0].save = lambda key, text: "saved"
        c.key(verb)
        done.set_result(answer)
        settle(c)
    assert leaf.followed[-1] == Path("/tmp/view.md")
    assert [p for p, _ in leaf.edits] == [Path("/tmp/edit.md")] and leaf.edits[0][1]("x") == "saved"


def test_click_section_and_row():
    """Plan 36 T11: a click in the section list opens that section; a click on a row selects it (the leaf follows);
    a second click on the selected row within ui.mouse.double_click_ms opens it (Enter)."""
    now = [0.0]
    c, secs = make(["d1", "d2"])
    c.clock = lambda: now[0]
    settle(c)
    console.text(c, 24, 90)
    c.key(("mouse", 0, 2, 1+c.order.index(3)))
    settle(c)
    assert c.current == 3
    lines = console.text(c, 24, 90)
    y = next(i for i, line in enumerate(lines) if "row b" in line)
    c.key(("mouse", 0, 40, y))
    assert c.selected() == "b"
    now[0] += 0.1
    done = Future()
    secs[3].answer = done
    c.key(("mouse", 0, 41, y))
    assert secs[3].acted == [("open", "b")]
    done.set_result("ok")
    settle(c)
    now[0] += 5
    c.key(("mouse", 0, 40, 0))             # the header line: nothing happens
    assert c.current == 3 and c.selected() == "b"


# ---- final review C-1: the confirm guard does not depend on the clipped footer
LONG = "⚠ Approve #12 ✎ draft: “prompt lazy_answer: tighten the plan stage wording for the Lazy reply” (spends, h:3f2a91c4)?"


def long_confirm(pane="%9"):
    tmux = Tmux()
    secs = [FakeSection(i, n, ["d1", "d2"] if i == 0 else ["a"]) for i, n in enumerate(NAMES)]
    c = console.Console(clock=lambda: 0.0, tmux=tmux, sections=secs, pane=pane)
    settle(c)
    secs[0].question = lambda verb, key: LONG
    c.key("a")
    assert isinstance(c.confirm, keys.Confirm)
    return c, tmux


def marks_done(c):
    c.marks.submit(lambda: None).result(5)


def test_confirm_sets_and_clears_the_pane_option():
    c, tmux = long_confirm()
    marks_done(c)
    sets = [a for a in tmux.calls if a[:1] == ("set-option",) and "@lucy_confirm" in a]
    assert sets[-1][:5] == ("set-option", "-p", "-t", "%9", "@lucy_confirm") and "Approve #12" in sets[-1][5]
    assert len(sets[-1][5]) <= console.CONFIRM_CAP
    c.key("n")
    marks_done(c)
    sets = [a for a in tmux.calls if a[:1] == ("set-option",) and "@lucy_confirm" in a]
    assert sets[-1] == ("set-option", "-pu", "-t", "%9", "@lucy_confirm")


@pytest.mark.parametrize("width", [48, 60, 80, 100])
def test_confirm_marker_is_never_clipped(width):
    import lucytop.lucy.mcp as lucy_mcp
    c, _ = long_confirm()
    bottom = console.text(c, 24, width)[-1]
    assert bottom.startswith(console.MARK) and lucy_mcp.CONFIRMING.search(bottom), bottom


# ---- final review I-1: = (set) and / (find) open an input line, prefilled from initial()
@pytest.fixture
def fresh_config():
    import lucytop.core.config as lucy_config
    lucy_config.reset()
    yield lucy_config
    lucy_config.reset()


def typed(c, text):
    for ch in text:
        c.key(ch)


def real(section, tmux=None):
    c = console.Console(clock=lambda: 0.0, tmux=tmux or Tmux(), sections=[section])
    c.show(section.index)
    settle(c)
    return c


def test_settings_quick_edit_end_to_end(fresh_config):
    from lucytop.ui.sections import settings
    key = "lucytop.yaml:collector.floor_seconds"
    c = real(settings.Settings())
    c.sel[7] = key
    c.key("=")
    assert c.input is not None and c.input[2] == str(fresh_config.get("collector.floor_seconds"))
    assert "floor_seconds" in console.text(c, 24, 100)[-1]
    for _ in range(len(c.input[2])):
        c.key(curses.KEY_BACKSPACE)
    typed(c, "123")
    c.key("\n")
    assert c.input is None
    settle(c)
    assert "saved collector.floor_seconds = 123" in c.message[0]
    fresh_config.reset()
    assert float(fresh_config.get("collector.floor_seconds")) == 123
    c.key("=")
    c.key("\x1b")   # Esc cancels: nothing saved
    assert c.input is None and c.message[0] == "cancelled"


def test_ai_model_set_end_to_end(monkeypatch, fresh_config):
    import lucytop.ui.control as ctl
    from lucytop.ui.sections import ai
    profile = {"name": "lazy_answer", "provider": "claude", "model": "sonnet", "fallbacks": [], "problems": []}
    monkeypatch.setattr(ctl, "ai_data", lambda: {"profiles": [profile], "providers": [], "calls": []})
    c = real(ai.AI())
    c.sel[3] = "profile:lazy_answer"
    c.key("=")
    assert c.input[2] == "sonnet"
    for _ in range(6):
        c.key("\x7f")
    typed(c, "haiku")
    c.key("\n")
    settle(c)
    assert "saved llm.profiles.lazy_answer.model = haiku" in c.message[0]
    fresh_config.reset()
    assert fresh_config.get("llm.profiles.lazy_answer.model") == "haiku"


def test_settings_find_filters_rows_and_esc_clears(fresh_config):
    from lucytop.ui.sections import settings
    c = real(settings.Settings())
    every = list(c.rowkeys[7])
    c.key("/")
    assert c.input is not None and c.input[2] == ""
    typed(c, "floor_seconds")
    assert c.rowkeys[7] == ["lucytop.yaml:collector.floor_seconds"] and c.selected() == "lucytop.yaml:collector.floor_seconds"
    c.key("\n")   # Enter keeps the filter
    assert c.input is None and c.rowkeys[7] == ["lucytop.yaml:collector.floor_seconds"]
    c.key("/")
    assert c.input[2] == "floor_seconds"
    c.key("\x1b")   # Esc clears it
    assert c.input is None and c.rowkeys[7] == every


def test_input_line_marks_the_pane_option(fresh_config):
    """seam 5 I-1: while = (or /) types, @lucy_input names the verb, so MCP never types into or saves a value line."""
    from lucytop.ui.sections import settings
    tmux = Tmux()
    c = console.Console(clock=lambda: 0.0, tmux=tmux, sections=[settings.Settings()], pane="%9")
    c.show(7)
    settle(c)
    c.sel[7] = "lucytop.yaml:collector.floor_seconds"
    c.key("=")
    marks_done(c)
    marks = [a for a in tmux.calls if a[:1] == ("set-option",) and console.INPUT_OPTION in a]
    assert marks[-1] == ("set-option", "-p", "-t", "%9", console.INPUT_OPTION, "set")
    c.key("\x1b")
    marks_done(c)
    marks = [a for a in tmux.calls if a[:1] == ("set-option",) and console.INPUT_OPTION in a]
    assert marks[-1] == ("set-option", "-pu", "-t", "%9", console.INPUT_OPTION)


@pytest.mark.parametrize("width", [40, 80, 160])
def test_failed_input_mark_fails_closed_in_mcp(fresh_config, width):
    """@lucy_input fail-closed: the console's mark write fails (tried MARK_TRIES times), so the option stays unset;
    MCP's dashboard_key still sees the open = line on screen and refuses to type or save into it."""
    from unittest import mock
    import lucytop.lucy.mcp as lucy_mcp
    from lucytop.ui.sections import settings
    tries = []

    def tmux(*a):
        if a[0] == "set-option" and console.INPUT_OPTION in a:
            tries.append(a)
            raise RuntimeError("tmux timed out")
        return ""
    c = console.Console(clock=lambda: 0.0, tmux=tmux, sections=[settings.Settings()], pane="%9")
    c.show(7)
    settle(c)
    c.sel[7] = "lucytop.yaml:collector.floor_seconds"
    c.key("=")
    marks_done(c)
    assert c.input is not None and len([a for a in tries if "set" in a]) == console.MARK_TRIES
    screen = "\n".join(console.text(c, 24, width))+"\n"
    calls = []

    def fake(*a):
        calls.append(a)
        if a[0] == "show-options":
            return "%2\n" if "ctl" in a[-1] else "\n"   # @lucy_input and @lucy_confirm: unset
        return screen if a[0] == "capture-pane" else ""
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=fake), mock.patch("time.sleep"):
        for keys in ("Enter", "1", "BSpace"):
            assert "value line" in lucy_mcp.dashboard_key("console", keys), keys
    assert not [a for a in calls if a[0] == "send-keys"]


# ---- owner beta B14/B15: every region of the click map has a handler; each kind of region does its action
def region_center(region):
    row, c0, c1, action = region
    return ("mouse", 0, (c0+c1-1)//2, row)


def test_click_map_every_region_has_a_handler():
    import lucytop.ui.sections as lucy_sections
    real = {s.index: s for s in lucy_sections.registry()}
    for index, sec in real.items():   # every real section names verbs the grammar binds to a key
        assert sec.verbs and all(console.verb_key(v) for v in sec.verbs), sec.name
        assert all(v in keys.VERBS for v in sec.verbs), sec.name
    c, secs = make(["d1", "d2"])
    settle(c)
    console.text(c, 24, 120)
    kinds = {a.split(":")[0] for *_, a in c.click_map()}
    assert kinds == {"section", "row", "key"}
    for row, c0, c1, action in c.click_map():
        assert 0 <= row < 24 and 0 <= c0 < c1 <= 120, action
        kind, _, arg = action.partition(":")
        if kind == "key":   # a hint's key is one the console handles: a verb of the table, or F1
            assert arg == "F1" or keys.lookup("control", console.KEY_CHARS.get(arg, arg)), arg


def test_click_each_kind_of_region():
    now = [0.0]
    c, secs = make(["d1", "d2"])
    c.clock = lambda: now[0]
    settle(c)
    console.text(c, 24, 120)
    sec4 = next(r for r in c.click_map() if r[3] == "section:4")
    c.key(region_center(sec4))
    settle(c)
    assert c.current == 4
    console.text(c, 24, 120)
    row1 = next(r for r in c.click_map() if r[3] == "row:1")
    c.key(region_center(row1))
    assert c.selected() == "b"
    now[0] += 0.1
    c.key(region_center(row1))   # double click: open
    assert secs[4].acted == [("open", "b")]
    now[0] += 5
    console.text(c, 24, 120)
    hold = next(r for r in c.click_map() if r[3] == "key:Space")
    c.key(region_center(hold))
    assert c.held
    console.text(c, 24, 120)
    help_ = next(r for r in c.click_map() if r[3] == "key:F1")
    c.key(region_center(help_))
    assert c.help
    console.text(c, 24, 120)
    back = next(r for r in c.click_map() if r[3] == "key:Esc")
    c.key(region_center(back))          # closes help first
    assert not c.help
    console.text(c, 24, 120)
    assert c.key(region_center(next(r for r in c.click_map() if r[3] == "key:Esc"))) == "back"


def test_footer_hint_of_a_destructive_verb_asks_first():
    c, secs = make(["d1"])
    secs[0].verbs = ("open", "approve")
    settle(c)
    console.text(c, 24, 120)
    approve = next(r for r in c.click_map() if r[3] == "key:a")
    c.key(region_center(approve))
    assert isinstance(c.confirm, keys.Confirm) and secs[0].acted == []
    assert console.text(c, 24, 120)[-1].startswith(console.MARK)
    assert not [r for r in c.click_map() if r[3].startswith("key:")]   # no hints while the ⚠ shows
    c.key(("mouse", 65, 5, 5))      # the wheel never answers a ⚠
    assert c.confirm is not None
    c.key(("mouse", 0, 5, 23))      # a click cancels, as any other key
    assert c.confirm is None and secs[0].acted == []


def test_wheel_moves_the_selection_by_wheel_lines_and_steps(monkeypatch):
    real = console.lucy_config.get
    monkeypatch.setattr(console.lucy_config, "get", lambda k, *a: 2 if k == "ui.mouse.wheel_lines" else real(k, *a))
    c, secs = make([f"d{i}" for i in range(30)])
    settle(c)
    console.text(c, 24, 120)
    c.key(("mouse", 65, 30, 5))
    assert c.selected() == "d2"
    import lucytop.cli as cli
    burst = cli.Wheel(("mouse", 65, 30, 5))
    burst.steps = 5
    c.key(burst)
    assert c.selected() == "d12"
    c.key(("mouse", 64, 30, 5))
    assert c.selected() == "d10"
    c.key(("mouse", 66, 30, 5))     # sideways: nothing here is wider than the pane
    assert c.selected() == "d10"


def test_click_dump_only_with_the_env_folder(tmp_path, monkeypatch):
    import json
    tmp_path = tmp_path/"dump"
    tmp_path.mkdir()
    c, _ = make(["d1"])
    c.pane = "%7"
    settle(c)
    console.text(c, 24, 120)
    monkeypatch.delenv(console.DUMP_ENV, raising=False)
    console.dump_clicks(c, "console")
    assert not list(tmp_path.iterdir())
    monkeypatch.setenv(console.DUMP_ENV, str(tmp_path))
    console.dump_clicks(c, "console")
    got = json.loads((tmp_path/"click-7.json").read_text())
    assert got["kind"] == "console" and got["selected"] == 0 and [tuple(r) for r in got["regions"]] == c.click_map()


def test_row_regions_follow_headings_and_groups():
    """Rows under headings, between groups and above a filter line: each row region is the line its row is drawn on
    (found by where its ▶ lands), so a click selects the row under the pointer."""
    class Grouped(FakeSection):
        looked = set()
        def lines(self, data, w, sel):
            self.looked.add(sel)   # like Decisions: drawing a row selected marks it looked at
            out = ["Open"]
            for k in data:
                if k == "c":
                    out.append(("Recent", "head"))
                out.append((("▶ " if k == sel else "  ")+f"row {k}", "select" if k == sel else "norm"))
            return out+[("  / filter", "dim")]
    secs = [Grouped(i, n, ["a", "b", "c", "d"]) if i == 0 else FakeSection(i, n, ["a"]) for i, n in enumerate(NAMES)]
    c = console.Console(clock=lambda: 0.0, tmux=Tmux(), sections=secs)
    settle(c)
    Grouped.looked.clear()
    lines = console.text(c, 24, 90)
    assert Grouped.looked == {"a"}   # the map's drawing left no rows marked looked
    rows = {a: r for r, c0, c1, a in c.click_map() if a.startswith("row:")}
    for i, k in enumerate("abcd"):
        assert f"row {k}" in lines[rows[f"row:{i}"]], (k, rows)
    assert len(rows) == 4
    c.key(("mouse", 0, 40, rows["row:2"]))
    assert c.selected() == "c"
