"""Fluid memories (design 26 §4.5, §6a.2-6a.5; plan 29 Task 8): short masked text documents in state.sqlite3
`memories`, with strength, provenance (`sources`) and history, linked to each other by `memory_links`. A memory is never a
pointer to a file or the current truth about the machine (the collector and the baseline are).

- **The owner's own words write directly:** `remember`, `pin`, `forget` (archives, never deletes) and `link` are records,
  journaled kind `finding`; the librarian embeds new memories on its next pass (`index`).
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
- **Maturity** (plan 35 T1) only rises (I16): `promote` makes a memory `repeated` at `memory.repeat_uses` uses and then
  `established` at `memory.established_successes` verified successes; it runs inside `reinforce` and `succeed` (a
  verified outcome; a reinforcing action item whose effect the collector saw is one).
- **Decay** is computed when read (`strength`): `strength·exp(-Δt·ln2/half_life)` from the last use; pinned and hard none.

A link is a statement (design 32, knowledge/grammar.py): `memory_links.roles` holds its compact form
`src kind dst {role: value, ...}` (masked); roles that are not in the compact form are kept after it as text."""
import json
import math
import os
import re
import secrets
import time
from contextlib import contextmanager

import lucytop.core.config as lucy_config
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store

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
    return out


def get(db, id):
    return _row(db.execute("SELECT * FROM memories WHERE id=?", (id,)).fetchone())


def listing(db, status="active", limit=1000):
    return [_row(r) for r in db.execute("SELECT * FROM memories WHERE status=? ORDER BY created, rowid LIMIT ?",
                                         (status, int(limit)))]


def strength(row, now=None, half_life_days=None):
    """The memory's strength now: decayed from its last use by its half-life (days; its own, else memory.half_life_days,
    or half_life_days: a trial replay's value); pinned and hard memories keep theirs."""
    s = float(row["strength"] or 0)
    if row["pinned"] or row["hard"]:
        return s
    now = time.time() if now is None else now
    age = max(0.0, now-float(row["last_used"] or row["created"] or now))
    days = row["half_life"] or (_cfg("half_life_days") if half_life_days is None else half_life_days)
    return s*math.exp(-age*math.log(2)/(max(float(days), 1e-6)*86400))


VOICES = ("lucy", "luke")      # a voice's own records journal as lucy-claude (the pane's source)


def _journal_source(source):
    source = str(source)
    if source in VOICES:
        return "lucy-claude"
    return source if source in lucy_journal.SOURCES else "task" if source.startswith("task") else "user"


def _insert(db, text, form, *, pinned=False, explicit=False, sources=(), now, uses=0, successes=0, failures=0,
            maturity="unverified", strength=None, history=(), hints=None):
    """One active memory inside the caller's transaction (text and sources masked), its strength memory.initial_strength
    unless given. ValueError past memory.max_rows."""
    strength = float(_cfg("initial_strength")) if strength is None else strength
    if db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] >= int(_cfg("max_rows")):
        raise ValueError(f"memory.max_rows ({_cfg('max_rows')}) reached: no new memories")
    id = "m:"+secrets.token_hex(6)
    half = _cfg("explicit_half_life_days" if explicit else "half_life_days")
    db.execute("INSERT INTO memories(id,text,form,hard,pinned,explicit,strength,half_life,uses,successes,failures,maturity,"
               "status,supersedes,sources,created,last_used,history,hints) VALUES(?,?,?,0,?,?,?,?,?,?,?,?,'active',NULL,?,?,?,?,?)",
               (id, text, form, int(bool(pinned)), int(bool(explicit)), float(strength), float(half), int(uses),
                int(successes), int(failures), maturity, json.dumps(_sources([], sources)), now, now,
                json.dumps(lucy_store.mask(list(history))), json.dumps(lucy_store.mask(hints or {}))))
    return id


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
             statements=()) -> str:
    """The owner's (or a voice's on the owner's word) memory, written at once: masked, explicit, journaled kind finding.
    links: (dst, kind) pairs or {to, kind} dicts. ask: the memory_asks row this answers. statements: its formal face,
    compact lines kept in hints["statements"] (masked; design 32 §4). Returns the new id."""
    text, form = _text(text), _form(form)
    now = time.time() if now is None else now
    hints = {"statements": [_clean(s) for s in statements][:lucy_config.number("memory.max_statements", MAX_STATEMENTS)]} if statements else None
    with _db(db) as d:
        with d:
            id = _insert(d, text, form, pinned=pinned, explicit=True, sources=[source], now=now, hints=hints)
            for l in links:
                dst, kind = (l.get("to"), l.get("kind")) if isinstance(l, dict) else l
                _link(d, id, dst, kind, 1.0, "", now)
            if ask is not None:
                d.execute("UPDATE memory_asks SET state='answered' WHERE id=? AND state='open'", (ask,))
            lucy_journal.record_now(d, _journal_source(source), "finding", f"remembered {id}: {text}", refs={"memory": id})
    return id


def pin(id, db=None, now=None, source="owner") -> bool:
    """Pinned memories never decay and are never archived by upkeep or merged away. The strength is frozen at its
    decayed value now (design 33 §F.2 pin): pinning never raises it. source: who pinned it (journal)."""
    now = time.time() if now is None else now
    with _db(db) as d:
        with d:
            r = get(d, id)
            if r is None:
                raise ValueError(f"no memory {id}")
            if r["pinned"]:
                return False
            d.execute("UPDATE memories SET pinned=1, strength=? WHERE id=?", (strength(r, now), id))
            lucy_journal.record_now(d, _journal_source(source), "finding", f"pinned {id}", refs={"memory": id})
    return True


OWNER = ("owner", "user")   # who `forget` treats as the owner's own word


def forget(id, db=None, source="owner") -> bool:
    """Archive (never delete) an active memory; True when it changed. The owner's explicit forget (an owner door, e.g.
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
            if d.execute("UPDATE memories SET status='archived', hints=json_set(CASE WHEN json_valid(hints) THEN hints "
                         "ELSE '{}' END, '$.forgotten', ?) WHERE id=? AND status='active'",
                         (_journal_source(source), id)).rowcount != 1:   # forgotten: recall never shows it
                return False
            lucy_journal.record_now(d, _journal_source(source), "action" if r["pinned"] else "finding",
                                    f"{'owner forgot pinned' if r['pinned'] else 'forgot'} {id}", refs={"memory": id})
    return True


def _link(db, src, dst, kind, weight, roles, now):
    if kind not in LINKS:
        raise ValueError(f"link kind must be one of {', '.join(LINKS)}")
    if src == dst or any(db.execute("SELECT 1 FROM memories WHERE id=?", (x,)).fetchone() is None for x in (src, dst)):
        raise ValueError(f"no such memory pair {src} -> {dst}")
    if db.execute("SELECT 1 FROM memory_links WHERE src=? AND dst=? AND kind=?", (src, dst, kind)).fetchone() is None:
        db.execute("INSERT INTO memory_links(src,dst,kind,weight,at,roles) VALUES(?,?,?,?,?,?)",
                   (src, dst, kind, float(weight), now, link_statement(src, kind, dst, roles)))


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
    sql = "SELECT l.* FROM memory_links l LEFT JOIN memories m ON m.id=l.dst WHERE l.src=?"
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
                        "at": r["last_used"] or r["created"], "hard": bool(r["hard"])})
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


def index(db, engine, embedder, now=None, limit=None) -> int:
    """The librarian's pass over memories: embeds active memories missing from the engine (outside any transaction),
    adds them (kind memory) and joins them to clusters; drops memories no longer active from the engine and their
    clusters. limit: at most this many embedded per call (the librarian's batch_awake / batch_idle, design 38 §3.4).
    Returns how many were embedded."""
    np = _numpy()
    have = {i[len(PREFIX):] for i in engine.ids() if i.startswith(PREFIX)}
    active = {r["id"]: r for r in db.execute("SELECT id, text, created, hard FROM memories WHERE status='active'")}
    gone = sorted(have-set(active))
    new = [active[i] for i in active if i not in have][:limit]
    if gone:
        engine.remove([PREFIX+i for i in gone])
        with db:
            for cid, c in clusters(db).items():
                left = [m for m in c["members"] if m not in gone]
                if len(left) != len(c["members"]):
                    _save(db, cid, c["centroid"], left)
                    _set_meta(db, DIRTY, True)
    if not new:
        return 0
    vecs = np.asarray(embedder.embed([r["text"] for r in new]), dtype=np.float32)
    engine.add([PREFIX+r["id"] for r in new], vecs, [{"kind": KIND, "at": r["created"], "hard": bool(r["hard"])} for r in new])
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
    event = lucy_store.publish(db, "memory.novel", "librarian", fit(payload, int(lucy_config.get("collector.event_bytes"))))
    try:
        lucy_tasks.queue(db, "memory_propose", "memory.novel", event=event)
    except ValueError:
        pass   # the task is switched off or not runnable: the item stays an event only


def reinforce(db, id, source, now=None) -> None:
    """Design 33 §F.2 reinforce(m, src): what a non-novel experience item does to its nearest memory (one more use, the
    source kept, strength raised by memory.reinforce in memory.reinforce_form, the decay clock restarted)."""
    _reinforce(db, id, {"ref": source}, time.time() if now is None else now)


def promote(row) -> str:
    """Design 26 §7 item 7, design 33 §F.2: a memory's maturity from its counters, never lower than it is (I16):
    unverified → repeated at memory.repeat_uses uses, repeated → established at memory.established_successes verified
    successes (in that order: successes alone never skip repeated)."""
    level = MATURITY.index(row["maturity"]) if row["maturity"] in MATURITY else 0
    if level == 0 and int(row["uses"] or 0) >= int(_cfg("repeat_uses")):
        level = 1
    if level == 1 and int(row["successes"] or 0) >= int(_cfg("established_successes")):
        level = 2
    return MATURITY[level]


def _promote(db, mid):
    """Inside the caller's transaction: store promote(row) when it rose; the maturity now (None for no such memory)."""
    r = get(db, mid)
    if r is None:
        return None
    level = promote(r)
    if level != r["maturity"]:
        db.execute("UPDATE memories SET maturity=? WHERE id=?", (level, mid))
    return level


def succeed(id, ok: bool, db=None) -> str | None:
    """A verified outcome of an active memory (plan 35 T1): one more success (ok) or failure, then promote. Its maturity
    after, or None when there is no such active memory (nothing written)."""
    with _db(db) as db, db:
        r = get(db, id)
        if r is None or r["status"] != "active":
            return None
        column = "successes" if ok else "failures"
        db.execute(f"UPDATE memories SET {column}=COALESCE({column},0)+1 WHERE id=?", (id,))
        return _promote(db, id)


def _raised(s, step=None):
    step = float(_cfg("reinforce") if step is None else step)   # step: a trial replay's value
    return s+step*(1-s) if _cfg("reinforce_form") == "saturating" else min(1.0, s+step)


def _reinforce(db, mid, item, now):
    with db:
        r = get(db, mid)
        if r is None or r["status"] != "active":
            return
        db.execute("UPDATE memories SET uses=COALESCE(uses,0)+1, strength=?, last_used=?, sources=? WHERE id=?",
                   (_raised(strength(r, now)), now,
                    json.dumps(_sources(r["sources"], [item.get("ref") or item.get("id")])), mid))
        _promote(db, mid)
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
                     history=[step], hints=hints)
        for to, kind in links or ():
            try:
                _link(db, id, to, kind, 1.0, "", now)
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
                     hints={"local_only": True} if local else None)   # never cloud-recallable
        for to, kind in payload.get("links") or []:
            try:
                _link(db, id, to, kind, 1.0, "", now)
            except ValueError:
                pass   # its target went away since: the memory is kept without that link
        lucy_journal.record_now(db, "task", "finding", f"remembered {id}" if local else
                                f"remembered {id}: {text}", refs={"memory": id})   # a local-only text never in the brief
    return f"remembered {id}"


def _repoint(db, olds, new, now, keep=()):
    """Inside the caller's transaction: every link touching one of olds is moved to new (a link between two of them, or
    one that would repeat an existing link, is dropped), so references never dangle after a coalesce or a fragment. A
    memory in keep stays active (pinned): its links stay and new gets a copy."""
    olds = list(olds)
    marks = ",".join("?"*len(olds))
    for l in db.execute(f"SELECT rowid AS n, * FROM memory_links WHERE src IN ({marks}) OR dst IN ({marks})",
                        olds+olds).fetchall():
        src, dst = (new if l["src"] in olds else l["src"]), (new if l["dst"] in olds else l["dst"])
        kept = l["src"] in keep or l["dst"] in keep
        if not kept:
            db.execute("DELETE FROM memory_links WHERE rowid=?", (l["n"],))
        if src != dst and not db.execute("SELECT 1 FROM memory_links WHERE src=? AND dst=? AND kind=?",
                                         (src, dst, l["kind"])).fetchone():
            db.execute("INSERT INTO memory_links(src,dst,kind,weight,at,roles) VALUES(?,?,?,?,?,?)",
                       (src, dst, l["kind"], l["weight"], now,   # the statement names its new ends
                        (l["roles"] or "").replace(l["src"], src).replace(l["dst"], dst)))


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
                      maturity=r["maturity"] or "unverified", strength=strength(r, now))
        top = _insert(db, index, "index", history=[{"at": now, "op": "fragment", "from": {"id": r["id"], "text": r["text"]}}],
                      **common)
        for text, form in parts:
            part = _insert(db, text, form or r["form"], **common)
            db.execute("INSERT INTO memory_links(src,dst,kind,weight,at,roles) VALUES(?,?,'part_of',1,?,?)",
                       (part, top, now, link_statement(part, "part_of", top)))
        db.execute("UPDATE memories SET status='superseded', supersedes=? WHERE id=? AND status='active'", (top, id))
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


def unmergeable(db, ids, engine=None) -> str | None:
    """Why these memories may not be coalesced (design 33 §F.2 coalesce), else None: at least memory.merge_min distinct
    memories, all active and soft, all members of one cluster, and, where their vectors are at hand (engine), pairwise
    at least memory.merge_similarity alike (a member without a vector is refused then)."""
    np = _numpy()
    ids = list(dict.fromkeys(ids))
    least = int(_cfg("merge_min"))
    if len(ids) < least:
        return f"coalesce needs at least {least} memories (memory.merge_min)"
    for i in ids:
        r = get(db, i)
        if r is None or r["status"] != "active" or r["hard"]:
            return f"{i} is not an active, soft memory"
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
    """One new memory from the members, in ONE transaction: counters summed, sources and links united (links between
    the members dropped), the highest maturity, strength the maximum of their decayed strengths, `history` keeping the
    originals' texts; the originals are superseded (supersedes = the new id), pinned ones stay active. ValueError
    (nothing written) when the precondition fails (unmergeable: with engine, the pairwise similarity too). Returns the
    new id."""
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
                      maturity=max((r["maturity"] for r in rows), key=lambda m: MATURITY.index(m) if m in MATURITY else 0),
                      strength=max(strength(r, now) for r in rows),
                      history=[{"at": now, "op": "coalesce", "from": [{"id": r["id"], "text": r["text"]} for r in rows]}])
        for r in rows:
            if not r["pinned"]:
                db.execute("UPDATE memories SET status='superseded', supersedes=? WHERE id=?", (new, r["id"]))
        _repoint(db, ids, new, now, keep={r["id"] for r in rows if r["pinned"]})
        _set_meta(db, DIRTY, True)
        lucy_journal.record_now(db, "task", "finding", f"coalesced {len(rows)} memories into {new}: {text}",
                                refs={"memory": new})
    return new


def archive_decayed(db, now=None, limit=200, stop=lambda: False) -> int:
    """Dreaming: archive at most `limit` active memories (never pinned or hard) whose strength fell under
    memory.archive_floor, oldest use first, reading PAGE rows at a time and checking stop() between pages. Returns how
    many."""
    now = time.time() if now is None else now
    floor, gone, after = float(_cfg("archive_floor")), [], ""
    while len(gone) < int(limit) and not stop():
        rows = [_row(r) for r in db.execute("SELECT * FROM memories WHERE status='active' AND COALESCE(pinned,0)=0 AND "
                                             "COALESCE(hard,0)=0 AND id>? ORDER BY id LIMIT ?", (after, lucy_config.number("memory.page", PAGE)))]
        if not rows:
            break
        after = rows[-1]["id"]
        gone += [r["id"] for r in rows if strength(r, now) < floor]
    gone = gone[:int(limit)]
    if gone:
        with db:
            db.executemany("UPDATE memories SET status='archived' WHERE id=? AND status='active'", [(i,) for i in gone])
            lucy_journal.record_now(db, "task", "finding", f"archived {len(gone)} faded memories")
    return len(gone)
