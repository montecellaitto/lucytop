"""Users & Services detail tables and conservative launchd status interpretation."""
import datetime as dt
import itertools
import json
from xml.parsers.expat import ExpatError
import os
import plistlib
import re
import signal
from functools import lru_cache
from pathlib import Path
from lucy_layout import wrap

PURPOSES = {
    "com.apple.finder":"Browses files and manages the desktop",
    "com.apple.dock":"Shows the Dock and manages Spaces",
    "com.apple.systemuiserver":"Displays system menu extras",
    "com.apple.controlcenter":"Shows quick system controls",
    "com.apple.notificationcenterui":"Displays notifications",
    "com.apple.spotlight":"Provides Spotlight search",
    "com.apple.cfprefsd.xpc.agent":"Reads and saves user preferences",
    "com.apple.cfprefsd.xpc.daemon":"Reads and saves system preferences",
    "com.apple.sharingd":"Handles AirDrop and nearby sharing",
    "com.apple.rapportd":"Coordinates nearby Apple devices",
    "com.apple.usernoted":"Manages user notifications",
    "com.apple.cloudd":"Syncs app data via CloudKit",
    "com.apple.bird":"Syncs iCloud Drive files",
    "com.apple.photolibraryd":"Manages the Photos library",
    "com.apple.locationd":"Provides location services",
    "com.apple.bluetoothd":"Manages Bluetooth devices",
    "com.apple.mdnsresponder":"Resolves DNS and Bonjour names",
    "com.apple.coreaudiod":"Manages audio devices and streams",
    "com.apple.powerd":"Manages sleep and power settings",
    "com.apple.runningboardd":"Manages app lifecycle and resources",
    "com.apple.diskarbitrationd":"Coordinates disk mounting",
    "com.apple.backupd":"Runs Time Machine backups",
    "com.apple.softwareupdated":"Checks for and installs macOS updates",
    "com.apple.wififirmwareloader":"Loads Wi-Fi firmware",
    "com.apple.trustd":"Evaluates certificate trust",
    "com.apple.securityd":"Provides keychain and security services",
    "com.apple.opendirectoryd":"Looks up directory users and groups",
    "com.apple.logd":"Collects unified system logs",
    "com.apple.coreservices.launchservicesd":"Registers apps and file handlers",
    "com.microsoft.update.agent":"Checks for Microsoft updates",
    "com.google.keystone.agent":"Checks for Google software updates",
    "com.citrix.authmanager_mac":"Handles Citrix sign-in",
    "com.jamf.connect":"Manages Jamf account sign-in",
    "com.jamf.protect.agent":"Runs Jamf endpoint protection",
    "homebrew.mxcl.redis":"Runs the Redis data store",
    "homebrew.mxcl.nginx":"Serves HTTP or proxies requests",
    "homebrew.mxcl.ollama":"Serves local AI models",
}
PROGRAMS={"com.docker.backend":"Runs Docker Desktop networking and port forwarding",
          "controlcenter":"Shows quick system controls","rapportd":"Coordinates nearby Apple devices","sharingd":"Handles AirDrop and nearby sharing",
          "postgres":"Serves PostgreSQL databases","sshd":"Accepts SSH connections",
          "redis-server":"Serves the Redis data store","ollama":"Serves local AI models",
          "nginx":"Serves HTTP or proxies requests","cupsd":"Manages print queues"}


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


def tables(rows,events=(),seen=None):
    seen=seen or {}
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
        active=[(pid,name,", ".join(sorted(ports.get(pid,()))) or "—",associated(pid,name),desc) for pid,name,desc in jobs[group]]
        status=data.get(group+" jobs",data.get("system_jobs" if group=="System" else "workloads","Unavailable"))
        yield title+" | running",("PID","Job","TCP ports","Program","Basic function"),active or [("—","None running" if status=="0" else status,"","","")]
        inactive=sorted(v for k,v in rows if k==group+" inactive")
        yield title+" | loaded, no PID",("Job","Program","Basic function"),[(v,associated("",v),purpose(v)) for v in inactive]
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
def display(rows,events,seen,width):
    groups={title:(headers,records) for title,headers,records in tables(rows,events,dict(seen))}
    order=("Activity","Activity by user","System daemons | running","User jobs | running",
           "Last nonzero user exits","TCP listeners","Identity","Permissions","Collection errors",
           "System daemons | loaded, no PID","User jobs | loaded, no PID")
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
