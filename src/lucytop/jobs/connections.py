"""Live status of connections, sensors and attached devices: Wi-Fi, wired adapters,
VPN, Tailscale, outbound traffic and telemetry, Bluetooth, input devices,
microphones, cameras and speakers (in use, and by which app), remote screen
sessions, ports open to the network, displays, audio, USB and Thunderbolt.

Read-only. Every collector returns rows (group, name, state, detail) so one
renderer, one change tracker and the tests share a single record shape."""
import curses
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import lucytop.core.config as lucy_config
import lucytop.ui.scroll as lucy_scroll
from lucytop.core.text import fit, wrap

CONF = lucy_config.load("config/data/connections.yaml")
GROUPS = tuple(CONF["groups"])
SENSORS = tuple(CONF["sensors"])
GOOD, IDLE, BAD, QUIET = (set(CONF["states"][k]) for k in ("good","idle","bad","quiet"))
TAILSCALE_APP = CONF["tailscale_app"]
OPEN_WIFI = dict(CONF.get("open_wifi") or {"securities": ["none", "open"], "state": "Open network", "detail": "Open Wi-Fi, no password"})
OPEN_WIFI["securities"] = {str(v).casefold() for v in OPEN_WIFI.get("securities") or ()}


def read(*args, timeout=5, env=None):
    from lucytop.jobs.metrics import command
    return command(*args, timeout=timeout, env=env)


def profile(kind):
    return json.loads(read("system_profiler",kind,"-json",timeout=12) or "{}").get(kind,[])


def hardware_ports(text):
    """{device: port name} from networksetup -listallhardwareports."""
    return {dev:title for title,dev in re.findall(r"Hardware Port: (.+)\nDevice: (\S+)",text)}


def summary_fields(text):
    """Top-level scalar fields of `ipconfig getsummary`, plus the first IPv4 address and router."""
    data={k:v.strip() for k,v in re.findall(r"(?m)^  (\w+) : ([^<\n][^\n]*)$",text)}
    address=re.search(r"Addresses : <array> \{\s*0 : (\S+)",text)
    router=re.search(r"(?m)^\s+Router : (\S+)",text)
    if address:
        data["IPv4"]=address[1]
    if router:
        data["Router"]=router[1]
    return data


def wifi_rows(ports, power, summary):
    device=next((d for d,t in ports.items() if t in ("Wi-Fi","AirPort")),None)
    if not device:
        return []
    if "Off" in power:
        return [("Wi-Fi",device,"Off","Wi-Fi radio is turned off")]
    data=summary_fields(summary)
    if data.get("LinkStatusActive")!="TRUE":
        return [("Wi-Fi",device,"Disconnected","Radio on, not joined to a network")]
    ssid=data.get("SSID","")
    name="SSID hidden (grant Location Services to show)" if not ssid or "redacted" in ssid else ssid
    security=data.get("Security","")
    detail=[name,data.get("IPv4",""),"router "+data["Router"] if "Router" in data else "",
            "security "+security if security else ""]
    if security and security.strip().casefold() in OPEN_WIFI["securities"]:   # B63: an open network said plainly, first
        return [("Wi-Fi",device,OPEN_WIFI["state"]," · ".join(filter(None,[OPEN_WIFI["detail"],*detail[:3]])))]
    return [("Wi-Fi",device,"Connected"," · ".join(filter(None,detail)))]


def wired_rows(ports, ifconfig):
    """Ethernet, Thunderbolt and USB network adapters. Wi-Fi has its own group."""
    from lucytop.ui.network import interfaces
    devices,addresses,_=interfaces(ifconfig,"".join(f"Hardware Port: {t}\nDevice: {d}\n" for d,t in ports.items()),"")
    ips={}
    for name,family,ip,prefix,*_ in addresses:
        if family=="IPv4":
            ips.setdefault(name,ip+prefix)
    rows=[]
    for name,state,_,mac,role in devices:
        if name not in ports or ports[name] in ("Wi-Fi","AirPort"):
            continue
        active=state=="active"
        rows.append(("Wired",ports[name]+f" ({name})" if f"({name})" not in ports[name] else ports[name],
                     "Connected" if active and name in ips else "Active" if active else "Inactive",
                     " · ".join(filter(None,(ips.get(name,""),"MAC "+mac if mac not in ("—","Masked") else "")))))
    return rows


def vpn_rows(nc_list, ifconfig):
    """Configured VPN services, plus tunnels that carry an IPv4 address but are
    not a configured service (WireGuard, OpenVPN or corporate clients)."""
    rows=[]
    for state,kind,name in re.findall(r'(?m)^\*?\s*\(([^)]+)\)\s+\S+\s+(.*?)\s*"([^"]+)"',nc_list):
        if "tailscale" in kind.lower():
            continue
        rows.append(("VPN",name,state.strip(),kind.strip()))
    for block in re.split(r"(?m)^(?=[\w.-]+: flags=)",ifconfig):
        header=re.match(r"(utun\d+|ipsec\d+|ppp\d+): flags=",block)
        ip=re.search(r"(?m)^\s*inet (\d+\.\d+\.\d+\.\d+)",block)
        if header and ip and not ip[1].startswith("100.") and not ip[1].startswith("169.254."):
            rows.append(("VPN",header[1],"Active","Tunnel address "+ip[1]))
    return rows


def tailscale_cli():
    return shutil.which("tailscale") or (TAILSCALE_APP if os.access(TAILSCALE_APP,os.X_OK) else None)


def tailscale_env():
    """The macOS app binary runs as a CLI only when TERM is set; the login-service collector has none."""
    return {"TERM":os.environ.get("TERM") or "dumb"}


def tailscale_status(cli):
    return json.loads(read(cli,"status","--json",timeout=4,env=tailscale_env()))


def tailscale_rows(status):
    if status is None:
        return []
    state=status.get("BackendState") or "Unknown"
    me=status.get("Self") or {}
    peers=list((status.get("Peer") or {}).values())
    online=[p for p in peers if p.get("Online")]
    tailnet=(status.get("CurrentTailnet") or {}).get("Name") or (me.get("DNSName") or "").split(".",1)[-1].rstrip(".")
    exit_node=next((p.get("HostName","") for p in peers if p.get("ExitNode")),"")
    ips=status.get("TailscaleIPs") or me.get("TailscaleIPs") or []
    detail=[ips[0] if ips else "",f"{len(online)}/{len(peers)} peers online" if state=="Running" else "",
            "exit node "+exit_node if exit_node else "",
            "login needed" if state=="NeedsLogin" else ""]
    rows=[("Tailscale",tailnet or "Tailnet",state," · ".join(filter(None,detail)))]
    if state=="Running":
        for peer in sorted(peers,key=lambda p:(not p.get("Online"),p.get("HostName","").lower())):
            link="direct" if peer.get("CurAddr") else "relay "+peer["Relay"] if peer.get("Relay") else ""
            rows.append(("Tailscale","  "+(peer.get("HostName") or "peer"),"Online" if peer.get("Online") else "Offline",
                         " · ".join(filter(None,((peer.get("TailscaleIPs") or [""])[0],peer.get("OS",""),link)))))
    return rows


def battery(info):
    parts=[f"{label} {info[key]}" for key,label in (("device_batteryLevelMain","battery"),("device_batteryLevel","battery"),
           ("device_batteryLevelLeft","L"),("device_batteryLevelRight","R"),("device_batteryLevelCase","case")) if info.get(key)]
    return " ".join(parts)


def bluetooth_rows(data):
    rows=[]
    for controller in data:
        props=controller.get("controller_properties",{})
        on=props.get("controller_state","")=="attrib_on"
        rows.append(("Bluetooth","Controller","On" if on else "Off",
                     " · ".join(filter(None,(props.get("controller_chipset",""),
                                             "discoverable" if props.get("controller_discoverable")=="attrib_on" else "")))))
        for key,state in (("device_connected","Connected"),("device_not_connected","Paired")):
            for entry in controller.get(key,[]):
                for name,info in entry.items():
                    rows.append(("Bluetooth",name,state," · ".join(filter(None,(info.get("device_minorType",""),battery(info))))))
    return rows


KINDS = {tuple(map(int,k.split("/"))):v for k,v in CONF["input_kinds"].items()}


def input_rows(hidutil):
    """Keyboards, pointing devices and controllers from `hidutil list` (Devices section)."""
    section=hidutil.split("Devices:",1)[-1] if "Devices:" in hidutil else ""
    lines=[s for s in section.splitlines() if s.strip()]
    if not lines:
        return []
    head=lines[0]
    cols=[(m.group(),m.start()) for m in re.finditer(r"\S+",head)]
    def cell(line,name):
        i=next((n for n,(k,_) in enumerate(cols) if k==name),None)
        if i is None:
            return ""
        end=cols[i+1][1] if i+1<len(cols) else None
        return line[cols[i][1]:end].strip()
    seen={}
    for line in lines[1:]:
        try:
            usage=(int(cell(line,"UsagePage")),int(cell(line,"Usage")))
        except ValueError:
            continue
        kind=KINDS.get(usage)
        product=cell(line,"Product")
        if not kind or not product or product=="(null)":
            continue
        builtin=cell(line,"Built-In")=="1"
        transport=cell(line,"Transport")
        entry=seen.setdefault(product,[[],"Built-in" if builtin else {"FIFO":"Internal","SPI":"Internal"}.get(transport,transport)])
        if kind not in entry[0]:
            entry[0].append(kind)
    return [("Input",product,"Connected"," · ".join(filter(None,(", ".join(kinds),how)))) for product,(kinds,how) in seen.items()]


def display_rows(data):
    rows=[]
    for gpu in data:
        for screen in gpu.get("spdisplays_ndrvs",[]):
            connection=screen.get("spdisplays_connection_type","").replace("spdisplays_","")
            detail=[screen.get("_spdisplays_resolution",""),
                    "main" if screen.get("spdisplays_main")=="spdisplays_yes" else "",
                    "mirrored" if screen.get("spdisplays_mirror")=="spdisplays_on" else "",
                    {"internal":"built-in"}.get(connection,connection.replace("_"," ")),"via "+gpu.get("_name","GPU")]
            online=screen.get("spdisplays_online","spdisplays_yes")=="spdisplays_yes"
            rows.append(("Displays",screen.get("_name","Display"),"Connected" if online else "Inactive"," · ".join(filter(None,detail))))
    return rows


def audio_rows(data):
    rows=[]
    for group in data:
        for dev in group.get("_items",[]):
            roles=[r for key,r in (("coreaudio_default_audio_output_device","output"),
                                   ("coreaudio_default_audio_input_device","input")) if dev.get(key)=="spaudio_yes"]
            transport=dev.get("coreaudio_device_transport","").replace("coreaudio_device_type_","")
            rows.append(("Audio",dev.get("_name","Device"),"Default" if roles else "Available",
                         " · ".join(filter(None,("default "+" + ".join(roles) if roles else "",transport.replace("_"," "))))))
    rows.sort(key=lambda r:r[2]!="Default")
    return rows


def usb_rows(data):
    rows=[]
    def walk(items,depth):
        for item in items:
            if "Bus" not in item.get("_name","") or item.get("USBDeviceKeyVendorName") or item.get("vendor_id"):
                vendor=item.get("USBDeviceKeyVendorName") or item.get("manufacturer","")
                speed=item.get("USBDeviceKeyLinkSpeed") or item.get("device_speed","")
                rows.append(("USB","  "*depth+item.get("_name","Device"),"Connected"," · ".join(filter(None,(vendor,speed.replace("_"," "))))))
                walk(item.get("_items",[]),depth+1)
            else:
                walk(item.get("_items",[]),depth)
    walk(data,0)
    return rows


def thunderbolt_rows(data):
    rows=[]
    for bus in data:
        for item in bus.get("_items",[]):
            rows.append(("Thunderbolt",item.get("_name") or item.get("device_name_key","Device"),"Connected",
                         " · ".join(filter(None,(item.get("vendor_name_key",""),(item.get("receptacle_upstream_ambiguous_tag") or {}).get("current_speed_key",""))))))
    ports=[bus.get("receptacle_1_tag",{}) for bus in data]
    if ports and not rows:
        speed=next((p.get("current_speed_key") for p in ports if p.get("current_speed_key")),"")
        rows.append(("Thunderbolt",f"{len(ports)} ports","Idle"," · ".join(filter(None,("no devices",speed)))))
    return rows


def sensor_target():
    """Where the compiled LucySensors.swift helper lives (named by its source's mtime: a changed source builds anew);
    None without the source. The installer builds the same file ahead of the first launch."""
    import lucytop.core.config as lucy_config
    source=lucy_config.NATIVE/"LucySensors.swift"
    return lucy_config.bin_dir()/f"lucy-sensors-{int(source.stat().st_mtime)}" if source.exists() else None


def sensor_helper():
    """Path of the compiled LucySensors.swift helper (macOS), built once per source change; None if unavailable."""
    import lucytop.core.config as lucy_config
    if not hasattr(sensor_helper,"path"):
        source=lucy_config.NATIVE/"LucySensors.swift"
        cache=lucy_config.bin_dir()
        target=sensor_target()
        sensor_helper.path=None
        if target and target.exists():
            sensor_helper.path=str(target)
        elif target and shutil.which("swiftc"):
            try:
                lucy_config.private_folder(cache)
                from lucytop.jobs.metrics import compile_swift
                compile_swift("swiftc","-module-cache-path",str(cache/"swift-modules"),str(source),"-o",str(target),timeout=90)
                sensor_helper.path=str(target)
            except (RuntimeError,OSError,subprocess.TimeoutExpired):
                pass
    return sensor_helper.path


def process_names(ps):
    """{pid: short command name} from `ps -eo pid=,comm=` (same flags on macOS and Linux)."""
    names={}
    for line in ps.splitlines():
        pid,_,comm=line.strip().partition(" ")
        if pid.isdigit():
            names[int(pid)]=comm.strip().rsplit("/",1)[-1]
    return names


def _text(path):
    try:
        with open(path,errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def linux_audio(root="/"):
    """Sensor data for ALSA PCM devices under /proc/asound: capture devices are microphones,
    playback devices speakers; a RUNNING substream's owner_pid is the process using it."""
    import glob
    devices,users=[],{}
    for pcm in sorted(glob.glob(os.path.join(root,"proc/asound/card*/pcm*[cp]"))):
        card=os.path.basename(os.path.dirname(pcm))
        info=dict((k.strip(),v.strip()) for k,_,v in (l.partition(":") for l in _text(os.path.join(pcm,"info")).splitlines()))
        card_name=_text(os.path.join(root,"proc/asound",card,"id")).strip() or card
        name=" ".join(dict.fromkeys(filter(None,(card_name,info.get("name") or info.get("id","")))))
        dev_id=f"{card}/{os.path.basename(pcm)}"
        running=False
        for sub in glob.glob(os.path.join(pcm,"sub*")):
            status=_text(os.path.join(sub,"status"))
            if "RUNNING" in status:
                running=True
                owner=re.search(r"owner_pid\s*:\s*(\d+)",status)
                if owner:
                    users.setdefault(int(owner[1]),set()).add((dev_id,pcm.endswith("c")))
        devices.append({"kind":"microphone" if pcm.endswith("c") else "speaker","id":dev_id,"name":name,
                        "running":running,"default":False})
    processes=[{"pid":pid,"bundle":"","input":any(c for _,c in found),"output":any(not c for _,c in found),
                "devices":[d for d,_ in found]} for pid,found in users.items()]
    return devices,processes


def linux_cameras(root="/"):
    """Sensor data for V4L2 cameras: one device per camera (index 0 node), and the
    processes that hold its /dev/video node open (visible for this user's processes)."""
    import glob
    devices,nodes=[],{}
    for node in sorted(glob.glob(os.path.join(root,"sys/class/video4linux/video*"))):
        if _text(os.path.join(node,"index")).strip() not in ("","0"):
            continue  # Metadata nodes of the same camera.
        dev="/dev/"+os.path.basename(node)
        nodes[dev]=dev
        devices.append({"kind":"camera","id":dev,"name":_text(os.path.join(node,"name")).strip() or dev,
                        "running":False,"default":False})
    holders={}
    for fd in glob.glob(os.path.join(root,"proc/[0-9]*/fd/*")):
        try:
            target=os.readlink(fd)
        except OSError:
            continue
        if target in nodes:
            pid=int(fd.split(os.sep)[-3])
            holders.setdefault(pid,set()).add(target)
    for d in devices:
        d["running"]=any(d["id"] in held for held in holders.values())
    processes=[{"pid":pid,"bundle":"","input":False,"output":False,"devices":sorted(held)} for pid,held in holders.items()]
    return devices,processes


def sensor_rows(data, names):
    """Microphone, Camera and Speaker rows: every device discovered, In use or Idle, followed
    by indented rows for the processes using it. A process the system does not tie to a
    device is shown under every device in use in the same direction."""
    kinds={"microphone":("Microphone","input"),"speaker":("Speaker","output"),"camera":("Camera",None)}
    rows=[]
    devices=data.get("devices",[])
    for kind,(group,direction) in kinds.items():
        for dev in (d for d in devices if d.get("kind")==kind):
            users=[]
            for proc in data.get("processes",[]):
                tied=proc.get("devices") or []
                if direction and not proc.get(direction):
                    continue
                if dev.get("id") in tied or (direction and not tied and dev.get("running")):
                    users.append(proc)
            on=bool(dev.get("running")) or bool(users)
            detail=["default" if dev.get("default") else "",
                    f"used by {len(users)} app"+("s" if len(users)!=1 else "") if users else
                    ("app not reported by the system" if on else "")]
            rows.append((group,dev.get("name") or kind.title(),"In use" if on else "Idle"," · ".join(filter(None,detail))))
            for proc in users:
                pid=proc.get("pid",0)
                rows.append((group,f"  {names.get(pid) or proc.get('bundle') or 'process'} ({pid})","In use",proc.get("bundle","")))
    return rows


def sensors_probe(platform=None):
    """Rows for the sensor groups, or None when this system offers no way to read them (Audio then stays)."""
    from lucytop.jobs.metrics import optional
    platform=platform or sys.platform
    if platform=="darwin":
        helper=sensor_helper()
        if not helper:
            return None
        data=json.loads(read(helper,timeout=5) or "{}")
    elif platform.startswith("linux"):
        audio,audio_users=linux_audio()
        cams,cam_users=linux_cameras()
        data={"devices":audio+cams,"processes":audio_users+cam_users}
    else:
        return None
    return sensor_rows(data,process_names(optional("ps","-eo","pid=,comm=")))


def lsof_records(text):
    """[(pid, command, name)] from `lsof -F pcn` output."""
    out,pid,cmd=[],0,""
    for line in text.splitlines():
        key,value=line[:1],line[1:]
        if key=="p":
            pid=int(value) if value.isdigit() else 0
        elif key=="c":
            cmd=value.replace("\\x20"," ")
        elif key=="n":
            out.append((pid,cmd,value))
    return out


def ss_records(text):
    """[(pid, command, name)] from `ss -Htnp` output; name is "local" or "local->peer" like lsof."""
    out=[]
    for line in text.splitlines():
        cols=line.split()
        if len(cols)<5:
            continue
        local,peer=cols[3],cols[4]
        name=local if peer.endswith(":*") else f"{local}->{peer}"
        users=re.findall(r'\("([^"]*)",pid=(\d+)',line) or [("?","0")]
        out+=[(int(pid),cmd,name) for cmd,pid in users]
    return out


def tcp_sockets(state):
    """[(pid, command, name)] for TCP sockets in `state` ("LISTEN" or "ESTABLISHED") via lsof, else ss."""
    if shutil.which("lsof"):
        return lsof_records(read("lsof","-nP","-iTCP",f"-sTCP:{state}","-Fpcn"))
    if shutil.which("ss"):
        return ss_records(read("ss","-Htnp","state","listening" if state=="LISTEN" else "established"))
    raise RuntimeError("neither lsof nor ss is installed")


LOOPBACK = re.compile(r"^(127\.|\[::1\]|::1$|\[::ffff:127\.|localhost)")


def listening_rows(records):
    """Ports reachable from other machines: listening sockets not bound to loopback."""
    seen={}
    for pid,cmd,addr in records:
        host,_,port=addr.rpartition(":")
        host=host.split("%",1)[0]
        if not port or LOOPBACK.match(host):
            continue
        where="all interfaces" if host in ("*","[::]","0.0.0.0","[*]","") else host.strip("[]")
        entry=seen.setdefault((cmd,pid),[])
        if (port,where) not in entry:
            entry.append((port,where))
    rows=[("Listening",f"{cmd} ({pid})","Open",
           " · ".join(f"port {port} on {where}" for port,where in sorted(ports,key=lambda x:int(x[0]) if x[0].isdigit() else 0)))
          for (cmd,pid),ports in sorted(seen.items(),key=lambda x:x[0][0].casefold())]
    return rows or [("Listening","No open ports","Idle","nothing reachable from other machines")]


SHARING_PORTS = {str(k):v for k,v in CONF["sharing_ports"].items()}


def screen_rows(sessions):
    """Screen rows: inbound remote-screen sessions on this machine, from established TCP sockets."""
    rows=[]
    for pid,cmd,addr in sessions:
        local,_,remote=addr.partition("->")
        port=local.rpartition(":")[2]
        if remote and port in SHARING_PORTS:
            rows.append(("Screen",f"{cmd} ({pid})","In use",f"{SHARING_PORTS[port]} from {remote.rpartition(':')[0].strip('[]')}"))
    return rows or [("Screen","Remote viewing","Idle","no screen sharing or remote desktop session")]


TELEMETRY_HOSTS = re.compile("|".join(CONF["telemetry"]["hosts"]),re.I)
TELEMETRY_PROCESSES = dict(CONF["telemetry"]["processes"])
TELEMETRY_PORTS = {str(k):v for k,v in CONF["telemetry"]["ports"].items()}
HOSTNAMES = {}
_resolver = ThreadPoolExecutor(max_workers=6)


def outbound(lsof):
    """{pid: [command, [(remote host, port, protocol), ...]]} for non-loopback peers in `lsof -F pcnP` output."""
    from ipaddress import ip_address
    found,pid,cmd,proto={},None,"",""
    for line in lsof.splitlines():
        key,value=line[:1],line[1:]
        if key=="p":
            pid,cmd=value,""
        elif key=="c":
            cmd=value
        elif key=="P":
            proto=value
        elif key=="n" and "->" in value and pid:
            remote=value.split("->",1)[1]
            host,_,port=remote.rpartition(":")
            host=host.strip("[]").split("%")[0]
            try:
                address=ip_address(host)
                if address.is_loopback or address.is_link_local or address.is_multicast:
                    continue
            except ValueError:
                pass
            entry=found.setdefault(pid,[cmd,[]])
            if (host,port,proto) not in entry[1]:
                entry[1].append((host,port,proto))
    return found


def nettop_bytes(text):
    """{pid: (bytes in, bytes out)} from `nettop -P -L 1 -x -J bytes_in,bytes_out`."""
    result={}
    for line in text.splitlines():
        name,_,rest=line.rpartition(".")
        fields=rest.split(",")
        if name and len(fields)>=3 and fields[0].isdigit():
            try:
                result[fields[0]]=(int(fields[1]),int(fields[2]))
            except ValueError:
                continue
    return result


def resolve(hosts, budget=1.0):
    """Reverse DNS with a shared cache. Lookups that exceed the budget finish in
    the background and show on the next sample; until then the IP is shown."""
    def lookup(ip):
        try:
            HOSTNAMES[ip]=socket.gethostbyaddr(ip)[0]
        except (OSError,UnicodeError):
            HOSTNAMES[ip]=ip
    tasks=[_resolver.submit(lookup,ip) for ip in set(hosts) if ip not in HOSTNAMES]
    deadline=time.monotonic()+budget
    for task in tasks:
        try:
            task.result(timeout=max(0,deadline-time.monotonic()))
        except Exception:
            break
    return {ip:HOSTNAMES.get(ip,ip) for ip in hosts}


def size(n):
    for unit in ("B","KB","MB","GB"):
        if n<1024 or unit=="GB":
            return f"{n:.0f} {unit}" if unit=="B" else f"{n:.1f} {unit}"
        n/=1024


def telemetry_reason(command, host, port):
    for name,why in TELEMETRY_PROCESSES.items():
        if command.lower().startswith(name.lower()):
            return why
    if port in TELEMETRY_PORTS:
        return TELEMETRY_PORTS[port]
    match=TELEMETRY_HOSTS.search(host)
    return f"host matches “{match[0].strip('.')}”" if match else ""


def traffic_rows(conns, names, counters, previous=None, seconds=0):
    """Outbound rows per process and Telemetry rows per process and destination.
    Rates come from the change in nettop counters since the previous sample."""
    rows,flagged=[],[]
    order=[]
    for pid,(command,peers) in conns.items():
        now=counters.get(pid)
        before=(previous or {}).get(pid)
        live=now and before and seconds>0
        rate=max(0,now[1]-before[1])/seconds if live else None
        down=max(0,now[0]-before[0])/seconds if live else None
        sending=bool(rate)
        hosts=[]
        for host,port,proto in peers:
            label=names.get(host,host)
            hosts.append(f"{label}:{port}")
            why=telemetry_reason(command,label,port)
            if why:
                flagged.append(("Telemetry",f"{command} ({pid}) → {label}","Reporting" if sending else "Open",
                                " · ".join(filter(None,(f"{proto} {port}".strip(),why,f"↑ {size(rate)}/s" if rate else "")))))
        unique=list(dict.fromkeys(hosts))
        detail=[f"{len(unique)} peer{'s' if len(unique)!=1 else ''}",
                f"↑ {size(rate)}/s" if rate else "",
                f"↓ {size(down)}/s" if down else "",
                f"sent {size(now[1])} · recv {size(now[0])}" if now else "",
                ", ".join(unique)]
        state="Sending" if sending else "Receiving" if down else "Open"
        order.append(((rate or 0)+(down or 0),now[1] if now else 0,
                      ("Outbound",f"{command} ({pid})",state," · ".join(filter(None,detail)))))
    order.sort(key=lambda item:(-item[0],-item[1],item[2][1].lower()))
    rows.extend(item[2] for item in order)
    flagged.sort(key=lambda r:(r[2]!="Reporting",r[1].lower()))
    if not flagged and conns:
        flagged=[("Telemetry","None recognized","Idle","checked process names, OTLP/StatsD ports and reverse-DNS hostnames")]
    return list(dict.fromkeys(flagged))+rows


def program(command, path):
    """Readable name when the executable is named after its version, e.g.
    ~/.local/share/claude/versions/2.1.345 becomes "claude 2.1.345"."""
    if not re.fullmatch(r"\d+(\.\d+)+",command) or not path:
        return command
    # ps may report the launcher (~/.local/bin/claude) or the versioned file itself.
    parts=[p for p in path.split("/") if p and p not in ("versions","bin","libexec","current")
           and not p.startswith(".") and not re.fullmatch(r"\d+(\.\d+)+",p)]
    return f"{parts[-1]} {command}" if parts else command


def traffic(state):
    """Collect outbound sockets and byte counters; `state` keeps the previous counters."""
    conns=outbound(read("lsof","-nP","-iTCP","-sTCP:ESTABLISHED","-iUDP","-FpcnP"))
    from lucytop.jobs.metrics import optional
    counters=nettop_bytes(optional("nettop","-P","-L","1","-n","-x","-J","bytes_in,bytes_out"))
    if any(re.fullmatch(r"\d+(\.\d+)+",cmd) for cmd,_ in conns.values()):
        paths=dict(line.strip().split(None,1) for line in optional("ps","-axo","pid=,comm=").splitlines() if len(line.split(None,1))==2)
        for pid,entry in conns.items():
            entry[0]=program(entry[0],paths.get(pid,""))
    names=resolve([h for _,peers in conns.values() for h,_,_ in peers])
    now=time.monotonic()
    previous,stamp=state.get("bytes"),state.get("at")
    state["bytes"],state["at"]=counters,now
    return traffic_rows(conns,names,counters,previous,now-stamp if stamp else 0)


SLOW = tuple(CONF["slow"])


def collect(state=None, slow_every=CONF["refresh"]["slow_every"]):
    """Run every probe in parallel. A failing probe becomes an Error row in its group.
    Pass the same `state` dict on every call to get outbound send and receive rates;
    the system_profiler groups in SLOW are then re-read only every `slow_every` seconds."""
    state={} if state is None else state
    stamp=time.monotonic()
    refresh_slow=state.pop("force",False) or "slow" not in state or stamp-state.get("slow_at",0)>=slow_every
    def ifconfig():
        return read("ifconfig")
    def ports():
        return hardware_ports(read("networksetup","-listallhardwareports"))
    def tailscale():
        cli=tailscale_cli()
        if not cli:
            return None
        try:
            return tailscale_status(cli)
        except RuntimeError as exc:
            # Stopped or logged-out daemons may exit nonzero; still report them.
            return {"BackendState":"Stopped" if "stopped" in str(exc).lower() else "Unavailable"}
    with ThreadPoolExecutor(max_workers=8) as pool:
        base={name:pool.submit(job) for name,job in (("ifconfig",ifconfig),("ports",ports))}
        jobs={
            "Tailscale":pool.submit(lambda:tailscale_rows(tailscale())),
            "Outbound":pool.submit(traffic,state),
            "Input":pool.submit(lambda:input_rows(read("hidutil","list"))),
            "Sensors":pool.submit(sensors_probe),
            "Listening":pool.submit(lambda:listening_rows(tcp_sockets("LISTEN"))),
            "Screen":pool.submit(lambda:screen_rows(tcp_sockets("ESTABLISHED"))),
        }
        if refresh_slow:
            jobs.update({
                "Bluetooth":pool.submit(lambda:bluetooth_rows(profile("SPBluetoothDataType"))),
                "Displays":pool.submit(lambda:display_rows(profile("SPDisplaysDataType"))),
                "Audio":pool.submit(lambda:audio_rows(profile("SPAudioDataType"))),
                "USB":pool.submit(lambda:usb_rows(profile("SPUSBHostDataType") or profile("SPUSBDataType"))),
                "Thunderbolt":pool.submit(lambda:thunderbolt_rows(profile("SPThunderboltDataType"))),
            })
        def network(kind):
            raw,names=base["ifconfig"].result(),base["ports"].result()
            if kind=="Wi-Fi":
                device=next((d for d,t in names.items() if t in ("Wi-Fi","AirPort")),"en0")
                from lucytop.jobs.metrics import optional
                return wifi_rows(names,optional("networksetup","-getairportpower",device),optional("ipconfig","getsummary",device))
            if kind=="Wired":
                return wired_rows(names,raw)
            return vpn_rows(read("scutil","--nc","list"),raw)
        for kind in ("Wi-Fi","Wired","VPN"):
            jobs[kind]=pool.submit(network,kind)
        rows=[]
        slow=state.get("slow",{})
        try:
            sensed=jobs.pop("Sensors").result(timeout=15)
        except Exception as exc:
            sensed=[("Microphone","Probe","Error",str(exc).splitlines()[0] if str(exc) else type(exc).__name__)]
        for group in GROUPS:
            if group=="Telemetry":
                continue  # Produced together with Outbound.
            if group in SENSORS:
                if sensed is not None:
                    rows.extend(r for r in sensed if r[0]==group)
                continue
            if group=="Audio" and sensed is not None:
                continue  # Microphone and Speaker already list every audio device, with live state.
            if group not in jobs:
                rows.extend(slow.get(group,[]))
                continue
            try:
                found=jobs[group].result(timeout=15)
            except Exception as exc:
                found=[(group,"Probe","Error",str(exc).splitlines()[0] if str(exc) else type(exc).__name__)]
            rows.extend(found)
            if group in SLOW:
                slow[group]=found
        if refresh_slow:
            state["slow"],state["slow_at"]=slow,stamp
    return rows


_STATE = {}  # outbound byte counters and the slow system_profiler cadence, kept across the collector's runs
PID = re.compile(r" \((\d+)\)")
BUCKETS = tuple(CONF.get("outbound_buckets") or ())


def bucket(n):
    """A stable count for the stored Outbound row: "none", "1-4 apps", ..., "50+ apps"."""
    if not n:
        return "none"
    edges=[1,*sorted(b for b in set(BUCKETS) if b>1)]
    for low,high in zip(edges,edges[1:]):
        if n<high:
            return f"{low}-{high-1} apps"
    return f"{edges[-1]}+ apps"


def summary_rows(found):
    """The stored display rows: stable facts only, so history and changes see real changes, not per-process churn.
    Pids are dropped from names; Outbound folds into one counted row (its per-process rows stay in the records);
    Telemetry keeps each flagged app and destination, with a fixed value (its Open/Reporting flips every sample)."""
    rows,apps=[],set()
    for g,n,s,_ in found:
        name=PID.sub("",n).strip()
        if g=="Outbound":
            apps.add(name)
            continue
        if g=="Telemetry" and s!="Idle":
            s="flagged"
        rows.append((f"{g} · {name}",s))
    if any(r[0]=="Outbound" for r in found):
        rows.append(("Outbound · apps",bucket(len(apps))))
    return list(dict.fromkeys(rows))


def connections():
    """The collector's `connections` state job: one collect() with the module state, so outbound rates and the slow
    groups' cadence persist inside the collector. Rows are summary_rows(); `.records` keeps the full rows."""
    from lucytop.plane.store import Records
    found=collect(_STATE)
    return Records(summary_rows(found),[list(r) for r in found])


def track(previous, rows, stamp):
    """Changes between two samples, oldest first, as display strings."""
    if previous is None:
        return []
    # Outbound sockets come and go every few seconds; only a new telemetry
    # destination is worth a line.
    def keyed(sample):
        return {(g,n.strip()):s for g,n,s,_ in sample if g!="Outbound"}
    before,after=keyed(previous),keyed(rows)
    events=[]
    for key in after.keys()-before.keys():
        events.append(f"{stamp}  {key[0]}  {key[1]}  appeared ({after[key]})")
    for key in before.keys()-after.keys():
        if key[0]!="Telemetry":
            events.append(f"{stamp}  {key[0]}  {key[1]}  gone")
    for key in before.keys()&after.keys():
        if key[0]=="Telemetry":
            continue
        if before[key]!=after[key]:
            events.append(f"{stamp}  {key[0]}  {key[1]}  {before[key]} → {after[key]}")
    return sorted(events)


def tone(state):
    return "good" if state in GOOD else "bad" if state in BAD else "idle"


def summary(rows):
    """One-line status strip: the state a person checks first for each group."""
    def lead(group):
        items=[r for r in rows if r[0]==group and not r[1].startswith("  ")]
        if not items:
            return None
        if group in ("Input","Displays","USB"):
            live=[r for r in items if tone(r[2])=="good"]
            return (group,f"{len(live)}","good" if live else "idle")
        if group=="Bluetooth":
            on=any(r[1]=="Controller" and r[2]=="On" for r in items)
            live=sum(r[2]=="Connected" for r in items)
            return (group,f"{live} connected" if on else "Off","good" if on and live else "idle" if on else "bad")
        if group=="Audio":
            return None
        if group in SENSORS or group=="Screen":
            live=[r for r in items if r[2]=="In use"]
            return (group,f"{len(live)} in use" if live else "idle","good" if live else "idle")
        if group=="Listening":
            open_=[r for r in items if r[2]=="Open"]
            return (group,f"{len(open_)} open" if open_ else "none","idle")
        if group=="Telemetry":
            if items[0][1]=="None recognized":
                return (group,"none seen","good")
            live=sum(r[2]=="Reporting" for r in items)
            return (group,f"{len(items)} open"+(f", {live} sending" if live else ""),"idle")
        if group=="Outbound":
            live=sum(r[2]=="Sending" for r in items)
            return (group,f"{len(items)} apps, {live} sending","good" if live else "idle")
        if group=="Wired":
            live=[r for r in items if tone(r[2])=="good"]
            return (group,"Connected" if live else "None","good" if live else "idle") if live else None
        if group=="Thunderbolt":
            return None
        if group=="VPN":
            live=[r for r in items if tone(r[2])=="good"]
            return (group,live[0][1] if live else "Off","good" if live else "idle")
        return (group,items[0][2],tone(items[0][2]))
    return [x for x in map(lead,GROUPS) if x]


def name_width(width):
    return min(28,max(12,max(12,width)//3))


def groups_in(rows):
    """Groups in display order: the known ones first, then any group a probe
    reported that GROUPS does not list (so nothing collected is ever dropped)."""
    present=list(dict.fromkeys(r[0] for r in rows))
    return [g for g in GROUPS if g in present]+[g for g in present if g not in GROUPS]


def strip_lines(rows, width):
    """Pack summary items into lines: [(text, [(x0, x1, group), ...])]."""
    out,text,spans=[],"",[]
    for group,state,_ in summary(rows):
        item=fit(f"● {group} {state}",width)
        gap="   " if text else ""
        if text and len(text)+len(gap)+len(item)>width:
            out.append((text,spans))
            text,spans,gap="",[],""
        spans.append((len(text)+len(gap),len(text)+len(gap)+len(item),group))
        text+=gap+item
    if text:
        out.append((text,spans))
    return out


def layout(rows, changes, width, show_all=False, collapsed=(), expanded=()):
    """[(tone, text, target)] for the pane. Tones: strip, heading, good, idle, bad,
    detail, note. target says what a click on the line acts on:
    ("strip", spans) · ("group", g) · ("row", (g, name)) · ("more", g) · None."""
    width=max(12,width)
    out=[("strip",text,("strip",spans)) for text,spans in strip_lines(rows,width)]
    stop=name_width(width)
    for group in groups_in(rows):
        items=[r for r in rows if r[0]==group]
        hidden=[r for r in items if r[2] in QUIET and not show_all]
        shown=[r for r in items if r not in hidden]
        closed=group in collapsed
        out.append(("","",None))
        title=f"{'▸' if closed else '▾'} {group.upper()} ({len(items)}) "
        out.append(("heading",fit(("── "+title).ljust(width,"─"),width),("group",group)))
        if closed:
            continue
        for _,name,state,detail in shown:
            key=(group,name)
            label=fit(name,stop-2).ljust(stop-2)
            head=f"● {label}  {state}"
            tone_=tone(state)
            if detail and len(head)+3+len(detail)<=width:
                out.append((tone_,head+"   "+detail,("row",key)))
                continue
            out.append((tone_,fit(head,width),("row",key)))
            parts=wrap(detail,max(1,width-4)) if detail else []
            if key not in expanded and len(parts)>2:
                parts=parts[:2]
                parts[-1]=fit(parts[-1]+" …",max(1,width-4))
            for part in parts:
                out.append(("detail","    "+part,("row",key)))
        if hidden:
            kinds=sorted({r[2].lower() for r in hidden})
            out.append(("note",fit(f"  + {len(hidden)} {'/'.join(kinds)}   click or A to show",width),("more",group)))
    if changes:
        out.append(("","",None))
        out.append(("heading",fit("── RECENT CHANGES ".ljust(width,"─"),width),None))
        for event in reversed(changes):
            for part in wrap(event,width):
                out.append(("detail",part,None))
    return out


def lines(rows, changes, width, show_all=False, collapsed=(), expanded=()):
    """[(tone, text)]: layout() without click targets."""
    return [(kind,text) for kind,text,_ in layout(rows,changes,width,show_all,collapsed,expanded)]


def hit(target, x):
    """The action for a click at column x on a line with this target."""
    if not target:
        return None
    kind,value=target
    if kind=="strip":
        return next((("jump",g) for x0,x1,g in value if x0<=x<x1),None)
    return {"group":"toggle","row":"expand","more":"show"}[kind],value


def row_pid(row):
    """The process id a row is about (an app using a sensor, a listening port, an outbound app), else None."""
    if row[0] not in ("Outbound","Telemetry","Listening","Screen")+SENSORS:
        return None
    match=re.search(r"\((\d+)\)",row[1])
    return int(match[1]) if match else None


def sockets(lsof):
    """[(protocol, local, remote, tcp state)] from `lsof -a -p PID -i -FpcnPTt`."""
    out,proto,name,status=[],"","",""
    def flush():
        if name:
            local,_,remote=name.partition("->")
            out.append((proto,local,remote,status))
    for line in lsof.splitlines():
        key,value=line[:1],line[1:]
        if key=="f":
            flush()
            proto,name,status="","",""
        elif key=="P":
            proto=value
        elif key=="n":
            name=value
        elif key=="T" and value.startswith("ST="):
            status=value[3:]
    flush()
    return out


def process_details(pid):
    from lucytop.jobs.metrics import optional
    info=optional("ps","-o","ppid=,user=,etime=,%cpu=,rss=,comm=","-p",str(pid)).split(None,5)
    if len(info)<6:
        return [("Process",f"{pid} has exited")]
    ppid,user,etime,cpu,rss,path=info
    parent=optional("ps","-o","comm=","-p",ppid).rsplit("/",1)[-1] or "?"
    found=[("PID",str(pid)),("Executable",path),("User",user),("Parent",f"{parent} ({ppid})"),
           ("Running for",etime),("CPU",cpu+"%"),("Memory",size(int(rss)*1024) if rss.isdigit() else rss)]
    socks=sockets(optional("lsof","-nP","-a","-p",str(pid),"-i","-FpcnPTt"))
    found.append(("Sockets",str(len(socks))))
    for proto,local,remote,status in socks:
        host,_,port=remote.rpartition(":")
        bare=host.strip("[]")
        name=HOSTNAMES.get(bare,bare)
        peer=f"{name}:{port}" if remote else "listening"
        reason=telemetry_reason(path.rsplit("/",1)[-1],name,port) if remote else ""
        found.append(("  "+proto," · ".join(filter(None,(f"{local} → {peer}",status,"telemetry: "+reason if reason else "")))))
    return found


def details(row):
    """[(label, value)] for the details panel, read fresh from the system."""
    from lucytop.jobs.metrics import optional
    group,name,state,detail=row
    found=[("Group",group),("Name",name.strip()),("State",state)]
    found+=[("",part) for part in detail.split(" · ") if part]
    pid=row_pid(row)
    if pid:
        found+=[("","")]+process_details(pid)
    elif group=="Wi-Fi":
        data=summary_fields(optional("ipconfig","getsummary",name))
        for key in ("SSID","BSSID","Security","IPv4","Router","InterfaceType","LinkStatusActive","NetworkID"):
            if key in data:
                found.append((key,data[key]))
        found.append(("DNS",", ".join(optional("networksetup","-getdnsservers","Wi-Fi").splitlines()) or "?"))
    elif group in ("Wired","VPN"):
        device=re.search(r"\((\w+)\)\s*$",name) or re.fullmatch(r"(utun\d+|ipsec\d+|ppp\d+)",name.strip())
        if device:
            found+=[("","")]+[("ifconfig",line.strip()) for line in optional("ifconfig",device[1]).splitlines()[1:]]
        elif group=="VPN":
            found+=[("","")]+[("scutil",line.strip()) for line in optional("scutil","--nc","status",name).splitlines() if line.strip()][:20]
    return found


CHANGED = "Changed since last reading — refreshed"


def live_state(row):
    """The row's state read now with the same probes the collector uses; None when it is gone."""
    group,name=row[0],row[1].strip()
    if group=="Wi-Fi":
        from lucytop.jobs.metrics import optional
        power=optional("networksetup","-getairportpower",name)
        if not re.search(r":\s*(On|Off)\b",power):
            return None  # the probe failed: unknown counts as changed
        found=wifi_rows({name:"Wi-Fi"},power,optional("ipconfig","getsummary",name))
    elif group=="VPN":
        found=vpn_rows(read("scutil","--nc","list"),read("ifconfig"))
    elif group=="Tailscale":
        cli=tailscale_cli()
        try:
            found=tailscale_rows(tailscale_status(cli)) if cli else []
        except (RuntimeError,ValueError) as exc:
            found=[("Tailscale",name,"Stopped" if "stopped" in str(exc).lower() else "Unavailable","")]
    else:
        return row[2]
    return next((r[2] for r in found if r[1].strip()==name or group=="Tailscale" and not r[1].startswith("  ")),None)


def rechecked(row, side, act):
    """Wrap act so it first re-reads the live state: when it no longer matches the stored row on the side the action
    depends on (side(state) is True for 'on'), it does nothing and says so."""
    def run():
        now=live_state(row)
        if now is None or side(now)!=side(row[2]):
            return CHANGED
        return act()
    return run


def actions(row):
    """[(key, label, run)] for a row. run() performs the action and returns a message.
    The pane asks y/n before running any of them. Toggles re-read the live state first (the row is a stored reading)."""
    group,name,state,_=row
    found=[]
    pid=row_pid(row)
    if pid:
        def signal_(sig,word):
            def run():
                import signal
                from lucytop.jobs.metrics import optional
                base=optional("ps","-o","comm=","-p",str(pid)).strip().rsplit("/",1)[-1].lower()
                shown=PID.sub("",name).strip().lower()
                first=(shown.split() or [""])[0]
                # The program's own name, not a parent folder: lsof may truncate it (prefix), and a version-named
                # binary (claude/versions/2.1.345) is shown as "claude 2.1.345".
                if not base or not first or not (base.startswith(first) or base in shown.split()):
                    return CHANGED  # exited, or the pid now belongs to another program
                os.kill(pid,getattr(signal,sig))
                return f"Sent {sig} to {pid}: {word}"
            return run
        found+=[("t","Stop process",signal_("SIGTERM","asked to quit")),("K","Force kill",signal_("SIGKILL","killed"))]   # K, as the Inspector's kill (B32: k is never kill)
    elif group=="Wi-Fi":
        turn="on" if state=="Off" else "off"
        found.append(("w",f"Turn Wi-Fi {turn}",rechecked(row,lambda s:s!="Off",
                      lambda:read("networksetup","-setairportpower",name.strip(),turn) or f"Wi-Fi turned {turn}")))
    elif group=="VPN" and not re.fullmatch(r"(utun|ipsec|ppp)\d+",name.strip()):
        verb="stop" if state=="Connected" else "start"
        found.append(("v",("Disconnect" if verb=="stop" else "Connect")+" VPN",rechecked(row,lambda s:s=="Connected",
                      lambda:read("scutil","--nc",verb,name) or f"VPN {name}: {verb} requested")))
    elif group=="Tailscale" and not name.startswith("  "):
        cli=tailscale_cli()
        verb="down" if state=="Running" else "up"
        if cli:
            found.append(("u",f"Tailscale {verb}",rechecked(row,lambda s:s=="Running",
                          lambda:read(cli,verb,timeout=20,env=tailscale_env()) or f"Tailscale {verb} done")))
    def copy():
        text="\n".join(f"{k}: {v}" if k else v for k,v in details(row))
        subprocess.run(["pbcopy"],input=text,text=True,check=True)
        return "Details copied to the clipboard"
    found.append(("c","Copy details",copy))
    return found


def stored(rows):
    """The full (group, name, state, detail) rows behind a stored connections reading."""
    return [tuple(r) for r in getattr(rows,"records",None) or []]


def snapshot(width=100, fresh=False, out=None, collect=True):
    """Print the stored connections reading with an "As of" line. Reads the store (lucy_plane.fetch), never probes
    here beside a live collector."""
    import lucytop.plane.readers as lucy_plane
    out=out or print
    got=lucy_plane.fetch([connections],fresh=fresh,collect=collect).get(connections)
    if got is None:
        out("As of unknown · no readings")
        return
    out(f"As of {time.strftime('%H:%M:%S',time.localtime(got.collected_at))} · oldest reading {max(0,int(time.time()-got.collected_at))}s old")
    rows=stored(got.rows)
    if not rows:
        out(f"Unavailable — {got.error or 'no rows'}")
        return
    for kind,text in lines(rows,[],width,True):
        out(text)


# Colour coding: (pattern, palette kind). Applied over already-drawn text, first match wins.
ACCENTS = [
    (re.compile(r"↑ [\d.]+ \w+/s"),"up"),
    (re.compile(r"↓ [\d.]+ \w+/s"),"down"),
    (re.compile(r"\b(ESTABLISHED|Connected|Running|Online|direct|Built-in|built-in|main)\b"),"good"),
    (re.compile(r"\b(LISTEN|default (output|input)( \+ input)?)\b"),"heading"),
    (re.compile(r"\b(CLOSE_WAIT|TIME_WAIT|SYN_SENT|FIN_WAIT_\d|relay \w+|login needed|discoverable|Location Services)\b"),"idle"),
    (re.compile(r"telemetry: .*|host matches “[^”]+”|"+"|".join(map(re.escape,sorted(
        set(TELEMETRY_PORTS.values())|set(TELEMETRY_PROCESSES.values()),key=len,reverse=True)))),"telemetry"),
    (re.compile(r"\b(Error|exited|Permission denied|No longer present.*)\b"),"bad"),
    (re.compile(r"\b(?:battery|L|R|case) (\d+)%"),"battery"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?:/\d+)?\b"),"address"),
]
GROUP_KIND = dict(CONF["group_kind"])


def accents(text, start=0):
    """[(x, length, kind)] spans to colour in text, from column `start`, without overlaps."""
    taken,out=[],[]
    for pattern,kind in ACCENTS:
        for m in pattern.finditer(text,start):
            a,b=m.span()
            if any(a<y and x<b for x,y in taken):
                continue
            if kind=="battery":
                level=int(m[1])
                kind="good" if level>=50 else "idle" if level>=20 else "bad"
            taken.append((a,b))
            out.append((a,b-a,kind))
    return sorted(out)


def detail_lines(found, width):
    """Wrap [(label, value)] into panel text lines."""
    out=[]
    for label,value in found:
        if not label and not value:
            out.append("")
            continue
        lead=fit(label,13).ljust(14) if label else " "*14
        parts=wrap(value,max(1,width-14)) or [""]
        out.append(lead+parts[0])
        out.extend(" "*14+part for part in parts[1:])
    return out


def bar(items, width):
    """[(key, label)] → bar text and [(x0, x1, key)] click spans."""
    text,spans=" ",[]
    for key,label in items:
        if len(text)+len(label)+3>width:
            break
        spans.append((len(text),len(text)+len(label)+2,key))
        text+=f"[{label}] "
    return text,spans


def stale_note(samples, gap=0):
    """" · 40s old" when the stored reading is older than collector.stale_factor x the longer of its interval and
    the gap seen between recent readings (a run's own probing time), so it never flickers in steady state."""
    age=samples.age(connections)
    limit=float(lucy_config.get("collector.stale_factor"))*max(float(samples.jobs[connections]),gap)
    if age is None or age<=limit:
        return ""
    return f" · {int(age)}s old" if age<60 else f" · {int(age//60)}m old"


def view(screen, read_key, return_focus=None, interval=CONF["refresh"]["interval"], samples=None, initial=None):
    """Live pane. Esc/q/Backspace close the details panel, then hand focus back.
    Opening never waits: it paints the stored reading at once (initial = (rows, collected_at) the caller already
    holds, the Home grid's on a zoom; else the store, read on the pool and polled every ui.busy.poll_ms until it is in)
    with a "refreshing…" mark until the collector's next reading lands (ui/busy.py past ui.busy.notice_ms).
    Mouse: wheel scrolls the region under the pointer; click a row to open its
    details and actions, a heading to fold it, a summary item to jump to its group,
    any [button] to press it. Keys: ↑↓ select, Enter details, PgUp/PgDn scroll."""
    palette={}
    if curses.has_colors() and "NO_COLOR" not in os.environ:
        try:
            curses.use_default_colors()
            background=-1
        except curses.error:
            background=curses.COLOR_BLACK
        for pair,(kind,color) in enumerate((("good",curses.COLOR_GREEN),("idle",curses.COLOR_YELLOW),
                                            ("bad",curses.COLOR_RED),("heading",curses.COLOR_CYAN),
                                            ("strip",curses.COLOR_CYAN),("up",curses.COLOR_MAGENTA),
                                            ("down",curses.COLOR_BLUE),("telemetry",curses.COLOR_YELLOW),
                                            ("net",curses.COLOR_CYAN),("device",curses.COLOR_BLUE),
                                            ("traffic",curses.COLOR_MAGENTA),("address",curses.COLOR_WHITE)),11):
            try:
                curses.init_pair(pair,color,background)
                palette[kind]=curses.color_pair(pair)
            except curses.error:
                pass
    palette["heading"]=palette.get("heading",0)|curses.A_BOLD
    palette["strip"]=palette.get("strip",0)|curses.A_BOLD
    palette["note"]=curses.A_DIM
    for kind in ("up","down","net","device","traffic","telemetry"):
        palette[kind]=palette.get(kind,0)|curses.A_BOLD
    palette["address"]=palette.get("address",0)|curses.A_DIM
    palette["gray"]=curses.A_DIM
    # Selected row: light text on a dark slate bar, not A_REVERSE (a white bar on dark terminals).
    palette["select"]=curses.A_BOLD|curses.A_UNDERLINE
    if curses.has_colors() and "NO_COLOR" not in os.environ:
        try:
            if curses.COLORS>=256:
                curses.init_pair(41,255,24)
            else:
                curses.init_pair(41,curses.COLOR_WHITE,curses.COLOR_BLUE)
            palette["select"]=curses.color_pair(41)|curses.A_BOLD
        except curses.error:
            pass
        try:
            curses.init_pair(40,240 if curses.COLORS>=256 else 8 if curses.COLORS>=16 else curses.COLOR_WHITE,
                             -1 if background==-1 else background)
            palette["gray"]=curses.color_pair(40)|(curses.A_DIM if curses.COLORS<16 else 0)
        except curses.error:
            pass
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    screen.keypad(False)
    screen.timeout(200)
    import lucytop.plane.readers as lucy_plane,lucytop.plane.journal as lucy_journal,lucytop.ui.busy as lucy_busy
    samples=lucy_plane.StoreSamples([connections],reader="connections") if samples is None else samples
    if initial:
        samples.seed(connections,*initial)
    busy=lucy_busy.Busy("reading connections")
    busy.start()
    waiting_since=samples.collected.get(connections)  # the reading shown when the refresh was asked; a newer one ends it
    polling=None           # the screen timeout in use (ui.busy.poll_ms until the first reading, then 200 ms)
    side=ThreadPoolExecutor(max_workers=2)  # details and actions, never blocking the sample loop
    seen=None              # the stored reading last shown (its rows object)
    gaps=deque(maxlen=5)
    taken_at=None   # seconds between recent readings, for the stale note
    rows,previous=[],None
    changes=deque(maxlen=40)
    stamp="sampling…"
    offset=0
    paused=show_all=False
    collapsed,expanded=set(),set()
    selected=None          # (group, name) of the highlighted row
    panel=None             # the row shown in the details panel
    found,fetch,fetched=[],None,""
    panel_offset=0
    confirm=None           # (label, run) awaiting y/n
    job,message=None,""
    acted=None             # (label, target) of the confirmed action job runs, for the journal
    fresh_selection=False
    def open_panel(row):
        nonlocal panel,fetch,panel_offset,confirm,message
        if panel is None or panel[:2]!=row[:2]:
            panel_offset=0
            message=""
        panel,confirm=row,None
        fetch=side.submit(details,row)
    try:
        # 1000 clicks, 1002 drags (some terminals only report wheel with it), 1006 SGR coordinates.
        os.write(1,b"\x1b[?1000h\x1b[?1002h\x1b[?1006h")
        while True:
            samples.tick()
            reading=samples.values.get(connections)
            if busy.active and reading is not None and samples.collected.get(connections)!=waiting_since:
                busy.stop()
            poll=200 if reading is not None else int(lucy_config.get("ui.busy.poll_ms"))
            if poll!=polling:
                polling=poll
                screen.timeout(poll)
            if reading is not None and reading is not seen and not paused:
                seen=reading
                rows=stored(reading) or [("Probe","Collection","Error","the stored reading has no rows")]
                last,taken=taken_at,samples.collected.get(connections)
                taken_at=taken
                if last and taken:
                    gaps.append(taken-last)
                stamp=time.strftime("%H:%M:%S",time.localtime(taken)) if taken else "?"
                changes.extend(track(previous,rows,stamp))
                previous=rows
                if panel and not confirm and (fetch is None or fetch.done()):
                    current=next((r for r in rows if r[:2]==panel[:2]),None)
                    if current:
                        open_panel(current)
                    else:
                        message="No longer present in the latest sample"
            if fetch and fetch.done():
                try:
                    found=fetch.result()
                except Exception as exc:
                    found=[("Error",str(exc))]
                fetch,fetched=None,time.strftime("%H:%M:%S")
            if job and job.done():
                try:
                    said=str(job.result()).strip().splitlines()[0]
                    message=said if said==CHANGED else "✓ "+said
                except Exception as exc:
                    message="✗ "+(str(exc).splitlines()[0] if str(exc) else type(exc).__name__)
                if acted:
                    lucy_journal.action("Connections",f"{acted[0]} → {message}",acted[1],ok=message.startswith("✓"))
                job=acted=None
                samples.due.clear()  # ask the collector for a new reading now
                waiting_since=samples.collected.get(connections)
                busy.stop()
                busy.start()
            height,width=screen.getmaxyx()
            body=(layout(rows,list(changes),width-1,show_all,collapsed,expanded) if rows
                  else [("note",samples.rows(connections)[0][1].replace("Sampling…","Sampling connections…"),None)])
            # The details panel takes the lower part of the screen, or all of it when short.
            split=height-1
            if panel:
                split=1+max(4,(height-2)*45//100) if height>=16 else 1
            room=max(0,split-1)
            offset=max(0,min(offset,len(body)-max(1,room)))
            keys=list(dict.fromkeys(t[1] for _,_,t in body if t and t[0]=="row"))
            if selected and selected in keys and room:
                line=next(n for n,(_,_,t) in enumerate(body) if t==("row",selected))
                if fresh_selection:
                    offset=min(max(offset,line-room+1),line)
            fresh_selection=False
            screen.erase()
            def put(y,text,style=0):
                if 0<=y<height and width>1:
                    try:
                        screen.addnstr(y,0,fit(text,width-1),width-1,style)
                    except curses.error:
                        pass
            def at(y,x,text,style=0):
                if 0<=y<height and 0<=x<width-1:
                    try:
                        screen.addnstr(y,x,text,width-1-x,style)
                    except curses.error:
                        pass
            def chip(kind):
                return palette.get(kind,0)|curses.A_BOLD
            live="PAUSED" if paused else ("SAMPLING" if reading is None else f"LIVE {interval}s")
            title=" ◆ CONNECTIONS "
            at(0,0,title,chip("heading"))
            x=len(title)+1
            old=stale_note(samples,max(gaps,default=0))
            pending=busy.text("refreshing…") if not paused else ""
            for text,style in ((f" {live} ",chip("idle" if paused else "good")),(f" {stamp}{old} ",chip("idle") if old else palette["gray"]),
                               (f" {pending} " if pending else "",chip("idle") if "slow" in pending else palette["gray"]),
                               (f" ↓{offset} " if offset else "",palette["gray"])):
                if text:
                    at(0,x,text,style)
                    x+=len(text)+1
            stop=name_width(width-1)
            def paint(y,x,n,style):
                n=min(n,width-1-x)
                if 0<n and 0<=x:
                    try:
                        screen.chgat(y,x,n,style)
                    except curses.error:
                        pass
            for i,(kind,text,target) in enumerate(body[offset:offset+room]):
                if selected and target==("row",selected) and kind!="strip":
                    # One solid selection style; OR-ing it with colour pairs garbles colours.
                    put(i+1,text.ljust(width-1),palette["select"])
                    continue
                extra=0
                if kind=="strip":
                    # Each summary item in its own state colour.
                    put(i+1,text,curses.A_BOLD)
                    for x0,x1,group in target[1]:
                        lead=next((t for g,_,t in summary(rows) if g==group),"idle")
                        paint(i+1,x0,x1-x0,palette.get(lead,0)|curses.A_BOLD)
                    continue
                if kind=="heading":
                    group=target[1] if target else ""
                    put(i+1,text,palette["gray"])
                    label=text[2:].split(" ─",1)[0]+" "
                    at(i+1,2,label,chip(GROUP_KIND.get(group,"heading"))|extra)
                    continue
                if kind=="detail":
                    put(i+1,text,extra)
                    for x,n,accent in accents(text):
                        paint(i+1,x,n,palette.get(accent,0)|extra)
                    continue
                if kind not in ("good","idle","bad"):
                    put(i+1,text,palette.get(kind,0)|extra)
                    continue
                # Name in bold, dot and state in the state colour, detail accents.
                put(i+1,text,extra)
                word=text[stop+2:].split("   ")[0]
                paint(i+1,2,stop-2,curses.A_BOLD|extra)
                for x,n,bold in ((0,1,0),(stop+2,len(word),curses.A_BOLD)):
                    paint(i+1,x,n,palette.get(kind,0)|bold|extra)
                for x,n,accent in accents(text,stop+2+len(word)):
                    paint(i+1,x,n,palette.get(accent,0)|extra)
            panel_room=0
            if panel:
                group,name,pstate,_=panel
                put(split,"━"*(width-1),palette.get(GROUP_KIND.get(group,"heading"),0)|curses.A_BOLD)
                x=1
                for text,style in ((f" ◆ DETAILS · {group.upper()} ",chip(GROUP_KIND.get(group,"heading"))),
                                   (f" {pstate} ",chip(tone(pstate))),(f" {fit(name.strip(),40)} ",curses.A_BOLD),
                                   (" reading… " if fetch else f" read {fetched} ",palette["gray"])):
                    if x+len(text)<width-1:
                        at(split,x,text,style)
                        x+=len(text)+1
                text=detail_lines(found,width-1) if found else ["Reading details…"]
                panel_room=max(1,height-split-2-(1 if message else 0))
                panel_offset=max(0,min(panel_offset,len(text)-panel_room))
                for i,line in enumerate(text[panel_offset:panel_offset+panel_room]):
                    put(split+1+i,line)
                    paint(split+1+i,0,14,palette.get("heading",0) if line[:14].strip() else 0)
                    for x,n,accent in accents(line,14):
                        paint(split+1+i,x,n,palette.get(accent,0))
                if message:
                    put(height-2,message,palette.get("bad" if message.startswith("✗") else "good",0)|curses.A_BOLD)
            from lucytop.core.text import draw_chips
            danger={"t","K"}
            def key_style(action):
                return chip("bad" if action in danger or action=="y" else "idle" if action in ("w","v","u") else "heading")
            if confirm:
                question=f" ⚠ {fit(confirm[0],max(10,width-30))}? "
                at(height-1,0,question,chip("bad"))
                spans=draw_chips(at,height-1,[("Y","yes","y"),("N","no","n")],width-1,key_style,palette["gray"],len(question)+1)
                menu=[]
            elif panel:
                menu=actions(panel)
                spans=draw_chips(at,height-1,[(k.upper(),label,k) for k,label,_ in menu]+[("Esc","close","\x1b")],
                                 width-1,key_style,palette["gray"],0)
            else:
                menu=[]
                spans=draw_chips(at,height-1,[("A","hide idle" if show_all else "show all","a"),("R","refresh","r"),
                                 ("Space","resume" if paused else "hold"," "),("E","expand","e"),   # B39: Space holds (one meaning); F12 pauses
                                 ("Enter","details","\r"),("Esc","back","\x1b")],width-1,key_style,palette["gray"],0)
            screen.refresh()
            try:
                key=read_key(screen)
            except curses.error:
                continue
            if key is None or key==curses.KEY_RESIZE:
                continue
            if isinstance(key,tuple) and key[0]=="mouse":
                _,button,x,y=key
                in_panel=panel and y>=split
                if button in (64,65):
                    step=lucy_scroll.rows(key,3)
                    if in_panel:
                        panel_offset=max(0,panel_offset+step)
                    else:
                        offset+=step
                    continue
                if button!=0:
                    continue
                if y==height-1:
                    key=next((k for x0,x1,k in spans if x0<=x<x1),None)
                    if key is None:
                        continue
                elif 1<=y<=room and offset+y-1<len(body) and not confirm:
                    action=hit(body[offset+y-1][2],x)
                    if action:
                        verb,value=action
                        if verb=="toggle":
                            collapsed^={value}
                        elif verb=="expand":
                            selected=value
                            row=next((r for r in rows if r[:2]==value),None)
                            if row:
                                open_panel(row)
                        elif verb=="show":
                            show_all=True
                        elif verb=="jump":
                            collapsed.discard(value)
                            offset=next((n for n,(_,_,t) in enumerate(layout(rows,list(changes),width-1,show_all,collapsed,expanded))
                                         if t==("group",value)),offset)
                    continue
                else:
                    continue
            if confirm:
                if key in ("y","Y"):
                    job=side.submit(confirm[1])
                    acted=(confirm[0],{"group":panel[0],"name":panel[1].strip()} if panel else None)
                    message="Working…"
                    confirm=None
                elif key in ("n","N","\x1b","q","Q"):
                    lucy_journal.action("Connections",f"{confirm[0]} cancelled")
                    confirm,message=None,"Cancelled"
                continue
            if panel:
                chosen=next((m for m in menu if key in (m[0],m[0].upper())),None)
                if chosen:
                    confirm=(f"{chosen[1]} — {panel[1].strip()}",chosen[2])
                    continue
                if key in ("q","Q","\x1b",curses.KEY_BACKSPACE,"\x7f","\b"):
                    panel,found,message=None,[],""
                    continue
                if key in (curses.KEY_PPAGE,curses.KEY_NPAGE):
                    panel_offset=max(0,panel_offset+(panel_room if key==curses.KEY_NPAGE else -panel_room))
                    continue
            if key in ("q","Q","\x1b",curses.KEY_BACKSPACE,"\x7f","\b"):
                if return_focus:
                    return_focus()
                    continue
                return ""
            if key in ("a","A"):
                show_all=not show_all
            elif key in ("r","R","f","F"):
                paused=False
                samples.due.clear()
                waiting_since=samples.collected.get(connections)
                busy.stop()
                busy.start()
            elif key==" ":
                paused=not paused
            elif key in ("e","E"):
                everything={(r[0],r[1]) for r in rows}
                expanded=set() if expanded>=everything else everything
            elif key in ("\r","\n",curses.KEY_ENTER):
                row=next((r for r in rows if r[:2]==selected),None)
                if row:
                    open_panel(row)
            elif key in (curses.KEY_UP,"k",curses.KEY_DOWN,"j") and keys:
                step=-1 if key in (curses.KEY_UP,"k") else 1
                at=keys.index(selected) if selected in keys else (-1 if step>0 else len(keys))
                selected=keys[max(0,min(len(keys)-1,at+step))]
                fresh_selection=True
                if panel:
                    row=next((r for r in rows if r[:2]==selected),None)
                    if row:
                        open_panel(row)
            elif key in ("g",curses.KEY_HOME):
                offset=0
            elif key in ("G",curses.KEY_END):
                offset=10**6
            else:
                offset+={curses.KEY_PPAGE:-room,curses.KEY_NPAGE:room}.get(key,0)
    finally:
        os.write(1,b"\x1b[?1006l\x1b[?1002l\x1b[?1000l")
        samples.pool.shutdown(wait=False,cancel_futures=True)
        side.shutdown(wait=False,cancel_futures=True)
