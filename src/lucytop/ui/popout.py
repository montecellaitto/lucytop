"""Pop-out (owner beta B9: "should be able to blow a pane up in another terminal"): `w`, a ⧉ chip or the status bar's
⧉ button opens the thing under focus full size in a new terminal window (ui.control.terminal, else the terminal this
session runs in, else the desktop's x-terminal-emulator).

Two kinds of thing:
- A curses view (a Home tile's zoom, the grid, a console section, a Mind window pane, the classic dashboard) opens a
  second viewer on the same store with that view's CLI entry (VIEWS). It runs outside tmux, so it never moves, resizes
  or drives a pane of the layout; the console's pop-out has no leaf pane and never remembers its section.
- A program in a tmux pane (Lucy, Luke, Lazy, the leaf pane) cannot run twice: the pane itself moves. A separate
  session (ui.popout.prefix-KEY-N, never grouped with main: a grouped session shares the window, so a zoom or the new
  window's size would show in the main client too) is made with a placeholder pane, `swap-pane` puts the program in it
  and the placeholder where it was, so the main client's layout and size never change and nothing restarts. The new
  terminal attaches that session; when its client detaches (the window closed) the hook runs `--popout-return NAME`,
  which swaps the panes back and kills the session. Enter in the placeholder brings it back too.
The window's script exports the environment that names this copy (ui.popout.env, LUCYTOP_*), so a scratch copy's
pop-out reads its own store and tmux socket. Every tmux call is bounded by ui.marks_timeout; nothing here waits on a
window: callers run it on their pool."""
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import time

import lucytop.core.config as lucy_config

HOLDER, PANE, ORIGIN = "@lucy_pop_holder", "@lucy_pop_pane", "@lucy_pop_origin"   # session options of a pop session
VIEW_PANES = {"Home": "home", "ctl_console": "console", "mind": "mind:mind", "thoughts": "mind:thoughts", "bus": "mind:bus",
              "mind_window": "mind:window"}   # plan 44 T2: the Mind window is one view
# A layout pane's @lucy_<key> -> the view a pop-out opens for it (a second viewer); every other pane moves (swap).
NAMES = {"C": "Lucy", "CC": "Luke", "B": "Lazy", "ctl_leaf": "the leaf pane", "ctl_claude": "Luke"}


def setting(key, default=None):
    try:
        got = lucy_config.get("ui.popout."+key)
        return default if got is None else got
    except Exception:
        return default


def launcher():
    return [sys.executable, str(lucy_config.ROOT/"lucytop.py")]


def view_argv(target):
    """The CLI entry of a curses view for a pop-out target: home, panel:<name>, connections, logs, classic,
    console[:<section>], mind:<kind>. ValueError for anything else."""
    kind, _, arg = str(target).partition(":")
    if kind == "home":
        return launcher()+["--home"]
    if kind == "panel" and arg:
        return launcher()+["--panel", arg]
    if kind == "classic":
        return launcher()+["--overview"]
    if kind == "connections":
        return launcher()+["--connections"]
    if kind == "logs":
        return launcher()+["--system-log"]
    if kind == "console":
        return launcher()+["--console", "--section", arg or "0"]
    if kind == "mind" and arg in ("window", "attention", "mind", "thoughts", "bus"):
        return launcher()+["--mind-pane", arg]
    raise ValueError(f"nothing to pop out for {target!r}")


def environment(env=None):
    """The variables a pop-out window's script exports: ui.popout.env by name plus every LUCYTOP_* one."""
    env = os.environ if env is None else env
    names = [str(n) for n in setting("env", []) or []]
    prefix = str(setting("env_prefix", "LUCYTOP_") or "")
    keep = {k: env[k] for k in names if k in env}
    keep.update({k: v for k, v in env.items() if prefix and k.startswith(prefix)})
    return keep


def script(argv, env=None):
    """The window's shell script: the environment, then exec argv."""
    exports = "".join(f"export {k}={shlex.quote(str(v))}\n" for k, v in sorted(environment(env).items())
                      if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k))
    return "#!/bin/sh\n"+exports+"exec "+shlex.join(str(a) for a in argv)+"\n"


def terminal(env=None):
    """("bundle", id) or ("app", name) for the terminal a new window opens in, or None: ui.control.terminal (an app
    name), else the terminal this session runs in ($__CFBundleIdentifier, then $TERM_PROGRAM)."""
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


def open_argv(argv, label, env=None, spawn=subprocess.Popen, which=shutil.which, system=None):
    """Run argv full size in a new terminal window without waiting on it. Returns what to say."""
    system = system or platform.system()
    quiet = dict(start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if system != "Darwin":
        term = which("x-terminal-emulator")
        if not term:
            return "no terminal to open a window in (x-terminal-emulator not found)"
        spawn([term, "-e", "/bin/sh", "-c", script(argv, env)], **quiet)
        return f"opened {label} in a new window"
    found = terminal(env)
    if found is None:
        return "no terminal to open a window in: set ui.control.terminal"
    folder = lucy_config.data_dir()/str(setting("folder", "views/windows"))
    lucy_config.private_folder(folder)
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", str(label)).strip("-")[:60] or "window"
    path = folder/f"{name}.command"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o700)
    with os.fdopen(fd, "w") as f:
        f.write(script(argv, env))
    os.chmod(path, 0o700)
    kind, app = found
    spawn(["open", "-b" if kind == "bundle" else "-a", app, str(path)], **quiet)
    return f"opened {label} in a new {app} window"


def open_view(target, label=None, **kw):
    """`w` on a curses view: a second viewer of target (view_argv) in a new terminal window."""
    return open_argv(view_argv(target), label or target, **kw)


# ---- a program in a tmux pane: moved into its own session while popped out ---------------------------------------------
def _tmux(*args):
    import lucytop.ui.control as lucy_control
    return lucy_control.tmux_call(*args, timeout=float(lucy_config.get("ui.marks_timeout")))


def pane_key(pane, tmux=_tmux):
    """The layout key (@lucy_<key>) naming pane, or None."""
    out = tmux("show-options", "-t", "main")
    for line in str(out or "").splitlines():
        name, _, value = line.partition(" ")
        if name.startswith("@lucy_") and value.strip().strip('"') == pane:
            key = name[len("@lucy_"):]
            if key in VIEW_PANES or key in NAMES:
                return key
    return None


def open_pane(pane, tmux=_tmux, opener=open_argv, clock=time.time):
    """Pop a tmux pane's program out: a new session with a placeholder, swapped with pane, attached in a new window.
    Returns what to say."""
    if not str(pane).startswith("%"):
        raise ValueError(f"not a pane: {pane!r}")
    if tmux("display-message", "-p", "-t", pane, "#{session_name}").startswith(str(setting("prefix", "pop"))+"-"):
        return "already in its own window"
    key = pane_key(pane, tmux) or pane.lstrip("%")
    label = NAMES.get(key, f"pane {pane}")
    name = f"{setting('prefix', 'pop')}-{re.sub(r'[^A-Za-z0-9]', '', key)}-{int(clock()*1000) % 10**8}"
    words = str(setting("placeholder", "$name is in its own window. Close that window, or press Enter here, to bring it back."))
    message = words.replace("$name", label)
    back = shlex.join(launcher()+["--popout-return", name])
    holder = ["/bin/sh", "-c", 'printf "\\n  %s\\n" "$1"; read _ ; exec '+back, "lucytop-popout", message]
    socket = lucy_config.tmux_socket()
    made = tmux("new-session", "-d", "-s", name, "-n", label, "-P", "-F", "#{pane_id}", shlex.join(holder))
    try:
        tmux("set-option", "-t", name, HOLDER, made)
        tmux("set-option", "-t", name, PANE, pane)
        tmux("set-option", "-t", name, "status", "off")
        tmux("set-hook", "-t", name, "client-detached", shlex.join(["run-shell", "-b", back+" >/dev/null 2>&1 || true"]))
        tmux("swap-pane", "-d", "-s", pane, "-t", made)   # the program moves; nothing restarts; main keeps its layout
    except Exception:
        try:
            tmux("kill-session", "-t", name)
        except Exception:
            pass
        raise
    said = opener([lucy_config.tmux(), "-L", socket, "attach-session", "-t", name], label)
    if said.startswith("no terminal"):
        returned(name, tmux)
    return said


def returned(name, tmux=_tmux):
    """`--popout-return NAME` (the pop-out's client detached, or Enter in the placeholder): swap the program back into
    the layout and kill the pop session. Idempotent; returns what happened."""
    if not str(name).startswith(str(setting("prefix", "pop"))+"-"):
        raise ValueError(f"not a pop-out session: {name!r}")
    try:
        holder = tmux("show-options", "-qv", "-t", name, HOLDER)
        pane = tmux("show-options", "-qv", "-t", name, PANE)
    except Exception:
        return "nothing to bring back"
    alive = lambda p: p.startswith("%") and tmux("display-message", "-p", "-t", p, "#{pane_id}") == p
    try:
        if alive(holder) and alive(pane) and tmux("display-message", "-p", "-t", pane, "#{session_name}") == name:
            tmux("swap-pane", "-d", "-s", pane, "-t", holder)
    finally:
        tmux("kill-session", "-t", name)
    return "back in its place"


def popout(pane, tmux=_tmux, opener=open_argv):
    """`--popout PANE` (the status bar's ⧉, a ⧉ on a pane title): a LucyTop view opens a second viewer; any other
    pane's program moves into its own window."""
    key = pane_key(pane, tmux)
    if key in VIEW_PANES:
        target = VIEW_PANES[key]
        if target == "console":
            section = tmux("show-options", "-qv", "-t", "main", "@lucy_ctl_section")
            target = "console:"+(section if section.isdigit() else "0")
        return opener(view_argv(target), target)
    return open_pane(pane, tmux, opener)
