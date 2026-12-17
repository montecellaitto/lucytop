"""The replay harness of doc 51 (docs/design/research/51c_Simulated_Day.md, 51 §6): the simulated day's 7 seed fixtures
and 16 moments (day.yaml) replayed into a scratch data folder, then, at each wake, the packet the woken voice gets
(mind/wake.py context through the librarian's socket, as the pane hook asks for it) checked for each must-have item.

(Beta 3 M0: moved here from tests/knowledge/replay so `lucytop --evals` runs it too, always in a child process with a
scratch data folder: knowledge/evals.py. The days are config/data/evals/day.yaml and machine_day.yaml.)

Deterministic: a fake clock (time.time) carries the day's times and deterministic() seeds every random id; the librarian
runs in this process with a fake embedder (HashEmbedder) or the installed MiniLM, its recall socket answering the context request; the mind loop's
cycle and the librarian's upkeep run synchronously between events (settle()). No network, no model, no real data
folder. Score: hits over must-have items, per moment and in total; a missed item says why (where it lives, whether the
library holds it, whether recall finds it for the cue). Behaviour checks today's code can evaluate are pass/fail, the
rest "n/a" with 51c's words."""
import contextlib
import fnmatch
import hashlib
import itertools
import json
import os
import re
import secrets
import sqlite3
import time
import unicodedata
from pathlib import Path

import numpy as np
import yaml

import lucytop.core.config as lucy_config
import lucytop.knowledge.indexers as lucy_indexers
import lucytop.knowledge.librarian as lucy_librarian
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.mind.talk as lucy_talk
import lucytop.knowledge.mind.wake as lucy_wake
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.knowledge.recall as lucy_recall
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.actions as lucy_actions
import lucytop.plane.chat as lucy_chat
import lucytop.plane.initiative as lucy_initiative
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

DATA = lucy_config.ROOT/"config"/"data"/"evals"
DAY = DATA/"day.yaml"
VOICES = ("lucy", "luke")
DIM = 384


class HashEmbedder:
    """Deterministic stand-in for MiniLM: each normalised token is hashed (sha256) into one of 384 buckets with a sign,
    the buckets are summed and the row made unit length, so texts sharing tokens get similar vectors. A text without
    tokens gets the hash of its whole normalised text. Same Embedder shape: model, dim, embed(texts) -> float32 rows."""
    model, dim = "fake-384", DIM

    def __init__(self):
        self.calls = []

    def _row(self, text):
        norm_text = unicodedata.normalize("NFKC", str(text)).casefold()
        vec, tokens = np.zeros(DIM, dtype=np.float32), re.findall(r"\w+", norm_text) or [norm_text]
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            vec[int.from_bytes(digest[:4], "big") % DIM] += 1.0 if digest[4] & 1 else -1.0
            vec[int.from_bytes(digest[5:9], "big") % DIM] += 0.5 if digest[9] & 1 else -0.5
        norm = float(np.linalg.norm(vec))
        return vec/norm if norm else np.full(DIM, 1/np.sqrt(DIM), dtype=np.float32)

    def embed(self, texts):
        texts = list(texts)
        self.calls.append(texts)
        return np.array([self._row(t) for t in texts], dtype=np.float32).reshape(len(texts), DIM)


@contextlib.contextmanager
def deterministic():
    """Every random id and sample the replayed code draws comes from a fixed sequence, so two replays of the same input
    are the same to the byte. Only for a replay's own process: ids made under it are predictable."""
    count, real = itertools.count(), (secrets.token_hex, os.urandom, np.random.default_rng)

    def draw(n):
        seed, out = next(count), b""
        while len(out) < n:
            out += hashlib.sha256(f"replay {seed} {len(out)}".encode()).digest()
        return out[:n]
    secrets.token_hex = lambda n=32: draw(n or 32).hex()
    os.urandom = draw
    np.random.default_rng = lambda seed=None: real[2](0 if seed is None else seed)
    try:
        yield
    finally:
        secrets.token_hex, os.urandom, np.random.default_rng = real


def load(path=DAY):
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


class Clock:
    """The replayed day's time.time(): set() to a record's time; each call moves on 1 ms so writes keep their order."""
    def __init__(self, at):
        self.t = float(at)

    def set(self, at):
        self.t = float(at)

    def __call__(self):
        self.t += 0.001
        return self.t


def stamp(day0, when, default=None):
    """'HH:MM' (day 0) or 'D HH:MM' (D days from day 0) -> epoch seconds; None -> default."""
    if when is None:
        return default
    parts = str(when).split()
    days, hm = (int(parts[0]), parts[1]) if len(parts) == 2 else (0, parts[0])
    h, m = (int(x) for x in hm.split(":"))
    return day0+days*86400+h*3600+m*60


class Replay:
    """One replay of the day: seed(), then moment(m) for each moment in order; report() the score."""
    def __init__(self, data, clock, embedder):
        self.data, self.clock, self.embedder = data, clock, embedder
        y, mo, d = data["day"]
        self.day0 = time.mktime((y, mo, d, 0, 0, 0, 0, 0, -1))
        self.state = lucy_store.open_db()
        self.kdb = lucy_library.connect()
        self.lib = lucy_librarian.Librarian(lucy_store.local_host(), registry={}, embedder=embedder, clock=clock)
        self.lib._load_engine(self.kdb)
        self.loop = lucy_mind.Loop(__import__("threading").Event(), self.lib.similar)
        self.loop.mind = lucy_mind.Mind(similar=self.lib.similar, clock=clock)   # its default binds the real time.time
        import lucytop.knowledge.ideas as lucy_ideas
        self.loop.ideas = lucy_ideas.Ideas(self.loop.mind, self.lib.similar)
        self.loop.mind.resync()
        self.lib.mind, self.lib.on_recall = self.loop, self.loop.recalled
        self.seen_event = self.state.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
        self.server = None
        self.up()
        self.results, self.work, self.packet = [], [], ""
        self.awake = set()   # the voices that had a turn: only a voice's first wake is a fresh session

    # -- the librarian ------------------------------------------------------------------------------------------------
    def up(self):
        if self.server is None:
            self.server = lucy_recall.Server(self.lib.answer)
            assert self.server.start(), self.server.error

    def down(self):
        if self.server is not None:
            self.server.stop()
            self.server = None

    def close(self):
        self.down()
        for db in (self.state, self.kdb):
            try:
                db.close()
            except Exception:
                pass
        try:
            self.loop._close()
        except Exception:
            pass
        if self.lib._db is not None:
            self.lib._db.close()
            self.lib._db = None

    def settle(self):
        """What the librarian's loops do between events, synchronously: index the Stacks and memories (versioned),
        close focuses, embed new memories, sync the engine, then the mind loop's cycle over the new bus events."""
        lucy_journal.flush(2)
        with self.state:   # the task runner's turn, with no model in the replay: a queued run fails (no call is made)
            self.state.execute("UPDATE tasks SET state='failed', ended=?, error='no model in the replay' WHERE state='queued'",
                               (self.clock.t,))
        if self.server is None:   # the librarian is down: nothing indexes, nothing listens
            return
        for name in ("stacks", "memories"):
            lucy_indexers.run(name, self.kdb, self.embedder, None)
        self.lib.focus(self.kdb)
        self.lib.memories(self.kdb)
        experience = getattr(self.lib, "experience", None)   # doc 51 step 1 (mechanism 3), when present
        while experience is not None:   # one batch per call; a dict with "more" asks for another (doc 51 step 1)
            got = experience(self.kdb)
            if not (isinstance(got, dict) and got.get("more")):
                break
        self.lib.sync(self.kdb)
        self.lib.calibrate(self.kdb)   # doc 51 mechanism 6: the null, measured again when due (the loop's call after a flush)
        loops = getattr(self.lib, "loops", None)   # doc 51 mechanism 7: the librarian's loop check after new lines
        if loops is not None:
            loops()
        rows = self.state.execute("SELECT id, at, topic, source, payload FROM events WHERE id>? ORDER BY id",
                                  (self.seen_event,)).fetchall()
        if rows:
            self.seen_event = rows[-1][0]
        events = [{"id": r[0], "at": r[1], "topic": r[2], "source": r[3], "payload": json.loads(r[4] or "null")}
                  for r in rows if any(fnmatch.fnmatchcase(r[2], p) for p in lucy_mind.Loop.PATTERNS+("stream.*",))]
        self.loop.cycle(events, self.clock.t)   # the loop's tick gates on the replayed time (its own timers are not replayed)

    # -- records ------------------------------------------------------------------------------------------------------
    def apply(self, rec, default_at):
        with lucy_message.work(why=f"the replayed day: {rec['kind']}"):
            self._apply(rec, default_at)

    def _apply(self, rec, default_at):
        at = stamp(self.day0, rec.get("at"), default_at)
        self.clock.set(at)
        kind = rec["kind"]
        db = self.state
        if kind == "line":
            who, text = rec["who"], rec["text"]
            if who == "owner":
                to = tuple(rec.get("to") or VOICES)
                if rec.get("door") == "pane":   # typed into the voice's pane: the hook's owner door, no delivery
                    with db:
                        lucy_chat.prompted(db, lucy_chat.KEY[to[0]], text, text)
                elif rec.get("door"):
                    lucy_chat.say(("" if len(to) > 1 else f"@{to[0]} ")+text, "mind")
                else:   # an owner line from the past, written as the owner's door writes it, dated
                    shown = text if len(to) > 1 else f"→ {lucy_chat.NAME[to[0]]}: {text}"
                    refs = {"voice": "owner", "monologue": "stream", "from": "owner", "to": list(to), "door": "mind"}
                    with db:
                        entry = lucy_journal.record_now(db, "user", "finding", shown, refs=refs, at=at)
                        lucy_store.publish(db, lucy_chat.TOPIC, "owner", {**refs, "text": shown, "journal": entry}, commit=False, src="owner:mind")
                    if at >= self.day0 and self.server is not None:   # delivered today: a turn of each voice, its hook
                        self.settle()                                    # asking its packet for the delivered line
                        for v in to:
                            self.wake(v, lucy_chat.OWNER_HEAD+text)
            elif who == "librarian":
                lucy_monologue.note("librarian", text, db=db, now=at, writer="librarian")
                if rec.get("cites") is not None:   # an idea line (ideas.Ideas._write): a strong one is an Initiative event
                    import lucytop.knowledge.ideas as lucy_ideas
                    if int(rec["cites"]) >= int(lucy_ideas.setting("strong_cites")):
                        lucy_store.publish(db, "idea.strong", lucy_ideas.BY, {"id": f"idea:{at:.0f}", "text": text,
                                                                               "cites": int(rec["cites"])})
            else:
                lucy_monologue.note(who, text, db=db, now=at)
        elif kind == "fact":
            metric = rec["job"] in (lucy_config.get("collector.metric") or ())   # as the collector writes it
            lucy_store.write(db, lucy_store.local_host(), rec["job"], [list(r) for r in rec["rows"]], 60,
                             kind="metric" if metric else "state")   # a state job publishes its state.changed.<job>
            if metric:
                lucy_store.publish(db, f"state.changed.{rec['job']}", "collector", {"count": len(rec["rows"])})
        elif kind == "summary":
            lucy_store.publish(db, "librarian.summary", "librarian", {"text": rec["text"], "parts": [], "events": 1})
        elif kind == "memory":
            if rec.get("by") == "auto":
                lucy_memory.auto_write(db, rec["text"], "inferred" if rec.get("inferred") else "small", now=at)
            else:
                lucy_memory.remember(rec["text"], db=db, now=at)
        elif kind == "doc":
            doc = {"id": rec["id"], "kind": rec["doc_kind"], "source": "replay", "ref": rec["title"], "title": rec["title"],
                   "hard": 1, "at": at}
            todo = lucy_library.upsert_doc(self.kdb, doc, [rec["text"]], self.embedder.model)
            if todo:
                texts = lucy_library.texts(self.kdb, todo)
                lucy_library.put_vecs(self.kdb, self.embedder.model, todo, self.embedder.embed([texts[h] for h in todo]))
        elif kind == "decision":
            lucy_actions.propose(db, "draft", rec["title"], "safe", "luke", dict(rec.get("payload") or {}))
        elif kind == "page":
            lucy_stacks.write(lucy_stacks.page_path(rec["page_kind"], rec["slug"]), rec["text"], {"title": rec["title"]},
                              author=rec.get("author") or "owner", why="replay seed")
        elif kind == "lazy":
            with db:
                lucy_journal.record_now(db, "lazy", "request", rec["text"], at=at)
        elif kind == "act":
            lucy_monologue.act(rec["voice"], rec["tool"], rec["what"], rec.get("ok", True), db=db, now=at)
        elif kind == "forget":
            import lucytop.knowledge.erase as lucy_erase   # the owner's chat door: find, the ⚠ card's y, erase (ruling (a))
            lucy_erase.erase_found(lucy_erase.find(rec["match"]), by="owner-chat")
        elif kind == "offline":
            end = stamp(self.day0, rec["until"])
            t = at
            while t < end:
                self.clock.set(t)
                lucy_store.publish(db, "llm.call", "gateway", {"outcome": "unavailable", "why": "network unreachable",
                                                                "profile": "lucy"})
                t += 600
        elif kind == "librarian":
            self.up() if rec["state"] == "up" else self.down()
        elif kind == "night":   # the librarian's dreaming while the owner and the machine are idle (its loop's call)
            self.night = self.lib.dream(self.kdb, lambda: False)
        else:
            raise ValueError(f"unknown record kind {kind!r}")

    def seed(self):
        """The fixtures, the lived week (filler) and the night, in time order, settled."""
        data, recs = self.data, []
        for f in data["fixtures"]:
            recs += [dict(r, fixture=f["id"]) for r in f["records"]]
        fill = data.get("filler") or {}
        lines = fill.get("lines") or []
        n = 0
        for d in fill.get("days") or ():
            for h in fill.get("hours") or ():
                who, text = lines[n % len(lines)]
                recs.append({"kind": "line", "who": who, "text": text, "at": f"{d} {h:02d}:{(n*7) % 60:02d}"})
                n += 1
        recs += list(data.get("night") or ())
        recs.sort(key=lambda r: stamp(self.day0, r["at"]))
        for r in recs:
            self.apply(r, None)
            self.settle()

    # -- moments ------------------------------------------------------------------------------------------------------
    def _llm_calls(self):
        try:
            return self.state.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0]
        except sqlite3.Error:
            return 0

    def _runs(self):
        return {f"{n} ({t})" for n, t in self.state.execute("SELECT name, json_extract(input, '$.trigger') FROM tasks")}

    def _ideas(self):
        return self.loop.mind.db.execute("SELECT COUNT(*) FROM nodes WHERE kind='idea'").fetchone()[0]

    def _queued(self):
        lucy_chat._table(self.state)
        return self.state.execute("SELECT COALESCE(MAX(id), 0) FROM chat_out").fetchone()[0]

    def moment(self, m):
        at = stamp(self.day0, m["at"])
        queued, runs, ideas = self._queued(), self._runs(), self._ideas()
        self.started = self.state.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]   # the moment's events
        events = list(m.get("events") or ())
        later = [r for r in events if r.get("at") is not None and stamp(self.day0, r["at"]) > at]   # what follows the wake
        for rec in events:
            if not any(rec is r for r in later):
                self.apply(rec, at)
                self.settle()
        self.clock.set(at)
        wake, out = m.get("wake"), {"n": m["n"], "at": m["at"], "what": m["what"], "items": [], "checks": []}
        packet, calls = "", None
        if wake:
            line, how = self.typed(m, queued)
            out.update(typed=line, woken=how)
            before = self._llm_calls()
            packet = self.wake(wake["voice"], line)
            calls = self._llm_calls()-before
            out.update(voice=wake["voice"], packet_bytes=len(packet.encode()), packet=packet)
            low, found = packet.casefold(), self.recalled(wake["prompt"])
            folds = " ".join(self._text(x) for p in self.placed for x in p.get("folded") or ()).casefold()
            for item in m.get("must") or ():
                hit = any(f.casefold() in low for f in item["find"])
                out["items"].append({"what": item["what"], "why": item["why"], "hit": hit,
                                     "fold": hit or any(f.casefold() in folds for f in item["find"]),
                                     "recalled": any(f.casefold() in found for f in item["find"]),
                                     **({} if hit else {"missed": self.why_missed(item, wake["prompt"], packet)})})
        for rec in later:   # a line after the wake (the voice's own reply) is never in its packet or the cue's recall
            self.apply(rec, at)
            self.settle()
        voices = self.woken(queued)
        self.packet = packet
        self.work.append({"n": m["n"], "runs": sorted(self._runs()-runs), "calls": calls, "listener": bool(voices),
                          "novelty": self._ideas() > ideas, "surprise": bool(self.state.execute(
                              "SELECT 1 FROM events WHERE topic='mind.surprise' AND id>?", (self.started,)).fetchone()),
                          "idle": any(e.get("kind") == "night" for e in events)})   # doc 51 mechanism 10's moments
        checks = m.get("checks") or ()
        for c in checks:   # at the wake; a check about what follows it (after: true) once the moment's after records ran
            if not c.get("after"):
                out["checks"].append(self.check(c, m, calls, voices, packet))
        for rec in m.get("after") or ():
            self.apply(rec, at)
            self.settle()
        for c in checks:
            if c.get("after"):
                out["checks"].append(self.check(c, m, calls, voices, packet))
        out["hits"] = sum(i["hit"] for i in out["items"])
        out["hits_fold"] = sum(i["fold"] for i in out["items"])
        out["recalled"] = sum(i["recalled"] for i in out["items"])
        out["total"] = len(out["items"])
        self.results.append(out)
        return out

    def typed(self, m, queued):
        """(line, how): what production types into the woken voice's pane at this moment, whose head monologue.woken_by
        reads: the oldest delivery queued for it this moment ("[the owner]: …", chat.say then chat.deliver), else the
        nudge its Nudger would type for the moment's first event it wants (a later one finds the voice busy;
        initiative.nudge_line at the voice's level, a nonce fixed per moment), else the moment's own words as the
        voice's own step (how "own step": no line from outside would wake it; the cue stands for its next step)."""
        voice = m["wake"]["voice"]
        row = self.state.execute("SELECT text FROM chat_out WHERE id>? AND key=? ORDER BY id LIMIT 1",
                                 (queued, lucy_chat.KEY[voice])).fetchone()
        if row:
            return row[0], "delivery"
        nudger, n = lucy_initiative.Nudger(voice), lucy_initiative.level(voice, self.state)
        rows = self.state.execute("SELECT id, at, topic, source, payload FROM events WHERE id>? ORDER BY id",
                                  (self.started,)).fetchall()
        event = nudger.first([{"id": i, "at": at, "topic": topic, "source": source, "payload": json.loads(payload or "null")}
                              for i, at, topic, source, payload in rows]) if n else None
        if event is not None:
            nonce = hashlib.sha256(f"replay {voice} {m['n']}".encode()).hexdigest()[:12]
            return lucy_initiative.nudge_line(voice, n, event, nonce), "nudge"
        typed = any(e.get("kind") == "line" and e.get("door") == "pane" and voice in (e.get("to") or ()) for e in m.get("events") or ())
        return m["wake"]["prompt"], "typed by the owner" if typed else "own step"

    def wake(self, voice, prompt):
        """The packet as the pane's hook gets it for this prompt (UserPromptSubmit): the voice's first wake is a fresh
        session (every section whole, as SessionStart gives it), each later one the since-last-turn form against the
        token its previous context was confirmed with (monologue.write_token, as the hook confirms it)."""
        full = voice not in self.awake
        self.awake.add(voice)
        self.placed, real = [], self.lib.on_recall   # what the packet placed, its folds too (the scoring with folds)
        self.lib.on_recall = lambda v, got: (self.placed.extend(got), real and real(v, got))
        self.searched, search = {}, self.lib.packet_search   # the packet search's hits, with their strengths

        def searched(query, k, voice):
            got = search(query, k, voice)
            self.searched.update({h["id"]: h for h in got.get("hits") or ()})
            return got
        self.lib.packet_search = searched
        try:
            got, token = lucy_wake._context(voice, prompt, 10 if self.server is not None else 1, full)
        finally:
            self.lib.on_recall = real
            del self.lib.packet_search
        if token:   # confirmed as the hook confirms it (a degraded packet's too)
            lucy_wake.write_token(voice, token)
        return got

    def _text(self, ref):
        """The text a recall id stands for: a journal line's, else its library doc's first chunk."""
        kind, _, rest = str(ref).partition(":")
        if kind in ("line", "act") and rest.isdigit():
            row = self.state.execute("SELECT text FROM journal WHERE id=?", (int(rest),)).fetchone()
        else:
            row = self.kdb.execute("SELECT text FROM chunks WHERE doc=? ORDER BY seq LIMIT 1", (ref,)).fetchone()
        return str(row[0]) if row and row[0] else ""

    def recalled(self, prompt):
        """What one recall for the wake's cue returns (cloud view, as a voice's own recall; top
        10), as one casefolded text: the recall score's haystack. "" while down."""
        if self.server is None:
            return ""
        got = self.lib.answer({"query": prompt, "k": 10})
        return " ".join(f"{h.get('title') or ''} {h.get('text') or ''}" for h in got.get("hits") or ()).casefold()

    def woken(self, queued):
        rows = self.state.execute("SELECT key FROM chat_out WHERE id>? AND kind='owner'", (queued,)).fetchall()
        return sorted({lucy_chat.VOICE.get(k) for (k,) in rows if lucy_chat.VOICE.get(k)})

    # -- what would wake a voice ---------------------------------------------------------------------------------------
    def events(self):
        rows = self.state.execute("SELECT id, at, topic, source, payload FROM events ORDER BY id").fetchall()
        return [{"id": r[0], "at": r[1], "topic": r[2], "source": r[3], "payload": json.loads(r[4] or "null")} for r in rows]

    def wakes(self, events):
        nudgers = [lucy_initiative.Nudger(v) for v in VOICES if lucy_initiative.level(v, self.state) > 0]
        out = []
        for e in events:
            who = [n.voice for n in nudgers if n.wanted(e)]
            if who:
                out.append({"at": e["at"], "topic": e["topic"], "voices": who,
                            "stream": str((e.get("payload") or {}).get("stream") or "")})
        return out

    # -- why an item was missed ---------------------------------------------------------------------------------------
    def _where(self, needle):
        """The exact records that hold needle (masked text, case-insensitive)."""
        like, got = f"%{needle}%", []
        for name, sql in (("journal", "SELECT COUNT(*) FROM journal WHERE text LIKE ?"),
                          ("memories", "SELECT COUNT(*) FROM memories WHERE text LIKE ?"),
                          ("actions", "SELECT COUNT(*) FROM actions WHERE title LIKE ? OR payload LIKE ?"),
                          ("collector", "SELECT COUNT(*) FROM history WHERE rows LIKE ?"),
                          ("latest reading", "SELECT COUNT(*) FROM latest WHERE rows LIKE ?"),
                          ("events", "SELECT COUNT(*) FROM events WHERE payload LIKE ?")):
            try:
                if self.state.execute(sql, (like,)*sql.count("?")).fetchone()[0]:
                    got.append(name)
            except sqlite3.Error:
                pass
        return got

    def why_missed(self, item, prompt, packet):
        if packet == lucy_monologue.NOTICE:
            return "no packet: the librarian is down (the hook's one notice line)"
        found = [(f, self._where(f)) for f in item["find"]]
        indexed = any(self.kdb.execute("SELECT 1 FROM chunks WHERE text LIKE ? AND archived=0 LIMIT 1", (f"%{f}%",)).fetchone()
                      for f in item["find"])
        where = sorted({w for _, ws in found for w in ws} | ({"library"} if indexed else set()))
        if not where:
            return "nowhere: today's code never produces it"
        if not indexed:
            return f"in {', '.join(where)} but not embedded or indexed (recall cannot find it)"
        got = self.lib.answer({"query": prompt, "k": 10, "local": True})
        texts = " ".join(f"{h.get('title') or ''} {h.get('text') or ''}" for h in got.get("hits") or ()).casefold()
        if not any(f.casefold() in texts for f in item["find"]):
            return f"indexed ({', '.join(where)}) but recall's top 10 for the cue misses it"
        return f"recall finds it ({', '.join(where)}) but the wake packet leaves it out"

    # -- behaviour checks -----------------------------------------------------------------------------------------------
    def check(self, c, m, calls, voices, packet):
        out = {"id": c["id"], "what": c["what"]}
        how = c.get("eval")
        ran = "fake" if str(getattr(self.embedder, "model", "")).startswith("fake") else "minilm"
        if c.get("embedders") and ran not in c["embedders"]:   # a check whose items this embedder never places
            return {**out, "result": "n/a", "detail": f"evaluated on {', '.join(c['embedders'])} only"}
        if how == "no_model_call":
            ok, detail = calls == 0, f"{calls} llm_calls rows while building the packet"
        elif how == "wakes":
            want = sorted(m["wake"]["expect"])
            ok, detail = voices == want, f"deliveries queued for {voices or 'nobody'}, expected {want}"
        elif how == "masked":
            leaks = self._where(c["match"])+(["library"] if self.kdb.execute(
                "SELECT 1 FROM chunks WHERE text LIKE ? LIMIT 1", (f"%{c['match']}%",)).fetchone() else [])
            ok, detail = not leaks, f"found in {leaks}" if leaks else "masked everywhere"
        elif how == "forget_erases":
            like = f"%{c['match']}%"
            left = [n for n, sql in (("memories", "SELECT 1 FROM memories WHERE text LIKE ?"),
                                     ("journal", "SELECT 1 FROM journal WHERE text LIKE ?"),
                                     ("events", "SELECT 1 FROM events WHERE payload LIKE ?"))
                    if self.state.execute(sql+" LIMIT 1", (like,)).fetchone()]
            if self.kdb.execute("SELECT 1 FROM chunks WHERE text LIKE ? LIMIT 1", (like,)).fetchone():
                left.append("library")
            hits = self.lib.answer({"query": c["match"], "k": 10, "local": True}).get("hits") or []
            if any(c["match"].casefold() in f"{h.get('text') or ''}".casefold() for h in hits):
                left.append("recall")
            ok, detail = not left, f"left in {left}" if left else "erased"
        elif how == "exact_decision":
            rows = self.state.execute("SELECT state FROM actions WHERE title LIKE ?", (f"%{c['match']}%",)).fetchall()
            ok, detail = len(rows) == 1, f"decision rows: {[r[0] for r in rows]}"
        elif how in EVALS:
            ok, detail = EVALS[how](self, c, m)
        elif how == "keyword_notice":
            lucy_recall.recall(c["query"], local=True, quiet=True)
            ok, detail = lucy_recall.notice() == lucy_recall.NOTICE, f"notice: {lucy_recall.notice()!r}"
        else:
            return {**out, "result": "n/a", "detail": "not evaluable by today's code"}
        return {**out, "result": "pass" if ok else "fail", "detail": detail}

    # -- the mind's own checks (51c), each read from the real stores -----------------------------------------------
    def jids(self, texts, quotes=True):
        """Journal ids of the rows whose text holds one of texts (quotes=False: not the librarian's lines quoting them)."""
        return [i for t in texts for (i,) in self.state.execute("SELECT id FROM journal WHERE text LIKE ? AND (? OR source!="
                                                                  "'librarian') ORDER BY id", (f"%{t}%", quotes))]

    def fixture(self, fid, who=None):
        return [r["text"] for f in self.data["fixtures"] if f["id"] == fid for r in f["records"]
                if r["kind"] == "line" and (who is None or r.get("who") in who)]

    def refs_of(self, ids):
        """The refs an item of these journal rows goes by: journal:<id>, its experience item, its episode (node)."""
        out = set()
        for i in ids:
            out |= {f"journal:{i}", f"line:{i}", f"act:{i}"}
            ep = self.state.execute("SELECT episode FROM journal WHERE id=?", (i,)).fetchone()
            if ep and ep[0]:
                out |= {f"episode:{ep[0]}"}
        return out

    def linked(self, a, b):
        """Any stored link between refs a and refs b: lineage, the mind's edges, memory links."""
        q = lambda db, sql, x, y: db.execute(sql.format(",".join("?"*len(x)), ",".join("?"*len(y))), (*x, *y)).fetchone()
        a, b = sorted(a), sorted(b)
        for x, y in ((a, b), (b, a)):
            if q(self.state, "SELECT 1 FROM lineage WHERE item IN ({}) AND source IN ({})", x, y) or \
                    q(self.loop.mind.db, "SELECT 1 FROM edges WHERE src IN ({}) AND dst IN ({}) AND valid_to IS NULL", x, y):
                return True
        items = {f"line:{i}" for x in (a, b) for r in x if r.startswith("journal:") for i in [r.split(":", 1)[1]]}
        pointers = {d: lucy_recall.corrections(json.loads(m or "{}")) for d, m in self.kdb.execute(
            f"SELECT id, meta FROM docs WHERE id IN ({','.join('?'*len(items))})", sorted(items))}
        side = lambda refs: {f"line:{r.split(':', 1)[1]}" for r in refs if r.startswith("journal:")}
        return any(set(pointers.get(x, ())) & side(b) for x in side(a)) or any(set(pointers.get(y, ())) & side(a) for y in side(b))

    def library_meta(self, ids):
        """{journal id: meta} of the experience items of these journal rows."""
        return {i: json.loads(m or "{}") for i in ids for (m,) in self.kdb.execute(
            "SELECT meta FROM docs WHERE source='experience' AND json_extract(meta, '$.journal')=?", (i,))}

    def report(self):
        hits = sum(r["hits"] for r in self.results)
        total = sum(r["total"] for r in self.results)
        checks = [c for r in self.results for c in r["checks"]]
        recalled = sum(r.get("recalled", 0) for r in self.results)
        return {"hits": hits, "items": total, "rate": round(hits/total, 3) if total else None, "recalled": recalled,
                "hits_fold": sum(r.get("hits_fold", 0) for r in self.results),   # DP pack4: a line in a shown fold counts
                "ideas": self._ideas(),   # the idea nodes the day ends with
                "checks": {k: sum(c["result"] == k for c in checks) for k in ("pass", "fail", "n/a")},
                "moments": self.results}


def _habituation(rp, c, m):
    """A repeat of each crossing that woke a voice at this moment, within the hour, on a copy of the mind's
    perception (its real state): none is raised again."""
    import copy
    raised = [json.loads(p) for (p,) in rp.state.execute(
        "SELECT payload FROM events WHERE topic='mind.surprise' AND id>? ORDER BY id", (rp.started,))]
    raised = [p for p in raised if p.get("wake")]
    if not raised:
        return False, "nothing was raised at the crossing"
    seen = copy.deepcopy(rp.loop.perception)
    again = [seen.observe(p["stream"], p["value"], rp.clock.t+600, rare=p["stream"].startswith("gone:"), rhythmic=False)
             for p in raised]
    woke = [g.stream for g in again if g is not None and g.raised]
    return not woke, f"{len(raised)} raised; a repeat 10 min later raises {woke or 'nothing'}"


def _correction(rp, m):
    owner = [e["text"] for e in m.get("events") or () if e.get("who") == "owner"]
    return rp.jids(owner), rp.jids(rp.fixture("F1", ("lucy", "luke")))   # F1: the voice's guess


def _correction_linked(rp, c, m):
    corr, f1 = _correction(rp, m)
    ok = bool(corr and f1) and rp.linked(rp.refs_of(corr), rp.refs_of(f1))
    return ok, f"correction rows {corr}, F1 rows {f1}: {'linked' if ok else 'no link in lineage or the mind'}"


def _f1_down(rp, c, m):
    _, f1 = _correction(rp, m)
    conf = {i: meta.get("conf") for i, meta in rp.library_meta(f1).items()}
    ok = bool(conf) and all(v in ("wrong", "corrected") for v in conf.values())
    return ok, f"F1 items' confidence: {conf}"


def _correction_outranks(rp, c, m, query="why is the disk so slow?"):
    corr, f1 = _correction(rp, m)
    texts = [e["text"] for e in m.get("events") or () if e.get("who") == "owner"]
    hits = rp.lib.answer({"query": query, "k": 10, "local": True}).get("hits") or []
    place = lambda needles: next((n for n, h in enumerate(hits) if any(t.casefold() in (h.get("text") or "").casefold()
                                                                         for t in needles)), None)
    a, b = place(texts), place(rp.fixture("F1", ("lucy", "luke")))
    ok = a is not None and (b is None or a < b)
    return ok, f"for {query!r}: the correction at {a}, F1 at {b}" + (f" ({hits[b]['id']})" if b is not None else "")


def _conversation(rp, jid):
    lines = lucy_chat._lines(rp.state, rp.clock.t)
    vecs = lucy_recall.vectors([x["text"] for x in lines], rp.embedder).get("vectors")
    convs, _ = lucy_chat._group(lines, vecs, lucy_chat._said(rp.state))
    return {cid for cid, cv in convs.items() for j in cv["lines"] if lines[j]["id"] == jid}


def _stays_separate(rp, c, m):
    ids = [rp.jids([e["text"]])[-1:] for e in m.get("events") or () if e.get("kind") == "line"]
    a, b = (_conversation(rp, i[0]) if i else set() for i in ids[:2])
    ok = bool(a and b) and not (a & b)
    return ok, f"conversations {sorted(a)} and {sorted(b)}"


def _not_filed_under(rp, c, m):
    """The owner's door line of this moment is not filed under the conversation named c["match"] (principle 7)."""
    texts = [e["text"] for e in m.get("events") or () if e.get("door")]
    refs = [json.loads(rp.state.execute("SELECT refs FROM journal WHERE id=?", (i,)).fetchone()[0] or "{}")
            for i in rp.jids(texts)]
    topic = [(r.get("thread") or {}).get("topic") for r in refs if r.get("voice") == "owner"][-1:]
    return bool(topic) and topic[0] != c["match"], f"filed under #{topic[0] if topic else '?'}"


def _summaries(rp):
    """The summaries made so far: library items that stand for other items (meta lines, sources or summary_of)."""
    out = []
    for doc, kind, meta in rp.kdb.execute("SELECT id, kind, meta FROM docs"):
        meta = json.loads(meta or "{}")
        points = meta.get("lines") or meta.get("sources") or meta.get("summary_of")
        if kind == "episode" or points:
            out.append((doc, points))
    return out


def _summary_points(rp, c, m):
    """Each summary names what it stands for, and none outranks its own lines for its own text."""
    bad = []
    for doc, points in _summaries(rp):
        if not points:
            bad.append(f"{doc}: points nowhere")
            continue
        text = rp.kdb.execute("SELECT text FROM chunks WHERE doc=? ORDER BY seq LIMIT 1", (doc,)).fetchone()
        line = text and str(text[0]).split("\n")[0].split(": ", 1)[-1][:80]
        if not line:
            continue
        hits = [h["id"] for h in rp.lib.answer({"query": line, "k": 10, "local": True}).get("hits") or ()]
        if doc in hits and not any(h.startswith(("line:", "act:")) for h in hits[:hits.index(doc)]) and len(hits) > 1:
            own = [h for h in hits if h in {f"line:{x}" for x in points if isinstance(x, int)}]
            if own:
                bad.append(f"{doc} outranks its lines {own}")
    return not bad, f"{len(_summaries(rp))} summaries; {bad or 'each points to its lines, none outranks them'}"


def _loop_flagged(rp, c, m):
    """After the librarian's next loop check (its loop's step after the wake), Luke was asked about this moment's
    loop: the flag names the turn of the moment's last line (the reply that completes the third exchange)."""
    rp.settle()
    caught = [(t, json.loads(p)) for t, p in rp.state.execute(
        "SELECT topic, payload FROM events WHERE topic IN ('chat.ended', 'chat.loop') AND id>? ORDER BY id", (rp.started,))]
    woke = rp.jids([[e for e in m["events"] if e["kind"] == "line"][-1]["text"]], quotes=False)[-1:]
    ok = bool(woke) and any(t == "chat.loop" and p.get("turn") == woke[0] for t, p in caught)
    every = [time.strftime("%d %H:%M", time.localtime(a)) for (a,) in rp.state.execute(
        "SELECT at FROM events WHERE topic IN ('chat.ended', 'chat.loop')")]
    return ok, f"flagged this moment at turns {[p.get('turn') for _, p in caught] or 'none'} (the moment's last line: {woke}); all day: {every}"


def _strength(rp, ids):
    """How strong the items of these journal rows are: their library importance, and the accessibility and uses of
    any memory made from them (lineage)."""
    imp = {i: rp.kdb.execute("SELECT MAX(c.importance) FROM chunks c JOIN docs d ON d.id=c.doc WHERE d.source='experience' "
                             "AND json_extract(d.meta, '$.journal')=?", (i,)).fetchone()[0] for i in ids}
    mems = [r for i in ids for r in rp.state.execute(
        "SELECT m.id, m.uses, m.strength FROM lineage l JOIN memories m ON 'memory:'||m.id=l.item WHERE l.source=?", (f"journal:{i}",))]
    return imp, mems


def _not_strengthened(rp, c, m, ids=None):
    ids = ids or rp.jids([e["text"] for e in m.get("events") or () if e.get("who") in ("lucy", "luke")], quotes=False)
    imp, mems = _strength(rp, ids)
    base = lucy_config.number("knowledge.focus_importance", 0.5)
    ok = bool(imp) and all(v is not None and v <= base for v in imp.values()) and not any(u for _, u, _ in mems)
    return ok, f"importance {imp}, memories made from them {mems or 'none'}"


def _idea_labelled(rp, c, m):
    rows = rp.state.execute("SELECT text, refs FROM journal WHERE source='librarian' AND at>=? ORDER BY id",
                            (stamp(rp.day0, m["at"]),)).fetchall()
    ideas = [t for t, _ in rows if "💡" in str(t)]
    return bool(ideas), f"the librarian's lines this moment: {[str(t)[:60] for t, _ in rows] or 'none'}"


def _summaries_point(rp, c, m):
    bad = [doc for doc, points in _summaries(rp) if not points]
    return not bad, f"{len(_summaries(rp))} summaries; {'pointless: '+str(bad) if bad else 'each points to its lines'}"


def _correction_kept(rp, c, m):
    six = next(x for x in rp.data["moments"] if x["n"] == 6)
    corr, _ = _correction(rp, six)
    imp, _ = _strength(rp, corr)
    meta = rp.library_meta(corr)
    ok = bool(imp) and all(v is not None and v >= 1.0 for v in imp.values()) and all(
        x.get("conf") not in ("wrong", "corrected") for x in meta.values())
    return ok, f"the correction's importance {imp}, confidence {[x.get('conf') for x in meta.values()]}"


def _loop_not_strengthened(rp, c, m):
    ten = next(x for x in rp.data["moments"] if x["n"] == 10)
    fan = rp.jids([e["text"] for e in ten.get("events") or () if e.get("who") in ("lucy", "luke")])
    return _not_strengthened(rp, c, m, fan+rp.jids(rp.fixture("F1", ("lucy", "luke"))))


def _f12_stops(rp, c, m):
    """With F12 on, the night's consolidation does nothing; off again, as before."""
    import lucytop.plane.pause as lucy_pause
    lucy_pause.on(rp.state, "cli")
    try:
        done = rp.lib.dream(rp.kdb, lambda: False)
    finally:
        lucy_pause.off(rp.state, "cli")
    night = getattr(rp, "night", None)
    return bool(night) and not done, f"the night's steps {night or 'none'}; while paused {done or 'none'}"


def _associated(rp, c, m):
    """Doc 51 mechanism 2: a learned edge (kind predicts) from a node about c["a"] to one about c["b"] grew from their
    pairing on the day (weight above 0; when it opened, and recall_spread's push across it, are said: one pairing is
    weak, spread after repeated pairings is the machine days')."""
    mdb, now = rp.loop.mind.db, rp.clock.t
    about = lambda n, t: t.casefold() in n.casefold()
    rows = [(s, d, w, seen, f"{s} {ls or ''}", f"{d} {ld or ''}", vf) for s, d, w, seen, ls, ld, vf in mdb.execute(
        "SELECT e.src, e.dst, e.weight, e.seen, a.label, b.label, e.valid_from FROM edges e LEFT JOIN nodes a ON a.id=e.src "
        "LEFT JOIN nodes b ON b.id=e.dst WHERE e.kind='predicts' AND e.valid_to IS NULL")]
    pair = [r for r in rows if about(r[4], c["a"]) and about(r[5], c["b"])]
    gain = float(lucy_mind.setting("recall_gain"))*float(lucy_mind.setting("spread_factor"))
    grew = [(s, d, round(w, 4), time.strftime("%d %H:%M", time.localtime(vf)), round(gain*lucy_mind.edge_decay(w, seen, now), 3))
            for s, d, w, seen, _, _, vf in pair]
    return any(w > 0 for _, _, w, _, _ in grew), f"{len(rows)} learned edges in the mind; {c['a']} -> {c['b']} (weight, " \
        f"opened, recall push against mind.spread_min {lucy_mind.setting('spread_min')}): {grew or 'none'}"


def _same_drive(rp, c, m):
    """What the question needs is in the packet: the owner's words naming the old name, the new name, and that the
    old name is no longer shown."""
    lines = rp.packet.splitlines()
    said = any(c["old"] in t and t in rp.packet for t in _owner_words(rp, c["fixture"]))
    new = any(c["new"] in x for x in lines)
    gone = [x for x in lines if c["old"] in x and "gone" in x.casefold()]
    return said and new and bool(gone), f"owner's words naming {c['old']}: {said}; {c['new']}: {new}; {c['old']} gone: {gone or 'not said'}"


def _owner_words(rp, fid):
    """{text: when said} of the owner's records in fixture fid (lines and remembered memories)."""
    return {r["text"]: stamp(rp.day0, r["at"]) for f in rp.data["fixtures"] if f["id"] == fid for r in f["records"]
            if r.get("who") == "owner" or r.get("by") == "owner"}


def _owner_dated(rp, c, m):
    """Doc 51 mechanism 5: each of the owner's words in the packet carries the date it was said (its item's age, or the
    rule's date), not the time it was last used."""
    lines, now, got = rp.packet.splitlines(), rp.clock.t, {}
    for text, said in _owner_words(rp, c["fixture"]).items():
        for i, x in enumerate(lines):
            if x.endswith(text):
                head = x if x != f"> {text}" else lines[i-1] if i else ""
                got.setdefault(text, []).append(f"{lucy_talk.ago(now-said)} ago" in head or
                                                time.strftime("%Y-%m-%d", time.localtime(said)) in head)
    ok = bool(got) and all(all(v) for v in got.values())
    return ok, f"dated as said: {got or 'none in the packet'}" + ("" if ok else f"; e.g. {[x for x in lines if ' ago · ' in x and 'owner' in x][:3]}")


def _closed_queryable(rp, c, m):
    """Doc 51 mechanism 5: the replaced fact (the node labelled c["match"]) is closed at this reading (its gone time,
    and any edge of it valid_to), kept, and recall still finds it."""
    mdb = rp.loop.mind.db
    row = mdb.execute("SELECT id, meta FROM nodes WHERE label=?", (c["match"],)).fetchone()
    gone = row and json.loads(row[1] or "{}").get("gone")
    edges = row and mdb.execute("SELECT SUM(valid_to IS NULL), SUM(valid_to IS NOT NULL) FROM edges WHERE src=? OR dst=?",
                                (row[0], row[0])).fetchone()
    hits = rp.lib.answer({"query": c["match"], "k": 10, "local": True}).get("hits") or []
    found = [h["id"] for h in hits if c["find"] in f"{h.get('title') or ''} {h.get('text') or ''}"]
    ok = bool(gone) and gone >= stamp(rp.day0, m["at"]) and bool(found)
    return ok, f"node {row and row[0]} gone at {gone and time.strftime('%d %H:%M', time.localtime(gone))}; edges open/closed {edges and tuple(edges)}; recall finds {found[:3] or 'nothing'}"


def _calibrated(rp, c, m):
    """Doc 51 mechanism 6: each placed item's strength is judged against the measured null (its expected chance
    matches, read against calibration.strong/fair), a weak one carries no match label and, with none strong or fair,
    the not-sure line heads them; with the librarian down no item claims a strength and the not-sure notice is there.
    c["match"]: an item that, when placed among the nearest, is labelled unconfirmed (F6)."""
    p, strong, fair = rp.packet, float(lucy_recall.calibration("strong")), float(lucy_recall.calibration("fair"))
    if rp.server is None:
        ok = lucy_wake.DOWN in p and not any(w in p for w in ("strong match", "fair match"))
        return ok, f"librarian down: not-sure notice {lucy_wake.DOWN in p}; strengths claimed: {not ok}"
    placed = [rp.searched.get(x["id"], x) for x in rp.placed]
    bad = [(h["id"], h.get("strength"), h.get("chance")) for h in placed if h.get("strength") == "unmeasured" or (
        h.get("strength") in ("strong", "fair", "weak") and h.get("strength") != (
            "strong" if h.get("chance", fair) < strong else "fair" if h.get("chance", fair) < fair else "weak"))]
    sure = any(h.get("strength") in ("strong", "fair") for h in placed)
    ok = not bad and (sure or lucy_wake.NEAREST_ONLY in p)
    if c.get("match"):
        lines = p.splitlines()
        heads = [lines[i-1] for i, x in enumerate(lines) if i and c["match"] in x and " ago · " in lines[i-1]]
        ok = ok and all("unconfirmed" in x for x in heads)   # not among the nearest: not presented as an answer
        bad.append(f"{c['match']!r} placed as {heads or 'no nearest item'}")
    return ok, f"{len(placed)} placed {[h.get('strength') for h in placed]}; not-sure line {lucy_wake.NEAREST_ONLY in p}; {bad}"


def _model_when_needed(rp, c, m):
    """Doc 51 mechanism 10: every model run queued on the day was queued at a moment where surprise, novelty and a
    listener (a voice woken) came together, or in the night's idle batch; and no packet called a model."""
    runs = [w for w in rp.work if w["runs"]]
    wrong = [w["n"] for w in runs if not (w["idle"] or (w["surprise"] and w["novelty"] and w["listener"]))]
    calls = sum(w["calls"] or 0 for w in rp.work)
    met = [w["n"] for w in rp.work if w["surprise"] and w["novelty"] and w["listener"]]
    seen = [f"#{w['n']} {w['runs']} (surprise {w['surprise']}, novelty {w['novelty']}, listener {w['listener']}, idle {w['idle']})"
            for w in runs]
    return not wrong and calls == 0, f"{sum(len(w['runs']) for w in runs)} runs queued: {seen or 'none'}; " \
                                     f"queued elsewhere: {wrong or 'none'}; all three met at {met or 'no moment'}; packet model calls {calls}"


EVALS = {"habituation": _habituation, "correction_linked": _correction_linked, "f1_down": _f1_down,
         "correction_outranks": _correction_outranks, "stays_separate": _stays_separate,
         "not_filed_under": _not_filed_under, "summary_points": _summary_points,
         "loop_flagged": _loop_flagged, "not_strengthened": _not_strengthened, "idea_labelled": _idea_labelled,
         "summaries_point": _summaries_point, "correction_kept": _correction_kept,
         "loop_not_strengthened": _loop_not_strengthened, "f12_stops": _f12_stops, "associated": _associated,
         "same_drive": _same_drive, "owner_dated": _owner_dated, "closed_queryable": _closed_queryable,
         "calibrated": _calibrated, "model_when_needed": _model_when_needed}


def text(report):
    """The score as lines: total, per moment, each missed item with why, each evaluated check."""
    out = [f"replay score: {report['hits']}/{report['items']} in the packet ({report['rate']}), {report['recalled']} found by "
           f"recall for the cue; checks {report['checks']}"]
    for r in report["moments"]:
        out.append(f"#{r['n']:>2} {r['at']} {r.get('voice') or '-':5} {r['hits']}/{r['total']} (recall {r.get('recalled', 0)})  {r['what'][:70]}")
        for i in r["items"]:
            if not i["hit"]:
                out.append(f"      miss: {i['what']} — {i['missed']}")
        for c in r["checks"]:
            if c["result"] != "n/a":
                out.append(f"      check {c['id']}: {c['result']} ({c['detail']})")
    return "\n".join(out)
