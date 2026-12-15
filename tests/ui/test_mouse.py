"""Owner beta B14-B17 ("the panes should be clickable", "the buttons should all do something", "mouse should scroll",
"same with mouse pad"): the click_map contract of every view (each region has a handler and acts, a destructive hint
still asks), the wheel in every view, the shared SGR decoder cli.read_key coalescing a trackpad's wheel burst, and the
root tmux mouse bindings that keep the wheel out of voices and shells."""
import curses
import json
import threading

import pytest

import lucytop.cli as cli
import lucytop.core.keys as keys
import lucytop.ui.console as console
import lucytop.ui.mindwindow as mw
from tests.ui.test_console import make, settle
from tests.ui.test_mindwindow import ev, events_from

VIEWS = ("console", "mind", "thoughts", "bus")
H, W = 24, 120


def build(kind):
    """(view, draw(), scope) for one view, loaded with a few rows."""
    if kind == "console":
        c, secs = make(["d1", "d2", "d3"])
        settle(c)
        c.secs = secs
        return c, lambda: console.text(c, H, W), "control"
    calls = []
    feed = mw.make(kind, tmux=lambda *a: calls.append(a) or ("Mind" if a[0] == "display-message" else ""), pane="%9",
                   **({"draw": False} if kind == "mind" else {}))
    feed.calls = calls
    if kind == "bus":
        feed.all = True   # * every event: t.* is no routine reading, but not in bus.default_filter's kinds either
        mw.run(feed, threading.Event(), events_from(*(ev(i, f"t.{i}", {"n": i}) for i in range(1, 4))))
    else:
        feed.items.extend(f"line {i}" for i in range(100))
        feed.closable = True
    return feed, lambda: mw.text(feed, H, W), "mind"


def at(view, action):
    row, c0, c1, _ = next(r for r in view.click_map() if r[3] == action)
    return ("mouse", 0, (c0+c1-1)//2, row)


def restore(view, draw):
    """Close whatever a hint opened (help, hold, an input line, a ⚠, a zoom is the pane's) before the next one."""
    if getattr(view, "confirm", None) is not None or getattr(view, "input", None) is not None:
        view.key("\x1b")
    if view.help:
        view.key(curses.KEY_F1)
    if view.held:
        view.key(" ")
    if getattr(view, "raw", False):        # t: the raw view, back to the chat
        view.key("t")
    if getattr(view, "all", True) is False:   # *: the bus as built (every event)
        view.key("*")
    if getattr(view, "detail", None) is not None:
        view.key("\x1b")
    draw()


@pytest.mark.parametrize("kind", VIEWS)
def test_click_map_every_region_acts(kind, tmp_path, monkeypatch):
    """The contract: every region of click_map() names a kind the view dispatches (section, row, key), each hint's key
    is one the view handles, and a click on each region does its action; a destructive hint still asks ⚠ y/n and the
    wheel or a drag never answers it; the e2e dump ($LUCYTOP_CLICK_DUMP) is the same map."""
    import lucytop.ui.popout as popout
    opened = []   # B9: a pop-out never opens a real window here: the door records what it would run
    monkeypatch.setattr(popout, "open_argv", lambda argv, label, **kw: opened.append(list(argv)) or f"opened {label}")
    view, draw, scope = build(kind)
    draw()
    regions = view.click_map()
    assert {a.split(":")[0] for *_, a in regions} == ({"section", "row", "key", "popout"} if kind == "console" else
                                                       {"row", "key"} if kind in ("bus", "thoughts") else {"key"})
    for row, c0, c1, action in regions:
        name, _, arg = action.partition(":")
        assert 0 <= row < H and 0 <= c0 < c1 <= W, action
        if name == "key":
            assert arg == "F1" or keys.lookup(scope, console.KEY_CHARS.get(arg, arg)), action
    dump = tmp_path/"dump"
    dump.mkdir()
    monkeypatch.setenv(console.DUMP_ENV, str(dump))
    console.dump_clicks(view, kind)
    assert [tuple(r) for r in json.loads(next(dump.iterdir()).read_text())["regions"]] == regions
    for action in [a for *_, a in regions if a.startswith("key:") and a not in ("key:Esc", "key:w", "key:c", "key:z")]:
        effect = lambda: (tuple(draw()), view.help, bool(view.held), getattr(view, "input", None),
                          len(getattr(view, "calls", ())), sum(len(x.acted) for x in getattr(view, "secs", ())))
        before = effect()
        view.key(at(view, action))
        assert effect() != before, action   # it acted: the screen, a mode, a tmux call or the section's act
        restore(view, draw)
    if kind == "console":
        view.key(at(view, "section:4"))
        settle(view)
        assert view.current == 4
        draw()
        view.key(at(view, "row:1"))
        assert view.selected() == "b"
        view.key(at(view, "row:1"))   # a second click within ui.mouse.double_click_ms: open
        assert view.secs[4].acted == [("open", "b")]
        view.clock = lambda: 99.0
        view.secs[4].verbs = ("open", "approve")
        draw()
        view.key(at(view, "key:a"))
        assert isinstance(view.confirm, keys.Confirm) and ("approve", "b") not in view.secs[4].acted
        assert not [a for *_, a in view.click_map() if a.startswith("key:")] or draw()[-1].startswith(console.MARK)
        view.key(("mouse", 65, 5, 5))
        view.key(("mouse", 32, 5, 5))
        assert view.confirm is not None
        view.key(("mouse", 0, 5, H-1))
        assert view.confirm is None and ("approve", "b") not in view.secs[4].acted
        draw()
        assert view.key(at(view, "key:Esc")) == "back"
    elif kind == "bus":
        first = next(a for *_, a in regions if a.startswith("row:"))
        view.key(at(view, first))
        assert view.sel == view.groups()[int(first[4:])]["id"] and view.detail is None
        view.key(at(view, first))   # the second click: Enter, the event's JSON
        assert view.detail is not None and "full JSON" in "\n".join(draw())
        view.key(at(view, "key:Esc"))
        assert view.detail is None
    else:
        view.key(at(view, "key:z"))
        view.pool.submit(lambda: None).result(5)
        assert ("resize-pane", "-Z", "-t", "%9") in view.calls
    # B9: the ⧉ chips (key:w in every footer, popout:section in the console's header) open the view in a new window
    for action, want in ((["popout:section", "key:w"], ["--console", "--section", "4"]) if kind == "console" else
                         (["key:w"], ["--mind-pane", kind]),):
        for one in action:
            draw()
            del opened[:]
            if kind == "console":
                view.secs[4].doc = lambda key: None   # a row with no document of its own: w pops the section out
            view.key(at(view, one))
            if kind == "console":
                settle(view)
            else:
                view.pool.submit(lambda: None).result(5)
            assert opened and opened[-1][-len(want):] == want, (one, opened)
    if kind != "console":
        view.close()


@pytest.mark.parametrize("kind", VIEWS)
def test_wheel_scrolls_every_view(kind, monkeypatch):
    """A notch moves ui.mouse.wheel_lines rows, a coalesced burst its .steps notches; sideways is ignored here."""
    real = console.lucy_config.get
    monkeypatch.setattr(console.lucy_config, "get", lambda k, *a: 2 if k == "ui.mouse.wheel_lines" else real(k, *a))
    if kind == "console":
        view, _ = make([f"d{i}" for i in range(30)])
        settle(view)
        pos = lambda: view.rowkeys[0].index(view.selected())
        draw = lambda: console.text(view, H, W)
    else:
        view, draw, _ = build(kind)
        if kind == "bus":
            mw.run(view, threading.Event(), events_from(*(ev(i, f"t.{i}", {}) for i in range(4, 60))))
            pos = lambda: -([g["id"] for g in view.groups()].index(view.sel) if view.sel is not None else len(view.groups()))
        else:
            pos = lambda: -view.offset
            if kind == "mind":
                view.key(curses.KEY_END)   # the Mind pane reads from the top: the wheel scrolls back up from the end
    draw()
    start = pos()
    view.key(("mouse", 65 if kind == "console" else 64, 30, 5))
    one = abs(pos()-start)
    burst = cli.Wheel(("mouse", 65 if kind == "console" else 64, 30, 5))
    burst.steps = 5
    view.key(burst)
    assert one == 2 and abs(pos()-start) == 12, (one, pos(), start)
    view.key(("mouse", 66, 30, 5))
    assert abs(pos()-start) == 12


class Screen:
    """get_wch over queued input; empty raises curses.error like a real screen with nothing pending."""
    def __init__(self, text):
        self.chars, self.wait = list(text), 100
    def timeout(self, ms):
        self.wait = ms
    def get_wch(self):
        if not self.chars:
            raise curses.error("no input")
        return self.chars.pop(0)


def sgr(button, end="M"):
    return f"\x1b[<{button};10;5{end}"


@pytest.mark.parametrize("text, frame_ms, want", [
    (sgr(65)*50+"q", 16, [(65, 50), "q"]),                       # a trackpad burst: one move, the next key kept
    (sgr(65)*5+sgr(64)*2+sgr(67)*3, 16, [(65, 3), (67, 3)]),     # netted per axis
    (sgr(65)+sgr(64), 16, [None]),                               # nets to nothing
    (sgr(0)+sgr(0, "m")+sgr(0), 16, [(0, None), None, (0, None)]),   # clicks (and taps) are never coalesced
    (sgr(65)*3, 0, [(65, 1), (65, 1)]),                          # a zero frame budget: one notch a read
    (sgr(65)*30+sgr(64)+"q", 16, [(65, 29), "q"]),               # B8: a fast flick goes further (29 notches x 8)
])
def test_read_key_coalesces_wheel_bursts(text, frame_ms, want, monkeypatch):
    """.notches is the burst as read; .steps is it accelerated (B8, ui.mouse.acceleration): the notches seen in the
    window pick the curve's multiplier, a change of direction starts over, sideways is never accelerated."""
    import lucytop.ui.scroll as scroll
    cli._queued.clear()
    real = cli.lucy_config.get
    monkeypatch.setattr(cli.lucy_config, "get", lambda k, *a: frame_ms if k == "ui.mouse.frame_ms" else real(k, *a))
    monkeypatch.setattr(scroll, "TRACKER", scroll.Tracker(clock=lambda: 0.0))   # every burst within the window
    assert scroll.accelerate(1, 1) == 1 and scroll.accelerate(29, 29) > 29 and scroll.accelerate(1, 29) > 1   # the shipped curve
    screen, seen = Screen(text), {}
    for expect in want:
        got = cli.read_key(screen)
        if isinstance(expect, tuple):
            button, notches = expect
            assert got[:2] == ("mouse", button) and got[2:] == (9, 4)
            assert (got.notches if notches is not None else isinstance(got, cli.Wheel)) == (notches or False)
            if notches is not None:
                seen = {button: seen.get(button, 0)+notches} if button in (64, 65) else seen
                assert got.steps == (scroll.accelerate(notches, seen[button]) if button in (64, 65) else notches)
        else:
            assert got == expect
    assert screen.wait == 100
    cli._queued.clear()


def test_mouse_bindings_keep_the_wheel_out_of_voices_and_shells(monkeypatch):
    """Security: the wheel reaches only a pane that asked for the mouse (send -M), the leaf pane as arrow keys, and
    anything else (Lucy, Luke, Lazy's zsh) through tmux copy-mode: never arrow keys into a voice or a shell."""
    calls = []
    monkeypatch.setattr(cli, "main_call", lambda *a: calls.append(a) or "")
    cli.bind_keys("%1", "%4")
    assert ("set-option", "-g", "mouse", "on") in calls
    bound = {a[2]: a[3] for a in calls if a[:2] == ("bind-key", "-n")}
    assert bound["MouseDown1Pane"] == "select-pane -t = ; send-keys -M"
    for key, arrow in (("WheelUpPane", "Up"), ("WheelDownPane", "Down")):
        act = bound[key]
        assert act.startswith("if-shell -F '#{||:#{pane_in_mode},#{mouse_any_flag}}' 'send-keys -M'")
        assert cli.LEAF_PANE in act and act.count(arrow) == 1 and f"-N 3 {arrow}" in act
    assert "copy-mode -e" in bound["WheelUpPane"] and "copy-mode" not in bound["WheelDownPane"]


@pytest.mark.parametrize("kind", ("home",)+VIEWS)
def test_paging_keys_move_every_view(kind):
    """B8: PgDn/PgUp a page, End/G the bottom, Home/g the top, in every scrolling view (the grid's focused tile, the
    console's rows, the Mind window's feeds), the same keys everywhere (keys.navigation)."""
    if kind == "home":
        from tests.ui.test_home import make as home_make
        import lucytop.ui.home as home
        view = home_make()
        draw = lambda: home.text(view, 40, 160)
        pos = lambda: view.scroll.get(view.focus, 0)
    elif kind == "console":
        view, _ = make([f"d{i}" for i in range(60)])
        settle(view)
        draw = lambda: console.text(view, H, W)
        pos = lambda: view.rowkeys[0].index(view.selected())
    else:
        view, draw, _ = build(kind)
        if kind == "bus":
            mw.run(view, threading.Event(), events_from(*(ev(i, f"t.{i}", {}) for i in range(4, 80))))
            pos = lambda: [g["id"] for g in view.groups()].index(view.sel) if view.sel is not None else len(view.groups())
        else:
            pos = lambda: -view.offset if kind != "mind" else view.offset
    draw()
    view.key(curses.KEY_END)
    draw()
    bottom = pos()
    view.key(curses.KEY_HOME)
    draw()
    top = pos()
    view.key(curses.KEY_NPAGE)
    draw()
    paged = pos()
    assert top < paged <= bottom, (top, paged, bottom)
    view.key(curses.KEY_PPAGE)
    draw()
    assert pos() == top
    view.key("G")
    draw()
    assert pos() == bottom
    view.key("g")
    draw()
    assert pos() == top
    if kind not in ("home", "console"):
        view.close()
