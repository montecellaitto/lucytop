"""The mind loop (doc 51 mechanisms 1, 2, 11 and 13): the librarian's thread that follows the bus, lets the mind perceive,
listen, attend, anticipate and form ideas, and keeps its file in bounds. The mind itself: knowledge/mind/__init__.py."""
import json
import re
import sys
import threading
import time
from collections import deque

import lucytop.core.config as lucy_config
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.mind.carry as lucy_carry
import lucytop.knowledge.mind.loops as lucy_loops
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

SPACE_KEY = "perception.space"   # mind meta: the storage-space streams' hourly means, kept across a restart
OPEN_KEY = "perception.open"     # mind meta: the open episodes (Loop.open_kinds), kept across a restart
METRIC_ROWS = 2000   # metrics rows one perception step reads at most (doc 51 mechanism 1)


class Loop(threading.Thread):
    """The mind loop in the librarian: follows the bus, ingests, ticks on events and every mind.tick_seconds, polls the
    perceived metric jobs (workloads) at most once a tick, resyncs after a bus gap, prunes to the cap."""
    PATTERNS = ("*",)   # doc 51 mechanism 1: every topic is a stream of what happens (knowledge/surprise.py); ingest picks its own
    STREAM_JOURNALS = ("journal.lucy-claude", "journal.librarian", "journal.user")   # their findings may be stream lines
    THOUGHTS = ("mind.share", "mind.working_set", "dream.step", "dream.state", "memory.novel", "memory.auto")   # rewrite views/thoughts.md

    stage = None

    def __init__(self, stop, similar=None):
        super().__init__(name="lucytop-mind", daemon=True)
        self.stop, self.similar, self.mind, self.ready = stop, similar, None, threading.Event()
        self.recalls = deque(maxlen=100)   # (agent, hits) from the recall socket's thread, applied on this one
        self.error, self.failing = "", 0
        self.hypotheses = {}               # Mind.hypotheses() after the last upkeep, for the librarian's status
        self.attention = {}                # voice -> {node: label}: its top mind.graph_nodes at the last tick
        self.uses = deque(maxlen=100)      # (voice, refs) a turn used (the prompt hook's context), applied on this thread
        self.notables = deque(maxlen=100)  # (voice, reason, task) notable events from other threads (a focus closed)
        self.changed = set()               # voices whose working set changed at the last attention (bridges)
        self.turns = set()                 # voices whose turn ended since the last tick (anticipated after it)
        self.last_tick, self.waiting = 0.0, False
        self.ideas = None                  # knowledge/ideas.py: ideas on the fly from stream lines and surprises (plan 44 T4c)
        self.on_samples = None             # called (on this thread; it must not block) when T1 wrote new samples
        import lucytop.knowledge.surprise as lucy_surprise
        self.perception = lucy_surprise.Perception()   # doc 51 mechanism 1: each stream's prediction, surprise, habituation
        self.metric_row, self.metric_minute = None, 0   # the metrics rows perceived so far (rowid, minute)
        self.change_row = None             # gone:<job>: the changes rows seen
        self.space_seen = {}               # {job: collected_at} of the storage-space readings perceived
        self.space_kept = None             # the hour the storage-space streams were last kept (mind meta SPACE_KEY)
        self.label_seen = {}               # {job: (collected_at, labels)} of the latest-only jobs' readings perceived
        self.raised_at = None              # wall time of the last machine surprise raised (at most one per RAISE_SECONDS)
        self.open_kinds = None             # kind -> [departure |value - expected|, expected, stream, at] it was raised
        # at, while it persists
        self.held = deque(maxlen=1024)     # (at, kind, stream, departure) of raises an open episode held back (read-only)
        # (mind meta OPEN_KEY; read on first use)

    def recalled(self, agent, hits):
        """Librarian.on_recall: queue what an agent recalled (the mind's connection belongs to this thread)."""
        self.recalls.append((agent, [{k: h.get(k) for k in ("id", "kind", "title", "ref", "text", "stack_kind", "cite", "status", "strength")}
                                     for h in hits if isinstance(h, dict)]))

    def used(self, voice, refs):
        """What a voice's turn used (the prompt hook, plan 35 T11): marked on this thread (Mind.mark_used)."""
        if voice in lucy_mind.VOICES:
            refs = [r for r in refs if isinstance(r, str)][:int(lucy_mind.setting("max_inputs"))]
            self.uses.append((voice, refs))
            import lucytop.knowledge.signals as lucy_signals
            lucy_signals.note_used(voice, refs)   # plan 46: the need-curve log; queued only, flushed at the tick

    def notable(self, voice, reason, task=None):
        """A notable event seen elsewhere (the librarian's closed focus): a snapshot on this thread."""
        if voice in lucy_mind.VOICES:
            self.notables.append((voice, reason, task))

    def status(self):
        """"running", "retrying (<reason>)" after a failed step, or "stopped (<reason>)" once the thread has ended."""
        if not self.is_alive():
            return f"stopped ({self.error or 'not running'})"
        return f"retrying ({self.error})" if self.failing else "running"

    def _step(self, name, fn, *args):
        """One step of the loop; an error is logged (masked) and counted, and the loop backs off, doubling from
        mind.retry_seconds to mind.retry_max_seconds; a success resets it."""
        try:
            got = fn(*args)
            self.failing = 0
            return got
        except Exception as exc:
            self.failing += 1
            self.error = lucy_mind.mask(f"{name}: {type(exc).__name__}: {exc}")[:200]
            print(f"mind {self.error}", file=sys.stderr, flush=True)
            self.stop.wait(min(float(lucy_mind.setting("retry_max_seconds")), float(lucy_mind.setting("retry_seconds"))*2**(self.failing-1)))
            return None

    def _attend(self):
        """After a tick: each voice's top mind.graph_nodes; a change publishes mind.working_set {voice, entered, left}
        (labels) and rewrites views/mind.md. Event-driven, never on a timer of its own."""
        changed = False
        for voice in lucy_mind.VOICES:
            now = {i["id"]: i["label"] for i in self.mind.working_set(voice, int(lucy_mind.setting("graph_nodes")))}
            old = self.attention.get(voice)
            self.attention[voice] = now
            if old is None:
                changed = True
                continue
            gone = [i for i in old if i not in now]   # a node erased since (the owner's forget) is never named again
            gone = [i for i in gone if self.mind.db.execute("SELECT 1 FROM nodes WHERE id=?", (i,)).fetchone()]
            entered, left = [now[i] for i in now if i not in old][:10], [old[i] for i in gone][:10]
            if entered or left:
                lucy_store.publish(self.mind.state(), "mind.working_set", voice, {"voice": voice, "entered": entered, "left": left})
                changed = True
                if entered:
                    self.changed.add(voice)
        if changed:
            lucy_mind.write_graph_view(self.mind)

    def _thoughts(self):
        import lucytop.knowledge.mind.thoughts as lucy_thoughts
        lucy_thoughts.write_view(state=self.mind.state(), mind_db=self.mind.db)

    # -- Stage 4b wiring (plan 35 T11): anticipation between turns, bridges on a working-set change, snapshots ----------
    def _recall(self, agent, hits):
        """What an agent recalled joins its activation; a voice's recall is also what its turn used (mark_used)."""
        self.mind.on_recall(agent, hits)
        if agent in lucy_mind.VOICES:
            self.mind.mark_used(agent, [h["id"] for h in hits if isinstance(h.get("id"), str) and not (h.get("status") == "archived" and h.get("strength") == "weak")])   # a weak match never wakes a faded idea

    def _voice_of(self, source, refs):
        """The voice an entry seeds (as ingest does): lucy for the collector, tasks and pane C; luke for the rest."""
        refs = refs if isinstance(refs, dict) else {}
        if refs.get("voice") in lucy_mind.VOICES:
            return refs["voice"]
        return "lucy" if source in ("collector", "task") or (source == "lucy-claude" and refs.get("pane") == "C") else "luke"

    def _entry(self, id):
        row = self.mind.state().execute("SELECT source, kind, text, refs FROM journal WHERE id=?", (id,)).fetchone()
        if row is None:
            return None
        try:
            refs = json.loads(row[3]) if row[3] else {}
        except ValueError:
            refs = {}
        return row[0], row[1], row[2] or "", refs if isinstance(refs, dict) else {}

    def _read(self, events):
        """(voices whose turn ended, [(voice, reason, task)] notable events) among a batch of bus events. Notable
        (knowledge/snapshot.py NOTABLE): an approved Decision (lucy), an episode that ended with an error entry, the
        owner's pin (luke); a closed focus comes from the librarian (notable())."""
        turns, notable = set(), []
        for e in events:
            topic, p = str(e.get("topic") or ""), e.get("payload") if isinstance(e.get("payload"), dict) else {}
            if topic == "action.approved":
                notable.append(("lucy", "decision_approved", None))
            elif topic == "episode.ended" and p.get("id"):
                state = self.mind.state()
                if state.execute("SELECT 1 FROM journal WHERE episode=? AND kind='error' LIMIT 1", (p["id"],)).fetchone():
                    last = state.execute("SELECT refs FROM journal WHERE episode=? ORDER BY id DESC LIMIT 1", (p["id"],)).fetchone()
                    try:
                        refs = json.loads(last[0]) if last and last[0] else {}
                    except ValueError:
                        refs = {}
                    notable.append((self._voice_of(p.get("source"), refs), "episode_error", None))
            elif topic.startswith("journal.") and p.get("kind") in ("reply", "finding") and p.get("id") is not None:
                entry = self._entry(p["id"])
                if entry is None:
                    continue
                source, kind, text, refs = entry
                if kind == "reply" and source == "lucy-claude":
                    turns.add(self._voice_of(source, refs))
                elif kind == "finding" and source == "user" and refs.get("memory") and text.startswith("pinned "):
                    notable.append(("luke", "pin", None))
        return turns, notable

    def _snapshot(self, voice, reason, task=None):
        import lucytop.knowledge.snapshot as lucy_snapshot
        return lucy_snapshot.snapshot(voice, reason, mind_db=self.mind.db, state=self.mind.state(), task=task)

    def _bridges(self, voice):
        """Bridge ideas from the voice's working-set entrants (no model); new ones may queue a reflection (its own
        triggers, daily cap and F12 pause)."""
        import lucytop.knowledge.reflect as lucy_reflect
        made = lucy_reflect.bridges(self.mind, voice)
        if made:
            lucy_reflect.queue_reflection(self.mind)
        return made

    def cycle(self, events, now):
        """_cycle(), what comes of it answering that something was noticed (a surprise and what was heard say more)."""
        with lucy_message.work(why="the mind noticed something"):
            self._cycle(events, now)

    def _cycle(self, events, now):
        """One pass of the loop over a batch of bus events: recalls and uses applied, events ingested, the thoughts
        view, then a tick (on events, at most every mind.tick_min_seconds, design 37 R6; and every mind.tick_seconds)
        with attention; after it bridges for the voices
        whose working set changed, anticipation for the voices whose turn ended, and snapshots on notable events."""
        while self.recalls:
            self._step("recall", self._recall, *self.recalls.popleft())
        while self.uses:
            voice, refs = self.uses.popleft()
            had = self.mind.db.execute("SELECT COUNT(*) FROM anticipated WHERE voice=? AND used=0", (voice,)).fetchone()[0]
            if self._step("used", self.mind.mark_used, voice, refs) == 0 and had and refs and self.ideas is not None:
                import lucytop.knowledge.ideas as lucy_ideas   # a missed anticipation: a surprise (ToM 5)
                self.ideas.surprise(lucy_ideas.words("missed", voice=voice, what=self.mind.label(refs[0])), voice)
        self._step("perceive", self._perceive, events)
        for e in events:
            try:
                self.mind.ingest(e)
            except Exception as exc:
                print(f"mind ingest failed: {lucy_mind.mask(str(exc))}", file=sys.stderr, flush=True)
        self._step("hear", self._hear, events)
        self._step("open loops", lucy_loops.fire, self.mind.state(), events)
        if any(e.get("topic") in self.THOUGHTS or (e.get("topic") in self.STREAM_JOURNALS and isinstance(
                e.get("payload"), dict) and e["payload"].get("kind") == "finding") for e in events):
            self._step("thoughts view", self._thoughts)
        turns, notable = self._step("read", self._read, events) or (set(), [])
        self.turns |= turns
        while self.notables:
            notable.append(self.notables.popleft())
        self.waiting = self.waiting or bool(events)   # events since the last tick (design 37 R6: ticks coalesce)
        if (self.waiting and now-self.last_tick >= float(lucy_mind.setting("tick_min_seconds"))) or \
                now-self.last_tick >= float(lucy_mind.setting("tick_seconds")):
            self.waiting = False
            if now-self.last_tick >= float(lucy_mind.setting("tick_seconds")):
                self._step("resync", self.mind.resync, [j for j in lucy_mind.perceived() if j in (lucy_config.get("collector.metric") or [])])
            self._step("metrics", self._metrics)
            self._step("space", self._space)
            self._step("labels", self._labels)
            began = time.monotonic()
            self._step("tick", self.mind.tick)
            self._signals(began)
            self._step("attention", self._attend)
            for voice in lucy_mind.VOICES:
                self._step("now", self.mind.update_now, voice)
            self.last_tick = now
            for voice in sorted(self.changed):
                self._step("bridges", self._bridges, voice)
            self.changed = set()
            for voice in sorted(self.turns):
                self._step("anticipate", self.mind.anticipate, voice)
            self.turns = set()
        for voice, reason, task in notable:
            self._step("snapshot", self._snapshot, voice, reason, task)
        if self.ideas is not None and self.ideas.due(now):
            self._step("ideas", self.ideas.step, now)

    def _hear(self, events):
        """What the loop hears in a batch (plan 44 T4c, T4d): the owner's line sets mind.now at once; for the ideas, a stream line
        of a voice or the owner (a You? line is data, unheard). Machine surprises come from _perceive (doc 51)."""
        import lucytop.knowledge.ideas as lucy_ideas
        for e in events:
            topic, p = str(e.get("topic") or ""), e.get("payload") if isinstance(e.get("payload"), dict) else {}
            if topic == "mind.now" and self.stage and p.get("by") in ("owner", "mike") and p.get("voice") in lucy_mind.VOICES:
                self.stage(self.mind, p["voice"], p.get("what"))
            if topic in ("journal.lucy-claude", "journal.user") and p.get("kind") == "finding" and p.get("id") is not None:
                entry = self._entry(p["id"])
                refs = entry[3] if entry else {}
                if refs.get("monologue") == lucy_mind.STREAM and refs.get("voice") in (*lucy_mind.VOICES, "owner") and refs.get("from") != "owner?":
                    if self.ideas is not None:
                        self.ideas.hear(refs["voice"], entry[2], lucy_message.line(self.mind.state(), p["id"]))
                    if refs["voice"] == "owner":   # the owner's latest line is the focus at once (plan 44 T4d)
                        to = [v for v in (refs.get("to") or lucy_mind.VOICES) if v in lucy_mind.VOICES] or list(lucy_mind.VOICES)
                        for v in to:
                            self.mind.set_now(v, re.sub(r"^→ \w+: ", "", entry[2]), None, "owner")

    # -- doc 51 mechanism 1: surprise-gated perception (knowledge/surprise.py) ----------------------------------------
    RAISE_SECONDS = 60   # at most one machine surprise raised (idea + mind.surprise wake) per this many seconds: the loudest

    def _perceive(self, events):
        """Each event into its stream's prediction (collector changes, bus topic rates, stream-line rates); a state.changed
        event carries its surprise σ into ingest (the attention gain's breakthrough); then what surprised is acted on."""
        import lucytop.knowledge.surprise as lucy_surprise
        got, churn = [], self._churn() if any(str(e.get("topic") or "").startswith("state.changed.") for e in events) else {}
        for e in events:
            topic, p = str(e.get("topic") or ""), e.get("payload") if isinstance(e.get("payload"), dict) else {}
            at = float(e.get("at") or self.mind.clock())
            got += self.perception.event(topic, e.get("source"), at)
            if topic.startswith("state.changed.") and not p.get("baseline"):
                job = topic[len("state.changed."):]
                one = self._gone(job, churn.pop(job, ()), at)
                if one is not None:
                    got.append(one)
                key = "changes:"+job
                if not self.perception.known(key):
                    usual = self._per_reading(job)
                    if usual is not None:
                        self.perception.prior(key, usual)
                try:
                    count = int(p.get("count") or 0)
                except (TypeError, ValueError):
                    continue
                one = self.perception.observe(key, count, at, rhythmic=False)
                if one is not None:
                    e["surprise"] = lucy_surprise.sigma(one.felt)
                    got.append(one)
            elif topic in self.STREAM_JOURNALS and p.get("kind") == "finding" and p.get("id") is not None:
                entry = self._entry(p["id"])
                refs = entry[3] if entry else {}
                if refs.get("monologue") == lucy_mind.STREAM and refs.get("voice") in (*lucy_mind.VOICES, "owner") and refs.get("from") != "owner?":
                    got += self.perception.line(refs["voice"], at)
        got += self.perception.roll(self.mind.clock())
        self._surprised(got)
        return got

    def _breach(self, s):
        """A departure now in words (doc 51 mechanism 1), for every reader (breach_words)."""
        return lucy_mind.breach_words(self.mind.state(), s.stream, s.value, s.expected)

    def _churn(self):
        """{job: [(kind, label)]}: the labels added and removed since the last call (changes rows after the last seen,
        bounded; the first call starts from now)."""
        state = self.mind.state()
        if self.change_row is None:
            self.change_row = state.execute("SELECT COALESCE(MAX(rowid), 0) FROM changes").fetchone()[0]
            return {}
        out = {}
        for rowid, job, kind, label in state.execute(
                "SELECT rowid, job, kind, label FROM changes WHERE rowid>? AND host=? AND kind IN ('added', 'removed') "
                "ORDER BY rowid LIMIT ?", (self.change_row, lucy_store.local_host(), METRIC_ROWS)).fetchall():
            self.change_row = rowid
            out.setdefault(str(job), []).append((kind, str(label)))
        return out

    def _gone(self, job, rows, at):
        """One reading of gone:<job> (doc 51 mechanism 1): how many stable labels vanished, a label being stable when it
        was there (since its last added row, else since the job's first history row) for at least WARMUP of the job's
        reading intervals (latest) and an hour (surprise.LEVEL_SECONDS: at a cadence of seconds, five readings is no
        stability). A rare-event stream, warm from the first such loss (its stability is that many
        readings without one): a stable label vanishing surprises whatever the row count (the backup volume gone); a
        label that came and went is churn, not counted, nor a repeated label's row that changed value. A state job's unchanged reading publishes nothing, so this
        is measured in time, not in events."""
        import lucytop.knowledge.surprise as lucy_surprise
        removed = [label for kind, label in rows if kind == "removed"]
        replaced = {}   # a repeated label is keyed by its value (store._identity): a row of it that changed value is
        for kind, label in rows:   # one removed and one added in the same reading, a change, not a loss
            if kind == "added":
                base = label.partition(lucy_store.FIELD_SEP)[0]
                replaced[base] = replaced.get(base, 0)+1
        gone, key = 0, "gone:"+job
        if removed:
            state, host = self.mind.state(), lucy_store.local_host()
            every = (state.execute("SELECT expires_at-collected_at FROM latest WHERE host=? AND job=?", (host, job)).fetchone() or [None])[0]
            first = state.execute("SELECT MIN(at) FROM history WHERE host=? AND job=?", (host, job)).fetchone()[0]
            for label in removed:
                base = label.partition(lucy_store.FIELD_SEP)[0]
                if replaced.get(base):
                    replaced[base] -= 1
                    continue
                came = state.execute("SELECT MAX(at) FROM changes WHERE host=? AND job=? AND label=? AND kind='added' AND at<?",
                                     (host, job, label, at)).fetchone()[0]
                start = came if came is not None else first
                gone += bool(every and every > 0 and start is not None and
                             at-start >= max(lucy_surprise.WARMUP*every, lucy_surprise.LEVEL_SECONDS))
        if gone and not self.perception.known(key):
            self.perception.prior(key, 0.0, 0.0, rare=True, rhythmic=False)
        elif gone:   # one episode per thing that went (DP): a label counts once (it must come back and be stable an hour
            self.perception.dishabituate(key)   # to count again), so a loss is never habituated to another's
        return self.perception.observe(key, gone, at, rare=True, rhythmic=False) if self.perception.known(key) else None

    def _forecasts(self):
        """Doc 51 mechanism 13: each forecast made (bus mind.forecast {stream, lead, bound}) and each hit (bus
        mind.forecast_hit {stream, made, lead}: the stream crossed the bound before the horizon), for
        signals.forecast_hits."""
        made, hits = self.perception.outcomes()
        state = self.mind.state()
        for stream, at, lead, bound, full in made:
            lucy_store.publish(state, "mind.forecast", "librarian", {"stream": lucy_mind.mask(stream), "at": at, "lead": lead,
                                                                      "bound": round(bound, 4), "full": full})
        for stream, at, hit in hits:
            lucy_store.publish(state, "mind.forecast_hit", "librarian", {"stream": lucy_mind.mask(stream), "made": at,
                                                                          "lead": round(hit-at, 1)})

    def _per_reading(self, job):
        """The rows one reading of job usually changes (its norm node's per_reading, knowledge/norms.py), or None."""
        row = self.mind.db.execute("SELECT meta FROM nodes WHERE id=?", (f"norm:{job}",)).fetchone()
        try:
            usual = json.loads(row[0]).get("per_reading") if row and row[0] else None
            return None if usual is None else float(usual)
        except (ValueError, TypeError, AttributeError):
            return None

    def _metrics(self):
        """The collector's newest per-minute metric averages (rows after the last seen, bounded) into their streams,
        seeded by their norms (mean, p10-p90: tasks._norms, read once a day off this thread)."""
        import lucytop.knowledge.surprise as lucy_surprise
        import lucytop.plane.tasks as lucy_tasks
        state = self.mind.state()
        if self.metric_row is None:   # start from now: history is the norms' job
            self.metric_row = state.execute("SELECT COALESCE(MAX(rowid), 0) FROM metrics").fetchone()[0]
            return []
        rows = state.execute("SELECT rowid, job, label, minute, avg FROM metrics WHERE rowid>? AND host=? ORDER BY rowid LIMIT ?",
                             (self.metric_row, lucy_store.local_host(), METRIC_ROWS)).fetchall()
        norms, got = lucy_tasks._norms(self.mind.clock()) if rows else {}, []
        for rowid, job, label, minute, avg in rows:
            self.metric_row = rowid
            if avg is None or int(minute) < self.metric_minute:   # a rollup row (hourly, daily) of the past: not a reading
                continue
            self.metric_minute = int(minute)
            key = f"metric:{job}:{label}"
            m = ((norms or {}).get(job) or {}).get(label)
            band = None
            if isinstance(m, dict):
                try:
                    band = lucy_surprise.band(m["p10"], m["p90"])
                except (KeyError, TypeError, ValueError):
                    pass
            if band and not self.perception.known(key):
                self.perception.prior(key, *band)
            one = self.perception.observe(key, avg, (int(minute)+.5)*60.0)   # the minute's mean is at its middle
            # (its hour's rhythm bucket, not the next one's)
            if band:
                self.perception.norm(key, *band)   # the forecast's fixed bound (mechanism 13), renewed with each window
            if one is not None:
                got.append(one)
        self._surprised(got)
        return got

    def _space(self):
        """Storage-space readings (surprise.storage: a volume's free amount, else its used percent) from each job's
        newest reading (latest: a volatile gauge writes no history), each new reading once, into its full forecast
        (doc 51 mechanism 13 against the real limit). Free wins over percent within a job (the finer signal)."""
        import lucytop.knowledge.surprise as lucy_surprise
        state, got = self.mind.state(), []
        if self.space_kept is None:   # a restart: the hourly means kept, not FULL_POINTS hours of waiting again
            row = self.mind.db.execute("SELECT value FROM meta WHERE key=?", (SPACE_KEY,)).fetchone()
            try:
                self.perception.restore(json.loads(row[0]) if row else None)
            except (TypeError, ValueError):
                pass
            self.space_kept = int(self.mind.clock()//3600)
        for job, at, rows in state.execute("SELECT job, collected_at, rows FROM latest WHERE host=? AND error IS NULL AND "
                                           "(rows LIKE '%free%' OR rows LIKE '%used%') LIMIT ?",
                                           (lucy_store.local_host(), METRIC_ROWS)).fetchall():
            if at is None or self.space_seen.get(job) == at:
                continue
            self.space_seen[job] = at
            try:
                rows = json.loads(rows)
                found = [(label, lucy_surprise.storage(label, lucy_store.row_value(row)))
                         for label, row in zip(lucy_store.row_keys(rows), rows)]
            except (TypeError, ValueError):
                continue
            free, taken = any(f and f[1] == 0 for _, f in found), set()
            for label, f in found:   # volumes sharing a container read the same free space: one stream
                if f and (f[1] == 0 or not free) and f not in taken:
                    taken.add(f)
                    one = self.perception.level(f"space:{job}:{label}", f[0], float(at), f[1])
                    if one is not None:
                        got.append(one)
        hour = int(self.mind.clock()//3600)
        if got or hour != self.space_kept:   # kept once an hour, and with each forecast (its pending state)
            self.space_kept = hour
            with self.mind.db:
                self.mind.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (SPACE_KEY, json.dumps(self.perception.spaces())))
        self._surprised(got)
        return got

    def _labels(self):
        """Doc 51 mechanism 1 for the jobs kept only as their newest reading (collector.metric: no changes rows, e.g.
        workloads' row per process): the labels that came or went since the last reading seen, observed as
        changes:<job> like a state job's changes, so a burst of new processes surprises whatever the job's size."""
        jobs = [str(j) for j in lucy_config.get("collector.metric") or []]
        if not jobs:
            return []
        state, got = self.mind.state(), []
        for job, at, rows in state.execute(f"SELECT job, collected_at, rows FROM latest WHERE host=? AND error IS NULL AND "
                                           f"job IN ({','.join('?'*len(jobs))})", (lucy_store.local_host(), *jobs)).fetchall():
            seen = self.label_seen.get(job)
            if at is None or (seen and seen[0] == at):
                continue
            try:
                labels = set(lucy_store.row_keys(json.loads(rows)))
            except (TypeError, ValueError):
                continue
            self.label_seen[job] = (at, labels)
            if seen is not None:
                one = self.perception.observe("changes:"+job, len(labels ^ seen[1]), float(at), rhythmic=False)
                if one is not None:
                    got.append(one)
        self._surprised(got)
        return got

    def _surprised(self, got):
        """What surprised (doc 51 principle 1): felt at least mind.surprise_attend reaches attention, the stream's job
        node raised in every voice at the gain's breakthrough (tasks.surprise_gain); the loudest felt at least
        mind.surprise_raise is raised, at most once per RAISE_SECONDS: an idea, and on a machine stream the bus
        mind.surprise with wake true (Initiative's machine event, principle 8). One episode raises once per kind
        (_episodes): a kind already raised stays quiet while its departure persists (gone:<job> aside: each thing that
        went is its own episode, _gone counts a label once until it is back and stable), unless the departure itself (|value -
        expected|, in the stream's units: its z also grows with the spread the episode adds) grows past
        surprise.HABIT_SPAN times the raised one. Arithmetic only, never a model."""
        import lucytop.knowledge.ideas as lucy_ideas
        import lucytop.knowledge.surprise as lucy_surprise
        import lucytop.plane.tasks as lucy_tasks
        self._forecasts()
        attended = [s for s in got if s.attended]
        for s in attended:
            parts = s.stream.split(":")
            node = f"job:{parts[1]}" if parts[0] in ("changes", "metric") and len(parts) > 1 else None
            if node and self.mind.db.execute("SELECT 1 FROM nodes WHERE id=?", (lucy_mind.mask(node),)).fetchone():
                gain = lucy_tasks.surprise_gain(lucy_mind.setting("gain"), lucy_surprise.sigma(s.felt))
                self.mind.associate([node], lucy_surprise.sigma(s.felt))   # mechanism 2: what was active predicted it
                for voice in lucy_mind.VOICES:
                    self.mind.inject(voice, [node], gain, tag="surprise")
        kinds = self._episodes(got)
        open_ = lambda s: s.lead is None and not s.stream.startswith("gone:") and kinds[s] in self.open_kinds and \
            abs(s.value-s.expected) <= lucy_surprise.HABIT_SPAN*self.open_kinds[kinds[s]][0]
        loud = [s for s in attended if s.felt >= lucy_surprise.setting("surprise_raise")]
        self.held.extend((self.mind.clock(), kinds[s], s.stream, round(abs(s.value-s.expected), 4)) for s in loud if open_(s))
        loud = [s for s in loud if not open_(s)]
        if not loud:
            return None
        now = self.mind.clock()
        s = max(loud, key=lambda x: (x.full, x.raised, x.felt))
        if self.raised_at is not None and now-self.raised_at < self.RAISE_SECONDS and not s.full:   # a full forecast
            return None   # wakes once per pending forecast, so the cooldown never drops it
        self.raised_at = now
        if s.lead is None and not s.stream.startswith("gone:"):   # a departure opens an episode; a forecast (attention,
            # or a full one: once per pending) never, nor a loss (gone:<job>: one per thing that went, _gone)
            self.open_kinds[kinds[s]] = [abs(s.value-s.expected), s.expected, s.stream, now]
            self._keep_open()
        name = s.stream.split(":", 1)[1] if ":" in s.stream else s.stream
        if s.lead is None:
            why = self._breach(s)
        elif s.full:   # mechanism 13 against the real limit: acted on before the event
            why = lucy_ideas.words("full", stream=name, value=f"{s.value:.3g}", lead=lucy_mind._ago(s.lead))
        else:   # mechanism 13: a forecast surprise, before the event
            why = lucy_ideas.words("forecast", stream=name, value=f"{s.value:.3g}", bound=f"{s.bound:.3g}",
                                   lead=lucy_mind._ago(s.lead))
        kind = lucy_surprise.kind(s.stream, s.value, s.expected, s.lead, s.full, s.bound)   # a full forecast may trigger a habit too
        with lucy_message.work(why=lucy_mind.mask(why)):   # the surprise itself is said below, once it is known whether a habit answered
            habit = self._habit(kind) if s.raised else None   # mechanism 12: an approved habit answers it, no voice woken
        detail = {"stream": s.stream, "value": s.value, "expected": round(s.expected, 4), "z": s.z, "felt": s.felt,
                  "wake": s.raised and habit is None, "kind": kind, **({"habit": habit} if habit else {}),
                  **({"episode": True} if s.lead is None and not s.stream.startswith("gone:") else {}),   # it opened an episode (open_kinds): closed by mind.episode
                  **({"lead": s.lead, "bound": round(s.bound, 4), "full": s.full} if s.lead is not None else {})}
        if self.ideas is not None:
            self.ideas.surprise(why, **detail)
        else:
            lucy_store.publish(self.mind.state(), "mind.surprise", "librarian", {"voice": None, "why": lucy_mind.mask(why), **detail})
        return s

    def _episodes(self, got):
        """{surprise: its kind} of one batch of readings; an open episode (a kind raised, open_kinds) ends when its
        stream (the job of a metric) is read back inside the normal in that direction (no reading of it departs by
        surprise_attend or more): only then may the kind raise again at any size. Per-row habituation stays for
        attention; this is the wake's gate, per kind (job and direction)."""
        import lucytop.knowledge.surprise as lucy_surprise
        kinds = {s: lucy_surprise.kind(s.stream, s.value, s.expected, s.lead, s.full, s.bound) for s in got}
        if self.open_kinds is None:
            row = self.mind.db.execute("SELECT value FROM meta WHERE key=?", (OPEN_KEY,)).fetchone()
            try:
                got_open = json.loads(row[0]) if row else {}
            except (TypeError, ValueError):
                got_open = {}
            self.open_kinds = {str(k): v for k, v in got_open.items() if isinstance(v, list) and len(v) == 4} \
                if isinstance(got_open, dict) else {}
        if self.open_kinds:
            attend, read, away = lucy_surprise.setting("surprise_attend"), set(), set()
            for s, k in kinds.items():
                if s.lead is None:
                    read.update((k.rsplit(" ", 1)[0]+" up", k.rsplit(" ", 1)[0]+" down"))
                    if s.z >= attend:
                        away.add(k)
            closed = [k for k in self.open_kinds if k in read and k not in away]
            for k in closed:   # the episode's end, on the bus: outcomes links an act to an open episode's kind
                dep, expected, stream, at = self.open_kinds.pop(k)
                now = next((x.value for x in kinds if x.stream == stream), None)   # back near where it was raised from,
                by = None if now is None else "normal" if abs(now-expected) < dep/2 else "learned"   # or the normal moved
                lucy_store.publish(self.mind.state(), "mind.episode", "librarian",
                                   {"kind": lucy_mind.mask(k), "closed": True, "opened": at, "by": by})
            if closed:
                self._keep_open()
        return kinds

    def _keep_open(self):
        with self.mind.db:
            self.mind.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (OPEN_KEY, json.dumps(self.open_kinds)))

    def _habit(self, kind):
        """Doc 51 mechanism 12: the approved habit queued for this kind of surprise (llm/chains.py habit_run), or None
        (none, F12, or an error: the surprise wakes as before)."""
        import lucytop.llm.chains as lucy_chains
        try:
            return lucy_chains.habit_run(self.mind.state(), kind)
        except Exception as exc:
            print(f"mind habit: {lucy_mind.mask(str(exc))[:200]}", file=sys.stderr, flush=True)
            return None

    def _signals(self, began):
        """Plan 46 (knowledge/signals.py): the tick's duration (the tick_p95_ms guard), then the queued recalls and uses
        written to the need-curve log on this thread's connection (bounded: signals.QUEUE_MAX); new rows call
        on_samples (the librarian's event-driven self-tuning, selfmod.kick)."""
        import lucytop.knowledge.signals as lucy_signals
        lucy_signals.note_tick((time.monotonic()-began)*1000)
        if self._step("need curve", lucy_signals.flush, self.mind.db):
            self._sampled()

    def _sampled(self):
        """on_samples, outside _step: its success must not reset the loop's failure count for other steps."""
        if self.on_samples is not None:
            try:
                self.on_samples()
            except Exception as exc:
                why = lucy_mind.mask(f"{type(exc).__name__}: {exc}")[:200]
                print(f"mind self-tuning kick: {why}", file=sys.stderr, flush=True)

    def _day(self):
        """Plan 46: today's signal values kept once a day (signals.record; the baseline self-tuning compares with), and
        a flagged read-only measure explained in the librarian's stream (signals.explain, T4e)."""
        import lucytop.knowledge.signals as lucy_signals
        lucy_signals.ensure(self.mind.db)
        if not self.mind.db.execute("SELECT 1 FROM signal_days WHERE day=? LIMIT 1", (lucy_signals._day(time.time()),)).fetchone():
            values = lucy_signals.record(self.mind.db, state=self.mind.state())
            self._sampled()
            lucy_signals.explain(self.mind.state(), self.mind.db, values)   # plan 46 T4e: a flagged measure, said once

    def _upkeep(self):
        self._step("signals", self._day)
        lucy_carry.up_to_date(self.mind.state())
        self.mind.prune()
        with self.mind.db:
            self.mind.cap_hypotheses()
        self.hypotheses = self.mind.hypotheses()

    def _close(self):
        if self.mind is not None:
            try:
                self.mind.close()
                if self.mind._state is not None:
                    self.mind._state.close()
            except Exception:
                pass
            self.mind = None

    def _start(self):
        import lucytop.plane.bus as lucy_bus
        self.mind = lucy_mind.Mind(similar=self.similar)
        lucy_carry.up_to_date(self.mind.state())
        import lucytop.knowledge.ideas as lucy_ideas
        self.ideas = lucy_ideas.Ideas(self.mind, self.similar)
        after = self.mind.state().execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
        self.mind.resync()
        return lucy_bus.Follower(self.PATTERNS, after=after)   # nothing published after the resync is missed

    def run(self):
        follower = None
        try:
            while follower is None and not self.stop.is_set():   # a store that cannot be opened yet: retry, backing off
                follower = self._step("start", self._start)
                if follower is None:
                    self._close()
            self.ready.set()
            last_prune = 0.0
            while not self.stop.is_set():
                self.cycle(follower.drain(), time.monotonic())
                now = time.monotonic()
                if now-last_prune >= lucy_config.number("mind.prune_seconds", 60):
                    self._step("prune", self._upkeep)
                    last_prune = now
                self.stop.wait(.5)
            self.error = self.error if self.failing else "stopped with the librarian"
        except BaseException as exc:
            self.error = lucy_mind.mask(f"{type(exc).__name__}: {exc}")[:200]
            print(f"mind loop stopped: {self.error}", file=sys.stderr, flush=True)   # the thread ends; status() says why
        finally:
            if follower is not None:
                follower.close()
            self._close()
