"""lucyd's versioned client protocol; owner authority is bound once, at connect."""
import fcntl
import json
import os
import select
import socket
import socketserver
import sqlite3
import stat
import threading
import time
import subprocess
import sys
from pathlib import Path
from collections import deque
from contextlib import closing

import lucytop.core.config as config
import lucytop.plane.bus as bus
import lucytop.plane.store as store
import lucytop.plane.auth as auth
import lucytop.storage.bus as storage_bus
import lucytop.storage.db as storage_db

VERSION = 1
FRAME_MAX = 4 << 20   # snapshots and reconnect output fit; each complete frame is still bounded
OWNER_METHODS = frozenset(("say", "act", "decide", "forget", "pause", "initiative", "laws", "grant",
                           "steer", "pty.open", "pty.write", "pty.resize", "pty.close", "pty.read", "pty.list", "pty.draft", "shutdown",
                           "models.start", "models.load", "models.unload", "models.pull", "models.remove", "models.switch", "doctor.fix"))


def _line(frame):
    return json.dumps(frame, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()+b"\n"


def _constant(value):
    raise ValueError(f"invalid JSON constant {value}")


def socket_path():
    want = config.data_dir()/"api.sock"
    if bus.fits(want):
        return want
    folder, why = bus.fallback_dir(want)
    if folder is None:
        raise OSError(why)
    return folder/"api.sock"


def _state(params):
    names = params.get("jobs", [])
    if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
        raise ValueError("jobs must be a list of names")
    if params.get("demand") or params.get("refresh"):
        reader = params.get("reader", "client")
        if not isinstance(reader, str) or not reader or len(reader) > 64:
            raise ValueError("invalid reader name")
        with store.connect() as db:
            if params.get("demand"):
                store.want(db, "api:"+reader, store.local_host(), names, config.get("collector.demand_ttl"))
            if params.get("refresh"):
                store.want_now(db, store.local_host())
    if not store.path().is_file():
        return {"readings":{}, "alive":False}
    with closing(storage_db.connect(store.path(), "state", "ro")) as db:
        db.row_factory = sqlite3.Row
        rows = store.read(db, store.local_host(), names)
        readings = {}
        for name, row in rows.items():
            display, extra = store.encode(row.rows)
            readings[name] = {"rows":display, "extra":extra, "collected_at":row.collected_at,
                              "expires_at":row.expires_at, "error":row.error}
        return {"readings":readings, "alive":store.alive(db, store.local_host(), config.get("collector.alive_age"), ("all", "service"))}


def _owner_request(method, params):
    from lucytop.plane import actions, pause, session
    if method == "shutdown":
        return {"stopping":True}
    if method == "act":
        from lucytop.plane.toolhost import owner_act
        return owner_act(params["tool"], params.get("args", {}))
    with store.connect() as db:
        if method == "say":
            return session.accept(db, params["text"], "cli", params.get("intent"))
        if method == "pause":
            want = params.get("state")
            if type(want) is not bool:
                raise ValueError("pause state must be true or false")
            (pause.on if want else pause.off)(db, "cli")
            return {"paused":bool(pause.state(db))}
        if method == "decide":
            action = actions.get(db, params["id"])
            if action is None:
                raise ValueError("no such action")
            from lucytop.lucy.mcp import _expected
            if refused := _expected(action, params.get("expect")):
                raise ValueError(refused)
            return actions.decide(db, action.id, params["verb"], "cli")
    raise ValueError("this owner operation is not available through the API")


class _Connection(socketserver.StreamRequestHandler):
    def handle(self):
        server = self.server.owner
        self.sending, self.done, self.subscription = threading.Lock(), threading.Event(), None
        self.leases = set()
        try:
            self.request.settimeout(float(config.get("daemon.connect_seconds")))
            hello = self.read_frame()
            if not isinstance(hello, dict) or hello.get("type") != "connect":
                self.send({"type":"error", "code":"connect"})
                return
            if type(hello.get("version")) is not int or hello["version"] != VERSION:
                self.send({"type":"error", "code":"version", "version":VERSION})
                return
            owner = "owner_key" in hello and auth.matches(hello["owner_key"], server.key)
            if "owner_key" in hello and not owner:
                self.send({"type":"error", "code":"authority"})
                return
            self.send({"type":"connected", "version":VERSION, "capabilities":["read", "owner"] if owner else ["read"]})
            self.request.settimeout(None)
            while not server.stopping.is_set():
                frame = self.read_frame()
                if frame is None:
                    return
                if (not isinstance(frame, dict) or frame.get("type") != "req"
                        or type(frame.get("id")) not in (int, str) or not isinstance(frame.get("method"), str)
                        or not isinstance(frame.get("params", {}), dict)):
                    self.send({"type":"error", "code":"request"})
                    return
                method = frame["method"]
                result = {"type":"res", "id":frame["id"], "ok":False}
                if method in OWNER_METHODS and not owner:
                    result["error"] = {"code":"forbidden", "message":"owner connection required"}
                elif method in OWNER_METHODS:
                    try:
                        result.update(ok=True, result=server.dispatch(method, frame.get("params", {})))
                    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
                        result["error"] = {"code":"refused", "message":store.mask(str(exc))}
                elif method == "status":
                    result.update(ok=True, result={"version":VERSION, "pid":os.getpid()})
                elif method == "decisions":
                    from lucytop.plane import actions
                    rows = []
                    if store.path().is_file():
                        with closing(storage_db.connect(store.path(), "state", "ro")) as db:
                            db.row_factory = sqlite3.Row
                            rows = [a._asdict() for a in actions.listing(db)]
                    result.update(ok=True, result=rows)
                elif method == "state":
                    try:
                        result.update(ok=True, result=_state(frame.get("params", {})))
                    except (OSError, ValueError, sqlite3.Error) as exc:
                        result["error"] = {"code":"state", "message":store.mask(str(exc))}
                elif method in ("lease.acquire", "lease.release", "models.status", "models.tier"):
                    try:
                        if method == "lease.release" and frame.get("params", {}).get("id") not in self.leases:
                            raise ValueError("lease belongs to another connection")
                        value = server.dispatch(method, frame.get("params", {}))
                        result.update(ok=True, result=value)
                        if method == "lease.acquire":
                            self.leases.add(value["id"])
                        elif method == "lease.release":
                            self.leases.discard(frame["params"].get("id"))
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        result["error"] = {"code":"refused", "message":store.mask(str(exc))}
                elif method == "subscribe":
                    params = frame.get("params", {})
                    patterns, after = params.get("patterns", ["*"]), params.get("after")
                    if self.subscription is not None:
                        result["error"] = {"code":"subscribed", "message":"one event subscription per connection"}
                    elif (not isinstance(patterns, list) or not patterns or not all(isinstance(p, str) and p for p in patterns)
                          or after is not None and (type(after) is not int or after < 0)):
                        result["error"] = {"code":"params", "message":"invalid subscription"}
                    else:
                        self.subscription = threading.Thread(target=self.events, args=(patterns, after),
                                                             name="lucyd-events", daemon=True)
                        result.update(ok=True, result={"subscribed":True})
                        self.send(result)
                        self.subscription.start()
                        continue
                else:
                    result["error"] = {"code":"method", "message":"unknown method"}
                self.send(result)
                if method == "shutdown" and result["ok"]:
                    server.stopping.set()
                    return
        except (OSError, ValueError, UnicodeError, RecursionError):
            pass
        finally:
            self.done.set()
            for token in self.leases:
                try:
                    server.dispatch("lease.release", {"id":token})
                except (OSError, ValueError, KeyError):
                    pass
            if self.subscription is not None and self.subscription.ident is not None:
                self.subscription.join(3)
            with server.guard:
                server.connections.discard(self.request)

    def events(self, patterns, after):
        try:
            for event in storage_bus.SqliteBus().subscribe(patterns, after, self.done):
                self.send({"type":"event", "event":event})
        except (OSError, ValueError):
            self.done.set()
            try:
                self.request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def read_frame(self):
        raw = self.rfile.readline(FRAME_MAX+1)
        if not raw:
            return None
        if len(raw) > FRAME_MAX or not raw.endswith(b"\n"):
            self.send({"type":"error", "code":"size"})
            raise ValueError("frame too large or incomplete")
        try:
            return json.loads(raw, parse_constant=_constant)
        except (ValueError, UnicodeError, RecursionError):
            self.send({"type":"error", "code":"json"})
            raise

    def send(self, frame):
        data = _line(frame)
        if len(data) > FRAME_MAX:
            raise ValueError("response exceeds the transport bound")
        deadline = time.monotonic()+float(config.get("daemon.connect_seconds"))
        with self.sending:
            while data:
                left = deadline-time.monotonic()
                if left <= 0 or not select.select([], [self.request], [], left)[1]:
                    raise TimeoutError("client is not reading")
                try:
                    data = data[self.request.send(data, socket.MSG_DONTWAIT):]
                except BlockingIOError:
                    continue


class _SocketServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = False
    block_on_close = True

    def verify_request(self, request, address):
        with self.owner.guard:
            if len(self.owner.connections) >= int(config.get("bus.max_clients")):
                return False
            self.owner.connections.add(request)
            return True


class Server:
    def __init__(self, path=None, dispatch=None):
        want = Path(path) if path else config.data_dir()/"api.sock"
        self.path, self.error = want, None
        self.socket = self.thread = self.lock = self.ino = None
        self.stopping, self.guard, self.connections = threading.Event(), threading.Lock(), set()
        self.key, self.dispatch = None, dispatch or _owner_request

    def start(self):
        if self.thread is not None:
            return True
        try:
            if self.path.exists() or self.path.is_symlink():
                found = self.path.lstat()
                if not stat.S_ISSOCK(found.st_mode) or found.st_uid != os.getuid():
                    raise OSError("API path is not an owned socket")
            if not bus.fits(self.path):
                folder, why = bus.fallback_dir(self.path)
                if folder is None:
                    raise OSError(why)
                self.path = folder/"api.sock"
            config.private_folder(self.path.parent)
            if not store.private_dir(self.path.parent):
                raise OSError("API socket folder is not private")
            fd = os.open(self.path.with_suffix(".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            self.lock = os.fdopen(fd, "a+")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if self.path.exists() or self.path.is_symlink():
                found = self.path.lstat()
                if not stat.S_ISSOCK(found.st_mode) or found.st_uid != os.getuid():
                    raise OSError("API path is not an owned socket")
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                    probe.settimeout(float(config.get("daemon.connect_seconds")))
                    try:
                        probe.connect(str(self.path))
                    except ConnectionRefusedError:
                        self.path.unlink()
                    else:
                        raise OSError("another API server answers")
            self.socket = _SocketServer(str(self.path), _Connection)
            self.ino = self.path.stat().st_ino
            os.chmod(self.path, 0o600)
            self.socket.owner = self
            self.key = auth.issue()
            self.thread = threading.Thread(target=self.socket.serve_forever, kwargs={"poll_interval":.05},
                                           name="lucyd-api", daemon=True)
            self.thread.start()
            return True
        except OSError as exc:
            self.error = store.mask(str(exc))
            self.stop()
            return False

    def stop(self):
        self.stopping.set()
        if self.thread is not None:
            self.socket.shutdown()
            self.thread.join(2)
        with self.guard:
            for sock in self.connections:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        if self.socket is not None:
            self.socket.server_close()
        if self.ino is not None:
            try:
                if self.path.lstat().st_ino == self.ino:
                    self.path.unlink()
            except FileNotFoundError:
                pass
            self.ino = None
        if self.lock is not None:
            self.lock.close()
            self.lock = None
        if self.key is not None:
            auth.revoke(self.key)
            self.key = None


class Refused(ValueError):
    pass


def ensure():
    """An owner starts a detached daemon when no login service answers; no service is installed or changed."""
    try:
        with Client():
            return
    except (FileNotFoundError, ConnectionRefusedError):
        pass
    from lucytop.plane.chat import in_voice_pane
    if in_voice_pane():
        raise Refused("only an owner client starts lucyd")
    from lucytop.plane import service
    from lucytop.lazy.baseline import private
    config.private_folder(config.data_dir())
    private(service.log_path())
    with service.log_path().open("ab") as output:
        subprocess.Popen([sys.executable, str(config.ROOT/"lucytop.py"), "--daemon", "run"], stdin=subprocess.DEVNULL,
                         stdout=output, stderr=output, start_new_session=True, close_fds=True)
    deadline = time.monotonic()+float(config.get("daemon.start_seconds"))
    while time.monotonic() < deadline:
        try:
            with Client():
                return
        except (FileNotFoundError, ConnectionRefusedError):
            threading.Event().wait(.05)
    raise TimeoutError("lucyd did not start; see the collector log")


class Client:
    """One worker's connection. Requests may buffer events; only that worker reads the socket."""
    def __init__(self, path=None, *, owner=False):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(float(config.get("daemon.connect_seconds")))
        self.buffer, self.queued, self.id = b"", deque(), 0
        try:
            self.sock.connect(str(path or socket_path()))
            hello = {"type":"connect", "version":VERSION}
            if owner:
                hello["owner_key"] = auth.read()
            self.sock.sendall(_line(hello))
            got = self._receive(float(config.get("daemon.connect_seconds")))
            if not isinstance(got, dict) or got.get("type") != "connected" or got.get("version") != VERSION:
                raise Refused("daemon protocol version mismatch")
            self.capabilities = got["capabilities"]
        except BaseException:
            self.close()
            raise

    def _receive(self, wait):
        deadline = time.monotonic()+wait
        while True:
            if b"\n" in self.buffer:
                raw, self.buffer = self.buffer.split(b"\n", 1)
                if len(raw)+1 > FRAME_MAX:
                    raise Refused("daemon frame exceeds the transport bound")
                return json.loads(raw, parse_constant=_constant)
            if len(self.buffer) >= FRAME_MAX:
                raise Refused("daemon frame exceeds the transport bound")
            left = max(0, deadline-time.monotonic())
            if not select.select([self.sock], [], [], left)[0]:
                return None
            data = self.sock.recv(65536)
            if not data:
                raise ConnectionError("daemon disconnected")
            self.buffer += data

    def request(self, method, params=None):
        self.id += 1
        frame = _line({"type":"req", "id":self.id, "method":method, "params":params or {}})
        if len(frame) > FRAME_MAX:
            raise Refused("request exceeds the transport bound")
        self.sock.sendall(frame)
        deadline = time.monotonic()+float(config.get("daemon.request_seconds"))
        while True:
            got = self._receive(max(0, deadline-time.monotonic()))
            if got is None:
                raise TimeoutError("daemon request timed out")
            if got.get("type") == "event":
                if len(self.queued) >= int(config.get("bus.follower_max")):
                    raise Refused("event buffer full; reconnect from the last handled id")
                self.queued.append(got["event"])
            elif got.get("type") == "res" and got.get("id") == self.id:
                if not got.get("ok"):
                    raise Refused(got.get("error", {}).get("message", "daemon refused request"))
                return got.get("result")
            else:
                raise Refused("unexpected daemon response")

    def events(self, stop=None):
        stop = stop or threading.Event()
        while not stop.is_set():
            if self.queued:
                yield self.queued.popleft()
                continue
            got = self._receive(.25)
            if got is not None:
                if got.get("type") != "event":
                    raise Refused("unexpected daemon event")
                yield got["event"]

    def close(self):
        self.sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
