"""Dreaming (design 26 §4.11, plan 29 Task 9): memory upkeep while the owner and the machine are idle, never on a timer
of its own. Every step has a time budget (`dream.step_seconds`) and checks it, F12 and (while dreaming) the owner's
return between its units; a recompute of the clusters resumes across steps. The librarian calls `Dreamer.dream(stop)` from its loop; it works through small steps in priority order and
stops between steps as soon as `idle()` says no (inside a long step, `awake()` checks at most every `dream.wake_ms`).

Steps (each a few seconds or one task queued): coalesce one cluster (≥ `memory.merge_min` members at least
`memory.merge_similarity` alike → task `memory_coalesce`, whose text is only proposed: a `memory` action the owner approves,
applied by `memory.coalesce` in one transaction) → fragment one memory whose parts don't belong together (at least
`memory.fragment_min_chars`, its sentences in two or more groups at `memory.fragment_split` → task `memory_fragment`, its
parts proposed the same way and applied by `memory.fragment`: parts, an `index` memory, links re-pointed; pinned never
split) → tidy the Stacks (plan 42 T9, knowledge/stacktidy.py: index pages, stack_merge proposals, gists, cohere,
concept pages, set proposals; each once per dream) → recompute centroids (when members left) → archive faded memories (and,
through the librarian's seam, soft chunks) → the uncertain-belief cap (design 32 §16) → a catch-up indexing batch →
re-summaries. Chunk archiving and the last three are seams the librarian (Task 7) plugs in (with the mind's cap and file
summaries, Task 6); without them they do nothing.

Model calls: only `memory_coalesce` and `memory_fragment` through the task runner (daily budget there, F12 pauses it), never while paused, at most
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
import lucytop.storage.message as lucy_message

STATES = ("awake", "dreaming", "waiting")
STEPS = ("coalesce", "fragment", "stacks_index", "stacks_merge", "stacks_gist", "stacks_cohere", "stacks_concepts",
         "stacks_sets", "labels", "reflect", "norms", "test_hypotheses", "selfmod_review", "centroids", "archive",
         "hypotheses", "catch_up", "resummarise")
ONCE = ("labels", "reflect", "norms", "test_hypotheses", "selfmod_review")   # Stage 4b steps: at most once per dream()
STACKS = ("stacks_index", "stacks_merge", "stacks_gist", "stacks_cohere", "stacks_concepts", "stacks_sets")   # plan 42 T9
ONCE += STACKS   # (knowledge/stacktidy.py): each at most once per dream(), never while stacktidy.blocked()
OWNER_SOURCES = ("user", "lazy", "lucy-claude")   # journal sources that mean the owner (or a voice's turn) is active
TASK = "memory_coalesce"
FRAGMENT = "memory_fragment"
FRAGMENTED = "dream.fragmented"                   # state meta: memories (id and text hash) already examined for a split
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

def catch_up(stop):
    """One catch-up indexing batch (the librarian's indexers). Returns a result line, or None with nothing done."""
    return None


def resummarise(stop):
    """Queue re-summaries of changed, still-used files (knowledge/summaries.py). Returns a result line or None."""
    return None


def archive_chunks(stop):
    """Archive faded soft chunks in knowledge.sqlite3 (the librarian owns that file and the per-kind half-lives)."""
    return None


def hypotheses(stop):
    """The uncertain-belief cap (design 32 §16) over the state of mind: mind.Mind.cap_hypotheses (the librarian plugs
    it in). Returns a result line when it retired any, else None."""
    return None


def reflect(stop):
    """Queue one mind_reflect run over the working subgraph (knowledge/reflect.py queue_reflection, idle): the
    librarian plugs it in with the state of mind. A result line, or None."""
    return None


def norms(stop):
    """Rebuild the norms for a new window and fold the change batches they cover (knowledge/norms.py): the librarian
    plugs it in (it owns knowledge.sqlite3). A result line, or None."""
    return None


def test_hypotheses(stop):
    """Test the next batch of open hypotheses against trusted evidence (knowledge/hypotest.py test_hypotheses): the
    librarian plugs it in with the state of mind. A result line, or None."""
    return None


def selfmod_review(stop):
    """The self-modification review (plan 35 T10, knowledge/trial.py review(stop)): watch, decide or queue one proposal;
    stops between probes when the owner returns. When the review had nothing to do and the owner is still away, one
    self-tuning step (plan 46: knowledge/selfmod.py tune_step, which keeps the freeze, F12 and the pacing itself);
    then the explanations not yet journaled go to Stacks (knowledge/explain.py journal). Neither ever fails the dream."""
    import importlib
    got = importlib.import_module("lucytop.knowledge.trial").review(stop=stop)
    for what in ("tune", "journal"):
        if stop():
            break
        try:
            if what == "tune" and got is None:
                outcome, numbers = importlib.import_module("lucytop.knowledge.selfmod").tune_step()
                if outcome not in (None, "skipped", "watching"):
                    got = f"selfmod tune {outcome}: {numbers.get('name')}"
            elif what == "journal":
                importlib.import_module("lucytop.knowledge.explain").journal()
        except Exception as exc:
            lucy_config.warn(f"dreaming: selfmod {what} failed: {lucy_store.mask_text(repr(exc))[0][:200]}")
    return got


class Dreamer:
    def __init__(self, engine=None, *, embedder=None, catch_up=None, resummarise=None, archive_chunks=None, hypotheses=None,
                 labels=None, reflect=None, norms=None, test_hypotheses=None, selfmod_review=None, stacks_vectors=None,
                 clock=time.time, monotonic=time.monotonic):
        self.engine, self.embedder, self.clock, self.monotonic = engine, embedder, clock, monotonic
        self.seams = {"catch_up": catch_up, "resummarise": resummarise, "archive_chunks": archive_chunks,
                      "hypotheses": hypotheses, "labels": labels, "reflect": reflect, "norms": norms,
                      "test_hypotheses": test_hypotheses, "selfmod_review": selfmod_review}
        self.stacks_vectors = stacks_vectors   # () -> {page path: unit fast-space vector} (default: stacktidy.page_vectors)
        self.ran = set()   # the ONCE steps already run in this dream()
        self.state, self.woken, self._last = None, False, monotonic()
        self.db, self.deadline, self.dreaming = None, float("inf"), False
        self._recluster, self._cursor, self._looked, self._split_after = None, 0, {}, ""

    def _seam(self, name):
        return self.seams[name] or globals()[name]

    def _publish(self, db, topic, payload):
        lucy_store.publish(db, topic, "librarian", payload)

    def _state(self, db, state, why=""):
        if state != self.state:
            self.state = state
            self._publish(db, "dream.state", {"state": state, **({"why": why} if why else {})})

    def stop(self) -> bool:
        """Between units of a step: the step's dream.step_seconds are spent, F12 paused, or (while dreaming) the owner
        is back (awake(), at most every dream.wake_ms)."""
        return self.monotonic() >= self.deadline or (self.db is not None and lucy_pause.blocks(self.db, "task")) or \
            (self.dreaming and self.awake())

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
        self.woken, self.dreaming, self.ran = False, True, set()
        try:
            return self._dream(stop, db, done)
        finally:
            self.dreaming = False

    def _dream(self, stop, db, done):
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
        self.db, self.deadline = db, self.monotonic()+float(_cfg("step_seconds"))
        for name in STEPS:
            if name in ONCE:
                if name in self.ran or self.stop():
                    continue
                self.ran.add(name)
            with lucy_message.work(why=f"the machine was idle ({name})"):
                result = getattr(self, "_"+name)(db)
            if result:
                self._publish(db, "dream.step", {"name": name, "result": str(result)})
                return name
        return None

    # steps --------------------------------------------------------------------------------------------------------

    def _coalesce(self, db):
        import lucytop.plane.tasks as lucy_tasks
        if self.engine is None or self._recluster is not None or lucy_pause.blocks(db, "task") or \
                TASK not in lucy_tasks.definitions():
            return None   # (not while a cluster recompute is half written)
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
            lucy_memory._set_meta(db, SEEN, (seen+[_key(group)])[-lucy_config.number("dream.seen_keep", SEEN_KEEP):])
        return f"queued {run} ({len(group)} memories)"

    def _group(self, db, seen):
        """Members of one cluster (merge candidates first, then the rest from where the last step stopped) that are all
        pairwise at least memory.merge_similarity alike, at least memory.merge_min of them, not sent before. Only the
        dream.group_max members nearest the centroid are examined, a cluster unchanged since it was last examined is
        skipped, and stop() is checked between clusters."""
        groups = lucy_memory.clusters(db)
        noted = [c for c in lucy_memory._meta(db, lucy_memory.MERGE, []) if c in groups]
        rest = sorted(c for c in groups if c not in noted)
        self._cursor %= max(1, len(rest))
        order = noted+rest[self._cursor:]+rest[:self._cursor]
        alike, least = lucy_memory.threshold("merge_similarity"), int(lucy_config.get("memory.merge_min"))
        most = int(_cfg("group_max"))
        active = {r[0] for r in db.execute("SELECT id FROM memories WHERE status='active'")}
        active -= lucy_memory.summarised(db)   # doc 51: a summary and its sources stay apart, never merged again
        examined, places = 0, {c: i for i, c in enumerate(rest)}
        for cid in order:
            members = [m for m in groups[cid]["members"] if m in active]
            looked = _key(members)
            if len(members) < least or self._looked.get(cid) == looked:
                continue   # too small or unchanged since examined: not a unit of work
            if examined and self.stop():
                break
            examined += 1
            if cid in places:
                self._cursor = (places[cid]+1) % max(1, len(rest))
            self._looked[cid] = looked
            pairs = [(m, v) for m in members if (v := self.engine.vector(lucy_memory.PREFIX+m)) is not None]
            if len(pairs) < least:
                continue
            vecs = np.array([v for _, v in pairs], dtype=np.float32)
            near = np.argsort(-lucy_memory._dot(vecs, groups[cid]["centroid"]), kind="stable")[:most]
            vecs, names = vecs[near], [pairs[i][0] for i in near]
            sims = lucy_memory._dot(vecs, vecs.T)
            best = []
            for i in range(len(names)):
                pick = [i]
                for j in np.argsort(-sims[i], kind="stable"):
                    if j != i and sims[j, pick].min() >= alike:
                        pick.append(int(j))
                if len(pick) > len(best):
                    best = pick
            group = sorted(names[i] for i in best)
            if len(group) >= least and _key(group) not in seen:
                with db:
                    lucy_memory._set_meta(db, lucy_memory.MERGE, [c for c in noted if c != cid] or None)
                return group
        return None

    def _fragment(self, db):
        """Queue one memory_fragment run for the first active, unpinned memory (by id, from where the last step stopped)
        whose sentences fall into two or more groups (memory.splits). Each memory is examined once per text (meta
        FRAGMENTED); stop() is checked between memories."""
        import lucytop.plane.tasks as lucy_tasks
        if self.embedder is None or lucy_pause.blocks(db, "task") or FRAGMENT not in lucy_tasks.definitions():
            return None
        if db.execute("SELECT 1 FROM tasks WHERE name=? AND state IN ('queued','running','waiting')", (FRAGMENT,)).fetchone() \
                or db.execute("SELECT 1 FROM actions WHERE kind='memory' AND state IN ('proposed','approved','running') AND "
                              "json_extract(payload,'$.op')='fragment'").fetchone():
            return None
        now = self.clock()
        if db.execute("SELECT COUNT(*) FROM tasks WHERE name IN (?,?) AND created>=?", (TASK, FRAGMENT, now-3600)).fetchone()[0] \
                >= int(_cfg("calls_per_hour")):
            return None
        seen = lucy_memory._meta(db, FRAGMENTED, [])
        known, examined, found = set(seen), 0, None
        for r in self._long(db):
            key = _key([r["id"], r["text"]])
            if key in known:
                continue
            if examined and self.stop():
                break
            examined += 1
            self._split_after = r["id"]
            seen = (seen+[key])[-lucy_config.number("dream.seen_keep", SEEN_KEEP):]
            known.add(key)
            if (groups := lucy_memory.splits(r["text"], self.embedder)):
                found = (r, groups)
                break
        if examined:
            with db:
                lucy_memory._set_meta(db, FRAGMENTED, seen)
        if found is None:
            return None
        r, groups = found
        run = lucy_tasks.queue(db, FRAGMENT, "dream", now,
                               input={"memory": {"id": r["id"], "text": r["text"], "form": r["form"]}, "groups": groups})
        return f"queued {run} (split {r['id']} into {len(groups)})" if run else None

    def _long(self, db):
        """Active, unpinned, non-index memories of at least memory.fragment_min_chars, by id from the cursor round to it
        again, PAGE rows at a time."""
        least, start = int(lucy_config.get("memory.fragment_min_chars")), self._split_after
        for after, upto in ((start, None), ("", start or None)):
            while True:
                rows = db.execute("SELECT id, text, form FROM memories WHERE status='active' AND COALESCE(pinned,0)=0 AND "
                                  "COALESCE(hard,0)=0 AND form!='index' AND length(text)>=? AND id>? ORDER BY id LIMIT ?",
                                  (least, after, lucy_config.number("memory.page", lucy_memory.PAGE))).fetchall()
                rows = [r for r in rows if upto is None or r["id"] <= upto]
                if not rows:
                    break
                yield from rows
                after = rows[-1]["id"]
            if not start:
                return

    def _centroids(self, db):
        """Recompute the clusters when members left them: resumable across steps (Recluster), within the step's budget."""
        if self.engine is None or not lucy_memory._meta(db, lucy_memory.DIRTY, None):
            self._recluster = None
            return None
        if self._recluster is None:
            self._recluster = lucy_memory.Recluster(db, self.engine)
        r = self._recluster
        if not r.run(db, self.stop):
            return f"reclustering: {min(r.pos, len(r.ids))}/{len(r.ids)} memories"
        self._recluster = None
        return f"{r.count} clusters"

    def _archive(self, db):
        n = lucy_memory.archive_decayed(db, self.clock(), int(_cfg("archive_batch")), self.stop)
        chunks = self._seam("archive_chunks")(self.stop)
        if not n and not chunks:
            return None
        return "; ".join(x for x in (f"{n} memories archived" if n else "", str(chunks or "")) if x)

    def _hypotheses(self, db):
        return self._seam("hypotheses")(self.stop)

    # Stage 4b (plan 35 T11): each one step or one task, at most once per dream(); the ones that queue a model task
    # never run while paused (F12), and each checks stop() between its units.
    def _labels(self, db):
        """Queue one mind_label run for a new or changed group of memories (knowledge/reflect.py labels)."""
        if self.seams["labels"] is not None:
            return self.seams["labels"](self.stop)
        if lucy_pause.blocks(db, "task"):
            return None
        import lucytop.knowledge.reflect as lucy_reflect
        got = lucy_reflect.labels(db, self.clock())
        return f"asked to label {got[0]}" if got else None

    def _reflect(self, db):
        return None if lucy_pause.blocks(db, "task") else self._seam("reflect")(self.stop)

    def _norms(self, db):
        return self._seam("norms")(self.stop)

    def _test_hypotheses(self, db):
        return self._seam("test_hypotheses")(self.stop)

    def _selfmod_review(self, db):
        return None if lucy_pause.blocks(db, "task") else self._seam("selfmod_review")(self.stop)

    # Plan 42 T9: dreaming tidies the Stacks (knowledge/stacktidy.py). Each writes as the librarian, stops between its
    # units (stop(): the step budget, F12, the owner back) and does nothing while stacktidy.blocked() says why.
    def _tidy(self):
        import lucytop.knowledge.stacktidy as lucy_stacktidy
        return lucy_stacktidy

    def _safe(self, work):
        """A tidy step's result; a failing one (a Stacks folder refused, git or the library unreadable) is logged once
        per dream and counts as nothing to do, so it never stops the other steps."""
        try:
            return work()
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("dreaming: Stacks tidy step failed: %s: %s", type(exc).__name__, exc)
            return None

    def _vectors(self):
        if self.stacks_vectors is not None:
            return self.stacks_vectors()
        return self._tidy().page_vectors(self.engine)

    def _stacks_index(self, db):
        return self._safe(lambda: self._tidy().index(db, self.stop, now=self.clock()))

    def _stacks_merge(self, db):
        t = self._tidy()
        return None if t.blocked(db) else self._safe(lambda: t.duplicates(db, self.stop, self._vectors(), now=self.clock()))

    def _stacks_gist(self, db):
        return self._safe(lambda: self._tidy().gist(db, self.stop, now=self.clock()))

    def _stacks_cohere(self, db):
        t = self._tidy()
        return None if t.blocked(db) else self._safe(lambda: t.cohere(db, self.stop, self._vectors(), self.engine,
                                                                         now=self.clock()))

    def _stacks_concepts(self, db):
        return self._safe(lambda: self._tidy().concepts(db, self.stop, now=self.clock()))

    def _stacks_sets(self, db):
        return self._safe(lambda: self._tidy().sets(db, self.stop, now=self.clock()))

    def _catch_up(self, db):
        return self._seam("catch_up")(self.stop)

    def _resummarise(self, db):
        return self._seam("resummarise")(self.stop)


def _key(group):
    return hashlib.sha256("\n".join(sorted(group)).encode()).hexdigest()[:16]


def accept_fragment(db, run, body, got):
    """The task runner's handler for a valid memory_fragment output: one proposed `memory` action (op fragment) the owner
    approves; nothing is split before. Returns a rejection reason or None."""
    import lucytop.plane.actions as lucy_actions
    mid = (((run.get("input") or {}).get("input") or {}).get("memory") or {}).get("id")
    if not mid:
        return "the run carries no memory"
    if (why := lucy_memory.stale(db, {"op": "fragment", "member": mid})):
        return why
    parts = []
    for p in body.get("parts") or []:
        text = lucy_store.mask_text(str((p or {}).get("text") or ""))[0].strip() if isinstance(p, dict) else ""
        if text:
            parts.append({"text": text, "form": p.get("form") if p.get("form") in lucy_memory.FORMS else None})
    index = lucy_store.mask_text(str(body.get("index") or ""))[0].strip()
    if len(parts) < 2 or not index:
        return "a split needs two or more parts and an index"
    body["proposed"] = lucy_actions.propose(
        db, "memory", f"split {mid} into {len(parts)}: {index}"[:120], "safe", f"task:{run['name']}",
        {"op": "fragment", "member": mid, "parts": parts, "index": index},
        ttl=float(lucy_config.get("memory.ask_ttl_hours"))*3600)
    return None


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
