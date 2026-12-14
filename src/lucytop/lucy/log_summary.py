"""The Live summary panel of the F7 Logs pane: the pane publishes its new lines as logs.batch events and shows the
log_summary task's newest result (the task runner makes the model call; this pane never does)."""
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field as datafield
import json
import threading
import time

import lucytop.core.config as lucy_config
from lucytop.lazy.catalog import sample

PROMPT = lucy_config.prompt("log_summary")
TASK = "log_summary"
RUNNER_OFF = "Live summary off — the task runner isn't running"
PAUSED = "paused (F12)"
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


class Summaries:
    """The pane side. add() and the attributes the UI reads live on the UI thread; tick() hands the store work (sync:
    publish a batch, read the runner, pause and the newest result) to one worker thread and applies what it found on a
    later tick, so the pane never waits on the store."""

    def __init__(self):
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

    def sync(self, db, now):
        """The store side (worker thread): publish the next batch when due, then report the runner, pause and result."""
        import lucytop.plane.pause as lucy_pause
        import lucytop.plane.store as lucy_store
        import lucytop.plane.tasks as lucy_tasks
        snap = {}
        defined = lucy_tasks.definitions().get(TASK)
        alive = lucy_store.alive(db, lucy_store.local_host(), lucy_config.get("collector.alive_age"), "tasks")
        paused = lucy_pause.state(db) is not None
        runs = lucy_tasks.runs(db, TASK, 5)
        spent = defined is not None and lucy_tasks._spent(db, TASK, defined, now)
        if (self.enabled and defined and alive and not paused and not spent and self.queue
                and now-self.sent_at >= float(lucy_config.get("log_summary.min_interval"))
                and not any(r["state"] == "queued" for r in runs)):
            cap = int(lucy_config.get("log_summary.batch_bytes"))
            batch = self._batch(cap)
            if batch["lines"]:
                event = lucy_store.publish(db, "logs.batch", "dashboard", batch, limit=cap)
                self.sent[event] = [line["id"] for line in batch["lines"]]
                while len(self.sent) > 64:
                    self.sent.pop(next(iter(self.sent)))
                self.sent_at = now
                high = batch["lines"][-1]["id"]
                with self.lock:
                    while self.queue and self.queue[0][0] <= high:
                        self.queue.popleft()
                runs = lucy_tasks.runs(db, TASK, 5)
        newest = runs[0] if runs else None
        if not self.enabled:
            snap["status"] = "Live summary off"
        elif defined is None:
            why = lucy_tasks.problems().get(TASK)
            snap["status"] = f"Live summary off — {'; '.join(why) if why else 'task log_summary is disabled'}"
        elif not alive:
            snap["status"] = RUNNER_OFF
        elif paused:
            snap["status"] = PAUSED
        elif spent:
            snap["status"] = "Live summary off — today's log_summary budget is spent"
        elif self.sent and not any(max(self.sent) in (r["input"].get("events") or []) for r in runs):
            ids = self.sent[max(self.sent)]
            snap["status"] = f"Queued #{ids[0]}–{ids[-1]}"   # published; the runner has not taken it yet
        elif newest and newest["state"] in ("queued", "running"):
            snap["status"] = ("Queued " if newest["state"] == "queued" else "Summarizing ")+self._label(newest)
        elif newest and newest["state"] == "skipped" and newest["error"] == lucy_tasks.GATE_ERROR:
            snap["status"] = "Unchanged — the previous summary stands"   # the novelty gate made no model call
        elif newest and newest["state"] == "failed":
            reason = (newest["output"] or {}).get("reason") if isinstance(newest["output"], dict) else None
            snap["status"] = f"Summary unavailable — {reason or newest['error']}"[:200]
        else:
            snap["status"] = "Collecting"
        got = lucy_tasks.result(db, TASK)
        if got and got["run"] != self.seen and isinstance(got["body"], dict):
            row = db.execute("SELECT input FROM tasks WHERE id=?", (got["run"],)).fetchone()
            events = (json.loads(row[0]) if row and row[0] else {}).get("events") or []
            ids = {i for e in events for i in self.sent.get(e, ())}
            snap["result"] = {"run": got["run"], "at": got["at"], "body": got["body"], "ids": ids}
        return snap

    def _label(self, run):
        ids = [i for e in run["input"].get("events") or [] for i in self.sent.get(e, ())]
        return f"#{min(ids)}–{max(ids)}" if ids else ""

    def apply(self, snap):
        """On the UI thread: what sync() found."""
        if "status" in snap:
            self.status = snap["status"]
        got = snap.get("result")
        if not got or got["run"] == self.seen:
            return
        self.seen, self.result_at = got["run"], got["at"]
        ids, body = got["ids"], got["body"]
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
