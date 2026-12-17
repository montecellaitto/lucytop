"""The owner's forget leaves no word in the log or the backups (57 §5, 60 §3.7)."""
import contextlib
import json
import shutil
import sqlite3

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.erase as lucy_erase
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.storage.backup as lucy_backup
import lucytop.storage.db as lucy_db
import lucytop.storage.log as lucy_log
import lucytop.storage.relay as relay

SECRET = "zanzibar marmalade “café” protocol"
WORDS = (SECRET.encode(), b"zanzibar", b"marmalade", json.dumps(SECRET)[1:-1].encode())


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    real, mine = lucy_config.get, {"backup.min_free_gb": 0}
    monkeypatch.setattr(lucy_config, "get", lambda key, *a: mine[key] if key in mine else real(key, *a))
    return lambda **kw: mine.update(kw)


def holding(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and any(w in p.read_bytes().lower() for w in WORDS))


def fill(log, n=30, every=7):
    """Lines, acts they led to and an idea formed from each secret one."""
    for i in range(n):
        text = SECRET if i % every == 0 else f"ordinary line {i}"
        a = log.append("say", "owner", {"text": text, "pad": "x"*600})
        b = log.append("exec.out", "lucy", {"did": text}, cause=a, refs=["disk:data"])
        log.append("idea.form", "lucy", {"text": f"thought of {i}"}, cause=b, refs=["disk:data"])
        log.append("response", "lucy", {"text": f"answer {i}"}, cause=b)


def test_no_word_is_left_and_acts_keep_their_place(settings):
    settings(**{"bus.roll_mb": 0.08})
    log = lucy_log.Log()
    fill(log)
    log.settle()
    assert len(log.segments()) > 2 and holding(log.folder)
    before, rows = log.generation(), log.read(limit=1000)
    with log._open(log.segments()[0]) as reader:                          # a reader from before
        assert reader.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    gone = log.forget([SECRET], target="memory:m:1")
    assert holding(log.folder) == [] and log.generation() == before+1
    left = {m["id"]: m for m in log.read(limit=1000)}
    for m in rows:
        secret = SECRET in json.dumps(m["body"], ensure_ascii=False)
        formed = m["kind"] == "idea.form" and m["cause"] in gone
        if not secret and not formed:
            assert left[m["id"]] == m
        elif m["kind"] == "exec.out":                                     # the act: when, who and why stay
            kept = left[m["id"]]
            assert kept["body"]["forgotten"] == "memory:m:1" and (kept["at"], kept["src"], kept["cause"]) == (m["at"], m["src"], m["cause"])
        else:
            assert m["id"] not in left
    answer = next(m for m in rows if m["body"].get("text") == "answer 0")
    assert [m["kind"] for m in log.causes(answer["id"])] == ["response", "exec.out", "forgotten"]
    assert log.query(text="zanzibar") == [] and log.query(text="ordinary line 1", kind="say", limit=1)
    assert log.append("say", "owner", {"text": "next"}) == rows[-1]["id"]+1
    with log.index() as db:
        assert dict(db.execute("SELECT name, sha256 FROM segments")) == {p.name: lucy_backup.sha256(p) for p in log.segments()[:-1]}


def test_the_newest_message_forgotten_never_gives_its_id_again():
    log = lucy_log.Log()
    log.append("say", "owner", {"text": "a"})
    log.append("say", "owner", {"text": SECRET})
    log.forget([SECRET])
    assert log.append("say", "owner", {"text": "b"}) == 3


def test_a_file_in_use_is_finished_later():
    log = lucy_log.Log(wait=.05)
    fill(log, 3)
    with contextlib.closing(sqlite3.connect(log.segments()[0])) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM events").fetchone()
        with pytest.raises(sqlite3.OperationalError):
            log.forget([SECRET])
    log.forget([SECRET])
    assert holding(log.folder) == []


def test_a_forget_that_died_leaves_no_copy(settings):
    settings(**{"bus.roll_mb": 0.05})
    log = lucy_log.Log()
    fill(log)
    log.settle()
    left = log.folder/f".{log.segments()[0].name}.forget"
    shutil.copyfile(log.segments()[0], left)
    log.forget([SECRET])
    assert not left.exists() and holding(log.folder) == []


@pytest.mark.real_tools("git")
def test_the_owners_forget_reaches_the_log_and_every_backup(settings):
    import time
    settings(**{"bus.roll_mb": 0.05})
    data = lucy_config.data_dir()
    with lucy_store.connect() as db:
        mid = lucy_memory.remember(SECRET, db=db)
        for i in range(60):
            lucy_store.publish(db, "stream.owner", "owner", {"text": SECRET if i % 9 == 0 else f"line {i}", "pad": "y"*900})
            relay.drain(db)
        lucy_store.publish(db, "action.approved", "owner", {"title": SECRET})
        with db:
            lucy_journal.record_now(db, "lazy", "request", SECRET)
        relay.drain(db)
    with contextlib.closing(lucy_library.connect()) as kdb:
        lucy_library.upsert_doc(kdb, {"id": "line:3", "kind": "line", "source": "experience", "ref": "x", "title": "x", "hard": 0,
                                      "at": 1.0}, [f"You: {SECRET}", "another chunk"], None)
    lucy_stacks.write("concepts/plan", f"# Plan\n\n{SECRET}\n\nkept words\n", {"title": "Plan"}, author="owner", why="x", door="cli")
    now = time.time()
    lucy_backup.take(now-86400)
    lucy_backup.take(now)
    root = lucy_backup.folder()
    assert len(lucy_backup.snapshots()) == 2 and list((root/"bus").glob("*.sqlite3")) and holding(root)
    got = lucy_erase.erase([mid], by="cli", texts=[SECRET])
    lucy_erase.erase(["stack:concepts/plan"], by="cli", passages=[SECRET])
    assert got["done"]["owed"] == 1 and any("not yet carried out" in p for p in lucy_backup.problems())
    assert holding(data/"bus") == []                                       # the log at once
    assert lucy_backup.settle_owed() == 0                                  # the backups by the collector's child
    lucy_db.close_all()
    assert holding(root) == []
    assert holding(data) == []                                             # nor anywhere else
    assert lucy_backup.drill()["ok"]
    for snap in lucy_backup.snapshots():
        bad = lucy_backup.restore(data.parent/f"back-{snap.name}", snap.name)
        assert "kept words" in (bad/"stacks"/"concepts"/"plan.md").read_text()
    with lucy_store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'erase.%'").fetchone()[0] == 0


def test_a_backup_disk_that_is_away_stays_owed(settings, tmp_path):
    away = tmp_path/"disk"
    away.mkdir()
    settings(**{"backup.folder": str(away/"backups")})
    with lucy_store.connect() as db:
        lucy_store.publish(db, "stream.owner", "owner", {"text": SECRET})
        relay.drain(db)
    lucy_backup.take()
    away.rename(tmp_path/"gone")
    lucy_erase.erase([], by="cli", texts=[SECRET])
    assert lucy_backup.settle_owed() == 1 and any("isn't there" in p for p in lucy_backup.problems())
    (tmp_path/"gone").rename(away)
    assert holding(away) and lucy_backup.settle_owed() == 0 and holding(away) == []


def test_a_damaged_backup_file_is_deleted_not_left_with_the_words():
    with lucy_store.connect() as db:
        lucy_store.publish(db, "stream.owner", "owner", {"text": SECRET})
    snap = lucy_backup.take()
    raw = bytearray((snap/"state.sqlite3").read_bytes())
    raw[:4096] = b"\0"*4096
    (snap/"state.sqlite3").write_bytes(raw)
    lucy_erase.erase([], by="cli", texts=[SECRET])
    assert lucy_backup.settle_owed() == 0 and holding(lucy_backup.folder()) == []
