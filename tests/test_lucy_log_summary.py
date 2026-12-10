import json
import subprocess
import unittest
from unittest.mock import patch

from lucy_log_summary import Summaries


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
            self.assertIn("Query timed out  Resolver switched servers.  Details  errno=ETIMEDOUT", queue.history[0][1])
            self.assertIn("Entry 3 (batch #1–2) skipped: missing component", queue.history[1][1])
            self.assertIn("2 records · #1–2",queue.history[0][1])
            self.assertEqual([kind for kind,_ in queue.history],["anomaly","warning","event"])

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
