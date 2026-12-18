"""File summaries (design 26 §4.3, plan 29 Task 6): the frequently used files of the file map get a model-written
summary, as a plan 20 task (`file_summary`, profile memory_text, event trigger knowledge.summary_wanted, low priority,
budgeted, paused by F12). Nothing here calls a model, and nothing here runs outside the librarian.

- wanted(db): files whose usage score reaches knowledge.summary_threshold, that the guard allows, that read as text and
  are new or changed since `summarised` (the file map's mtime is newer), best score first, at most knowledge.summary_batch.
- ask(db, store): publishes one `knowledge.summary_wanted` event per wanted file ({path, text}: the text read through the
  guard, masked, cut so the whole event fits collector.event_bytes). The runner joins the queued events into one call.
  The file's meta records when it was asked, so it is not asked again for knowledge.summary_retry_s.
- apply(db, body): the task's validated answer. Only a file that was asked for, and that the guard still allows, is
  stored: a soft doc (kind file_summary, meta {what, purpose, key_points, related_paths}) whose chunks are the summary
  followed by the file's own text (re-read through the guard, masked, at most knowledge.summary_chunks chunks), then
  `summarised` is set. Embedding happens outside any write transaction. Everything stored is masked.
- decay(db): a summary whose file's score is under half the threshold loses weight, halving every
  knowledge.half_life.file_summary days from when that was first seen; under a quarter of its weight its chunks are
  archived (the library's prune may evict them); used again, it is whole again.

File content is read only through lucy_guard.read (never-read list, size cap); Spotlight text content is never asked
for (guard.MDLS_NAMES names usage metadata only), so a file counts as text-like only when its own bytes decode as UTF-8
without NUL. A file that does not is marked in its row (meta.notext = its mtime) and skipped until it changes."""
import json
import os
import time

import lucytop.core.config as lucy_config
import lucytop.knowledge.guard as lucy_guard
from lucytop.knowledge import fingerprint
import lucytop.knowledge.library as lucy_library
from lucytop.knowledge.indexers.base import chunk
from lucytop.plane import store as lucy_store

TOPIC = "knowledge.summary_wanted"
KIND = "file_summary"
SOURCE = "summaries"
ARCHIVE_BELOW = 0.25   # a decayed summary under this share of its weight is archived
KEY_POINTS, RELATED = 8, 8   # most kept of each list in an answer
SLACK = 64   # bytes kept free in an event for its envelope


def _setting(key):
    return lucy_config.get("knowledge."+key)


def _json(text):
    try:
        value = json.loads(text) if text else {}
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _text(path):
    """The file's masked text, or None: refused by the guard, not UTF-8, binary (NUL) or empty."""
    try:
        data = lucy_guard.read(path)
        if b"\0" in data[:8192]:
            return None
        data.decode("utf-8")
    except (lucy_guard.Refused, OSError, UnicodeDecodeError):
        return None
    text = lucy_guard.clean(data)
    return text if text.strip() else None


def _mark(db, changes):
    """Merge {path: {key: value | None}} into the files' meta (None removes the key), in one short transaction."""
    if not changes:
        return
    with lucy_library.write(db):
        for path, update in changes.items():
            row = db.execute("SELECT meta FROM files WHERE path=?", (path,)).fetchone()
            if row is None:
                continue
            meta = _json(row[0])
            for key, value in update.items():
                if value is None:
                    meta.pop(key, None)
                else:
                    meta[key] = value
            db.execute("UPDATE files SET meta=? WHERE path=?", (json.dumps(meta, sort_keys=True) if meta else None, path))


def wanted(db, limit=None, now=None, state=None):
    """Paths to summarise now (see the module doc); read-only apart from marking a file that is not text."""
    now = time.time() if now is None else now
    limit = max(0, int(_setting("summary_batch")) if limit is None else int(limit))
    retry = float(_setting("summary_retry_s"))
    out, notext = [], {}
    rows = db.execute("SELECT path, mtime, meta FROM files WHERE kind='file' AND score>=? AND "
                      "(summarised IS NULL OR mtime>summarised) ORDER BY score DESC, path",
                      (float(_setting("summary_threshold")),))
    for path, mtime, meta in rows:
        if len(out) >= limit:
            break
        meta = _json(meta)
        if (meta.get("asked") is not None and now-float(meta["asked"]) < retry) or meta.get("notext") == mtime:
            continue
        if not lucy_guard.allowed(path)[0]:
            continue
        if state is not None:
            text = fingerprint.look(db, state, path)
        else:
            hit = fingerprint.cached(db, path)
            text = hit[0] if hit else _text(path)
        if text is None:
            notext[path] = {"notext": mtime}
            continue
        out.append(path)
    _mark(db, notext)
    return out


def request(path, text=None):
    """The event payload {path, text} for one file, or None (refused, not text, or a path masking would change). The
    text is cut at a line end so the JSON event fits collector.event_bytes whole (a cut event is useless)."""
    from lucytop.plane.store import mask_text
    if mask_text(path)[0] != path:
        return None
    if text is None:
        text = _text(path)
    if text is None:
        return None
    room = int(lucy_config.get("collector.event_bytes"))-SLACK
    lo, hi = 0, len(text)
    while lo < hi:   # the longest prefix whose event fits
        mid = (lo+hi+1)//2
        if len(json.dumps({"path": path, "text": text[:mid]}).encode()) <= room:
            lo = mid
        else:
            hi = mid-1
    cut = text[:lo]
    if lo < len(text) and "\n" in cut and cut.rindex("\n") > lo//2:
        cut = cut[:cut.rindex("\n")]
    return {"path": path, "text": cut} if cut.strip() else None


def ask(db, store, now=None):
    """Publish knowledge.summary_wanted for each wanted file (source librarian); returns the paths asked."""
    now = time.time() if now is None else now
    asked = []
    for path in wanted(db, now=now, state=store):
        hit = fingerprint.cached(db, path)
        payload = request(path, hit[0]) if hit else None
        if payload is None:
            _mark(db, {path: {"notext": (db.execute("SELECT mtime FROM files WHERE path=?", (path,)).fetchone() or [None])[0]}})
            continue
        lucy_store.publish(store, TOPIC, "librarian", payload)
        _mark(db, {path: {"asked": now, "look": hit[1]}})
        asked.append(path)
    return asked


def _line(value, size):
    from lucytop.plane.store import mask_text
    return " ".join(mask_text(str(value))[0].split())[:size]


def _known(db, path):
    return not lucy_guard.never(path) and db.execute("SELECT 1 FROM files WHERE path=?", (path,)).fetchone() is not None


def apply(db, body, embedder=None, now=None):
    """Store the task's answer (see the module doc); returns the paths stored. Never raises for a bad answer."""
    now = time.time() if now is None else now
    items = body.get("summaries") if isinstance(body, dict) else None
    if not isinstance(items, list):
        return []
    stored, model = [], getattr(embedder, "model", None) if embedder is not None else None
    for item in items[:max(1, int(_setting("summary_batch")))]:
        path = item.get("path") if isinstance(item, dict) else None
        if not isinstance(path, str):
            continue
        row = db.execute("SELECT mtime, meta FROM files WHERE path=? AND kind='file'", (path,)).fetchone()
        if row is None or _json(row[1]).get("asked") is None or not lucy_guard.allowed(path)[0]:
            continue   # only what was asked for, and the guard decides again now
        hit = fingerprint.cached(db, path)
        asked = _json(row[1]).get("look")
        if asked and (not hit or hit[1] != asked):
            _mark(db, {path: {"asked": None, "look": None}})
            continue
        text = hit[0] if hit else _text(path)
        if text is None:
            continue
        what, purpose = _line(item.get("what") or "", lucy_config.number("knowledge.summary_line_chars", 300)), _line(item.get("purpose") or "", lucy_config.number("knowledge.summary_line_chars", 300))
        points = [_line(p, lucy_config.number("knowledge.summary_point_chars", 200)) for p in (item.get("key_points") if isinstance(item.get("key_points"), list) else [])
                  if isinstance(p, str) and p.strip()][:lucy_config.number("knowledge.summary_key_points", KEY_POINTS)]
        related = [p for p in dict.fromkeys(item.get("related_paths") if isinstance(item.get("related_paths"), list) else [])
                   if isinstance(p, str) and p != path and _known(db, p)][:lucy_config.number("knowledge.summary_related", RELATED)]
        name = os.path.basename(path)
        summary = "\n".join([f"{name}: {what}", f"Purpose: {purpose}"]+[f"- {p}" for p in points]
                            +([f"Related: {', '.join(related)}"] if related else []))
        chunks = [summary]+chunk(text)[:max(0, int(_setting("summary_chunks")))]
        doc = {"id": f"{KIND}:{path}", "kind": KIND, "source": SOURCE, "ref": path, "title": name, "hard": False,
               "version": row[0], "at": now, "importance": 1.0,
               "meta": {"what": what, "purpose": purpose, "key_points": points, "related_paths": related}}
        try:
            hashes = lucy_library.upsert_doc(db, doc, chunks, model)
        except ValueError:
            continue   # a path masking would change is never stored
        with lucy_library.write(db):
            db.execute("UPDATE chunks SET importance=1.0, archived=0 WHERE doc=?", (doc["id"],))
            db.execute("UPDATE files SET summarised=? WHERE path=?", (row[0], path))
        _mark(db, {path: {"asked": None, "notext": None}})
        _embed(db, embedder, hashes)
        stored.append(path)
    return stored


def _embed(db, embedder, hashes):
    """Vectors for the new chunks, embedded outside any transaction then stored; a failure leaves them missing (the
    librarian fills them later) and the summary keyword-searchable."""
    batch = max(1, int(_setting("embed_batch")))
    for i in range(0, len(hashes), batch):
        texts = lucy_library.texts(db, hashes[i:i+batch])
        slice_ = [h for h in hashes[i:i+batch] if h in texts]
        if not slice_:
            continue
        try:
            vecs = embedder.embed([texts[h] for h in slice_])
        except Exception:
            return
        lucy_library.put_vecs(db, embedder.model, slice_, vecs)


def decay(db, now=None):
    """Age the summaries of files that are no longer used (see the module doc); returns how many docs changed weight."""
    now = time.time() if now is None else now
    half = float(_setting("summary_threshold"))/2
    span = float(_setting("half_life.file_summary"))*86400
    changed = 0
    for id, ref, meta in db.execute("SELECT id, ref, meta FROM docs WHERE kind=?", (KIND,)).fetchall():
        score = db.execute("SELECT score FROM files WHERE path=?", (ref,)).fetchone()
        low = score is None or (score[0] or 0) < half
        meta = _json(meta)
        if low:
            since = float(meta.setdefault("low_since", now))
            weight = 0.5**(max(0.0, now-since)/span) if span > 0 else 0.0
            archived = int(weight < lucy_config.number("knowledge.summary_archive_below", ARCHIVE_BELOW))
        else:
            meta.pop("low_since", None)
            weight, archived = 1.0, 0
        with lucy_library.write(db):
            moved = db.execute("UPDATE chunks SET importance=?, archived=? WHERE doc=? AND (importance IS NOT ? OR archived IS NOT ?)",
                               (weight, archived, id, weight, archived)).rowcount
            db.execute("UPDATE docs SET meta=? WHERE id=?", (json.dumps(meta, sort_keys=True), id))
        changed += bool(moved)
    return changed
