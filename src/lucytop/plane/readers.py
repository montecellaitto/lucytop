"""Readers of the collection plane: the Dashboard and Rail panes read the store instead of collecting on their own."""
import json
import sqlite3
import subprocess
import sys
import threading
import socket
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress

import lucytop.core.config as lucy_config
import lucytop.jobs.metrics as m
import lucytop.core.secrets as lucy_secrets
import lucytop.plane.store as store
import lucytop.plane.api as api

READ_EVERY = .5       # seconds between store reads
RESPAWN_EVERY = 30    # seconds between collector start attempts


class _Held:
    """A pool thread's store connection, closed when the thread (and so this) goes."""
    def __init__(self, file):
        self.file, self.db = file, store.open_db(file)
        self.ino = file.stat().st_ino   # a replaced file (set aside as corrupt, restored) is a new inode: reopen

    def __del__(self):
        db = getattr(self, "db", None)
        if db is not None:
            try:
                db.close()
            except Exception:
                pass


_local = threading.local()


@contextmanager
def _read_db():
    """One store connection per pool thread for the 0.5 s reads (a fresh one re-walks the data folder checks, WAL and
    schema each time); reopened if the data file moved (HOME, a corrupt store set aside) or an operation failed."""
    file = store.path()
    held = getattr(_local, "held", None)
    if held is None or held.file != file or not file.exists() or file.stat().st_ino != held.ino:
        held = _local.held = _Held(file)
    try:
        yield held.db
    except BaseException:
        _local.held = None
        held.__del__()
        raise


def spawn_collector(scope="all"):
    """Start the viewers' collector in LucyTop's hidden tmux `collector` window (the ensure_collector path, so it ends
    with LucyTop); with no LucyTop session, a detached one. Either way it leaves once no viewer's demand is live."""
    import lucytop.plane.service as lucy_service
    try:
        import lucytop.cli as lucytop
        lucytop.collector_window(lucytop.main_call, scope)
        return
    except (RuntimeError, OSError, subprocess.SubprocessError):
        pass
    subprocess.Popen(lucy_service.argv(scope), start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _spawn_check(force):
    """On the pool: wait for a login service that is loaded but not beating yet (a cold start); else start one."""
    import lucytop.plane.service as lucy_service
    status = lucy_service.status()  # launchctl bounded by collector.call_timeout
    if not force and status.get("loaded") and not status.get("disabled") and not status.get("alive"):
        return "waiting"
    spawn_collector()
    return "spawned"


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
        self.began = self.opened = clock()
        self.error = None  # the last store failure, shown after start_grace instead of "Sampling…"
        self.last_read = self.last_want = self.last_spawn = float("-inf")
        self.alive = False
        self.pending = self.spawning = self.wanting = None
        self.service_wait = None  # clock time the viewers began waiting on a loaded login service

    def refresh(self):
        self.pool.submit(self._refresh)

    def _refresh(self):
        try:
            with store.connect() as db:
                store.want_now(db, self.host)
        except (sqlite3.Error, OSError):
            pass

    def seed(self, job, rows, collected_at):
        """Start from a reading the caller already holds (the Home grid's, on a zoom), so a view paints it at once;
        the next read skips it unless the store has a newer one."""
        if rows is not None and job in self.jobs and job not in self.values:
            self.values[job], self.collected[job] = rows, collected_at

    def _want(self):
        with _read_db() as db:
            store.want(db, self.reader, self.host, list(self._byname), lucy_config.get("collector.demand_ttl"))

    def _cycle(self, want, since=None):
        ttl = lucy_config.get("collector.demand_ttl")
        with _read_db() as db:
            if want:
                store.want(db, self.reader, self.host, list(self._byname), ttl)
            got = store.read(db, self.host, list(self._byname), since)
            return got, store.alive(db, self.host, lucy_config.get("collector.alive_age"), ("all", "service", "interactive"))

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
                self.error = None
            except (sqlite3.Error, OSError) as exc:
                self.error = lucy_secrets.clean(str(exc) or type(exc).__name__)  # keep the last values; try again next tick
        if self.pending is None and now >= self.last_read+READ_EVERY:
            self.last_read = now
            # The demand is a write that can wait on the collector's write lock (collector.busy_timeout_ms): its own
            # task, so the read (WAL, never blocked by a writer) swaps in without it.
            if now >= self.last_want+float(lucy_config.get("collector.demand_ttl"))/2 and (self.wanting is None or self.wanting.done()):
                self.last_want = now
                self.wanting = self.pool.submit(self._want)
            self.pending = self.pool.submit(self._cycle, False, {j.__name__: at for j, at in self.collected.items()})
        if self.spawning is not None and self.spawning.done():
            task, self.spawning = self.spawning, None
            try:
                verdict = task.result()
            except Exception:
                verdict = None
            if verdict == "waiting":
                self.service_wait = self.last_spawn if self.service_wait is None else self.service_wait
            else:
                self.service_wait = None
        if self.alive:
            self.began, self.service_wait = now, None
        elif (self.spawning is None and now-self.began >= float(lucy_config.get("collector.start_grace"))
              and now >= self.last_spawn+RESPAWN_EVERY):
            self.last_spawn = now
            force = self.service_wait is not None and now-self.service_wait >= float(lucy_config.get("collector.service_grace"))
            self.spawning = self.pool.submit(_spawn_check, force)

    def rows(self, *jobs):
        missing = "Sampling…"
        if self.error and self.clock()-self.opened >= float(lucy_config.get("collector.start_grace")):
            missing = f"Unavailable — store: {self.error}"
        return store.joined([self.values.get(job, [(job.__name__, missing)]) for job in jobs])

    def age(self, job):
        at = self.collected.get(job)
        return None if at is None else max(0.0, self.wall()-at)

    def stale(self, job):
        age = self.age(job)
        return age is not None and age > float(lucy_config.get("collector.stale_factor"))*self.jobs[job]


class ApiSamples(StoreSamples):
    """A curses cache. Only its worker touches the gateway; tick swaps in state plus deltas."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.stop, self.changed, self.delivery_lock = threading.Event(), threading.Event(), threading.Lock()
        self.delivery, self.client = None, None
        self.thread = threading.Thread(target=self._listen, name="lucytop-api-reader", daemon=True)
        self.thread.start()

    def refresh(self):
        self.changed.set()

    def _listen(self):
        cache = {}
        while not self.stop.is_set():
            try:
                api.ensure()
                with api.Client() as client:
                    self.client = client
                    client.request("subscribe", {"patterns":["state.changed.*"]})
                    renewal = 0
                    while not self.stop.is_set():
                        now = time.monotonic()
                        event = client.queued.popleft() if client.queued else client._receive(.1)
                        refresh = self.changed.is_set()
                        if renewal == 0 or event or refresh or now >= renewal:
                            self.changed.clear()
                            renew = renewal == 0 or now >= renewal
                            packet = (event or {}).get("event", event or {})
                            changed = packet.get("body", {}).get("job")
                            if not renew and not refresh and changed not in self._byname:
                                continue
                            names = [changed] if changed in self._byname and not renew and not refresh else list(self._byname)
                            got = client.request("state", {"jobs":names, "reader":self.reader,
                                                           "demand":renew, "refresh":refresh})
                            for name, r in got["readings"].items():
                                cache[name] = store.Reading(name, store.decode(r["rows"], r["extra"]), r["collected_at"], r["expires_at"], r["error"], "api")
                            with self.delivery_lock:
                                self.delivery = dict(cache), got["alive"], None
                            if renew:
                                renewal = now+max(.1, min(float(lucy_config.get("collector.demand_ttl"))/2, float(lucy_config.get("collector.beat_seconds"))))
            except (OSError, ValueError) as exc:
                with self.delivery_lock:
                    self.delivery = dict(cache), False, lucy_secrets.clean(str(exc))
                self.stop.wait(float(lucy_config.get("bus.reconnect_seconds")))
            finally:
                self.client = None

    def tick(self):
        with self.delivery_lock:
            delivery, self.delivery = self.delivery, None
        if delivery is not None:
            got, alive, self.error = delivery
            self._apply(got, alive)

    def close(self):
        self.stop.set()
        if self.client is not None:
            with suppress(OSError):
                self.client.sock.shutdown(socket.SHUT_RDWR)
        self.thread.join(3)
        self.pool.shutdown(wait=False, cancel_futures=True)


def _ask_collector(names, host, before):
    """A collector is alive, so readers never run jobs beside it: ask it to rerun now, then wait (bounded by
    collector.fresh_wait) for the readings to advance. Returns what the store holds then."""
    with store.connect() as db:
        store.want(db, "fetch", host, names, lucy_config.get("collector.demand_ttl"))
        store.want_now(db, host)
    deadline = time.monotonic()+float(lucy_config.get("collector.fresh_wait"))
    while True:
        with store.connect() as db:
            got = store.read(db, host, names)
        if time.monotonic() >= deadline or all(n in got and got[n].collected_at > before.get(n, float("-inf")) for n in names):
            return got
        time.sleep(READ_EVERY/5)


def fetch(jobs, fresh=False, host=None, collect=True):
    """Local clients ask the daemon, or show cached state when it is absent. Explicit hosts retain the legacy reader."""
    if host is None and collect:
        try:
            with api.Client() as client:
                names = {j.__name__:j for j in jobs}
                initial = client.request("state", {"jobs":list(names)})["readings"]
                deadline = time.monotonic()+float(lucy_config.get("collector.fresh_wait"))
                got = client.request("state", {"jobs":list(names), "reader":"snapshot", "demand":True, "refresh":fresh})["readings"]
                while time.monotonic() < deadline and any(n not in got or fresh and got[n]["collected_at"] <= initial.get(n, {}).get("collected_at", float("-inf")) for n in names):
                    time.sleep(READ_EVERY/5)
                    got = client.request("state", {"jobs":list(names)})["readings"]
                return {names[n]:store.Reading(n, store.decode(r["rows"], r["extra"]), r["collected_at"], r["expires_at"], r["error"], "api")
                        for n, r in got.items() if n in names}
        except (OSError, ValueError):
            return fetch(jobs, host=store.local_host(), collect=False)
    import lucytop.plane.collector as lucy_collector
    host = host or store.local_host()
    by_name = {j.__name__: j for j in jobs}
    with store.connect() as db:
        got = store.read(db, host, list(by_name))
        alive = store.alive(db, host, lucy_config.get("collector.alive_age"), ("all", "service"))
    now = time.time()
    factor = float(lucy_config.get("collector.stale_factor"))
    redo = [n for n, j in by_name.items()
            if fresh or n not in got or (not alive and now-got[n].collected_at > factor*m.JOBS.get(j, 0))]
    if redo and collect and alive:
        got.update(_ask_collector(redo, host, {n: got[n].collected_at for n in redo if n in got}))
        missing = [n for n in redo if n not in got]
        if missing:
            # A collector that just exited still beats for up to alive_age: once the bounded wait is over, a dead
            # one means nobody will answer, so collect only what is still missing here.
            with store.connect() as db:
                alive = store.alive(db, host, lucy_config.get("collector.alive_age"), ("all", "service"))
            if not alive:
                got.update(lucy_collector.collect_once(missing, host))
    elif redo and collect:
        got.update(lucy_collector.collect_once(redo, host))
    return {by_name[n]: r for n, r in got.items() if n in by_name}


# --- history readers: short read-only queries, never collect ---

SINCE_USAGE = "--since takes 30m, 6h, 2d or an ISO time such as 2026-01-31T14:00 (default 24h)"
_UNITS = {"m": 60, "h": 3600, "d": 86400}


def parse_since(text, now):
    text = (text or "").strip()
    if not text:
        return now-86400
    if text[-1] in _UNITS and text[:-1].isdigit():
        return now-int(text[:-1])*_UNITS[text[-1]]
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        raise ValueError(f"Cannot read {text!r}. {SINCE_USAGE}") from None


def changes(job, since, host=None, limit=None):
    """Row-level changes since a time, newest first; job None means every job. limit defaults to summary.changes_rows."""
    host = host or store.local_host()
    limit = int(lucy_config.get("summary.changes_rows")) if limit is None else limit
    sql, args = "SELECT at, job, kind, label, before, after FROM changes WHERE host=? AND at>=?", [host, since]
    if job:
        sql, args = sql+" AND job=?", args+[job]
    with store.connect() as db:
        found = db.execute(sql+" ORDER BY at DESC, rowid DESC LIMIT ?", (*args, int(limit))).fetchall()
    return [dict(r) for r in found]


def history(job, since, host=None, limit=20):
    """Stored readings of a job since a time, newest first, as {at, rows}."""
    host = host or store.local_host()
    with store.connect() as db:
        found = db.execute("SELECT at, rows, extra FROM history WHERE host=? AND job=? AND at>=? ORDER BY at DESC, rowid DESC LIMIT ?",
                           (host, job, since, int(limit))).fetchall()
    return [{"at": r["at"], "rows": list(store.decode(r["rows"], r["extra"]))} for r in found]


def metrics(job, since, label=None, host=None):
    """Per-minute min/avg/max rollups since a time, oldest first."""
    host = host or store.local_host()
    sql, args = "SELECT minute, label, min, avg, max FROM metrics WHERE host=? AND job=? AND minute>=?", [host, job, int(since//60)]
    if label:
        sql, args = sql+" AND label=?", args+[label]
    with store.connect() as db:
        found = db.execute(sql+" ORDER BY minute, label", args).fetchall()
    return [dict(r) for r in found]


def _age(seconds):
    seconds = max(0, int(seconds))
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"-{seconds//size}{unit}"
    return f"-{seconds}s"


def _fields(text):
    """A value's fields: a JSON object's keys (named) or the " · " parts of a value (by position); None for one value."""
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        value = None
    if isinstance(value, dict):
        return {k: v if isinstance(v, str) else json.dumps(v, separators=(",", ":")) for k, v in value.items()}
    parts = str(text).split(store.FIELD_SEP)
    return dict(enumerate(parts)) if len(parts) > 1 else None


def change_detail(c):
    """The text after a change's label: the value added or removed, or for a changed row only the fields that changed
    ("before -> after"), so a long record does not repeat what stayed the same."""
    before, after = c.get("before"), c.get("after")
    if c["kind"] in ("added", "removed") or before is None or after is None:
        return str((before if c["kind"] == "removed" or after is None else after) or "")
    old, new = _fields(before), _fields(after)
    named = old is not None and new is not None and all(isinstance(k, str) for k in (*old, *new))
    if named or old is not None and new is not None and len(old) == len(new):
        keys = [k for k in dict.fromkeys([*old, *new]) if old.get(k) != new.get(k)]
        side = lambda f: store.FIELD_SEP.join(f"{k}: {f.get(k, '—')}" if named else f[k] for k in keys)
        if keys:
            return f"{side(old)} -> {side(new)}"
    return f"{before} -> {after}"


def _cut(line, width):
    return line if len(line) <= width else line[:max(1, width-1)]+"…"


def format_changes(items, now, total=None):
    """One line per change, each cut at summary.change_line_chars. total: the most characters of the joined lines; what
    does not fit is counted on a last "(… N more cut; …)" line."""
    width = int(lucy_config.get("summary.change_line_chars"))
    lines = []
    for c in items:
        detail = change_detail(c)
        lines.append(_cut("  ".join([_age(now-c["at"]), c["job"], c["kind"], str(c["label"])]+([detail] if detail else [])), width))
    if total is None:
        return lines
    note = lambda n: f"  (… {n} more cut; changes(job=, since=) to narrow)"
    room, kept, used = int(total)-len(note(len(lines)))-1, [], 0
    for line in lines:
        if used+len(line)+(1 if kept else 0) > room:
            break
        used += len(line)+(1 if kept else 0)
        kept.append(line)
    return kept+[note(len(lines)-len(kept))] if len(kept) < len(lines) else lines


def add_flags(parser):
    parser.add_argument("--changes", nargs="?", const="", metavar="JOB", help="Print row changes (all jobs, or one) and exit")
    parser.add_argument("--history", metavar="JOB", help="Print stored readings of a job and exit")
    parser.add_argument("--metrics", metavar="JOB", help="Print per-minute min/avg/max of a job and exit")
    parser.add_argument("--since", default="", metavar="S", help="With --changes/--history/--metrics/--journal: 30m, 6h, 2d or an ISO time (default 24h)")
    parser.add_argument("--label", help="With --metrics: only this label")


def wanted(args):
    return args.changes is not None or bool(args.history) or bool(args.metrics)


def run_cli(args, out=None):
    """Print history for --changes/--history/--metrics. Read-only: it never collects or starts a collector."""
    out = out or sys.stdout
    say = lambda text: print(text, file=out)
    now = time.time()
    try:
        since = parse_since(args.since, now)
    except ValueError as exc:
        say(str(exc))
        return 2
    if not store.path().exists():
        say("No LucyTop store yet. Start LucyTop (or run --collector once) so history can be recorded.")
        return 1
    try:
        if args.history:
            found = history(args.history, since)
            for item in found:
                say(f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(item['at']))}  {len(item['rows'])} rows")
                for row in item["rows"]:
                    say("  "+"  ".join(str(v) for v in row))
            lines = None if found else ["no readings"]
        elif args.metrics:
            found = metrics(args.metrics, since, args.label)
            for r in found:
                say(f"{time.strftime('%H:%M', time.localtime(r['minute']*60))}  {r['label']}  min {r['min']:g}  avg {r['avg']:g}  max {r['max']:g}")
            lines = None if found else ["no rollups"]
        else:
            lines = format_changes(changes(args.changes or None, since), now) or ["no changes"]
            for line in lines:
                say(line)
            lines = None
        if lines:
            say(f"{lines[0].capitalize()} since {time.strftime('%Y-%m-%d %H:%M', time.localtime(since))}.")
    except (sqlite3.Error, OSError) as exc:  # a locked, damaged or unreadable store is a message, never a traceback
        say(f"Cannot read the LucyTop store: {store.mask(str(exc))}")
        return 1
    return 0
