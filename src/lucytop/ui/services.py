"""Users & Services detail tables and conservative launchd status interpretation."""
import datetime as dt
import itertools
import json
from xml.parsers.expat import ExpatError
import os
import plistlib
import re
import shlex
import signal
import stat
import string
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple
import lucytop.core.config as lucy_config
import lucytop.ui.plain as lucy_plain
import lucytop.core.keys as keys
from lucytop.core.config import load
from lucytop.core.text import wrap

PURPOSES = load("config/data/services.yaml")["purposes"]
PROGRAMS = load("config/data/services.yaml")["programs"]


@lru_cache(maxsize=4096)
def purpose(label,program=""):
    key=label.lower()
    if key in PURPOSES:
        return PURPOSES[key]
    if re.fullmatch(r"homebrew\.mxcl\.postgresql(?:@\d+)?",key):
        return "Serves PostgreSQL databases"
    path,desc=job_metadata(label)
    if desc:
        return desc
    program=program or os.path.basename(path)
    return PROGRAMS.get(program.lower(),"Unknown")


@lru_cache(maxsize=4096)
def job_metadata(label):
    if re.fullmatch(r"[\w.@-]+",label):
        for folder in ("~/Library/LaunchAgents","/Library/LaunchAgents","/Library/LaunchDaemons",
                       "/System/Library/LaunchAgents","/System/Library/LaunchDaemons"):
            p=Path(folder).expanduser()/(label+".plist")
            try:
                if not p.is_file() or p.stat().st_size>524288:
                    continue
                with p.open("rb") as fh:
                    info=plistlib.load(fh)
                if not isinstance(info,dict) or info.get("Label")!=label:
                    continue
                desc=info.get("Description")
                args=info.get("ProgramArguments")
                path=info.get("Program") or (args[0] if isinstance(args,list) and args else "")
                return (path if isinstance(path,str) else "", " ".join(desc.split()) if isinstance(desc,str) else "")
            except (OSError,ValueError,ExpatError,plistlib.InvalidFileException):
                continue
    return "", ""


class Program(str):
    """Display name with its original executable or bundle identity."""


class LinkedLine(str):
    def __new__(cls,text,start,length,target):
        line=super().__new__(cls,text)
        line.link=(start,length,target)
        return line


def program_root(path):
    if not path or not os.path.isabs(path):
        return None
    return path.partition(".app/")[0]+".app" if ".app/" in path else path


def program_name(path):
    bundle=re.search(r"(?:^|/)([^/]+)\.app(?:/|$)",path,re.I)
    name=Program(bundle[1] if bundle else os.path.basename(path) or "—")
    name.path=path
    return name


def process_table(rows):
    data=dict(rows)
    groups=[]
    for metric in ("Top CPU","Top RAM"):
        records=[]
        for key,value in rows:
            if key!=metric:
                continue
            task,user,pid=value.rsplit(" · ",2)
            percent,_,process=task.partition(" ")
            pid=pid.split()[-1]
            records.append((percent,pid,process,program_name(data.get("Program "+pid,process)),user))
        groups.append((metric,("Usage","PID","Process","Program","User"),records))
    return groups


def meaning(code):
    n=int(code)
    if n<0:
        try:
            sig=signal.Signals(-n)
            description = {9:"Force-killed",15:"Termination requested",11:"Invalid memory access",
                           6:"Aborted",2:"Interrupted",1:"Hangup"}.get(-n)
            return f"{sig.name} — {description or signal.strsignal(sig) or 'terminated by signal'}"
        except ValueError:
            return f"Signal {-n}"
    if n==1:
        return "General failure — cause depends on job"
    return "Job-specific exit code"


def exit_events(command):
    predicate = 'process == "launchd" AND (eventMessage CONTAINS[c] "exited" OR eventMessage CONTAINS[c] "killed")'
    raw=command("/usr/bin/log","show","--last","24h","--style","ndjson","--predicate",predicate,timeout=10)
    events={}
    for line in raw.splitlines():
        try:
            event=json.loads(line)
            msg=event.get("eventMessage","")
            match=re.search(r'\b(?:gui|user)/'+str(os.getuid())+r'/([^\s\[\]:/]+)(?:\s*\[\d+\])?\s*\]?\s*:\s*.*?\b(?:exited|killed)\b.*?\b(code|status|signal|exit)\s*[:=(]?\s*(SIG[A-Z0-9]+|-?\d+)\b',msg,re.I)
            if not match:
                continue
            label,kind,value=match.groups()
            code=-int(signal.Signals[value.upper()]) if value.upper().startswith("SIG") else int(value)
            if kind.lower()=="signal":
                code=-abs(code)
            stamp=dt.datetime.fromisoformat(event["timestamp"]).astimezone()
            if label not in events or stamp>events[label][0]:
                events[label]=(stamp,code)
        except (KeyError,TypeError,ValueError,AttributeError):
            continue
    return [("Exit event", (label,code,stamp.strftime("%m-%d %H:%M:%S"))) for label,(stamp,code) in events.items()]


def track_exits(rows,previous,now):
    seen={}
    for k,label in rows:
        if k.startswith("Last exit "):
            code=int(k.split()[-1])
            seen[label,code]=previous.get((label,code),now)
    return seen


def launchd_rows(rows):
    """system_jobs stores one identity row per service ("System · <label>", "PID n" | "inactive"); the tables read the
    older shape ("System <pid>", label) and ("System inactive", label). Other rows pass through."""
    out=[]
    for k,v in rows:
        if k.startswith("System · "):
            out.append(("System "+v[4:] if v.startswith("PID ") else "System inactive",k[9:]))
        else:
            out.append((k,v))
    return out


def tables(rows,events=(),seen=None,marked=None):
    """marked: (group, label) of the services view's selected job (Panel), drawn with ▶; ("User absent", label) rows
    (Panel.rows: user agents with a plist but not loaded) make the "User jobs | not loaded" table."""
    seen=seen or {}
    def mark(group,name):
        return "▶ "+name if marked==(group,name) else name
    rows=launchd_rows(rows)
    times={(label,code):stamp for key,item in events if key=="Exit event" for label,code,stamp in [item]}
    data=dict(rows)
    def associated(pid,label="",fallback=""):
        return program_name(data.get("Program "+pid) or job_metadata(label)[0] or fallback)
    jobs={"User":[],"System":[]}
    bypid={}
    for k,v in rows:
        match=re.fullmatch(r"(User|System) (\d+)",k)
        if match:
            group,pid=match.groups()
            jobs[group].append((pid,v,purpose(v)))
            bypid[pid]=v
    exits=[]
    listeners=[]
    for k,v in rows:
        if k.startswith("Last exit "):
            code=int(k.split()[-1])
            stamp=times.get((v,code))
            when=("Exit "+stamp if stamp else "First seen "+seen[v,code] if (v,code) in seen else "Unknown")
            exits.append((v,str(code),when,meaning(code),purpose(v),associated("",v)))
        elif re.fullmatch(r"TCP \d+",k):
            pid=k.split()[-1]
            program,user,addresses,*labels=v.split(" · ")
            label=labels[0] if labels else bypid.get(pid,"")
            for endpoint in addresses.split(", "):
                ip,_,port=endpoint.rpartition(":")
                listeners.append((port,ip,"LISTEN",pid,program,user,associated(pid,label,program),purpose(label,program)))
    listeners.sort(key=lambda a:(int(a[0]) if a[0].isdigit() else 65536,a[1],a[3]))
    data=dict(rows)
    yield "Identity",("Field","Value"),[(k,v) for k,v in rows if k in ("Current user","Groups","Login shell","Logged in","Session")]
    metrics=[("Processes","Processes"),("System daemons","System jobs"),("User jobs","User jobs"),
             ("TCP owners","TCP owners"),("UDP sockets","UDP sockets"),("Nonzero exits","Nonzero exits")]
    totals=[(label,data[key] if data.get(key,"").isdigit() else "Unavailable") for label,key in metrics]
    for group in ("System","User"):
        if data.get(group+" jobs","").isdigit():
            totals.append((group+" without PID",str(sum(k==group+" inactive" for k,v in rows))))
    yield "Activity",("Metric","Count"),totals
    yield "Last nonzero user exits",("Job","Code","When (local)","Meaning","Basic function","Program"),exits or [("None reported" if data.get("Nonzero exits")=="0" else "Unavailable","","","","","")]
    yield "TCP listeners",("Port","IP","State","PID","Process","User","Program","Basic function"),listeners or [("—","","","",data.get("Sockets","None visible"),"","","")]
    users={}
    for key,value in rows:
        if key in ("Processes by user","TCP by user"):
            user,_,count=value.partition(" · ")
            users.setdefault(user,{})[key]=count.split()[0] if count else "—"
    counts=[(user,values.get("Processes by user","—"),values.get("TCP by user","0" if "TCP owners" in data else "—"))
            for user,values in users.items()]
    yield "Activity by user",("User","Processes","TCP owners"),counts
    ports={}
    for port,_,_,pid,*_ in listeners:
        ports.setdefault(pid,set()).add(port)
    for group,title in (("System","System daemons"),("User","User jobs")):
        active=[(pid,mark(group,name),", ".join(sorted(ports.get(pid,()))) or "—",associated(pid,name),desc) for pid,name,desc in jobs[group]]
        status=data.get(group+" jobs",data.get("system_jobs" if group=="System" else "workloads","Unavailable"))
        yield title+" | running",("PID","Job","TCP ports","Program","Basic function"),active or [("—","None running" if status=="0" else status,"","","")]
        inactive=sorted(v for k,v in rows if k==group+" inactive")
        yield title+" | loaded, no PID",("Job","Program","Basic function"),[(mark(group,v),associated("",v),purpose(v)) for v in inactive]
    absent=sorted(v for k,v in rows if k=="User absent")
    yield "User jobs | not loaded",("Job","Program","Basic function"),[(mark("User",v),associated("",v),purpose(v)) for v in absent]
    yield "Collection errors",("Source","Reason"),[(k,v) for k,v in rows if k in ("Processes","Sockets","User jobs","system_jobs","workloads") and not v.isdigit()]
    yield "Permissions",("Mode","Owner and path"),[(k,str(v)) for k,v in rows if re.fullmatch(r"[-dl][rwxstST-]{9}",k)]


def format_table(headers,records,width):
    """Keep identity columns together, moving secondary fields to indented lines."""
    width=max(1,width)
    longest=[max((len(r[i]) for r in records),default=0) for i in range(len(headers))]
    sizes=[max(len(h),min(34,longest[i])) for i,h in enumerate(headers)]
    # Secondary columns keep short words such as "inactive" whole.
    minimum=[max(len(h),{"Hardware MAC":17,"Current MAC":17,"MAC":17,"IP":12,"Job":16,"Process":10,"User":9,"When (local)":15,
                         "Meaning":17,"Basic function":17,"Value":12}.get(h,max(6,min(8,longest[i])))) for i,h in enumerate(headers)]
    sizes=[max(a,b) for a,b in zip(sizes,minimum)]
    n=len(headers)
    while n>1 and sum(minimum[:n])+2*(n-1)>width:
        n-=1
    sizes=sizes[:n]
    if n==1:
        sizes=[width]
    else:
        while sum(sizes)+2*(n-1)>width:
            i=max(range(n),key=lambda j:sizes[j]-minimum[j])
            sizes[i]-=1
        sizes[-1]+=width-sum(sizes)-2*(n-1)
    def line(fields):
        return "  ".join(v.ljust(w) for v,w in zip(fields,sizes)).rstrip()
    yield "header",line(headers)[:width]
    for record in records:
        cells=[wrap(value,w) for value,w in zip(record,sizes)]
        for values in itertools.zip_longest(*cells,fillvalue=""):
            text=line(values)
            if "Program" in headers[:n]:
                i=headers.index("Program")
                if values[i] and getattr(record[i],"path",""):
                    text=LinkedLine(text,sum(sizes[:i])+2*i,len(values[i]),record[i])
            yield "row",text
        for key,value in zip(headers[n:],record[n:]):
            if value:
                for part in wrap(key+"  "+value,width-2):
                    text="  "+part
                    if key=="Program" and getattr(value,"path",""):
                        text=LinkedLine(text,2,len(part),value)
                    yield "more",text

@lru_cache(maxsize=2)
def display(rows,events,seen,width,marked=None):
    groups={title:(headers,records) for title,headers,records in tables(rows,events,dict(seen),marked)}
    order=("Activity","Activity by user","System daemons | running","User jobs | running",
           "Last nonzero user exits","TCP listeners","Identity","Permissions","Collection errors",
           "System daemons | loaded, no PID","User jobs | loaded, no PID","User jobs | not loaded")
    return render_tables(((title,*groups[title]) for title in order),width)


def render_tables(groups,width):
    lines=[]
    for title,headers,records in groups:
        if not records:
            continue
        if lines:
            lines.append(("",""))
        lines.append((("── "+title.upper()+" ").ljust(width,"─"),""))
        lines.extend(format_table(headers,records,width))
    return lines


# ---- service control (B16; owner, Dec 14: "yes it should start and stop system services") --------------------------
# The owner starts, stops and restarts launchd services from the services view (Monitor view 3, the Users & services
# zoom, wherever it is shown: Panel) and Lucy Control's Running rows, each behind the ⚠ y/n naming the label, domain
# and action. Right before acting the label is re-checked live (launchctl print, bounded by collector.call_timeout):
# still in that domain and in the state the view showed, else nothing runs ("Changed since last reading — refreshed").
# User agents (gui/<uid>) run the fixed launchctl lines below; system daemons need root and LucyTop never uses sudo, so
# theirs become a `command ▶` (the exact sudo line) typed into Lazy without Enter: the owner runs it. A voice only
# proposes (MCP service_control files a Decision); approving it runs this same code. Every act is journaled and
# published as service.action. These lists are a security boundary, in code, pinned in tests/structure/security.json.
SERVICE_ACTIONS = ("start", "stop", "restart")
SERVICE_VERBS = {"start_service": "start", "stop_service": "stop", "restart_service": "restart"}   # core/keys.py verbs
LAUNCHCTL = {"restart": ("launchctl", "kickstart", "-k", "{domain}/{label}"),   # the only lines that change a service
             "stop": ("launchctl", "bootout", "{domain}/{label}"),
             "start": ("launchctl", "bootstrap", "{domain}", "{plist}")}
LAUNCHCTL_PRINT = ("launchctl", "print", "{domain}/{label}")   # the live re-check (read-only)
SUDO = ("sudo",)   # system daemons: prefixed to the launchctl line handed to the owner in Lazy; never run here
PLIST_DIRS = {"gui": ("~/Library/LaunchAgents",), "system": ("/Library/LaunchDaemons",)}   # where start finds a plist
NEEDS = {"start": ("absent",), "stop": ("running", "loaded"), "restart": ("running", "loaded")}   # the state each acts on
# Never started, stopped or restarted, from any door: launchd itself and the core macOS services the session, security
# and the file system stand on. An entry covers its label and labels under it (entry + "."), case-insensitively;
# services.never_touch_extra can only add; LucyTop's own collector label(s) are added at run time (it keeps its own
# Running row).
NEVER_TOUCH = ("launchd", "com.apple.launchd", "com.apple.xpc.launchd", "com.apple.xpc.smd", "com.apple.WindowServer",
               "com.apple.loginwindow", "com.apple.SecurityAgent", "com.apple.securityd", "com.apple.securityd_service",
               "com.apple.secd", "com.apple.trustd", "com.apple.authd", "com.apple.tccd", "com.apple.sandboxd",
               "com.apple.syspolicyd", "com.apple.MobileFileIntegrity", "com.apple.endpointsecurity",
               "com.apple.opendirectoryd", "com.apple.coreservicesd", "com.apple.coreservices", "com.apple.lsd",
               "com.apple.metadata.mds", "com.apple.metadata.mds_stores", "com.apple.mds", "com.apple.mds_stores",
               "com.apple.logd", "com.apple.syslogd", "com.apple.notifyd", "com.apple.configd", "com.apple.cfprefsd",
               "com.apple.distnoted", "com.apple.diskarbitrationd", "com.apple.fseventsd", "com.apple.apfsd",
               "com.apple.kextd", "com.apple.kernelmanagerd", "com.apple.powerd", "com.apple.watchdogd",
               "com.apple.runningboardd", "com.apple.mDNSResponder", "com.apple.UserEventAgent-System",
               "com.apple.UserEventAgent-Aqua", "com.apple.UserEventAgent-LoginWindow")
LABEL_RULE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]{0,254}")
SOURCES = {"control": "control", "dashboard": "dashboard", "lucy": "lucy-claude", "habit": "librarian"}   # door -> journal
# source (habit: an approved habit's restart, llm/chains.py SERVICE_ALONE)


class Outcome(NamedTuple):
    ok: bool
    text: str
    state: str | None = None    # the live state after (or found by) the re-check: running | loaded | absent
    pid: int | None = None
    changed: bool = False       # the re-check found another state than the view showed: refreshed, nothing ran


class Unknown(Exception):
    """launchctl print could not say (timed out, failed): nothing acts on an unknown state."""


def wording(name, **values):
    """services.wording.<name> with $label, $domain, $action, $why filled (string.Template: a stray $ never raises)."""
    return string.Template(str(lucy_config.get(f"services.wording.{name}"))).safe_substitute(**values)


def user_domain():
    return f"gui/{os.getuid()}"


def domain_kind(domain):
    """"gui" (this user's agents), "system" (daemons: root), or None (any other domain is refused)."""
    return "system" if domain == "system" else "gui" if domain == user_domain() else None


def _own_labels():
    """LucyTop's own collector label(s): collector.label and the running label (LUCYTOP_COLLECTOR_LABEL for a copy)."""
    import lucytop.plane.service as lucy_service
    own = [str(lucy_config.get("collector.label"))]
    try:
        own.append(lucy_service.label())
    except ValueError:
        pass
    return tuple(dict.fromkeys(own))


def _extra():
    got = lucy_config.get("services.never_touch_extra") or []
    return tuple(str(e).strip() for e in (got if isinstance(got, (list, tuple)) else [got]) if str(e).strip())


def never_touch():
    """The never-touch list: NEVER_TOUCH, services.never_touch_extra (add only) and LucyTop's collector label(s)."""
    return tuple(NEVER_TOUCH)+_extra()+_own_labels()


def untouchable(label):
    """(entry, why) of the never-touch entry covering label (the entry itself or a label under it: entry + "."), else
    None. Case-insensitive, so a differently cased label is still covered."""
    low = str(label).lower()
    for entries, why in ((NEVER_TOUCH, "a core macOS service"), (_extra(), "listed in services.never_touch_extra"),
                         (_own_labels(), "LucyTop's own collector: its Running row manages it")):
        for entry in entries:
            e = entry.lower()
            if low == e or low.startswith(e+"."):
                return entry, why
    return None


def refusal(label, domain, action, expected=None):
    """Why action on label in domain is refused before any ⚠ (no I/O): bad action, label or domain, the never-touch list,
    or a state the action cannot act on. None when it may be asked."""
    if action not in SERVICE_ACTIONS:
        return f"⊘ unknown action {action!r} (one of {', '.join(SERVICE_ACTIONS)})"
    if not isinstance(label, str) or not LABEL_RULE.fullmatch(label):
        return f"⊘ not a launchd label: {str(label)[:80]!r}"
    if domain_kind(domain) is None:
        return f"⊘ domain {str(domain)[:40]!r} refused: only {user_domain()} (your agents) and system (daemons)"
    hit = untouchable(label)
    if hit is not None:
        return wording("never_touch", label=label, domain=domain, action=action, why=f"{hit[1]}: {hit[0]}")
    if expected is not None and expected not in NEEDS[action]:
        return wording("wrong_state", label=label, domain=domain, action=action, why=expected)
    return None


def _fill(line, **values):
    return [part.format(**values) for part in line]


def launchctl_argv(action, domain, label, plist=None):
    """The fixed launchctl line for action (LAUNCHCTL), filled; raises ValueError for anything refusal() refuses."""
    why = refusal(label, domain, action)
    if why:
        raise ValueError(why)
    if action == "start" and not plist:
        raise ValueError("start needs the label's plist")
    return _fill(LAUNCHCTL[action], domain=domain, label=label, plist=plist or "")


def sudo_command(action, label, plist=None):
    """A system daemon's line for the owner to run in Lazy: sudo + the fixed launchctl line, shell-quoted."""
    return shlex.join([*SUDO, *launchctl_argv(action, "system", label, plist)])


def _run(argv):
    """One bounded launchctl call (collector.call_timeout; plane/service.py timed_run)."""
    import lucytop.plane.service as lucy_service
    return lucy_service.timed_run(list(argv), capture_output=True, text=True, stdin=subprocess.DEVNULL)


def _last_line(got):
    text = ((got.stderr or "")+"\n"+(got.stdout or "")).strip()
    return (text.splitlines() or [""])[-1].strip()[:200] or f"exit {got.returncode}"


def live_state(label, domain, run=None):
    """(state, pid) of label in domain now: running (a pid), loaded (no pid) or absent (not in that domain). Unknown when
    launchctl print times out or fails otherwise."""
    got = (run or _run)(_fill(LAUNCHCTL_PRINT, domain=domain, label=label))
    if getattr(got, "timed_out", False):
        raise Unknown("launchctl print timed out")
    out = got.stdout or ""
    if got.returncode == 0:
        pid = re.search(r"(?m)^\tpid = (\d+)\s*$", out)
        state = re.search(r"(?m)^\tstate = (.+?)\s*$", out)
        running = bool(pid) or bool(state and state[1] == "running")
        return ("running" if running else "loaded"), (int(pid[1]) if pid else None)
    if got.returncode == 113 or "could not find service" in ((got.stderr or "")+out).lower():
        return "absent", None
    raise Unknown(_last_line(got))


def plist_path(label, domain):
    """(path, None) of label's plist at its known path (PLIST_DIRS), else (None, why). A user agent's must be a regular
    file (not a symlink) owned by you and writable by no one else; both must name the label."""
    import plistlib
    kind = domain_kind(domain)
    for folder in PLIST_DIRS.get(kind, ()):
        path = Path(folder).expanduser()/(label+".plist")
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            return None, f"⊘ {path} is not a regular file (a symlink or other): refused"
        if kind == "gui" and (st.st_uid != os.getuid() or st.st_mode & 0o022):
            return None, f"⊘ {path} is not owned by you alone: refused"
        if st.st_size > int(lucy_config.get("services.plist_max_kb"))*1024:
            return None, f"⊘ {path} is larger than services.plist_max_kb: refused"
        try:
            with path.open("rb") as fh:
                info = plistlib.load(fh)
        except (OSError, ValueError, ExpatError, plistlib.InvalidFileException) as exc:
            return None, f"⊘ {path} could not be read: {type(exc).__name__}"
        if not isinstance(info, dict) or info.get("Label") != label:
            return None, f"⊘ {path} does not name the label {label}: refused"
        return str(path), None
    where = " or ".join(str(Path(f).expanduser()) for f in PLIST_DIRS.get(kind, ()))
    return None, f"⊘ no plist for {label} in {where}: start refused"


def _record(by, label, domain, action, outcome, extra=None):
    """The act's journal entry and its service.action event (masked; best effort, never raises)."""
    import lucytop.plane.journal as lucy_journal
    import lucytop.plane.store as lucy_store
    source = SOURCES.get(by, "control")
    text = f"service {action} {label} ({domain}): {outcome.text}"
    try:
        lucy_journal.record(source, "action" if outcome.ok else "error", lucy_store.mask_text(text)[0])
    except Exception:
        pass
    try:
        with lucy_store.connect() as db:
            lucy_store.publish(db, "service.action", source, {"label": label, "domain": domain, "action": action,
                                                              "ok": outcome.ok, "changed": outcome.changed,
                                                              "state": outcome.state, "text": outcome.text, **(extra or {})},
                               src={"control": "owner:control", "dashboard": "owner:control", "habit": "librarian:habits"}.get(by, "tools:service_control"))
    except Exception:
        pass


def recheck(label, domain, action, expected, run=None):
    """The live re-check right before acting: None when label is still in domain in the expected state, else the Outcome
    to report (changed: refreshed with the live state; unknown: nothing acts)."""
    why = refusal(label, domain, action, expected)
    if why:
        return Outcome(False, why)
    try:
        state, pid = live_state(label, domain, run)
    except Unknown as exc:
        return Outcome(False, f"⊘ could not re-check {label} in {domain} ({exc}): nothing ran")
    if state != expected:
        return Outcome(False, wording("changed", label=label, domain=domain, action=action, why=state), state, pid, True)
    return None


def _execute(label, domain, action, run):
    """A user agent's act after its re-check: the fixed launchctl line, bounded, then its state read again."""
    plist = None
    if action == "start":
        plist, why = plist_path(label, domain)
        if why:
            return Outcome(False, why)
    got = run(launchctl_argv(action, domain, label, plist))
    if getattr(got, "timed_out", False) or got.returncode:
        text = f"launchctl {LAUNCHCTL[action][1]} failed: {_last_line(got)}"
        ok = False
    else:
        text, ok = f"{action} done", True
    try:
        state, pid = live_state(label, domain, run)
    except Unknown:
        state, pid = None, None
    return Outcome(ok, text+(f" · now {state}" if state else ""), state, pid)


def _hand(label, domain, action, expected, by):
    """A system daemon's act: the exact sudo line as a `command ▶` decided at the owner's door at once (plane/actions.py
    _carry → lucy_mcp.lazy_put: typed into Lazy without Enter, never run by LucyTop)."""
    import lucytop.plane.actions as lucy_actions
    import lucytop.plane.store as lucy_store
    plist = None
    if action == "start":
        plist, why = plist_path(label, domain)
        if why:
            return Outcome(False, why)
    text = sudo_command(action, label, plist)
    payload = {"command": text, "service": {"label": label, "domain": domain, "action": action, "expected": expected}}
    try:
        with lucy_store.connect() as db:
            i = lucy_actions.propose(db, "command", f"{action} system daemon {label} (sudo, in Lazy)",
                                     "deletes" if action == "stop" else "spends", SOURCES.get(by, "control"), payload)
            lucy_actions.decide(db, i, "approve", "control")
    except ValueError as exc:
        return Outcome(False, f"not handed to Lazy: {exc}", expected)
    return Outcome(True, f"command #{i} at Lazy's prompt: {text} · Enter there runs it (needs your password)", expected)


def act(label, domain, action, expected, by="control", run=None):
    """The owner's act after the ⚠ y (the services view, Control's rows, an approved Decision): re-check live, then a user
    agent's fixed launchctl line, or a system daemon's sudo line handed to Lazy. Journaled and published either way."""
    run = run or _run
    outcome = recheck(label, domain, action, expected, run)
    if outcome is None:
        outcome = _hand(label, domain, action, expected, by) if domain_kind(domain) == "system" else _execute(label, domain, action, run)
    _record(by, label, domain, action, outcome)
    return outcome


def propose(label, domain, action, by="lucy", run=None):
    """A voice's request (MCP service_control): never acts. Refused on the never-touch list; otherwise the label's live
    state becomes the expected one and a Decision is filed: kind service (a user agent) or command (a system daemon's
    sudo line). Returns the action id; ValueError with the reason."""
    import lucytop.plane.actions as lucy_actions
    import lucytop.plane.store as lucy_store
    why = refusal(label, domain, action)
    if why:
        raise ValueError(why)
    try:
        state, _ = live_state(label, domain, run)
    except Unknown as exc:
        raise ValueError(f"could not read {label} in {domain}: {exc}") from None
    why = refusal(label, domain, action, state)
    if why:
        raise ValueError(why)
    service = {"label": label, "domain": domain, "action": action, "expected": state}
    risk = "deletes" if action == "stop" else "spends"
    if domain_kind(domain) == "system":
        plist = None
        if action == "start":
            plist, why = plist_path(label, domain)
            if why:
                raise ValueError(why)
        kind, title, payload = "command", f"{action} system daemon {label} (sudo, in Lazy)", {"command": sudo_command(action, label, plist), "service": service}
    else:
        if action == "start":
            _, why = plist_path(label, domain)
            if why:
                raise ValueError(why)
        kind, title, payload = "service", f"{action} {label} ({domain})", service
    with lucy_store.connect() as db:
        i = lucy_actions.propose(db, kind, title, risk, SOURCES.get(by, "lucy-claude"), payload)
    _record(by, label, domain, action, Outcome(True, f"proposed as decision #{i} (nothing ran)", state), {"decision": i})
    return i


def _service(payload):
    got = payload.get("service") if "service" in payload else payload
    if not isinstance(got, dict) or not all(isinstance(got.get(k), str) for k in ("label", "domain", "action", "expected")):
        raise ValueError("the decision holds no service request")
    return got["label"], got["domain"], got["action"], got["expected"]


def stale(payload, kind="service", run=None):
    """plane/actions.py's check before a service Decision (or a system daemon's command) is approved and carried out:
    the never-touch list and the live re-check; a command must still be exactly the sudo line for its request."""
    try:
        label, domain, action, expected = _service(payload)
    except ValueError as exc:
        return str(exc)
    if kind == "service" and domain_kind(domain) != "gui":
        return "a service decision acts only on your own agents (gui domain)"
    if kind == "command":
        if domain_kind(domain) != "system":
            return "a service command is only for system daemons"
        plist = None
        if action == "start":
            plist, why = plist_path(label, domain)
            if why:
                return why
        try:
            if payload.get("command") != sudo_command(action, label, plist):
                return "the command is not the fixed sudo line for this request"
        except ValueError as exc:
            return str(exc)
    got = recheck(label, domain, action, expected, run)
    return None if got is None else got.text


def carry(payload, by="control", run=None):
    """An approved service Decision (a user agent), carried out by the deciding door: the same act() as the views
    (re-check, fixed launchctl line, journal, event). Returns the outcome text; ValueError when it did not act."""
    label, domain, action, expected = _service(payload)
    if domain_kind(domain) != "gui":
        raise ValueError("a service decision acts only on your own agents (gui domain)")
    got = act(label, domain, action, expected, by, run)
    if not got.ok:
        raise ValueError(got.text)
    return got.text


# ---- the services view's selection, ⚠ and acts (every view that shows it: Monitor view 3, the Users & services zoom) ----
class Entry(NamedTuple):
    label: str
    domain: str
    state: str            # running | loaded | absent | unknown
    pid: int | None = None
    group: str = "User"   # the tables' group: User (agents, gui/<uid>) or System (daemons)
    plist: str | None = None


@lru_cache(maxsize=4096)
def _plist_label(path, mtime_ns, size):
    """The Label a plist names (cached by path, mtime and size), or None."""
    import plistlib
    if size > int(lucy_config.get("services.plist_max_kb"))*1024:
        return None
    try:
        with open(path, "rb") as fh:
            info = plistlib.load(fh)
    except (OSError, ValueError, ExpatError, plistlib.InvalidFileException):
        return None
    label = info.get("Label") if isinstance(info, dict) else None
    return label if isinstance(label, str) and LABEL_RULE.fullmatch(label) else None


def plist_labels(folder):
    """{label: plist path} of the regular *.plist files in folder (at most services.scan_max, by name; symlinks skipped)."""
    out = {}
    try:
        names = sorted(n for n in os.listdir(Path(folder).expanduser()) if n.endswith(".plist"))
    except OSError:
        return out
    for name in names[:int(lucy_config.get("services.scan_max"))]:
        path = Path(folder).expanduser()/name
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        label = _plist_label(str(path), st.st_mtime_ns, st.st_size)
        if label and label not in out:
            out[label] = str(path)
    return out


def listed_states(run=None):
    """{label: (state, pid)} of your gui domain now (launchctl list, bounded), or None when it fails."""
    got = (run or _run)(["launchctl", "list"])
    if getattr(got, "timed_out", False) or got.returncode:
        return None
    out = {}
    for line in (got.stdout or "").splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and (parts[0] == "-" or parts[0].isdigit()):
            out[parts[2]] = ("running", int(parts[0])) if parts[0].isdigit() and int(parts[0]) > 0 else ("loaded", None)
    return out


def control_entries(run=None, system_rows=None):
    """Lucy Control's Running service rows: the third-party agents and daemons found by their plists (~/Library/
    LaunchAgents and /Library/LaunchAgents in your gui domain, /Library/LaunchDaemons in system), each with its state:
    agents from launchctl list now (bounded), daemons from the stored system_jobs reading. LucyTop's own collector is
    left out (its own row); a never-touch label is kept and marked."""
    gui = user_domain()
    states = listed_states(run)
    if system_rows is None:
        system_rows = _stored_rows("system_jobs")
    system = {}
    for k, v in system_rows or ():
        if k.startswith("System · "):
            system[k[9:]] = ("running", int(v[4:])) if v.startswith("PID ") and v[4:].isdigit() else ("loaded", None)
    own = {x.lower() for x in _own_labels()}
    out = []
    for folder, domain in (("~/Library/LaunchAgents", gui), ("/Library/LaunchAgents", gui), ("/Library/LaunchDaemons", "system")):
        for label, path in plist_labels(folder).items():
            if label.lower() in own or any(e.label == label and e.domain == domain for e in out):
                continue
            known = (states if domain == gui else system if system_rows is not None else None)
            state, pid = ("unknown", None) if known is None else known.get(label, ("absent", None))
            out.append(Entry(label, domain, state, pid, "System" if domain == "system" else "User", path))
    return out


def _stored_rows(job):
    """The stored reading's rows of one collector job, or None (no store, no reading)."""
    import lucytop.plane.store as lucy_store
    if not lucy_store.path().exists():
        return None
    with lucy_store.connect() as db:
        got = lucy_store.read(db, lucy_store.local_host(), [job]).get(job)
    return list(got.rows) if got else None


def how(entry, action):
    """What the ⚠ says will happen: the launchctl line (a user agent) or the sudo line typed into Lazy (a daemon)."""
    kind = domain_kind(entry.domain)
    plist = entry.plist or str(Path(PLIST_DIRS.get(kind, ("",))[0]).expanduser()/(entry.label+".plist"))
    try:
        if kind == "system":
            return wording("how_system", why=sudo_command(action, entry.label, plist))
        return wording("how_user", why=shlex.join(launchctl_argv(action, entry.domain, entry.label, plist)[1:]))
    except ValueError as exc:
        return str(exc)


def question(entry, action):
    """The ⚠ y/n text naming the label, domain and action (and how it acts)."""
    return wording("question", action=action.capitalize(), label=entry.label, domain=entry.domain, how=how(entry, action))


CONFIRM_OPTION, CONFIRM_CAP = "@lucy_confirm", 200   # as ui/console.py: MCP's dashboard_key refuses every key while set
MARK = "⚠ y/n? "


class Panel:
    """The services view's state for one view: the selected service, the ⚠ on screen (marked in @lucy_confirm on this
    pane, as the console marks it), acts on a pool and the states they found (shown until the stored reading catches
    up). key() and tick() never wait on I/O; a view calls key() first while a ⚠ shows (any key answers it)."""
    def __init__(self, by="dashboard", pane=None, tmux=None, clock=time.monotonic, pool=None, run=None):
        self.by, self.clock, self.run = by, clock, run
        self.pane = pane if pane is not None else os.environ.get("TMUX_PANE")
        self.tmux = tmux
        self.pool = pool or ThreadPoolExecutor(max_workers=1)
        self.marks = ThreadPoolExecutor(max_workers=1)
        self.sel = None          # (label, domain)
        self.after = {}          # (label, domain) -> (state, pid, at): what an act or a re-check found
        self.absent = {}         # label -> plist: your agents with a plist that are not loaded (scanned on the pool)
        self.pending = None      # (future, entry, action)
        self.scan, self.scan_due = None, 0.0
        self.message = ""
        self._confirm = None
        self._mark(None)         # a ⚠ left marked by a view that died mid-question

    # ---- the ⚠ and its @lucy_confirm mark
    @property
    def confirm(self):
        return self._confirm

    @confirm.setter
    def confirm(self, value):
        if value is not self._confirm:
            self._mark(None if value is None else value.text)
        self._confirm = value

    def _mark(self, text):
        if not self.pane:
            return
        pane, tmux = self.pane, self.tmux

        def job():
            call = tmux
            if call is None:
                import lucytop.ui.control as lucy_control
                call = lambda *a: lucy_control.tmux_call(*a, timeout=float(lucy_config.get("ui.marks_timeout")))
            for _ in range(2):
                try:
                    if text is None:
                        call("set-option", "-pu", "-t", pane, CONFIRM_OPTION)
                    else:
                        import lucytop.plane.store as lucy_store
                        call("set-option", "-p", "-t", pane, CONFIRM_OPTION,
                             lucy_store.mask_text(" ".join(str(text).split()))[0][:CONFIRM_CAP] or "⚠")
                    return
                except Exception:
                    pass   # still unset: MCP reads the never-clipped ⚠ marker on screen (a second layer)
        try:
            self.marks.submit(job)
        except RuntimeError:
            pass

    def close(self):
        self.confirm = None
        self.marks.shutdown(wait=False)
        self.pool.shutdown(wait=False, cancel_futures=True)

    # ---- rows and entries
    def view_rows(self, rows):
        """rows (the stored reading) with the states acts and re-checks found since, and your agents that are not loaded
        as ("User absent", label) rows: what display() draws and entries() lists."""
        rows = launchd_rows(rows)
        now, keep = self.clock(), float(lucy_config.get("services.overlay_seconds"))
        stored = {}
        for k, v in rows:
            m = re.fullmatch(r"(User|System) (\d+|inactive)", k)
            if m:
                stored[(v, user_domain() if m[1] == "User" else "system")] = "loaded" if m[2] == "inactive" else "running"
        for key, (state, pid, at) in list(self.after.items()):
            if now-at > keep or stored.get(key, "absent") == state:
                del self.after[key]
        out = [(k, v) for k, v in rows if not (re.fullmatch(r"(User|System) (\d+|inactive)", k) and
                                                (v, user_domain() if k.startswith("User") else "system") in self.after)]
        for (label, domain), (state, pid, _) in self.after.items():
            group = "System" if domain == "system" else "User"
            if state == "running":
                out.append((f"{group} {pid}" if pid else f"{group} inactive", label))
            elif state == "loaded":
                out.append((f"{group} inactive", label))
            elif state == "absent" and group == "User":
                out.append(("User absent", label))
        loaded = {label for (label, domain) in stored if domain != "system"}
        loaded |= {label for (label, domain), (state, *_) in self.after.items() if domain != "system"}
        out += [("User absent", label) for label in sorted(self.absent) if label not in loaded]
        return tuple(out)

    def entries(self, rows):
        """The services the view can act on, in its order: your agents running, loaded, not loaded, then daemons."""
        gui, out = user_domain(), []
        view = self.view_rows(rows)
        for group, which in (("User", r"\d+"), ("User", "inactive"), ("User", "absent"), ("System", r"\d+"), ("System", "inactive")):
            for k, v in sorted(((k, v) for k, v in view if re.fullmatch(f"{group} {which}", k)), key=lambda kv: kv[1].lower()):
                state = "running" if which == r"\d+" else "loaded" if which == "inactive" else "absent"
                pid = int(k.split()[1]) if state == "running" else None
                out.append(Entry(v, gui if group == "User" else "system", state, pid, group,
                                 self.absent.get(v) if group == "User" else None))
        return out

    def selected(self, rows):
        return next((e for e in self.entries(rows) if (e.label, e.domain) == self.sel), None)

    def marked(self, rows):
        """(group, label) of the selection for display(), or None."""
        e = self.selected(rows)
        return (e.group, e.label) if e else None

    def select(self, entry):
        """A view with its own cursor (Monitor view 3) names the selected service."""
        self.sel = None if entry is None else (entry.label, entry.domain)

    def move(self, rows, step):
        """n / b (or the view's own keys): the next or previous service; says what is selected and the keys."""
        found = self.entries(rows)
        if not found:
            self.message = "no services in this reading yet"
            return None
        at = next((i for i, e in enumerate(found) if (e.label, e.domain) == self.sel), -1 if step > 0 else 0)
        e = found[(at+step) % len(found)]
        self.sel = (e.label, e.domain)
        self.message = f"▶ {e.label} ({e.domain}, {e.state}) · " + self.hint()
        return e

    @staticmethod
    def hint():
        names = {v: k for k, v in keys.table()["common"].items()}
        return " · ".join(f"{names.get(verb, '?')} {action}" for verb, action in SERVICE_VERBS.items()) + " (⚠)"

    # ---- keys and acts
    def key(self, ch, rows, scope="common", entry=None):
        """True when this panel took ch: any key while its ⚠ shows (y/Y acts, anything else cancels), or a service verb
        (O start, X stop, E restart) on the selected service (entry: a view's own selection)."""
        if self.confirm is not None:
            ask, self.confirm = self.confirm, None
            if not keys.answer(ask, ch):
                self.message = "cancelled"
            return True
        verb = keys.lookup(scope, ch)
        if verb not in SERVICE_VERBS:
            return False
        entry = entry or self.selected(rows)
        if entry is None:
            self.message = "select a service first (n / b), then " + self.hint()
            return True
        action = SERVICE_VERBS[verb]
        why = refusal(entry.label, entry.domain, action, entry.state)
        if why:   # refused before any ⚠: never-touch, a bad domain or label, a state the action cannot act on
            self.message = why
            return True
        if self.pending is not None:
            self.message = "an act is still running"
            return True
        got = keys.dispatch(scope, ch, lambda _verb: self._start(entry, action), confirm_text=question(entry, action))
        if isinstance(got, keys.Confirm):
            self.confirm = got
        return True

    def _start(self, entry, action):
        self.message = f"{action} {entry.label}: re-checking…"
        fn = lambda: act(entry.label, entry.domain, action, entry.state, self.by, self.run)
        self.pending = (self.pool.submit(fn), entry, action)

    def tick(self):
        """Swap in a finished act (its text, the state it found) and start the not-loaded agents' scan when due. True
        when something changed."""
        changed = False
        if self.pending is not None and self.pending[0].done():
            future, entry, action = self.pending
            self.pending = None
            try:
                got = future.result()
            except Exception as exc:
                got = Outcome(False, lucy_plain.say(exc, "services"))
            self.message = got.text
            if got.state:
                self.after[(entry.label, entry.domain)] = (got.state, got.pid, self.clock())
            self.scan_due = 0.0
            changed = True
        if self.scan is not None and self.scan.done():
            try:
                self.absent = self.scan.result()
            except Exception:
                pass
            self.scan, changed = None, True
        if self.scan is None and self.clock() >= self.scan_due:
            self.scan_due = self.clock()+float(lucy_config.get("ui.control.service_seconds"))
            try:
                self.scan = self.pool.submit(plist_labels, PLIST_DIRS["gui"][0])
            except RuntimeError:
                pass
        return changed

    def footer(self):
        """The line a view shows: the ⚠ (never clipped before its mark) or the last message."""
        if self.confirm is not None:
            return MARK+self.confirm.text.removeprefix("⚠").strip()+"  Y yes · any other key cancels"
        return self.message
