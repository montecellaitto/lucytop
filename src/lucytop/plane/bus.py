"""The event bus: live delivery of the store's events outbox over a private Unix socket (<data_dir>/bus.sock).
The collector (scopes all/service) runs the one Server; it tails the events table on its own thread and connection
and writes each matching event as one JSON line. Subscribers resume from the last id they saw and fall back to
polling the outbox while no server answers, so nothing repeats and nothing is skipped within outbox retention
(history.events_keep / events_days): a resume older than the oldest kept event yields one bus.gap marker first.
Subscriptions are read-only: nothing a client sends after its hello is read, and nothing is ever published here."""
import fnmatch
import json
import os
import re
import selectors
import socket
import sqlite3
import sys
import threading
import time
import weakref
from collections import deque
from contextlib import closing
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store

GAP = "bus.gap"
HELLO_MAX = 65536    # bytes a hello line may take
BATCH = 500          # events per catch-up or fallback read
_live = weakref.WeakSet()   # servers and followers still running (tests stop them)


def _num(key):
    return float(lucy_config.get(key))


def socket_path():
    return lucy_config.data_dir()/"bus.sock"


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
    rows = db.execute(f"SELECT id,at,topic,source,payload FROM events WHERE {where} ORDER BY id {order} LIMIT ?",
                      [*args, int(limit)]).fetchall()
    return [{"id": r[0], "at": r[1], "topic": r[2], "source": r[3], "payload": _decode(r[4])} for r in rows]


def events_since(db, after, patterns=None, limit=BATCH):
    """Events with id > after whose topic matches a pattern, ascending by id, payload decoded."""
    return _select(db, "id>?", [int(after or 0)], patterns, "ASC", limit)


def _bounds(db):
    oldest, newest = db.execute("SELECT min(id), max(id) FROM events").fetchone()
    return oldest, newest or 0


def _gap(after, oldest):
    return {"id": oldest-1, "at": time.time(), "topic": GAP, "source": "bus", "payload": {"after": after, "oldest": oldest}}


def _line(obj):
    return (json.dumps(obj, separators=(",", ":"), default=str)+"\n").encode()


def _answers(path, wait):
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
    __slots__ = ("sock", "inbuf", "out", "state", "patterns", "cursor", "deadline")

    def __init__(self, sock, deadline):
        self.sock, self.inbuf, self.out, self.state = sock, b"", bytearray(), "hello"
        self.patterns, self.cursor, self.deadline = ("*",), 0, deadline


class Server:
    """One per data folder. start() returns False when another server answers (or the socket cannot be made)."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.listener = self.thread = self.ino = self.error = self.started = None
        self.stopping = threading.Event()
        self.clients, self.last = {}, 0
        _live.add(self)

    def start(self):
        if self.thread is not None:
            return True
        path = self.path = self.path or socket_path()
        if _answers(path, _num("bus.hello_seconds")):
            self.error = "another bus server answers"
            return False
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if path.is_symlink() or path.exists():
                path.unlink()   # stale: nothing answered on it
            s.bind(str(path))
            os.chmod(path, 0o600)
            s.listen(64)
            s.setblocking(False)
            self.ino = path.stat().st_ino
        except OSError as exc:
            s.close()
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
        topics, after = (msg.get("topics"), msg.get("after")) if isinstance(msg, dict) else (None, None)
        if not (isinstance(topics, list) and topics and all(isinstance(t, str) for t in topics)
                and (after is None or isinstance(after, int) and not isinstance(after, bool))):
            return False
        c.patterns, c.cursor = tuple(topics), self.last if after is None else after
        if after is not None and db is not None:
            oldest = _bounds(db)[0]
            if oldest is not None and after < oldest-1:
                c.out += _line(_gap(after, oldest))
                c.cursor = oldest-1
        c.out += _line({"ready": c.cursor})
        c.state = "sub"
        return True

    def _tail(self, db):
        prev = self.last
        new = events_since(db, prev, None, 1000)
        if new:
            self.last = new[-1]["id"]
        half = int(_num("bus.client_buffer_bytes"))//2
        for c in list(self.clients.values()):
            if c.state != "sub":
                continue
            if c.cursor >= prev:
                for e in new:
                    if e["id"] > c.cursor and matches(e["topic"], c.patterns):
                        c.out += _line(e)
                c.cursor = max(c.cursor, self.last)
            elif len(c.out) < half:   # behind (a replay): catch up in batches while its output drains
                rows = events_since(db, c.cursor, c.patterns, BATCH)
                for e in rows:
                    c.out += _line(e)
                c.cursor = rows[-1]["id"] if len(rows) == BATCH else max(self.last, rows[-1]["id"] if rows else 0)

    def _loop(self):
        sel, db, next_tail = selectors.DefaultSelector(), None, 0.0
        sel.register(self.listener, selectors.EVENT_READ, None)
        reported = set()

        def report(what, exc):
            text = f"bus {what} failed: {lucy_store.mask(str(exc))}"
            if text not in reported:
                reported.add(text)
                print(text, file=sys.stderr, flush=True)
        try:
            while not self.stopping.is_set():
                if db is None:
                    try:
                        db = lucy_store.open_db(self.file)
                        self.last = max(self.last, _bounds(db)[1])
                    except (sqlite3.Error, OSError) as exc:
                        db = None
                        report("store open", exc)
                now = time.monotonic()
                for key, mask in sel.select(timeout=max(0.0, min(next_tail-now, _num("bus.poll_seconds")))):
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
    path = socket_path()
    try:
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
    last, retry_at, db = after, 0.0, None
    try:
        while not stop.is_set():
            if time.monotonic() >= retry_at:
                sock = _request(path, {"topics": patterns, "after": last}, _num("bus.hello_seconds"))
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
                        if oldest is not None and last < oldest-1:
                            got.append(_gap(last, oldest))
                        got += events_since(db, max(last, (oldest or 1)-1), patterns, BATCH)
                except sqlite3.Error:
                    db.close()
                    db = None
            for e in got:
                last = e["id"]
                yield e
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
    parser.add_argument("--bus", nargs="+", metavar="CMD", help="Event bus: status | tail [PATTERN] (live events until Ctrl-C)")


def wanted(args):
    return bool(getattr(args, "bus", None))


def run_cli(args, out=None, stop=None):
    out = out or sys.stdout
    say = lambda text: print(text, file=out, flush=True)
    cmd, rest = args.bus[0], args.bus[1:]
    if cmd == "status" and not rest:
        st = status()
        if not st["up"]:
            say(f"bus down: {st['reason']} (subscribers poll the events table meanwhile)")
            return 1
        say(f"bus up: pid {st['pid']}, {st['clients']} subscriber(s), last event #{st['last_id']}, since "
            f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st['started']))}")
        return 0
    if cmd == "tail":
        try:
            for e in subscribe(rest or ["*"], None, stop):
                say(format_event(e))
        except KeyboardInterrupt:
            pass
        return 0
    say("usage: --bus status | --bus tail [PATTERN ...]")
    return 2
