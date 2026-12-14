"""Read-only storage measurements for Panel 2."""
import json
import os
import plistlib
import re
import subprocess
import time
from pathlib import Path
from xml.parsers.expat import ExpatError
from lucytop.core.text import same_units, size_text
from lucytop.ui.services import render_tables


def counters(raw):
    found={}
    for block in re.split(r"(?m)^\+-o ",raw):
        name=re.search(r'"BSD Name" = "(disk\d+)"',block)
        stats=re.search(r'"Statistics" = \{([^\n]+)\}',block)
        ident=re.search(r'id (0x[\da-fA-F]+)',block)
        if not name or not stats:
            continue
        values={k:int(v) for k,v in re.findall(r'"([^"]+)"\s*=\s*(\d+)',stats[1])}
        keys=[f"{metric} ({op})" for metric in ("Bytes","Operations","Errors") for op in ("Read","Write")]
        if all(k in values for k in keys):
            found[name[1],ident[1] if ident else ""]=tuple(values[k] for k in keys)
    return found


def activity():
    from lucytop.jobs.metrics import optional
    def sample():
        return counters(optional("ioreg","-r","-c","IOBlockStorageDriver","-l","-d","2"))
    before=sample()
    start=time.monotonic()
    time.sleep(.5)
    after=sample()
    seconds=max(.001,time.monotonic()-start)
    rows=[]
    for key in sorted(before.keys() & after.keys()):
        delta=[(b-a)/seconds for a,b in zip(before[key],after[key])]
        if min(delta)<0:
            continue
        rows.append(("I/O "+key[0]," · ".join([f"{delta[0]/2**20:.2f}",f"{delta[1]/2**20:.2f}",
                     f"{delta[2]+delta[3]:.0f}",str(sum(after[key][4:]))])))
    return rows or [("Disk I/O","Unavailable")]


def health():
    from lucytop.jobs.metrics import optional
    rows=[]
    for target in ["/System/Volumes/Data","/"]+[str(p) for p in Path("/Volumes").glob("*") if os.path.ismount(p) and not p.is_symlink()]:
        raw=optional("diskutil","info","-plist",target)
        if not raw:
            continue
        try:
            info=plistlib.loads(raw.encode())
        except (ValueError,ExpatError,plistlib.InvalidFileException):
            continue
        flags=[]
        if info.get("ReadOnlyVolume") is not None:
            flags.append("Read only" if info["ReadOnlyVolume"] else "Writable")
        if info.get("FileVault") is not None:
            flags.append("FileVault on" if info["FileVault"] else "FileVault off")
        rows.append(("Volume "+target," · ".join([info.get("FilesystemType") or "—",
                     ", ".join(flags) or "—",info.get("SMARTStatus") or "Unavailable"])))
    return rows or [("SMART","Unavailable")]


def bundle_sizes():
    paths=[]
    for root in (Path("/Applications"),Path.home()/"Applications","/System/Applications"):
        paths.extend(str(p) for p in Path(root).glob("*.app") if not p.is_symlink())
    if not paths:
        return [("App sizes","Unavailable")]
    try:
        proc=subprocess.run(["du","-sk",*paths],text=True,errors="replace",capture_output=True,timeout=25)
    except subprocess.TimeoutExpired as exc:
        output=exc.stdout or b""
        raw=output.decode(errors="replace") if isinstance(output,bytes) else output
        partial=True
    else:
        raw=proc.stdout
        partial=bool(proc.returncode)
    sizes=[]
    for line in raw.splitlines():
        size,sep,path=line.partition("\t")
        if sep and size.isdigit():
            sizes.append((int(size),path))
    rows=[("Bundle "+path,f"{size/1024:.1f}") for size,path in sorted(sizes,reverse=True)]
    if partial:
        rows.append(("App sizes","Partial scan"))
    return rows or [("App sizes","Unavailable")]


def docker_usage():
    from lucytop.jobs.metrics import command
    try:
        raw=command("docker","system","df","--format","{{json .}}",timeout=12)
        rows=[]
        for line in raw.splitlines():
            d=json.loads(line)
            rows.append(("Docker "+d["Type"]," · ".join(str(d.get(k,"—")) for k in ("Size","Reclaimable","Active","TotalCount"))))
        return rows or [("Docker storage","No data")]
    except (OSError,RuntimeError,ValueError,KeyError,subprocess.TimeoutExpired) as exc:
        return [("Docker storage","Access denied" if "denied" in str(exc).lower() else "Unavailable")]


def groups(rows):
    volumes=[]
    io=[]
    apps=[]
    docker=[]
    status=[]
    for key,value in rows:
        if key=="Data" or key.startswith("/"):
            parts=value.split(" · ")
            if len(parts)==3:
                volumes.append((key,*[part.split()[0] for part in parts]))
        elif key.startswith("I/O "):
            io.append((key[4:],*value.split(" · ")))
        elif key.startswith("Volume "):
            status.append((key[7:],*value.split(" · ")))
        elif key.startswith("Bundle "):
            apps.append((Path(key[7:]).stem,value,key[7:]))
        elif key.startswith("Docker ") and key!="Docker storage":
            docker.append((key[7:],*value.split(" · ")))
    return volumes,io,status,apps,docker


def summary(rows,verbose=False):
    data=dict(rows)
    volumes,io,status,apps,docker=groups(rows)
    result=[]
    if "Data" in data:
        used,free,size=next(v[1:] for v in volumes if v[0]=="Data")
        result.extend([("Data used",data["Disk used"]),("Free",free+" GiB"),("Data / size",used+" / "+size+" GiB")])
    else:
        result.append(("Capacity",data.get("storage","Unavailable")))
    if io:
        read,write=[sum(float(row[i]) for row in io) for i in (1,2)]
        result.extend([("Read",f"{read:.2f} MiB/s"),("Write",f"{write:.2f} MiB/s"),
                       ("I/O errors",str(sum(int(row[4]) for row in io)))])
    else:
        result.append(("Disk I/O",data.get("Disk I/O","Sampling…")))
    result.append(("Data SMART",next((v[-1] for v in status if v[0]=="/System/Volumes/Data"),data.get("SMART","Unavailable"))))
    result.append(("Docker images",same_units(next((r[1] for r in docker if r[0]=="Images"),data.get("Docker storage","—")))))
    if apps:
        try:
            largest=size_text(float(apps[0][1])*2**20)   # one unit style (B34)
        except ValueError:
            largest=apps[0][1]+" MiB"
        result.append(("Largest seen" if "App sizes" in data else "Largest app",apps[0][0]+"  "+largest))
    else:
        result.append(("App sizes",data.get("App sizes",data.get("bundle_sizes","Sampling…"))))
    result.append(("External mounts",str(sum(k=="External mount" for k,v in rows)) if "Device" in data else "—"))
    if verbose:
        result.extend((k,v) for k,v in rows if k in ("Device","Mount","Files","External mount"))
    return result


def display(rows,width):
    data=dict(rows)
    volumes,io,status,apps,docker=groups(rows)
    sections=[
        ("Capacity | GiB",("Volume","Used","Free","Size"),volumes),
        ("Data filesystem",("Field","Value"),[(k,v) for k,v in rows if k in ("Mount","Device","Files","Available")]),
        ("Disk activity | MiB/s",("Disk","Read","Write","IOPS","Errors"),io),
        ("Volume status",("Mount","Format","Access","SMART"),status or [("Data","—","—",data.get("SMART","Pending"))]),
        ("Docker engine",("Type","Size","Reclaimable","Active","Total"),docker or [(data.get("Docker storage","Pending"),"—","—","—","—")]),
        ("Measurement notes",("Scope","Description"),[
            ("APFS","Volumes can share free space. Do not add their capacities."),
            ("Errors","Cumulative driver errors, separate from SMART health."),
            ("Apps","Allocated bundle space only. User data and caches excluded."),
            ("Docker","Engine accounting can overlap local storage. No sizes are added together.")]),
        ("Availability",("Source","Status"),[(k,str(v)) for k,v in rows if k in ("Disk I/O","App sizes","SMART","Docker storage","activity","health","bundle_sizes","docker_usage","storage","volumes")]),
        ("App bundles | MiB",("Application","MiB","Location"),apps)]
    return render_tables(sections[:5]+[sections[7],sections[6],sections[5]],width)
