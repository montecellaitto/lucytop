import re
import unittest
from unittest.mock import patch
import lucytop.lazy.header as lazy_header


class HeaderTests(unittest.TestCase):
    def test_render(self):
        for width,height in [(28,4),(46,6),(46,11),(52,18),(82,18)]:
            rows=lazy_header.layout(width,height)
            self.assertLessEqual(len(rows),height)
            self.assertIn("\033[1;33m",rows[0])
            self.assertIn("\033[1;36m","".join(rows))
            self.assertTrue(all(len(re.sub(r"\033\[[0-9;]*m","",r))<=width for r in rows))
        self.assertIn("Capture paused","".join(lazy_header.layout(82,18,"off")))

    def test_pinned_above_target(self):
        with patch.object(lazy_header.sp,"check_output",side_effect=["82 40","%5"]) as command,patch.object(lazy_header.sp,"run"):
            self.assertEqual(lazy_header.pin("%4","/tmp/test"),"%5")
            split=command.call_args_list[1].args[0]
            self.assertIn("-b",split)
            self.assertEqual(split[split.index("-t")+1],"%4")
            self.assertEqual(split[split.index("-l")+1],"11")


class NarrowHeaderTests(unittest.TestCase):
    def test_rows_fit_without_cutting_words(self):
        strip=lambda r:re.sub(r"\033\[[0-9;]*m","",r)
        vocabulary={"I/O"}
        for mode in ("on","off","local"):
            for height in range(4,19):
                for width in (20,82):
                    vocabulary.update(w for r in lazy_header.layout(width,height,mode) for w in strip(r).split())
        for mode in ("on","off","local"):
            for width in range(20,60):
                for height in range(4,19):
                    for row in lazy_header.layout(width,height,mode):
                        text=strip(row)
                        self.assertLessEqual(len(text),width,(width,height,text))
                        for word in text.split():
                            self.assertIn(word,vocabulary,(width,height,text))


# ---- B19: the compact Lazy pane (one pane, its header on the border, grows while active, companions optional)
import pytest
import lucytop.lazy.terminal as lazy_terminal


@pytest.mark.parametrize("args,rc,state", [(["--draft"], 0, "review"), (["--draft", "--reply"], 12, "reply"),
                                           (["--draft"], 1, "ready"), (["--draft"], 13, "ready"), (["--draft"], 10, None),
                                           (["--event", "Approved"], 0, "ready"), (["--event", "Exit"], 0, "ready"),
                                           (["--clear"], 0, "ready"), (["--status"], 0, None)])
def test_state_follows_the_helper_exit_codes(args, rc, state, tmp_path):
    """The helper's exit codes (unchanged) decide the pane's state; announce() writes the header and resizes the pane to
    rows() once per change, never on an unchanged state, and never resizes a zoomed window."""
    calls = []
    def tmux(*a):
        calls.append(a)
        return "50 0" if a[0] == "display-message" else ""
    real = lazy_header.announce
    with patch.object(lazy_header, "announce", wraps=lambda s, f: real(s, f, "%4", tmux)) as said:
        lazy_terminal._state_after(args, rc, tmp_path)
    assert [c.args[0] for c in said.call_args_list] == ([state] if state else [])
    if state:
        assert ("set-option", "-p", "-t", "%4", lazy_header.LIVE_TITLE, lazy_header.title(state)) in calls
        assert ("resize-pane", "-t", "%4", "-y", str(lazy_header.rows(51, state)-2)) in calls
        calls.clear()
        assert real(state, tmp_path, "%4", tmux) is False and calls == []   # unchanged: no tmux call
        other = "answering" if state != "answering" else "ready"
        zoomed = lambda *a: calls.append(a) or ("50 1" if a[0] == "display-message" else "")
        assert real(other, tmp_path, "%4", zoomed)
        assert not [c for c in calls if c[0] == "resize-pane"]


@pytest.mark.parametrize("on", [False, True])
def test_companions_are_optional(on, tmp_path, monkeypatch):
    """ui.lazy.companions off (default): native() makes no feed and no banner pane and prints no banner (the header is
    the border); on: both, as before. The relay itself is not touched."""
    get = lazy_terminal.lucy_config.get
    monkeypatch.setattr(lazy_terminal.lucy_config, "get", lambda k: on if k == "ui.lazy.companions" else get(k))
    monkeypatch.setenv("TMUX_PANE", "%4")
    monkeypatch.setenv("LUCY_DASHBOARD", "1")
    seen = {}
    monkeypatch.setattr(lazy_terminal, "terminal_relay", lambda root, env: seen.update(env) or 0)
    monkeypatch.setattr(lazy_terminal, "restore_history", lambda root: None)
    monkeypatch.setattr(lazy_header, "announce", lambda *a, **k: seen.setdefault("announced", a[0]))
    monkeypatch.setattr(lazy_header, "pin", lambda pane, root: "%6")
    splits = []
    monkeypatch.setattr(lazy_terminal.sp, "check_output", lambda argv, **k: splits.append(argv) or "%5")
    monkeypatch.setattr(lazy_terminal.sp, "run", lambda *a, **k: None)
    lazy_terminal.native(str(tmp_path))
    assert bool(splits) == on and seen["announced"] == "ready"
    assert seen["LUCY_HEADER"] == ("%6" if on else "border") and seen["LUCY_ZOOM_KEY"]
