from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import lazy_baseline as metrics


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
