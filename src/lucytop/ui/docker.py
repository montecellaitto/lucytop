"""Read-only Docker relationships. Keep engine PIDs separate from macOS PIDs."""
import json
import re
import subprocess
from collections import Counter
from lucytop.ui.services import render_tables, LinkedLine
from lucytop.core.text import wrap

ERRORS=(OSError,RuntimeError,subprocess.TimeoutExpired,ValueError,KeyError,TypeError)
# Only request the fields displayed. Never collect environment variables or health logs.
FIELDS={
    "id":".Id","pid":".State.Pid","restarts":".RestartCount","exit":".State.ExitCode",
    "project":'index .Config.Labels "com.docker.compose.project"',
    "service":'index .Config.Labels "com.docker.compose.service"',
    "bindings":".NetworkSettings.Ports","mounts":".Mounts",
    "mode":".HostConfig.NetworkMode","networks":".NetworkSettings.Networks",
    "policy":".HostConfig.RestartPolicy.Name","started":".State.StartedAt",
    "finished":".State.FinishedAt","executable":".Path","oom":".State.OOMKilled"}
TEMPLATE="\t".join("{{json ("+expr+")}}" for expr in FIELDS.values())


def collect(command):
    rows=[]
    try:
        ctx=command("docker","context","show")
        rows.append(("Context",ctx))
        raw=command("docker","ps","-a","--no-trunc","--format","{{json .}}")
        items=[json.loads(line) for line in raw.splitlines() if line]
    except ERRORS as exc:
        return rows+[("Daemon",str(exc))]
    records={}
    for item in items:
        state=item["State"]
        status=item["Status"]
        health=re.search(r"\((healthy|unhealthy|health: starting)\)",status)
        records[item["ID"]]={"id":item["ID"],"name":item["Names"],"image":item["Image"],
            "state":state,"status":status,"health":health[1].replace("health: ","") if health else "—",
            "ports":item.get("Ports","")}
    ids=list(records)
    for start in range(0,len(ids),100):
        try:
            raw=command("docker","inspect","--type","container","--format",TEMPLATE,*ids[start:start+100])
            for line in raw.splitlines():
                values=[json.loads(x) for x in line.split("\t")]
                if len(values)!=len(FIELDS):
                    raise ValueError("Incomplete container metadata")
                meta=dict(zip(FIELDS,values))
                meta["networks"]={k:[v.get("IPAddress"),v.get("GlobalIPv6Address")] for k,v in (meta["networks"] or {}).items() if v}
                meta["mounts"]=[{k:m.get(k) for k in ("Name","Type","Source","Destination","RW")} for m in meta["mounts"] or []]
                records[meta["id"]].update(meta)
        except ERRORS as exc:
            rows.append(("Inspect error",str(exc)))
    if any(r["state"]=="running" for r in records.values()):
        try:
            stats=command("docker","stats","--no-stream","--no-trunc","--format","{{json .}}",timeout=8)
            for line in stats.splitlines():
                d=json.loads(line)
                if d.get("ID") in records:
                    records[d["ID"]]["stats"]=d
        except ERRORS as exc:
            rows.append(("Stats error",str(exc)))
    rows.append(("Containers",str(len(records))))
    # History sees stable facts, one row per container keyed by name; the full record (stats included) is .records.
    from lucytop.plane.store import Records
    shown=[("Container · "+r["name"],condition(r)+" · "+r["image"]) for r in sorted(records.values(),key=lambda r:r["name"])]
    return Records(rows+shown,list(records.values()))


def condition(r):
    """Health when reported, else the state; an exited container with its exit code (stable, unlike Status)."""
    if r["state"]=="exited":
        return f"exited ({r['exit']})" if "exit" in r else "exited"
    return r["health"] if r["health"]!="—" and r["state"]=="running" else r["state"]


def attention(r):
    return r["health"]=="unhealthy" or r["state"] in ("dead","restarting") or (
        r["state"]=="exited" and (r.get("exit",0)!=0 or bool(re.search(r"Exited \([1-9]",r["status"]))))


def records(rows):
    """Container records: the reading's .records, or the JSON rows a store written before records held them."""
    found=getattr(rows,"records",None)
    items=[r for r in found if isinstance(r,dict) and "id" in r] if isinstance(found,list) else []
    if not items:
        items=[json.loads(v) for k,v in rows if k=="Container"]
    return sorted(items,key=lambda r:(not attention(r),r["state"]!="running",r["name"]))


def bindings(r):
    for target,entries in (r.get("bindings") or {}).items():
        for entry in entries or []:
            yield (r["name"],entry.get("HostIp") or "*",entry["HostPort"],target,r.get("service") or "—")


def port_links(rows,width):
    lines=[]
    for r in records(rows):
        for name,host,port,target,service in bindings(r):
            if not lines:
                lines.append((("── DOCKER PORTS  "+dict(rows).get("Context","")).ljust(width,"─")[:width],""))
                lines.append(("header","Host → container   /   Compose service"[:width]))
            address=f"[{host}]" if ":" in host else host
            for part in wrap(f"{address}:{port} → {name}:{target}   {service}",max(1,width-2)):
                lines.append(("row",LinkedLine("› "+part,2,len(part),("container",r["id"]))))
    return lines


def processes(command,cid):
    if not re.fullmatch("[0-9a-f]{12,64}",cid):
        return [("—","—","—","Invalid container ID")]
    try:
        raw=command("docker","top",cid,"-eo","pid,ppid,user,comm")
        return [tuple(parts) for line in raw.splitlines()[1:] if len(parts:=line.split(None,3))==4]
    except ERRORS as exc:
        return [("—","—","—",str(exc))]


def display(rows,width,expanded=False,selected=None,processes=None,verbose=False,show_exited=False):
    data=dict(rows)
    items=records(rows)
    lines=[]
    def add(text,key="row"):
        lines.extend((key,s) for s in wrap(text,width))
    def heading(text):
        lines.append((("── "+text+" ").ljust(width,"─")[:width],""))
    context=data.get("Context","—")
    if not selected:
        add("Docker "+data.get("Docker CLI","…")+"   Compose "+data.get("Compose CLI","…"))
    if "Containers" not in data:
        error=data.get("Daemon") or data.get("Docker") or data.get("docker","Sampling…")
        add("Context   "+context)
        add("Engine    "+("Access denied" if "denied" in error.lower() else error if error=="Sampling…" else "Unavailable"),"header")
        if expanded or verbose:
            add(error)
        elif error!="Sampling…":
            add("Enter for details")
        return lines
    counts=Counter(r["state"] for r in items)
    alerts=sum(map(attention,items))
    published=[row for r in items for row in bindings(r)]
    projects=Counter(r["project"] for r in items if r.get("project"))
    add(f"{context}   {counts['running']}/{len(items)} running","header")
    if not selected:
        engine=data.get("Engine","…")
        if len(engine)>24:
            engine="Unavailable"
        add(f"Engine {engine}   Images {data.get('Image count','—')}")
    add(f"{alerts} alerts   {counts['paused']} paused")
    if "Inspect error" not in data:
        add(f"{len(projects)} projects   {len(set((x[0],x[2],x[3]) for x in published))} port maps")
    else:
        add("Container details partial")
    if "Stats error" in data:
        add("Resource stats unavailable")
    if not items:
        add("No containers in this context")
    if selected:
        items=[r for r in items if r["id"]==selected]
        if not items:
            add("Container no longer listed. Esc returns.")
            return lines
        r=items[0]
        published=list(bindings(r))
        projects=Counter([r["project"]]) if r.get("project") else Counter()
    if counts["exited"] and not selected:
        failed=sum(attention(r) for r in items if r["state"]=="exited")
        text=("▾" if show_exited else "▸")+f" Exited {counts['exited']}   {failed} failed  [e]"
        for part in wrap(text,width):
            lines.append(("row",LinkedLine(part,0,len(part),("container","toggle"))))
        if not show_exited:
            items=[r for r in items if r["state"]!="exited"]
        else:
            items.sort(key=lambda r:r["state"]=="exited")
    if items:
        heading("CONTAINERS")
    for r in items:
        stats=r.get("stats",{})
        state=r["health"] if r["health"]!="—" else r["state"]
        if r["state"]!="running":
            state=r["state"]+(" "+str(r["exit"]) if r["state"]=="exited" and "exit" in r else "")
        prefix="! " if attention(r) else "› "
        name=r["name"]
        room=max(1,width-len(state)-4)
        parts=wrap(name,room if room>=12 else max(1,width-2))
        for i,part in enumerate(parts):
            text=(prefix if i==0 else "  ")+part
            if i==0 and len(text)+len(state)+2<=width:
                text=text.ljust(width-len(state))+state
                state=""
            lines.append(("alert" if attention(r) else "row",LinkedLine(text,2,len(part),("container",r["id"]))))
        if state:
            add("  "+state)
        if not expanded and not verbose:
            add("  "+r["image"])
            if r.get("project"):
                add("  "+r["project"]+" / "+(r.get("service") or "—"))
        if stats:
            add("  CPU "+stats.get("CPUPerc","—")+"   RAM "+stats.get("MemUsage","—").split(" / ")[0])
        if not expanded and not verbose:
            ports=sorted(set(f"{p}→{target}" for _,_,p,target,_ in bindings(r)))
            if ports:
                add("  "+", ".join(ports))
        if verbose or expanded:
            add("  "+r["image"]+"   "+r["status"])
        if verbose and not expanded and r["ports"]:
            add("  "+r["ports"])
    if not expanded:
        return lines
    groups=[]
    if selected:
        detail=[("Container ID",r["id"]),("Image",r["image"]),("Status",r["status"])]
        for k in ("project","service","executable","mode","policy","restarts","started","finished","oom","ports"):
            if r.get(k) not in (None,"") and not str(r[k]).startswith("0001-"):
                detail.append((k.title(),str(r[k])))
        groups.append(("Container details",("Field","Value"),detail))
        if r["state"]=="running":
            groups.append(("Engine processes | not Mac PIDs",("PID","Parent","User","Command"),processes if processes is not None else [("—","—","—","Sampling…")]))
    groups.extend([
        ("Published ports",("Container","Host IP","Host port","Target","Service"),published),
        ("Compose",("Project","Service","Container","State"),[(r["project"],r.get("service") or "—",r["name"],r["state"]) for r in items if r.get("project")]),
        ("Resources",("Container","CPU","Memory / limit","PIDs","Network I/O","Block I/O"),[(r["name"],*[r["stats"].get(k,"—") for k in ("CPUPerc","MemUsage","PIDs","NetIO","BlockIO")]) for r in items if r.get("stats")]),
        ("Lifecycle",("Container","Engine PID","Restarts","Policy","Health"),[(r["name"],str(r.get("pid") or "—"),str(r.get("restarts","—")),r.get("policy") or "—",r["health"]) for r in items]),
        ("Mounts",("Container","Type","Source / volume","Destination","Mode"),[(r["name"],m["Type"],m["Name"] or m["Source"] or "—",m["Destination"],"RW" if m["RW"] else "RO") for r in items for m in r.get("mounts",[])]),
        ("Network attachments",("Container","Network","Address"),[(r["name"],name,", ".join(filter(None,ips)) or "—") for r in items for name,ips in r.get("networks",{}).items()])])
    if not selected:
        for key in ("Engine","Compose","Images","Volumes","Networks"):
            groups.append(("Docker "+key,("Inventory",),[(v.replace(" · ","   "),) for k,v in rows if k==key]))
    groups.append(("Collection errors",("Source","Reason"),[(k,v) for k,v in rows if k.endswith(" error")]))
    return lines+render_tables(groups,width)
