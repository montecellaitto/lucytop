"""Readable collector activity for the Bus chat (owner, Dec 14: "the collector announces on bus but librarian writes
summaries and raw is not really shown"; design 23 "Who reads and writes what").

The collector keeps publishing as before. A thread of the librarian's own process (Digest; no new process) follows
the collector's events on the bus (`bus.summary.topics`), coalesces them over `bus.summary.window_seconds`, reads the
rows they name from the store's `changes` table (it only reads the collector's stores) and publishes one
`bus.summary.topic` event (`librarian.summary`, source librarian, {text, parts, events}) per window that said
something: one readable line, its parts joined by `bus.summary.joiner`, e.g. "2 listeners opened by postgres and node
· docker: 2 containers changed (web, db)". The phrasing is data: config/data/narratives.yaml, sources `digest.*`
(compose()); rule-based, never a model. The Bus chat shows that line as the Collector speaking
(ui.mind_chat.topic_speakers); the raw collector events stay on the bus for --bus tail and the raw view only.

An optional model line (`bus.summary.model`, off by default): the shipped task `collector_digest`
(config/data/tasks.yaml, `enabled: false` by default too) runs on these events in the task runner, behind the existing
novelty gate, in the background; when one of its runs ends done its line is published as `<topic>.model`. A rule line
never waits for it. The collector itself never writes memories, Stacks or a stream (tests/test_guards.py)."""
import re
import sys
import threading
import time

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store

MODEL_TASK = "collector_digest"   # the optional model line's task (config/data/tasks.yaml)
_NAME = re.compile(r"\s*(\(.*\)|#\d+)\s*$")
_WORD = re.compile(r"[^a-z0-9_]+")


def setting(key):
    return lucy_config.get("bus.summary."+key)


def _slug(text):
    return _WORD.sub("_", str(text or "").strip().lower()).strip("_")


def _label(label):
    """(group, name) of a change row's label: "Listening · postgres (412)" -> ("listening", "postgres")."""
    parts = [p.strip() for p in str(label or "").split(lucy_store.FIELD_SEP) if p.strip()]
    if not parts:
        return "", ""
    name = _NAME.sub("", parts[-1]).strip() or parts[-1]
    return (_slug(parts[0]) if len(parts) > 1 else ""), name


def _names(names, most):
    names = list(dict.fromkeys(n for n in names if n and n != "…"))
    shown, more = names[:max(1, most)], max(0, len(names)-max(1, most))
    if more:
        return ", ".join(shown)+f" and {more} more"
    return " and ".join(shown) if len(shown) <= 2 else ", ".join(shown[:-1])+" and "+shown[-1]


def _say(sources, record):
    """The first narratives source of sources whose template says something about record (not the plain fallback)."""
    import lucytop.knowledge.grammar as lucy_grammar
    plain = lucy_grammar.plain(record).text
    for name in sources:
        if lucy_grammar.narratives(name) is None:
            continue
        got = lucy_grammar.say(name, record)
        if got and got != plain:
            return " ".join(got.split())
    return None


def compose(events, changes):
    """The readable parts of one window: events [{topic, payload}] and the change rows they name [(job, kind,
    label)]. A job's rows are grouped by (label group, kind): sources digest.<job>.<group>.<kind>, digest.<group>.<kind>,
    digest.<job>.<kind>, digest.<kind>; any other topic once per window with its count and newest payload:
    digest.<topic>. A topic or group no template speaks for says nothing. At most bus.summary.max_parts parts."""
    skip = {str(j) for j in setting("skip_jobs") or ()}
    most = int(setting("max_names"))
    groups = {}
    for job, kind, label in changes:
        if job in skip:
            continue
        group, name = _label(label)
        groups.setdefault((job, group, kind), []).append(name)
    parts = []
    for (job, group, kind), names in groups.items():
        record = {"job": job, "group": group or job, "kind": kind, "count": len(names), "names": _names(names, most)}
        heads = [f"digest.{_slug(job)}.{group}.{kind}", f"digest.{group}.{kind}"] if group else []
        got = _say(heads+[f"digest.{_slug(job)}.{kind}", f"digest.{kind}"], record)
        if got:
            parts.append((-len(names), got))
    others = {}
    for e in events:
        topic = str(e.get("topic") or "")
        if topic.startswith("state.changed."):
            continue
        payload = e.get("payload") if isinstance(e.get("payload"), dict) else {}
        n = others.get(topic, (0, {}))[0]+1
        others[topic] = (n, payload)
    for topic, (n, payload) in others.items():
        record = {k: v for k, v in payload.items() if v not in (None, "", [], {})}
        record.update(topic=topic, count=n)
        got = _say([f"digest.{topic}"], record)
        if got:
            parts.append((-n, got))
    parts.sort(key=lambda p: p[0])
    return [text for _, text in parts[:max(1, int(setting("max_parts")))]]


def changes_between(db, host, jobs, start, end):
    """[(job, kind, label)] of the change rows the collector wrote for jobs in [start, end] (reads only)."""
    if not jobs:
        return []
    marks = ",".join("?"*len(jobs))
    return [tuple(r) for r in db.execute(f"SELECT job, kind, label FROM changes WHERE host=? AND job IN ({marks}) AND at>=? "
                                         "AND at<=? ORDER BY at, rowid LIMIT ?", (host, *sorted(jobs), start, end,
                                                                                   int(setting("max_rows")))).fetchall()]


class Digest:
    """The coalescing window (add(), due(), flush()); run() follows the bus on its own thread (start())."""

    def __init__(self, host, clock=time.time):
        self.host, self.clock = host, clock
        self.pending, self.first = [], None
        self.until = float("-inf")   # the end of the last window read: a change row is told once
        self.thread = None

    def add(self, e):
        topic = str(e.get("topic") or "")
        if topic == "task.finished":
            return self.model(e)
        payload = e.get("payload") if isinstance(e.get("payload"), dict) else {}
        if payload.get("baseline"):   # a job's first reading: nothing happened
            return None
        if self.first is None:
            self.first = float(e.get("at") or self.clock())
        self.pending.append({"topic": topic, "payload": payload, "at": float(e.get("at") or self.clock())})
        return None

    def due(self, now=None):
        now = self.clock() if now is None else now
        return self.first is not None and now-self.first >= float(setting("window_seconds"))

    def flush(self, db):
        """Publish the window's line (None when it said nothing); the window starts again either way."""
        got, self.pending, self.first = self.pending, [], None
        if not got:
            return None
        jobs = {e["topic"][len("state.changed."):] for e in got if e["topic"].startswith("state.changed.")
                and int(e["payload"].get("count") or 0) > 0}
        start = max(min(e["at"] for e in got)-float(setting("lag_seconds")), self.until+1e-6)
        end = self.until = max(e["at"] for e in got)
        parts = compose(got, changes_between(db, self.host, jobs, start, end))
        if not parts:
            return None
        text = str(setting("joiner")).join(parts)
        lucy_store.publish(db, str(setting("topic")), "librarian", {"text": text, "parts": parts, "events": len(got)})
        return text

    def model(self, e):
        """A collector_digest run ended done: its line published as <topic>.model (the model summary, off by default)."""
        payload = e.get("payload") if isinstance(e.get("payload"), dict) else {}
        if not setting("model") or payload.get("name") != MODEL_TASK or payload.get("state") != "done":
            return None
        return ("model", payload.get("run"))

    def publish_model(self, db, run):
        import lucytop.plane.tasks as lucy_tasks
        got = lucy_tasks.result(db, MODEL_TASK)
        body = got.get("body") if got and got.get("run") == run else None
        text = " ".join(str((body or {}).get("line") or "").split()) if isinstance(body, dict) else ""
        if text:
            lucy_store.publish(db, str(setting("topic"))+".model", "librarian", {"text": text, "run": run, "model": True})
        return text or None

    def run(self, stop):
        """Follow the bus until stop: coalesce, flush when the window is due. Never raises; bounded waits only."""
        import lucytop.plane.bus as lucy_bus
        follower = lucy_bus.Follower([*(str(t) for t in setting("topics") or ()), "task.finished"])
        db = None
        try:
            while not stop.is_set():
                try:
                    if db is None:
                        db = lucy_store.open_db(create=False)
                    for e in follower.drain():
                        got = self.add(e)
                        if got:
                            self.publish_model(db, got[1])
                    if self.due():
                        self.flush(db)
                except Exception as exc:
                    print(f"librarian digest failed: {lucy_store.mask_text(str(exc))[0]}", file=sys.stderr, flush=True)
                    if db is not None:
                        db.close()
                        db = None
                stop.wait(float(setting("poll_seconds")))
        finally:
            follower.close()
            if db is not None:
                db.close()

    def start(self, stop):
        """The thread (None when bus.summary.enabled is off)."""
        if not setting("enabled"):
            return None
        self.thread = threading.Thread(target=self.run, args=(stop,), name="lucytop-librarian-digest", daemon=True)
        self.thread.start()
        return self.thread
