"""The event bus: live delivery of the store's events outbox over a private Unix socket (<data_dir>/bus.sock).
The collector (scopes all/service) runs the one Server; it tails the events table on its own thread and connection
and writes each matching event as one JSON line. Subscribers resume from the last id they saw and fall back to
polling the outbox while no server answers, so nothing repeats and no durable event is skipped: the server moves them
on to the log (storage/relay.py), and a resume older than the outbox reads them there, after one bus.gap marker for the
live ones that are gone. A hello without "v": 2 (a process from before the log) is served from the outbox alone.
Subscriptions are read-only: nothing a client sends after its hello is read, and nothing is ever published here."""
import fnmatch
import hashlib
import json
import os
import re
import selectors
import socket
import sqlite3
import stat
import sys
import threading
import time
import weakref
from collections import deque
from contextlib import closing
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.core.text as lucy_layout
import lucytop.plane.store as lucy_store
import lucytop.storage.log as lucy_log
import lucytop.storage.message as lucy_message
import lucytop.storage.relay as lucy_relay

GAP = "bus.gap"
HELLO_MAX = 65536    # bytes a hello line may take
BATCH = 500          # events per catch-up or fallback read
_live = weakref.WeakSet()   # servers and followers still running (tests stop them)


def _num(key):
    return float(lucy_config.get(key))


def socket_path():
    return lucy_config.data_dir()/"bus.sock"


def path_max():
    """Longest AF_UNIX socket path in bytes (sun_path less its NUL): 103 on macOS/BSD, 107 on Linux."""
    return 107 if sys.platform.startswith("linux") else 103


def fits(path):
    return len(os.fsencode(str(path))) <= path_max()


def pointer(path):
    """The 0600 file beside the preferred socket path naming the socket actually bound (a long data-folder path)."""
    return Path(path).with_name(Path(path).name+".path")


def _user_tmp():
    """macOS's per-user temporary folder (confstr _CS_DARWIN_USER_TEMP_DIR) for a process started without $TMPDIR
    (a tmux server or ssh session that lost it); "" elsewhere or when it cannot be read."""
    if sys.platform != "darwin":
        return ""
    try:
        return os.confstr(65537) or ""
    except (OSError, ValueError):
        return ""


def fallback_dir(path):
    """A private per-user folder for a socket whose data-folder path is too long: under $TMPDIR (macOS, per user) or
    $XDG_RUNTIME_DIR (Linux), never a shared /tmp. (folder, None) or (None, reason)."""
    var = "XDG_RUNTIME_DIR" if sys.platform.startswith("linux") else "TMPDIR"
    base = os.environ.get(var, "") or _user_tmp()
    if not base or not os.path.isabs(base):
        return None, f"${var} is not set"
    real = os.path.realpath(base)
    if real in ("/tmp", "/private/tmp", "/var/tmp", "/private/var/tmp", "/dev/shm"):
        return None, f"${var} is the shared {real}"
    tag = hashlib.sha256(os.fsencode(str(Path(path).parent))).hexdigest()[:10]
    folder = Path(base)/f"lucytop-{os.getuid()}-{tag}"
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        pass
    except OSError as exc:
        return None, f"cannot make {folder}: {exc}"
    if not lucy_store.private_dir(folder):
        return None, f"bus socket folder is not private: {folder}"
    return folder, None


def client_path(path=None):
    """The socket a client connects to: the preferred path when it fits, else the one the server recorded (its folder
    checked private and ours), else None (subscribers poll)."""
    path = Path(path) if path else socket_path()
    if fits(path):
        return path
    try:
        named = Path(pointer(path).read_text().strip())
        if pointer(path).is_symlink() or not named.is_absolute() or not fits(named):
            return None
    except (OSError, ValueError):
        return None
    return named if lucy_store.private_dir(named.parent) else None


def matches(topic, patterns):
    return any(fnmatch.fnmatchcase(topic, p) for p in patterns or ("*",))


def _decode(text):
    try:
        return json.loads(text) if text else None
    except ValueError:
        return text


def _select(db, where, args, patterns, order, limit):
    pats = [str(p) for p in (patterns or ("*",))]
    if "*" not in pats:
        where += " AND ("+" OR ".join("topic GLOB ?" for _ in pats)+")"
        args = [*args, *pats]
    rows = db.execute(f"SELECT id,at,topic,source,payload,envelope FROM events WHERE {where} ORDER BY id {order} LIMIT ?",
                      [*args, int(limit)]).fetchall()
    return [{"id": r[0], "at": r[1], "topic": r[2], "source": r[3], "payload": _decode(r[4]),
             **({"envelope": lucy_message.decode(r[5])} if r[5] else {})} for r in rows]


def events_since(db, after, patterns=None, limit=BATCH):
    """Events with id > after whose topic matches a pattern, ascending by id, payload decoded."""
    return _select(db, "id>?", [int(after or 0)], patterns, "ASC", limit)


def _bounds(db):
    oldest, newest = db.execute("SELECT min(id), max(id) FROM events").fetchone()
    return oldest, newest or 0


def _gap(after, oldest):
    return {"id": oldest-1, "at": time.time(), "topic": GAP, "source": "bus", "payload": {"after": after, "oldest": oldest}}


def _kept(db, log, after, oldest):
    """The gap marker for a resume from before the outbox. Its id is where the resume goes on from: after itself when the
    log has the durable events since, else the first event either has."""
    cursor = log.cursor(lucy_relay.store_id(db))
    first = min(cursor[0], oldest) if cursor else oldest
    return {**_gap(after, oldest), "id": max(after, first-1)}


def resume(db, log, after, patterns=None, limit=BATCH):
    """(events after an id, the id to go on from): the durable ones from the log where the outbox has dropped them."""
    oldest, newest = _bounds(db)
    got = []
    if oldest is not None and after < oldest-1:
        got = [_event(id, m) for id, m in log.relayed(lucy_relay.store_id(db), after, oldest-1, patterns, limit)]
        if len(got) >= limit:
            return got, got[-1]["id"]
        after = oldest-1
    rows = events_since(db, after, patterns, limit-len(got))
    got += rows
    return got, got[-1]["id"] if len(got) >= limit else max(after, newest, got[-1]["id"] if got else 0)


def _event(id, m):
    return {"id": id, "at": m["at"], "topic": m["topic"], "source": m["src"], "payload": m["body"], "log": m["id"]}


def _line(obj):
    return (json.dumps(obj, separators=(",", ":"), default=str)+"\n").encode()


def _answers(path, wait):
    if path is None:
        return False
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(wait)
    try:
        s.connect(str(path))
        return True
    except OSError:
        return False
    finally:
        s.close()


class _Client:
    __slots__ = ("sock", "inbuf", "out", "state", "patterns", "cursor", "deadline", "v2")

    def __init__(self, sock, deadline):
        self.sock, self.inbuf, self.out, self.state = sock, b"", bytearray(), "hello"
        self.patterns, self.cursor, self.deadline, self.v2 = ("*",), 0, deadline, False


class Server:
    """One per data folder. start() returns False when another server answers (or the socket cannot be made)."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.listener = self.thread = self.ino = self.error = self.started = self.pointer = None
        self.stopping = threading.Event()
        self.clients, self.last, self.log, self.owed = {}, 0, None, True
        _live.add(self)

    def start(self):
        if self.thread is not None:
            return True
        want = Path(self.path) if self.path else socket_path()
        path, self.pointer = want, None
        if not fits(want):
            folder, why = fallback_dir(want)
            if folder is None:
                self.error = f"socket path too long ({len(os.fsencode(str(want)))} bytes) and no private fallback: {why}"
                return False
            path, self.pointer = folder/"bus.sock", pointer(want)
            if not fits(path):
                self.error = f"socket path too long ({len(os.fsencode(str(want)))} bytes) and the fallback {path} too"
                return False
            print(f"bus: the data folder's path is long ({len(os.fsencode(str(want)))} bytes), so the socket is at {path}",
                  file=sys.stderr, flush=True)   # informational: the fallback worked (owner beta B20)
        self.path = path
        if _answers(path, _num("bus.hello_seconds")):
            self.error = "another bus server answers"
            return False
        try:
            lucy_config.private_folder(path.parent)
        except OSError as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return False
        if not lucy_store.private_dir(path.parent):
            self.error = f"bus socket folder is not private: {path.parent}"
            return False
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            st = None
        except OSError as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return False
        if st is not None and not stat.S_ISSOCK(st.st_mode):
            self.error = f"not a socket: {path}"
            return False
        s, tmp = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM), path.with_name(f".{os.getpid() % 1000000:x}")
        try:
            if st is not None:
                path.unlink()   # a stale socket: nothing answered on it
            tmp.unlink(missing_ok=True)
            s.bind(str(tmp))
            os.chmod(tmp, 0o600)   # born in a private folder, private before it gets its name
            os.rename(tmp, path)
            s.listen(64)
            s.setblocking(False)
            self.ino = path.stat().st_ino
            if self.pointer is not None:
                note = self.pointer.with_name(self.pointer.name+".t")
                note.unlink(missing_ok=True)
                fd = os.open(note, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(str(path))
                os.replace(note, self.pointer)
        except OSError as exc:
            s.close()
            tmp.unlink(missing_ok=True)
            self.error = f"{type(exc).__name__}: {exc}"
            return False
        self.listener, self.file, self.started = s, lucy_store.path(), time.time()
        self.thread = threading.Thread(target=self._loop, name="lucytop-bus", daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.stopping.set()
        if self.thread is not None:
            self.thread.join(max(2.0, 4*_num("bus.poll_seconds")))
        elif self.listener is not None:
            self.listener.close()
        try:
            if self.ino is not None and self.path.stat().st_ino == self.ino:
                self.path.unlink()
                if self.pointer is not None and self.pointer.read_text().strip() == str(self.path):
                    self.pointer.unlink()
        except OSError:
            pass
        self.ino = None

    close = stop

    def _subscribers(self):
        return sum(1 for c in self.clients.values() if c.state == "sub")

    def _drop(self, sel, c):
        self.clients.pop(c.sock, None)
        try:
            sel.unregister(c.sock)
        except (KeyError, ValueError):
            pass
        c.sock.close()

    def _send(self, sel, c):
        if c.out:
            try:
                c.out = c.out[c.sock.send(c.out):]
            except (BlockingIOError, InterruptedError):
                pass
            except OSError:
                return self._drop(sel, c)
        if not c.out and c.state == "closing":
            return self._drop(sel, c)
        if len(c.out) > int(_num("bus.client_buffer_bytes")):
            return self._drop(sel, c)   # a slow client never holds the server back
        sel.modify(c.sock, selectors.EVENT_READ | (selectors.EVENT_WRITE if c.out else 0), c)

    def _hello(self, db, c, text):
        try:
            msg = json.loads(text)
        except ValueError:
            msg = None
        if isinstance(msg, dict) and msg.get("status") is True:
            c.out += _line({"pid": os.getpid(), "clients": self._subscribers(), "last_id": self.last, "started": self.started})
            c.state = "closing"
            return True
        if db is None:
            return False   # no store: refused, so the subscriber polls the outbox itself
        topics, after = (msg.get("topics"), msg.get("after")) if isinstance(msg, dict) else (None, None)
        if not (isinstance(topics, list) and topics and all(isinstance(t, str) for t in topics)
                and (after is None or isinstance(after, int) and not isinstance(after, bool))):
            return False
        c.patterns, c.cursor, c.v2 = tuple(topics), self.last if after is None else after, msg.get("v") == 2
        if after is not None:
            oldest = _bounds(db)[0]
            if oldest is not None and after < oldest-1:
                gap = _kept(db, self.log, after, oldest) if c.v2 else _gap(after, oldest)
                c.out += _line(gap)
                c.cursor = gap["id"]
        c.out += _line({"ready": c.cursor})
        c.state = "sub"
        return True

    def _tail(self, db):
        prev = self.last
        new = events_since(db, prev, None, 1000)
        if new:
            self.last = new[-1]["id"]
        logged = self._relay(db, prev) if new or self.owed else {}
        half = int(_num("bus.client_buffer_bytes"))//2
        for c in list(self.clients.values()):
            if c.state != "sub":
                continue
            if c.cursor >= prev:
                for e in new:
                    if e["id"] > c.cursor and matches(e["topic"], c.patterns):
                        c.out += _line({**e, "log": logged[e["id"]]} if c.v2 and e["id"] in logged else e)
                c.cursor = max(c.cursor, self.last)
            elif len(c.out) < half:   # behind (a replay): catch up in batches while its output drains
                if c.v2:
                    rows, c.cursor = resume(db, self.log, c.cursor, c.patterns)
                else:
                    rows = events_since(db, c.cursor, c.patterns, BATCH)
                for e in rows:
                    c.out += _line(e)
                if c.v2:
                    continue
                c.cursor = rows[-1]["id"] if len(rows) == BATCH else max(self.last, rows[-1]["id"] if rows else 0)

    def _relay(self, db, prev):
        """Move the durable events on to the log: {event id: log id} of those after prev. A log that can't be written just
        now (locked by a forget, a full disk) holds nobody up: they wait in the outbox for the next look."""
        self.owed = True
        try:
            lucy_relay.drain(db, self.log)
            got = {id: m["id"] for id, m in self.log.relayed(lucy_relay.store_id(db), prev, self.last, limit=1000)}
        except (sqlite3.Error, OSError) as exc:
            self.report("relay", exc)
            return {}
        self.owed = False
        return got

    def _loop(self):
        sel, db, next_tail, next_open = selectors.DefaultSelector(), None, 0.0, 0.0
        sel.register(self.listener, selectors.EVENT_READ, None)
        reported = set()

        def report(what, exc):
            text = f"bus {what} failed: {lucy_store.mask(str(exc))}"
            if text not in reported:
                reported.add(text)
                print(text, file=sys.stderr, flush=True)
        self.report, self.log, tidied = report, lucy_log.Log(self.file.parent, wait=.25), False
        try:
            while not self.stopping.is_set():
                if db is None and time.monotonic() >= next_open:
                    next_open = time.monotonic()+_num("bus.poll_seconds")
                    try:
                        db = lucy_store.open_db(self.file, create=False)   # the server never makes the data folder
                        self.last = max(self.last, _bounds(db)[1])
                    except Exception as exc:
                        if db is not None:
                            db.close()
                        db = None
                        report("store open", exc)
                if db is not None and not tidied:   # what programs from before the contracts went on adding meanwhile
                    tidied = True
                    try:
                        if self.log.segments():
                            self.log.tidy()
                    except (sqlite3.Error, OSError) as exc:
                        report("tidy", exc)
                now = time.monotonic()
                due = next_open if db is None else next_tail   # no store: wait for the next open try, never spin
                for key, mask in sel.select(timeout=max(0.0, min(due-now, _num("bus.poll_seconds")))):
                    if key.data is None:
                        self._accept(sel)
                    else:
                        self._read(sel, db, key.data)
                now = time.monotonic()
                if now >= next_tail and db is not None:
                    try:
                        self._tail(db)
                    except sqlite3.Error as exc:
                        report("tail", exc)
                        db.close()
                        db = None
                    next_tail = now+_num("bus.poll_seconds")
                for c in list(self.clients.values()):
                    if c.state == "hello" and now > c.deadline:
                        self._drop(sel, c)
                    elif c.sock in self.clients:
                        self._send(sel, c)
        except Exception as exc:
            report("server", exc)
        finally:
            for c in list(self.clients.values()):
                self._drop(sel, c)
            sel.close()
            self.listener.close()
            if db is not None:
                db.close()

    def _accept(self, sel):
        try:
            sock, _ = self.listener.accept()
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            return
        if len(self.clients) >= int(_num("bus.max_clients")):
            sock.close()
            return
        sock.setblocking(False)
        c = _Client(sock, time.monotonic()+_num("bus.hello_seconds"))
        self.clients[sock] = c
        sel.register(sock, selectors.EVENT_READ, c)

    def _read(self, sel, db, c):
        if c.sock not in self.clients:
            return
        try:
            data = c.sock.recv(65536)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            data = b""
        if not data:
            return self._drop(sel, c)
        if c.state != "hello":
            return   # read-only: anything after the hello is discarded
        c.inbuf += data
        if b"\n" in c.inbuf:
            text = c.inbuf.split(b"\n", 1)[0]
            c.inbuf = b""
            if not self._hello(db, c, text.decode("utf-8", "replace")):
                self._drop(sel, c)
        elif len(c.inbuf) > HELLO_MAX:
            self._drop(sel, c)


def _connect(path, wait):
    if path is None:
        return None
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(wait)
    try:
        s.connect(str(path))
        return s
    except OSError:
        s.close()
        return None


def _request(path, hello, wait):
    """A connected socket that has sent its hello, or None."""
    s = _connect(path, wait)
    if s is not None:
        try:
            s.sendall(_line(hello))
        except OSError:
            s.close()
            return None
    return s


def status(wait=None):
    """{"up": True, pid, clients, last_id, started} from the server, or {"up": False, "reason": …}; bounded."""
    wait = _num("bus.hello_seconds") if wait is None else float(wait)
    deadline = time.monotonic()+wait
    want = socket_path()
    path = client_path(want)
    try:
        if path is None:
            return {"up": False, "reason": f"socket path too long ({len(os.fsencode(str(want)))} bytes) and no server recorded a private one"}
        s = _connect(path, wait)
        if s is None:
            return {"up": False, "reason": f"no bus server answers on {path}"}
        with closing(s):
            s.sendall(_line({"status": True}))
            data = b""
            while b"\n" not in data:
                s.settimeout(max(.01, deadline-time.monotonic()))
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
        reply = json.loads(data.split(b"\n", 1)[0])
        return {"up": True, **reply}
    except (OSError, ValueError) as exc:
        return {"up": False, "reason": f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__}


def _stream(sock, stop):
    buf = b""
    while not stop.is_set():
        try:
            sock.settimeout(_num("bus.poll_seconds"))
            chunk = sock.recv(65536)
        except socket.timeout:
            continue
        except OSError:
            return
        if not chunk:
            return
        buf += chunk
        *lines, buf = buf.split(b"\n")
        for line in lines:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict):
                yield msg


def _open(file):
    try:
        return lucy_store.open_db(file) if file.exists() else None
    except (sqlite3.Error, OSError):
        return None


def subscribe(patterns, after=None, stop=None, path=None, file=None):
    """Events matching the patterns, live from the server, else by polling the outbox (bus.poll_seconds, retrying the
    socket every bus.reconnect_seconds). after=None starts at the newest id. It resumes from the last id it yielded."""
    patterns = [patterns] if isinstance(patterns, str) else list(patterns or ["*"])
    stop = stop or threading.Event()
    path, file = Path(path) if path else socket_path(), Path(file) if file else lucy_store.path()
    last, retry_at, db, behind = after, 0.0, None, False
    log = lucy_log.Log(file.parent)
    try:
        while not stop.is_set():
            if time.monotonic() >= retry_at:
                sock = _request(client_path(path), {"topics": patterns, "after": last, "v": 2}, _num("bus.hello_seconds"))
                if sock is not None:
                    with closing(sock):
                        for msg in _stream(sock, stop):
                            if "ready" in msg:
                                last = msg["ready"] if last is None else last
                            elif isinstance(msg.get("id"), int) and (last is None or msg["id"] > last or msg.get("topic") == GAP):
                                last = msg["id"]
                                yield msg
                    if stop.is_set():
                        break
                retry_at = time.monotonic()+_num("bus.reconnect_seconds")
            db = db or _open(file)
            got = []
            if db is not None:
                try:
                    oldest, newest = _bounds(db)
                    if last is None:
                        last = newest
                    else:
                        was, behind = behind, oldest is not None and last < oldest-1
                        if behind and not was:   # said once, however many batches the log has
                            got.append(_kept(db, log, last, oldest))
                        rows, on = resume(db, log, got[0]["id"] if got else last, patterns)
                        got += rows
                except (sqlite3.Error, OSError):
                    db.close()
                    db, got = None, []
            for e in got:
                last = e["id"]
                yield e
            if got:
                last = max(last, on)
            if len(got) < BATCH:
                stop.wait(_num("bus.poll_seconds"))
    finally:
        if db is not None:
            db.close()


class Follower:
    """subscribe() on a daemon thread into a deque of at most bus.follower_max; drain() never blocks."""

    def __init__(self, patterns, after=None):
        self.items = deque(maxlen=int(_num("bus.follower_max")))
        self.stop = threading.Event()
        self.last = after
        target = (list(patterns), socket_path(), lucy_store.path())   # fixed now: HOME may change later
        self.thread = threading.Thread(target=self._run, args=target, name="lucytop-bus-follower", daemon=True)
        _live.add(self)
        self.thread.start()

    def _run(self, patterns, path, file):
        while not self.stop.is_set():
            try:
                for e in subscribe(patterns, self.last, self.stop, path, file):
                    self.items.append(e)
                    self.last = e["id"]
            except Exception:
                self.stop.wait(_num("bus.reconnect_seconds"))

    def drain(self):
        out = []
        while True:
            try:
                out.append(self.items.popleft())
            except IndexError:
                return out

    def close(self):
        self.stop.set()


def format_event(e):
    payload = json.dumps(e.get("payload"), separators=(",", ":"), ensure_ascii=False, default=str)
    return f"#{e['id']} {time.strftime('%H:%M:%S', time.localtime(e['at']))} {e['topic']} {e['source']} {payload}"


SAYS = ("text", "answer", "what", "query", "title", "name", "tool", "why", "path", "key", "kind", "state", "status")


def says(m):
    """What a message says, on one line: the words of its body that a person would look for."""
    body = m.get("body")
    if not isinstance(body, dict):
        return "" if body is None else str(body)
    if m["kind"] == "tool.call":
        args = body.get("args")
        return f"{body.get('tool')}({', '.join(f'{k}={v}' for k, v in args.items()) if args else ''})"
    if m["kind"] == "tool.result":
        head = f"{body.get('tool')} {'ok' if body.get('ok') else 'failed'}" + (f" in {body['ms']:.0f} ms" if body.get("ms") is not None else "")
        return head+(f": {body['text']}" if body.get("text") else f" ({body['bytes']} bytes)" if body.get("bytes") else "")
    if m["kind"] == "recall.query" and body.get("for"):
        return f"for the {body['for']}"
    if m["kind"] == "recall.decided":
        return f"by {body.get('rung')}: {body.get('hits', 0)} found in {body.get('ms', 0):.0f} ms"
    if isinstance(body.get("hits"), list):
        return ", ".join(h["id"] for h in body["hits"]) or "nothing found"
    if m["topic"] == "chat.queued":
        return "for "+{"C": "Lucy", "CC": "Luke"}.get(body.get("key"), str(body.get("key")))
    if m["kind"] == "llm.call":
        return " ".join(str(body[k]) for k in ("name", "profile", "provider", "model", "outcome") if body.get(k))
    rest = {k: v for k, v in body.items() if k not in ("by", "door")}   # who is in the line already
    said = next((str(body[k]) for k in SAYS if isinstance(body.get(k), (str, int)) and body[k] != ""), "")
    return said or (f"{body['bytes']} bytes" if body.get("bytes") else json.dumps(rest, ensure_ascii=False, default=str) if rest else "")


def message_line(m, width=160):
    """#id time kind from → to ← #cause (conversation) words. A live message has no id: it isn't kept."""
    text = " ".join(lucy_layout._clean(says(m)).split())
    head = " ".join(x for x in (f"#{m['id']}" if m["id"] else "live", time.strftime("%H:%M:%S", time.localtime(m["at"])),
                                m["kind"] if m["topic"] == m["kind"] else f"{m['kind']} ({m['topic']})", f"{m['src']} → {m.get('dst') or '?'}",
                                f"← #{m['cause']}" if m.get("cause") else "", f"[{m['conversation']}]" if m.get("conversation") else "") if x)
    return f"{head}  {text if len(text) <= width else text[:width-1]+'…'}".rstrip()


def trail(log, id, most=200):
    """Lines: what led to a message, from the first of it, then the message (▸) and everything it caused, each under what
    led to it."""
    led = log.causes(id)
    if not led or "at" not in led[0]:
        return [f"there is no message #{id}"]
    out = ["forgotten" if "at" not in m else message_line(m) for m in led[:0:-1]]
    todo, n = [(led[0], 0)], 0
    while todo:
        m, deep = todo.pop()
        if (n := n+1) > most:
            out.append(f"… more than {most} messages came of it; follow one of them: --bus trail ID")
            break
        out.append("  "*deep+("▸ " if not deep else "└ ")+message_line(m))
        todo += [(x, deep+1) for x in log.query(cause=m["id"], since_id=m["id"], limit=most)]   # newest first: the oldest is popped next
    return out


def events_text(topic="*", since="", now=None):
    """The outbox as lines for Lucy's events(): newest first-cut by limits.read_pane_lines, total by bus.mcp_chars.
    since: '' (the newest events), an id ('1234' or '#1234': events after it), or 30m, 6h, 2d or an ISO time."""
    import lucytop.plane.readers as lucy_plane
    now = time.time() if now is None else now
    pats = [p for p in re.split(r"[,\s]+", str(topic or "*")) if p] or ["*"]
    most, chars, since = int(lucy_config.get("limits.read_pane_lines")), int(_num("bus.mcp_chars")), str(since or "").strip()
    file = lucy_store.path()
    if not file.exists():
        return "No LucyTop store yet."
    newest = not since
    with closing(lucy_store.open_db(file)) as db:
        if newest:
            rows = _select(db, "1", [], pats, "DESC", most+1)[::-1]
        elif re.fullmatch(r"#?\d+", since):
            rows = events_since(db, int(since.lstrip("#")), pats, most+1)
        else:
            rows = _select(db, "at>=?", [lucy_plane.parse_since(since, now)], pats, "ASC", most+1)
    if not rows:
        return "No events in that window."
    more = len(rows) > most
    rows = (rows[1:] if newest else rows[:most]) if more else rows
    lines = [format_event(e) for e in rows]
    if not more and sum(len(x)+1 for x in lines)-1 <= chars:
        return "\n".join(lines)
    if newest:
        note = "(older events not shown; narrow with topic= or since='#ID')"
        return "\n".join([note]+_fit(lines[::-1], chars-len(note)-1)[::-1])
    kept = _fit(lines, chars-len(f"… more: events(topic, since='#{rows[-1]['id']}')")-1)
    return "\n".join(kept+[f"… more: events(topic, since='#{rows[len(kept)-1]['id']}')"])


def _fit(lines, budget):
    """The leading lines that fit in budget characters (newline-joined); at least the first one, cut."""
    kept, used = [], 0
    for line in lines:
        if used+len(line)+1 > budget+1:
            break
        kept.append(line)
        used += len(line)+1
    return kept or [lines[0][:max(1, budget-1)]+"…"]


def add_flags(parser):
    parser.add_argument("--bus", nargs="+", metavar="CMD", help="The machine bus: status | tail [PATTERN] (messages as they "
                        "come, until Ctrl-C; no pattern: those that are kept, '*': the live ones too) | trail ID (what led to a message and what it caused) | "
                        "log [PATTERN] (the last 20 kept)")
    parser.add_argument("--conversation", metavar="ID", help="With --bus tail or log: one conversation, so far and as it goes on")


def wanted(args):
    return bool(getattr(args, "bus", None))


def run_cli(args, out=None, stop=None):
    out = out or sys.stdout
    say = lambda text: print(text, file=out, flush=True)
    cmd, rest, log = args.bus[0], args.bus[1:], lucy_log.Log()
    conversation = str(getattr(args, "conversation", None) or "").lstrip("#") or None
    if cmd == "status" and not rest:
        st, lost = status(), log.unrecorded()
        if st["up"]:
            say(f"bus up: pid {st['pid']}, {st['clients']} subscriber(s), last event #{st['last_id']}, since "
                f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st['started']))}")
        else:
            say(f"bus down: {st['reason']} (subscribers poll the events table meanwhile)")
        say(f"{log.last()} messages kept, {lost} of them since the contracts without a recorded cause" if lost else
            f"{log.last()} messages kept; every one since the contracts says what led to it")
        return 0 if st["up"] else 1
    if cmd == "tail":
        import lucytop.storage.bus as lucy_storage_bus
        seen = lucy_storage_bus.SqliteBus(log)
        after = log.last()
        try:
            for m in reversed(log.query(conversation=conversation, limit=200)) if conversation else ():
                say(message_line(m))
                after = max(after, m["id"])
            for m in seen.subscribe(rest or ["*"], after, stop):
                if (m["id"] or rest) and conversation in (None, m["conversation"]):
                    say(message_line(m))
        except KeyboardInterrupt:
            pass
        return 0
    if cmd == "trail" and len(rest) == 1 and re.fullmatch(r"#?\d+", rest[0]):
        for line in trail(log, int(rest[0].lstrip("#"))):
            say(line)
        return 0
    if cmd == "log":
        got = sorted({m["id"]: m for p in rest or [None] for m in log.query(kind=p, conversation=conversation, limit=20)}.values(),
                     key=lambda m: -m["id"])[:20]
        for m in reversed(got):
            say(message_line(m))
        say(f"{log.last()} messages kept in {log.folder}" if got else "nothing there")
        return 0
    say("usage: --bus status | --bus tail [PATTERN ...] [--conversation ID] | --bus trail ID | --bus log [PATTERN ...] [--conversation ID]")
    return 2
