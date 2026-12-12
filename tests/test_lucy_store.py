import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

import lucy_apps
import lucy_metrics
import lucy_store as store


TABLES = """meta hosts latest history changes metrics demand heartbeat cursors journal episodes memories
versions tasks llm_calls knowledge_fts documents chunks vectors events""".split()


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
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], "1")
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
            self.assertTrue(store.take_refresh(db, "h"))
            self.assertFalse(store.take_refresh(db, "h"))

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
            j = store.publish(db, "t", "s", {"big": "x" * 10000})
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
        import lucy_config
        with store.connect():
            pass
        with store.connect() as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(db.execute("PRAGMA busy_timeout").fetchone()[0], lucy_config.get("collector.busy_timeout_ms"))

    def test_locked_db_not_renamed(self):
        import sqlite3
        import lucy_config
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
            with store.connect() as db:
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
        import lucy_config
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
        self.assertEqual(store.write(db, "h", "explorer", store.Records([("a", "1")], [["x"]]), 15, kind="state"), 1)
        self.assertEqual(store.write(db, "h", "explorer", store.Records([("a", "1")], [["y"]]), 15, kind="state"), 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM changes").fetchone()[0], 1)
        self.assertEqual(store.read(db, "h", ["explorer"])["explorer"].rows.records, [["y"]])  # latest still has the new records

    def test_state_write_records_history_once(self):
        db, rows = self.db, [("Port 5432", "postgres"), ("Port 8080", "python")]
        self.assertEqual(store.write(db, "h", "network", rows, 15, kind="state"), 2)  # first reading: all added
        self.assertEqual(store.write(db, "h", "network", rows, 15, kind="state"), 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 1)
        topics = [r[0] for r in db.execute("SELECT topic FROM events")]
        self.assertEqual(topics, ["state.changed.network"])

    def test_changes_diff_add_remove_change(self):
        db = self.db
        store.write(db, "h", "j", [("a", "1"), ("b", "2")], 15, kind="state")
        first = db.execute("SELECT MAX(rowid) FROM changes").fetchone()[0]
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
        self.assertEqual(payloads, [{"count": 2}, {"count": 0}])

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
                             [1, 1, 1, 1])
        finally:
            other.close()

    def test_rollup_flushes_closed_minutes(self):
        from lucy_collector import Rollup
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
        self.settings(days=1, metrics_days=1, events_keep=2)
        db, now = self.db, time.time()
        db.execute("INSERT INTO changes VALUES('h','j',?, 'added','a',NULL,'1')", (now-2*86400,))
        db.execute("INSERT INTO history VALUES('h','j',?, 'x','[]',NULL)", (now-3*86400,))
        db.execute("INSERT INTO history VALUES('h','j',?, 'y','[]',NULL)", (now-2*86400,))  # newest for (h, j): kept
        db.execute("INSERT INTO metrics VALUES('h','cpu','CPU',?,1,1,1)", (int((now-2*86400)//60),))
        db.execute("INSERT INTO metrics VALUES('h','cpu','CPU',?,1,1,1)", (int(now//60),))
        for i in range(5):
            db.execute("INSERT INTO events(at,topic,source,payload) VALUES(?,?,?,?)", (now, "t", "s", "{}"))
        db.commit()
        self.assertEqual(store.prune(db, now), {"history": 1, "changes": 1, "metrics": 1, "events": 3})
        self.assertEqual(db.execute("SELECT hash FROM history").fetchall()[0][0], "y")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 2)

    # --- identity keys, volatile values, key-scheme migration (final review C1, I1, I3) ---

    def test_repeated_label_inserted_mid_list_is_one_change(self):
        db = self.db
        rows = [("Mount", f"/Volumes/v{i:02}") for i in range(0, 40, 2)]
        store.write(db, "h", "j", rows, 15, kind="state")
        first = db.execute("SELECT MAX(rowid) FROM changes").fetchone()[0]
        grown = sorted(rows+[("Mount", "/Volumes/v05")], key=lambda r: r[1])
        self.assertEqual(store.write(db, "h", "j", grown, 15, kind="state"), 1)
        got = [tuple(r) for r in db.execute("SELECT kind, label, before, after FROM changes WHERE rowid>?", (first,))]
        self.assertEqual(got, [("added", "Mount · /Volumes/v05", None, "/Volumes/v05")])

    def test_one_service_going_inactive_is_one_change(self):
        """The review's reproduction: 100 launchd services, one goes inactive -> one change, not ~50."""
        import lucy_metrics
        def listing(down=()):
            lines = [f"\t{'-' if i % 2 or i in down else 500+i}\t0\tcom.a.{i:03}" for i in range(100)]
            return "services = {\n"+"\n".join(lines)+"\n}\n"
        db = self.db
        with patch.object(lucy_metrics, "command", return_value=listing()):
            store.write(db, "h", "system_jobs", lucy_metrics.system_jobs(), 30, kind="state")
        first = db.execute("SELECT MAX(rowid) FROM changes").fetchone()[0]
        with patch.object(lucy_metrics, "command", return_value=listing(down=(50,))):
            self.assertEqual(store.write(db, "h", "system_jobs", lucy_metrics.system_jobs(), 30, kind="state"), 1)
        got = [tuple(r) for r in db.execute("SELECT kind, label, before, after FROM changes WHERE rowid>?", (first,))]
        self.assertEqual(got, [("changed", "System · com.a.050", "PID 550", "inactive")])

    def test_volatile_labels_and_fields_are_not_changes(self):
        self.settings(volatile={"j": ["Files", "* | * free"]})
        db = self.db
        store.write(db, "h", "j", [("Files", "1,000"), ("Data", "10 used · 90 free · 100 total"), ("Name", "x")], 15, kind="state")
        first = db.execute("SELECT MAX(rowid) FROM changes").fetchone()[0]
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
        import lucy_config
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
        self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 4)  # the baseline readings are kept
        # from then on, changes are recorded as usual
        new[5] = ("System · com.a.004", "PID 9")
        self.assertEqual(store.write(db, "h", "system_jobs", new, 30, kind="state"), 1)
        # history rows (and the marker) still decode as plain rows
        self.assertEqual(store.decode(*db.execute("SELECT rows, extra FROM history WHERE job='system_jobs' ORDER BY rowid DESC").fetchone())[:1],
                         [["System jobs", "3"]])

    def test_docker_stats_only_difference_writes_nothing(self):
        import lucy_docker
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
