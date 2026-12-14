"""B9 pop-out (ui/popout.py): every target's door and the tmux pane move, with fakes only (never a real window)."""
import pytest

import lucytop.ui.popout as popout


class Tmux:
    """A fake tmux: the session options of a layout, panes by session, and the calls made."""
    def __init__(self, panes):
        self.panes, self.opts, self.calls = dict(panes), {}, []   # pane -> session
    def __call__(self, *a):
        self.calls.append(a)
        if a[0] == "show-options" and a[-1] == "main":
            return "@lucy_C %5\n@lucy_Home %1\n@lucy_ctl_console %3\n@lucy_ctl_section 6"
        if a[:2] == ("show-options", "-qv"):
            return self.opts.get((a[3], a[4]), "6" if a[4] == "@lucy_ctl_section" else "")
        if a[0] == "new-session":
            self.panes["%90"] = a[a.index("-s")+1]
            return "%90"
        if a[0] == "set-option" and a[1] == "-t":
            self.opts[(a[2], a[3])] = a[4]
        if a[0] == "swap-pane":
            s, t = a[a.index("-s")+1], a[a.index("-t")+1]
            self.panes[s], self.panes[t] = self.panes[t], self.panes[s]
        if a[0] == "kill-session":
            self.panes = {p: s for p, s in self.panes.items() if s != a[-1]}
        if a[0] == "display-message":
            pane = a[a.index("-t")+1]
            if pane not in self.panes:
                return ""
            return self.panes[pane] if a[-1] == "#{session_name}" else pane
        return ""


@pytest.mark.parametrize("target, tail", [
    ("home", ["--home"]), ("panel:resources", ["--panel", "resources"]), ("connections", ["--connections"]),
    ("logs", ["--system-log"]), ("classic", ["--overview"]), ("console:4", ["--console", "--section", "4"]),
    ("mind:bus", ["--mind-pane", "bus"]), ("pane:%3", ["--console", "--section", "6"]), ("pane:%1", ["--home"]),
    ("pane:%5", None), ("nothing", ValueError)])
def test_popout_doors(target, tail, monkeypatch, tmp_path):
    """A curses view opens a second viewer (its CLI entry, the copy's LUCYTOP_* and HOME exported); a program in a
    pane (Lucy) moves into its own session by swap-pane with a placeholder (main's layout untouched), attached in the
    new window, and --popout-return swaps it back and kills the session."""
    opened = []
    opener = lambda argv, label, **kw: opened.append(list(argv)) or f"opened {label}"
    tmux = Tmux({"%1": "main", "%3": "main", "%5": "main"})
    if tail is ValueError:
        with pytest.raises(ValueError):
            popout.view_argv(target)
        return
    if not target.startswith("pane:"):
        argv = popout.view_argv(target)
        assert argv[-len(tail):] == tail and argv[1].endswith("lucytop.py")
        monkeypatch.setenv("LUCYTOP_SOCKET", "lt-scratch")
        text = popout.script(argv, {"HOME": str(tmp_path), "LUCYTOP_SOCKET": "lt-scratch", "SECRET": "x"})
        assert f"export HOME={tmp_path}\n" in text and "export LUCYTOP_SOCKET=lt-scratch\n" in text and "SECRET" not in text
        assert text.rstrip().endswith(" ".join(tail))
        return
    said = popout.popout(target[5:], tmux, opener)
    if tail is not None:
        assert opened[-1][-len(tail):] == tail and not [c for c in tmux.calls if c[0] == "swap-pane"]
        return
    name = tmux.panes["%5"]
    assert name.startswith("pop-C-") and tmux.panes["%90"] == "main" and said.startswith("opened Lucy")
    assert opened[-1][-3:] == ["attach-session", "-t", name]
    assert any(c[:3] == ("set-hook", "-t", name) and "--popout-return" in c[-1] for c in tmux.calls)
    assert not [c for c in tmux.calls if c[0] in ("resize-pane", "resize-window", "kill-pane")]   # main's size untouched
    assert popout.popout("%5", tmux, opener) == "already in its own window"
    assert popout.returned(name, tmux) == "back in its place"
    assert tmux.panes["%5"] == "main" and "%90" not in tmux.panes and tmux.calls[-1] == ("kill-session", "-t", name)
    with pytest.raises(ValueError):
        popout.returned("main", tmux)   # only a pop-out session is ever killed
