"""The librarian's readable collector lines for the Bus chat (knowledge/digest.py; owner: "the collector announces on bus
but librarian writes summaries and raw is not really shown"): rule-based from narratives.yaml, one line per window,
never a model; the optional model line only from a done collector_digest run, and only when switched on."""
import json

import pytest

import lucytop.knowledge.digest as lucy_digest
import lucytop.plane.store as store

HOST = "h"


def published(db, topic="librarian.summary"):
    return [json.loads(p) for (p,) in db.execute("SELECT payload FROM events WHERE topic=? ORDER BY id", (topic,))]


CASES = {
    # changes rows (job, kind, label), events (topic, payload) -> the line (None: nothing said)
    "ports and docker": ([("workloads", "added", "Listening · postgres (412)"), ("workloads", "added", "Listening · node (77)"),
                          ("docker", "changed", "Container · web"), ("docker", "changed", "Container · db")],
                         [("state.changed.workloads", {"count": 2}), ("state.changed.docker", {"count": 2})],
                         "2 listeners opened by postgres and node · docker changed 2 containers (web and db)"),
    "generic job and topics": ([("volumes", "removed", "Backup")], [("state.changed.volumes", {"count": 1}),
                               ("logs.batch", {"lines": []}), ("logs.batch", {"lines": []})],
                               "2 batches of new system log lines · volumes: 1 gone (Backup)"),
    "names capped": ([("apps", "added", f"App{i}") for i in range(5)], [("state.changed.apps", {"count": 5})],
                     "apps: 5 new (App0, App1, App2 and 2 more)"),
    "baseline and skipped job say nothing": ([("cpu", "changed", "CPU")], [("state.changed.cpu", {"count": 1}),
                                             ("state.changed.gpu", {"count": 0, "baseline": True})], None),
    "unknown topic says nothing": ([], [("store.weird", {"x": 1})], None),
}


@pytest.mark.parametrize("case", CASES)
def test_window_becomes_one_readable_line(case, settings):
    settings(bus__summary__skip_jobs=["cpu"], bus__summary__window_seconds=30)
    rows, events, want = CASES[case]
    clock = [1000.0]
    d = lucy_digest.Digest(HOST, clock=lambda: clock[0])
    with store.connect() as db:
        db.executemany("INSERT INTO changes VALUES(?,?,?,?,?,?,?)", [(HOST, j, 999.0, k, l, None, "v") for j, k, l in rows])
        db.execute("INSERT INTO changes VALUES(?,?,?,?,?,?,?)", ("other-host", "workloads", 999.0, "added", "Listening · x", None, "v"))
        for topic, payload in events:
            d.add({"topic": topic, "payload": payload, "at": 1000.0})
        assert not d.due()
        clock[0] = 1030.0
        assert d.due() or want is None
        assert d.flush(db) == want
        got = published(db)
        assert got == ([] if want is None else [{"text": want, "parts": want.split(" · "), "events": len(events)}])
        assert d.flush(db) is None and len(published(db)) == len(got)   # a window is said once
        assert db.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0] == 0   # never a model


@pytest.mark.parametrize("switch, state, run, said", [(False, "done", "r1", None), (True, "failed", "r1", None),
                                                      (True, "done", "r2", None), (True, "done", "r1", "postgres is listening")])
def test_model_line_only_when_switched_on_and_done(switch, state, run, said, settings):
    settings(bus__summary__model=switch)
    d = lucy_digest.Digest(HOST)
    with store.connect() as db:
        db.execute("INSERT INTO task_results VALUES(?,?,?,?)", ("collector_digest", "r1", 1.0, json.dumps({"line": "postgres is listening"})))
        got = d.add({"topic": "task.finished", "payload": {"name": "collector_digest", "state": state, "run": run}})
        assert d.pending == []                                            # a task event never enters a window
        text = d.publish_model(db, got[1]) if got else None
        assert text == said and len(published(db, "librarian.summary.model")) == (1 if said else 0)
