import json
import unittest
from unittest.mock import patch

import pytest

import os
import threading
import time

import lucytop.core.config as lucy_config
import lucytop.llm.gateway as lucy_llm
import lucytop.lucy.log_summary as lucy_log_summary
import lucytop.plane.bus as lucy_bus
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as tasks
from lucytop.lucy.log_summary import Entry, Summaries, attention, fold

SECRET = "ghp_" + "a"*36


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


# The Live summary is the log_summary task's result: the pane publishes logs.batch and never calls a model itself.

@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


@pytest.fixture
def summaries():
    s = Summaries()
    yield s
    s.close()


def beat(db):
    lucy_store.beat(db, lucy_store.local_host(), os.getpid(), "tasks")


def batches(db):
    return [e["payload"] for e in lucy_bus.events_since(db, 0, ["logs.batch"])]


class FakeCall:
    def __init__(self, result):
        self.result = result

    def poll(self):
        return self.result

    def cancel(self):
        pass


def test_logs_publishes_batches_no_child(db, summaries, settings):
    assert not hasattr(lucy_log_summary, "lucy_llm") and "claude_args" not in vars(lucy_log_summary)
    beat(db)
    now = time.time()
    summaries.add(["wifi joined", "  ", "login token=" + SECRET])
    summaries.apply(summaries.sync(db, now))
    assert [l["id"] for l in batches(db)[0]["lines"]] == [1, 2] and "ghp_" not in json.dumps(batches(db))
    summaries.add(["dns timeout"])
    summaries.apply(summaries.sync(db, now+1))   # within log_summary.min_interval: nothing new
    assert len(batches(db)) == 1 and summaries.pending == 1
    settings(log_summary__batch_bytes=200)
    summaries.add(["x"*40]*9)
    summaries.apply(summaries.sync(db, now+lucy_config.get("log_summary.min_interval")))
    second = batches(db)[1]
    assert len(json.dumps(second)) <= 200 and second["lines"][0] == {"id": 3, "text": "dns timeout"}
    assert second["pending"] == 10-len(second["lines"]) == summaries.pending
    summaries.toggle()   # off: the queue is dropped and nothing is published
    assert summaries.pending == 0 and summaries.status == "Live summary off"


def test_one_oversized_line_is_cut_to_fit(db, summaries, settings):
    beat(db)
    settings(log_summary__batch_bytes=300)
    summaries.add(["\U0001F600"*2000])
    summaries.apply(summaries.sync(db, time.time()))
    (got,) = batches(db)
    assert len(json.dumps(got)) <= 300 and got["lines"][0]["text"].startswith("\U0001F600") and got["pending"] == 0


def test_live_summary_reads_task_result_with_age(db, summaries, monkeypatch, tmp_path):
    beat(db)
    now = time.time()
    summaries.add(["dns query timed out", "dns resolved"])
    summaries.apply(summaries.sync(db, now))
    sent = []
    body = {"overview": "Resolver recovered.", "entries": [
        {"kind": "anomaly", "component": "resolver", "state": "FAIL", "text": "Query timed out", "evidence": [1]},
        {"kind": "event", "component": "resolver", "state": "RECOVER", "text": "Resolved", "evidence": [2]},
        {"kind": "event", "component": "x", "state": "INFO", "text": "foreign", "evidence": [99]}]}

    def start(d, run, prompt, payload):
        sent.append(json.loads(payload))
        return FakeCall(lucy_llm.Result(json.dumps(body), {"in_bytes": 1, "out_bytes": 1, "truncated": False},
                                        "claude", None, 5, "ok", ""))
    monkeypatch.setattr(tasks, "_start", start)
    runner = tasks.Runner(lucy_store.local_host(), clock=lambda: now)
    for _ in range(2):
        events = lucy_bus.events_since(db, runner.cursor, ["*"])
        runner.cursor = events[-1]["id"] if events else runner.cursor
        runner.step(db, events, now)
    assert sent[0]["input"] == batches(db) and tasks.result(db, "log_summary")["body"]["overview"] == "Resolver recovered."
    summaries.apply(summaries.sync(db, now+5))
    assert summaries.overview == "#1–2  Resolver recovered."
    assert [(e.kind, e.state, e.refs) for e in summaries.history] == [("anomaly", "FAIL", {1}), ("event", "RECOVER", {2}),
                                                                       ("warning", "WARN", set())]
    assert "evidence" in summaries.history[-1].text
    assert summaries.age(now+125) == "updated 2m ago" and summaries.status == "Collecting"
    summaries.apply(summaries.sync(db, now+6))   # the same result again adds nothing
    assert len(summaries.history) == 3
    fresh = Summaries()   # a new pane shows the newest result with its age, never another pane's evidence
    try:
        fresh.apply(fresh.sync(db, now+30))
        assert fresh.overview == "Resolver recovered." and not fresh.history and fresh.age(now+30) == "updated 30s ago"
    finally:
        fresh.close()


def answer(db, monkeypatch, body, now):
    """The task runner (scripted gateway) answers the newest logs.batch with body."""
    monkeypatch.setattr(tasks, "_start", lambda d, run, prompt, payload: FakeCall(lucy_llm.Result(
        json.dumps(body), {"in_bytes": 1, "out_bytes": 1, "truncated": False}, "claude", None, 5, "ok", "")))
    runner = tasks.Runner(lucy_store.local_host(), clock=lambda: now)
    runner.cursor = db.execute("SELECT COALESCE(MAX(id),0)-1 FROM events WHERE topic='logs.batch'").fetchone()[0]
    for _ in range(2):
        events = lucy_bus.events_since(db, runner.cursor, ["*"])
        runner.cursor = events[-1]["id"] if events else runner.cursor
        runner.step(db, events, now)


def test_contiguous_batches_merge_into_one_entry(db, summaries, monkeypatch, settings):
    settings(tasks__log_summary__min_interval_seconds=0)   # this test drives one run per batch
    beat(db)
    now = time.time()
    for n, line in enumerate(("one", "two"), 1):
        summaries.add([line])
        summaries.apply(summaries.sync(db, now))
        answer(db, monkeypatch, {"overview": line, "entries": [{"kind": "event", "component": "wifi", "state": "CHANGE",
                                                                "text": "roam", "evidence": [n]}]}, now+n)
        summaries.apply(summaries.sync(db, now+n))
        now += lucy_config.get("log_summary.min_interval")
    assert len(summaries.history) == 1 and (summaries.history[0].refs, summaries.history[0].count) == ({1, 2}, 2)


def test_live_summary_says_runner_off(db, summaries):
    summaries.add(["wifi joined"])
    summaries.apply(summaries.sync(db, time.time()))
    assert summaries.status == "Live summary off — the task runner isn't running" and not batches(db)
    beat(db)
    lucy_pause.on(db, "cli")
    summaries.apply(summaries.sync(db, time.time()))
    assert summaries.status == "paused (F12)" and not batches(db) and summaries.pending == 1
    lucy_pause.off(db, "cli")
    summaries.apply(summaries.sync(db, time.time()))
    assert len(batches(db)) == 1 and summaries.status.startswith("Queued")


def test_tick_never_waits_on_the_store(summaries, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(Summaries, "sync", lambda self, db, now: gate.wait(5) and {})
    began = time.monotonic()
    summaries.tick()
    summaries.tick()
    assert time.monotonic()-began < .5
    gate.set()


def test_log_summary_payload_fits_its_cap(db, summaries):
    """The largest batch the pane publishes (log_summary.batch_bytes, escape-heavy or 4-byte characters), sent by the
    runner with the task's prompt, stays under log_summary's max_in_bytes."""
    beat(db)
    cap = lucy_llm.profile("log_summary")["max_in_bytes"]
    prompt = lucy_config.prompt_layers(tasks.definitions()["log_summary"]["prompt"])["effective"]
    for n, line in enumerate(('"\\\\'*3000, "\U0001F600"*6000, '"'*120, "x"*5000)):
        summaries.add([line]*400)
        summaries.apply(summaries.sync(db, time.time()+n*3600))
        payload = json.dumps({"context": {}, "input": [batches(db)[-1]], "messages": []}, ensure_ascii=False)
        assert len(prompt.encode())+len(payload.encode()) <= cap, (line[:4], len(payload))


def test_prompt_names_every_payload_key(db, summaries):
    beat(db)
    summaries.add(["wifi joined"])
    summaries.apply(summaries.sync(db, time.time()))
    prompt = lucy_config.prompt_layers(tasks.definitions()["log_summary"]["prompt"])["effective"]
    for key in ("context", "input", "messages", *batches(db)[0], *batches(db)[0]["lines"][0]):
        assert key in prompt, key


class FakeStream:
    """LogStream's surface: lines handed out once each, never a child process."""
    def __init__(self, *lines):
        self.lines, self.closed = list(lines), False

    def read(self):
        got, self.lines = self.lines, []
        return got

    def close(self):
        self.closed = True


def test_logs_batch_published_without_pane(db, monkeypatch, settings):
    """The collector's Publisher reads the system log and publishes logs.batch (source collector) with no Logs pane;
    a pane open meanwhile only follows (one publisher), and shows the summary with its evidence from those batches."""
    import lucytop.knowledge.mind.thoughts as lucy_thoughts
    import lucytop.plane.collector as lucy_collector
    import lucytop.plane.summary as lucy_summary
    settings(tasks__log_summary__min_interval_seconds=0)
    beat(db)
    lucy_store.beat(db, lucy_store.local_host(), os.getpid(), "all")   # the collector that runs the Publisher
    now = time.time()
    publisher = lucy_log_summary.Publisher(threading.Event(), FakeStream("dns query timed out", "  ", "token=" + SECRET))
    try:
        publisher.step(now)
    finally:
        publisher.summaries.close()
    (got,) = lucy_bus.events_since(db, 0, ["logs.batch"])
    assert got["source"] == "collector" and [l["id"] for l in got["payload"]["lines"]] == [1, 2]
    assert "ghp_" not in json.dumps(got["payload"])
    pane = Summaries()   # an old Logs pane: the collector publishes, so it never does
    try:
        pane.add(["pane line"])
        pane.apply(pane.sync(db, now+lucy_config.get("log_summary.min_interval")))
        assert pane.follow and pane.pending == 0 and len(batches(db)) == 1
        answer(db, monkeypatch, {"overview": "Resolver timed out.", "entries": [
            {"kind": "anomaly", "component": "resolver", "state": "FAIL", "text": "Query timed out", "evidence": [1]}]}, now+1)
        pane.apply(pane.sync(db, now+2))
        assert pane.overview == "#1–2  Resolver timed out." and pane.raw[1] == "dns query timed out"
        assert [(e.state, e.refs) for e in pane.history] == [("FAIL", {1})]
    finally:
        pane.close()
    zoom = Summaries(publish=False)   # the Home zoom opens later: the summary and its history at once
    try:
        zoom.apply(zoom.sync(db, now+3))
        assert zoom.follow and [(e.state, e.refs) for e in zoom.history] == [("FAIL", {1})]
    finally:
        zoom.close()
    restarted = lucy_log_summary.Publisher(threading.Event(), FakeStream("next"))
    try:   # line ids go on after a collector restart
        restarted.step(now+400)
        assert batches(db)[-1]["lines"][0]["id"] == 3
    finally:
        restarted.summaries.close()
    # Lucy and Luke read it: the summary section logs; the thought stream has the task's note (journal source task)
    text = lucy_summary.render(db, lucy_store.local_host(), lucy_summary.load_spec(), time.time())["logs"].text
    assert "Resolver timed out." in text and "FAIL resolver: Query timed out" in text
    note = db.execute("SELECT text, refs FROM journal WHERE source='task' AND kind='finding'").fetchall()
    assert len(note) == 1 and "Resolver timed out." in note[0][0] and json.loads(note[0][1])["from"] == "task"
    assert any("Resolver timed out." in line for line in lucy_thoughts.thoughts(0))
    # the collector of scope all/service starts it; others never do
    started = []
    monkeypatch.setattr(lucy_collector, "start_logs", lambda stop: started.append(stop) or "publisher")
    assert lucy_collector.Collector("h", {}, "all")._logs(threading.Event()) == "publisher"
    assert lucy_collector.Collector("h", {}, "interactive")._logs(threading.Event()) is None and len(started) == 1


if __name__ == "__main__":
    unittest.main()
