"""Owner beta B14-B17 ("the panes should be clickable", "mouse should scroll", "same with mouse pad"): the shared SGR
decoder cli.read_key coalesces a trackpad's wheel burst into one move per frame, and the root tmux mouse bindings keep
the wheel out of voices and shells."""
import curses
import time

import lucytop.cli as cli


class Screen:
    """get_wch over queued input; with timeout 0 (or the queue empty) raises curses.error like a real screen."""
    def __init__(self, text):
        self.chars, self.wait = list(text), 100
    def timeout(self, ms):
        self.wait = ms
    def get_wch(self):
        if not self.chars:
            raise curses.error("no input")
        return self.chars.pop(0)


def sgr(button, x=10, y=5, end="M"):
    return f"\x1b[<{button};{x};{y}{end}"


def reads(screen, n=10):
    out = []
    for _ in range(n):
        try:
            out.append(cli.read_key(screen))
        except curses.error:
            break
    return out


def test_wheel_burst_is_one_move_with_its_steps():
    cli._queued.clear()
    screen = Screen(sgr(65)*50+"q")
    got = reads(screen)
    assert got[0] == ("mouse", 65, 9, 4) and isinstance(got[0], cli.Wheel) and got[0].steps == 50
    assert got[1] == "q" and screen.wait == 100   # the key after the burst is kept, the wait restored


def test_wheel_burst_nets_directions_and_splits_axes():
    cli._queued.clear()
    got = reads(Screen(sgr(65)*5+sgr(64)*2+sgr(67)*3))
    assert got[0] == ("mouse", 65, 9, 4) and got[0].steps == 3
    assert got[1] == ("mouse", 67, 9, 4) and got[1].steps == 3
    cli._queued.clear()
    assert reads(Screen(sgr(65)+sgr(64)))[0] is None   # a burst that nets to nothing moves nothing


def test_clicks_are_never_coalesced():
    cli._queued.clear()
    got = reads(Screen(sgr(0)+sgr(0, end="m")+sgr(0)))
    assert got[0] == ("mouse", 0, 9, 4) and not isinstance(got[0], cli.Wheel)
    assert got[1] is None and got[2] == ("mouse", 0, 9, 4)   # a release decodes to nothing, a tap is a click


def test_wheel_burst_stops_at_the_frame_budget(monkeypatch):
    cli._queued.clear()
    real = cli.lucy_config.get
    monkeypatch.setattr(cli.lucy_config, "get", lambda k, *a: 0 if k == "ui.mouse.frame_ms" else real(k, *a))
    got = reads(Screen(sgr(65)*3), 2)
    assert got[0].steps == 1   # a zero budget: one notch a read, never a backlog walked at once


def test_mouse_bindings_keep_the_wheel_out_of_voices_and_shells():
    acts = cli.mouse_actions()
    assert acts["MouseDown1Pane"] == "select-pane -t = ; send-keys -M"   # a click focuses the pane under it
    for key, arrow in (("WheelUpPane", "Up"), ("WheelDownPane", "Down")):
        act = acts[key]
        assert act.startswith("if-shell -F '#{||:#{pane_in_mode},#{mouse_any_flag}}' 'send-keys -M'")
        assert cli.LEAF_PANE in act and f"-N 3 {arrow}" in act   # arrows only to the leaf pane
        assert act.count(arrow) == 1
    assert "copy-mode -e" in acts["WheelUpPane"] and "copy-mode" not in acts["WheelDownPane"]


def test_bind_keys_sets_mouse_on_and_the_bindings(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "main_call", lambda *a: calls.append(a) or "")
    cli.bind_keys("%1", "%4")
    assert ("set-option", "-g", "mouse", "on") in calls
    bound = {a[2] for a in calls if a[:2] == ("bind-key", "-n")}
    assert {"MouseDown1Pane", "WheelUpPane", "WheelDownPane", "MouseDown1Border"} <= bound
