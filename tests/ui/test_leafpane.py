"""The leaf pane in Lucy Control (plan 36 T8; design 28 §4.5): follows the selected row's document, debounced; less -R
when leaf is missing; edits saved through lucy_settings by the stable-save watch; w opens a new terminal window."""
import threading

import lucytop.core.config as lucy_config
import lucytop.lucy.settings as lucy_settings
import lucytop.ui.control as lucy_control
import lucytop.ui.leafpane as leafpane


class LeafTmux:
    """A tmux whose Control window has a leaf pane %5; records calls; sets an event on each respawn."""
    def __init__(self):
        self.calls, self.respawned = [], threading.Event()
    def __call__(self, *args, timeout=None):
        self.calls.append((args, timeout))
        if args[0] == "show-options":
            return "%5"
        if args[0] == "respawn-pane":
            self.respawned.set()
        return ""
    def respawns(self):
        return [a for a, _ in self.calls if a[0] == "respawn-pane"]


def test_follow_debounced(tmp_path, settings):
    settings(**{"ui.leaf.debounce_ms": 40})
    tmux = LeafTmux()
    leaf = leafpane.Leaf(tmux=tmux, which=lambda tool: "/bin/leaf")
    docs = [tmp_path/f"{n}.md" for n in "abc"]
    for d in docs:
        d.write_text(d.stem)
        leaf.follow(d)                          # arrowing through three rows
    assert tmux.respawned.wait(3)
    leaf.flush()
    got = tmux.respawns()
    assert len(got) == 1                        # one respawn, on the last row
    assert got[0][:4] == ("respawn-pane", "-k", "-t", "%5") and got[0][4:] == ("/bin/leaf", "--watch", str(docs[-1]))
    assert all(t == float(lucy_config.get("ui.marks_timeout")) for _, t in tmux.calls)
    leaf.follow(docs[-1])                       # the same document again: nothing to do
    leaf.flush()
    assert len(tmux.respawns()) == 1


def test_no_leaf_falls_back_to_less(tmp_path):
    doc = tmp_path/"x.md"
    assert leafpane.command(doc, which=lambda tool: None) == ["less", "-R", str(doc)]
    assert leafpane.command(doc, which=lambda tool: "/opt/leaf") == ["/opt/leaf", "--watch", str(doc)]
    assert leafpane.edit_command(doc, which=lambda tool: None, env={"EDITOR": "vim"})[0] == "vim"
    assert leafpane.edit_command(doc, which=lambda tool: "/opt/leaf", env={})[:2] == ["/opt/leaf", str(doc)]


def test_edit_saves_via_lucy_settings(tmp_path, settings):
    settings(**{"ui.control.edit_watch": 0.01})
    name = "log_summary"
    copy = lucy_control.edit_copy_path("prompt", name)
    lucy_config.data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    copy.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    start = lucy_settings.doc_layers(name)["effective"]
    copy.write_text(start)
    saved, stop = [], threading.Event()
    done = threading.Event()

    def save(text):
        try:
            saved.append(lucy_control.save_text("prompt", name, text))
        except Exception as exc:
            saved.append(exc)
        done.set()
        return saved[-1]
    tmux = LeafTmux()
    watch = leafpane.edit(copy, save, tmux=tmux, which=lambda tool: None, stop=stop, env={"EDITOR": "nano"})
    assert tmux.respawns()[0][4:] == ("nano", str(copy))   # the pane edits the copy, never config/
    copy.write_text(start+"\nEDITED BY THE OWNER.\n")
    assert done.wait(5)
    stop.set()
    watch.join(2)
    assert isinstance(saved[0], str), repr(saved[0])
    assert saved[0].startswith("saved v") and "EDITED BY THE OWNER." in lucy_settings.doc_layers(name)["effective"]
    assert "EDITED BY THE OWNER." not in (lucy_config.ROOT/"config"/"prompts"/f"{name}.md").read_text()


def test_open_window_uses_terminal_setting(tmp_path, settings):
    doc = tmp_path/"plan.md"
    doc.write_text("x")
    spawned = []
    settings(**{"ui.control.terminal": ""})
    out = leafpane.open_window(doc, env={"TERM_PROGRAM": "iTerm.app"}, spawn=lambda argv, **kw: spawned.append(argv),
                               which=lambda tool: None, system="Darwin")
    assert spawned[0][:3] == ["open", "-a", "iTerm"] and spawned[0][3].endswith(".command") and "opened" in out
    script = open(spawned[0][3]).read()
    assert "less -R" in script and str(doc) in script
    settings(**{"ui.control.terminal": "Ghostty"})
    leafpane.open_window(doc, env={"TERM_PROGRAM": "iTerm.app"}, spawn=lambda argv, **kw: spawned.append(argv),
                         which=lambda tool: None, system="Darwin")
    assert spawned[1][:3] == ["open", "-a", "Ghostty"]
    settings(**{"ui.control.terminal": ""})
    assert "no terminal" in leafpane.open_window(doc, env={}, spawn=lambda argv, **kw: spawned.append(argv),
                                                  which=lambda tool: None, system="Darwin")
    assert len(spawned) == 2
