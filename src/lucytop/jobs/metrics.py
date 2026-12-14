"""Read-only macOS collectors shared by the overview and its detail views."""
import ctypes as ct
import json
from xml.parsers.expat import ExpatError
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor


def command(*args, timeout=5, env=None, merge=False):
    """merge: some tools (java -version) print to stderr; use it when stdout is empty."""
    p = subprocess.run(args, text=True, errors="replace", capture_output=True, timeout=timeout,
                       env=dict(os.environ, LC_ALL="C", **(env or {})))
    if p.returncode:
        raise RuntimeError((p.stderr.strip() or f"{args[0]} exited {p.returncode}").splitlines()[0])
    return (p.stdout.strip() or p.stderr.strip()) if merge else p.stdout.strip()


_compiles = set()   # the Swift helper compiles running now (Popen), each the leader of its own process group


def compile_swift(*args, timeout=90):
    """Run a swiftc command (args) in its own process group, so kill_compiles() can stop it with its swift-frontend
    children when the collector stops. Raises RuntimeError on failure, TimeoutExpired (group killed) on timeout."""
    import threading
    p = subprocess.Popen(args, text=True, errors="replace", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, start_new_session=True, env=dict(os.environ, LC_ALL="C"))
    _compiles.add(p)
    try:
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop_group(p, 1.0)
            raise
    finally:
        _compiles.discard(p)
    if p.returncode:
        raise RuntimeError((err.strip() or f"{args[0]} exited {p.returncode}").splitlines()[0])
    return out.strip()


def _stop_group(p, wait):
    import signal
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except OSError:
            return
        try:
            p.wait(wait)
            os.killpg(p.pid, 0)   # the leader is gone; a child left in the group still gets the KILL
        except subprocess.TimeoutExpired:
            continue
        except OSError:
            return


def kill_compiles(wait=None):
    """Stop every running Swift helper compile and its process group: TERM, then KILL after wait seconds
    (collector.compile_kill_wait). Bounded; never raises."""
    import lucytop.core.config as lucy_config
    wait = float(lucy_config.get("collector.compile_kill_wait")) if wait is None else wait
    for p in list(_compiles):
        try:
            _stop_group(p, wait)
        except Exception:
            pass


def optional(*args, timeout=5, **kwargs):
    try:
        return command(*args, timeout=timeout, **kwargs)
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return ""


def fields(text):
    return {k.strip(): v.strip() for k, sep, v in (s.partition(":") for s in text.splitlines()) if sep}


def hardware():
    hw = fields(optional("system_profiler", "SPHardwareDataType"))
    gpu = fields(optional("system_profiler", "SPDisplaysDataType"))
    osinfo = fields(optional("sw_vers"))
    rows = [("Host", socket.gethostname()), ("Model", hw.get("Model Name")),
            ("Identifier", hw.get("Model Identifier")), ("Part number", hw.get("Model Number")),
            ("Chip", hw.get("Chip")), ("CPU cores", hw.get("Total Number of Cores")),
            ("GPU", gpu.get("Chipset Model")), ("GPU cores", gpu.get("Total Number of Cores")),
            ("Memory", hw.get("Memory")), ("macOS", osinfo.get("ProductVersion")),
            ("Build", osinfo.get("BuildVersion")), ("Kernel", platform.release()),
            ("Architecture", platform.machine()), ("Firmware", hw.get("System Firmware Version")),
            ("OS loader", hw.get("OS Loader Version")), ("Metal", gpu.get("Metal Support")),
            ("Serial", hw.get("Serial Number (system)")), ("Python", platform.python_version())]
    for label, argv in [("tmux", ["tmux","-V"]), ("Docker CLI", ["docker","--version"]),
                        ("Claude Code", ["claude","--version"]), ("Git", ["git","--version"]),
                        ("Zsh", ["/bin/zsh","--version"])]:
        rows.append((label, optional(*argv)))
    return [(k,v or "Unavailable") for k,v in rows]


def network():
    route = fields(optional("route","-n","get","default"))
    raw=command("ifconfig")
    adapters={}
    for block in re.split(r"(?m)^(?=\w+: flags)",raw):
        name=block.partition(":")[0]
        mac=re.search(r"\bether\s+(\S+)",block)
        if mac and "status: inactive" not in block and re.search(r"\binet6?\s+",block):
            adapters[name]=mac[1]
    primary=route.get("interface")
    if primary not in adapters:
        for family in ("inet","inet6"):
            routes=[r.split() for r in optional("netstat","-rn","-f",family).splitlines()]
            defaults=[r for r in routes if len(r)>=4 and r[0]=="default" and "U" in r[2]]
            if defaults and not route.get("interface"):
                route={"interface":defaults[0][3],"gateway":defaults[0][1]}
            candidates=list(dict.fromkeys(r[3] for r in defaults if r[3] in adapters))
            if route.get("interface") in candidates:
                primary=route["interface"]
                break
            if len(candidates)==1:
                primary=candidates[0]
                break
    rows = [("Interface",route.get("interface","Unavailable")),("Gateway",route.get("gateway","Unavailable"))]
    from lucytop.ui.network import hardware_rows
    registry=optional("/usr/sbin/ioreg","-r","-c","IOEthernetController","-l","-d","2")
    ports=optional("/usr/sbin/networksetup","-listallhardwareports")
    if "Hardware Port:" not in ports:
        try:
            configs=json.loads(optional("/usr/sbin/system_profiler","SPNetworkDataType","-json"))
            ports="\n".join("Hardware Port: "+x["_name"]+"\nDevice: "+x["interface"]
                             for x in configs["SPNetworkDataType"] if x.get("interface"))
        except (ValueError,KeyError,TypeError):
            ports=""
    hardware=hardware_rows(registry,ports)
    rows.extend(hardware)
    hw=dict(hardware).get("Hardware "+str(primary))
    rows.append(((primary+" HW MAC") if primary in adapters else "Main HW MAC",hw or "Unavailable"))
    dns = re.findall(r"nameserver\[\d+\]\s*:\s*(\S+)", optional("scutil","--dns"))
    rows.append(("DNS",", ".join(dict.fromkeys(dns)) or "Unavailable"))
    for block in re.split(r"(?m)^(?=\w+: flags)",raw):
        name = block.partition(":")[0]
        addresses = re.findall(r"\binet(6?)\s+(\S+)",block)
        if not addresses or name=="lo0":
            continue
        for version,addr in addresses:
            if not addr.startswith("fe80:"):
                rows.append((name+(" IPv6" if version else " IPv4"),addr))

    return rows


def firewall():
    from lucytop.ui.network import firewall_rows
    def read_pf(*args):
        try:
            return command(*args)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError("PF query timed out") from exc
    return firewall_rows(optional,read_pf)


def interface_details():
    return [("ifconfig",command("/sbin/ifconfig","-a")),
            ("Hardware ports",optional("/usr/sbin/networksetup","-listallhardwareports"))]


def cpu_ticks():
    lib = ct.CDLL(None)
    values = (ct.c_uint * 4)()
    count = ct.c_uint(4)
    host = lib.mach_host_self()
    try:
        if lib.host_statistics(host,3,values,ct.byref(count)) != 0:
            raise RuntimeError("CPU counters unavailable")
        return tuple(values)
    finally:
        lib.mach_port_deallocate(ct.c_uint.in_dll(lib,"mach_task_self_"),host)


def core_ticks():
    """Read Darwin PROCESSOR_CPU_LOAD_INFO and release the Mach allocation."""
    lib=ct.CDLL(None)
    host=lib.mach_host_self()
    task=ct.c_uint.in_dll(lib,"mach_task_self_")
    cores,count=ct.c_uint(),ct.c_uint()
    values=ct.POINTER(ct.c_uint)()
    try:
        if lib.host_processor_info(host,2,ct.byref(cores),ct.byref(values),ct.byref(count)):
            return []
        if count.value!=cores.value*4:
            return []
        return [tuple(values[i:i+4]) for i in range(0,count.value,4)]
    finally:
        if values:
            lib.vm_deallocate(task,ct.cast(values,ct.c_void_p),ct.c_size_t(count.value*ct.sizeof(ct.c_uint)))
        lib.mach_port_deallocate(task,host)


def cpu_usage(before,after):
    delta=[(y-x) % (1<<32) for x,y in zip(before,after)]
    return 100*(1-delta[2]/sum(delta)) if sum(delta) else "Unavailable"


def cpu():
    a=cpu_ticks()
    cores=core_ticks()
    time.sleep(.25)
    rows=[("CPU",cpu_usage(a,cpu_ticks())),
          ("Load 1/5/15","  ".join(f"{n:.2f}" for n in os.getloadavg()))]
    end=core_ticks()
    if not cores or len(cores)!=len(end):
        return rows+[("Cores","Unavailable")]
    return rows+[(f"Core {i}",cpu_usage(x,y)) for i,(x,y) in enumerate(zip(cores,end))]


def memory():
    data = command("vm_stat")
    page = int(re.search(r"page size of (\d+)",data)[1])
    pages = {k:int(v.rstrip("."))*page for k,v in fields(data).items() if v.rstrip(".").isdigit()}
    total = int(optional("sysctl","-n","hw.memsize") or os.sysconf("SC_PHYS_PAGES")*os.sysconf("SC_PAGE_SIZE"))
    used = sum(pages[k] for k in ("Pages active","Pages wired down","Pages occupied by compressor"))
    swap=optional("sysctl","-n","vm.swapusage")
    usage=re.search(r"used\s*=\s*([\d.]+[A-Za-z]+)",swap)
    from lucytop.core.text import same_units, size_text   # one unit style (B34)
    return [("RAM estimate",100*used/total),("Active+wired+zip",f"{size_text(used)} / {size_text(total)}"),
            ("Compressed",size_text(pages['Pages occupied by compressor'])),
            ("Active",size_text(pages['Pages active'])),
            ("Wired",size_text(pages['Pages wired down'])),
            ("Inactive",size_text(pages['Pages inactive'])),
            ("Free RAM",size_text(pages['Pages free'])),
            ("Swap used",same_units(usage[1]) if usage else "Unavailable"),
            ("Swap",same_units(swap) if swap else "Unavailable")]


def gpu():
    """Utilisation (GPU, Renderer, Tiler) and unified memory the GPU holds ("In use system memory", "Alloc system memory")
    from the IOAccelerator class's PerformanceStatistics (no root), plus iogpu.wired_limit_mb (0 = the default; setting
    it needs sudo, so LucyTop only shows it). Each value missing is "Unavailable"."""
    raw = command("ioreg","-r","-c","IOAccelerator","-l")
    rows = []
    for label,key in [("GPU","Device"),("Renderer","Renderer"),("Tiler","Tiler")]:
        m = re.search('"'+key+r' Utilization %"\s*=\s*(\d+)',raw)
        rows.append((label,float(m[1]) if m else "Unavailable"))
    for label,key in [("GPU memory in use","In use system memory"),("GPU memory allocated","Alloc system memory")]:
        m = re.search('"'+key+r'"\s*=\s*(\d+)',raw)
        rows.append((label,f"{int(m[1])/2**30:.2f} GiB" if m else "Unavailable"))
    wired = optional("sysctl","-n","iogpu.wired_limit_mb")
    rows.append(("Wired limit",("default" if int(wired)==0 else f"{int(wired)} MB") if wired.isdigit() else "Unavailable"))
    return rows


def storage():
    rows = []
    for line in command("df","-k","-l").splitlines()[1:]:
        cols = line.split(None,8)
        if len(cols)!=9 or not cols[0].startswith("/dev/"):
            continue
        mount = cols[-1]
        if mount.startswith("/System/") and mount!="/System/Volumes/Data":
            continue
        size,used,free = (int(a)/2**20 for a in cols[1:4])
        name = "Data" if mount=="/System/Volumes/Data" else mount
        if name=="Data":
            rows.insert(0,("Disk used",float(cols[4].rstrip("%"))))
        rows.append((name,f"{used:.1f} used · {free:.1f} free · {size:.1f} GiB total"))
    return rows


def accounts():
    import pwd, grp, stat
    user = pwd.getpwuid(os.getuid())
    rows = [("Current user",f"{user.pw_name} (UID {user.pw_uid})"),("Login shell",user.pw_shell),
            ("Groups",optional("id","-Gn") or "Unavailable")]
    try:
        sessions = command("who").splitlines()
        rows.extend(("Session"," ".join(line.split())) for line in sessions if line.strip())
        rows.append(("Logged in",str(len({s.split()[0] for s in sessions if s.strip()}))))
    except (OSError,RuntimeError,subprocess.TimeoutExpired):
        rows.append(("Logged in","Unavailable"))
    for path in dict.fromkeys([os.getcwd(),os.path.expanduser("~"),os.path.abspath(__file__)]):
        st = os.stat(path)
        rows.append((stat.filemode(st.st_mode),f"{pwd.getpwuid(st.st_uid).pw_name}:{grp.getgrgid(st.st_gid).gr_name}  {path}"))
    return rows


def docker():
    if not shutil.which("docker"):
        return [("Docker","CLI unavailable")]
    from lucytop.ui.docker import collect
    return collect(command)


def inventory():
    cli=optional("docker","--version").partition(",")[0].removeprefix("Docker version ")
    rows = [("Docker CLI",cli or "Unavailable"),
            ("Compose CLI",optional("docker","compose","version","--short") or "Unavailable")]
    for key,args in [("Engine",["version","--format","{{.Server.Version}}"]),
                     ("Images",["image","ls","--format","{{.ID}}  {{.Repository}}:{{.Tag}}  {{.Size}}"]),
                     ("Volumes",["volume","ls","--format","{{.Name}}"]),
                     ("Networks",["network","ls","--format","{{.Name}}  {{.Driver}}"]),
                     ("Compose",["compose","ls","--format","json"])]:
        try:
            raw = command("docker",*args)
            items = [x["Name"]+" · "+x["Status"] for x in json.loads(raw)] if key=="Compose" else raw.splitlines()
            if key=="Images":
                rows.append(("Image count",str(len({line.split()[0] for line in items if line.strip()}))))
            rows.extend((key,item) for item in items or ["None"])
        except (RuntimeError,OSError,subprocess.TimeoutExpired) as exc:
            rows.append((key,str(exc)))
            if key=="Engine":
                break
    return rows


def _tool_data():
    return lucy_config.load("config/data/toolchains.yaml") or {}


def toolchains():
    """Developer tools found on PATH (the list is data/toolchains.yaml), plus a PATH summary row."""
    data = _tool_data()
    timeout = (data.get("toolchains") or {}).get("timeout", 5)
    rows = []
    for tool in data.get("tools") or []:
        name = tool.get("name")
        path = shutil.which(name) if name else None
        if not path:
            continue
        out = optional(path, *[str(a) for a in tool.get("version_args") or []], timeout=timeout, merge=True)
        rows.append((name, f"{out.splitlines()[0].strip() if out else '(no version)'} · {path}"))
    dirs = list(dict.fromkeys(d for d in os.environ.get("PATH", "").split(os.pathsep) if d and os.path.isdir(d)))
    count = 0
    for d in dirs:
        try:
            with os.scandir(d) as it:
                count += sum(1 for e in it if e.is_file() and os.access(e.path, os.X_OK))
        except OSError:
            pass
    rows.append(("PATH", f"{len(dirs)} directories · {count} executables"))
    return rows


def _age(seconds):
    seconds = max(0, int(seconds))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds // size}{unit} ago"
    return f"{seconds}s ago"


def projects():
    """Git work trees holding the working directory of any of the user's processes, newest commit first.
    The whole scan stops at projects.budget_seconds; a last row says how much was left unchecked."""
    data = _tool_data()
    timeout = (data.get("toolchains") or {}).get("timeout", 5)
    limits = data.get("projects") or {}
    deadline = time.monotonic() + limits.get("budget_seconds", 10)
    quiet = {"GIT_OPTIONAL_LOCKS": "0"}   # git status must not take index locks on live repos

    def git(*args):
        left = deadline - time.monotonic()
        return optional("git", *args, timeout=max(0.5, min(timeout, left)), env=quiet) if left > 0 else ""

    cwds = []
    out = optional("lsof", "-a", "-u", str(os.getuid()), "-d", "cwd", "-Fn", timeout=limits.get("lsof_timeout", 10))
    for line in out.splitlines():
        if line.startswith("n/") and line[1:] not in cwds:
            cwds.append(line[1:])
    skipped = 0
    roots = {}
    for i, cwd in enumerate(cwds[:limits.get("max_dirs", 150)]):
        if time.monotonic() >= deadline:
            skipped += len(cwds[:limits.get("max_dirs", 150)]) - i
            break
        top = git("-C", cwd, "rev-parse", "--show-toplevel")
        if top:
            roots[top] = None
    home = os.path.expanduser("~")
    found = []
    for i, top in enumerate(roots):
        if time.monotonic() >= deadline:
            skipped += len(roots) - i
            break
        branch = git("-C", top, "rev-parse", "--abbrev-ref", "HEAD") or "(no branch)"
        changed = len(git("-C", top, "status", "--porcelain").splitlines())
        stamp = git("-C", top, "log", "-1", "--format=%ct")
        when = int(stamp) if stamp.isdigit() else 0
        shown = "~" + top[len(home):] if top == home or top.startswith(home + os.sep) else top
        found.append((when, shown, f"{branch} · {changed} changed · last commit {_age(time.time() - when) if when else 'none'}"))
    found.sort(key=lambda r: -r[0])
    rows = [(path, text) for _, path, text in found[:limits.get("max", 12)]]
    if skipped:
        rows.append(("…", f"scan stopped after {limits.get('budget_seconds', 10)}s · {skipped} dirs not checked"))
    return rows


JOBS = {}


def exit_log():
    from lucytop.ui.services import exit_events
    return exit_events(command)


class Samples:
    def __init__(self,jobs=None):
        self.jobs = dict(JOBS) if jobs is None else {job:JOBS[job] for job in jobs}
        self.exit_seen = {}
        if system_jobs in self.jobs and workloads in self.jobs:
            self.jobs[exit_log] = 300
        self.pool = ThreadPoolExecutor(max_workers=7)
        self.values, self.pending, self.due = {}, {}, {}

    def tick(self):
        now = time.monotonic()
        for job,period in self.jobs.items():
            task = self.pending.get(job)
            if task and task.done():
                try:
                    self.values[job] = task.result() or [(job.__name__,"No visible entries")]
                except Exception as exc:
                    self.values[job] = [(job.__name__,str(exc))]
                del self.pending[job]
                self.due[job] = now+period
                if job is workloads and "Nonzero exits" in dict(self.values[job]):
                    from lucytop.ui.services import track_exits
                    seen = track_exits(self.values[job],self.exit_seen,time.strftime("%m-%d %H:%M:%S"))
                    if seen.keys() != self.exit_seen.keys():
                        self.values.pop(exit_log,None)
                        self.due[exit_log] = 0
                    self.exit_seen = seen
            if job is exit_log and not self.exit_seen:
                continue
            if job not in self.pending and now>=self.due.get(job,0):
                self.pending[job] = self.pool.submit(job)

    def rows(self,*jobs):
        import lucytop.plane.store as lucy_store
        return lucy_store.joined([self.values.get(job,[(job.__name__,"Sampling…")]) for job in jobs])


class WorkloadRows(list):
    """Keep usage for non-leaders without adding hidden rows to the tables."""
    def __init__(self):
        super().__init__()
        self.usage={}


def workloads():
    """Join currently visible sockets, process owners and launchd labels by PID."""
    import pwd
    from collections import Counter, defaultdict
    rows, owners, labels = WorkloadRows(), {}, {}
    try:
        lines = command("ps","-axo","pid=,user=,%cpu=,%mem=,comm=").splitlines()
        tasks = [r for line in lines if len(r := line.split(None,4)) == 5]
        owners = {pid:user for pid,user,*_ in tasks}
        rows.usage={pid:(user,float(cpu),float(ram)) for pid,user,cpu,ram,path in tasks}
        rows.extend(("Program "+pid,path) for pid,_,_,_,path in tasks)
        rows.append(("Processes",str(len(tasks))))
        for column,kind in [(2,"Top CPU"),(3,"Top RAM")]:
            for task in sorted(tasks,key=lambda t:float(t[column]),reverse=True)[:3]:
                rows.append((kind,f"{task[column]}% {os.path.basename(task[4])} · {task[1]} · PID {task[0]}"))
        rows.extend(("Processes by user",f"{user} · {n}") for user,n in Counter(owners.values()).most_common())
    except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired) as exc:
        rows.append(("Processes",str(exc)))
    try:
        exits = []
        for line in command("launchctl","list").splitlines():
            parts = line.split(None,2)
            if len(parts)==3 and parts[0] in ("-","0"):
                rows.append(("User inactive",parts[2]))
            elif len(parts)==3 and parts[0].isdigit():
                labels[parts[0]]=parts[2]
            if len(parts)==3 and (parts[0]=="-" or parts[0].isdigit()) and parts[1].lstrip("-").isdigit() and int(parts[1]):
                exits.append(("Last exit "+parts[1],parts[2]))
        rows.extend([("User jobs",str(len(labels))),("Nonzero exits",str(len(exits)))])
        rows.extend(exits)
        rows.extend(("User "+pid, label) for pid,label in sorted(labels.items(),key=lambda x:x[1]))
    except (OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
        rows.append(("User jobs",str(exc)))
    try:
        raw = command("lsof","-nP","-iTCP","-sTCP:LISTEN","-iUDP","-FpcuPn")
    except (OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
        rows.append(("Sockets",str(exc)))
        return rows
    listeners = defaultdict(set)
    udp = 0
    pid = name = owner = proto = ""
    for line in raw.splitlines():
        tag,value = line[:1],line[1:]
        if tag=="p":
            pid,name,owner = value,"?",owners.get(value,"?")
        elif tag=="c":
            name=value
        elif tag=="u" and value.isdigit():
            try:
                owner=pwd.getpwuid(int(value)).pw_name
            except KeyError:
                owner=value
        elif tag=="f":
            proto=""
        elif tag=="P":
            proto=value
        elif tag=="n" and proto=="TCP":
            listeners[pid,name,owner].add(value)
        elif tag=="n" and proto=="UDP":
            udp+=1
    rows.extend([("TCP owners",str(len(listeners))),("UDP sockets",str(udp))])
    rows.extend(("TCP by user",f"{user} · {n} listening processes")
                for user,n in Counter(key[2] for key in listeners).most_common())
    for (pid,name,owner),addresses in listeners.items():
        label = " · "+labels[pid] if pid in labels else ""
        rows.append(("TCP "+pid, f"{name} · {owner} · {', '.join(sorted(addresses))}{label}"))
    return rows


def system_jobs():
    """Only the launchd services block contains PID/status/label rows. One row per service, keyed by its label
    ("System · <label>", "PID n" or "inactive"), so history records one change when one service starts or stops;
    lucy_services.launchd_rows gives the tables their older shape."""
    output = command("launchctl","print","system")
    block = re.search(r"(?ms)^\s*services = \{\s*$(.*?)^\s*\}",output)
    if not block:
        return [("System jobs","Unavailable")]
    jobs = []
    for line in block[1].splitlines():
        parts = line.split(None,2)
        if len(parts)==3 and parts[0].isdigit() and int(parts[0])>0:
            jobs.append((parts[2],"PID "+parts[0]))
        elif len(parts)==3 and parts[0] in ("0","-"):
            jobs.append((parts[2],"inactive"))
    active = sum(v!="inactive" for _,v in jobs)
    return [("System jobs",str(active))]+[("System · "+label,v) for label,v in sorted(jobs,key=lambda r:r[0].lower())]


def app_inventory():
    """Read the Cocoa application list without Accessibility or window automation."""
    import tempfile, plistlib
    from pathlib import Path
    source = lucy_config.NATIVE/"LucyApps.swift"
    if not hasattr(app_inventory,"binary"):
        app_inventory.tmp = tempfile.TemporaryDirectory(prefix="lucy-apps-")
        target = Path(app_inventory.tmp.name)/"apps"
        cache = lucy_config.bin_dir()/"swift-modules"
        try:
            lucy_config.private_folder(lucy_config.bin_dir())   # private, like sensor_helper's
            compile_swift("swiftc","-module-cache-path",str(cache),str(source),"-o",str(target),timeout=90)
            app_inventory.binary = str(target)
        except (RuntimeError,OSError,subprocess.TimeoutExpired):
            app_inventory.binary = None
    if app_inventory.binary:
        try:
            apps = json.loads(command(app_inventory.binary))
            if apps:
                return sorted(apps,key=lambda a:(a["state"]!="Front",a["name"].casefold()))
        except (RuntimeError,OSError,subprocess.TimeoutExpired,ValueError):
            pass
    # A process path can establish that an app is running, but not its UI state.
    apps = []
    lines=optional("ps","-axo","pid=,comm=").splitlines()
    if not lines:
        pid=""
        for item in optional("lsof","-nP","-d","txt","-Fpn").splitlines():
            if item.startswith("p"):
                pid=item[1:]
            elif item.startswith(("n/Applications/","n/System/Applications/","n"+os.path.expanduser("~/Applications/"))):
                lines.append(pid+" "+item[1:])
    for line in lines:
        match = re.match(r"\s*(\d+)\s+((.*/([^/]+)\.app)/Contents/MacOS/[^/]+)$",line)
        if match and match[3].count(".app/")==0:
            try:
                with (Path(match[3])/"Contents"/"Info.plist").open("rb") as fh:
                    meta=plistlib.load(fh)
            except (OSError,ValueError,ExpatError,plistlib.InvalidFileException):
                meta={}
            if meta.get("LSUIElement") or meta.get("LSBackgroundOnly"):
                continue
            apps.append(dict(pid=match[1],exe=match[2],path=match[3],name=match[4],state="Running*",
                             id=meta.get("CFBundleIdentifier",""),version=meta.get("CFBundleShortVersionString","")))
    return sorted({a["pid"]:a for a in apps}.values(),key=lambda a:a["name"].casefold())


def python_task(argv):
    """Return just the invocation target, never code or trailing arguments."""
    args=iter(argv[1:])
    for arg in args:
        if arg=="-m":
            module=next(args,"")
            return module if re.fullmatch(r"[\w.]+",module) else "module"
        if arg.startswith("-c"):
            return "inline code"
        if arg.startswith("-m"):
            return arg[2:] if re.fullmatch(r"[\w.]+",arg[2:]) else "module"
        if arg in ("-W","-X","--check-hash-based-pycs"):
            next(args,None)
        elif arg=="-":
            return "stdin"
        elif arg=="--" or not arg.startswith("-"):
            target=next(args,"") if arg=="--" else arg
            return os.path.basename(target.rstrip("/")) if target.isprintable() else ""
    return ""


def python_argv(pid):
    # Darwin KERN_PROCARGS2 begins with argc, executable path, padding, then argv.
    import sys
    if sys.platform!="darwin":
        return []
    mib=(ct.c_int*3)(1,49,int(pid))
    buf=ct.create_string_buffer(1024*1024)
    size=ct.c_size_t(len(buf))
    if ct.CDLL(None).sysctl(mib,3,buf,ct.byref(size),None,0):
        return []
    raw=buf[:size.value]
    argc=int.from_bytes(raw[:4],sys.byteorder)
    if not 1<=argc<=65536:
        return []
    args=raw[4:].partition(b"\0")[2].lstrip(b"\0")
    return [os.fsdecode(x) for x in args.split(b"\0",argc)[:argc]]


def app_labels(apps):
    targets={}
    for app in apps:
        if any(re.fullmatch(r"pythonw?(?:\s*\d+(?:\.\d+)*)?",name,re.I)
               for name in (app["name"],os.path.basename(app.get("exe","")))):
            pid=str(app["pid"])
            targets[pid]=python_task(python_argv(pid))
    missing=[pid for pid,label in targets.items() if not label]
    if missing:
        pid=""
        for line in optional("lsof","-nP","-a","-p",",".join(missing),"-d","cwd","-Fpn").splitlines():
            if line.startswith("p"):
                pid=line[1:]
            elif line.startswith("n/") and pid in missing:
                folder=os.path.basename(line[1:])
                if folder and folder.isprintable():
                    targets[pid]="cwd "+folder
    rows=[]
    for app in apps:
        pid=str(app["pid"])
        name=app["name"]
        if pid in targets:
            name="  ".join(filter(None,("Python",targets[pid],"PID "+pid)))
        rows.append((name,app["state"]))
    return rows


def applications():
    apps=app_inventory()
    rows=app_labels(apps)
    if rows and rows[0][1]=="Running*":
        rows.append(("* Partial list","Process paths only"))
    import lucytop.jobs.apps as lucy_apps
    return lucy_apps.collect(apps,rows or [("App list","Unavailable")],optional,python_argv,python_task)


def power():
    raw=optional("pmset","-g","batt")
    battery=re.search(r"(\d+%);\s*([^;]+)",raw)
    supply=re.search(r"from '([^']+)'",raw)
    return [("Power",supply[1] if supply else "Unavailable"),
            ("Battery",battery[1]+" "+battery[2] if battery else "Unavailable")]


def volumes():
    rows=[]
    for line in command("df","-k","-l").splitlines()[1:]:
        parts=line.split(None,8)
        if len(parts)!=9 or not parts[0].startswith("/dev/"):
            continue
        mount=parts[-1]
        if mount=="/System/Volumes/Data":
            rows.extend([("Device",parts[0]),("Mount",mount),("Files",f"{int(parts[5]):,}"),
                         ("Available",f"{int(parts[3])/2**20:.2f} GiB")])
        elif mount.startswith("/Volumes/"):
            rows.append(("External mount",mount))
    return rows




import lucytop.jobs.storage as lucy_storage
import lucytop.core.config as lucy_config
for _name, _period in lucy_config.get("intervals.jobs").items():
    try:
        JOBS[lucy_config.resolve(_name)] = _period
    except ValueError as _exc:  # a bad personal override must not stop every pane from importing
        print(f"LucyTop: ignoring interval for {_exc}", file=sys.stderr)
import lucytop.jobs.connections as lucy_connections  # noqa: E402  connections is a state job; its cadence is connections.yaml refresh.interval
JOBS[lucy_connections.connections] = lucy_connections.CONF["refresh"]["interval"]
