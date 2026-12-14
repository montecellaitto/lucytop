#!/usr/bin/env python3
"""Lucy top — read-only macOS process and socket monitor."""
import argparse
import lucytop.core.config as lucy_config
import lucytop.core.marks as lucy_marks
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
    "ports": ("PID", "PROCESS", "UID", "FD", "PROTO", "FAMILY", "LOCAL → PEER"),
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
    fields = {}
    for line in lines:
        key, value = line[:1], line[1:]
        if key == "p":
            fields = {}
        if key == "f":
            fields = {k: fields[k] for k in "pcu" if k in fields}
        fields[key] = value
        if key == "n":
            yield tuple(fields.get(k, "-") for k in "pcufPtn")


def collect(view):
    try:
        if view == "report":
            return [(str(i),line) for i,line in enumerate(report(),1)], ""
        if view == "ports":
            rows = list(sockets(run("lsof", "-nP", "-iTCP", "-sTCP:LISTEN",
                                    "-iUDP", "-FpcuPnt")))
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
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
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
        if found[0][1]=="1":
            call("respawn-window","-t",found[0][0])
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
        log.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with open(log,"a") as out:
            from lucytop.lazy.baseline import private
            private(log)
            _spawn([sys.executable,"-c","import sys;sys.path.insert(0,sys.argv[1]);import lucytop.cli as m;print('ensure_collector:',m.ensure_collector())",
                    os.path.join(REPO,"src")],
                   start_new_session=True,stdin=subprocess.DEVNULL,stdout=out,stderr=out)
    except OSError as exc:
        print(f"Collector check skipped: {exc}",file=sys.stderr)


def rail_width(width):
    preferred = min(48,max(34,width//5),max(24,width//3))
    # Keep the consoles and full-height Lazy Terminal when just above a breakpoint.
    for reserve in (223,141):
        if width-reserve >= 34:
            return min(preferred,width-reserve)
    return preferred


def main_geometry(width,height):
    available=width-rail_width(width)-2
    # The right column spans both the dashboard and the consoles.
    right=min(90,max(52,round(available*.36)),max(12,available//2))
    compact=available-right<138 or height<40
    bottom=max(5,round((height-2)*.45))
    return True,compact,right,bottom


def focus_commands(pane,compact):
    return ["select-pane","-t",pane]


def bind_focus(shortcut,pane,compact):
    # Keep separators inside the binding, rather than executing them at setup.
    commands = " ".join(";" if token==";" else shlex.quote(token) for token in focus_commands(pane,compact))
    main_call("bind-key","-n",shortcut,"select-window -t main:LucyTop ; "+commands)


def main_focus(key):
    target = main_call("show-options","-qv","-t","main","@lucy_"+key)
    if not target.startswith("%"):
        return "Pane unavailable"
    if main_call("display-message","-p","-t",target,"#{pane_dead}")=="1":
        main_call("respawn-pane","-t",target)
    small = main_call("show-options","-qv","-t","main","@lucy_compact")=="1"
    main_call(*focus_commands(target,small))
    return ""


def add_lazy(width,height):
    wide,compact,right,_ = main_geometry(width,height)
    main_call("set-option","-t","main","history-limit","100000")
    pane = main_call("show-options","-qv","-t","main","@lucy_B")
    if not pane:
        root = main_call("show-options","-qv","-t","main","@lucy_Home")
        flags = ["-f"]
        size = str(right)
        pane = main_call("split-window","-d",*flags,"-h","-l",size,"-P","-F","#{pane_id}",
                         "-t",root,*pane_command("B"))
        main_call("set-option","-t","main","@lucy_B",pane)
    elif main_call("show-options","-pqv","-t",pane,"@lucy_title").startswith("btop "):
        main_call("respawn-pane","-k","-t",pane,*pane_command("B"))
    elif main_call("display-message","-p","-t",pane,"#{pane_dead}")=="1":
        main_call("respawn-pane","-t",pane)
    main_call("set-option","-p","-t",pane,"@lucy_title","Lazy Terminal     F5")
    bind_focus("F5",pane,compact)


def bottom_bar(compact):
    panes = {key:main_call("show-options","-qv","-t","main","@lucy_"+key)
             for key in ("Home","T","Logs","C","B","Rail")}
    home = panes["Home"]
    if not home.startswith("%"):
        return
    buttons = [("quit","Q Quit","Quit","confirm-before -p 'Close LucyTop, Lucy Claude and Lazy Terminal? (y/n)' 'kill-session -t main'")]
    lucy_long,lucy_short=lucy_config.get("claude.lucy.button")
    for key,label,short in [("Home","F2 Dashboard","F2 Dash"),("T","F3 Connections","F3 Conn"),("Logs","F7 Logs","F7 Logs"),
                            ("C",lucy_long,lucy_short),("B","F5 Lazy","F5 Lazy"),("Rail","F6 Rail","F6 Rail")]:
        target=panes[key]
        if not target.startswith("%"):
            continue
        action=f"select-window -t main:LucyTop ; select-pane -t {target}"
        buttons.append((key,label,short,action))
    for key,label,short in [("L","Logs","Logs"),("H","Tree","Tree"),("I","Inspect","Insp"),("V","View","View"),("R","Refresh","Run"),
                            ("P","Pause/Play","Pause"),("M","Monitor","Mon"),("D","Report","Rpt"),("?","Help","Help")]:
        typed=shlex.join(["send-keys","-t",home,"-l",key])
        action=(f"select-window -t main:LucyTop ; select-pane -t {home} ; "
                +shlex.join(["if-shell","-F","-t",home,"#{!=:#{@lucy_busy},1}",typed]))
        buttons.append(("help" if key=="?" else key,key+" "+label,key+" "+short,action))
    buttons.append(("Ctl","F8 Lucy Control","F8 Ctl",control_action()))
    buttons.append(("zoom","Zoom","Zoom","resize-pane -Z"))
    buttons.append(("detach","Detach","Detach","detach-client"))
    tiers=status_tiers(buttons)
    main_call("set-option","-t","main","status-position","bottom")
    main_call("set-option","-t","main","status","on")
    main_call("set-option","-t","main","status-style","bg=colour234,fg=colour252")
    # Store the styles separately so their colour commas stay outside conditionals.
    for name,(_,bar) in tiers.items():
        main_call("set-option","-t","main","@bar_"+name,bar)
    main_call("set-option","-t","main","status-format[0]",status_format(tiers))
    commands=[]
    for key,_,_,action in buttons:
        commands.append(shlex.join(["if-shell","-F","#{==:#{mouse_status_range},"+key+"}",action]))
    main_call("bind-key","-n","MouseDown1Status"," ; ".join(commands))


REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the checkout (src/lucytop/cli.py)
LAUNCHER = os.path.join(REPO,"lucytop.py")   # every pane and child runs LucyTop through the root launcher
NO_CLAUDE = ["/bin/zsh","-c","echo 'Claude Code unavailable. Opening Zsh.'; exec /bin/zsh -l"]


# Buttons dropped first from the narrowest status bar.
TINY_DROP=tuple(lucy_config.get("ui.status_drop_narrow"))


def status_tiers(buttons):
    """Return {name: (visible width, tmux markup)} for the long, short and tiny bars."""
    def render(items,short):
        texts=[(key,brief if short else label) for key,label,brief,_ in items]
        markup=" ".join("#[range=user|"+key+",bold,fg=colour232,bg="+
                        ("colour210" if key=="quit" else "colour81" if key in ("Home","T","Logs","C","B","Rail","Ctl") else "colour252")+
                        "] "+text+" #[norange,default]" for key,text in texts)
        return sum(len(text)+2 for _,text in texts)+max(0,len(texts)-1),markup
    return {"long":render(buttons,False),"short":render(buttons,True),
            "tiny":render([b for b in buttons if b[0] not in TINY_DROP],True)}


def status_format(tiers):
    # Numeric comparison (e|>=); a plain >= compares the widths as strings.
    return (MARKS+"#{?#{e|>=:#{client_width},"+str(tiers["long"][0])+"},#{E:@bar_long},"
            "#{?#{e|>=:#{client_width},"+str(tiers["short"][0])+"},#{E:@bar_short},#{E:@bar_tiny}}}")


CONNECTIONS_TITLE = "Connections     F3"
DASHBOARD_TITLE = "Dashboard     F2"
LOGS_TITLE = "Logs     F7"
RAIL_TITLE = "Rail     F6"
# Titles of older layouts that are only renamed: restore_main retitles them in place, nothing restarts for it.
RENAMED = {"Home":("LucyTop     F2",),"Logs":("System Logs     F7",),"Rail":("System   F6",)}
CONTROL_RENAMED = {"meta":("Meta Prompter",)}   # the same for Lucy Control's panes (control_page)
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


def lucy_title():
    return lucy_config.get("claude.lucy.title")


def claude_command():
    """F4: Lucy Claude, Claude Code with the LucyTop tools, working in the LucyTop folder."""
    return lucy_panes.claude_argv(lucy_panes.LUCY) or NO_CLAUDE,lucy_title()


def connections_command():
    return [sys.executable,LAUNCHER,"--connections-pane"]


def pane_command(key):
    """The usual command of each main-layout pane. Lazy owns its feed and header panes."""
    if key=="C":
        return claude_command()[0]
    here = LAUNCHER
    return {"T":connections_command(),"Home":[sys.executable,here,"--overview","--main-pane"],
            "Rail":[sys.executable,here,"--overview","--main-pane","--rail"],
            "Logs":[sys.executable,here,"--system-log-pane"],
            "B":["/usr/bin/env","LUCY_DASHBOARD=1",sys.executable,here,"--lazy"]}[key]


def control_titles():
    """Lucy Control's panes by kind (@lucy_ctl_<kind>) and title: the Control viewers and Lucy Claude (Control)."""
    import lucytop.ui.control as lucy_control
    return {**lucy_control.TITLES,"claude":lucy_panes.CONTROL_NAME}


def control_command(kind):
    if kind=="claude":
        return lucy_panes.claude_argv(lucy_panes.CONTROL) or NO_CLAUDE
    return [sys.executable,LAUNCHER,"--control-pane",kind]


def control_action():
    """Plain tmux, never a synchronous Python start: select Control if it exists, else heal it in the background. With
    decisions open (the status mark @lucy_decisions is set) Command & Decisions gets the focus (run-shell -C runs a tmux
    command, its target expanded from @lucy_ctl_meta)."""
    heal=shlex.join(["run-shell","-b",shlex.join([sys.executable,LAUNCHER,"--control","--select"])])
    decisions=shlex.join(["if-shell","-F","#{@lucy_decisions}",'run-shell -C "select-pane -t #{@lucy_ctl_meta}"'])
    return shlex.join(["if-shell","-F","#{N/w:Control}",f"select-window -t main:Control ; {decisions}",heal])


def select_control():
    """--control --select: the window, then Command & Decisions when decisions are open (as F8 does)."""
    main_call("select-window","-t","main:Control")
    pane=main_call("show-options","-qv","-t","main","@lucy_ctl_meta").strip()
    if main_call("show-options","-gqv","@lucy_decisions").strip() and pane.startswith("%"):
        main_call("select-pane","-t",pane)


def bind_control():
    main_call("bind-key","-n","F8",control_action())


MARKS = "#{@lucy_paused} #{@lucy_decisions} "   # tmux global options kept by core/marks.py (⏸ PAUSED, ⚖ n)


def bind_pause():
    """ui.pause_key (F12) toggles the global pause in the background on every window (a root binding; its output and
    exit status are discarded, since tmux would show either in view mode in the focused pane); the marks lead status-right."""
    main_call("bind-key","-n",str(lucy_config.get("ui.pause_key")),"run-shell","-b",
              shlex.join([sys.executable,LAUNCHER,"--pause","toggle"])+" >/dev/null 2>&1 || true")
    main_call("set-option","-t","main","status-right",MARKS)


def start_control():
    """Create main:Control in a detached child so LucyTop's start never waits on it."""
    try:
        _spawn([sys.executable,LAUNCHER,"--control"],start_new_session=True,
               stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    except OSError as exc:
        print(f"Lucy Control skipped: {exc}",file=sys.stderr)


def control_back():
    """Leave a Control pane for the dashboard without ending the pane's process."""
    try:
        main_call("select-window","-t","main:LucyTop")
        main_focus("Home")
    except (RuntimeError,OSError,subprocess.SubprocessError):
        pass


def control_page():
    """Window main:Control: Settings (top left), Services (bottom left), Context & Prompts (middle top), Command &
    Decisions (middle bottom, ui.control.meta_share of that column), Lucy Claude (Control) (right column, ui.control.claude_share
    wide). Existing panes are kept (found by title; a title in CONTROL_RENAMED is retitled in place, never restarted); a
    missing Lucy Claude column and/or Command & Decisions is added alone,
    a missing Settings, Services or Context & Prompts rebuilds the window.
    Serialized by a lock in the data folder, so F8 presses, start_control and a second client never make two windows."""
    import fcntl
    root=lucy_config.data_dir()
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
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
    lucy_marks.refresh_soon()


def _control_page():
    found_windows=[line.split(" ",1)[0] for line in main_call("list-windows","-t","main","-F","#{window_id} #{window_name}").splitlines()
                   if line.split(" ",1)[1:]==["Control"]]
    for extra in found_windows[1:]:
        main_call("kill-window","-t",extra)
    window=found_windows[0] if found_windows else None
    try:
        records=main_call("list-panes","-t",window,"-F","#{pane_id} #{pane_dead} #{@lucy_title}") if window else ""
    except RuntimeError:
        records=""
    found={}
    for line in records.splitlines():
        fields=line.split(" ",2)
        if len(fields)==3 and fields[0].startswith("%"):
            for kind,title in control_titles().items():
                if fields[2]==title or fields[2] in CONTROL_RENAMED.get(kind,()):
                    found[kind]=(fields[0],fields[1])
                    if fields[2]!=title:
                        main_call("set-option","-p","-t",fields[0],"@lucy_title",title)
    def share(key,low,high,default):
        try:
            return max(low,min(high,round(float(lucy_config.get(key))*100)))
        except (TypeError,ValueError,KeyError):
            return default
    def claude_column(target,*full):
        # Lucy Claude (Control) works in the repo, like F4: Claude Code scopes project, trust and --resume by cwd.
        return main_call("split-window","-d",*full,"-h","-l",f"{share('ui.control.claude_share',20,60,38)}%","-P","-F","#{pane_id}",
                         "-c",REPO,"-t",target,*control_command("claude"))
    def meta_pane(prompts):
        return main_call("split-window","-d","-v","-l",f"{share('ui.control.meta_share',20,80,40)}%","-P","-F","#{pane_id}",
                         "-t",prompts,*control_command("meta"))
    def mark(kind,pane):
        main_call("set-option","-t","main","@lucy_ctl_"+kind,pane)
        main_call("set-option","-p","-t",pane,"@lucy_title",control_titles()[kind])
    if all(kind in found for kind in CONTROL_CORE):
        for kind,(pane,dead) in found.items():
            main_call("set-option","-t","main","@lucy_ctl_"+kind,pane)
            if dead=="1":
                main_call("respawn-pane","-t",pane,*(("-c",REPO) if kind=="claude" else ()),*control_command(kind))
        if "claude" not in found:
            # Only the column is missing (e.g. an older three-pane window): add it across the full height, keep the rest.
            mark("claude",claude_column(found["settings"][0],"-f"))
        if "meta" not in found:
            # Command & Decisions is missing (e.g. a window from before it): split it under Context & Prompts, keep the rest.
            mark("meta",meta_pane(found["prompts"][0]))
        return
    if window:
        main_call("kill-window","-t",window)
    settings=main_call("new-window","-d","-P","-F","#{pane_id}","-t","main:","-n","Control",*control_command("settings"))
    # Lucy Claude (Control) first, from the whole window: a full-height right column. The rest keep their arrangement.
    panes={"settings":settings,"claude":claude_column(settings)}
    panes["prompts"]=main_call("split-window","-d","-h","-l",f"{share('ui.control.prompts_share',20,80,58)}%","-P","-F","#{pane_id}","-t",settings,*control_command("prompts"))
    panes["services"]=main_call("split-window","-d","-v","-l","40%","-P","-F","#{pane_id}","-t",settings,*control_command("services"))
    panes["meta"]=meta_pane(panes["prompts"])
    for kind,pane in panes.items():
        mark(kind,pane)


CONTROL_CORE=("settings","services","prompts")   # Control panes whose loss rebuilds the window; others are added alone


def restore_main():
    """Recover the saved layout. Live persistent panes are kept; the others restart fresh."""
    records=main_call("list-panes","-t","main:LucyTop","-F","#{pane_id} #{pane_dead} #{@lucy_title}")
    panes={}
    for line in records.splitlines():
        fields=line.split(" ",2)
        if len(fields)>=2 and fields[0].startswith("%"):
            panes[fields[0]]=(fields[1],fields[2] if len(fields)>2 else "")
    def option(key):
        return main_call("show-options","-qv","-t","main","@lucy_"+key)
    start_collector()
    start_control()
    if not panes:
        return option("Home")
    first=next(iter(panes))
    if main_call("display-message","-p","-t",first,"#{window_zoomed_flag}")=="1":
        main_call("resize-pane","-Z","-t",first)
    found={}
    for key,shortcut in (("Home","F2"),("T","F3"),("Logs","F7"),("C","F4"),("B","F5"),("Rail","F6"),("feed","Activity Feed"),("header","·   F5")):
        saved=option(key)
        current=saved if saved in panes and not (key=="T" and "F7" in panes[saved][1]) else next((p for p,(_,title) in panes.items()
            if shortcut in title and (key=="header" or "·" not in title)),"")
        if current!=saved:
            main_call("set-option","-t","main","@lucy_"+key,current)
        found[key]=current
    for part in ("header","feed"):
        panel=found[part]
        if panel and panes[panel][0]=="1":
            if found["B"] and panes[found["B"]][0]=="0":
                start=main_call("display-message","-p","-t",panel,"#{pane_start_command}") if part=="header" else ""
                main_call("respawn-pane","-t",panel,*(upgrade_command(start) or ()))
            else:
                main_call("kill-pane","-t",panel)
                main_call("set-option","-u","-t","main","@lucy_"+part)
    labels={"Home":DASHBOARD_TITLE,"T":CONNECTIONS_TITLE,"C":claude_command()[1],"Logs":LOGS_TITLE,"Rail":RAIL_TITLE}
    for key in ("Home","T","C","Rail","Logs","B"):
        pane=found[key]
        if not pane:
            continue
        dead,title=panes[pane]
        where=["-c",REPO] if key=="C" else []
        if title in RENAMED.get(key,()):
            main_call("set-option","-p","-t",pane,"@lucy_title",labels[key])
            title=labels[key]
        if key in labels and title!=labels[key]:
            # An older layout (F3 Zsh or Claude, F4 plain Claude): replace it once.
            # A saved F4 conversation resumes, so nothing typed there is lost.
            main_call("respawn-pane","-k",*where,"-t",pane,*pane_command(key))
            main_call("set-option","-p","-t",pane,"@lucy_title",labels[key])
        elif not lucy_panes.persistent(key):
            main_call("respawn-pane","-k",*where,"-t",pane,*pane_command(key))
        elif dead=="1":
            main_call("respawn-pane",*where,"-t",pane,*pane_command(key))
    for key in ("Home","T","C"):
        if found[key]:
            continue
        if key=="Home":
            target=found["T"] or found["C"] or first
            flags=["-b","-v","-l","50%"]
        elif key=="T" and found["C"]:
            target=found["C"]
            flags=["-b","-h","-l","50%"]
        elif key=="T":
            target=found["Home"]
            flags=["-v","-l","45%"]
        else:
            target=found["T"]
            flags=["-h","-l","50%"]
        where=["-c",REPO] if key=="C" else []
        pane=main_call("split-window","-d",*flags,*where,"-P","-F","#{pane_id}","-t",target,*pane_command(key))
        main_call("set-option","-t","main","@lucy_"+key,pane)
        main_call("set-option","-p","-t",pane,"@lucy_title",labels[key])
        found[key]=pane
    return found["Home"]


def reflow_main(width,height,reattach=False,companions=True):
    """Move existing tmux panes without restarting the processes inside them.
    companions=False: a freshly respawned Lazy is recreating its own feed and header."""
    def get(key):
        return main_call("show-options","-qv","-t","main","@lucy_"+key)
    root,rail,lazy,terminal,feed,header=map(get,("Home","Rail","B","T","feed","header"))
    if not companions:
        feed=header=""
    if not all(p.startswith("%") for p in (root,rail,lazy,terminal)):
        return
    _,_,right,bottom=main_geometry(width,height)
    if reattach:
        # Older sessions placed F5 alongside Home only. Lift it out first,
        # then move its two companion panes back into the new column.
        main_call("move-pane","-d","-f","-h","-l",str(right),"-s",lazy,"-t",root)
        folder=main_call("show-options","-pqv","-t",lazy,"@lucy_session_dir")
        if feed:
            main_call("move-pane","-d","-v","-l",str(feed_height(height)),"-s",feed,"-t",lazy)
        elif companions and folder and os.path.isfile(os.path.join(folder,"activity.log")):
            feed=main_call("split-window","-d","-v","-l","14%","-t",lazy,"-P","-F","#{pane_id}",
                           "tail","-n",str(lucy_config.get("limits.feed_tail")),"-F",os.path.join(folder,"activity.log"))
            main_call("set-option","-t","main","@lucy_feed",feed)
            main_call("set-option","-p","-t",feed,"@lucy_title","Activity Feed")
        import lucytop.lazy.header as lazy_header
        n=header_height(right,height-4-feed_height(height))
        if header:
            main_call("move-pane","-d","-b","-v","-l",str(n),"-s",header,"-t",lazy)
        elif companions and height>=15:
            header=main_call("split-window","-d","-b","-v","-l",str(n),"-t",lazy,"-P","-F","#{pane_id}",
                             sys.executable,os.path.abspath(lazy_header.__file__),folder or "-",lazy)
            main_call("set-option","-t","main","@lucy_header",header)
            main_call("set-option","-p","-t",header,"@lucy_title","Lazy   ·   F5")
    # A fresh Lazy creates its feed and banner on its own, possibly after the ids were read above.
    feed,header=get("feed"),get("header")
    rejoin_companions(lazy,feed,header,height,right)
    size_main(width,height,rail,lazy,terminal,feed,header,get("Logs"))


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
    """Activity Feed rows under Lazy Terminal: about a quarter of the screen."""
    return max(2,height//4)


def header_height(width,room):
    """Lazy banner: the compact 11-row form unless the screen is very tall, so the
    space goes to typing and the feed instead."""
    import lucytop.lazy.header as lazy_header
    return min(lazy_header.banner_height(width,room if room>=60 else min(room,27)),max(1,room-5))


def size_main(width,height,rail,lazy,terminal,feed,header,logs=""):
    """Only adjust existing splits. Width is shared by all three F5 panes."""
    import lucytop.lazy.header as lazy_header
    _,_,right,bottom=main_geometry(width,height)
    left=rail_width(width)
    log_width = 0
    if logs:
        # Below ~22 columns the rail wraps one word per line; keep it usable.
        layout = lucy_config.get("ui.layout")
        left = min(left,max(layout["rail_min"],width//6))
        # Lazy Terminal gets room for prompts; the log pane gives up the difference.
        right = min(right,max(12,int(width*layout["lazy_share"])))
        log_width = max(10,int(width*layout["logs_share"]))
    center=max(5,(width-left-right-log_width-3-bool(logs))//2)
    changes=[(rail,"-x",left),(lazy,"-x",right),(terminal,"-y",bottom),
             (terminal,"-x",center)]
    if logs:
        changes.insert(1,(logs,"-x",log_width))
    feed_rows=feed_height(height) if feed else 0
    if feed:
        changes.append((feed,"-y",feed_rows))
    if header:
        room=height-4-feed_rows
        changes.append((header,"-y",header_height(right,room)))
    commands=[]
    for pane,axis,amount in changes:
        if not pane.startswith("%"):
            continue
        if commands:
            commands.append(";")
        commands.extend(["resize-pane","-t",pane,axis,str(amount)])
    if commands:
        main_call(*commands)


def resize_current():
    # The window is already resized at this point. Read its usable dimensions,
    # not the dimensions of the pane or the non-interactive hook process.
    fields=main_call("display-message","-p","-t","main:LucyTop",
                     "#{window_width}|#{window_height}|#{window_zoomed_flag}|"
                     "#{@lucy_Rail}|#{@lucy_B}|#{@lucy_T}|#{@lucy_feed}|#{@lucy_header}|#{@lucy_Logs}").split("|")
    if len(fields) not in (8,9) or not all(fields[3:6]):
        return
    if fields[2]!="0":
        # Zoomed: the layout hook re-runs this once the pane is unzoomed.
        main_call("set-option","-t","main","@lucy_resize_pending","1")
        return
    main_call("set-option","-u","-t","main","@lucy_resize_pending")
    width,height=int(fields[0]),int(fields[1])+1
    rejoin_companions(fields[4],fields[6],fields[7],height,main_geometry(width,height)[2])
    size_main(width,height,*fields[3:])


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



def main_page():
    """A single tmux window. Keep the legacy workspace and its jobs independent."""
    ensure_tmux_path()
    size = shutil.get_terminal_size()
    wide,compact,right,bottom = main_geometry(size.columns,size.lines)
    probe = subprocess.run([*MAIN,"has-session","-t","main"],capture_output=True,text=True)
    if probe.returncode:
        if any(x in probe.stderr.lower() for x in ("permission denied","operation not permitted")):
            raise RuntimeError(probe.stderr.strip())
        root = main_call("new-session","-d","-P","-F","#{pane_id}","-s","main","-n","LucyTop",
                         "-x",str(max(60,size.columns)),"-y",str(max(24,size.lines)),*pane_command("Home"))
        if not root.startswith("%"):
            raise RuntimeError("tmux did not return the dashboard pane ID")
        try:
            for option,value in {
                "mouse":"on","status":"off","automatic-rename":"off",
                "pane-border-status":"top","pane-border-style":"fg=colour245",
                "pane-active-border-style":"fg=colour81,bold",
                "pane-border-format":" #{@lucy_title} ",
                "remain-on-exit":"on",
            }.items():
                main_call("set-option","-g",option,value)
            def split(target,direction,percent,*cmd,cwd=os.getcwd()):
                return main_call("split-window","-d",direction,"-l",percent,"-P","-F","#{pane_id}",
                                 "-c",cwd,"-t",target,*cmd)
            connections = split(root,"-v",str(bottom),*connections_command())
            command,claude_title=claude_command()
            claude = split(connections,"-h","50%",*command,cwd=REPO)
            for key,pane,title in [("Home",root,DASHBOARD_TITLE),("T",connections,CONNECTIONS_TITLE),
                                   ("C",claude,claude_title)]:
                main_call("set-option","-t","main","@lucy_"+key,pane)
                main_call("set-option","-p","-t",pane,"@lucy_title",title)
            main_call("select-pane","-t",root)
        except Exception:
            subprocess.run([*MAIN,"kill-session","-t","main"],capture_output=True)
            raise
        start_collector()
        start_control()
    if not probe.returncode:
        root = restore_main()
    rail = main_call("show-options","-qv","-t","main","@lucy_Rail")
    rail_size = str(rail_width(size.columns))
    if not rail:
        rail = main_call("split-window","-d","-f","-b","-h","-l",rail_size,
                         "-P","-F","#{pane_id}","-t",root,*pane_command("Rail"))
        main_call("set-option","-t","main","@lucy_Rail",rail)
        main_call("set-option","-p","-t",rail,"@lucy_title",RAIL_TITLE)
    elif main_call("display-message","-p","-t",rail,"#{pane_dead}")=="1":
        main_call("respawn-pane","-t",rail)
    logs = main_call("show-options","-qv","-t","main","@lucy_Logs")
    log_cmd = pane_command("Logs")
    if not logs:
        logs = main_call("split-window","-d","-h","-l","50%","-P","-F","#{pane_id}","-t",rail,*log_cmd)
        main_call("set-option","-t","main","@lucy_Logs",logs)
    else:
        if main_call("display-message","-p","-t",logs,"#{pane_height}") != main_call(
                "display-message","-p","-t",rail,"#{pane_height}"):
            main_call("move-pane","-d","-h","-l","50%","-s",logs,"-t",rail)
        if main_call("display-message","-p","-t",logs,"#{pane_dead}")=="1":
            main_call("respawn-pane","-t",logs,*log_cmd)
    main_call("set-option","-p","-t",logs,"@lucy_title",LOGS_TITLE)
    main_call("set-option","-t","main","@lucy_compact","1" if compact else "0")
    already=main_call("show-options","-qv","-t","main","@lucy_B")
    live=bool(already) and main_call("display-message","-p","-t",already,"#{pane_dead}")!="1"
    # On reattach restore_main restarted a non-persistent Lazy, which recreates its own feed and header.
    fresh=not probe.returncode and bool(already) and not lucy_panes.persistent("B")
    add_lazy(size.columns,size.lines)
    try:
        reflow_main(size.columns,size.lines,live,companions=not fresh)
    except RuntimeError as exc:
        print(f"Layout adjustment skipped: {exc}",file=sys.stderr)
    bind_focus("F6",rail,compact)
    for key,shortcut in [("Home","F2"),("T","F3"),("Logs","F7"),("C","F4")]:
        pane=main_call("show-options","-qv","-t","main","@lucy_"+key)
        if pane.startswith("%"):
            bind_focus(shortcut,pane,compact)
    bind_control()
    bind_pause()
    bottom_bar(compact)
    lucy_marks.refresh_soon()   # a pause or decisions stored before this start show at once (bounded: ui.marks_timeout)
    try:
        install_resize_hook()
    except RuntimeError as exc:
        print(f"Automatic sizing unavailable: {exc}",file=sys.stderr)
    main_call("select-window","-t","main:LucyTop")
    # Zoom is always explicit.
    main_call("select-pane","-t",root)
    os.execvp("tmux",[*MAIN,"attach-session","-t","main"])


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


def read_key(screen):
    """Decode terminal keys and SGR mouse events, including older macOS curses."""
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
            "5~":c.KEY_PPAGE,"6~":c.KEY_NPAGE}.get(seq[1:])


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
        return view(screen,read_key)
    if key=="connections":
        import lucytop.jobs.connections as lucy_connections
        return lucy_connections.view(screen,read_key)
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
        return lucy_connections.view(screen,read_key)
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

    def put(y, x, value, style=0):
        if 0 <= y < height and 0 <= x < width - 1:
            screen.addnstr(y, x, fit(value, width - x - 1), width - x - 1, style)

    try:
        os.write(1, b"\x1b[?1000h\x1b[?1006h")
        while True:
            now = time.monotonic()
            if pending and pending.done() and not paused:
                cache[source] = (*pending.result(), time.strftime("%H:%M:%S"))
                pending = None
                due = (float("inf") if source == "report" else now + interval) if source == view else 0
            if not paused and not pending and now >= due:
                source = view
                pending = pool.submit(collect, view)
            data, error, stamp = cache.get(view, ([], "", "loading"))
            rows = [r for r in data if query.casefold() in " ".join(r).casefold()]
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
            for label, action in controls:
                put(0, x, " "+label+" ", accent | c.A_REVERSE if action == str(list(VIEWS).index(view)+1) else white | c.A_BOLD | c.A_UNDERLINE)
                buttons.append((0, x, x+len(label)+2, action))
                x += len(label)+3
            mode = "SNAPSHOT" if view=="report" else ("PAUSED" if paused else f"LIVE {interval:g}s")
            put(1, 0, f"Lucy {index+1 if rows else 0}/{len(rows)}  {stamp}  {mode}  {len(rows)}/{len(data)}  filter {query or '—'}"+(f"  →+{offset}" if offset else ""), yellow if paused else green)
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
                put(height-2,0,message or {"report":"[ ] section   r refresh snapshot   b back","ports":"TCP listeners and UDP sockets visible to your account",
                "services":"Running jobs in your launchctl domain","processes":"Processes visible to ps"}[view])
            if embedded and editor is None:
                x=0
                put(height-2,0," "*max(0,width-1))
                for label,action in [(" Esc Back ","\x1b"),(" R Refresh ","R"),(" D Report ","D"),(" M Monitor ","M")]:
                    put(height-2,x,label,cyan | c.A_REVERSE)
                    buttons.append((height-2,x,x+len(label),action))
                    x+=len(label)+1
            put(height-1,0,editor+"_" if editor is not None else message or
                ("[ ] section  r refresh  / filter  b back" if view=="report" else "› click / Enter inspect PID   H tree   / filter   ↑↓ move   "+("Esc back" if embedded else "Q quit")),accent | c.A_REVERSE)
            screen.refresh()
            try:
                key = read_key(screen)
                if key is None:
                    continue
            except c.error:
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
                    delta = -3 if button == 64 else 3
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
            if key=="H" or (key in ("inspect","\n","\r",c.KEY_ENTER) and selected and view!="report"):
                import lucytop.ui.explorer as lucy_explorer
                result=lucy_explorer.explore(screen,read_key,"tree:" if key=="H" else "pid:"+selected[0])
                screen.clear()
                if result!="quit" or embedded:
                    continue
                key="Q"
            # Inside LucyTop, Esc, q, Q and Backspace go back; the key that opened
            # this view (M or D) closes it again.
            if embedded and (key in ("q","Q","\x1b",c.KEY_BACKSPACE,"\x7f","\b") or
                             key==("D" if entry=="report" else "M") and (view=="report")==(entry=="report")):
                return
            if not args.dashboard_pane and key=="Q":
                return "quit"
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


def main(argv=None):
    """Read-only history flags (--changes, --history, --metrics, --journal). Returns the exit code."""
    import lucytop.plane.readers as lucy_plane, lucytop.plane.journal as lucy_journal
    parser = argparse.ArgumentParser(description=__doc__)
    lucy_plane.add_flags(parser)
    lucy_journal.add_flags(parser)
    args = parser.parse_args(argv)
    return lucy_journal.run_cli(args) if lucy_journal.wanted(args) else lucy_plane.run_cli(args)


def cli_main():
    """The command line (the root lucytop.py launcher calls this after lucy_python.ensure)."""
    parser = argparse.ArgumentParser(description=__doc__)
    import lucytop.plane.readers as lucy_plane, lucytop.plane.summary as lucy_summary, lucytop.core.install as lucy_install
    import lucytop.plane.journal as lucy_journal, lucytop.plane.bus as lucy_bus, lucytop.plane.pause as lucy_pause
    import lucytop.models.jobs as lucy_model_jobs
    import lucytop.knowledge.recall as lucy_recall, lucytop.knowledge.mind as lucy_mind, lucytop.knowledge.monologue as lucy_monologue
    lucy_config.use_tmux()
    lucy_plane.add_flags(parser)
    lucy_journal.add_flags(parser)
    lucy_bus.add_flags(parser)
    lucy_pause.add_flags(parser)
    lucy_model_jobs.add_flags(parser)
    lucy_summary.add_flags(parser)
    lucy_recall.add_flags(parser)
    lucy_mind.add_flags(parser)
    lucy_monologue.add_flags(parser)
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
    parser.add_argument("--control-pane",choices=("settings","services","prompts","meta"),help=argparse.SUPPRESS)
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
    if args.control_pane:
        import lucytop.ui.control as lucy_control
        c.wrapper(lucy_control.view,args.control_pane,read_key,control_back)
        raise SystemExit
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
    if not (args.lazy or args.report or args.snapshot or args.dashboard_pane or args.panel or args.main_pane or args.rail or args.control or args.control_pane):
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
