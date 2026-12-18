"""Ideas on the fly (plan 44 T4c; owner: "the librarian can create on the fly ideas from the context in the stream of
consciousness that luke and lucy can use").

A thread of nothing new: the librarian's mind loop (knowledge/mind Loop) calls hear() for each new stream line of a
voice or the owner and surprise() for a surprise (a missed anticipation: a turn used nothing the mind predicted; a
machine surprise: a stream departing from its prediction past mind.surprise_raise, knowledge/surprise.py), then step() on its own
cycle. No timer of its own: step() runs only with something heard, and at most once per `ideas.window_seconds`
(a line after a quiet spell runs at once, a burst coalesces into the next window).

Each run makes at most `ideas.per_window` ideas, and at most `ideas.per_hour` in any hour, with no model:
- a surprise of the machine, in the words the narratives give it. One idea per kind of surprise: when it comes again, that idea
  is revised and comes back to mind, never a second one;
- a link that keeps coming back: what was active again and again just before something surprised (Mind.associate);
- an analogy: the fast space's nearest memories to the window's lines, past `ideas.min_similar`; a hit recall(local=False)
  would drop (recall.cloud_safe: a local-only memory) never reaches a voice;
- a bridge the mind noticed (knowledge/reflect.py bridges) and no one was told about yet;
- what a voice's line claims, when the voice handed in no idea of its own (Beta 3 M3: marked as the librarian's, for that voice).
What can't be said as one claim a person can read by itself (knowledge/mind/policy.py) stays a signal: it moves attention and
forms nothing. Each idea formed is an `idea.form` message (offer()): marked (meta by, because), unsure, about the things or
ideas it names, fading fast unless used (`ideas.half_life_days`); both voices hear it (Mind.listen as the librarian) and it is
one line in the librarian's stream ("💡 … (because: …)"). It never lets anything act (policy.may_act). Masked throughout. F12
(pause source task) stops it: what was heard meanwhile is dropped. The optional model line is the existing reflection
task (reflect.queue_reflection: its own novelty gate, budget and F12), queued after the rule ideas are out."""
import json
import re
import sqlite3
import time

import lucytop.core.config as lucy_config
import lucytop.knowledge.mind.api as lucy_api
import lucytop.knowledge.mind.policy as lucy_policy
import lucytop.knowledge.mind.world as lucy_world
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

BY = "ideas"                 # meta by of an idea made here
MADE = (BY, "link", "reply")   # ... and of the others step() makes
WHO = {"owner": "the owner", "lucy": "Lucy", "luke": "Luke"}
TURN = 900                   # seconds back a voice's own idea counts as this turn's
LABEL_CHARS = 160            # longest label of a memory quoted in an idea
_ABOUT_ME = re.compile(r"(?:I|I'm|I'll|I've|I'd|we|we're|let me|let's|you|your|ok|okay|yes|no|done|sure)\b", re.I)   # what a voice says of itself or to you: no claim about a thing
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


def connect_new(db, event):
    """One weak hypothesis per intake, supported by a shared subject and matching words."""
    from lucytop.knowledge import ladder, recall
    if lucy_pause.blocks(db, "task"):
        return
    new = ladder._idea(db, event["payload"]["id"], False, None)
    if not new or new["state"] != "live" or new["kind"] == "composite":
        return
    words = set(recall.terms(new["text"]))
    candidates = db.execute(
        "SELECT i.* FROM graph.refs a JOIN graph.refs b ON b.target=a.target JOIN graph.ideas i ON i.id=b.idea "
        "WHERE a.idea=? AND a.target NOT LIKE 'person:%' AND i.state='live' AND i.bus_first<? "
        "ORDER BY i.bus_first DESC LIMIT ?", (new["id"], new["bus_first"], int(lucy_config.get("knowledge.recall_candidates"))))
    for old in candidates:
        if not ladder.visible(old, False) or not words.intersection(recall.terms(old["text"])):
            continue
        if db.execute("SELECT 1 FROM graph.links WHERE src=? AND dst=?", (old["id"], new["id"])).fetchone():
            return   # including a link the owner closed
        with lucy_message.work(cause=event["id"], conversation=(event.get("envelope") or {}).get("conversation")):
            lucy_api.link(db, old["id"], "similar", new["id"], src="librarian:ideas",
                          confidence=lucy_config.get("memory.confidence_prior")["auto"])
        return


def offer(mind, text, /, *, by, about, because="", src="librarian:ideas", confidence=None, voice=None, key=None, now=None, cites=(), kind=None, origin=None, **meta):
    """Form an idea arithmetic or a task made: its node id, or None when it is nothing a person could read by itself, was said
    today, or was called wrong. about: node ids it is tied to, or (link type, id). key: what it stands for (a kind of surprise): an idea with
    that key is revised and comes back instead of a second one. It starts unsure and fades fast."""
    state, now = mind.state(), mind.clock() if now is None else now
    text = mask(" ".join(str(text).split())).strip()
    text = text[:1].upper()+text[1:]
    ties = [a if isinstance(a, tuple) else ("about", a) for a in dict.fromkeys(about) if a]
    anchors = [{"link": {"type": t, "to": a[len("memory:"):]}} if a.startswith("memory:") else {"ref": a[:400]} for t, a in ties]
    source = [lucy_policy.origin(origin or key or ties[0][1])] if ties else []
    kind = kind or ("question" if text.endswith("?") else "claim")
    conf = float(lucy_config.get("memory.confidence_prior")["auto"] if confidence is None else confidence)
    if not text or lucy_policy.refusal(text, kind, anchors, source, conf):
        return None
    old = key and state.execute("SELECT id, text, state, uses, json_extract(meta, '$.status') FROM graph.ideas WHERE json_extract(meta, '$.key')=? "
                                "ORDER BY bus_first DESC LIMIT 1", (key,)).fetchone()
    if (old and old[4] == "contradicted") or state.execute(
            "SELECT 1 FROM graph.ideas WHERE text=? AND (json_extract(meta, '$.status')='contradicted' OR created>=?) LIMIT 1",
            (text, now+1 if key else now-86400)).fetchone():
        return None   # the owner called it wrong, or it was said today
    try:
        if old:
            lucy_api.revise(state, old[0], text if text != old[1] else None, src=src, uses=old[3]+1, access=1.0, last_use=now, state="live", at=now,
                            meta={"because": mask(because), "told": None})
            have = {d for (d,) in state.execute("SELECT dst FROM graph.links WHERE src=? AND valid_to IS NULL", (old[0],))}
            for t, a in ties:   # a group that gained a member
                if a.startswith("memory:") and a[len("memory:"):] not in have:
                    lucy_api.link(state, old[0], t, a[len("memory:"):], src=src, confidence=conf, at=now)
            return "memory:"+old[0]
        return "memory:"+lucy_api.form(state, text, src=src, about=anchors, source=source, kind=kind,
                                       confidence=conf, at=now, memory=None if kind == "composite" else "hypothesis", half_life=float(setting("half_life_days")), made_from=[str(c)[:400] for c in cites][:50],
                                       meta={"by": by, "status": "open", "because": mask(because), "cites": len(list(cites)), **({"key": key} if key else {}), **meta},
                                       **({"for": voice} if voice else {}))
    except lucy_api.Refused:   # what it is about is gone
        return None


def mark(mind, id, src="librarian:ideas", **meta):
    """Note something on an idea (told, reflected); its words stay."""
    lucy_api.revise(mind.state(), id.removeprefix("memory:"), src=src, meta=meta)


def made_since(mind_db, since):
    """Ideas made here since (wall clock)."""
    return mind_db.execute("SELECT COUNT(*) FROM nodes WHERE kind='idea' AND json_extract(meta, '$.by') IN (?,?,?) AND created>=?",
                           (*MADE, since)).fetchone()[0]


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
            self.surprises = (self.surprises+[(voice, why, detail)])[-HEARD_MAX:]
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
        for claim, about, because, more in self._candidates(heard, surprises, wall):
            if len(made) >= room:
                break
            got = self._write(claim, about, because, wall, **more)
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
        """(the claim, what it is about, because, more) of each idea that could be formed now, the likeliest first. Each carries its
        own cause or none: only an analogy and a voice's own words come from what was heard."""
        machine = [(why, d) for voice, why, d in surprises if voice is None and _thing(d.get("stream"))]   # how busy the bus or a stream is moves attention only
        for why, d in machine[-1:]:
            yield why, [_thing(d["stream"])], words("because_surprise", why=why), \
                {"by": BY, "key": str(d.get("kind") or d["stream"])}
        if machine:
            for a, b, claim in self._links():
                yield claim, [a, b], words("because_link"), {"by": "link", "key": f"link {a} {b}"}
        if heard:
            who, line = heard[-1][0], heard[-1][1]
            because = words("because_heard", who=who, line=line[:80])
            for node, label in self._analogies(" ".join(t for _, t in heard[-3:])):
                if node:
                    yield words("analogy", what=_clip(label), who=WHO.get(who, who), line=_clip(line)), [node], because, {"by": BY}
            if who in ("lucy", "luke") and (claim := self._claim(who, line, now)):
                yield claim, ["person:"+who], because, {"by": "reply", "voice": who, "src": "librarian:extract"}
        for node, label in self._bridges(now):
            yield None, [node], "", {"label": label}

    def _links(self):
        """What keeps coming just before a surprise (Mind.associate's learnt links), said as a claim: from a thing with a name of its
        own, active now, that predicts few things (one that is always there predicts everything and says nothing)."""
        db, out = self.mind.db, []
        rows = db.execute("SELECT e.src, e.dst, a.label, b.label FROM main.edges e JOIN main.nodes a ON a.id=e.src JOIN main.nodes b ON b.id=e.dst "
                          "WHERE e.kind='predicts' AND e.valid_to IS NULL AND mind_decay(e.weight, e.seen, ?)>=? AND json_extract(a.meta, '$.type') "
                          "IN ('program', 'service', 'container', 'project', 'volume') AND e.dst LIKE 'job:%' AND EXISTS (SELECT 1 FROM "
                          "activation x WHERE x.node=e.src) ORDER BY e.weight DESC LIMIT 20", (self.mind.clock(), float(setting("link_least")))).fetchall()
        for a, b, name, what in rows:
            if db.execute("SELECT COUNT(*) FROM main.edges WHERE src=? AND kind='predicts' AND valid_to IS NULL AND weight>=?",
                          (a, float(setting("link_least")))).fetchone()[0] <= int(setting("link_most")):
                out.append((a, b, words("link", a=_clip(name), b=what)))
        return out

    def _claim(self, voice, line, now):
        """The first claim of a voice's line that reads by itself, unless the voice handed in an idea itself lately."""
        if self.mind.state().execute("SELECT 1 FROM graph.ideas WHERE author LIKE ? AND updated>=? LIMIT 1", (f"session:{voice}%", now-TURN)).fetchone():
            return None
        return next((c for c in lucy_policy.claims(line) if not c.endswith("?") and not _ABOUT_ME.match(c) and not lucy_policy.unreadable(c)), None)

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

    # -- out ------------------------------------------------------------------------------------------------------
    def _write(self, claim, about, because, now, by=BY, label=None, **more):
        """Form it (or tell one the mind formed already: claim None), let both voices hear it, and say it in the librarian's stream."""
        import lucytop.knowledge.monologue as lucy_monologue
        if claim is None:
            id, text = about[0], label
            mark(self.mind, id, told=now)
        else:
            if MARK in claim:
                return None   # quoting another idea
            id = offer(self.mind, claim, by=by, about=about, because=because, now=now, cites=about, **more)
            if id is None:
                return None
            text = lucy_world.said(self.mind.db, id) or claim
        self.mind.listen("librarian", [id])   # everyone hears it: both voices' activation, so Attention lists it
        if by == "reply":
            return id, text, because   # the voice just said it: no need to say it again
        said = because.removeprefix(words("because_surprise", why=""))   # a surprise idea says its surprise once
        line = words("line", what=text)   # an analogy quotes the line it came from, and a surprise is its own reason
        lucy_monologue.note("librarian", f"{line} ({words('because', why=because)})" if because and by != BY and said.casefold() not in text.casefold() else line,
                            writer="librarian", db=self.mind.state(), now=now)
        if len(about) >= int(setting("strong_cites")):   # 42x44: a strong idea is an Initiative event (initiative.TOPICS)
            try:
                st = self.mind.state()
                own = not st.in_transaction   # as monologue.note: a caller's open transaction is the caller's to commit
                lucy_store.publish(st, "idea.strong", BY, {"id": id, "text": text, "cites": len(about)}, commit=False)
                if own:
                    st.commit()
            except Exception:
                pass
        return id, text, because


def _clip(text, most=110):
    """A quoted thing's words, short enough for a claim, without the full stop that would end it."""
    text = " ".join(str(text).split()).rstrip(".!?; ")
    return (text if len(text) <= most else text[:most-1].rstrip()+"…").replace(". ", ", ").replace("; ", ", ")


def _thing(stream):
    """What a stream is about, as a thing: its job."""
    parts = str(stream or "").split(":")
    return "job:"+parts[1] if len(parts) > 1 and parts[0] in ("changes", "metric", "gone", "space") and parts[1] else None
