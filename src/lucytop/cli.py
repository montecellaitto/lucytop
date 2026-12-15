#!/usr/bin/env python3
"""Lucy top — read-only macOS process and socket monitor."""
import argparse
import lucytop.core.config as lucy_config
import lucytop.ui.scroll as lucy_scroll
import lucytop.plane.statusline as lucy_statusline
import lucytop.lucy.panes as lucy_panes
import curses as c
import os
import subprocess
import shutil
import shlex
import sys
import time
from concurrent.futures import ThreadPoolExecutor

VIEWS = {
    "ports": ("PID", "PROCESS", "UID", "FD", "PROTO", "FAMILY", "STATE", "LOCAL → PEER"),
    "processes": ("PID", "STATE", "USER", "CPU%", "MEM%", "COMMAND"),
    "services": ("PID", "STATE", "LAST EXIT", "LAUNCHD LABEL"),
    "report": ("LINE", "DIAGNOSTIC REPORT"),
}


SECTIONS = [
    ("Listening TCP ports", ["lsof","-nP","-iTCP","-sTCP:LISTEN"]),
    ("UDP ports", ["lsof","-nP","-iUDP"]),
    ("System TCP listeners", ["netstat","-anv","-p","tcp"]),
    ("System UDP sockets", ["netstat","-anv","-p","udp"]),
    ("Established connections", ["lsof","-nP","-iTCP","-sTCP:ESTABLISHED"]),
    ("Running user services", ["launchctl","list"]),
    ("System services", ["launchctl","print","system"]),
    ("Running processes", ["ps","-axo","user,pid,ppid,%cpu,%mem,comm"]),
    ("Third-party daemons", ["ls","-la","/Library/LaunchDaemons/"]),
    ("Third-party agents", ["ls","-la","/Library/LaunchAgents/"]),
    ("User agents", ["ls","-la",os.path.expanduser("~/Library/LaunchAgents/")]),
    ("Network extensions", ["systemextensionsctl","list"]),
    ("VPN configurations", ["scutil","--nc","list"]),
]


def section(item):
    title, command = item
    result = ["===== "+title+" ====="]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=8)
        lines = proc.stdout.splitlines()
        if title == "System TCP listeners":
            lines = [s for s in lines if "LISTEN" in s or "Local Address" in s]
        elif command[0] == "launchctl":
            lines = [s for s in lines if s.split() and s.split()[0].isdigit()]
        result.extend(s.expandtabs(8) for s in lines)
        if proc.stderr.strip():
            result.extend("! "+s for s in proc.stderr.splitlines())
        if proc.returncode and not (command[0]=="lsof" and proc.returncode==1 and not proc.stderr):
            result.append(f"! {command[0]} exited {proc.returncode}")
        if len(result)==1:
            result.append("(No visible entries)")
    except (OSError, subprocess.SubprocessError) as exc:
        result.append("! "+str(exc))
    return result


def report():
    with ThreadPoolExecutor(max_workers=4) as workers:
        body = [line for block in workers.map(section, SECTIONS) for line in block]
    return [f"Live · collected {time.strftime('%H:%M:%S')}"]+body


def focus_pane(key):
    tm = ["tmux", "-L", "lucytop"]
    opts = dict(capture_output=True, text=True, timeout=3)
    if key in ("5", "6", "7"):
        name = {"5":"Terminal","6":"Claude","7":"Overview"}[key]
        return subprocess.run(tm + ["select-window", "-t", "lucytop:"+name], **opts)
    if key == "b":
        return subprocess.run(tm + ["last-pane"], **opts)
    target = subprocess.run(tm + ["show-options", "-qv", "-t", "lucytop",
                                  "@lucy_pane_" + key], **opts)
    if not target.stdout.strip():
        return subprocess.CompletedProcess(tm, 1, "", "Pane unavailable")
    return subprocess.run(tm + ["select-pane", "-t", target.stdout.strip()], **opts)


def dashboard_action(key):
    args = {"Q":["kill-session","-t","lucytop"],
            "D":["detach-client","-s","lucytop"],
            "Z":["resize-pane","-Z","-t",os.environ.get("TMUX_PANE","")]}
    return subprocess.run(["tmux","-L","lucytop",*args[key]],
                          capture_output=True,text=True,timeout=3)


def run(*args):
    result = subprocess.run(args, capture_output=True, text=True,
                            errors="replace", timeout=5)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"{args[0]} exited {result.returncode}")
    return result.stdout.splitlines()


def sockets(lines):
    """lsof -F pcufPtnT records -> (pid, command, uid, fd, proto, family, state, name). state: the TCP state (TST=),
    UDP's ui.monitor.udp_state (UDP has none)."""
    proc, fields = {}, {}
    def row():
        state = fields.get("T") or (str(lucy_config.get("ui.monitor.udp_state")) if fields.get("P") == "UDP" else "-")
        return tuple(proc.get(k, fields.get(k, "-")) for k in "pcufPt")+(state, fields.get("n", "-"))
    for line in lines:
        key, value = line[:1], line[1:]
        if key in ("p", "f") and "n" in fields:
            yield row()
            fields = {}
        if key == "p":
            proc, fields = {"p": value}, {}
        elif key in ("c", "u"):
            proc[key] = value
        elif key == "T":
            if value.startswith("ST="):
                fields["T"] = value[3:]
        else:
            fields[key] = value
    if "n" in fields:
        yield row()


def listening(row):
    """A ports row that waits for others: a TCP socket in LISTEN, or a UDP socket bound with no peer."""
    return row[6] == "LISTEN" or (row[4] == "UDP" and "->" not in row[7])


def collect(view):
    try:
        if view == "report":
            return [(str(i),line) for i,line in enumerate(report(),1)], ""
        if view == "ports":
            rows = list(sockets(run("lsof", "-nP", "-iTCP", "-iUDP", "-FpcuPntT")))
        elif view == "processes":
            from lucytop.ui.explorer import process_state
            rows = [(p[0],process_state(p[1]),*p[2:]) for line in
                    run("ps","-axo","pid=,state=,user=,%cpu=,%mem=,comm=")
                    if len(p:=line.split(None,5))==6]
        else:
            rows = [(p[0],"Running",p[1],p[2]) for line in run("launchctl", "list")
                    if len(p:=line.split(None,2))==3 and p[0].isdigit() and int(p[0])>0]
        return [r for r in rows if len(r) == len(VIEWS[view])], ""
    except (OSError, subprocess.SubprocessError, RuntimeError) as error:
        return [], str(error).splitlines()[0]


def ensure_tmux_path():
    lucy_config.use_tmux()   # paths.tmux, or the installer's user-space tmux when none is on PATH
    # A non-login Zsh may skip Homebrew's .zprofile initialization.
    if not shutil.which("tmux"):
        for directory in ("/opt/homebrew/bin", "/usr/local/bin"):
            if shutil.which("tmux", path=directory):
                os.environ["PATH"] = os.pathsep.join((os.environ.get("PATH", os.defpath), directory))
                break


MAIN = ["tmux", "-L", lucy_config.tmux_socket(), "-f", "/dev/null"]


def main_call(*args):
    result = subprocess.run([*MAIN,*args],capture_output=True,text=True,timeout=6)
    if result.returncode or (args[0]=="new-session" and not result.stdout.strip() and result.stderr.strip()):
        raise RuntimeError(f"tmux {args[0]} — {result.stderr.strip() or result.returncode}")
    return result.stdout.strip()


def timed_run(cmd,**kw):
    """subprocess.run with collector.call_timeout (lucy_service.timed_run)."""
    import lucytop.plane.service as lucy_service
    return lucy_service.timed_run(cmd,**kw)


def collector_window(call,scope):
    """One tmux window per collector scope. Dashboard and Rail can both call this at once, so a lock in the data folder
    (bounded by ui.control.lock_wait) serializes list/new; the window is targeted and extras are killed by #{window_id}."""
    import fcntl
    root=lucy_config.data_dir()
    lucy_config.private_folder(root)
    with open(root/"collector-window.lock","a+") as handle:
        deadline=time.monotonic()+float(lucy_config.get("ui.control.lock_wait"))
        while True:
            try:
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic()>=deadline:
                    raise RuntimeError("collector window: another start holds collector-window.lock")
                time.sleep(.05)
        _collector_window(call,scope)


def _collector_window(call,scope):
    import lucytop.plane.service as lucy_service
    name="collector" if scope=="all" else "collector-"+scope
    found=[]
    for line in call("list-windows","-t","main","-F","#{window_id} #{window_name} #{pane_dead}").splitlines():
        ident,_,rest=line.partition(" ")
        got,_,dead=rest.rpartition(" ")
        if got==name:
            found.append((ident,dead))
    for extra,_ in found[1:]:
        call("kill-window","-t",extra)
    if found:
        if found[0][1]=="1":   # respawn-pane, not respawn-window: that one makes the window current (owner beta B20)
            call("respawn-pane","-t",found[0][0])
        return
    call("new-window","-d","-P","-F","#{window_id}","-t","main:","-n",name,*lucy_service.argv(scope))


def ensure_collector(call=main_call):
    """Keep one collector alive: the login service when it's on, else a hidden window that lives with LucyTop."""
    import sqlite3
    import lucytop.plane.service as lucy_service
    import lucytop.plane.store as store
    interactive=bool(lucy_config.get("collector.interactive"))
    # A scratch copy (LUCYTOP_SOCKET) must never install the real login service; it needs a test label for that.
    scratch=bool(os.environ.get("LUCYTOP_SOCKET")) and not os.environ.get("LUCYTOP_COLLECTOR_LABEL")
    service=bool(lucy_config.get("collector.background")) and not lucy_service.disabled() and not scratch
    try:
        with store.connect() as db:
            host,age=store.local_host(),float(lucy_config.get("collector.alive_age"))
            running=store.alive(db,host,age,("all","service"))
            served=store.alive(db,host,age,"service")
    except (OSError,sqlite3.Error):
        running=served=False
    if running:
        if served and interactive:
            collector_window(call,"interactive")
        return "running"
    # A plist on disk is not a working service: re-bootstrap one that is not loaded, else fall back to the window.
    # A launchctl call that timed out is unknown, not "not loaded": never reinstall (that restarts a working service);
    # keep the window fallback only while no collector is alive.
    state=lucy_service.status(timed_run) if service else {}
    if state.get("unknown"):
        try:
            with store.connect() as db:
                if store.alive(db,store.local_host(),float(lucy_config.get("collector.alive_age")),("all","service")):
                    return "unknown"
        except (OSError,sqlite3.Error):
            pass
        collector_window(call,"all")
        return "window"
    if service and (state.get("loaded") or not lucy_service.install(timed_run).startswith("Failed")):
        if interactive:
            collector_window(call,"interactive")
        return "service"
    collector_window(call,"all")
    return "window"


_spawn=subprocess.Popen


def start_collector():
    """Run ensure_collector in a detached child so LucyTop's start never waits on launchctl or tmux."""
    import lucytop.plane.service as lucy_service
    try:
        log=lucy_service.log_path()
        lucy_config.private_folder(log.parent)
        with open(log,"a") as out:
            from lucytop.lazy.baseline import private
            private(log)
            _spawn([sys.executable,"-c","import sys;sys.path.insert(0,sys.argv[1]);import lucytop.cli as m;print('ensure_collector:',m.ensure_collector())",
                    os.path.join(REPO,"src")],
                   start_new_session=True,stdin=subprocess.DEVNULL,stdout=out,stderr=out)
    except OSError as exc:
        print(f"Collector check skipped: {exc}",file=sys.stderr)


# ---- The main layout (plan 36 T10; design 28 §2, §4.1-4.3) ---------------------------------------------------------
# Home (main:LucyTop): the grid view (key Home, --home), Lazy under it (key B, with its feed and header companions) and
# the AI column on the right (Lucy, key C, by default). Lucy Control (main:Control): the console view (@lucy_ctl_console,
# --console), the leaf pane under it (@lucy_ctl_leaf) and the AI column (Luke, @lucy_ctl_claude, by default). The two
# voices swap between the windows' columns (ui/column.py, F4/F9), so each window's column holds whichever voice it shows.
# The old pane keys survive as aliases: @lucy_Rail, @lucy_T and @lucy_Logs name the grid pane, @lucy_ctl_settings,
# services, prompts and meta the console pane (MCP read_pane/layout map them to tiles and sections).

HOME_TITLE = "Home     F2"
CONSOLE_TITLE = "Lucy Control     F8"
LEAF_TITLE = "leaf"
LAZY_TITLE = "Lazy Terminal     F5"
HOME_ALIASES = ("Rail","T","Logs")                       # old Home pane keys -> the grid pane
CONTROL_ALIASES = ("settings","services","prompts","meta")   # old Lucy Control pane kinds -> the console pane
# Titles of the panes the grid and the console replaced: restore_main/control_page upgrade a live layout holding them
# in place (the grid takes the Dashboard pane's place, the console the Settings pane's; the rest close afterwards).
CONNECTIONS_TITLE = "Connections     F3"
DASHBOARD_TITLE = "Dashboard     F2"
LOGS_TITLE = "Logs     F7"
RAIL_TITLE = "Rail     F6"
OLD_HOME = {"Home":(DASHBOARD_TITLE,"LucyTop     F2"),"T":(CONNECTIONS_TITLE,),"Logs":(LOGS_TITLE,"System Logs     F7"),
            "Rail":(RAIL_TITLE,"System   F6")}
OLD_CONTROL = ("Settings     F8","Services & Tasks","Context & Prompts","Command & Decisions","Meta Prompter")
OLD_CC = ("Lucy Claude · Control",)   # the CC pane before Luke (plan 36 T5): respawned as Luke, a new conversation
FKEY_SENT = {"F2":"home","F3":"connections","F6":"grid","F7":"logs"}   # F-keys the grid handles itself (zoom a tile, back to the grid; F2 Home: always the grid, B32)
# The Mind window (main:Mind, Track K, plan 44 T2; ui/mindwindow.py): one pane, the window's view (LAYOUT, found by
# title), whose regions are attention, thinking (the stream of thought) and happening (the event feed); session options
# @lucy_mind_window and, for read_pane, @lucy_mind_<kind> (the same pane). Opened by F10 (ui.keys.fkeys mind), Knowledge's Mind window row and --mind-window.


def option(key):
    return main_call("show-options","-qv","-t","main","@lucy_"+key)


def set_option(key,value):
    main_call("set-option","-t","main","@lucy_"+key,value)


def title(pane,text):
    main_call("set-option","-p","-t",pane,"@lucy_title",text)


def home_geometry(width,height,state="ready"):
    """(AI column width, Lazy rows) for a window this size: the column is ui.layout.ai_share of the width (at most 100
    columns); below ui.layout.grid_min columns for the grid it narrows first, down to ui.layout.ai_min. Lazy is one
    compact pane of ui.layout.lazy_rows under the grid, grown to lazy_rows_share of the height while its state (the
    session option @lucy_lazy_state) is answering, review or reply (always that share with ui.lazy.companions on);
    when the grid would get fewer than grid_min_rows, Lazy's height gives way next, down to lazy_min_rows."""
    import lucytop.lazy.header as lazy_header
    import lucytop.ui.column as lucy_column
    lay=lucy_config.get("ui.layout")
    full=lucy_column.width(width)
    ai=max(min(full,int(lay["ai_min"])),min(full,width-int(lay["grid_min"])-1))
    return ai,lazy_header.rows(height,state or "ready")


def lazy_state():
    """Lazy's state for the layout (lazy/header.STATES; the session option the Lazy pane sets), "ready" when unset."""
    try:
        return main_call("show-options","-qv","-t","main","@lucy_lazy_state") or "ready"
    except RuntimeError:
        return "ready"


def control_geometry(width,height):
    """(AI column width, leaf rows) for Lucy Control: the same column as Home's, the leaf pane ui.control.leaf_share of
    the height under the console."""
    ai,_=home_geometry(width,height)
    return ai,max(3,min(height-6,round(height*float(lucy_config.get("ui.control.leaf_share")))))


def focus_commands(pane,compact=False):
    return ["select-pane","-t",pane]


def bind_focus(shortcut,pane,compact=False):
    # Keep separators inside the binding, rather than executing them at setup.
    commands = " ".join(";" if token==";" else shlex.quote(token) for token in focus_commands(pane,compact))
    main_call("bind-key","-n",shortcut,"select-window -t main:LucyTop ; "+commands)


def main_focus(key):
    target = option(key)
    if not target.startswith("%"):
        return "Pane unavailable"
    if main_call("display-message","-p","-t",target,"#{pane_dead}")=="1":
        main_call("respawn-pane","-t",target)
    main_call(*focus_commands(target))
    return ""


def voice_action(voice):
    """F4 (lucy) / F9 (luke): ui/column.show on the window the key was pressed in, in the background."""
    return shlex.join(["run-shell","-b",shlex.join([sys.executable,LAUNCHER,"--column-voice",voice,"--window"])+" '#{window_name}' >/dev/null 2>&1 || true"])


def fkey_actions(home,lazy=""):
    """The tmux command each F-key runs (bound as root keys and used by the status bar's buttons)."""
    grid="select-window -t main:LucyTop ; "+shlex.join(["select-pane","-t",home])
    focus_lazy="select-window -t main:LucyTop ; "+shlex.join(["select-pane","-t",lazy or home])
    # F5 in Lazy itself zooms its pane to the whole window and back (B19; as ui.lazy.zoom_key does in the shell)
    f5=shlex.join(["if-shell","-F","#{==:#{pane_id},"+lazy+"}",shlex.join(["resize-pane","-Z","-t",lazy]),focus_lazy]) if lazy else focus_lazy
    out={"F5":f5,"F8":control_action(),
         "F4":voice_action("lucy"),"F9":voice_action("luke"),
         "F1":shlex.join(["if-shell","-F","#{@lucy_view}","send-keys F1",help_popup(lazy)])}
    for key in FKEY_SENT:
        out[key]=grid+" ; "+shlex.join(["send-keys","-t",home,key])
    import lucytop.core.keys as lucy_keys
    mind=lucy_keys.fkey("mind")   # the Mind window's key from the table (F10 shipped); unbound: no root key
    if mind and mind not in out:
        out[mind]=mind_action()
    return out


def help_popup(lazy=""):
    """F1 outside the views: a popup with the key grammar; in Lazy, Lazy's own keys first (B5, ui.lazy.help)."""
    def popup(*scope):
        return shlex.join(["display-popup","-E","-w","90%","-h","80%",shlex.join([sys.executable,LAUNCHER,"--keys-help",*scope])])
    return shlex.join(["if-shell","-F","#{==:#{pane_id},"+lazy+"}",popup("lazy"),popup()]) if lazy else popup()


TITLE_CLICK = "#{||:#{==:#{mouse_pane},#{@lucy_C}},#{==:#{mouse_pane},#{@lucy_ctl_claude}}}"   # the AI column's title


def bind_keys(home,lazy=""):
    """Root F-keys: F1 help (the focused view's own, else a popup with the grammar), F2 Home, F3/F7 zoom the
    Connections/Logs tile, F5 Lazy, F6 the grid, F8 Lucy Control, F4/F9 Lucy/Luke in this window's AI column.
    A click on the AI column's title (its border line) swaps the voice; on any other pane's title it selects it."""
    for key,action in fkey_actions(home,lazy).items():
        main_call("bind-key","-n",key,action)
    main_call("bind-key","-n","MouseDown1Border",shlex.join(["if-shell","-F",TITLE_CLICK,voice_action("swap"),"select-pane -t {mouse}"]))
    main_call("set-option","-g","mouse","on")   # every pane of every window: clicks focus, the wheel scrolls
    # LucyTop's own windows (the hidden collector ones) are never shown: landing on one goes back to Home (beta B20)
    main_call("set-hook","-t","main","session-window-changed[72]",shlex.join(
        ["if-shell","-F","#{m:"+str(lucy_config.get("ui.internal_windows"))+",#{window_name}}","select-window -t main:LucyTop"]))
    for key,action in mouse_actions().items():
        main_call("bind-key","-n",key,action)


MOUSE_APP = "#{||:#{pane_in_mode},#{mouse_any_flag}}"   # a pane that asked for the mouse (the views), or in copy-mode
LEAF_PANE = "#{==:#{mouse_pane},#{@lucy_ctl_leaf}}"     # Lucy Control's leaf pane (leaf --watch / less -R)


def mouse_actions():
    """The root mouse bindings (owner beta B14-B17): a click focuses the pane under it and is passed on to a pane that
    asked for the mouse (tmux's default, bound explicitly); the wheel goes to a pane that asked for it (the curses views:
    Home, the console, the Mind window panes), scrolls the leaf pane by ui.mouse.wheel_lines arrow keys (leaf and less
    take no mouse), and anywhere else (Lucy, Luke, Lazy's zsh) scrolls tmux's copy-mode: never arrow keys into a voice
    or a shell."""
    try:
        n=str(max(1,int(lucy_config.get("ui.mouse.wheel_lines"))))
    except (TypeError,ValueError):
        n="3"
    def wheel(arrow,otherwise):
        leaf=["if-shell","-F",LEAF_PANE,shlex.join(["send-keys","-t","=","-N",n,arrow])]+([otherwise] if otherwise else [])
        return shlex.join(["if-shell","-F",MOUSE_APP,"send-keys -M",shlex.join(leaf)])
    return {"MouseDown1Pane":"select-pane -t = ; send-keys -M",
            "WheelUpPane":wheel("Up","copy-mode -e"),"WheelDownPane":wheel("Down","")}


def add_lazy(width,height):
    """Lazy under the grid, across the grid's width (its feed and header companions, when ui.lazy.companions is on,
    are its own)."""
    _,lazy=home_geometry(width,height,lazy_state())
    main_call("set-option","-t","main","history-limit","100000")
    pane = option("B")
    if not pane:
        pane = main_call("split-window","-d","-v","-l",str(lazy),"-P","-F","#{pane_id}","-t",option("Home"),*pane_command("B"))
        set_option("B",pane)
    elif main_call("show-options","-pqv","-t",pane,"@lucy_title").startswith("btop "):
        main_call("respawn-pane","-k","-t",pane,*pane_command("B"))
    elif main_call("display-message","-p","-t",pane,"#{pane_dead}")=="1":
        main_call("respawn-pane","-t",pane)
    title(pane,LAZY_TITLE)
    import lucytop.lazy.header as lazy_header
    if not lazy_header.companions():   # the one-line header on its border (a Lazy from an older layout gets it now)
        main_call("set-option","-p","-t",pane,lazy_header.LIVE_TITLE,lazy_header.title(lazy_state()))
    return pane


def bottom_bar(compact):
    home = option("Home")
    if not home.startswith("%"):
        return
    actions = fkey_actions(home,option("B"))
    # B40 (owner ruling): Quit detaches only, behind the same question as Q; nothing is closed, `lucytop` reattaches
    buttons = [("quit","Q Quit","Quit",shlex.join(["confirm-before","-p",str(lucy_config.get("ui.quit.bar")),"detach-client"]))]
    lucy_long,lucy_short=lucy_config.get("claude.lucy.button")
    for key,label,short,fkey in [("Home","F2 Home","F2 Home","F2"),("T","F3 Connections","F3 Conn","F3"),("C",lucy_long,lucy_short,"F4"),
                                 ("B","F5 Lazy","F5 Lazy","F5"),("Rail","F6 Grid","F6 Grid","F6"),("Logs","F7 Logs","F7 Logs","F7"),
                                 ("Ctl","F8 Lucy Control","F8 Control","F8"),("CC","F9 Luke","F9 Luke","F9"),("help","F1 Help","F1 Help","F1")]:
        buttons.append((key,label,short,actions[fkey]))
    import lucytop.core.keys as lucy_keys
    mind=lucy_keys.fkey("mind")   # the Mind window's button (F10 shipped), when it is bound
    if mind and mind in actions:
        buttons.insert(-1,("Mind",f"{mind} Mind",f"{mind} Mind",actions[mind]))
    words=lucy_config.get("ui.pause_words")   # while paused the button reads ▶ Resume (beta B33): a tmux conditional
    paused=lambda text:"#{?#{@lucy_paused},"+str(words["resume"])+","+text+"}"
    buttons.append(("P",paused(f"{lucy_config.get('ui.pause_key')} {words['pause']}"),paused(str(words["pause"])),
                    shlex.join(["run-shell","-b",shlex.join([sys.executable,LAUNCHER,"--pause","toggle"])+" >/dev/null 2>&1 || true"])))
    buttons.append(("zoom","Zoom","Zoom","resize-pane -Z"))
    pop=str(lucy_config.get("ui.popout.button"))   # B9: the focused pane full size in a new terminal window
    buttons.append(("W",pop,pop.split()[0],shlex.join(["run-shell","-b",shlex.join([sys.executable,LAUNCHER,"--popout"])+" '#{pane_id}' >/dev/null 2>&1 || true"])))
    buttons.append(("detach","Detach","Detach","detach-client"))
    tiers=status_tiers(buttons)
    main_call("set-option","-t","main","status-position","bottom")
    main_call("set-option","-t","main","status","on")
    main_call("set-option","-t","main","status-style","bg=colour234,fg=colour252")
    # Store the styles separately so their colour commas stay outside conditionals.
    for name,(_,bar) in tiers.items():
        main_call("set-option","-t","main","@bar_"+name,bar)
    if not main_call("show-options","-gqv",lucy_statusline.WIDTH_OPTION).strip().isdigit():
        main_call("set-option","-g",lucy_statusline.WIDTH_OPTION,"0")   # until the status line sets it (never unset: a number)
    main_call("set-option","-g",lucy_statusline.WIDE_WIDTH_OPTION,"9999")
    if not main_call("show-options","-gqv",lucy_statusline.WORK_WIDTH_OPTION).strip().isdigit():
        main_call("set-option","-g",lucy_statusline.WORK_WIDTH_OPTION,"9999")   # B10: no work words until the status line sets them   # words only once the status line set them (B26)
    for name in (lucy_statusline.COMPACT_WIDTH_OPTION,lucy_statusline.BARE_WIDTH_OPTION,lucy_statusline.MIN_WIDTH_OPTION):   # B70: unset until the status line sets them
        if not main_call("show-options","-gqv",name).strip().isdigit():
            main_call("set-option","-g",name,"9999")
    main_call("set-option","-t","main","status-format[0]",status_format(tiers))
    commands=[shlex.join(["if-shell","-F","#{==:#{mouse_status_range},"+lucy_statusline.DECISIONS+"}",lucy_statusline.click_action()]),
              shlex.join(["if-shell","-F","#{==:#{mouse_status_range},"+lucy_statusline.NOW+"}",mind_action()])]   # plan 44 T5: the voices' focus opens F10
    for key,_,_,action in buttons:
        commands.append(shlex.join(["if-shell","-F","#{==:#{mouse_status_range},"+key+"}",action]))
    main_call("bind-key","-n","MouseDown1Status"," ; ".join(commands))


REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the checkout (src/lucytop/cli.py)
LAUNCHER = os.path.join(REPO,"lucytop.py")   # every pane and child runs LucyTop through the root launcher
NO_CLAUDE = ["/bin/zsh","-c","echo 'Claude Code unavailable. Opening Zsh.'; exec /bin/zsh -l"]   # unused: a voice pane shows its card (beta B22)


# Buttons dropped first from the narrowest status bar.
TINY_DROP=tuple(lucy_config.get("ui.status_drop_narrow"))


def status_tiers(buttons):
    """Return {name: (visible width, tmux markup)} for the long, short and tiny bars."""
    import re
    def cells(text):   # a #{?cond,a,b} label: the wider of its two faces
        got=re.fullmatch(r"#\{\?#\{[^}]*\},(.*),(.*)\}",text)
        return max(len(got.group(1)),len(got.group(2))) if got else len(text)
    def render(items,short):
        texts=[(key,brief if short else label) for key,label,brief,_ in items]
        markup=" ".join("#[range=user|"+key+",bold,fg=colour232,bg="+
                        ("colour210" if key=="quit" else "colour81" if key in ("Home","T","Logs","C","B","Rail","Ctl","CC")
                         else "#{?#{@lucy_paused},colour214,colour252}" if key=="P" else "colour252")+
                        "] "+text+" #[norange,default]" for key,text in texts)
        # the status line's ⏸ PAUSED mark is reserved too, so pausing never drops buttons to a shorter tier (B33)
        return sum(cells(text)+2 for _,text in texts)+max(0,len(texts)-1)+lucy_statusline.PAUSE_CELLS,markup
    must=[b for b in buttons if b[0] not in OPTIONAL]
    out={"long":render(must,False),"short":render(must,True),"tiny":render([b for b in must if b[0] not in TINY_DROP],True)}
    if len(must)<len(buttons):   # B9: the same bars with the optional buttons (⧉), each chosen only when it fits as is
        out.update({"long_pop":render(buttons,False),"short_pop":render(buttons,True)})
    return out


OPTIONAL=("W",)   # B9: status-bar buttons shown only where the bar already fits with them (the ⧉ never drops another)
TIER_ORDER=("long_pop","long","short_pop","short")   # widest first; tiny when none fits


def status_format(tiers):
    # Numeric comparison (e|>=); a plain >= compares the widths as strings. The status line (plane/statusline.py:
    # host, ⚖ n, tasks, voices, ⏸) sits at the right end.
    # A tier is chosen only when the status line (@lucy_status_w, its drawn width) fits beside it, so ⏸ and the voice
    # marks at its end are never cut off (and stay clickable).
    # B26: beside the long bar, when both fit, the status line with ⚖ n in words (@lucy_status_wide); else ⚖ n.
    # B10: the background work in words (@lucy_work) left of it only when the chosen tier leaves room for both, so it
    # never makes the bar drop a button: room with the wide line, or (no room for the wide line) with the plain one.
    room=lambda n,option=lucy_statusline.WIDTH_OPTION:"#{e|>=:#{client_width},#{e|+:"+str(n)+",#{"+option+"}}}"
    work_w=lucy_statusline.WORK_WIDTH_OPTION
    both=lambda n,option:"#{e|>=:#{client_width},#{e|+:#{e|+:"+str(n)+",#{"+option+"}},#{"+work_w+"}}}"
    def work(n,wide=True):
        if not wide:   # a short or tiny bar never shows the wide line
            return "#{?"+both(n,lucy_statusline.WIDTH_OPTION)+",#{"+lucy_statusline.WORK_OPTION+"},}"
        return ("#{?"+both(n,lucy_statusline.WIDE_WIDTH_OPTION)+",#{"+lucy_statusline.WORK_OPTION+"},#{?"+
                room(n,lucy_statusline.WIDE_WIDTH_OPTION)+",,#{?"+both(n,lucy_statusline.WIDTH_OPTION)+",#{"+lucy_statusline.WORK_OPTION+"},}}}")
    order=[t for t in TIER_ORDER if t in tiers]
    def chosen(pick,i=0):   # the first tier (widest first) whose bar fits beside the status line, else tiny
        return pick("tiny") if i>=len(order) else "#{?"+room(tiers[order[i]][0])+","+pick(order[i])+","+chosen(pick,i+1)+"}"
    def line(t):   # B26: ⚖ n in words beside a long bar when both fit
        if t=="tiny":   # B70: the narrowest bar never cuts a mark: the whole line, else compact, else bare (no own use), else ⚖ n and ⏸ alone
            return ("#{?"+room(tiers[t][0])+",#{@lucy_status},#{?"+room(tiers[t][0],lucy_statusline.COMPACT_WIDTH_OPTION)+
                    ",#{"+lucy_statusline.COMPACT_OPTION+"},#{?"+room(tiers[t][0],lucy_statusline.BARE_WIDTH_OPTION)+
                    ",#{"+lucy_statusline.BARE_OPTION+"},#{"+lucy_statusline.MIN_OPTION+"}}}}")
        if not t.startswith("long"):
            return "#{@lucy_status}"
        return "#{?"+room(tiers[t][0],lucy_statusline.WIDE_WIDTH_OPTION)+",#{"+lucy_statusline.WIDE_OPTION+"},#{@lucy_status}}"
    return chosen(lambda t:"#{E:@bar_"+t+"}")+STATUS_ALIGN+chosen(lambda t:work(tiers[t][0],t.startswith("long"))+line(t))+" "


# Scripts that moved into src/lucytop (Task 14; the root shims went in Stage 3). A pane whose start command still names
# an old path gets the new one when it is respawned, never restarted for it.
MOVED = {"lucy_panes.py":"src/lucytop/lucy/panes.py","lucy_mcp.py":"src/lucytop/lucy/mcp.py",
         "lazy_terminal.py":"src/lucytop/lazy/terminal.py","lazy_header.py":"src/lucytop/lazy/header.py",
         "lazy_machine.py":"src/lucytop/lazy/machine.py"}


def upgrade_command(start):
    """A pane start command (#{pane_start_command}) with this checkout's moved scripts at their package paths, as
    argv; None if it names none of them."""
    try:
        words=shlex.split(start)
    except ValueError:
        return None
    new=[os.path.join(REPO,MOVED[os.path.basename(w)]) if os.path.basename(w) in MOVED and os.path.dirname(w)==REPO else w
         for w in words]
    return new if new!=words else None


STATUS_ALIGN = "#[align=right,default]"
STATUS = STATUS_ALIGN+"#{@lucy_status} "   # the status line kept by plane/statusline.py (host, ⚖ n, tasks, voices, ⏸ PAUSED)


def lucy_title():
    return lucy_config.get("claude.lucy.title")


def claude_command():
    """F4: Lucy Claude, Claude Code with the LucyTop tools, working in the LucyTop folder."""
    return lucy_panes.launch_argv(lucy_panes.LUCY),lucy_title()   # missing Claude Code: the pane's card says so (B22)


def home_command():
    return [sys.executable,LAUNCHER,"--home"]


def console_command():
    return [sys.executable,LAUNCHER,"--console"]


def pane_command(key):
    """The usual command of each main-layout pane. Lazy owns its feed and header panes; the old keys Rail, T and Logs
    are the grid now."""
    if key=="C":
        return claude_command()[0]
    if key in ("Home",*HOME_ALIASES):
        return home_command()
    return {"B":["/usr/bin/env","LUCY_DASHBOARD=1",sys.executable,LAUNCHER,"--lazy"]}[key]


def leaf_start():
    """The leaf pane's first document (<data folder>/views/control/leaf.md) and its command (ui/leafpane.py)."""
    import lucytop.ui.leafpane as lucy_leafpane
    import lucytop.ui.sources as lucy_sources
    path=lucy_config.data_dir()/"views"/"control"/"leaf.md"
    try:
        lucy_config.private_folder(lucy_config.data_dir())
        lucy_sources.write_view(path,"# Lucy Control\n\nSelect a row: its document shows here, live.\n"
                                "Enter opens it · e edits it here · w opens it in a new terminal window.\n")
    except OSError:
        pass
    return lucy_leafpane.command(path)


def control_command(kind):
    """Lucy Control's panes: the console (the old kinds settings, services, prompts and meta are its sections), the
    leaf pane and Luke (claude, the CC slot)."""
    if kind=="claude":
        return lucy_panes.launch_argv(lucy_panes.CONTROL)
    if kind=="leaf":
        return leaf_start()
    if kind in ("console",*CONTROL_ALIASES):
        return console_command()
    raise ValueError(f"no Lucy Control pane {kind!r}")


def control_action():
    """Plain tmux, never a synchronous Python start: select Control if it exists, else heal it in the background. With
    decisions open (the status mark @lucy_decisions is set) the console opens Decisions (0 typed into it; run-shell -C
    runs a tmux command, its target expanded from @lucy_ctl_console)."""
    heal=shlex.join(["run-shell","-b",shlex.join([sys.executable,LAUNCHER,"--control","--select"])])
    decisions=shlex.join(["if-shell","-F","#{@lucy_decisions}",'run-shell -C "send-keys -t #{@lucy_ctl_console} 0"'])
    console='run-shell -C "select-pane -t #{@lucy_ctl_console}"'
    return shlex.join(["if-shell","-F","#{N/w:Control}",f"select-window -t main:Control ; {console} ; {decisions}",heal])


def select_control():
    """--control --select: the window and its console, Decisions when decisions are open (as F8 does)."""
    main_call("select-window","-t","main:Control")
    pane=option("ctl_console").strip()
    if pane.startswith("%"):
        main_call("select-pane","-t",pane)
        if main_call("show-options","-gqv","@lucy_decisions").strip():
            main_call("send-keys","-t",pane,"0")


def mind_command(kind):
    """A Mind window pane (ui/mindwindow.py): --mind-pane mind|thoughts|bus."""
    return [sys.executable,LAUNCHER,"--mind-pane",kind]


def mind_action():
    """The Mind window's F-key: plain tmux selects it when it exists, and --mind-window builds or heals it (a closed or
    dead pane comes back alone) in the background, never a synchronous Python start."""
    heal=shlex.join(["run-shell","-b",shlex.join([sys.executable,LAUNCHER,"--mind-window"])+" >/dev/null 2>&1 || true"])
    return shlex.join(["if-shell","-F","#{N/w:Mind}","select-window -t main:Mind"])+" ; "+heal


def mind_widths(width):
    """(mind, thoughts, bus) column widths for a Mind window this wide: ui.mind_window.mind_share and thoughts_share of
    the width, the bus the rest (two columns go to the borders)."""
    room=max(3,width-2)
    mind=max(1,min(room-2,round(width*float(lucy_config.get("ui.mind_window.mind_share")))))
    thoughts=max(1,min(room-mind-1,round(width*float(lucy_config.get("ui.mind_window.thoughts_share")))))
    return mind,thoughts,max(1,room-mind-thoughts)


def _windows(name):
    """Window ids of main's windows with this name, in tmux's order."""
    return [line.split(" ",1)[0] for line in main_call("list-windows","-t","main","-F","#{window_id} #{window_name}").splitlines()
            if line.split(" ",1)[1:]==[name]]


def _locked(name,wait,fn):
    """fn() under <data folder>/<name> (flock), so two starts never make two windows."""
    import fcntl
    root=lucy_config.data_dir()
    lucy_config.private_folder(root)
    with open(root/name,"a+") as handle:
        deadline=time.monotonic()+float(wait)
        while True:
            try:
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic()>=deadline:
                    raise RuntimeError(f"another start holds {name}")
                time.sleep(.05)
        return fn()


def mind_window(select=True,heal_only=False):
    """Window main:Mind: one view (ui/mindwindow.py MindWindow: the voices' header over Attention, Thinking and
    Happening), serialized by mind.lock. Its pane is found by title; a dead one is respawned. heal_only: only an
    existing window is repaired (restore_main); none is made. Returns {"window": pane}."""
    import lucytop.ui.mindwindow as lucy_mindwindow
    found=_locked("mind.lock",lucy_config.get("ui.mind_window.lock_wait"),lambda: _mind_window(heal_only))
    if found and select:
        main_call("select-window","-t","main:"+lucy_mindwindow.WINDOW)
    if found and not heal_only:
        bind_pause()
        lucy_statusline.refresh_soon()
    return found


def _mind_window(heal_only=False):
    """One pane (plan 44 T2): the Mind window's view (--mind-pane window), titled TITLES["window"]. An older window with
    the three side-by-side panes is upgraded in place: its first pane restarts as the view, the others close."""
    import lucytop.ui.mindwindow as lucy_mindwindow
    kind=lucy_mindwindow.LAYOUT
    name=lucy_mindwindow.TITLES[kind]
    found_windows=_windows(lucy_mindwindow.WINDOW)
    for extra in found_windows[1:]:
        main_call("kill-window","-t",extra)
    window=found_windows[0] if found_windows else None
    panes=_panes(window) if window else {}
    if window and not panes:   # a window tmux lists but cannot show: made again
        main_call("kill-window","-t",window)
        window=None
    if not window and heal_only:
        return {}
    pane=next((p for p,(_,t) in panes.items() if t==name),"")
    old=[p for p,(_,t) in panes.items() if t in {lucy_mindwindow.TITLES[k] for k in lucy_mindwindow.KINDS}]   # only ours
    if not window:
        pane=main_call("new-window","-d","-P","-F","#{pane_id}","-t","main:","-n",lucy_mindwindow.WINDOW,*mind_command(kind))
    elif not pane and old:   # the older three panes: the first one becomes the view
        pane=old[0]
        main_call("respawn-pane","-k","-t",pane,*mind_command(kind))
    elif not pane:   # only the owner's own panes are left: the view comes back beside them
        pane=main_call("split-window","-d","-b","-h","-P","-F","#{pane_id}","-t",next(iter(panes)),*mind_command(kind))
    elif panes[pane][0]=="1":
        main_call("respawn-pane","-t",pane,*mind_command(kind))
    for other in old:   # the old Mind panes close; a pane the owner split into main:Mind is left alone
        if other!=pane:
            main_call("kill-pane","-t",other)
    title(pane,name)
    for key in (kind,*lucy_mindwindow.KINDS):   # read_pane's mind, thoughts and bus are regions of this one pane
        set_option("mind_"+key,pane)
    main_call("set-option","-p","-t",pane,"@lucy_view","1")   # F1 is the pane's own help
    return {kind:pane}


def mind_pane(screen,kind):
    """--mind-pane KIND: one Mind window pane (ui/mindwindow.py), its feed on a bus subscriber thread."""
    import lucytop.ui.mindwindow as lucy_mindwindow
    lucy_mindwindow.view(screen,read_key,lucy_mindwindow.make(kind))


def bind_control():
    main_call("bind-key","-n","F8",control_action())


def bind_pause():
    """ui.pause_key (F12) toggles the global pause in the background on every window (a root binding; its output and
    exit status are discarded, since tmux would show either in view mode in the focused pane); the status line leads
    status-right."""
    main_call("bind-key","-n",str(lucy_config.get("ui.pause_key")),"run-shell","-b",
              shlex.join([sys.executable,LAUNCHER,"--pause","toggle"])+" >/dev/null 2>&1 || true")
    main_call("set-option","-t","main","status-right",STATUS)


def start_control():
    """Create main:Control in a detached child so LucyTop's start never waits on it."""
    try:
        _spawn([sys.executable,LAUNCHER,"--control"],start_new_session=True,
               stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    except OSError as exc:
        print(f"Lucy Control skipped: {exc}",file=sys.stderr)


def control_back():
    """Leave Lucy Control for Home without ending any pane's process."""
    try:
        main_call("select-window","-t","main:LucyTop")
        main_focus("Home")
    except (RuntimeError,OSError,subprocess.SubprocessError):
        pass


def control_page():
    """Window main:Control: the console (left, top), the leaf pane under it and the AI column on the right (Luke by
    default). Serialized by a lock in the data folder, so F8 presses, start_control and a second client never make two
    windows. See _control_page for the repair and the in-place upgrade of an older window."""
    import fcntl
    root=lucy_config.data_dir()
    lucy_config.private_folder(root)
    with open(root/"control.lock","a+") as handle:
        deadline=time.monotonic()+float(lucy_config.get("ui.control.lock_wait"))
        while True:
            try:
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic()>=deadline:
                    raise RuntimeError("Lucy Control: another start holds control.lock")
                time.sleep(.05)
        _control_page()
    bind_pause()
    lucy_statusline.refresh_soon()


def _panes(window):
    """{pane id: (dead, title)} of a window, in tmux's order; {} when it is gone."""
    try:
        records=main_call("list-panes","-t",window,"-F","#{pane_id} #{pane_dead} #{@lucy_title}")
    except RuntimeError:
        return {}
    out={}
    for line in records.splitlines():
        fields=line.split(" ",2)
        if len(fields)>=2 and fields[0].startswith("%"):
            out[fields[0]]=(fields[1],fields[2] if len(fields)>2 else "")
    return out


def _alive_anywhere(pane):
    """The window name a pane is in, or "" when it is gone (a voice may live in either window's column)."""
    if not pane.startswith("%"):
        return ""
    try:
        return main_call("display-message","-p","-t",pane,"#{window_name}")
    except RuntimeError:
        return ""


def _voice_command(key):
    return ("-c",REPO,*(claude_command()[0] if key=="C" else control_command("claude")))


VOICE_OPTION = {"C":"C","CC":"ctl_claude"}   # each voice's pane key: @lucy_C (Lucy), @lucy_ctl_claude (Luke)


def heal_titles(panes):
    """Retitle a voice pane still showing an earlier title (lucy_panes.OLD_TITLES: "Luke · advises" before plan 44
    T4d) in place: nothing restarts, the conversation stays. panes: {pane id: (dead, title)}."""
    for pane,(_,t) in panes.items():
        if t in lucy_panes.OLD_TITLES:
            title(pane,lucy_panes.CONTROL_NAME)
            panes[pane]=(panes[pane][0],lucy_panes.CONTROL_NAME)


def _voice_title(key):
    return lucy_title() if key=="C" else lucy_panes.CONTROL_NAME


def _control_page():
    found_windows=[line.split(" ",1)[0] for line in main_call("list-windows","-t","main","-F","#{window_id} #{window_name}").splitlines()
                   if line.split(" ",1)[1:]==["Control"]]
    for extra in found_windows[1:]:
        main_call("kill-window","-t",extra)
    window=found_windows[0] if found_windows else None
    panes=_panes(window) if window else {}
    if window and not panes:   # a window tmux lists but cannot show (being made or gone): made again
        main_call("kill-window","-t",window)
        window=None
    lucy,luke=option("C"),option("ctl_claude")
    heal_titles(panes)
    console=next((p for p,(_,t) in panes.items() if t==CONSOLE_TITLE),"")
    leaf=next((p for p,(_,t) in panes.items() if t==LEAF_TITLE),"")
    old=[p for p,(_,t) in panes.items() if t in OLD_CONTROL]
    stale_cc=next((p for p,(_,t) in panes.items() if t in OLD_CC),"")
    voice=next((p for p in panes if p in (lucy,luke) and p!=stale_cc),"")
    ai,rows=control_geometry(*_window_size(window or "main"))
    if not window:
        console=main_call("new-window","-d","-P","-F","#{pane_id}","-t","main:","-n","Control",*control_command("console"))
    elif not console:
        if old:   # an older Control: the console takes the Settings pane's place (respawned in place, never a new split)
            console=old.pop(0)
            main_call("respawn-pane","-k","-t",console,*control_command("console"))
        else:
            console=main_call("split-window","-d","-b","-h","-P","-F","#{pane_id}","-t",voice or stale_cc or next(iter(panes)),
                              *control_command("console"))
    elif panes.get(console,("0",))[0]=="1":
        main_call("respawn-pane","-t",console,*control_command("console"))
    title(console,CONSOLE_TITLE)
    if stale_cc:   # the CC pane before Luke: Luke now, a new conversation in the same pane (plan 36 T5)
        main_call("respawn-pane","-k","-t",stale_cc,*_voice_command("CC"))
        title(stale_cc,lucy_panes.CONTROL_NAME)
        set_option("ctl_claude",stale_cc)
        voice,luke=stale_cc,stale_cc
    if not voice:   # Control's column holds the voice no window shows: Luke, unless he is alive and Lucy is not
        key="CC" if not _alive_anywhere(luke) else "C" if not _alive_anywhere(lucy) else None
        if key:
            voice=main_call("split-window","-d","-f","-h","-l",str(ai),"-P","-F","#{pane_id}","-t",console,*_voice_command(key))
            title(voice,_voice_title(key))
            set_option(VOICE_OPTION[key],voice)
    elif panes.get(voice,("0",))[0]=="1":
        main_call("respawn-pane","-t",voice,*_voice_command("C" if voice==lucy else "CC"))
    for extra in old:   # the rest of an older Control, closed once the console is up
        main_call("kill-pane","-t",extra)
    if not leaf:
        leaf=main_call("split-window","-d","-v","-l",str(rows),"-P","-F","#{pane_id}","-t",console,*control_command("leaf"))
    elif panes.get(leaf,("0",))[0]=="1":
        main_call("respawn-pane","-t",leaf,*control_command("leaf"))
    title(leaf,LEAF_TITLE)
    if old or stale_cc:   # an upgraded window: the column full height on the right, the leaf under the console
        if voice:
            main_call("move-pane","-d","-f","-h","-l",str(ai),"-s",voice,"-t",console)
        main_call("move-pane","-d","-v","-l",str(rows),"-s",leaf,"-t",console)
    set_option("ctl_console",console)
    set_option("ctl_leaf",leaf)
    main_call("set-option","-p","-t",console,"@lucy_view","1")
    for kind in CONTROL_ALIASES:
        set_option("ctl_"+kind,console)


def _window_size(window):
    try:
        w,h=main_call("display-message","-p","-t",window,"#{window_width} #{window_height}").split()
        return int(w),int(h)
    except (RuntimeError,ValueError):
        size=shutil.get_terminal_size()
        return size.columns,size.lines


# A pane's border title (B4, B19): the shown voice's column title (ui/column.TITLE), else a live title (Lazy's one-line
# header, lazy/header.LIVE_TITLE), else @lucy_title; cut to the pane's width with "…" so it never wraps or spills, and
# it starts with the voice's (or pane's) name, so the name is what always stays. The border is tmux's, fixed at the
# top of the pane: it never scrolls with the pane's output.
BORDER_FORMAT=(" #{=/#{e|-:#{pane_width},5}/…:#{?#{@lucy_column_title},#{@lucy_column_title},"
               "#{?#{@lucy_live_title},#{@lucy_live_title},#{@lucy_title}}}} ")


def border_options():
    """The pane borders of every window (ui.focus, owner beta B28): the focused pane's border in active_border and its
    title in active_title (commas become spaces: a comma would end the #{?} branch), the others plain."""
    focus=lucy_config.get("ui.focus")
    title=str(focus["active_title"]).replace(","," ")
    return {"pane-border-style":str(focus["border"]),"pane-active-border-style":str(focus["active_border"]),
            "pane-border-format":f"#{{?pane_active,#[{title}]{BORDER_FORMAT}#[default],{BORDER_FORMAT}}}"}


def restore_main():
    """Repair the Home window on reattach, and upgrade an older one in place: the Dashboard pane becomes the grid
    (respawned in place), the Rail, Connections and Logs panes close once the grid is up, and Lucy (C) and Lazy (B,
    with its companions) are never restarted while alive; then reflow_main moves the AI column and Lazy into place.
    Returns the grid's pane id."""
    panes=_panes("main:LucyTop")
    heal_titles(panes)
    start_collector()
    start_control()
    try:
        mind_window(select=False,heal_only=True)   # an open Mind window: a dead or closed pane comes back alone
    except (RuntimeError,OSError,subprocess.SubprocessError) as exc:
        print(f"Mind window repair skipped: {exc}",file=sys.stderr)
    if not panes:
        return option("Home")
    first=next(iter(panes))
    for name,value in border_options().items():   # an older layout's static title shows the column's too; the focus mark
        main_call("set-option","-g",name,value)
    if main_call("display-message","-p","-t",first,"#{window_zoomed_flag}")=="1":
        main_call("resize-pane","-Z","-t",first)
    found={}
    for key,shortcut in (("Home","F2"),("T","F3"),("Logs","F7"),("C","F4"),("B","F5"),("Rail","F6"),("feed","Activity Feed"),("header","·   F5")):
        saved=option(key)
        if key=="C" and saved.startswith("%") and saved not in panes and _alive_anywhere(saved):
            found[key]=saved   # Lucy is in Lucy Control's column (F4/F9): kept there
            continue
        olds=OLD_HOME.get(key,())
        current=saved if saved in panes and (key not in HOME_ALIASES or panes[saved][1] in olds) else next(
            (p for p,(_,t) in panes.items() if (t in olds if key in HOME_ALIASES else shortcut in t and (key=="header" or "·" not in t))),"")
        if current!=saved and key not in HOME_ALIASES:
            set_option(key,current)
        found[key]=current
    import lucytop.lazy.header as lazy_header
    keep=lazy_header.companions()
    for part in ("header","feed"):
        panel=found[part]
        if panel and not keep:   # ui.lazy.companions off: an older layout's banner and feed close (Lazy itself stays)
            main_call("kill-pane","-t",panel)
            main_call("set-option","-u","-t","main","@lucy_"+part)
            found[part]=""
        elif panel and panes[panel][0]=="1":
            if found["B"] and panes[found["B"]][0]=="0":
                start=main_call("display-message","-p","-t",panel,"#{pane_start_command}") if part=="header" else ""
                main_call("respawn-pane","-t",panel,*(upgrade_command(start) or ()))
            else:
                main_call("kill-pane","-t",panel)
                main_call("set-option","-u","-t","main","@lucy_"+part)
    home=found["Home"]
    if home:
        dead,now=panes[home]
        if now!=HOME_TITLE or not lucy_panes.persistent("Home"):
            main_call("respawn-pane","-k","-t",home,*pane_command("Home"))   # a viewer: the grid, fresh
        elif dead=="1":
            main_call("respawn-pane","-t",home,*pane_command("Home"))
    else:
        below=found["B"] if found["B"] in panes else ""
        target=below or next((p for p in (found["C"],_home_voice(panes)) if p in panes),first)
        home=main_call("split-window","-d","-b","-v" if below else "-h","-P","-F","#{pane_id}","-t",target,*pane_command("Home"))
    title(home,HOME_TITLE)
    set_option("Home",home)
    main_call("set-option","-p","-t",home,"@lucy_view","1")
    upgraded=False
    for key in HOME_ALIASES:   # the old Rail, Connections and Logs panes close once the grid is up
        pane=found[key]
        if pane and pane!=home and pane in panes:
            main_call("kill-pane","-t",pane)
            upgraded=True
        set_option(key,home)
    lucy=found["C"]
    if lucy in panes:
        dead,now=panes[lucy]
        if now!=lucy_title():   # an older layout (plain Claude in F4): replaced once; the saved conversation resumes
            main_call("respawn-pane","-k","-c",REPO,"-t",lucy,*claude_command()[0])
            title(lucy,lucy_title())
        elif dead=="1":
            main_call("respawn-pane","-c",REPO,"-t",lucy,*claude_command()[0])
    elif not lucy and not _home_voice(panes):   # no voice in Home's column: Lucy, as at the first start
        ai,_=home_geometry(*_window_size("main:LucyTop"))
        lucy=main_call("split-window","-d","-f","-h","-l",str(ai),"-c",REPO,"-P","-F","#{pane_id}","-t",home,*claude_command()[0])
        set_option("C",lucy)
        title(lucy,lucy_title())
    lazy=found["B"]
    if lazy and panes[lazy][0]=="1":
        main_call("respawn-pane","-t",lazy)   # Lazy is never restarted while alive (its shell, its conversation)
    main_call("set-option","-t","main","@lucy_upgraded","1" if upgraded else "0")
    return home


def _home_voice(panes=None):
    """The voice pane in Home's AI column (Lucy or Luke), or ""."""
    panes=panes if panes is not None else _panes("main:LucyTop")
    return next((p for p in (option("C"),option("ctl_claude")) if p in panes),"")


def reflow_main(width,height,reattach=False,companions=True):
    """Move existing panes into the Home layout without restarting the processes inside them: the AI column full
    height on the right, Lazy under the grid (its companions rejoined), then size_main.
    companions=False: a freshly respawned Lazy is recreating its own feed and header."""
    home,lazy,feed,header=option("Home"),option("B"),option("feed"),option("header")
    if not companions:
        feed=header=""
    if not (home.startswith("%") and lazy.startswith("%")):
        return
    ai,rows=home_geometry(width,height)
    voice=_home_voice()
    if reattach:
        if voice:
            main_call("move-pane","-d","-f","-h","-l",str(ai),"-s",voice,"-t",home)
        main_call("move-pane","-d","-v","-l",str(rows),"-s",lazy,"-t",home)
    rejoin_companions(lazy,option("feed"),option("header"),rows,width-ai-1)
    size_main(width,height,home,lazy,voice,option("feed"),option("header"))


def rejoin_companions(lazy,feed,header,height,right):
    """Keep Lazy's banner above it and its Activity Feed below it, in Lazy's own column.
    Either can be left behind when F5 is moved while Lazy is still creating them."""
    def column(pane):
        return main_call("display-message","-p","-t",pane,"#{pane_left} #{pane_width}")
    try:
        home=column(lazy)
    except RuntimeError:
        return
    for pane,flags in ((feed,["-v","-l",str(feed_height(height))]),
                       (header,["-b","-v","-l",str(header_height(right,height-4-feed_height(height)))])):
        if not pane.startswith("%"):
            continue
        try:
            if column(pane)!=home:
                main_call("move-pane","-d",*flags,"-s",pane,"-t",lazy)
        except RuntimeError:
            continue  # gone, or already being rebuilt by Lazy


def feed_height(height):
    """Activity Feed rows under Lazy Terminal: about a quarter of Lazy's area."""
    return max(2,height//4)


def header_height(width,room):
    """Lazy banner: the compact 11-row form unless the screen is very tall, so the
    space goes to typing and the feed instead."""
    import lucytop.lazy.header as lazy_header
    return max(1,min(lazy_header.banner_height(width,room if room>=60 else min(room,27)),max(1,room-5)))


def size_main(width,height,home,lazy,voice,feed="",header=""):
    """Only adjust existing splits: the AI column's width, the grid's height (Lazy's area is the rest), then Lazy's
    companions inside that area."""
    ai,rows=home_geometry(width,height,lazy_state())
    changes=[(voice,"-x",ai),(home,"-y",max(1,height-rows-1))]
    feed_rows=feed_height(rows) if feed else 0
    if feed:
        changes.append((feed,"-y",feed_rows))
    if header:
        changes.append((header,"-y",header_height(width-ai-1,rows-feed_rows)))
    commands=[]
    for pane,axis,amount in changes:
        if not pane.startswith("%"):
            continue
        if commands:
            commands.append(";")
        commands.extend(["resize-pane","-t",pane,axis,str(amount)])
    if commands:
        main_call(*commands)


def size_control(width,height):
    """Lucy Control: the AI column's width and the leaf's height (best-effort)."""
    ai,rows=control_geometry(width,height)
    panes=_panes("main:Control")
    voice=next((p for p in (option("C"),option("ctl_claude")) if p in panes),"")
    commands=[]
    for pane,axis,amount in ((voice,"-x",ai),(option("ctl_leaf"),"-y",rows)):
        if pane.startswith("%") and pane in panes:
            commands+=([";"] if commands else [])+["resize-pane","-t",pane,axis,str(amount)]
    if commands:
        main_call(*commands)


def resize_current():
    # The window is already resized at this point. Read its usable dimensions,
    # not the dimensions of the pane or the non-interactive hook process.
    fields=main_call("display-message","-p","-t","main:LucyTop",
                     "#{window_width}|#{window_height}|#{window_zoomed_flag}|#{@lucy_Home}|#{@lucy_B}|#{@lucy_feed}|#{@lucy_header}").split("|")
    if len(fields)!=7 or not all(fields[3:5]):
        return
    if fields[2]!="0":
        # Zoomed: the layout hook re-runs this once the pane is unzoomed.
        main_call("set-option","-t","main","@lucy_resize_pending","1")
        return
    main_call("set-option","-u","-t","main","@lucy_resize_pending")
    width,height=int(fields[0]),int(fields[1])+1
    ai,rows=home_geometry(width,height)
    rejoin_companions(fields[4],fields[5],fields[6],rows,width-ai-1)
    size_main(width,height,fields[3],fields[4],_home_voice(),fields[5],fields[6])
    try:
        size_control(*_window_size("main:Control"))
    except RuntimeError:
        pass


def install_resize_hook():
    # Coalesce drag events: only start Python if this is still the latest size.
    tmux=shlex.join([shutil.which("tmux") or "tmux","-L",lucy_config.tmux_socket()])
    launch=shlex.join(["/usr/bin/env","LUCYTOP_SOCKET="+lucy_config.tmux_socket(),sys.executable,LAUNCHER,"--resize-main"])
    command=('sleep 0.12; current=$('+tmux+' display-message -p -t main:LucyTop '
             '"##{window_width}x##{window_height}"); '
             '[ "$current" = "#{window_width}x#{window_height}" ] || exit 0; exec '+launch)
    main_call("set-hook","-t","main","window-resized[71]","run-shell -b "+shlex.quote(command))
    main_call("set-hook","-t","main","window-layout-changed[71]",unzoom_hook(command))


def unzoom_hook(command):
    # A resize while zoomed is deferred. Re-run it once on unzoom. The flag is
    # cleared before sizing, so the panes size_main moves cannot loop.
    ready="#{&&:#{@lucy_resize_pending},#{==:#{window_zoomed_flag},0}}"
    then="set-option -u -t main @lucy_resize_pending ; run-shell -b "+shlex.quote(command)
    return "if-shell -F "+shlex.quote(ready)+" "+shlex.quote(then)


def key_problems():
    """keys.check() once at start: printed, and kept in @lucy_keys for anyone who looks (the views show keys.notice())."""
    import lucytop.core.keys as lucy_keys
    problems=lucy_keys.check()
    for line in problems:
        print(f"LucyTop keys: {line}",file=sys.stderr)
    return problems


def build_main(width,height):
    """Create the Home window on a new session: the grid, the AI column (Lucy) and Lazy under the grid. Returns the
    grid's pane id. On a failure the half-made session is removed."""
    ai,rows=home_geometry(width,height)
    root = main_call("new-session","-d","-P","-F","#{pane_id}","-s","main","-n","LucyTop",
                     "-x",str(max(60,width)),"-y",str(max(24,height)),*pane_command("Home"))
    if not root.startswith("%"):
        raise RuntimeError("tmux did not return the grid pane ID")
    try:
        for name,value in {
            "mouse":"on","status":"off","automatic-rename":"off",
            "pane-border-status":"top",**border_options(),
            "remain-on-exit":"on",
        }.items():
            main_call("set-option","-g",name,value)
        command,claude_title=claude_command()
        lucy=main_call("split-window","-d","-f","-h","-l",str(ai),"-P","-F","#{pane_id}","-c",REPO,"-t",root,*command)
        set_option("Home",root)
        title(root,HOME_TITLE)
        main_call("set-option","-p","-t",root,"@lucy_view","1")
        set_option("C",lucy)
        title(lucy,claude_title)
        for key in HOME_ALIASES:
            set_option(key,root)
        main_call("select-pane","-t",root)
    except Exception:
        subprocess.run([*MAIN,"kill-session","-t","main"],capture_output=True)
        raise
    return root


def main_page():
    """Start or reattach the main layout: Home (the grid, Lazy, the AI column) and Lucy Control (made in a detached
    child). A reattach repairs and, once, upgrades an older layout in place (restore_main, control_page)."""
    ensure_tmux_path()
    key_problems()
    size = shutil.get_terminal_size()
    probe = subprocess.run([*MAIN,"has-session","-t","main"],capture_output=True,text=True)
    if probe.returncode:
        if any(x in probe.stderr.lower() for x in ("permission denied","operation not permitted")):
            raise RuntimeError(probe.stderr.strip())
        root = build_main(size.columns,size.lines)
        start_collector()
        start_control()
    else:
        root = restore_main()
    lazy=add_lazy(size.columns,size.lines)
    try:
        reflow_main(size.columns,size.lines,not probe.returncode)
    except RuntimeError as exc:
        print(f"Layout adjustment skipped: {exc}",file=sys.stderr)
    bind_keys(root,lazy)
    bind_pause()
    bottom_bar(False)
    lucy_statusline.refresh_soon()   # a pause or decisions stored before this start show at once (bounded: ui.marks_timeout)
    try:
        install_resize_hook()
    except RuntimeError as exc:
        print(f"Automatic sizing unavailable: {exc}",file=sys.stderr)
    main_call("select-window","-t","main:LucyTop")
    # Zoom is always explicit.
    main_call("select-pane","-t",root)
    os.execvp("tmux",[*MAIN,"attach-session","-t","main"])


def home_pane(screen):
    """--home: the grid view (ui/home.py), with the status line's bus subscriber on a daemon thread."""
    import threading
    import lucytop.ui.home as lucy_home
    stop=threading.Event()
    lucy_statusline.start(stop)
    try:
        lucy_home.view(screen,read_key)
    finally:
        stop.set()


def console_pane(screen,section=None):
    """--console: Lucy Control's console (ui/console.py), its leaf pane follower and the live views' bus subscriber.
    --section N (B9's pop-out, outside the layout): that section, no leaf pane, nothing remembered in tmux."""
    import threading
    import lucytop.plane.views as lucy_views
    import lucytop.ui.console as lucy_console
    import lucytop.ui.leafpane as lucy_leafpane
    stop=threading.Event()
    lucy_views.start(stop)
    if section is not None:
        con=lucy_console.Console(tmux=lambda *a:"",pane="")
        con.show(section,remember=False)
        try:
            lucy_console.view(screen,read_key,con,None)
        finally:
            stop.set()
        return
    con=lucy_console.Console(leaf=lucy_leafpane.Leaf(heal=start_control))   # a missing leaf pane: --control repairs it
    con.open_section()
    try:
        lucy_console.view(screen,read_key,con,control_back)
    finally:
        stop.set()


def voice_key(voice,window):
    """--column-voice lucy|luke|swap --window NAME: F4/F9 pressed on that window (ui/column.show), or a click on its AI
    column's title (swap). Returns an exit status."""
    import lucytop.ui.column as lucy_column
    try:
        where=lucy_column.from_window(window) or "home"
        lucy_column.swap(where) if voice=="swap" else lucy_column.show(where,voice)
    except (ValueError,LookupError,RuntimeError,OSError,subprocess.SubprocessError) as exc:
        print(f"{voice}: {exc}",file=sys.stderr)
        return 1
    return 0


def keys_help(scope="views"):
    """--keys-help [lazy] (F1 outside the views): the key grammar (in Lazy: Lazy's keys, ui.lazy.help, then the
    F-keys), then waits for Enter."""
    import lucytop.core.keys as lucy_keys
    import lucytop.ui.help as lucy_help
    width=max(40,shutil.get_terminal_size().columns-2)
    notice=lucy_keys.notice()
    if scope=="lazy":
        lines=["Lazy Terminal (F5)",*[str(t) for t in lucy_config.get("ui.lazy.help") or []],"",*lucy_help.lines("fkeys",width)]
    else:
        lines=([notice,""] if notice else [])+[*lucy_help.lines("home",width),"",*lucy_help.lines("control",width)]
    print("\n".join(lines))
    try:
        input("\nEnter closes this help.")
    except (EOFError,KeyboardInterrupt):
        pass
    return 0


def dashboard(args):
    ensure_tmux_path()
    if not shutil.which("tmux"):
        raise SystemExit("tmux is required for --tmux. Run without it for single-pane mode.")
    tm = ["tmux", "-L", "lucytop", "-f", "/dev/null"]
    def call(*options):
        result = subprocess.run(tm + list(options), capture_output=True, text=True)
        if result.returncode:
            detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
            step = options[0]
            if step == "set-option":
                step += " " + options[-2]
            raise RuntimeError(f"tmux {step} failed — {detail}")
        return result.stdout.strip()

    probe = subprocess.run(tm + ["has-session", "-t", "lucytop"],
                           capture_output=True, text=True)
    if probe.returncode:
        if any(reason in probe.stderr.lower() for reason in
               ("permission denied", "operation not permitted")):
            raise RuntimeError("tmux cannot access its socket — " + probe.stderr.strip())
        def pane(name):
            return [sys.executable, LAUNCHER, "--dashboard-pane", "--view", name,
                    "--interval", str(args.interval), "--filter="+args.filter]
        size = shutil.get_terminal_size()
        created = call("new-session", "-d", "-P", "-F", "#{session_id} #{pane_id}", "-s", "lucytop",
                     "-x", str(max(100,size.columns)), "-y", str(max(30,size.lines)),
                     "-n", "Monitor", *pane("ports"))
        session_id, _, first = created.partition(" ")
        if not session_id.startswith("$") or not first.startswith("%"):
            raise SystemExit("tmux could not start a session. Try running from Terminal.")
        try:
            for option, value in {
                "mouse":"on", "status-style":"bg=colour234,fg=colour252",
                "pane-border-style":"fg=colour240", "pane-active-border-style":"fg=colour81",
                "status-left":"#[bold,fg=colour81] LucyTop  ",
                "status-left-length":"14", "window-status-current-format":"#[bold,fg=colour81] #W ", "window-status-format":" #W ", "automatic-rename":"off",
                "status-right-length":"80",
                "status-right":"1 Ports  2 Processes  3 Services  4 Report  Z Zoom  Q Quit All ",
            }.items():
                call("set-option", "-g", option, value)
            bottom = call("split-window","-d","-v","-l","48%","-P","-F","#{pane_id}",
                          "-t",first,*pane("services"))
            def split_right(left, view):
                return call("split-window","-d","-h","-P","-F","#{pane_id}",
                            "-t",left,*pane(view))
            process = split_right(first, "processes")
            report_id = split_right(bottom, "report")
            for number, pane_id in enumerate((first, process, bottom, report_id), 1):
                call("set-option", "-t", session_id, "@lucy_pane_"+str(number), pane_id)
            call("select-pane","-t",first)
        except Exception:
            subprocess.run(tm + ["kill-session","-t",session_id], capture_output=True)
            raise
    # Upgrade existing sessions without interrupting any running jobs.
    windows = call("list-windows", "-t", "lucytop", "-F", "#{window_name}").splitlines()
    call("set-option", "-t", "lucytop", "status-right-length", "32")
    call("set-option", "-t", "lucytop", "status-right", "Ctrl-b w windows • Ctrl-b d detach")
    call("set-option", "-g", "automatic-rename", "off")
    cwd = os.getcwd()
    if "Overview" not in windows:
        call("new-window", "-d", "-t", "lucytop:", "-n", "Overview",
             "-c", cwd, sys.executable, LAUNCHER, "--overview","--dashboard-pane")
        call("select-window","-t","lucytop:Overview")
    if "Terminal" not in windows:
        call("new-window", "-d", "-t", "lucytop:", "-n", "Terminal",
             "-c", cwd, "/bin/zsh", "-l")
    if "Claude" not in windows:
        claude = lucy_config.claude_cli()
        if claude:
            call("new-window", "-d", "-t", "lucytop:", "-n", "Claude",
                 "-c", cwd, "/bin/zsh", "-c", 'exec "$1"', "lucytop", claude)
        else:
            print("Claude Code was not found. Terminal and Monitor are available.",file=sys.stderr)
    os.execvp("tmux",tm+["attach-session","-t","lucytop"])


class Wheel(tuple):
    """A coalesced burst of wheel reports, ("mouse", button, x, y) like one report: .notches the reports read, .steps
    the notches to move after ui.mouse.acceleration (B8: a fast flick moves further; ui/scroll.Tracker)."""
    steps = notches = 1


WHEEL_V, WHEEL_H = {64: -1, 65: 1}, {66: -1, 67: 1}   # SGR wheel up/down, left/right
_queued = []   # decoded input read past a wheel burst, handed out first by the next read_key (curses thread only)


def read_key(screen):
    """Decode terminal keys and SGR mouse events, including older macOS curses. A wheel report starts a burst (a
    trackpad's two-finger scroll with momentum sends dozens): every wheel report already waiting, within
    ui.mouse.frame_ms, is summed into one Wheel per axis (net direction, .steps notches), so a view moves once a
    frame and never works through a backlog; the first non-wheel input read is kept for the next call. A vertical
    burst is accelerated by ui.mouse.acceleration (B8, ui/scroll.py)."""
    if _queued:
        return _queued.pop(0)
    key = _read_one(screen)
    if not (isinstance(key, tuple) and len(key) == 4 and key[0] == "mouse" and (key[1] in WHEEL_V or key[1] in WHEEL_H)):
        return key
    try:
        budget = max(0.0, float(lucy_config.get("ui.mouse.frame_ms"))/1000)
    except Exception:
        budget = 0.016
    net, where, end = {"v": 0, "h": 0}, key[2:], time.monotonic()+budget
    nxt = key
    try:
        while True:
            axis = "v" if nxt[1] in WHEEL_V else "h"
            net[axis] += (WHEEL_V if axis == "v" else WHEEL_H)[nxt[1]]
            where = nxt[2:]
            if time.monotonic() >= end:
                break
            screen.timeout(0)
            try:
                nxt = _read_one(screen)
            except c.error:
                break
            if not (isinstance(nxt, tuple) and len(nxt) == 4 and nxt[0] == "mouse" and (nxt[1] in WHEEL_V or nxt[1] in WHEEL_H)):
                if nxt is not None:
                    _queued.append(nxt)
                break
    finally:
        screen.timeout(100)
    out = []
    for axis, buttons in (("v", (64, 65)), ("h", (66, 67))):
        if net[axis]:
            got = Wheel(("mouse", buttons[net[axis] > 0], *where))
            got.notches = abs(net[axis])
            try:
                got.steps = lucy_scroll.TRACKER.steps(got.notches, 1 if net[axis] > 0 else -1) if axis == "v" else got.notches
            except Exception:
                got.steps = got.notches
            out.append(got)
    if not out:
        return None
    _queued[:0] = out[1:]
    return out[0]


def _read_one(screen):
    """One key or SGR mouse report (read_key without the wheel coalescing)."""
    key = screen.get_wch()
    if key != "\x1b":
        return key
    seq = ""
    screen.timeout(35)
    try:
        for _ in range(40):
            part = screen.get_wch()
            if not isinstance(part, str):
                return part
            seq += part
            if len(seq) == 1 and part not in "[O":
                return "\x1b"
            if len(seq) > 1 and "@" <= part <= "~":
                break
    except c.error:
        return "\x1b"
    finally:
        screen.timeout(100)
    if seq.startswith("[<") and seq.endswith("M"):
        try:
            button, x, y = map(int, seq[2:-1].split(";"))
        except ValueError:
            return None
        return ("mouse", button & ~28, x-1, y-1)
    return {"A":c.KEY_UP,"B":c.KEY_DOWN,"C":c.KEY_RIGHT,"D":c.KEY_LEFT,
            "H":c.KEY_HOME,"F":c.KEY_END,"1~":c.KEY_HOME,"4~":c.KEY_END,
            "5~":c.KEY_PPAGE,"6~":c.KEY_NPAGE,**FKEY_SEQUENCES}.get(seq[1:])


# F1-F12 as raw sequences (a view that turned keypad off, e.g. Connections): xterm/tmux SS3 and CSI forms.
FKEY_SEQUENCES = {**{f: c.KEY_F1+i for i,f in enumerate("PQRS")},
                  **{f"{n}~": c.KEY_F1+i for i,n in enumerate((11,12,13,14,15,17,18,19,20,21,23,24))}}


def open_view(screen, args, key):
    """Temporarily use the same terminal, preserving the overview's samples."""
    import copy
    if getattr(args,"main_pane",False) and key in "1234567":
        dest = "Rail" if key in "127" else "Home"
        try:
            error = main_focus(dest)
            if not error:
                pane = main_call("show-options","-qv","-t","main","@lucy_"+dest)
                # Only type the key into the dashboard grid, not into an open
                # inspector, search, log or monitor view.
                if main_call("show-options","-pqv","-t",pane,"@lucy_busy")!="1":
                    main_call("send-keys","-t",pane,"-l",key)
            return error
        except (RuntimeError,OSError,subprocess.SubprocessError) as exc:
            return str(exc)
    if getattr(args,"main_pane",False) and key in ("T","C","B","Q"):
        try:
            if key=="Q":
                return main_call("kill-session","-t","main")
            return main_focus(key)
        except (RuntimeError,OSError,subprocess.SubprocessError) as exc:
            return str(exc)
    if key=="L":
        from lucytop.ui.system_log import view
        return view(screen,getattr(args,"read_key",None) or read_key)
    if key=="connections":
        import lucytop.jobs.connections as lucy_connections
        return lucy_connections.view(screen,getattr(args,"read_key",None) or read_key)
    if key in ("M","D"):
        child = copy.copy(args)
        child.view = "report" if key=="D" else "ports"
        child.embedded = True
        child.dashboard_pane = False
        palette = {i:c.pair_content(i) for i in range(1,min(7,c.COLOR_PAIRS))} if c.has_colors() and "NO_COLOR" not in os.environ else {}
        try:
            result = monitor(screen,child)
            return "confirm" if result=="quit" and getattr(args,"main_pane",False) else result
        finally:
            for i,(fg,bg) in palette.items():
                c.init_pair(i,fg,bg)
    if args.dashboard_pane:
        return focus_pane("5" if key=="T" else "6").stderr.strip()
    if key=="T":
        import lucytop.jobs.connections as lucy_connections
        return lucy_connections.view(screen,getattr(args,"read_key",None) or read_key)
    argv = lucy_panes.claude_argv(lucy_panes.LUCY)
    if not argv:
        return "Claude Code unavailable"
    os.write(1,b"\x1b[?1006l\x1b[?1000l")
    c.def_prog_mode()
    c.endwin()
    try:
        subprocess.run(argv)
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        return str(exc)
    finally:
        c.reset_prog_mode()
        screen.refresh()


def monitor(screen, args):
    from lucytop.core.text import fit
    embedded = getattr(args,"embedded",False)
    colors = [0]*7
    if c.has_colors() and c.COLORS >= 8 and c.COLOR_PAIRS >= 7 and "NO_COLOR" not in os.environ:
        background = c.COLOR_BLACK
        try:
            c.use_default_colors()
            background = -1
        except c.error:
            pass
        for i,fg in enumerate((c.COLOR_CYAN,c.COLOR_GREEN,c.COLOR_MAGENTA,
                               c.COLOR_YELLOW,c.COLOR_RED,c.COLOR_WHITE),1):
            c.init_pair(i,fg,background)
            colors[i] = c.color_pair(i)
    cyan,green,purple,yellow,red,white = colors[1:]
    screen.keypad(False)
    screen.timeout(100)
    try:
        c.curs_set(0)
    except c.error:
        pass
    view, query, interval = args.view, args.filter, args.interval
    confirm_quit = False
    # Report opened directly (D) goes back to the caller, not to Ports.
    previous = None if embedded and view == "report" else "ports"
    entry = view
    paused = False
    editor = None
    cache, buttons = {}, []
    offset = column = start = index = 0
    reverse = False
    selected = None
    pending = None
    due = 0
    message = ""
    pool = ThreadPoolExecutor(max_workers=1)
    svc = None   # view 3's service control (B16, ui/services.py Panel): O start, X stop, E restart the selected row, ⚠
    listen_key = str(lucy_config.get("ui.monitor.listening_key"))   # B25: ports view, listening only <-> every socket
    listen_only = bool(lucy_config.get("ui.monitor.listening_only"))

    def put(y, x, value, style=0):
        if 0 <= y < height and 0 <= x < width - 1:
            screen.addnstr(y, x, fit(value, width - x - 1), width - x - 1, style)

    try:
        os.write(1, b"\x1b[?1000h\x1b[?1006h")
        while True:
            now = time.monotonic()
            if svc and svc.tick() and svc.pending is None:
                due = 0   # an act finished: read the services again
            if pending and pending.done() and not paused:
                cache[source] = (*pending.result(), time.strftime("%H:%M:%S"))
                pending = None
                due = (float("inf") if source == "report" else now + interval) if source == view else 0
            if not paused and not pending and now >= due:
                source = view
                pending = pool.submit(collect, view)
            data, error, stamp = cache.get(view, ([], "", "loading"))
            rows = [r for r in data if query.casefold() in " ".join(r).casefold()
                    and not (view == "ports" and listen_only and not listening(r))]
            def sort_key(row):
                try:
                    return (0, float(row[column]))
                except ValueError:
                    return (1, row[column].casefold())
            rows.sort(key=sort_key, reverse=reverse)
            height, width = screen.getmaxyx()
            limit = max(1, height - 6)
            if selected and view != "ports":
                index = next((i for i,r in enumerate(rows) if r[0] == selected[0]), index)
            elif selected in rows:
                index = rows.index(selected)
            index = max(0, min(index, len(rows) - 1))
            selected = rows[index] if rows else None
            start = max(0, min(start, index, max(0, len(rows)-limit)))
            start = max(start, index-limit+1)
            screen.erase()
            buttons.clear()
            x = 0
            accent = {"ports":cyan,"processes":green,"services":purple,"report":yellow}[view]
            controls = [("1 Ports","1"),("2 Processes","2"),("3 Services","3"),("4 Report","4"),
                                  ("Resume" if paused else "Pause"," "),("Refresh","r"),
                                  ("Filter","/"),("Back" if embedded else "Quit","q")]
            if width < 88:
                controls = [(view.title(), str(list(VIEWS).index(view)+1)), ("Report","4"), *controls[4:]]
            if view == "report":
                controls = [("4 Report","4"),("Prev","["),("Next","]"),("Refresh","r"),("Filter","/"),("Back","b")]
            if view!="report":
                controls.insert(1,("H Tree","H"))
            if view=="ports":
                controls.insert(2,(listen_key+" "+str(lucy_config.get("ui.monitor.labels."+("all" if listen_only else "listening"))),listen_key))
            for label, action in controls:
                put(0, x, " "+label+" ", accent | c.A_REVERSE if action == str(list(VIEWS).index(view)+1) else white | c.A_BOLD | c.A_UNDERLINE)
                buttons.append((0, x, x+len(label)+2, action))
                x += len(label)+3
            mode = "SNAPSHOT" if view=="report" else ("PAUSED" if paused else f"LIVE {interval:g}s")
            put(1, 0, f"{lucy_config.get('ui.monitor.labels.row')} {index+1 if rows else 0}/{len(rows)}  {stamp}  {mode}  {len(rows)}/{len(data)}  filter {query or '—'}"+(f"  →+{offset}" if offset else ""), yellow if paused else green)
            headers = VIEWS[view]
            sizes = [min(256, max([len(h)+2]+[len(r[i]) for r in rows]))+2
                     for i,h in enumerate(headers)]
            if view!="report":
                sizes[0]+=2
            extent = sum(sizes[:-1]) + max([len(headers[-1])+2]+[len(r[-1]) for r in rows])
            offset = min(offset, max(0, extent-width+2))
            x = -offset
            for i,h in enumerate(headers):
                title = ("  " if i==0 and view!="report" else "")+h+((" ↓" if reverse else " ↑") if i == column else "")
                put(2,max(0,x),title[max(0,-x):],accent | c.A_BOLD | (c.A_UNDERLINE if view!="report" else 0))
                buttons.append((2,x,x+sizes[i],i))
                x += sizes[i]
            thumb = max(1,limit*limit//max(limit,len(rows)))
            top = start*(limit-thumb)//max(1,len(rows)-limit)
            for pos,row in enumerate(rows[start:start+limit]):
                display = (("› "+row[0],)+row[1:]) if view!="report" else row
                line = "".join(s[:n-1].ljust(n) for s,n in zip(display[:-1],sizes))+row[-1]
                tint = (cyan if row[4] == "TCP" else yellow) if view == "ports" else accent
                if view == "report":
                    tint = cyan | c.A_BOLD if row[1].startswith("=====") else red if row[1].startswith("!") else white
                put(3+pos,0,line[offset:offset+max(0,width-2)],tint | (c.A_REVERSE if pos+start == index else 0))
                if len(rows) > limit:
                    put(3+pos,width-2,"█" if top <= pos < top+thumb else "│",accent)
            if not rows:
                put(3,0,error or ("Loading…" if view not in cache else "No visible matches"),red if error else yellow)
            put(height-3,0,"  ".join(selected or ()),accent)
            if args.dashboard_pane:
                x = 0
                for label, action in [("7 Overview","7"),("5 Shell","5"),("6 Claude","6"),("Q Quit All","Q"),("D Detach","D"),("Z Zoom","Z"),("b Back","b") if view=="report" else ("4 Report","4")]:
                    put(height-2,x,label,(red if action=="Q" else cyan) | c.A_REVERSE)
                    buttons.append((height-2,x,x+len(label),action))
                    x += len(label)+1
            elif not embedded:
                put(height-2,0,message or {"report":"[ ] section   r refresh snapshot   b back","ports":str(lucy_config.get("ui.monitor.labels."+("listening_hint" if listen_only else "all_hint"))),
                "services":"Running jobs in your launchctl domain","processes":"Processes visible to ps"}[view])
            if embedded and editor is None:
                x=0
                put(height-2,0," "*max(0,width-1))
                report=(" 4 Report ","4") if getattr(args,"home",False) else (" D Report ","D")   # B32: on Home, D is the Dashboard
                for label,action in [(" Esc Back ","\x1b"),(" R Refresh ","R"),report,(" M Monitor ","M")]:
                    put(height-2,x,label,cyan | c.A_REVERSE)
                    buttons.append((height-2,x,x+len(label),action))
                    x+=len(label)+1
            svc_line = svc.footer() if svc and (view=="services" or svc.confirm is not None) else ""
            put(height-1,0,editor+"_" if editor is not None else svc_line or message or
                ("[ ] section  r refresh  / filter  b back" if view=="report" else "› click / Enter inspect PID   H tree   / filter   ↑↓ move   "+
                 ("O start · X stop · E restart (⚠)   " if view=="services" else "")+("Esc back" if embedded else "Q quit")),
                (yellow if svc and svc.confirm is not None else accent) | c.A_REVERSE)
            screen.refresh()
            try:
                key = (getattr(args,"read_key",None) or read_key)(screen)   # a Home modal's: F3/F6/F7 leave it (beta B36)
                if key is None:
                    continue
            except c.error:
                continue
            if svc and svc.confirm is not None:   # the ⚠ takes the next key: y acts, any other key cancels
                if key != c.KEY_RESIZE and not (isinstance(key, tuple) and key[1] in (64, 65)):
                    svc.key(key if not isinstance(key, tuple) else "", ())
                continue
            if view == "services" and editor is None and isinstance(key, str) and selected:
                import lucytop.ui.services as lucy_services
                svc = svc or lucy_services.Panel(by="dashboard")
                if lucy_services.keys.lookup("common", key) in lucy_services.SERVICE_VERBS:
                    pid = int(selected[0]) if selected[0].isdigit() else None
                    svc.key(key, (), entry=lucy_services.Entry(selected[3], lucy_services.user_domain(),
                                                                "running" if pid else "loaded", pid))
                    continue
            if confirm_quit and key != c.KEY_RESIZE:
                confirm_quit = False
                message = ""
                if key not in ("y","Y"):
                    continue
                result = dashboard_action("Q")
                message = result.stderr.strip()
                continue
            if key == c.KEY_RESIZE:
                continue
            if editor is not None:
                if key == "\x1b":
                    editor = None
                elif key in (c.KEY_BACKSPACE,"\x7f","\b"):
                    editor = editor[:-1] if len(editor)>1 else None
                elif key in ("\n","\r",c.KEY_ENTER):
                    cmd = editor[1:].strip()
                    key = "/" if editor.startswith("/") else cmd
                    editor = None
                    if key == "/" or cmd.startswith("filter "):
                        query = cmd if key == "/" else cmd[7:]
                        offset, index, selected = 0, 0, None
                        continue
                    key = lucy_config.get("ui.commands").get(cmd,"?")
                elif isinstance(key,str) and key.isprintable():
                    editor += key
                    continue
                else:
                    continue
                if editor is not None or key == "\x1b":
                    continue
            if isinstance(key, tuple):
                _,button,x,y = key
                if button in (64,65):
                    delta = lucy_scroll.rows(key,3)
                    start = max(0,min(start+delta,len(rows)-limit))
                    index = max(start,min(index+delta,start+limit-1))
                    selected = None
                    continue
                elif button == 0:
                    if x == width-2 and 3 <= y < 3+limit and len(rows)>limit:
                        start = round((y-3)*(len(rows)-limit)/max(1,limit-1))
                        index, selected = start, None
                        continue
                    if 3 <= y < 3+limit and start+y-3 < len(rows):
                        index = start+y-3
                        selected=rows[index]
                        if view=="report":
                            continue
                        action="inspect"
                    else:
                        action = next((a for yy,l,r,a in buttons if yy==y and l<=x<r),None)
                    if isinstance(action,int) and view=="report":
                        continue
                    if isinstance(action,int):
                        reverse = not reverse if column == action else False
                        column = action
                        offset, index, selected = 0, 0, None
                        continue
                    key = action
            message = ""
            if view == "ports" and key == listen_key:
                listen_only = not listen_only
                offset, index, start, selected = 0, 0, 0, None
                continue
            if key=="H" or (key in ("inspect","\n","\r",c.KEY_ENTER) and selected and view!="report"):
                import lucytop.ui.explorer as lucy_explorer
                result=lucy_explorer.explore(screen,getattr(args,"read_key",None) or read_key,"tree:" if key=="H" else "pid:"+selected[0])
                screen.clear()
                if result!="quit" or embedded:
                    continue
                key="Q"
            # Inside LucyTop, Esc, q, Q and Backspace go back; the key that opened
            # this view (M or D) closes it again.
            if embedded and (key in ("q","Q","\x1b",c.KEY_BACKSPACE,"\x7f","\b") or
                             key==("D" if entry=="report" else "M") and (view=="report")==(entry=="report")):
                return "quit" if key=="Q" and getattr(args,"home",False) else None   # B40: Q inside Home: back, then the grid's ⚠
            if not args.dashboard_pane and key=="Q":
                return "quit"
            if key=="D" and getattr(args,"home",False) and view!="report":
                message=str(lucy_config.get("ui.home.report_hint"))   # B32: D is the Dashboard on Home; the Report is 4
                continue
            if key in ("R","P","D","M") and not args.dashboard_pane:
                key={"R":"r","P":" ","D":"4","M":"1"}[key]
            if args.dashboard_pane and key == "Q":
                confirm_quit = True
                message = "Close ALL incl. shell + Claude? y/N"
                continue
            if args.dashboard_pane and key in ("1","2","3","4","5","6","7","b"):
                try:
                    result = focus_pane(key)
                    message = result.stderr.strip()
                except (OSError, subprocess.SubprocessError) as exc:
                    message = str(exc)
                continue
            if key == "q":
                break
            if key in ("Q","D","Z") and args.dashboard_pane:
                try:
                    result = dashboard_action(key)
                    message = result.stderr.strip() or ""
                except (OSError, subprocess.SubprocessError) as exc:
                    message = str(exc)
                continue
            if view=="report" and key in ("[","]"):
                markers = [i for i,row in enumerate(rows) if row[1].startswith("=====")]
                if markers:
                    if key=="]":
                        index = next((i for i in markers if i>index),markers[0])
                    else:
                        index = next((i for i in reversed(markers) if i<index),markers[-1])
                    start, selected, offset = index, None, 0
                continue
            if view=="report" and key in ("s","d"," "):
                continue
            if key=="b" and view=="report":
                if previous is None:
                    return
                key = str(list(VIEWS).index(previous)+1)
            if key in ("1","2","3","4"):
                if key=="4" and view!="report":
                    previous = view
                if key=="4" or view=="report":
                    query, paused = "", False
                view = list(VIEWS)[int(key)-1]
                offset = index = column = start = due = 0
                reverse, selected = False, None
            elif key in ("/",":"):
                editor = key
            elif key == "clear":
                query = ""
            elif key == " ":
                paused, due = not paused, 0
            elif key == "r":
                paused, due = False, 0
            elif key in ("+","-"):
                interval = min(60,max(1,interval+(1 if key=="+" else -1)))
                due = 0
            elif key in ("s","d"):
                if key == "s":
                    column = (column+1)%len(headers)
                else:
                    reverse = not reverse
                offset, index, selected = 0, 0, None
            elif key in (c.KEY_LEFT,c.KEY_RIGHT,"h","l"):
                offset = max(0,offset+(-8 if key in (c.KEY_LEFT,"h") else 8))
            elif key in (c.KEY_HOME,c.KEY_END,"g","G"):
                index = 0 if key in (c.KEY_HOME,"g") else len(rows)-1
                selected = None
            elif key in (c.KEY_DOWN,"j",c.KEY_UP,"k",c.KEY_NPAGE,c.KEY_PPAGE):
                if key in (c.KEY_NPAGE,c.KEY_PPAGE):
                    start += limit if key == c.KEY_NPAGE else -limit
                index += {c.KEY_NPAGE:limit,c.KEY_PPAGE:-limit,c.KEY_UP:-1,"k":-1}.get(key,1)
                selected = None
            elif key == "?":
                message = ":report :quitall :detach :zoom :filter TEXT :clear :refresh :quit"
    finally:
        os.write(1, b"\x1b[?1006l\x1b[?1000l")
        pool.shutdown(wait=False)
        if svc:
            svc.close()


def main(argv=None):
    """Read-only history flags (--changes, --history, --metrics, --journal). Returns the exit code."""
    import lucytop.plane.readers as lucy_plane, lucytop.plane.journal as lucy_journal
    parser = argparse.ArgumentParser(description=__doc__)
    lucy_plane.add_flags(parser)
    lucy_journal.add_flags(parser)
    args = parser.parse_args(argv)
    return lucy_journal.run_cli(args) if lucy_journal.wanted(args) else lucy_plane.run_cli(args)


STACKS_USAGE="--stacks status | log [PATH] | revert PATH REV | edit PATH"
INITIATIVE_USAGE="--initiative status | set VOICE N"


def stacks_cli(words,door="cli",out=None):
    """--stacks: status and log only read; revert and edit are the owner's writes through the door cli (Lucy Control's
    e opens edit with --door control). Exit 0, or 2 with the reason."""
    import lucytop.knowledge.stacks as lucy_stacks
    import lucytop.ui.sections.stacks as lucy_section_stacks
    out=out or sys.stdout
    cmd,rest=words[0],list(words[1:])
    try:
        if cmd=="status" and not rest:
            text=lucy_section_stacks.status_text()
        elif cmd=="log" and len(rest)<=1:
            text=lucy_section_stacks.log_text(rest[0] if rest else None)
        elif cmd=="revert" and len(rest)==2:   # undo change REV (Control's r on a change row, with its checks)
            text=lucy_section_stacks.revert_change(lucy_stacks.ref(rest[0])+".md",rest[1],"cli")
        elif cmd=="edit" and len(rest)==1:
            text=lucy_section_stacks.edit_page(rest[0],door)
        else:
            print(f"usage: lucytop.py {STACKS_USAGE}",file=out,flush=True)
            return 2
    except (ValueError,OSError,lucy_stacks.Refused) as exc:
        print(f"refused: {exc}",file=out,flush=True)
        return 2
    print(text,file=out,flush=True)
    return 0


def initiative_cli(words,out=None):
    """--initiative: status only reads; set VOICE N is the owner's level change through the door cli."""
    import lucytop.ui.sections.running as lucy_section_running
    out=out or sys.stdout
    cmd,rest=words[0],list(words[1:])
    try:
        if cmd=="status" and not rest:
            got=lucy_section_running.initiative_data()
            text="\n".join(line for _,lines in lucy_section_running.initiative_lines(got,200) for line in lines)
        elif cmd=="set" and len(rest)==2:
            text=lucy_section_running.set_initiative(rest[0],int(rest[1]),"cli")
        else:
            print(f"usage: lucytop.py {INITIATIVE_USAGE}",file=out,flush=True)
            return 2
    except (ValueError,OSError) as exc:
        print(f"refused: {exc}",file=out,flush=True)
        return 2
    print(text,file=out,flush=True)
    return 0


def cli_main():
    """The command line (the root lucytop.py launcher calls this after lucy_python.ensure)."""
    parser = argparse.ArgumentParser(description=__doc__)
    import lucytop.plane.readers as lucy_plane, lucytop.plane.summary as lucy_summary, lucytop.core.install as lucy_install
    import lucytop.plane.journal as lucy_journal, lucytop.plane.bus as lucy_bus, lucytop.plane.pause as lucy_pause
    import lucytop.models.jobs as lucy_model_jobs
    import lucytop.plane.audit as lucy_audit, lucytop.plane.tokens as lucy_tokens
    import lucytop.knowledge.recall as lucy_recall, lucytop.knowledge.mind as lucy_mind, lucytop.knowledge.monologue as lucy_monologue
    lucy_config.use_tmux()
    lucy_plane.add_flags(parser)
    lucy_journal.add_flags(parser)
    lucy_bus.add_flags(parser)
    lucy_pause.add_flags(parser)
    lucy_audit.add_flags(parser)
    lucy_tokens.add_flags(parser)
    lucy_model_jobs.add_flags(parser)
    lucy_summary.add_flags(parser)
    lucy_recall.add_flags(parser)
    lucy_mind.add_flags(parser)
    lucy_monologue.add_flags(parser)
    import lucytop.plane.chat as lucy_chat
    lucy_chat.add_flags(parser)
    parser.add_argument("--selfmod",nargs="+",metavar="CMD",help="Guarded self-modification: status | versions [NAME] | revert NAME V | checkpoint [LABEL] | restore LABEL | freeze | unfreeze")
    parser.add_argument("--stacks",nargs="+",metavar="CMD",help="The Stacks (the owner's door): status | log [PATH] | revert PATH REV | edit PATH")
    parser.add_argument("--initiative",nargs="+",metavar="CMD",help="The voices' initiative (the owner's door): status | set VOICE N")
    parser.add_argument("--door",choices=("cli","control"),default="cli",help=argparse.SUPPRESS)   # --stacks edit opened by Lucy Control's e
    parser.add_argument("--view",choices=VIEWS)
    parser.add_argument("--filter",default="")
    parser.add_argument("--interval",type=int,default=lucy_config.get("intervals.default_refresh"),metavar="SECONDS")
    parser.add_argument("--tmux", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--rail",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--system-log-pane",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--system-log",action="store_true",help="Watch the live macOS unified log")
    parser.add_argument("--connections-pane",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--connections",action="store_true",help="Watch Wi-Fi, VPN, Tailscale, telemetry and attached devices")
    parser.add_argument("--control",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--select",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--home",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--console",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--mind-window",action="store_true",help="Open the Mind window: the live state of mind, thoughts and event bus side by side")
    parser.add_argument("--mind-pane",choices=("window","attention","mind","thoughts","bus"),help=argparse.SUPPRESS)
    parser.add_argument("--section",type=int,default=None,help=argparse.SUPPRESS)   # with --console: a pop-out console on that section (B9)
    parser.add_argument("--popout",metavar="PANE",help=argparse.SUPPRESS)          # B9: the status bar's ⧉ (ui/popout.py)
    parser.add_argument("--popout-return",metavar="NAME",help=argparse.SUPPRESS)   # B9: a pop-out window closed: its pane goes back
    parser.add_argument("--column-voice",choices=("lucy","luke","swap"),help=argparse.SUPPRESS)   # F4/F9, an AI title click (--voice is --mind/--thoughts')
    parser.add_argument("--window",default="",help=argparse.SUPPRESS)
    parser.add_argument("--keys-help",nargs="?",const="views",default=None,help=argparse.SUPPRESS)
    parser.add_argument("--resize-main",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--main-pane",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--workspace", action="store_true", help="Open the optional multi-window tmux workspace")
    parser.add_argument("--dashboard-pane",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--report",action="store_true",help="Print all 13 diagnostic sections and exit")
    parser.add_argument("--overview",action="store_true",help="Open live machine overview")
    sections = ("resources","info","docker","access","network","storage","apps")
    parser.add_argument("--inspect",metavar="QUERY",help="Print linked records such as port:5432 or pid:123")
    parser.add_argument("--verbose",action="store_true",help="Show verbose overview readings")
    parser.add_argument("--panel",choices=sections,help="Open one live overview panel")
    parser.add_argument("--fresh",action="store_true",help="With --snapshot: re-collect instead of reading the store")
    parser.add_argument("--snapshot",choices=("all",*sections,"connections"),help="Print read-only status and exit")
    parser.add_argument("--lazy",action="store_true",help="Open Lazy Terminal and its live feed")
    parser.add_argument("--collector",choices=("run","once","on","off","status"),help="Run the background collector, or turn its login service on or off")
    parser.add_argument("--claude-access",choices=("on","off","status"),help="Give plain Claude Code read-only access to LucyTop's state (MCP server plus a SessionStart hook)")
    parser.add_argument("--scope",choices=("all","service","interactive","tasks","librarian"),default="all",help="Job scope for --collector run|once (tasks: the task runner; librarian: the knowledge library)")
    parser.add_argument("--journal-hook",metavar="KEY",help=argparse.SUPPRESS)
    lucy_install.add_flags(parser)
    args = parser.parse_args()
    if args.journal_hook is not None:   # Lucy Claude's per-launch hook: prints nothing, exit 0, bounded (lucy_panes.journal_hook)
        code = lucy_panes.journal_hook(args.journal_hook, started=os.environ.get("LUCYTOP_HOOK_STARTED"), hard=True)
        sys.stdout.flush()
        os._exit(code)
    if lucy_install.wanted(args):
        raise SystemExit(lucy_install.run_cli(args))
    if args.purge or args.check or args.yes:
        parser.error("--check and --yes go with --install (or --upgrade), --purge with --uninstall")
    if args.claude_access:
        import lucytop.plane.access as lucy_access
        raise SystemExit(lucy_access.run_cli(args.claude_access))
    if lucy_journal.wanted(args):
        raise SystemExit(lucy_journal.run_cli(args))
    if lucy_bus.wanted(args):
        raise SystemExit(lucy_bus.run_cli(args))
    if lucy_pause.wanted(args):
        raise SystemExit(lucy_pause.run_cli(args))
    if lucy_audit.wanted(args):
        raise SystemExit(lucy_audit.run_cli(args))
    if lucy_tokens.wanted(args):
        raise SystemExit(lucy_tokens.run_cli(args))
    if lucy_model_jobs.wanted(args):
        raise SystemExit(lucy_model_jobs.run_cli(args))
    if lucy_plane.wanted(args):
        raise SystemExit(lucy_plane.run_cli(args))
    if args.summary:
        raise SystemExit(lucy_summary.run_cli(args))
    if lucy_recall.wanted(args):
        raise SystemExit(lucy_recall.run_cli(args))
    if lucy_monologue.wanted(args):
        raise SystemExit(lucy_monologue.run_cli(args))
    if args.stacks:
        raise SystemExit(stacks_cli(args.stacks,args.door))
    if args.initiative:
        raise SystemExit(initiative_cli(args.initiative))
    if lucy_chat.wanted(args):   # plan 44 T4b: the owner says something to Lucy and Luke (refused inside a voice's pane)
        raise SystemExit(lucy_chat.run_cli(args))
    if args.selfmod:   # imported only here: selfmod checks its scope at import
        import lucytop.knowledge.selfmod as lucy_selfmod
        raise SystemExit(lucy_selfmod.run_cli(args))
    if args.collector:
        if args.collector in ("run","once"):
            from lucytop.plane.collector import main as collector_main
            raise SystemExit(collector_main([args.collector,"--scope",args.scope]))
        import lucytop.plane.service as lucy_service
        raise SystemExit(lucy_service.command(args.collector))
    if args.system_log or args.system_log_pane:
        from lucytop.ui.system_log import view
        pane=os.getenv("TMUX_PANE")
        if pane and not args.system_log_pane:
            subprocess.run(["tmux","set-option","-p","-t",pane,"remain-on-exit","off"],capture_output=True)
        message=c.wrapper(view,read_key,(lambda:main_focus("Home")) if args.system_log_pane else None,args.system_log_pane)
        raise SystemExit(message or 0)
    if args.connections or args.connections_pane:
        import lucytop.jobs.connections as lucy_connections
        message=c.wrapper(lucy_connections.view,read_key,(lambda:main_focus("Home")) if args.connections_pane else None)
        raise SystemExit(message or 0)
    if args.control:
        ensure_tmux_path()
        control_page()
        if args.select:
            select_control()
        raise SystemExit
    if args.home:
        ensure_tmux_path()
        c.wrapper(home_pane)
        raise SystemExit
    if args.console:
        ensure_tmux_path()
        c.wrapper(console_pane,args.section)
        raise SystemExit
    if args.popout or args.popout_return:
        ensure_tmux_path()
        import lucytop.ui.popout as lucy_popout
        try:
            said=lucy_popout.returned(args.popout_return) if args.popout_return else lucy_popout.popout(args.popout)
        except (RuntimeError,OSError,ValueError,subprocess.SubprocessError) as exc:
            raise SystemExit(f"pop-out: {exc}")
        print(said)
        raise SystemExit
    if args.mind_window:
        ensure_tmux_path()
        try:
            mind_window()
        except (RuntimeError,OSError,subprocess.SubprocessError) as exc:
            raise SystemExit(f"Mind window: {exc}")
        raise SystemExit
    if args.mind_pane:
        ensure_tmux_path()
        c.wrapper(mind_pane,args.mind_pane)
        raise SystemExit
    if args.column_voice:
        ensure_tmux_path()
        raise SystemExit(voice_key(args.column_voice,args.window))
    if args.keys_help:
        raise SystemExit(keys_help(args.keys_help))
    if args.snapshot=="connections":
        import lucytop.jobs.connections as lucy_connections
        lucy_connections.snapshot(fresh=args.fresh)
        raise SystemExit
    if args.resize_main:
        ensure_tmux_path()
        try:
            resize_current()
        except (RuntimeError,OSError,subprocess.SubprocessError):
            # A pane or session may have closed during the drag.
            pass
        raise SystemExit
    if args.inspect is not None:
        from lucytop.ui.explorer import print_search
        print_search(args.inspect)
        raise SystemExit
    if not (args.lazy or args.report or args.snapshot or args.dashboard_pane or args.panel or args.main_pane or args.rail or args.control or args.home or args.console or args.column_voice or args.keys_help):
        from lucytop.lazy.machine import schedule
        schedule()
    if args.lazy:
        ensure_tmux_path()
        from lucytop.lazy.terminal import main as lazy_main
        raise SystemExit(lazy_main())
    if args.dashboard_pane:
        ensure_tmux_path()
    if args.report:
        print("\n".join(report()))
        raise SystemExit
    if not 1 <= args.interval <= 60:
        parser.error("interval must be 1–60 seconds")
    try:
        if not (args.snapshot or args.overview or args.panel or args.workspace or args.view or args.verbose):
            try:
                main_page()
            except (RuntimeError,OSError,subprocess.SubprocessError) as exc:
                raise SystemExit(f"{exc}\nUse lucytop --overview for standalone monitoring.")
        if args.snapshot or args.overview or args.panel or args.verbose:
            ensure_tmux_path()
            import lucytop.ui.overview as lucy_overview
            if args.snapshot:
                lucy_overview.snapshot(args.snapshot,args.fresh)
            else:
                c.wrapper(lucy_overview.overview,args,read_key,open_view)
            raise SystemExit
        if args.workspace:
            try:
                dashboard(args)
            except (RuntimeError, OSError) as error:
                raise SystemExit(f"{error}\nSingle-pane mode: {LAUNCHER}")
        c.wrapper(monitor,args)
    except KeyboardInterrupt:
        pass
