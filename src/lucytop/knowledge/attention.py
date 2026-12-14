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
  mind.working_set), at most `event_scan` newest bus events, LIMITs per query.
- **steer(voice, verb, item, by="owner")**: focus, keep and let_go are the owner's acts, never a voice's (refused when by
  is not the owner or the caller runs in a voice's pane). Each writes one "You" line into the voice's stream (journal
  source user, refs from owner) and one bus act `mind.steer` (source owner), and deletes nothing. They are
  attention-level marks (marks()): the next assembly honours them (honour(): a let-go item is left out, a kept one comes
  first; keep is not a memory pin), and a focus reaches the voice in its next turn's context, never mid-turn (the hook
  reads marks when a turn starts)."""
import fnmatch
import importlib.util
import json
import math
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
TOPIC = "mind.steer"            # the owner's steering act on the bus
SET_ASIDE = "mind.working_set"  # the mind loop's working-set changes (their `left` labels are what was set aside)
Refused = lucy_monologue.Refused


@dataclass
class Attention:
    """A voice's attention, each list bounded by `mind.attention.*`:
    focus [{kind: owner|task|empty, text, at, ref, pending}] (at most focus_max; pending: the owner's focus waits for
    the voice's next turn); in_mind [{id, kind, glyph, trend, text, label, kept, routine}] (at most in_mind, of total);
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


def marks(state, voice, recent=None):
    """The owner's standing marks for voice from its newest steering acts (the newest act per item wins):
    {focus: act | None, keep: [act], let_go: [act]}, each act {verb, item, ref, at}, newest first."""
    focus, keep, let_go = None, {}, {}
    for _, at, topic, source, p in (recent if recent is not None else _recent(state, (TOPIC,))):
        if topic != TOPIC or source != OWNER or p.get("by") != OWNER or p.get("voice") != voice:
            continue
        act = {"verb": p.get("verb"), "item": str(p.get("item") or ""), "ref": p.get("ref"), "at": at}
        if act["verb"] == "focus":
            focus = act if act["item"] else None
        elif act["verb"] in ("keep", "let_go") and act["item"]:
            (keep if act["verb"] == "keep" else let_go)[_key(act)] = act
            (let_go if act["verb"] == "keep" else keep).pop(_key(act), None)
    newest = lambda d: sorted(d.values(), key=lambda a: -a["at"])
    return {"focus": focus, "keep": newest(keep), "let_go": newest(let_go)}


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
    if state is None:
        try:
            state = lucy_store.open_db(create=False)
            state.execute(f"PRAGMA busy_timeout={lucy_config.number('mind.hook_busy_ms', 500)}")
        except (OSError, sqlite3.Error):
            state = None
    return state, (lucy_mind.read_only() if mind_db is None else mind_db)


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


def _replied_since(state, voice, at):
    """Whether the voice's pane replied (a turn ended) after at, among the newest `event_scan` journal entries."""
    try:
        top = state.execute("SELECT COALESCE(MAX(id), 0) FROM journal").fetchone()[0]
        return state.execute("SELECT 1 FROM journal WHERE id>? AND at>? AND source='lucy-claude' AND kind='reply' AND key=? LIMIT 1",
                             (top-_n("event_scan"), at, lucy_monologue.PANE_OF[voice])).fetchone() is not None
    except sqlite3.Error:
        return False


def _focus(state, mind_db, voice, mark, now):
    out = []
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
                    "pending": state is not None and not _replied_since(state, voice, act["at"])})
    task = lucy_monologue.open_focus(state, voice, now) if state is not None else None
    if task:
        last = task[1][-1]
        out.append({"kind": "task", "text": words("attention.focus.task", voice, task=lucy_monologue.clean(task[0], None, False),
                                                  last=lucy_monologue.clean(last["text"].split("\n")[0], None, False)),
                    "at": last["at"], "ref": None, "pending": False})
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
    state, mind_db = _open(state, mind_db)
    try:
        recent = _recent(state, (TOPIC, SET_ASIDE, lucy_monologue.stream_topic(voice)))
        mark = marks(state, voice, recent)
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
            entry = {"id": i["id"], "kind": kind, "glyph": glyph(kind), "trend": trend(a, t, now), "label": i["label"],
                     "text": i["line"] or i["label"], "kept": bool(i.get("kept")), "routine": routine(i["id"], kind, meta, voice)}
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
        focus = _focus(state, mind_db, voice, mark, now)
        said = [at for _, at, topic, _, _ in recent if topic == lucy_monologue.stream_topic(voice)]
        working = mark["focus"]["item"] if mark["focus"] else next((f["text"] for f in focus if f["kind"] == "task"), None)
        header = words("attention.header", voice, working=working, count=str(len(listed)),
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
    """The owner steers a voice's attention: verb focus (item "" clears it), keep or let_go. Writes one "You" line into
    the voice's stream and one `mind.steer` bus act; deletes nothing; refused (Refused) unless by is the owner and the
    caller is not a voice's pane. The voice gets it in its next turn's context. {voice, verb, item, ref, text,
    journal, event}."""
    if by != OWNER or lucy_monologue.in_voice_pane():
        raise Refused("steering attention is the owner's act")
    lucy_monologue._voice(voice)
    if verb not in VERBS:
        raise ValueError(f"unknown steering verb {verb!r} (one of {', '.join(VERBS)})")
    item = lucy_monologue.clean(item, lucy_config.number("mind.task_chars", lucy_monologue.TASK_CHARS), lines=False)
    if not item and verb != "focus":
        raise ValueError("nothing named to keep or let go")
    own_mind = mind_db is None
    mind_db = lucy_mind.read_only() if own_mind else mind_db
    try:
        ref = _resolve(mind_db, item)
    finally:
        if own_mind and mind_db is not None:
            mind_db.close()
    text = words(f"attention.steer.{verb}" if item else "attention.steer.clear", voice, item=item) or f"{verb} {item}".strip()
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
