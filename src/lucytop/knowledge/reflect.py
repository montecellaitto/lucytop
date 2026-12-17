"""Bridge ideas, reflection and concept labels (plan 35 T7; design 26 §4.7 and §4.11; design 33 §F.5).

- bridges(mind, voice): no model. When two live ideas in mind both lean on one that just entered the voice's working set
  and no link joins them, the librarian offers one low-confidence idea saying so (ideas.offer). At most
  `mind.bridge_max` per call.
- want_reflection(mind): fires on a full queue of open ideas not yet reflected on (`mind.reflect_queue`), on their
  importance (their activation summed over the voices, `mind.reflect_importance`) while someone listens (the owner or
  a voice spoke within `mind.reflect_listener_minutes`, doc 51 mechanism 10), or when idle with something new (an
  unreflected idea, or a working set unlike the one last reflected on).
- queue_reflection(mind, db): one plan 20 task `mind_reflect` (profile memory_judge, budget in tasks.yaml) with the
  working subgraph (node ids, kinds, one-liners and the open edges among them, within `mind.reflect_bytes`); never while
  paused (F12), at most `mind.reflections_per_day` runs a day.
- accept_reflection(body): at most MAX_ITEMS concept or idea nodes, each with edges (supports, contradicts, derived_from,
  about) to EXISTING node ids, written as low-confidence ideas by `librarian:reflect`. One unknown id rejects the whole result:
  nothing is written and the rejection is counted (mind meta `mind.rejected_citations`, design 33 I6).
- labels(state_db): label propagation from the memory clusters over the memory links (no model), then one `mind_label` task per
  new or changed group (one run at a time, at most `mind.labels_per_day` a day); accept_label writes the answer as the
  group's concept, tied to its active members.

Nothing the model writes may act (rule 3): it becomes a fact only through trusted sources (I3, I4).
Everything stored is masked. The task runner calls accept / accept_label (plane/tasks.py AFTER); dreaming and the
mind loop call bridges, queue_reflection and labels (wired in plan 35 T11)."""
import hashlib
import json
import time
from collections import Counter

import lucytop.core.config as lucy_config
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.mind.policy as lucy_policy
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store

REFLECT, LABEL = "mind_reflect", "mind_label"
RELS = {"supports": "supports", "contradicts": "contradicts", "derived_from": "refines", "about": "about", "example_of": "about", "like": "similar"}   # what the task may say -> the link between ideas
ITEM_KINDS = ("concept", "idea")
MAX_ITEMS = 3              # concept or idea nodes one reflection may write (design 26 §4.7): a bound in code
LABEL_CHARS, TEXT_CHARS = 120, 400
REJECTED = "mind.rejected_citations"   # mind meta: reflections rejected for citing an unknown id
LAST = "reflect.last"                  # mind meta: the working sets last sent to mind_reflect (a signature)
SEEN_WS = "bridge.ws."                 # mind meta + voice: the working set bridges() last looked at
LABELLED = "mind.labelled"             # state meta: {group: member signature} sent to mind_label
TUNABLES = ("bridge_max", "reflect_queue", "reflect_importance", "reflect_nodes",
            "reflect_bytes", "reflections_per_day", "labels_per_day", "label_min", "label_rounds", "label_members")


def setting(key):
    return lucy_config.get("mind."+key)


def mask(text):
    return lucy_store.mask_text(str(text))[0]


def _hash(*parts):
    return hashlib.sha256("\n".join(map(str, parts)).encode()).hexdigest()[:12]


def _meta(db, key, default=None):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    try:
        return default if row is None else json.loads(row[0])
    except ValueError:
        return default


def _set(db, key, value):
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(value)))


def _kind(mind, node):
    row = mind.db.execute("SELECT kind FROM nodes WHERE id=?", (node,)).fetchone()
    return row[0] if row else None


def _today(db, name, now):
    t = time.localtime(now)
    day = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
    import lucytop.plane.tasks as lucy_tasks   # a run the novelty gate skipped counts toward no cap (correction 10)
    return db.execute("SELECT COUNT(*) FROM tasks WHERE name=? AND created>=? AND NOT (state='skipped' AND "
                      "COALESCE(error, '')=?)", (name, day, lucy_tasks.GATE_ERROR)).fetchone()[0]


def _busy(db, name):
    return db.execute("SELECT 1 FROM tasks WHERE name=? AND state IN ('queued','running','waiting')", (name,)).fetchone()


def _ready(db, name, cap, now):
    """The task may be queued now: defined (its profile exists), not paused, none open, under today's cap."""
    import lucytop.plane.tasks as lucy_tasks
    return not lucy_pause.blocks(db, "task") and name in lucy_tasks.definitions() and not _busy(db, name) and \
        _today(db, name, now) < int(setting(cap))


# Bridge ideas (no model) ------------------------------------------------------------------------------------------------

def _groups(mind):
    """(node -> group, group -> member nodes): a memory node's group is its memory cluster."""
    of, members = {}, {}
    for cid, c in sorted(lucy_memory.clusters(mind.state()).items()):
        for m in c["members"]:
            node = lucy_memory.PREFIX+m
            if node not in of:
                of[node] = "cluster:"+cid
                members.setdefault("cluster:"+cid, []).append(node)
    return of, members


def _linked(mind, a, b):
    """An open edge between any node of a and any of b (either way)."""
    a, b = list(a)[:400], list(b)[:400]
    qa, qb = ",".join("?"*len(a)), ",".join("?"*len(b))
    return mind.db.execute(f"SELECT 1 FROM edges WHERE valid_to IS NULL AND ((src IN ({qa}) AND dst IN ({qb})) OR "
                           f"(src IN ({qb}) AND dst IN ({qa}))) LIMIT 1", a+b+b+a).fetchone() is not None


def _bridge(mind, e, groups, now):
    """Two ideas e ties together that nothing else does: (key, x, y), or None."""
    of, members = groups
    seen = []
    for x, _w in mind.neighbours(e, now)[0]:
        if x == e or _kind(mind, x) != "memory":   # what someone thinks; never a thing, a line or an idea arithmetic made
            continue
        gx = of.get(x, x)
        for y, gy in seen:
            if gy != gx and not _linked(mind, members.get(gx, [x]), members.get(gy, [y])):
                return "bridge "+" ".join((e, *sorted((gx, gy)))), x, y
        if all(g != gx for _, g in seen):
            seen.append((x, gx))
    return None


def bridges(mind, voice, now=None) -> list:
    """New ideas where something that just became active for the voice ties two of its ideas together that nothing else did; their
    node ids. Said as a claim or not at all (knowledge/ideas.py offer). No model."""
    import lucytop.knowledge.ideas as lucy_ideas
    now = mind.clock() if now is None else now
    ws = mind.active(voice, now=now)
    before = set(_meta(mind.db, SEEN_WS+voice, []))
    entrants = [x for x in ws if x["id"] not in before and _kind(mind, x["id"]) not in (None, "episode")+ITEM_KINDS
                and not lucy_ideas.of_idea(mind, x["id"], mind.label(x["id"]))]   # never a conversation line, nor one made of an idea
    made, most = [], int(setting("bridge_max"))
    with mind.db:
        _set(mind.db, SEEN_WS+voice, [x["id"] for x in ws])
    groups = _groups(mind) if entrants else None
    for x in entrants:
        if len(made) >= most:
            break
        key, a, b = _bridge(mind, x["id"], groups, now) or (None, None, None)
        if key is None or mind.db.execute("SELECT 1 FROM graph.ideas WHERE json_extract(meta, '$.key')=? LIMIT 1", (key,)).fetchone():
            continue
        claim = lucy_ideas.words("bridge", a=lucy_ideas._clip(mind.label(a)), b=lucy_ideas._clip(mind.label(b)), what=lucy_ideas._clip(mind.label(x["id"]), 80))
        id = lucy_ideas.offer(mind, claim, by="bridge", about=[x["id"], a, b], key=key, src="librarian:bridge", voice=voice, now=now, cites=[x["id"], a, b])
        if id:
            made.append(id)
    return made


# Reflection (a budgeted task) -------------------------------------------------------------------------------------------

def _activation(mind, node, now):
    return sum(lucy_mind.decayed(a, t, now) for a, t in mind.db.execute("SELECT a, t FROM activation WHERE node=?", (node,)))


def _pending(mind, now):
    """[(idea id, importance)] for open ideas not yet reflected on; importance: the activation, summed over the voices,
    of the idea or of the most active node it is about."""
    out = []
    for id, meta in mind.db.execute("SELECT 'memory:'||id, meta FROM graph.ideas WHERE json_extract(meta, '$.by') IS NOT NULL AND "
                                    "state='live' AND kind!='composite'").fetchall():
        meta = json.loads(meta or "{}")
        if meta.get("status") == "open" and not meta.get("reflected"):
            about = [r[0] for r in mind.db.execute("SELECT dst FROM edges WHERE src=? AND valid_to IS NULL LIMIT 20", (id,))]
            out.append((id, max(_activation(mind, n, now) for n in [id]+about)))
    return out


def _signature(mind, now):
    ids = sorted({x["id"] for v in lucy_mind.VOICES for x in mind.active(v, now=now)})
    return _hash(*ids) if ids else None


def listener(db, now) -> bool:
    """Someone to talk to (doc 51 mechanism 10): the owner or a voice spoke within mind.reflect_listener_minutes."""
    return bool(db.execute("SELECT 1 FROM journal WHERE at>=? AND at<=? AND source IN ('user', 'lucy-claude') LIMIT 1",
                           (now-float(setting("reflect_listener_minutes"))*60, now)).fetchone())


def want_reflection(mind, idle=False, now=None) -> bool:
    now = mind.clock() if now is None else now
    pending = _pending(mind, now)
    if (len(pending) >= int(setting("reflect_queue")) or (pending and sum(a for _, a in pending) >= float(setting("reflect_importance")))) \
            and (idle or listener(mind.state(), now)):   # new ideas and a listener; an idle batch needs none
        return True
    if not idle:
        return False
    sig = _signature(mind, now)
    return bool(pending) or (sig is not None and sig != _meta(mind.db, LAST))


def subgraph(mind, now=None) -> tuple:
    """The working subgraph for mind_reflect: open ideas first, then the voices' working sets by activation (at most
    mind.reflect_nodes), with the open edges among them; trimmed to mind.reflect_bytes (edges first)."""
    now = mind.clock() if now is None else now
    ws = sorted((x for v in lucy_mind.VOICES for x in mind.active(v, now=now)), key=lambda x: -x["a"])
    ids = list(dict.fromkeys([i for i, _ in _pending(mind, now)]+[x["id"] for x in ws]))[:int(setting("reflect_nodes"))]
    cap = int(setting("line_chars"))
    nodes = [{"id": r[0], "kind": r[1], "label": (r[2] or "")[:cap]} for i in ids
             for r in mind.db.execute("SELECT id, kind, label FROM nodes WHERE id=?", (i,))]
    keep = {n["id"] for n in nodes}
    edges = [{"src": s, "rel": rel or kind, "dst": d, "status": st or ""} for i in keep for s, d, kind, rel, st in
             mind.db.execute("SELECT src, dst, kind, rel, status FROM edges WHERE src=? AND valid_to IS NULL", (i,))
             if d in keep]
    most = int(setting("reflect_bytes"))
    while (edges or nodes) and len(json.dumps({"nodes": nodes, "edges": edges}).encode()) > most:
        if edges:
            edges.pop()
        else:
            nodes.pop()
    return lucy_store.mask(nodes), lucy_store.mask(edges)


def queue_reflection(mind, db=None, idle=False, now=None) -> str | None:
    """Queue one mind_reflect run when want_reflection holds; None when paused, over today's cap, one is open, the
    task is not runnable, or there is nothing to reflect on. Marks the open ideas it sends as reflected."""
    import lucytop.plane.tasks as lucy_tasks
    db = mind.state() if db is None else db
    now = mind.clock() if now is None else now
    if not _ready(db, REFLECT, "reflections_per_day", now) or not want_reflection(mind, idle, now):
        return None
    pending = [i for i, _ in _pending(mind, now)]
    nodes, edges = subgraph(mind, now)
    if not nodes:
        return None
    run = lucy_tasks.queue(db, REFLECT, "mind", now, input={"nodes": nodes, "edges": edges},
                           meta={"ids": [n["id"] for n in nodes]})
    if run:
        import lucytop.knowledge.ideas as lucy_ideas
        for i in pending:
            lucy_ideas.mark(mind, i, src="librarian:reflect", reflected=now)
        with mind.db:
            _set(mind.db, LAST, _signature(mind, now))
    return run


def rejected_citations(mind) -> int:
    return int(_meta(mind.db, REJECTED, 0) or 0)


def _open(db):
    return lucy_mind.Mind(db=lucy_mind.connect(), state=db)


def accept_reflection(body, mind=None, run=None, now=None) -> str | None:
    """Write a valid reflection (see the module doc), or return why it is rejected with nothing written."""
    if mind is None:
        with lucy_store.connect() as db:
            own = _open(db)
            try:
                return accept_reflection(body, own, run, now)
            finally:
                own.close()
    now = mind.clock() if now is None else now
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list):
        return "items must be a list"
    if len(items) > MAX_ITEMS:
        return f"more than {MAX_ITEMS} items"
    plan, unknown = [], []
    for i, it in enumerate(items):
        if not isinstance(it, dict) or it.get("kind") not in ITEM_KINDS:
            return f"items[{i}]: kind must be one of {', '.join(ITEM_KINDS)}"
        label = mask(it.get("label") or "").strip()[:LABEL_CHARS]
        links = it.get("edges")
        if not label:
            return f"items[{i}]: empty label"
        if not isinstance(links, list) or not links:
            return f"items[{i}] cites no node"
        cites = []
        for l in links:
            if not isinstance(l, dict) or l.get("rel") not in RELS:
                return f"items[{i}]: rel must be one of {', '.join(RELS)}"
            to = mask(l.get("to") or "")
            if not mind.db.execute("SELECT 1 FROM nodes WHERE id=?", (to,)).fetchone():
                unknown.append(to)
            cites.append((l["rel"], to))
        plan.append((it["kind"], label, mask(it.get("text") or "").strip()[:TEXT_CHARS], cites))
    if unknown:
        with mind.db:
            _set(mind.db, REJECTED, rejected_citations(mind)+1)
        return "unknown ids cited: "+", ".join(sorted(set(unknown))[:5])
    import lucytop.knowledge.ideas as lucy_ideas
    for kind, label, text, cites in plan:   # one that isn't readable by itself is left out: it was asked for as one claim
        ties = [(RELS[rel], to) for rel, to in cites]
        if kind == "concept":
            _concept(mind, f"concept {label.casefold()}", label, text, ties, f"task:{REFLECT}", now, run)
        else:
            said, more = (label, text) if lucy_policy.refusal(text, about=["?"], source=["?"]) else (text, "")   # its sentence, else its name
            lucy_ideas.offer(mind, said, by="reflection", about=ties, src="librarian:reflect", confidence=float(setting("default_conf")), now=now,
                             cites=[to for _, to in cites], origin=f"task:{REFLECT}", **({"text": more} if more else {}), **({"run": run} if run else {}))
    return None


def _concept(mind, key, label, text, ties, origin, now, run=None):
    """What several things have in common, as a group: named in words, about (or made of) each."""
    import lucytop.knowledge.ideas as lucy_ideas
    return lucy_ideas.offer(mind, f"{label}: {text}" if text else lucy_ideas.words("concept", label=label, n=len(ties)), by="label", kind="composite",
                            about=ties, src="librarian:reflect", confidence=float(setting("default_conf")), key=key, now=now,
                            cites=[to for _, to in ties], origin=origin, label=label, **({"run": run} if run else {}))


def accept(db, run, body, got):
    """The task runner's handler for a valid mind_reflect output (plane/tasks.py AFTER)."""
    mind = _open(db)
    try:
        return accept_reflection(body, mind, run.get("id"))
    finally:
        mind.close()


# Concept labels ---------------------------------------------------------------------------------------------------------

def propagate(db, rounds=None) -> dict:
    """Label propagation (no model) from the memory clusters as clamped seeds: an active memory outside every cluster
    takes, for at most mind.label_rounds rounds, the label most common among its linked active memories that have one
    (ties: the smallest); one no label reaches keeps its own id. Returns {label: sorted members}."""
    active = {r[0] for r in db.execute("SELECT id FROM memories WHERE status='active'")}
    seeds, adj = {}, {}
    for cid, c in sorted(lucy_memory.clusters(db).items()):
        for m in c["members"]:
            if m in active:
                seeds.setdefault(m, cid)
    for s, d in db.execute("SELECT src, dst FROM memory_links"):
        if s in active and d in active and s != d:
            adj.setdefault(s, set()).add(d)
            adj.setdefault(d, set()).add(s)
    label = dict(seeds)
    free = sorted(n for n in adj if n not in seeds)
    for _ in range(int(setting("label_rounds") if rounds is None else rounds)):
        changed = False
        for n in free:
            counts = Counter(label[x] for x in adj[n] if x in label)
            if not counts:
                continue
            best = max(counts.values())
            pick = min(k for k, v in counts.items() if v == best)
            if label.get(n) != pick:
                label[n], changed = pick, True
        if not changed:
            break
    for n in free:
        label.setdefault(n, n)
    groups = {}
    for n, l in label.items():
        groups.setdefault(l, []).append(n)
    return {l: sorted(ms) for l, ms in groups.items()}


def labels(db, now=None) -> list:
    """Queue one mind_label run for the first new or changed group of at least mind.label_min memories; returns
    [group] when queued, else []. One run at a time, never while paused, at most mind.labels_per_day a day."""
    import lucytop.plane.tasks as lucy_tasks
    now = time.time() if now is None else now
    if not _ready(db, LABEL, "labels_per_day", now):
        return []
    groups = propagate(db)
    seen = {k: v for k, v in (lucy_memory._meta(db, LABELLED, {}) or {}).items() if k in groups}
    for g in sorted(groups):
        members, sig = groups[g], _hash(*groups[g])
        if len(members) < int(setting("label_min")) or seen.get(g) == sig:
            continue
        texts = [{"id": r["id"], "text": r["text"]} for m in members[:int(setting("label_members"))]
                 if (r := lucy_memory.get(db, m)) is not None]
        run = lucy_tasks.queue(db, LABEL, "dream", now, input={"members": texts}, meta={"cluster": g, "members": members})
        if not run:
            return []
        with db:
            lucy_memory._set_meta(db, LABELLED, {**seen, g: sig})
        return [g]
    return []


def accept_label(db, run, body, got, mind=None, now=None):
    """The task runner's handler for a valid mind_label output: the group's concept node (concept:cluster:<group>) and
    tied to its active members (at most mind.label_members). Returns a reason or None."""
    meta = ((run.get("input") or {}).get("meta") or {})
    group, members = meta.get("cluster"), [m for m in meta.get("members") or [] if isinstance(m, str)]
    label = mask(body.get("label") or "").strip()[:LABEL_CHARS]
    if not group or not label:
        return "no group or no label"
    active = [m for m in members if (r := lucy_memory.get(db, m)) is not None and r["status"] == "active"]
    if not active:
        return "the group's memories are gone"
    own = mind is None
    mind = _open(db) if own else mind
    try:
        now = mind.clock() if now is None else now
        summary = mask(body.get("summary") or "").strip()[:TEXT_CHARS]
        id = _concept(mind, f"cluster {group}", label, summary, [("about", "memory:"+m) for m in active[:int(setting("label_members"))]],
                      f"task:{LABEL}", now, run.get("id"))
        if id is None:
            return "the label can't be read by itself"
        return None
    finally:
        if own:
            mind.close()
