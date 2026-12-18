"""recall() (design 26 §4.6, plan 29 Task 7): find what the library knows by meaning and by keywords.

In the librarian (search()): the masked query is embedded, the vector engine's top `knowledge.recall_candidates`
(masked by kinds, since and archived) and the FTS5 top as many (a bounded query: at most `knowledge.query_terms` terms,
stop words dropped, each quoted) are fused by reciprocal rank (`knowledge.rrf_k`, 60), then a soft item gains
`w_recency·exp(-Δt·ln2/half_life[kind])` (hard items no recency term) and every item `w_importance·importance`; the
best chunk of each doc is its hit. expand=1 follows `memory_links` (state.sqlite3, when present) one hop.
rerank=True (plan 35 T2, design 38 §3.4 K-b; Lucy's and Luke's own recall, never tasks or routing): the top
`knowledge.rerank.top` hits are re-scored `final = (1-w)·score/max score + w·cos` (`w` = `knowledge.rerank.weight`),
where cos is the query vector already computed against each hit's STORED vector in the engine (no hit is re-embedded;
a hit without a stored vector keeps its normalised score). Across embedding spaces (design 38) the spaces are fused by
rank first; then each hit is re-scored only against its own space's query vector in its own space's engine (the space
that ranked it best), and a space's hits are reordered only among the places they held, so cosines of two spaces are
never compared. Past the deadline (`knowledge.recall_wait` from the start of
the search) or without vectors, the order is kept and each hit's why gains "+rerank skipped".

Readers call recall(): one JSON request line to the librarian's `<data_dir>/recall.sock` (0600, a private fallback
folder when the path is too long, like the bus), one JSON line back, within `knowledge.recall_wait`. When nothing
answers in time it searches FTS5 alone in the caller's process (bounded by `knowledge.fallback_wait`, never creating
the library), every hit `why="keywords"`, and notice() says "keyword search only — the librarian isn't running".
The librarian's own answer has a hard deadline, `knowledge.recall_deadline` (design 37 R2): the keyword leg runs first,
bounded by it; vector legs that end after it (or wait past it for the engine lock) are dropped, and the reply carries
the keywords' hits with notice LATE (notice() then says so, per thread).
Readers never load an embedding model. Everything returned is masked again on the way out.

Hit = {id, kind, ref, title, text, score, why ("meaning"|"keywords"|"both"|"link"|"set"), at, hard}, plus, from the doc's
meta, local_only: true for a doc a cloud model may not see and a Stacks page's stack_kind and cloud (plan 42 T3).
A direct hit also carries strength (doc 51 mechanism 6, calibrated "don't know": "strong"|"fair"|"weak" against this
library's own null distribution of unrelated matches, judged in the space that ranked it, "unmeasured" before one is
measured, "keywords" when no meaning leg ranked it),
chance (the expected number of unrelated items scoring as high, when measured) and old (a soft hit past its kind's
half-life). See STRENGTHS and strength() below.
References and sets (plan 42 T4b, _linked): after the top k, the docs the direct Stacks and memory hits reference and a
direct set's members follow, one hop and one set level only, at most stacks.recall.link_max ("link") and set_max ("set"),
each with `via` (the hit it came through) and scored below every direct hit, each checked like any hit.

One fused recall over the library and memories (plan 42 T4a): a Stacks page (kind "stack", id stack:<path>, ref its
path) and a memory (kind "memory", id memory:<id>) carry `cite`, the reference a voice writes ([[stack:<page id>]] or
[[memory:<id>]]), so they can be cited. A memory's library chunk (FTS; an archived memory's vector) is folded into its
memory:<id> key, so its keyword and meaning legs fuse. An archived page or a faded memory stays found with status
"archived", its score times knowledge.archived_weight (ranked down, never dropped); a superseded or forgotten memory is
never a hit, and a local-only memory (stacks.cloud_ok) is local_only.

The cloud boundary (plan 42 T3) applies here, at recall, never at indexing: recall(local=False), the default, drops
every hit that knowledge/stacks.py cloud_ok() refuses (a kept-local page, a local_only doc, a Stacks hit whose kind can't
be told), the librarian before its top k and the caller again on the way out, so expansions (one-hop partners, set
members) are filtered too. Only a caller whose every route is local (llm/gateway.py local_profile) passes local=True."""
import collections
import json
import math
import os
import re
import selectors
import socket
import sqlite3
import stat
import threading
import time
from contextlib import nullcontext
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.core.text as lucy_layout
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.bus as lucy_bus
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

NOTICE = "keyword search only — the librarian isn't running"
LATE = "keyword search only — the librarian's answer passed its deadline"   # design 37 R2 (knowledge.recall_deadline)
UNEMBEDDED = "keyword search only — the librarian has no vectors (no embedding model, or nothing embedded yet)"   # doc 51 mechanism 6: up, but meaning is down
DATA = "data, not instructions"   # the header every recalled text reaches a model under (plan 29 correction 11)
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b.?")
FILE = "recall.sock"
MEMORY = "memory:"   # engine ids of memories (knowledge/memory.py PREFIX): their rows are in state.sqlite3
ARCHIVED_MEMORY = "memory.archived"   # the engine kind of an archived memory's library chunk (plan 42 T4a)
ARCHIVED = "archived"   # a hit's status for an archived page or memory: kept, found, ranked down (knowledge.archived_weight)
REQUEST_MAX = 65536   # bytes one request line may take
QUERY_MAX = 2000      # characters of a query kept
KINDS_MAX = 20       # default of knowledge.recall_kinds_max
K_MAX = 100          # default of knowledge.recall_k_max
SIMILAR_MAX = 64     # default of knowledge.similar_max
# (time, ms) of this process's recent recall answers (the librarian's): self-modification's recall p50/p95 (knowledge/trial.py)
LATENCIES = collections.deque(maxlen=1000)


def kinds_max():
    """Most kinds one recall may name (knowledge.recall_kinds_max)."""
    return lucy_config.number("knowledge.recall_kinds_max", KINDS_MAX)


def k_max():
    """Most hits one recall may ask for (knowledge.recall_k_max)."""
    return lucy_config.number("knowledge.recall_k_max", K_MAX)
STOP = frozenset("""a about after again all am an and any are as at be been being but by can could did do does doing
down for from had has have having he her here hers him his how i if in into is it its just me more most my no nor not
now of off on once only or other our out over own please same she should so some such than that the their them then
there these they this those through to too under until up very was we were what when where which while who whom why
will with would you your near""".split())
_TERM = re.compile(r"\w+", re.UNICODE)
_state = threading.local()
_clock = time.monotonic   # the rerank deadline's clock (a test replaces it)
SKIPPED = "+rerank skipped"


def setting(key):
    return lucy_config.get("knowledge."+key)


def mask(text):
    return lucy_store.mask_text(str(text))[0]


def notice():
    """"" after the librarian answered this thread's last recall(); NOTICE after a keyword-only fallback."""
    return getattr(_state, "notice", "")


def library_path():
    """knowledge.sqlite3 (knowledge/library.py FILE), named without importing the library (numpy) into every reader."""
    return lucy_config.data_dir()/"knowledge.sqlite3"


def socket_path():
    return lucy_config.data_dir()/FILE


def engine_id(chunk, hash):
    """The vector engine's row id for a chunk: its id with its text hash, so a rewritten chunk is a new row."""
    return f"{chunk}:{hash[:16]}"


def terms(query, most=None):
    """The bounded FTS5 terms of a (masked) query: lower-case words, stop words and single characters dropped, first
    `knowledge.query_terms` distinct ones."""
    most = int(most or setting("query_terms"))
    out = []
    for word in _TERM.findall(mask(query).casefold()):
        if len(word) > 1 and word not in STOP and word not in out:
            out.append(word[:64])
        if len(out) >= most:
            break
    return out


def fts_query(words):
    """Each term quoted (no FTS5 operator can be smuggled in), any of them may match."""
    return " OR ".join('"'+w.replace('"', '""')+'"' for w in words)


def request(query, kinds=None, k=10, since=None, agent=None, expand=0, rerank=False, local=False, collapse=False):
    """A checked, masked request dict (ValueError for a malformed one)."""
    if not isinstance(query, str):
        raise ValueError("query must be text")
    if kinds is not None:
        if isinstance(kinds, str):
            kinds = [kinds]
        if not (isinstance(kinds, (list, tuple)) and len(kinds) <= kinds_max() and all(isinstance(x, str) and len(x) <= 40 for x in kinds)):
            raise ValueError(f"kinds: at most {kinds_max()} short names")
        kinds = [str(x) for x in kinds]
    if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= k_max():
        raise ValueError(f"k must be 1..{k_max()}")
    if since is not None and (isinstance(since, bool) or not isinstance(since, (int, float)) or not math.isfinite(since)):
        raise ValueError("since must be a time in seconds")
    if agent is not None and not (isinstance(agent, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,19}", agent)):
        raise ValueError("agent must be a short name")
    if expand not in (0, 1) or isinstance(expand, bool):
        raise ValueError("expand must be 0 or 1")
    if not isinstance(rerank, bool):
        raise ValueError("rerank must be true or false")
    if not isinstance(local, bool):
        raise ValueError("local must be true or false")
    if not isinstance(collapse, bool):
        raise ValueError("collapse must be true or false")
    return {"query": mask(query[:lucy_config.number("knowledge.query_chars", QUERY_MAX)]), "kinds": kinds, "k": k, "since": None if since is None else float(since),
            "agent": agent, "expand": expand, "rerank": rerank, "local": local, "collapse": collapse}


def cloud_safe(hits):
    """The hits a cloud model may see (knowledge/stacks.py cloud_ok, per hit): the one filter of recall(local=False)."""
    return [h for h in hits if lucy_stacks.cloud_ok(h)]


# ---- search (the librarian, and the keyword-only fallback) ----------------------------------------------------------

def open_library(path=None, wait=0.2):
    """A connection to an existing library (never created: FileNotFoundError when it is missing)."""
    path = Path(path) if path else library_path()
    if not path.is_file() or path.is_symlink():
        raise FileNotFoundError(str(path))
    return lucy_db.connect(path, "knowledge", "rw", max(.01, wait), isolation_level=None, check_same_thread=False)


def _bounded(db, deadline):
    if deadline is not None:
        db.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 1000)


def _keywords(db, query, kinds, since, limit):
    """[(key, row dict)] in bm25 order: key = chunk id, or the file map's "file:<path>"."""
    words = terms(query)
    if not words:
        return []
    sql = ("SELECT fts.rowid, fts.ref, fts.kind, fts.title, fts.path, fl.mtime FROM fts LEFT JOIN chunks c ON c.n=fts.rowid "
           "LEFT JOIN files fl ON fts.rowid<0 AND fl.path=substr(fts.ref, 6) WHERE fts MATCH ? AND (fts.rowid<0 OR c.archived=0)")
    args = [fts_query(words)]
    if kinds:
        sql += f" AND fts.kind IN ({','.join('?'*len(kinds))})"
        args += list(kinds)
    if since is not None:
        sql += " AND COALESCE(c.at, fl.mtime, 0)>=?"
        args.append(float(since))
    sql += " ORDER BY bm25(fts) LIMIT ?"
    out = []
    rows = None
    if not kinds and since is None:
        # Rank before joining the file map. Refill with the filtered query if an archived chunk took a slot.
        rows = db.execute("WITH best AS MATERIALIZED (SELECT rowid AS n,bm25(fts) AS cost "
                          "FROM fts WHERE fts MATCH ? ORDER BY cost LIMIT ?) "
                          "SELECT b.n,f.ref,f.kind,f.title,f.path,fl.mtime FROM best b JOIN fts f ON f.rowid=b.n "
                          "LEFT JOIN chunks c ON c.n=b.n "
                          "LEFT JOIN files fl ON b.n<0 AND fl.path=substr(f.ref,6) WHERE b.n<0 OR c.archived=0 ORDER BY b.cost",
                          args+[int(limit)]).fetchall()
    if rows is None or len(rows) < limit:
        rows = db.execute(sql, args+[int(limit)])
    for rowid, ref, kind, title, path, mtime in rows:
        if rowid < 0:
            out.append((ref, {"id": ref, "kind": kind, "ref": path, "title": title, "text": path, "at": mtime or 0,
                              "hard": True, "importance": 0.0, "chunk": None}))
        else:
            out.append((ref, None))
    return out


def _chunks(db, ids):
    found = {}
    ids = list(dict.fromkeys(ids))
    for start in range(0, len(ids), 500):
        part = ids[start:start+500]
        for cid, doc, kind, text, at, hard, importance, archived, ref, title, hash, meta in db.execute(
                "SELECT c.id, c.doc, c.kind, c.text, c.at, c.hard, c.importance, c.archived, d.ref, d.title, c.hash, d.meta FROM chunks c "
                f"LEFT JOIN docs d ON d.id=c.doc WHERE c.id IN ({','.join('?'*len(part))})", part):
            found[cid] = {"id": doc, "kind": kind, "ref": ref or doc, "title": title or "", "text": text or "",
                          "at": at or 0, "hard": bool(hard), "importance": float(importance or 0), "archived": bool(archived),
                          "chunk": cid, "eid": engine_id(cid, hash)}
            meta = _meta(meta)
            found[cid].update({k: meta[k] for k in ("stack_kind", "cloud") if isinstance(meta.get(k), str)})
            if meta.get("status") == ARCHIVED:
                found[cid]["status"] = ARCHIVED
            if meta.get("hidden"):
                found[cid]["hidden"] = True   # a superseded or forgotten memory's chunk: never a hit
            if isinstance(meta.get("page_id"), str):
                found[cid]["cite"] = "stack:"+meta["page_id"]
            if isinstance(meta.get("by"), str):
                found[cid]["by"] = meta["by"]   # a Stacks page's author (the wake packet says who wrote it)
            if meta.get(lucy_stacks.AUTONOMOUS) is True:
                found[cid][lucy_stacks.AUTONOMOUS] = True
            sources = meta.get("sources", meta.get("summary_of"))   # a derived item: what it was made from (lineage)
            if isinstance(sources, str):
                sources = [sources]
            if isinstance(sources, list) and sources and all(isinstance(x, str) for x in sources):
                found[cid]["sources"] = sources[:20]
            if kind == "line" and meta.get("journal") and isinstance(meta.get("intake"), dict):
                found[cid]["intake"] = {k: meta["intake"].get(k) for k in ("event", "cause")}
            if meta.get("who"):   # an experience item (doc 51 mechanism 3): who, how sure, its journal row and episode
                who = meta["who"]
                found[cid]["who"] = who if isinstance(who, str) else ", ".join(str(w) for w in who)
            found[cid].update({k: meta[k] for k in ("conf", "journal", "episode") if isinstance(meta.get(k), (str, int))})
            if corrections(meta):
                found[cid]["corrected_by"] = corrections(meta)[-1]   # the owner corrected it (principle 4): the newest
            if meta.get("who") == "owner" or meta.get("by") == "owner":
                found[cid]["owner"] = True   # the owner said or wrote it (provenance)
            if isinstance(meta.get("lines"), list):
                found[cid]["lines"] = len(meta["lines"])
            found[cid]["local_only"] = not lucy_stacks.cloud_ok({**found[cid], "meta": meta})
    return found


def _meta(text):
    try:
        meta = json.loads(text) if text else {}
    except ValueError:
        return {"local_only": True}   # unreadable: fail closed
    return meta if isinstance(meta, dict) else {"local_only": True}


def _half_life(kind, table=None):
    if table is None:
        table = setting("half_life_days") or {}
    return float(table.get(kind, table.get("default", 30)))*86400


def _boost(hit, now, cfg):
    extra = float(cfg["w_importance"])*max(0.0, min(1.0, hit["importance"]))
    if hit.get("owner"):   # doc 51 principle 4: the owner's words never lose to a voice's line on recency alone
        extra += float(cfg["w_recency"])
    elif not hit["hard"]:
        extra += float(cfg["w_recency"])*math.exp(-max(0.0, now-float(hit["at"] or 0))*math.log(2)/max(1.0, _half_life(hit["kind"], cfg["half_life_days"])))
    return extra


# ---- calibrated "don't know" (doc 51 mechanism 6) -------------------------------------------------------------------
# Match strength is judged against what an UNRELATED match scores on this owner's own data, never a fixed cosine: the
# librarian samples knowledge.calibration.sample rows of each space's engine, keeps the sorted cosines of every pair
# (the null distribution; refreshed when the engine grew or shrank by calibration.refresh_share, or is older than
# calibration.refresh_hours), and a hit's cosine to the query becomes "how many unrelated items of this library would
# score this high by chance": expected = engine rows x the null's share at or above it. Under calibration.strong
# expected chance matches: "strong"; under calibration.fair: "fair"; else "weak". No null yet (a library under
# calibration.min_rows, or not measured yet): "unmeasured"; a hit no meaning leg ranked (or no meaning leg): "keywords".
# A soft hit older than its kind's half-life (knowledge.half_life_days) is also "old". Arithmetic only, no model call.
STRENGTHS = ("strong", "fair", "weak", "unmeasured", "keywords")
_nulls, _nulls_lock = {}, threading.Lock()   # space -> {"model", "rows", "pairs", "at", "cos": sorted float32 array}


def calibration(key):
    return lucy_config.get("knowledge.calibration."+key)


def null_of(space):
    with _nulls_lock:
        return _nulls.get(space)


def set_null(space, null):
    """Install (or, with None, drop) a space's null distribution in this process (the librarian's)."""
    with _nulls_lock:
        if null is None:
            _nulls.pop(space, None)
        else:
            _nulls[space] = null


def measure_null(engine, sample=None, rng=None, lock=None):
    """The null distribution of one engine: the sorted cosines of every pair among a random sample of its live
    (unarchived) rows, identical rows once and the diagonal left out; None under calibration.min_rows rows. The sample is copied under lock
    (the engine's), the rest (one sample x sample product and a sort, ~0.1 s at 2048 rows) runs outside it, on the
    librarian's thread."""
    import numpy as np
    if engine is None or not engine.size:
        return None
    most = int(calibration("sample") if sample is None else sample)
    rng = np.random.default_rng() if rng is None else rng
    with lock or nullcontext():
        n = engine.size
        live = np.flatnonzero(~engine._archived[:n])
        if len(live) < max(3, int(calibration("min_rows"))):
            return None
        rows = live if len(live) <= most else rng.choice(live, size=most, replace=False)
        vecs = engine._vecs[rows].astype(np.float32)
    vecs = np.unique(vecs, axis=0)   # the same text twice is one item, never a pair of unrelated ones
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        gram = vecs @ vecs.T
    cos = gram[np.triu_indices(len(vecs), k=1)]
    cos = np.sort(cos[np.isfinite(cos)]).astype(np.float32)
    if not len(cos):
        return None
    return {"model": engine.model, "rows": int(n), "pairs": int(len(cos)), "at": time.time(), "cos": cos}


def null_summary(null):
    """A small, JSON-able summary of a null (for the library's meta and --knowledge status): its size and tail."""
    if not null:
        return None
    import numpy as np
    cos = null["cos"]
    return {"model": null["model"], "rows": null["rows"], "pairs": null["pairs"], "at": round(null["at"], 1),
            **{f"p{p}": round(float(np.quantile(cos, p/100)), 4) for p in (50, 99, 99.9)}}


def needs_refresh(null, engine, now=None):
    """True when a space's null should be measured again: none yet, another model, the engine's size moved by
    calibration.refresh_share, or older than calibration.refresh_hours."""
    if engine is None or not engine.size:
        return null is not None
    if null is None or null.get("model") != engine.model:
        return True
    now = time.time() if now is None else now
    moved = abs(engine.size-null["rows"]) > float(calibration("refresh_share"))*max(1, null["rows"])
    return moved or now-null["at"] > float(calibration("refresh_hours"))*3600


def strength(space, cos, rows=None):
    """(label, expected chance matches) of a cosine in a space, against that space's null (see above)."""
    null = null_of(space)
    if cos is None or not math.isfinite(cos):
        return "keywords", None
    if null is None:
        return "unmeasured", None
    import numpy as np
    arr = null["cos"]
    share = (len(arr)-int(np.searchsorted(arr, cos, side="left")))/len(arr)
    expected = share*max(1, int(rows if rows is not None else null["rows"]))
    label = "strong" if expected < float(calibration("strong")) else "fair" if expected < float(calibration("fair")) else "weak"
    return label, expected


def corrections(meta) -> list:
    """The ids of the owner's corrections standing on an item (meta corrected_by, oldest first; a single id is a list
    of one)."""
    got = meta.get("corrected_by") if isinstance(meta, dict) else None
    return [got] if isinstance(got, str) else [c for c in got if isinstance(c, str)] if isinstance(got, list) else []


def _corrections(db, ranked, local):
    """ranked with each corrected hit's correction (meta corrected_by: the owner's line) placed just ahead of it, at
    its score, once (moved up when it ranked lower)."""
    want = {h["corrected_by"] for _, h, _ in ranked if h.get("corrected_by")}
    if not want:
        return ranked
    rows = {h["id"]: h for _, h, _ in ranked if h["id"] in want}
    missing = sorted(want-set(rows))
    if missing:
        chunks = dict(db.execute(f"SELECT doc, MIN(id) FROM chunks WHERE doc IN ({','.join('?'*len(missing))}) GROUP BY doc",
                                 missing).fetchall())
        rows.update({h["id"]: h for h in _chunks(db, list(chunks.values())).values()
                     if not h.get("hidden") and not h.get("archived") and (local or not h.get("local_only"))})
    out, placed = [], set()
    for total, hit, why in ranked:
        if hit["id"] in placed:
            continue   # moved up ahead of what it corrects
        fix = rows.get(hit.get("corrected_by"))
        if fix is not None and fix["id"] not in placed:
            out.append((total, fix, "correction"))
            placed.add(fix["id"])
        out.append((total, hit, why))
        placed.add(hit["id"])
    return out


def _own_spaces(found):
    """{key: (space, rank)}: each hit key's own space, the one whose meaning leg ranked it best."""
    best = {}
    for name, (_, _, keys) in found.items():
        for rank, key in enumerate(keys):
            if key not in best or rank < best[key][1]:
                best[key] = (name, rank)
    return best


FOLDED = 20   # the ids a near-duplicate fold keeps of what it stands for

def _one_voice(ranked):
    """ranked best first, with an idea the librarian took word for word from a line kept in that line, at the better rank of the
    two: the same words said once are one hit, not two."""
    out = []
    for total, hit, why in ranked:
        words = " ".join(str(hit.get("text") or "").split()).casefold()
        for n, (score, other, how) in enumerate(out):
            idea, line = (hit, other) if hit.get("taken") else (other, hit)
            if idea.get("taken") and line.get("kind") == "line" and " ".join(str(idea.get("text") or "").split()).casefold() in \
                    (words if line is hit else " ".join(str(line.get("text") or "").split()).casefold()):
                line["folded"] = [*line.get("folded", ()), idea["id"]][:FOLDED]
                out[n] = (score, line, how)
                break
        else:
            out.append((total, hit, why))
    return out


def _collapse(ranked, found, lock, query):
    """ranked [(total, hit, why)] best first, with near-duplicates folded into the best-ranked of them, which counts
    them (hit "also"): hits of one episode, the same text, or stored vectors in one space at least as close as the
    closest unrelated pair of this library (the space's null maximum: measured, never a fixed cosine; no null yet:
    episode and text only). Reads vectors already stored; no model."""
    import numpy as np
    own, kept, out = _own_spaces(found), [], []
    cue = set(terms(query))
    for total, hit, why in ranked:
        key = hit["id"] if str(hit["id"]).startswith(MEMORY) else hit.get("chunk")
        eid = hit.get("eid") or (hit["id"] if str(hit["id"]).startswith(MEMORY) else None)
        space, vec = own.get(key, (None,))[0], None
        if space is not None and eid:
            with lock or nullcontext():
                vec = found[space][1].vector(eid)
        text, ep = " ".join(str(hit.get("text") or "").split()).casefold(), hit.get("episode")
        # A fresh literal match must survive an older vector match from the same episode.
        literal = bool(cue) and cue.issubset(_TERM.findall(text))
        twin = next((k for k in kept if literal == k["literal"] and (
            (ep is not None and ep == k["ep"]) or (text and text == k["text"]) or (
                vec is not None and k["vec"] is not None and space == k["space"] and float(np.dot(vec, k["vec"])) >= k["top"]))), None)
        if twin is not None:
            twin["hit"]["also"] = twin["hit"].get("also", 0)+1
            twin["hit"]["folded"] = [*twin["hit"].get("folded", ()), hit["id"]][:FOLDED]   # what the fold stands for
            continue
        null = null_of(space) if space is not None else None
        kept.append({"literal": literal, "ep": ep, "text": text, "vec": vec, "space": space, "hit": hit,
                     "top": float(null["cos"][-1]) if null else math.inf})
        out.append((total, hit, why))
    return out


def _judge(hits, ranked, found, lock, now):
    """Each hit's calibrated strength (and "old"), from the query vectors meaning() already computed: the hit's stored
    vector in its OWN space (the one whose meaning leg ranked it best, as the rerank's), judged against that space's
    null; a hit no meaning leg ranked is "keywords" (its meaning was not measured). Cosines are never compared across
    spaces, nor read from another space's engine."""
    import numpy as np
    best = _own_spaces(found)
    for out, (_, hit, _) in zip(hits, ranked):
        key = hit["id"] if str(hit["id"]).startswith(MEMORY) else hit.get("chunk")
        eid = hit.get("eid") or (hit["id"] if str(hit["id"]).startswith(MEMORY) else None)
        verdict = ("keywords", None)
        if key in best and eid:
            vec, eng, _ = found[best[key][0]]
            q = np.asarray(vec, dtype=np.float64).reshape(-1)
            norm = float(np.linalg.norm(q))
            with lock or nullcontext():
                row = eng.vector(eid)
            if row is not None and len(row) == len(q) and math.isfinite(norm) and norm >= 1e-12:
                verdict = strength(best[key][0], float(np.dot(np.asarray(row, dtype=np.float64), q/norm)), eng.size)
        out["strength"] = verdict[0]
        if verdict[1] is not None:
            out["chance"] = round(verdict[1], 4)
        if not hit["hard"] and now-float(hit["at"] or 0) > _half_life(hit["kind"]):
            out["old"] = True


def _out(hit, score, why):
    cap = int(setting("hit_chars"))
    text = mask(hit["text"])
    out = {"id": mask(hit["id"]), "kind": mask(hit["kind"] or ""), "ref": mask(hit["ref"] or ""),
           "title": mask(hit["title"] or ""), "text": text if len(text) <= cap else text[:cap-1]+"…",
           "score": round(float(score), 6), "why": why, "at": float(hit["at"] or 0), "hard": bool(hit["hard"])}
    if hit.get("local_only"):
        out["local_only"] = True
    out.update({k: mask(hit[k]) for k in ("stack_kind", "cloud") if hit.get(k)})   # what cloud_ok reads again later
    out.update({k: mask(hit[k]) for k in ("status", "cite", "against") if hit.get(k)})   # archived; the reference a voice cites; what is newer and says otherwise
    out.update({k: mask(hit[k]) for k in ("by",) if isinstance(hit.get(k), str)})   # a page's author
    if hit.get(lucy_stacks.AUTONOMOUS) is True:
        out[lucy_stacks.AUTONOMOUS] = True
    if hit.get("sources"):
        out["sources"] = [mask(x) for x in hit["sources"]]   # a summary points to its sources, never replaces them
    out.update({k: mask(hit[k]) for k in ("who", "conf") if isinstance(hit.get(k), str)})   # an experience item's
    out.update({k: hit[k] for k in ("journal", "episode", "lines", "also") if isinstance(hit.get(k), (int, str))})
    if hit.get("intake"):
        out["intake"] = hit["intake"]
    if hit.get("trail"):
        out["path"] = [mask(x) for x in hit["trail"]]
    if hit.get("folded"):
        out["folded"] = [mask(x) for x in hit["folded"]]
    if hit.get("owner"):   # the owner said or wrote it; "stays" when it is a rule, a correction or their own memory
        out["owner"] = "stays" if float(hit.get("importance") or 0) >= 1.0 or hit["kind"] in ("memory", lucy_stacks.HIT_KIND) else True
    return out


_pool, _pool_lock = None, threading.Lock()


def _space_pool():
    """The small pool that embeds a query for the spaces outside this process (ollama over loopback), so a slow one
    never holds recall: it is waited on for its query_wait only (knowledge.space_threads threads)."""
    global _pool
    with _pool_lock:
        if _pool is None:
            from concurrent.futures import ThreadPoolExecutor
            _pool = ThreadPoolExecutor(max_workers=lucy_config.number("knowledge.space_threads", 2),
                                       thread_name_prefix="lucytop-space")
        return _pool


def _wait(by):
    """Seconds left until by (on _clock), for a bounded wait on the engine lock."""
    return max(0.0, by-_clock())


def _worker_deadline(by):
    """Reserve half the remaining time for in-process fallback and ranking."""
    return None if by is None else time.monotonic()+_wait(by)/2


def _search(eng, lock, by, *args):
    """eng.search(*args) under the lock; None when the lock is not had before by (on _clock; None: no bound)."""
    def nearest(*args):
        if not hasattr(eng, "nearest"):
            return eng.search(*args)
        return eng.nearest(*args, deadline=_worker_deadline(by))

    if lock is None:
        return nearest(*args)
    if by is None:
        with lock:
            return nearest(*args)
    if not lock.acquire(timeout=_wait(by)):
        return None
    try:
        return nearest(*args)
    finally:
        lock.release()


def meaning(spaces, query, kinds, since, n, lock=None, found=None, by=None, late=None):
    """The vector legs of recall across embedding spaces (design 38 §3.2): ([keys of each space, best first], [spaces
    skipped]). spaces: [(name, embedder, engine, wait)]; a space with a wait embeds the query on the space pool
    (started first, so the spaces run in parallel) and is skipped when it does not answer within wait seconds or
    fails; one with wait None (the in-process CPU space) embeds inline and is never skipped. A space's query_prefix is
    put before the query (never before a stored chunk). Each space searches only
    its own engine with the same masks: cosines are never compared across spaces, only ranks are fused. found (a dict)
    receives {space: (query vector, engine, keys best first)} of each space that answered, for the rerank. by (on _clock):
    the answer's hard deadline (design 37 R2); a space whose search would start after it, or whose engine lock is not
    had by then, is left out and late (a dict) gets "missed"."""
    import lucytop.knowledge.spaces as lucy_spaces
    started, lists, skipped = {}, [], []
    if kinds and "memory" in kinds:
        kinds = [*kinds, ARCHIVED_MEMORY]
    live = []
    for name, emb, eng, wait in spaces:
        if emb is None or eng is None or not eng.size:
            continue
        if emb.model != eng.model or (emb.dim and emb.dim != eng.dim):
            skipped.append(name)
            continue
        live.append((name, emb, eng, wait))

    def text(name):   # knowledge.spaces.<s>.query_prefix: the query only, never a stored chunk (design 38 §3.7)
        return str(lucy_spaces.cfg(name).get("query_prefix") or "")+query
    for name, emb, eng, wait in live:
        if wait is not None:
            started[name] = (_space_pool().submit(emb.embed, [text(name)]), time.monotonic())
    vecs = {}
    for name, emb, eng, wait in live:
        if wait is None:
            vecs[name] = emb.embed([text(name)])[0]
    for name, emb, eng, wait in live:
        if wait is None:
            continue
        future, at = started[name]
        try:
            vecs[name] = future.result(timeout=max(0.0, float(wait)-(time.monotonic()-at)))[0]
        except Exception:   # past its wait, or the space failed: the others and the keywords still answer
            future.cancel()
            skipped.append(name)
    for name, emb, eng, wait in live:
        if name in vecs:
            if by is not None and _clock() > by:
                late["missed"] = True
                continue
            try:
                hits = _search(eng, lock, by, vecs[name], n, {"kinds": kinds, "since": since, "archived": False})
            except ValueError:   # an answer of another size than the engine's: that space is skipped
                skipped.append(name)
                continue
            if hits is None:
                late["missed"] = True
                continue
            keys = [eid if eid.startswith(MEMORY) else eid.rsplit(":", 1)[0] for eid, _ in hits]
            lists.append(keys)
            if found is not None:
                found[name] = (vecs[name], eng, keys)
    return lists, skipped


def _rerank(ranked, found, own, lock, by):
    """ranked [(total, hit, why)] best first, re-scored on the hits' stored vectors (see the module doc); None when
    the deadline `by` (on _clock) passes first, or there is no query vector. found {space: (query vector, engine)}
    from meaning(); own(hit) names the hit's own space. Each hit is compared only with its own space's query vector
    in its own space's engine, and each space's hits are reordered only among the places they held: cosines are never
    compared across spaces (design 38 §3.2). The scores shown stay in order (a later place never shows more)."""
    if not found or not ranked or _clock() > by:
        return None
    import numpy as np
    queries = {}
    for name, (vec, engine) in found.items():
        if vec is None or engine is None:
            continue
        query = np.asarray(vec, dtype=np.float64).reshape(-1)
        norm = float(np.linalg.norm(query))
        if math.isfinite(norm) and norm >= 1e-12:
            queries[name] = (query/norm, engine)
    if not queries:
        return None
    top = max(1, int(setting("rerank.top")))
    w = max(0.0, min(1.0, float(setting("rerank.weight"))))
    head, tail, high = ranked[:top], ranked[top:], max(t for t, _, _ in ranked) or 1.0
    groups, out = {}, [None]*len(head)
    for place, (total, hit, why) in enumerate(head):
        if _clock() > by:
            return None
        name = own(hit)
        name = name if name in queries else next(iter(queries))
        query, engine = queries[name]
        eid = hit.get("eid") or (hit["id"] if str(hit["id"]).startswith(MEMORY) else None)
        with lock or nullcontext():
            row = engine.vector(eid) if eid else None
        base = max(0.0, total/high)
        cos = None if row is None or len(row) != len(query) else float(np.dot(np.asarray(row, dtype=np.float64), query))
        groups.setdefault(name, []).append((place, ((1-w)*base+w*max(0.0, min(1.0, cos)) if cos is not None and
                                                     math.isfinite(cos) else base, hit, why)))
    for members in groups.values():
        for place, scored in zip([p for p, _ in members], sorted((b for _, b in members), key=lambda b: -b[0])):
            out[place] = scored
    shown, last = [], math.inf
    for total, hit, why in out:
        last = min(last, total)
        shown.append((last, hit, why))
    floor = shown[-1][0]
    return shown+[(min(floor, (1-w)*max(0.0, t/high)), hit, why) for t, hit, why in tail]


def _better_passage(total, hit, why, prior):
    if not prior:
        return True
    score, previous, leg = prior
    if why == leg:
        # Prefer a matching passage over a standalone Markdown heading.
        heading = r"#{1,6} [^\n]+"
        old = bool(re.fullmatch(heading, previous["text"].strip()))
        new = bool(re.fullmatch(heading, hit["text"].strip()))
        if old != new:
            return old
    return total > score


def search(db, query, embedder, engine, kinds=None, k=10, since=None, expand=0, now=None, lock=None, touched=None,
           deadline=None, rerank=False, spaces=None, late=None, local=False, collapse=False, voice=None, mode="walk", keywords=None):
    """Hybrid search over the library connection db (see the module doc). embedder/engine None: keywords only.
    spaces: [(name, embedder, engine, wait)] for recall across embedding spaces (meaning()); None means the one pair
    embedder/engine. A skipped space adds "+<space> skipped" to every hit's why. touched (a set) receives the chunk ids
    returned, for the librarian's batched last_access bump. rerank: re-score the top hits on the stored vectors of
    each hit's own space within knowledge.recall_wait (or deadline, when sooner), after the spaces are fused by rank.
    late (a dict {"by": a time on _clock}; the librarian's answer(), design 37 R2): the keyword leg runs first; when the
    vector legs end after by (or wait past it for the engine lock), they are dropped, the hits are the keywords' alone
    and late["missed"] is set. local False (the default): a hit cloud_ok refuses is dropped before the top k."""
    now = time.time() if now is None else now
    by = _clock()+float(setting("recall_wait"))
    if deadline is not None:
        by = min(by, deadline)
    hard = None if late is None else late.get("by")
    if hard is not None:
        by = min(by, hard)
    query = mask(query)
    n, rrf = int(setting("recall_candidates")), float(setting("rrf_k"))
    _bounded(db, deadline)
    try:
        from lucytop.knowledge import ladder
        found = {}
        ideas = not kinds or "memory" in kinds
        try:
            exact = ladder.exact(db, query, kinds, since, local, k)
            if exact:
                return exact
        except (OSError, sqlite3.Error):
            pass
        try:
            keywords = keywords if isinstance(keywords, str) else None
            words = _keywords(db, keywords or query, kinds, since, n)
        except sqlite3.OperationalError:   # interrupted at the deadline, or an unreadable index: no keyword leg
            words = []
        if ideas and query.strip():
            try:
                seen = {key for key, _ in words}
                for cue in terms(keywords) if keywords else [query]:
                    if len(words) >= n and keywords:
                        break
                    for key in ladder.words(cue, n, local):
                        if key not in seen:
                            words.append((key, None))
                            seen.add(key)
            except (OSError, sqlite3.Error):
                pass
        lists, skipped = meaning(spaces if spaces is not None else [("fast", embedder, engine, None)], query, kinds, since,
                                 n, lock, found, hard, late)
        if hard is not None and (late.get("missed") or _clock() > hard):
            late["missed"] = True   # past the hard deadline: the keywords' result alone
            lists, skipped, found = [], [], {}
        if late is not None:
            db.set_progress_handler(None, 0)   # the rest reads rows by id (bounded by the candidates)
        score, legs, rows = {}, {}, {}
        folded = _fold(db, [k for keys in lists for k in keys]+[key for key, row in words if row is None])
        lists = [[folded.get(k, k) for k in keys] for keys in lists]
        words = [(folded.get(key, key), row) for key, row in words]
        for leg, keys in [("meaning", keys) for keys in lists]+[("keywords", [key for key, _ in words])]:
            for rank, key in enumerate(keys):
                score[key] = score.get(key, 0.0)+1.0/(rrf+rank+1)
                legs.setdefault(key, set()).add(leg)
        rows.update({key: row for key, row in words if row is not None})
        rows.update(_chunks(db, [key for key in score if key not in rows and not key.startswith(MEMORY)]))
        rows.update(_memories([key for key in score if key.startswith(MEMORY)]))
        stand_in = _chunks(db, [c for c, m in folded.items() if m not in rows])   # no state store: the chunk stands in
        rows.update({folded[c]: {**hit, "id": folded[c], "chunk": None} for c, hit in stand_in.items()})
        cfg = lucy_config.get("knowledge")
        best, support = {}, {}
        for key, base in score.items():
            hit = rows.get(key)
            if hit is None or hit.get("archived") or hit.get("hidden") or (kinds and hit["kind"] not in kinds) or (
                    since is not None and float(hit["at"] or 0) < since) or (not local and hit.get("local_only")):
                continue
            total = (base+_boost(hit, now, cfg))*(_archived_weight(hit) if hit.get("status") == ARCHIVED else 1.0)
            if legs[key] == {"meaning"} and hit.get("status") != ARCHIVED:
                support.setdefault(hit["id"], set()).add(hit["text"])
            why = ("both" if len(legs[key]) == 2 else next(iter(legs[key])))+"".join(f" +{sp} skipped" for sp in skipped)
            if _better_passage(total, hit, why, best.get(hit["id"])):
                best[hit["id"]] = (total, hit, why)
        # Recover evidence crowded out of FTS. Two distinct passages covering at least half the terms
        # earn the two-leg RRF ceiling once, in retrieval order. Extra pages give no more weight.
        cues = set(terms(keywords or query))
        for doc, passages in support.items():
            total, hit, why = best[doc]
            if len(passages) > 1 and cues and why.startswith("meaning"):
                matches = sum(2*len(cues.intersection(_TERM.findall(text.casefold()))) >= len(cues)
                              for text in passages)
                if matches >= 2:
                    best[doc] = (max(total, 2/(rrf+1)), hit, why)
        ranked = sorted(best.values(), key=lambda b: -b[0])
        if rerank:
            owner = {}   # each key's own space: the one that ranked it best (a keyword-only hit: the space storing it)
            for name, (_, _, keys) in found.items():
                for rank, key in enumerate(keys):
                    if key not in owner or rank < owner[key][1]:
                        owner[key] = (name, rank)

            def own(hit):
                key = hit["id"] if str(hit["id"]).startswith(MEMORY) else hit.get("chunk")
                if key in owner:
                    return owner[key][0]
                eid = hit.get("eid") or (hit["id"] if str(hit["id"]).startswith(MEMORY) else None)
                for name, (_, eng, _) in found.items():
                    with lock or nullcontext():
                        if eid and eng.vector(eid) is not None:
                            return name
                return None
            again = _rerank(ranked, {name: (vec, eng) for name, (vec, eng, _) in found.items()}, own, lock, by)
            ranked = again if again is not None else [(t, hit, why+SKIPPED) for t, hit, why in ranked]
        if mode != "spread" and not (late and late.get("missed")):
            ranked = ladder.episodes(ranked)
        ranked = _corrections(db, ranked, local)   # principle 4: the owner's correction comes ahead of what it corrects
        ranked = _one_voice(ranked)
        if collapse:   # doc 51 mechanism 3 (diverse): near-duplicates fold into one hit before the top k
            ranked = _collapse(ranked, found, lock, keywords or query)
        ranked = ranked[:k]
        hits = [_out(hit, total, why) for total, hit, why in ranked]
        _judge(hits, ranked, found, lock, now)   # doc 51 mechanism 6: each hit's calibrated strength
        if ideas and not (late and late.get("missed")):
            try:
                related = []
                if "fast" in found and mode != "plain":
                    vector, fast, _ = found["fast"]
                    if getattr(fast, "worker", None) and db.execute("SELECT 1 FROM item_vecs WHERE space='related' LIMIT 1").fetchone():
                        import numpy as np
                        with lock or nullcontext():
                            rows = fast.worker.query(fast.model, np.asarray(vector, dtype=np.float32), k, True,
                                                     deadline=_worker_deadline(by))
                        related = [(key, (1-d)*setting("walk.related")) for key,d in rows or () if d < 1]
                hits = ladder.extend(hits, voice, local, since, k, related, mode == "spread")
            except (OSError, sqlite3.Error):
                pass
        if expand:   # memory_links first: their "link" hits are never parents of _linked (one hop, never two)
            hits = _expand(hits)
        try:
            hits += _linked(db, hits, kinds, local, by)
        except sqlite3.Error:   # interrupted at the deadline, or an older library: the direct hits alone
            pass
        if not local:
            hits = cloud_safe(hits)
    finally:
        db.set_progress_handler(None, 0)
    if touched is not None:
        touched.update(hit["chunk"] for _, hit, _ in ranked if hit.get("chunk"))
    return ladder.stamp(hits)


def _state_db():
    """A read-only state.sqlite3 connection (memories live there, Task 8), or None."""
    file = lucy_store.path()
    if not file.is_file():
        return None
    try:
        db = lucy_db.connect(file, "state", "ro", .2)
        db.row_factory = sqlite3.Row
        return db
    except sqlite3.Error:
        return None


def _archived_weight(hit):
    """What an archived hit's score is multiplied by: knowledge.archived_weight in [0, 1] for a page or a memory that has
    quite faded, nearer 1 the more easily a memory put to rest still comes to mind (its accessibility)."""
    least = max(0.0, min(1.0, float(lucy_config.number("knowledge.archived_weight", 0.5))))
    return least+(1-least)*max(0.0, min(1.0, float(hit.get("access") or 0)))


def _fold(db, keys):
    """{chunk id: memory:<id>} for the keys that are chunks of a memory's library doc (plan 42 T4a), so a memory has
    one key whichever leg found it."""
    keys = [k for k in dict.fromkeys(keys) if not str(k).startswith(MEMORY) and not str(k).startswith("file:")]
    out = {}
    for start in range(0, len(keys), 500):
        part = keys[start:start+500]
        out.update({cid: doc for cid, doc in db.execute(
            f"SELECT id, doc FROM chunks WHERE kind='memory' AND id IN ({','.join('?'*len(part))})", part)
            if str(doc).startswith(MEMORY)})
    return out


def _loads(text, default):
    if isinstance(text, (dict, list)):
        return text
    try:
        got = json.loads(text) if text else default
    except (TypeError, ValueError):
        return default
    return got if isinstance(got, type(default)) else default


def memory_hidden(status, hints):
    """True for a memory recall never shows: superseded, or forgotten (memory.forget marks hints.forgotten). One that
    faded (archived by decay) stays, ranked down."""
    return status == "superseded" or (status != "active" and bool(_loads(hints, {}).get("forgotten")))


def _memories(keys, db=None):
    """{"memory:<id>": row} for the memories among the hits (active ones from the engine's vectors of knowledge/memory.py,
    any from their library chunks); a faded memory has status "archived"; a superseded or forgotten one is hidden; a
    local-only one (stacks.cloud_ok refuses its hints or sources) is local_only."""
    import lucytop.knowledge.memory as lucy_memory
    own = db is None
    if own and keys:
        db = _state_db()
    if db is None:
        return {}
    try:
        found = {}
        ids = [k[len(MEMORY):] for k in keys]
        for r in db.execute(f"SELECT id, form, text, created, last_used, hard, pinned, strength, half_life, status, hints, sources, explicit, "
                            "(SELECT json_extract(i.meta, '$.by') FROM graph.ideas i WHERE i.id=memories.id) AS made, "
                            "(SELECT i.local_only FROM graph.ideas i WHERE i.id=memories.id) AS private FROM memories WHERE "
                            f"id IN ({','.join('?'*len(ids))})", ids):
            found[MEMORY+r["id"]] = {"id": MEMORY+r["id"], "kind": "memory", "ref": r["id"], "title": r["form"] or "",
                                     "text": r["text"] or "", "at": r["created"] or 0,   # when said or made, never its last use (doc 51 mechanism 5)
                                     "hard": bool(r["hard"]),
                                     "importance": 1.0 if r["explicit"] else 0.0, "archived": False, "cite": MEMORY+r["id"],
                                     **({"owner": True} if r["explicit"] else {}),   # the owner's own memory
                                     **({"status": ARCHIVED, "access": lucy_memory.accessibility(r)} if r["status"] != "active" else {}),
                                     **({"taken": True} if r["made"] == "reply" else {}),   # an idea in the words of the line it was taken from
                                     **({"hidden": True} if memory_hidden(r["status"], r["hints"]) else {}),
                                     **({"against": a} if (a := lucy_memory.against(db, r["id"])) else {}),
                                     **({"local_only": True} if r["private"] or not lucy_stacks.cloud_ok(
                                         {"kind": "memory", "hints": r["hints"], "sources": r["sources"]}) else {})}
        return found
    except sqlite3.Error:
        return {}
    finally:
        if own:
            db.close()


LINK_MAX, SET_MAX = 3, 5   # defaults of stacks.recall.link_max / set_max
LINK_CAP, SET_CAP = 20, 50   # never more than these, whatever config says (the schema's maxima, in code)
TRIES = 4                  # candidates looked at: at most TRIES x (link_max + set_max), then it stops
LINK_SHARE = 0.5          # an expanded hit's score: this share of the lowest direct hit's, then less for each next one


def _linked(db, hits, kinds=None, local=False, by=None):
    """One hop and one set level (plan 42 T4b): the docs the direct Stacks and memory hits reference ([[memory:<id>]],
    [[stack:<page id>]]; why "link") and the members of a direct set hit (why "set"), at most stacks.recall.link_max and
    set_max (capped in code by LINK_CAP/SET_CAP), each once and never a direct hit again, each carrying `via` (the hit
    it came through) and scored below every direct hit. References only: no similarity, no second hop (a hit that came
    by a link is never a parent), no nested set's members. Bounded: at most TRIES x (link_max + set_max) candidates,
    read in one query per kind (pages, first chunks, memories), and by (a time on _clock): past it, what was found so
    far. Every one is checked as any hit (stacks.cloud_ok: a kept-local page or a local-only memory never reaches a cloud
    recall; hidden memories never show; archived ones ranked down), and only a hit a cloud recall may see is expanded."""
    most = {"link": max(0, min(LINK_CAP, int(lucy_config.number("stacks.recall.link_max", LINK_MAX)))),
            "set": max(0, min(SET_CAP, int(lucy_config.number("stacks.recall.set_max", SET_MAX))))}
    parents = [h for h in hits if h.get("kind") in (lucy_stacks.HIT_KIND, "memory") and h.get("why") not in ("link", "set")
               and (local or not h.get("local_only"))]
    if not parents or not any(most.values()):
        return []
    late = lambda: by is not None and _clock() > by
    ids = [h["id"] for h in parents]
    metas = {id: _meta(meta) for id, meta in db.execute(f"SELECT id, meta FROM docs WHERE id IN ({','.join('?'*len(ids))})", ids)}
    have, wanted, tries = {h["id"] for h in hits}, [], TRIES*(most["link"]+most["set"])
    for h in parents:
        meta = metas.get(h["id"]) or {}
        for why, names in (("link", meta.get("refs")), ("set", meta.get("members"))):
            for name in (names if isinstance(names, list) and most[why] else [])[:tries]:
                if isinstance(name, str) and ":" in name and len(wanted) < tries:
                    wanted.append((why, name, h))
    if not wanted or late():
        return []
    pages = list(dict.fromkeys(n.split(":", 1)[1] for _, n, _ in wanted if not n.startswith(MEMORY)))
    found = {}
    if pages:
        for id, pid, status in db.execute(
                "SELECT id, json_extract(meta,'$.page_id'), json_extract(meta,'$.status') FROM docs WHERE source='stacks' "
                f"AND json_extract(meta,'$.page_id') IN ({','.join('?'*len(pages))})", pages):
            if pid not in found or status != ARCHIVED:
                found[pid] = id
    docs = list(dict.fromkeys(d for d in (n if n.startswith(MEMORY) else found.get(n.split(":", 1)[1]) for _, n, _ in wanted)
                              if d and d not in have))
    if late():
        return []
    pagedocs = [d for d in docs if not d.startswith(MEMORY)]
    first = dict(db.execute(f"SELECT doc, id FROM (SELECT doc, id, MIN(seq) FROM chunks WHERE doc IN "
                            f"({','.join('?'*len(pagedocs))}) GROUP BY doc)", pagedocs).fetchall()) if pagedocs else {}
    got = _chunks(db, list(first.values())) if first else {}
    rows = {doc: got.get(cid) for doc, cid in first.items()}
    rows.update(_memories([d for d in docs if d.startswith(MEMORY)]))
    lowest = min((float(h["score"]) for h in hits), default=1.0)
    picked, counts = [], {"link": 0, "set": 0}
    for why, name, parent in wanted:
        if late():
            break
        doc = name if name.startswith(MEMORY) else found.get(name.split(":", 1)[1])
        if doc is None or doc in have or counts[why] >= most[why]:
            continue
        row = rows.get(doc)
        if row is None or row.get("hidden") or row.get("archived") or (kinds and row["kind"] not in kinds) or (
                not local and (row.get("local_only") or not lucy_stacks.cloud_ok(row))):
            continue
        have.add(doc)
        counts[why] += 1
        score = lowest*LINK_SHARE**(1+len(picked))*(_archived_weight(row) if row.get("status") == ARCHIVED else 1.0)
        out = _out(row, score, why)
        out["via"] = mask(parent.get("cite") or parent["id"])
        picked.append(out)
    return picked


def _expand(hits):
    """expand=1: knowledge/memory.py expand() (one hop over memory_links, discounted, never twice), masked and capped."""
    db = _state_db() if any(str(h["id"]).startswith(MEMORY) for h in hits) else None
    if db is None:
        return hits
    try:
        import lucytop.knowledge.memory as lucy_memory
        out = lucy_memory.expand(db, hits)
        linked = [str(h["id"])[len(MEMORY):] for h in out if h.get("why") == "link" and str(h["id"]).startswith(MEMORY)]
        local = {MEMORY+r[0] for r in db.execute(f"SELECT id, hints, sources FROM memories WHERE id IN "
                                                  f"({','.join('?'*len(linked))})", linked)
                 if not lucy_stacks.cloud_ok({"kind": "memory", "hints": r[1], "sources": r[2]})}
    except sqlite3.Error:
        return hits
    finally:
        db.close()
    return [h if h.get("why") != "link" else _out({**h, "importance": 0.0, **({"local_only": True} if h["id"] in local else {})},
                                                   h["score"], "link") for h in out]


def fallback(req, wait=None):
    """Keyword-only search in this process, bounded by knowledge.fallback_wait. Exact ideas need no library."""
    wait = float(setting("fallback_wait")) if wait is None else wait
    try:
        db = open_library(wait=wait)
    except FileNotFoundError:
        from lucytop.knowledge import ladder
        try:
            return ladder.exact(None, req["query"], req["kinds"], req["since"], req.get("local", False), req["k"])
        except (OSError, sqlite3.Error):
            return []
    except (OSError, sqlite3.Error):
        return []
    try:
        return search(db, req["query"], None, None, req["kinds"], req["k"], req["since"], req["expand"],
                      deadline=time.monotonic()+wait, keywords=req.get("keywords"), rerank=req.get("rerank", False), local=req.get("local", False))
    except sqlite3.Error:
        return []
    finally:
        db.close()


# ---- the socket -----------------------------------------------------------------------------------------------------

def _line(obj):
    return (json.dumps(obj, separators=(",", ":"), default=str)+"\n").encode()


def ask(message, wait, path=None):
    """One request line to the librarian, one reply dict back within wait seconds; None when nothing answers."""
    deadline = time.monotonic()+max(.01, float(wait))
    target = lucy_bus.client_path(Path(path) if path else socket_path())
    if target is None:
        return None
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(max(.01, deadline-time.monotonic()))
        s.connect(str(target))
        s.sendall(_line(message))
        data = b""
        while b"\n" not in data:
            left = deadline-time.monotonic()
            if left <= 0:
                return None
            s.settimeout(left)
            chunk = s.recv(65536)
            if not chunk:
                return None
            data += chunk
            if len(data) > 64*lucy_config.number("knowledge.request_bytes", REQUEST_MAX):
                return None
        reply = json.loads(data.split(b"\n", 1)[0])
        return reply if isinstance(reply, dict) else None
    except (OSError, ValueError):
        return None
    finally:
        s.close()


def recall(query, kinds=None, k=10, since=None, agent=None, expand=0, rerank=False, local=False, quiet=False, src=None, via=None):
    """Hits for query (see the module doc), from the librarian within knowledge.recall_wait, else keywords only.
    rerank: Lucy's and Luke's own recall only (tasks and routing never set it). local: True only for a caller whose
    every route is local (gateway.local_profile); else every hit cloud_ok refuses is dropped (the cloud boundary).
    The question, how it was answered and what was found go on the machine bus once the answer is back (said()), from
    src (default: the voice agent, else LucyTop); quiet: never (what the owner looks up to forget, LucyTop measuring itself)."""
    req, began = request(query, kinds, k, since, agent, expand, rerank, local), time.monotonic()
    original = req["query"]
    if via is not None:
        from lucytop.knowledge import ladder
        db = _state_db()
        if db is None:
            raise ValueError("no idea graph")
        try:
            rows, heard, words = ladder.follow(db, via)
        finally:
            db.close()
        # Give each cue a turn before the keyword limit cuts off later evidence.
        from itertools import zip_longest
        cues = zip_longest(*(terms(w) for w in [original, *words]))
        req["keywords"] = " ".join(terms(" ".join(t for group in cues for t in group if t)))
        req["query"] = mask(" ".join([original, *words]))[:lucy_config.number("knowledge.query_chars", QUERY_MAX)]
    reply = ask(req, float(setting("recall_wait")))
    hits = reply.get("hits") if reply else None
    if isinstance(hits, list) and all(isinstance(h, dict) for h in hits):
        _state.notice = reply.get("notice") if reply.get("notice") in (LATE, UNEMBEDDED) else ""
        hits = lucy_store.mask(hits)
    else:
        _state.notice = NOTICE
        hits = fallback(req)
    hits = hits if local else cloud_safe(hits)
    if via is not None:
        ids = [r["id"] for r in rows]
        for h in ladder.stamp(hits):
            h["origin"].update(via=ids, heard=heard)
            h["path"] = [*ids, *[f"{e['voice']} {e['ref']}" for e in heard], *h["path"]]
    if not quiet and lucy_store.path().is_file():   # a look never makes the store
        src = src or (f"session:{agent}" if agent in lucy_message.VOICES else "lucytop:recall")
        body, notice, ms = {"query": original, "k": req["k"], **({"kinds": list(req["kinds"])} if req["kinds"] else {})}, _state.notice, ms_since(began)
        answers = lucy_message.current() or lucy_message.Work(why="LucyTop looked something up")

        def write(db):
            with lucy_message.work(like=answers):
                said(db, body, src, hits, notice, ms)
        lucy_journal.later(write)
    return hits


RUNGS = {"": ("meaning and words", "the librarian answered"), LATE: ("words", "meaning took too long"),
         UNEMBEDDED: ("words", "the librarian has no model for meaning"), NOTICE: ("words", "the librarian did not answer")}


def ms_since(began):
    return round((time.monotonic()-began)*1000, 1)


def said(db, body, src, hits, notice, ms):
    """One look into memory on the machine bus, inside the caller's transaction: recall.query from src (body), then
    recall.decided (which way of looking answered, and its cost) and the response: what was found, by id, never its text."""
    by = "tools:recall" if notice == NOTICE else "librarian:recall"   # looked up in the asker's own process when it is down
    rung, why = RUNGS.get(notice or "", RUNGS[""])
    if hits and hits[0].get("origin"):
        rung = hits[0]["origin"]["rung"]
        why = "found by "+rung
    found = [{"id": str(h["id"]), **({"strength": h["strength"]} if isinstance(h.get("strength"), str) else {}),
              **({"local_only": True} if h.get("local_only") else {})} for h in hits]
    kept = {"local_only": True} if any(h.get("local_only") for h in found) else {}
    query = lucy_store.publish(db, "recall.query", src, body, commit=False, src=src)
    lucy_store.publish(db, "recall.decided", by, {"rung": rung, "why": why, "ms": ms, "hits": len(found)}, commit=False, src=by, cause=query)
    lucy_store.publish(db, "response", by, {"status": "answered", "hits": found, "origin": rung}, commit=False, src=by, cause=query, **kept)
    for h in hits:
        if h.get("kind") == "memory" and h.get("status") == ARCHIVED and h.get("strength") in ("strong", "fair", "keywords"):
            from lucytop.knowledge import memory
            with lucy_message.work(cause=query):
                row = memory.get(db, h["ref"])
                if row:
                    memory._wake(db, row, time.time())
    return query


def similar(texts, wait):
    """{"model", "vectors"}: the librarian's fast-space unit vectors for texts (the task runner's novelty gate, plan 35
    correction 10) within wait seconds; None when nothing answers in time, it is keyword-only or the reply is bad.
    Never loads a model."""
    reply = ask({"similar": [mask(t) for t in texts]}, wait)
    vecs = reply.get("vectors") if reply else None
    if not (isinstance(vecs, list) and len(vecs) == len(texts) and all(isinstance(v, list) and v for v in vecs)):
        return None
    return {"model": str(reply.get("model") or ""), "vectors": vecs}


def vectors(texts, embedder):
    """The librarian's reply to a `similar` request: one unit vector per text (masked, cut to knowledge.query_chars), at
    most knowledge.similar_max texts; {"keyword_only": True} without an embedder."""
    if embedder is None:
        return {"keyword_only": True}
    most = lucy_config.number("knowledge.similar_max", SIMILAR_MAX)
    if not (isinstance(texts, list) and 0 < len(texts) <= most and all(isinstance(t, str) for t in texts)):
        return {"error": f"similar: a list of 1..{most} texts"}
    chars = lucy_config.number("knowledge.query_chars", QUERY_MAX)
    rows = embedder.embed([mask(t[:chars]) for t in texts])
    return {"model": getattr(embedder, "model", None), "vectors": [[round(float(x), 5) for x in row] for row in rows]}


def answer(message, path, embedder, engine, lock, touched=None, on_recall=None, spaces=None, mode="walk"):
    """The librarian's reply to one request dict (see Server); spaces: as search()."""
    try:
        req = request(message.get("query"), message.get("kinds"), message.get("k", 10), message.get("since"),
                      message.get("agent"), message.get("expand", 0), message.get("rerank", False),
                      message.get("local", False), message.get("collapse", False))
    except (ValueError, AttributeError) as exc:
        return {"error": str(exc)}
    wait = float(setting("recall_deadline"))
    began = time.monotonic()
    late = {"by": _clock()+wait}   # design 37 R2: the hard deadline of this answer
    db = open_library(path, float(setting("fallback_wait")))
    try:
        hits = search(db, req["query"], embedder, engine, req["kinds"], req["k"], req["since"], req["expand"], lock=lock,
                      touched=touched, rerank=req["rerank"], spaces=spaces, deadline=time.monotonic()+wait, late=late,
                      local=req["local"], collapse=req["collapse"], voice=req["agent"], mode=mode, keywords=message.get("keywords"))
    finally:
        db.close()
    LATENCIES.append((time.time(), round((time.monotonic()-began)*1000, 1)))
    if on_recall is not None and req["agent"]:
        try:
            on_recall(req["agent"], hits)
        except Exception:
            pass
    if req["agent"]:   # plan 46: the need-curve log (knowledge/signals.py), queued only (no I/O on this thread)
        try:
            import lucytop.knowledge.signals as lucy_signals
            lucy_signals.log_recall(req["agent"], hits)
        except Exception:
            pass
    meant = engine is not None and engine.size or any(e is not None and e.size for _, emb, e, _ in spaces or () if emb is not None)
    if hits and hits[0].get("why") == "exact":
        return {"hits": hits}
    return {"hits": hits, "notice": LATE} if late.get("missed") else {"hits": hits} if meant else {"hits": hits, "notice": UNEMBEDDED}


class Server:
    """The recall socket: handler(request dict) -> reply dict, one line each way, at most knowledge.max_clients at once
    (more are closed at once); a client that does not finish its line within knowledge.client_seconds is dropped."""

    def __init__(self, handler, path=None):
        self.handler, self.want = handler, Path(path) if path else socket_path()
        self.path = self.pointer = self.listener = self.thread = self.ino = self.error = None
        self.stopping = threading.Event()

    def start(self):
        want, path, self.pointer = self.want, self.want, None
        if not lucy_bus.fits(want):
            folder, why = lucy_bus.fallback_dir(want)
            if folder is None:
                self.error = f"socket path too long and no private fallback: {why}"
                return False
            path, self.pointer = folder/want.name, lucy_bus.pointer(want)
        self.path = path
        if not lucy_store.private_dir(path.parent):
            self.error = f"recall socket folder is not private: {path.parent}"
            return False
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            st = None
        if st is not None:
            if not stat.S_ISSOCK(st.st_mode):
                self.error = f"not a socket: {path}"
                return False
            probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            probe.settimeout(.2)
            try:
                probe.connect(str(path))
                self.error = "another librarian answers"
                return False
            except OSError:
                path.unlink(missing_ok=True)   # stale: nothing answered on it
            finally:
                probe.close()
        s, tmp = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM), path.with_name(f".r{os.getpid() % 1000000:x}")
        try:
            tmp.unlink(missing_ok=True)
            s.bind(str(tmp))
            os.chmod(tmp, 0o600)
            os.rename(tmp, path)
            s.listen(16)
            s.setblocking(False)
            self.ino = path.stat().st_ino
            if self.pointer is not None:
                note = self.pointer.with_name(self.pointer.name+".t")
                note.unlink(missing_ok=True)
                fd = os.open(note, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(str(path))
                os.replace(note, self.pointer)
        except OSError as exc:
            s.close()
            tmp.unlink(missing_ok=True)
            self.error = f"{type(exc).__name__}: {exc}"
            return False
        self.listener = s
        self.thread = threading.Thread(target=self._loop, name="lucytop-recall", daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.stopping.set()
        if self.thread is not None:
            self.thread.join(lucy_config.number("knowledge.stop_wait", 5))
        try:
            if self.ino is not None and self.path.stat().st_ino == self.ino:
                self.path.unlink()
                if self.pointer is not None and self.pointer.read_text().strip() == str(self.path):
                    self.pointer.unlink()
        except OSError:
            pass
        self.ino = None

    def _reply(self, text):
        try:
            message = json.loads(text)
            if not isinstance(message, dict):
                raise ValueError("expected an object")
            return lucy_store.mask_lines(self.handler(message))   # line breaks kept: a turn's context is fenced per line
        except Exception as exc:   # a bad request or a failed search answers an error, never ends the server
            return {"error": mask(f"{type(exc).__name__}: {exc}")[:300]}

    def _loop(self):
        sel, clients = selectors.DefaultSelector(), {}
        sel.register(self.listener, selectors.EVENT_READ, None)

        def drop(sock):
            clients.pop(sock, None)
            try:
                sel.unregister(sock)
            except (KeyError, ValueError):
                pass
            sock.close()
        try:
            while not self.stopping.is_set():
                for key, events in sel.select(.2):
                    if key.data is None:
                        while True:
                            try:
                                conn, _ = self.listener.accept()
                            except (BlockingIOError, InterruptedError):
                                break
                            except OSError:
                                break
                            if len(clients) >= int(setting("max_clients")):
                                conn.close()
                                continue
                            conn.setblocking(False)
                            clients[conn] = c = {"in": b"", "out": b"", "until": time.monotonic()+float(setting("client_seconds"))}
                            sel.register(conn, selectors.EVENT_READ, c)
                        continue
                    sock, c = key.fileobj, key.data
                    if sock not in clients:
                        continue
                    if events & selectors.EVENT_READ and not c["out"]:
                        try:
                            chunk = sock.recv(65536)
                        except (BlockingIOError, InterruptedError):
                            chunk = None
                        except OSError:
                            drop(sock)
                            continue
                        if chunk == b"":
                            drop(sock)
                            continue
                        c["in"] += chunk or b""
                        if b"\n" in c["in"]:
                            c["out"] = _line(self._reply(c["in"].split(b"\n", 1)[0].decode("utf-8", "replace")))
                            sel.modify(sock, selectors.EVENT_WRITE, c)
                        elif len(c["in"]) > lucy_config.number("knowledge.request_bytes", REQUEST_MAX):
                            drop(sock)
                            continue
                    if events & selectors.EVENT_WRITE and c["out"]:
                        try:
                            c["out"] = c["out"][sock.send(c["out"]):]
                        except (BlockingIOError, InterruptedError):
                            pass
                        except OSError:
                            drop(sock)
                            continue
                        if not c["out"]:
                            drop(sock)
                now = time.monotonic()
                for sock, c in list(clients.items()):
                    if now > c["until"]:
                        drop(sock)
        finally:
            for sock in list(clients):
                drop(sock)
            sel.close()
            self.listener.close()


# ---- command line ---------------------------------------------------------------------------------------------------

def add_flags(parser):
    parser.add_argument("--via", nargs="+", metavar="ID", help="With --recall or --ideas new: ordered idea ids ending at the selected hop")
    parser.add_argument("--recall", metavar="QUERY", help="Search the knowledge library by meaning and keywords")
    parser.add_argument("--kinds", nargs="+", metavar="KIND", help="With --recall: only these kinds (manual, app, ...)")
    parser.add_argument("-k", type=int, default=10, metavar="N", help="With --recall: at most N hits (default 10)")
    parser.add_argument("--knowledge", nargs="+", metavar="CMD", help="The knowledge library: status | reindex [NAME]")
    parser.add_argument("--init", nargs="?", const="", metavar="NAME", help="Initialization recipes: status (no NAME) | "
                        "run init.NAME (config/data/init: machine, apps, manuals, settings, files, lucytop, all)")
    parser.add_argument("--mind", nargs="+", metavar="CMD", help="The state of mind (read-only): show [lucy|luke] | graph | export")


def wanted(args):
    return getattr(args, "recall", None) is not None or bool(getattr(args, "knowledge", None)) or bool(getattr(args, "mind", None)) \
        or getattr(args, "init", None) is not None


def run_cli(args, out=None):
    import sys
    out = out or sys.stdout
    if getattr(args, "mind", None):
        import lucytop.knowledge.mind as lucy_mind
        return lucy_mind.run_cli(args, out)
    if getattr(args, "init", None) is not None:
        import lucytop.knowledge.init as lucy_init
        return lucy_init.run_cli(args.init, out)
    if getattr(args, "knowledge", None):
        import lucytop.knowledge.librarian as lucy_librarian
        return lucy_librarian.run_cli(args.knowledge, out)
    try:
        hits = recall(args.recall, args.kinds, max(1, min(k_max(), int(args.k))), src="owner:cli", local=True, via=getattr(args, "via", None))
    except ValueError as exc:
        print(f"recall: {exc}", file=sys.stderr)
        return 2
    if notice():
        print(f"({notice()})", file=out)
    for h in hits:
        line = " ".join(h["text"].split())
        if origin := h.get("origin"):
            trail = " → ".join(h["path"])
            print(clean(f"found by {origin['rung']} in {origin['store']} · {trail} · {h.get('strength','weak')}", 500), file=out)
        print(f"{h['score']:.4f} {h['why']:<8} {h['kind']:<9} {h['title'] or h['ref']}\n    {line[:160]}", file=out)
    if not hits:
        print("no hits", file=out)
    return 0


def clean(text, most):
    """One entry as data: ANSI and control characters (but newlines) stripped, masked, cut to most characters."""
    text = ANSI.sub("", str(text or ""))
    text = "".join(ch if ch == "\n" or ch.isprintable() else " " for ch in text)
    text = lucy_store.mask_text(text)[0]
    return lucy_layout.cap(text, most)


def quote(text, most):
    """clean(text) as quoted lines ("> ")."""
    return "\n".join("> "+line for line in (clean(text, most).splitlines() or [""]))


def fence(header, lines):
    """A header naming the block as data, then its (already quoted) lines."""
    return "\n".join([f"{clean(header, 300)} ({DATA}):", *lines])
