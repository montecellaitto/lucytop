import json
import time

import pytest

import lucytop.cli as lucytop
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store


def one(sql, *args):
    with lucy_store.connect() as db:
        return db.execute(sql, args).fetchone()


def col(sql, *args):
    with lucy_store.connect() as db:
        return [r[0] for r in db.execute(sql, args)]


def test_unknown_source_or_kind_raises():
    with pytest.raises(ValueError):
        lucy_journal.record("nobody", "action", "x")
    with pytest.raises(ValueError):
        lucy_journal.record("lazy", "shout", "x")
    assert "setting" in lucy_journal.KINDS and "control" in lucy_journal.SOURCES


def test_record_masks_caps_and_groups(settings):
    settings(journal__entry_chars=40)
    lucy_journal.record("lazy", "request", "token=ghp_" + "a"*36 + " " + "x"*80, key="r1", refs={"cmd": "token=ghp_" + "b"*36})
    assert lucy_journal.flush(2) == 0
    row = one("SELECT text, episode, refs FROM journal")
    assert "ghp_" not in row["text"] and len(row["text"]) <= 40 and row["text"].endswith("…")
    assert row["episode"].startswith("lazy|r1|") and "ghp_" not in row["refs"]
    ev = one("SELECT topic, payload FROM events WHERE topic='journal.lazy'")
    assert json.loads(ev["payload"]) == {"id": 1, "kind": "request", "episode": row["episode"]}


def test_key_episode_ends_and_publishes():
    lucy_journal.record("lazy", "request", "a", key="r1")
    lucy_journal.record("lazy", "reply", "b", key="r1", end=True)
    lucy_journal.record("lazy", "request", "c", key="r1")
    lucy_journal.flush(2)
    assert len(set(col("SELECT episode FROM journal"))) == 2
    assert col("SELECT topic FROM events WHERE topic='episode.ended'") == ["episode.ended"]
    payload = json.loads(one("SELECT payload FROM events WHERE topic='episode.ended'")["payload"])
    assert payload["source"] == "lazy" and payload["entries"] == 2 and payload["id"].startswith("lazy|r1|")


def test_gap_groups_unkeyed_and_sweep_ends(settings):
    settings(journal__episode_gap_seconds=60)
    for at in (0, 30, 200):
        lucy_journal.record("dashboard", "action", f"x{at}", at=1000+at)
    lucy_journal.flush(2)
    assert len(set(col("SELECT episode FROM journal"))) == 2
    with lucy_store.connect() as db:
        assert lucy_journal.sweep(db, 1000+400) == 2
        assert lucy_journal.sweep(db, 1000+400) == 0
    assert one("SELECT COUNT(*) AS n FROM episodes WHERE ended IS NULL")["n"] == 0
    assert len(col("SELECT id FROM events WHERE topic='episode.ended'")) == 2


def test_switches_off_drop(settings):
    settings(**{"journal.sources.lazy": False})
    lucy_journal.record("lazy", "request", "dropped")
    lucy_journal.record("dashboard", "action", "kept")
    settings(journal__enabled=False)
    lucy_journal.record("dashboard", "action", "off")
    lucy_journal.flush(2)
    with lucy_store.connect() as db:
        assert lucy_journal.record_now(db, "dashboard", "action", "off too") is None
        with db:
            assert lucy_journal.record_now(db, "control", "setting", "edit history") is not None
    assert col("SELECT text FROM journal ORDER BY id") == ["kept", "edit history"]


def test_dedupe_within_window():
    lucy_journal.record("dashboard", "action", "selected docker")
    lucy_journal.record("dashboard", "action", "selected docker")
    lucy_journal.record("dashboard", "command", "selected docker")
    lucy_journal.flush(2)
    assert col("SELECT kind FROM journal ORDER BY id") == ["action", "command"]
    with lucy_store.connect() as db:  # record_now always writes (the edit history)
        with db:
            lucy_journal.record_now(db, "control", "setting", "settings undone")
            lucy_journal.record_now(db, "control", "setting", "settings undone")
    assert len(col("SELECT id FROM journal WHERE source='control'")) == 2


def test_record_never_blocks_on_locked_store(settings):
    settings(journal__queue_max=3, collector__busy_timeout_ms=100)
    lucy_store.open_db().close()
    hold = lucy_store.open_db()
    hold.execute("BEGIN EXCLUSIVE")
    t = time.perf_counter()
    [lucy_journal.record("dashboard", "action", f"a{i}") for i in range(5)]
    assert time.perf_counter() - t < 0.05
    hold.rollback()
    hold.close()
    assert lucy_journal.flush(5) == 0
    texts = col("SELECT text FROM journal")
    assert "journal: 2 entries dropped" in texts and len(texts) == 4


def test_later_runs_on_the_queue():
    lucy_journal.later(lambda db: db.execute("INSERT INTO llm_calls(at,role,outcome) VALUES(1,'task','ok')"))
    lucy_journal.flush(2)
    assert col("SELECT outcome FROM llm_calls") == ["ok"]


def test_prune_journal_and_usage(settings):
    settings(journal__days=1, llm__usage_days=1)
    now = time.time()
    with lucy_store.connect() as db:
        with db:
            for age in (2*86400, 60):
                db.execute("INSERT INTO journal(at,host,source,kind,episode,text) VALUES(?,'h','lazy','request','e','t')", (now-age,))
                db.execute("INSERT INTO llm_calls(at,role,outcome) VALUES(?,'task','ok')", (now-age,))
            db.execute("INSERT INTO episodes VALUES('old',?,?,'h','lazy',NULL)", (now-3*86400, now-2*86400))
            db.execute("INSERT INTO episodes VALUES('open',?,NULL,'h','lazy',NULL)", (now-3*86400,))
            db.execute("INSERT INTO episodes VALUES('new',?,?,'h','lazy',NULL)", (now-90, now-60))
        got = lucy_store.prune(db, now)
    assert (got["journal"], got["episodes"], got["llm_calls"]) == (1, 1, 1)
    assert sorted(col("SELECT id FROM episodes")) == ["new", "open"]
    assert len(col("SELECT id FROM journal")) == 1 and len(col("SELECT id FROM llm_calls")) == 1


def test_prune_skips_usage_without_its_key(settings, monkeypatch):
    import lucytop.core.config as lucy_config
    real = lucy_config.get

    def get(k, *a):
        if k == "llm.usage_days":
            raise KeyError(k)
        return real(k, *a)
    monkeypatch.setattr(lucy_config, "get", get)
    with lucy_store.connect() as db:
        with db:
            db.execute("INSERT INTO llm_calls(at,role,outcome) VALUES(1,'task','ok')")
        assert lucy_store.prune(db, time.time())["llm_calls"] == 0


def test_evict_journal_tier(settings):
    now = time.time()
    with lucy_store.connect() as db:
        with db:
            db.executemany("INSERT INTO journal(at,host,source,kind,episode,text) VALUES(?,'h','lazy','output','e',?)",
                           [(now-i, "x"*2000) for i in range(200)])
        settings(store__max_mb=0.01, store__target_pct=50, store__evict_batch=20, store__evict_order=["journal"])
        got = lucy_store.prune(db, now)
    assert list(got["evicted"]) == ["journal"] and got["journal"] == 200


def test_evict_episodes_never_open(settings):
    now = time.time()
    with lucy_store.connect() as db:
        with db:
            db.executemany("INSERT INTO episodes VALUES(?,?,?,'h','lazy',?)",
                           [(f"e{i}", now-i, None if i % 2 else now-i, "s"*2000) for i in range(200)])
        settings(store__max_mb=0.01, store__target_pct=50, store__evict_batch=20, store__evict_order=["episodes"])
        got = lucy_store.prune(db, now)
    assert list(got["evicted"]) == ["episodes"] and got["episodes"] == 100
    assert one("SELECT COUNT(*) AS n FROM episodes WHERE ended IS NULL")["n"] == 100


def test_timeline_filters_and_format():
    lucy_journal.record("lazy", "request", "is docker running", key="r1", at=time.time()-5)
    lucy_journal.record("lazy", "reply", "yes\nit is", key="r1", end=True, at=time.time()-4)
    lucy_journal.record("dashboard", "action", "selected docker", at=time.time()-3)
    lucy_journal.flush(2)
    items = lucy_journal.timeline(time.time()-60)
    assert [i["kind"] for i in items] == ["request", "reply", "action"]
    assert [i["kind"] for i in lucy_journal.timeline(time.time()-60, source="dashboard")] == ["action"]
    assert len(lucy_journal.timeline(time.time()-60, episode=items[0]["episode"])) == 2
    assert [i["kind"] for i in lucy_journal.timeline(time.time()-60, limit=1)] == ["action"]
    lines = lucy_journal.format_timeline(items, time.time())
    assert lines[0] == f"── episode {items[0]['episode']} ──"
    assert lines[1].endswith("  lazy         request   is docker running") and lines[2].endswith("reply     yes it is")
    assert lines[3] == "" and lines[4].startswith("── episode dashboard||")


def test_cli_journal_prints_timeline(capsys):
    assert lucytop.main(["--journal", "--since", "1h"]) == 1   # no store yet
    lucy_journal.record("lazy", "request", "is docker running", key="r9")
    lucy_journal.flush(2)
    assert lucytop.main(["--journal", "--since", "1h", "--source", "lazy"]) == 0
    out = capsys.readouterr().out
    assert "── episode lazy|r9|" in out and "is docker running" in out


def test_bad_writes_dropped_and_writer_keeps_going(capsys):
    lucy_journal.record("dashboard", "action", "before")
    lucy_journal.later(lambda db: db.execute("INSERT INTO nope VALUES(1)"))          # missing table
    lucy_journal.later(lambda db: db.execute("INSERT INTO llm_calls VALUES(,"))      # malformed SQL
    lucy_journal.record("dashboard", "action", "after")
    assert lucy_journal.flush(5) == 0
    lucy_journal.record("lazy", "request", "later still")
    assert lucy_journal.flush(5) == 0
    texts = col("SELECT text FROM journal ORDER BY id")
    assert texts[:2] == ["before", "after"] and "journal: 2 entries dropped" in texts and texts[-1] == "later still"
    err = capsys.readouterr().err
    assert "no such table" in err and err.count("no such table") == 1


def test_evict_llm_calls_tier(settings):
    now = time.time()
    with lucy_store.connect() as db:
        with db:
            db.executemany("INSERT INTO llm_calls(at,role,provider,model,outcome,task) VALUES(?,'task','claude',?,'ok',NULL)",
                           [(now-i, "m"*2000) for i in range(200)])
        settings(store__max_mb=0.01, store__target_pct=50, store__evict_batch=20, store__evict_order=["llm_calls"])
        got = lucy_store.prune(db, now)
    assert list(got["evicted"]) == ["llm_calls"] and got["llm_calls"] == 200
