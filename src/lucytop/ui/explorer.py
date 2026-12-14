"""Read-only, point-in-time relationship index for LucyTop."""
import collections
import curses as c
import json
import os
import pwd
import re
import time
import textwrap
from concurrent.futures import ThreadPoolExecutor
import lucytop.core.config as lucy_config
import lucytop.ui.scroll as lucy_scroll
import lucytop.core.keys as lucy_keys
from lucytop.core.text import fit, pair_lines, wrap


def process_state(code):
    return {"R":"Runnable","S":"Sleeping","I":"Idle","T":"Stopped",
            "Z":"Zombie","U":"Uninterruptible"}.get(code[:1],"Unknown")


def state_label(idx,key):
    kind=key[0]
    f=idx.nodes[key]
    state=f.get("State","").split(" (")[0]
    if kind=="port":
        if f.get("Listener")=="Yes":
            return "Listening"
        return "Bound" if f.get("Protocol")=="UDP" else "In use"
    if kind=="connection" and f.get("Protocol")=="UDP":
        return "Peer set" if f.get("Peer") else "Bound"
    if kind=="dep":
        return "Mapped"
    if kind=="user":
        return "Process owner"
    if kind=="app" and not state:
        return "Bundle observed"
    return {"LISTEN":"Listening","ESTABLISHED":"Connected","SYN_SENT":"Connecting",
            "CLOSE_WAIT":"Peer closed","TIME_WAIT":"Closing","Running*":"Running (inferred)",
            "Front":"Foreground","No current PID":"No active PID"}.get(state,state or "State unavailable")


def status_line(idx,key,width):
    """Fit complete facts in priority order without cutting a number in half."""
    kind=key[0]
    f=idx.nodes[key]
    links=idx.links[key]
    parts=[state_label(idx,key)]
    def count(target,word):
        n=sum(other[0]==target for other in links)
        if n:
            parts.append(f"{n} {word}"+("es" if word=="process" and n!=1 else "s" if n!=1 else ""))
    if kind=="pid":
        for field,label in (("CPU","CPU"),("Memory","RAM"),("Elapsed","up")):
            if f.get(field):
                parts.append(label+" "+f[field])
        parts.extend(other[1] for other in links if other[0]=="user")
        count("port","port")
    elif kind=="service":
        parts.append(f.get("Domain","")+" job")
        parts.extend("PID "+other[1] for other in links if other[0]=="pid")
        if f.get("LastStatus","-") not in ("-","0"):
            parts.append("Last status "+f["LastStatus"])
    elif kind=="app":
        if f.get("Version"):
            parts.append("v"+f["Version"])
        count("pid","process")
    elif kind=="port":
        count("pid","process")
        count("connection","socket")
        local={idx.nodes[k]["Local"].rsplit(":",1)[0] for k in links if k[0]=="connection"}
        if "*" in local:
            parts.append("Wildcard bind")
        elif local and all(a.startswith("127.") or a=="[::1]" for a in local):
            parts.append("Loopback only")
    elif kind=="connection":
        parts.append(f.get("Protocol",""))
        parts.extend("PID "+k[1] for k in links if k[0]=="pid")
    else:
        count("pid","process")
    text=parts[0]
    for part in parts[1:]:
        if part and len(text)+len(part)+3<=width:
            text+="   "+part
    return text[:width]


class Index:
    def __init__(self):
        self.nodes = {}
        self.links = collections.defaultdict(dict)
        self.gaps = []
        self.stamp = time.strftime("%H:%M:%S")
        self.collected_at = None  # the stored reading's time, when built from one

    def node(self, kind, identity, name=None, **fields):
        key=(kind,identity)
        entry=self.nodes.setdefault(key,{"Name":name or identity})
        if name:
            entry["Name"]=name
        entry.update({k:str(v) for k,v in fields.items() if v not in ("",None)})
        return key

    def link(self,a,b,label,reverse):
        if a!=b:
            self.links[a][b]=label
            self.links[b][a]=reverse

    def process(self,pid):
        return self.node("pid",pid,PID=pid)

    def owner(self,pid,user):
        self.link(self.process(pid),self.node("user",user),"Owned by","Runs")

    def processes(self,raw):
        for line in raw.splitlines():
            parts=line.split(None,7)
            if len(parts)!=8 or not parts[0].isdigit():
                continue
            pid,ppid,user,state,cpu,mem,elapsed,path=parts
            status=process_state(state)
            proc=self.node("pid",pid,os.path.basename(path),PID=pid,State=f"{status} ({state})",
                           CPU=cpu+"%",Memory=mem+"%",Elapsed=elapsed,Executable=path)
            self.owner(pid,user)
            if ppid!="0":
                parent=self.process(ppid)
                if parent==proc or proc in ancestors(self,parent):
                    self.gaps.append(f"Skipped cyclic parent for PID {pid}")
                else:
                    self.link(proc,parent,"Parent","Child")
            if ".app/Contents/" in path:
                bundle=path.split(".app/Contents/")[0]+".app"
                self.link(proc,self.node("app",bundle,os.path.basename(bundle)[:-4],Location=bundle),
                          "Inside bundle","Bundle process")

    def applications(self,apps):
        for a in apps:
            app=self.node("app",a["path"] or a["id"] or a["pid"],a["name"],State=a["state"],
                          Location=a["path"],Version=a["version"],Bundle=a["id"],Executable=a["exe"])
            proc=self.process(a["pid"])
            if self.nodes[proc]["Name"]==a["pid"]:
                self.nodes[proc]["Name"]=a["name"]
            if a["state"]=="Running*":
                self.link(app,proc,"Observed process","Observed bundle")
            else:
                self.link(app,proc,"Main process","Application")

    def services(self,raw,domain):
        for line in raw.splitlines():
            fields=line.split(None,2)
            if len(fields)!=3 or not (fields[0].isdigit() or fields[0]=="-"):
                continue
            pid,status,label=fields
            live=pid not in ("-","0")
            job=self.node("service",domain+"/"+label,label,Domain=domain,
                          State="Running" if live else "No current PID",LastStatus=status)
            if live:
                self.link(job,self.process(pid),"Process","Service")

    def sockets(self,raw):
        pid=proto=fd=number=""
        for line in raw.splitlines():
            tag,value=line[:1],line[1:]
            if tag=="p":
                pid=value
                proc=self.process(pid)
            elif not pid:
                continue
            elif tag=="c" and self.nodes[proc]["Name"]==pid:
                self.nodes[proc]["Name"]=value
            elif tag=="u" and value.isdigit():
                try:
                    self.owner(pid,pwd.getpwuid(int(value)).pw_name)
                except KeyError:
                    self.owner(pid,"UID "+value)
            elif tag=="f":
                fd=value
                proto=number=""
            elif tag=="P":
                proto=value
            elif tag=="n" and proto in ("TCP","UDP"):
                local,arrow,remote=value.partition("->")
                number=local.rpartition(":")[-1]
                if not number.isdigit():
                    continue
                port=self.node("port",proto+"/"+number,Protocol=proto,Port=number)
                connection=self.node("connection",f"{pid}/{fd}/{value}",value,Local=local,
                                     Peer=remote,FD=fd,Protocol=proto)
                self.link(port,connection,"Socket","Local port")
                self.link(proc,connection,"Socket","Process")
                if proc not in self.links[port]:
                    self.link(port,proc,"Local process","Local port")
            elif tag=="T" and value.startswith("ST=") and proto=="TCP" and number.isdigit():
                self.nodes[connection]["State"]=value[3:]
                if value=="ST=LISTEN":
                    self.nodes[port]["Listener"]="Yes"
                    self.link(port,proc,"Listener","Listens on")

    def files(self,raw):
        pid=fd=""
        for line in raw.splitlines():
            tag,path=line[:1],line[1:]
            if tag=="p":
                pid=path
            elif tag=="f":
                fd=path
            elif tag=="n" and pid and path.startswith("/"):
                if fd=="cwd" and ("pid",pid) in self.nodes:
                    self.nodes["pid",pid]["Working directory"]=path
                elif fd=="txt" and (path.endswith((".dylib",".so")) or re.search(r"/([^/]+)\.framework/(?:Versions/[^/]+/)?\1$",path)):
                    dep=self.node("dep",path,os.path.basename(path),Location=path,Evidence="lsof text mapping")
                    self.link(self.process(pid),dep,"Mapped library","Mapped by")
                elif fd=="txt" and ".app/Contents/MacOS/" in path:
                    self.nodes[self.process(pid)].setdefault("Executable",path)

    def title(self,key):
        kind,identity=key
        name=self.nodes[key]["Name"]
        return f"{kind.upper()}  {name}"+(f" [{identity}]" if kind=="pid" and name!=identity else "")

    def search(self,query):
        kind,sep,term=query.casefold().partition(":")
        if not sep or kind not in {"pid","app","user","service","port","dep","connection","path","state"}:
            kind,term="",query.casefold()
        term=term.strip()
        hits=[]
        for k,fields in self.nodes.items():
            if kind and kind not in ("state","path",k[0]):
                continue
            if kind=="state":
                text=fields.get("State","")
            elif kind=="path":
                text=" ".join(v for v in fields.values() if v.startswith("/"))
            elif kind in ("port","pid") and term.isdigit():
                if fields.get("Port" if kind=="port" else "PID")!=term:
                    continue
                text=term
            else:
                text=k[1]+" "+" ".join(fields.values())
            if term in text.casefold():
                hits.append(k)
        return sorted(hits,key=lambda k:(self.nodes[k]["Name"].casefold()!=term,
                      self.nodes[k].get("Listener")!="Yes",self.title(k).casefold()))


SOURCES={"processes":("ps","-axww","-o","pid=,ppid=,user=,state=,%cpu=,%mem=,etime=,comm="),
         "sockets":("lsof","-nP","-iTCP","-iUDP","-FpcuPnT"),
         "files":("lsof","-nP","-d","cwd,txt","-Fpn"),
         "user jobs":("launchctl","list"),"system jobs":("launchctl","print","system")}
CHANGED="Process changed since last reading — refreshed"


def explorer_index():
    """On-demand collector job: the raw text of every source the explorer links. Rows are (source, "<n> lines") or
    (source, "Error: …"); .records keeps {source: [lines]} (apps one JSON object per line). Lines, not one text:
    masking turns control characters (newlines) into spaces, line by line keeps the structure."""
    from lucytop.plane.store import Records
    rows,raw=[],{}
    with ThreadPoolExecutor(max_workers=6) as pool:
        tasks={k:pool.submit(m.command,*v,timeout=10) for k,v in SOURCES.items()}
        tasks["apps"]=pool.submit(m.app_inventory)
        for name,job in tasks.items():
            try:
                value=job.result()
                raw[name]=[json.dumps(a) for a in value] if name=="apps" else value.splitlines()
                rows.append((name,f"{len(raw[name])} lines"))
            except Exception as exc:
                rows.append((name,"Error: "+(str(exc) or type(exc).__name__)))
    return Records(rows,raw)


def build_from(raw,status=None):
    """Today's parsing, fed from the stored raw text. status maps a source to its row ("Error: …") for the gaps."""
    idx=Index()
    status=status or {}
    for name in (*SOURCES,"apps"):
        try:
            value=raw.get(name)
            if value is None:
                raise RuntimeError(str(status.get(name) or "no reading").removeprefix("Error: "))
            if name=="apps":
                apps=[]
                for line in value:
                    try:
                        apps.append(json.loads(line))
                    except ValueError:
                        pass  # one unreadable app (e.g. masked mid-JSON) costs that app only
                if len(apps)<len(value):
                    idx.gaps.append(f"apps: skipped {len(value)-len(apps)} unreadable")
                value=apps
            elif isinstance(value,list):
                value="\n".join(value)
            if name=="system jobs":
                block=re.search(r"(?ms)^\s*services = \{\s*$(.*?)^\s*\}",value)
                if not block:
                    raise ValueError("Service list unavailable")
                idx.services(block[1],"system")
            elif name=="user jobs":
                idx.services(value,"user")
            elif name=="apps":
                idx.applications(value)
                if not value or value[0]["state"]=="Running*":
                    idx.gaps.append("apps partial")
            else:
                getattr(idx,name)(value)
        except Exception as exc:
            idx.gaps.append(f"{name}: {exc}")
    return idx


def build(fresh=False):
    """The index from the store through lucy_plane.fetch (a live collector is asked, bounded
    by collector.fresh_wait; with none it is collected here once). A stale reading counts as fresh=True."""
    import lucytop.core.config as lucy_config,lucytop.plane.readers as lucy_plane
    try:
        # No demand row of its own: a usable reading is read as is, and fetch's ask registers demand when one is needed.
        got=lucy_plane.fetch([explorer_index],fresh).get(explorer_index)
        limit=float(lucy_config.get("collector.stale_factor"))*m.JOBS.get(explorer_index,0)
        if not fresh and got is not None and time.time()-got.collected_at>limit:
            got=lucy_plane.fetch([explorer_index],True).get(explorer_index) or got
    except Exception as exc:  # the store, or the collect_once fallback: a visible gap, never a crashed view
        idx=build_from({},{name:"Error: index unavailable" for name in (*SOURCES,"apps")})
        idx.gaps.append(f"explorer index: {type(exc).__name__}: {exc}")
        return idx
    if got is None:
        return build_from({})
    rows=got.rows
    status={r[0]:r[1] for r in rows if len(r)==2}
    if got.error:
        status={name:"Error: "+got.error for name in (*SOURCES,"apps")}
    idx=build_from(getattr(rows,"records",None) or {},status)
    idx.collected_at=got.collected_at
    idx.stamp=time.strftime("%H:%M:%S",time.localtime(got.collected_at))
    return idx


def age(idx):
    """How old the index's reading is: "12s old", "3m old"; "" when it came from no reading."""
    if idx.collected_at is None:
        return ""
    s=max(0,int(time.time()-idx.collected_at))
    return f"{s}s old" if s<120 else f"{s//60}m old"


def still_same(pid,comm):
    """A live `ps -p <pid> -o comm=` check just before acting: the first word of the stored name must start the basename
    of the live command (case-insensitive; a prefix, because lsof truncates names). Exited or reused pids fail."""
    live=m.optional("ps","-p",str(pid),"-o","comm=").strip().rsplit("/",1)[-1].lower()
    first=(str(comm).strip().rsplit("/",1)[-1].split() or [""])[0].lower()
    return bool(live and first and live.startswith(first))


def signal_process(pid,comm,sig):
    """Every kill, quit or restart of a process goes through here: re-check live first, act only on the same program."""
    import signal,lucytop.plane.journal as lucy_journal
    label=f"{sig} {comm} ({pid})"
    if not still_same(pid,comm):
        lucy_journal.action("Inspector",f"{label} → {CHANGED}",{"pid":pid,"comm":comm},ok=False)
        return CHANGED
    try:
        os.kill(int(pid),getattr(signal,sig))
    except Exception as exc:
        lucy_journal.action("Inspector",f"{label} → {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}",{"pid":pid,"comm":comm},ok=False)
        raise
    lucy_journal.action("Inspector",f"{label} → Sent {sig} to {pid}",{"pid":pid,"comm":comm})
    return f"Sent {sig} to {pid}"


SIGNALS={"terminate":("SIGTERM","Stop"),"kill":("SIGKILL","Kill")}   # t / K (ui.keys.home): the Inspector's process verbs


def _confirm_mark(text):
    """Set (text) or clear (None) @lucy_confirm on this pane while a ⚠ y/n shows, as the console does: MCP refuses a
    voice's keys and clicks then (fail closed). Bounded, best effort."""
    pane=os.environ.get("TMUX_PANE")
    if pane:
        m.optional("tmux","-L",lucy_config.tmux_socket(),"set-option","-p","-t",pane,
                   *(("@lucy_confirm",text[:200]) if text else ("-u","@lucy_confirm")))


def signal_target(idx,node,target):
    """(pid, name) of the process t / K would signal: the selected row's process, else the opened one, else the one
    process of an opened app or program (B43); or None."""
    for key in (target,node):
        if key and key[0]=="pid" and key in idx.nodes:
            return key[1],idx.nodes[key].get("Name",key[1])
    if node and node[0] in ("app","program"):
        procs=[k for k in idx.links.get(node,{}) if k[0]=="pid" and k in idx.nodes]
        if len(procs)==1:
            return procs[0][1],idx.nodes[procs[0]].get("Name",procs[0][1])
    return None


def ask_signal(screen,read_key,put,h,pid,comm,verb):
    """⚠ y/n for t (SIGTERM) / K (SIGKILL) on one process, then signal_process (its live re-check and journal entry).
    Returns the outcome line."""
    sig,word=SIGNALS[verb]
    question=f"⚠ {word} {comm} (PID {pid}) with {sig}? y/n  Y yes · any other key cancels"
    put(h-1,question,c.A_REVERSE|c.A_BOLD)
    screen.refresh()
    _confirm_mark(question)
    try:
        while True:
            try:
                answer=read_key(screen)
            except c.error:
                continue
            break
    finally:
        _confirm_mark(None)
    if answer not in ("y","Y"):
        return "cancelled"
    try:
        return signal_process(pid,comm,sig)
    except Exception as exc:
        return f"{sig} failed: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}"


def describe(idx,key):
    fields=idx.nodes[key]
    yield from (f"{k}  {v}" for k,v in fields.items() if k!="Name")
    if key[0]=="pid" and "State" not in fields:
        yield "Process state  Unavailable"
    if key[0]=="app" and fields.get("State")=="Running*":
        yield "Source  Executable observed, window state unavailable"
    if key[0] in ("app","dep","pid"):
        path=fields.get("Location") or fields.get("Executable")
        if path:
            try:
                st=os.stat(path)
                yield f"File owner  {pwd.getpwuid(st.st_uid).pw_name}"
                yield f"File mode  {st.st_mode & 0o7777:04o}"
            except (KeyError,OSError):
                pass


def item_lines(text,target,width):
    if target:
        label,sep,value=text.partition(" → ")
        if sep:
            return pair_lines(label,value,width,20)
    else:
        label,sep,value=text.partition("  ")
        if sep:
            return pair_lines(label,value,width,20)
    return wrap(text,width,True)


def print_search(query):
    import shutil
    width=max(16,shutil.get_terminal_size((100,24)).columns-2)
    idx=build(fresh=True)
    when=age(idx)
    print(f"As of {idx.stamp} · reading {when}" if when else "As of unknown · no reading")
    hits=idx.search(query)
    for i,key in enumerate(hits):
        if i:
            print()
        print(idx.title(key))
        print(status_line(idx,key,width))
        for heading,items in detail_groups(idx,key):
            print("\n"+heading.upper())
            for text,target in items:
                print("\n".join(item_lines(text,target,width)))
        if key[0]=="pid":
            print("\nLINEAGE")
            for text,_ in lineage(idx,key,{key}):
                print(text)
    if not hits:
        print("No visible matches")
    if idx.gaps:
        print("\nPARTIAL DATA")
        for reason in idx.gaps:
            print(reason)


def relatives(idx, key, relation):
    return sorted((k for k,r in idx.links[key].items() if r==relation),
                  key=lambda k:(idx.nodes[k]["Name"].casefold(),k[1]))


def ancestors(idx, key):
    chain=[]
    seen={key}
    while True:
        parents=relatives(idx,key,"Parent")
        if not parents or parents[0] in seen:
            return list(reversed(chain))
        key=parents[0]
        seen.add(key)
        chain.append(key)


def _percent(text):
    try:
        return float(str(text).rstrip("%"))
    except (TypeError,ValueError):
        return 0.0


def branch_use(idx, key, memo=None):
    """(CPU %, memory %) of a process and every process under it (B64: which branch is heavy), memoised per index."""
    memo=memo if memo is not None else idx.__dict__.setdefault("_branch",{})
    if key in memo:
        return memo[key]
    memo[key]=(0.0,0.0)   # a cycle (refused at build, kept safe here) adds nothing
    fields=idx.nodes.get(key,{})
    cpu,mem=_percent(fields.get("CPU")),_percent(fields.get("Memory"))
    for child in relatives(idx,key,"Child"):
        c,m_=branch_use(idx,child,memo)
        cpu,mem=cpu+c,mem+m_
    memo[key]=(cpu,mem)
    return memo[key]


def family(idx, root, expanded):
    """Only expand the selected branch. Never guess ancestry from names. B64: each line says its branch's CPU and
    memory (itself and everything under it), and branches sort heaviest CPU first."""
    heavy=lambda k:(-branch_use(idx,k)[0],idx.title(k).casefold())
    stack=[(root,0)] if root else [(k,0) for k in reversed(sorted(
        (k for k in idx.nodes if k[0]=="pid" and not relatives(idx,k,"Parent")),key=heavy))]
    seen=set()
    while stack:
        key,depth=stack.pop()
        if key in seen:
            continue
        seen.add(key)
        kids=relatives(idx,key,"Child")
        opened=key in expanded
        marker=("▾" if opened else "▸") if kids else "›"
        label=idx.title(key).removeprefix("PID  ")
        if idx.nodes[key]["Name"]==key[1]:
            label="PID "+key[1]+"   name unavailable"
        cpu,mem=branch_use(idx,key)
        use=f"   CPU {cpu:.1f}% · RAM {mem:.1f}%"+(" (branch)" if kids else "")
        yield "  "*min(depth,12)+marker+" "+label+(f"  ({len(kids)} {'child' if len(kids)==1 else 'children'})" if kids else "")+use,key
        if opened:
            stack.extend((child,depth+1) for child in reversed(sorted(kids,key=heavy)))


def lineage(idx,key,expanded):
    parents=ancestors(idx,key)
    if parents:
        yield "ANCESTORS   oldest first",None
        for parent in parents:
            yield "› "+idx.title(parent),parent
    else:
        yield "No parent recorded in this snapshot",None
    yield "SELECTED PROCESS",None
    yield from family(idx,key,expanded)


def detail_groups(idx,node):
    """Return only populated sections, keeping long dependency lists last."""
    groups=collections.defaultdict(list)
    for line in describe(idx,node):
        field=line.partition("  ")[0]
        if field in ("Executable","Working directory","Location","File owner","File mode"):
            section="Locations & permissions"
        elif field in ("CPU","Memory","Elapsed"):
            section="Resource use"
        elif field in ("Local","Peer","Protocol","Port","FD","Listener"):
            section="Network binding"
        else:
            section="Identity & state"
        groups[section].append((line,None))
    names={"app":"Applications","pid":"Processes","service":"Services","user":"Ownership",
           "port":"Local ports","connection":"Connections & sockets","dep":"Mapped libraries"}
    for target,rel in sorted(idx.links[node].items(),key=lambda item:(item[1],idx.title(item[0]))):
        if node[0]=="pid" and rel in ("Parent","Child"):
            continue
        groups[names[target[0]]].append(("› "+rel+" → "+idx.title(target),target))
    if node[0]=="pid" and not groups["Ownership"]:
        groups["Ownership"].append(("Process owner unavailable",None))
    order=["Identity & state","Network binding","Resource use","Locations & permissions",
           "Ownership","Applications","Services","Processes","Local ports","Connections & sockets","Mapped libraries"]
    return [(name,groups[name]) for name in order if groups.get(name)]


def program_view(idx,program):
    """Collect direct program relationships without following shared ports or libraries."""
    from lucytop.ui.services import job_metadata
    path=program.path
    def identity(value):
        return value.split(".app/",1)[0]+".app" if ".app/" in value else value
    root=identity(path)
    exact=os.path.isabs(root)
    def matches(value):
        if not value:
            return False
        return identity(value)==root if exact else os.path.basename(value)==path
    selected=idx.node("program",root,str(program),Location=root if exact else "",
                      Match="Bundle or executable path" if exact else "Process name only")
    links=idx.links[selected]
    procs=set()
    for key,fields in idx.nodes.items():
        kind=key[0]
        if kind=="pid" and matches(fields.get("Executable") or fields["Name"]):
            procs.add(key)
        elif kind=="app" and matches(fields.get("Location") or key[1]):
            links[key]="Application"
            procs.update(k for k in idx.links[key] if k[0]=="pid")
        elif kind=="service" and matches(job_metadata(fields["Name"])[0]):
            links[key]="Configured job"
            procs.update(k for k in idx.links[key] if k[0]=="pid")
    for proc in procs:
        links[proc]="Process"
        for target,rel in idx.links[proc].items():
            if target[0] in ("app","service","port","connection","dep","user"):
                links[target]=rel
    idx.nodes[selected]["State"]="Running" if procs else "No visible process"
    for kind,label in (("pid","Processes"),("service","Services"),("port","Local ports"),("dep","Mapped libraries")):
        idx.nodes[selected][label]=str(sum(k[0]==kind for k in links))
    if idx.gaps:
        idx.nodes[selected]["Visibility"]="Partial   ! shows unavailable sources"
    return selected


def workload_view(idx,selection,snapshot):
    name,ids=selection
    node=idx.node("program",name, name,State="Running" if ids else "No visible process",Processes=len(ids))
    for pid in ids:
        info=snapshot.procs.get(pid,{})
        proc=idx.process(pid)
        fields=idx.nodes[proc]
        if fields.get("Executable") and info.get("path") and fields["Executable"]!=info["path"]:
            idx.gaps.append("Process changed since selection: "+pid)
            continue
        label=info.get("label") or info.get("name") or fields["Name"]
        idx.links[node][proc]=label
        for target,rel in idx.links[proc].items():
            if target[0] in ("app","service","port","connection","dep","user"):
                idx.links[node][target]=rel
    return node


def pin_path(idx,node):
    from lucytop.ui.services import program_root
    if not node or node[0] not in ("app","program","pid"):
        return None
    details=idx.nodes[node]
    return program_root(details.get("Location") or details.get("Executable"))


_POOL=[]


def _pool():
    if not _POOL:
        _POOL.append(ThreadPoolExecutor(max_workers=1,thread_name_prefix="explorer"))
    return _POOL[0]


def explore(screen,read_key,query="",typing=False,program=None,workload=None,allow_pin=False):
    history=[]
    forward=[]
    selected=0
    node=None
    offset=0
    def load(fresh=False):
        """The store read (and any bounded wait for the collector) runs on a worker; Esc gives up waiting."""
        task=_pool().submit(build,fresh)
        while True:
            try:
                return task.result(timeout=.1)
            except TimeoutError:
                pass
            except Exception as exc:  # build() turns failures into gaps; this is the last guard for the curses view
                idx=Index()
                idx.gaps.append(f"explorer index: {type(exc).__name__}: {exc}")
                return idx
            screen.erase()
            screen.addnstr(0,0,"Reading visible applications, processes and sockets…   Esc back",max(1,screen.getmaxyx()[1]-1))
            screen.refresh()
            try:
                if read_key(screen) in ("\x1b","q","Q"):
                    return None
            except c.error:
                pass
    idx=load()
    if idx is None:
        return
    published=None
    last=None
    notice=""
    expanded=set()
    if workload is not None:
        node=workload_view(idx,*workload)
    elif program is not None:
        node=program_view(idx,program)
    elif not typing and query.startswith("pid:") and query[4:].isdigit() and ("pid",query[4:]) in idx.nodes:
        node=("pid",query[4:])
        expanded.add(node)
    if program is None and not typing and query.startswith("app:") and len(query)>4:
        hits=idx.search(query)
        if hits and idx.nodes[hits[0]]["Name"].casefold()==query[4:].casefold():
            history.append((query,None,0,0))
            node=hits[0]
    while True:
        h,w=screen.getmaxyx()
        width=max(1,w-2)
        def put(y,text,style=0):
            if 0<=y<h:
                try:
                    screen.addnstr(y,0,fit(text,width),width,style)
                except c.error:
                    pass
        screen.erase()
        tree = node is None and query=="tree:" and not typing
        missing = any(g.startswith("processes:") for g in idx.gaps)
        head = "Process tree" if tree else "Inspector"
        stamp="   "+idx.stamp+(" · "+age(idx) if age(idx) else "")+("   !" if idx.gaps else "")
        if node is not None:
            if published!=node and os.getenv("TMUX"):
                import lucytop.lazy.terminal as lazy_terminal
                fields=idx.nodes[node]
                facts={k:fields[k] for k in ("Name","PID","Executable","Working directory","Domain","Location","Protocol","Local","Port","State") if k in fields}
                lazy_terminal.publish(node[0],**facts)
                published=node
            title=idx.title(node)
            if len(title)+len(stamp)>width:
                title=title[:max(1,width-len(stamp)-1)]+"…"
            put(0,title+stamp,c.A_REVERSE)
            put(1,status_line(idx,node,width),c.A_BOLD)
        else:
            put(1,("Process tree   ▸ branch   › inspect   heaviest CPU first (a branch counts everything under it)" if tree else "/ "+query+("_" if typing else "")),c.A_REVERSE)
        if last!=(query,node,width,typing,h):
            lines=[]
            continuations=set()
            def add(text,target=None,table=False):
                pieces=item_lines(text,target,width) if table else wrap(text,width,True)
                for n,line in enumerate(pieces):
                    if n:
                        continuations.add(len(lines))
                    lines.append((line,target))
            def divider(label):
                if lines and h>=24:
                    lines.append(("",None))
                lines.append((("── "+label+" ").ljust(width,"─")[:width],None))
            if tree:
                if missing:
                    add("Parent data restricted. Showing visible PIDs only.")
                for text,k in family(idx,None,expanded):
                    add(text,k)
            elif node is None:
                for k in idx.search(query):
                    add("› "+idx.title(k),k)
            else:
                if len(idx.title(node))+len(stamp)>width:
                    add(idx.title(node))
                if node[0]=="pid":
                    divider("Lineage")
                    for text,k in lineage(idx,node,expanded):
                        if text=="SELECTED PROCESS":
                            divider("Selected process & children")
                        else:
                            add(text,k)
                for heading,items in detail_groups(idx,node):
                    divider(f"{heading}  ({len(items)})")
                    for text,k in items:
                        add(text,k,True)
            markers=[i for i,(text,_) in enumerate(lines) if text.startswith("── ")]
            if not lines:
                add("No visible matches or linked records")
            last=(query,node,width,typing,h)
        selected=max(0,min(selected,len(lines)-1))
        if node is None:
            target=lines[selected][1]
            preview=status_line(idx,target,max(1,width-len(stamp))) if target and not typing else head
            put(0,preview+stamp,c.A_BOLD)
        cap=max(1,h-4)
        offset=max(0,min(offset,selected))
        offset=max(offset,selected-cap+1)
        for j,(text,target) in enumerate(lines[offset:offset+cap]):
            style = c.A_UNDERLINE if target else c.A_BOLD if text.startswith("── ") else 0
            if j+offset==selected:
                style |= c.A_REVERSE
            if target and j+offset not in continuations and target[0] in ("pid","service","app","connection","port"):
                state=state_label(idx,target)
                if state!="State unavailable" and len(text)+len(state)+3<=width:
                    text=text.ljust(width-max(len(state),min(16,width-len(text)-2)))+state
            put(j+2,text,style)
        section=next((lines[i][0].strip("─ ") for i in reversed(markers) if i<=selected),"")
        put(h-2,"  ".join(p for p in (f"{selected+1}/{len(lines)}",section,"[ ] groups  › open  Space fold  ← → history") if p))
        pin=pin_path(idx,node) if allow_pin and not typing else None
        if pin:
            put(h-1,"[F Pin program]  Esc back   t stop  K kill   R refresh   / search",c.A_REVERSE)
        elif notice and not typing:   # the last t / K outcome, until the next key
            put(h-1,notice,c.A_BOLD)
        else:
            # The back hint comes first so it survives narrow panes. B43: t / K show on every process page (the tree,
            # a process, an app or program with processes), so stopping is never a hidden key.
            process_page=tree or (node is not None and node[0] in ("pid","app","program")) or bool(signal_target(idx,node,lines[selected][1]))
            sig=" t stop  K kill  " if process_page else " "
            put(h-1,f"Esc back  {sig} H tree   / search   R refresh   ! gaps" if not typing else "Esc cancel   Enter search   Type a name or port:5432")
        screen.refresh()
        try:
            key=read_key(screen)
        except c.error:
            continue
        if typing:
            if key in ("\n","\r",c.KEY_ENTER):
                typing=False
            elif key=="\x1b":
                # Cancel the search and return to the screen it was opened from.
                if not history:
                    return
                query,node,selected,offset=history.pop()
                typing=False
                continue
            elif key in (c.KEY_BACKSPACE,"\x7f","\b"):
                query=query[:-1]
            elif isinstance(key,str) and key.isprintable():
                query+=key
            selected=offset=0
            continue
        if pin and (key in ("f","F") or (isinstance(key,tuple) and key[1]==0 and key[3]==h-1 and 0<=key[2]<15)):
            return ("pin",pin)
        if isinstance(key,tuple):
            _,button,x,y=key
            if button in (64,65):
                selected+=lucy_scroll.rows(key,3)
                continue
            if button!=0 or not 2<=y<min(h-2,2+len(lines)-offset):
                continue
            selected=offset+y-2
            label,target=lines[selected]
            if not target:
                continue
            key=" " if label.lstrip().startswith(("▸","▾")) and x<=len(label)-len(label.lstrip())+1 else "\n"
        notice=""
        verb=lucy_keys.lookup("home",key) if isinstance(key,str) and len(key)==1 else None
        if verb in SIGNALS:   # t / K: stop or kill the selected process, behind ⚠ and the live re-check
            got=signal_target(idx,node,lines[selected][1])
            notice=ask_signal(screen,read_key,put,h,*got,verb) if got else "t / K act on a process: select one first"
            continue
        # Esc, q and Backspace go back one level; Q too, and inside Home the grid then asks to quit (B40).
        if key in ("\x1b","q","Q",c.KEY_BACKSPACE,"\x7f","\b"):
            return "quit" if key=="Q" else None
        nav=lucy_keys.navigation("home",key)   # B61: g/G and Home/End the first/last row, PgUp/PgDn a page (B8)
        if nav in ("top","bottom"):
            selected=0 if nav=="top" else max(0,len(lines)-1)
            continue
        if key in (c.KEY_DOWN,"j",c.KEY_UP,"k",c.KEY_NPAGE,c.KEY_PPAGE):
            selected+={c.KEY_UP:-1,"k":-1,c.KEY_NPAGE:cap,c.KEY_PPAGE:-cap}.get(key,1)
        elif key in ("[","]") and markers:
            if key=="]":
                selected=next((i for i in markers if i>selected),markers[0])
            else:
                selected=next((i for i in reversed(markers) if i<selected),markers[-1])
            offset=selected
        elif key in ("h","H"):
            history.append((query,node,selected,offset))
            forward.clear()
            query,node,selected,offset="tree:",None,0,0
        elif key==" ":
            target=lines[selected][1]
            if target and target[0]=="pid" and (tree or node and node[0]=="pid") and relatives(idx,target,"Child"):
                expanded.symmetric_difference_update({target})
                last=None
        elif key=="!":
            screen.erase()
            for i,line in enumerate(wrap("\n\n".join(idx.gaps) or "All sources responded",width,True)):
                put(i,line)
            put(h-1,"Press any key to return")
            screen.refresh()
            screen.timeout(-1)
            try:
                read_key(screen)
            finally:
                screen.timeout(200)
        elif key in ("r","R"):
            old=idx.nodes.get(node,{})
            fresh=load(True)
            if fresh is None:
                continue
            idx=fresh
            if workload is not None:
                from lucytop.jobs.apps import display
                fresh=m.applications()
                name=workload[0][0]
                ids=()
                lines,targets=display(fresh,4096)
                for i,(kind,value) in targets.items():
                    if lines[i][1]==name:
                        ids=value[1] if kind=="workload" else (value,) if kind=="pid" else tuple(str(a["pid"]) for a in fresh.apps if a["name"]==name)
                workload_view(idx,(name,ids),fresh)
            if program is not None:
                program_view(idx,program)
            keep=node in idx.nodes and (node[0]!="pid" or old.get("Executable",old["Name"])==idx.nodes[node].get("Executable",idx.nodes[node]["Name"]))
            expanded.clear()
            last=None
            history.clear()
            forward.clear()
            if not keep:
                node=None
            elif node[0]=="pid":
                expanded.add(node)
            selected=offset=0
        elif key in (c.KEY_LEFT,c.KEY_RIGHT):
            src,dst=(history,forward) if key==c.KEY_LEFT else (forward,history)
            if src:
                dst.append((query,node,selected,offset))
                query,node,selected,offset=src.pop()
        elif key=="/" or (key in ("\n","\r",c.KEY_ENTER) and lines[selected][1]):
            history.append((query,node,selected,offset))
            forward.clear()
            if key=="/":
                query,node,typing="",None,True
            else:
                node=lines[selected][1]
                if node[0]=="pid":
                    expanded.add(node)
            selected=offset=0


# Last: lucy_metrics registers explorer_index (intervals.jobs) while importing, which may import this module first.
import lucytop.jobs.metrics as m  # noqa: E402
