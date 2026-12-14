import json
import socket
import stat
import threading
import time
from concurrent.futures import Future
from pathlib import Path

import pytest

import lucytop.core.config as lucy_config
import lucytop.plane.bus as bus
import lucytop.plane.store as lucy_store


@pytest.fixture(autouse=True)
def fast(settings):
    settings(**{"bus.poll_seconds": .05, "bus.reconnect_seconds": .2, "bus.hello_seconds": 1.0})
    lucy_store.open_db().close()   # the server never makes the data folder: the collector's store is already there
    return settings


@pytest.fixture
def server():
    s = bus.Server()
    assert s.start()
    yield s
    s.stop()


def pub(topic, payload=None, source="test"):
    with lucy_store.connect() as db:
        return lucy_store.publish(db, topic, source, payload or {})


def until(check, timeout=3.0):
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(.02)
    return check()


class Sink:
    """subscribe() on a thread, collecting what it yields."""
    def __init__(self, patterns, after=None):
        self.stop, self.got = threading.Event(), []
        self.thread = threading.Thread(target=self.run, args=(patterns, after), daemon=True)
        self.thread.start()

    def run(self, patterns, after):
        for event in bus.subscribe(patterns, after, self.stop):
            self.got.append(event)

    def ids(self):
        return [e["id"] for e in self.got if e["topic"] != "bus.gap"]

    def close(self):
        self.stop.set()
        self.thread.join(3)
        assert not self.thread.is_alive()


def raw(hello):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(2)
    s.connect(str(bus.socket_path()))
    s.sendall((json.dumps(hello)+"\n").encode())
    return s


def lines_until_eof(s, timeout=3):
    s.settimeout(timeout)
    data = b""
    while True:
        try:
            chunk = s.recv(65536)
        except socket.timeout:
            return data, False
        if not chunk:
            return data, True
        data += chunk


@pytest.mark.slow
@pytest.mark.serial
def test_server_delivers_matching_live(server):
    pub("warmup")
    sink = Sink(["settings.*"])
    assert until(lambda: bus.status()["clients"] == 1)
    t0 = time.monotonic()
    a = pub("settings.changed", {"key": "x"}, "control")
    pub("draft.created")
    assert until(lambda: sink.ids() == [a], 1.0)
    assert time.monotonic()-t0 < 1.0
    time.sleep(.2)
    sink.close()
    assert sink.ids() == [a] and sink.got[0]["payload"] == {"key": "x"} and sink.got[0]["source"] == "control"
    assert bus.matches("state.changed.cpu", ["state.changed.*"]) and bus.matches("x", ["*"]) and not bus.matches("task", ["task.*"])


@pytest.mark.parametrize("live", [False, True])
def test_replay_after_id(live, request):
    ids = [pub(f"t.{n}") for n in range(3)]
    with lucy_store.connect() as db:
        assert [e["id"] for e in bus.events_since(db, ids[0], ["t.*"], 10)] == ids[1:]
        assert [e["topic"] for e in bus.events_since(db, 0, ["t.1"], 10)] == ["t.1"]
    if live:
        request.getfixturevalue("server")
    sink = Sink(["t.*"], after=ids[0])
    assert until(lambda: sink.ids() == ids[1:])
    sink.close()
    assert sink.ids() == ids[1:]


def test_subscriber_falls_back_and_resumes():
    sink = Sink(["t.*"], after=0)
    a, b = pub("t.a"), pub("t.b")
    assert until(lambda: sink.ids() == [a, b])
    s = bus.Server()
    assert s.start()
    assert until(lambda: bus.status()["clients"] == 1)   # the subscriber moved onto the socket
    c = pub("t.c")
    assert until(lambda: sink.ids() == [a, b, c])
    s.stop()
    assert not bus.status()["up"]
    d = pub("t.d")
    assert until(lambda: sink.ids() == [a, b, c, d])
    e = pub("t.e")   # delivered in order: once e is in, nothing before it can still arrive twice
    assert until(lambda: sink.ids()[-1:] == [e])
    sink.close()
    assert sink.ids() == [a, b, c, d, e]


@pytest.mark.parametrize("live", [False, True])
def test_gap_marker_when_after_is_pruned(live, request):
    """No loss holds within outbox retention: a resume older than the oldest event says so once, then goes on."""
    ids = [pub(f"t.{n}") for n in range(5)]
    with lucy_store.connect() as db, db:
        db.execute("DELETE FROM events WHERE id<?", (ids[3],))
    if live:
        request.getfixturevalue("server")
    sink = Sink(["t.*"], after=ids[0])
    assert until(lambda: len(sink.got) >= 3)
    end = pub("t.end")   # delivered in order: once it is in, no second gap marker or repeat can still arrive
    assert until(lambda: sink.ids()[-1:] == [end])
    sink.close()
    gap, *rest = sink.got[:-1]
    assert gap["topic"] == "bus.gap" and gap["payload"] == {"after": ids[0], "oldest": ids[3]}
    assert [e["id"] for e in rest] == ids[3:] and [e["topic"] for e in sink.got].count("bus.gap") == 1


def test_stale_socket_replaced_live_one_kept():
    path = bus.socket_path()
    stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    stale.bind(str(path))
    stale.close()   # left behind by a server that died: a socket nobody answers on
    first = bus.Server()
    assert first.start() and stat.S_ISSOCK(path.stat().st_mode)
    second = bus.Server()
    assert second.start() is False
    second.stop()
    st = bus.status()
    assert st["up"] and stat.S_ISSOCK(path.stat().st_mode)
    sink = Sink(["t.*"], after=0)
    a = pub("t.a")
    assert until(lambda: sink.ids() == [a])
    sink.close()
    first.stop()
    assert not path.exists() and not bus.status()["up"]


def test_slow_client_dropped_server_continues(server, settings):
    settings(**{"bus.client_buffer_bytes": 4096})
    pub("warmup")
    slow = raw({"topics": ["*"], "after": None})
    sink = Sink(["t.*"])
    assert until(lambda: bus.status()["clients"] == 2)
    ids = [pub("t.x", {"pad": "x"*300}) for _ in range(200)]
    assert until(lambda: sink.ids() == ids, 5)
    data, closed = lines_until_eof(slow)
    assert closed and data.count(b"\n") < 200
    assert until(lambda: bus.status()["clients"] == 1)
    b = pub("t.after")
    assert until(lambda: sink.ids()[-1:] == [b])
    sink.close()


def test_client_messages_ignored(server):
    with lucy_store.connect() as db:
        before = db.execute("SELECT count(*) FROM events").fetchone()[0]
    s = raw({"topics": ["*"], "after": None})
    s.sendall(b'{"publish": {"topic": "evil", "payload": {}}}\n' * 5)
    bad = raw({"publish": {"topic": "evil"}})   # not a hello: closed, nothing published
    assert lines_until_eof(bad)[1]
    a = pub("t.ok")
    s.settimeout(.2)
    got = []

    def seen():
        try:
            got.append(s.recv(65536))
        except socket.timeout:
            pass
        return any(json.loads(line).get("id") == a for line in b"".join(got).splitlines())
    assert until(seen)   # the junk sent first is behind us
    with lucy_store.connect() as db:
        assert db.execute("SELECT count(*) FROM events").fetchone()[0] == before+1
        assert db.execute("SELECT count(*) FROM events WHERE topic='evil'").fetchone()[0] == 0
    s.close()


def test_socket_mode_0600(server):
    assert stat.S_IMODE(bus.socket_path().stat().st_mode) == 0o600
    st = bus.status()
    assert st["up"] and st["pid"] > 0 and "last_id" in st and "started" in st


@pytest.mark.slow
@pytest.mark.serial
def test_status_down_is_bounded():
    t0 = time.monotonic()
    assert bus.status()["up"] is False and "reason" in bus.status()
    assert time.monotonic()-t0 < 1.0


@pytest.mark.slow
@pytest.mark.serial
def test_mcp_events_tool_bounded(monkeypatch, settings):
    import lucytop.lucy.mcp as lucy_mcp
    a = pub("settings.changed", {"key": "ui.x"}, "control")
    pub("draft.created", {"id": "d1"}, "lucy")
    text = lucy_mcp.events("settings.*")
    stamp = time.strftime("%H:%M:%S", time.localtime(time.time()))[:5]
    assert text.startswith(f"#{a} {stamp}") and 'settings.changed control {"key":"ui.x"}' in text and "draft" not in text
    assert "draft.created lucy" in lucy_mcp.events(since=f"#{a}") and f"#{a} " not in lucy_mcp.events(since=f"#{a}")
    assert "draft.created" in lucy_mcp.events(since="10m")
    assert lucy_mcp.events(since="nonsense").startswith("Error:")
    for n in range(60):
        pub("t.n", {"n": n})
    settings(**{"bus.mcp_chars": 600})
    capped = lucy_mcp.events("t.*", since="#0")
    assert len(capped) <= 600 and "more" in capped
    settings(**{"limits.read_pane_lines": 5})
    assert lucy_mcp.events("t.*").count("\n") <= 6
    monkeypatch.setattr(lucy_mcp, "READ_WAIT", .2)
    monkeypatch.setattr(bus, "events_text", lambda *a, **k: time.sleep(3))
    t0 = time.monotonic()
    assert lucy_mcp.events() == "Error: store read timed out" and time.monotonic()-t0 < 1.5


def test_events_allowed_setting_not():
    import lucytop.lucy.mcp as lucy_mcp
    import lucytop.lucy.panes as lucy_panes
    assert "mcp__lucytop__events" in lucy_panes.ALLOWED and "mcp__lucytop__setting" not in lucy_panes.ALLOWED
    assert lucy_mcp.events in lucy_mcp.TOOLS and lucy_mcp.events not in lucy_mcp.native_tools()


def test_collector_runs_bus_only_for_all_and_service(monkeypatch):
    import lucytop.plane.collector as collector
    calls = []

    class Fake:
        def __init__(self, path=None):
            calls.append("new")

        def start(self):
            calls.append("start")
            return True

        def stop(self):
            calls.append("stop")
    monkeypatch.setattr(bus, "Server", Fake)
    stop = threading.Event()
    stop.set()
    for scope, want in (("all", ["new", "start", "stop"]), ("service", ["new", "start", "stop"]), ("interactive", [])):
        calls.clear()
        collector.Collector("h", {}, scope).run(stop)
        assert calls == want, scope


class Inline:
    def submit(self, fn, *a):
        f = Future()
        try:
            f.set_result(fn(*a))
        except Exception as exc:
            f.set_exception(exc)
        return f

    def shutdown(self, **kw):
        pass


def test_control_meta_refreshes_on_follower(monkeypatch):
    import lucytop.ui.control as ctl
    lucy_config.reset()
    c = ctl.Control("meta", pool=Inline(), which=lambda tool: None)
    for _ in range(4):
        c.tick()
    assert c.follower is not None
    polls = []
    monkeypatch.setattr(ctl, "change_event", lambda *a: polls.append(1) or 0)
    monkeypatch.setattr(ctl, "change_mark", lambda *a: polls.append(1) or (0, 0))
    monkeypatch.setattr(ctl, "load_meta", lambda: {"open": [], "recent": [], "stale": {}, "event": "loaded"})
    pub("action.proposed", {"id": 1}, "control")
    assert until(lambda: c.tick() is not None and c.data is not None and c.data["event"] == "loaded")
    assert polls == []
    c.close()


@pytest.mark.slow
@pytest.mark.serial
def test_max_clients_and_silent_hello_closed(server, settings):
    settings(**{"bus.max_clients": 1, "bus.hello_seconds": .3})
    first = raw({"topics": ["*"], "after": None})
    assert until(lambda: server._subscribers() == 1)
    extra = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    extra.connect(str(bus.socket_path()))
    assert lines_until_eof(extra)[1]   # over max_clients: closed at once
    first.close()
    assert until(lambda: server._subscribers() == 0)
    quiet = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    quiet.connect(str(bus.socket_path()))
    t0 = time.monotonic()
    assert lines_until_eof(quiet)[1] and time.monotonic()-t0 < 2   # no hello within hello_seconds


@pytest.mark.slow
@pytest.mark.serial
def test_follower_drains_without_blocking_and_cli(server, capsys):
    import argparse
    import io
    pub("warmup")
    f = bus.Follower(["t.*"])
    t0 = time.monotonic()
    assert f.drain() == [] and time.monotonic()-t0 < .05
    got = []
    assert until(lambda: bus.status()["clients"] == 1)
    a = pub("t.a")
    assert until(lambda: got.extend(f.drain()) or [e["id"] for e in got] == [a])
    f.close()
    out = io.StringIO()
    assert bus.run_cli(argparse.Namespace(bus=["status"]), out) == 0 and out.getvalue().startswith("bus up: pid ")
    stop, out = threading.Event(), io.StringIO()
    tail = threading.Thread(target=bus.run_cli, args=(argparse.Namespace(bus=["tail", "t.*"]), out, stop), daemon=True)
    tail.start()
    assert until(lambda: bus.status()["clients"] >= 1)
    b = pub("t.b", {"k": 1})
    assert until(lambda: f"#{b} " in out.getvalue() and 't.b test {"k":1}' in out.getvalue())
    stop.set()
    tail.join(3)
    server.stop()
    out = io.StringIO()
    assert bus.run_cli(argparse.Namespace(bus=["status"]), out) == 1 and out.getvalue().startswith("bus down:")
    assert bus.run_cli(argparse.Namespace(bus=["nope"]), io.StringIO()) == 2


def test_store_unopenable_no_spin_and_subscribers_poll(monkeypatch):
    calls = []
    real = lucy_store.open_db

    def failing(file=None, create=True):
        if threading.current_thread().name == "lucytop-bus":
            calls.append(1)
            raise PermissionError("no store")
        return real(file, create)
    monkeypatch.setattr(lucy_store, "open_db", failing)
    s = bus.Server()
    assert s.start()
    sink = Sink(["t.*"])
    began = time.monotonic()
    assert until(lambda: len(calls) >= 3)   # it keeps trying (each poll_seconds), never in a busy loop
    assert len(calls) <= (time.monotonic()-began)/.05+3
    a = pub("t.fallback")
    assert until(lambda: sink.ids() == [a], .05*4+.5)
    assert bus.status()["up"]   # status hellos are still answered
    sink.close()
    s.stop()


def test_store_unopenable_server_loop_waits(monkeypatch):
    """With no store, each pass of the server loop waits up to poll_seconds: passes are bounded, not a busy loop."""
    import selectors
    passes = []

    class Counting(selectors.DefaultSelector):
        def select(self, timeout=None):
            if threading.current_thread().name == "lucytop-bus":
                passes.append(timeout)
            return super().select(timeout)
    monkeypatch.setattr(bus.selectors, "DefaultSelector", Counting)
    monkeypatch.setattr(lucy_store, "open_db", lambda file=None, create=True: (_ for _ in ()).throw(PermissionError("no")))
    s = bus.Server()
    began = time.monotonic()
    assert s.start()
    assert until(lambda: len(passes) >= 3)
    s.stop()
    took = time.monotonic()-began
    assert 3 <= len(passes) <= took/.05+5, (len(passes), took)


def test_server_never_makes_the_data_folder():
    import shutil
    folder = lucy_store.path().parent
    shutil.rmtree(folder)
    tries, real = [], lucy_store.open_db

    def counted(*a, **k):
        if threading.current_thread().name == "lucytop-bus":
            tries.append(1)
        return real(*a, **k)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(lucy_store, "open_db", counted)
        s = bus.Server()
        assert s.start()
        assert until(lambda: len(tries) >= 3)   # several open tries, each one free to make the folder
        s.stop()
    assert not folder.exists()


def test_socket_folder_not_private_refused():
    path = bus.socket_path()
    path.parent.chmod(0o755)
    try:
        s = bus.Server()
        assert s.start() is False and "not private" in s.error
        assert not path.exists()
    finally:
        path.parent.chmod(0o700)


def test_regular_file_at_socket_path_kept():
    path = bus.socket_path()
    path.write_text("mine")
    s = bus.Server()
    assert s.start() is False and "not a socket" in s.error
    assert path.read_text() == "mine"


def long_path(tmp_path):
    deep = tmp_path/("d"*60)/("e"*60)
    deep.mkdir(parents=True, mode=0o700)
    return deep/"bus.sock"


def test_short_path_binds_where_asked(tmp_path):
    s = bus.Server()
    assert s.start() and s.path == bus.socket_path() and s.pointer is None
    assert not bus.pointer(bus.socket_path()).exists()
    s.stop()


@pytest.fixture
def run():
    import shutil
    import tempfile
    folder = Path(tempfile.mkdtemp(prefix="lt-run-"))   # short, like a per-user $TMPDIR
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


@pytest.mark.parametrize("source", ["env", "confstr"])   # confstr: a process started without $TMPDIR (owner beta B20)
def test_long_path_binds_in_private_fallback_and_clients_find_it(tmp_path, monkeypatch, capfd, run, source):
    want = long_path(tmp_path)
    monkeypatch.setattr(bus, "socket_path", lambda: want)
    var = "XDG_RUNTIME_DIR" if bus.sys.platform.startswith("linux") else "TMPDIR"
    if source == "env":
        monkeypatch.setenv(var, str(run))
    else:
        monkeypatch.delenv(var, raising=False)
        monkeypatch.setattr(bus, "_user_tmp", lambda: str(run))
    assert not bus.fits(want)
    s = bus.Server()
    assert s.start(), s.error
    assert s.path.parent.parent == run and stat.S_ISSOCK(s.path.lstat().st_mode)
    assert stat.S_IMODE(s.path.parent.stat().st_mode) == 0o700 and stat.S_IMODE(s.path.lstat().st_mode) == 0o600
    note = bus.pointer(want)
    assert note.read_text() == str(s.path) and stat.S_IMODE(note.stat().st_mode) == 0o600
    assert str(s.path) in capfd.readouterr().err
    assert bus.client_path(want) == s.path and bus.status()["up"]
    sink = Sink(["t.*"])
    assert until(lambda: bus.status()["clients"] == 1)
    a = pub("t.long")
    assert until(lambda: sink.ids() == [a])
    sink.close()
    s.stop()
    assert not s.path.exists() and not note.exists()


def test_long_path_fallback_not_private_refused_and_polls(tmp_path, monkeypatch, run):
    want = long_path(tmp_path)
    monkeypatch.setattr(bus, "socket_path", lambda: want)
    monkeypatch.setenv("XDG_RUNTIME_DIR" if bus.sys.platform.startswith("linux") else "TMPDIR", str(run))
    folder, _ = bus.fallback_dir(want)
    folder.chmod(0o755)
    s = bus.Server()
    assert s.start() is False and "not private" in s.error and not (folder/"bus.sock").exists()
    assert bus.client_path(want) is None and not bus.status()["up"]
    sink = Sink(["t.*"], after=0)   # from the start: a poller's first read would otherwise race the publish
    a = pub("t.polled")
    assert until(lambda: sink.ids() == [a])
    sink.close()


def test_long_path_fallback_never_shared_tmp(tmp_path, monkeypatch):
    want = long_path(tmp_path)
    monkeypatch.setattr(bus, "socket_path", lambda: want)
    monkeypatch.setenv("XDG_RUNTIME_DIR" if bus.sys.platform.startswith("linux") else "TMPDIR", "/tmp")
    s = bus.Server()
    assert s.start() is False and "shared" in s.error


def test_client_ignores_pointer_to_folder_not_private(tmp_path, monkeypatch):
    want = long_path(tmp_path)
    other = tmp_path/"open"
    other.mkdir(mode=0o755)
    other.chmod(0o755)
    bus.pointer(want).write_text(str(other/"bus.sock"))
    assert bus.client_path(want) is None
