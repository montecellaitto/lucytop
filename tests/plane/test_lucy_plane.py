import json
import os
import re
import sqlite3
from concurrent.futures import wait
import threading
import tempfile
import time
import unittest
from unittest.mock import patch

import pytest

import lucytop.core.config as lucy_config
import lucytop.jobs.metrics as m
import lucytop.ui.overview as lucy_overview
import lucytop.plane.readers as lucy_plane
import lucytop.plane.store as store

HOST = "testhost"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class PlaneBase(unittest.TestCase):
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
        import lucytop.plane.service as lucy_service
        self.service = {"installed": False, "loaded": False, "alive": False, "beat_age": None, "disabled": False}
        p = patch.object(lucy_service, "status", lambda *a, **k: dict(self.service))
        p.start()
        self.addCleanup(p.stop)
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
        wait([f for f in (s.pending, s.spawning, s.wanting) if f is not None])
        s.tick()


class PlaneTests(PlaneBase):
    def test_store_samples_rows_match_store(self):
        self.seed()
        s = self.make()
        self.assertEqual(s.rows(m.cpu), [("cpu", "Sampling…")])
        self.clock.t += 1
        self.sync(s)
        self.assertEqual(s.rows(m.cpu), [("CPU", "5%")])
        self.assertEqual(s.rows(m.memory), [("memory", "Sampling…")])
        self.assertIsInstance(s.values[m.cpu][0], tuple)

    def test_store_samples_rows_keep_records_of_joined_jobs(self):
        with store.connect() as db:
            store.write(db, HOST, "docker", store.Records([("Containers", "1")], [{"id": "c1", "name": "web"}]), 5)
            store.write(db, HOST, "inventory", [("Engine", "29")], 60)
        s = self.make((m.docker, m.inventory))
        self.clock.t += 1
        self.sync(s)
        joined = s.rows(m.docker, m.inventory)
        self.assertEqual(list(joined), [("Containers", "1"), ("Engine", "29")])
        self.assertEqual(joined.records, [{"id": "c1", "name": "web"}])
        self.assertFalse(hasattr(s.rows(m.inventory), "records"))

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
            self.assertTrue(store.beat_and_refresh(db, HOST, 0, "all", beat=False))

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

    def test_no_spawn_while_service_loaded_but_not_yet_alive(self):
        """A cold-starting login service (loaded, no heartbeat yet) is waited for, not raced by a viewer's collector."""
        self.service.update(installed=True, loaded=True)
        get = lucy_config.get
        with patch.object(lucy_config, "get", lambda k, *a: 1000 if k == "collector.service_grace" else get(k, *a)):
            s = self.make()
            self.sync(s)
            for _ in range(3):
                self.clock.t += lucy_config.get("collector.start_grace") + 31
                self.sync(s)
            self.spawned.assert_not_called()
            self.service["disabled"] = True  # turned off: the viewers start their own collector
            self.clock.t += 31
            self.sync(s)
        self.assertEqual(self.spawned.call_count, 1)

    def test_service_that_never_beats_is_waited_for_only_so_long(self):
        self.service.update(installed=True, loaded=True)
        s = self.make()
        self.sync(s)
        self.clock.t += lucy_config.get("collector.start_grace") + 1
        self.sync(s)
        self.spawned.assert_not_called()
        self.clock.t += lucy_config.get("collector.service_grace") + 31
        self.sync(s)
        self.assertEqual(self.spawned.call_count, 1)

    @pytest.mark.slow
    @pytest.mark.serial
    def test_spawn_check_runs_off_the_curses_thread(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        import lucytop.plane.service as lucy_service
        s = self.make()
        self.sync(s)
        self.clock.t += lucy_config.get("collector.start_grace") + 1
        with patch.object(lucy_service, "status", lambda *a, **k: gate.wait(5) and dict(self.service)):
            t0 = time.monotonic()
            for _ in range(3):
                s.tick()
                self.clock.t += 31
            self.assertLess(time.monotonic()-t0, .1)
            gate.set()
            wait([s.spawning])
        self.assertEqual(self.spawned.call_count, 1)  # one check in flight at a time: no pile-up

    def test_spawn_collector_uses_the_tmux_collector_window(self):
        self.spawn.stop()
        import lucytop.cli as lucytop
        calls = []
        with patch.object(lucytop, "collector_window", lambda call, scope: calls.append((call, scope))), \
             patch.object(lucy_plane.subprocess, "Popen") as popen:
            lucy_plane.spawn_collector()
        self.assertEqual(calls, [(lucytop.main_call, "all")])
        popen.assert_not_called()
        with patch.object(lucytop, "collector_window", side_effect=RuntimeError("tmux list-windows — no server")), \
             patch.object(lucy_plane.subprocess, "Popen") as popen:
            lucy_plane.spawn_collector()  # no LucyTop session (a standalone viewer): a detached collector that leaves with its demand
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        self.spawn.start()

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

    def test_store_errors_show_unavailable_after_grace(self):
        s = self.make()
        with patch.object(store, "read", side_effect=sqlite3.OperationalError("unable to open database file")):
            self.sync(s)
            self.assertEqual(s.rows(m.cpu), [("cpu", "Sampling…")])
            self.clock.t += lucy_config.get("collector.start_grace") + 1
            self.sync(s)
        self.assertEqual(s.rows(m.cpu), [("cpu", "Unavailable — store: unable to open database file")])
        self.seed()
        self.clock.t += 1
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
        with patch("lucytop.plane.collector.collect_once", return_value=got) as once, \
             patch.object(store, "alive", return_value=False):
            out = lucy_plane.fetch([m.cpu], host=HOST)
            once.assert_called_once()
            self.assertEqual(once.call_args[0][0], ["cpu"])
        self.assertIn(m.cpu, out)
        self.seed()
        with patch("lucytop.plane.collector.collect_once") as once:
            out = lucy_plane.fetch([m.cpu], host=HOST)
            once.assert_not_called()
            self.assertEqual(out[m.cpu].rows, [["CPU", "5%"]])
            lucy_plane.fetch([m.cpu], fresh=True, host=HOST)
            once.assert_called_once()

    def test_fetch_with_live_collector_asks_it_instead_of_collecting(self):
        """fresh=True (or a missing reading) beside a live collector: ask it to rerun, wait bounded; never run jobs here."""
        self.seed()
        with store.connect() as db:
            store.beat(db, HOST, 1, "service")
        asked = []

        def fake_collector():
            for _ in range(250):
                with store.connect() as db:
                    if store.beat_and_refresh(db, HOST, 0, "all", beat=False):
                        asked.append(sorted(store.wanted(db, HOST, time.time())))
                        store.write(db, HOST, "cpu", [("CPU", "9%")], 2)
                        store.write(db, HOST, "memory", [("Memory", "1G")], 2)
                        return
                time.sleep(.02)
        runner = threading.Thread(target=fake_collector, daemon=True)
        runner.start()
        with patch("lucytop.plane.collector.collect_once") as once:
            out = lucy_plane.fetch([m.cpu, m.memory], fresh=True, host=HOST)
        runner.join(5)
        once.assert_not_called()
        self.assertEqual(asked, [["cpu", "memory"]])
        self.assertEqual(out[m.cpu].rows, [["CPU", "9%"]])
        self.assertEqual(out[m.cpu].source, "collector")
        self.assertEqual(out[m.memory].rows, [["Memory", "1G"]])

    @pytest.mark.slow
    @pytest.mark.serial
    def test_fetch_wait_on_a_live_collector_is_bounded(self):
        self.seed()
        with store.connect() as db:
            store.beat(db, HOST, 1, "service")
        get = lucy_config.get
        with patch("lucytop.plane.collector.collect_once") as once, \
             patch.object(lucy_config, "get", lambda k, *a: .3 if k == "collector.fresh_wait" else get(k, *a)):
            began = time.monotonic()
            out = lucy_plane.fetch([m.cpu], fresh=True, host=HOST)
            self.assertLess(time.monotonic()-began, 2)
        once.assert_not_called()
        self.assertEqual(out[m.cpu].rows, [["CPU", "5%"]])  # the stored reading, still marked with its own age

    @pytest.mark.slow
    @pytest.mark.serial
    def test_fetch_collects_what_is_still_missing_when_the_collector_just_exited(self):
        """A collector that just exited still counts as alive through its heartbeat for up to alive_age. After the
        bounded wait, alive is checked again; if it is gone, only the names still missing are collected here."""
        self.seed()  # cpu has a reading; memory has none
        get = lucy_config.get
        verdicts = iter([True, False])
        got = {"memory": store.Reading("memory", [("Memory", "1G")], 1, 2, None, "reader")}
        with patch("lucytop.plane.collector.collect_once", return_value=got) as once, \
             patch.object(store, "alive", lambda *a, **k: next(verdicts)), \
             patch.object(lucy_config, "get", lambda k, *a: .2 if k == "collector.fresh_wait" else get(k, *a)):
            began = time.monotonic()
            out = lucy_plane.fetch([m.cpu, m.memory], host=HOST)
            self.assertLess(time.monotonic()-began, 2)
        once.assert_called_once()
        self.assertEqual(once.call_args[0][0], ["memory"])
        self.assertEqual(out[m.memory].rows, [("Memory", "1G")])
        self.assertEqual(out[m.cpu].rows, [["CPU", "5%"]])

    def test_fetch_still_alive_after_the_wait_never_collects(self):
        from types import SimpleNamespace
        get, now = lucy_config.get, [0.0]
        clock = SimpleNamespace(monotonic=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0]+s), time=time.time)
        with patch("lucytop.plane.collector.collect_once") as once, patch.object(store, "alive", return_value=True), \
             patch.object(lucy_config, "get", lambda k, *a: .2 if k == "collector.fresh_wait" else get(k, *a)), \
             patch.object(lucy_plane, "time", clock):   # the bounded wait runs out on a fake clock
            lucy_plane.fetch([m.cpu], host=HOST)
        once.assert_not_called()
        self.assertGreaterEqual(now[0], .2)

    def test_fetch_collect_false_never_runs_jobs(self):
        with patch("lucytop.plane.collector.collect_once") as once, patch.object(store, "alive", return_value=False):
            self.assertEqual(lucy_plane.fetch([m.cpu], host=HOST, collect=False), {})
            self.seed()
            out = lucy_plane.fetch([m.cpu], fresh=True, host=HOST, collect=False)
            once.assert_not_called()
        self.assertEqual(out[m.cpu].rows, [["CPU", "5%"]])

    @pytest.mark.slow
    @pytest.mark.serial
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


class HistoryReadTests(PlaneBase):
    def put(self, job, rows):
        with store.connect() as db:
            store.write(db, HOST, job, rows, 2, kind="state")

    def test_parse_since_forms(self):
        self.assertEqual(lucy_plane.parse_since("30m", 10000), 10000-1800)
        self.assertEqual(lucy_plane.parse_since("6h", 100000), 100000-6*3600)
        self.assertEqual(lucy_plane.parse_since("2d", 1000000), 1000000-2*86400)
        self.assertEqual(lucy_plane.parse_since("", 100000), 100000-86400)
        iso = lucy_plane.parse_since("2026-01-02T03:04:05", 0)
        self.assertEqual(time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(iso)), "2026-01-02T03:04:05")
        with self.assertRaises(ValueError) as e:
            lucy_plane.parse_since("x", 10)
        self.assertIn("30m", str(e.exception))

    def test_changes_newest_first_and_filtered(self):
        self.put("network", [])  # baseline
        self.put("network", [["Port 1", "a"]])
        time.sleep(.01)
        self.put("network", [["Port 1", "a"], ["Port 2", "b"]])
        self.put("storage", [])  # baseline
        self.put("storage", [["Disk", "x"]])
        got = lucy_plane.changes("network", 0)
        self.assertEqual([(c["kind"], c["label"]) for c in got], [("added", "Port 2"), ("added", "Port 1")])
        self.assertEqual(set(got[0]), {"at", "job", "kind", "label", "before", "after"})
        self.assertEqual({c["job"] for c in lucy_plane.changes(None, 0)}, {"network", "storage"})
        self.assertEqual(len(lucy_plane.changes(None, 0, limit=1)), 1)
        self.assertEqual(lucy_plane.changes("network", time.time()+10), [])

    def test_history_rows_decoded(self):
        self.put("network", [["Port 1", "a"]])
        self.put("network", [["Port 1", "b"]])
        got = lucy_plane.history("network", 0)
        self.assertEqual([h["rows"] for h in got], [[["Port 1", "b"]], [["Port 1", "a"]]])

    def test_metrics_filter_label(self):
        with store.connect() as db, db:
            db.executemany("INSERT INTO metrics VALUES(?,?,?,?,?,?,?)",
                           [(HOST, "cpu", "CPU", 100, 1, 2, 3), (HOST, "cpu", "GPU", 101, 4, 5, 6),
                            (HOST, "mem", "RAM", 102, 7, 8, 9)])
        got = lucy_plane.metrics("cpu", 0)
        self.assertEqual([m_["label"] for m_ in got], ["CPU", "GPU"])
        self.assertEqual(lucy_plane.metrics("cpu", 0, label="GPU"),
                         [{"minute": 101, "label": "GPU", "min": 4, "avg": 5, "max": 6}])

    def test_format_changes_line(self):
        now = 10000.0
        line = lucy_plane.format_changes([{"at": now-720, "job": "network", "kind": "added", "label": "Port 5432",
                                           "before": None, "after": "postgres"}], now)
        self.assertEqual(line, ["-12m  network  added  Port 5432  postgres"])

    def test_changed_record_renders_changed_fields_only(self):
        now = 10000.0
        fields = {"at": now, "job": "projects", "kind": "changed", "label": "~/p",
                  "before": "main · 2 changed · 3 commits", "after": "dev · 2 changed · 3 commits"}
        record = {"at": now, "job": "docker", "kind": "changed", "label": "Container",
                  "before": json.dumps({"name": "web", "state": "running", "stats": {"CPUPerc": "1%"}}),
                  "after": json.dumps({"name": "web", "state": "exited", "stats": {"CPUPerc": "1%"}})}
        lines = lucy_plane.format_changes([fields, record], now)
        self.assertEqual(lines[0], "-0s  projects  changed  ~/p  main -> dev")
        self.assertEqual(lines[1], "-0s  docker  changed  Container  state: running -> state: exited")

    def test_format_changes_caps_each_line_and_the_total(self):
        now = 10000.0
        real = lucy_config.get
        with patch.object(lucy_config, "get", lambda k, *a: 80 if k == "summary.change_line_chars" else real(k, *a)):
            items = [{"at": now, "job": "j", "kind": "added", "label": f"r{i}", "before": None, "after": "x"*500} for i in range(50)]
            lines = lucy_plane.format_changes(items, now)
            self.assertEqual(len(lines), 50)
            self.assertTrue(all(len(line) <= 80 and line.endswith("…") for line in lines))
            capped = lucy_plane.format_changes(items, now, total=1000)
        self.assertLessEqual(len("\n".join(capped)), 1000)
        self.assertRegex(capped[-1], r"\(… \d+ more cut;")
        self.assertEqual(len(capped)-1+int(re.search(r"(\d+) more", capped[-1])[1]), 50)

    def test_cli_store_os_error_is_a_message(self):
        import io
        import contextlib
        import lucytop.cli as lucytop
        self.put("network", [["Port 1", "a"]])
        out = io.StringIO()
        with patch.object(lucy_plane, "changes", side_effect=PermissionError("denied")), contextlib.redirect_stdout(out):
            self.assertEqual(lucytop.main(["--changes"]), 1)
        self.assertIn("Cannot read the LucyTop store", out.getvalue())

    def test_cli_changes_prints_lines(self):
        import io
        import contextlib
        import lucytop.cli as lucytop
        self.put("network", [])  # baseline
        self.put("network", [["Port 1", "a"]])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(lucytop.main(["--changes", "--since", "1h"]), 0)
        self.assertIn("added", out.getvalue())

    def test_cli_missing_store_message(self):
        import io
        import contextlib
        import lucytop.cli as lucytop
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(lucytop.main(["--history", "network"]), 1)
        self.assertIn("No LucyTop store", out.getvalue())
        self.assertFalse(store.path().exists())

    def test_cli_bad_since_message(self):
        import io
        import contextlib
        import lucytop.cli as lucytop
        self.put("network", [["Port 1", "a"]])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(lucytop.main(["--changes", "--since", "zz"]), 2)
        self.assertIn("--since", out.getvalue())
