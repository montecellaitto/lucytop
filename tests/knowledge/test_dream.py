"""Dreaming (plan 29 Task 9, design 26 §4.11): idle upkeep in small interruptible steps that wakes on activity. Idle
needs every condition (no owner input in tmux or the journal, CPU under the cap, not on battery, not paused); coalescing
is a memory_coalesce task whose text is only proposed (a memory action the owner approves) and applied in one
transaction. A fake tmux on PATH, a scratch store, a FakeEmbedder; no provider."""
import json
import time

import pytest

import lucytop.llm.gateway as lucy_llm
import lucytop.plane.actions as actions
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as pause
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as tasks
from lucytop.knowledge import dream, memory
from lucytop.knowledge.engine import NumpyEngine

BASE = "nginx restarts after the config reload fails on port 443 every morning"


def variant(i):
    words = BASE.split()
    words[(i*3) % len(words)] = f"variant{i}"
    return " ".join(words)


@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


@pytest.fixture
def engine(fake_embedder):
    return NumpyEngine(fake_embedder.model, fake_embedder.dim)


@pytest.fixture
def tmux(tmp_path, monkeypatch):
    """tmux(activity=None, code=0, hang=False): a fake tmux first on PATH printing one client_activity line."""
    folder = tmp_path/"faketmux"
    monkeypatch.setenv("LUCYTOP_SOCKET", "lucytop-test-dream")
    monkeypatch.setenv("PATH", f"{folder}:{__import__('os').environ['PATH']}")

    def make(activity=None, code=0, hang=False):
        folder.mkdir(exist_ok=True)
        body = "sleep 5\n" if hang else ("" if activity is None else f"echo {int(activity)}\n")+f"exit {code}\n"
        (folder/"tmux").write_text("#!/bin/sh\n"+body)
        (folder/"tmux").chmod(0o755)
    make()
    return make


def reading(db, job, rows, now):
    with db:
        db.execute("INSERT OR REPLACE INTO latest(host,job,collected_at,expires_at,rows,extra,error,source) VALUES(?,?,?,?,?,?,?,?)",
                   (lucy_store.local_host(), job, now, now+600, json.dumps(rows), None, None, "collector"))


class Call:
    def __init__(self, result):
        self.result = result

    def poll(self):
        return self.result

    def cancel(self):
        pass


@pytest.fixture
def gateway(monkeypatch):
    calls, answer = [], [{}]

    def start(d, run, prompt, payload):
        calls.append({"run": run, "payload": json.loads(payload)})
        return Call(lucy_llm.Result(json.dumps(answer[0]), {"in_bytes": len(payload), "out_bytes": 10, "truncated": False},
                                    "claude", None, 5, "ok", ""))
    monkeypatch.setattr(tasks, "_start", start)
    runner = tasks.Runner("h")
    runner.calls, runner.answer = calls, lambda body: answer.__setitem__(0, body)
    return runner


def cluster(db, engine, emb, n=3, pinned=()):
    ids = [memory.remember(variant(i), pinned=i in pinned) for i in range(n)]
    memory.index(db, engine, emb)
    return ids


def test_idle_requires_all_conditions(db, tmux, settings):
    now = time.time()
    settings(**{"dream.idle_minutes": 5, "dream.cpu_max": 30, "dream.on_battery": False})
    reading(db, "cpu", [["CPU", 4.0]], now)
    reading(db, "power", [["Power", "AC Power"], ["Battery", "80% charged"]], now)
    tmux(now-3600)
    assert dream.idle(now, db) == (True, "idle")
    tmux(now-60)                                           # a LucyTop client typed a minute ago
    assert dream.idle(now, db) == (False, "owner active")
    tmux(code=1)                                           # no LucyTop server: tmux says nothing
    assert dream.idle(now, db)[0]
    with db:
        lucy_journal.record_now(db, "lazy", "request", "how big is the disk", at=now-30)
    assert dream.idle(now, db) == (False, "owner active")
    assert dream.idle(now+600, db)[0]
    reading(db, "cpu", [["CPU", 75.0]], now+600)
    assert dream.idle(now+600, db) == (False, "cpu 75% over 30%")
    reading(db, "cpu", [["CPU", 5.0]], now+600)
    reading(db, "power", [["Power", "Battery Power"]], now+600)
    assert dream.idle(now+600, db) == (False, "on battery")
    settings(**{"dream.on_battery": True})
    assert dream.idle(now+600, db)[0]
    pause.on(db, "cli")
    assert dream.idle(now+600, db) == (False, "paused")


def test_idle_tmux_call_is_bounded(db, tmux, settings):
    settings(**{"collector.call_timeout": 0.2})
    tmux(hang=True)
    began = time.monotonic()
    assert dream.idle(time.time(), db) == (False, "tmux did not answer")
    assert time.monotonic()-began < 3


def test_coalesce_creates_one_archives_originals(db, engine, fake_embedder, gateway, settings):
    settings(**{"memory.merge_similarity": 0.6})
    a, b, c = cluster(db, engine, fake_embedder)
    other = memory.remember("the backup disk is called Ark")
    memory.link(a, other, "about")
    memory.link(b, c, "follows")
    d = dream.Dreamer(engine=engine)
    assert d.step(db) == "coalesce"
    (run,) = tasks.runs(db, "memory_coalesce")
    assert {m["id"] for m in run["input"]["input"]["members"]} == {a, b, c}
    assert d.step(db) != "coalesce"                         # one coalesce in flight at a time
    gateway.answer({"text": "nginx restarts after a failed config reload on 443, most mornings", "form": "relation"})
    gateway.step(db)
    gateway.step(db)
    assert db.execute("SELECT COUNT(*) FROM memories WHERE status='active'").fetchone()[0] == 4   # only proposed so far
    (act,) = actions.listing(db, kinds=("memory",))
    actions.decide(db, act.id, "approve", "control")
    (new,) = [r for r in memory.listing(db) if r["id"] not in (a, b, c, other)]
    assert new["form"] == "relation" and new["history"][0]["op"] == "coalesce"
    assert {x["text"] for x in new["history"][0]["from"]} == {variant(0), variant(1), variant(2)}
    for mid in (a, b, c):
        r = memory.get(db, mid)
        assert r["status"] == "superseded" and r["supersedes"] == new["id"]
    assert [(l["dst"], l["kind"]) for l in memory.links(db, new["id"])] == [(other, "about")]   # union, internal dropped
    assert db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 5   # nothing deleted


def test_coalesce_never_archives_pinned(db, engine, fake_embedder, settings):
    settings(**{"memory.merge_similarity": 0.6})
    a, b, c = cluster(db, engine, fake_embedder, pinned=(0,))
    new = memory.coalesce(db, [a, b, c], "merged text")
    assert memory.get(db, a)["status"] == "active" and memory.get(db, a)["pinned"] == 1
    assert memory.get(db, b)["status"] == "superseded" and memory.get(db, new)["status"] == "active"


def test_half_done_coalesce_rolls_back(db, engine, fake_embedder, monkeypatch):
    a, b, c = cluster(db, engine, fake_embedder)
    memory.link(a, b, "follows")
    before = [tuple(r) for r in db.execute("SELECT * FROM memories ORDER BY id")]

    def boom(*args, **kw):
        raise RuntimeError("disk vanished mid-coalesce")
    with monkeypatch.context() as m, pytest.raises(RuntimeError):
        m.setattr(memory.lucy_journal, "record_now", boom)   # the last write of the transaction fails
        memory.coalesce(db, [a, b, c], "merged")
    assert [tuple(r) for r in db.execute("SELECT * FROM memories ORDER BY id")] == before
    assert db.execute("SELECT COUNT(*) FROM memory_links").fetchone()[0] == 1
    memory.forget(c)                                       # a member changed after the proposal: stale, nothing written
    act = actions.propose(db, "memory", "coalesce", "safe", "task:memory_coalesce",
                          {"op": "coalesce", "members": [a, b, c], "text": "merged", "form": "episode"})
    with pytest.raises(ValueError):
        actions.decide(db, act, "approve", "control")
    assert actions.get(db, act).state == "stale" and db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 3


def test_wake_interrupts_between_steps(db, monkeypatch):
    """The owner starts typing while the librarian dreams: dreaming stops between steps, and inside a long step the
    idle check runs at most every dream.wake_ms."""
    answers, steps, clock = iter([(True, "idle"), (False, "owner active")]), [], [0.0]
    checks = []

    def fake_idle(now=None, db=None):
        checks.append(clock[0])
        return next(answers, (False, "owner active"))

    def long_step(d):
        for _ in range(30):                                # a long step polls awake() each 0.1 s of fake time
            clock[0] += 0.1
            if d.awake():
                steps.append("woken")
                return "partial"
        return "done"
    monkeypatch.setattr(dream, "idle", fake_idle)
    d = dream.Dreamer(catch_up=lambda awake: steps.append("catch_up") or "batch", monotonic=lambda: clock[0])
    assert d.dream(lambda: False, db) == ["catch_up"]
    assert steps == ["catch_up"]
    states = [json.loads(r[0])["state"] for r in db.execute("SELECT payload FROM events WHERE topic='dream.state' ORDER BY id")]
    assert states == ["dreaming", "awake"]                  # published on change only
    (s,) = [json.loads(r[0]) for r in db.execute("SELECT payload FROM events WHERE topic='dream.step'")]
    assert s == {"name": "catch_up", "result": "batch"}
    checks.clear()
    answers = iter([(True, "idle")]*3+[(False, "owner active")])
    clock[0] = 100.0
    d2 = dream.Dreamer(monotonic=lambda: clock[0])
    d2._last = clock[0]
    assert long_step(d2) == "partial"
    assert len(checks) <= 4 and all(b-a >= 0.5-1e-9 for a, b in zip(checks, checks[1:]))   # dream.wake_ms 500


def test_paused_no_dream_model_calls(db, engine, fake_embedder, gateway, settings, tmux):
    settings(**{"memory.merge_similarity": 0.6})
    cluster(db, engine, fake_embedder)
    pause.on(db, "cli")
    d = dream.Dreamer(engine=engine)
    assert d.dream(lambda: False, db) == []
    assert d.step(db) != "coalesce" and not tasks.runs(db, "memory_coalesce")
    pause.off(db, "cli")
    assert d.step(db) == "coalesce"
    pause.on(db, "cli")
    gateway.step(db)
    gateway.step(db)
    assert gateway.calls == [] and tasks.runs(db, "memory_coalesce")[0]["state"] == "queued"


def test_dream_calls_per_hour(db, engine, fake_embedder, settings):
    settings(**{"memory.merge_similarity": 0.6, "dream.calls_per_hour": 0})
    cluster(db, engine, fake_embedder)
    assert dream.Dreamer(engine=engine).step(db) != "coalesce" and not tasks.runs(db, "memory_coalesce")


def test_step_order_centroids_and_archive(db, engine, fake_embedder, settings):
    now = time.time()
    a = memory.remember("faded memory")
    keep = memory.remember("pinned memory", pinned=True)
    with db:
        db.execute("UPDATE memories SET last_used=?, created=? WHERE id IN (?,?)", (now-3650*86400, now-3650*86400, a, keep))
    memory.index(db, engine, fake_embedder)
    memory.forget(a)
    memory.index(db, engine, fake_embedder)                # a left its cluster: centroids are dirty
    d = dream.Dreamer(engine=engine)
    assert d.step(db) == "centroids"
    memory.remember("another faded one")
    with db:
        db.execute("UPDATE memories SET last_used=?, created=? WHERE text='another faded one'", (now-3650*86400,)*2)
    assert d.step(db) == "archive"
    assert memory.get(db, keep)["status"] == "active"
    assert d.step(db) is None                              # nothing left to do


def test_dream_tunables_are_in_schema_and_readme():
    import lucytop.core.config as lucy_config
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    for key, value in lucy_config.get("dream").items():
        assert lucy_config.validate_value(schema[f"lucytop.yaml:dream.{key}"], value) == value, key
        assert f"`{key}`" in readme, key


@pytest.mark.slow
@pytest.mark.serial
def test_big_memory_set_bounded_steps_and_writers_not_blocked(db, settings):
    """Review I4: thousands of memories. Recomputing the clusters resumes across several steps, each within
    dream.step_seconds (plus slack), never holding the store's write lock long (another writer waits < 1 s); a big
    cluster is examined only up to dream.group_max members, and the coalesce step stays bounded too."""
    import sqlite3
    import threading
    import numpy as np
    settings(**{"dream.step_seconds": 0.05})
    rng, n, dim = np.random.default_rng(7), 3000, 384
    engine = NumpyEngine("fake-384", dim)
    vecs = rng.normal(size=(n, dim)).astype(np.float32)
    base = rng.normal(size=dim).astype(np.float32)
    vecs[:300] = base+rng.normal(scale=0.01, size=(300, dim))   # one big cluster of near duplicates
    ids, now = [f"m:{i:05d}" for i in range(n)], time.time()
    with db:
        db.executemany("INSERT INTO memories(id,text,form,hard,pinned,explicit,strength,half_life,uses,successes,failures,"
                       "maturity,status,sources,created,last_used,history) VALUES(?,?,'episode',0,0,0,1,30,0,0,0,"
                       "'unverified','active','[]',?,?,'[]')", [(i, f"memory {i}", now, now) for i in ids])
        db.execute("INSERT OR REPLACE INTO meta VALUES(?, 'true')", (memory.DIRTY,))
    engine.add(["memory:"+i for i in ids], vecs, [{"kind": "memory", "at": now}]*n)
    waits, done = [], threading.Event()

    def writer():
        other = sqlite3.connect(lucy_store.path(), timeout=10, isolation_level=None)
        while not done.is_set():
            began = time.monotonic()
            other.execute("BEGIN IMMEDIATE")
            waits.append(time.monotonic()-began)
            other.execute("INSERT INTO hosts VALUES('w','w','w','w',?)", (time.time(),))
            other.execute("DELETE FROM hosts WHERE id='w'")
            other.execute("COMMIT")
            done.wait(.005)
        other.close()
    t = threading.Thread(target=writer)
    t.start()
    d, steps, spans = dream.Dreamer(engine=engine), [], []
    try:
        for _ in range(500):
            began = time.monotonic()
            name = d.step(db)
            spans.append(time.monotonic()-began)
            steps.append(name)
            if name != "centroids" or not memory._meta(db, memory.DIRTY, None):
                break
        assert steps.count("centroids") >= 2 and not memory._meta(db, memory.DIRTY, None)
        groups = memory.clusters(db)
        assert sum(len(c["members"]) for c in groups.values()) == n
        assert max(len(c["members"]) for c in groups.values()) >= 300
        began = time.monotonic()
        assert d.step(db) == "coalesce"
        spans.append(time.monotonic()-began)
        (run,) = tasks.runs(db, "memory_coalesce")
        assert 3 <= len(run["input"]["input"]["members"]) <= 50
    finally:
        done.set()
        t.join(30)
    assert max(spans) < 1.5, spans
    assert waits and max(waits) < 1.0, max(waits)


# --- fragmenting (plan 29 "Changes to later tasks" → Task 9, fragmenting) ---------------------------------------------

NGINX = ("The nginx proxy restarts after the config reload fails on port 443 every morning. Nginx logs show the reload "
         "of the proxy config failing on port 443 before the restart. The proxy config reload on port 443 is what fails. ")
PHOTOS = ("The owner keeps the photo library on the external Ark disk in the studio. Photos from the library move to the "
          "Ark disk each week. The studio Ark disk holds the whole photo library and its backups. ")


def fragmented(db, engine, emb, gateway, mid):
    d = dream.Dreamer(engine=engine, embedder=emb)
    assert d.step(db) == "fragment"
    (run,) = tasks.runs(db, "memory_fragment")
    body = run["input"]["input"]
    assert body["memory"]["id"] == mid and len(body["groups"]) >= 2
    gateway.answer({"parts": [{"text": NGINX.strip(), "form": "relation"}, {"text": PHOTOS.strip(), "form": "episode"}],
                    "index": "Two separate things: the nginx reload failures and where the photo library lives"})
    gateway.step(db)
    gateway.step(db)
    (act,) = actions.listing(db, kinds=("memory",))
    assert memory.get(db, mid)["status"] == "active"           # only proposed so far
    actions.decide(db, act.id, "approve", "control")
    return memory.get(db, mid)["supersedes"]


def test_fragment_splits_mixed_memory_into_parts_and_index(db, engine, fake_embedder, gateway):
    mixed = memory.remember(NGINX+PHOTOS)
    whole = memory.remember(NGINX*2)                           # one topic, as long: never split
    memory.index(db, engine, fake_embedder)
    index = fragmented(db, engine, fake_embedder, gateway, mixed)
    row = memory.get(db, mixed)
    assert row["status"] == "superseded" and index
    idx = memory.get(db, index)
    assert idx["form"] == "index" and idx["history"][0]["op"] == "fragment" and idx["history"][0]["from"]["text"] == (NGINX+PHOTOS).strip()
    parts = [l["src"] for l in db.execute("SELECT src FROM memory_links WHERE dst=? AND kind='part_of'", (index,))]
    assert sorted(memory.get(db, p)["text"] for p in parts) == sorted([NGINX.strip(), PHOTOS.strip()])
    assert memory.get(db, whole)["status"] == "active"
    assert dream.Dreamer(engine=engine, embedder=fake_embedder).step(db) != "fragment"   # nothing else to split


def test_fragment_never_splits_pinned(db, engine, fake_embedder, gateway):
    mixed = memory.remember(NGINX+PHOTOS, pinned=True)
    memory.index(db, engine, fake_embedder)
    assert dream.Dreamer(engine=engine, embedder=fake_embedder).step(db) != "fragment"
    assert not tasks.runs(db, "memory_fragment")
    with pytest.raises(ValueError):
        memory.fragment(db, mixed, [{"text": "a", "form": "episode"}, {"text": "b", "form": "episode"}], "index")
    act = actions.propose(db, "memory", "fragment", "safe", "task:memory_fragment",
                          {"op": "fragment", "member": mixed, "parts": [{"text": "a", "form": "episode"},
                                                                       {"text": "b", "form": "episode"}], "index": "i"})
    with pytest.raises(ValueError):
        actions.decide(db, act, "approve", "control")
    assert memory.get(db, mixed)["status"] == "active" and db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 1


def test_links_repointed_after_fragment_and_coalesce(db, engine, fake_embedder, gateway, settings):
    mixed = memory.remember(NGINX+PHOTOS)
    x, y = memory.remember("the morning checklist"), memory.remember("port 443 belongs to the proxy")
    memory.link(x, mixed, "about")
    memory.link(mixed, y, "supports")
    memory.index(db, engine, fake_embedder)
    index = fragmented(db, engine, fake_embedder, gateway, mixed)

    def dangling():
        return db.execute("SELECT COUNT(*) FROM memory_links l WHERE NOT EXISTS (SELECT 1 FROM memories m WHERE "
                          "m.status='active' AND m.id=l.src) OR NOT EXISTS (SELECT 1 FROM memories m WHERE "
                          "m.status='active' AND m.id=l.dst)").fetchone()[0]
    assert dangling() == 0
    assert [(l["dst"], l["kind"]) for l in memory.links(db, x)] == [(index, "about")]
    assert (y, "supports") in [(l["dst"], l["kind"]) for l in memory.links(db, index)]
    other = memory.remember("the nginx proxy and the photo library both matter on Mondays")
    settings(**{"memory.merge_min": 2, "memory.join": -1.0})   # coalesce's precondition: one cluster, merge_min members
    memory.index(db, engine, fake_embedder)
    memory.recluster(db, engine)
    merged = memory.coalesce(db, [index, other], "nginx reload failures and the photo library, kept apart")
    assert dangling() == 0
    assert [(l["dst"], l["kind"]) for l in memory.links(db, x)] == [(merged, "about")]
    assert (y, "supports") in [(l["dst"], l["kind"]) for l in memory.links(db, merged)]
    assert len(db.execute("SELECT * FROM memory_links WHERE dst=? AND kind='part_of'", (merged,)).fetchall()) == 2


def test_fragment_tunables_present():
    import lucytop.core.config as lucy_config
    assert lucy_config.get("memory.fragment_split") == 0.6 and lucy_config.get("memory.fragment_min_chars") == 400
