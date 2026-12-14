"""Log summaries end to end (the task runner makes the model call; nothing here ever does).

- **Publisher** (collector side): the collector of scope all/service runs one Publisher thread that reads the system
  log (ui/system_log.py LogStream, the Logs view's reader, under nice) and publishes its masked lines as logs.batch
  events (source collector), batched and spaced as the pane did (log_summary.min_interval, batch_bytes; the runner
  coalesces runs, tasks.log_summary.min_interval_seconds). It needs no pane.
- **Summaries** (the view side): the Logs view's Live summary. With the collector publisher alive (or publish=False,
  the Home zoom) it only follows: it shows the newest results and their history, resolving evidence from the
  collector's batches. Only with no collector publisher does an old Logs pane publish its own lines (source
  dashboard): one publisher at a time (collector_publishes()).
- **latest()** is the Home Logs tile's read (state line, the summary, the newest stream lines); summary_lines() is the
  summary section `logs` (Lucy and Luke: summary("logs")); accept() is the task's AFTER hook, which notes each new
  summary to the thought stream (monologue note, journal source task)."""
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field as datafield
import json
import sys
import threading
import time

import lucytop.core.config as lucy_config
from lucytop.lazy.catalog import sample

PROMPT = lucy_config.prompt("log_summary")
TASK = "log_summary"
RUNNER_OFF = "Live summary off — the task runner isn't running"
PAUSED = "paused (F12)"
UNCHANGED = "unchanged — nothing new since the last summary"
NOT_NOVEL = "not novel"   # the novelty gate's llm_calls outcome is "skipped: not novel"
STATES = ("START", "STOP", "CHANGE", "RETRY", "FAIL", "RECOVER", "INFO")


def evidence_label(refs):
    ranges = []
    for number in sorted(refs):
        if ranges and number == ranges[-1][1] + 1:
            ranges[-1][1] = number
        else:
            ranges.append([number, number])
    return ", ".join(f"#{a}–{b}" if a != b else f"#{a}" for a,b in ranges)


def field(value, limit, name):
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    value = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    if not value or len(value) > limit:
        raise ValueError(f"{name} must contain 1–{limit} characters")
    return value


@dataclass
class Entry:
    """One summary record. kind is event, anomaly or warning (a skipped entry)."""
    time: str
    kind: str
    state: str
    component: str
    text: str
    description: str = ""
    details: str = ""
    refs: set = datafield(default_factory=set)
    count: int = 1

    @property
    def evidence(self):
        return evidence_label(self.refs)

    @property
    def message(self):
        return "  ".join(filter(None,(self.text,self.description,"Details  "+self.details if self.details else "")))

    @property
    def line(self):
        """Single-line text form, as the older string history showed it."""
        if self.kind=="warning":
            return self.text
        label = "ANOMALY " if self.kind=="anomaly" else ""
        hits = f"{self.count} records · " if self.count>1 else ""
        return f"{self.time}  {label}{self.state}  {self.component}  {self.message}  [{hits}{self.evidence}]"


@dataclass
class Folded:
    """Entries with the same kind, component, state and text, shown as one line."""
    last: Entry
    times: int
    first_time: str
    records: int
    refs: set

    @property
    def key(self):
        return fold_key(self.last)


def fold_key(entry):
    return (entry.kind, entry.component, entry.state, entry.text)


def fold(history):
    """Repeated entries collapse into one, placed where the latest occurrence is."""
    groups = OrderedDict()
    for entry in history:
        key = fold_key(entry)
        old = groups.pop(key, None)
        groups[key] = (Folded(entry, old.times+1, old.first_time, old.records+entry.count, old.refs|entry.refs)
                       if old else Folded(entry, 1, entry.time, entry.count, set(entry.refs)))
    return list(groups.values())


def attention(history):
    """Anomalies and failures not followed by a RECOVER of the same component, oldest first."""
    active = OrderedDict()
    for entry in history:
        if entry.kind=="warning":
            continue
        if entry.state=="RECOVER":
            active.pop(entry.component, None)
        elif entry.kind=="anomaly" or entry.state=="FAIL":
            active.pop(entry.component, None)
            active[entry.component] = entry
    return list(active.values())


RAW_KEEP = lucy_config.get("limits.log_lines_kept")
HISTORY_EVENTS = 200   # most batch events one result's evidence is resolved from


def ago(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds}s" if seconds < 60 else f"{seconds//60}m" if seconds < 3600 else f"{seconds//3600}h" if seconds < 86400 \
        else f"{seconds//86400}d"


def entries(body, ids, label):
    """The result's entries whose evidence lies in ids (this pane's lines), grouped by their text; warnings for the rest."""
    found, errors = {}, []
    for index, entry in enumerate(body.get("entries") or [], 1):
        try:
            if not isinstance(entry, dict):
                raise ValueError("expected an object")
            kind = entry["kind"]
            if kind not in ("event", "anomaly"):
                raise ValueError("kind must be event or anomaly")
            component = field(entry["component"], 100, "component")
            state = entry["state"]
            if state not in STATES:
                raise ValueError("unsupported state " + ascii(state)[:48])
            refs = entry["evidence"]
            if not isinstance(refs, list) or not refs or not all(type(i) is int and i in ids for i in refs):
                raise ValueError(f"evidence must list integer IDs in {label}")
            message = field(entry["text"], 600, "text")
            extra = []
            for name, limit in (("description", 160), ("details", 180)):
                value = field(entry[name], limit, name) if name in entry else ""
                extra.append("" if value == message else value)
            found.setdefault((kind, component, state, message, *extra), set()).update(refs)
        except (ValueError, KeyError) as exc:
            reason = f"missing {exc.args[0]}" if isinstance(exc, KeyError) else str(exc)
            errors.append(f"Entry {index} (batch {label}) skipped: {reason}")
    return found, errors


def overview_text(value):
    try:
        field(value, 1200, "overview")
        return "\n".join(field(line, 1200, "overview") if line.strip() else "" for line in value.strip().splitlines())[:1200]
    except ValueError:
        return "No valid overview supplied for this batch."


def collector_publishes(db):
    """True while the collector's Publisher is the logs.batch source: log_summary.publisher is on and a collector of
    scope all/service (the one that runs it) is alive. An old Logs pane then only follows (one publisher)."""
    import lucytop.plane.store as lucy_store
    return bool(lucy_config.get("log_summary.publisher")) and lucy_store.alive(
        db, lucy_store.local_host(), lucy_config.get("collector.alive_age"), ("all", "service"))


def _not_novel(db, run):
    """True when the novelty gate skipped run (its llm_calls outcome, or a skipped run saying so)."""
    row = db.execute("SELECT outcome FROM llm_calls WHERE task=? ORDER BY id DESC LIMIT 1", (run["id"],)).fetchone()
    if row is not None and row[0]:
        return str(row[0]).startswith("skipped") and NOT_NOVEL in str(row[0])
    return run["state"] == "skipped" and NOT_NOVEL in str(run.get("error") or "")


def run_status(db, now, runs=None):
    """The state line of the log_summary task (off, runner off, paused, budget spent, queued, running, unchanged,
    unavailable) or None when it is collecting normally. runs: its newest runs, when the caller has them."""
    import lucytop.plane.pause as lucy_pause
    import lucytop.plane.store as lucy_store
    import lucytop.plane.tasks as lucy_tasks
    defined = lucy_tasks.definitions().get(TASK)
    if defined is None:
        why = lucy_tasks.problems().get(TASK)
        return f"Live summary off — {'; '.join(why) if why else 'task log_summary is disabled'}"
    if not lucy_store.alive(db, lucy_store.local_host(), lucy_config.get("collector.alive_age"), "tasks"):
        return RUNNER_OFF
    if lucy_pause.state(db) is not None:
        return PAUSED
    try:   # B58/B59: its provider unavailable (not signed in): the run waits, the line says why, once
        import lucytop.llm.gateway as lucy_llm
        import lucytop.llm.offline as lucy_offline
        off = lucy_offline.state(db, lucy_llm.route(defined["profile"])[0][0], now)
    except Exception:
        off = None
    if off:
        return lucy_offline.words("summary_off", reason=off["reason"])[:200]
    if lucy_tasks._spent(db, TASK, defined, now):
        return "Live summary off — today's log_summary budget is spent"
    runs = lucy_tasks.runs(db, TASK, 5) if runs is None else runs
    newest = runs[0] if runs else None
    if newest is None:
        return None
    if newest["state"] in ("queued", "running"):
        return "Queued" if newest["state"] == "queued" else "Summarizing"
    if _not_novel(db, newest):
        return UNCHANGED
    if newest["state"] == "failed":
        reason = (newest["output"] or {}).get("reason") if isinstance(newest["output"], dict) else None
        return f"Summary unavailable — {reason or newest['error'] or 'failed'}"[:200]
    return None


def batch_lines(db, events, source="collector"):
    """{line id: masked text} carried by the logs.batch events (ids) a given source published."""
    if not events:
        return {}
    ids = [int(e) for e in events if isinstance(e, int)][:HISTORY_EVENTS]
    out = {}
    for (payload,) in db.execute(f"SELECT payload FROM events WHERE topic='logs.batch' AND source=? AND id IN "
                                 f"({','.join('?'*len(ids))})", (source, *ids)) if ids else ():
        try:
            body = json.loads(payload)
        except ValueError:
            continue
        for line in (body.get("lines") or []) if isinstance(body, dict) else []:
            if isinstance(line, dict) and type(line.get("id")) is int and isinstance(line.get("text"), str):
                out[line["id"]] = line["text"]
    return out


def _results(db, limit, after=None):
    """The newest limit log_summary results, oldest first: {run, at, body, events}."""
    rows = db.execute("SELECT r.run, r.at, r.body, t.input FROM task_results r LEFT JOIN tasks t ON t.id=r.run "
                      "WHERE r.task=? ORDER BY r.at DESC, r.rowid DESC LIMIT ?", (TASK, int(limit))).fetchall()
    out = []
    for run, at, body, given in reversed(rows):
        try:
            body = json.loads(body) if body else None
            given = json.loads(given) if given else {}
        except ValueError:
            continue
        if isinstance(body, dict):
            out.append({"run": run, "at": at, "body": body, "events": (given or {}).get("events") or []})
    return out


def newest_stream(db, limit):
    """The newest limit lines the collector published (masked), oldest first."""
    lines = []
    for (payload,) in db.execute("SELECT payload FROM events WHERE topic='logs.batch' AND source='collector' "
                                 "ORDER BY id DESC LIMIT 3"):
        try:
            body = json.loads(payload)
        except ValueError:
            continue
        got = [l["text"] for l in body.get("lines") or [] if isinstance(l, dict) and isinstance(l.get("text"), str)] \
            if isinstance(body, dict) else []
        lines = got+lines
        if len(lines) >= limit:
            break
    return [" ".join("".join(c if c.isprintable() else " " for c in l).split()) for l in lines[-limit:]] if limit > 0 else []


def latest(db, now=None, lines=12):
    """The Home Logs tile's read: {status, overview, at, lines}: the task's state line, the newest summary (its
    overview and the entries that need attention) and the newest stream lines the collector published."""
    now = time.time() if now is None else now
    got = _results(db, 1)
    status = run_status(db, now)
    overview, at = "", None
    if got:
        body, at = got[-1]["body"], got[-1]["at"]
        overview = overview_text(body.get("overview"))
        flagged = [e for e in body.get("entries") or [] if isinstance(e, dict)
                   and (e.get("kind") == "anomaly" or e.get("state") == "FAIL")]
        overview += "".join(f"\n! {e.get('state')} {e.get('component')}: {e.get('text')}" for e in flagged[:3])
    if status is None:
        status = f"Summary updated {ago(now-at)} ago" if at is not None else "Collecting — waiting for the first summary"
    return {"status": status, "overview": overview, "at": at, "lines": newest_stream(db, lines)}


def summary_lines(db, since, limit, now=None):
    """(lines, total) for the summary section `logs` (plane/summary.py, from: logs): the state line, then the newest
    results since since (at most limit, the section's max_rows, which also cuts the lines), newest first, each its overview and entries."""
    now = time.time() if now is None else now
    lines = [f"state: {run_status(db, now) or 'collecting'}"]
    for got in reversed(_results(db, max(1, int(limit)))):
        if got["at"] < since:
            continue
        body = got["body"]
        lines.append(f"summary ({ago(now-got['at'])} ago): {' '.join(overview_text(body.get('overview')).split())}")
        for e in body.get("entries") or []:
            if isinstance(e, dict):
                flag = "ANOMALY " if e.get("kind") == "anomaly" else ""
                lines.append(f"  {flag}{e.get('state')} {e.get('component')}: {e.get('text')}")
    return lines, len(lines)


def accept(db, run, body, result):
    """The log_summary AFTER hook (plane/tasks.py AFTER): a valid summary is noted to the thought stream, a shared
    monologue entry from source task (journaled, so Lucy, Luke and the mind see it). Never rejects the output."""
    if not lucy_config.get("log_summary.note"):
        return None
    try:
        import lucytop.knowledge.monologue as lucy_monologue
        text = "log summary: "+" ".join(overview_text(body.get("overview")).split())
        flagged = [f"{e.get('state')} {e.get('component')}" for e in body.get("entries") or []
                   if isinstance(e, dict) and (e.get("kind") == "anomaly" or e.get("state") == "FAIL")]
        if flagged:
            text += " — needs attention: "+", ".join(flagged[:5])
        lucy_monologue.note("lucy", text, db=db, source="task")
    except Exception as exc:   # a note that cannot be written never loses the summary itself
        print(f"log_summary note not written: {type(exc).__name__}: {exc}", file=sys.stderr)
    return None


class Summaries:
    """The pane side. add() and the attributes the UI reads live on the UI thread; tick() hands the store work (sync:
    publish a batch, read the runner, pause and the newest result) to one worker thread and applies what it found on a
    later tick, so the pane never waits on the store."""

    def __init__(self, source="dashboard", publish=True):
        self.source = source      # collector: the Publisher's; dashboard: an old Logs pane's
        self.publish = publish    # False: follow only (the Home zoom), never publish
        self.follow = not publish
        self.enabled = True
        self.last_id = 0
        self.overview = "Waiting for the first summary."
        self.result_at = None
        self.history = deque(maxlen=240)
        self.raw = OrderedDict()  # log id -> raw line, the newest RAW_KEEP lines
        self.previous = None
        self.status = "Collecting"
        self.lock = threading.Lock()
        self.queue = deque(maxlen=RAW_KEEP)   # (id, line) not published yet
        self.sent = {}           # logs.batch event id -> the line ids it carried (worker thread only)
        self.sent_at = float("-inf")
        self.seen = None         # the newest result's run already applied
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="lucytop-log-summary")
        self.job = None
        self.next_sync = 0

    @property
    def pending(self):
        return len(self.queue)

    def add(self, lines):
        if self.follow:   # following the collector's batches: their lines arrive with the results
            return
        records = []
        for line in lines:
            if line.strip():
                self.last_id += 1
                self.raw[self.last_id] = line[:4096]
                if len(self.raw) > RAW_KEEP:
                    self.raw.popitem(last=False)
                if self.enabled:
                    records.append((self.last_id, sample(line, 4096)))
        if records:
            with self.lock:
                self.queue.extend(records)

    def toggle(self):
        self.enabled = not self.enabled
        if self.enabled:
            self.status = "Collecting"
            return
        with self.lock:
            self.queue.clear()
        self.previous = None
        self.status = "Live summary off"

    def age(self, now=None):
        return "" if self.result_at is None else f"updated {ago((time.time() if now is None else now)-self.result_at)} ago"

    def tick(self):
        if self.job is not None and self.job.done():
            try:
                self.apply(self.job.result())
            except Exception as exc:
                self.status = f"Summary unavailable — {type(exc).__name__}"
            self.job = None
        now = time.monotonic()
        if self.job is None and now >= self.next_sync:
            self.next_sync = now+1
            self.job = self.pool.submit(self._sync_store)

    def _sync_store(self):
        import lucytop.plane.store as lucy_store
        try:
            db = lucy_store.open_db(create=False)
        except (OSError, lucy_store.sqlite3.Error):
            return {"status": RUNNER_OFF}
        with closing(db):
            return self.sync(db, time.time())

    def _batch(self, cap):
        """The oldest waiting lines, masked, as one logs.batch payload of at most cap JSON bytes; the last line id."""
        import lucytop.plane.store as lucy_store
        with self.lock:
            waiting = list(self.queue)
        lines, size = [], len(json.dumps({"lines": [], "pending": len(waiting)}))
        for rid, text in waiting:
            record = {"id": rid, "text": lucy_store.mask_text(text)[0]}
            n = len(json.dumps(record))+2
            if size+n > cap:
                if lines:
                    break
                while record["text"] and size+n > cap:   # one line longer than a batch: cut to fit
                    record["text"] = record["text"][:len(record["text"])*3//4]
                    n = len(json.dumps(record))+2
            lines.append(record)
            size += n
        return {"lines": lines, "pending": len(waiting)-len(lines)}

    def _publishing(self, db):
        if self.source == "collector":
            return True
        return self.publish and not collector_publishes(db)

    def sync(self, db, now):
        """The store side (worker thread): publish the next batch when due (unless another publisher is the source),
        then report the runner, pause and result."""
        import lucytop.plane.store as lucy_store
        import lucytop.plane.tasks as lucy_tasks
        snap = {}
        publishing = self._publishing(db)
        snap["follow"] = not publishing
        runs = lucy_tasks.runs(db, TASK, 5)
        status = run_status(db, now, runs)
        blocked = status is not None and (status.startswith("Live summary off") or status in (RUNNER_OFF, PAUSED))
        if (publishing and self.enabled and not blocked and self.queue
                and now-self.sent_at >= float(lucy_config.get("log_summary.min_interval"))
                and not any(r["state"] == "queued" for r in runs)):
            cap = int(lucy_config.get("log_summary.batch_bytes"))
            batch = self._batch(cap)
            if batch["lines"]:
                event = lucy_store.publish(db, "logs.batch", self.source, batch, limit=cap)
                self.sent[event] = [line["id"] for line in batch["lines"]]
                while len(self.sent) > 64:
                    self.sent.pop(next(iter(self.sent)))
                self.sent_at = now
                high = batch["lines"][-1]["id"]
                with self.lock:
                    while self.queue and self.queue[0][0] <= high:
                        self.queue.popleft()
                runs = lucy_tasks.runs(db, TASK, 5)
                status = run_status(db, now, runs)
        newest = runs[0] if runs else None
        if not self.enabled:
            snap["status"] = "Live summary off"
        elif status not in (None, "Queued", "Summarizing"):
            snap["status"] = status
        elif self.sent and not any(max(self.sent) in (r["input"].get("events") or []) for r in runs):
            ids = self.sent[max(self.sent)]
            snap["status"] = f"Queued #{ids[0]}–{ids[-1]}"   # published; the runner has not taken it yet
        elif newest and newest["state"] in ("queued", "running"):
            snap["status"] = ("Queued " if newest["state"] == "queued" else "Summarizing ")+self._label(newest)
        else:
            snap["status"] = "Collecting"
        if self.source == "collector":
            return snap
        found = _results(db, int(lucy_config.get("log_summary.history_runs")) if self.seen is None else 1)
        results = []
        for got in found:
            if got["run"] == self.seen:
                continue
            ids = {i for e in got["events"] for i in self.sent.get(e, ())}
            lines = {} if ids else batch_lines(db, got["events"])
            results.append({"run": got["run"], "at": got["at"], "body": got["body"], "ids": ids or set(lines),
                            "lines": lines})
        if results:
            snap["results"] = results
        return snap

    def _label(self, run):
        ids = [i for e in run["input"].get("events") or [] for i in self.sent.get(e, ())]
        return f"#{min(ids)}–{max(ids)}" if ids else ""

    def apply(self, snap):
        """On the UI thread: what sync() found."""
        if "status" in snap:
            self.status = snap["status"]
        if snap.get("follow") and not self.follow:   # the collector publishes: drop what this view queued
            self.follow = True
            with self.lock:
                self.queue.clear()
            self.raw.clear()
            self.previous = None
        for got in snap.get("results") or ():
            self._apply_result(got)

    def _apply_result(self, got):
        if got["run"] == self.seen:
            return
        self.seen, self.result_at = got["run"], got["at"]
        ids, body = got["ids"], got["body"]
        for rid, text in sorted((got.get("lines") or {}).items()):
            self.raw[rid] = text
            self.raw.move_to_end(rid)
            if len(self.raw) > RAW_KEEP:
                self.raw.popitem(last=False)
        if not ids:   # another pane's (or an earlier) batch: its overview only
            self.overview = overview_text(body.get("overview"))
            return
        label = f"#{min(ids)}–{max(ids)}"
        self.overview = f"{label}  {overview_text(body.get('overview'))}"
        found, errors = entries(body, ids, label)
        stamp = time.strftime("%H:%M:%S", time.localtime(got["at"]))
        for key, refs in sorted(found.items(), key=lambda item: min(item[1])):
            kind, component, state, message, description, details = key
            first, last, count = min(refs), max(refs), len(refs)
            contiguous = last-first+1 == count
            if contiguous and self.previous and self.history:
                old_key, old_first, old_last = self.previous
                if key == old_key and old_last+1 == first:
                    merged = self.history[-1]
                    merged.refs |= refs
                    merged.count = len(merged.refs)
                    merged.time = stamp
                    self.previous = (key, old_first, last)
                    continue
            self.previous = (key, first, last) if contiguous else None
            self.history.append(Entry(stamp, kind, state, component, message, description, details, set(refs), count))
        if errors:
            self.previous = None
            self.history.extend(Entry(stamp, "warning", "WARN", "summary", error) for error in errors)

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)


class Publisher(threading.Thread):
    """The collector's logs.batch source (scope all/service, while log_summary.publisher is on): reads the system log
    with the Logs view's reader (ui/system_log.py LogStream, under log_summary.nice) every log_summary.poll_seconds and
    lets a Summaries(source="collector") batch, mask and publish it, spaced and capped as before. Bounded: one read
    of at most 64 KiB a poll, the queue holds limits.log_lines_kept lines. A failing step is reported and retried on
    the next poll; stop ends it and its child."""

    def __init__(self, stop, stream=None, clock=time.time):
        super().__init__(name="lucytop-logs-publisher", daemon=True)
        self.stopping, self.stream, self.clock = stop, stream, clock
        self.summaries = Summaries(source="collector")
        self.db = None
        self.next_sync = 0.0
        self.resumed = False

    def _db(self):
        import lucytop.plane.store as lucy_store
        if self.db is None:
            self.db = lucy_store.open_db()
        return self.db

    def _resume(self, db):
        """Line ids go on from the newest batch the collector published, so evidence ids never repeat across restarts."""
        row = db.execute("SELECT payload FROM events WHERE topic='logs.batch' AND source='collector' "
                         "ORDER BY id DESC LIMIT 1").fetchone()
        try:
            body = json.loads(row[0]) if row else {}
            ids = [l["id"] for l in body.get("lines") or [] if isinstance(l, dict) and type(l.get("id")) is int]
        except (ValueError, AttributeError):
            ids = []
        self.summaries.last_id = max([self.summaries.last_id, *ids])
        self.resumed = True

    def step(self, now=None):
        now = self.clock() if now is None else now
        db = self._db()
        if not self.resumed:
            self._resume(db)
        self.summaries.add(self.stream.read())
        if now >= self.next_sync:
            self.next_sync = now+float(lucy_config.get("log_summary.poll_seconds"))
            return self.summaries.sync(db, now)
        return None

    def run(self):
        if self.stream is None:
            from lucytop.ui.system_log import LogStream
            self.stream = LogStream(str(lucy_config.get("log_summary.level")), int(lucy_config.get("log_summary.nice")))
        try:
            while not self.stopping.is_set():
                try:
                    self.step()
                except Exception as exc:
                    print(f"logs publisher: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
                    if self.db is not None:
                        self.db.close()
                        self.db = None
                self.stopping.wait(float(lucy_config.get("log_summary.poll_seconds")))
        finally:
            self.stream.close()
            self.summaries.close()
            if self.db is not None:
                self.db.close()


def start_publisher(stop):
    """The collector's Publisher, started; None when log_summary.publisher is off."""
    if not lucy_config.get("log_summary.publisher"):
        return None
    publisher = Publisher(stop)
    publisher.start()
    return publisher
