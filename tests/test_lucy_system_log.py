import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from lucy_system_log import FileStream


class FileStreamTests(unittest.TestCase):
    def test_append_discovery_and_rotation(self):
        with tempfile.TemporaryDirectory() as tmp, patch("lucy_system_log.log_roots",return_value=(Path(tmp),)):
            folder=Path(tmp)/"Application"/"sessions"
            folder.mkdir(parents=True)
            path=folder/"events.log"
            path.write_text("starting\n")
            feed=FileStream()
            self.assertEqual(len(feed.poll()),1)
            with path.open("a") as file:
                file.write("second")
            feed.poll_at=0
            self.assertEqual(feed.poll(),[])
            with path.open("a") as file:
                file.write(" event\n")
            feed.poll_at=0
            self.assertIn("second event",feed.poll()[0])
            path.rename(path.with_suffix(".old"))
            path.write_text("rotated\n")
            (folder/"new.log").write_text("discovered\n")
            feed.rescan=feed.poll_at=0
            result=" ".join(feed.poll())
            self.assertIn("rotated",result)
            self.assertIn("discovered",result)

    def test_group_application_files_and_enable_all_system_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch("lucy_system_log.log_roots",return_value=(Path(tmp),)):
            for i in range(15):
                (Path(tmp)/f"{i}.log").write_text("baseline\n")
            folder = Path(tmp)/"a/b/c/d"
            folder.mkdir(parents=True)
            extra = folder/"app.jsonl"
            extra.write_text("extra event\n")
            feed = FileStream()
            with patch("lucy_system_log.application_log",side_effect=lambda path: folder in path.parents):
                feed.poll()
            self.assertEqual(len(feed.paths),16)
            self.assertEqual(len(feed.files),15)
            feed.toggle("apps")
            feed.poll_at = 0
            self.assertIn("extra event"," ".join(feed.poll()))
            feed.toggle("apps")
            self.assertNotIn(extra,feed.files)
