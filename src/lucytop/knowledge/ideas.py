"""Ideas on the fly (plan 44 T4c; owner: "the librarian can create on the fly ideas from the context in the stream of
consciousness that luke and lucy can use").

A thread of nothing new: the librarian's mind loop (knowledge/mind.py Loop) calls hear() for each new stream line of a
voice or the owner and surprise() for a surprise (a missed anticipation: a turn used nothing the mind predicted; a
machine surprise: a stream departing from its prediction past mind.surprise_raise, knowledge/surprise.py), then step() on its own
cycle. No timer of its own: step() runs only with something heard, and at most once per `ideas.window_seconds`
(a line after a quiet spell runs at once, a burst coalesces into the next window).

Each run makes at most `ideas.per_window` ideas, and at most `ideas.per_hour` in any hour, with no model:
- a surprise first ("not what I expected: …", because: surprise …), so fewer surprises mean fewer ideas;
- an analogy: the fast space's nearest docs and memories to the window's lines (the librarian's similar(), the same
  kNN recall uses), past `ideas.min_similar`; a hit recall(local=False) would drop (recall.cloud_safe: a kept-local
  page, a local-only doc or memory) never reaches a voice;
- a bridge idea the mind already made (knowledge/reflect.py bridges) and no one was told about yet;
- what the mind anticipates next for the voice that spoke (Mind.anticipate's open tier).
Each becomes an `idea` node (meta status open, by ideas, because) whose `about` edges are hypotheses (never may_act),
heard by both voices (Mind.listen as the librarian: it reaches their working sets, so the Mind window lists it under
Ideas, unconfirmed, for C/W), and one line in the librarian's stream ("💡 … (because: …)"). Masked throughout. F12
(pause source task) stops it: what was heard meanwhile is dropped. The optional model line is the existing reflection
task (reflect.queue_reflection: its own novelty gate, budget and F12), queued after the rule ideas are out."""
import hashlib
import json
import sqlite3
import time

import lucytop.core.config as lucy_config
import lucytop.knowledge.lineage as lucy_lineage
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

BY = "ideas"                 # meta by of an idea made here
LABEL_CHARS = 160            # longest idea text kept on its node
HEARD_MAX = 20               # newest heard lines kept between runs


def setting(key):
    return lucy_config.get("ideas."+key)


def mask(text):
    return lucy_store.mask_text(str(text))[0]


def words(key, **values):
    import string
    return string.Template(str((setting("words") or {}).get(key) or "")).safe_substitute(values)


MARK = "💡"   # an idea's line starts with it (ideas.words)


def of_idea(mind, node=None, label=None, who=None):
    """True when a thing is an idea or made of one, so no idea is built from it (doc 51): an idea node, an episode of
    the librarian's stream, a line the librarian wrote (who), or a label quoting an idea."""
    if (label and MARK in str(label)) or who == "librarian" or (isinstance(who, list) and "librarian" in who):
        return True
    row = mind.db.execute("SELECT kind, meta FROM nodes WHERE id=?", (node,)).fetchone() if node else None
    try:
        return bool(row) and (row[0] == "idea" or (row[0] == "episode" and json.loads(row[1] or "{}").get("source") == "librarian"))
    except ValueError:
        return False


LINES = ("line", "act", "episode")   # conversation: an analogy or a bridge never goes through one (doc 51)


def _id(text, now):
    """An idea's id: its text and the local day, so "likely next: X" may be said again another day."""
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    return "idea:fly:"+hashlib.sha256(f"{day}\n{text}".encode()).hexdigest()[:16]


def made_since(mind_db, since):
    """Ideas made here since (wall clock)."""
    return mind_db.execute("SELECT COUNT(*) FROM nodes WHERE kind='idea' AND json_extract(meta, '$.by')=? AND created>=?",
                           (BY, since)).fetchone()[0]


class Ideas:
    """The ideas of one mind loop (see the module doc). mind: its Mind; similar(text, k): the fast-space kNN."""

    def __init__(self, mind, similar=None):
        self.mind, self.similar = mind, similar
        self.heard, self.surprises, self.last = [], [], None
        self.led = {}   # heard, surprise: the newest message of each, which the next ideas answer

    def hear(self, speaker, text, event=None):
        """A stream line of a voice or the owner (never the librarian's own: no idea from an idea); event: its message."""
        text = mask(text).strip()
        if text and speaker != "librarian":
            self.heard = (self.heard+[(speaker, text)])[-HEARD_MAX:]
            self.led["heard"] = event

    def surprise(self, why, voice=None, **detail):
        """A surprise heard (detail: a machine surprise's stream, value, expected, z, felt and wake, doc 51)."""
        why = mask(why).strip()
        if why:
            self.surprises = (self.surprises+[(voice, why)])[-HEARD_MAX:]
            try:   # plan 44 T5: the voice's next stream line is expanded (monologue.surprised); a machine surprise is for both;
                   # with wake true it is Initiative's machine event (plane/initiative.py TOPICS)
                self.led["surprise"] = lucy_store.publish(self.mind.state(), "mind.surprise", voice or "librarian",
                                   {"voice": voice, "why": why, **{k: mask(v) if isinstance(v, str) else v for k, v in detail.items()}}, src="librarian:surprise")
            except Exception:
                pass

    def due(self, now):
        return bool(self.heard or self.surprises) and (self.last is None or now-self.last >= float(setting("window_seconds")))

    def step(self, now, wall=None):
        """One run when due (now: the loop's monotonic clock): the ideas made, [(id, text, because)]."""
        if not setting("enabled") or not self.due(now):
            return []
        self.last = now
        heard, surprises, self.heard, self.surprises = self.heard, self.surprises, [], []
        state = self.mind.state()
        if lucy_pause.blocks(state, "task"):   # F12: nothing heard meanwhile is kept for later
            return []
        wall = self.mind.clock() if wall is None else wall
        room = min(int(setting("per_window")), int(setting("per_hour"))-made_since(self.mind.db, wall-3600))
        if room <= 0:
            return []
        led, self.led = self.led, {}
        with lucy_message.work(led.get("heard") or led.get("surprise"), why=None if led.get("heard") or led.get("surprise") else "what was heard made an idea"):
            return self._made(heard, surprises, wall, room)

    def _made(self, heard, surprises, wall, room):
        made = []
        for text, cites, because in self._candidates(heard, surprises, wall):
            if len(made) >= room:
                break
            got = self._write(text, cites, because, wall)
            if got:
                made.append(got)
        if made:
            try:
                import lucytop.knowledge.reflect as lucy_reflect
                lucy_reflect.queue_reflection(self.mind)   # the optional model line: its own gate, budget and F12
            except Exception:
                pass
        return made

    # -- the candidates (no model) --------------------------------------------------------------------------------
    def _candidates(self, heard, surprises, now):
        # each candidate carries its own real cause or none: only an analogy comes from what was heard (or the
        # surprise when nothing was); a bridge (made earlier from perception) and the anticipated next never borrow it
        surprised = words("because_surprise", why=surprises[-1][1]) if surprises else ""
        for voice, why in surprises[-1:]:
            yield words("surprise", what=why), [], surprised
        lines = " ".join(t for _, t in heard[-3:]) or " ".join(w for _, w in surprises[-3:])
        cue = words("because_heard", who=heard[-1][0], line=heard[-1][1][:80]) if heard else surprised
        for node, label in self._analogies(lines):
            yield words("analogy", what=label), [node] if node else [], cue
        for node, label in self._bridges(now):
            yield words("bridge", what=label), [node], ""
        speaker = next((s for s, _ in reversed(heard) if s in ("lucy", "luke")), "lucy")
        for node, label in self._anticipated(speaker):
            yield words("next", what=label), [node], ""

    def _analogies(self, text):
        if not text or self.similar is None:
            return []
        try:
            near = list(self.similar(text, int(setting("analogies"))))
        except Exception:
            return []
        out, least = [], float(setting("min_similar"))
        for ref, score in near:
            try:
                if float(score) < least:
                    continue
            except (TypeError, ValueError):
                continue
            label = self._label(str(ref))
            if label and not of_idea(self.mind, *label) and not (label[0] and str(label[0]).startswith("episode:")):
                out.append(label)
        return out

    def _label(self, ref):
        """(mind node or None, label) of a recall hit, or None when it must not reach a voice: the rule of plan 42's
        recall(local=False) (recall.cloud_safe, stacks.cloud_ok per hit; a memory by Mind.cloud_node)."""
        try:
            return self._label_of(ref)
        except sqlite3.Error:
            return None   # fail closed: a locked mind, memory store or library never aborts step() (what was heard is gone)

    def _label_of(self, ref):
        row = self.mind.db.execute("SELECT label FROM nodes WHERE id=?", (mask(ref),)).fetchone()
        if ref.startswith("memory:"):
            if not self.mind.cloud_node(mask(ref)):
                return None   # a local-only memory (or one naming a refused page)
            if row:
                return mask(ref), row[0]
            import lucytop.knowledge.memory as lucy_memory
            got = lucy_memory.get(self.mind.state(), ref[len("memory:"):])
            return (None, mask(got["text"])[:LABEL_CHARS]) if got and got.get("text") else None
        import lucytop.knowledge.recall as lucy_recall
        try:
            kdb = lucy_recall.open_library(wait=.2)
        except (FileNotFoundError, OSError):
            return None   # fail closed: without the library its local_only can't be checked, so nothing reaches a voice
        try:
            doc = kdb.execute("SELECT title, meta, kind, ref FROM docs WHERE id=?", (ref,)).fetchone()
        finally:
            kdb.close()
        try:
            meta = json.loads(doc[1]) if doc and doc[1] else {}
        except ValueError:
            meta = {}
        if doc is None:
            return None   # not in the library: nothing to check it against, so nothing reaches a voice (fail closed)
        hit = {"id": ref, "kind": doc[2], "ref": doc[3], "meta": meta if isinstance(meta, dict) else {}}
        if of_idea(self.mind, label=doc[0], who=hit["meta"].get("who")) or doc[2] in LINES:
            return None   # an idea, or a conversation line: an idea links what is perceived or known
        if not lucy_recall.cloud_safe([hit]):
            return None   # the cloud boundary (recall(local=False)): a kept-local page or local-only doc never reaches a voice
        title = doc[0] or (row[0] if row else None)
        return ((mask(ref) if row else None), mask(title)) if title else None

    def _bridges(self, since):
        rows = self.mind.db.execute("SELECT id, label FROM nodes WHERE kind='idea' AND json_extract(meta, '$.by')='bridge' AND "
                                    "json_extract(meta, '$.told') IS NULL AND COALESCE(json_extract(meta, '$.status'), 'open')='open' "
                                    "AND created>=? ORDER BY created DESC LIMIT 2", (since-3600,)).fetchall()
        return [(id, label) for id, label in rows]

    def _anticipated(self, voice):
        try:
            rows = self.mind.db.execute("SELECT a.ref, n.label FROM anticipated a JOIN nodes n ON n.id=a.ref WHERE a.voice=? "
                                        "AND a.used=0 ORDER BY a.score DESC LIMIT 1", (voice,)).fetchall()
        except Exception:
            return []
        return [(ref, label) for ref, label in rows if not of_idea(self.mind, ref, label)]

    # -- out ------------------------------------------------------------------------------------------------------
    def _write(self, text, cites, because, now):
        import lucytop.knowledge.monologue as lucy_monologue
        text = mask(text)[:LABEL_CHARS]
        id = _id(text, now)
        db = self.mind.db
        if not text or text.count(MARK) > 1 or db.execute("SELECT 1 FROM nodes WHERE id=?", (id,)).fetchone():
            return None   # said already today: never repeated; quoting another idea: never
        if db.execute("SELECT 1 FROM nodes WHERE kind='idea' AND label=? AND json_extract(meta, '$.by')=? AND "
                      "json_extract(meta, '$.status')='contradicted' LIMIT 1", (text, BY)).fetchone():
            return None   # the owner called it wrong (W): never said again
        cites = [c for c in dict.fromkeys(cites) if c and db.execute("SELECT 1 FROM nodes WHERE id=?", (c,)).fetchone()]
        with db:
            self.mind.node(id, "idea", text, now=now, status="open", by=BY, because=mask(because), cites=cites)
            for c in cites:
                self.mind.edge(id, c, "about", BY, now, confidence=float(lucy_config.get("mind.default_conf")),
                               created_by="mind", status="hypothesis")
                if c.startswith("idea:bridge:") or c.startswith("idea:new:"):
                    meta = json.loads(db.execute("SELECT meta FROM nodes WHERE id=?", (c,)).fetchone()[0] or "{}")
                    db.execute("UPDATE nodes SET meta=? WHERE id=?", (json.dumps({**meta, "told": now}), c))
        lucy_lineage.note(self.mind, id, cites, now)   # doc 51 mechanism 8: what the idea was made from
        self.mind.listen("librarian", [id])   # everyone hears it: both voices' activation, so Attention lists it
        said = because.removeprefix(words("because_surprise", why=""))   # a surprise idea says its surprise once
        lucy_monologue.note("librarian", f"{text} ({words('because', why=because)})" if because and said not in text else text,
                            writer="librarian", db=self.mind.state(), now=now)
        if len(cites) >= int(setting("strong_cites")):   # 42x44: a strong idea is an Initiative event (initiative.TOPICS)
            try:
                st = self.mind.state()
                own = not st.in_transaction   # as monologue.note: a caller's open transaction is the caller's to commit
                lucy_store.publish(st, "idea.strong", BY, {"id": id, "text": text, "cites": len(cites)}, commit=False)
                if own:
                    st.commit()
            except Exception:
                pass
        return id, text, because
