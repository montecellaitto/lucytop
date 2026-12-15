"""The readable mind (plan 44 T1): what a voice attends to, as plain sentences, and the owner's steering.

- **attention(voice, include_internals=False)** -> Attention: what the Mind window (F10), the header and `--mind show`
  draw. It reuses the turn hook's assembly (knowledge/monologue.py: the working set as Mind.working_set gives it, the
  open task focus, the stream entries) and its bounds; it adds no decay, score or lifecycle of its own (owner: "things
  decay allowing for neuro plasticity"): a ▲/▼ trend is the existing activation decay since the item's last raise
  (exp(-Δt/mind.tau_minutes) against `mind.attention.rising`/`fading`). Raw process entities (`mind.attention.internal`
  ids, `internal_labels`) stay out unless include_internals; routine collector entities (`routine_jobs`, and the kinds
  in `mind.attenuate.<voice>`) are attenuated: listed after the rest, at most `routine_most`. Pages (▤) show only once
  Stacks exist (plan 42). Every sentence comes from config/data/narratives.yaml (sources `attention.*`), every glyph
  and bound from lucytop.yaml `mind.attention.*`. Nothing read is proportional to history: the working set (at most
  mind.working_set), id ranges from MAX(id) (at most `event_scan` newest bus events and journal entries, and the
  stream and focus readers' `mind.journal_window`), primary-key reads (the marks, the handoffs) and a LIMIT per query.
  Focus is the owner's focus, the open task focus and, for Luke, his open plan (the newest handoff still open).
- **steer(voice, verb, item, by="owner")**: focus, keep and let_go are the owner's acts, never a voice's (refused when by
  is not the owner or the caller runs in a voice's pane). Each writes one "You" line into the voice's stream (journal
  source user, refs from owner) and one bus act `mind.steer` (source owner), and deletes nothing. They are
  attention-level marks (marks()), kept in the store's meta per voice in the same transaction (the bus acts stay the
  record; each list keeps the newest mind.working_set) and lasting until the owner changes them: the next assembly honours them (honour(): a let-go item is left out,
  a kept one comes first; keep is not a memory pin), and a focus reaches the voice in its next turn's context, never
  mid-turn (the hook reads marks when a turn starts). Marks that cannot be read fail closed: the turn's context has one
  notice line instead of its Working memory, and attention() says attention is unavailable.
  Plan 44 T4 adds the owner's verdicts through the same door (VERDICTS, no marks): confirm / wrong on an idea record
  the owner's statement on its hypotheses (the hypothesis path: confirmed, or contradicted with valid_to), and ignore
  adds a kind of thing to `mind.attenuate.<voice>` (lucy_settings; attenuated, never deleted)."""
import fnmatch
import importlib.util
import json
import math
import re
import sqlite3
import time
from dataclasses import asdict, dataclass

import lucytop.core.config as lucy_config
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store

OWNER = "owner"
VERBS = ("focus", "keep", "let_go")
VERDICTS = ("confirm", "wrong", "ignore")   # plan 44 T4: the owner's verdicts on an idea or a kind (no marks: the mind and settings keep them)
TOPIC = "mind.steer"            # the owner's steering act on the bus
SET_ASIDE = "mind.working_set"  # the mind loop's working-set changes (their `left` labels are what was set aside)
MARKS = "attention.marks"       # store meta attention.marks.<voice>: the owner's standing marks (focus, keep, let_go)
Refused = lucy_monologue.Refused


@dataclass
class Attention:
    """A voice's attention, each list bounded by `mind.attention.*`:
    focus [{kind: now|owner|task|plan|empty|unavailable, text, at, ref, pending}] (at most focus_max; pending: no turn of
    the voice has started since the owner's focus); in_mind [{id, kind, glyph, trend, text, label, kept, routine}] (at most in_mind, of total);
    total: the working set's items that could be listed; brought_back [{id, kind, glyph, text, at}]; ideas [{id, glyph,
    trend, text, supports, contradicts}]; concepts [{id, glyph, text}]; set_aside [{text, at, by: mind|owner}];
    header: one line ("Lucy · working on: X · 8 in mind · thought 1m ago")."""
    focus: list
    in_mind: list
    total: int
    brought_back: list
    ideas: list
    concepts: list
    set_aside: list
    header: str

    def as_dict(self):
        return asdict(self)


def setting(key):
    return lucy_config.get("mind.attention."+key)


def _n(key):
    return max(0, int(setting(key)))


def name(voice):
    """The speaker's name of a voice or stream (ui.mind_chat.speakers: Lucy, Luke, Librarian)."""
    return lucy_monologue.speaker(voice)[0]


def words(source, voice, **record):
    """The sentence the narratives source says (config/data/narratives.yaml `attention.*`), with the voice's name and
    pronouns (`mind.attention.pronouns`); "" when the source is unknown."""
    if lucy_grammar.narratives(source) is None:
        return ""
    who = (setting("pronouns") or {}).get(voice) or {}
    rec = {"name": name(voice), **{k: v for k, v in (who.items() if isinstance(who, dict) else ())},
           **{k: v for k, v in record.items() if v not in (None, "")}}
    return lucy_grammar.say(source, rec)


RAW_ID = re.compile(r"\b(?:remembered )?m:[0-9a-f]{8,}\b:?")   # a memory's id inside a journal record
PID = re.compile(r"\s*\(?\b(?:runs )?pid \d+\)?", re.I)   # a process id named in a sentence ("… runs pid 65938.")


def plain_text(text, whole=None):
    """What the Mind window and Activity show for a record or a node's facts (display only: the record, the packet and
    Enter keep it whole): a raw memory id left out; a fact naming a pid left out of "a · b", and when that was all, the
    thing's own name (`whole`), else the sentence without its pid."""
    text = str(text or "")
    out = RAW_ID.sub("", text).strip() or text
    if PID.search(out):
        kept = [part for part in out.split(" · ") if not PID.search(part)]
        out = " · ".join(kept) if kept else whole or PID.sub("", out).strip() or out
    return out


def episode_text(node_id, label):
    """An episode thing as a sentence (narratives `attention.episode.*`, as Thinking narrates): "Lucy replied: …",
    "Luke was asked: …", "You said: …"; another record says its kind in words (`attention.episode.<kind>`, an error) or
    its text alone, raw memory ids left out. The mind's label is "<source> <kind>: <text>"; the Mind window's header,
    focus, In mind and Thinking say records through here (display only: the wake packet reads the labels as stored)."""
    if internal(node_id, label):   # a raw internal (an LLM call record, a pid's process) as the focus: said in words
        return words("attention.episode.internal", "") or label
    got = re.match(r"(\S+) (\w+): (.*)", str(label or ""), re.S)
    if not got:
        return label
    source, kind, text = got.groups()
    text = plain_text(text)   # a record's raw memory id ("remembered m:02f2…: …") or a pid is never said
    parts = str(node_id or "").removeprefix("episode:").split("|")
    if source == "user":
        said = words("attention.episode.owner", "", text=text)
    elif source == "lucy-claude" and len(parts) > 1 and parts[1] in lucy_monologue.PANES:
        said = words(f"attention.episode.{kind}", lucy_monologue.PANES[parts[1]], text=text)
    else:   # another record: its kind in words when the narratives have them (an error), else its text alone
        said = words(f"attention.episode.{kind}", "", text=text) if kind not in ("reply", "request") else ""
    return said or text


def now_words(current):
    """A voice's mind.now as the Mind window says it (header, focus, the graph's centre): a record or a raw internal in
    words (episode_text), anything else as stored."""
    ref, what = current.get("ref"), current.get("what")
    return episode_text(ref, what) if str(ref or "").startswith("episode:") or internal(ref, what) else what


def title(key, voice):
    """A section title (`attention.title.<key>`: focus, in_mind, ideas, concepts, set_aside, brought_back)."""
    return words(f"attention.title.{key}", voice)


def stacks():
    """True once Stacks exist (plan 42): only then are pages (▤) shown."""
    try:
        return importlib.util.find_spec("lucytop.knowledge.stacks") is not None
    except (ImportError, ValueError):
        return False


def internal(id, label=None):
    """A raw internal (a pid's process entity and the like: `mind.attention.internal` ids, `internal_labels`)."""
    return any(fnmatch.fnmatchcase(str(id or ""), p) for p in setting("internal") or ()) or \
        (label is not None and any(fnmatch.fnmatchcase(str(label), p) for p in setting("internal_labels") or ()))


def kind_of(kind, meta):
    """The attention kind of a mind node: fact (a collector perception, trusted), thing, memory, page, hypothesis (an
    idea, unconfirmed), concept or episode."""
    if kind == "entity":
        return "fact" if (meta or {}).get("jobs") else "thing"
    return {"idea": "hypothesis"}.get(kind, kind if kind in ("memory", "page", "concept", "episode") else "thing")


def glyph(kind):
    return str((setting("glyphs") or {}).get(kind) or "")


def trend(a, t, now):
    """▲ while an item's activation is still at least `rising` of its last raise, ▼ once under `fading` (the existing
    decay exp(-Δt/mind.tau_minutes), nothing of its own); "" between."""
    if a is None or t is None:
        return ""
    share = math.exp(-max(0.0, float(now)-float(t))/(60*float(lucy_config.get("mind.tau_minutes"))))
    marks = setting("trends") or {}
    return str(marks.get("up") or "") if share >= float(setting("rising")) else \
        str(marks.get("down") or "") if share < float(setting("fading")) else ""


def routine(id, kind, meta, voice):
    """Routine: a collector entity whose jobs are all `routine_jobs`, or a kind or id the owner attenuated for this
    voice (`mind.attenuate.<voice>`)."""
    jobs = set((meta or {}).get("jobs") or ())
    if jobs and jobs <= set(setting("routine_jobs") or ()):
        return True
    return any(kind == p or fnmatch.fnmatchcase(str(id), p) for p in (lucy_config.get(f"mind.attenuate.{voice}") or ()))


# -- the owner's marks --------------------------------------------------------------------------------------------------

def _recent(state, topics):
    """[(id, at, topic, source, payload)] of the newest `event_scan` events on topics, oldest first (bounded: an id
    range from the newest event, never the whole bus)."""
    if state is None:
        return []
    try:
        top = state.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
        marks = ",".join("?"*len(topics))
        rows = state.execute(f"SELECT id, at, topic, source, payload FROM events WHERE id>? AND topic IN ({marks}) ORDER BY id",
                             (top-_n("event_scan"), *topics)).fetchall()
    except sqlite3.Error:
        return []
    out = []
    for id, at, topic, source, payload in rows:
        try:
            p = json.loads(payload)
        except (TypeError, ValueError):
            continue
        if isinstance(p, dict):
            out.append((id, float(at or 0), topic, source, p))
    return out


def _key(act):
    return act.get("ref") or str(act.get("item") or "").casefold()


EMPTY = {"focus": None, "keep": [], "let_go": []}


def _marks_key(voice):
    return f"{MARKS}.{voice}"


def marks(state, voice):
    """The owner's standing marks for voice: {focus: act | None, keep: [act], let_go: [act]}, each act {verb, item,
    ref, at}, newest first. They live in the store's meta (one row per voice, written with each steering act; the bus
    acts stay the record) and last until the owner changes them, whatever the bus does. None when they cannot be read
    (the caller fails closed)."""
    if state is None:
        return None
    try:
        row = state.execute("SELECT value FROM meta WHERE key=?", (_marks_key(voice),)).fetchone()
        got = json.loads(row[0]) if row else EMPTY
    except (sqlite3.Error, TypeError, ValueError):
        return None
    if not isinstance(got, dict) or not isinstance(got.get("keep", []), list) or not isinstance(got.get("let_go", []), list):
        return None
    return {"focus": got.get("focus") if isinstance(got.get("focus"), dict) else None,
            "keep": [a for a in got.get("keep") or [] if isinstance(a, dict)],
            "let_go": [a for a in got.get("let_go") or [] if isinstance(a, dict)]}


def _marked(current, act):
    """The marks after one steering act (the newest act per item wins; a focus with no item clears it)."""
    out = {"focus": current["focus"], "keep": list(current["keep"]), "let_go": list(current["let_go"])}
    if act["verb"] == "focus":
        out["focus"] = act if act["item"] else None
        return out
    mine, other = ("keep", "let_go") if act["verb"] == "keep" else ("let_go", "keep")
    out[other] = [a for a in out[other] if _key(a) != _key(act)]
    out[mine] = ([act]+[a for a in out[mine] if _key(a) != _key(act)])[:int(lucy_config.get("mind.working_set"))]   # oldest dropped
    return out


def _matches(item, act):
    return item.get("id") == act.get("ref") or str(item.get("label") or "").casefold() == act["item"].casefold() or \
        item.get("id") == act["item"]


def honour(mind, voice, items, mark=None):
    """The working set as the next assembly sees it: let-go items out, kept ones marked `kept` and first (a kept node
    no longer in the working set comes back as a plain item; at most `in_mind` of them)."""
    if not mark:
        return items
    out = [dict(i) for i in items if not any(_matches(i, a) for a in mark["let_go"])]
    for i in out:
        i["kept"] = any(_matches(i, a) for a in mark["keep"])
    extra = []
    for act in mark["keep"][:_n("in_mind")]:
        if any(_matches(i, act) for i in out) or not act.get("ref"):
            continue
        try:
            row = mind.db.execute("SELECT kind, label FROM nodes WHERE id=?", (act["ref"],)).fetchone()
        except sqlite3.Error:
            row = None
        if row:
            extra.append({"id": act["ref"], "kind": row[0], "label": row[1], "line": mind._line(act["ref"], row[1]),
                          "pointers": [], "a": 0.0, "tag": None, "kept": True})
    return extra+sorted(out, key=lambda i: not i["kept"])


# -- attention ----------------------------------------------------------------------------------------------------------

def _open(state, mind_db):
    """(state, mind_db, absent): absent when there is no store at all yet (an empty mind, not an unreadable one); a
    store that exists is opened, never created."""
    absent = False
    if state is None:
        absent = not lucy_store.path().exists()
        try:
            state = None if absent else lucy_store.open_db(create=False)
            if state is not None:
                state.execute(f"PRAGMA busy_timeout={lucy_config.number('mind.hook_busy_ms', 500)}")
        except (OSError, sqlite3.Error):
            state = None
    return state, (lucy_mind.read_only() if mind_db is None else mind_db), absent


def _node(mind_db, id):
    try:
        row = mind_db.execute("SELECT kind, label, created, last_seen, meta FROM nodes WHERE id=?", (id,)).fetchone()
        meta = json.loads(row[4] or "{}") if row else {}
    except (sqlite3.Error, ValueError):
        return None, {}
    return row, (meta if isinstance(meta, dict) else {})


def _linked(mind_db, id):
    """Whether anything open is said about a node (one indexed row each way)."""
    try:
        return any(mind_db.execute(f"SELECT 1 FROM edges WHERE {end}=? AND valid_to IS NULL LIMIT 1", (id,)).fetchone()
                   for end in ("src", "dst"))
    except sqlite3.Error:
        return False


def _clock(at):
    return time.strftime("%H:%M", time.localtime(float(at)))


def _ago(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds}s" if seconds < 60 else f"{seconds//60}m" if seconds < 3600 else f"{seconds//3600}h" if seconds < 86400 \
        else f"{seconds//86400}d"


def _turn_since(state, voice, at):
    """Whether a turn of the voice STARTED after at (its pane's prompt: journal kind request), among the newest
    `event_scan` journal entries: only such a turn's context carried the owner's act."""
    try:
        top = state.execute("SELECT COALESCE(MAX(id), 0) FROM journal").fetchone()[0]
        prefix = f"lucy-claude|{lucy_monologue.PANE_OF[voice]}|"   # the pane's turns are its journal episodes
        return state.execute("SELECT 1 FROM journal WHERE id>? AND +at>? AND source='lucy-claude' AND kind='request' AND "
                             "substr(episode, 1, ?)=? LIMIT 1", (top-_n("event_scan"), at, len(prefix), prefix)).fetchone() is not None
    except sqlite3.Error:
        return False


def _plan(state, voice):
    """Luke's plan focus: the newest handoff he made (the handoffs table, newest `plans.max_held` rows by key) whose step
    is still open (handed or running, store meta plan:<name>), or with no step, not yet delivered or answered. None for
    Lucy or when there is none."""
    if voice != "luke":
        return None
    try:
        rows = state.execute("SELECT h.id, h.at, h.state, e.payload FROM handoffs h JOIN events e ON e.id=h.id "
                             "ORDER BY h.id DESC LIMIT ?", (int(lucy_config.get("plans.max_held")),)).fetchall()
        for id, at, held, payload in rows:
            body = json.loads(payload or "{}")
            if not isinstance(body, dict) or not body.get("plan"):
                continue
            step = body.get("step")
            if step is not None:
                states = lucy_store._get_meta(state, f"plan:{body['plan']}") or {}
                open_ = (states.get(str(step)) if isinstance(states, dict) else None) in ("handed", "running")
            else:
                open_ = held in ("pending", "delivering", "delivered", "typed")
            if open_:
                return {"plan": str(body["plan"]), "what": lucy_monologue.clean(body.get("what"), None, False),
                        "step": None if step is None else str(step), "at": float(at or 0)}
            return None
    except (sqlite3.Error, TypeError, ValueError):
        return None
    return None


def _focus(state, mind_db, voice, mark, now, current=None):
    out = []
    if current:   # plan 44 T5: mind.now leads the card, as it leads the header, so the two always agree
        out.append({"kind": "now", "text": words("attention.focus.now", voice, what=current["said"]), "at": current.get("at"),
                    "ref": current.get("ref"), "pending": False})
    act = mark["focus"]
    if act:
        row, _ = _node(mind_db, act["ref"]) if act.get("ref") and mind_db is not None else (None, {})
        if row is None:
            text = words("attention.focus.unknown", voice, item=act["item"])
        elif not _linked(mind_db, act["ref"]):   # nothing said about it: it explains itself from its first-seen record
            text = words("attention.focus.first_seen", voice, item=act["item"], label=row[1],
                         first=_clock(row[2]) if row[2] else None, last=_clock(row[3]) if row[3] else None)
        else:
            text = words("attention.focus.owner", voice, item=act["item"],
                         line=lucy_mind.Mind(db=mind_db)._line(act["ref"], row[1]))
        out.append({"kind": "owner", "text": text, "at": act["at"], "ref": act.get("ref"),
                    "pending": state is not None and not _turn_since(state, voice, act["at"])})
    task = lucy_monologue.open_focus(state, voice, now) if state is not None else None
    if task:
        last = task[1][-1]
        name, step = lucy_monologue.clean(task[0], None, False), lucy_monologue.clean(last["text"].split("\n")[0], None, False)
        out.append({"kind": "task", "text": words("attention.focus.task", voice, task=name, last=None if step in name else step),
                    "at": last["at"], "ref": None, "pending": False})
    plan = _plan(state, voice) if state is not None else None
    if plan:
        out.append({"kind": "plan", "text": words("attention.focus.plan", voice, **plan), "at": plan["at"], "ref": None,
                    "pending": False})
    seen = set()   # the same sentence twice (the task's name as its step, mind.now as the task) says it once
    out = [f for f in out if not (f["text"].casefold() in seen or seen.add(f["text"].casefold()))]
    if not out:
        out.append({"kind": "empty", "text": words("attention.focus.empty", voice), "at": None, "ref": None, "pending": False})
    return out[:max(1, _n("focus_max"))]


def _evidence(mind_db, id):
    """(supports, contradicts) among an idea's strongest `mind.branch_limit` open edges."""
    try:
        got = dict(mind_db.execute("SELECT kind, COUNT(*) FROM (SELECT kind FROM edges WHERE src=? AND valid_to IS NULL "
                                   "LIMIT ?) WHERE kind IN ('supports', 'contradicts') GROUP BY kind",
                                   (id, int(lucy_config.get("mind.branch_limit")))).fetchall())
    except sqlite3.Error:
        got = {}
    return got.get("supports", 0), got.get("contradicts", 0)


def attention(voice, include_internals=False, *, state=None, mind_db=None, now=None) -> Attention:
    """The voice's attention (see the module doc). Reads only; an empty or missing mind gives an empty Attention whose
    focus says what the voice is doing ("Lucy isn't working on anything; she's watching.")."""
    lucy_monologue._voice(voice)
    now = time.time() if now is None else now
    own_state, own_mind = state is None, mind_db is None
    state, mind_db, absent = _open(state, mind_db)
    try:
        recent = _recent(state, (SET_ASIDE, lucy_monologue.stream_topic(voice)))
        mark = EMPTY if absent else marks(state, voice)   # no store yet: the empty mind; an unreadable one: unavailable
        if mark is None:   # the owner's marks can't be read: fail closed, never a view that ignores them
            return Attention(focus=[{"kind": "unavailable", "text": words("attention.focus.unavailable", voice), "at": None,
                                     "ref": None, "pending": False}], in_mind=[], total=0, brought_back=[], ideas=[],
                             concepts=[], set_aside=[], header=words("attention.header", voice, count="0"))
        mind = lucy_mind.Mind(db=mind_db, clock=lambda: now) if mind_db is not None else None
        try:
            items = honour(mind, voice, mind.working_set(voice, now=now), mark) if mind else []
            acts = {i["id"]: mind_db.execute("SELECT a, t FROM activation WHERE voice=? AND node=?", (voice, i["id"])).fetchone()
                    for i in items} if mind else {}
        except sqlite3.Error:
            items, acts = [], {}
        pages = stacks()
        listed, ideas, concepts, back = [], [], [], []
        for i in items:
            row, meta = _node(mind_db, i["id"])
            kind = kind_of(row[0] if row else i["kind"], meta)
            if (not include_internals and internal(i["id"], i["label"])) or (kind == "page" and not pages):
                continue
            a, t = acts.get(i["id"]) or (None, None)
            label = episode_text(i["id"], i["label"]) if kind == "episode" else i["label"]
            entry = {"id": i["id"], "kind": kind, "glyph": glyph(kind), "trend": trend(a, t, now), "label": label,
                     "text": label if kind == "episode" else plain_text(i["line"] or i["label"], i["label"]), "kept": bool(i.get("kept")), "routine": routine(i["id"], kind, meta, voice)}
            if kind == "hypothesis":
                s, c = _evidence(mind_db, i["id"])
                ideas.append({"id": i["id"], "glyph": entry["glyph"], "trend": entry["trend"],
                              "text": str(meta.get("text") or i["label"]), "supports": s, "contradicts": c})
            elif kind == "concept":
                concepts.append({"id": i["id"], "glyph": entry["glyph"], "text": i["label"]})
            else:
                listed.append(entry)
                if kind in ("memory", "page") and entry["trend"] == str((setting("trends") or {}).get("up") or "\0"):
                    back.append({"id": i["id"], "kind": kind, "glyph": entry["glyph"], "text": entry["text"], "at": t})
            for p in i.get("pointers") or ():
                if p.startswith("concept:") and p not in {c["id"] for c in concepts} and len(concepts) < _n("concepts"):
                    prow, _ = _node(mind_db, p)
                    if prow:
                        concepts.append({"id": p, "glyph": glyph("concept"), "text": prow[1]})
        seen = set()   # two records with the same words (one task's error twice) are one line
        listed = [e for e in listed if not (e["text"].casefold() in seen or seen.add(e["text"].casefold()))]
        plain = [e for e in listed if not e["routine"] or e["kept"]]
        quiet = [e for e in listed if e["routine"] and not e["kept"]][:_n("routine_most")]
        in_mind = sorted(plain, key=lambda e: not e["kept"])+quiet
        if mind_db is not None and len(back) < _n("brought_back"):
            try:   # what the mind anticipated and a turn then used (plan 35 T4)
                for ref, at, label in mind_db.execute(
                        "SELECT a.ref, a.at, n.label FROM anticipated a LEFT JOIN nodes n ON n.id=a.ref WHERE a.voice=? AND "
                        "a.used=1 ORDER BY a.at DESC LIMIT ?", (voice, _n("brought_back"))).fetchall():
                    if ref not in {b["id"] for b in back} and (include_internals or not internal(ref, label)):
                        row, meta = _node(mind_db, ref)
                        kind = kind_of(row[0] if row else None, meta)
                        back.append({"id": ref, "kind": kind, "glyph": glyph(kind), "text": label or ref, "at": at})
            except sqlite3.Error:
                pass
        if mind is not None:   # plan 42 x 44: the one boundary (Mind.cloud_node) on what working_set did not already pass
            concepts = [c for c in concepts if mind.cloud_node(c["id"])]
            back = [b for b in back if mind.cloud_node(b["id"])]
        aside = []
        for act in mark["let_go"]:
            aside.append({"text": act["item"], "at": act["at"], "by": OWNER})
        for _, at, topic, _, p in reversed(recent):
            if topic == SET_ASIDE and p.get("voice") == voice:
                aside += [{"text": str(l), "at": at, "by": "mind"} for l in p.get("left") or ()
                          if include_internals or not internal(None, l)]
        seen, set_aside = set(), []
        for a in aside:
            if a["text"].casefold() not in seen:
                seen.add(a["text"].casefold())
                set_aside.append(a)
        current = mind.now_of(voice) if mind else None   # plan 44 T4d: mind.now first in the voice's line (and T5: the card's)
        if current:   # a record said in words (display only: mind.now stays as stored)
            current = {**current, "said": now_words(current)}
        focus = _focus(state, mind_db, voice, mark, now, current)
        said = [at for _, at, topic, _, _ in recent if topic == lucy_monologue.stream_topic(voice)]
        working = mark["focus"]["item"] if mark["focus"] else next((f["text"] for f in focus if f["kind"] == "task"), None)
        header = words("attention.header", voice, now=current["said"] if current else None, working=working, count=str(len(listed)),
                       ago=_ago(now-said[-1]) if said else None)
        return Attention(focus=focus, in_mind=in_mind[:_n("in_mind")], total=len(listed),
                         brought_back=back[:_n("brought_back")], ideas=ideas[:_n("ideas")], concepts=concepts[:_n("concepts")],
                         set_aside=set_aside[:_n("set_aside")], header=header)
    finally:
        if own_state and state is not None:
            state.close()
        if own_mind and mind_db is not None:
            mind_db.close()


# -- steering (the owner's act) -----------------------------------------------------------------------------------------

def _resolve(mind_db, item):
    """The mind node an item names (its id, else the newest node with that label), or None. Run once, when steering."""
    if mind_db is None or not item:
        return None
    try:
        row = mind_db.execute("SELECT id FROM nodes WHERE id=?", (item,)).fetchone() or \
            mind_db.execute("SELECT id FROM nodes WHERE lower(label)=lower(?) ORDER BY last_seen DESC LIMIT 1", (item,)).fetchone()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def steer(voice, verb, item, by=OWNER, *, db=None, mind_db=None) -> dict:
    """The owner steers a voice's attention: verb focus (item "" clears it), keep or let_go; or gives a verdict (plan 44
    T4, VERDICTS): confirm or wrong on an idea (item: its id; the owner's statement through the hypothesis path,
    _judge) or ignore a kind of thing for this voice (item: a mind.attenuate pattern such as `process:*`, written
    through lucy_settings). Writes one "You" line into the voice's stream and one `mind.steer` bus act; deletes nothing;
    refused (Refused) unless by is the owner and the caller is not a voice's pane. The voice gets it in its next turn's
    context. {voice, verb, item, ref, text, journal, event}."""
    if by != OWNER or lucy_monologue.in_voice_pane():
        raise Refused("steering attention is the owner's act")
    lucy_monologue._voice(voice)
    if verb not in VERBS+VERDICTS:
        raise ValueError(f"unknown steering verb {verb!r} (one of {', '.join(VERBS+VERDICTS)})")
    item = lucy_monologue.clean(item, lucy_config.number("mind.task_chars", lucy_monologue.TASK_CHARS), lines=False)
    if not item and verb != "focus":
        raise ValueError("nothing named to keep or let go" if verb in VERBS else f"nothing named to {verb}")
    if verb in VERDICTS:
        return _verdict(voice, verb, item, db, mind_db)
    own_mind = mind_db is None
    mind_db = lucy_mind.read_only() if own_mind else mind_db
    try:
        ref = _resolve(mind_db, item)
    finally:
        if own_mind and mind_db is not None:
            mind_db.close()
    text = words(f"attention.steer.{verb}" if item else "attention.steer.clear", voice, item=item)
    return _act(voice, verb, item, ref, text, db, mark=True)


def _act(voice, verb, item, ref, text, db, mark):
    """The owner's act recorded: the "You" line in the voice's stream, the `mind.steer` bus act and (mark) the standing
    marks, in one transaction of the store."""
    pane = lucy_monologue.PANE_OF[voice]
    refs = {"voice": voice, "pane": pane, "monologue": lucy_monologue.STREAM, "from": OWNER, "steer": verb, "item": item,
            **({"ref": ref} if ref else {})}
    own = db is None
    d = lucy_store.open_db() if own else db
    commit = own or not d.in_transaction
    try:
        entry = lucy_journal.record_now(d, "user", "finding", text, key=pane, refs=refs)
        event = lucy_store.publish(d, TOPIC, OWNER, {"voice": voice, "verb": verb, "item": item, "ref": ref, "by": OWNER,
                                                     "text": text, "journal": entry}, commit=False)
        if mark:
            current = marks(d, voice)
            if current is None:   # unreadable or broken marks: the owner's act starts them afresh (the bus keeps the record)
                current = EMPTY
            d.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (_marks_key(voice), json.dumps(lucy_store.mask(
                _marked(current, {"verb": verb, "item": item, "ref": ref, "at": time.time()})))))
        if commit:
            d.commit()
    except BaseException:
        if commit:
            d.rollback()
        raise
    finally:
        if own:
            d.close()
    return {"voice": voice, "verb": verb, "item": item, "ref": ref, "text": text, "journal": entry, "event": event}


# -- the owner's verdicts (plan 44 T4, B52) ------------------------------------------------------------------------------

def kind_pattern(id):
    """The kind of thing a mind node is, as a `mind.attenuate.<voice>` pattern: its id's prefix (`process:*`,
    `entity:cpu:*`); None when the id names no kind (never a bare attention kind such as every fact)."""
    head, sep, _ = str(id or "").rpartition(":")
    return f"{head}:*" if sep and head else None


def _judge(mind_db, idea, verb, now):
    """confirm / wrong on an idea: the owner's statement on each of its open hypotheses through the existing hypothesis
    path (Mind.edge with a fact from the owner, grammar.ACTORS: the same statement confirms it, the negated one makes it
    contradicted, closed with valid_to and kept), and the idea's own status. Returns the idea's label."""
    row = mind_db.execute("SELECT kind, label FROM nodes WHERE id=?", (idea,)).fetchone()
    if row is None or row[0] != "idea":
        raise ValueError("confirm and wrong are for an idea")
    mind = lucy_mind.Mind(db=mind_db, clock=lambda: now)
    with mind_db:
        for src, dst, kind, rel in mind_db.execute("SELECT src, dst, kind, rel FROM edges WHERE src=? AND status='hypothesis' "
                                                   "AND valid_to IS NULL", (idea,)).fetchall():
            mind.edge(src, dst, kind, OWNER, now, created_by=OWNER, status="fact", rel=rel,
                      **({"not_": True} if verb == "wrong" else {}))
        mind.node(idea, "idea", row[1], now=now, status="confirmed" if verb == "confirm" else "contradicted", by=OWNER)
    return row[1]


def _ignore(voice, pattern):
    """ignore this kind: the pattern joins `mind.attenuate.<voice>` (the owner's settings, versioned; nothing deleted)."""
    import lucytop.lucy.settings as lucy_settings
    now = [str(p) for p in lucy_config.get(f"mind.attenuate.{voice}") or ()]
    if pattern not in now:
        lucy_settings.set_value(f"lucytop.yaml:mind.attenuate.{voice}", now+[pattern])


def _verdict(voice, verb, item, db, mind_db):
    if verb == "ignore" and (":" not in item or item.startswith(":")):
        raise ValueError("ignore needs a specific kind of thing (like process:*), not a whole category")
    if verb == "ignore":
        _ignore(voice, item)
        said, ref = item, None
    else:
        own = mind_db is None
        if own:
            if not lucy_mind.path().exists():
                raise ValueError("there is no state of mind yet")
            mind_db = lucy_mind.connect()
        try:
            said, ref = _judge(mind_db, item, verb, time.time()), item
        finally:
            if own:
                mind_db.close()
    return _act(voice, verb, item, ref, words(f"attention.steer.{verb}", voice, item=said), db, mark=False)
