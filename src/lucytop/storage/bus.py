"""The machine bus as one interface (57 §5): append, subscribe, replay, query, forget, whatever carries it.

SqliteBus is the default and all a single machine needs. NatsBus (bus.backend: nats, the `team` extra) is a SqliteBus,
this machine's own durable copy, that also shares its durable messages with other machines over NATS JetStream. Its
client is imported only when it is chosen."""
import contextlib
import json
import queue
import re
import sqlite3
import threading

import lucytop.core.config as lucy_config
import lucytop.plane.bus as lucy_bus
import lucytop.plane.store as lucy_store
import lucytop.storage.log as lucy_log
import lucytop.storage.message as lucy_message
import lucytop.storage.relay as lucy_relay


class SqliteBus:
    def __init__(self, log=None):
        self.log = log or lucy_log.Log()

    def append(self, kind, src, body, **fields):
        """A durable message's id, once it is on disk."""
        return self.log.append(kind, src, body, **fields)

    def replay(self, after=0, patterns=None, limit=lucy_log.BATCH):
        """The durable messages after an id, in order."""
        return self.log.read(after, patterns, limit)

    def query(self, **wanted):
        return self.log.query(**wanted)

    def subscribe(self, patterns=None, after=None, stop=None):
        """Every durable message after an id (default: from now), each once and in the log's order, then as they come; live
        ones among them, with id None. It works with no server: what waits in the outbox is moved on from here."""
        stop, last = stop or threading.Event(), self.log.last() if after is None else after
        live = lucy_bus.Follower(lucy_message.topics_of(patterns))
        try:
            while not stop.is_set():
                with contextlib.suppress(sqlite3.Error, OSError):
                    self._relay()
                got = self.replay(last, patterns)
                for m in got:
                    last = m["id"]
                    yield m
                for e in live.drain():
                    if lucy_log.lane(e["topic"]) == "live":
                        kind, said = lucy_message.of(e["topic"], e["source"], e.get("envelope"))
                        cause = self._cause(said.get("cause"))
                        led = self.query(since_id=cause-1, until_id=cause, limit=1) if cause else None
                        yield {"id": None, "at": e["at"], "topic": e["topic"], "conversation": led[0]["conversation"] if led else None,
                               **said, "kind": kind, "body": e["payload"], "cause": cause}
                if len(got) < lucy_log.BATCH:
                    stop.wait(float(lucy_config.get("bus.poll_seconds")))
        finally:
            live.close()

    def _cause(self, name):
        """A live message's cause (an outbox id, or "#<id>") as the log's id; None when it isn't there."""
        if isinstance(name, str):
            return int(name[1:])
        with contextlib.suppress(sqlite3.Error, OSError), lucy_store.connect() as db:
            for _ in range(8):   # back through other live ones to the nearest that is kept
                if name is None or isinstance(name, str):
                    return name and int(name[1:])
                if at := self.log.at(lucy_relay.store_id(db), name):
                    return at
                row = db.execute("SELECT envelope FROM events WHERE id=?", (name,)).fetchone()
                name = row and lucy_message.decode(row[0]).get("cause")

    def _relay(self):
        file = self.log.folder.parent/"state.sqlite3"
        if file.is_file():
            with lucy_store.lucy_db.pooled(file, lambda: lucy_store.open_db(file)) as db:
                lucy_relay.drain(db, self.log)

    def forget(self, needles=(), ids=(), by="owner", target=""):
        """The owner's forget, for knowledge/erase.py only."""
        return self.log.forget(needles, ids, by, target)


class NatsBus(SqliteBus):
    """client: publish(subject, data, msg_id) returns once JetStream has stored it; fetch() gives the (data, ack) that came
    since. Each machine's messages are known by <machine>:<id>, so one that comes twice is kept once."""

    def __init__(self, client, machine, log=None):
        super().__init__(log)
        self.client, self.machine = client, re.sub(r"[^A-Za-z0-9-]", "-", machine)

    def share(self):
        """Send on what this machine has said since last time; how many. A crash may send one again, never skip one."""
        with self.log.index() as db:
            db.execute("CREATE TABLE IF NOT EXISTS shared(backend TEXT PRIMARY KEY, last INTEGER NOT NULL)")
            at = (db.execute("SELECT last FROM shared WHERE backend='nats'").fetchone() or (0,))[0]
            n = 0
            for m in self.log.read(at):
                if not (m["outbox"] or "").startswith("nats/") and not m["local_only"]:
                    self.client.publish(f"lucytop.{m['kind']}", json.dumps({**m, "machine": self.machine}).encode(), f"{self.machine}:{m['id']}")
                    n += 1
                with db:
                    db.execute("INSERT OR REPLACE INTO shared VALUES('nats', ?)", (m["id"],))
        return n

    def receive(self):
        """Keep what other machines said; how many were new. Their own ids stay as refs: an id counts on one machine only."""
        n = 0
        for data, ack in self.client.fetch():
            m = json.loads(data)
            if m["machine"] != self.machine:
                name = f"nats/{m['machine']}:{int(m['id']):015d}"
                refs = [(f"{m['machine']}:{m['id']}", "origin"), *([(f"{m['machine']}:{m['cause']}", "cause")] if m["cause"] else [])]
                with self.log.writing() as db:
                    if not db.execute("SELECT 1 FROM events WHERE outbox=?", (name,)).fetchone():
                        said = {k: m[k] for k in ("topic", "dst", "intent", "item", "confidence") if m.get(k) is not None}
                        if m.get("conversation"):   # its number counts on that machine only, as its id does
                            said["conversation"] = f"{m['machine']}/{m['conversation']}"
                        self.log.insert(db, m["at"], m["kind"], f"{m['machine']}/{m['src']}", lucy_log.encode(lucy_store.mask(m["body"])), refs,
                                        outbox=name, **said)
                        n += 1
            ack()
        return n


class JetStream:
    """The real client, on a thread of its own (nats-py is asyncio)."""

    def __init__(self, url, machine):
        import asyncio
        import nats
        self.got, self.loop = queue.Queue(), asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, name="lucytop-nats", daemon=True).start()
        self._do = lambda work: asyncio.run_coroutine_threadsafe(work, self.loop).result(10)

        async def start():
            self.nc = await nats.connect(url)
            self.js = self.nc.jetstream()
            await self.js.add_stream(name="lucytop", subjects=["lucytop.>"])
            await self.js.subscribe("lucytop.>", durable=machine, cb=self._came, manual_ack=True)
        self._do(start())

    async def _came(self, msg):
        self.got.put(msg)

    def publish(self, subject, data, msg_id):
        self._do(self.js.publish(subject, data, headers={"Nats-Msg-Id": msg_id}))

    def fetch(self):
        while True:
            try:
                msg = self.got.get_nowait()
            except queue.Empty:
                return
            yield msg.data, lambda msg=msg: self._do(msg.ack())


def open_bus():
    """The bus config bus.backend names."""
    if lucy_config.get("bus.backend") != "nats":
        return SqliteBus()
    machine = lucy_store.local_host()
    return NatsBus(JetStream(lucy_config.get("bus.nats_url"), machine), machine)
