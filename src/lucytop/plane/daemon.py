"""lucyd owns client connections and shells; collector failures only make readings stale."""
import secrets
import base64
import os
import pwd
import re
import signal
import sys
import threading
from contextlib import closing

from lucytop.core import config
from lucytop.plane import api, bus, collector, pty, service, store, sysmap, tasks, models


class Runtime:
    def __init__(self, path=None):
        self.api, self.bus = api.Server(path, self.dispatch), bus.Server()
        self.stop, self.children, self.threads, self.shells = threading.Event(), [], [], {}
        self.error = None
        self.websocket = None
        self.slots, self.shell_lock = {}, threading.Lock()
        self.models = models.Manager(self.stop)

    def start(self):
        if not self.api.start():
            self.error = self.api.error
            return False
        try:
            with closing(store.open_db()):
                pass
            if not self.bus.start():
                raise OSError(self.bus.error or "machine bus unavailable")
            if config.get("daemon.websocket.enabled"):
                from lucytop.plane.websocket import Server
                self.websocket = Server(self.api.path)
                self.websocket.start()
            machine = [sys.executable, str(config.ROOT/"lucytop.py"), "--collector", "run", "--scope", "service", "--daemon-child"]
            self.children.append(tasks.Supervisor(machine, self.stop, name="daemon"))
            for scope, enabled in collector.CHILDREN:
                if config.get(enabled):
                    self.children.append(tasks.Supervisor(service.argv(scope), self.stop, name=scope))
            if config.get("tools.enabled"):
                self.children.append(tasks.Supervisor(service.argv("tools"), self.stop, name="tools"))
            for child in self.children:
                child.start()
            self.threads = [collector.start_logs(self.stop), collector.start_backups(self.stop)]
            mapping = threading.Thread(target=sysmap.Publisher(self).run, args=(self.stop,), name="lucyd-system-map", daemon=True)
            mapping.start()
            self.threads.append(mapping)
            leasing = threading.Thread(target=self.models.run, name="lucyd-models", daemon=True)
            leasing.start()
            self.threads.append(leasing)
            return True
        except (OSError, ValueError, ImportError) as exc:
            self.error = store.mask(str(exc))
            self.close()
            return False

    def open_shell(self, argv, cwd, env, **size):
        name = secrets.token_hex(12)
        self.shells[name] = pty.Session(argv, cwd, env, **size)
        return name

    def dispatch(self, method, params):
        if method == "models.switch":
            from lucytop.plane import actions
            from lucytop.llm import gateway
            from lucytop.lucy import settings
            profile, provider, model = params["profile"], params["server"], params["model"]
            gateway.profile(profile)
            if not gateway.local_route(provider):
                raise ValueError("managed model switching is local only")
            settings.check_value(f"lucytop.yaml:llm.profiles.{profile}.model", model)
            with store.connect() as db:
                return {"decision":actions.propose(db, "model", f"switch {profile} to {provider}:{model}", "spends", "owner",
                        {"verb":"switch", "profile":profile, "server":provider, "model":model})}
        if method == "doctor.fix":
            from lucytop.plane.doctor import fix
            return fix(params["piece"])
        if method == "lease.acquire":
            return self.models.acquire(params["server"], params.get("model"))
        if method == "lease.release":
            self.models.release(params["id"])
            return {"ok":True}
        if method in ("models.tier", "models.status"):
            with store.connect() as db:
                return models.hardware(db) if method == "models.tier" else {"phases":dict(self.models.phases), "leases":len(self.models.leases)}
        if method == "models.start":
            lease = self.models.acquire(params["server"], enable=True)
            self.models.release(lease["id"])
            return {"started":params["server"]}
        if method in ("models.load", "models.unload", "models.pull", "models.remove"):
            from lucytop.models import actions as model_actions
            verb = method.split(".")[1]
            if verb in ("pull", "remove"):
                return {"decision":model_actions.heavy(verb, params["server"], params["model"], by="control")}
            return {"result":model_actions.light(verb, params["server"], params["model"], by="control")}
        if method == "pty.open":
            slot = params.get("slot", "standalone")
            if not isinstance(slot, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", slot):
                raise ValueError("invalid terminal slot")
            with self.shell_lock:
                name = self.slots.get(slot)
                if name not in self.shells or self.shells[name].status is not None:
                    env = {k:v for k,v in os.environ.items() if k not in ("TMUX", "TMUX_PANE", "LUCY_SESSION", "LUCY_DASHBOARD", "LUCY_HEADER", "LUCY_PANE")}
                    temp = config.data_dir()/"terminals"
                    config.private_folder(temp)
                    env.update(TMPDIR=str(temp), TERM="xterm-256color", LUCY_DAEMON_TERMINAL="1", LUCY_STANDALONE="1")
                    kind = params.get("kind", "shell")
                    if kind not in ("shell", "lazy"):
                        raise ValueError("unknown terminal kind")
                    root = temp/("lazy-"+secrets.token_hex(8)) if kind == "lazy" else None
                    if root is not None:
                        config.private_folder(root)
                        os.mkfifo(root/"draft.pipe", 0o600)
                        env["LUCY_DAEMON_SESSION"] = str(root)
                    argv = params.get("argv") or ([sys.executable, str(config.ROOT/"src/lucytop/lazy/terminal.py")] if kind == "lazy"
                                                  else [pwd.getpwuid(os.getuid()).pw_shell or "/bin/sh", "-i"])
                    name = self.open_shell(argv, params.get("cwd", str(config.data_dir())), env,
                                           rows=params.get("rows", 24), cols=params.get("cols", 80))
                    self.slots[slot] = name
                    self.shells[name].root = root
                return {"id":name, "pid":self.shells[name].pid}
        if method == "pty.draft":
            from lucytop.lazy.terminal import proposal
            import time
            command = proposal(params["command"])[1]
            opened = self.dispatch("pty.open", {"slot":"lucytop" if "lucytop" in self.slots else "standalone", "kind":"lazy"})
            shell = self.shells[opened["id"]]
            root = getattr(shell, "root", None)
            if root is None:
                raise ValueError("the terminal is not a Lazy shell")
            with self.shell_lock:
                answer, draft = root/"draft.answer", root/"draft.txt"
                selection = root/"selection.json"
                if selection.is_symlink():
                    raise ValueError("Lazy selection metadata is not a regular file")
                try:
                    fd = os.open(selection, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w") as file:
                        file.write("{}")
                except FileExistsError:
                    pass
                answer.unlink(missing_ok=True)
                fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "w") as output:
                    output.write(store.mask_text(command)[0])
                try:
                    deadline = time.monotonic()+5
                    while time.monotonic() < deadline and not self.stop.is_set():
                        try:
                            channel = os.open(root/"draft.pipe", os.O_WRONLY | os.O_NONBLOCK)
                            with os.fdopen(channel, "wb", buffering=0) as target:
                                target.write(b"1")
                            break
                        except OSError:
                            self.stop.wait(.05)
                    while time.monotonic() < deadline and not self.stop.is_set():
                        if answer.exists():
                            if answer.read_text() != "OK":
                                raise ValueError("Lazy is busy or has pending input; nothing inserted")
                            return {"drafted":True, "id":opened["id"]}
                        self.stop.wait(.05)
                    raise ValueError("Lazy did not accept the draft; nothing was executed")
                finally:
                    draft.unlink(missing_ok=True)
        if method == "pty.list":
            return [{"id":name, "pid":shell.pid, "status":shell.status} for name,shell in list(self.shells.items())]
        if method.startswith("pty."):
            shell = self.shells[params["id"]]
            if method == "pty.read":
                got = shell.read(params.get("after", 0))
                data = got["data"][:65536]
                return {"start":got["start"], "end":got["start"]+len(data), "gap":got["gap"],
                        "data":base64.b64encode(data).decode(), "status":shell.status if not shell.thread.is_alive() and len(data) == len(got["data"]) else None}
            if method == "pty.write":
                shell.write(base64.b64decode(params["data"], validate=True))
            elif method == "pty.resize":
                shell.resize(params["rows"], params["cols"])
            elif method == "pty.close":
                shell.close()
            else:
                raise ValueError("unknown terminal method")
            return {"ok":True}
        return api._owner_request(method, params)

    def close(self):
        self.stop.set()
        if self.websocket is not None:
            self.websocket.stop()
        for shell in list(self.shells.values()):
            shell.stopping.set()
        self.api.stop()
        for shell in self.shells.values():
            shell.close()
        for child in self.children:
            child.join(10)
        for thread in self.threads:
            if thread is not None:
                thread.join(5)
        self.bus.stop()


def main():
    runtime = Runtime()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: runtime.stop.set())
    try:
        if not runtime.start():
            print(f"lucyd: {runtime.error}", file=sys.stderr)
            return 1
        while not runtime.stop.wait(.1) and not runtime.api.stopping.is_set():
            pass
        return 0
    finally:
        runtime.close()
