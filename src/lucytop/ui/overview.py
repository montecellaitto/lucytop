"""LucyTop overview, keyboard navigation and text snapshots."""
import curses as c
import os
import re
import time
import textwrap
import lucytop.core.config as lucy_config
import lucytop.ui.scroll as lucy_scroll
import lucytop.ui.busy as lucy_busy
import lucytop.core.keys as lucy_keys
import lucytop.jobs.metrics as m
import lucytop.ui.services as services
import lucytop.ui.network as lucy_network
import lucytop.ui.docker as lucy_docker
import lucytop.jobs.apps as lucy_apps
import lucytop.lazy.terminal as lazy_terminal
import lucytop.jobs.storage as disks
from lucytop.core.text import columns, fit, wrap

UI = lucy_config.get("ui")
PANELS = {name:(p["title"],tuple(lucy_config.resolve(j) for j in p["jobs"])) for name,p in UI["panels"].items()}
GROUPS = {name:tuple(lucy_config.resolve(j) for j in UI.get("groups",{}).get(name,p["jobs"])) for name,p in UI["panels"].items()}
TITLES = [v[0] for v in PANELS.values()]
SHORT = [p["short"] for p in UI["panels"].values()]


def samples_class(viewers):
    """The store-backed reader unless collector.viewers is local (the rollback switch)."""
    if viewers == "store":
        import lucytop.plane.readers as lucy_plane
        return lucy_plane.StoreSamples
    return m.Samples


def stale_note(samples, jobs, now=None):
    """" · 40s old" or " · 3m old" for the oldest stale job; "" when nothing is stale."""
    stale = getattr(samples, "stale", None)
    ages = [samples.age(j) for j in jobs if stale and stale(j)]
    if not ages:
        return ""
    age = max(ages)
    return f" · {int(age)}s old" if age < 60 else f" · {int(age//60)}m old"


def panel_rows(samples, name, detail=False):
    jobs = PANELS[name][1]
    rows = samples.rows(*jobs)
    if name=="access":
        rows=services.launchd_rows(rows)
    if name=="info":
        rows=[r for r in rows if not r[0].startswith(("Hardware ","Adapter "))]
    if name in ("network","resources"):
        rows=[r for r in rows if not r[0].startswith(("User ","Last exit ","Nonzero exits"))]
    data = dict(rows)
    def get(k):
        return data.get(k,"Sampling…")
    def first(k):
        return next((v for label,v in rows if label==k),None)
    if name=="apps":
        return rows if detail else [row for row in rows if row[0]!="* Partial list"]
    if detail:
        if name=="resources":
            return [r for r in rows if r[0] not in ("User jobs","TCP owners","UDP sockets","Sockets") and not r[0].startswith(("TCP ","Program "))]
        if name=="network":
            return [r for r in rows if r[0] not in ("Processes","Top CPU","Top RAM","Processes by user","User jobs")]
        return rows
    if name=="resources":
        summary = [(k,get(k) if k in data else data.get(job.__name__,"Sampling…"))
                   for k,job in (("CPU",m.cpu),("RAM estimate",m.memory),("GPU",m.gpu))]
        summary[1]=("RAM est.",summary[1][1])
        return summary[:2]+[(k,v) for k,v in rows if k.startswith("Core ") or k=="Cores"]+[
            (k,first(k)) for k in ("Active+wired+zip","Active","Wired","Compressed","Inactive","Free RAM",
                                  "Swap used") if first(k) is not None]+summary[2:]+[(k,first(k)) for k in ("Top CPU","Top RAM","Load 1/5/15") if first(k)]
    if name=="info":
        if "Model" not in data:
            return rows
        return [("Model",get("Model")),("ID",get("Identifier")),
                ("Chip",get("Chip").removeprefix("Apple ")),("RAM",get("Memory")),
                ("OS",get("macOS")),("Build",get("Build")),
                ("Cores",get("CPU cores").split()[0]+"C / "+get("GPU cores")+"G"),
                ("Part",get("Part number")),("Host",get("Host")),("FW",get("Firmware")),("Power",get("Power")),("Battery",get("Battery"))]+[
                    (k,v) for k,v in rows if k.endswith((" MAC"," IPv4")) or k in ("Kernel","Architecture","Gateway","DNS","Metal","Python","Claude Code","tmux")]
    if name=="docker":
        live = samples.rows(m.docker)
        if "Daemon" in data:
            reason = get("Daemon").lower()
            status = "Access denied" if "permission" in reason or "denied" in reason else "Unavailable"
            return [("Context",get("Context")),("Daemon",status),("Details","Enter for error")]
        return sorted(live,key=lambda r:0 if r[0]=="Containers" else 1)
    if name=="access":
        user = get("Current user")
        sessions = [v for k,v in rows if k=="Session"]
        login_count = get("Logged in")
        session_count = str(len(sessions)) if login_count.isdigit() else login_count
        summary = [("Account",user.split(" (UID")[0]),("Logged in",login_count),("Sessions",session_count)]
        for k in ("Processes","User jobs","System jobs","Nonzero exits"):
            v="Unavailable" if k=="Nonzero exits" and not get("User jobs").isdigit() else get(k)
            if k=="System jobs" and "system_jobs" in data:
                v="Unavailable" if data["system_jobs"]!="Sampling…" else "Sampling…"
            summary.append((k,v if v.isdigit() or v=="Sampling…" else "Unavailable"))
        for group in ("System","User"):
            if get(group+" jobs").isdigit():
                summary.append((group+" idle",str(sum(k==group+" inactive" for k,v in rows))))
        for key in ("TCP owners","UDP sockets"):
            summary.append((key,data.get(key,"Unavailable" if "Sockets" in data else "Sampling…")))
        summary.extend([("Shell",get("Login shell")),("Groups",get("Groups"))])
        summary.extend(("Session",v) for v in sessions)
        return summary+[("TCP by user",v) for k,v in rows if k=="TCP by user"]+[r for r in rows if r[0]=="Processes by user"]
    if name=="network":
        ips = [r for r in rows if r[0].endswith(" IPv4")]
        ips.sort(key=lambda r:r[0].split()[0]!=get("Interface"))
        tcp = [(k,v.split(" · ")[0]+" · "+v.split(" · ")[2]) for k,v in rows if k.startswith("TCP ") and k[4:].isdigit()]
        counts = [("TCP owners",get("TCP owners")),("UDP sockets",get("UDP sockets"))] if "Sockets" not in data else [("Sockets","Unavailable")]
        devices=list(lucy_network.overview(get("ifconfig"),get("Hardware ports"),get("Interface")))
        if not devices:
            devices=ips
        status=[(k,get(k)) for k in ("App firewall","PF","App rules","Block all","Stealth")]
        return devices[:1]+status[:3]+counts+[("Gateway",get("Gateway")),("DNS",get("DNS"))]+status[3:]+devices[1:]+tcp
    if name=="storage":
        return disks.summary(rows,verbose=True)
    return rows





def _tuples(rows):
    rows[:] = [tuple(r) if isinstance(r, list) else r for r in rows]
    return rows


def snapshot(section, fresh=False, out=None, collect=True):
    """Print the section from the collection plane. `out` receives each line (default print)."""
    import lucytop.plane.readers as lucy_plane
    out = out or print
    if section=="connections":
        import lucytop.jobs.connections as lucy_connections
        return lucy_connections.snapshot(100, fresh, out, collect)
    # On-demand jobs (the explorer's raw index) are not status: "all" neither shows nor asks for them.
    on_demand = set(lucy_config.get("collector.on_demand") or [])
    jobs = [j for j in m.JOBS if j.__name__ not in on_demand] if section=="all" else list(GROUPS[section])
    readings = lucy_plane.fetch(jobs, fresh=fresh, collect=collect)
    shown = [readings[j] for j in jobs if j in readings]
    if shown:
        newest = max(r.collected_at for r in shown)
        oldest = max(0, int(time.time()-min(r.collected_at for r in shown)))
        out(f"As of {time.strftime('%H:%M:%S', time.localtime(newest))} · oldest reading {oldest}s old")
    else:
        out("As of unknown · no readings")

    def result(job):
        r = readings.get(job)
        if r is None:
            raise RuntimeError("no reading")
        if r.error and not r.rows:
            raise RuntimeError(r.error)
        return _tuples(r.rows)

    if section in ("network","docker","storage"):
        parts=[]
        for job in jobs:
            try:
                parts.append(result(job))
            except Exception as exc:
                parts.append([(job.__name__,str(exc))])
        import lucytop.plane.store as lucy_store
        rows=lucy_store.joined(parts)  # docker's container records travel with the joined rows
        output=disks.display(rows,120) if section=="storage" else lucy_docker.display(rows,120,True,show_exited=True) if section=="docker" else lucy_network.display(tuple(rows),120)
        for key,value in output:
            out(key if key.startswith("── ") else value)
        return
    for job in jobs:
        out("\n"+job.__name__.upper())
        try:
            data = result(job)
            if job is m.docker:
                for key,text in lucy_docker.display(data,120,True,show_exited=True):
                    out(key if key.startswith("── ") else text)
                continue
            for label,value in data:
                if label=="Serial":
                    continue
                for n,field in enumerate(format_value(value).split(" · ")):
                    out(f"{label if not n else '':20}  {field}")
        except Exception as exc:
            out(f"Unavailable — {exc}")


def snapshot_text(section, fresh=False, collect=True):
    """snapshot() output as a string. Collects lines through `out` (not a global stdout swap), so it is thread-safe."""
    lines = []
    snapshot(section, fresh, out=lines.append, collect=collect)
    return "\n".join(lines)


def issue_status(text):
    return bool(re.search(r"denied|unavailable|unhealthy|restarting|^dead|exited \([1-9]\d*\)", text, re.I))


def glance(name, rows):
    """Short, ordered readings. Leave all raw rows available in details."""
    data = dict(rows)
    if name=="info" and "Model" in data:
        return [("Model",data["Model"]),("Chip",data["Chip"]),("RAM",data["RAM"]),
                ("macOS",data["OS"]),("Cores",data["Cores"]),("ID",data["ID"]),
                ("Build",data["Build"]),("Part",data["Part"]),("Host",data["Host"]),("FW",data["FW"])]+rows[10:]
    if name=="storage":
        return [(k,v) for k,v in rows if k not in ("Device","Mount","Files","External mount")]
    if name=="resources":
        return [(k,v.split(" · ")[0] if k in ("Top CPU","Top RAM") else v) for k,v in rows]
    if name=="network":
        addresses = [(k.split()[0],v) for k,v in rows if k.endswith(" IPv4")]
        if "DNS" in data and ", " in data["DNS"]:
            servers=data["DNS"].split(", ")
            data["DNS"]=f"{len(servers)} servers"
        if "App firewall" in data:
            return [(k,data[k]) for k,v in rows if not (k.startswith("TCP ") and k[4:].isdigit())]
        return addresses[:1]+[(k,data[k]) for k in ("TCP owners","UDP sockets","Sockets","Gateway","DNS") if k in data]+addresses[1:]
    if name=="access":
        people=data.get("Logged in","—")
        sessions=data.get("Sessions","—")
        login=f"{people} user{'s' if people!='1' else ''} · {sessions} sessions" if people.isdigit() else people
        result=[("Account",data.get("Account","—")),("Logins",login),
                ("Processes",data.get("Processes","—")),("Last nonzero",data.get("Nonzero exits","—"))]
        for group,title in (("System","Daemons"),("User","User jobs")):
            running=data.get(group+" jobs","—")
            if group+" idle" in data:
                running+=f" running  {data[group+' idle']} no PID"
            result.append((title,running))
        result.extend((key,data[key]) for key in ("TCP owners","UDP sockets") if key in data)
        owners=[v.split(" · ",1) for k,v in rows if k=="Processes by user"]
        result.extend(("Procs "+user,count) for user,count in owners[:3])
        return result
    if name=="docker":
        if "Daemon" in data:
            return [("Docker",data["Daemon"]),("Context",data.get("Context","—"))]
        if "Containers" in data:
            items = [(k,v.split(" · ")[0]) for k,v in rows if k not in ("Containers","Context") and not k.startswith("  ")]
            issues = [(k,v) for k,v in items if issue_status(v)]
            return [("Containers",data["Containers"]),("Alerts",str(len(issues)))]+issues+[("Context",data.get("Context","—"))]+[r for r in items if r not in issues]
    return rows


def resource_grid(rows,width,height=24,verbose=False):
    """Stable columns for live counters, with units in the section headings."""
    data=dict(rows)
    result=[]
    def line(style,text):
        result.extend((style,part) for part in wrap(text,width))
    def meter(title,value):
        label=format_value(value)
        title=title.ljust(8)
        size=min(32,width-len(title)-10)
        if isinstance(value,float) and size>=4:
            filled=max(0,min(size,round(size*value/100)))
            title+="  "+"█"*filled+"░"*(size-filled)
        line("@"+title.split()[0],title+" "*max(1,width-len(label)-len(title))+label)
    def pair(label,value):
        line("@data",label+" "*max(1,width-len(label)-len(value))+value)
    meter("CPU",data.get("CPU","—"))
    cores=[(int(k.split()[1]),v) for k,v in rows if k.startswith("Core ")]
    columns=max(1,min(6,(width+2)//11))
    size=(width-2*(columns-1))//columns
    for i in range(0,len(cores),columns):
        cells=[]
        for core,value in cores[i:i+columns]:
            pct=f"{value:.0f}%" if isinstance(value,float) else "—"
            cells.append(f"C{core:02}"+pct.rjust(max(5,size-3)))
        line("@data","  ".join(cells))
    if "Cores" in data:
        pair("Cores",data["Cores"])
    if "Load 1/5/15" in data:
        pair("Load 1/5/15",data["Load 1/5/15"])
    result.append(("@gap",""))
    meter("RAM est.",data.get("RAM est.",data.get("RAM estimate","—")))
    pair("Used / total",data.get("Active+wired+zip","—"))
    fields=[("Active","Active"),("Wired","Wired"),("Compressed","Compressed"),
            ("Inactive","Inactive"),("Free","Free RAM")]
    n=2 if width>=39 else 1
    span=(width-3*(n-1))//n
    for i in range(0,len(fields),n):
        cells=[]
        for title,key in fields[i:i+n]:
            amount=data.get(key,"—")   # with its unit (B34)
            cells.append(title+amount.rjust(max(len(amount)+1,span-len(title))))
        line("@data","   ".join(cells))
    pair("Swap used",data.get("Swap used","—"))
    result.append(("@gap",""))
    meter("GPU",data.get("GPU","—"))
    gpu=[(k,format_value(data.get(k,"—"))) for k in ("Renderer","Tiler")]
    if height<22 and width>=sum(len(k)+len(v)+1 for k,v in gpu)+3:
        pair(" ".join(gpu[0])," ".join(gpu[1]))
    else:
        for k,v in gpu:
            pair(k,v)
    if "Top CPU" in data or "Top RAM" in data:
        result.append(("@gap",""))
        show_pid=width>=32
        prefix=f"{'Top':<4} {'Usage':>7}  "+("PID    " if show_pid else "")
        line("@head",prefix+"Process")
        for kind in ("Top CPU","Top RAM"):
            values=[v for k,v in rows if k==kind]
            for value in values[:3 if verbose else 1]:
                task,_,identity=value.rpartition(" · PID ")
                pid=identity if task and identity.isdigit() else ""
                usage,_,name=(task if pid else value).split(" · ")[0].partition(" ")
                start=f"{kind[4:]:<4} {usage:>7}  "+(f"{pid:<7}" if show_pid else "")
                if len(start)+5>width:
                    line("@data",start.strip())
                    start="  " if width>3 else ""
                for part in wrap(name,max(1,width-len(start))):
                    text=start+part
                    if pid:
                        text=services.LinkedLine(text,len(start),len(part),pid)
                    result.append(("@data",text))
                    start=" "*len(start)
    return result


def compact_line(label, value, width):
    """Reserve the right edge for numbers even in the narrow system column."""
    text = format_value(value).replace(" · ","   ")
    if width<8:
        return "",text[:max(0,width)]
    if isinstance(value,float):
        count = min(24,width-max(8,len(label))-8)
        if count>=4:
            filled = min(count,max(0,round(count*value/100)))
            text = "█"*filled+"░"*(count-filled)+" "+text.rjust(6)
    if len(label)+len(text)+1>width:
        label = {"RAM est.":"RAM~","TCP owners":"TCP PIDs","UDP sockets":"UDP",
                 "Processes":"Procs","User jobs":"Jobs","Other mounts":"Mounts",
                 "Containers":"Total","Compressed":"Zip","Account":"User"}.get(label,label)
    if len(label)+len(text)+1>width and label=="Model":
        text=text.replace("MacBook Pro","MBP").replace("MacBook Air","MBA")
    available=max(1,width-len(label)-1)
    if len(text)>available and len(label)>width//3:
        label=label[:max(1,width//3-1)]+"…"
        available=max(1,width-len(label)-1)
    if len(text)>available:
        text=text[:available-1]+"…"
    return label,text


def format_value(value):
    return f"{value:.1f}%" if isinstance(value,float) else str(value)


# The original (stage 1) card, outside overview(): the Home grid's tiles draw it (B11). Colours by panel, in PANELS
# order, as overview() pairs them (green, cyan, yellow, magenta, cyan, white, cyan); style names are ui/control.palette's.
SERIAL_HIDDEN = "Hidden (S to show)"   # the serial number until S reveals it (overview()'s zoom; the Home tiles always)
CARD_COLOURS = ("green","cyan","yellow","magenta","cyan","white","cyan")


def card_lines(samples, name, inner, capacity, verbose=False):
    """[(key, text)] of panel name's grid card, inner columns wide: the rows overview() draws in its grid (not zoomed),
    unchanged (resource_grid, the docker, network and apps displays, glance + compact_line, wrapped rows)."""
    rows = panel_rows(samples,name)
    lines = []
    if name=="apps":
        lines = list(lucy_apps.display(samples.values.get(m.applications),inner)[0])
    elif name=="docker":
        lines = list(lucy_docker.display(samples.rows(*PANELS[name][1]),inner,False,None,None,verbose,False))
    elif name=="resources":
        leaders = [(k,v) for k,v in samples.rows(m.workloads) if k in ("Top CPU","Top RAM")]
        lines = resource_grid(samples.rows(m.cpu,m.memory,m.gpu)+leaders,inner,capacity,verbose)
    else:
        readings = [(k,SERIAL_HIDDEN if k=="Serial" else v) for k,v in (rows if verbose else glance(name,rows))]   # as the zoom's S
        if name=="info" and not verbose:
            readings.sort(key=lambda pair:0 if pair[0] in ("Model","Chip","RAM","macOS","Battery") or pair[0].endswith((" IPv4"," MAC")) else 1)
        if name=="network" and not verbose:
            lines = list(lucy_network.dashboard(tuple(samples.rows(*PANELS[name][1])),inner))
        elif verbose or name in ("info","storage"):
            lines = wrapped_rows(readings,inner)
        else:
            for k,v in readings:
                if name=="resources" and v=="":
                    lines.append((k,v))
                    continue
                item = compact_line(k,v,inner)
                if "…" in item[0] or ("…" in item[1] and "…" not in str(v)):
                    lines.extend(wrapped_rows([(k,v)],inner))
                else:
                    lines.append(item)
    return lines


def card_row(name, key, text, j, inner):
    """One card line as [(piece, style)] exactly inner wide, styled as overview()'s grid draws it (no link marks: a
    tile's rows are not clickable on their own, the tile is)."""
    colour = "p_"+CARD_COLOURS[list(PANELS).index(name)] if name in PANELS else "norm"
    text = str(text)
    if name=="resources" and str(key).startswith("@"):
        style = {"@CPU":"p_green_b","@RAM":"p_cyan_b","@GPU":"p_magenta_b"}.get(key,"bold" if key!="@data" else "norm")
        return [(fit(text,inner).ljust(inner),style)]
    if name=="apps":
        key = fit(str(key),inner) if key else ""
        left = fit(text,max(0,inner-len(key)-(1 if key else 0)))
        return [(left.ljust(inner-len(key)),"norm")]+([(key,"front" if key=="Front" else "norm")] if key else [])
    if name=="network":
        heading = str(key).startswith("── ")
        style = colour+"_b" if heading or key=="primary" else "uline" if key=="header" else "warn_text" if key=="exposed" else "norm"   # B62
        return [(fit(key if heading else text,inner).ljust(inner),style)]
    if name=="docker":
        if str(key).startswith("── "):
            return [(fit(key,inner).ljust(inner),colour+"_b")]
        style = colour+"_bu" if key=="header" else "warn_text" if key=="alert" else "norm"
        return [(fit(text,inner).ljust(inner),style)]
    warning = issue_status(text) or (key in ("Alerts","Last nonzero") and text.isdigit() and text!="0")
    bar = "█" in text or "░" in text
    style = "front" if text=="Front" else "warn" if warning else "dim" if "Sampling" in text else \
        (colour+"_b" if bar else "bold" if j==0 else "norm")
    text = fit(text,inner)
    label = fit(str(key),max(0,inner-len(text)))
    return [(label.ljust(inner-len(text)),"norm"),(text,style)]


# Visual order: left column first, then the center grid in reading order.
ORDER = tuple(UI["order"])
RAIL = tuple(UI["rail"])
CENTER = tuple(UI["center"])


def rail_heights(available, demand):
    """Give each card a header and footer, then share rows until content fits."""
    heights = [0,0,0]
    for n in range(max(0,available)):
        pending = [i for i in range(3) if heights[i]<demand[i]+2]
        if not pending:
            heights[2]+=available-n
            break
        # Fill short panels first, with ties going to the app list.
        target=min(pending,key=lambda i:(heights[i],-i))
        heights[target]+=1
    return heights


def standalone_width(width):
    return min(48,max(20,round(width*.36)),max(6,width-45))


def split_rect(index,width,height,rail,heights=None):
    if rail:
        row=RAIL.index(index)
        if heights is None:
            heights=rail_heights(height-1,[16,9,18])
        return 0,1+sum(heights[:row]),width-1,heights[row]
    row,col=divmod(CENTER.index(index),2)
    left=col*(width-1)//2
    top=1+row*(height-1)//2
    return left,top,(col+1)*(width-1)//2-left,1+(row+1)*(height-1)//2-top


def panel_rect(index,width,height,heights=None):
    rail=standalone_width(width)
    if index in RAIL:
        return split_rect(index,rail+1,height-1,True,heights)
    x,y,w,h=split_rect(index,width-rail,height-1,False)
    return x+rail,y,w,h


def wrapped_rows(rows,width):
    result=[]
    for k,v in rows:
        text=format_value(v).replace(" · ","   ")
        if len(k)+len(text)+1<=width and "\n" not in text:
            result.append((k,text))
        else:
            result.extend((part,"") for part in (wrap(k,width) if k else []))
            result.extend(("",part) for part in wrap(text,width))
    return result


def grouped_details(name,rows):
    if name=="access":
        return rows
    groups={}
    for key,value in rows:
        section="Overview"
        if name=="info":
            if key in ("Model","Identifier","Part number","Chip","CPU cores","GPU","GPU cores","Memory","Architecture","Serial","Metal"):
                section="Hardware"
            elif key in ("Power","Battery"):
                section="Power"
            elif key in ("Interface","Gateway","DNS") or key.endswith((" IPv4"," IPv6"," MAC")):
                section="Network identity"
            elif key in ("Python","tmux","Docker CLI","Claude Code","Git","Zsh"):
                section="Software versions"
            else:
                section="System & firmware"
        elif name=="storage":
            section="Local volumes" if key.startswith("/") or key=="External mount" else "Capacity" if key in ("Data","Disk used","Available") else "Filesystem"
        elif name=="resources":
            section=("CPU & load" if key.startswith("Core ") or key in ("CPU","Load 1/5/15","cpu","Cores") else
                     "GPU" if key in ("GPU","Renderer","Tiler","gpu") else
                     "Memory" if key in ("RAM estimate","Active+wired+zip","Compressed","Swap","Swap used","Active","Wired","Inactive","Free RAM","memory") else
                     "Processes by user" if key=="Processes by user" else "Process activity")
        elif name=="network":
            section=("TCP listeners" if key.startswith("TCP ") and key[4:].isdigit() else
                     "Socket counts" if key.startswith(("TCP ","UDP ")) else
                     "Routing & DNS" if key in ("Interface","Gateway","DNS") else "Addresses & interfaces")
        elif name=="docker":
            section=key if key in ("Images","Networks","Volumes","Compose") else "Engine & context" if key in ("Engine","Context","Daemon","Containers") else "Containers & bindings"
        elif name=="apps":
            section={"Front":"In front","Hidden":"Hidden","Starting":"Starting","Open":"Open","Running*":"Observed apps"}.get(value,"Source")
        groups.setdefault(section,[]).append((key,value))
    return [item for title,items in groups.items() for item in [("── "+title.upper(),""),*items]]


def pin_summary(root,rows,system=()):
    system=services.launchd_rows(system)
    data=dict(rows)
    if not data.get("Processes","").isdigit():
        return set(),dict.fromkeys(("resources","access","network"),"Sample unavailable")
    ids={k[8:] for k,path in rows if k.startswith("Program ") and services.program_root(path)==root}
    if not ids:
        return ids,dict.fromkeys(("resources","access","network"),"No visible process")
    usage=[rows.usage[pid] for pid in ids if pid in getattr(rows,"usage",{})]
    cpu=sum(u[1] for u in usage)
    ram=sum(u[2] for u in usage)
    users=", ".join(sorted({u[0] for u in usage})) or "User unknown"
    jobs=[label for k,label in (*rows,*system) if k.startswith(("User ","System ")) and k.partition(" ")[2] in ids]
    known=data.get("User jobs","").isdigit() and dict(system).get("System jobs","").isdigit()
    ports={address.rsplit(":",1)[-1] for k,v in rows if k.startswith("TCP ") and k[4:] in ids
           for address in v.split(" · ")[2].split(", ")}
    return ids,{"resources":f"{len(ids)} PID{'s' if len(ids)!=1 else ''} · CPU {cpu:.1f}%  RAM {ram:.1f}%" if len(usage)==len(ids) else "Usage unavailable",
                "access":f"{users} · {len(jobs)} jobs"+("" if known else " (partial)"),
                "network":"TCP "+(", ".join(sorted(ports)) or ("none visible" if "TCP owners" in data else "unavailable"))}


def fit_header(head,hint,w,clock="",back=True):
    """Fit the title and key hints on one row: drop the clock, then trailing
    hints. With back=True the first hint ("Esc back") outranks the title."""
    def fits():
        return len(head)+len(hint)+3<w
    if not fits() and clock and head.endswith(clock):
        head=head[:-len(clock)]
    items=re.split(r"\s{2,}",hint.strip())
    while not fits() and len(items)>1:
        items.pop()
        hint="  ".join(items)
    if not fits() and back:
        head=""
    if len(hint)+2>=w or not fits():
        hint=""
    return head,hint


CONNECTIONS_KEY = str(lucy_config.get("ui.commands.connections"))
HELP = [("LucyTop","? or Esc to close"),("Q","Quit LucyTop"),("1–7 / Tab","Select a panel"),
        ("Enter / Z","Expand or restore"),("Esc / q","Back one level"),("Arrows / wheel","Scroll focused panel"),
        ("P","Pause or resume all samples"),("R","Resume and refresh all"),
        ("L","Live macOS system log"),("M","Raw ports, processes, services"),("D","Combined diagnostic report"),
        ("I  /","Inspect  ·  search"),("H  [ ]","Process tree  ·  jump groups"),("V","Summary or verbose"),
        (CONNECTIONS_KEY,"Connections: Wi-Fi, VPN, sensors, devices"),("T  C  B","F3 Connections  ·  F4 Lucy Claude  ·  F5 Lazy"),("S","Reveal or hide serial"),
        ("F  U","Pin in inspector  ·  clear pin"),("▸ › ▾","Expand  ·  open link  ·  collapse")]


def HOME_ACTIONS(paused,zoom):
    """B39: the footer of a view Home opens (a tile's zoom, the classic dashboard): the common keys first, as on the
    grid (Esc back, F1 help, ? ask Lucy, / find, Space hold), then this view's own keys; Q quits (⚠ on the grid)."""
    return [("Esc Back","\x1b"),("F1 Help",c.KEY_F1),("? Ask Lucy","?"),("/ Find","/"),("Space Resume" if paused else "Space Hold"," "),
            ("I Inspect","I"),("H Tree","H"),("L Logs","L"),("M Monitor","M"),("V View","V"),("R Refresh","R"),
            ("Z Back" if zoom else "Z Zoom","Z"),(CONNECTIONS_KEY+" Connections",CONNECTIONS_KEY),("Q Quit…","Q")]


def ask_lucy(text):
    """? inside a view Home opens (B39): type text into Lucy's input without Enter (ui/column.ask_lucy) on a daemon
    thread; returns what to say now."""
    import threading
    def run():
        try:
            import lucytop.ui.column as lucy_column
            lucy_column.ask_lucy(text,"home")
        except Exception:
            pass
    threading.Thread(target=run,name="lucytop-ask",daemon=True).start()
    return "typing into Lucy (F4, no Enter): finish the question there"


def header_name(main_page):
    """The name in the header line: the Dashboard pane inside LucyTop's tmux layout, else the whole app."""
    return "Dashboard" if main_page else "LucyTop"


HOME_HELP = [("Keys here","F1 or any key closes"),("Esc / q","Back (to the grid)"),("Q","Quit LucyTop (asks ⚠ on the grid)"),
             ("?","Ask Lucy about the panel in focus"),("1–7 / Tab","Select a panel"),("Enter / Z","Expand or restore"),
             ("Arrows / wheel","Scroll focused panel"),("Space","Hold or resume the readings"),("R","Refresh all"),
             ("L","Live macOS system log"),("M","Monitor: ports, processes, services, report"),("I  /","Inspect  ·  search"),
             ("H  [ ]","Process tree  ·  jump groups"),("V","Summary or verbose"),
             (CONNECTIONS_KEY,"Connections: Wi-Fi, VPN, sensors, devices"),("S","Reveal or hide serial"),
             ("F  U","Pin in inspector  ·  clear pin"),("▸ › ▾","Expand  ·  open link  ·  collapse"),
             ("F12","Pause LucyTop's background AI work")]   # B39: the same grammar as the grid


def help_lines(h,width,home=False):
    """Aligned help rows; when the pane is too short, the last row says more is hidden."""
    rows=HOME_HELP if home else HELP
    stop=max(len(k) for k,_ in rows)+2
    lines=[fit(k.ljust(stop)+v,width-2) for k,v in rows]
    room=max(1,h-1)
    if len(lines)>room:
        lines=lines[:room-1]+[f"… {len(lines)-room+1} more (enlarge pane)"]
    return lines


def mark_busy(busy,view=None):
    """Publish on this pane whether a sub-view (inspector, logs, monitor) is open.
    Keys forwarded from the rail or the status bar are only typed when it isn't. Opening a named view is journaled."""
    if busy and view:
        import lucytop.plane.journal as lucy_journal
        lucy_journal.action(view,"opened")
    pane=os.environ.get("TMUX_PANE")
    if pane:
        m.optional("tmux","-L",lucy_config.tmux_socket(),"set-option","-p","-t",pane,
                   *(("@lucy_busy","1") if busy else ("-u","@lucy_busy")))


def overview(screen,args,read_key,open_view=None):
    try:   # views it opens (Monitor, report, Logs, Connections) read keys the same way: F3/F6/F7 leave a Home modal (B36)
        args.read_key=read_key
    except AttributeError:
        pass
    mark_busy(False)  # a killed sub-view may have left the flag set; respawn keeps pane options
    screen.keypad(False)
    screen.timeout(200)
    try:
        c.curs_set(0)
    except c.error:
        pass
    colors = [0]*6
    if c.has_colors() and c.COLOR_PAIRS>=7 and "NO_COLOR" not in os.environ:
        try:
            c.use_default_colors()
            for i,col in enumerate((c.COLOR_GREEN,c.COLOR_CYAN,c.COLOR_YELLOW,c.COLOR_MAGENTA,c.COLOR_CYAN,c.COLOR_WHITE)):
                c.init_pair(i+1,col,-1)
                colors[i] = c.color_pair(i+1)
        except c.error:
            pass
    colors.append(colors[1])
    main_page = getattr(args,"main_pane",False)
    rail = getattr(args,"rail",False)
    visible = (RAIL if rail else CENTER) if main_page else ORDER
    jobs = {j for i in visible for j in list(PANELS.values())[i][1]}
    cls = samples_class(lucy_config.get("collector.viewers"))
    samples = cls(jobs, reader="rail" if rail else "home") if cls is not m.Samples else m.Samples(jobs)
    focus = list(PANELS).index(args.panel) if args.panel else visible[0]
    zoom = bool(args.panel)
    modal = bool(getattr(args,"modal",False))
    home = bool(getattr(args,"home",False))   # B39: inside Home, the one key grammar: F1 help, ? ask Lucy, Esc/q back, Q quit (⚠ on Home), Space hold
    quit_asked = False
    offsets = [0]*7
    # Scroll positions kept separately for the grid and the zoomed panel.
    kept = {False:[0]*7, True:[0]*7}
    def rezoom(on):
        kept[zoom]=list(offsets)
        return list(kept[on])
    verbose = getattr(args,"verbose",False)
    reveal = paused = help_open = confirming = False
    notice = ""
    pinned=getattr(args,"pinned",None)   # a program pinned from Home's Inspector (I, F)
    app_cursor=None
    show_exited=False
    container_id=top_task=top_sample=None
    svc=None        # the services view's Panel (B16): selection, ⚠ and acts in the Users & services zoom
    svc_rows=()
    opened=time.monotonic()   # B10: the busy mark's clock (what this view waits for since it opened)
    def put(y,x,s,n,style=0):
        n = min(n,w-x-1)
        if n>0 and 0<=y<h:
            try:
                screen.addnstr(y,x,s,n,style)
            except c.error:
                pass
    try:
        os.write(1,b"\x1b[?1000h\x1b[?1006h")
        while True:
            if modal and not zoom:   # a Home tile's zoom (args.modal): leaving the zoom returns to the Home grid
                break
            if not paused and not lucy_busy.drilling(opened):   # B10's drill holds the first reads back
                samples.tick()
            if svc:
                svc.tick()
            screen.erase()
            h,w = screen.getmaxyx()
            single = zoom
            app_targets={}
            program_targets={}
            process_targets={}
            docker_targets={}
            sections={}
            areas, buttons = {}, []
            compact = w<65
            status = "PAUSED" if paused else "LIVE"
            clock = "   "+time.strftime('%H:%M:%S')
            head = f" {header_name(main_page)}   {'Verbose' if verbose else 'Summary'}   {status}"+clock
            if rail:
                head = (" Verbose " if verbose else " Summary ")+status
            hint = notice or ("▸ expand   › inspect   H tree   / find" if not zoom else "Esc back   ↑↓ scroll   [ ] groups")
            if zoom and focus==6 and not notice:
                hint="Esc back  [ ] move  o open"
            if zoom and focus==2 and not notice:
                hint="Esc back  e Exited  n/b select  [ ] groups"
            if zoom and list(PANELS)[focus]=="access" and not notice:
                head=" 5 Users & services"
                hint="Esc back  a Activity  s Daemons  u Jobs  l Loaded  x Exits  [ ]  n/b service  "+services.Panel.hint()
            waiting=[list(PANELS)[i] for i in visible if (not single or i==focus) and not any(j in samples.values for j in list(PANELS.values())[i][1])]
            busy=lucy_busy.mark("reading "+PANELS[waiting[0]][0]+(f" +{len(waiting)-1}" if len(waiting)>1 else ""),time.monotonic()-opened) if waiting else ""
            if busy and not notice:   # B10: past ui.busy.notice_ms a spinner, what it reads and the time
                hint=busy
            head,hint=fit_header(head,hint,w,clock if zoom else "",zoom or bool(busy and not notice))   # the busy mark outranks the title
            if zoom and list(PANELS)[focus]=="access":
                put(0,0," "*max(0,w-1),w-1)
            put(0,0,head,w-1,c.A_BOLD | (0 if zoom and list(PANELS)[focus]=="access" else colors[0]))
            if hint:
                put(0,w-len(hint)-2,hint,len(hint),c.A_BOLD)
            pinned_ids=set()
            summaries={}
            if pinned:
                pinned_ids,summaries=pin_summary(pinned,samples.values.get(m.workloads,()),samples.values.get(m.system_jobs,()))
                put(0,0," "*(w-1),w-1)
                put(0,0,"[U Clear]",9,c.A_REVERSE|colors[2])
                put(0,10,f"{status}  {pinned}",w-11,c.A_BOLD|colors[2])
            heights=None
            if not single and (rail or not main_page):
                rail_room=max(1,(w-1 if rail else standalone_width(w))-4)
                demand=[]
                for index in RAIL:
                    panel=list(PANELS)[index]
                    values=panel_rows(samples,panel)
                    visible_rows=values if verbose else glance(panel,values)
                    demand.append(max(1,len(wrapped_rows(visible_rows,rail_room))))
                heights=rail_heights(h-1 if rail else h-2,demand)
            for i,name in enumerate(PANELS):
                if i not in visible or (single and i!=focus):
                    continue
                if single:
                    left,top,cw,ch = 0,1,w-1,h-2+int(main_page)
                elif main_page:
                    left,top,cw,ch = split_rect(i,w,h,rail,heights)
                else:
                    left,top,cw,ch = panel_rect(i,w,h,heights)
                if cw<6 or ch<3:
                    continue
                areas[i]=(left,top,cw,ch)
                capacity = ch-2
                rows = panel_rows(samples,name,single)
                lines=[]
                keywidth=max(3,min(18,cw//3))
                room=max(1,cw-keywidth-5)
                if name=="apps":
                    lines,app_targets=lucy_apps.display(samples.values.get(m.applications),cw-4)
                elif name=="docker":
                    raw=samples.rows(*PANELS[name][1])
                    current=container_id if single else None
                    if current and (top_sample is not samples.values.get(m.docker) or top_task is None):
                        if top_task is None or top_task.done():
                            top_sample=samples.values.get(m.docker)
                            if any(r["id"]==current and r["state"]=="running" for r in lucy_docker.records(raw)):
                                top_task=samples.pool.submit(lucy_docker.processes,m.command,current)
                    procs=top_task.result() if current and top_task and top_task.done() else None
                    lines=lucy_docker.display(raw,cw-4,single,current,procs,verbose,show_exited)
                elif name=="resources":
                    leaders=[] if single else [(k,v) for k,v in samples.rows(m.workloads)
                                                  if k in ("Top CPU","Top RAM")]
                    lines=resource_grid(samples.rows(m.cpu,m.memory,m.gpu)+leaders,cw-4,capacity,verbose)
                    if single and ch<23:
                        lines.append(("@gap",""))
                elif not single:
                    readings = rows if verbose else glance(name,rows)
                    if name=="info" and not verbose:
                        readings.sort(key=lambda pair:0 if pair[0] in ("Model","Chip","RAM","macOS","Battery") or pair[0].endswith((" IPv4"," MAC")) else 1)
                    if name=="network" and not verbose:
                        lines=lucy_network.dashboard(tuple(samples.rows(*PANELS[name][1])),cw-4)
                    elif verbose or name in ("info","storage"):
                        lines=wrapped_rows(readings,cw-4)
                    else:
                        for k,v in readings:
                            if name=="resources" and v=="":
                                lines.append((k,v))
                                continue
                            item=compact_line(k,v,cw-4)
                            if "…" in item[0] or ("…" in item[1] and "…" not in str(v)):
                                lines.extend(wrapped_rows([(k,v)],cw-4))
                            else:
                                lines.append(item)
                if single and name=="storage":
                    lines=disks.display(rows,cw-4)
                if single and name=="access":
                    svc=svc or services.Panel(by="dashboard")
                    svc_rows=tuple(rows)
                    lines=services.display(svc.view_rows(svc_rows),tuple(samples.values.get(m.exit_log,())),
                                           tuple(samples.exit_seen.items()),cw-4,svc.marked(svc_rows))
                if single and name=="network":
                    lines=lucy_network.display(tuple(rows),cw-4)
                    links=lucy_docker.port_links(samples.rows(m.docker),cw-4)
                    if links:
                        at=next((j for j,(k,_) in enumerate(lines) if k.startswith("── TCP LISTENERS")),len(lines))
                        lines=lines[:at]+links+[("","")]+lines[at:]
                detail=grouped_details(name,rows) if single and name not in ("access","network","docker","apps","storage") else []
                if single and name=="resources":
                    detail=grouped_details(name,[(k,v) for k,v in rows if k in ("Processes","Processes by user","Swap","cpu","memory","gpu")])
                # Compute column stops independently for each section.
                cells={}
                begin=0
                for end in range(len(detail)+1):
                    if end<len(detail) and not detail[end][0].startswith("── "):
                        continue
                    values=[format_value(v) if k!="Serial" or reveal else "Hidden (S to show)"
                            for k,v in detail[begin:end]]
                    cells.update(enumerate(columns(values,room),begin))
                    begin=end+1
                for number,(key,val) in enumerate(detail):
                    if key.startswith("── "):
                        if lines and ch>=23:
                            lines.append(("",""))
                        lines.append(((key.replace(" · ","   ")+" ").ljust(cw-4,"─"),""))
                        continue
                    if key=="Serial" and not reveal:
                        val="Hidden (S to show)"
                    text = format_value(val)
                    if isinstance(val,float) and room>12:
                        n = min(26,room-8)
                        filled = max(0,min(n,round(n*val/100)))
                        text = "█"*filled+"░"*(n-filled)+" "+text
                    parts = [text] if isinstance(val,float) and room>12 else cells[number]
                    if len(key)>keywidth:
                        lines.extend((part,"") for part in wrap(key,keywidth))
                        key=""
                    lines.extend((key if j==0 else "",s) for j,s in enumerate(parts))
                if single and name=="resources":
                    tables=list(services.render_tables(services.process_table(samples.rows(m.workloads)),cw-4))
                    # args.leaders_first (Home's zoom, ui.home.zoom_leaders_first; B24): Top CPU / Top RAM first
                    lines=tables+[("","")]+lines if getattr(args,"leaders_first",False) and tables else lines+tables
                sections[i]=[j for j,(k,v) in enumerate(lines) if k.startswith("── ")]
                if name=="apps":
                    sections[i]=[j for j,t in app_targets.items() if j==0 or app_targets.get(j-1)!=t]
                offsets[i]=max(0,min(offsets[i],len(lines)-capacity))
                pos = offsets[i]
                active = focus==i
                tl,tr,bl,br,side,bar = "┏┓┗┛┃━" if active else "┌┐└┘│─"
                edge = colors[i] | (c.A_BOLD if active else 0)
                title = f" {ORDER.index(i)+1} {TITLES[i] if cw>=29 else SHORT[i]} "
                if name=="apps":
                    partial=any(v=="Running*" for _,v in rows)
                    title=" 7 Apps"+(" (partial)" if partial else "")+" "
                title=(" ▾" if single else " ▸")+title.rstrip()+stale_note(samples,PANELS[name][1])+" "
                put(top,left,tl+bar*(cw-2)+tr,cw,edge)
                put(top,left+2,title,cw-4,edge | c.A_UNDERLINE | (c.A_REVERSE if active else 0))
                put(top+ch-1,left,bl+bar*(cw-2)+br,cw,edge)
                if name in summaries:
                    summary=summaries[name]
                    if len(summary)>cw-6 and name=="resources" and " · " in summary:
                        summary=summary.split(" · ",1)[1]
                    if len(summary)>cw-6:
                        summary=summary[:max(1,cw-7)]+"…"
                    put(top+ch-1,left+2," "+summary+" ",cw-4,colors[2]|c.A_BOLD|c.A_REVERSE)
                count = f" {pos+1}–{pos+capacity}/{len(lines)} "
                if len(lines)>capacity and len(count)<=cw-4 and (name not in summaries or cw>len(summaries[name])+22):
                    put(top+ch-1,left+max(1,cw-2-len(count)),count,cw-2,edge)
                for j in range(capacity):
                    y = top+1+j
                    put(y,left,side,1,edge)
                    put(y,left+cw-1,side,1,edge)
                    if pos+j<len(lines):
                        key,text = lines[pos+j]
                        if name=="resources" and key.startswith("@"):
                            attr={"@CPU":colors[0],"@RAM":colors[1],"@GPU":colors[3]}.get(key,0)
                            put(y,left+2,text,cw-4,attr|c.A_BOLD if key!="@data" else 0)
                            if hasattr(text,"link"):
                                start,length,pid=text.link
                                x=left+2+start
                                process_targets[y]=(x,x+length,pid)
                                put(y,x,text[start:start+length],length,(colors[2]|c.A_REVERSE if str(pid) in pinned_ids else colors[1])|c.A_UNDERLINE)
                        elif name=="apps":
                            attr=colors[1]|c.A_UNDERLINE if pos+j in app_targets else 0
                            if single and app_cursor and app_targets.get(pos+j)==app_cursor:
                                attr|=c.A_REVERSE
                            put(y,left+2,text,cw-4,attr)
                            if key:
                                key=fit(key,cw-4)
                                put(y,left+cw-2-len(key),key,len(key),colors[0]|c.A_BOLD if key=="Front" else 0)
                        elif name=="network" and not single and not verbose:
                            attr=colors[i] | c.A_BOLD if key.startswith("── ") or key=="primary" else c.A_UNDERLINE if key=="header" else 0
                            put(y,left+2,key if key.startswith("── ") else text,cw-4,attr)
                        elif (single or name=="docker") and key.startswith("── "):
                            put(y,left+2,key,cw-4,colors[i] | c.A_BOLD)
                        elif name=="docker" or single and (name in ("access","network","storage") or key in ("header","row","more")):
                            attr = colors[i] | c.A_BOLD | c.A_UNDERLINE if key=="header" else 0
                            if key=="alert":
                                attr=colors[2]|c.A_BOLD
                            put(y,left+2,text,cw-4,attr)
                            if hasattr(text,"link"):
                                start,length,target=text.link
                                x=left+2+start
                                if isinstance(target,tuple) and target[0]=="container":
                                    docker_targets[y]=(x,x+length,target[1])
                                else:
                                    program_targets[y]=(x,x+length,target)
                                match=pinned and services.program_root(getattr(target,"path",""))==pinned
                                put(y,x,text[start:start+length],length,(colors[2]|c.A_REVERSE if match else colors[1])|c.A_BOLD|c.A_UNDERLINE)
                        elif single:
                            put(y,left+2,key,keywidth,colors[i])
                            put(y,left+keywidth+3,text,room,c.A_BOLD if "█" in text else 0)
                        else:
                            warning = issue_status(text)
                            warning |= key in ("Alerts","Last nonzero") and text.isdigit() and text!="0"
                            attr = c.A_BOLD if j==0 or "█" in text or "░" in text else 0
                            if text=="Front":
                                attr=colors[0] | c.A_BOLD | c.A_REVERSE
                            elif warning:
                                attr = colors[2] | c.A_BOLD | c.A_REVERSE
                            elif "Sampling" in text:
                                attr = c.A_DIM
                            elif "░" in text or "█" in text:
                                attr |= colors[i]
                            link = i==6 and pos+j in app_targets
                            if link:
                                put(y,left+1,"›",1,colors[1]|c.A_BOLD)
                            put(y,left+2,key,cw-4,c.A_UNDERLINE if link else 0)
                            text=fit(text,cw-4)
                            put(y,left+cw-2-len(text),text,len(text),attr)
            if not areas:
                put(1,0,"Enlarge terminal or press Enter for details",w-1)
            actions = [("Q Quit","Q"),("L Logs","L"),("/ Find","/"),("I Inspect","I"),("H Tree","H"),("V View","V"),("R Refresh","R"),("P Resume" if paused else "P Pause","P"),
                       ("Z Back" if zoom else "Z Zoom","Z"),("M Monitor","M")]+([] if getattr(args,"home",False) else [("D Report","D")])+[(CONNECTIONS_KEY+" Connections",CONNECTIONS_KEY),("? Help","?")]   # B32: inside Home, D is the Dashboard
            if home:   # B39: this view's keys in Home's grammar (core/keys.py), its own keys after them
                actions = [(label,key) for label,key in HOME_ACTIONS(paused,zoom)]
            if main_page:
                actions=[]
            if confirming:
                actions = [("Y Close all incl. shell + Claude","y"),("N Cancel","n")]
            svc_line=svc.footer() if svc and zoom and list(PANELS)[focus]=="access" else ""
            if svc and svc.confirm is not None:
                svc_line=svc.footer()   # a ⚠ shows wherever the view went meanwhile
            if svc_line:
                actions=[]
                put(h-1,0,fit(svc_line,w-1).ljust(w-1),w-1,c.A_REVERSE|(colors[2] if svc.confirm is not None else c.A_BOLD))
            x=0
            for label,action in actions:
                if compact and not confirming:
                    label = label.split()[0] if w<46 else label.replace("Refresh","Run").replace("Monitor","Raw").replace("Report","Rpt")
                text=" "+label+" "
                if x+len(text)>=w:
                    break
                put(h-1,x,text,len(text),c.A_REVERSE | (colors[2] if action=="Q" else c.A_BOLD))
                buttons.append((x,x+len(text),action))
                x+=len(text)+1
            if help_open:
                width=min(w-2,52)
                tips=help_lines(h,width,home)
                for j,line in enumerate(tips):
                    put(max(0,(h-len(tips))//2)+j,max(0,(w-width)//2),("  "+line).ljust(width),width,c.A_REVERSE)
            screen.refresh()
            try:
                key = read_key(screen)
            except c.error:
                continue
            notice = ""
            if svc and svc.confirm is not None:   # the ⚠ takes the next key, whatever it is: y acts, any other cancels
                if not isinstance(key,tuple) or key[1]==0:
                    svc.key(key if not isinstance(key,tuple) else "",svc_rows)
                continue
            if buttons and isinstance(key,tuple) and key[1]==0 and key[3]==h-1:
                key=next((action for a,b,action in buttons if a<=key[2]<b),None)
            if confirming:
                if key in ("y","Y"):
                    if main_page:
                        notice=open_view(screen,args,"Q")
                    else:
                        m.optional("tmux","-L","lucytop","kill-session","-t","lucytop")
                confirming=False
                continue
            if key in ("q",c.KEY_BACKSPACE,"\x7f","\b",c.KEY_LEFT) and zoom:
                key="\x1b"
            if home and (key=="Q" or key in ("q","\x1b") and not zoom):   # B39/B40: back to the grid; Q asks there to quit (⚠)
                if help_open and key!="Q":
                    help_open=False
                    continue
                quit_asked = key=="Q"
                break
            if home and (key==c.KEY_F1 or help_open):   # B39: F1 is the one help key
                help_open=not help_open and key==c.KEY_F1
                continue
            if home and key=="?":   # B39: ? asks Lucy about the panel in focus, typed into her input without Enter
                notice=ask_lucy(f"about the {PANELS[list(PANELS)[focus]][0]} panel: ")
                continue
            if home and key in ("p","P"):   # B39: Space holds (one meaning); p pins on Home, never pauses here
                notice="Space holds the readings here; F12 pauses LucyTop's background AI work"
                continue
            if key=="q" and (main_page or args.dashboard_pane):
                if help_open:
                    help_open=False
                else:
                    notice="Q quits LucyTop"
                continue
            if key in ("Q","q"):
                if main_page or (args.dashboard_pane and key=="Q"):
                    confirming=True
                    help_open=False
                    continue
                break
            if key=="?" or help_open:
                help_open=False if help_open else True
                continue
            if pinned and (key=="U" or isinstance(key,tuple) and key[1]==0 and key[3]==0 and 0<=key[2]<9):
                pinned=None
                continue
            chosen=None
            if isinstance(key,tuple) and key[1]==0 and key[3] in docker_targets:
                start,end,cid=docker_targets[key[3]]
                if start<=key[2]<end:
                    chosen=cid
            if chosen=="toggle" or (focus==2 and key=="e" and not container_id):
                focus=2
                show_exited=not show_exited
                offsets[2]=0
                continue
            if zoom and focus==2 and key in ("n","b"):
                choices=lucy_docker.records(samples.rows(m.docker))
                choices.sort(key=lambda r:r["state"]=="exited")
                ids=[r["id"] for r in choices if show_exited or r["state"]!="exited"]
                if ids:
                    pos=ids.index(container_id) if container_id in ids else (-1 if key=="n" else 0)
                    chosen=ids[(pos+(1 if key=="n" else -1))%len(ids)]
            if chosen:
                if main_page:
                    record=next((r for r in lucy_docker.records(samples.rows(m.docker)) if r["id"]==chosen),{})
                    lazy_terminal.publish("Docker",container=chosen,name=record.get("name"),context=dict(samples.rows(m.docker)).get("Context"))
                if not zoom:
                    offsets=rezoom(True)
                focus,zoom,container_id=2,True,chosen
                offsets[2]=0
                top_task=top_sample=None
                continue
            if zoom and focus==2 and container_id and key=="\x1b":
                container_id=top_task=top_sample=None
                offsets[2]=0
                continue
            if not zoom or focus!=2:
                container_id=top_task=top_sample=None
            direct=None
            workload=None
            program=None
            if isinstance(key,tuple) and key[1]==0 and key[3] in process_targets:
                start,end,pid=process_targets[key[3]]
                if start<=key[2]<end:
                    direct="pid:"+pid
                    focus=0
                    key="I"
            if isinstance(key,tuple) and key[1]==0 and key[3] in program_targets:
                start,end,target=program_targets[key[3]]
                if start<=key[2]<end:
                    program=target
                    key="I"
            action=None
            if focus==6 and zoom and key in ("[","]","o") and app_targets:
                choices=list(dict.fromkeys(app_targets.values()))
                if key=="o":
                    action=app_cursor if app_cursor in choices else choices[0]
                else:
                    cursor=choices.index(app_cursor) if app_cursor in choices else (-1 if key=="]" else 0)
                    app_cursor=choices[(cursor+(1 if key=="]" else -1))%len(choices)]
                    offsets[6]=next(j for j,t in app_targets.items() if t==app_cursor)
                    continue
            if isinstance(key,tuple) and key[1]==0 and 6 in areas:
                x,y=key[2:]
                left,top,width,height=areas[6]
                if left<=x<left+width and top<y<top+height-1:
                    action=app_targets.get(offsets[6]+y-top-1)
            if action:
                focus=6
                app_cursor=action
                kind,value=action
                if kind=="workload":
                    workload=(value,samples.values[m.applications])
                else:
                    direct="pid:"+value if kind=="pid" else value
                key="I"
            if key in ("V","v","\x16"):
                verbose=not verbose
                offsets=[0]*7
                if main_page and key!="\x16":
                    dest="Home" if rail else "Rail"
                    pane=m.optional("tmux","-L",lucy_config.tmux_socket(),"show-options","-qv","-t","main","@lucy_"+dest)
                    if pane.startswith("%"):
                        m.optional("tmux","-L",lucy_config.tmux_socket(),"send-keys","-t",pane,"C-v")
                continue
            if zoom and list(PANELS)[focus]=="access" and svc and key in ("n","b"):
                chosen_svc=svc.move(svc_rows,1 if key=="n" else -1)
                if chosen_svc:   # scroll to its row (the job tables come after Activity; drawn with ▶ next tick)
                    at=next((n for n,(k,t) in enumerate(lines) if k=="row" and re.search(r"(^|\s)"+re.escape(chosen_svc.label)+r"(\s|$)",str(t))),None)
                    if at is not None:
                        offsets[focus]=max(0,at-2)
                continue
            if zoom and list(PANELS)[focus]=="access" and svc and not isinstance(key,tuple) and svc.key(key,svc_rows):
                continue
            if zoom and list(PANELS)[focus]=="access" and key in ("a","s","u","x","l"):
                target={"a":"ACTIVITY","s":"SYSTEM DAEMONS","l":"SYSTEM DAEMONS | LOADED","u":"USER JOBS","x":"LAST NONZERO"}[key]
                offsets[focus]=next((n for n in sections.get(focus,[]) if lines[n][0].startswith("── "+target) or (key=="l" and "LOADED, NO PID" in lines[n][0])),0)
                continue
            if zoom and key in ("[","]") and sections.get(focus):
                marks=sections[focus]
                end=max(0,len(lines)-capacity)
                points=sorted(set(min(n,end) for n in marks))
                if key=="]":
                    offsets[focus]=next((n for n in points if n>offsets[focus]),points[0])
                else:
                    offsets[focus]=next((n for n in reversed(points) if n<offsets[focus]),points[-1])
                continue
            if key in ("I","i","/","H","h"):
                import lucytop.ui.explorer as lucy_explorer
                query={0:"pid:",1:"app:",2:"port:",3:"service:",4:"port:",5:"dep:",6:"app:"}[focus]
                if direct and direct.startswith("pid:"):
                    query,direct=direct,None
                if main_page:
                    mark_busy(True,"Process tree" if key in ("H","h") else "Inspector")
                try:
                    result=lucy_explorer.explore(screen,read_key,"tree:" if key in ("H","h") else "" if key=="/" else "app:"+direct if direct else query,key=="/",program=program,workload=workload,allow_pin=not rail)
                finally:
                    if main_page:
                        mark_busy(False)
                if isinstance(result,tuple) and result[0]=="pin":
                    pinned=result[1]
                    if zoom:
                        offsets=rezoom(False)
                    zoom=False
                if result=="quit":
                    if not (main_page or args.dashboard_pane):
                        quit_asked=home   # B40: Q in the Inspector inside Home: back to the grid, which asks
                        break
                    confirming=True
                screen.clear()
                continue
            if main_page and key in ("1","2","3","4","5","6","7"):
                lazy_terminal.publish(TITLES[ORDER[int(key)-1]])
            if isinstance(key,tuple):
                _,button,x,y = key
                for i,(a,b,width,height) in areas.items():
                    if a<=x<a+width and b<=y<b+height:
                        focus=i
                        if button==0 and y==b:
                            if main_page:
                                lazy_terminal.publish(TITLES[i])
                            offsets=rezoom(not zoom)
                            zoom=not zoom
                        elif button in (64,65):
                            offsets[i]+=lucy_scroll.rows(key,3)   # B8: accelerated burst
                        break
            elif lucy_keys.lookup("common",key)=="window":   # B9: w pops this zoom (or the whole dashboard) out
                target=("panel:"+list(PANELS)[focus]) if zoom else "classic"
                def _pop(target=target):
                    nonlocal notice
                    try:
                        import lucytop.ui.popout as lucy_popout
                        notice=lucy_popout.open_view(target,PANELS[list(PANELS)[focus]][0] if zoom else "the classic dashboard")
                    except Exception as exc:
                        notice=f"no pop-out: {exc}"
                import threading
                threading.Thread(target=_pop,name="lucytop-popout",daemon=True).start()
            elif key==CONNECTIONS_KEY and open_view:
                mark_busy(main_page,"Connections")
                try:
                    notice=open_view(screen,args,"connections") or ""
                finally:
                    mark_busy(False)
            elif key in ("L","m","M","d","D","T","C","B") and open_view and (key!="B" or main_page):
                busy=main_page and key.upper() in ("L","M","D")
                if busy:
                    mark_busy(True,{"L":"Logs","M":"Monitor","D":"Report"}[key.upper()])
                try:
                    result=open_view(screen,args,key.upper())
                finally:
                    if busy:
                        mark_busy(False)
                if result=="quit":
                    quit_asked=home
                    break
                confirming = result=="confirm"
                notice="" if confirming else result or ""
                screen.timeout(200)
                os.write(1,b"\x1b[?1000h\x1b[?1006h")
                screen.clear()
            elif key in ("p","P"," "):
                paused=not paused
            elif key=="\x1b":
                if zoom:
                    offsets=rezoom(False)
                else:
                    offsets[focus]=0
                zoom=False
            elif key in ("1","2","3","4","5","6","7"):
                target=ORDER[int(key)-1]
                if target in visible:
                    focus=target
                elif open_view:
                    notice=open_view(screen,args,key) or ""
            elif key=="\t":
                focus=visible[(visible.index(focus)+1)%len(visible)]
            elif key in ("\n","\r","z","Z"):
                offsets=rezoom(not zoom)
                zoom=not zoom
            elif key=="S":
                reveal=not reveal
            elif key in ("r","R"):
                paused=False
                samples.due.clear()
            elif key in ("g",c.KEY_HOME):
                offsets[focus]=0
            elif key in ("G",c.KEY_END):
                offsets[focus]=10**6
            elif key in (c.KEY_UP,"k",c.KEY_DOWN,"j",c.KEY_NPAGE,c.KEY_PPAGE):
                step = max(1,areas.get(focus,(0,0,0,3))[3]-2) if key in (c.KEY_NPAGE,c.KEY_PPAGE) else 1
                offsets[focus]+= -step if key in (c.KEY_UP,"k",c.KEY_PPAGE) else step
    finally:
        os.write(1,b"\x1b[?1006l\x1b[?1000l")
        samples.pool.shutdown(wait=False,cancel_futures=True)
        if svc:
            svc.close()
    return "quit" if quit_asked else None
