import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

import pytest

import lucytop.jobs.apps as lucy_apps
import lucytop.jobs.metrics as lucy_metrics
import lucytop.plane.store as store


TABLES = """meta hosts latest history changes metrics demand heartbeat cursors journal episodes memories
memory_links memory_asks versions tasks llm_calls documents events""".split()


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.dict(os.environ, HOME=self.tmp.name)
        p.start()
        self.addCleanup(p.stop)

    def test_connect_creates_schema_private(self):
        with store.connect() as db:
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master")}
            for t in TABLES:
                self.assertIn(t, names)
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], str(store.SCHEMA_VERSION))
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        self.assertEqual(store.path().stat().st_mode & 0o777, 0o600)

    def test_connect_keeps_its_file_when_home_changes(self):
        """A connection still open when HOME changes (a pool thread past a test's teardown) must not create a file
        under the new HOME: connect() fixes its path once."""
        file = store.path()
        with tempfile.TemporaryDirectory() as other:
            with store.connect():
                os.environ["HOME"] = other
            self.assertEqual(os.listdir(other), [])
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)

    def test_write_read_roundtrip_with_extra(self):
        w = lucy_metrics.WorkloadRows()
        w.append(("A", 1.0))
        w.usage = {"12": ("me", 1.5, 2.0)}
        inv = lucy_apps.Inventory([("X", "y")])
        inv.apps = [{"name": "X"}]
        inv.partial = False
        inv.procs = {}
        with store.connect() as db:
            store.write(db, "h", "workloads", w, 5)
            store.write(db, "h", "apps", inv, 5)
            got = store.read(db, "h", ["workloads", "apps", "none"])
        self.assertNotIn("none", got)
        r = got["workloads"].rows
        self.assertIsInstance(r, lucy_metrics.WorkloadRows)
        self.assertEqual(list(r.usage["12"]), ["me", 1.5, 2.0])
        self.assertEqual(got["workloads"].source, "collector")
        a = got["apps"].rows
        self.assertIsInstance(a, lucy_apps.Inventory)
        self.assertEqual((a.apps, a.partial, a.procs), ([{"name": "X"}], False, {}))
        self.assertAlmostEqual(got["apps"].expires_at - got["apps"].collected_at, 5, delta=.01)

    def test_exit_rows_roundtrip(self):
        e = store.ExitRows([("a", "b")])
        e.exit_seen = {"k": 3}
        with store.connect() as db:
            store.write(db, "h", "exit_log", e, 300, error="boom", source="reader")
            got = store.read(db, "h", ["exit_log"])["exit_log"]
        self.assertIsInstance(got.rows, store.ExitRows)
        self.assertEqual(got.rows.exit_seen, {"k": 3})
        self.assertEqual((got.error, got.source), ("boom", "reader"))

    def test_write_masks_secrets_keeps_ids(self):
        ident = "ab12" * 16
        with store.connect() as db:
            store.write(db, "h", "j", [("Command", "psql postgres://u:pw@h/db"), ("ID", ident), ("N", 1.5)], 5)
            raw = db.execute("SELECT rows FROM latest").fetchone()[0]
            got = store.read(db, "h", ["j"])["j"].rows
        self.assertIn("[redacted]@", raw)
        self.assertNotIn(":pw@", raw)
        self.assertIn(ident, raw)
        self.assertEqual(got[2][1], 1.5)

    def test_repeated_strings_are_masked_once(self):
        rows = [("Command", "psql postgres://u:pw@h/db"), ("Program 1", "/usr/bin/x"), ("Program 2", "/usr/bin/x")]
        with patch.object(store.lucy_secrets, "clean", wraps=store.lucy_secrets.clean) as clean, store.connect() as db:
            store._clean.cache_clear()
            store.write(db, "h", "j", rows, 5)
            store.write(db, "h", "j", rows, 5)
            raw = db.execute("SELECT rows FROM latest").fetchone()[0]
        self.assertIn("[redacted]@", raw)
        self.assertEqual(clean.call_count, 5)

    def test_read_since_skips_unchanged_without_decoding(self):
        with store.connect() as db:
            store.write(db, "h", "a", [("A", "1")], 5)
            store.write(db, "h", "b", [("B", "1")], 5)
            first = store.read(db, "h", ["a", "b"])
            since = {n: r.collected_at for n, r in first.items()}
            time.sleep(.01)
            store.write(db, "h", "b", [("B", "2")], 5)
            with patch.object(store, "decode", wraps=store.decode) as decode:
                got = store.read(db, "h", ["a", "b"], since)
        self.assertEqual(list(got), ["b"])
        self.assertEqual(got["b"].rows, [["B", "2"]])
        self.assertEqual(decode.call_count, 1)

    def test_demand_ttl_and_refresh(self):
        t0 = 1000.0
        with store.connect() as db:
            with patch("time.time", return_value=t0):
                store.want(db, "r", "h", ["cpu"], 10)
            self.assertIn("cpu", store.wanted(db, "h", t0 + 5))
            self.assertEqual(store.wanted(db, "h", t0 + 11), set())
            store.want_now(db, "h")
            self.assertTrue(store.beat_and_refresh(db, "h", 0, "all", beat=False))
            self.assertFalse(store.beat_and_refresh(db, "h", 0, "all", beat=False))

    def test_alive_by_scope(self):
        t0 = time.time()
        with store.connect() as db:
            with patch("time.time", return_value=t0):
                store.beat(db, "h", 1, "service")
            with patch("time.time", return_value=t0 + 4):
                self.assertTrue(store.alive(db, "h", 5, "service"))
                self.assertTrue(store.alive(db, "h", 5))
                self.assertFalse(store.alive(db, "h", 5, "other"))
            with patch("time.time", return_value=t0 + 6):
                self.assertFalse(store.alive(db, "h", 5, "service"))
                self.assertFalse(store.alive(db, "h", 5))

    def test_publish_masks_and_caps(self):
        with store.connect() as db:
            i = store.publish(db, "t", "s", {"msg": "token=abc123secret"})
            j = store.publish(db, "logs.batch", "s", {"big": "x" * 10000})   # live: cut; a durable one is kept whole
            whole = store.publish(db, "t", "s", {"big": "x" * 10000})
            with self.assertRaises(ValueError):
                store.publish(db, "t", "s", {"big": "x" * 100000})
            self.assertEqual(db.execute("SELECT json_extract(payload, '$.big') FROM events WHERE id=?", (whole,)).fetchone()[0], "x" * 10000)
            a = db.execute("SELECT payload FROM events WHERE id=?", (i,)).fetchone()[0]
            b = db.execute("SELECT payload FROM events WHERE id=?", (j,)).fetchone()[0]
        self.assertNotIn("abc123secret", a)
        self.assertLessEqual(len(b.encode()), 4096)

    def test_connect_recovers_corrupt_file(self):
        store.path().parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        store.path().write_bytes(b"garbage" * 50)
        with store.connect() as db:
            db.execute("SELECT count(*) FROM latest")
        self.assertTrue(list(store.path().parent.glob("state.sqlite3.corrupt-*")))

    def test_write_commits_immediately(self):
        import sqlite3
        with store.connect() as db:
            store.write(db, "h", "j", [("A", 1.0)], 5)
            other = sqlite3.connect(store.path())
            try:
                self.assertEqual(other.execute("SELECT count(*) FROM latest").fetchone()[0], 1)
            finally:
                other.close()

    def test_every_connection_wal_and_busy_timeout(self):
        import lucytop.core.config as lucy_config
        with store.connect():
            pass
        with store.connect() as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(db.execute("PRAGMA busy_timeout").fetchone()[0], lucy_config.get("collector.busy_timeout_ms"))

    def test_locked_db_not_renamed(self):
        import sqlite3
        import lucytop.core.config as lucy_config
        store.path().parent.mkdir(mode=0o700, parents=True)  # a store not yet initialised, so opening must write
        real = lucy_config.get
        holder = sqlite3.connect(store.path(), isolation_level=None)
        holder.execute("BEGIN EXCLUSIVE")
        try:
            with patch.object(lucy_config, "get", lambda k: 100 if k == "collector.busy_timeout_ms" else real(k)):
                with self.assertRaises(sqlite3.OperationalError):
                    with store.connect():
                        pass
        finally:
            holder.close()
        self.assertFalse(list(store.path().parent.glob("state.sqlite3.corrupt-*")))
        self.assertTrue(store.path().exists())


if __name__ == "__main__":
    unittest.main()


class OpenIsReadOnlyTests(unittest.TestCase):
    def test_second_connect_does_not_write(self):
        import os
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp):
            with store.connect():
                pass
            db = store.open_db()   # connect() may hand back the first connection, which made the tables
            self.addCleanup(db.close)
            self.assertEqual(db.total_changes, 0)


class HistoryTests(unittest.TestCase):
    """state jobs keep history and row-level changes; metric jobs only feed rollups; retention prunes all three."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.dict(os.environ, HOME=self.tmp.name)
        p.start()
        self.addCleanup(p.stop)
        self.db = store.open_db()
        self.addCleanup(self.db.close)

    def settings(self, **values):
        """Override history.* keys for one test."""
        import lucytop.core.config as lucy_config
        real = lucy_config.get
        p = patch.object(lucy_config, "get", lambda k, *a: values[k[8:]] if k.startswith("history.") and k[8:] in values else real(k, *a))
        p.start()
        self.addCleanup(p.stop)

    def test_records_round_trip_masked(self):
        rows = store.Records([("proc", "curl")], [["1", "curl --header token=abc123secret"], ["2", "ok"]])
        store.write(self.db, "h", "explorer", rows, 15, kind="state")
        got = store.read(self.db, "h", ["explorer"])["explorer"].rows
        self.assertIsInstance(got, store.Records)
        self.assertEqual(list(got), [["proc", "curl"]])
        self.assertNotIn("abc123secret", json.dumps(got.records))
        self.assertEqual(got.records[1], ["2", "ok"])
        dict_rows = store.Records([("a", "1")], {"k": "v"})
        store.write(self.db, "h", "other", dict_rows, 15)
        self.assertEqual(store.read(self.db, "h", ["other"])["other"].rows.records, {"k": "v"})

    def test_records_history_row_holds_no_records(self):
        # latest keeps .records (remote IPs, SSIDs, peers); history keeps only the display rows.
        store.write(self.db, "h", "explorer", store.Records([("a", "1")], [["10.0.0.5", "peer"]]), 15, kind="state")
        rows, extra = self.db.execute("SELECT rows, extra FROM history WHERE job='explorer'").fetchone()
        self.assertNotIn("10.0.0.5", rows+(extra or ""))
        back = store.decode(rows, extra)
        self.assertEqual(list(back), [["a", "1"]])
        self.assertEqual(getattr(back, "records", []), [])
        self.assertEqual(store.read(self.db, "h", ["explorer"])["explorer"].rows.records, [["10.0.0.5", "peer"]])
        # Other classes keep their attributes in history as before.
        ex = store.ExitRows([("job", "exit 1")])
        ex.exit_seen = {("job", 1): 5.0}
        store.write(self.db, "h", "exit_log", ex, 15, kind="state")
        rows, extra = self.db.execute("SELECT rows, extra FROM history WHERE job='exit_log'").fetchone()
        self.assertIn("exit_seen", extra)

    def test_plain_reading_decodes_without_records(self):
        store.write(self.db, "h", "network", [("a", "1")], 15, kind="state")
        got = store.read(self.db, "h", ["network"])["network"].rows
        self.assertEqual(got, [["a", "1"]])
        self.assertFalse(hasattr(got, "records"))

    def test_records_only_difference_writes_no_changes(self):
        db = self.db
        self.assertEqual(store.write(db, "h", "explorer", store.Records([("a", "1")], [["x"]]), 15, kind="state"), 0)  # baseline
        self.assertEqual(store.write(db, "h", "explorer", store.Records([("a", "1")], [["y"]]), 15, kind="state"), 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM changes").fetchone()[0], 0)
        self.assertEqual(store.read(db, "h", ["explorer"])["explorer"].rows.records, [["y"]])  # latest still has the new records

    def test_first_reading_of_a_job_is_a_silent_baseline(self):
        db = self.db
        self.assertEqual(store.write(db, "h", "network", [("a", "1"), ("b", "2")], 15, kind="state"), 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM changes").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 1)
        self.assertEqual(json.loads(db.execute("SELECT extra FROM history").fetchone()[0])["keys"], store.KEY_SCHEME)
        payload = db.execute("SELECT payload FROM events WHERE topic='state.changed.network'").fetchone()[0]
        self.assertEqual(json.loads(payload), {"count": 0, "baseline": True})
        self.assertEqual(store.write(db, "h", "network", [("a", "1"), ("b", "3")], 15, kind="state"), 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM changes").fetchone()[0], 1)

    def test_state_write_records_history_once(self):
        db, rows = self.db, [("Port 5432", "postgres"), ("Port 8080", "python")]
        self.assertEqual(store.write(db, "h", "network", rows, 15, kind="state"), 0)  # first reading: silent baseline
        self.assertEqual(store.write(db, "h", "network", rows, 15, kind="state"), 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 1)
        topics = [r[0] for r in db.execute("SELECT topic FROM events")]
        self.assertEqual(topics, ["state.changed.network"])

    def test_changes_diff_add_remove_change(self):
        db = self.db
        store.write(db, "h", "j", [("a", "1"), ("b", "2")], 15, kind="state")
        first = db.execute("SELECT COALESCE(MAX(rowid), 0) FROM changes").fetchone()[0]
        self.assertEqual(store.write(db, "h", "j", [("a", "9"), ("c", "3")], 15, kind="state"), 3)
        got = {(r["kind"], r["label"], r["before"], r["after"]) for r in db.execute("SELECT * FROM changes WHERE rowid>?", (first,))}
        self.assertEqual(got, {("changed", "a", "1", "9"), ("removed", "b", "2", None), ("added", "c", None, "3")})
        payload = db.execute("SELECT payload FROM events ORDER BY id DESC LIMIT 1").fetchone()[0]
        self.assertEqual(json.loads(payload), {"count": 3})

    def test_row_key_repeats_and_wide_rows(self):
        self.assertEqual(store.row_keys([("x", "1"), ("x", "2")]), ["x", "x#2"])
        self.assertEqual(store.row_key(("Wi-Fi", "en0", "On", "detail")), "Wi-Fi · en0")
        self.assertEqual(store.row_key(("solo",)), "solo")

    def test_error_reading_records_no_changes(self):
        db = self.db
        store.write(db, "h", "j", [("a", "1")], 15, kind="state")
        self.assertEqual(store.write(db, "h", "j", [("j", "boom")], 15, error="boom", kind="state"), 0)
        self.assertEqual(store.write(db, "h", "j", [("j", "No visible entries")], 15, kind="state"), 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM changes WHERE kind='removed'").fetchone()[0], 0)
        self.assertEqual(store.read(db, "h", ["j"])["j"].rows, [["j", "No visible entries"]])  # latest still updated

    def test_reordered_reading_keeps_history_and_publishes_zero(self):
        db = self.db
        store.write(db, "h", "j", [("a", "1"), ("b", "2")], 15, kind="state")
        self.assertEqual(store.write(db, "h", "j", [("b", "2"), ("a", "1")], 15, kind="state"), 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 2)
        payloads = [json.loads(r[0]) for r in db.execute("SELECT payload FROM events WHERE topic='state.changed.j' ORDER BY id")]
        self.assertEqual(payloads, [{"count": 0, "baseline": True}, {"count": 0}])

    def test_changes_capped_per_write(self):
        self.settings(max_changes_per_write=3)
        db = self.db
        store.write(db, "h", "j", [], 15, kind="state")
        self.assertEqual(store.write(db, "h", "j", [(f"r{i}", "v") for i in range(10)], 15, kind="state"), 4)
        rows = list(db.execute("SELECT label, after FROM changes ORDER BY rowid"))
        self.assertEqual(len(rows), 4)
        self.assertEqual(tuple(rows[-1]), ("…", "7 more"))

    def test_changes_are_masked(self):
        db = self.db
        store.write(db, "h", "j", [], 15, kind="state")
        store.write(db, "h", "j", [("Command", "psql postgres://u:hunter2pw@h/db")], 15, kind="state")
        text = json.dumps([list(r) for r in db.execute("SELECT * FROM changes")] + [list(r) for r in db.execute("SELECT rows FROM history")])
        self.assertNotIn("hunter2pw", text)

    def test_metric_write_keeps_no_history(self):
        db = self.db
        self.assertEqual(store.write(db, "h", "cpu", [("CPU", "12%")], 2, kind="metric"), 0)
        self.assertEqual(store.write(db, "h", "cpu", [("CPU", "12%")], 2), 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM changes").fetchone()[0], 0)

    def test_state_write_is_one_commit(self):
        import sqlite3
        store.write(self.db, "h", "j", [("a", "1")], 15, kind="state")
        self.assertFalse(self.db.in_transaction)
        other = sqlite3.connect(store.path())
        try:
            self.assertEqual([other.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("latest", "history", "changes", "events")],
                             [1, 1, 0, 1])
        finally:
            other.close()

    def test_rollup_flushes_closed_minutes(self):
        from lucytop.plane.collector import Rollup
        db, r = self.db, Rollup()
        r.add("cpu", [("CPU", "10%")], 60.0)
        r.add("cpu", [("CPU", "30%"), ("Load", "n/a")], 90.0)
        r.add("cpu", [("CPU", "50%")], 125.0)
        r.flush(db, "h", 130.0)
        self.assertEqual([tuple(x) for x in db.execute("SELECT label, minute, min, avg, max FROM metrics")], [("CPU", 1, 10.0, 20.0, 30.0)])
        r.flush(db, "h", 130.0)  # flushed minutes are forgotten
        self.assertEqual(db.execute("SELECT COUNT(*) FROM metrics").fetchone()[0], 1)
        r.flush(db, "h", 185.0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM metrics").fetchone()[0], 2)

    def test_prune_retention(self):
        self.settings(days=1, changes_days=1, metrics_minute_days=1, metrics_hourly_days=1, metrics_daily_days=1, events_keep=2)
        db, now = self.db, time.time()
        db.execute("INSERT INTO changes VALUES('h','j',?, 'added','a',NULL,'1')", (now-2*86400,))
        db.execute("INSERT INTO history VALUES('h','j',?, 'x','[]',NULL)", (now-3*86400,))
        db.execute("INSERT INTO history VALUES('h','j',?, 'y','[]',NULL)", (now-2*86400,))  # newest for (h, j): kept
        db.execute("INSERT INTO metrics VALUES('h','cpu','CPU',?,1,1,1)", (int((now-2*86400)//60),))
        db.execute("INSERT INTO metrics VALUES('h','cpu','CPU',?,1,1,1)", (int(now//60),))
        for i in range(5):
            db.execute("INSERT INTO events(at,topic,source,payload) VALUES(?,?,?,?)", (now, "t", "s", "{}"))
        db.commit()
        got = store.prune(db, now)
        self.assertEqual({k: got[k] for k in ("history", "changes", "metrics", "events")}, {"history": 1, "changes": 1, "metrics": 1, "events": 3})
        self.assertEqual(db.execute("SELECT hash FROM history").fetchall()[0][0], "y")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 2)

    # --- identity keys, volatile values, key-scheme migration (final review C1, I1, I3) ---

    def test_repeated_label_inserted_mid_list_is_one_change(self):
        db = self.db
        rows = [("Mount", f"/Volumes/v{i:02}") for i in range(0, 40, 2)]
        store.write(db, "h", "j", rows, 15, kind="state")
        first = db.execute("SELECT COALESCE(MAX(rowid), 0) FROM changes").fetchone()[0]
        grown = sorted(rows+[("Mount", "/Volumes/v05")], key=lambda r: r[1])
        self.assertEqual(store.write(db, "h", "j", grown, 15, kind="state"), 1)
        got = [tuple(r) for r in db.execute("SELECT kind, label, before, after FROM changes WHERE rowid>?", (first,))]
        self.assertEqual(got, [("added", "Mount · /Volumes/v05", None, "/Volumes/v05")])

    def test_one_service_going_inactive_is_one_change(self):
        """The review's reproduction: 100 launchd services, one goes inactive -> one change, not ~50."""
        import lucytop.jobs.metrics as lucy_metrics
        def listing(down=()):
            lines = [f"\t{'-' if i % 2 or i in down else 500+i}\t0\tcom.a.{i:03}" for i in range(100)]
            return "services = {\n"+"\n".join(lines)+"\n}\n"
        db = self.db
        with patch.object(lucy_metrics, "command", return_value=listing()):
            store.write(db, "h", "system_jobs", lucy_metrics.system_jobs(), 30, kind="state")
        first = db.execute("SELECT COALESCE(MAX(rowid), 0) FROM changes").fetchone()[0]
        with patch.object(lucy_metrics, "command", return_value=listing(down=(50,))):
            self.assertEqual(store.write(db, "h", "system_jobs", lucy_metrics.system_jobs(), 30, kind="state"), 1)
        got = [tuple(r) for r in db.execute("SELECT kind, label, before, after FROM changes WHERE rowid>?", (first,))]
        self.assertEqual(got, [("changed", "System · com.a.050", "PID 550", "inactive")])

    def test_volatile_labels_and_fields_are_not_changes(self):
        self.settings(volatile={"j": ["Files", "* | * free"]})
        db = self.db
        store.write(db, "h", "j", [("Files", "1,000"), ("Data", "10 used · 90 free · 100 total"), ("Name", "x")], 15, kind="state")
        first = db.execute("SELECT COALESCE(MAX(rowid), 0) FROM changes").fetchone()[0]
        # gauges move: no history row, no change, no event; latest still has the new values
        self.assertEqual(store.write(db, "h", "j", [("Files", "1,007"), ("Data", "10 used · 89 free · 100 total"), ("Name", "x")], 15, kind="state"), 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history WHERE job='j'").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM events WHERE topic='state.changed.j'").fetchone()[0], 1)
        self.assertEqual(dict(map(tuple, store.read(db, "h", ["j"])["j"].rows))["Files"], "1,007")
        # a stable field changes: one change, holding the stable fields only
        self.assertEqual(store.write(db, "h", "j", [("Files", "1,009"), ("Data", "12 used · 88 free · 200 total"), ("Name", "x")], 15, kind="state"), 1)
        got = [tuple(r) for r in db.execute("SELECT kind, label, before, after FROM changes WHERE rowid>?", (first,))]
        self.assertEqual(got, [("changed", "Data", "10 used · 100 total", "12 used · 200 total")])
        # a volatile row appearing or going is still a change
        self.assertEqual(store.write(db, "h", "j", [("Data", "12 used · 1 free · 200 total"), ("Name", "x")], 15, kind="state"), 1)

    def test_shipped_volatile_declarations(self):
        import lucytop.core.config as lucy_config
        volatile = lucy_config.get("history.volatile")
        self.assertTrue({"Files", "Available"} <= set(volatile["volumes"]))
        self.assertIn("storage", volatile)
        self.assertIn("System jobs", volatile["system_jobs"])

    def test_old_key_scheme_reading_is_a_fresh_baseline(self):
        """A store written before identity keys (ordinal #N keys, raw docker JSON) must not flood changes on upgrade."""
        db = self.db
        old = [["System jobs", "3"]]+[["System inactive", f"com.a.{i:03}"] for i in range(60)]
        db.execute("INSERT INTO history VALUES('h','system_jobs',?,'oldhash',?,NULL)", (time.time()-60, json.dumps(old)))
        db.execute("INSERT INTO history VALUES('h','docker',?,'oldhash',?,NULL)",
                   (time.time()-60, json.dumps([["Containers", "1"], ["Container", json.dumps({"name": "web", "stats": {"CPUPerc": "1%"}})]])))
        db.commit()
        new = [("System jobs", "3")]+[(f"System · com.a.{i:03}", "inactive") for i in range(60)]
        self.assertEqual(store.write(db, "h", "system_jobs", new, 30, kind="state"), 0)
        self.assertEqual(store.write(db, "h", "docker", store.Records([("Containers", "1"), ("Container · web", "running · nginx")], [{"name": "web"}]), 5, kind="state"), 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM changes").fetchone()[0], 0)
        # the baseline readings are kept; system_jobs is history.latest_only, so its old-scheme row goes
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 3)
        # from then on, changes are recorded as usual
        new[5] = ("System · com.a.004", "PID 9")
        self.assertEqual(store.write(db, "h", "system_jobs", new, 30, kind="state"), 1)
        # history rows (and the marker) still decode as plain rows
        self.assertEqual(store.decode(*db.execute("SELECT rows, extra FROM history WHERE job='system_jobs' ORDER BY rowid DESC").fetchone())[:1],
                         [["System jobs", "3"]])

    def test_docker_stats_only_difference_writes_nothing(self):
        import lucytop.ui.docker as lucy_docker
        cid = "a"*64
        def sample(cpu):
            def command(*args, **kw):
                action = args[1]
                if action == "context":
                    return "desktop-linux"
                if action == "ps":
                    return json.dumps(dict(ID=cid, Names="web", Image="nginx:latest", State="running", Status="Up 2 hours (healthy)"))
                if action == "inspect":
                    return "\t".join(json.dumps({"id": cid, "pid": 7}.get(k)) for k in lucy_docker.FIELDS)
                if action == "stats":
                    return json.dumps(dict(ID=cid, CPUPerc=cpu, MemUsage="32MiB / 8GiB", PIDs="2"))
                raise AssertionError(args)
            return command
        db = self.db
        store.write(db, "h", "docker", lucy_docker.collect(sample("1%")), 5, kind="state")
        self.assertEqual(store.write(db, "h", "docker", lucy_docker.collect(sample("57%")), 5, kind="state"), 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history WHERE job='docker'").fetchone()[0], 1)
        rows, extra = db.execute("SELECT rows, extra FROM history WHERE job='docker'").fetchone()
        self.assertNotIn("CPUPerc", rows+(extra or ""))
        self.assertEqual(lucy_docker.records(store.read(db, "h", ["docker"])["docker"].rows)[0]["stats"]["CPUPerc"], "57%")


class RetentionBudgetTests(unittest.TestCase):
    """Task 13: tiered thinning over time, metric folding, latest-only history and the global size budget."""
    NOW = 20000*86400.0  # a day boundary (UTC), so hour and day buckets are easy to count

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.dict(os.environ, HOME=self.tmp.name)
        p.start()
        self.addCleanup(p.stop)
        self.db = store.open_db()
        self.addCleanup(self.db.close)

    def cfg(self, **values):
        """Override dotted keys (history__full_hours -> history.full_hours) for one test."""
        import lucytop.core.config as lucy_config
        values = {k.replace("__", "."): v for k, v in values.items()}
        real = lucy_config.get
        p = patch.object(lucy_config, "get", lambda k, *a: values[k] if k in values else real(k, *a))
        p.start()
        self.addCleanup(p.stop)

    def count(self, sql, *args):
        return self.db.execute(sql, args).fetchone()[0]

    def test_latest_only_keeps_one_history_row(self):
        self.cfg(history__latest_only=["jj"])
        for i in range(6):
            store.write(self.db, "h", "jj", [("A", str(i)), ("B", "x")], 30, kind="state")
            store.write(self.db, "h", "other", [("A", str(i))], 30, kind="state")
        self.assertEqual(self.count("SELECT COUNT(*) FROM history WHERE job='jj'"), 1)
        self.assertEqual(self.count("SELECT COUNT(*) FROM changes WHERE job='jj'"), 5)  # the first reading is a silent baseline, then 5 changed
        self.assertEqual(self.count("SELECT COUNT(*) FROM history WHERE job='other'"), 6)
        rows, extra = self.db.execute("SELECT rows, extra FROM history WHERE job='jj'").fetchone()
        self.assertEqual(json.loads(rows), [["A", "5"], ["B", "x"]])
        self.assertEqual(json.loads(extra)["keys"], store.KEY_SCHEME)  # the diff baseline keeps its marker
        self.assertEqual(store.write(self.db, "h", "jj", [("A", "6"), ("B", "x")], 30, kind="state"), 1)

    def test_latest_only_ships_for_system_jobs_and_interface_details(self):
        import lucytop.core.config as lucy_config
        self.assertEqual(set(lucy_config.get("history.latest_only")), {"system_jobs", "interface_details"})

    def test_history_thinning_tiers(self):
        self.cfg(history__full_hours=24, history__hourly_days=7, history__days=30)
        now = self.NOW
        ages = [k*1800+60 for k in range(1920)]  # every 30 min over 40 days
        self.db.executemany("INSERT INTO history VALUES('h','j',?,?,'[]',NULL)", [(now-a, str(a)) for a in reversed(ages)])
        self.db.execute("INSERT INTO history VALUES('h','gone',?,'x','[]',NULL)", (now-40*86400,))  # its newest row: kept
        self.db.commit()
        store.prune(self.db, now)
        def tier(lo, hi):
            return self.count("SELECT COUNT(*) FROM history WHERE job='j' AND at<=? AND at>?", now-lo, now-hi)
        self.assertEqual(tier(0, 86400), 48)                 # full readings, every one
        self.assertEqual(tier(86400, 7*86400), 144)          # one per hour
        self.assertEqual(tier(7*86400, 30*86400), 23)        # one per day
        self.assertEqual(tier(30*86400, 99*86400), 0)
        self.assertEqual(self.count("SELECT COUNT(*) FROM history WHERE job='gone'"), 1)
        # the kept row of each hour is its newest
        kept = {r[0] for r in self.db.execute("SELECT hash FROM history WHERE job='j'")}
        self.assertIn(str(48*1800+60), kept)
        self.assertNotIn(str(49*1800+60), kept)
        before = self.count("SELECT COUNT(*) FROM history")
        store.prune(self.db, now)  # a second pass changes nothing
        self.assertEqual(self.count("SELECT COUNT(*) FROM history"), before)

    def test_metrics_fold_minute_to_hourly_to_daily(self):
        import lucytop.plane.readers as lucy_plane
        self.cfg(history__metrics_minute_days=2, history__metrics_hourly_days=30, history__metrics_daily_days=365)
        now, host = self.NOW, store.local_host()
        m = int(now//60)
        h3 = m-3*1440  # an hour 3 days ago: folds to one hourly row
        rows = [(h3+i, i, 10+i, 100+i) for i in range(60)]
        rows += [(m-60+i, 5, 5, 5) for i in range(5)]  # an hour ago: minute rows kept
        d40 = m-40*1440  # a day 40 days ago: hours fold to one daily row
        rows += [(d40+i, i+1, i+1, i+1) for i in range(60)]  # hour A: avg 30.5
        rows += [(d40+60, 100, 100, 100), (d40+61, 200, 200, 300)]  # hour B: avg 150, max 300
        rows += [(m-400*1440, 1, 1, 1)]  # older than metrics_daily_days: deleted
        self.db.executemany("INSERT INTO metrics VALUES(?,'cpu','CPU',?,?,?,?)", [(host, *r) for r in rows])
        self.db.commit()
        store.prune(self.db, now)
        got = [tuple(r) for r in self.db.execute("SELECT minute, min, avg, max FROM metrics ORDER BY minute")]
        self.assertEqual(got[0], (d40, 1.0, (30.5+150)/2, 300.0))  # plain avg of the hourly avgs
        self.assertEqual(got[1], (h3, 0.0, 39.5, 159.0))
        self.assertEqual(got[2:], [(m-60+i, 5.0, 5.0, 5.0) for i in range(5)])
        store.prune(self.db, now)
        self.assertEqual([tuple(r) for r in self.db.execute("SELECT minute, min, avg, max FROM metrics ORDER BY minute")], got)
        found = lucy_plane.metrics("cpu", now-60*86400)
        self.assertEqual([r["minute"] for r in found], [d40, h3]+[m-60+i for i in range(5)])

    def test_changes_events_expired_rows(self):
        self.cfg(history__changes_days=90, history__events_days=2, history__expired_hours=24)
        now = self.NOW
        for age in (100*86400, 10*86400):   # oldest first, as they come: the newest event always stays
            self.db.execute("INSERT INTO changes VALUES('h','j',?,'added','a',NULL,'1')", (now-age,))
            self.db.execute("INSERT INTO events(at,topic,source,payload) VALUES(?,'t','s','{}')", (now-age/10,))
        self.db.execute("INSERT INTO demand VALUES('r','h','cpu',?)", (now-2*86400,))
        self.db.execute("INSERT INTO demand VALUES('r','h','mem',?)", (now+60,))
        self.db.execute("INSERT INTO heartbeat VALUES('h','old',1,?)", (now-2*86400,))
        self.db.execute("INSERT INTO heartbeat VALUES('h','all',1,?)", (now,))
        self.db.commit()
        store.prune(self.db, now)
        self.assertEqual(self.count("SELECT COUNT(*) FROM changes"), 1)
        self.assertEqual(self.count("SELECT COUNT(*) FROM events WHERE topic='t'"), 1)
        self.assertEqual([r[0] for r in self.db.execute("SELECT job FROM demand")], ["mem"])
        self.assertEqual([r[0] for r in self.db.execute("SELECT scope FROM heartbeat")], ["all"])

    def test_versions_keep_active(self):
        self.cfg(history__versions_keep=3)
        for i in range(10):
            self.db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES('k',?,?,'',?,NULL)",
                            (str(i), float(i), 1 if i == 0 else 0))
        self.db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES('other','x',1,'',0,NULL)")
        self.db.commit()
        store.prune(self.db, self.NOW)
        self.assertEqual(sorted(r[0] for r in self.db.execute("SELECT version FROM versions WHERE kind='k'")), ["0", "7", "8", "9"])
        self.assertEqual(self.count("SELECT COUNT(*) FROM versions WHERE kind='other'"), 1)

    def fill(self, now, history=200, blob=10000):
        """history rows of ~blob bytes (recent, so retention keeps them), plus small metrics, events, changes, an
        active and inactive versions, latest, heartbeat."""
        db, pad = self.db, "x"*blob
        db.executemany("INSERT INTO history VALUES('h','j',?,?,?,NULL)", [(now-history+i, str(i), json.dumps([[str(i), pad]])) for i in range(history)])
        db.executemany("INSERT INTO metrics VALUES('h','cpu','CPU',?,1,1,1)", [(int(now//60)-i,) for i in range(300)])
        db.executemany("INSERT INTO events(at,topic,source,payload) VALUES(?,'t','s','{}')", [(now-i,) for i in range(300)])
        db.executemany("INSERT INTO changes VALUES('h','j',?,'added','a',NULL,'1')", [(now-i,) for i in range(300)])
        db.executemany("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES('k',?,?,?,?,NULL)",
                       [(str(i), float(i), "v"*2000, 1 if i == 0 else 0) for i in range(5)])
        db.execute("INSERT INTO latest VALUES('h','j',?,?,?,NULL,NULL,'collector')", (now, now+30, json.dumps([["a", "y"*20000]])))
        db.execute("INSERT INTO heartbeat VALUES('h','all',1,?)", (now,))
        db.commit()

    def test_budget_evicts_in_priority_order(self):
        now = self.NOW
        self.fill(now)
        self.cfg(store__max_mb=1, store__target_pct=50, store__evict_batch=20)
        others = {t: self.count(f"SELECT COUNT(*) FROM {t}") for t in ("metrics", "events", "changes", "versions")}
        got = store.prune(self.db, now)
        self.assertEqual(list(got["evicted"]), ["history"])
        self.assertLessEqual(store.used_bytes(self.db), 0.5*1024*1024)
        left = [int(r[0]) for r in self.db.execute("SELECT hash FROM history ORDER BY at")]
        self.assertTrue(left and left == list(range(200-len(left), 200)))  # oldest went first; the newest is kept
        self.assertEqual({t: self.count(f"SELECT COUNT(*) FROM {t}") for t in others}, {**others, "events": others["events"]+1})
        # a cap nothing fits under: every tier in order, never latest, heartbeat, the newest history row or the active version
        self.cfg(store__max_mb=0.01, store__target_pct=50, store__evict_batch=20)
        got = store.prune(self.db, now)
        self.assertEqual(list(got["evicted"]), ["history", "metrics.minute", "events", "changes", "versions"])
        self.assertTrue(got["full"])
        self.assertEqual(self.count("SELECT COUNT(*) FROM history"), 1)
        self.assertEqual(self.count("SELECT hash FROM history"), "199")
        self.assertEqual(self.count("SELECT COUNT(*) FROM latest"), 1)
        self.assertEqual(self.count("SELECT COUNT(*) FROM heartbeat"), 1)
        self.assertEqual([tuple(r) for r in self.db.execute("SELECT version, active FROM versions")], [("0", 1)])

    def test_budget_stops_history_when_nothing_evictable(self):
        now = self.NOW
        self.db.execute("INSERT INTO latest VALUES('h','j',?,?,?,NULL,NULL,'collector')", (now, now+30, json.dumps([["a", "y"*300000]])))
        self.db.commit()
        self.cfg(store__max_mb=0.1)
        self.assertFalse(store.is_full(self.db))
        got = store.prune(self.db, now)
        self.assertTrue(got["full"] and store.is_full(self.db))
        self.assertEqual(store.budget(self.db)["full"], True)
        self.cfg(store__max_mb=64)
        self.assertFalse(store.prune(self.db, now)["full"] or store.is_full(self.db))

    def test_eviction_records_one_event(self):
        now = self.NOW
        self.fill(now)
        self.cfg(store__max_mb=1, store__target_pct=50, store__evict_batch=5)
        store.prune(self.db, now)
        found = self.db.execute("SELECT payload FROM events WHERE topic='store.evicted'").fetchall()
        self.assertEqual(len(found), 1)
        self.assertGreater(json.loads(found[0][0])["rows"]["history"], 100)
        self.assertIn("history", store.budget(self.db)["evicted"]["rows"])
        store.prune(self.db, now)  # under the target now: no eviction, no event
        self.assertEqual(self.count("SELECT COUNT(*) FROM events WHERE topic='store.evicted'"), 1)
        self.assertIsNotNone(store.budget(self.db)["last"])

    def test_table_soft_max(self):
        now = self.NOW
        self.fill(now)
        self.cfg(store__table_max_mb={"history": 1, "changes": 0}, store__target_pct=50, store__evict_batch=10)
        got = store.prune(self.db, now)
        self.assertEqual(list(got["evicted"]), ["history"])
        self.assertLessEqual(store.table_sizes(self.db)["history"], 0.5*1024*1024)

    @pytest.mark.slow
    @pytest.mark.serial
    def test_retention_pass_is_bounded_and_batched(self):
        self.cfg(history__days=1, store__evict_batch=1000, store__pass_seconds=0)
        now = self.NOW
        self.db.executemany("INSERT INTO history VALUES('h','j',?,'x','[]',NULL)", [(now-5*86400+i,) for i in range(30000)])
        self.db.commit()
        got = store.prune(self.db, now)
        self.assertEqual(got["history"], 1000)  # out of time: one batch, the rest next pass
        passes = 1
        while self.count("SELECT COUNT(*) FROM history") > 1:
            self.assertLessEqual(store.prune(self.db, now)["history"], 1000)
            passes += 1
        self.assertEqual(passes, 30)
        self.db.executemany("INSERT INTO history VALUES('h','j',?,'x','[]',NULL)", [(now-5*86400+i,) for i in range(30000)])
        self.db.commit()
        self.cfg(history__days=1, store__evict_batch=1000, store__pass_seconds=10)
        t = time.monotonic()
        store.prune(self.db, now)
        self.assertLess(time.monotonic()-t, 5)
        self.assertEqual(self.count("SELECT COUNT(*) FROM history"), 1)


# --- plan 29 Task 8 (correction 5): one migration at current + 1; memories, memory_links, memory_asks retention ---

V1 = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE memories(id TEXT PRIMARY KEY, host TEXT, situation_signals TEXT, situation_text TEXT,
  action TEXT, effect TEXT, sources TEXT, created REAL, last_used REAL, uses INTEGER, successes INTEGER, failures INTEGER,
  explicit INTEGER, pinned INTEGER, strength REAL, half_life REAL, maturity TEXT, status TEXT, supersedes TEXT);
CREATE VIRTUAL TABLE knowledge_fts USING fts5(kind, ref, text);
CREATE TABLE chunks(doc TEXT, seq INTEGER, text TEXT, PRIMARY KEY(doc,seq));
CREATE TABLE vectors(kind TEXT, ref TEXT, model TEXT, dim INTEGER, vec BLOB, PRIMARY KEY(kind,ref,model));
INSERT INTO meta VALUES('schema_version','1');
"""


def _v1(rows=()):
    import sqlite3
    file = store.path()
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(file)
    db.execute("PRAGMA journal_mode=WAL")   # as every store is
    db.executescript(V1)
    for sql in rows:
        db.execute(sql)
    db.commit()
    db.close()


def _cols(db, table):
    return [r[1] for r in db.execute(f"SELECT * FROM pragma_table_info('{table}')")]


def test_store_drops_empty_legacy_tables_only():
    _v1(["INSERT INTO vectors VALUES('k','r','m',1,x'00')"])
    with store.connect() as db:
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "chunks" not in names and "knowledge_fts" not in names
        assert "vectors" in names and db.execute("SELECT COUNT(*) FROM vectors").fetchone()[0] == 1   # not empty: kept
        assert {"text", "form", "hard", "history", "hints"} <= set(_cols(db, "memories")) and "host" not in _cols(db, "memories")
        assert db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == str(store.SCHEMA_VERSION)
    with store.connect() as db:    # once only
        assert "vectors" in {r[0] for r in db.execute("SELECT name FROM sqlite_master")}


def test_store_migration_keeps_a_non_empty_legacy_memories_table():
    _v1(["INSERT INTO memories(id, situation_text) VALUES('old', 'kept')"])
    with store.connect() as db:
        assert "text" in _cols(db, "memories")
        assert db.execute("SELECT situation_text FROM memories_v1").fetchone()[0] == "kept"


def _mem(db, id, status="active", history="[]", last=0.0):
    db.execute("INSERT INTO memories(id,text,form,hard,pinned,explicit,strength,half_life,uses,successes,failures,maturity,"
               "status,sources,created,last_used,history) VALUES(?,?,'episode',0,0,0,1,30,0,0,0,'unverified',?,'[]',?,?,?)",
               (id, id, status, last, last, history))


def test_prune_memory_asks():
    now = time.time()
    with store.connect() as db:
        with db:
            db.execute("INSERT INTO memory_asks VALUES('a1',?,'x',NULL,'answered',?)", (now-40*86400, now-39*86400))
            db.execute("INSERT INTO memory_asks VALUES('a2',?,'x',NULL,'open',?)", (now-40*86400, now-39*86400))
            db.execute("INSERT INTO memory_asks VALUES('a3',?,'x',NULL,'open',?)", (now-40*86400, now+3600))
            db.execute("INSERT INTO memory_asks VALUES('a4',?,'x',NULL,'dismissed',?)", (now, now+3600))
        got = store.prune(db, now)
        assert got["memory_asks"] == 2
        assert sorted(r[0] for r in db.execute("SELECT id FROM memory_asks")) == ["a3", "a4"]


def test_prune_memory_links_only_between_archived_ends():
    now = time.time()
    with store.connect() as db:
        with db:
            _mem(db, "a"), _mem(db, "b", "archived"), _mem(db, "c", "superseded")
            for src, dst in (("a", "b"), ("b", "c"), ("b", "gone")):
                db.execute("INSERT INTO memory_links(src,dst,kind,weight,at) VALUES(?,?,'about',1,?)", (src, dst, now-40*86400))
        got = store.prune(db, now)
        assert got["memory_links"] == 2
        assert [tuple(r) for r in db.execute("SELECT src, dst FROM memory_links")] == [("a", "b")]
        assert db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 3     # memory rows never go


def test_memory_history_compacted_over_max_rows_never_rows(settings):
    settings(**{"memory.max_rows": 2})
    now = time.time()
    with store.connect() as db:
        with db:
            _mem(db, "old", "archived", '[{"text": "x"}]', now-100)
            _mem(db, "new", "archived", '[{"text": "y"}]', now)
            _mem(db, "live", "active", '[{"text": "z"}]', now-200)
        got = store.prune(db, now)
        assert got["memory_history"] == 1
        assert dict(db.execute("SELECT id, history FROM memories").fetchall()) == {
            "old": None, "new": '[{"text": "y"}]', "live": '[{"text": "z"}]'}


def test_memory_tiers_are_evictable_in_order():
    order = lucy_config_get("store.evict_order")
    assert "memory_asks" in order and "memory_links" in order and "memories" not in store.TIERS


def lucy_config_get(key):
    import lucytop.core.config as lucy_config
    return lucy_config.get(key)


def test_migration_races_two_openers_both_succeed_no_rows_lost():
    """Review I1: openers that saw the old store before another migrated it queue on the write lock, re-read inside it,
    and find the work done; racing threads all open, and no rows are lost."""
    import sqlite3
    import threading
    _v1(["INSERT INTO vectors VALUES('k','r','m',1,x'00')", "INSERT INTO memories(id, situation_text) VALUES('old', 'kept')"])
    stale = sqlite3.connect(store.path(), isolation_level=None)
    assert stale.execute("SELECT value FROM meta").fetchone()[0] == "1"    # its view: the old store
    with store.connect() as db:
        assert db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == str(store.SCHEMA_VERSION)
    stale.row_factory = sqlite3.Row
    store._migrate(stale)                                                 # the second opener: nothing to do, no error
    stale.close()
    _v1_reset()
    holder = sqlite3.connect(store.path(), isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")                                    # both openers start while the lock is held
    entered, errors, real = [], [], store._migrate

    def migrate(db):
        entered.append(threading.get_ident())
        return real(db)

    def opener():
        try:
            store.open_db().close()
        except Exception as exc:
            errors.append(exc)
    with patch.object(store, "_migrate", migrate):
        threads = [threading.Thread(target=opener) for _ in range(2)]
        for t in threads:
            t.start()
        deadline = time.monotonic()+10
        while len(entered) < 2 and time.monotonic() < deadline:
            threading.Event().wait(.01)
        holder.execute("ROLLBACK")
        holder.close()
        for t in threads:
            t.join(30)
    assert not errors
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM vectors").fetchone()[0] == 1
        assert db.execute("SELECT situation_text FROM memories_v1").fetchone()[0] == "kept"
        assert "text" in _cols(db, "memories")


def _v1_reset():
    """A fresh v1 file with rows in its legacy tables (the previous one set aside)."""
    for ext in ("", "-wal", "-shm"):
        store.path().with_name(store.path().name+ext).unlink(missing_ok=True)
    _v1(["INSERT INTO vectors VALUES('k','r','m',1,x'00')", "INSERT INTO memories(id, situation_text) VALUES('old', 'kept')"])
