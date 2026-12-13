import json
import subprocess
import unittest
from unittest.mock import patch

from lucytop.lucy.log_summary import Entry, Summaries, attention, fold


class BatchTests(unittest.TestCase):
    def test_queue_inflight_and_retry(self):
        batches=[]
        replies=[b'bad response',
                 json.dumps({"entries":[{"kind":"anomaly","component":"resolver","state":"FAIL","text":"Query timed out","description":"Resolver switched servers.","details":"errno=ETIMEDOUT","evidence":[1]},{"kind":"anomaly","component":"resolver","state":"FAIL","text":"Query timed out","description":"Resolver switched servers.","details":"errno=ETIMEDOUT","evidence":[1,2]},{"kind":"event"}]}).encode(),
                 json.dumps({"overview":"Name resolution resumed.\n\nQueries completed.","entries":[{"kind":"event","component":"resolver","state":"RECOVER","text":"Query completed","evidence":[3]}]}).encode()]
        class Child:
            def poll(self):
                return 0
        def launch(args,**opts):
            batches.append(json.load(opts["stdin"]))
            opts["stdout"].write(replies.pop(0))
            return Child()
        queue=Summaries()
        self.addCleanup(queue.close)
        with patch.object(subprocess,"Popen",side_effect=launch):
            queue.add(["failure","failure"])
            queue.ready=0
            queue.tick()
            queue.add(["recovered"])
            queue.tick()
            self.assertEqual(queue.pending,3)
            queue.ready=0
            queue.tick()
            queue.tick()
            self.assertEqual(queue.pending,1)
            queue.ready=0
            queue.tick()
            queue.tick()
            self.assertEqual(queue.pending,0)
            self.assertEqual(queue.overview,"#3–3  Name resolution resumed.\n\nQueries completed.")
            self.assertEqual([batch for batch in batches],[[[1,"failure"],[2,"failure"]]]*2+[[[3,"recovered"]]])
            first=queue.history[0]
            self.assertEqual((first.text,first.description,first.details),
                             ("Query timed out","Resolver switched servers.","errno=ETIMEDOUT"))
            self.assertIn("Query timed out  Resolver switched servers.  Details  errno=ETIMEDOUT", first.line)
            self.assertIn("Entry 3 (batch #1–2) skipped: missing component", queue.history[1].text)
            self.assertEqual((first.count,first.evidence,first.refs),(2,"#1–2",{1,2}))
            self.assertIn("2 records · #1–2",first.line)
            self.assertEqual([e.kind for e in queue.history],["anomaly","warning","event"])
            self.assertEqual(queue.raw,{1:"failure",2:"failure",3:"recovered"})

    def test_disable_cancels_and_resumes_at_live_id(self):
        queue = Summaries()
        self.addCleanup(queue.close)
        with patch("subprocess.Popen") as launch:
            launch.return_value.poll.return_value = None
            queue.add(["first"])
            queue.ready = 0
            queue.tick()
            queue.toggle()
            launch.return_value.kill.assert_called_once()
            queue.add(["skipped"])
            queue.tick()
            self.assertEqual(queue.pending, 0)
            launch.assert_called_once()
            queue.toggle()
            queue.add(["new"])
            self.assertEqual(queue.db.execute("SELECT id,message FROM pending").fetchall(), [(3,"new")])


class StructureTests(unittest.TestCase):
    def test_fold_and_attention(self):
        history=[Entry("10:00:00","anomaly","FAIL","dns","timeout",refs={1}),
                 Entry("10:00:05","event","INFO","wifi","joined",refs={2}),
                 Entry("10:00:09","anomaly","FAIL","dns","timeout",refs={5,6},count=2),
                 Entry("10:00:10","event","RETRY","vpn","reconnect",refs={7}),
                 Entry("10:00:11","anomaly","FAIL","disk","I/O error",refs={8})]
        folded=fold(history)
        self.assertEqual([f.last.component for f in folded],["wifi","dns","vpn","disk"])
        dns=folded[1]
        self.assertEqual((dns.times,dns.records,dns.refs,dns.first_time,dns.last.time),(2,3,{1,5,6},"10:00:00","10:00:09"))
        self.assertEqual([e.component for e in attention(history)],["dns","disk"])
        history.append(Entry("10:00:12","event","RECOVER","dns","resolved",refs={9}))
        self.assertEqual([e.component for e in attention(history)],["disk"])

    def test_raw_map_is_bounded(self):
        import lucytop.lucy.log_summary as lucy_log_summary
        queue=Summaries()
        self.addCleanup(queue.close)
        with patch.object(lucy_log_summary,"RAW_KEEP",3):
            queue.add(["a","","b","c","d"])
        self.assertEqual(list(queue.raw.items()),[(2,"b"),(3,"c"),(4,"d")])

    def test_contiguous_batches_merge_into_one_entry(self):
        replies=[json.dumps({"overview":"x","entries":[{"kind":"event","component":"wifi","state":"CHANGE","text":"roam","evidence":[1]}]}).encode(),
                 json.dumps({"overview":"y","entries":[{"kind":"event","component":"wifi","state":"CHANGE","text":"roam","evidence":[2]}]}).encode()]
        class Child:
            def poll(self):
                return 0
        def launch(args,**opts):
            opts["stdout"].write(replies.pop(0))
            return Child()
        queue=Summaries()
        self.addCleanup(queue.close)
        with patch.object(subprocess,"Popen",side_effect=launch):
            for line in ("one","two"):
                queue.add([line])
                queue.ready=0
                queue.tick()
                queue.tick()
        self.assertEqual(len(queue.history),1)
        self.assertEqual((queue.history[0].refs,queue.history[0].count),({1,2},2))


if __name__ == "__main__":
    unittest.main()
