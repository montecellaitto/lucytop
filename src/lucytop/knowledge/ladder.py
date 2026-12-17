"""Cheapest answer first. Query-local adjacency contains only visible, live ideas."""
import json
import sqlite3
import time
from collections import deque
from contextlib import closing


from lucytop.core import config
from lucytop.knowledge import recall, stacks
from lucytop.plane import store
from lucytop.storage.log import Log

TIMES = deque(maxlen=256)
MEMORY = "memory:"


def context(voice=None):
    from lucytop.knowledge import mind
    db = mind.read_only(wait=.01)
    if db is None:
        return []
    with closing(db):
        voices = [voice] if voice in mind.VOICES else mind.VOICES
        out = []
        for who in voices:
            focus = mind.Mind.now_of(mind.Reader(db), who)
            if focus and str(focus.get("ref")).startswith(MEMORY):
                out.append(focus["ref"])
            out.extend(row[0] for row in db.execute("SELECT node FROM activation WHERE voice=? AND node LIKE 'memory:%' "
                       "ORDER BY a DESC LIMIT ?", (who, int(config.get("mind.working_set")))))
        return list(dict.fromkeys(out))


def visible(row, local):
    if row["state"] == "superseded":
        return False
    hints = json.loads(row["meta"]).get("hints") or {}
    if hints.get("forgotten"):
        return False
    sources = [s.get("locator") for s in json.loads(row["source"])]
    return local or stacks.cloud_ok({"kind": "memory", "local_only": row["local_only"], "hints": hints, "sources": sources})


def walk(db, seeds, local=False, spread=False):
    """Discover up to reach hops, then iterate on those edges in RAM. Dangling mass restarts at the seeds."""
    import numpy as np
    start = time.monotonic()
    opts = config.get("knowledge.walk")
    reach = 1 if spread else min(3, int(opts["reach"]))
    damping = float(opts["damping"])
    paths, current = {}, {}
    for key, value in seeds.items():
        current[key] = value
        paths[key] = [key]
    edges = []
    for _ in range(reach):
        if not current:
            break
        frontier = {}
        for a in current:
            for row in db.execute("SELECT l.type,l.weight,l.confidence,i.id,i.state,i.local_only,i.meta,i.source "
                                  "FROM graph.links l JOIN graph.ideas i ON i.id=l.dst "
                                  "WHERE l.src=? AND l.valid_to IS NULL AND i.state='live'", (a,)):
                if not visible(row, local):
                    continue
                b, kind = row["id"], row["type"]
                weight = float(opts["types"].get(kind, 1))*row["weight"]*row["confidence"]
                if weight <= 0:
                    continue
                edges.append((a, b, weight))
                if b not in paths:
                    paths[b] = [*paths[a], kind, b]
                    frontier[b] = True
        current = frontier
    if not edges:
        return {}
    ix = {key: i for i, key in enumerate(paths)}
    src = np.array([ix[a] for a,b,w in edges])
    dst = np.array([ix[b] for a,b,w in edges])
    w = np.array([w for a,b,w in edges])
    w /= np.maximum(1, np.bincount(src, weights=w)[src])
    p = np.array([seeds.get(key, 0.) for key in paths], dtype=float)
    p /= p.sum()
    rank = p
    for _ in range(1 if spread else 20):
        moved = np.bincount(dst, weights=damping*w*rank[src], minlength=len(p))
        rank = moved + (1-moved.sum())*p
    TIMES.append(1000*(time.monotonic()-start))
    return {key: (float(rank[i]), paths[key]) for key,i in ix.items() if rank[i] > 0}


def _origin(h, rung, source, ids=(), path=None, raw=None):
    h["origin"] = {"store": source, "rung": rung, "source": h.get("sources") or [h["ref"]], "log": list(ids)}
    h["path"] = path or [h["ref"]]
    h["raw"] = raw or [h["text"]]
    return h


def stamp(hits):
    for h in hits:
        if "origin" not in h:
            rung = "vectors" if h["why"].split()[0] in ("meaning", "both") else "words"
            if h.get("journal") or h["kind"] == "episode":
                _origin(h, "walk" if h.get("path") else rung, "journal", path=h.get("path"))
                if intake := h.pop("intake", None):
                    h["origin"].update(intake)
            else:
                _origin(h, rung, "stacks" if h["kind"] == stacks.HIT_KIND else "knowledge")
    return hits


def _idea(db, id, local, since):
    row = db.execute("SELECT * FROM graph.ideas WHERE id=?", (id,)).fetchone()
    if not row or not visible(row, local) or (since is not None and row["created"] < since):
        return None
    return row


def _hit(db, row, score, rung, path=None):
    key = MEMORY+row["id"]
    hit = recall._memories([key], db).get(key)
    if hit is None or hit.get("hidden"):
        return None
    h = recall._out(hit, score, rung)
    h["strength"] = "strong" if rung == "exact" else "weak" if rung == "walk" else "keywords"
    _cite(row, h, rung, path)
    if path:
        for a, kind, b in zip(path[::2], path[1::2], path[2::2]):
            edge = db.execute("SELECT bus_id FROM graph.links WHERE src=? AND dst=? AND type=? AND valid_to IS NULL",
                              (a, b, kind)).fetchone()
            if edge:
                h["origin"]["log"].append(edge[0])
    return h


def _cite(row, h, rung, path=None):
    if row["local_only"]:
        h["local_only"] = True
    h["sources"] = [s["locator"] for s in json.loads(row["source"]) if s.get("locator")]
    ids = list(dict.fromkeys([row["bus_first"], row["bus_last"]]))
    if row["words"] and row["cause"]:
        ids.insert(0, row["cause"])
    _origin(h, rung, "graph", ids, path, [recall.mask(row["words"] or row["text"])])
    if via := json.loads(row["meta"]).get("via"):
        h["origin"]["via"] = via
        h["path"] = [*h["path"], "via", *h["sources"]]
    return h


def _conversation(db, log, conversation):
    from lucytop.plane import bus
    from lucytop.storage import message, relay

    limit = int(config.get("knowledge.recall_candidates"))
    # Snapshot the cursor first. A concurrent relay can then give us duplicates, never a gap.
    cursor = log.cursor(store._get_meta(db, relay.STORE))
    yield from log.query(conversation=conversation, limit=limit)
    for event in bus._select(db, "id>?", [cursor[1] if cursor else 0], ["stream.lucy", "stream.luke"], "DESC", limit):
        body = event["payload"]
        if not isinstance(body, dict) or not body.get("journal"):
            continue
        kind, fields = message.of(event["topic"], event["source"], event.get("envelope"))
        thread = body.get("thread")
        key = str(thread["id"]) if isinstance(thread, dict) and thread.get("id") else fields.get("conversation")
        if key == conversation:
            yield {**fields, "kind": kind, "topic": event["topic"], "body": body, "outbox": event["id"]}


def follow(db, via):
    """Resolve the prefix ending at the selected hop. Trust stored evidence only, never supplied words."""
    from lucytop.knowledge.mind.api import Refused
    if not isinstance(via, list) or not via or len(via) > 50 or not all(isinstance(i, str) for i in via):
        raise Refused("via needs an ordered list of idea ids within the lineage limit")
    ids = [i.removeprefix(MEMORY).removeprefix("idea:") for i in via]
    rows = [_idea(db, i, False, None) for i in ids]
    if any(not r or r["state"] != "live" for r in rows):
        raise Refused("a hop is unavailable")
    selected = rows[-1]
    log = Log(wait=.01)
    first = selected["bus_first"]
    events = log.query(since_id=first-1, until_id=first)
    conversation = events[0]["conversation"] if events else None
    heard, words = [], [r["text"] for r in reversed(rows)]
    cues = set().union(*(recall.terms(w) for w in words))
    if conversation:
        seen = set()
        for m in _conversation(db, log, conversation):
            if m.get("local_only") or m["src"] == selected["author"]:
                continue
            body = m["body"]
            if m["kind"] == "idea.form" and m["src"] in ("session:lucy", "session:luke"):
                other = _idea(db, body.get("id"), False, None)
                if not other or other["id"] in ids or other["state"] != "live":
                    continue
                text, voice, ref = other["text"], m["src"].split(":")[1], MEMORY+other["id"]
            elif m["topic"] in ("stream.lucy", "stream.luke") and body.get("text"):
                text, voice = body["text"], m["topic"].split(".")[1]
                ref = f"journal:{body['journal']}" if body.get("journal") else f"log:{m['id']}"
                if body.get("from") or body.get("local_only") or not stacks.cloud_ok({**body, "source": text}):
                    continue
            else:
                continue
            terms = recall.terms(text)
            if cues.intersection(terms) and selected["author"] != "session:"+voice:
                if ref in seen:
                    continue
                seen.add(ref)
                origin = {"log": m["id"]} if "id" in m else {"outbox": m["outbox"]}
                heard.append({"voice": voice, **origin, "ref": ref})
                words.append(" ".join(t for t in terms if t not in cues))
    return rows, heard, words


def exact(kdb, query, kinds, since, local, k):
    if kdb is not None and local and query.startswith("/") and (not kinds or "file" in kinds):
        from lucytop.knowledge.fingerprint import cached
        hit = cached(kdb, query)
        if hit:
            text, bus = hit
            return [_origin(dict(id="file:"+query, kind="file", ref=query, title=query, text=text[:int(recall.setting("hit_chars"))],
                                 hard=True, local_only=True, why="exact", score=1., strength="strong"), "exact", "fingerprint", [bus])]
    if (kinds and "memory" not in kinds) or not store.path().is_file():
        return []
    db = recall._state_db()
    if db is None:
        return []
    with closing(db):
        ids = [query.removeprefix(MEMORY).removeprefix("idea:")]
        ids += [r[0] for r in db.execute("SELECT idea FROM graph.refs WHERE target=? LIMIT ?", (query,k))]
        return [h for id in dict.fromkeys(ids) if (row := _idea(db, id, local, since)) and (h := _hit(db, row, 1., "exact"))][:k]


def words(query, n, local):
    """Search the durable segments too. Treat the old words only as pointers to the current claim."""
    out = []
    for message in Log(wait=.01).query(text=query, limit=n):
        if message["kind"] in ("idea.form", "idea.revise") and (local or not message["local_only"]):
            body = message["body"]
            if body.get("id") and query.casefold() in str(body.get("claim") or "").casefold():
                out.append(MEMORY+body["id"])
    return list(dict.fromkeys(out))


def episodes(ranked):
    """Two hops through provenance only. A matching action and another matching line support the best line."""
    groups = {}
    for i, (_, h, _) in enumerate(ranked):
        if h.get("episode") and h.get("journal") and h["kind"] in ("act", "line") and not h.get("local_only"):
            groups.setdefault(h["episode"], []).append(i)
    cfg = config.get("knowledge.walk")
    if cfg["reach"] < 2:
        return ranked
    top = ranked[0][0] if ranked else 0.
    for episode, group in groups.items():
        lines = [i for i in group if ranked[i][1]["kind"] == "line"]
        acts = [i for i in group if ranked[i][1]["kind"] == "act"]
        if len(lines) < 2 or not acts:
            continue
        best = lines[0]
        score, hit, why = ranked[best]
        support = sum(ranked[i][0] for i in group if i != best)/(len(group)-1)**.5
        bonus = cfg["weight"]*cfg["damping"]**2*min(support, top)
        if 0 not in group:   # keep an independent direct answer first
            bonus = min(bonus, top-score)
        if bonus > 0:
            hit["trail"] = [ranked[acts[0]][1]["id"], "part_of", f"episode:{episode}", "contains", hit["id"]]
            ranked[best] = (score+bonus, hit, why)
    return sorted(ranked, key=lambda r: -r[0])


def diverse(hits, k):
    """Maximal marginal relevance on content words, preserving the strongest result."""
    if len(hits) < 2:
        return hits
    penalty = float(config.get("knowledge.walk.diversity"))*hits[0]["score"]
    pool = [(h, set(recall.terms(h["text"], 80))) for h in hits]
    chosen, overlap = [], {}
    while pool and len(chosen) < k:
        i = max(range(len(pool)), key=lambda j: pool[j][0]["score"]-penalty*overlap.get(pool[j][0]["id"], 0))
        hit, words = pool.pop(i)
        hit["score"] = round(hit["score"]-penalty*overlap.get(hit["id"], 0), 6)
        chosen.append(hit)
        for other, tokens in pool:
            key = other["id"]
            overlap[key] = max(overlap.get(key, 0), len(words & tokens)/max(1, len(words | tokens)))
    return chosen


def extend(hits, voice, local, since, k, related=(), spread=False):
    db = recall._state_db()
    if db is None:
        return stamp(hits[:k])
    with closing(db):
        direct, seeds, out = {}, {}, []
        for h in hits:
            if h["id"].startswith(MEMORY):
                key = h["id"][len(MEMORY):]
                row = _idea(db, key, local, since)
                if row is None:
                    continue
                _cite(row, h, "words" if h["why"].startswith("keywords") else "vectors")
                direct[key] = h
                if row["state"] == "live":
                    seeds[key] = max(h["score"], 1e-9)
            out.append(h)
        if not out:
            return []
        high = max(h["score"] for h in out)
        cfg = config.get("knowledge.walk")
        related = list(related)
        if voice:
            for key in context(voice):
                related.append((key, cfg["attention"]))
        for key, weight in related:
            id = key.removeprefix(MEMORY)
            row = _idea(db, id, local, since)
            if row and row["state"] == "live":
                seeds[id] = seeds.get(id, 0)+weight*high
        ranks = walk(db, seeds, local, spread)
        peak = max((r[0] for r in ranks.values()), default=1)
        for id, (rank, path) in sorted(ranks.items(), key=lambda pair: -pair[1][0]):
            bonus = high*cfg["weight"]*rank/peak
            if id in direct:
                direct[id]["score"] += bonus
            elif len(out) < len(hits)+k and (row := _idea(db, id, local, since)):
                if h := _hit(db, row, bonus, "walk", path):
                    out.append(h)
        ordered = sorted(out, key=lambda h: -h["score"])
        return stamp(diverse(ordered, k) if ranks else ordered[:k])
