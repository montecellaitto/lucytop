"""Dreaming (design 26 §4.11, plan 29 Task 9): memory upkeep while the owner and the machine are idle, never on a timer
of its own. The librarian calls `Dreamer.dream(stop)` from its loop; it works through small steps in priority order and
stops between steps as soon as `idle()` says no (inside a long step, `awake()` checks at most every `dream.wake_ms`).

Steps (each a few seconds or one task queued): coalesce one cluster (≥ `memory.merge_min` members at least
`memory.merge_similarity` alike → task `memory_coalesce`, whose text is only proposed: a `memory` action the owner approves,
applied by `memory.coalesce` in one transaction) → recompute centroids (when members left) → archive faded memories (and,
through the librarian's seam, soft chunks) → a catch-up indexing batch → re-summaries. The last three are seams the
librarian (Task 7) and file summaries (Task 6) plug in; until then they do nothing.

Model calls: only `memory_coalesce` through the task runner (daily budget there, F12 pauses it), never while paused, at most
`dream.calls_per_hour`. Publishes `dream.state {state}` (awake | dreaming | waiting) on change only and `dream.step
{name, result}` after each step."""
import hashlib
import json
import os
import subprocess
import time

import numpy as np

import lucytop.core.config as lucy_config
import lucytop.knowledge.memory as lucy_memory
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store

STATES = ("awake", "dreaming", "waiting")
STEPS = ("coalesce", "centroids", "archive", "catch_up", "resummarise")
OWNER_SOURCES = ("user", "lazy", "lucy-claude")   # journal sources that mean the owner (or a voice's turn) is active
TASK = "memory_coalesce"
SEEN = "dream.coalesced"                          # state meta: member sets already sent to memory_coalesce
SEEN_KEEP = 500
UNANSWERED = "tmux did not answer"


def _cfg(key):
    return lucy_config.get("dream."+key)


def _tmux_activity():
    """The newest client_activity on the LucyTop tmux socket (seconds since the epoch), None when there is no server or
    client, or UNANSWERED when the bounded call timed out."""
    argv = ["tmux", "-L", lucy_config.tmux_socket(), "list-clients", "-F", "#{client_activity}"]
    try:
        got = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                             timeout=float(lucy_config.get("collector.call_timeout")))
    except subprocess.TimeoutExpired:
        return UNANSWERED
    except OSError:
        return None
    if got.returncode != 0:
        return None
    seen = [int(x) for x in got.stdout.split() if x.isdigit()]
    return max(seen) if seen else None


def _number(value):
    try:
        return float(str(value).rstrip("%"))
    except (TypeError, ValueError):
        return None


def _cpu(db, now):
    """System CPU percent: the collector's fresh cpu reading, else the 1-minute load average per core."""
    r = lucy_store.read(db, lucy_store.local_host(), ["cpu"]).get("cpu")
    if r is not None and r.expires_at >= now:
        cpu = _number(dict((row[0], row[1]) for row in r.rows if len(row) >= 2).get("CPU"))
        if cpu is not None:
            return cpu
    return os.getloadavg()[0]/max(1, os.cpu_count() or 1)*100


def _on_battery(db):
    r = lucy_store.read(db, lucy_store.local_host(), ["power"]).get("power")
    rows = dict((row[0], row[1]) for row in (r.rows if r else []) if len(row) >= 2)
    return "battery" in str(rows.get("Power", "")).lower()


def idle(now=None, db=None) -> tuple[bool, str]:
    """(True, "idle") when every condition holds: not paused (F12), no owner input for dream.idle_minutes (tmux client
    activity on the LucyTop socket, bounded by collector.call_timeout, and the newest journal entry of the owner's
    sources), system CPU under dream.cpu_max, and on AC power unless dream.on_battery. Else (False, the reason)."""
    now = time.time() if now is None else now
    if db is None:
        with lucy_store.connect() as own:
            return idle(now, own)
    if lucy_pause.blocks(db, "task"):
        return False, "paused"
    activity = _tmux_activity()
    if activity == UNANSWERED:
        return False, UNANSWERED
    marks = ",".join("?"*len(OWNER_SOURCES))
    said = db.execute(f"SELECT MAX(at) FROM journal WHERE source IN ({marks})", OWNER_SOURCES).fetchone()[0]
    last = max([x for x in (activity, said) if x is not None], default=None)
    if last is not None and now-float(last) < float(_cfg("idle_minutes"))*60:
        return False, "owner active"
    cpu, most = _cpu(db, now), float(_cfg("cpu_max"))
    if cpu >= most:
        return False, f"cpu {cpu:.0f}% over {most:.0f}%"
    if not _cfg("on_battery") and _on_battery(db):
        return False, "on battery"
    return True, "idle"


# Seams: the librarian (Task 7) and file summaries (Task 6) plug these in; until then they have nothing to do -----------

def catch_up(awake):
    """One catch-up indexing batch (the librarian's indexers). Returns a result line, or None with nothing done."""
    return None


def resummarise(awake):
    """Queue re-summaries of changed, still-used files (knowledge/summaries.py). Returns a result line or None."""
    return None


def archive_chunks(awake):
    """Archive faded soft chunks in knowledge.sqlite3 (the librarian owns that file and the per-kind half-lives)."""
    return None


class Dreamer:
    def __init__(self, engine=None, *, catch_up=None, resummarise=None, archive_chunks=None, clock=time.time,
                 monotonic=time.monotonic):
        self.engine, self.clock, self.monotonic = engine, clock, monotonic
        self.seams = {"catch_up": catch_up, "resummarise": resummarise, "archive_chunks": archive_chunks}
        self.state, self.woken, self._last = None, False, monotonic()
        self.db = None

    def _seam(self, name):
        return self.seams[name] or globals()[name]

    def _publish(self, db, topic, payload):
        lucy_store.publish(db, topic, "librarian", payload)

    def _state(self, db, state, why=""):
        if state != self.state:
            self.state = state
            self._publish(db, "dream.state", {"state": state, **({"why": why} if why else {})})

    def awake(self) -> bool:
        """Inside a long step: True once the owner is back. idle() runs at most every dream.wake_ms."""
        if self.woken:
            return True
        now = self.monotonic()
        if now-self._last >= float(_cfg("wake_ms"))/1000:
            self._last = now
            ok, _ = idle(self.clock(), self.db)
            self.woken = not ok
        return self.woken

    def dream(self, stop, db=None) -> list:
        """Steps while idle, checked between steps; returns the steps done. Stops when stop() is true, the owner or
        the machine is busy (awake/waiting), or nothing is left (waiting)."""
        if db is None:
            with lucy_store.connect() as own:
                return self.dream(stop, own)
        done = []
        self.woken = False
        while not stop():
            ok, why = idle(self.clock(), db)
            if not ok:
                self._state(db, "awake" if why == "owner active" else "waiting", why)
                break
            self._state(db, "dreaming")
            name = self.step(db)
            if name is None:
                self._state(db, "waiting", "nothing to do")
                break
            done.append(name)
        return done

    def step(self, db=None) -> str | None:
        """One step: the first in STEPS order with work. Publishes dream.step; returns its name, or None."""
        if db is None:
            with lucy_store.connect() as own:
                return self.step(own)
        self.db = db
        for name in STEPS:
            result = getattr(self, "_"+name)(db)
            if result:
                self._publish(db, "dream.step", {"name": name, "result": str(result)})
                return name
        return None

    # steps --------------------------------------------------------------------------------------------------------

    def _coalesce(self, db):
        import lucytop.plane.tasks as lucy_tasks
        if self.engine is None or lucy_pause.blocks(db, "task") or TASK not in lucy_tasks.definitions():
            return None
        if db.execute("SELECT 1 FROM tasks WHERE name=? AND state IN ('queued','running','waiting')", (TASK,)).fetchone() \
                or db.execute("SELECT 1 FROM actions WHERE kind='memory' AND state IN ('proposed','approved','running') AND "
                              "json_extract(payload,'$.op')='coalesce'").fetchone():
            return None
        now = self.clock()
        if db.execute("SELECT COUNT(*) FROM tasks WHERE name=? AND created>=?", (TASK, now-3600)).fetchone()[0] \
                >= int(_cfg("calls_per_hour")):
            return None
        seen = lucy_memory._meta(db, SEEN, [])
        group = self._group(db, seen)
        if not group:
            return None
        rows = [lucy_memory.get(db, m) for m in group]
        run = lucy_tasks.queue(db, TASK, "dream", now,
                               input={"members": [{"id": r["id"], "text": r["text"], "form": r["form"]} for r in rows]})
        if run is None:
            return None
        with db:
            lucy_memory._set_meta(db, SEEN, (seen+[_key(group)])[-SEEN_KEEP:])
        return f"queued {run} ({len(group)} memories)"

    def _group(self, db, seen):
        """Members of one cluster (merge candidates first) that are all pairwise at least memory.merge_similarity alike,
        at least memory.merge_min of them, not sent before."""
        groups = lucy_memory.clusters(db)
        noted = [c for c in lucy_memory._meta(db, lucy_memory.MERGE, []) if c in groups]
        alike, least = float(lucy_config.get("memory.merge_similarity")), int(lucy_config.get("memory.merge_min"))
        for cid in noted+[c for c in groups if c not in noted]:
            members = [m for m in groups[cid]["members"]
                       if (r := lucy_memory.get(db, m)) is not None and r["status"] == "active"]
            vecs = [self.engine.vector(lucy_memory.PREFIX+m) for m in members]
            members = [m for m, v in zip(members, vecs) if v is not None]
            if len(members) < least:
                continue
            m = np.array([v for v in vecs if v is not None], dtype=np.float32)
            sims = m @ m.T
            best = []
            for i in range(len(members)):
                pick = [i]
                for j in range(len(members)):
                    if j != i and all(sims[j, k] >= alike for k in pick):
                        pick.append(j)
                if len(pick) > len(best):
                    best = pick
            group = sorted(members[i] for i in best)
            if len(group) >= least and _key(group) not in seen:
                with db:
                    lucy_memory._set_meta(db, lucy_memory.MERGE, [c for c in noted if c != cid] or None)
                return group
        return None

    def _centroids(self, db):
        if self.engine is None or not lucy_memory._meta(db, lucy_memory.DIRTY, None):
            return None
        return f"{lucy_memory.recluster(db, self.engine)} clusters"

    def _archive(self, db):
        n = lucy_memory.archive_decayed(db, self.clock(), int(_cfg("archive_batch")))
        chunks = self._seam("archive_chunks")(self.awake)
        if not n and not chunks:
            return None
        return "; ".join(x for x in (f"{n} memories archived" if n else "", str(chunks or "")) if x)

    def _catch_up(self, db):
        return self._seam("catch_up")(self.awake)

    def _resummarise(self, db):
        return self._seam("resummarise")(self.awake)


def _key(group):
    return hashlib.sha256("\n".join(sorted(group)).encode()).hexdigest()[:16]


def accept(db, run, body, got):
    """The task runner's handler for a valid memory_coalesce output: one proposed `memory` action (op coalesce) the
    owner approves; nothing is merged before. Returns a rejection reason or None."""
    import lucytop.plane.actions as lucy_actions
    members = [m.get("id") for m in ((run.get("input") or {}).get("input") or {}).get("members") or [] if isinstance(m, dict)]
    if len(members) < 2:
        return "the run carries no members"
    if (why := lucy_memory.stale(db, {"op": "coalesce", "members": members})):
        return why
    text = lucy_store.mask_text(str(body.get("text") or ""))[0].strip()
    if not text:
        return "empty text"
    form = body.get("form") if body.get("form") in lucy_memory.FORMS else None
    body["proposed"] = lucy_actions.propose(
        db, "memory", f"coalesce {len(members)} memories: {text}"[:120], "safe", f"task:{run['name']}",
        {"op": "coalesce", "members": members, "text": text, "form": form},
        ttl=float(lucy_config.get("memory.ask_ttl_hours"))*3600)
    return None
