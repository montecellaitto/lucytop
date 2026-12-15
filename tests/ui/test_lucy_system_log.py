import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from lucytop.ui.system_log import FileStream


class FileStreamTests(unittest.TestCase):
    def test_append_discovery_and_rotation(self):
        with tempfile.TemporaryDirectory() as tmp, patch("lucytop.ui.system_log.log_roots",return_value=(Path(tmp),)):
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
        with tempfile.TemporaryDirectory() as tmp, patch("lucytop.ui.system_log.log_roots",return_value=(Path(tmp),)):
            for i in range(15):
                (Path(tmp)/f"{i}.log").write_text("baseline\n")
            folder = Path(tmp)/"a/b/c/d"
            folder.mkdir(parents=True)
            extra = folder/"app.jsonl"
            extra.write_text("extra event\n")
            feed = FileStream()
            with patch("lucytop.ui.system_log.application_log",side_effect=lambda path: folder in path.parents):
                feed.poll()
            self.assertEqual(len(feed.paths),16)
            self.assertEqual(len(feed.files),15)
            feed.toggle("apps")
            feed.poll_at = 0
            self.assertIn("extra event"," ".join(feed.poll()))
            feed.toggle("apps")
            self.assertNotIn(extra,feed.files)


class SummaryLayoutTests(unittest.TestCase):
    def test_boxes_split_state_summary_feed(self):
        from lucytop.ui.system_log import boxes
        for height in (17,20,45,66,80):
            b=boxes(height)
            state=b.list_top-b.state_top-2
            summary=b.summary_end-b.list_top
            feed=b.raw_end-b.raw_top-1
            self.assertEqual(b.raw_end,height-2)          # bottom border above the button bar
            self.assertTrue(state>=1 and summary>=3 and feed>=3)
            if height>=45:
                self.assertGreater(feed,summary)
                self.assertGreater(summary,state)
        b=boxes(66)
        self.assertAlmostEqual((b.raw_end-b.raw_top-1)/66,0.4,delta=0.03)
        self.assertAlmostEqual((b.summary_end-b.list_top)/66,0.3,delta=0.03)
        self.assertAlmostEqual((b.list_top-b.state_top-2)/66,0.2,delta=0.03)
        self.assertIsNone(boxes(12))

    def test_source_tags(self):
        from lucytop.ui.system_log import source_tag
        self.assertEqual(source_tag("[com.apple.xpc.launchd/launchd.log] hello"),("launchd","hello"))
        self.assertEqual(source_tag("[Homebrew/postgresql@16.log] up")[0],"postgres…")
        self.assertEqual(source_tag("2026-12-11 11:20:01.123 Df mDNSResponder[123:45] [com.apple] query"),("mDNSResp…","11:20:01  [com.apple] query"))
        self.assertEqual(source_tag("plain line"),("","plain line"))

    def test_rows_and_details(self):
        from lucytop.lucy.log_summary import Entry, fold
        from lucytop.ui.system_log import summary_row, detail_lines
        history=[Entry("10:00:00","anomaly","FAIL","configd-network-resolver","Query timed out",
                       "Lookups stalled.","errno=60",refs={1,2},count=2),
                 Entry("10:00:09","anomaly","FAIL","configd-network-resolver","Query timed out",refs={4})]
        item=fold(history)[0]
        text,(x,n)=summary_row(item,70)
        self.assertLessEqual(len(text),70)
        self.assertEqual(text[x:x+n],"FAIL")
        self.assertTrue(text.endswith("×2"))
        self.assertIn("configd-network…",text)   # cut at a part of the name, never mid-word
        warn,_=summary_row(fold([Entry("10:00:01","warning","WARN","summary","Entry 2 skipped")])[0],60)
        self.assertIn("WARN",warn)
        lines=detail_lines(item,{1:"kernel: dns timeout",2:"mDNSResponder retry"},60)
        texts=[t for _,t in lines]
        self.assertIn("  #1  kernel: dns timeout",texts)
        self.assertTrue(any("#1–2, #4" in t for t in texts))
        self.assertTrue(any("2 times" in t and "3 log records" in t for t in texts))
        self.assertTrue(any("1 older line" in t for t in texts))  # #4 not in the raw map
        self.assertTrue(all(len(t)<=60 for t in texts))


if __name__ == "__main__":
    unittest.main()


class OwnerNamesTests(unittest.TestCase):
    def test_logs_pane_and_panel_names(self):
        import inspect
        import lucytop.ui.system_log as log
        self.assertEqual(log.PANEL_TITLES, {"State": "Summary state", "Summary": "Live summary", "Raw": "Live stream"})
        source = inspect.getsource(log.view)
        for old in ("CURRENT STATE", "CLAUDE SUMMARIES", "LIVE FEED", "SYSTEM LOGS", "Claude summaries are off", "Log feed"):
            self.assertNotIn(old, source)
