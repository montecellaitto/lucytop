"""The leaf pane of Lucy Control (plan 36 T8; design 28 §4.5): a real tmux pane under the console, @lucy_ctl_leaf,
showing the selected row's document with `leaf --watch <file>`.

follow(path) respawns the pane on a new document (`respawn-pane -k`), debounced by ui.leaf.debounce_ms so arrowing
through a list doesn't churn: only the last document asked for within the window is shown, on a timer thread, never
on the curses thread. Without leaf the pane shows the document with `less -R` (view only).
edit(path, save) puts an edit copy in the pane (leaf, else $EDITOR) and watches it: once the file has settled (the
same mtime and size on three polls, ui.control.edit_watch apart) and its text changed, save(text) runs, which the
section sends through lucy_settings (versioned, validated), never straight to the repo's config/.
open_window(path) (`w`) opens the document in a new terminal window: ui.control.terminal, else the terminal this
session runs in ($__CFBundleIdentifier, then $TERM_PROGRAM), else the desktop's x-terminal-emulator.
Every tmux call is bounded by ui.marks_timeout."""
import os
import platform
import shlex
import shutil
import subprocess
import threading

import lucytop.core.config as lucy_config

OPTION = "@lucy_ctl_leaf"


def _tmux(*args, timeout=3):
    import lucytop.ui.control as lucy_control
    return lucy_control.tmux_call(*args, timeout=timeout)


def _wait():
    return float(lucy_config.get("ui.marks_timeout"))


def command(path, which=shutil.which):
    """The pane's command for a document: leaf --watch, else less with ui.leaf.less (view only; its prompt never shows
    the file's path or "(END)", B34)."""
    leaf = which("leaf")
    return [leaf, "--watch", str(path)] if leaf else ["less", *[str(o) for o in lucy_config.get("ui.leaf.less")], str(path)]


def edit_command(path, which=shutil.which, env=None):
    """The pane's command for an edit copy: leaf on the copy, else $EDITOR (default ui.control.editor, then nano)."""
    leaf = which("leaf")
    if leaf:
        return [leaf, str(path)]
    env = os.environ if env is None else env
    editor = env.get("EDITOR") or str(lucy_config.get("ui.control.editor") or "nano")
    return [*shlex.split(editor), str(path)]


class Live:
    """A live pane command for the leaf (not a document): what a section's Enter returns to run, e.g., the bus feed
    (Running → Event bus, `lucytop.py --mind-pane bus`). Leaf.live(argv) shows it."""
    def __init__(self, argv, label):
        self.argv, self.label = list(argv), str(label)

    def __str__(self):
        return f"{self.label} live in the leaf pane"


class Leaf:
    """The leaf pane's follower: follow() only records the wanted document and (re)starts the debounce timer.
    heal: called (at most once per ui.leaf.heal_seconds) when the leaf pane is gone, e.g. a `c` in a live feed or a
    kill: LucyTop's console passes the background `--control` repair that restore_main runs (seam 5 R-1)."""
    def __init__(self, tmux=None, which=shutil.which, heal=None, clock=None):
        import time
        self.tmux, self.which, self.heal, self.clock = tmux or _tmux, which, heal, clock or time.monotonic
        self.lock, self.timer, self.wanted, self.shown = threading.Lock(), None, None, None
        self.healed = None   # when heal last ran (clock)

    def follow(self, path):
        """Show path in the leaf pane after ui.leaf.debounce_ms without another follow(). Never blocks."""
        if getattr(self, "editing", None) is not None and str(path) != self.shown:
            self.editing.set()   # leaving an edit: its watch ends (a save already made stays)
            self.editing = None
        with self.lock:
            self.wanted = str(path)
            if self.timer is not None:
                self.timer.cancel()
            self.timer = threading.Timer(float(lucy_config.get("ui.leaf.debounce_ms"))/1000, self._show)
            self.timer.daemon = True
            self.timer.start()

    def flush(self):
        """Wait (bounded) for a pending respawn to finish; for tests and for edit()."""
        timer = self.timer
        if timer is not None:
            timer.join(float(lucy_config.get("ui.leaf.debounce_ms"))/1000+_wait()*3)

    def _show(self):
        with self.lock:
            path, self.timer = self.wanted, None
            if path is None or path == self.shown or not os.path.exists(path):   # a row whose document isn't written yet
                return
            self.shown = path
        try:
            self.respawn(command(path, self.which))
        except Exception:
            with self.lock:
                self.shown = None

    def live(self, argv, label="live"):
        """Run a live view (argv) in the leaf pane on a daemon thread, never the caller's; a later follow() of any
        document replaces it."""
        if getattr(self, "editing", None) is not None:
            self.editing.set()
            self.editing = None
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
            self.timer, self.wanted, self.shown = None, None, "live:"+str(label)
        def job():
            try:
                self.respawn(list(argv))
            except Exception:
                with self.lock:
                    self.shown = None
        thread = threading.Thread(target=job, name="lucytop-leaf-live", daemon=True)
        thread.start()
        return thread

    def edit(self, path, save, stop=None):
        """Put an edit copy in this leaf pane and watch it (module edit()); a later follow() ends the watch."""
        if getattr(self, "editing", None) is not None:
            self.editing.set()
        self.editing = stop or threading.Event()
        return edit(path, save, self.tmux, self.which, self.editing)

    def pane(self):
        got = str(self.tmux("show-options", "-qv", "-t", "main", OPTION, timeout=_wait()) or "").strip()
        if not got.startswith("%"):
            raise LookupError("the leaf pane is not open")
        return got

    def respawn(self, argv):
        try:
            self.tmux("respawn-pane", "-k", "-t", self.pane(), *argv, timeout=_wait())
        except (LookupError, RuntimeError):   # no leaf pane, or a stale @lucy_ctl_leaf: repaired in the background
            self.repair()
            raise

    def check(self) -> bool:
        """True when the leaf pane exists; else repair() and False. Bounded tmux calls: off the curses thread only."""
        try:
            pane = self.pane()
            if str(self.tmux("display-message", "-p", "-t", pane, "#{pane_id}", timeout=_wait()) or "").strip() == pane:
                return True
        except (LookupError, RuntimeError, OSError, subprocess.SubprocessError):
            pass
        self.repair()
        return False

    def repair(self):
        """Run heal, at most once per ui.leaf.heal_seconds; never raises."""
        if self.heal is None:
            return
        now = self.clock()
        if self.healed is not None and now-self.healed < float(lucy_config.get("ui.leaf.heal_seconds")):
            return
        self.healed = now
        try:
            self.heal()
        except Exception:
            pass


_default = []


def follow(path, tmux=None):
    """follow() on this process's leaf pane follower."""
    if not _default:
        _default.append(Leaf(tmux))
    _default[0].follow(path)


def stamp(path):
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _start(path):
    import lucytop.ui.control as lucy_control
    try:
        return stamp(path), lucy_control.read_text(path)
    except (OSError, ValueError):
        return stamp(path), None


def watch_edit(path, save, stop, interval=None, start=None):
    """Call save(text) each time the copy at path settles changed: the same (mtime, size) on three polls in a row
    (an editor's truncate-then-write is never read half done) and text different from what was last saved. Runs until
    stop is set. save's exceptions are kept on the returned list, never raised."""
    import lucytop.ui.control as lucy_control
    interval = float(lucy_config.get("ui.control.edit_watch") if interval is None else interval)
    errors = []
    (base, last), seen, count = start or _start(path), None, 0
    while not stop.wait(interval):
        now = stamp(path)
        if now is None or now == base:
            seen, count = None, 0
            continue
        if now != seen:
            seen, count = now, 1
            continue
        count += 1
        if count < 3:
            continue
        base, seen, count = now, None, 0
        try:
            text = lucy_control.read_text(path)
        except (OSError, ValueError) as exc:
            errors.append(exc)
            continue
        if stamp(path) != now:
            base = None
            continue
        if text != last:
            last = text
            try:
                save(text)
            except Exception as exc:
                errors.append(exc)
    return errors


def edit(path, save, tmux=None, which=shutil.which, stop=None, env=None):
    """Put the edit copy at path into the leaf pane and start its stable-save watch on a daemon thread. Returns the
    thread; set stop to end the watch."""
    leaf = Leaf(tmux, which)
    leaf.respawn(edit_command(path, which, env))
    leaf.shown = None
    stop = stop or threading.Event()
    thread = threading.Thread(target=watch_edit, args=(path, save, stop, None, _start(path)), name="lucytop-leaf-edit", daemon=True)
    thread.start()
    return thread


def terminal(env=None):
    """("bundle", id) or ("app", name) for the terminal a new window opens in, or None: ui.control.terminal (an app
    name), else the terminal this session runs in."""
    env = os.environ if env is None else env
    chosen = str(lucy_config.get("ui.control.terminal") or "").strip()
    if chosen:
        return ("app", chosen)
    if env.get("__CFBundleIdentifier"):
        return ("bundle", env["__CFBundleIdentifier"])
    program = str(env.get("TERM_PROGRAM") or "").strip()
    if program:
        program = program[:-4] if program.endswith(".app") else program
        return ("app", program.split("_", 1)[1] if program.startswith("Apple_") else program)
    return None


def open_window(path, env=None, spawn=subprocess.Popen, which=shutil.which, system=None):
    """`w`: open the document in a new terminal window (leaf --watch, else less -R) without waiting on it. Returns
    what to say."""
    system = system or platform.system()
    argv = command(path, which)
    if system != "Darwin":
        term = which("x-terminal-emulator")
        if not term:
            return "no terminal to open a window in (x-terminal-emulator not found)"
        spawn([term, "-e", *argv], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
              stderr=subprocess.DEVNULL)
        return f"opened {os.path.basename(str(path))} in a new window"
    found = terminal(env)
    if found is None:
        return "no terminal to open a window in: set ui.control.terminal"
    folder = lucy_config.data_dir()/"views"/"windows"
    lucy_config.private_folder(folder)
    script = folder/f"{os.path.basename(str(path))}.command"
    fd = os.open(script, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o700)
    with os.fdopen(fd, "w") as f:
        f.write("#!/bin/sh\nexec " + shlex.join(argv) + "\n")
    os.chmod(script, 0o700)
    kind, name = found
    spawn(["open", "-b" if kind == "bundle" else "-a", name, str(script)], start_new_session=True,
          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return f"opened {os.path.basename(str(path))} in a new {name} window"
