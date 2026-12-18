"""The library file `<data folder>/knowledge.sqlite3` (design 26 §4.1, plan 29 Task 2, preflight F4/F7/F9): the machine
baseline documents and their chunks, every vector, the FTS5 index and the file map. Rebuildable: delete it and
re-index, nothing is lost. Only the librarian writes it. WAL, the file 0600, its folder 0700.

- `docs` one row per source (`id`, `kind`, `source` = the indexer, `ref`, `title`, `hard`, `version`, `at`, `meta`).
- `chunks` keyed by (doc, seq) (`id` = sha256 of doc and seq) with `hash` = sha256 of the normalised text, so docs that
  share text (a man page's SEE ALSO, a licence) never collide, and equal texts share one vector.
- `vecs(hash, model)` the vectors (float32 bytes): a model change needs no chunk rewrite, only vectors for the new model.
  A vector whose hash no chunk references any more is deleted with its last chunk.
- `fts(title, path, body, ref UNINDEXED, kind UNINDEXED)` one row per chunk, `rowid` = the chunk's `n` (its INTEGER
  PRIMARY KEY, so VACUUM never renumbers it) and `ref` = the chunk id, so a hit maps back to its chunk. Rows that are not chunks (the file map's `file:<path>` rows, Task 5) use
  negative rowids so they can never meet a chunk's.
- `files` the file map; `meta(key, value)`.

Everything stored is masked first (`store.mask_text(...)[0]`, F7); a doc whose id or ref masking would change is
refused (never stored raw). Each writer commits before it returns: nothing here holds a write transaction while the
caller embeds (F9: upsert_doc → texts → embed outside any transaction → put_vecs). prune() keeps the file under
`knowledge.max_mb`, evicting archived soft chunks oldest first in bounded batches; hard chunks of present docs never go."""
import hashlib
import json
import sqlite3
import time
import unicodedata
from pathlib import Path

import numpy as np

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.storage.vec as lucy_vec
from lucytop.lazy.baseline import private
from lucytop.knowledge.engine import unit_rows
from lucytop.plane.store import mask_text, private_dir

FILE = "knowledge.sqlite3"
SCHEMA_VERSION = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS docs(id TEXT PRIMARY KEY, kind TEXT, source TEXT, ref TEXT, title TEXT, hard INTEGER DEFAULT 0,
  version TEXT, at REAL, meta TEXT);
CREATE INDEX IF NOT EXISTS docs_source ON docs(source);
CREATE TABLE IF NOT EXISTS chunks(n INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, doc TEXT NOT NULL, seq INTEGER NOT NULL, hash TEXT NOT NULL,
  text TEXT, kind TEXT, hard INTEGER DEFAULT 0, at REAL, last_access REAL, importance REAL DEFAULT 0,
  archived INTEGER DEFAULT 0, UNIQUE(doc, seq));
CREATE INDEX IF NOT EXISTS chunks_hash ON chunks(hash);
CREATE INDEX IF NOT EXISTS chunks_evict ON chunks(archived, hard, last_access);
CREATE TABLE IF NOT EXISTS vecs(hash TEXT NOT NULL, model TEXT NOT NULL, dim INTEGER, vec BLOB,
  PRIMARY KEY(hash, model)) WITHOUT ROWID;
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(title, path, body, ref UNINDEXED, kind UNINDEXED,
  tokenize='porter unicode61');
CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, kind TEXT, size INTEGER, mtime REAL, owner TEXT, score REAL,
  summarised REAL, meta TEXT);
CREATE TABLE IF NOT EXISTS item_vecs(item TEXT, space TEXT, model TEXT, digest TEXT, dim INTEGER, vec BLOB, at REAL,
  PRIMARY KEY(item,space)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS item_space ON item_vecs(space);
CREATE TABLE IF NOT EXISTS fingerprints(key TEXT PRIMARY KEY, fp TEXT, summary TEXT, item TEXT, bus_id INTEGER,
  seen_at REAL, local_only INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS spaces(space TEXT PRIMARY KEY, model TEXT, digest TEXT, state TEXT, coverage REAL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""


def _setting(key):
    return lucy_config.get("knowledge."+key)


def path():
    return lucy_config.data_dir()/FILE


def _open(file):
    wait = int(_setting("busy_timeout_ms"))
    db = lucy_db.connect(file, "knowledge", timeout=wait/1000, isolation_level=None)   # autocommit: transactions are explicit
    try:
        db.vec = lucy_vec.load(db)[0]
        if not _has_meta(db) or meta(db, "schema_version") != str(SCHEMA_VERSION):
            with _write(db):
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        db.execute(statement)
                _set_meta(db, "vec.dirty", "1")
                db.execute("INSERT OR REPLACE INTO meta VALUES('schema_version', ?)", (str(SCHEMA_VERSION),))
        if db.vec and meta(db, "vec.dirty"):
            with _write(db):
                lucy_vec.rebuild(db)
        return db
    except BaseException:
        db.close()
        raise


def _has_meta(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone() is not None


def connect(file=None):
    """A connection to the library (created when missing) that the caller closes. The folder must be the owner's and
    0700 (created 0700); a damaged file is set aside (`.corrupt-<time>`) and a fresh one started: it is rebuildable."""
    file = Path(file) if file else path()
    root = file.parent
    lucy_config.private_folder(root)
    if not private_dir(root) or file.is_symlink():
        raise PermissionError("Expected a private LucyTop data directory for the knowledge library")
    private(file)
    try:
        db = _open(file)
    except sqlite3.DatabaseError as exc:
        if isinstance(exc, sqlite3.OperationalError) and "not a database" not in str(exc) and "malformed" not in str(exc):
            raise
        file.rename(file.with_name(f"{file.name}.corrupt-{int(time.time())}"))
        for ext in ("-wal", "-shm"):
            file.with_name(file.name+ext).unlink(missing_ok=True)
        private(file)
        db = _open(file)
    private(file)
    return db


class _write:
    """One short write transaction (BEGIN IMMEDIATE ... COMMIT, ROLLBACK on error)."""
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.db.execute("BEGIN IMMEDIATE")
        return self.db

    def __exit__(self, kind, *_):
        if kind is None:
            try:
                self.db.execute("COMMIT")
                return
            except BaseException:
                self._rollback()
                raise
        self._rollback()   # the body's own error propagates, never one from the rollback

    def _rollback(self):
        try:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
        except sqlite3.Error:
            pass


def write(db):
    """One short write transaction on db (BEGIN IMMEDIATE ... COMMIT, ROLLBACK on error), for the file map's batches.
    Never held while embedding (F9)."""
    return _write(db)


def set_meta(db, key, value):
    """Set (None: delete) one meta value; inside the caller's write transaction."""
    _set_meta(db, key, value)


def meta(db, key):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def _set_meta(db, key, value):
    if value is None:
        db.execute("DELETE FROM meta WHERE key=?", (key,))
    else:
        db.execute("INSERT OR REPLACE INTO meta VALUES(?, ?)", (key, str(value)))


def normalise(text):
    """The form a chunk's hash is taken over: NFKC, whitespace runs to one space, trimmed."""
    return " ".join(unicodedata.normalize("NFKC", str(text)).split())


def text_hash(text):
    """sha256 of the normalised, masked text: the key its vectors are stored under."""
    return hashlib.sha256(normalise(mask_text(str(text))[0]).encode("utf-8")).hexdigest()


def chunk_id(doc, seq):
    return hashlib.sha256(f"{doc}\0{int(seq)}".encode("utf-8")).hexdigest()


def _mask(value):
    if isinstance(value, str):
        return mask_text(value)[0]
    if isinstance(value, dict):
        return {k: _mask(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_mask(v) for v in value]
    return value


def _unused(db, hashes):
    for h in hashes:
        if not db.execute("SELECT 1 FROM chunks WHERE hash=?", (h,)).fetchone():
            lucy_vec.remove(db, db.execute("SELECT model,hash,0 FROM vecs WHERE hash=?", (h,)).fetchall())
            db.execute("DELETE FROM vecs WHERE hash=?", (h,))


def drop_items(db, items):
    for key in items:
        lucy_vec.remove(db, db.execute("SELECT model,item,space='related' FROM item_vecs WHERE item=?", (key,)).fetchall())
        db.execute("DELETE FROM item_vecs WHERE item=?", (key,))


def put_item(db, key, space, model, digest, vector, at):
    data, ok = unit_rows([vector])
    if not ok[0]:
        return
    blob = data[0].tobytes()
    db.execute("INSERT OR REPLACE INTO item_vecs VALUES(?,?,?,?,?,?,?)", (key, space, model, digest, len(vector), blob, at))
    lucy_vec.put(db, model, len(vector), [(key, blob)], space == "related")


def _drop_chunks(db, rows):
    """Delete chunks (rowid, id, hash) with their FTS rows and every vector no chunk references any more."""
    if not rows:
        return
    db.executemany("DELETE FROM fts WHERE rowid=?", [(r[0],) for r in rows])
    db.executemany("DELETE FROM chunks WHERE rowid=?", [(r[0],) for r in rows])
    _unused(db, {r[2] for r in rows})


def upsert_doc(db, doc, chunks, model=None, current=None):
    """Write one doc and its chunk texts (masked) in one short transaction, committed before returning. A chunk whose
    hash is unchanged keeps its row, FTS row and vector; changed ones are rewritten and chunks past the new end removed.
    Returns the distinct hashes of this doc that lack a vector for `model`, in chunk order (to embed outside any
    transaction, then put_vecs); `model=None` (keyword-only) returns []. Raises ValueError for a doc whose id or ref
    masking would change. None when the source changed before the write lock was acquired."""
    id, ref = str(doc["id"]), str(doc.get("ref") or "")
    if mask_text(id)[0] != id or mask_text(ref)[0] != ref:
        raise ValueError("doc id or ref holds a secret: not stored")
    kind, hard, at = mask_text(str(doc.get("kind") or ""))[0], int(bool(doc.get("hard"))), float(doc.get("at") or time.time())
    source = mask_text(str(doc.get("source") or ""))[0]
    version = None if doc.get("version") is None else mask_text(str(doc["version"]))[0]
    title = mask_text(str(doc.get("title") or ""))[0]
    texts = [mask_text(str(c))[0] for c in chunks]
    hashes = [hashlib.sha256(normalise(t).encode("utf-8")).hexdigest() for t in texts]
    importance = float(doc.get("importance") or 0)
    with _write(db):
        if current is not None and not current():
            return None
        before = db.execute("SELECT kind, ref, title, hard, meta FROM docs WHERE id=?", (id,)).fetchone()
        relabel = not before or before[:4] != (kind, ref, title, hard)
        meta = doc.get("meta") or {}
        if before and source == "experience" and kind == "line" and "intake" not in meta:
            # The coalesced pass must retain the original event and its cause.
            previous = json.loads(before[4] or "{}")
            if intake := previous.get("intake"):
                meta = {**meta, "intake": intake}
                if previous.get("local_only"):
                    meta["local_only"] = True
        db.execute("INSERT INTO docs(id, kind, source, ref, title, hard, version, at, meta) VALUES(?,?,?,?,?,?,?,?,?) "
                   "ON CONFLICT(id) DO UPDATE SET kind=excluded.kind, source=excluded.source, ref=excluded.ref, "
                   "title=excluded.title, hard=excluded.hard, version=excluded.version, at=excluded.at, meta=excluded.meta",
                   (id, kind, source, ref, title, hard, version, at, json.dumps(_mask(meta), sort_keys=True)))
        old = {seq: (rowid, cid, h) for rowid, cid, seq, h in
               db.execute("SELECT rowid, id, seq, hash FROM chunks WHERE doc=?", (id,))}
        _drop_chunks(db, [old.pop(seq) for seq in sorted(old) if seq >= len(texts)])
        stale = []
        for seq, (text, h) in enumerate(zip(texts, hashes)):
            if seq in old and old[seq][2] == h:
                if not relabel:
                    continue
                db.execute("UPDATE chunks SET kind=?, hard=? WHERE rowid=?", (kind, hard, old[seq][0]))
                db.execute("UPDATE fts SET title=?, path=?, kind=? WHERE rowid=?", (title, ref, kind, old[seq][0]))
                continue
            if seq in old:
                stale.append(old[seq][2])
                db.execute("DELETE FROM fts WHERE rowid=?", (old[seq][0],))
                db.execute("UPDATE chunks SET hash=?, text=?, kind=?, hard=?, at=?, last_access=?, importance=?, "
                           "archived=0 WHERE rowid=?", (h, text, kind, hard, at, at, importance, old[seq][0]))
                rowid = old[seq][0]
            else:
                rowid = db.execute("INSERT INTO chunks(id, doc, seq, hash, text, kind, hard, at, last_access, importance)"
                                   " VALUES(?,?,?,?,?,?,?,?,?,?)",
                                   (chunk_id(id, seq), id, seq, h, text, kind, hard, at, at, importance)).lastrowid
            db.execute("INSERT INTO fts(rowid, title, path, body, ref, kind) VALUES(?,?,?,?,?,?)",
                       (rowid, title, ref, text, chunk_id(id, seq), kind))
        _unused(db, set(stale))
        if model is None:
            return []
        have = {h for h in set(hashes)
                if db.execute("SELECT 1 FROM vecs WHERE hash=? AND model=?", (h, model)).fetchone()}
    return list(dict.fromkeys(h for h in hashes if h not in have))


def touch(db, ids, now=None):
    """recall's batched access bump (design 33 §F.2 touch): only the chunks' last_access changes, in one short
    committed transaction."""
    ids = list(ids)
    if ids:
        now = time.time() if now is None else now
        with _write(db):
            db.executemany("UPDATE chunks SET last_access=? WHERE id=?", [(now, i) for i in ids])


def remove_doc(db, id):
    """Remove a doc with its chunks, FTS rows and the vectors no other chunk shares; returns the removed chunk ids
    (for the engine). One short committed transaction."""
    with _write(db):
        rows = db.execute("SELECT rowid, id, hash FROM chunks WHERE doc=?", (str(id),)).fetchall()
        _drop_chunks(db, rows)
        db.execute("DELETE FROM docs WHERE id=?", (str(id),))
    return [r[1] for r in rows]


def orphans(db, seen_ids, source):
    """Remove the docs of indexer `source` that its last pass did not see; returns how many were removed."""
    seen = {str(i) for i in seen_ids}
    gone = [r[0] for r in db.execute("SELECT id FROM docs WHERE source=?", (str(source),)) if r[0] not in seen]
    for id in gone:
        remove_doc(db, id)
    return len(gone)


def texts(db, hashes):
    """{hash: stored (masked) text} for the given hashes (read-only; for the embedder)."""
    out = {}
    for h in dict.fromkeys(hashes):
        row = db.execute("SELECT text FROM chunks WHERE hash=? LIMIT 1", (h,)).fetchone()
        if row:
            out[h] = row[0]
    return out


VECTORLESS = "NOT EXISTS (SELECT 1 FROM docs d WHERE d.id=c.doc AND json_extract(d.meta, '$.vectorless'))"


def missing(db, model, limit=None):
    """Hashes that some chunk references but that lack a vector for `model` (after a model change or a stopped pass). A
    doc whose meta says vectorless (an active memory: its vector is the engine's memory:<id> row) never gets one."""
    sql = ("SELECT DISTINCT c.hash FROM chunks c WHERE NOT EXISTS (SELECT 1 FROM vecs v WHERE v.hash=c.hash AND v.model=?)"
           f" AND {VECTORLESS}" + (" LIMIT ?" if limit else ""))
    return [r[0] for r in db.execute(sql, (model, int(limit)) if limit else (model,))]


def put_vecs(db, model, hashes, vecs):
    """Store vectors (one row per hash, stored unit-length float32) in one short transaction. Call it after embedding,
    never inside a transaction (F9). Hashes no chunk references any more (removed while embedding) are skipped. A row
    that is not finite or has (near) zero norm is never stored: its hash stays missing(), it is counted in meta
    `knowledge.rejected_vecs`, and the number rejected is returned."""
    vecs = np.asarray(vecs, dtype=np.float64)
    hashes = list(hashes)
    if vecs.ndim != 2 or len(vecs) != len(hashes):
        raise ValueError(f"expected {len(hashes)} vector rows")
    vecs, ok = unit_rows(vecs)
    rejected = int((~ok).sum())
    with _write(db):
        if rejected:
            _set_meta(db, "knowledge.rejected_vecs", int(meta(db, "knowledge.rejected_vecs") or 0)+rejected)
        for h, vec, good in zip(hashes, vecs, ok):
            if good and db.execute("SELECT 1 FROM chunks WHERE hash=? LIMIT 1", (h,)).fetchone():
                db.execute("INSERT OR REPLACE INTO vecs(hash, model, dim, vec) VALUES(?,?,?,?)",
                           (h, model, int(vecs.shape[1]), vec.tobytes()))
                lucy_vec.put(db, model, len(vec), [(h, vec.tobytes())])
    return rejected


def snapshots_mb():
    """MB of the vector engine snapshots (knowledge-vectors*.npz in the data folder; design 37 R3: they count towards
    knowledge.max_mb)."""
    total = 0
    for f in lucy_config.data_dir().glob("knowledge-vectors*.npz"):
        try:
            total += f.lstat().st_size
        except OSError:
            pass
    return total/(1 << 20)


def used_mb(db):
    """Used MB of the library: its used pages plus the vector snapshots."""
    page, count, free = (db.execute(f"PRAGMA {p}").fetchone()[0] for p in ("page_size", "page_count", "freelist_count"))
    return (count-free)*page/(1 << 20)+snapshots_mb()


def prune(db, now=None):
    """Keep the library under `knowledge.max_mb`: over it, evict archived chunks that are soft, or hard but whose doc is
    gone, oldest (last access) first, `knowledge.evict_batch` per short transaction, down to `knowledge.target_pct` of
    the cap, for at most `knowledge.pass_seconds`. Hard chunks of present docs are never evicted. Still over the cap
    after the pass with nothing left to evict sets meta `knowledge.full`; under it clears the flag. Meta
    `knowledge.pruned` records `now` (the last pass).
    Returns {evicted, used_mb, full}."""
    now = time.time() if now is None else now
    cap, target = float(_setting("max_mb")), float(_setting("max_mb"))*float(_setting("target_pct"))/100
    batch, deadline = max(1, int(_setting("evict_batch"))), time.monotonic()+float(_setting("pass_seconds"))
    evicted, exhausted = 0, False
    if used_mb(db) > cap:
        while used_mb(db) > target:
            with _write(db):
                rows = db.execute("SELECT c.rowid, c.id, c.hash FROM chunks c WHERE c.archived=1 AND (c.hard=0 OR NOT "
                                  "EXISTS (SELECT 1 FROM docs d WHERE d.id=c.doc)) ORDER BY COALESCE(c.last_access, c.at, 0), c.rowid "
                                  "LIMIT ?", (batch,)).fetchall()
                _drop_chunks(db, rows)
            evicted += len(rows)
            if len(rows) < batch:
                exhausted = True
                break
            if time.monotonic() >= deadline:
                break
    used = used_mb(db)
    full = used > cap and exhausted
    with _write(db):
        _set_meta(db, "knowledge.full", "1" if full else None)
        _set_meta(db, "knowledge.pruned", now)
    return {"evicted": evicted, "used_mb": used, "full": full}
