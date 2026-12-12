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
