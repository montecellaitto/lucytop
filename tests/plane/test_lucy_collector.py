import os
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

import pytest

import lucytop.plane.collector as collector
import lucytop.core.config as lucy_config
import lucytop.plane.store as store
from concurrent.futures import wait

HOST = "testhost"


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.dict(os.environ, HOME=self.tmp.name)
        p.start()
        self.addCleanup(p.stop)
        self.clock = Clock()
        # A summary rebuild runs on the pool and could outlive the test (and its HOME); tests/test_lucy_summary.py covers it.
        import lucytop.plane.summary as lucy_summary
        p = patch.object(lucy_summary, "build", lambda *a, **k: None)
        p.start()
        self.addCleanup(p.stop)

    def make(self, jobs, scope="all"):
        c = collector.Collector(HOST, jobs, scope, clock=self.clock)
        c.settle = 2.0
        self.addCleanup(c.pool.shutdown, wait=False, cancel_futures=True)
        self.addCleanup(c.close)
        self.addCleanup(lambda: c.pruning is not None and wait([c.pruning], timeout=10))  # the pass on the pool, before HOME goes
        self.addCleanup(lambda: c.marking is not None and wait([c.marking], timeout=10))  # the marks refresh opens the store too
        return c

    def want(self, *names):
        with store.connect() as db:
            store.want(db, "t", HOST, names, 1000)

    def test_collector_change_reference(self):
        import json,lucytop.plane.journal as lucy_journal
        rows = {"n": [("a", "1"), ("b", "1")]}
        c = self.make({"network": (lambda: rows["n"], 15), "quiet": (lambda: [("q", "1")], 15)})
        def entries():
            with store.connect() as db:
                return db.execute("SELECT source, kind, text, refs FROM journal").fetchall()
        for t in (0, 301):   # baseline, then the same reading: no change rows, no entry
            self.clock.t = t
            c.step()
        self.assertEqual(entries(), [])
        rows["n"] = [("a", "2"), ("b", "2")]
        self.clock.t = 602
        c.step()
        got = entries()
        self.assertEqual([(r["source"], r["kind"], r["text"]) for r in got], [("collector", "finding", "changes: network 2")])
        refs = json.loads(got[0]["refs"])
        self.assertEqual(refs["jobs"], {"network": 2})
        self.assertEqual((refs["since"], refs["until"]), (301, 602))
        self.clock.t = 903
        c.step()
        self.assertEqual(len(entries()), 1)

    def test_watched_job_runs_at_interval(self):
        c = self.make({"cpu": (lambda: [("cpu", "1")], 2)})
        self.want("cpu")
        ran = []
        for t in (0, 1, 2.1):
            self.clock.t = t
            ran.append(c.step())
        self.assertEqual(ran, [["cpu"], [], ["cpu"]])

    def test_unwatched_metric_skipped_state_uses_floor(self):
        c = self.make({"cpu": (lambda: [("cpu", "1")], 2), "storage": (lambda: [("s", "1")], 15)})
        ran = []
        for t in (0, 100, 299, 301):
            self.clock.t = t
            ran.append(c.step())
        self.assertEqual(ran, [["storage"], [], [], ["storage"]])
        with store.connect() as db:
            self.assertNotIn("cpu", store.read(db, HOST, ["cpu"]))

    def test_on_demand_job_runs_only_when_watched(self):
        real = lucy_config.get
        with patch.object(lucy_config, "get", lambda k, *a: ["heavy"] if k == "collector.on_demand" else real(k, *a)):
            for scope in ("all", "service"):
                c = self.make({"heavy": (lambda: [("h", "1")], 2), "storage": (lambda: [("s", "1")], 15)}, scope)
                self.clock.t = 0
                self.assertEqual(c.step(), ["storage"])  # unwatched: the heavy job never runs, not even once
                self.clock.t = 400
                self.assertEqual(c.step(), ["storage"])
                self.want("heavy")
                self.clock.t = 401
                self.assertEqual(c.step(), ["heavy"])
                self.clock.t = 403
                self.assertEqual(c.step(), ["heavy"])  # watched: its own interval
                with store.connect() as db:
                    db.execute("DELETE FROM demand")
                    db.commit()
                self.clock.t = 1000
                self.assertEqual(c.step(), ["storage"])  # demand lapsed: back to never

    def test_refresh_forces_all_due(self):
        c = self.make({"storage": (lambda: [("s", "1")], 15)})
        self.assertEqual(c.step(), ["storage"])
        self.clock.t = 1
        self.assertEqual(c.step(), [])
        with store.connect() as db:
            store.want_now(db, HOST)
        self.clock.t = 2
        self.assertEqual(c.step(), ["storage"])

    def test_steps_reuse_one_connection(self):
        c = self.make({"cpu": (lambda: [("cpu", "1")], 2), "storage": (lambda: [("s", "1")], 15)})
        self.want("cpu")
        c.last_prune = c.last_check = float("inf")  # the retention pass opens its own connection on the pool (tested apart)
        with patch.object(store, "open_db", wraps=store.open_db) as opened, \
                patch.object(collector.lucy_statusline, "refresh", lambda *a: None):   # so do the tmux marks (test_statusline)
            self.assertEqual(sorted(c.step()), ["cpu", "storage"])
            for t in (1, 2.1, 3):
                self.clock.t = t
                c.step()
            self.assertEqual(opened.call_count, 1)
            with store.connect() as db:
                self.assertEqual(store.read(db, HOST, ["cpu"])["cpu"].rows, [["cpu", "1"]])
            for ext in ("", "-wal", "-shm"):  # a replaced store is reopened, not written blind
                store.path().with_name(store.path().name+ext).unlink(missing_ok=True)
            self.want("cpu")
            self.clock.t, before = 5, opened.call_count
            self.assertEqual(c.step(), ["cpu"])
            self.assertEqual(opened.call_count, before+1)
        with store.connect() as db:
            self.assertIn("cpu", store.read(db, HOST, ["cpu"]))

    def test_job_exception_becomes_error_reading(self):
        def boom():
            raise RuntimeError("bad thing")
        c = self.make({"storage": (boom, 15)})
        self.assertEqual(c.step(), ["storage"])
        with store.connect() as db:
            r = store.read(db, HOST, ["storage"])["storage"]
        self.assertEqual(r.error, "bad thing")
        self.assertEqual(r.rows, [["storage", "bad thing"]])

    def test_hung_job_does_not_block_others(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        c = self.make({"a": (gate.wait, 1), "b": (lambda: [("b", "1")], 1)})
        c.settle = 0.3
        self.want("a", "b")
        written = []
        for t in (0, 1.1, 2.2, 3):
            self.clock.t = t
            written += c.step()
        self.assertGreaterEqual(written.count("b"), 2)
        self.assertNotIn("a", written)

    def test_exit_log_follows_workloads(self):
        import lucytop.jobs.metrics as lucy_metrics
        seen = {}

        def system_jobs():
            return [("s", "1")]

        def workloads():
            rows = lucy_metrics.WorkloadRows()
            rows.extend([("Nonzero exits", "1"), ("Last exit 3", "svc")])
            return rows
        with patch.object(lucy_metrics, "exit_log", lambda: [("Exit event", ("svc", 3, "x"))]):
            c = self.make({"system_jobs": (system_jobs, 5), "workloads": (workloads, 2)})
            self.want("workloads", "system_jobs")
            ran = c.step()
            self.assertIn("workloads", ran)
            self.assertEqual(list(c.exit_seen), [("svc", 3)])
            self.clock.t = 1
            self.assertIn("exit_log", c.step())
            with store.connect() as db:
                r = store.read(db, HOST, ["exit_log"])["exit_log"]
            self.assertIsInstance(r.rows, store.ExitRows)
            self.assertEqual(list(r.rows.exit_seen), [("svc", 3)])
            import lucytop.ui.services as lucy_services
            tables = list(lucy_services.tables([("Last exit 3", "svc")], seen=r.rows.exit_seen))
            flat = str(tables)
            self.assertIn("First seen", flat)
            c2 = self.make({"system_jobs": (system_jobs, 5), "workloads": (workloads, 2)})
            c2.step()
            self.assertEqual(list(c2.exit_seen), [("svc", 3)])

    def test_second_collector_exits_on_lock(self):
        held = collector.lock("all")
        self.assertIsNotNone(held)
        self.addCleanup(held.close)
        self.assertIsNone(collector.lock("all"))
        self.assertEqual(collector.main(["run"]), 0)
        with store.connect() as db:
            self.assertFalse(store.alive(db, store.local_host(), 60))

    def test_service_and_all_share_one_lock(self):
        held = collector.lock("all")
        self.addCleanup(held.close)
        self.assertIsNone(collector.lock("service"))
        other = collector.lock("interactive")
        self.assertIsNotNone(other)
        other.close()

    def test_service_waits_for_lock_without_heartbeat(self):
        held = collector.lock("all")
        self.addCleanup(held.close)
        pauses = []
        self.assertEqual(collector.main(["run", "--scope", "service"], sleep=pauses.append, tries=3), 0)
        self.assertEqual(pauses, [5.0]*3)
        with store.connect() as db:
            self.assertFalse(store.alive(db, store.local_host(), 60))
        self.assertEqual(collector.main(["run", "--scope", "all"], sleep=pauses.append, tries=3), 0)
        self.assertEqual(len(pauses), 3)

    def test_service_takes_over_when_lock_frees(self):
        held = collector.lock("all")
        ran = []
        class Fake:
            def __init__(self, host, jobs, scope):
                self.scope = scope
            def run(self, stop):
                ran.append(self.scope)
        with patch.object(collector, "Collector", Fake):
            self.assertEqual(collector.main(["run", "--scope", "service"], sleep=lambda s: held.close(), tries=3), 0)
        self.assertEqual(ran, ["service"])

    def test_viewer_collector_lives_only_while_demand_does(self):
        """Off with LucyTop open, then LucyTop exits: the viewers' demand expires and a non-service collector leaves."""
        ttl = float(lucy_config.get("collector.demand_ttl"))
        for scope in ("all", "interactive", "service"):
            self.clock.t = time.time()
            c = self.make({"storage": (lambda: [("s", "1")], 15)}, scope)
            with store.connect() as db:
                store.want(db, "home", HOST, ["storage"], ttl)
            c.step()
            self.assertFalse(c.idle(), scope)
            self.clock.t += 3*ttl-1  # demand expired at +ttl; still inside 3 x demand_ttl of the last live demand
            c.step()
            self.assertFalse(c.idle(), scope)
            self.clock.t += 2
            c.step()
            self.assertEqual(c.idle(), scope != "service", scope)

    def test_failing_store_does_not_make_a_viewer_collector_leave(self):
        """Demand freshness is tracked apart from step success: time the store could not be read is not quiet time,
        so a store that keeps failing never makes a viewer collector leave and respawn every 30 s."""
        import contextlib, io, sqlite3
        ttl = float(lucy_config.get("collector.demand_ttl"))
        quiet = float(lucy_config.get("collector.idle_ttls"))*ttl
        self.clock.t = time.time()
        c = self.make({"storage": (lambda: [("s", "1")], 15)})
        with store.connect() as db:
            store.want(db, "home", HOST, ["storage"], ttl)
        c.step()
        def broken(*a, **k):
            raise sqlite3.OperationalError("disk I/O error")
        err = io.StringIO()
        with patch.object(store, "beat_and_refresh", broken), contextlib.redirect_stderr(err):
            for _ in range(int(10*quiet)):
                self.clock.t += 1
                try:
                    c.step()
                except sqlite3.Error as exc:
                    c.report(exc)
                self.assertFalse(c.idle())
        self.assertEqual(len(err.getvalue().splitlines()), 1+int(10*quiet)//61)  # still masked and rate-limited
        # The store is back and no viewer wants anything: only quiet time observed from now on counts.
        self.clock.t += 1
        c.step()
        self.assertFalse(c.idle())
        self.clock.t += quiet+1
        c.step()
        self.assertTrue(c.idle())

    def test_idle_viewer_collector_run_returns(self):
        c = self.make({"storage": (lambda: [("s", "1")], 15)})
        self.clock.t += 3*float(lucy_config.get("collector.demand_ttl"))+1
        stop = threading.Event()
        self.addCleanup(stop.set)
        runner = threading.Thread(target=c.run, args=(stop,), daemon=True)
        runner.start()
        runner.join(3)
        self.assertFalse(runner.is_alive())

    @pytest.mark.slow
    def test_spawned_collector_yields_to_waiting_service(self):
        """A viewer-spawned `all` collector wins the lock, the viewers stop, and the waiting service takes over."""
        get, real, ran = lucy_config.get, collector.Collector, []

        def short(key, *a):
            return .2 if key == "collector.demand_ttl" else get(key, *a)

        def factory(host, jobs, scope):
            if scope == "service":
                ran.append("service")
                return types.SimpleNamespace(run=lambda stop: None)
            return real(host, jobs, scope)
        jobs = {"storage": (lambda: [("s", "1")], 15)}
        with patch.object(lucy_config, "get", short), patch.object(collector, "Collector", factory), \
             patch.object(collector, "default_jobs", lambda scope="all": jobs):
            viewer = threading.Thread(target=collector.main, args=(["run", "--scope", "all"],), daemon=True)
            viewer.start()
            for _ in range(60):
                with store.connect() as db:
                    if store.alive(db, store.local_host(), 60, "all"):
                        break
                time.sleep(.05)
            pauses = []
            service = threading.Thread(target=collector.main, args=(["run", "--scope", "service"],),
                                       kwargs={"sleep": lambda s: pauses.append(s) or time.sleep(.1), "tries": 100}, daemon=True)
            service.start()
            viewer.join(5)
            service.join(5)
        self.assertFalse(viewer.is_alive())
        self.assertFalse(service.is_alive())
        self.assertEqual(ran, ["service"])
        self.assertGreater(len(pauses), 0)

    def test_idle_steps_do_not_write(self):
        """Heartbeat every collector.beat_seconds and a refresh check in the same step; an idle step commits nothing."""
        c = self.make({"storage": (lambda: [("s", "1")], 15)})
        c.step()
        before = c.db.total_changes
        for t in (.5, 1, 1.5, 2):
            self.clock.t = t
            c.step()
        self.assertEqual(c.db.total_changes, before)
        self.clock.t = float(lucy_config.get("collector.beat_seconds"))+.1
        c.step()
        self.assertEqual(c.db.total_changes, before+1)
        with store.connect() as db:
            store.want_now(db, HOST)
        self.clock.t += .5
        self.assertEqual(c.step(), ["storage"])

    def test_step_errors_are_masked_and_rate_limited(self):
        import contextlib
        import io
        c = self.make({})
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            for t in (0, 10, 59):
                self.clock.t = t
                c.report(RuntimeError("db failed token=hunter2hunter2"))
            c.report(RuntimeError("another"))
            self.clock.t = 61
            c.report(RuntimeError("db failed token=hunter2hunter2"))
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertNotIn("hunter2", out.getvalue())

    def test_collect_once_writes_and_returns(self):
        jobs = {"storage": (lambda: [("s", "1")], 15)}
        with patch.object(collector, "default_jobs", lambda scope="all": jobs):
            got = collector.collect_once(["storage", "nope"], HOST)
        self.assertEqual(list(got), ["storage"])
        self.assertEqual(got["storage"].rows, [["s", "1"]])
        with store.connect() as db:
            self.assertIn("storage", store.read(db, HOST, ["storage"]))

    def test_collector_writes_kinds(self):
        c = self.make({"cpu": (lambda: [("CPU", "12%")], 2), "storage": (lambda: [("s", "1")], 15)})
        c.metric = {"cpu"}
        self.want("cpu")
        with patch.object(store, "write", wraps=store.write) as write, patch.object(c.rollup, "add", wraps=c.rollup.add) as add:
            self.assertEqual(sorted(c.step()), ["cpu", "storage"])
        kinds = {call.args[2]: call.kwargs["kind"] for call in write.call_args_list}
        self.assertEqual(kinds, {"cpu": "metric", "storage": "state"})
        self.assertEqual([call.args[:2] for call in add.call_args_list], [("cpu", [("CPU", "12%")])])
        self.clock.t = 120.0  # the next step flushes the closed minute
        c.step()
        with store.connect() as db:
            self.assertEqual([tuple(r) for r in db.execute("SELECT job, label, minute, avg FROM metrics")], [("cpu", "CPU", 0, 12.0)])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM history WHERE job='storage'").fetchone()[0], 1)

    def test_rollup_skips_jobs_not_listed(self):
        """workloads is a metric job (no history) but its per-process rows are not rolled up."""
        self.assertNotIn("workloads", lucy_config.get("history.rollup"))
        rows = [("Program 4242", "/usr/bin/python3.11"), ("Program 4243", "/usr/bin/node 22")]
        c = self.make({"workloads": (lambda: rows, 2)})
        c.metric = {"workloads"}
        self.want("workloads")
        self.assertEqual(c.step(), ["workloads"])
        self.clock.t = 120.0
        c.step()
        with store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM metrics").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM history").fetchone()[0], 0)
            self.assertIn("workloads", store.read(db, HOST, ["workloads"]))

    def test_collector_prunes_on_its_cadence(self):
        """The retention + budget pass runs on the pool with its own connection, every prune_seconds, one at a time."""
        c = self.make({})
        with patch.object(store, "prune", return_value={"full": False, "evicted": {}}) as prune:
            for t in (0, 10, float(lucy_config.get("history.prune_seconds"))+1):
                self.clock.t = t
                c.step()
                if c.pruning is not None:
                    c.pruning.result(timeout=10)
        self.assertEqual(prune.call_count, 2)

    def test_collector_sweeps_episodes_on_its_cadence(self):
        import lucytop.plane.journal as lucy_journal
        c = self.make({})
        with patch.object(lucy_journal, "sweep", return_value=0) as sweep:
            for t in (0, 1, float(lucy_config.get("journal.sweep_seconds"))+1):
                self.clock.t = t
                c.step()
        self.assertEqual([call.args[1] for call in sweep.call_args_list], [0, float(lucy_config.get("journal.sweep_seconds"))+1])

    def test_collector_passes_early_when_over_the_cap(self):
        c = self.make({})
        with patch.object(store, "prune", return_value={"full": False, "evicted": {}}) as prune, \
             patch.object(store, "used_bytes", return_value=10**12):
            for t in (0, float(lucy_config.get("store.check_seconds"))+1):
                self.clock.t = t
                c.step()
                c.pruning.result(timeout=10)
        self.assertEqual(prune.call_count, 2)

    def test_eviction_logs_one_line(self):
        import contextlib
        import io
        c = self.make({})
        err = io.StringIO()
        with patch.object(store, "prune", return_value={"full": False, "evicted": {"history": 7, "events": 2}}), \
             contextlib.redirect_stderr(err):
            c.step()
            c.pruning.result(timeout=10)
            self.clock.t = 1
            c.step()
            self.clock.t = 2
            c.step()
        lines = [l for l in err.getvalue().splitlines() if "evicted" in l]
        self.assertEqual(lines, ["collector: store over its size budget, evicted history 7 · events 2"])

    def full_collector(self, cap):
        """A collector whose first pass found the store over cap (a big latest row, nothing evictable)."""
        c = self.make({"storage": (lambda: [("Disk", str(self.clock.t))], 2)})
        self.want("storage")
        with store.connect() as db:
            db.execute("INSERT INTO latest VALUES(?, 'big', 0, 0, ?, NULL, NULL, 'collector')", (HOST, "y"*400000))
            db.commit()
        c.step()
        c.pruning.result(timeout=10)
        self.clock.t = 1
        c.step()
        self.assertTrue(c.full)
        return c

    def history_rows(self):
        with store.connect() as db:
            return db.execute("SELECT COUNT(*) FROM history WHERE job='storage'").fetchone()[0]

    def test_raising_max_mb_clears_full_within_one_check(self):
        import contextlib
        import io
        real, cap = lucy_config.get, {"store.max_mb": 0.05}
        with patch.object(lucy_config, "get", lambda k, *a: cap[k] if k in cap else real(k, *a)), contextlib.redirect_stderr(io.StringIO()):
            c = self.full_collector(cap)
            cap["store.max_mb"] = 64
            self.clock.t = float(lucy_config.get("store.check_seconds"))+2
            before = self.history_rows()
            c.step()
            self.assertFalse(c.full)
            if c.pruning is not None:
                c.pruning.result(timeout=10)
            self.clock.t += 3
            c.step()
            self.assertGreater(self.history_rows(), before)
            with store.connect() as db:
                self.assertFalse(store.is_full(db))  # the pass started by the check refreshed the flag Control shows

    def test_control_prune_that_frees_space_resumes_within_one_check(self):
        import contextlib
        import io
        real, cap = lucy_config.get, {"store.max_mb": 0.3}   # above an empty store, below one with the big row
        with patch.object(lucy_config, "get", lambda k, *a: cap[k] if k in cap else real(k, *a)), contextlib.redirect_stderr(io.StringIO()):
            c = self.full_collector(cap)
            with store.connect() as db:  # the owner makes room, then Control p runs the pass
                db.execute("DELETE FROM latest WHERE job='big'")
                db.commit()
                self.assertFalse(store.prune(db, self.clock.t, source="control")["full"])
            self.clock.t = float(lucy_config.get("store.check_seconds"))+2
            before = self.history_rows()
            c.step()
            self.assertFalse(c.full)
            self.clock.t += 3
            c.step()
            self.assertGreater(self.history_rows(), before)

    def test_pass_prunes_lazy_databases(self):
        import lucytop.lazy.baseline as lazy_baseline
        c = self.make({})
        with patch.object(lazy_baseline, "prune", return_value={"catalog": {"deleted": 0, "evicted": 4, "used": 1}}) as lazy:
            c.step()
            got = c.pruning.result(timeout=10)
        self.assertEqual(lazy.call_count, 1)
        self.assertEqual(got["lazy"]["catalog"]["evicted"], 4)

    def test_budget_stops_history_when_nothing_evictable(self):
        """Over store.max_mb with nothing left to evict: latest is still written, history and rollups are not."""
        import contextlib
        import io
        real = lucy_config.get
        cap = {"store.max_mb": 0.05}
        value = ["1"]
        c = self.make({"storage": (lambda: [("Disk", value[0])], 2), "cpu": (lambda: [("CPU", value[0]+"%")], 2)})
        c.metric, c.rolled = {"cpu"}, {"cpu"}
        self.want("storage", "cpu")
        with store.connect() as db:
            db.execute("INSERT INTO latest VALUES(?, 'big', 0, 0, ?, NULL, NULL, 'collector')", (HOST, "y"*200000))
            db.commit()
        err = io.StringIO()
        with patch.object(lucy_config, "get", lambda k, *a: cap[k] if k in cap else real(k, *a)), contextlib.redirect_stderr(err):
            c.step()
            c.pruning.result(timeout=10)
            self.clock.t = 3
            value[0] = "2"
            c.step()
        self.assertTrue(c.full)
        self.assertIn("history and rollups stopped (store full)", err.getvalue())
        with store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM history WHERE job='storage'").fetchone()[0], 1)  # the first, before the pass
            self.assertEqual(store.read(db, HOST, ["storage"])["storage"].rows, [["Disk", "2"]])
        self.assertEqual(c.rollup.buckets, {})  # open minutes dropped, the new reading not added

    def test_collect_once_passes_kinds(self):
        jobs = {"storage": (lambda: [("s", "1")], 15), "cpu": (lambda: [("CPU", "1%")], 2)}
        with patch.object(collector, "default_jobs", lambda scope="all": jobs), \
             patch.object(store, "write", wraps=store.write) as write:
            collector.collect_once(["storage", "cpu"], HOST)
        metric = set(lucy_config.get("collector.metric"))
        self.assertEqual({c.args[2]: c.kwargs["kind"] for c in write.call_args_list},
                         {n: "metric" if n in metric else "state" for n in jobs})

    def test_default_jobs_scope(self):
        import lucytop.jobs.metrics as lucy_metrics
        names = {fn.__name__ for fn in lucy_metrics.JOBS}
        self.assertEqual(set(collector.default_jobs("all")), names)
        with patch.object(collector.lucy_config, "get", lambda key, *a: ["workloads"] if key == "collector.interactive" else None):
            self.assertNotIn("workloads", collector.default_jobs("service"))
            self.assertEqual(set(collector.default_jobs("interactive")), {"workloads"})


if __name__ == "__main__":
    unittest.main()
