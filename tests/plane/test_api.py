import json
import socket
import stat

import pytest

from lucytop.plane import api, store
from lucytop.storage import log


@pytest.fixture
def server(tmp_path):
    server = api.Server(tmp_path/"api.sock")
    assert server.start(), server.error
    yield server
    server.stop()
    assert not server.path.exists()


def connect(server):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(2)
    sock.connect(str(server.path))
    return sock


def exchange(stream, frame):
    stream.write(json.dumps(frame).encode()+b"\n")
    return json.loads(stream.readline())


def test_connect_pins_version_before_requests(server):
    with connect(server) as sock, sock.makefile("rwb", buffering=0) as stream:
        got = exchange(stream, {"type":"connect", "version":api.VERSION})
        assert got == {"type":"connected", "version":api.VERSION, "capabilities":["read"]}
        got = exchange(stream, {"type":"req", "id":"one", "method":"status", "params":{}})
        assert got["type"] == "res" and got["id"] == "one" and got["ok"]
        assert got["result"]["version"] == api.VERSION
    assert stat.S_IMODE(server.path.stat().st_mode) == 0o600


@pytest.mark.parametrize("hello", [
    {"type":"connect", "version":999}, {"type":"connect", "version":True},
    {"type":"req", "id":1, "method":"status"}, [],
])
def test_bad_handshake_closes_without_dispatch(server, hello):
    with connect(server) as sock, sock.makefile("rwb", buffering=0) as stream:
        got = exchange(stream, hello)
        assert got["type"] == "error" and got["code"] in ("version", "connect")
        assert stream.readline() == b""


@pytest.mark.parametrize("raw", [b"{oops}\n", b"x"*(api.FRAME_MAX+1), b"["*2000+b"0"+b"]"*2000+b"\n"], ids=["malformed", "oversize", "nested"])
def test_malformed_or_oversize_frame_refused(server, raw):
    with connect(server) as sock, sock.makefile("rwb", buffering=0) as stream:
        sock.sendall(raw)
        assert json.loads(stream.readline())["type"] == "error"
        assert stream.readline() == b""


@pytest.mark.parametrize("method", ["say", "act", "decide", "forget", "pause", "initiative", "laws", "pty.open", "pty.write"])
def test_client_claim_cannot_grant_owner_authority(server, method):
    with connect(server) as sock, sock.makefile("rwb", buffering=0) as stream:
        exchange(stream, {"type":"connect", "version":api.VERSION, "role":"owner", "door":"cli"})
        got = exchange(stream, {"type":"req", "id":1, "method":method,
                                "params":{"src":"owner:cli", "by":"cli", "role":"owner"}})
        assert got == {"type":"res", "id":1, "ok":False, "error":{"code":"forbidden", "message":"owner connection required"}}


def test_second_server_never_removes_first_socket(server):
    other = api.Server(server.path)
    assert not other.start()
    other.stop()
    assert server.path.exists()


def test_regular_file_never_replaced(tmp_path):
    path = tmp_path/"api.sock"
    path.write_text("keep")
    server = api.Server(path)
    try:
        assert not server.start()
        assert path.read_text() == "keep"
    finally:
        server.stop()


def test_one_subscription_and_requests_share_connection(server):
    record = log.Log()
    first = record.append("observe", "collector:test", {"text":"before"})
    with connect(server) as sock, sock.makefile("rwb", buffering=0) as stream:
        exchange(stream, {"type":"connect", "version":api.VERSION})
        got = exchange(stream, {"type":"req", "id":1, "method":"subscribe", "params":{"patterns":["observe"], "after":0}})
        assert got["ok"]
        event = json.loads(stream.readline())
        assert event["type"] == "event" and event["event"]["id"] == first
        assert event["event"]["body"] == {"text":"before"}
        got = exchange(stream, {"type":"req", "id":2, "method":"status"})
        assert got["id"] == 2 and got["ok"]
        # The same connection may not accumulate additional subscriptions.
        got = exchange(stream, {"type":"req", "id":3, "method":"subscribe", "params":{"patterns":["*"]}})
        assert not got["ok"] and got["error"]["code"] == "subscribed"
    from tests.helpers import until
    assert until(lambda: not server.connections)


def test_daemon_down_append_replayed_after_reconnect(server):
    record = log.Log()
    first = record.append("observe", "collector:test", {"text":"first"})
    server.stop()
    second = record.append("observe", "collector:test", {"text":"offline"})
    next_server = api.Server(server.path)
    try:
        assert next_server.start(), next_server.error
        with connect(next_server) as sock, sock.makefile("rwb", buffering=0) as stream:
            exchange(stream, {"type":"connect", "version":api.VERSION})
            assert exchange(stream, {"type":"req", "id":1, "method":"subscribe",
                                     "params":{"patterns":["observe"], "after":first}})["ok"]
            event = json.loads(stream.readline())["event"]
            assert event["id"] == second and event["body"]["text"] == "offline"
    finally:
        next_server.stop()


def test_read_client_gets_snapshot_and_interleaved_events(server):
    with store.connect() as db:
        store.write(db, store.local_host(), "cpu", [("CPU", 12.5)], 2)
    with api.Client(server.path) as client:
        snapshot = client.request("state", {"jobs":["cpu"]})
        row = snapshot["readings"]["cpu"]
        assert list(store.decode(row["rows"], row["extra"])) == [["CPU", 12.5]]
        client.request("subscribe", {"patterns":["observe"], "after":0})
        id = log.Log().append("observe", "collector:test", {"text":"changed"})
        # A request can arrive while the subscription has an event waiting.
        assert client.request("status")["version"] == api.VERSION
        event = next(client.events())
        assert event["id"] == id


def test_read_client_cannot_promote_itself(server):
    with api.Client(server.path) as client:
        with pytest.raises(api.Refused, match="owner connection required"):
            client.request("decide", {"by":"cli", "src":"owner:cli"})


def test_idle_handshake_is_closed(server, settings):
    settings(**{"daemon.connect_seconds":.05})
    with connect(server) as sock:
        assert sock.recv(1) == b""


def test_connection_limit_preserves_existing_client(server, settings):
    from tests.helpers import until
    settings(**{"bus.max_clients":1})
    with connect(server) as first, first.makefile("rwb", buffering=0) as stream:
        assert until(lambda: len(server.connections) == 1)
        with connect(server) as extra:
            assert extra.recv(1) == b""
        assert exchange(stream, {"type":"connect", "version":api.VERSION})["type"] == "connected"
        assert exchange(stream, {"type":"req", "id":1, "method":"status"})["ok"]
