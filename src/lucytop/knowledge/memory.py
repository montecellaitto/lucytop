"""Fluid memories (design 26 §4.5, §6a.2-6a.5; plan 29 Task 8): short masked text documents in state.sqlite3
`memories`, with strength, provenance (`sources`) and history, linked to each other by `memory_links`. A memory is never a
pointer to a file or the current truth about the machine (the collector and the baseline are).

- **The owner's own words write directly:** `remember`, `pin`, `forget` (archives) and `link` are records, journaled kind
  `finding`; the librarian embeds new memories on its next pass (`index`). The owner's forget at an owner door erases
  (knowledge/erase.py, ruling (a)); `forget` here is the soft archive the voices keep.
- **Experience items are candidates** (`candidate`, called by the librarian for each soft item it embeds; hard items never):
  novel when fewer than `memory.novel_min_neighbours` soft items are at least `memory.novel_similarity` alike and it is
  below `memory.novel` to every cluster centroid. A novel item is published as `memory.novel` and joins the queued
  `memory_propose` run; whatever the model writes is only **proposed** (a `memory` action), and becomes a memory when the
  owner approves it at an owner door (`actions.decide` → `carry`). Not novel: it reinforces the nearest memory.
- **Automatic memories** (owner: "make small memories or highly unique memories automatic"; `memory.auto.*`, never in
  selfmod's scope): before the Decision path, `auto_verdict` admits a novel item that is **small** (at most
  `memory.auto.max_chars` masked characters: kept as it is, no model call, no embedding needed) or **highly unique** (its
  best cosine in the fast space to any memory and any other soft item at most `memory.auto.max_similar`: a short one is
  kept as it is, a long one goes to memory_propose flagged `auto` and `accept` keeps what the model writes with no
  Decision). Fail closed: no librarian or embedder (no engine) is never unique. Off (`enabled`), F12, a non-zero
  `per_day` reached (0, the default, is unlimited) or a text the guard's rules refuse: the Decision path. `auto_write`:
  soft, source `auto` plus provenance, never pinned, normal decay (archived when faded, never deleted), its statements
  only hypotheses (never may_act), masked, journaled and narrated (config/data/narratives.yaml `memory.auto`).
- **Asks** ("remember this?", `memory_asks`): an owner preference (`memory.ask_patterns`), a correction of the nearest
  memory (`memory.correct_patterns`) or a novel action without a verified effect (a change on something it mentions
  within `memory.effect_window`) is asked instead of recorded, at most `memory.asks_per_day`; answered through
  `remember(..., ask=id)` or `dismiss_ask(id)`.
- **Clusters:** online leader clustering (`memory.join`) of active memories' vectors, one state meta row per cluster
  (`memory.cluster.<id>`: centroid and members); dreaming recomputes them (`recluster`) and coalesces close members.
- **Two numbers** (doc 51 mechanism 4). **Accessibility** (`accessibility`, stored in the `strength` column at the last
  use, with its half-life in `half_life`): rises with use that helped, spread over time (`use`: gain x spacing x (1-a),
  massed use adds almost nothing, and each spaced use lengthens the half-life), and decays when read,
  `a·exp(-Δt·ln2/half_life)`; pinned and hard none. **Confidence** (`confidence` column): from who wrote it
  (`memory.confidence_prior`), raised or lowered only by evidence (`succeed`, a verified outcome) or the owner's word
  (`remember`, `pin` by the owner), never by repetition or use; a derived memory takes the lowest confidence of its
  sources (coalesce, fragment). Neither number decides an action: only facts and the owner act (grammar.may_act).
  The old read paths map onto them: `strength` is accessibility, `promote` reads maturity off confidence
  (`memory.confidence_established`/`repeated`).
- **Validity in time** (mechanism 5): a superseded memory is closed (`valid_to`), never overwritten; the owner's own
  words carry the date they were said and their subject (hints `said`, `about`).
- **Lineage** (mechanism 8): coalesce, fragment, automatic and approved memories record what they were made from
  (knowledge/lineage.py), so the owner's forget erases everything made only from what it erases.

A link is a statement (design 32, knowledge/grammar.py): `memory_links.roles` holds its compact form
`src kind dst {role: value, ...}` (masked); roles that are not in the compact form are kept after it as text."""
import json
import math
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager, nullcontext

import lucytop.core.config as lucy_config
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

class Unavailable(ImportError):
    """numpy is missing: memory clustering, novelty and fragmenting are off (the one-line reason is the message).
    Writing, listing, pinning and forgetting memories never need it."""


def _numpy():
    """numpy, imported when first needed (never at module import, so Lazy, the MCP tools and the memory records work
    without it); Unavailable with a one-line reason when it is not installed."""
    try:
        import numpy
    except ImportError:
        raise Unavailable("memories off: numpy is not installed (pip install numpy, or run ./install.sh)") from None
    return numpy


FORMS = ("episode", "relation", "hypothesis", "snapshot", "index")
LINKS = ("part_of", "about", "supports", "contradicts", "derived_from", "follows")
LINK_TYPES = {"derived_from": "refines", "follows": "about"}   # said as a link of ideas (60 §3.1); its statement keeps the word
STATUS = ("active", "archived", "superseded")
MATURITY = ("unverified", "repeated", "established")
ASK_STATES = ("open", "answered", "dismissed", "expired")
KIND = "memory"                 # a memory's kind in the vector engine, where its id is PREFIX + id
PREFIX = "memory:"
CLUSTER = "memory.cluster."     # state meta, one row per cluster: {"c": centroid, "m": member ids}
MERGE = "memory.merge"          # state meta: cluster ids noted as merge candidates (dreaming looks at them first)
DIRTY = "memory.clusters_dirty"  # state meta: set when members left their clusters; dreaming recomputes the centroids
MAX_SOURCES = 50                # newest sources kept per memory
MAX_STATEMENTS = 20             # statements one memory carries
LINK_DISCOUNT = 0.5
FIELD_CHARS = 200
PAGE = 500                      # memories read per page by archive_decayed               # longest id, kind or ref of an item in a memory.novel event             # a linked memory's score in expand(): its hit's score times the link weight times this


def _cfg(key):
    return lucy_config.get("memory."+key)


SPACE = "fast"   # the embedding space memories live in, for good (design 38 §3.3); cosines are never compared across spaces
_MISSING = object()


def _default(dotted):
    node = lucy_config.base(lucy_config.MAIN)
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return _MISSING
        node = node[part]
    return node


def threshold(name, section="memory", space=SPACE) -> float:
    """A cosine threshold of one embedding space (design 38 §3.3, plan 35 K-c): `<section>.thresholds.<space>.<name>`.
    The old flat key `<section>.<name>` is the fallback, so a personal override made before the move keeps working: it is
    used when it differs from its repo default while the per-space value does not (the owner's per-space value wins).
    KeyError when neither exists."""
    spaced, flat = f"{section}.thresholds.{space}.{name}", f"{section}.{name}"
    value, old = lucy_config.get(spaced, None), lucy_config.get(flat, None)
    if value is None and old is None:
        raise KeyError(f"{lucy_config.MAIN}: {spaced}")
    if value is None or (old is not None and value == _default(spaced) and old != _default(flat)):
        return float(old)
    return float(value)


def _clean(text):
    return lucy_store.mask_text(str(text))[0]


@contextmanager
def _db(db):
    if db is not None:
        yield db
        return
    with lucy_store.connect() as own:
        yield own


def _loads(text, default):
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default


def _row(r):
    if r is None:
        return None
    out = dict(r)
    out["sources"], out["history"], out["hints"] = _loads(r["sources"], []), _loads(r["history"], []), _loads(r["hints"], {})
    out["maturity"] = out.get("maturity") or maturity_of(confidence(out))
    return out


def get(db, id):
    return _row(db.execute("SELECT * FROM memories WHERE id=?", (id,)).fetchone())


def listing(db, status="active", limit=1000):
    return [_row(r) for r in db.execute("SELECT * FROM memories WHERE status=? ORDER BY created, rowid LIMIT ?",
                                         (status, int(limit)))]


def accessibility(row, now=None, half_life_days=None):
    """How easily the memory comes to mind now (doc 51 mechanism 4): its accessibility at its last use (the `strength`
    column), decayed by its half-life (days; its own, else memory.access_half_life_days, or half_life_days: a trial
    replay's value); pinned and hard memories keep theirs. Never truth: see confidence()."""
    s = float(row["strength"] or 0)
    if row["pinned"] or row["hard"]:
        return s
    now = time.time() if now is None else now
    age = max(0.0, now-float(row["last_used"] or row["created"] or now))
    days = row["half_life"] or (_cfg("access_half_life_days") if half_life_days is None else half_life_days)
    return s*math.exp(-age*math.log(2)/(max(float(days), 1e-6)*86400))


strength = accessibility   # the old read paths (recall's ordering, Lazy's memories field, Control's rows): accessibility


def _prior_key(sources):
    """Who wrote a memory, from its sources: owner, voice, auto, task or other (memory.confidence_prior)."""
    first = [str(s) for s in sources or ()]
    if AUTO in first:
        return "auto"
    if any(s in OWNER for s in first):
        return "owner"
    if any(s in VOICES or s == "lucy-claude" for s in first):
        return "voice"
    if any(s.startswith("task") for s in first):
        return "task"
    return "other"


def prior(sources) -> float:
    """A new memory's confidence by who wrote it (memory.confidence_prior)."""
    table = _cfg("confidence_prior") or {}
    return min(1.0, max(0.0, float(table.get(_prior_key(sources), table.get("other", 0.4)))))


def confidence(row) -> float:
    """How sure the mind is of the memory (doc 51 mechanism 4), in [0, 1]: its stored confidence, else (a row from
    before doc 51) the prior of its sources, or 1 for a hard one. It rises only with evidence or the owner's word; it
    never lets a remembered item act (grammar.may_act reads statements, never this)."""
    keys = row.keys() if hasattr(row, "keys") else row
    if "confidence" in keys and row["confidence"] is not None:
        return float(row["confidence"])
    if row["hard"]:
        return 1.0
    sources = row["sources"] if isinstance(row["sources"], list) else _loads(row["sources"], [])
    return prior(sources)


VOICES = ("lucy", "luke")      # a voice's own records journal as lucy-claude (the pane's source)


def _journal_source(source):
    source = str(source)
    if source in VOICES:
        return "lucy-claude"
    return source if source in lucy_journal.SOURCES else "task" if source.startswith("task") else "user"


def _sender(source, door=None):
    """Who a change comes from, in a message's words: the owner at a door, a voice's session, a task, the librarian."""
    source = str(source)
    if source in OWNER:
        return lucy_message.door(door or "cli")
    if source in VOICES or source == "lucy-claude":
        return "session:"+("lucy" if source == "lucy-claude" else source)
    if source.startswith("task"):
        return "tasks:"+(source.partition(":")[2] or "task")
    return "librarian:memory"


def _change(db, id, kind="idea.revise", src="librarian:memory", **body):
    """One change to a memory, in the caller's transaction; one still only in the old table is brought over first."""
    import lucytop.knowledge.mind.api as lucy_ideas
    import lucytop.knowledge.mind.carry as lucy_carry
    lucy_carry.one(db, id)
    lucy_ideas.say(db, kind, {"id": id, **body}, src, commit=False)


def _publish(db, text, src, say_as, body):
    """idea.form, after the message with its exact words when the claim is short for them; its parts after it."""
    import lucytop.knowledge.mind.api as lucy_ideas
    given = {"local_only": True} if body["local_only"] else {}
    if body.get("said"):
        owner = lucy_message.owns(say_as)
        given["cause"] = lucy_store.publish(db, "say" if owner else "utterance", say_as.partition(":")[0], {"text": text}, commit=False, src=say_as, **given)
    lucy_ideas.say(db, "idea.form", body, src, commit=False, **given)
    _parts(db, text, body, src, given)


def idea_of(id, text, form, *, src, sources=(), hints=None, history=(), about=None, **more):
    """A memory as the body of idea.form: the text is the claim when it is one, else a short form of it (said)."""
    import lucytop.knowledge.mind.policy as lucy_policy
    hints = hints or {}
    claim = text if lucy_policy.single(text) and text == " ".join(text.split()) else \
        lucy_policy.short(text.strip().partition("\n")[0] if form == "snapshot" else text)
    meta = {k: v for k, v in {"hints": hints, "history": list(history), **more.pop("meta", {})}.items() if v}
    wants = src.startswith("owner") and _matches(text, "ask_patterns")
    return {"id": id, "claim": claim, **({"said": True} if claim != text else {}), "kind": lucy_policy.kind_of(text, form, wants),
            "author": src, "about": lucy_policy.anchor(text, about or hints.get("about"), sources, src),
            "source": [lucy_policy.origin(s) for s in sources] or [{"kind": "who", "locator": src}], "memory": form,
            "local_only": bool(hints.get("local_only")), "meta": meta, **more}


def _parts(db, text, body, src, given):
    """The single claims of a text that makes several, each an idea of its own, part of it; one that can't be read by itself
    stays in the whole's words only."""
    import lucytop.knowledge.mind.api as lucy_ideas
    import lucytop.knowledge.mind.policy as lucy_policy
    found = [c for c in lucy_policy.claims(text) if not c[0].islower() and not lucy_policy.unreadable(c)] if body["kind"] == "composite" and body["memory"] != "index" else []
    if not found:
        return
    ids = []
    for claim in found[:lucy_config.number("memory.max_statements", MAX_STATEMENTS)]:
        ids.append(lucy_ideas.new_id())
        lucy_ideas.say(db, "idea.form", {"id": ids[-1], "claim": claim, "kind": lucy_policy.kind_of(claim), "author": body["author"],
                                         "about": body["about"], "source": [*body["source"][:49], {"kind": "idea", "locator": body["id"]}],
                                         "confidence": body["confidence"], "at": body["at"], "made_from": [PREFIX+body["id"]],
                                         "local_only": body["local_only"], "state": body.get("state")}, src, commit=False, **given)
    lucy_ideas.say(db, "idea.compose", {"id": body["id"], "parts": ids, "at": body["at"]}, src, commit=False, **given)


def _insert(db, text, form, *, pinned=False, explicit=False, sources=(), now, uses=0, successes=0, failures=0,
            strength=None, history=(), hints=None, confidence=None, half_life=None, made_from=(), door=None, by=None, state=None):
    """One active memory inside the caller's transaction (text and sources masked): accessibility (the strength column)
    memory.access_initial unless given, its half-life memory.access_half_life_days (explicit_half_life_days for an
    explicit one) unless given, confidence the prior of its sources unless given. made_from: the refs it was derived from
    (lineage). door: the owner's, when the owner says it; by: who forms it, when its sources don't say. ValueError past
    memory.max_rows. It is an idea (knowledge/mind/api.py): readable once the transaction has committed."""
    import lucytop.knowledge.lineage as lucy_lineage
    import lucytop.knowledge.mind.api as lucy_ideas
    if db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] >= int(_cfg("max_rows")):
        raise ValueError(f"memory.max_rows ({_cfg('max_rows')}) reached: no new memories")
    sources = _sources([], sources)
    src = by or _sender(next((s for s in sources if s != AUTO), "") if AUTO not in sources else AUTO, door)
    body = idea_of(lucy_ideas.new_id(), text, form, src=src, sources=sources, hints=lucy_store.mask(hints or {}), history=lucy_store.mask(list(history)),
                   confidence=min(1.0, max(0.0, prior(sources) if confidence is None else float(confidence))), at=now, last_use=now,
                   access=float(_cfg("access_initial")) if strength is None else float(strength), uses=int(uses), pinned=bool(pinned),
                   half_life=float(half_life or _cfg("explicit_half_life_days" if explicit else "access_half_life_days")),
                   made_from=lucy_lineage.refs(PREFIX+"new", made_from), **({"state": state} if state else {}),
                   meta={"explicit": bool(explicit), "successes": int(successes), "failures": int(failures)})
    _publish(db, text, src, src if src.partition(":")[0] in ("owner", "session", "librarian") else "librarian:memory", body)
    return body["id"]


def _sources(old, new):
    out = list(old)
    for s in new:
        s = _clean(s)
        if s and s not in out:
            out.append(s)
    return out[-lucy_config.number("memory.max_sources", MAX_SOURCES):]


def _text(text):
    text = _clean(text).strip()
    if not text:
        raise ValueError("a memory needs text")
    return text


def _form(form):
    if form not in FORMS:
        raise ValueError(f"form must be one of {', '.join(FORMS)}")
    return form


def remember(text, form="episode", pinned=False, source="owner", links=(), *, ask=None, db=None, now=None,
             statements=(), door=None, state=None) -> str:
    """The owner's (or a voice's on the owner's word) memory, written at once: masked, explicit, journaled kind finding.
    links: (dst, kind) pairs or {to, kind} dicts. ask: the memory_asks row this answers. statements: its formal face,
    compact lines kept in hints["statements"] (masked; design 32 §4). state "dormant": kept to be found, never in mind. Returns the new id."""
    text, form = _text(text), _form(form)
    now = time.time() if now is None else now
    hints = {"statements": [_clean(s) for s in statements][:lucy_config.number("memory.max_statements", MAX_STATEMENTS)]} if statements else {}
    if str(source) in OWNER:   # the owner's words carry the date they were said and what they are about (mechanism 5)
        hints.update(said=time.strftime("%Y-%m-%d", time.localtime(now)), **({"about": a} if (a := _about(text, statements)) else {}))
    with _db(db) as d:
        with d:
            id = _insert(d, text, form, pinned=pinned, explicit=True, sources=[source], now=now, hints=hints or None, door=door, state=state)
            for l in links:
                dst, kind = (l.get("to"), l.get("kind")) if isinstance(l, dict) else l
                _link(d, id, dst, kind, 1.0, "", now, new=(id,))
            if ask is not None:
                d.execute("UPDATE memory_asks SET state='answered' WHERE id=? AND state='open'", (ask,))
            lucy_journal.record_now(d, _journal_source(source), "finding", f"remembered {id}: {text}", refs={"memory": id})
    return id


def _about(text, statements=()):
    """What the owner's words are about: the subject of their first formal statement, else of the text read as one."""
    import lucytop.knowledge.grammar as lucy_grammar
    for line in [*statements, text]:
        st = lucy_grammar.parse(_clean(line))
        if st.formal() and st.subj:
            return _clean(st.subj)[:FIELD_CHARS]
    return None


def pin(id, db=None, now=None, source="owner", door=None) -> bool:
    """Pinned memories never decay and are never archived by upkeep or merged away. The accessibility is frozen at its
    decayed value now (design 33 §F.2 pin): pinning never raises it. The owner's pin is the owner's word: its
    confidence rises to the owner's prior (never lowered). source: who pinned it (journal)."""
    now = time.time() if now is None else now
    with _db(db) as d:
        with d:
            r = get(d, id)
            if r is None:
                raise ValueError(f"no memory {id}")
            if r["pinned"]:
                return False
            conf = max(confidence(r), prior([source])) if str(source) in OWNER else confidence(r)
            src = _sender(source, door)   # a voice pins on the owner's word; idea.pin is the owner's own hand
            _change(d, id, "idea.pin" if lucy_message.owns(src) else "idea.revise", src, pinned=True, access=strength(r, now), confidence=conf)
            lucy_journal.record_now(d, _journal_source(source), "finding", f"pinned {id}", refs={"memory": id})
    return True


OWNER = ("owner", "user")   # who `forget` treats as the owner's own word


def forget(id, db=None, source="owner") -> bool:
    """The soft forget: archive (never delete) an active memory; True when it changed. The voices' MCP forget and
    upkeep use it; the owner's forget at an owner door erases instead (knowledge/erase.py, ruling (a)). The owner's explicit forget (an owner door, e.g.
    Lazy's `forget <id>`) wins over a pin: it archives a pinned memory too, journaled as an owner action. Anyone
    else's (a voice's, a task's) forget of a pinned memory is refused (ValueError, nothing written) (design 33 §F.2
    archive)."""
    owner = str(source) in OWNER
    with _db(db) as d:
        with d:
            r = get(d, id)
            if r is None:
                raise ValueError(f"no memory {id}")
            if r["pinned"] and not owner:
                raise ValueError(f"{id} is pinned: only the owner forgets it (forget {id} in Lazy)")
            if r["status"] != "active":
                return False
            _change(d, id, src=_sender(source), state="dormant", meta={"hints": {**r["hints"], "forgotten": _journal_source(source)}})   # recall never shows it
            lucy_journal.record_now(d, _journal_source(source), "action" if r["pinned"] else "finding",
                                    f"{'owner forgot pinned' if r['pinned'] else 'forgot'} {id}", refs={"memory": id})
    return True


def _link(db, src, dst, kind, weight, roles, now, new=(), by="librarian:memory"):
    import lucytop.knowledge.mind.api as lucy_ideas
    import lucytop.knowledge.mind.carry as lucy_carry
    if kind not in LINKS:
        raise ValueError(f"link kind must be one of {', '.join(LINKS)}")
    if src == dst or any(x not in new and db.execute("SELECT 1 FROM memories WHERE id=?", (x,)).fetchone() is None for x in (src, dst)):
        raise ValueError(f"no such memory pair {src} -> {dst}")
    for x in (src, dst):
        if x not in new:
            lucy_carry.one(db, x)
    lucy_ideas.say(db, "idea.link", {"from": src, "type": LINK_TYPES.get(kind, kind), "to": dst, "author": by, "weight": float(weight), "at": now,
                                     "form": link_statement(src, kind, dst, roles)[:400]}, by, commit=False)


def link_statement(src, kind, dst, roles=""):
    """The link as a grammar statement in its compact form, masked: roles ("{in: docker}") join it when they parse."""
    import lucytop.knowledge.grammar as lucy_grammar
    roles = _clean(roles or "").strip()
    st = lucy_grammar.parse(f"{src} {kind} {dst} {roles}".strip())
    return _clean(lucy_grammar.render(st) if st.formal() and st.rel == kind else f"{src} {kind} {dst} {roles}".strip())


def link(src, dst, kind, weight=1.0, roles="", db=None, now=None) -> None:
    """src -kind-> dst between two memories; roles: the statement's roles, e.g. "{in: docker}" (link_statement)."""
    with _db(db) as d:
        with d:
            _link(d, src, dst, kind, weight, roles, time.time() if now is None else now)


def links(db, id, active=True) -> list:
    """The memory's outgoing links ({src, dst, kind, weight, at, roles}); active: only those to an active memory."""
    sql = "SELECT l.src, l.dst, l.kind, l.weight, l.at, l.roles FROM memory_links l LEFT JOIN memories m ON m.id=l.dst WHERE l.src=?"
    sql += " AND m.status='active'" if active else ""
    return [dict(r) for r in db.execute(sql+" ORDER BY l.at, l.rowid", (id,))]


def expand(db, hits) -> list:
    """recall(..., expand=1): after each memory hit, the active memories it links to or from (one hop, never twice),
    with why "link" and a discounted score. Other hits pass through unchanged."""
    out, seen = [], {h.get("id") for h in hits}
    for hit in hits:
        out.append(hit)
        if not str(hit.get("id", "")).startswith(PREFIX):
            continue
        mid = hit["id"][len(PREFIX):]
        for r in db.execute("SELECT m.*, l.weight AS lw FROM memory_links l JOIN memories m ON m.id=CASE WHEN l.src=? "
                            "THEN l.dst ELSE l.src END WHERE (l.src=? OR l.dst=?) AND m.status='active' ORDER BY l.at, l.rowid",
                            (mid, mid, mid)):
            if PREFIX+r["id"] in seen:
                continue
            seen.add(PREFIX+r["id"])
            out.append({"id": PREFIX+r["id"], "kind": KIND, "ref": r["id"], "title": r["form"], "text": r["text"],
                        "score": float(hit.get("score") or 0)*float(r["lw"] or 1)*lucy_config.number("memory.link_discount", LINK_DISCOUNT), "why": "link",
                        "at": r["created"], "hard": bool(r["hard"])})
    return out


# Asks --------------------------------------------------------------------------------------------------------------

def _day(now):
    t = time.localtime(now)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def _ask(db, item, text, now):
    """One "remember this?" row, at most memory.asks_per_day; the same open text is asked once."""
    text = text[:int(_cfg("item_chars"))]
    with db:
        if db.execute("SELECT 1 FROM memory_asks WHERE state='open' AND text=?", (text,)).fetchone():
            return "asked"
        if db.execute("SELECT COUNT(*) FROM memory_asks WHERE at>=?", (_day(now),)).fetchone()[0] >= int(_cfg("asks_per_day")):
            return "skipped"
        db.execute("INSERT INTO memory_asks VALUES(?,?,?,?,'open',?)", ("ask:"+secrets.token_hex(6), now, text,
                   item.get("voice"), now+float(_cfg("ask_ttl_hours"))*3600))
    return "asked"


def asks(db, voice=None, now=None) -> list:
    """Open, unexpired asks, oldest first (voice: that conversation's and those for any voice)."""
    now = time.time() if now is None else now
    sql, args = "SELECT * FROM memory_asks WHERE state='open' AND expires>=?", [now]
    if voice is not None:
        sql, args = sql+" AND (voice IS NULL OR voice=?)", args+[voice]
    return [dict(r) for r in db.execute(sql+" ORDER BY at, rowid", args)]


def dismiss_ask(id, db=None) -> None:
    with _db(db) as d:
        with d:
            if d.execute("UPDATE memory_asks SET state='dismissed' WHERE id=? AND state='open'", (id,)).rowcount != 1:
                raise ValueError(f"no open ask {id}")


def _matches(text, key):
    return any(re.search(r"(?<!\w)"+re.escape(str(p))+r"(?!\w)", text, re.IGNORECASE) for p in _cfg(key) or ())


def _effect(db, item, text):
    """A change on something the item mentions within memory.effect_window after it."""
    at = float(item.get("at") or 0)
    words = {w for w in re.findall(r"[\w.-]{4,}", text.lower())}
    for label, after in db.execute("SELECT label, after FROM changes WHERE at>=? AND at<=? ORDER BY at LIMIT 2000",
                                   (at, at+float(_cfg("effect_window")))):
        seen = f"{label or ''} {after or ''}".lower()
        if any(w in seen for w in words):
            return True
    return False


# Clusters ----------------------------------------------------------------------------------------------------------

def clusters(db) -> dict:
    """{cluster id: {"centroid": unit array, "members": [memory ids]}} from state meta."""
    np = _numpy()
    out = {}
    for key, value in db.execute("SELECT key, value FROM meta WHERE key LIKE ?", (CLUSTER+"%",)):
        c = _loads(value, None)
        if isinstance(c, dict) and c.get("m"):
            out[key[len(CLUSTER):]] = {"centroid": np.asarray(c["c"], dtype=np.float32), "members": list(c["m"])}
    return out


def _unit(vec):
    np = _numpy()
    vec = np.asarray(vec, dtype=np.float64)
    n = float(np.linalg.norm(vec))
    return vec/n if n else vec


def _dot(a, b):
    """a @ b with Accelerate's spurious floating-point flags on unit rows silenced (as engine.search); a non-finite
    result counts as no similarity."""
    np = _numpy()
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        out = np.asarray(a @ b)
    return np.where(np.isfinite(out), out, -np.inf)


def _save(db, cid, centroid, members):
    if members:
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (CLUSTER+cid, json.dumps(
            {"c": [round(float(x), 6) for x in centroid], "m": list(members)})))
    else:
        db.execute("DELETE FROM meta WHERE key=?", (CLUSTER+cid,))


def _join(db, groups, mid, vec):
    """Leader clustering, inside the caller's transaction: the nearest cluster at memory.join or more takes the memory
    (centroid updated incrementally), else it starts one. Returns the cluster id."""
    np = _numpy()
    vec = _unit(vec)
    best, score = None, -2.0
    for cid, c in groups.items():
        s = float(c["centroid"] @ vec)
        if s > score:
            best, score = cid, s
    if best is not None and score >= threshold("join"):
        c = groups[best]
        n = len(c["members"])
        c["centroid"] = _unit(c["centroid"]*n+vec).astype(np.float32)
        c["members"].append(mid)
    else:
        best = secrets.token_hex(4)
        groups[best] = {"centroid": vec.astype(np.float32), "members": [mid]}
    _save(db, best, groups[best]["centroid"], groups[best]["members"])
    return best


def _set_meta(db, key, value):
    if value is None:
        db.execute("DELETE FROM meta WHERE key=?", (key,))
    else:
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(value)))


def _meta(db, key, default=None):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return default if row is None else _loads(row[0], default)


def index(db, engine, embedder, now=None, limit=None, kdb=None, lock=None) -> int:
    """The librarian's pass over memories: embeds active memories missing from the engine (outside any transaction),
    adds them (kind memory) and joins them to clusters; drops memories no longer active from the engine and their
    clusters. limit: at most this many embedded per call (the librarian's batch_awake / batch_idle, design 38 §3.4).
    Returns how many were embedded."""
    np = _numpy()
    with lock or nullcontext():
        have = {i[len(PREFIX):] for i in engine.ids() if i.startswith(PREFIX)}
    active = {r["id"]: r for r in db.execute("SELECT id, text, created, hard FROM memories WHERE status='active'")}
    if kdb is not None:
        from lucytop.knowledge import library
        import hashlib
        hashes = {i: hashlib.sha256(r["text"].encode()).hexdigest() for i, r in active.items()}
        stale = [item for item, model, digest in kdb.execute("SELECT item,model,digest FROM item_vecs WHERE space='fast'")
                 if model != engine.model or hashes.get(item[len(PREFIX):]) != digest]
        if stale:
            with library.write(kdb):
                library.drop_items(kdb, stale)
            have -= {item[len(PREFIX):] for item in stale if item[len(PREFIX):] in active}
            with lock or nullcontext():
                engine.remove(stale)
    gone = sorted(have-set(active))
    new = [active[i] for i in active if i not in have][:limit]
    if gone:
        with lock or nullcontext():
            engine.remove([PREFIX+i for i in gone])
        with db:
            for cid, c in clusters(db).items():
                left = [m for m in c["members"] if m not in gone]
                if len(left) != len(c["members"]):
                    _save(db, cid, c["centroid"], left)
                    _set_meta(db, DIRTY, True)
    if not new:
        return 0

    def version(r):
        return db.execute("SELECT m.text, m.created, i.rev FROM memories m LEFT JOIN graph.ideas i ON i.id=m.id "
                          "WHERE m.id=? AND m.status='active'", (r["id"],)).fetchone()

    versions = [version(r) for r in new]
    vecs = np.asarray(embedder.embed([r["text"] for r in new]), dtype=np.float32)
    # An edit or forget can finish while the model runs. Only publish unchanged live rows.
    with lock or nullcontext():
        if lock:
            from lucytop.plane import pause
            if pause.blocks(db, "task"):
                return 0
        kept = [i for i, r in enumerate(new) if versions[i] and versions[i][0] == r["text"] and version(r) == versions[i]]
        if not kept:
            return 0
        new, vecs = [new[i] for i in kept], vecs[kept]
        engine.add([PREFIX+r["id"] for r in new], vecs, [{"kind": KIND, "at": r["created"], "hard": bool(r["hard"])} for r in new])
        if kdb is not None:
            with library.write(kdb):
                for r in new:
                    key = PREFIX+r["id"]
                    vector = engine.vector(key)
                    if vector is None:
                        continue
                    library.put_item(kdb, key, "fast", engine.model, hashes[r["id"]], vector, r["created"])
                    context = [engine.vector(PREFIX+ctx.removeprefix(PREFIX)) for ctx, in db.execute(
                        "SELECT ctx FROM graph.related WHERE idea=?", (r["id"],))]
                    rows = [v for v in context if v is not None]
                    if rows:
                        library.put_item(kdb, key, "related", engine.model, hashes[r["id"]], np.mean(rows, axis=0), r["created"])
    with db:
        groups = clusters(db)
        for r, vec in zip(new, vecs):
            _join(db, groups, r["id"], vec)
    return len(new)


class Recluster:
    """Leader clustering of every active memory (dreaming's "recompute centroids"), resumable in slices: `run(db, stop)`
    computes in memory with no transaction held, checking stop() between slices of SLICE memories, and returns False
    when stopped (call again to go on). Once computed, the clusters are written in WRITE_BATCH-row transactions (new rows
    first, then the old ones deleted), so no writer waits on more than one short batch. The dirty mark is cleared only when
    the active memories did not change meanwhile."""
    SLICE, WRITE_BATCH = 256, 200

    def __init__(self, db, engine):
        np = _numpy()
        self.engine = engine
        self.ids = [r[0] for r in db.execute("SELECT id FROM memories WHERE status='active' ORDER BY created, rowid")]
        self.pos, self.cents, self.members = 0, np.zeros((0, engine.dim), dtype=np.float32), []
        self.written = None

    def run(self, db, stop=lambda: False) -> bool:
        np = _numpy()
        join = threshold("join")
        while self.pos < len(self.ids):
            if stop():
                return False
            for mid in self.ids[self.pos:self.pos+self.SLICE]:
                vec = self.engine.vector(PREFIX+mid)
                if vec is None:
                    continue
                vec = _unit(vec).astype(np.float32)
                k = len(self.members)
                scores = _dot(self.cents[:k], vec) if k else np.zeros(0)
                best = int(np.argmax(scores)) if k else -1
                if best >= 0 and scores[best] >= join:
                    n = len(self.members[best])
                    self.cents[best] = _unit(self.cents[best]*n+vec)
                    self.members[best].append(mid)
                else:
                    if k == len(self.cents):
                        self.cents = np.vstack([self.cents, np.zeros((max(16, k), self.engine.dim), dtype=np.float32)])
                    self.cents[k] = vec
                    self.members.append([mid])
            self.pos += self.SLICE
        if self.written is None:
            self.written = [(secrets.token_hex(4), self.cents[i], m) for i, m in enumerate(self.members)]
            self.old = [r[0] for r in db.execute("SELECT key FROM meta WHERE key LIKE ?", (CLUSTER+"%",))]
        while self.written:
            if stop():
                return False
            batch, self.written = self.written[:self.WRITE_BATCH], self.written[self.WRITE_BATCH:]
            with db:
                for cid, c, m in batch:
                    _save(db, cid, c, m)
        while self.old:
            if stop():
                return False
            batch, self.old = self.old[:self.WRITE_BATCH], self.old[self.WRITE_BATCH:]
            with db:
                db.executemany("DELETE FROM meta WHERE key=?", [(k,) for k in batch])
        now = [r[0] for r in db.execute("SELECT id FROM memories WHERE status='active' ORDER BY created, rowid")]
        if now == self.ids:
            with db:
                _set_meta(db, DIRTY, None)
        return True

    @property
    def count(self):
        return len(self.members)


def recluster(db, engine) -> int:
    """Recompute every cluster from the active memories' vectors at once (Recluster run to the end). Returns the number
    of clusters."""
    r = Recluster(db, engine)
    r.run(db)
    return r.count


# Candidates --------------------------------------------------------------------------------------------------------

def _soft(engine):
    return engine.mask({"hard": False, "archived": False}) & ~engine.mask({"kinds": [KIND]})


def _memories(engine):
    return engine.mask({"kinds": [KIND], "archived": False})


def candidate(item, *, db, engine, now=None) -> str | None:
    """One soft experience item the librarian embedded (`{id, kind, text, vec, hard, at, ref}`, optional `voice` and
    `action`): None for a hard item; "asked"/"skipped" (asks cap) for a preference, a correction or an unverified novel
    action; "remembered" when the auto gate kept it as an automatic memory; "novel" when queued for memory_propose;
    "reinforced" when the nearest memory took it; "known" otherwise. engine None (no librarian or embedder): novelty
    can't be judged and nothing is unique, so a small item is kept and any other goes to the Decision path."""
    if item.get("hard"):
        return None
    now = time.time() if now is None else now
    text = _clean(item.get("text") or "").strip()
    if engine is None:   # fail closed: no vectors, never "unique"
        if _matches(text, "ask_patterns") or (item.get("action") and not _effect(db, item, text)):
            return _ask(db, item, text, now)
        return _novel(db, None, item, text, None, None, now)
    vec = _unit(item["vec"])
    near = engine.search(vec, 1, _memories(engine)) if engine.size else []
    best = (near[0][0][len(PREFIX):], near[0][1]) if near else None
    novel = threshold("novel")
    if best and best[1] >= novel and _matches(text, "correct_patterns"):
        return _ask(db, item, text, now)
    if _matches(text, "ask_patterns"):
        return _ask(db, item, text, now)
    need = int(_cfg("novel_min_neighbours"))
    alike = threshold("novel_similarity")
    hits = engine.search(vec, need+1, _soft(engine)) if engine.size else []
    neighbours = [h for h in hits if h[0] != str(item.get("id")) and h[1] >= alike]
    far = all(float(c["centroid"] @ vec) < novel for c in clusters(db).values())
    if len(neighbours) < need and far:
        if item.get("action") and not _effect(db, item, text):
            return _ask(db, item, text, now)
        scores = ([float(best[1])] if best else []) + [float(h[1]) for h in hits if h[0] != str(item.get("id"))]
        alike = max(scores, default=0.0)   # its best cosine to any memory or other soft item (fast space)
        return _novel(db, engine, item, text, vec, alike, now)
    if best is None:
        return "known"
    _reinforce(db, best[0], item, now)
    if item.get("action") and _effect(db, item, text):   # the collector saw its effect: a verified success (plan 35 T1)
        succeed(best[0], True, db=db)
    return "reinforced"


def _novel(db, engine, item, text, vec, similarity, now):
    """A novel item through the auto gate: kept as an automatic memory ("remembered": small, or unique and short), or
    published for memory_propose ("novel"; a long unique one flagged so accept keeps what the model writes)."""
    why = auto_verdict(db, text, similarity, now)
    if why == "small" or (why == "unique" and len(text) <= int(_cfg("auto.max_chars"))):
        try:
            auto_write(db, text, why, sources=[item.get("ref") or item.get("id")], now=now, similarity=similarity)
            return "remembered"
        except ValueError:
            why = None   # memory.max_rows reached (or no text): the Decision path, which says so when approved
    _propose(db, engine, item, text, vec, auto=why)
    return "novel"


def _size(payload):
    return len(json.dumps(lucy_store.mask(payload)).encode())


def fit(payload, limit) -> dict:
    """The memory.novel payload cut to fit the event cap (`store.publish` would otherwise replace it with a truncated
    string): every key stays, the near memories' texts are cut first, then the item's text, measured as the masked JSON
    the event stores (non-ASCII counts as its escapes)."""
    payload = {**payload, "near": [dict(n) for n in payload.get("near") or []]}
    for _ in range(64):
        over = _size(payload)-limit
        if over <= 0:
            return payload
        texts = [n for n in payload["near"] if n.get("text")]
        if texts:   # the longest near text loses its share of the excess (escapes count up to 6 bytes a character)
            n = max(texts, key=lambda x: len(x["text"]))
            n["text"] = n["text"][:max(0, len(n["text"])-max(16, over//2))]
        elif payload.get("text"):
            payload["text"] = payload["text"][:max(0, len(payload["text"])-max(16, over//2))]
        elif payload["near"]:
            payload["near"].pop()
        else:
            break
    while payload["near"] and _size(payload) > limit:
        payload["near"].pop()
    return payload


def _propose(db, engine, item, text, vec, auto=None):
    """Publish the item as memory.novel and add it to the queued memory_propose run (one queued run at most). auto: the
    gate's verdict ("unique": accept keeps what the model writes for this item with no Decision)."""
    import lucytop.plane.tasks as lucy_tasks
    k = int(_cfg("context_memories"))
    near = engine.search(vec, k, _memories(engine)) if k and engine is not None and engine.size and vec is not None else []
    shown = []
    for eid, _ in near:
        r = get(db, eid[len(PREFIX):])
        if r and r["status"] == "active":
            shown.append({"id": r["id"], "text": r["text"]})
    FIELD = lucy_config.number("memory.field_chars", FIELD_CHARS)
    payload = {"id": _clean(item.get("id"))[:FIELD], "kind": _clean(item.get("kind") or "")[:FIELD],
               "ref": _clean(item.get("ref") or item.get("id"))[:FIELD], "at": item.get("at"),
               "text": text[:int(_cfg("item_chars"))], "near": shown, **({"auto": auto} if auto else {})}
    event = lucy_store.publish(db, "memory.novel", "librarian", fit(payload, int(lucy_config.get("collector.event_bytes"))),
                               cause=_line_of(db, item) or lucy_message.cause_now(db))
    try:
        lucy_tasks.queue(db, "memory_propose", "memory.novel", event=event)
    except ValueError:
        pass   # the task is switched off or not runnable: the item stays an event only


def reinforce(db, id, source, now=None) -> None:
    """Design 33 §F.2 reinforce(m, src), doc 51: what a non-novel experience item does to its nearest memory: one use
    (accessibility raised by spaced use, use()), the source kept. Confidence never moves: repetition is not evidence."""
    _reinforce(db, id, {"ref": source}, time.time() if now is None else now)


def maturity_of(conf) -> str:
    """The maturity the old read paths show, read off confidence: established at memory.confidence_established or more,
    repeated at memory.confidence_repeated or more, else unverified."""
    conf = float(conf or 0)
    return "established" if conf >= float(_cfg("confidence_established")) else \
        "repeated" if conf >= float(_cfg("confidence_repeated")) else "unverified"


def promote(row) -> str:
    """A memory's maturity (design 26 §7 item 7), now read off its confidence (doc 51: the maturity counters are
    retired): maturity_of(confidence(row))."""
    return maturity_of(confidence(row))


def succeed(id, ok: bool, db=None) -> str | None:
    """A verified outcome of an active memory (plan 35 T1), the evidence that moves confidence (doc 51): one more success
    (ok) or failure, confidence memory.confidence_step of the way to 1 (ok) or to 0. Its maturity after, or None when
    there is no such active memory (nothing written)."""
    with _db(db) as db, db:
        r = get(db, id)
        if r is None or r["status"] != "active":
            return None
        step, c = float(_cfg("confidence_step")), confidence(r)
        c = c+step*(1-c) if ok else c*(1-step)
        column = "successes" if ok else "failures"
        _change(db, id, confidence=c, meta={column: int(r[column] or 0)+1})
        return maturity_of(c)


def spacing(since_seconds, hours=None) -> float:
    """How spaced a use is, in [0, 1): 1 - exp(-Δt / memory.access_spacing_hours); a use right after another is ~0."""
    hours = float(_cfg("access_spacing_hours") if hours is None else hours)
    return 1-math.exp(-max(0.0, float(since_seconds))/(max(hours, 1e-6)*3600))


def _raised(s, step=None, spaced=1.0):
    """Accessibility after a use that helped: s + gain x spaced x (1 - s), bounded by 1 (step: a trial replay's gain)."""
    step = float(_cfg("access_gain") if step is None else step)
    return min(1.0, s+step*float(spaced)*(1-s))


def use(db, id, now=None) -> float | None:
    """A use that helped (doc 51 mechanism 4): accessibility rises by spaced use (_raised with spacing()), the half-life
    grows by 1 + memory.access_growth x spacing (at most max_half_life_days) and the decay clock restarts. Confidence
    never moves. The accessibility after, or None for no such active memory."""
    now = time.time() if now is None else now
    with _db(db) as d:
        return _use(d, id, None, now)


def _wake(db, r, now):
    """A faded idea someone needed comes back to mind, its links with it; True when it did. One that was replaced, forgotten
    or found wrong stays where it is."""
    if r["status"] != "archived" or r["valid_to"] is not None or r["hints"].get("forgotten"):
        return False
    import lucytop.knowledge.mind.api as lucy_ideas
    import lucytop.knowledge.mind.carry as lucy_carry
    lucy_carry.one(db, r["id"])
    parts = [p for (p,) in db.execute("SELECT i.id FROM graph.links l JOIN graph.ideas i ON i.id=l.src WHERE l.dst=? AND l.type='part_of' AND "
                                      "l.valid_to IS NULL AND i.state='dormant' AND i.valid_to IS NULL", (r["id"],))]
    lucy_ideas.say(db, "idea.rehydrate", {"ids": [r["id"], *parts], "at": now}, "librarian:memory", commit=False)
    return True


def _against(db, id):
    """What speaks against an idea now: the newest live one that contradicts it and came after it, else that it was found no
    longer true; or None."""
    from lucytop.knowledge.ladder import visible
    for row in db.execute("SELECT o.* FROM ("
                          "SELECT dst AS other FROM graph.links WHERE src=?1 AND type='contradicts' AND valid_to IS NULL UNION ALL "
                          "SELECT src FROM graph.links WHERE dst=?1 AND type='contradicts' AND valid_to IS NULL) "
                          "CROSS JOIN graph.ideas o ON o.id=other WHERE o.state='live' AND o.created>(SELECT created FROM graph.ideas WHERE id=?1) "
                          "ORDER BY o.created DESC", (id,)):
        if visible(row, False):
            return row["text"]
    gone = db.execute("SELECT 1 FROM graph.ideas WHERE id=? AND state='dormant' AND valid_to IS NOT NULL", (id,)).fetchone()
    return "it was found no longer true" if gone else None


def against(db, id):
    """_against, or None where the graph isn't beside the store yet."""
    try:
        return _against(db, id)
    except sqlite3.OperationalError:
        return None


def _use(db, mid, ref, now):
    with db:
        r = get(db, mid)
        if r is None or r["status"] != "active" and not _wake(db, r, now):
            return None
        spaced = spacing(now-float(r["last_used"] or r["created"] or now))
        half = float(r["half_life"] or _cfg("access_half_life_days"))
        if not (r["pinned"] or r["hard"]):
            half = min(float(_cfg("access_max_half_life_days")), half*(1+float(_cfg("access_growth"))*spaced))
        a = _raised(strength(r, now), spaced=spaced)
        import lucytop.knowledge.mind.policy as lucy_policy
        more = {"source": [lucy_policy.origin(x) for x in _sources(r["sources"], [ref])]} if ref else {}
        _change(db, mid, uses=int(r["uses"] or 0)+1, access=a, half_life=half, last_use=now, **more)
    return a


def _reinforce(db, mid, item, now):
    if _use(db, mid, item.get("ref") or item.get("id"), now) is None:
        return
    with db:
        for cid, c in clusters(db).items():
            if mid in c["members"] and len(c["members"]) >= int(_cfg("merge_min")):
                noted = _meta(db, MERGE, [])
                if cid not in noted:
                    _set_meta(db, MERGE, noted+[cid])


# Model proposals: actions the owner decides --------------------------------------------------------------------------

def _items(db, run):
    """The run's memory.novel payloads; an `auto` flag counts only on a memory.novel event the librarian published."""
    ids = [int(i) for i in (run.get("input") or {}).get("events") or []]
    if not ids:
        return []
    rows = db.execute(f"SELECT payload, source, topic FROM events WHERE id IN ({','.join('?'*len(ids))}) ORDER BY id",
                      ids).fetchall()
    out = []
    for payload, source, topic in rows:
        p = _loads(payload, None)
        if isinstance(p, dict):
            if source != "librarian" or topic != "memory.novel":
                p.pop("auto", None)
            out.append(p)
    return out


def accept(db, run, body, got):
    """The task runner's handler for a valid memory_propose output: each memory becomes a proposed `memory` action (it is
    written only when the owner approves it); links to anything but an active memory are dropped. The one exception is
    the auto gate's: the first memory written for an item the librarian found highly unique is kept as an automatic
    memory with no Decision (body["remembered"]), unless the gate is closed now (off, F12, the cap, the guard). Returns
    None."""
    import lucytop.plane.actions as lucy_actions
    items = _items(db, run)
    refs = {str(i.get("id")): i.get("ref") or i.get("id") for i in items}
    unique = {str(i.get("id")) for i in items if i.get("auto") == "unique"}
    proposed, kept_auto, now = [], [], time.time()
    for m in body.get("memories") or []:
        try:
            text, form = _text(m.get("text") or ""), _form(m.get("form"))
        except ValueError:
            continue
        ref = refs.get(str(m.get("item"))) or (next(iter(refs.values())) if len(refs) == 1 else None)
        kept = []
        for l in m.get("links") or []:
            to = str(l.get("to") or "")
            r = get(db, to)
            if l.get("kind") in LINKS and r is not None and r["status"] == "active":
                kept.append([to, l["kind"]])
        item = str(m.get("item")) if m.get("item") is not None else (next(iter(refs)) if len(refs) == 1 else None)
        if item in unique and auto_blocked(db, text, now) is None:   # highly unique: kept, no Decision (once per item)
            unique.discard(item)
            try:
                kept_auto.append(auto_write(db, text, "unique", form=form, links=kept, now=now,
                                            sources=[f"task:{run['name']}"]+([ref] if ref else [])))
                continue
            except ValueError:
                pass   # memory.max_rows reached: proposed instead
        payload = {"op": "add", "text": text, "form": form, "links": kept,
                   "sources": [f"task:{run['name']}"]+([ref] if ref else [])}
        proposed.append(lucy_actions.propose(db, "memory", f"remember: {text}"[:120], "safe", f"task:{run['name']}",
                                             payload, ttl=float(_cfg("ask_ttl_hours"))*3600))
    body["proposed"] = proposed
    if kept_auto:
        body["remembered"] = kept_auto
    return None


# Automatic memories (owner: "make small memories or highly unique memories automatic") --------------------------------

AUTO = "auto"   # an automatic memory's first source and its history op; hints["auto"] holds why ("small" or "unique")


def _guard_refuses(text):
    """Why the knowledge guard's rules refuse text for an automatic memory (a never-read name, or a path in it that is
    never read), else None. Fail closed: a check that fails refuses."""
    try:
        import lucytop.knowledge.guard as lucy_guard
        if (hit := lucy_guard.NAME_RULES.search(text)):
            return f"never: {hit.group(0)}"
        for path in re.findall(r"(?<![\w])(?:~|/)[^\s'\"`,;)]+", text):
            if (why := lucy_guard.never(os.path.expanduser(path))):
                return why
    except Exception:
        return "guard check failed"
    return None


def auto_today(db, now=None) -> int:
    """Automatic memories written since local midnight (forgotten ones count too)."""
    now = time.time() if now is None else now
    return db.execute("SELECT COUNT(*) FROM memories WHERE json_extract(hints, '$.auto') IS NOT NULL AND created>=?",
                      (_day(now),)).fetchone()[0]


def auto_blocked(db, text, now=None) -> str | None:
    """Why no automatic memory may be written now, else None: off (memory.auto.enabled), paused (F12), the daily cap
    (memory.auto.per_day; 0 = unlimited) or the guard. Fail closed: an unreadable setting or pause flag blocks."""
    import lucytop.plane.pause as lucy_pause
    try:
        if not _cfg("auto.enabled"):
            return "off"
        if lucy_pause.blocks(db, "task"):
            return "paused"
        cap = int(_cfg("auto.per_day") or 0)
        if cap > 0 and auto_today(db, now) >= cap:
            return "cap"
    except Exception:
        return "unreadable"
    return _guard_refuses(text)


def auto_verdict(db, text, similarity, now=None) -> str | None:
    """The auto gate for one novel item: "small" (at most memory.auto.max_chars), "unique" (similarity, its best cosine
    in the fast space, at most memory.auto.max_similar), else None (the Decision path). similarity None (no librarian
    or embedder) is never unique; small needs no vectors. Blocked (auto_blocked): None."""
    if not text or auto_blocked(db, text, now) is not None:
        return None
    if len(text) <= int(_cfg("auto.max_chars")):
        return "small"
    if similarity is not None and float(similarity) <= float(_cfg("auto.max_similar")):
        return "unique"
    return None


def _line_of(db, item):
    """The message a conversation line came by, when the item is one (line:<journal id>), else None."""
    kind, _, entry = str(item.get("id") or "").rpartition(":")
    return lucy_message.line(db, int(entry)) if kind in ("line", "act") and entry.isdigit() else None


def _hypothesis(line):
    """A statement an automatic memory carries, compact form only: a hypothesis from `auto`, whatever it claimed (never
    may_act); None for a line with no compact form."""
    import lucytop.knowledge.grammar as lucy_grammar
    st = lucy_grammar.parse(_clean(line))
    if not st.formal():
        return None
    st.status, st.from_ = "hypothesis", AUTO
    return _clean(lucy_grammar.render(st))


def auto_write(db, text, why, *, form="episode", sources=(), links=(), now=None, similarity=None, local_only=False) -> str:
    """Write one automatic memory in one transaction: soft, never pinned, not explicit (normal decay), sources `auto`
    plus its provenance, history [{op: auto, why}], hints {auto: why, statements: its compact form as a hypothesis from
    auto}; journaled and narrated as a shared thought (source librarian, narrator memory) and published as memory.auto.
    ValueError (nothing written) for no text or past memory.max_rows. Returns the id. local_only (a gist of text no cloud
    model may see), or a source naming such a Stacks page: hints.local_only, and the journal and event never carry the
    text (stacks.cloud_ok, the one boundary)."""
    import lucytop.knowledge.grammar as lucy_grammar
    import lucytop.knowledge.stacks as lucy_stacks
    now = time.time() if now is None else now
    text, form = _text(text), _form(form)
    lines = [l for l in [_hypothesis(text)] if l]
    hints = {"auto": why, **({"statements": lines} if lines else {})}
    if local_only or not lucy_stacks.cloud_ok({"sources": list(sources)}):
        hints["local_only"] = True
    shown = text if not hints.get("local_only") else "(local only)"
    step = {"at": now, "op": AUTO, "why": why, **({"similarity": round(float(similarity), 4)} if similarity is not None else {})}
    with db:
        id = _insert(db, text, form, pinned=False, explicit=False, sources=[AUTO, *[s for s in sources if s]], now=now,
                     history=[step], hints=hints, made_from=[s for s in sources if s])
        for to, kind in links or ():
            try:
                _link(db, id, to, kind, 1.0, "", now, new=(id,))
            except ValueError:
                pass   # its target went away: kept without that link
        said = lucy_grammar.say("memory.auto", {"id": id, "text": shown, "why": why})
        lucy_journal.record_now(db, "librarian", "finding", said,
                                refs={"memory": id, "auto": why, "narrator": "memory", "monologue": "narrator"}, at=now)
        lucy_store.publish(db, "memory.auto", "librarian", {"id": id, "why": why, "text": shown[:int(_cfg("auto.max_chars")) or 200]},
                           commit=False)
    return id


def auto_recent(db, since, limit=50) -> list:
    """Active automatic memories created since, newest first ({id, text, why, created, pinned, hints, sources})."""
    return [{"id": r["id"], "text": r["text"], "why": _loads(r["hints"], {}).get("auto"), "created": r["created"],
             "pinned": bool(r["pinned"]), "hints": _loads(r["hints"], {}), "sources": _loads(r["sources"], [])}
            for r in db.execute("SELECT id, text, hints, sources, created, pinned FROM memories WHERE status='active' AND "
                                "json_extract(hints, '$.auto') IS NOT NULL AND created>=? ORDER BY created DESC, rowid DESC "
                                "LIMIT ?", (since, int(limit)))]


def stale(db, payload) -> str | None:
    """Why an approved memory action can no longer be carried out, else None."""
    if payload.get("op") == "coalesce":
        for mid in payload.get("members") or []:
            r = get(db, mid)
            if r is None or r["status"] != "active":
                return f"changed since proposed: {mid} is no longer active"
        if (why := unmergeable(db, payload.get("members") or [])):
            return f"changed since proposed: {why}"
    elif payload.get("op") == "fragment":
        r = get(db, payload.get("member"))
        if r is None or r["status"] != "active" or r["pinned"] or r["hard"]:
            return f"changed since proposed: {payload.get('member')} is no longer an active, unpinned memory"
    elif payload.get("op") != "add":
        return "not a memory proposal"
    return None


def carry(db, payload, now=None) -> str:
    """Write an approved memory action (actions._carry, after an owner door approved it)."""
    now = time.time() if now is None else now
    if payload.get("op") == "coalesce":
        return "coalesced into " + coalesce(db, payload.get("members") or [], payload.get("text") or "",
                                            payload.get("form"), now=now)
    if payload.get("op") == "fragment":
        return "split into " + fragment(db, payload.get("member"), payload.get("parts") or [], payload.get("index") or "",
                                        now=now)
    import lucytop.knowledge.stacks as lucy_stacks
    text, form = _text(payload.get("text") or ""), _form(payload.get("form"))
    local = bool(payload.get("local_only")) or not lucy_stacks.cloud_ok({"sources": list(payload.get("sources") or [])})
    with db:
        id = _insert(db, text, form, sources=payload.get("sources") or [], now=now,
                     confidence=max(prior(payload.get("sources") or []), prior(["owner"])),   # principle 5: approved = the owner's word (confidence only, not explicit)
                     hints={"local_only": True} if local else None,   # never cloud-recallable
                     made_from=payload.get("sources") or [])
        for to, kind in payload.get("links") or []:
            try:
                _link(db, id, to, kind, 1.0, "", now, new=(id,))
            except ValueError:
                pass   # its target went away since: the memory is kept without that link
        lucy_journal.record_now(db, "task", "finding", f"remembered {id}" if local else
                                f"remembered {id}: {text}", refs={"memory": id})   # a local-only text never in the brief
    return f"remembered {id}"


def _repoint(db, olds, new, now, keep=()):
    """Inside the caller's transaction: every link touching one of olds is moved to new (a link between two of them, or
    one that would repeat an existing link, is dropped), so references never dangle after a coalesce or a fragment. A
    memory in keep stays active (pinned): its links stay and new gets a copy."""
    import lucytop.knowledge.mind.api as lucy_ideas
    olds, made, src = list(olds), set(), "librarian:memory"
    marks = ",".join("?"*len(olds))
    for l in db.execute(f"SELECT src, dst, type AS kind, weight, confidence, text AS roles FROM graph.links WHERE valid_to IS NULL AND (src IN ({marks}) OR dst IN ({marks}))",
                        olds+olds).fetchall():
        a, b = (new if l["src"] in olds else l["src"]), (new if l["dst"] in olds else l["dst"])
        if not (l["src"] in keep or l["dst"] in keep):
            lucy_ideas.say(db, "idea.unlink", {"from": l["src"], "type": l["kind"], "to": l["dst"], "author": src, "at": now}, src, commit=False)
        if a != b and (a, b, l["kind"]) not in made:
            made.add((a, b, l["kind"]))
            lucy_ideas.say(db, "idea.link", {"from": a, "type": l["kind"], "to": b, "author": src, "weight": float(l["weight"] or 1), "at": now,
                                             **({"confidence": l["confidence"]} if l["confidence"] is not None else {}),
                                             **({"form": l["roles"].replace(l["src"], a).replace(l["dst"], b)} if l["roles"] else {})}, src, commit=False)   # the statement names its new ends


def fragment(db, id, parts, index, now=None) -> str:
    """Split one active memory, in ONE transaction: each part becomes a memory (the original's sources and form unless
    given), an `index` memory groups them (`part_of` links from each part), its `history` keeps the original text; the
    original is superseded (supersedes = the index) and its links move to the index. Pinned and hard memories are never
    split (ValueError, nothing written). Returns the index memory's id."""
    now = time.time() if now is None else now
    index = _text(index)
    parts = [(_text(p.get("text") or ""), p.get("form") if p.get("form") in FORMS else None) for p in parts or []]
    if len(parts) < 2:
        raise ValueError("a fragment needs at least two parts")
    with db:
        r = get(db, id)
        if r is None or r["status"] != "active" or r["pinned"] or r["hard"]:
            raise ValueError(f"{id} is not an active, unpinned memory")
        common = dict(explicit=r["explicit"], sources=r["sources"], now=now, uses=int(r["uses"] or 0),
                      strength=strength(r, now), confidence=confidence(r), half_life=r["half_life"],
                      made_from=[PREFIX+r["id"]])   # derived: the original's confidence and lineage
        top = _insert(db, index, "index", history=[{"at": now, "op": "fragment", "from": {"id": r["id"], "text": r["text"]}}],
                      **common)
        for text, form in parts:
            part = _insert(db, text, form or r["form"], **common)
            _link(db, part, top, "part_of", 1.0, "", now, new=(part, top))
        _change(db, id, "idea.supersede", by=top, at=now)
        _repoint(db, [id], top, now)
        _set_meta(db, DIRTY, True)
        lucy_journal.record_now(db, "task", "finding", f"split {id} into {len(parts)} parts under {top}: {index}",
                                refs={"memory": top})
    return top


def splits(text, embedder) -> list | None:
    """The sentence groups of a memory whose parts don't belong together: at least memory.fragment_min_chars long, its
    sentences leader-clustered at memory.fragment_split fall into two or more groups. None otherwise."""
    np = _numpy()
    if len(text) < int(_cfg("fragment_min_chars")):
        return None
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", text) if x.strip()]
    if len(sentences) < 2:
        return None
    vecs = np.asarray(embedder.embed(sentences), dtype=np.float32)
    split, cents, groups = threshold("fragment_split"), [], []
    for sentence, vec in zip(sentences, vecs):
        vec = _unit(vec)
        scores = [float(_dot(c, vec)) for c in cents]
        best = int(np.argmax(scores)) if scores else -1
        if best >= 0 and scores[best] >= split:
            cents[best] = _unit(cents[best]*len(groups[best])+vec)
            groups[best].append(sentence)
        else:
            cents.append(vec)
            groups.append([sentence])
    return groups if len(groups) >= 2 else None


def summarised(db, ids=None) -> set:
    """Of ids (None: every memory), those that are a coalesce summary or a source of an active one: never coalesced
    again (doc 51: the originals stay recallable beside their summary)."""
    where, args = "", []
    if ids is not None:
        ids = list(ids)
        if not ids:
            return set()
        where, args = f" AND m.id IN ({','.join('?'*len(ids))})", ids
    out = {r[0] for r in db.execute("SELECT m.id FROM memories m WHERE json_extract(CASE WHEN json_valid(m.hints) THEN "
                                    f"m.hints END, '$.summary') IS NOT NULL{where}", args)}
    out |= {r[0][len(PREFIX):] for r in db.execute(
        "SELECT l.source FROM lineage l JOIN memories s ON 'memory:'||s.id=l.item WHERE s.status='active' AND "
        "json_extract(CASE WHEN json_valid(s.hints) THEN s.hints END, '$.summary')='coalesce' AND l.source LIKE 'memory:%'"
        + (f" AND l.source IN ({','.join('?'*len(args))})" if args else ""), [PREFIX+i for i in args])}
    return out


def unmergeable(db, ids, engine=None) -> str | None:
    """Why these memories may not be coalesced (design 33 §F.2 coalesce), else None: at least memory.merge_min distinct
    memories, all active and soft, all members of one cluster, and, where their vectors are at hand (engine), pairwise
    at least memory.merge_similarity alike (a member without a vector is refused then)."""
    np = _numpy()
    ids = list(dict.fromkeys(ids))
    least = int(_cfg("merge_min"))
    if len(ids) < least:
        return f"coalesce needs at least {least} memories (memory.merge_min)"
    done = summarised(db, ids)
    for i in ids:
        r = get(db, i)
        if r is None or r["status"] != "active" or r["hard"]:
            return f"{i} is not an active, soft memory"
        if i in done:
            return f"{i} is a summary or already summarised"
    if not any(set(ids) <= set(c["members"]) for c in clusters(db).values()):
        return "the memories are not in one cluster"
    if engine is not None:
        vecs = [engine.vector(PREFIX+i) for i in ids]
        if any(v is None for v in vecs):
            return "a member has no vector yet"
        vecs = np.array([_unit(v) for v in vecs], dtype=np.float32)
        if float(_dot(vecs, vecs.T).min()) < threshold("merge_similarity"):
            return "the memories are not all memory.merge_similarity alike"
    return None


def coalesce(db, ids, text, form=None, now=None, engine=None) -> str:
    """One summary memory of the members, in ONE transaction (doc 51: a summary points to its sources, never replaces
    them): counters summed, sources united, the members' links copied to it (links between the members dropped),
    accessibility the maximum of their decayed ones, confidence the LOWEST of theirs (a derived item is no surer than
    its weakest source), lineage to each member, hints {"summary": "coalesce"}, `history` keeping the originals' texts.
    The originals stay active and recallable, untouched; a summarised memory is never coalesced again (unmergeable).
    ValueError (nothing written) when the precondition fails (unmergeable: with engine, the pairwise similarity too).
    Returns the new id."""
    np = _numpy()
    now = time.time() if now is None else now
    text = _text(text)
    ids = list(dict.fromkeys(ids))
    with db:
        if (why := unmergeable(db, ids, engine)):
            raise ValueError(why)
        rows = [get(db, i) for i in ids]
        form = _form(form) if form in FORMS else rows[0]["form"]
        sources = []
        for r in rows:
            sources = _sources(sources, r["sources"])
        new = _insert(db, text, form, explicit=any(r["explicit"] for r in rows), sources=sources, now=now,
                      uses=sum(int(r["uses"] or 0) for r in rows), successes=sum(int(r["successes"] or 0) for r in rows),
                      failures=sum(int(r["failures"] or 0) for r in rows),
                      confidence=min(confidence(r) for r in rows), made_from=[PREFIX+r["id"] for r in rows],
                      strength=max(strength(r, now) for r in rows),
                      history=[{"at": now, "op": "coalesce", "from": [{"id": r["id"], "text": r["text"]} for r in rows]}],
                      hints={"summary": "coalesce"})
        _repoint(db, ids, new, now, keep=set(ids))   # the originals keep their links; the summary gets copies
        _set_meta(db, DIRTY, True)
        lucy_journal.record_now(db, "task", "finding", f"coalesced {len(rows)} memories into {new}: {text}",
                                refs={"memory": new})
    return new


def archive_decayed(db, now=None, limit=200, stop=lambda: False) -> int:
    """Dreaming: archive at most `limit` active memories (never pinned or hard, never the owner's own or an open loop) whose accessibility fell under
    memory.archive_floor, oldest use first, reading PAGE rows at a time and checking stop() between pages. Returns how
    many."""
    now = time.time() if now is None else now
    floor, gone, after = float(_cfg("archive_floor")), [], ""
    while len(gone) < int(limit) and not stop():
        rows = [_row(r) for r in db.execute("SELECT * FROM memories WHERE status='active' AND COALESCE(pinned,0)=0 AND "
                                             "COALESCE(hard,0)=0 AND NOT EXISTS (SELECT 1 FROM graph.ideas i WHERE i.id=memories.id AND (i.author LIKE 'owner%' "
                                             "OR i.commitment IN ('tracked','planned'))) AND id>? ORDER BY id LIMIT ?", (after, lucy_config.number("memory.page", PAGE)))]
        if not rows:
            break
        after = rows[-1]["id"]
        gone += [r["id"] for r in rows if strength(r, now) < floor]
    if len(gone) < int(limit) and not stop():   # ideas that are no memory of their own: concepts, the single claims of a longer one
        gone += [r["id"] for r in db.execute("SELECT id, access AS strength, half_life, last_use AS last_used, created, pinned, 0 AS hard FROM graph.ideas WHERE "
                                             "memory IS NULL AND state='live' AND pinned=0 AND author NOT LIKE 'owner%' AND commitment NOT IN ('tracked','planned') "
                                             "ORDER BY last_use LIMIT ?", (lucy_config.number("memory.page", PAGE),)).fetchall() if strength(r, now) < floor]
    gone = gone[:int(limit)]
    if gone:
        with db:
            import lucytop.knowledge.mind.api as lucy_ideas
            import lucytop.knowledge.mind.carry as lucy_carry
            for i in gone:
                lucy_carry.one(db, i)
            lucy_ideas.say(db, "idea.dormant", {"ids": gone, "why": "faded"}, "librarian:memory", commit=False)
            lucy_journal.record_now(db, "task", "finding", f"archived {len(gone)} faded memories")
    return len(gone)
