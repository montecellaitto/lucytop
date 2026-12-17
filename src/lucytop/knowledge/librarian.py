"""The librarian (design 26 §4.2 and §6a.4, plan 29 Task 7): its own process, collector scope `librarian`, a child the
collector of scope all/service supervises beside the task runner when `knowledge.enabled` (plane/collector.py
CHILDREN). Lock `collector-librarian.lock` (taken by the collector's main(), so it is never spawned twice) and
heartbeat scope `librarian`, which no collector alive() caller counts.

It is the only writer of knowledge.sqlite3 and the only process that embeds: it loads the embedder (or stays
keyword-only with the reason in library meta `librarian.model`), loads and saves the vector engine snapshot
(`<data_dir>/knowledge-vectors.npz`, atomic; at most every `knowledge.snapshot_seconds` and at shutdown, design 37 R3;
it counts towards `knowledge.max_mb`), runs the first-start pass in ORDER, then re-checks on events
(`knowledge.reindex {name}`) and sweeps every `knowledge.sweep_hours`; it publishes `knowledge.progress {indexer, done,
total}` (at most one per `knowledge.progress_seconds`; each indexer's final count always) and answers recall() on
`<data_dir>/recall.sock` (knowledge/recall.py).

Reading goes only through the indexers, which read only through the guard (never-read list, roff_safe, tools in a
private empty working folder); the process itself runs at nice 10 from a private empty working folder. F12 pause
(source `task`) stops indexing and embedding between sources and slices; a halted pass resumes from its indexer when the
pause ends. Recall keeps answering while paused (no model call, cheap). Every wait is bounded.

It also keeps the rest of the knowledge stack: the `summaries` step of a pass decays file summaries and asks for the
wanted ones (knowledge/summaries.py), and a finished `file_summary` run's answer is stored (summaries.apply); while idle
it embeds new memories (memory.index), hands each newly embedded soft item to memory.candidate() and, every
DREAM_SECONDS, lets the Dreamer (knowledge/dream.py) dream, with its seams plugged in: chunk archiving (summaries.decay),
re-summaries (summaries.ask) and the uncertain-belief cap over the state of mind (mind.Mind.cap_hypotheses)."""
from collections import deque
from contextlib import closing
import fnmatch
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time

import numpy as np

import lucytop.core.config as lucy_config
import lucytop.knowledge.embed as lucy_embed
import lucytop.knowledge.engine as lucy_engine
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.spaces as lucy_spaces
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

ORDER = ("manuals", "apps", "settings", "lucytop", "stacks", "memories", "filemap", "usage", "summaries")
FRESH = ("stacks", "memories")  # queued at every start (versioned: cheap when nothing changed), before any sweep
STACK_TOPICS = ("stack.write", "stack.archive", "stack.revert", "stack.adopt")   # a page changed: re-index, coalesced
# by stacks.index_coalesce_ms (plan 42 T4a); the mtime sweep stays the backstop for the owner's own edits
# An active memory's vector is the engine's memory:<id> row (knowledge/memory.py index); its library chunk only feeds FTS.
# An archived memory's chunk vector joins the fast engine under its own kind, so memory.py never mistakes it for one.
_NOT_ACTIVE_MEMORY = "NOT (c.kind='memory' AND COALESCE(json_extract(d.meta,'$.status'),'active')='active')"
SNAPSHOT = "knowledge-vectors.npz"
# Doc 51 step 1 (mechanism 3, §5 row 3.4): what is experienced becomes library items (source "experience"), recalled by
# meaning; the exact records stay in the journal, episodes, changes and events (§4) and an item goes when its record goes.
EXPERIENCE = ("line", "act", "episode", "change", "reading")   # their library kinds (reading: a job's latest, what is
# seen now, one item per job replaced as it changes, with the job's norm or that none is learnt yet)
EXPERIENCE_TOPICS = ("journal.*", "episode.ended", "librarian.summary")   # bus events that start a coalesced pass
LINES = ("user:finding", "lucy-claude:finding", "lucy-claude:reply", "librarian:finding", "task:finding", "lazy:request",
         "lazy:reply")   # journal source:kind of conversation and stream lines (a finding only as a stream or focus line)
ACTS = ("lucy-claude:action", "lucy-claude:command", "lucy-claude:approval", "lazy:command", "control:*")   # journal acts
EVENT_ITEMS = {"librarian.summary": "line", "plan.handoff": "act", "plan.result": "act", "initiative.act": "act",
               "stack.read": "act", "stack.revert": "act", "llm.call": "act"}   # bus lines and the acts the journal does
# not echo; a call is experienced only when it failed (the model unreachable: time passed unheard)
XP_CHECKS = {"journal": "SELECT 1 FROM journal WHERE id=?", "event": "SELECT 1 FROM events WHERE id=?",
             "change": "SELECT 1 FROM changes WHERE rowid=?", "episode": "SELECT 1 FROM episodes WHERE id=?",
             "reading": "SELECT 1 FROM latest WHERE job=?"}
TOPICS = ("knowledge.reindex", "task.finished", "init.run", "stack.read", *STACK_TOPICS, *EXPERIENCE_TOPICS)   # init.run: an initialization recipe (knowledge/init.py)
SUMMARY_TASK = "file_summary"   # its answers are stored here (knowledge/summaries.py apply), never by the task runner
READ_KEPT = 200                 # waking lines whose wake packet's newest reading the loop check keeps (newest)
CANDIDATES = 50                 # soft items handed to memory.candidate() per call at most
MEMORY_SECONDS = 5.0            # between memory upkeeps (embed new memories, candidates) while idle
FOCUS_CHUNK, FOCUS_CHUNKS = 1500, 8   # characters per chunk of a closed focus, and chunks kept
DREAM_SECONDS = 30.0            # between dream() calls while idle (dreaming itself checks the owner and the machine)
CHECK_SECONDS, CHECK_FLOOR = 120, 30   # stacks.index.check_seconds default; never more often than the floor (in code)
CHECK_BUDGET = 5.0              # seconds one stat-only check may walk the Stacks tree (then it stops: no pass asked)
VOICE_SET_MAX = 50              # part_of hypotheses one set not the owner's resolves into, at most (one big voice set
# can't crowd the mind); the owner's sets are bounded by the indexer's REFS_MAX only
LINKS = "stacks.links"          # library meta: {doc id: fingerprint} of the docs whose references are in the mind
ACCESS_PATH = "System Settings › Privacy & Security › Files and Folders"   # where the owner grants a refused folder
LOAD = object()   # Librarian(embedder=LOAD): load the configured model at start


def setting(key):
    return lucy_config.get("knowledge."+key)


def snapshot_path():
    return lucy_spaces.snapshot("fast")


def reindex(db, name=None):
    """Ask the running librarian to re-check one indexer (None: all of them) now."""
    if name is not None and name not in ORDER:
        raise ValueError(f"unknown indexer {name!r} (one of {', '.join(ORDER)})")
    return lucy_store.publish(db, "knowledge.reindex", "control", {"name": name})


DREAM_WORDS = {"awake": "awake", "waiting": "waiting for idle"}   # dream.state as the Librarian row and --knowledge say it


def _newest(db, topic, after=0):
    row = db.execute("SELECT id, at, payload FROM events WHERE topic=? AND id>? ORDER BY id DESC LIMIT 1", (topic, after)).fetchone()
    if row is None:
        return None
    try:
        payload = json.loads(row[2])
    except (TypeError, ValueError):
        payload = None
    return {"id": row[0], "at": row[1], "payload": payload if isinstance(payload, dict) else {}}


def activity(db):
    """What the librarian last said on the bus (state store events): {"dream": "awake" | "dreaming: <step>" | "waiting
    for idle", "why", "progress": {indexer, done, total, at} | None}. No dream.state yet reads as awake."""
    state = _newest(db, "dream.state")
    word, why = "awake", ""
    if state is not None:
        got = state["payload"].get("state")
        why = str(state["payload"].get("why") or "")
        if got == "dreaming":
            step = _newest(db, "dream.step", state["id"])
            word = f"dreaming: {step['payload'].get('name')}" if step else "dreaming"
        else:
            word = DREAM_WORDS.get(got, str(got))
    progress = _newest(db, "knowledge.progress")
    return {"dream": word, "why": why, "progress": dict(progress["payload"], at=progress["at"]) if progress else None}


def status(wait=None):
    """{"up": True, ...} from the librarian's recall socket, or {"up": False}; bounded by wait (knowledge.recall_wait)."""
    reply = lucy_recall.ask({"status": True}, float(setting("recall_wait")) if wait is None else wait)
    return {"up": True, **reply} if reply and "pid" in reply else {"up": False}


def _xp_who(source, kind, refs):
    """Who said or did a journal record: owner, owner? (a You? line), lucy, luke, librarian, or its source."""
    if refs.get("from") == "owner?":
        return "owner?"
    if refs.get("voice") in ("owner", "lucy", "luke", "librarian"):
        return refs["voice"]
    if source == "user" or (source == "lazy" and kind in ("request", "command")):
        return "owner"
    return {"C": "lucy", "CC": "luke"}.get(refs.get("pane"), source) if source == "lucy-claude" else str(refs.get("from") or source)


def _xp_local(text, refs):
    """A record no cloud model may see: the local-only mark, or refs naming a kept-local page (stacks.cloud_ok)."""
    return lucy_stacks.fenced(text) or lucy_stacks.fenced(json.dumps(refs)) or not lucy_stacks.cloud_ok(
        {k: refs.get(k) for k in ("source", "page", "sources", "local_only", "hints")})


def _xp_item(kind, id, ref, who, at, conf, text, local, importance=None, **meta):
    """(doc, chunks) of one item: who, when (the record's exact time) and how sure in meta and title, the raw text."""
    size, most = lucy_config.number("knowledge.focus_chunk_chars", FOCUS_CHUNK), lucy_config.number("knowledge.focus_chunks", FOCUS_CHUNKS)
    text = str(text or "")
    title = f"{kind} · {who if isinstance(who, str) else ', '.join(who)} · {time.strftime('%Y-%m-%d %H:%M', time.localtime(at))} · {conf}"
    return ({"id": id, "kind": kind, "source": "experience", "ref": ref, "hard": False, "at": at, "title": title,
             "importance": lucy_config.number("knowledge.focus_importance", 0.5) if importance is None else importance,
             "meta": {"who": who, "at": at, "conf": conf, **meta, **({"local_only": True} if local else {})}},
            [text[i:i+size] for i in range(0, min(len(text), size*most), size)])


def _xp_kind(source, kind, text, refs):
    """'line', 'act' or None for a journal row (narrations and memories' own lines are not; memories are items)."""
    if refs.get("narrator") or refs.get("memory") or not str(text or "").strip():
        return None
    if any(fnmatch.fnmatchcase(f"{source}:{kind}", p) for p in ACTS):
        return "act"
    if kind == "finding" and refs.get("monologue") not in ("stream", "focus"):
        return None
    return ("act" if refs.get("act") else "line") if any(fnmatch.fnmatchcase(f"{source}:{kind}", p) for p in LINES) else None


def _current_line(state, row):
    return not lucy_pause.blocks(state, "task") and state.execute(
        "SELECT 1 FROM journal WHERE id=? AND at=? AND source=? AND kind=? AND episode IS ? AND text=? AND refs IS ?",
        tuple(row)).fetchone() is not None


def _xp_journal(row, state=None):
    id, at, source, kind, episode, text, refs = row
    refs = lucy_recall._loads(refs, {})
    item = _xp_kind(source, kind, text, refs)
    if item is None:
        return None
    who, act = _xp_who(source, kind, refs), refs.get("act") if isinstance(refs.get("act"), dict) else {}
    conf = ("ok" if act.get("ok") else "failed") if act else str(refs.get("confidence") or {"owner": "owner", "owner?": "unsure who"}.get(who, "unconfirmed"))
    import lucytop.knowledge.memory as lucy_memory
    import lucytop.knowledge.outcomes as lucy_outcomes
    corrects = who == "owner" and (lucy_memory._matches(str(text), "correct_patterns")
                                   or (lucy_outcomes._label_of(row[:4]+row[5:7]) or ("",))[0] == "corrected")
    import lucytop.knowledge.mind.wake as lucy_wake
    denied = lucy_wake.denied(text, state, refs.get("to"), id) if who == "owner" and not corrects and state is not None else []
    corrects = corrects or bool(denied)
    stays = corrects or lucy_wake.rule(who, text)
    wrong = sorted({w.casefold().rstrip(".-") for w in denied or NEGATED.findall(str(text))} - lucy_wake.NOT_NOW - {""}) \
        if corrects else []   # "it's not X": X is wrong
    return _xp_item(item, f"{item}:{id}", f"journal {id}", who, at, conf, text, _xp_local(text, refs), journal=id,
                    importance=1.0 if stays else None,   # principle 4: the owner's rules and corrections stay
                    **({"episode": episode} if episode else {}),
                    **({"wrong": wrong, "to": [v for v in refs.get("to") or () if v in VOICE_WHO]} if wrong else {}))


NEGATED = re.compile(r"\bnot\s+(?:the\s+|a\s+|an\s+)?([^\W_][\w.-]*)", re.IGNORECASE)   # what a correction says is wrong (numbers too)
VOICE_WHO = ("lucy", "luke")


def _corrected(kdb, doc):
    """Principle 4: the owner's correction (doc: its item) marks the voices' earlier lines that said what it calls wrong
    ("it's not X": lines of the voices it was said to, else any voice, holding X) as corrected, each pointing to it
    (meta corrected_by), so recall brings the correction ahead of them. At most CANDIDATES lines; no model."""
    meta = doc["meta"]
    who = meta.get("to") or list(VOICE_WHO)
    marked = []
    for word in meta.get("wrong") or ():
        for did, m in kdb.execute(
                "SELECT DISTINCT d.id, d.meta FROM docs d JOIN chunks c ON c.doc=d.id WHERE d.source='experience' AND d.kind IN "
                "('line', 'act', 'episode') AND d.at<? AND c.text LIKE ? LIMIT ?", (doc["at"], f"%{word}%", CANDIDATES)).fetchall():
            m = json.loads(m or "{}")
            said = m.get("who") if isinstance(m.get("who"), list) else [m.get("who")]
            by = lucy_recall.corrections(m)
            if set(said) & set(who) and doc["id"] not in by:
                m.update(conf="corrected", corrected_by=by+[doc["id"]], conf_was=m.get("conf_was", m.get("conf")))
                marked.append((json.dumps(m, sort_keys=True), did))
    if marked:
        with lucy_library.write(kdb):
            kdb.executemany("UPDATE docs SET meta=? WHERE id=?", marked)
    return len(marked)


def _marked(kdb, mark):
    """A voice's corrected: mark (plane/chat.voice_mark) links its own line to the owner's correction as _corrected does;
    undone, the link goes and the line's confidence comes back."""
    by = f"line:{mark.get('by')}"
    for did, m in kdb.execute("SELECT id, meta FROM docs WHERE id IN (?, ?)", (f"line:{mark.get('line')}", f"act:{mark.get('line')}")).fetchall():
        m = json.loads(m or "{}")
        was = lucy_recall.corrections(m)
        if mark.get("undone"):
            if by not in was:
                continue
            m["corrected_by"] = [d for d in was if d != by]
            if not m["corrected_by"]:
                del m["corrected_by"]
                m["conf"] = m.pop("conf_was", m.get("conf"))
        elif by in was:
            continue
        else:
            m.update(conf="corrected", corrected_by=was+[by], conf_was=m.get("conf_was", m.get("conf")))
        with lucy_library.write(kdb):
            kdb.execute("UPDATE docs SET meta=? WHERE id=?", (json.dumps(m, sort_keys=True), did))


def _xp_event(row):
    id, at, topic, source, payload = row
    p = lucy_recall._loads(payload, {})
    text = next((p[k] for k in ("text", "what") if isinstance(p.get(k), str) and p[k].strip()), None) or \
        f"{topic}: {json.dumps(p, sort_keys=True, ensure_ascii=False)[:300]}"
    if topic == "llm.call" and p.get("outcome") in (None, "ok"):
        return None   # a call that went through is routine, not experience
    page = p.get("ref") if topic.startswith("stack.") and isinstance(p.get("ref"), str) else None
    local = _xp_local(text, p) or (page is not None and not lucy_stacks.cloud_ok(page))
    item = EVENT_ITEMS[topic]
    return _xp_item(item, f"{item}:event:{id}", f"event {id}", str(p.get("voice") or source), at, "unconfirmed", text, local,
                    event=id, topic=topic)


def _xp_episode(state, row):
    """An ended episode: its line and act rows in order, "HH:MM who: text" (lineage: meta lines)."""
    id, started, ended, source = row
    lines, ids, who, local = [], [], [], False
    for jid, at, src, kind, _, text, refs in state.execute("SELECT id, at, source, kind, episode, text, refs FROM journal "
                                                           "WHERE episode=? ORDER BY id LIMIT 200", (id,)):
        refs = lucy_recall._loads(refs, {})
        if _xp_kind(src, kind, text, refs):
            w = _xp_who(src, kind, refs)
            lines.append(f"{time.strftime('%H:%M', time.localtime(at))} {w}: {' '.join(str(text).split())}")
            ids, who, local = ids+[jid], who+[w]*(w not in who), local or _xp_local(text, refs)
    return _xp_item("episode", f"episode:{id}", f"episode {id}", who, float(ended), f"{len(ids)} lines", "\n".join(lines),
                    local, episode=id, lines=ids, started=started) if lines else None


def _xp_change(rows):
    """One collector write's row changes of a state job (plane/readers.change_detail each): who collector, sure fact,
    meta job (norms.fold archives batches past their job's norm window)."""
    import lucytop.plane.readers as lucy_readers
    first, (_, host, job, at, *_) = rows[0][0], rows[0]
    text = "\n".join(f"{job}: {kind} {label}: {lucy_readers.change_detail({'kind': kind, 'before': b, 'after': a})}"
                     for _, _, _, _, kind, label, b, a in rows)
    return _xp_item("change", f"change:{first}", f"changes {job}", "collector", at, "fact", text, False, change=first, job=job,
                    host=host)


def _xp_reading(kdb, row):
    """A job's latest reading as the item of what is seen now: its rows, then its norm (norms.build's norm:<job>) or
    that no norm is learnt yet, so surprise cannot be judged against one."""
    host, job, at, rows = row
    norm = kdb.execute("SELECT text FROM chunks WHERE doc=? ORDER BY id LIMIT 1", (f"norm:{job}",)).fetchone()
    lines = [f"{job}: "+" · ".join(str(c) for c in r) if isinstance(r, list) else f"{job}: {r}"
             for r in lucy_recall._loads(rows, [])]
    lines.append(f"{job} norm: "+(" ".join(str(norm[0]).split())[:300] if norm else "none learnt yet (no usual range to judge against)"))
    text = "\n".join(lines)
    return _xp_item("reading", f"reading:{host}:{job}", f"latest {job}", "collector", float(at or 0), "fact", text,
                    _xp_local(text, {}), reading=job, host=host)


def _voices():
    import lucytop.knowledge.mind as lucy_mind
    return lucy_mind.VOICES


class Librarian:
    recall_mode = "walk"

    def __init__(self, host, registry=None, embedder=LOAD, clock=time.time):
        self.host, self.registry, self.embedder, self.clock = host, registry, embedder, clock
        self.engine, self.lock = None, threading.Lock()   # engine: the fast space's (memories live there for good)
        self.engines, self.long, self.long_why = {}, None, ""   # one engine per space; the long space's embedder
        self.served, self._kinds = {}, None   # {kind: space} the library serves outside fast (for recall); kinds cache
        self.touched, self.touch_lock = set(), threading.Lock()
        self.first_done, self.halted, self.beats = threading.Event(), False, 0
        self.on_recall = None             # (agent, hits) -> None: the mind (Task 10) injects what an agent recalled
        self.read = {}                    # {journal id of a waking line: the newest reading its wake packet placed} (chat.loops)
        self.mind = None                  # the mind loop (knowledge/mind Loop) while run() runs
        self.parent = os.getppid()
        self.reason = ""
        self._db, self._sent, self._totals = None, float("-inf"), {}
        self.dreamer, self.finished, self._seamed = None, [], set()   # finished: file_summary runs waiting (paused)
        self.queue = []                   # the indexers waiting for a pass, the one in hand first (status: Control, --knowledge)
        self.init = None                  # the initialization recipes' runner (knowledge/init.py) while run() runs
        self.batches = {}                 # {indexer: embed batch} an initialization step asked for its next pass
        self.built = {}                   # (voice, token) -> when that context was built (plan 44 T4c: the since cursor)
        self.dirty, self.monotonic = set(), time.monotonic   # spaces whose engine changed since its snapshot was saved
        self._saved = self.monotonic()                        # when the snapshots were last saved (design 37 R3)
        self.stacks_due = None            # when the coalesced Stacks pass is due after a stack.* event (plan 42 T4a)
        self.stacks_checked = None        # when the idle stat-only check of the Stacks tree last ran (plan 42 T4b)
        self.lines = deque(maxlen=int(lucy_config.get("bus.follower_max")))
        self.experience_due = None        # when the coalesced experience pass is due after a bus event (doc 51 step 1)

    # -- state store (main thread) -----------------------------------------------------------------------------------
    def _state(self):
        if self._db is None:
            self._db = lucy_store.open_db()
        return self._db

    def paused(self):
        """F12 (pause.blocks source task): one read of the meta row each time (a WAL read never waits on a writer); an
        unreadable flag counts as paused."""
        try:
            return lucy_pause.blocks(self._state(), "task")
        except Exception:
            return True

    def progress(self, name, counts, final=False):
        """knowledge.progress {indexer, done, total}: rate-limited, the final one of each indexer always sent."""
        now = time.monotonic()
        if not final and now-self._sent < float(setting("progress_seconds")):
            return
        self._sent = now
        done = int(counts.get("seen", 0))
        total = done if final else max(done, int(self._totals.get(name, 0)))
        try:
            lucy_store.publish(self._state(), "knowledge.progress", "librarian", {"indexer": name, "done": done, "total": total})
        except Exception as exc:
            self.report("progress", exc)

    def report(self, what, exc):
        print(f"librarian {what} failed: {lucy_store.mask_text(str(exc))[0]}", file=sys.stderr, flush=True)

    # -- the heartbeat (own thread, own connection) ------------------------------------------------------------------
    def _keeper(self, stop, gone):
        db = None
        try:
            while not stop.is_set() and not gone.is_set():
                if os.getppid() != self.parent:
                    print("librarian: the collector is gone; leaving", file=sys.stderr, flush=True)
                    gone.set()
                    break
                try:
                    db = db or lucy_store.open_db()
                    lucy_store.beat(db, self.host, os.getpid(), "librarian")
                    self.beats += 1
                except Exception as exc:
                    self.report("heartbeat", exc)
                stop.wait(float(lucy_config.get("collector.beat_seconds")))
        finally:
            if db is not None:
                db.close()

    # -- the vector engine -------------------------------------------------------------------------------------------
    def _load_engine(self, kdb):
        if self.embedder is None:   # keyword-only: no engine, but an owed erase needs none (chunks and snapshot files)
            import lucytop.knowledge.erase as lucy_erase
            lucy_erase.pending(self)
            return
        self.lines.extend(lucy_embed._missing(kdb, "line", self.embedder.model, self.lines.maxlen))
        self.engine = self.engines["fast"] = lucy_engine.NumpyEngine(self.embedder.model, self.embedder.dim)
        if lucy_spaces.served(kdb, "long") and self.long is None:   # recall searches it (bounded by its query_wait)
            self.long = lucy_spaces.load("long")                     # from the start; it embeds only on long_ready
        for item, vec, at in kdb.execute("SELECT item,vec,at FROM item_vecs WHERE space='fast' AND model=?",
                                                 (self.engine.model,)):
            self.engine.add([item], [np.frombuffer(vec, np.float32)], [{"kind": "memory", "at": at}])
        self.sync(kdb)
        try:   # recall's calibrated strength from the start (doc 51 mechanism 6), then refreshed with the access flush
            self.calibrate(kdb)
        except Exception as exc:
            self.report("calibration", exc)
        import lucytop.knowledge.erase as lucy_erase   # doc 51: an erase owed from before (no librarian then) is done now
        lucy_erase.pending(self)

    def _long_engine(self, kdb):
        """The long space's engine once its model's dimension is known (its first answer or a stored vector)."""
        if self.long is None or "long" in self.engines:
            return self.engines.get("long")
        dim = self.long.dim or (kdb.execute("SELECT dim FROM vecs WHERE model=? LIMIT 1", (self.long.model,)).fetchone() or [0])[0]
        if not dim:
            return None
        self.long.dim = int(dim)
        self.engines["long"] = lucy_engine.NumpyEngine(self.long.model, int(dim))
        return self.engines["long"]

    def sync(self, kdb, save=True):
        """Make each space's engine hold exactly the library's vectors of the kinds it serves, from its own model (rows
        keyed by chunk id and text hash; memories stay in fast, kept by memory.index); save a snapshot when anything
        changed. Returns (added, removed) over every space."""
        if self.engine is None:
            return 0, 0
        self._kinds = None
        self.served = {k: "long" for k in lucy_spaces.served(kdb, "long")}
        added = removed = 0
        for space, engine, model in (("fast", self.engine, self.embedder.model),
                                     ("long", self._long_engine(kdb), getattr(self.long, "model", None))):
            if engine is None:
                continue
            got = self._sync(kdb, space, engine, model, save)
            added, removed = added+got[0], removed+got[1]
        return added, removed

    def _sync(self, kdb, space, engine, model, save):
        longs = sorted(self.served)
        if space == "fast":
            sql, args = ("" if not longs else f" AND c.kind NOT IN ({','.join('?'*len(longs))})"), longs
        else:
            sql, args = f" AND c.kind IN ({','.join('?'*len(longs)) or 'NULL'})", longs
        if kdb.vec and not engine.worker:
            from lucytop.storage.vec import Worker
            engine.worker = Worker(kdb.execute("PRAGMA database_list").fetchone()[2])
        chunks, want = {}, {}
        for c, h in kdb.execute("SELECT c.id, c.hash FROM chunks c JOIN vecs v ON v.hash=c.hash AND v.model=? LEFT JOIN docs d ON "
                            f"d.id=c.doc WHERE {_NOT_ACTIVE_MEMORY}"+sql, (model, *args)):
            eid = lucy_recall.engine_id(c, h)
            want[eid] = c
            chunks.setdefault(h, []).append(eid)
        engine.chunks = chunks
        with self.lock:   # memories' vectors (memory:<id>) are kept by knowledge/memory.py index(), not here
            have = {i for i in engine.ids() if not i.startswith(lucy_recall.MEMORY)}
        gone, new = have-set(want), sorted(set(want)-have)
        if gone:
            with self.lock:
                engine.remove(gone)
        for start in range(0, len(new), 500):
            part = [want[e] for e in new[start:start+500]]
            rows = kdb.execute("SELECT c.id, c.hash, c.kind, c.at, c.archived, c.hard, v.vec FROM chunks c JOIN vecs v ON "
                               f"v.hash=c.hash AND v.model=? WHERE c.id IN ({','.join('?'*len(part))})", [model, *part]).fetchall()
            if rows:
                vecs = np.array([np.frombuffer(r[6], dtype=np.float32) for r in rows])
                with self.lock:
                    engine.add([lucy_recall.engine_id(r[0], r[1]) for r in rows], vecs,
                               [{"kind": lucy_recall.ARCHIVED_MEMORY if r[2] == "memory" else r[2], "at": r[3],
                                 "archived": r[4], "hard": r[5]} for r in rows])
        if save and (gone or new):
            self._save(space)
        return len(new), len(gone)

    def _save(self, space):
        """A space's engine changed: its snapshot is saved by save_snapshots() (design 37 R3), never after each batch."""
        if not getattr(self.engines.get(space), "worker", None):
            self.dirty.add(space)

    def save_snapshots(self, force=False):
        """Save the changed spaces' snapshots (a private 0600 temp file, fsynced, then renamed) at most every
        knowledge.snapshot_seconds, or now (force: at shutdown). Returns the spaces saved."""
        if not self.dirty or (not force and self.monotonic()-self._saved < float(setting("snapshot_seconds"))):
            return []
        saved = []
        for space in sorted(self.dirty):
            engine = self.engines.get(space) or (self.engine if space == "fast" else None)
            if engine is None or engine.worker:
                continue
            try:
                with self.lock:
                    engine.save(lucy_spaces.snapshot(space))
                saved.append(space)
            except OSError as exc:
                self.report("snapshot save", exc)
        self.dirty -= set(saved)
        self._saved = self.monotonic()
        return saved

    # -- the embedding spaces (design 38; plan 35 K-d/K-e) -----------------------------------------------------------
    def kinds(self, kdb):
        """The kinds the library holds (cached until the next sync)."""
        if self._kinds is None:
            self._kinds = {r[0] for r in kdb.execute("SELECT DISTINCT kind FROM chunks") if r[0]}
        return self._kinds

    def recall_spaces(self, kinds=None):
        """[(space, embedder, engine, query_wait)] a recall searches: the spaces serving the request's kinds (every
        space with an engine when it names none). The long space is waited on for its query_wait only."""
        out, served = [], self.served
        kinds = [k for k in kinds or () if isinstance(k, str)]
        want = None if not kinds else {served.get(k, "fast") if k not in lucy_spaces.PINNED else "fast" for k in kinds}
        if self.engine is not None and (want is None or "fast" in want):
            out.append(("fast", self.embedder, self.engine, None))
        engine = self.engines.get("long")
        if engine is not None and self.long is not None and (want is None or "long" in want):
            out.append(("long", self.long, engine, lucy_spaces.query_wait("long")))
        return out

    def long_ready(self, kdb, idle=None):
        """The long space's embedder when it may embed now (loaded on first need; idle only, GPU free), else None
        with long_why set."""
        idle = self.idle() if idle is None else idle
        ok, why = lucy_spaces.may_build("long", idle, self._state())
        if not ok:
            self.long_why = why
            return None
        if self.long is None:
            self.long = lucy_spaces.load("long")
            if self.long is None:
                self.long_why = lucy_embed.reason()
                return None
        self.long_why = ""
        return self.long

    def spaces_step(self, kdb, stop):
        """One bounded piece of space upkeep: a kind whose wished space (knowledge.route, knowledge.embedder) differs
        from the serving one opens the re-embed Decision (one switch at a time; turning on a space it needs); an
        approved switch is built in slices and swapped when complete; the long space's missing vectors are embedded,
        idle only and GPU free. Returns step_switch's word, the count embedded, or None."""
        if self.engine is None or self.paused():
            return None
        db = self._state()
        wish = lucy_spaces.moves(kdb, self.kinds(kdb))
        if wish:
            lucy_embed.propose_switch(kdb, db, wish, [sp for sp in set(wish.values()) if not lucy_spaces.enabled(kdb, sp)])
        sw = lucy_embed.switching(kdb)["switch"]
        if sw:
            targets = set((sw.get("moves") or {}).values())
            models = {"fast": self.embedder}
            if "long" in targets and self.long_ready(kdb) is not None:   # idle only, GPU free (loads; no request)
                models["long"] = self.long
            got = lucy_embed.step_switch(kdb, db, models, stop, batch=self.batch(sorted(targets)[0] if targets else "fast"),
                                         on_enable=lambda sp: lucy_spaces.enable(kdb, sp))
            if got == "swapped":
                self.sync(kdb)
                try:
                    with db:
                        lucy_journal.record_now(db, "librarian", "finding", "re-embed done: " + ", ".join(
                            f"{k} → {v}" for k, v in sorted((sw.get("moves") or {}).items())))
                except Exception as exc:
                    self.report("journal", exc)
            if got is not None:
                return got
        return self.long_upkeep(kdb, stop)

    def long_upkeep(self, kdb, stop):
        """Embed one batch of the long space's missing vectors (chunks of the kinds it serves), idle only and GPU free."""
        kinds = sorted(lucy_spaces.served(kdb, "long"))
        if not kinds or not lucy_spaces.enabled(kdb, "long") or stop() or self.long_ready(kdb) is None:
            return 0
        size, done = self.batch("long"), 0
        for kind in kinds:
            todo = lucy_embed._missing(kdb, kind, self.long.model, size-done)
            texts = lucy_library.texts(kdb, todo)
            todo = [h for h in todo if h in texts]
            if todo:
                vecs = lucy_embed.embed_texts(self.long, [lucy_spaces.cut("long", texts[h]) for h in todo], [kind]*len(todo))
                lucy_library.put_vecs(kdb, self.long.model, todo, vecs)
                done += len(todo)
            if done >= size or stop():
                break
        if done:
            self.sync(kdb)
        return done

    def mind_status(self):
        """"running", "retrying (<reason>)" or "stopped (<reason>)" for the mind loop."""
        return self.mind.status() if self.mind is not None else "stopped (not started)"

    # -- the mind's similar edges --------------------------------------------------------------------------------------
    def similar(self, text, k):
        """[(doc id, cosine)] the engine finds nearest to text (for the mind's similar edges); [] while keyword-only or
        paused (F12 stops background embedding)."""
        if self.engine is None:
            return []
        try:
            with lucy_store.connect() as db:
                if lucy_pause.blocks(db, "task"):
                    return []
        except Exception:
            return []
        vec = self.embedder.embed([lucy_recall.mask(text)])[0]
        with self.lock:
            # what is experienced (doc 51 step 1) is recalled, but never an association of the mind (that is step 5's)
            found = self.engine.search(vec, 3*k, self.engine.mask({"archived": False}) &
                                       ~self.engine.mask({"kinds": list(EXPERIENCE)}))
        if not found:
            return []
        docs = {eid: s for eid, s in found if eid.startswith(lucy_recall.MEMORY)}   # memories: memory:<id> as is
        score = {eid.rsplit(":", 1)[0]: s for eid, s in found if not eid.startswith(lucy_recall.MEMORY)}
        db = lucy_recall.open_library(wait=.5) if score else None
        try:
            for cid, doc in (db.execute(f"SELECT id, doc FROM chunks WHERE id IN ({','.join('?'*len(score))}) AND kind NOT IN "
                                        f"({','.join('?'*len(EXPERIENCE))})", [*score, *EXPERIENCE])
                             if db is not None else ()):
                docs[doc] = max(docs.get(doc, -1.0), score[cid])
        finally:
            if db is not None:
                db.close()
        return sorted(docs.items(), key=lambda d: -d[1])[:k]

    # -- recall ------------------------------------------------------------------------------------------------------
    def stage(self, mind, voice, topic):
        """A focus change can bring live ideas to the voice before a turn, without marking them used."""
        if not topic or lucy_pause.blocks(mind.state(), "task"):
            return
        began = time.monotonic()
        body = {"query": topic, "k": int(lucy_config.get("context.packet.k")), "kinds": ["memory"]}
        hits = self.answer(body).get("hits", [])
        nodes = [h["id"] for h in hits if h.get("strength") in ("strong", "fair", "keywords")
                 or h.get("why") == "walk" and len(h["path"]) > 1]
        db = mind.state()
        with db:
            query = lucy_recall.said(db, body, "librarian:recall", hits, "", lucy_recall.ms_since(began))
            if nodes:
                lucy_store.publish(db, "attend", "librarian", {"participant": voice, "in": [{"id": n} for n in nodes]},
                                   commit=False, cause=query, src="librarian:recall")
        if nodes:
            mind.inject(voice, nodes, tag="recall")

    def packet_search(self, query, k, voice=None):
        """The nearest items for a turn's wake packet (knowledge/mind/wake.py build, doc 51 mechanism 9): one fused
        recall over every kind (meaning, keywords and the voice’s idea walk), local view (build splits it with
        stacks.cloud_ok: a refused item is its title only), within knowledge.recall_deadline. {"hits", "down"}: down
        when finding by meaning is not running (no embedder) or missed the deadline (keywords alone)."""
        if not lucy_library.path().is_file():
            return {"hits": [], "down": self.engine is None}   # no library yet: nothing, not a failure
        got = lucy_recall.answer({"query": query, "k": k, "agent": voice, "local": True, "collapse": True},
                                 lucy_library.path(), self.embedder, self.engine, self.lock, spaces=self.recall_spaces(None))
        if "error" in got:
            raise ValueError(got["error"])
        return {"hits": got.get("hits") or [], "down": got.get("notice") in (lucy_recall.LATE, lucy_recall.UNEMBEDDED)}

    def answer(self, message):
        if message.get("status") is True:
            return {"pid": os.getpid(), "model": getattr(self.embedder, "model", None), "keyword_only": self.engine is None,
                    "spaces": {sp: {"model": getattr(self.embedder if sp == "fast" else self.long, "model", None),
                                    "vectors": e.size} for sp, e in self.engines.items()},
                    "served": dict(self.served), "long_why": self.long_why,
                    "reason": self.reason, "vectors": self.engine.size if self.engine is not None else 0,
                    "first_pass": self.first_done.is_set(), "halted": self.halted, "mind": self.mind_status(),
                    "hypotheses": dict(self.mind.hypotheses) if self.mind is not None else {}, "queue": list(self.queue)}
        if "context" in message:   # a voice's working memory for its turn (knowledge/mind/wake.py)
            import lucytop.knowledge.mind.wake as lucy_wake
            import lucytop.knowledge.monologue as lucy_monologue
            prompt, refs, voice = message.get("prompt"), [], message["context"]
            since, now = message.get("since"), self.clock()
            down = lucy_wake.down_token(since, now)   # the hook's own degraded packet, confirmed: built then
            with self.touch_lock:   # the context the pane's hook last received, by its token: when it was built
                got_at = down[0] if down else self.built.get((voice, since)) if isinstance(since, str) else None
            last = self.since_cursor(voice, got_at)
            placed = []   # doc 51: the wake packet's nearest items by this process's own search, no second round trip
            got = lucy_wake.build(voice, prompt if isinstance(prompt, str) else None, refs=refs,
                                       now=now, since=last, search=lambda q,k: self.packet_search(q, k, voice), placed=placed,
                                       fresh=message.get("full") is True, down=down,
                                       vectors=(lambda texts: lucy_recall.vectors(texts, self.embedder).get("vectors"))
                                       if self.engine is not None else None)
            if placed and self.on_recall is not None:   # the nearest items that went in wake their nodes
                self.on_recall(voice, placed)
            self._read(prompt, now, placed)
            pages = [p for p in placed if p.get("kind") == lucy_stacks.HIT_KIND]
            if pages:   # plan 42 T9: they entered attention (stacks_gist counts episodes); on the journal's writer
                self._attended(voice, pages)
            token = None
            if voice in lucy_monologue.PANE_OF:   # the hook sends this token back only once it got this context
                token = os.urandom(8).hex()
                with self.touch_lock:
                    self.built[(voice, token)] = now
                    mine = [k for k in self.built if k[0] == voice]
                    for k in mine[:-lucy_monologue.TOKENS_KEPT]:   # the oldest first (dicts keep insertion order)
                        self.built.pop(k)
            if refs and self.mind is not None:   # what this turn uses of the voice's mind (mark_used on the mind loop)
                self.mind.used(voice, refs)
            return {"context": got, "token": token, "placed": [{k: p[k] for k in ("id", "local_only") if p.get(k)} for p in placed],
                    "notice": "" if self.engine is not None else lucy_recall.UNEMBEDDED}
        if "erase" in message:   # doc 51 ruling (a): the library and vectors part of an owner's erase, named by its job
            import lucytop.knowledge.erase as lucy_erase   # (state meta, written by the owner door): nothing else erases here
            return lucy_erase.serve(self, str(message["erase"]))
        if "similar" in message:   # the task runner's novelty gate (plan 35 correction 10): fast-space vectors, bounded
            return lucy_recall.vectors(message["similar"], self.embedder if self.engine is not None else None)
        touched = set()
        kinds = message.get("kinds")
        rerank = message.get("rerank") is True and self.served and self.long is not None
        if message.get("rerank") is True:
            message = {**message, "rerank": False}
        got = lucy_recall.answer(message, lucy_library.path(), self.embedder, self.engine, self.lock, touched, self.on_recall,
                                 mode=self.recall_mode, spaces=self.recall_spaces(kinds if isinstance(kinds, list) else [kinds] if isinstance(kinds, str) else None))
        query = message.get("query")
        if (message.get("local") is True and "error" not in got and query.startswith("/") and
                not message.get("since") and (not kinds or "file" in kinds) and
                not any(h.get("why") == "exact" for h in got.get("hits", []))):
            from lucytop.knowledge import fingerprint
            hit = fingerprint.mapped(query)
            if hit:
                got = {"hits": [hit]}
        if rerank and got.get("hits") and got["hits"][0].get("why") != "exact":
            got["hits"] = lucy_spaces.rerank(self.long, message["query"], got["hits"],
                                              time.monotonic()+float(lucy_spaces.query_wait("long")))
        with self.touch_lock:
            self.touched |= touched
        return got

    def _attended(self, voice, placed):
        """Record, off this thread (the journal's background writer), that these pages entered voice's turn context."""
        import lucytop.knowledge.stacktidy as lucy_stacktidy
        import lucytop.plane.journal as lucy_journal
        refs, now = [{"ref": p.get("ref")} for p in placed if isinstance(p, dict)], self.clock()
        lucy_journal.later(lambda db: lucy_stacktidy.note_attention(db, voice, refs, now))

    def since_cursor(self, voice, got_at=None):
        """The voice's "since your last turn" cursor (plan 44 T4c; like brief(client)'s, in the store's cursors, client
        turn:<voice>): got_at, when the pane's hook confirmed (by its token) the context built then, advances it first;
        then its value, or None before the voice's first confirmed turn. Bounded by mind.hook_busy_ms; unreadable: None."""
        try:
            with lucy_store.connect() as db:
                db.execute(f"PRAGMA busy_timeout={lucy_config.number('mind.hook_busy_ms', 500)}")
                key = (f"turn:{voice}", lucy_store.local_host())
                if got_at is not None:
                    with db:
                        db.execute("INSERT INTO cursors(client, host, last_change) VALUES(?,?,?) ON CONFLICT(client, host) DO "
                                   "UPDATE SET last_change=MAX(last_change, excluded.last_change)", (*key, float(got_at)))
                row = db.execute("SELECT last_change FROM cursors WHERE client=? AND host=?", key).fetchone()
                return float(row[0]) if row and row[0] is not None else None
        except Exception:
            return None

    def calibrate(self, kdb, now=None):
        """Doc 51 mechanism 6: measure again each space's null distribution of unrelated matches when it is due
        (recall.needs_refresh), install it for recall in this process and keep its summary in the library's meta
        (calibration.<space>). Arithmetic on this thread; a space gone drops its null. Returns the spaces measured."""
        done = []
        for space in set(self.engines) | set(lucy_recall._nulls):
            engine = self.engines.get(space)
            if not lucy_recall.needs_refresh(lucy_recall.null_of(space), engine, now):
                continue
            null = lucy_recall.measure_null(engine, lock=self.lock)
            lucy_recall.set_null(space, null)
            with lucy_library.write(kdb):
                lucy_library.set_meta(kdb, f"calibration.{space}", json.dumps(lucy_recall.null_summary(null)) if null else None)
            done.append(space)
        return done

    @lucy_message.because("the library noted how it is used")
    def _flush(self, kdb):
        with self.touch_lock:
            ids, self.touched = list(self.touched), set()
        if ids:
            lucy_library.touch(kdb, ids, self.clock())

    # -- indexing ----------------------------------------------------------------------------------------------------
    def load_model(self, kdb):
        """Load the fast space's embedder now (after the initialization consent's download) and its engine."""
        self.embedder = lucy_spaces.load("fast")
        self.reason = lucy_embed.reason()
        with lucy_library.write(kdb):
            lucy_library.set_meta(kdb, "librarian.model", getattr(self.embedder, "model", None) or f"none: {self.reason}")
        self._load_engine(kdb)
        self.dreamer = None

    def _index(self, kdb, name, halt):
        """One indexer's pass. True when it finished (recorded in meta pass.<name>); False when stopped or paused."""
        import lucytop.knowledge.indexers as lucy_indexers
        registry = lucy_indexers.REGISTRY if self.registry is None else self.registry
        ix = registry.get(name)
        if ix is None and name == "summaries":
            counts = self._summaries(kdb)
            with lucy_library.write(kdb):
                lucy_library.set_meta(kdb, f"pass.{name}", json.dumps({"at": self.clock(), **counts}))
            self.progress(name, counts, final=True)
            return True
        if ix is None:
            return True   # not built: nothing to do
        self._totals[name] = kdb.execute("SELECT COUNT(*) FROM docs WHERE source=?", (name,)).fetchone()[0]
        embedder = self.embedder if self.engine is not None else None
        if self.registry is None:
            counts = lucy_indexers.run(name, kdb, embedder, halt, self.progress, batch=self.batches.pop(name, None),
                                       priority=self._embed_lines)
        else:
            counts = ix.run(kdb, halt)
        if halt():
            return False
        with lucy_library.write(kdb):
            lucy_library.set_meta(kdb, f"pass.{name}", json.dumps({"at": self.clock(), **counts}))
        self.progress(name, counts, final=True)
        self.sync(kdb)
        if name == "stacks":
            try:
                self.fixed_truths(kdb)
            except Exception as exc:
                self.report("fixed truths", exc)
        if name in ("stacks", "memories"):
            try:
                self.links(kdb, halt)
            except Exception as exc:
                self.report("references", exc)
        return True

    def links(self, kdb, halt=lambda: False):
        """References and sets into the mind (plan 42 T4b): each stacks/memories doc's `refs` ([[memory:<id>]],
        [[stack:<page id>]]) and a set's `members`, resolved by page id over the library, become the mind's soft mention
        edges and `part_of` statements (Mind.references; no link table). Only docs whose resolution changed are written
        (fingerprint: version, resolved ends, the owner flag), so a reference fades unless its doc changes again. Every
        end goes through stacks.cloud_ok (a kept-local page or a local-only memory is never an end, nor a doc whose own
        text is local-only), and a hidden memory is none either. A set on a cycle or nested past stacks.sets.max_depth
        (hand-edited: write() refuses those) resolves to no part_of statements (fail closed). Returns the docs written."""
        import lucytop.knowledge.stacks as lucy_stacks
        docs, pages = {}, {}
        for id, kind, ref, title, version, meta in kdb.execute(
                "SELECT id, kind, ref, title, version, meta FROM docs WHERE source IN ('stacks', 'memories') ORDER BY id"):
            meta = lucy_recall._meta(meta)
            hit = {"id": id, "kind": kind, "ref": ref, "meta": meta,
                   **{k: meta[k] for k in ("stack_kind", "cloud") if isinstance(meta.get(k), str)}}
            ok = not meta.get("hidden") and lucy_stacks.cloud_ok(hit)
            docs[id] = (kind, title, ref, version, meta, ok)
            pid = meta.get("page_id")
            if isinstance(pid, str) and (pid not in pages or docs[pages[pid]][4].get("status") == "archived"):
                pages[pid] = id
        graph = {meta["page_id"]: [m[4:] for m in meta["members"] if m.startswith("set:")]
                 for kind, title, ref, version, meta, ok in docs.values()
                 if isinstance(meta.get("page_id"), str) and isinstance(meta.get("members"), list)}
        cyclic = set()
        for pid in graph:
            try:
                lucy_stacks.set_cycle(graph, pid)
            except lucy_stacks.Refused:
                cyclic.add(pid)

        def resolve(name):
            target = pages.get(name.split(":", 1)[1]) if not name.startswith("memory:") else name
            return target if target in docs and docs[target][5] else None
        try:
            seen = json.loads(lucy_library.meta(kdb, LINKS) or "{}")
        except ValueError:
            seen = {}
        seen = seen if isinstance(seen, dict) else {}
        out, nodes, mark = [], {}, {}
        for id, (kind, title, ref, version, meta, ok) in docs.items():
            if halt():
                return 0   # the next pass resumes (nothing recorded)
            if not ok:
                continue
            refs = [t for t in dict.fromkeys(resolve(r) for r in meta.get("refs") or [] if isinstance(r, str)) if t]
            members = [] if meta.get("page_id") in cyclic else \
                [t for t in dict.fromkeys(resolve(m) for m in meta.get("members") or [] if isinstance(m, str)) if t]
            owner = bool(meta.get("owner_set")) and meta.get("status") != "archived"
            members = members if owner else members[:VOICE_SET_MAX]
            sets = [docs[t][3] for t in refs if isinstance(docs[t][4].get("members"), list)]   # a referenced set changed:
            mark[id] = json.dumps([version, refs, members, owner, sets])   # re-assert this doc's mention of it too
            if seen.get(id) == mark[id]:
                continue
            out.append({"id": id, "refs": refs, "members": members, "owner": owner,
                        "conf": meta.get("confidence") if isinstance(meta.get("confidence"), (int, float)) else None})
            for end in [id, *refs, *members]:
                k, t, r = docs[end][:3]
                nodes[end] = ("memory" if k == "memory" else "page", t if k != "memory" else None, r)
        out.sort(key=lambda d: not d["members"])   # sets first: a member's own mention of its set is written after
        gone = [d for d in seen if d not in mark]
        if out or gone:
            for end, (k, t, r) in list(nodes.items()):
                if k == "memory":   # a memory node is labelled with its text (as Mind._memory)
                    row = self._state().execute("SELECT text FROM memories WHERE id=?", (r,)).fetchone()
                    nodes[end] = (k, (row[0] if row else None) or end, r)
            self._with_mind(lambda m: m.references(out, nodes, gone))
            with lucy_library.write(kdb):
                lucy_library.set_meta(kdb, LINKS, json.dumps(mark))
        return len(out)

    @lucy_message.because("the Stacks changed")
    def stacks_check(self, kdb, halt=lambda: False):
        """The idle, stat-only check of the Stacks tree (plan 42 T4b; owner: "the stack and its vectors need to be
        indexed for RAG"): at most every stacks.index.check_seconds (never under CHECK_FLOOR), each page's mtime and size
        (the stacks indexer's walk, bounded by stacks.index.max_pages and max_depth, and by CHECK_BUDGET seconds) against
        the versions in the library. True when a page changed, appeared or went away: the caller queues the `stacks`
        pass, which re-reads and re-embeds only what changed. Polling: FSEvents needs a framework binding LucyTop doesn't
        ship. Runs on the librarian's thread; the first call only starts the clock (every start queues a pass anyway)."""
        from lucytop.knowledge.indexers.base import stopper
        from lucytop.knowledge.indexers.stacks import Stacks
        now = self.monotonic()
        every = max(float(CHECK_FLOOR), float(lucy_config.number("stacks.index.check_seconds", CHECK_SECONDS)))
        if self.stacks_checked is not None and now-self.stacks_checked < every:
            return False
        first, self.stacks_checked = self.stacks_checked is None, now
        if first:
            return False
        known = dict(kdb.execute("SELECT id, version FROM docs WHERE source='stacks'").fetchall())
        until, stopped, cut = time.monotonic()+CHECK_BUDGET, stopper(halt), []
        found = set()
        try:
            for src in Stacks().discover(stop=lambda: stopped() or time.monotonic() > until, report=cut.append):
                found.add(src["id"])
                if known.get(src["id"]) != lucy_store.mask_text(str(src["version"]))[0]:
                    return True
        except Exception:   # the folder can't be told now (Refused, OSError): no pass asked; the sweep is the backstop
            return False
        if cut or stopped() or time.monotonic() > until:
            return False   # incomplete: a missing page may lie past the walk's bound
        return bool(set(known)-found)

    def fixed_truths(self, kdb):
        """The owner facts of the Stacks pages' fixed text (library meta owner_facts) into the state of mind, hard and
        pinned (Mind.fixed); a page whose fixed text went away has its facts closed, kept. A hypotheses-only page's
        statements (models/) become its author's hypotheses (Mind.models). Returns the facts held."""
        pages, models = {}, {}
        for doc, meta in kdb.execute("SELECT id, meta FROM docs WHERE source='stacks'"):
            try:
                meta = json.loads(meta or "{}") or {}
            except ValueError:
                meta = {}
            facts = meta.get("owner_facts") or [] if isinstance(meta, dict) else []
            pages[doc] = [f for f in facts if isinstance(f, str)]
            if isinstance(meta, dict) and lucy_stacks.hypotheses_only(meta.get("stack_kind")) and meta.get("status") != "archived":
                by = meta.get("by") if meta.get("by") in ("lucy", "luke") else "librarian"   # models/: the voices' hypotheses
                models[doc] = ([s for s in meta.get("statements") or [] if isinstance(s, str)], by)
        return self._with_mind(lambda m: (m.models(models), m.fixed(pages))[1])

    # -- file summaries, memories and dreaming (Tasks 6, 8, 9) ---------------------------------------------------------
    def _summaries(self, kdb):
        """The `summaries` step of a pass: decay the summaries of files no longer used, then ask for the wanted ones."""
        import lucytop.knowledge.summaries as lucy_summaries
        changed = lucy_summaries.decay(kdb, self.clock())
        asked = lucy_summaries.ask(kdb, self._state(), self.clock())
        return {"seen": len(asked), "changed": changed, "removed": 0, "errors": 0}

    @lucy_message.because("a file was summed up")
    def summary_done(self, kdb, run):
        """A finished file_summary run: its answer (task_results) is stored as soft docs, and their vectors join the
        engine. Returns the paths stored."""
        import lucytop.knowledge.summaries as lucy_summaries
        row = self._state().execute("SELECT body FROM task_results WHERE task=? AND run=?", (SUMMARY_TASK, run)).fetchone()
        try:
            body = json.loads(row[0]) if row else None
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return []
        stored = lucy_summaries.apply(kdb, body, self.embedder if self.engine is not None else None, self.clock())
        self.sync(kdb)
        return stored

    def candidates(self, kdb):
        """memory.candidate() for each soft item embedded since the last call (the first chunk of a soft doc; never a
        hard one), at most CANDIDATES, oldest first (library meta memory.candidates_at). Returns how many."""
        if self.engine is None:
            return 0
        import lucytop.knowledge.memory as lucy_memory
        since = float(lucy_library.meta(kdb, "memory.candidates_at") or 0)
        rows = kdb.execute("SELECT c.doc, c.kind, c.text, c.at, d.ref, v.vec FROM chunks c JOIN docs d ON d.id=c.doc JOIN vecs v "
                           "ON v.hash=c.hash AND v.model=? WHERE c.hard=0 AND c.archived=0 AND c.seq=0 AND c.at>? AND d.source!=? "
                           "ORDER BY c.at LIMIT ?", (self.embedder.model, since, "experience",
                                                      lucy_config.number("knowledge.memory_candidates", CANDIDATES))).fetchall()
        for doc, kind, text, at, ref, vec in rows:
            item = {"id": doc, "kind": kind, "text": text, "vec": np.frombuffer(vec, dtype=np.float32), "hard": False,
                    "at": at, "ref": ref}
            try:
                with self.lock:
                    lucy_memory.candidate(item, db=self._state(), engine=self.engine, now=self.clock())
            except Exception as exc:
                self.report("memory candidate", exc)
        if rows:
            with lucy_library.write(kdb):
                lucy_library.set_meta(kdb, "memory.candidates_at", rows[-1][3])
        return len(rows)

    def focus(self, kdb):
        """Each focus closed since the last call (knowledge/monologue.py closed_focus) becomes a soft experience item:
        doc focus:<voice>:<task>, kind focus, embedded when there is an embedder, so the memory candidates see it.
        Not while paused. Returns how many were stored."""
        if self.paused():
            return 0
        import lucytop.knowledge.monologue as lucy_monologue
        since = float(lucy_library.meta(kdb, "focus.closed_at") or 0)
        closed = lucy_monologue.closed_focus(self._state(), since, now=self.clock())
        model = getattr(self.embedder, "model", None) if self.embedder not in (None, LOAD) else None
        stored = 0
        for item in closed:
            text = item["text"]
            size = lucy_config.number("knowledge.focus_chunk_chars", FOCUS_CHUNK)
            most = lucy_config.number("knowledge.focus_chunks", FOCUS_CHUNKS)
            chunks = [text[i:i+size] for i in range(0, min(len(text), size*most), size)]
            doc = {"id": f"focus:{item['voice']}:{item['task']}", "kind": "focus", "source": "monologue", "hard": False,
                   "ref": f"journal {item['last']}", "title": f"{item['voice']} focus: {item['task']}", "at": self.clock(),
                   "importance": lucy_config.number("knowledge.focus_importance", 0.5), "meta": {"voice": item["voice"], "task": item["task"], "closed": item["closed"]}}
            try:
                hashes = lucy_library.upsert_doc(kdb, doc, chunks, model)
            except ValueError:
                continue   # a task name masking would change is never stored as an id
            stored += 1
            if self.mind is not None:   # a notable event: the voice's state of mind is kept (a snapshot, on the mind loop)
                self.mind.notable(item["voice"], "focus_closed", item["task"])
            if hashes:
                texts = lucy_library.texts(kdb, hashes)
                try:
                    vecs = self.embedder.embed([texts[h] for h in hashes])   # outside any transaction
                    lucy_library.put_vecs(kdb, model, hashes, vecs)
                except Exception as exc:
                    self.report("focus embed", exc)
        if closed:
            with lucy_library.write(kdb):
                lucy_library.set_meta(kdb, "focus.closed_at", closed[-1]["closed"])
        if stored and self.engine is not None:
            self.sync(kdb)
        return stored

    def page_read(self, payload):
        """A voice's stack_read (the stack.read event, lucy/mcp.py) is a use of that page: a plain "used" signal for
        now (Mind.used: its anticipation counts as used, the need-curve log hears it; doc 51 lane 2 turns use into
        accessibility). A missing or kept-local body still counts as the page asked for. True when it was counted."""
        voice, ref = payload.get("voice"), payload.get("ref")
        if self.mind is None or not isinstance(ref, str) or not ref or voice not in _voices():
            return False
        self.mind.used(voice, [f"{lucy_stacks.HIT_KIND}:{ref}.md"])
        return True

    def stack_event(self, topic):
        """A bus event: a Stacks change (STACK_TOPICS) starts the coalescing window (stacks.index_coalesce_ms) unless one
        is open, so a burst of writes is one pass."""
        if topic in STACK_TOPICS and self.stacks_due is None:
            self.stacks_due = self.monotonic()+max(0.0, float(lucy_config.number("stacks.index_coalesce_ms", 2000)))/1000

    def intake(self, stop):
        """Tail committed journal events even while the main thread is inside an embedding call."""
        import lucytop.plane.bus as bus
        wait = float(setting("voice_poll_ms"))/1000
        most = int(setting("embed_batch"))
        with closing(lucy_store.open_db()) as state, closing(lucy_library.connect()) as kdb:
            saved = lucy_library.meta(kdb, "experience.voice")
            # On first upgrade the old journal cursor owns history. Resume an established cursor exactly.
            tip = state.execute("SELECT coalesce(max(id),0) FROM events").fetchone()[0]
            cursor = int(saved) if saved is not None else max(0, tip-self.lines.maxlen)
            while not stop.is_set():
                try:
                    tip = state.execute("SELECT coalesce(max(id),0) FROM events").fetchone()[0]
                    if cursor < tip and not lucy_pause.blocks(state, "task"):
                        # Never checkpoint across an unread batch. Retained journal rows also have their own cursor.
                        events = bus.events_since(state, cursor, ["journal.*"], most)
                        for event in events:
                            if stop.is_set() or lucy_pause.blocks(state, "task"):
                                break
                            if self._voice_line(state, kdb, event) is False:
                                break
                        else:
                            processed = events[-1]["id"] if events else tip
                            through = processed if len(events) == most else max(processed, tip)
                            if events:
                                with lucy_library.write(kdb):
                                    lucy_library.set_meta(kdb, "experience.voice", through)
                            cursor = through
                            if cursor < tip:
                                continue
                except (OSError, sqlite3.Error, ValueError) as exc:
                    self.report("voice intake", exc)
                stop.wait(wait)

    def _voice_line(self, state, kdb, event):
        payload = event["payload"]
        if not isinstance(payload, dict) or not isinstance(payload.get("id"), int):
            return
        row = state.execute("SELECT id, at, source, kind, episode, text, refs FROM journal WHERE id=?", (payload["id"],)).fetchone()
        item = _xp_journal(row, state) if row else None
        if not item or item[0]["kind"] != "line":
            return
        doc, chunks = item
        envelope = event.get("envelope") or {}
        if envelope.get("local_only"):
            doc["meta"]["local_only"] = True
        doc["meta"]["intake"] = {"event": event["id"], "cause": envelope.get("cause")}
        hashes = lucy_library.upsert_doc(kdb, doc, chunks, model=getattr(self.embedder, "model", None),
                                         current=lambda: _current_line(state, row))
        if hashes is None:
            return False
        if doc["meta"].get("wrong"):
            _corrected(kdb, doc)
        self.lines.extend(hashes)

    def _embed_lines(self, kdb):
        """Give new lines a batch before the next slice of older work."""
        if not self.lines or self.engine is None or self.paused():
            return
        import lucytop.knowledge.indexers as indexers
        pending = [self.lines.popleft() for _ in range(min(len(self.lines), self.batch()))]
        if indexers._embed(kdb, self.embedder, pending, {"errors": 0}):
            self.sync(kdb)

    def experience_event(self, topic):
        """A bus event naming new experience starts the coalescing window (knowledge.experience_coalesce_ms) unless one
        is open: a burst of lines is one pass. Never a timer."""
        if self.experience_due is None and any(fnmatch.fnmatchcase(str(topic or ""), p) for p in EXPERIENCE_TOPICS):
            self.experience_due = self.monotonic()+max(0.0, lucy_config.number("knowledge.experience_coalesce_ms", 2000))/1000

    def experience_ready(self):
        """True once when the window has passed (not while F12 pauses: the pass waits for the resume)."""
        if self.experience_due is None or self.monotonic() < self.experience_due or self.paused():
            return False
        self.experience_due = None
        return True

    def experience(self, kdb, halt=None):
        """One bounded pass on this thread: at most knowledge.embed_batch new journal rows, events, ended episodes and
        collector change rows (cursors in library meta) become items, those whose record is gone are removed, the new
        texts are embedded outside any transaction (the indexers' path) and the engine synced; a full batch makes the
        next pass due at once. {stored, removed, more}; nothing while paused."""
        got = {"stored": 0, "removed": 0, "more": False}
        if self.paused():
            return got
        import lucytop.knowledge.indexers as lucy_indexers
        state, most = self._state(), max(1, int(setting("embed_batch")))
        model = getattr(self.embedder, "model", None) if self.embedder not in (None, LOAD) else None
        cur = lambda key: float(lucy_library.meta(kdb, "experience."+key) or 0)
        pending, cursors = [], {}
        rows = state.execute("SELECT id, at, source, kind, episode, text, refs FROM journal WHERE id>? ORDER BY id LIMIT ?",
                             (cur("journal"), most)).fetchall()
        journal = {r[0]: r for r in rows}
        items = [_xp_journal(r, state) for r in rows]
        cursors["journal"] = rows[-1][0] if rows else None
        events = state.execute(f"SELECT id, at, topic, source, payload FROM events WHERE id>? AND topic IN "
                               f"({','.join('?'*len(EVENT_ITEMS))}) ORDER BY id LIMIT ?", (cur("event"), *EVENT_ITEMS, most)).fetchall()
        items += [_xp_event(r) for r in events]
        cursors["event"] = events[-1][0] if events else None
        eps = state.execute("SELECT id, started, ended, source FROM episodes WHERE ended>? ORDER BY ended LIMIT ?",
                            (cur("episode"), most)).fetchall()
        items += [_xp_episode(state, r) for r in eps]
        cursors["episode"] = eps[-1][2] if eps else None
        changes = state.execute("SELECT rowid, host, job, at, kind, label, before, after FROM changes WHERE rowid>? ORDER BY "
                                "rowid LIMIT ?", (cur("change"), most)).fetchall()
        batches = {}
        for r in changes:
            batches.setdefault(r[1:4], []).append(r)
        keys = list(batches)[:-1] if len(changes) >= most and len(batches) > 1 else list(batches)   # a cut write waits
        items += [_xp_change(batches[k]) for k in keys]
        cursors["change"] = batches[keys[-1]][-1][0] if keys else None
        seen = state.execute("SELECT host, job, collected_at, rows FROM latest WHERE collected_at>? ORDER BY collected_at "
                             "LIMIT ?", (cur("latest"), most)).fetchall()   # what is seen now: one item per job, replaced
        items += [_xp_reading(kdb, r) for r in seen]
        cursors["latest"] = seen[-1][2] if seen else None
        got["more"] = any(len(x) >= most for x in (rows, events, eps, changes, seen))
        for item in filter(None, items):
            try:
                row = journal.get(item[0]["meta"].get("journal"))
                hashes = lucy_library.upsert_doc(kdb, item[0], item[1], model=model,
                                                 current=(lambda: _current_line(state, row)) if row else None)
                if hashes is None:
                    return got
                pending += hashes
                got["stored"] += 1
            except ValueError:
                continue   # an id or ref masking would change: never stored
            if item[0]["meta"].get("wrong"):
                _corrected(kdb, item[0])
        for _, _, _, _, _, _, refs in rows:   # a voice's corrected: mark, or the owner's undo of one (plane/chat.voice_mark)
            refs = lucy_recall._loads(refs, {})
            if refs.get("steer") == "unmark" and refs.get("item") is not None:
                row = state.execute("SELECT refs FROM journal WHERE id=?", (refs["item"],)).fetchone()
                refs = {"mark": {**(lucy_recall._loads(row[0], {}).get("mark") or {}), "undone": True}} if row else {}
            if isinstance(refs.get("mark"), dict) and refs["mark"].get("kind") == "corrected":
                _marked(kdb, refs["mark"])
        checked = kdb.execute("SELECT rowid, id, meta FROM docs WHERE source='experience' AND rowid>? ORDER BY rowid LIMIT ?",
                              (cur("checked"), most)).fetchall()   # a record gone (retention, forget): its item goes
        for _, doc, meta in checked:
            meta = json.loads(meta or "{}")
            key = next((k for k in XP_CHECKS if k in meta and (k != "episode" or doc.startswith("episode:"))), None)
            if key and state.execute(XP_CHECKS[key], (meta[key],)).fetchone() is None:
                lucy_library.remove_doc(kdb, doc)
                got["removed"] += 1
        cursors["checked"] = checked[-1][0] if len(checked) >= most else 0
        with lucy_library.write(kdb):
            for k, v in cursors.items():
                if v is not None:
                    lucy_library.set_meta(kdb, "experience."+k, v)
        pending = list(dict.fromkeys(pending))
        while model and pending and not (halt and halt()):
            self._embed_lines(kdb)
            if not lucy_indexers._embed(kdb, self.embedder, pending[:most], {"errors": 0}):
                break
            pending = pending[most:]
        if (got["stored"] or got["removed"]) and self.engine is not None:
            self.sync(kdb)
        if rows:
            self.loops()
        if got["more"]:
            self.experience_due = self.monotonic()
        return got

    def loops(self):
        """Doc 51 mechanism 7: the loop check over the recent conversations (plane/chat.loops) after new lines, on this
        thread, with the fast embedder (no model call; never counted as use). Fails quietly: nothing caught."""
        emb = self.embedder if self.embedder not in (None, LOAD) and self.engine is not None else None
        if emb is None:
            return []
        import lucytop.plane.chat as lucy_chat
        try:
            with self.touch_lock:
                read = dict(self.read)
            self.loop_seen, caught = lucy_chat.loops(self._state(), lambda texts: lucy_recall.vectors(texts, emb).get("vectors"),
                                                     after=getattr(self, "loop_seen", 0), read=read)
        except Exception as exc:
            self.report("loops", exc)
            return []
        return caught

    def _read(self, prompt, now, placed):
        """Doc 51 mechanism 7: the newest reading or change this wake packet placed, kept by the line that woke it
        (plane/chat.loops read), at most READ_KEPT lines: a reading placed for a conversation is new in it."""
        import lucytop.knowledge.mind.wake as lucy_wake
        at = max((float(p.get("at") or 0) for p in placed if str(p.get("id")).startswith(("reading:", "change:"))), default=None)
        if at is None or not isinstance(prompt, str):
            return
        try:
            with lucy_store.connect() as db:
                woke = lucy_wake._woke_row(db, prompt, now)
        except Exception:
            return
        if woke is not None:
            with self.touch_lock:
                self.read[woke] = at
                while len(self.read) > READ_KEPT:
                    self.read.pop(next(iter(self.read)))

    def stacks_ready(self):
        """True once when the coalescing window has passed (not while F12 pauses: the pass waits for the resume)."""
        if self.stacks_due is None or self.monotonic() < self.stacks_due or self.paused():
            return False
        self.stacks_due = None
        return True

    def memory_mark(self):
        """The memories table's fingerprint (knowledge/indexers/stacks.py memory_signature), or None."""
        from lucytop.knowledge.indexers.stacks import memory_signature
        try:
            return memory_signature(self._state())
        except Exception:
            return None

    def idle(self):
        """The dreaming gate (dream.idle: the owner and the machine idle, on AC unless dream.on_battery); a failing
        check counts as awake."""
        import lucytop.knowledge.dream as lucy_dream
        try:
            return bool(lucy_dream.idle(self.clock(), self._state())[0])
        except Exception:
            return False

    def batch(self, space="fast"):
        """Texts embedded per locked step (design 38 §3.4): knowledge.spaces.<space>.batch_idle under the dreaming
        gate, else batch_awake (<= 8, so the engine lock is held about 70 ms at most while the owner works); a space
        without its own value uses fast's."""
        key = "batch_idle" if self.idle() else "batch_awake"
        return max(1, int(lucy_spaces.cfg(space).get(key) or lucy_spaces.cfg("fast").get(key) or 1))

    def memories(self, kdb):
        """Memory upkeep: embed up to one batch() of new memories into the engine (only vector changes under the lock; saved
        with the snapshot), then the candidates. Not while paused or keyword-only."""
        if self.engine is None or self.paused():
            return 0
        import lucytop.knowledge.memory as lucy_memory
        size = self.batch()
        added = lucy_memory.index(self._state(), self.engine, self.embedder, self.clock(), limit=size, kdb=kdb, lock=self.lock)
        if added:
            self._save("fast")
        return added+self.candidates(kdb)

    def outcomes(self, kdb):
        """Doc 51 mechanism 11: one bounded outcomes pass (knowledge/outcomes.py: new acts with their readings before,
        the owner's labels, outcomes closed once their after window passed), the norm jobs from the library; then the
        habits pass (mechanism 12: withdraw, propose). No model."""
        import lucytop.knowledge.norms as lucy_norms
        import lucytop.knowledge.outcomes as lucy_outcomes
        got = lucy_outcomes.step(self._state(), self.clock(), norm_jobs=set(lucy_norms.covered(kdb)))
        return {**got, **lucy_outcomes.habits(self._state(), self.clock())}   # mechanism 12: habits from the outcomes

    def _once(self, name, fn):
        """A dream seam that runs once per dream() call (decay and asks change a little every time they run)."""
        def seam(stop):
            if name in self._seamed or stop():
                return None
            self._seamed.add(name)
            return fn()
        return seam

    def _cap(self):
        import lucytop.knowledge.mind as lucy_mind
        m = lucy_mind.Mind(state=self._state())
        try:
            with m.db:
                n = m.cap_hypotheses()
        finally:
            m.close()
        return f"{n} hypotheses retired" if n else None

    def _with_mind(self, fn):
        """fn(a Mind on its own connection to mind.sqlite3, beside the mind loop's; WAL), closed after."""
        import lucytop.knowledge.mind as lucy_mind
        m = lucy_mind.Mind(state=self._state(), clock=self.clock)
        try:
            return fn(m)
        finally:
            m.close()

    def _reflect(self, stop):
        """Dreaming's reflect step: one mind_reflect run over the working subgraph (idle: something new is enough)."""
        import lucytop.knowledge.reflect as lucy_reflect
        if stop() or self.paused():
            return None
        run = self._with_mind(lambda m: lucy_reflect.queue_reflection(m, self._state(), idle=True, now=self.clock()))
        return f"queued {run}" if run else None

    def _test_hypotheses(self, stop):
        """Dreaming's test_hypotheses step: the next mind.hypotest_batch open hypotheses against trusted evidence."""
        import lucytop.knowledge.hypotest as lucy_hypotest
        got = self._with_mind(lambda m: lucy_hypotest.test_hypotheses(m, self.clock(), halt=stop))
        if not got["tested"]:
            return None
        return (f"tested {got['tested']} hypotheses: {got['confirmed']} confirmed, {got['contradicted']} contradicted, "
                f"{got['decisions']} decisions")

    def _norms(self, kdb, stop):
        """Dreaming's norms step: the norm docs for a new window (once per window, library meta norms.version; the
        collector's facts into the mind), then one fold of the change batches they cover (their engine rows marked
        archived)."""
        import lucytop.knowledge.norms as lucy_norms
        now, said = self.clock(), []
        version = lucy_norms.window(now)[2]
        if lucy_library.meta(kdb, "norms.version") != version:
            emb = self.embedder if self.engine is not None else None
            got = self._with_mind(lambda m: lucy_norms.build(self._state(), kdb, now, mind=m, embedder=emb, halt=stop))
            if not stop():   # a pass cut short is built again (idempotent) the next time
                with lucy_library.write(kdb):
                    lucy_library.set_meta(kdb, "norms.version", version)
            if got["docs"]:
                self.sync(kdb)
                said.append(f"{got['docs']} norms ({version})")
        if not stop():
            folded = lucy_norms.fold(kdb, now)
            if folded:
                self._archived(kdb, folded)
                said.append(f"{len(folded)} change chunks folded")
        return "; ".join(said) or None

    def _archived(self, kdb, chunks):
        """Mark the engine rows of chunks the library archived (recall's vector leg skips them)."""
        marks = ",".join("?"*len(chunks))
        eids = [lucy_recall.engine_id(c, h) for c, h in kdb.execute(f"SELECT id, hash FROM chunks WHERE id IN ({marks})", list(chunks))]
        changed = set()
        with self.lock:
            for space, engine in self.engines.items():
                for eid in eids:
                    vec = engine.vector(eid)
                    if vec is not None:
                        engine.add([eid], vec.reshape(1, -1), [{**engine.meta(eid), "archived": True}])
                        changed.add(space)
        for space in changed:
            self._save(space)

    def dreamer_for(self, kdb):
        """The Dreamer with the librarian's seams plugged in."""
        import lucytop.knowledge.dream as lucy_dream
        import lucytop.knowledge.summaries as lucy_summaries

        def archive():
            n = lucy_summaries.decay(kdb, self.clock())
            return f"{n} summaries faded" if n else None

        def resummarise():
            asked = lucy_summaries.ask(kdb, self._state(), self.clock())
            return f"asked {len(asked)} summaries" if asked else None
        return lucy_dream.Dreamer(self.engine, embedder=self.embedder if self.engine is not None else None,
                                  archive_chunks=self._once("archive", archive), resummarise=self._once("resummarise", resummarise),
                                  hypotheses=self._once("hypotheses", self._cap), reflect=self._reflect,
                                  norms=lambda stop: self._norms(kdb, stop), test_hypotheses=self._test_hypotheses,
                                  clock=self.clock)

    def dream(self, kdb, stop):
        """One dream() while idle: steps until the owner or the machine is busy, F12, stop(), or nothing is left."""
        if self.dreamer is None:
            self.dreamer = self.dreamer_for(kdb)
        self._seamed = set()
        return self.dreamer.dream(lambda: stop() or self.paused(), self._state())

    @lucy_message.because("the library was gone through")
    def _finished_pass(self, kdb, first):
        now = self.clock()
        docs = kdb.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        with lucy_library.write(kdb):
            lucy_library.set_meta(kdb, "sweep.at", now)
            if first:
                lucy_library.set_meta(kdb, "first_pass", now)
        try:
            lucy_library.prune(kdb, now)
        except Exception as exc:
            self.report("prune", exc)
        try:
            db = self._state()
            with db:
                lucy_journal.record_now(db, "librarian", "finding",
                                        f"{'first pass' if first else 'sweep'} done: {docs} docs"
                                        + ("" if self.engine is not None else " (keyword-only)"))
        except Exception as exc:
            self.report("journal", exc)

    # -- the process -------------------------------------------------------------------------------------------------
    def run(self, stop):
        import lucytop.plane.bus as lucy_bus
        gone = threading.Event()
        keeper = threading.Thread(target=self._keeper, args=(stop, gone), name="lucytop-librarian-beat", daemon=True)
        keeper.start()
        kdb = lucy_library.connect()
        server = follower = mind = intake = None
        mind_stop = threading.Event()
        try:
            if self.embedder is LOAD:
                self.embedder = lucy_spaces.load("fast")   # MiniLM (none: keyword-only); the long space loads on need
                self.reason = lucy_embed.reason()
            with lucy_library.write(kdb):
                lucy_library.set_meta(kdb, "librarian.model", getattr(self.embedder, "model", None) or f"none: {self.reason}")
                try:   # recall resolves [[stack:<page id>]] by page id (plan 42 T4b): an index, not a table
                    kdb.execute("CREATE INDEX IF NOT EXISTS docs_page_id ON docs(json_extract(meta,'$.page_id')) "
                                "WHERE source='stacks'")
                except sqlite3.Error as exc:
                    self.report("page id index", exc)
            self._load_engine(kdb)
            server = lucy_recall.Server(self.answer)
            if not server.start():
                self.report("recall socket", server.error)
                server = None
            follower = lucy_bus.Follower(TOPICS)
            intake = threading.Thread(target=self.intake, args=(mind_stop,), name="lucytop-voice-intake", daemon=True)
            intake.start()
            self.experience_event("journal.*")   # catch up journal rows that outlived their outbox events
            try:   # the old shared monologue into the voices' own streams (idempotent; readers take old rows alike)
                import lucytop.knowledge.monologue as lucy_monologue
                got = lucy_monologue.migrate(self._state())
                if any(got.values()):
                    print(f"librarian: streams: moved {got} from the shared monologue", file=sys.stderr, flush=True)
            except Exception as exc:
                self.report("stream migration", exc)
            try:   # the Bus chat's readable collector lines (knowledge/digest.py), a thread of this process
                import lucytop.knowledge.digest as lucy_digest
                lucy_digest.Digest(self.host, self.clock).start(mind_stop)
            except Exception as exc:
                self.report("digest", exc)
            import lucytop.knowledge.mind as lucy_mind
            mind = self.mind = lucy_mind.Loop(mind_stop, self.similar)
            self.on_recall = mind.recalled
            mind.stage = self.stage
            import lucytop.knowledge.selfmod as lucy_selfmod   # plan 46: self-tuning on new samples, not only dreaming
            mind.on_samples = lambda: lucy_selfmod.kick(
                stop=lambda: stop.is_set() or gone.is_set() or mind_stop.is_set())
            mind.start()
            told = ""
            first = lucy_library.meta(kdb, "first_pass")
            if first:
                self.first_done.set()
            import lucytop.knowledge.init as lucy_init
            self.init = lucy_init.Runner(self)
            try:
                initial = self.init.boot()   # the first baseline (init.first_start) once, or an interrupted run resumed
            except Exception as exc:
                self.report("init", exc)
                initial = False
            queue = self.queue = [] if first or initial else list(ORDER)
            queue += [n for n in FRESH if n not in queue]
            memory_mark = None
            last_sweep = float(lucy_library.meta(kdb, "sweep.at") or first or 0)
            last_flush = last_memory = last_dream = time.monotonic()

            def stopping():
                return stop.is_set() or gone.is_set()

            def halt():
                return stopping() or self.paused()
            while not stopping():
                for e in follower.drain():
                    payload = e.get("payload") if isinstance(e.get("payload"), dict) else {}
                    if e.get("topic") == "task.finished" and payload.get("name") == SUMMARY_TASK and payload.get("state") == "done":
                        self.finished.append(payload.get("run"))
                    if e.get("topic") == "init.run":
                        try:
                            self.init.start(payload.get("name"), payload.get("by") or "?")
                        except Exception as exc:
                            self.report("init", exc)
                    self.stack_event(e.get("topic"))
                    self.experience_event(e.get("topic"))
                    if e.get("topic") == "stack.read":
                        try:
                            self.page_read(payload)
                        except Exception as exc:
                            self.report("stack.read", exc)
                    if e.get("topic") == "knowledge.reindex":
                        name = (e.get("payload") or {}).get("name") if isinstance(e.get("payload"), dict) else None
                        queue += [n for n in ([name] if name in ORDER else ORDER) if n not in queue]
                if self.stacks_ready() and "stacks" not in queue:
                    queue.append("stacks")
                if self.lines:
                    try:
                        self._embed_lines(kdb)
                    except Exception as exc:
                        self.report("voice vectors", exc)
                if self.experience_ready():   # bounded (knowledge.experience.batch), between indexer steps
                    try:
                        with lucy_message.work(why="what happened was indexed"):
                            self.experience(kdb, halt)
                    except Exception as exc:
                        self.report("experience", exc)
                if not queue and not self.paused():
                    try:
                        if self.stacks_check(kdb, halt):
                            queue.append("stacks")
                    except Exception as exc:
                        self.report("stacks check", exc)
                if queue and not self.paused():
                    full = len(queue) == len(ORDER) or not self.first_done.is_set()
                    try:
                        with lucy_message.work(why=f"the library indexed {queue[0]}"):
                            done = self._index(kdb, queue[0], halt)
                    except Exception as exc:
                        self.report(f"indexer {queue[0]}", exc)
                        done = True   # one failing indexer never stalls the rest; the next sweep tries again
                    if done:
                        try:
                            self.init.indexed(kdb, queue[0])
                        except Exception as exc:
                            self.report("init", exc)
                        queue.pop(0)
                        self.halted = False
                        if not queue and full and not self.init.active:
                            self._finished_pass(kdb, not self.first_done.is_set())
                            last_sweep = self.clock()
                            self.first_done.set()
                    else:
                        self.halted = True
                    continue
                self.halted = bool(queue)
                if not self.paused():   # an initialization step (F12 holds it), then the consent's approved download
                    try:
                        with lucy_message.work(why="LucyTop sets itself up"):
                            if self.init.consent_step(kdb) and "lucytop" not in queue:
                                queue.append("lucytop")   # a pass embeds every chunk still missing a vector
                            got = self.init.next(kdb) if not queue else None
                    except Exception as exc:
                        self.report("init", exc)
                        got = None
                    if got and got[0] == "index":
                        if got[2]:
                            self.batches[got[1]] = int(got[2])
                        queue.append(got[1])
                        continue
                    if got and got[0] == "done" and got[2]:
                        self._finished_pass(kdb, not self.first_done.is_set())
                        last_sweep = self.clock()
                        self.first_done.set()
                    if queue:
                        continue
                while self.finished and not self.paused():
                    try:
                        self.summary_done(kdb, self.finished.pop(0))
                    except Exception as exc:
                        self.report("file summary", exc)
                if not queue and time.monotonic()-last_memory >= lucy_config.number("knowledge.memory_seconds", MEMORY_SECONDS):
                    last_memory = time.monotonic()
                    try:
                        with lucy_message.work(why="a focus went quiet"):
                            self.focus(kdb)
                    except Exception as exc:
                        self.report("focus", exc)
                    try:
                        with lucy_message.work(why="new memories were looked at"):
                            self.memories(kdb)
                    except Exception as exc:
                        self.report("memories", exc)
                    try:
                        with lucy_message.work(why="what came of an act was checked"):
                            self.outcomes(kdb)
                    except Exception as exc:
                        self.report("outcomes", exc)
                    mark = self.memory_mark()   # a memory written, pinned or forgotten: into chunks and FTS too
                    if mark is not None and mark != memory_mark:
                        if memory_mark is not None and "memories" not in queue:
                            queue.append("memories")
                        memory_mark = mark
                    try:
                        with lucy_message.work(why="the library changed how it finds things"):
                            self.spaces_step(kdb, halt)
                    except Exception as exc:
                        self.report("spaces", exc)
                if not queue and self.first_done.is_set() and time.monotonic()-last_dream >= lucy_config.number("knowledge.dream_seconds", DREAM_SECONDS) and not self.paused():
                    last_dream = time.monotonic()
                    try:
                        self.dream(kdb, halt)
                    except Exception as exc:
                        self.report("dreaming", exc)
                if not queue and not self.init.active and self.clock()-last_sweep >= float(setting("sweep_hours"))*3600:
                    queue = self.queue = list(ORDER)
                    continue
                if time.monotonic()-last_flush >= float(setting("access_flush_seconds")):
                    last_flush = time.monotonic()
                    try:
                        self._flush(kdb)
                    except Exception as exc:
                        self.report("last_access", exc)
                    try:
                        self.calibrate(kdb)
                    except Exception as exc:
                        self.report("calibration", exc)
                self.save_snapshots()
                lucy_embed.idle_check()
                state = self.mind_status()
                if state != told and not state.startswith("running"):   # said once per change: the owner sees it
                    print(f"librarian: mind: {state}", file=sys.stderr, flush=True)
                    try:
                        with lucy_library.write(kdb):
                            lucy_library.set_meta(kdb, "librarian.mind", state)
                    except Exception as exc:
                        self.report("mind state", exc)
                elif state != told:
                    try:
                        with lucy_library.write(kdb):
                            lucy_library.set_meta(kdb, "librarian.mind", None)
                    except Exception as exc:
                        self.report("mind state", exc)
                told = state
                stop.wait(.5)
        finally:
            mind_stop.set()
            if intake is not None:
                intake.join(lucy_config.number("knowledge.stop_wait", 5))
            if self.init is not None:
                self.init.stopping.set()
            if mind is not None:
                mind.join(lucy_config.number("knowledge.stop_wait", 5))
            if server is not None:
                server.stop()
            if follower is not None:
                follower.close()
            try:
                self._flush(kdb)
            except Exception:
                pass
            try:
                self.save_snapshots(force=True)   # at shutdown: what changed since the last save
            except Exception as exc:
                self.report("snapshot save", exc)
            for engine in self.engines.values():
                if engine.worker:
                    engine.worker.close()
            kdb.close()
            gone.set()
            keeper.join(lucy_config.number("knowledge.stop_wait", 5))
            if self._db is not None:
                self._db.close()
                self._db = None


IOPOL_TYPE_DISK, IOPOL_SCOPE_PROCESS, IOPOL_THROTTLE = 0, 0, 3   # <sys/resource.h>


def background_io(libc=None):
    """macOS: put this process's disk I/O in the throttled (background) tier with setiopolicy_np, so the first pass
    over HOME yields to the owner's work. False (silently) elsewhere or when the call is unavailable or refused."""
    if sys.platform != "darwin" and libc is None:
        return False
    try:
        if libc is None:
            import ctypes
            import ctypes.util
            libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.dylib", use_errno=True)
        call = libc.setiopolicy_np
        return call(IOPOL_TYPE_DISK, IOPOL_SCOPE_PROCESS, IOPOL_THROTTLE) == 0
    except Exception:
        return False


def main(host, stop):
    """The process body (collector main(), lock held): nice 10 and throttled disk I/O, a private empty working folder,
    then run()."""
    try:
        os.nice(10)
    except OSError:
        pass
    background_io()
    work = tempfile.mkdtemp(prefix="lucy-librarian-")   # 0700, ours, empty: nothing resolves by a relative name
    os.chdir(work)
    try:
        Librarian(host).run(stop)
    finally:
        os.chdir("/")
        shutil.rmtree(work, ignore_errors=True)


def run_cli(args, out=None):
    """--knowledge status | reindex [NAME]."""
    out = out or sys.stdout
    cmd, rest = args[0], args[1:]
    if cmd == "reindex":
        name = rest[0] if rest else None
        try:
            with lucy_store.connect() as db:
                reindex(db, name)
        except ValueError as exc:
            print(f"knowledge: {exc}", file=sys.stderr)
            return 2
        print(f"asked the librarian to re-check {name or 'every indexer'}", file=out)
        return 0
    if cmd != "status" or rest:
        print("knowledge: status | reindex [NAME]", file=sys.stderr)
        return 2
    st = status()
    print(f"librarian: {'running' if st['up'] else 'not running'}"
          + (f" (pid {st['pid']}, {'keyword-only: '+st['reason'] if st['keyword_only'] else 'model '+str(st['model'])}, "
             f"{st['vectors']} vectors{', paused' if st.get('halted') else ''})" if st["up"] else ""), file=out)
    if st["up"]:
        try:
            with lucy_store.connect() as sdb:
                act = activity(sdb)
        except Exception:
            act = {"dream": "unknown", "why": ""}
        print(f"dreaming: {act['dream']}" + (f" ({act['why']})" if act["why"] else ""), file=out)
        print(f"queue: {', '.join(st.get('queue') or ()) or 'empty'}", file=out)
        print(f"mind: {st.get('mind', 'unknown')}", file=out)
        h = st.get("hypotheses") or {}
        if h:
            print(f"hypotheses: {h['count']} of {h['max']} (lucy {h['per_voice'].get('lucy', 0)}, luke "
                  f"{h['per_voice'].get('luke', 0)} of {h['max_per_voice']} each; {h['retired']} retired)", file=out)
    try:
        db = lucy_recall.open_library(wait=.5)
    except (OSError, sqlite3.Error):
        print("library: not built yet", file=out)
        return 0
    try:
        print(f"library: {lucy_library.used_mb(db):.1f} MB, {db.execute('SELECT COUNT(*) FROM docs').fetchone()[0]} docs, "
              f"{db.execute('SELECT COUNT(*) FROM chunks').fetchone()[0]} chunks, "
              f"{db.execute('SELECT COUNT(*) FROM vecs').fetchone()[0]} vectors"
              + (" — FULL" if lucy_library.meta(db, "knowledge.full") else ""), file=out)
        first = lucy_library.meta(db, "first_pass")
        print(f"first pass: {time.strftime('%Y-%m-%d %H:%M', time.localtime(float(first))) if first else 'not finished'}", file=out)
        for name in ORDER:
            raw = lucy_library.meta(db, f"pass.{name}")
            if raw:
                p = json.loads(raw)
                print(f"  {name:<9} {time.strftime('%m-%d %H:%M', time.localtime(p['at']))} seen {p.get('seen', 0)} "
                      f"changed {p.get('changed', 0)} removed {p.get('removed', 0)} errors {p.get('errors', 0)}", file=out)
            else:
                print(f"  {name:<9} not run", file=out)
        for key, value in db.execute("SELECT key, value FROM meta WHERE key LIKE 'access.%'"):
            print(f"  needs access to {key[len('access.'):]} ({ACCESS_PATH})", file=out)
    finally:
        db.close()
    return 0
