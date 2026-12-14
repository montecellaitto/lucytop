import json
import unittest
from unittest.mock import patch

import pytest

import lucytop.llm.gateway as lucy_llm
import lucytop.lucy.log_summary as lucy_log_summary
from lucytop.lucy.log_summary import Entry, Summaries, attention, fold


def result(text="", outcome="ok", error=""):
    return lucy_llm.Result(text, {"in_bytes": 1, "out_bytes": len(text), "truncated": False}, "claude", None, 5, outcome, error)


class Call:
    """A gateway Call stand-in: poll() returns its result (None while running)."""
    def __init__(self, result=None):
        self.result, self.cancelled = result, 0

    def poll(self):
        return self.result

    def cancel(self):
        self.cancelled += 1


class BatchTests(unittest.TestCase):
    def test_queue_inflight_and_retry(self):
        batches=[]
        replies=['bad response',
                 json.dumps({"entries":[{"kind":"anomaly","component":"resolver","state":"FAIL","text":"Query timed out","description":"Resolver switched servers.","details":"errno=ETIMEDOUT","evidence":[1]},{"kind":"anomaly","component":"resolver","state":"FAIL","text":"Query timed out","description":"Resolver switched servers.","details":"errno=ETIMEDOUT","evidence":[1,2]},{"kind":"event"}]}),
                 json.dumps({"overview":"Name resolution resumed.\n\nQueries completed.","entries":[{"kind":"event","component":"resolver","state":"RECOVER","text":"Query completed","evidence":[3]}]})]
        def launch(name,prompt,payload,**opts):
            batches.append(json.loads(payload))
            return Call(result(replies.pop(0)))
        queue=Summaries()
        self.addCleanup(queue.close)
        with patch.object(lucy_log_summary.lucy_llm,"start",side_effect=launch):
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
        running = Call()
        with patch.object(lucy_log_summary.lucy_llm, "start", return_value=running) as launch:
            queue.add(["first"])
            queue.ready = 0
            queue.tick()
            queue.toggle()
            self.assertEqual(running.cancelled, 1)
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
        replies=[json.dumps({"overview":"x","entries":[{"kind":"event","component":"wifi","state":"CHANGE","text":"roam","evidence":[1]}]}),
                 json.dumps({"overview":"y","entries":[{"kind":"event","component":"wifi","state":"CHANGE","text":"roam","evidence":[2]}]})]
        queue=Summaries()
        self.addCleanup(queue.close)
        with patch.object(lucy_log_summary.lucy_llm,"start",side_effect=lambda *a,**k: Call(result(replies.pop(0)))):
            for line in ("one","two"):
                queue.add([line])
                queue.ready=0
                queue.tick()
                queue.tick()
        self.assertEqual(len(queue.history),1)
        self.assertEqual((queue.history[0].refs,queue.history[0].count),({1,2},2))


def test_log_summary_via_gateway_and_retry(monkeypatch, no_cli):
    calls = []
    answers = [result(outcome="failed", error="Not logged in"), None,
               result(json.dumps({"overview": "ok", "entries": [{"kind": "event", "component": "wifi", "state": "INFO",
                                                                 "text": "joined", "evidence": [1]}]}))]

    def start(*a, **k):
        calls.append((a, k, Call(answers.pop(0))))
        return calls[-1][2]
    monkeypatch.setattr(lucy_log_summary.lucy_llm, "start", start)
    queue = Summaries()
    try:
        queue.add(["wifi joined"])
        queue.ready = 0
        queue.tick()
        (name, prompt, payload), k, _ = calls[0]
        assert (name, prompt, json.loads(payload)) == ("log_summary", lucy_log_summary.PROMPT, [[1, "wifi joined"]])
        assert k == {"cwd": queue.folder.name, "source": "dashboard"}
        assert queue.status.startswith("Summarizing #1–1")
        queue.tick()
        assert queue.status == "Summary unavailable — Not logged in · retry in 10s" and queue.child is None
        queue.ready = 0
        queue.tick()
        monkeypatch.setattr(lucy_log_summary.time, "monotonic", lambda real=lucy_log_summary.time.monotonic: real()+91)
        queue.tick()
        assert calls[1][2].cancelled == 1 and queue.status == "Claude timed out · retry in 20s"
        queue.ready = 0
        queue.tick()
        queue.tick()
        assert queue.pending == 0 and queue.overview == "#1–1  ok" and queue.history[-1].text == "joined"
    finally:
        queue.close()


def test_log_summary_payload_fits_its_cap(monkeypatch, no_cli):
    """The largest batch tick() builds (records up to 24000 bytes, plus a first record of up to `sample`'s 4096
    characters), escape-heavy or in 4-byte characters, stays under log_summary's max_in_bytes."""
    seen = []
    monkeypatch.setattr(lucy_log_summary.lucy_llm, "start", lambda name, prompt, payload, **k: seen.append(payload) or Call())
    cap = lucy_llm.profile("log_summary")["max_in_bytes"]
    for line in ('"\\'*3000, "\U0001F600"*6000, '"'*120, "x"*5000):   # 120 quotes: 200 records of 24000 raw bytes, escaped
        queue = Summaries()
        try:
            queue.add([line]*400)
            queue.ready = 0
            queue.tick()
            n = len(seen[-1].encode())+len(lucy_log_summary.PROMPT.encode())
            assert n <= cap, (line[:4], n)
        finally:
            queue.close()


if __name__ == "__main__":
    unittest.main()
