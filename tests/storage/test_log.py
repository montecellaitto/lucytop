"""The log (57 §5, 60 §3.6): ids, rolls, search, what it refuses, and nothing acknowledged is lost."""
import contextlib
import os
import random
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.storage.features as lucy_features
import lucytop.storage.log as lucy_log


@pytest.fixture
def settings(monkeypatch):
    real, mine = lucy_config.get, {}
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: mine[key] if key in mine else real(key, *a))
    return lambda **kw: mine.update(kw)


@pytest.fixture
def log():
    return lucy_log.Log()


def say(log, text, **more):
    return log.append("say", "owner", {"text": text}, **more)


def test_append_then_read(log):
    a = say(log, "the disk is full", conversation="c1")
    b = log.append("response", "session:lucy", {"text": "clearing caches"}, cause=a, refs=["disk:data", ("idea:1", "about")])
    assert (a, b, log.last()) == (1, 2, 2)
    got = log.read()
    assert [(m["id"], m["kind"], m["body"]["text"], m["cause"]) for m in got] == \
        [(1, "say", "the disk is full", None), (2, "response", "clearing caches", 1)]
    assert [m["id"] for m in log.causes(b)] == [b, a]
    assert not any(os.lstat(p).st_mode & 0o077 for p in [log.folder, *log.folder.iterdir()])


def test_what_it_refuses(log, settings):
    settings(**{"bus.message_bytes": 300})
    for kind, src, body, more, why in (("response", "lucy", {}, {}, "needs its cause"), ("say", "", {}, {}, "who sent it"),
                                       ("say", "owner", {"text": "é"*200}, {}, "over the 300"), ("logs.batch", "collector", {}, {}, "is live"),
                                       ("say", "session:lucy", {}, {}, "only an owner door"), ("pause.on", "lucy", {}, {}, "only an owner door"),
                                       ("decide", "owner:lucy", {}, {}, "not an owner door|only an owner door"), ("never.heard.of", "lucy", {}, {}, "not a kind"),
                                       ("response", "lucy", {}, {"cause": 99}, "no message #99"), ("stream.lucy", "lucy", {}, {}, "needs its cause"), ("say", "owner", {}, {"nope": 1}, "not a field")):
        with pytest.raises(lucy_log.Refused, match=why):
            log.append(kind, src, body, **more)
    assert log.read() == []


def test_secrets_never_reach_it(log):
    say(log, "token ghp_abcdefghijklmnopqrstuvwxyz0123456789")
    assert "ghp_abc" not in str(log.read())


@pytest.mark.parametrize("version", [None, (3, 30, 0)])
def test_it_rolls_and_everything_still_reads_as_one(log, settings, version):
    log.sql = lucy_features.of(version)
    settings(**{"bus.roll_mb": 0.12})
    ids = [say(log, f"line {i} "+"x"*1500, conversation="even" if i % 2 == 0 else "odd") for i in range(150)]
    files = log.segments()
    assert ids == list(range(1, 151)) and len(files) > 2
    assert [p.name for p in files[:2]] == [f"bus-{time.strftime('%Y')}.sqlite3", f"bus-{time.strftime('%Y')}-b.sqlite3"]
    log.settle()
    assert [p.stat().st_mode & 0o777 for p in files] == [0o400]*(len(files)-1)+[0o600]
    for after in range(0, 151, 7):                                        # resume anywhere, across the files
        assert [m["id"] for m in log.read(after, limit=1000)] == list(range(after+1, 151))
    assert [m["id"] for m in log.read(3, limit=60)] == list(range(4, 64))
    assert [m["id"] for m in log.query(conversation="odd", limit=100)] == list(range(150, 0, -2))
    assert [m["body"]["text"][:6] for m in log.query(text="line 3")] == ["line 3"]
    with log.index() as db:
        import lucytop.storage.backup as lucy_backup
        assert dict(db.execute("SELECT name, sha256 FROM segments")) == {p.name: lucy_backup.sha256(p) for p in files[:-1]}


def test_a_new_year_is_a_new_file(log, monkeypatch):
    say(log, "old")
    real = time.strftime
    year = str(int(real("%Y"))+1)
    monkeypatch.setattr(lucy_log.time, "strftime", lambda fmt, *a: year if fmt == "%Y" else real(fmt, *a))
    assert say(log, "new") == 2
    assert [p.name for p in log.segments()] == [f"bus-{int(year)-1}.sqlite3", f"bus-{year}.sqlite3"]


def test_file_names_sort_in_the_order_they_are_made():
    made = [""]
    for _ in range(80):
        made.append(lucy_log._next(made[-1]))
    assert made == sorted(made) and len(set(made)) == 81


def test_a_roll_that_died_half_way_gives_no_id_twice(log, settings):
    for i in range(3):
        say(log, str(i))
    first = log.segments()[0]
    log._make(first.with_name(first.name.replace(".sqlite3", "-b.sqlite3")), seed=3)   # made, and then the process died
    assert say(log, "next") == 4 and [m["id"] for m in log.read()] == [1, 2, 3, 4]


def test_many_writers_one_order(log, settings):
    settings(**{"bus.roll_mb": 0.1})
    got = []

    def write(n):
        mine = lucy_log.Log()
        for i in range(40):
            got.append(mine.append("observe", f"w{n}", {"n": i, "pad": "x"*900}))
    threads = [threading.Thread(target=write, args=(n,)) for n in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(got) == list(range(1, 201))
    rows = log.read(limit=1000)
    assert [m["id"] for m in rows] == list(range(1, 201)) and len(log.segments()) > 1
    for n in range(5):
        assert [m["body"]["n"] for m in rows if m["src"] == f"w{n}"] == list(range(40))


WRITER = """
import sys
import lucytop.plane.store as store, lucytop.storage.log as lucy_log
log, db = lucy_log.Log(), store.open_db()
import lucytop.storage.relay as relay
for i in range(100000):
    n = log.append("say", "owner", {"n": i}) if sys.argv[1] == "append" else store.publish(db, "stream.owner", "owner", {"n": i})
    print(n, i, flush=True)
    if sys.argv[1] == "publish" and i % 3 == 0:
        relay.step(db, log)
"""


def writer(how):
    env = {**os.environ, "PYTHONPATH": str(lucy_config.ROOT/"src")}
    return subprocess.Popen([sys.executable, "-c", WRITER, how], stdout=subprocess.PIPE, text=True, env=env)


@pytest.mark.slow
@pytest.mark.parametrize("how", ["append", "publish"])
def test_kill_9_loses_nothing_acknowledged(log, settings, how):
    """The process dies at a random point, four times; every id it was given is on the log, once, with its own message."""
    import lucytop.plane.store as lucy_store
    import lucytop.storage.relay as lucy_relay
    told = []
    for _ in range(4):
        p = writer(how)
        until = random.randint(20, 60)
        mine = [p.stdout.readline() for _ in range(until)]
        os.kill(p.pid, signal.SIGKILL)
        mine += p.stdout.read().splitlines(True)
        p.wait()
        told += [tuple(map(int, line.split())) for line in mine if line.endswith("\n")]
    if how == "publish":
        with contextlib.closing(lucy_store.open_db()) as db:
            lucy_relay.drain(db)
        kept = {int(m["outbox"].split(":")[1]): m["body"]["n"] for m in log.read(limit=10**6)}
    else:
        kept = {m["id"]: m["body"]["n"] for m in log.read(limit=10**6)}
    assert told and {i: kept.get(i) for i, _ in told} == dict(told)
    assert len(kept) == len(log.read(limit=10**6))
    for path in log.segments():
        with contextlib.closing(sqlite3.connect(path)) as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_a_power_cut_loses_nothing_acknowledged(tmp_path, monkeypatch):
    """What a power cut leaves is what was synced: a copy of the store's files taken at each sync must hold everything
    acknowledged by then (test_db.py checks that the log's own commits sync)."""
    import lucytop.plane.store as lucy_store
    kept, real = tmp_path/"kept", lucy_db.sync_file
    kept.mkdir()

    def sync(path):
        real(path)
        if str(path).endswith("state.sqlite3-wal"):
            for p in lucy_store.path().parent.glob("state.sqlite3*"):
                if not p.name.endswith("-shm"):
                    shutil.copyfile(p, kept/p.name)
    monkeypatch.setattr(lucy_db, "sync_file", sync)
    with lucy_store.connect() as db:
        for i in range(20):
            id = lucy_store.publish(db, "action.approved", "owner", {"n": i})
            lucy_store.publish(db, "state.changed.power", "collector", {"n": i})      # live: may be lost, costs no sync
            with contextlib.closing(sqlite3.connect(kept/"state.sqlite3")) as cut:
                assert cut.execute("SELECT MAX(id) FROM events").fetchone()[0] == id
                assert cut.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.slow
@pytest.mark.serial
def test_fifty_a_second(log, capsys):
    """60 §3.10's target. The rate must hold; the latency is this disk's, so it is printed, not asserted."""
    took, start = [], time.perf_counter()
    for i in range(250):
        time.sleep(max(0, start+i/50-time.perf_counter()))
        t = time.perf_counter()
        say(log, f"message {i}")
        took.append((time.perf_counter()-t)*1000)
    elapsed = time.perf_counter()-start
    took.sort()
    with capsys.disabled():
        print(f"\nlog append at 50/s: p50 {took[125]:.1f} ms, p99 {took[247]:.1f} ms, max {took[-1]:.1f} ms")
    assert log.last() == 250 and elapsed < 6
