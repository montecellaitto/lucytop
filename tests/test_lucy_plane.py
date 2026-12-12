import os
import sqlite3
from concurrent.futures import wait
import threading
import tempfile
import time
import unittest
from unittest.mock import patch

import lucy_config
import lucy_metrics as m
import lucy_overview
import lucy_plane
import lucy_store as store

HOST = "testhost"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class PlaneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.dict(os.environ, HOME=self.tmp.name)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(store, "local_host", lambda: HOST)
        p.start()
        self.addCleanup(p.stop)
        self.spawn = patch.object(lucy_plane, "spawn_collector")
        self.spawned = self.spawn.start()
        self.addCleanup(self.spawn.stop)
        self.clock = Clock()

    def seed(self, name="cpu", rows=(("CPU", "5%"),), interval=2):
        with store.connect() as db:
            store.write(db, HOST, name, list(rows), interval)

    def make(self, jobs=(m.cpu,)):
        s = lucy_plane.StoreSamples(jobs, "home", HOST, clock=self.clock, wall=time.time)
        self.addCleanup(s.pool.shutdown, wait=True)  # no store I/O may outlive the test's HOME
        return s

    def sync(self, s):
        """Tick, let the pooled store cycle finish, tick again to swap its result in."""
        s.tick()
        if s.pending is not None:
            wait([s.pending])
        s.tick()

    def test_store_samples_rows_match_store(self):
        self.seed()
        s = self.make()
        self.assertEqual(s.rows(m.cpu), [("cpu", "Sampling…")])
        self.clock.t += 1
        self.sync(s)
        self.assertEqual(s.rows(m.cpu), [("CPU", "5%")])
        self.assertEqual(s.rows(m.memory), [("memory", "Sampling…")])
        self.assertIsInstance(s.values[m.cpu][0], tuple)

    def test_store_samples_registers_demand(self):
        s = self.make((m.cpu, m.memory))
        self.sync(s)
        with store.connect() as db:
            self.assertEqual(store.wanted(db, HOST, time.time()), {"cpu", "memory"})

    def test_refresh_clear_sets_flag(self):
        s = self.make()
        s.due.clear()
        s.pool.shutdown(wait=True)
        with store.connect() as db:
            self.assertTrue(store.take_refresh(db, HOST))

    def test_store_samples_spawns_when_dead(self):
        s = self.make()
        self.sync(s)
        self.spawned.assert_not_called()
        self.clock.t += lucy_config.get("collector.start_grace") + 1
        self.sync(s)
        self.assertEqual(self.spawned.call_count, 1)
        self.clock.t += 10
        self.sync(s)
        self.assertEqual(self.spawned.call_count, 1)
        self.clock.t += 30
        self.sync(s)
        self.assertEqual(self.spawned.call_count, 2)

    def test_no_spawn_when_alive(self):
        with store.connect() as db:
            store.beat(db, HOST, 1, "service")
        s = self.make()
        self.sync(s)
        self.clock.t += 100
        with patch.object(store, "alive", return_value=True):
            self.sync(s)
        self.spawned.assert_not_called()

    def test_store_samples_survives_locked_db(self):
        self.seed()
        s = self.make()
        self.clock.t += 1
        self.sync(s)
        self.clock.t += 1
        with patch.object(store, "read", side_effect=sqlite3.OperationalError("database is locked")):
            self.sync(s)
        self.assertEqual(s.rows(m.cpu), [("CPU", "5%")])

    def test_values_identity_stable_until_reading_changes(self):
        self.seed("docker", [("Context", "x")])
        s = self.make((m.docker,))
        self.clock.t += 1
        self.sync(s)
        first = s.values[m.docker]
        self.clock.t += 1
        self.sync(s)
        self.assertIs(s.values[m.docker], first)
        time.sleep(.01)
        self.seed("docker", [("Context", "y")])
        self.clock.t += 1
        self.sync(s)
        self.assertIsNot(s.values[m.docker], first)
        self.assertEqual(s.rows(m.docker), [("Context", "y")])

    def test_unchanged_reading_is_decoded_once(self):
        self.seed("docker", [("Context", "x")])
        s = self.make((m.docker,))
        with patch.object(store, "decode", wraps=store.decode) as decode:
            for _ in range(4):
                self.clock.t += 1
                self.sync(s)
        self.assertEqual(decode.call_count, 1)
        self.assertEqual(s.rows(m.docker), [("Context", "x")])

    def test_exit_seen_and_exit_log_included(self):
        self.seed("system_jobs", [("a", "b")])
        self.seed("workloads", [("Processes", "1")])
        rows = store.ExitRows([("e", "1")])
        rows.exit_seen = {("lbl", 1): "t"}
        with store.connect() as db:
            store.write(db, HOST, "exit_log", rows, 300)
        s = self.make((m.system_jobs, m.workloads))
        self.clock.t += 1
        self.sync(s)
        self.assertEqual(s.exit_seen, {("lbl", 1): "t"})
        self.assertEqual(list(s.values[m.exit_log]), [("e", "1")])

    def test_age_and_stale(self):
        self.seed()
        s = self.make()
        self.assertIsNone(s.age(m.cpu))
        self.clock.t += 1
        self.sync(s)
        self.assertLess(s.age(m.cpu), 5)
        self.assertFalse(s.stale(m.cpu))
        s.wall = lambda: time.time()+500
        self.assertTrue(s.stale(m.cpu))

    def test_fetch_collects_missing_once(self):
        got = {"cpu": store.Reading("cpu", [("CPU", "1%")], 1, 2, None, "reader")}
        with patch("lucy_collector.collect_once", return_value=got) as once, \
             patch.object(store, "alive", return_value=False):
            out = lucy_plane.fetch([m.cpu], host=HOST)
            once.assert_called_once()
            self.assertEqual(once.call_args[0][0], ["cpu"])
        self.assertIn(m.cpu, out)
        self.seed()
        with patch("lucy_collector.collect_once") as once:
            out = lucy_plane.fetch([m.cpu], host=HOST)
            once.assert_not_called()
            self.assertEqual(out[m.cpu].rows, [["CPU", "5%"]])
            lucy_plane.fetch([m.cpu], fresh=True, host=HOST)
            once.assert_called_once()

    def test_fetch_collect_false_never_runs_jobs(self):
        with patch("lucy_collector.collect_once") as once, patch.object(store, "alive", return_value=False):
            self.assertEqual(lucy_plane.fetch([m.cpu], host=HOST, collect=False), {})
            self.seed()
            out = lucy_plane.fetch([m.cpu], fresh=True, host=HOST, collect=False)
            once.assert_not_called()
        self.assertEqual(out[m.cpu].rows, [["CPU", "5%"]])

    def test_tick_never_blocks_on_the_store(self):
        self.seed()
        s = self.make()
        self.sync(s)
        gate = threading.Event()
        self.addCleanup(gate.set)
        real = store.read
        with patch.object(store, "read", lambda *a: gate.wait(5) and real(*a)):
            self.clock.t += 1
            t0 = time.monotonic()
            s.tick()
            s.tick()
            s.due.clear()
            self.assertLess(time.monotonic()-t0, .1)
            self.assertEqual(s.rows(m.cpu), [("CPU", "5%")])
            self.assertIsNotNone(s.pending)
            gate.set()
            wait([s.pending])

    def test_throttle_ignores_wall_clock_steps(self):
        s = self.make()
        s.wall = lambda: 0.0
        self.sync(s)
        self.clock.t += 1
        s.tick()
        self.assertIsNotNone(s.pending)

    def test_stale_note_format(self):
        class Fake:
            def __init__(self, ages):
                self.ages, self.jobs = ages, {m.cpu: 2, m.memory: 2}

            def age(self, job):
                return self.ages.get(job)

            def stale(self, job):
                return self.ages.get(job, 0) > 4
        self.assertEqual(lucy_overview.stale_note(Fake({m.cpu: 40}), [m.cpu]), " · 40s old")
        self.assertEqual(lucy_overview.stale_note(Fake({m.cpu: 40, m.memory: 200}), [m.cpu, m.memory]), " · 3m old")
        self.assertEqual(lucy_overview.stale_note(Fake({m.cpu: 1}), [m.cpu]), "")
        self.assertEqual(lucy_overview.stale_note(m.Samples([m.cpu]), [m.cpu]), "")

    def test_overview_uses_store_samples_by_config(self):
        self.assertIs(lucy_overview.samples_class("store"), lucy_plane.StoreSamples)
        self.assertIs(lucy_overview.samples_class("local"), m.Samples)


if __name__ == "__main__":
    unittest.main()
