"""Readers of the collection plane: the Home and Rail panes read the store instead of collecting on their own."""
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import lucy_config
import lucy_metrics as m
import lucy_store as store

READ_EVERY = .5       # seconds between store reads
RESPAWN_EVERY = 30    # seconds between collector start attempts


def spawn_collector(scope="all"):
    """Start a detached collector; it outlives this reader."""
    import lucy_service
    subprocess.Popen(lucy_service.argv(scope), start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class _Due:
    """`samples.due.clear()` means refresh now: it asks the collector to rerun every job."""
    def __init__(self, owner):
        self.owner = owner

    def clear(self):
        self.owner.refresh()


def _tuples(rows):
    """Stored rows come back as lists; the panes cache on tuples, so make the rows hashable again."""
    rows[:] = [tuple(r) if isinstance(r, list) else r for r in rows]
    return rows


class StoreSamples:
    """All store I/O runs on the pool; tick() only swaps in finished results and never blocks."""
    def __init__(self, jobs, reader, host=None, clock=time.monotonic, wall=time.time):
        self.reader, self.host, self.clock, self.wall = reader, host or store.local_host(), clock, wall
        self.jobs = {j: m.JOBS[j] for j in jobs}
        self.exit_seen = {}
        if m.system_jobs in self.jobs and m.workloads in self.jobs:
            self.jobs[m.exit_log] = 300
        self._byname = {j.__name__: j for j in self.jobs}
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.values, self.due = {}, _Due(self)
        self.collected = {}
        self.began = clock()
        self.last_read = self.last_want = self.last_spawn = float("-inf")
        self.alive = False
        self.pending = None

    def refresh(self):
        self.pool.submit(self._refresh)

    def _refresh(self):
        try:
            with store.connect() as db:
                store.want_now(db, self.host)
        except (sqlite3.Error, OSError):
            pass

    def _cycle(self, want, since=None):
        ttl = lucy_config.get("collector.demand_ttl")
        with store.connect() as db:
            if want:
                store.want(db, self.reader, self.host, list(self._byname), ttl)
            got = store.read(db, self.host, list(self._byname), since)
            return got, store.alive(db, self.host, lucy_config.get("collector.alive_age"))

    def _apply(self, got, alive):
        for name, reading in got.items():
            job = self._byname[name]
            if self.collected.get(job) == reading.collected_at:
                continue  # unchanged: keep the same list object so identity checks hold
            self.collected[job] = reading.collected_at
            self.values[job] = _tuples(reading.rows)
            if name == "exit_log":
                self.exit_seen = dict(getattr(reading.rows, "exit_seen", {}))
        self.alive = alive

    def tick(self):
        now = self.clock()
        if self.pending is not None and self.pending.done():
            task, self.pending = self.pending, None
            try:
                self._apply(*task.result())
            except (sqlite3.Error, OSError):
                pass  # keep the last values; try again next tick
        if self.pending is None and now >= self.last_read+READ_EVERY:
            self.last_read = now
            want = now >= self.last_want+float(lucy_config.get("collector.demand_ttl"))/2
            if want:
                self.last_want = now
            self.pending = self.pool.submit(self._cycle, want, {j.__name__: at for j, at in self.collected.items()})
        if self.alive:
            self.began = now
        elif now-self.began >= float(lucy_config.get("collector.start_grace")) and now >= self.last_spawn+RESPAWN_EVERY:
            self.last_spawn = now
            try:
                spawn_collector()
            except OSError:
                pass

    def rows(self, *jobs):
        return [row for job in jobs for row in self.values.get(job, [(job.__name__, "Sampling…")])]

    def age(self, job):
        at = self.collected.get(job)
        return None if at is None else max(0.0, self.wall()-at)

    def stale(self, job):
        age = self.age(job)
        return age is not None and age > float(lucy_config.get("collector.stale_factor"))*self.jobs[job]


def fetch(jobs, fresh=False, host=None, collect=True):
    """Readings for jobs from the store; collect the missing (or all, if fresh, or stale with no collector) once. collect=False never runs jobs."""
    import lucy_collector
    host = host or store.local_host()
    by_name = {j.__name__: j for j in jobs}
    with store.connect() as db:
        got = store.read(db, host, list(by_name))
        alive = store.alive(db, host, lucy_config.get("collector.alive_age"))
    now = time.time()
    factor = float(lucy_config.get("collector.stale_factor"))
    redo = [n for n, j in by_name.items()
            if fresh or n not in got or (not alive and now-got[n].collected_at > factor*m.JOBS.get(j, 0))]
    if redo and collect:
        got.update(lucy_collector.collect_once(redo, host))
    return {by_name[n]: r for n, r in got.items() if n in by_name}
