from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import lucytop.lazy.baseline as metrics


class BaselineTests(unittest.TestCase):
    def test_shared_sessions(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,HOME=tmp):
            def record(name):
                folder=Path(tmp)/name
                folder.mkdir()
                recorder=metrics.Recorder(folder)
                for n in range(8):
                    recorder.mark("S")
                    trace=metrics.Trace()
                    trace.begin("classify",50)
                    trace.end(received=3)
                    trace.outcome="answer"
                    trace.publish(folder)
                    recorder.mark("D")
                metrics.report(name,"comment",name)
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(record,["first","second"]))
            for name in ("first","second"):
                self.assertIn("Comment  "+name,metrics.report(name,"latest"))
            self.assertIn("answer",metrics.report("third","summary"))
            with metrics.connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM requests").fetchone()[0],16)
                self.assertEqual(db.execute("SELECT count(*) FROM stages WHERE input_bytes=50").fetchone()[0],16)
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0],"wal")
            self.assertFalse(metrics.database().parent.stat().st_mode & 0o077)

    def test_interrupted(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,HOME=tmp):
            recorder=metrics.Recorder(Path(tmp))
            recorder.mark("S",1)
            recorder.mark("D",2)
            self.assertIn("interrupted",metrics.report("other","latest"))


class LazyRetentionTests(unittest.TestCase):
    """Task 13 fix: baseline.sqlite3 and catalog.sqlite3 get retention and a size cap on the collector's pass."""
    NOW = 20000*86400.0

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env = patch.dict(os.environ, HOME=directory.name)
        env.start()
        self.addCleanup(env.stop)

    def cfg(self, **values):
        import lucytop.core.config as lucy_config
        values = {k.replace("__", "."): v for k, v in values.items()}
        real = lucy_config.get
        p = patch.object(lucy_config, "get", lambda k, *a: values[k] if k in values else real(k, *a))
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def iso(t):
        from datetime import datetime, timezone
        return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds")

    @staticmethod
    def sql(t):
        import time as _t
        return _t.strftime("%Y-%m-%d %H:%M:%S", _t.gmtime(t))

    def test_missing_files_are_not_created(self):
        self.assertEqual(metrics.prune(self.NOW), {})
        self.assertFalse(metrics.database().exists() or metrics.database().with_name("catalog.sqlite3").exists())

    def test_age_retention_keeps_the_optimizer_window(self):
        self.cfg(store__lazy_days=180, store__lazy_keep=10)
        now = self.NOW
        with metrics.connect() as db:
            for i in range(30):  # 20 old, then 10 recent... but the newest 10 are kept whatever their age
                t = now-400*86400+i if i < 25 else now-86400+i
                db.execute("INSERT INTO requests(id,session,started,outcome) VALUES(?,?,?,?)", (f"r{i:02}", "s", self.iso(t), "answer"))
                db.execute("INSERT INTO stages(request_id,seq,stage) VALUES(?,0,'claude')", (f"r{i:02}",))
                db.execute("INSERT INTO comments(request_id,created,comment) VALUES(?,?,'c')", (f"r{i:02}", self.sql(t)))
        with metrics.connect(catalog=True) as db:
            for i in range(30):
                t = now-400*86400+i if i < 25 else now-86400+i
                db.execute("INSERT INTO examples(id,session,created,ask,status) VALUES(?,?,?,?,?)", (f"r{i:02}", "s", self.sql(t), "q", "answer"))
                db.execute("INSERT INTO advice(id,created,stage,note) VALUES(?,?,'s','n')", (f"r{i:02}", self.sql(t)))
            db.execute("CREATE TABLE optimization(id INTEGER PRIMARY KEY, kind TEXT, created TEXT, state TEXT)")
            db.execute("INSERT INTO optimization(kind,created,state) VALUES('recipes','2000-01-01 00:00:00','active')")
        got = metrics.prune(now)
        self.assertEqual((got["baseline"]["deleted"], got["catalog"]["deleted"]), (20, 20))
        with metrics.connect() as db:
            self.assertEqual([r[0] for r in db.execute("SELECT id FROM requests ORDER BY id")], [f"r{i:02}" for i in range(20, 30)])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM stages").fetchone()[0], 10)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM comments").fetchone()[0], 10)
        with metrics.connect(catalog=True) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM examples").fetchone()[0], 10)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM advice").fetchone()[0], 10)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM optimization").fetchone()[0], 1)  # guidance is never pruned

    def test_size_cap_evicts_unreferenced_oldest_first(self):
        now = self.NOW
        with metrics.connect(catalog=True) as db:
            for i in range(40):  # recent, so age retention keeps them all; ~60 KB each
                db.execute("INSERT INTO examples(id,session,created,ask,status,output) VALUES(?,?,?,?,?,?)",
                           (f"e{i:02}", "s", self.sql(now-1000+i), "q", "answer", os.urandom(30000).hex()))
                if i % 4 == 0:
                    db.execute("INSERT INTO advice(id,created,stage,note) VALUES(?,?,'s','n')", (f"e{i:02}", self.sql(now-1000+i)))
        self.cfg(store__lazy_max_mb=1, store__lazy_keep=5, store__target_pct=80, store__evict_batch=3)
        got = metrics.prune(now)
        self.assertGreater(got["catalog"]["evicted"], 0)
        self.assertLessEqual(got["catalog"]["used"], 1024*1024)
        with metrics.connect(catalog=True) as db:
            left = {r[0] for r in db.execute("SELECT id FROM examples")}
        self.assertTrue({f"e{i:02}" for i in range(35, 40)} <= left)  # the newest lazy_keep stay
        referenced = {f"e{i:02}" for i in range(0, 35, 4)}
        plain_left = left-referenced-{f"e{i:02}" for i in range(35, 40)}
        self.assertTrue(referenced <= left or not plain_left)  # referenced rows go only after every unreferenced one
