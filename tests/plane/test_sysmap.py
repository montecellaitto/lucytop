import json
from types import SimpleNamespace

from lucytop.models import jobs
from lucytop.plane import store, sysmap


def runtime():
    process = SimpleNamespace(pid=42, returncode=None)
    process.poll = lambda: process.returncode
    child = SimpleNamespace(child="session", argv=["session"], proc=process)
    return SimpleNamespace(children=[child], shells={}, models=SimpleNamespace(phases={}, leases={})), process


def test_topology_follows_process_lifetime_and_existing_stores(monkeypatch):
    owner, process = runtime()
    owner.models.phases["ollama"] = "busy"
    owner.models.leases.update(first="ollama", second="ollama")
    monkeypatch.setattr(jobs, "state", lambda db: {"servers":[{"id":"ollama", "kind":"ollama", "up":True}]})
    with store.connect() as db:
        got = {c["name"]:c for c in sysmap.topology(owner, db)["components"]}
        assert got["session"]["pid"] == 42 and got["session"]["state"] == "up"
        assert got["session"]["function"] == "voices, scheduler and approvals"
        assert got["store:state.sqlite3"]["state"] == "up"
        assert "store:absent.sqlite3" not in got
        assert got["provider:ollama"]["leases"] == 2 and got["provider:ollama"]["phase"] == "busy"
        assert got["provider:ollama"]["state"] == "stale"
        process.returncode = 1
        stopped = {c["name"]:c for c in sysmap.topology(owner, db)["components"]}
        assert stopped["session"]["state"] == "down" and "pid" not in stopped["session"]


def test_map_coalesces_edges_and_store_counts_without_counting_itself(monkeypatch, settings):
    settings(**{"daemon.map_seconds":.25})
    owner, _ = runtime()
    monkeypatch.setattr(jobs, "state", lambda db: {"servers":[]})
    publisher = sysmap.Publisher(owner)
    with store.connect() as db:
        publisher.step(db, now=0)
        publisher.feed({"topic":"observe", "source":"collector:test", "envelope":{"dst":"librarian"}})
        publisher.feed({"topic":"observe", "source":"collector:test", "envelope":{"dst":"librarian"}})
        publisher.feed({"topic":"system.map", "source":"lucytop", "payload":{}})
        for now in (.01, .1, .24, .25, .26, .5):
            publisher.step(db, now=now)
        maps = [json.loads(r[0]) for r in db.execute("SELECT payload FROM events WHERE topic='system.map' ORDER BY id")]
        assert len(maps) == 3
        edges = {(e["from"],e["to"]):e["n"] for e in maps[1]["edges"]}
        assert edges == {("collector:test","librarian"):2, ("collector:test","store:log"):2}
        assert maps[2]["edges"] == []
        assert db.execute("SELECT COUNT(*) FROM events WHERE topic='system.topology'").fetchone()[0] == 1
