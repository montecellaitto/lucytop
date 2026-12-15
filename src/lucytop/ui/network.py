"""Network detail tables from macOS ifconfig and LucyTop socket samples."""
import re
from functools import lru_cache
from lucytop.ui.services import tables, render_tables, program_name
from lucytop.core.config import load
from lucytop.core.text import wrap

ROLES = load("config/data/network.yaml")["roles"]
REACH = load("config/data/network.yaml").get("reach") or {}   # B62: who can reach a TCP listener, in words


def interfaces(raw,hardware,default):
    ports=dict((dev,title) for title,dev in re.findall(
        r"Hardware Port: (.+)\nDevice: (\S+)",hardware))
    devices,addresses,links=[],[],[]
    blocks=re.split(r"(?m)^(?=[\w.-]+: flags=)",raw)
    for block in blocks:
        header=re.match(r"([\w.-]+): flags=\w+<([^>]*)>",block)
        if not header:
            continue
        name,flags=header.groups()
        def field(pattern):
            match=re.search(pattern,block,re.M)
            return match[1].strip() if match else ""
        state=field(r"^\s*status: (.+)") or ("up" if "UP" in flags.split(",") else "down")
        role=ports.get(name) or ROLES.get(re.sub(r"\d+$","",name),"Unknown")
        mac=field(r"\bether (\S+)")
        if mac=="02:00:00:00:00:00":
            mac="Masked"
        devices.append((name,state,field(r"\bmtu (\d+)") or "—",mac or "—",role))
        links.append((name,field(r"^\s*media: (.+)") or "—",flags.replace(",",", ") or "—",
                      ", ".join(re.findall(r"(?m)^\s*member: (\S+)",block)) or "—"))
        for kind,ip,rest in re.findall(r"(?m)^\s*(inet6?)\s+(\S+)(.*)$",block):
            mask=re.search(r"\b(?:netmask|prefixlen) (\S+)",rest)
            prefix=mask[1] if mask else "—"
            if re.fullmatch(r"0x[0-9a-fA-F]{8}",prefix):
                prefix=str(bin(int(prefix,16)).count("1"))
            broadcast=re.search(r"\bbroadcast (\S+)",rest)
            attrs=[a for a in rest.split() if a in ("temporary","dynamic","secured","autoconf","deprecated","tentative")]
            addresses.append((name,"IPv6" if kind=="inet6" else "IPv4",ip,
                              "/"+prefix if prefix.isdigit() else prefix,
                              broadcast[1] if broadcast else "—"," ".join(attrs) or "—"))
    order={row[0]:i for i,row in enumerate(sorted(devices,key=lambda r:(r[0]!=default,r[1]!="active",r[1]!="up")))}
    return [sorted(group,key=lambda row:order[row[0]]) for group in (devices,addresses,links)]


@lru_cache(maxsize=2)
def display(rows,width):
    data=dict(rows)
    devices,addresses,links=interfaces(data.get("ifconfig",""),data.get("Hardware ports",""),data.get("Interface"))
    summary=[(k,data[k],desc) for k,desc in (
        ("Interface","Default IPv4 route"),("Gateway","Next hop for the default route"),
        ("DNS","Servers for name lookups"),("TCP owners","Processes with listening TCP sockets"),
        ("UDP sockets","Visible UDP sockets"),("Sockets","Socket collection error"),
        ("network","Route collection"),("interface_details","Interface collection")) if k in data]
    enabled={name:("Up" if "UP" in flags.split(", ") else "Down") for name,media,flags,members in links}
    configs=[(name,enabled[name],state if state not in ("up","down") else "—",mtu,mac,role)
             for name,state,mtu,mac,role in devices]
    adapters=adapter_table(data,devices,links)
    groups=[("Hardware adapters",("Device","Link","Hardware MAC","Current MAC","Adapter / bridge"),adapters),
            ("Routing & sockets",("Field","Value","Description"),summary),
            ("Interfaces · ifconfig",("Device","Admin","Link","MTU","MAC","Basic function"),configs),
            ("IP addresses",("Device","Family","IP","Prefix","Broadcast","Attributes"),addresses)]
    settings=[(k,data[k],desc) for k,desc in (
        ("App firewall","macOS incoming application firewall"),
        ("Block all","Block nonessential incoming connections"),
        ("Stealth","Limit replies to unsolicited probes"),
        ("Allow built-in","Automatically allow signed built-in software"),
        ("Allow downloaded","Automatically allow downloaded signed software"),
        ("App rules","Configured application entries"),
        ("PF","Separate packet filter status"),
        ("firewall","Firewall collection")) if k in data]
    apps=[(k[9:],v) for k,v in rows if k.startswith("App rule ")]
    pf=[(str(i),rule) for i,rule in enumerate((v for k,v in rows if k=="PF rule"),1)]
    groups.extend([("Firewall settings",("Setting","State","Description"),settings),
                   ("Configured app rules",("Action","Program","Application path"),[(action,program_name(path),path) for action,path in apps] or [("—","—","No configured entries" if data.get("App rules")=="0" else data.get("App rules","Sampling…"))]),
                   ("PF main rules",("No.","Rule"),pf or [("—",data.get("PF rules","Sampling…"))])])
    groups.extend(group for group in tables(rows) if group[0]=="TCP listeners")
    groups.extend([("TCP by user",("User","Activity"),[tuple(v.split(" · ",1)) for k,v in rows if k=="TCP by user"]),
                   ("Link details",("Device","Media","Flags","Members"),links),
                   ("Reading the tables",("Field","Description"),[
                       ("active","The interface reports an active link."),
                       ("Admin","Up means enabled. Link shows reported connectivity when available."),
                       ("MTU","Maximum packet size in bytes on this interface."),
                       ("MAC","Link-layer address currently assigned to the interface."),
                       ("Prefix","Number of network bits in the address mask."),
                       ("All","Wildcard bind on the socket family. Firewall rules still apply."),
                       ("Local","Loopback address on this Mac."),
                       ("Bound","A specific non-loopback address. See IP in TCP listeners."),
                       ("LISTEN","Waiting for TCP connections on the listed local address."),
                       ("*","Bound to all local addresses in the socket family."),
                       ("fe80::","IPv6 link-local address. The % suffix identifies the interface.")])])
    order=("Routing & sockets","Hardware adapters","Firewall settings","TCP listeners","TCP by user",
           "Configured app rules","PF main rules","Interfaces · ifconfig","IP addresses",
           "Link details","Reading the tables")
    groups.sort(key=lambda group:order.index(group[0]))
    lines=render_tables(groups,width)
    if devices:
        lines.extend([("",""),("── RAW IFCONFIG ".ljust(width,"─"),"")])
        for line in data["ifconfig"].splitlines():
            lines.extend(("row",part) for part in wrap(line.expandtabs(4),width))
    return lines


def switch(text):
    match=re.search(r"\b(enabled|disabled|on|off)\b",text,re.I)
    if not match:
        return "Unavailable"
    return "On" if match[1].lower() in ("enabled","on") else "Off"


def app_rules(text):
    rules=[]
    for record in re.split(r"(?m)^\s*\d+\s*[:)]\s*",text)[1:]:
        parts=record.strip().splitlines()
        if not parts:
            continue
        path=parts[0].strip()
        action=" ".join(parts[1:]).strip().lstrip(":").strip()
        rules.append((action or "Unknown",path))
    if not rules and re.search(r"number of apps\s*=\s*0\b",text,re.I):
        return []
    return rules or None


def firewall_rows(read,read_pf=None):
    fw="/usr/libexec/ApplicationFirewall/socketfilterfw"
    rows=[(label,switch(read(fw,flag))) for label,flag in (
        ("App firewall","--getglobalstate"),("Block all","--getblockall"),("Stealth","--getstealthmode"))]
    signed=read(fw,"--getallowsigned").splitlines()
    for kind in ("built-in","downloaded"):
        rows.append(("Allow "+kind,switch(next((s for s in signed if kind in s.lower()),""))))
    rules=app_rules(read(fw,"--listapps"))
    rows.append(("App rules",str(len(rules)) if rules is not None else "Unavailable"))
    rows.extend(("App rule "+action,path) for action,path in rules or [])
    pf=read("/sbin/pfctl","-s","info")
    rows.append(("PF",switch(next((s for s in pf.splitlines() if s.startswith("Status:")),""))))
    try:
        raw=(read_pf or read)("/sbin/pfctl","-sr")
    except (OSError,RuntimeError,TimeoutError) as exc:
        return rows+[("PF rules",str(exc))]
    rows.extend(("PF rule",line) for line in raw.splitlines() if line.strip())
    if not raw.strip():
        rows.append(("PF rules","No output or insufficient access"))
    return rows


@lru_cache(maxsize=4)
def overview(raw,hardware,default):
    devices,addresses,_=interfaces(raw,hardware,default)
    ips={r[0]:r[2]+r[3] for r in reversed(addresses) if r[1]=="IPv4"}
    return tuple((name,"  ".join(filter(None,(state,ips.get(name,""))))) for name,state,*_ in devices)


@lru_cache(maxsize=4)
def dashboard(rows,width):
    """Keep the route and totals visible before the scrollable lists."""
    from lucytop.ui.services import format_table
    from ipaddress import ip_address
    data=dict(rows)
    devices=overview(data.get("ifconfig",""),data.get("Hardware ports",""),data.get("Interface"))
    default=data.get("Interface","—")
    lines=[]
    def add(text,style="row"):
        lines.extend((style,part) for part in wrap(text,width))
    def heading(title):
        lines.append((("── "+title+" ").ljust(width,"─")[:width],""))
    def get(key):
        return data.get(key,"…")
    def pair(key,value):
        add(key.ljust(10)+value)
    route=dict(devices).get(default,data.get(default+" IPv4",""))
    active=next(((name,value) for name,value in devices if value.startswith("active  ")),None)
    if route:
        add(default+"  "+route,"primary")
    elif active:
        add("  ".join(active),"primary")
    else:
        pair("Route",default)
    pair("Gateway",get("Gateway"))
    dns=get("DNS").split(", ")
    pair("DNS",dns[0]+(f"  +{len(dns)-1}" if len(dns)>1 else ""))
    pair("Firewall",get("App firewall")+"   PF "+get("PF"))
    configs,_,links=interfaces(data.get("ifconfig",""),data.get("Hardware ports",""),default)
    adapters=adapter_table(data,configs,links)
    if adapters:
        heading("HARDWARE ADAPTERS")
        lines.extend(format_table(("Device","Link","Hardware MAC"),[r[:3] for r in adapters],width))
    grouped={}
    endpoints=set()
    for key,value in rows:
        if not re.fullmatch(r"TCP \d+",key):
            continue
        process,_,bindings,*_=value.split(" · ")
        for binding in bindings.split(", "):
            host,_,port=binding.rpartition(":")
            try:
                local=ip_address(host.strip("[]").split("%")[0]).is_loopback
            except ValueError:
                local=False
            scope="All" if host in ("*","0.0.0.0","[::]","::") else "Local" if local else "Bound"
            grouped.setdefault((scope,process),set()).add(port)
            endpoints.add(binding)
    if "TCP owners" in data:
        pair("Sockets",f"{len(endpoints)} TCP binds   {get('UDP sockets')} UDP")
    else:
        pair("Sockets","Unavailable" if "Sockets" in data else "Sampling…")
    if grouped:
        heading("TCP LISTENERS")
        def number(port):
            return int(port) if port.isdigit() else 65536
        # B62: who can reach each listener, in words (network.yaml reach); reachable from your network first, in the
        # warning colour (key "exposed"), this Mac only after
        reach=REACH
        word=lambda scope:str(reach.get(scope,scope))
        records=[(word(scope),name,", ".join(sorted(ports,key=number))) for (scope,name),ports in
                 sorted(grouped.items(),key=lambda item:(item[0][0]=="Local",item[0][0],item[0][1].lower()))]
        exposed={word("All"),word("Bound")}
        start=len(lines)
        if width<40:
            add(str(reach.get("header","Bind"))[:7].ljust(8)+"Process / ports","header")
            for scope,name,ports in records:
                key="exposed" if scope in exposed else "row"
                add(scope,key)
                if len(name)+len(ports)+4<=width:
                    add("  "+name+"  "+ports,key)
                else:
                    add("  "+name,key)
                    for part in wrap(ports,max(1,width-4)):
                        add("    "+part,key)
        else:
            lines.extend(format_table((str(reach.get("header","Bind")),"Process","Ports"),records,width))
            current="row"
            for i in range(start,len(lines)):   # a record's first line names its reach; its wrapped lines follow it
                key,text=lines[i]
                if key=="header":
                    continue
                if text[:1].strip():
                    current="exposed" if any(str(text).startswith(e) for e in exposed) else "row"
                lines[i]=(current,text)
    heading("FIREWALL")
    for label in ("App rules","Block all","Stealth"):
        pair(label,get(label))
    if devices:
        heading("INTERFACES")
        configs=interfaces(data.get("ifconfig",""),data.get("Hardware ports",""),default)[0]
        macs={row[0]:row[3] for row in configs}
        records=[]
        for name,value in devices:
            state,_,ip=value.partition("  ")
            records.append((name,state,ip or "—",macs[name]))
        lines.extend(format_table(("Device","State","IPv4 / prefix","Current MAC"),records,width))
    return lines


def hardware_rows(registry,ports):
    """Associate controller addresses only with their own BSD device."""
    labels=dict((dev,title) for title,dev in re.findall(r"Hardware Port: (.+)\nDevice: (\S+)",ports))
    result=[]
    for block in re.split(r"(?m)^\+-o ",registry):
        names=re.findall(r'"BSD Name" = "([\w.-]+)"',block)
        mac=re.search(r'"IOMACAddress" = <([\da-fA-F]{12})>',block)
        if len(names)!=1 or not mac:
            continue
        name=names[0]
        driver=block.split()[0]
        role=labels.get(name)
        if not role and "Thunderbolt" in driver:
            role="Thunderbolt IP port"
        elif not role and "USBDeviceNCM" in driver:
            role="USB NCM"
        result.append(("Hardware "+name,bytes.fromhex(mac[1]).hex(":")))
        if role:
            result.append(("Adapter "+name,role))
    return result


def adapter_table(data,devices,links):
    current={name:(state,mac,role) for name,state,_,mac,role in devices}
    members={member:bridge for bridge,_,_,names in links for member in names.split(", ") if member!="—"}
    names={k.split()[1] for k in data if k.startswith("Hardware ") and k!="Hardware ports"}
    names.update(name for name in current if re.fullmatch(r"(en|bridge)\d+",name))
    result=[]
    for name in sorted(names,key=lambda n:(n!=data.get("Interface"),re.sub(r"\d+$","",n),int(re.search(r"\d+$",n)[0]) if re.search(r"\d+$",n) else 0)):
        state,mac,role=current.get(name,("Not listed","—","—"))
        role=data.get("Adapter "+name,role)
        if name in members:
            role+=" / "+members[name]
        result.append((name,state,data.get("Hardware "+name,"—"),mac,role))
    return result
