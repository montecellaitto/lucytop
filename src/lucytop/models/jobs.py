"""Model-server discovery and the collector jobs model_servers and model_list (state jobs, rows keyed by identity:
`Server · <id>` and `<server> · <model>`, the full data in their .records), plus state(db), the data API of the
Models·GPU section (design 28 §2.2 #4): read from the store's latest readings, never probed by a reader.

Discovery probes, never assumes: the HTTP bases of config/data/llm_providers.yaml, models.extra_ports on loopback, and
the listening TCP sockets read now (one bounded lsof, loopback 127.0.0.1/::1 included): a registry or extra port gains
its listener's pid, and a process whose name matches models.process_names is probed on its own port. Each
candidate is identified from its replies (servers.identify) on its own thread, every request bounded by
models.probe_timeout and all of them together by models.discover_seconds. A server that does not answer is a "down"
row, never a job error."""
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import urlsplit

import lucytop.core.config as lucy_config
import lucytop.jobs.metrics as lucy_metrics
import lucytop.models.servers as servers
import lucytop.plane.store as lucy_store

GIB = 1 << 30
PORT = re.compile(r"\bport (\d+)\b")
PROCESS = re.compile(r"^(.*) \((\d+)\)$")


def _entries():
    """The registry's HTTP model servers: [{id, api, base}] (read-only; tests point them at fakes)."""
    import lucytop.llm.gateway as lucy_llm
    return [{"id": e["id"], "api": e["api"], "base": e["base"]} for e in lucy_llm.registry() if e.get("kind") == "http"]


def _port(base):
    parts = urlsplit(base)
    return parts.port or (443 if parts.scheme == "https" else 80)


def _local(base):
    return (urlsplit(base).hostname or "") in ("127.0.0.1", "localhost", "::1")


LSOF_SECONDS = 3   # bound on the one listening-sockets read per discovery (as actions._listens)
WILDCARD = ("*", "0.0.0.0", "::", "[::]", "[*]", "")


def _host(host):
    """The host to probe for a socket bound to host: loopback for a wildcard or 127.x, [::1] for an IPv6-loopback-only
    socket, else the one address it is bound to."""
    host = host.split("%", 1)[0]
    if host in WILDCARD or host.startswith("127.") or host == "localhost":
        return "127.0.0.1"
    bare = host.strip("[]")
    return f"[{bare}]" if ":" in bare else bare


def sockets():
    """[(command, pid, host, port)] of every listening TCP socket, loopback (127.0.0.1, ::1) included: one lsof read
    (ss where there is no lsof) bounded by LSOF_SECONDS; [] when neither answers in time (discovery loses only this
    source). The connections job's Listening rows leave loopback out, so they cannot serve here."""
    import lucytop.jobs.connections as lucy_connections
    try:
        if shutil.which("lsof"):
            records = lucy_connections.lsof_records(
                lucy_metrics.command("lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fpcn", timeout=LSOF_SECONDS))
        elif shutil.which("ss"):
            records = lucy_connections.ss_records(lucy_metrics.command("ss", "-Htnp", "state", "listening",
                                                                       timeout=LSOF_SECONDS))
        else:
            return []
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return []
    out = []
    for pid, cmd, name in records:
        host, _, port = str(name).rpartition(":")
        if port.isdigit() and pid:
            out.append((str(cmd), int(pid), _host(host), int(port)))
    return out


def _named(cmd, names):
    """A process name matches a models.process_names entry at the start of a word (so lms never matches helms)."""
    return any(re.search(r"(?:^|[^a-z0-9])"+re.escape(n), cmd.casefold()) for n in names)


def listening(db=None):
    """[(command, pid, port, host)] of listening processes matching models.process_names, loopback sockets included
    (sockets()); db is unused and kept for callers."""
    names = [str(n).casefold() for n in lucy_config.get("models.process_names") or [] if str(n).strip()]
    return [(cmd, pid, port, host) for cmd, pid, host, port in sockets() if names and _named(cmd, names)]


def candidates(db=None):
    """[{id, api, base, pid?}]: registry entries, then extra ports, then listening processes; one per local port."""
    out, ports = [], {}
    def add(entry):
        port = _port(entry["base"]) if _local(entry["base"]) else None
        if port is not None and port in ports:
            return ports[port]
        out.append(entry)
        if port is not None:
            ports[port] = entry
        return entry
    for e in _entries():
        add(e)
    for p in lucy_config.get("models.extra_ports") or []:
        add({"id": f"port-{int(p)}", "api": None, "base": f"http://127.0.0.1:{int(p)}"})
    try:
        found = sockets()
    except Exception:   # an unreadable socket list loses only this source
        found = []
    names = [str(n).casefold() for n in lucy_config.get("models.process_names") or [] if str(n).strip()]
    for cmd, pid, host, port in found:   # a known port (registry, extra) gains its listener's pid, whatever its name
        if port in ports:
            ports[port].setdefault("pid", pid)
    for cmd, pid, host, port in found:
        if port not in ports and names and _named(cmd, names):
            slug = re.sub(r"[^a-z0-9]+", "-", cmd.casefold()).strip("-") or "server"
            add({"id": f"{slug}-{port}", "api": None, "base": f"http://{host}:{port}"}).setdefault("pid", pid)
    return out


def _identify(entry):
    a = servers.identify(entry)
    s = dict(a.server or a.probe())
    if entry.get("pid"):
        s["pid"] = entry["pid"]
    return s, a


def found(db=None):
    """[(Server, adapter)] for every candidate, probed in parallel; one still probing after models.discover_seconds
    is down ("no answer in time") and its adapter None."""
    entries = candidates(db)
    if not entries:
        return []
    pool = ThreadPoolExecutor(max_workers=min(8, len(entries)), thread_name_prefix="lucytop-models")
    try:
        futures = [pool.submit(_identify, e) for e in entries]
        wait(futures, timeout=float(lucy_config.get("models.discover_seconds")))
        out = []
        for e, f in zip(entries, futures):
            if f.done() and f.exception() is None:
                out.append(f.result())
            else:
                why = "no answer in time" if not f.done() else f"{type(f.exception()).__name__}: {f.exception()}"
                out.append((lucy_store.mask({"id": e["id"], "kind": e.get("api") or "unknown", "base": e["base"], "version": None,
                                             "up": False, "caps": [], "error": why, **({"pid": e["pid"]} if e.get("pid") else {})}), None))
        return out
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def discover(db=None) -> list:
    """Every candidate server's probe: [Server]."""
    return [s for s, _ in found(db)]


def _size(n):
    return "?" if not n else f"{n/GIB:.1f} GB"


def not_running(text, base=""):
    """B66: an optional server nothing runs ("no server at <base> (ConnectionRefusedError)") in plain words
    (models.not_running), else None."""
    import re
    from string import Template
    got = re.match(r"(?:\S+: )?no server at (\S+)", str(text or ""))
    if not got:
        return None
    return Template(str(lucy_config.get("models.not_running"))).safe_substitute(base=base or got.group(1))


def server_value(s):
    if not s["up"]:
        return not_running(s.get("error"), s["base"]) or f"down · {s['base']} · {s.get('error') or 'no answer'}"
    parts = [f"up · {s['kind']}"+(f" {s['version']}" if s.get("version") else ""), s["base"],
             "caps "+(",".join(s["caps"]) or "none")]
    if s.get("pid"):
        parts.append(f"pid {s['pid']}")
    if s.get("slots"):
        parts.append(f"slots {s['slots'].get('total')} ({s['slots'].get('busy')} busy)")
    if s.get("error"):
        parts.append(s["error"])
    return " · ".join(parts)


def model_servers():
    """Rows `Server · <id>` (up/down, kind, version, base, caps, pid); .records the Server dicts."""
    got = discover()
    return lucy_store.Records([(f"Server · {s['id']}", server_value(s)) for s in got], got)


def model_value(m):
    parts = [_size(m.get("size")), m.get("quant") or "?", m.get("family") or "?", f"ctx {m['ctx']}" if m.get("ctx") else "ctx ?",
             "loaded" if m.get("loaded") else "not loaded"]
    if m.get("loaded"):
        parts += [f"mem {_size(m.get('mem_bytes'))}"]+([m["device"]] if m.get("device") else [])
        if m.get("keep_alive"):
            parts.append(f"keep-alive {m['keep_alive']}")
    return " · ".join(parts)


def model_list():
    """Rows `<server> · <model>` (size, quant, family, ctx, loaded, mem, device, keep-alive) of every server that lists
    models; .records the Model dicts with their server. A server whose list fails is one `<server> · (error)` row."""
    rows, records = [], []
    for s, a in found():
        if a is None or "list" not in s["caps"]:
            continue
        try:
            models = a.models()
        except Exception as exc:
            rows.append((f"{s['id']} · (error)", lucy_store.mask_text(f"{type(exc).__name__}: {exc}")[0]))
            continue
        for m in models:
            rows.append((f"{s['id']} · {m['name']}", model_value(m)))
            records.append({"server": s["id"], **m})
    return lucy_store.Records(rows, records)


def threshold() -> int:
    """The free-memory threshold in bytes: models.free_mb_min, never below the floor models.light_free_mb_min."""
    return max(int(lucy_config.get("models.free_mb_min")), int(lucy_config.get("models.light_free_mb_min"))) << 20


def _gib(text):
    m = re.search(r"([\d.]+)\s*GiB\s*$", str(text))
    return None if m is None else int(float(m[1])*GIB)


def memory_free(rows) -> dict:
    """{total, free} in bytes from a memory reading (jobs/metrics.py memory): free = Free RAM + Inactive (unified memory:
    what a model may take without pushing the rest out). None for what the reading lacks."""
    data = dict((r[0], r[1]) for r in rows or () if len(r) >= 2)
    total = _gib(str(data.get("Active+wired+zip", "")).rpartition("/")[2])
    free, inactive = _gib(data.get("Free RAM", "")), _gib(data.get("Inactive", ""))
    return {"total": total, "free": None if free is None or inactive is None else free+inactive}


def state(db, host=None) -> dict:
    """The Models·GPU data (Track R renders it): {servers: [Server], models: [Model + server], gpu: {label: value},
    memory: {total, free (free + inactive), threshold}} from the latest readings; empty when nothing was collected."""
    got = lucy_store.read(db, host or lucy_store.local_host(), ["model_servers", "model_list", "gpu", "memory"])
    def records(job):
        r = got.get(job)
        return list(getattr(r.rows, "records", None) or []) if r is not None and r.error is None else []
    gpu = got.get("gpu")
    mem = got.get("memory")
    return {"servers": records("model_servers"), "models": records("model_list"),
            "gpu": {r[0]: r[1] for r in gpu.rows if len(r) >= 2} if gpu is not None and gpu.error is None else {},
            "memory": {**memory_free(mem.rows if mem is not None and mem.error is None else ()), "threshold": threshold()}}


def percent(value):
    """A bare number in the gpu reading is a utilisation (jobs/metrics.py gpu: "<x> Utilization %"): said with its
    unit; the rest (GiB, "default", "Unavailable") as read."""
    try:
        return f"{float(value):.0f}%" if not isinstance(value, bool) and str(value).strip() else value
    except (TypeError, ValueError):
        return value


def gb(n):
    return "unknown" if n is None else f"{n/GIB:.1f} GB"


def report(got, which="all") -> list:
    """Text lines for state(): status = servers, GPU and memory; list = models; all = both (Lucy's models())."""
    lines = []
    if which in ("all", "status"):
        lines += [f"{s['id']}  {server_value(s)}" for s in got["servers"]] or ["No model servers collected yet."]
    if which in ("all", "list"):
        lines += [f"{'  ' if which == 'all' else ''}{m.get('server')} · {m.get('name')}  {model_value(m)}" for m in got["models"]]
        if which == "list" and not got["models"]:
            lines.append("No models listed (no model server up, or none collected yet).")
    if which in ("all", "status"):
        if got["gpu"]:
            lines.append("GPU  "+"  ".join(f"{k} {percent(v)}" for k, v in got["gpu"].items()))
        mem = got["memory"]
        lines.append(f"Memory  free+inactive {gb(mem['free'])} of {gb(mem['total'])}  load threshold {gb(mem['threshold'])}")
    return [lucy_store.mask_text(line)[0] for line in lines]


def add_flags(parser):
    parser.add_argument("--models", nargs="+", metavar="CMD",
                        help="Models: status | list | tier | start SERVER | load|unload|pull|remove SERVER MODEL | switch PROFILE SERVER MODEL | install SERVER")


def wanted(args):
    return bool(getattr(args, "models", None))


def run_cli(args, out=None):
    """Print the stored model-server state; exit 0. Reads the store only (the collector's jobs probe)."""
    import sys
    words = [args.models] if isinstance(args.models, str) else args.models
    verb, *rest = words
    if verb == "tier" and not rest:
        from lucytop.plane.models import hardware
        with lucy_store.connect() as db:
            got = hardware(db)
        print(f"tier {got['tier']} (no local LLM by default); suggested tier {got['suggested_tier']}; memory and disk must fit the requested model", file=out or sys.stdout)
        return 0
    counts = {"start":1, "install":1, "load":2, "unload":2, "pull":2, "remove":2, "switch":3}
    if verb in counts and len(rest) == counts[verb]:
        from lucytop.plane import api
        api.ensure()
        params = ({"piece":rest[0]} if verb == "install" else {"profile":rest[0], "server":rest[1], "model":rest[2]} if verb == "switch"
                  else {"server":rest[0], **({"model":rest[1]} if len(rest)>1 else {})})
        with api.Client(owner=True) as client:
            result = client.request("doctor.fix" if verb == "install" else "models."+verb, params)
        print(f"Decision #{result['decision']}: review with --decisions, then --decide" if "decision" in result else result,
              file=out or sys.stdout)
        return 0
    if verb not in ("status", "list") or rest:
        raise ValueError("invalid --models command; see --help")
    with lucy_store.connect() as db:
        got = state(db)
    print("\n".join(report(got, verb)), file=out or sys.stdout, flush=True)
    return 0
