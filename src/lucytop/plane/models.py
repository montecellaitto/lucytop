"""Managed-server metadata and hardware suggestions. Discovery never confers process ownership."""
import os
import re
import shutil
import sys
import json
import secrets
import signal
import subprocess
import threading
import time
from urllib.parse import urlsplit

from lucytop.core import config
from lucytop.models import jobs, servers
from lucytop.models import actions
from lucytop.plane import store, pause, journal
from lucytop.storage import log


def _local(url):
    parsed = urlsplit(str(url))
    if (parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1", "::1")
            or parsed.username is not None or parsed.password is not None or parsed.fragment):
        raise ValueError("managed servers must use credential-free loopback HTTP")
    return url


def registry(discovered):
    entries = {}
    for entry in config.base("config/data/servers.yaml").get("servers", ()):
        entry = dict(entry)
        name, kind = entry.get("id"), entry.get("kind")
        old = entry.get("base", "")
        if name in config.get("models.server_bases"):
            entry["base"] = config.get("models.server_bases")[name]
            if entry.get("health"):
                health, before, after = urlsplit(entry["health"]), urlsplit(old), urlsplit(entry["base"])
                if (health.scheme, health.netloc) == (before.scheme, before.netloc):
                    entry["health"] = health._replace(scheme=after.scheme, netloc=after.netloc).geturl()
        if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name) or name in entries:
            raise ValueError("server ids must be unique names")
        if kind not in ("ollama", "llamacpp", "lmstudio", "openai", "nats"):
            raise ValueError("unknown managed server kind")
        _local(entry.get("base"))
        if entry.get("health"):
            _local(entry["health"])
        install = entry.get("install", "found")
        if isinstance(install, dict):
            if "brew" in install:
                if set(install) != {"brew"} or not isinstance(install["brew"], str) or not re.fullmatch(r"[a-z][a-z0-9@+.-]*", install["brew"]):
                    raise ValueError("invalid Homebrew package")
            elif (set(install) != {"url", "sha256"} or urlsplit(str(install["url"])).scheme != "https"
                  or not re.fullmatch(r"[0-9a-f]{64}", str(install.get("sha256", "")))):
                raise ValueError("server downloads require HTTPS and a pinned sha256")
        elif install != "found":
            raise ValueError("unknown server install method")
        start = entry.get("start")
        if start is not None and (not isinstance(start, list) or tuple(start) != servers.START.get(kind)):
            raise ValueError("server start argv is not in the code allowlist")
        entries[name] = {**entry, "install":install, "start":start, "ownership":"adopted", "up":False}
    for found in discovered:
        name = found["id"]
        _local(found["base"])
        if name in entries:
            entries[name].update({k:v for k, v in found.items() if k in ("up", "pid", "caps", "version", "error")})
        else:
            entries[name] = {**found, "install":"found", "start":None, "ownership":"adopted"}
    return list(entries.values())


def hardware(db=None, platform=sys.platform):
    if platform not in ("darwin", "linux"):
        raise ValueError("hardware tiers support macOS and Linux")
    got = jobs.state(db) if db is not None else {"memory":{"total":None, "free":None}, "gpu":{}}
    memory = dict(got["memory"])
    if memory.get("total") is None:
        try:
            memory["total"] = os.sysconf("SC_PHYS_PAGES")*os.sysconf("SC_PAGE_SIZE")
        except (ValueError, OSError):
            pass
    folder = config.data_dir()
    where = next(p for p in (folder, *folder.parents) if p.exists())
    try:
        disk = shutil.disk_usage(where).free
    except OSError:
        disk = None
    total = memory.get("total") or 0
    suggested = max(i for i, minimum in enumerate(config.get("models.tier_memory_gb")) if total >= minimum*(1 << 30))
    return {"platform":platform, "memory":memory, "gpu":got["gpu"], "disk_free_bytes":disk,
            "tier":0, "suggested_tier":suggested, "local_llm":False}


def check_switch(baseline, current, tool_ok):
    from lucytop.knowledge.evals import DIRECTION
    if not baseline or set(baseline) != set(current) or any(
            baseline[k] is not None and (current[k] is None or (current[k]-baseline[k])*DIRECTION.get(k, 1) < 0)
            for k in baseline):
        raise ValueError("model switch refused: evals are worse or not comparable")
    if not tool_ok:
        raise ValueError("model switch refused: real tool call failed")


class Manager:
    def __init__(self, stop, clock=time.monotonic):
        self.stop, self.clock, self.lock = stop, clock, threading.RLock()
        self.leases, self.idle, self.phases = {}, {}, {}
        self.processes = {}

    def _paused(self):
        with store.connect() as db:
            if pause.blocks(db, "action"):
                raise ValueError("paused (F12): model operations wait")

    def _phase(self, server, state):
        self.phases[server] = state
        with store.connect() as db:
            store.publish(db, "server.health", "tools", {"server":server, "state":state,
                          "leases":sum(v == server for v in self.leases.values())})

    def _start(self, server, enable=False):
        entry = next((e for e in registry([]) if e["id"] == server), None)
        if entry is None or not entry["start"]:
            raise ValueError("this adopted server must be started at its own terminal")
        with store.connect() as db:
            allowed = store._get_meta(db, "models.enabled") or []
            if not enable and server not in allowed:
                raise ValueError("local server startup needs the owner's opt-in")
            if enable and server not in allowed:
                store._set_meta(db, "models.enabled", [*allowed, server])
        if not shutil.which(entry["start"][0]):
            self._phase(server, "absent")
            raise ValueError("server is not installed; request an install Decision")
        self._phase(server, "installed")
        cause = log.Log().append("observe", "lucytop:models", {"why":f"enabled model server {server} requested for a lease"})
        folder = actions.folder()
        output = folder/(server+".log")
        from lucytop.lazy.baseline import private
        private(output)
        env = {k:v for k,v in os.environ.items() if k in ("HOME", "PATH", "LANG", "TMPDIR", "XDG_DATA_HOME")}
        env["LUCY_PANE"] = "model-server"
        if entry["kind"] == "ollama":
            env["OLLAMA_HOST"] = urlsplit(entry["base"]).netloc
        with output.open("ab") as stream:
            proc = subprocess.Popen(entry["start"], env=env, stdin=subprocess.DEVNULL, stdout=stream, stderr=stream,
                                    start_new_session=True, close_fds=True)
        self._phase(server, "starting")
        self.processes[server] = proc
        try:
            deadline = self.clock()+float(config.get("models.start_seconds"))
            while not self.stop.is_set() and self.clock() < deadline:
                self._paused()
                current, adapter = actions.live(server)
                if current["up"]:
                    record = {"pid":proc.pid, "lstart":actions._lstart(proc.pid), "argv0":entry["start"][0], "port":jobs._port(entry["base"])}
                    if not record["lstart"] or not actions._listens(proc.pid, record["port"]):
                        raise ValueError("started server ownership could not be proved")
                    id = log.Log().append("exec.out", "tools:models", {"action":"server.start", "ok":True,
                                           "before":{"server":server, "state":"stopped"}, "after":{"server":server, **record}}, cause=cause)
                    record["ref"] = f"managed:{id}"
                    temp = folder/("."+secrets.token_hex(8))
                    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w") as file:
                        file.write("".join(f"{k}={v}\n" for k,v in record.items()))
                    os.replace(temp, actions._record_path(server))
                    journal.record("control", "action", f"started managed model server {server}")
                    return current, adapter
                if proc.poll() is not None:
                    break
                self.stop.wait(.1)
            raise ValueError("model server did not become ready")
        except BaseException:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(2)
            self._phase(server, "unhealthy")
            raise

    def acquire(self, server, model=None, *, enable=False):
        with self.lock:
            self._paused()
            current, adapter = actions.live(server)
            if not current["up"]:
                current, adapter = self._start(server, enable)
            elif enable:
                with store.connect() as db:
                    enabled = store._get_meta(db, "models.enabled") or []
                    store._set_meta(db, "models.enabled", list(dict.fromkeys([*enabled, server])))
            self._phase(server, "ready")
            token = secrets.token_hex(16)
            self.leases[token] = server
            self.idle.pop(server, None)
            try:
                self._phase(server, "busy")
                if model:
                    listed = adapter.models()
                    if not any(m["name"] == model for m in listed):
                        raise ValueError("model is missing; request a pull Decision")
                    if "load" in current.get("caps", ()):
                        loaded = adapter.loaded()
                        if not any(m["name"] == model for m in loaded):
                            result = actions.light("load", server, model, by="lucy", _held=True)
                            if not result.startswith("OK:"):
                                raise ValueError(result)
                    with store.connect() as db:
                        store.publish(db, "model.ready", "tools", {"server":server, "model":model})
                return {"id":token, "server":server}
            except BaseException:
                self.release(token)
                raise

    def release(self, token):
        with self.lock:
            server = self.leases.pop(token, None)
            if server and server not in self.leases.values():
                self.idle[server] = self.clock()
                self._phase(server, "idle")

    def step(self):
        with self.lock:
            for server, proc in list(self.processes.items()):
                if proc.poll() is not None:
                    self.processes.pop(server)
                    self._phase(server, "unhealthy")
            for server, since in list(self.idle.items()):
                if self.clock()-since < float(config.get("models.idle_seconds")):
                    continue
                self._paused()
                current, _ = actions.live(server)
                with store.connect() as db:
                    pid, why = actions.proof(db, server, current["kind"])
                if pid is not None:
                    self._phase(server, "stopping")
                    cause = log.Log().append("observe", "lucytop:models", {"why":f"model server {server} idle after its last lease"})
                    actions._signal(pid, signal.SIGTERM)
                    proc = self.processes.pop(server, None)
                    if proc is not None:
                        try:
                            proc.wait(2)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(2)
                    actions._record_path(server).unlink(missing_ok=True)
                    log.Log().append("exec.out", "tools:models", {"action":"server.stop", "ok":True,
                                     "before":{"server":server, "pid":pid}, "after":{"state":"stopped"}}, cause=cause)
                    journal.record("control", "action", f"idle-stopped managed model server {server}")
                    self._phase(server, "stopped")
                else:
                    self._phase(server, "ready" if current["up"] else "stopped")
                self.idle.pop(server, None)

    def run(self):
        while not self.stop.is_set():
            try:
                self.step()
            except (OSError, ValueError) as exc:
                if "paused" not in str(exc):
                    print(f"models: {store.mask(str(exc))}", file=sys.stderr, flush=True)
            self.stop.wait(.25)


def switch(profile, provider, model, stop):
    """An approved switch: frozen-input evals and a real catalog tool call precede one settings version."""
    import copy, io, yaml
    from lucytop.knowledge import evals
    from lucytop.llm import gateway
    from lucytop.lucy import settings
    baseline = evals._read(evals.folder()/"baseline.json")
    if not baseline:
        raise ValueError("model switch requires the owner's M0 eval baseline")
    full = copy.deepcopy(config.load(config.MAIN))
    if profile not in full["llm"]["profiles"] or not gateway.local_route(provider):
        raise ValueError("a managed model switch needs an existing profile and local provider")
    settings.check_value(f"lucytop.yaml:llm.profiles.{profile}.provider", provider)
    settings.check_value(f"lucytop.yaml:llm.profiles.{profile}.model", model)
    out = io.StringIO()
    if evals.run(evals.PARTS, out) or evals.report(out) or stop.is_set():
        raise ValueError("model switch refused: evals failed or were stopped")
    latest = evals._read(evals.folder()/"latest.json")
    if not latest or latest.get("inputs") != baseline.get("inputs") or latest.get("embedder") != baseline.get("embedder"):
        raise ValueError("model switch refused: eval inputs are not comparable")
    check_switch(baseline["metrics"], latest["metrics"], gateway.tool_probe(provider, model))
    with store.connect() as db:
        if pause.state(db) or stop.is_set():
            raise ValueError("paused: model switch waits")
    full["llm"]["profiles"][profile].update(provider=provider, model=model)
    settings.set_file("lucytop.yaml", yaml.safe_dump(full, sort_keys=False))
    return f"switched {profile} to {provider}:{model} after evals and a real tool call"
