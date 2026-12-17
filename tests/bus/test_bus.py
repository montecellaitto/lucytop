"""The bus on the log: resume past the outbox, old clients, no server, and the interface both backends meet."""
import contextlib
import sys
import threading

import pytest

import lucytop.plane.bus as plane
import lucytop.plane.store as lucy_store
import lucytop.storage.bus as lucy_bus
import lucytop.storage.log as lucy_log
import lucytop.storage.relay as relay
from tests.helpers import until
from tests.plane.test_lucy_bus import Sink, fast, pub, raw, server  # noqa: F401


def gone(ids):
    """The outbox drops these, as retention does once they are on the log."""
    with lucy_store.connect() as db:
        relay.drain(db, whole=True)
        with db:
            db.executemany("DELETE FROM events WHERE id=?", [(i,) for i in ids])


@pytest.mark.parametrize("live", [False, True])
@pytest.mark.parametrize("batch", [2, 500])
def test_a_resume_from_before_the_outbox_reads_the_log(live, batch, request, monkeypatch, settings):
    monkeypatch.setattr(plane, "BATCH", batch)
    monkeypatch.setattr(relay, "BATCH", 5)                                 # so that the log rolls between batches
    settings(**{"bus.roll_mb": 0.1})
    ids = [pub("stream.lucy", {"n": n, "pad": "x"*3000}) for n in range(60)]
    pub("state.changed.power")
    gone(ids[:50])
    assert len(lucy_log.Log().segments()) > 1
    if live:
        request.getfixturevalue("server")
    sink = Sink(["stream.*", "state.*"], after=ids[4])
    last = pub("stream.lucy", {"n": 60})
    assert until(lambda: sink.ids()[-1:] == [last])
    sink.close()
    assert [e["topic"] for e in sink.got].count("bus.gap") == 1 and sink.got[0]["topic"] == "bus.gap"   # live ones may be gone
    said = [e for e in sink.got if e["topic"] == "stream.lucy"]
    assert [e["id"] for e in said] == [*ids[5:], last]                     # each once, in order, whichever file
    assert [e["payload"]["n"] for e in said] == list(range(5, 61))


def test_the_server_gives_the_log_id_too(server):  # noqa: F811
    lucy_log.Log().tidy()                                                  # the file is there: making it can outlast the server's wait
    sink = Sink(["*"], after=0)
    a, b = pub("stream.lucy", {"n": 1}), pub("state.changed.power")
    assert until(lambda: sink.ids() == [a, b])
    sink.close()
    assert [e.get("log") for e in sink.got] == [2, None]                   # 1 says its cause was not recorded


def test_a_client_from_before_the_log_is_served_as_before(server):  # noqa: F811
    ids = [pub("stream.lucy", {"n": n}) for n in range(6)]
    gone(ids[:3])
    with contextlib.closing(raw({"topics": ["*"], "after": 1})) as s:
        data = b""
        while data.count(b"\n") < 5:
            data += s.recv(65536)
    got = [plane.json.loads(x) for x in data.splitlines()]
    assert got[0]["topic"] == "bus.gap" and got[0]["id"] == ids[3]-1 and got[1] == {"ready": ids[3]-1}
    assert [e["id"] for e in got[2:]] == ids[3:] and all("log" not in e for e in got)


def test_publishing_needs_no_server_and_a_later_one_delivers_once():
    sink = Sink(["stream.*"], after=0)
    ids = [pub("stream.lucy") for _ in range(5)]
    assert until(lambda: sink.ids() == ids)
    s = plane.Server()
    assert s.start()
    ids += [pub("stream.lucy") for _ in range(5)]
    assert until(lambda: sink.ids() == ids)
    assert until(lambda: len(lucy_log.Log().read()) == 2*10)                # each with the observe it hangs from
    s.stop()
    sink.close()
    assert sink.ids() == ids


def test_a_log_nobody_can_write_holds_no_subscriber_up(server, monkeypatch):  # noqa: F811
    sink = Sink(["stream.*"], after=0)
    with lucy_log.Log().writing():                                         # another process holds it
        id = pub("stream.lucy")
        assert until(lambda: sink.ids() == [id])
    assert until(lambda: len(lucy_log.Log().read()) == 2)                  # and it catches up after
    sink.close()


class Fake:
    """A JetStream that several machines share."""
    stored = None

    def __init__(self, stored):
        self.stored, self.at, self.dead = stored, 0, False

    def publish(self, subject, data, msg_id):
        if self.dead:
            raise ConnectionError
        self.stored.setdefault(msg_id, data)

    def fetch(self):
        for data in list(self.stored.values())[self.at:]:
            yield data, lambda: setattr(self, "at", self.at+1)


@pytest.fixture(params=["sqlite", "nats"])
def bus(request):
    return lucy_bus.SqliteBus() if request.param == "sqlite" else lucy_bus.NatsBus(Fake({}), "mac")


def test_both_backends_meet_the_interface(bus):
    a = bus.append("say", "owner", {"text": "hello"})
    b = bus.append("response", "lucy", {"text": "hi"}, cause=a)
    stop, got = threading.Event(), []

    def follow():
        for m in bus.subscribe(["say", "response", "stream.*", "logs.*"], after=a, stop=stop):
            got.append((m["topic"], m["id"]))
    t = threading.Thread(target=follow, daemon=True)
    t.start()
    assert until(lambda: got == [("response", b)])
    pub("stream.owner", {"text": "through the outbox"}, "owner")
    assert until(lambda: got[-1] == ("stream.owner", 3))
    pub("logs.batch")
    assert until(lambda: got[-1] == ("logs.batch", None))
    stop.set()
    t.join(5)
    assert [m["id"] for m in bus.replay()] == [1, 2, 3] and bus.query(text="hello")[0]["id"] == a


def test_two_machines_share_each_message_once(tmp_path):
    stored = {}
    one = lucy_bus.NatsBus(Fake(stored), "one", lucy_log.Log(tmp_path/"1"))
    two = lucy_bus.NatsBus(Fake(stored), "two", lucy_log.Log(tmp_path/"2"))
    a = one.append("say", "owner", {"text": "hello"})
    one.append("response", "lucy", {"text": "hi"}, cause=a)
    one.append("say", "owner", {"text": "private"}, local_only=1)
    one.client.dead = True
    with pytest.raises(ConnectionError):
        one.share()
    one.client.dead = False
    assert one.share() == 2 and one.share() == 0                           # a broken line loses nothing
    assert two.receive() == 2 and two.share() == 0                         # and what came is not sent back
    two.client.at = 0
    assert two.receive() == 0                                              # delivered again: kept once
    assert [(m["src"], m["body"]["text"]) for m in two.replay()] == [("one/owner", "hello"), ("one/lucy", "hi")]
    assert [m["id"] for m in two.query(ref="one:1")] == [2, 1]            # the answer still names its cause


def test_the_cli_shows_what_is_kept():
    import argparse
    import io
    parser, out = argparse.ArgumentParser(), io.StringIO()
    plane.add_flags(parser)
    for n in range(3):
        pub("stream.owner", {"text": f"line {n}"}, "owner")
    pub("pause.on", source="cli")
    with lucy_store.connect() as db:
        relay.drain(db)
    assert plane.run_cli(parser.parse_args(["--bus", "log", "stream.*"]), out) == 0
    lines = out.getvalue().splitlines()
    assert [x.split()[0] for x in lines[:3]] == ["#1", "#2", "#3"] and lines[3].startswith("4 messages kept")
    assert lines[1].split(maxsplit=2)[2] == "say (stream.owner) owner → all [m2]  line 1"


def cli(*args, stop=None):
    import argparse
    import io
    parser, out = argparse.ArgumentParser(), io.StringIO()
    plane.add_flags(parser)
    assert plane.run_cli(parser.parse_args(["--bus", *args]), out, stop) in (0, 1)
    return out.getvalue().splitlines()


def test_a_trail_shows_what_led_here_and_what_came_of_it():
    with lucy_store.connect() as db:
        line = lucy_store.publish(db, "stream.owner", "owner", {"text": "what fills\nthe \x1b[31mdisk?", "thread": {"id": 7, "topic": "disk"}}, src="owner:mind")
        given = lucy_store.publish(db, "deliver", "lucytop", {"text": "x", "of": "note"}, src="session:host", dst="session:lucy", cause=line)
        call = lucy_store.publish(db, "tool.call", "lucy", {"tool": "recall", "args": {"query": "disk"}}, cause=given)
        lucy_store.publish(db, "tool.result", "tools", {"tool": "recall", "ok": True, "ms": 12.0, "text": "5 found"}, src="tools:recall", dst="session:lucy", cause=call)
        lucy_store.publish(db, "response", "lucy", {"status": "answered", "answer": "caches"}, cause=given)
        lucy_store.publish(db, "stream.owner", "owner", {"text": "other"}, src="owner:cli")
        relay.drain(db)
    got = cli("trail", "#2")
    assert got[0].endswith("say (stream.owner) owner:mind → all [7]  what fills the [31mdisk?") and got[1].startswith("▸ #2")
    assert "\x1b" not in "".join(got) and [x.lstrip(" ▸└").split()[0] for x in got] == ["#1", "#2", "#3", "#4", "#5"]
    assert got[2].endswith("tool.call session:lucy → tools ← #2 [7]  recall(query=disk)") and got[2].startswith("  └ #3")
    assert got[3].startswith("    └ #4") and got[3].endswith("recall ok in 12 ms: 5 found") and got[4].startswith("  └ #5")
    assert cli("trail", "99") == ["there is no message #99"]
    assert [x.split()[0] for x in cli("log", "--conversation", "#7")[:-1]] == ["#1", "#2", "#3", "#4", "#5"]
    assert cli("status")[0] == "6 messages kept; every one since the contracts says what led to it"
    pub("stack.write", {"by": "Lucy"}, "lucy")
    with lucy_store.connect() as db:
        relay.drain(db)
    assert cli("status")[0] == "8 messages kept, 1 of them since the contracts without a recorded cause"


def test_tail_follows_one_conversation():
    with lucy_store.connect() as db:
        lucy_store.publish(db, "stream.owner", "owner", {"text": "before", "thread": {"id": 7, "topic": "disk"}}, src="owner:mind")
        relay.drain(db)
    stop, got = threading.Event(), []

    class Out:
        def write(self, text):
            got.append(text.strip())
            if "last" in text:
                stop.set()

        def flush(self):
            pass
    import argparse
    parser = argparse.ArgumentParser()
    plane.add_flags(parser)
    t = threading.Thread(target=plane.run_cli, args=(parser.parse_args(["--bus", "tail", "--conversation", "7"]), Out(), stop))
    t.start()
    with lucy_store.connect() as db:
        a = lucy_store.publish(db, "stream.owner", "owner", {"text": "elsewhere"}, src="owner:mind")
        b = lucy_store.publish(db, "stream.owner", "owner", {"text": "more", "thread": {"id": 7, "topic": "disk"}}, src="owner:mind")
        lucy_store.publish(db, "stream.lucy", "lucy", {"text": "elsewhere too"}, cause=a)
        lucy_store.publish(db, "stream.lucy", "lucy", {"text": "last"}, cause=b)
    t.join(10)
    assert not t.is_alive() and [x.rsplit("  ", 1)[1] for x in got if x] == ["before", "more", "last"]


def test_the_nats_client_is_imported_only_when_chosen():
    assert isinstance(lucy_bus.open_bus(), lucy_bus.SqliteBus) and "nats" not in sys.modules
