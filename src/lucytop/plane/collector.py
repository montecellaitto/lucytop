"""The single collector: runs jobs on a demand-driven cadence and writes them to the store."""
if __name__ == "__main__" and not __package__:
    # Run by path (a pane, a shim or a self-spawn): put src/ on sys.path in place of this folder, whose
    # module names would shadow others (lucy/mcp.py would hide the mcp SDK).
    import os as _os, sys as _sys
    _here = _os.path.dirname(_os.path.realpath(__file__))
    _sys.path[:] = [_p for _p in _sys.path if _os.path.realpath(_p or ".") != _here]
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_here)))
import sys

if __name__ == "__main__":
    import lucytop.core.python as lucy_python
    lucy_python.ensure()

import argparse
import fcntl
import json
import os
import re
import signal
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import closing

import lucytop.core.config as lucy_config
import lucytop.plane.statusline as lucy_statusline
import lucytop.core.secrets as lucy_secrets
import lucytop.plane.store as store

SCOPES = ("all", "service", "interactive", "tasks", "librarian", "session", "tools")
# The children a collector of scope all/service supervises: (scope, the switch that turns it on); argv is
# lucy_service.argv(scope), restart timing <scope>.restart_seconds|restart_max_seconds.
CHILDREN = (("tasks", "tasks.enabled"), ("librarian", "knowledge.enabled"), ("session", "session.enabled"))


def default_jobs(scope="all"):
    """Every dashboard job as {name: (function, interval)}, narrowed by scope."""
    import lucytop.jobs.metrics as lucy_metrics
    interactive = set(lucy_config.get("collector.interactive") or [])
    jobs = {fn.__name__: (fn, period) for fn, period in lucy_metrics.JOBS.items()}
    if scope == "service":
        return {n: j for n, j in jobs.items() if n not in interactive}
    if scope == "interactive":
        return {n: j for n, j in jobs.items() if n in interactive}
    return jobs


def lock(scope):
    """Hold the collector lock for a scope for the life of the returned file; None if someone else has it.
    "service" and "all" collect the same state, so they share one lock."""
    root = lucy_config.data_dir()
    lucy_config.private_folder(root)
    handle = open(root/f"collector-{'all' if scope == 'service' else scope}.lock", "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def _supervise(stop):
    """The children of a collector of scope all/service (CHILDREN: tasks, librarian and session host), each kept running by
    a plane/tasks.py Supervisor and stopped with stop; None when every switch is off."""
    import lucytop.plane.service as lucy_service
    import lucytop.plane.tasks as lucy_tasks
    children = []
    for name, enabled in CHILDREN:
        if lucy_config.get(enabled):
            child = lucy_tasks.Supervisor(lucy_service.argv(name), stop, name=name)
            child.start()
            children.append(child)
    return children or None


SUPERVISE = supervise = _supervise   # tests swap supervise; SUPERVISE keeps the real one


def _start_logs(stop):
    import lucytop.lucy.log_summary as lucy_log_summary
    return lucy_log_summary.start_publisher(stop)


START_LOGS = start_logs = _start_logs   # tests swap start_logs; START_LOGS keeps the real one


def _start_backups(stop):
    import lucytop.storage.backup as lucy_backup
    return lucy_backup.start(stop)


START_BACKUPS = start_backups = _start_backups   # tests swap start_backups; START_BACKUPS keeps the real one


def _run(name, fn):
    try:
        return fn() or [(name, "No visible entries")], None
    except Exception as exc:
        return [(name, str(exc))], str(exc)


NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


class Rollup:
    """Per-minute min/avg/max of metric jobs' rows (the first number in each row's value), written once a minute closes."""
    def __init__(self):
        self.buckets = {}  # (job, label, minute) -> [min, total, count, max]

    def add(self, job, rows, at):
        minute = int(at//60)
        for label, row in zip(store.row_keys(rows), rows):
            found = NUMBER.search(store.row_value(row))
            if found is None:
                continue
            value = float(found.group())
            b = self.buckets.get((job, label, minute))
            if b is None:
                self.buckets[job, label, minute] = [value, value, 1, value]
            else:
                b[0], b[1], b[2], b[3] = min(b[0], value), b[1]+value, b[2]+1, max(b[3], value)

    def flush(self, db, host, now):
        """Write every minute before now's minute into metrics and forget it; nothing is written when none closed."""
        current = int(now//60)
        done = [k for k in self.buckets if k[2] < current]
        if not done:
            return 0
        with db:
            db.executemany("INSERT INTO metrics VALUES(?,?,?,?,?,?,?)",
                           [(host, job, store.mask(label), minute, b[0], b[1]/b[2], b[3])
                            for (job, label, minute), b in ((k, self.buckets[k]) for k in done)])
        for k in done:
            del self.buckets[k]
        return len(done)


class Collector:
    settle = .2  # seconds a step waits for the jobs it just started before moving on

    def __init__(self, host, jobs, scope="all", clock=time.time):
        self.host, self.scope, self.clock = host, scope, clock
        self.jobs = dict(jobs)
        if "system_jobs" in self.jobs and "workloads" in self.jobs:
            import lucytop.jobs.metrics as lucy_metrics
            self.jobs["exit_log"] = (lucy_metrics.exit_log, 300)
        self.metric = set(lucy_config.get("collector.metric") or [])
        self.on_demand = set(lucy_config.get("collector.on_demand") or [])
        self.floor = float(lucy_config.get("collector.floor_seconds"))
        self.pool = ThreadPoolExecutor(max_workers=7)
        self.pending, self.last = {}, {}
        self.exit_seen = {}
        self.restored = False
        self.db = self.ident = None
        # Demand freshness, apart from step success: quiet time counts only between successful demand reads, so a
        # failing store never reads as "no viewer" (which made viewer collectors leave and respawn every 30 s).
        self.quiet_for, self.checked = 0.0, clock()
        self.last_beat = float("-inf")
        self.marking = None   # the tmux marks refresh running on the pool, at most one
        self.reported = {}  # masked error text -> clock time last written to the log
        self.rollup = Rollup()
        self.rolled = set(lucy_config.get("history.rollup") or [])  # metric jobs whose rows become per-minute series
        self.last_prune = self.last_check = self.last_sweep = float("-inf")
        self.pruning = None   # the retention + budget pass running on the pool (its own connection), at most one
        self.full = False     # the last pass found the store over store.max_mb with nothing left to evict: latest only
        self.dirty, self.building, self.last_build = False, None, float("-inf")  # summary rebuilds, after state changes only
        self.last_written = clock()  # when the previous step's writes ended: the start of the next change reference

    def _connect(self):
        """The collector keeps one connection: opening one (and the WAL checkpoint when the last one closes) every 0.5 s
        cost more than the jobs. It reopens if the store file was replaced or removed."""
        try:
            st = store.path().stat()
            ident = st.st_dev, st.st_ino
        except OSError:
            ident = None
        if self.db is None or ident != self.ident:
            self.close()
            self.db = store.open_db()
            st = store.path().stat()
            self.ident = st.st_dev, st.st_ino
        return self.db

    def close(self):
        if self.db is not None:
            self.db, db = None, self.db
            db.close()

    def idle(self):
        """A viewer's collector (any scope but the login service) lives only while some viewer's demand does."""
        quiet = float(lucy_config.get("collector.idle_ttls"))*float(lucy_config.get("collector.demand_ttl"))
        return self.scope != "service" and self.quiet_for > quiet

    def _interval(self, name, watched):
        period = self.jobs[name][1]
        if name in watched:
            return period
        if name in self.on_demand:
            return None  # heavy jobs run only while a viewer asks, even under the login service
        return None if name in self.metric else max(period, self.floor)

    def _restore(self, db):
        self.restored = True
        got = store.read(db, self.host, ["exit_log"]).get("exit_log")
        if got is not None:
            self.exit_seen = dict(getattr(got.rows, "exit_seen", {}))

    def _track(self, rows):
        from lucytop.ui.services import track_exits
        if "Nonzero exits" not in dict(rows):
            return
        seen = track_exits(rows, self.exit_seen, time.strftime("%m-%d %H:%M:%S"))
        if seen.keys() != self.exit_seen.keys():
            self.last.pop("exit_log", None)
        self.exit_seen = seen

    def _harvest(self, now, watched):
        results = []
        for name, task in list(self.pending.items()):
            if task.done():
                del self.pending[name]
                rows, error = task.result()
                self.last[name] = now
                if name == "workloads" and error is None:
                    self._track(rows)
                results.append((name, rows, error))
        return results

    def step(self):
        now = self.clock()
        try:
            return self._step(now, self._connect())
        except BaseException:
            self.checked = None  # the gap until the next successful demand read is not quiet time
            self.close()
            raise

    def _step(self, now, db):
        if not self.restored:
            self._restore(db)
        beat = now >= self.last_beat+float(lucy_config.get("collector.beat_seconds"))
        if beat:
            self.last_beat = now
        if store.beat_and_refresh(db, self.host, os.getpid(), self.scope, beat):
            self.last.clear()
        if beat and self.scope in ("all", "service") and (self.marking is None or self.marking.done()):
            # the tmux marks follow time too (an action expiring soon) and a restarted tmux server: on the pool, at
            # most one at a time, and only a call that changes them
            self.marking = self.pool.submit(lucy_statusline.refresh, None, True, store.path())
        watched = store.wanted(db, self.host, now)
        if watched:
            self.quiet_for = 0.0
        elif self.checked is not None:
            self.quiet_for += max(0.0, now-self.checked)
        self.checked = now
        results = self._harvest(now, watched)
        started = []
        for name, (fn, _) in self.jobs.items():
            if name in self.pending or (name == "exit_log" and not self.exit_seen):
                continue
            period = self._interval(name, watched)
            if period is None or now < self.last.get(name, float("-inf"))+period:
                continue
            self.pending[name] = self.pool.submit(_run, name, fn)
            started.append(self.pending[name])
        if started:
            wait(started, timeout=self.settle)
        results += self._harvest(now, watched)
        self._pass_done()
        written, changed = [], {}
        for name, rows, error in results:
            if name == "exit_log":
                rows = store.ExitRows(rows)
                rows.exit_seen = dict(self.exit_seen)
            kind = "metric" if name in self.metric else None if self.full else "state"
            count = store.write(db, self.host, name, rows, self._interval(name, watched) or self.jobs[name][1], error, kind=kind)
            if count:
                self.dirty = True  # row changes, not a reorder (count 0): a job whose order flips must not rebuild like a timer
                changed[name] = count
            if kind == "metric" and error is None and name in self.rolled and not self.full:
                self.rollup.add(name, rows, now)
            written.append(name)
        self._changed(db, changed)
        self._summary(now)
        self.rollup.flush(db, self.host, now)
        self._retention(now, db)
        self._sweep(now, db)
        return written

    def _changed(self, db, changed):
        """One collector finding naming the jobs whose writes recorded change rows this step, with their counts and the
        window they fall in: a reference to the changes table, never a copy of its rows. A quiet step writes nothing."""
        since, self.last_written = self.last_written, self.clock()
        if changed:
            import lucytop.plane.journal as lucy_journal
            with db:
                lucy_journal.record_now(db, "collector", "finding", "changes: "+" · ".join(f"{k} {n}" for k, n in changed.items()),
                                        refs={"since": since, "until": self.last_written, "jobs": changed})

    def _sweep(self, now, db):
        """End quiet journal episodes every journal.sweep_seconds (one query on the collector's connection)."""
        if now < self.last_sweep+float(lucy_config.get("journal.sweep_seconds")):
            return
        self.last_sweep = now
        import lucytop.plane.journal as lucy_journal
        lucy_journal.sweep(db, now)

    def _retention(self, now, db):
        """Start the retention + budget pass (lucy_store.prune) on the pool every history.prune_seconds, or early when a
        size check (every store.check_seconds: three pragmas) finds the store over store.max_mb. The pass uses its own
        connection, bounded batches and short transactions, so the loop never waits on it."""
        if self.pruning is not None:
            return
        due = now >= self.last_prune+float(lucy_config.get("history.prune_seconds"))
        if not due and now >= self.last_check+float(lucy_config.get("store.check_seconds")):
            self.last_check = now
            over = store.used_bytes(db) > float(lucy_config.get("store.max_mb"))*store.MB
            if self.full and (not over or not store.is_full(db)):
                # store.max_mb raised, or a Control pass made room: resume now; the pass started here refreshes the flag
                self.full = False
                print("collector: store back under its size budget, history and rollups resume", file=sys.stderr, flush=True)
                due = True
            due = due or over
        if due:
            self.last_prune = self.last_check = now
            self.pruning = self.pool.submit(self._pass, now, store.path())

    @staticmethod
    def _pass(now, file):
        """file is fixed when the pass is started (HOME may change meanwhile); a store that is gone is not recreated.
        Lazy's baseline and catalog databases in the same folder are pruned after it (lazy_baseline.prune)."""
        if not file.exists():
            return {}
        with closing(store.open_db(file)) as db:
            got = store.prune(db, now)
        import lucytop.lazy.baseline as lazy_baseline
        return {**got, "lazy": lazy_baseline.prune(now, file.parent)}

    def _pass_done(self):
        """Take a finished pass: one collector.log line when it evicted (or the store became full), and the full flag."""
        if self.pruning is None or not self.pruning.done():
            return
        task, self.pruning = self.pruning, None
        if task.exception() is not None:
            self.report(task.exception(), "retention pass")
            return
        got, was = task.result() or {}, self.full
        self.full = bool(got.get("full"))
        stopped = "nothing left to evict: history and rollups stopped (store full)"
        evicted = {**got.get("evicted", {}), **{f"lazy {k}": v["evicted"] for k, v in (got.get("lazy") or {}).items() if v.get("evicted")}}
        if evicted:
            print("collector: store over its size budget, evicted "+" · ".join(f"{t} {n}" for t, n in evicted.items())
                  + (f"; {stopped}" if self.full else ""), file=sys.stderr, flush=True)
        elif self.full and not was:
            print(f"collector: store over store.max_mb, {stopped}", file=sys.stderr, flush=True)
        if self.full:
            self.rollup.buckets.clear()

    def _summary(self, now):
        """Rebuild the state summary on the pool after state changed: at most one build pending, none sooner than
        summary.min_rebuild_seconds after the last; changes arriving meanwhile coalesce into the next. Never on a timer alone."""
        if self.building is not None and self.building.done():
            task, self.building = self.building, None
            if task.exception() is not None:
                self.report(task.exception(), "summary build")
        if self.dirty and self.building is None and now >= self.last_build+float(lucy_config.get("summary.min_rebuild_seconds")):
            import lucytop.plane.summary as lucy_summary
            self.dirty, self.last_build = False, now
            self.building = self.pool.submit(lambda: lucy_summary.build(self.host))

    def report(self, exc, what="step"):
        """Log a failure masked, once a minute per distinct error, so collector.log cannot grow twice a second."""
        text, now = lucy_secrets.clean(str(exc) or type(exc).__name__), self.clock()
        if now < self.reported.get((what, text), float("-inf"))+60:
            return
        if len(self.reported) > 256:
            self.reported.clear()
        self.reported[what, text] = now
        print(f"collector {what} failed: {text}", file=sys.stderr, flush=True)

    def _bus(self):
        """The event bus server, for the scopes that hold the collector-all lock (one per data folder)."""
        if self.scope not in ("all", "service"):
            return None
        import lucytop.plane.bus as lucy_bus
        try:
            server = lucy_bus.Server()
            if not server.start():
                print(f"collector bus not started: {getattr(server, 'error', None) or 'unknown'}", file=sys.stderr, flush=True)
            return server
        except Exception as exc:
            self.report(exc, "bus")
            return None

    def _logs(self, stop):
        """The logs.batch publisher (lucy/log_summary.py Publisher) for the scopes that hold the collector-all lock:
        one per data folder, whether or not any Logs view is open. None when log_summary.publisher is off."""
        if self.scope not in ("all", "service"):
            return None
        try:
            return start_logs(stop)
        except Exception as exc:
            self.report(exc, "logs publisher")
            return None

    def run(self, stop=None, *, managed=False):
        stop = stop or threading.Event()
        server = None if managed else self._bus()
        done = threading.Event()   # set when this collector stops or leaves: its children go with it
        children = supervise(done) if not managed and self.scope in ("all", "service") else None
        logs = None if managed else self._logs(done)
        backups = start_backups(done) if not managed and self.scope in ("all", "service") else None
        try:
            while not stop.is_set():
                try:
                    self.step()
                except Exception as exc:
                    self.report(exc)
                if self.idle():
                    print(f"collector ({self.scope}) leaving: no viewer demand", file=sys.stderr)
                    break
                stop.wait(.5)
        finally:
            done.set()
            import lucytop.jobs.metrics as lucy_metrics
            lucy_metrics.kill_compiles()   # Swift helper compiles in flight never outlive the collector (bounded)
            for child in children or ():
                child.join(10)
            for thread in (logs, backups):
                if thread is not None:
                    thread.join(5)
            if server is not None:   # subscribers fall back to polling the events table
                server.stop()
        self.close()
        if self.pruning is not None:   # a retention pass in flight finishes its batch (bounded by store.pass_seconds)
            wait([self.pruning], timeout=float(lucy_config.get("store.pass_seconds"))+1)
        self.pool.shutdown(wait=False, cancel_futures=True)


def migrate_settings():
    """Move personal overrides of keys that moved (lazy.models.* -> llm.profiles.*.model) once, as the collector starts;
    a failure is logged and never stops the collector."""
    try:
        import lucytop.llm.gateway as lucy_llm
        for old in lucy_llm.migrate():
            print(f"settings: moved your override {old} (lucy_config.MOVED_KEYS)", file=sys.stderr)
    except Exception as exc:
        print(f"settings: moving old overrides failed: {exc}", file=sys.stderr)


def collect_once(names, host=None, source="reader"):
    """Run the named jobs now (outside any connection) and store them as a reader's readings."""
    host = host or store.local_host()
    jobs = default_jobs("all")
    wanted_jobs = {n: jobs[n] for n in names if n in jobs}
    with ThreadPoolExecutor(max_workers=7) as pool:
        futures = {n: pool.submit(_run, n, fn) for n, (fn, _) in wanted_jobs.items()}
        done = {n: f.result() for n, f in futures.items()}
    metric = set(lucy_config.get("collector.metric") or [])
    with store.connect() as db:
        full = store.is_full(db)   # over store.max_mb with nothing to evict: latest only, like the collector
        for n, (rows, error) in done.items():
            store.write(db, host, n, rows, wanted_jobs[n][1], error, source=source,
                        kind="metric" if n in metric else None if full else "state")
        return store.read(db, host, list(done))


def main(argv, sleep=None, tries=None):
    """tries/sleep bound and replace the service's wait for the lock (tests)."""
    parser = argparse.ArgumentParser(prog="collector")
    parser.add_argument("command", choices=("run", "once"))
    parser.add_argument("--scope", choices=SCOPES, default="all")
    parser.add_argument("--daemon-child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    host = store.local_host()
    if args.command == "once":
        collect_once(list(default_jobs(args.scope)), host, "collector")
        return 0
    stop = threading.Event()
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
    held, waited = lock(args.scope), 0
    # The login service waits for the lock rather than exiting, so KeepAlive doesn't respawn it in a loop;
    # it takes over when the other collector stops. Other scopes leave at once.
    while held is None and args.scope == "service" and not stop.is_set() and (tries is None or waited < tries):
        (sleep or stop.wait)(max(1.0, float(lucy_config.get("collector.lock_retry"))))
        waited += 1
        held = lock(args.scope)
    if held is None:
        return 0
    if args.scope == "tools":
        from lucytop.plane.toolhost import serve
        with held:
            serve(stop)
        return 0
    if args.scope == "session":
        from lucytop.plane import session
        with held:
            session.run(stop)
        return 0
    if args.scope == "tasks":
        import lucytop.plane.tasks as lucy_tasks
        try:
            lucy_tasks.Runner(host).run(stop)
        finally:
            held.close()
        return 0
    if args.scope == "librarian":
        import lucytop.knowledge.librarian as lucy_librarian
        try:
            lucy_librarian.main(host, stop)
        finally:
            held.close()
        return 0
    migrate_settings()
    try:
        worker = Collector(host, default_jobs("all" if args.daemon_child else args.scope), args.scope)
        if args.daemon_child:
            worker.run(stop, managed=True)
        else:
            worker.run(stop)
    finally:
        held.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
