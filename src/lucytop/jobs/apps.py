"""Panel 7 only. Attribute each visible workload PID to one family."""
import os
import re
from collections import defaultdict
import lucytop.core.config as lucy_config
from lucytop.core.text import wrap




class Inventory(list):
    """Preserve the flat snapshot for reports alongside Panel 7's process facts."""


def python(name):
    return bool(re.fullmatch(r"pythonw?(?:\s*\d+(?:\.\d+)*)?",name,re.I))


def collect(apps,rows,read,argv,task):
    snapshot=Inventory(rows)
    snapshot.apps=apps
    procs={}
    raw=read("ps","-axww","-o","pid=,ppid=,%cpu=,rss=,tty=,state=,comm=")
    for line in raw.splitlines():
        values=line.split(None,6)
        if len(values)!=7:
            continue
        pid,parent,cpu,rss,tty,status,path=values
        try:
            if not pid.isdigit():
                continue
            procs[pid]=dict(parent=parent,cpu=float(cpu),rss=int(rss),tty=tty,path=path,status=status)
        except ValueError:
            continue
    snapshot.partial=not procs or not apps or any(a["state"]=="Running*" for a in apps)
    roots={}
    bundles={}
    for app in apps:
        pid=str(app["pid"])
        p=procs.setdefault(pid,dict(parent="",tty="?",path=app.get("exe","")))
        p.update(name=app["name"],state=app["state"])
        if not python(app["name"]) and not python(os.path.basename(p["path"])):
            identity=app.get("path") or app.get("id") or pid
            roots[pid]=(identity,app["name"])
            if app.get("path"):
                bundles[app["path"]]=roots[pid]
    panes={}
    for server in (["tmux"],["tmux","-L",lucy_config.tmux_socket()]):
        for line in read(*server,"list-panes","-a","-F","#{pane_pid} #{session_name}:#{window_index}.#{pane_index}").splitlines():
            pid,_,title=line.partition(" ")
            if pid.isdigit() and title:
                panes[pid]=title
    selected={}
    for pid,p in procs.items():
        name=os.path.basename(p["path"]) or p.get("name",pid)
        ispy=python(name) or python(p.get("name",""))
        p["process"]=name
        cur=pid
        seen=set()
        owner=None
        while cur in procs and cur not in seen:
            seen.add(cur)
            if cur in panes:
                owner=("pane:"+panes[cur],"tmux "+panes[cur])
                p["basis"]="tmux pane"
                break
            if cur in roots:
                owner=roots[cur]
                p["basis"]="main app" if cur==pid else "ancestor "+cur
                break
            cur=procs[cur]["parent"]
        if not owner and ".app/" in p["path"]:
            owner=bundles.get(p["path"].split(".app/")[0]+".app")
            p["basis"]="bundle"
        if not owner and not ispy:
            continue
        if ispy:
            args=argv(pid)
            p["task"]=task(args)
            p["chatgpt_bundle"]=any("/ChatGPT.app/Contents/" in arg for arg in args[:2])
        p["owner"]=owner
        selected[pid]=p
    ids=list(selected)
    for start in range(0,len(ids),180):
        current=""
        for line in read("lsof","-nP","-a","-p",",".join(ids[start:start+180]),"-d","cwd","-Fpn").splitlines():
            if line.startswith("p"):
                current=line[1:]
            elif current in selected and line.startswith("n/") and line[1:].isprintable():
                selected[current]["cwd"]=line[1:]
    for pid,p in selected.items():
        folder=p.get("cwd","")
        if not p["owner"]:
            p["owner"]=("unknown","Unclassified Python")
            p["basis"]="owner unknown"
        context=[p.get("task") or p["process"]]
        if folder and folder!="/":
            context.append(os.path.basename(folder))
        if p["tty"] not in ("?","??","-"):
            context.append(p["tty"])
        p["label"]="  ".join(dict.fromkeys(context))
    snapshot.procs=selected
    return snapshot


def display(snapshot,width):
    """List open applications. Keep process evidence on the next screen."""
    lines,targets=[],{}
    def add(label,state,target):
        room=max(1,width-len(state)-2)
        for i,part in enumerate(wrap(label,room)):
            if target:
                targets[len(lines)]=target
            lines.append((state if i==0 else "",part))
    if not hasattr(snapshot,"apps"):
        add("Reading applications…" if not snapshot else snapshot[0][1],"",None)
        return lines,targets
    from lucytop.ui.explorer import process_state
    groups=defaultdict(list)
    for app in snapshot.apps:
        if not (python(app["name"]) or python(os.path.basename(app.get("exe","")))):
            groups[app["name"]].append(app)
    entries=[]
    workloads=defaultdict(list)
    try:   # LucyTop's own helpers (ui.apps.hide_own, by script name) are not your running apps (B38)
        own={str(t).casefold() for t in lucy_config.get("ui.apps.hide_own")}
    except Exception:
        own=set()
    for pid,proc in snapshot.procs.items():
        if "task" not in proc or str(proc["task"]).casefold() in own:
            continue
        task=proc["task"]
        owner=proc["owner"][1] if proc["owner"][0]!="unknown" else ""
        folder=os.path.basename(proc.get("cwd",""))
        bridge="bridge" in task.casefold()
        if task.casefold() in ("lucytop.py","lucytop"):
            label="Python LucyTop"
        elif (owner.casefold()=="chatgpt" and (bridge or not task or task=="inline code")) or (
                bridge and (proc.get("chatgpt_bundle") or "chatgpt" in task.casefold())):
            label="ChatGPT"
        else:
            label="Python "+(task or owner or folder or "PID "+pid)
        workloads[label].append((pid,proc.get("state") or process_state(proc.get("status",""))))
    for name in sorted(set(groups)|set(workloads)):
        apps=groups[name]
        members=workloads[name]
        states=[a["state"] for a in apps] or [state for _,state in members]
        state="Front" if "Front" in states else states[0] if len(set(states))==1 else "Mixed"
        if members and (apps or len(members)>1):
            ids=tuple(sorted({pid for pid,_ in members}|{str(a["pid"]) for a in apps},key=int))
            target=("workload",(name,ids))
        elif members:
            target=("pid",members[0][0])
        else:
            target=("app",name)
        entries.append((name,state,target))
    for entry in sorted(entries,key=lambda e:(e[1]!="Front",e[0].casefold())):
        add(*entry)
    if not lines:
        add("No visible applications","",None)
    return lines,targets
