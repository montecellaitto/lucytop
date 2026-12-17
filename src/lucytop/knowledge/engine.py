"""The vector engine (design 26 §4.6, plan 29 Task 2, preflight F5): exact cosine search with numpy over one float32
matrix held in the librarian's memory. 2.2 ms at 200k vectors on the owner's Mac (26a §1); a server or ANN engine can
replace it behind the same add/remove/search interface.

Per-row meta lives in numpy arrays beside the matrix (kind code, `at`, `archived`, `hard`), so a search mask is one
boolean array: callers pass that array, or a small filter dict (`kinds`, `since`, `archived`, `hard`) compiled to one.
A callable over each row's meta dict is accepted only as a slow fallback.

The snapshot is ONE file (`np.savez`: matrix, ids, meta, model, dim) written to a private temp file beside the target,
fsynced, then `os.replace`d, so a reader or a crash sees the old snapshot or the new one, never a mix. load() never
unpickles (`allow_pickle=False`) and refuses another model or dimension. Not thread-safe: one owner (the librarian)."""
import os
import tempfile
from pathlib import Path

import numpy as np

FILTERS = ("kinds", "since", "archived", "hard")
MIN_NORM = 1e-12   # a row or query with a smaller norm (float64) carries no direction: never stored, never searched


def unit_rows(vecs):
    """(unit float32 rows, ok mask): each row normalised in float64 (so 1e30 entries do not overflow); a row that is not
    finite or has a norm under MIN_NORM (or one past float64) is marked not ok and left zero. Every vector entry point (engine add/load,
    library put_vecs) goes through this, so nothing non-finite or directionless is ever stored."""
    vecs = np.asarray(vecs, dtype=np.float64)
    vecs = vecs.reshape(len(vecs), -1) if vecs.size else vecs.reshape(len(vecs), vecs.shape[-1] if vecs.ndim == 2 else 0)
    with np.errstate(over="ignore", invalid="ignore"):
        norms = np.linalg.norm(vecs, axis=1)
    ok = np.isfinite(vecs).all(axis=1) & np.isfinite(norms) & (norms >= MIN_NORM)
    out = np.zeros_like(vecs)
    out[ok] = vecs[ok]/norms[ok, None]
    return out.astype(np.float32), ok


class NumpyEngine:
    worker = None

    def nearest(self, vec, k, filters, deadline=None):
        """Recall through vec0. Expand shared hashes to chunks, preserving the serving space and its filters."""
        if not self.worker:
            return self.search(vec, k, filters)
        query, ok = unit_rows([vec])
        if not ok[0]:
            return []
        if query.shape[1] != self.dim:
            raise ValueError("wrong query dimension")
        limit = k
        while limit <= 4096:  # sqlite-vec's maximum k
            rows = self.worker.query(self.model, query[0], limit, deadline=deadline)
            if rows is None:
                break
            hits = []
            for key, distance in rows:
                for item in self.chunks.get(key, (key,)):
                    if item not in self._row:
                        continue
                    meta = self.meta(item)
                    if filters.get("kinds") is not None and meta["kind"] not in filters["kinds"]:
                        continue
                    if filters.get("since") is not None and meta["at"] < filters["since"]:
                        continue
                    if any(filters.get(x) is not None and meta[x] != filters[x] for x in ("archived", "hard")):
                        continue
                    hits.append((item, 1-distance))
            if len(hits) >= k or len(rows) < limit:
                return hits[:k]
            limit *= 2
        return self.search(vec, k, filters)

    def __init__(self, model, dim):
        self.model, self.dim = str(model), int(dim)
        self.rejected = 0   # rows refused by add() and load() (not finite or zero norm) since this engine was made
        self._clear()

    def _clear(self, capacity=0):
        self._vecs = np.zeros((capacity, self.dim), dtype=np.float32)
        self._kind = np.zeros(capacity, dtype=np.int32)
        self._at = np.zeros(capacity, dtype=np.float64)
        self._archived = np.zeros(capacity, dtype=bool)
        self._hard = np.zeros(capacity, dtype=bool)
        self._ids, self._row, self._kinds = [], {}, {}

    @property
    def size(self):
        return len(self._ids)

    def ids(self):
        return list(self._ids)

    def _code(self, kind):
        return self._kinds.setdefault(str(kind or ""), len(self._kinds))

    def _grow(self, need):
        if need <= len(self._vecs):
            return
        capacity = max(need, 2*len(self._vecs), 1024)
        for name in ("_vecs", "_kind", "_at", "_archived", "_hard"):
            old = getattr(self, name)
            new = np.zeros((capacity,)+old.shape[1:], dtype=old.dtype)
            new[:len(old)] = old
            setattr(self, name, new)

    def add(self, ids, vecs, meta):
        """Add rows, or replace those whose id is already present. vecs: (n, dim); meta: one dict per id
        (`kind`, `at`, `archived`, `hard`; missing keys are '', 0, False, False). Rows are stored unit length. A row
        that is not finite or has zero norm is skipped (a present id keeps its old row); returns how many were skipped."""
        ids, meta = [str(i) for i in ids], list(meta)
        if not ids and not np.size(vecs) and not meta:
            return 0
        vecs = np.asarray(vecs, dtype=np.float64)
        vecs = vecs.reshape(-1, self.dim) if vecs.size and vecs.size % self.dim == 0 else vecs.reshape(len(vecs), -1)
        if vecs.shape != (len(ids), self.dim) or len(meta) != len(ids):
            raise ValueError(f"expected {len(ids)} rows of {self.dim} and one meta per id")
        vecs, ok = unit_rows(vecs)
        skipped = int((~ok).sum())
        self.rejected += skipped
        self._grow(self.size+len(ids)-skipped)
        for id, vec, item, good in zip(ids, vecs, meta, ok):
            if not good:
                continue
            row = self._row.get(id)
            if row is None:
                row = self._row[id] = len(self._ids)
                self._ids.append(id)
            self._vecs[row] = vec
            self._kind[row] = self._code(item.get("kind"))
            self._at[row] = float(item.get("at") or 0)
            self._archived[row] = bool(item.get("archived"))
            self._hard[row] = bool(item.get("hard"))
        return skipped

    def remove(self, ids):
        """Drop rows by id (unknown ids are ignored); the last row moves into each hole, so the matrix stays dense."""
        for id in ids:
            row = self._row.pop(str(id), None)
            if row is None:
                continue
            last = len(self._ids)-1
            if row != last:
                moved = self._ids[last]
                for name in ("_vecs", "_kind", "_at", "_archived", "_hard"):
                    array = getattr(self, name)
                    array[row] = array[last]
                self._ids[row], self._row[moved] = moved, row
            self._ids.pop()

    def meta(self, id):
        row = self._row[str(id)]
        names = {code: kind for kind, code in self._kinds.items()}
        return {"kind": names.get(int(self._kind[row]), ""), "at": float(self._at[row]),
                "archived": bool(self._archived[row]), "hard": bool(self._hard[row])}

    def vector(self, id):
        """A copy of id's stored unit row, or None when it is not here (memory clusters read their members' rows)."""
        row = self._row.get(str(id))
        return None if row is None else self._vecs[row].copy()

    def mask(self, filters):
        """Compile a filter dict to one boolean array over the rows: `kinds` (any of), `since` (at >= since),
        `archived` and `hard` (equal to the given bool). An unknown key is refused (a typo must not mean 'no filter')."""
        unknown = set(filters)-set(FILTERS)
        if unknown:
            raise ValueError(f"unknown filter {sorted(unknown)}")
        n = self.size
        keep = np.ones(n, dtype=bool)
        if filters.get("kinds") is not None:
            codes = [self._kinds[k] for k in filters["kinds"] if k in self._kinds]
            keep &= np.isin(self._kind[:n], codes)
        if filters.get("since") is not None:
            keep &= self._at[:n] >= float(filters["since"])
        for name in ("archived", "hard"):
            if filters.get(name) is not None:
                keep &= getattr(self, "_"+name)[:n] == bool(filters[name])
        return keep

    def search(self, vec, k, mask=None):
        """Top k rows by cosine to vec, best first: [(id, score)]. mask: None, a boolean array over the rows, a filter
        dict (see mask()), or a callable over each row's meta dict (slow; for tests and rare one-offs)."""
        n, k = self.size, int(k)
        if not n or k <= 0:
            return []
        query = np.asarray(vec, dtype=np.float64).reshape(-1)
        if query.shape != (self.dim,):
            raise ValueError(f"query has {query.size} dimensions, expected {self.dim}")
        query, ok = unit_rows(query[None, :])
        if not ok[0]:
            return []          # a non-finite or zero query has no direction: no neighbours
        with np.errstate(over="ignore", divide="ignore", invalid="ignore"):   # Accelerate's matmul raises spurious
            scores = self._vecs[:n] @ query[0]                               # FP flags on unit rows; checked below
        finite = np.isfinite(scores)
        if mask is not None or not finite.all():
            if mask is None:
                mask = finite
            elif isinstance(mask, dict):
                mask = self.mask(mask)
            elif callable(mask):
                mask = np.fromiter((bool(mask(self.meta(i))) for i in self._ids), dtype=bool, count=n)
            mask = np.asarray(mask)
            if mask.dtype != bool or mask.shape != (n,):
                raise ValueError(f"mask must be a boolean array of {n} rows")
            rows = np.flatnonzero(mask & finite)
            if not len(rows):
                return []
            scores, index = scores[rows], rows
        else:
            index = None
        k = min(k, len(scores))
        top = np.argpartition(-scores, k-1)[:k] if k < len(scores) else np.arange(len(scores))
        top = top[np.argsort(-scores[top], kind="stable")]
        rows = top if index is None else index[top]
        return [(self._ids[r], float(s)) for r, s in zip(rows, scores[top])]

    def save(self, path):
        """Write the snapshot atomically: one np.savez to a private temp file in the same folder, fsync, os.replace."""
        path = Path(path)
        n = self.size
        names = sorted(self._kinds, key=self._kinds.get)
        fd, temp = tempfile.mkstemp(prefix="."+path.name+".", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as out:
                np.savez(out, vecs=self._vecs[:n], ids=np.array(self._ids, dtype=str), kind=self._kind[:n],
                         kinds=np.array(names, dtype=str), at=self._at[:n], archived=self._archived[:n],
                         hard=self._hard[:n], model=np.array(self.model), dim=np.array(self.dim))
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp, path)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
        return path

    def load(self, path):
        """Replace the contents with a snapshot; refuses another model or dimension, and anything needing pickle. Rows
        that are not finite or have zero norm are dropped (counted in `rejected`); the rest are renormalised."""
        try:
            with np.load(Path(path), allow_pickle=False) as snap:
                model, dim = str(snap["model"]), int(snap["dim"])
                if model != self.model or dim != self.dim:
                    raise ValueError(f"snapshot is {model}/{dim}, engine is {self.model}/{self.dim}")
                vecs, ids, kind, names = snap["vecs"], [str(i) for i in snap["ids"]], snap["kind"], snap["kinds"]
                at, archived, hard = snap["at"], snap["archived"], snap["hard"]
        except KeyError as exc:
            raise ValueError(f"not an engine snapshot: {exc}") from None
        n = len(ids)
        if vecs.shape != (n, self.dim) or not all(len(a) == n for a in (kind, at, archived, hard)) or len(set(ids)) != n:
            raise ValueError("snapshot arrays do not line up")
        vecs, ok = unit_rows(vecs)
        if not ok.all():
            self.rejected += int((~ok).sum())
            vecs, kind, at, archived, hard = vecs[ok], kind[ok], at[ok], archived[ok], hard[ok]
            ids = [i for i, good in zip(ids, ok) if good]
            n = len(ids)
        self._clear(n)
        self._vecs[:], self._kind[:], self._at[:] = vecs, kind, at
        self._archived[:], self._hard[:] = archived.astype(bool), hard.astype(bool)
        self._ids, self._row = ids, {id: row for row, id in enumerate(ids)}
        self._kinds = {str(name): code for code, name in enumerate(names)}
        return self
