"""Live structure and message counts. Store edges count messages, not SQLite I/O operations."""
import json
import os
import sqlite3
import sys
import time
from collections import Counter
from contextlib import closing

from lucytop.core import config
from lucytop.models import jobs
from lucytop.plane import bus, store
from lucytop.storage import message

FUNCTIONS = {"collector":"machine readings", "tasks":"background tools and model work", "librarian":"mind, index and recall",
             "session":"voices, scheduler and approvals", "tools":"approved owner catalog acts"}
STORES = {"state.sqlite3":"world record", "mind.sqlite3":"idea graph", "knowledge.sqlite3":"library and vectors",
          "journal.sqlite3":"activity journal", "baseline.sqlite3":"Lazy measurements", "catalog.sqlite3":"catalog"}


def topology(runtime, db):
    components = [{"name":"lucyd", "state":"up", "kind":"process", "pid":os.getpid(), "function":"gateway, leases and terminals"}]
    for child in runtime.children:
        name = "collector" if "--daemon-child" in child.argv else child.child
        up = child.proc is not None and child.proc.poll() is None
        components.append({"name":name, "state":"up" if up else "down", "kind":"process",
                           "function":FUNCTIONS.get(name, name), **({"pid":child.proc.pid} if up else {})})
    for name, shell in list(runtime.shells.items()):
        components.append({"name":"terminal:"+name, "state":"up" if shell.status is None else "exited",
                           "kind":"terminal", "pid":shell.pid, "function":"shell"})
    for file, function in STORES.items():
        if (config.data_dir()/file).is_file():
            components.append({"name":"store:"+file, "state":"up", "kind":"store", "function":function})
    if any((config.data_dir()/"bus").glob("bus-*.sqlite3")):
        components.append({"name":"store:log", "state":"up", "kind":"store", "function":"durable machine bus"})
    readings = store.read(db, store.local_host(), ["applications", "model_servers"])
    now = time.time()
    def fresh(name):
        r = readings.get(name)
        return r is not None and r.error is None and now-r.collected_at <= float(config.get("collector.stale_factor"))*(r.expires_at-r.collected_at)
    apps = readings.get("applications")
    for app in getattr(apps.rows, "apps", ()) if apps is not None and apps.error is None else ():
        components.append({"name":"app:"+str(app.get("id") or app.get("name") or app["pid"]), "kind":"app",
                           "state":str(app.get("state", "up")) if fresh("applications") else "stale", "pid":int(app["pid"])})
    phases = dict(runtime.models.phases)
    leases = Counter(runtime.models.leases.copy().values())
    for server in jobs.state(db)["servers"]:
        components.append({"name":"provider:"+server["id"], "kind":"provider", "function":server["kind"],
                           "state":("up" if server["up"] else "down") if fresh("model_servers") else "stale",
                           "leases":leases[server["id"]], **({"phase":phases[server["id"]]} if server["id"] in phases else {})})
    return {"components":sorted(components, key=lambda c:c["name"])}


class Publisher:
    def __init__(self, runtime):
        self.runtime, self.previous, self.next_map, self.edges = runtime, None, 0, Counter()

    def feed(self, event):
        topic = event["topic"]
        if topic in ("system.topology", "system.map"):
            return
        envelope = event.get("envelope") or {}
        kind = message.kind_of(topic)
        src = envelope.get("src") or message.sender(topic, event["source"])
        dst = envelope.get("dst") or (kind.to if kind else None) or "all"
        self.edges[src, dst] += 1
        target = ("state.sqlite3" if topic.startswith("state.changed.") else "mind.sqlite3" if topic.startswith("idea.")
                  else "knowledge.sqlite3" if topic.startswith("knowledge.") else None)
        if target:
            self.edges[src, "store:"+target] += 1
        if kind and kind.lane == "durable":
            self.edges[src, "store:log"] += 1

    def step(self, db, now=None):
        now = time.monotonic() if now is None else now
        current, pending = topology(self.runtime, db), []
        if current != self.previous:
            pending.append(("system.topology", current))
        if now >= self.next_map:
            pending.append(("system.map", {"edges":[{"from":src, "to":dst, "n":n} for (src,dst),n in sorted(self.edges.items())]}))
        for topic, body in pending:
            bound = int(config.get("bus.message_bytes"))
            if len(json.dumps(store.mask(body)).encode()) > bound:
                raise ValueError(f"{topic} exceeds the transport bound")
            store.publish(db, topic, "lucytop", body, limit=bound)
            if topic == "system.topology":
                self.previous = current
            else:
                self.edges.clear()
                self.next_map = now+max(.05, float(config.get("daemon.map_seconds")))

    def run(self, stop):
        follower = bus.Follower(["*"])
        try:
            with closing(store.open_db()) as db:
                while not stop.is_set():
                    try:
                        for event in follower.drain():
                            self.feed(event)
                        self.step(db)
                    except (OSError, ValueError, sqlite3.Error) as exc:
                        print(f"system map: {store.mask(str(exc))}", file=sys.stderr, flush=True)
                    stop.wait(max(.05, float(config.get("daemon.map_seconds"))))
        finally:
            follower.close()
