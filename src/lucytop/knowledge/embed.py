"""The embedder (design 26 §4.1, plan 29 Task 1): MiniLM (all-MiniLM-L6-v2, 384 dimensions) over onnxruntime, one
session in the librarian process only (the collector never embeds), `knowledge.threads` intra-op threads, at most
`knowledge.max_tokens` tokens per text, mean pooling, unit rows.

The model files are loaded only from a local folder (`<data folder>/models/<name>/`, put there by the installer's
"Knowledge model" step after the owner's yes), never fetched: no hub, no URL. Each file is read once (no symlink
followed, a regular file, size capped), its sha256 checked against the pin in `knowledge.models.<name>`, and the
same bytes are handed to onnxruntime and tokenizers, so what was checked is what is loaded. The data folder is on the
guard's never-read list (it is for indexed content), so these files are LucyTop's own and read here, not through it.

load() returns None with reason() set when the pin is empty, a file is missing or its hash differs, the runtime is not
installed, or onnxruntime refuses the model: LucyTop then stays keyword-only. numpy, onnxruntime and tokenizers are
imported lazily, so importing this module never needs them.

The embedder switch (plan 35 T3, design 26 §4.10): `knowledge.embedder` names the runtime load() gives by default:
minilm (above), ollama (OllamaEmbedder: `POST /api/embed` on the registry's loopback ollama, model
`knowledge.ollama_model`, its `dim` from the first answer) or none (keyword-only). A kind's vectors never change model in
place: vectors are keyed (chunk hash, model), a switch builds the new set beside the old and swaps that kind only when
the set is complete, and it starts only after the owner approves a `model` Decision (verb `reembed`): it spends time and
compute. propose_switch() opens it, step_switch() carries it out in bounded slices, switching() reports it."""
import hashlib
import os
import stat
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

import lucytop.core.config as lucy_config

if TYPE_CHECKING:
    import numpy as np

FILES = {"model": "model.onnx", "tokenizer": "tokenizer.json"}
RUNTIMES = ("minilm", "ollama", "none")   # what knowledge.embedder may name (the set is fixed here, in code)
MAX_FILE = 1 << 30   # bytes: a model file larger than this is refused (MiniLM's is ~90 MB)


@runtime_checkable
class Embedder(Protocol):
    model: str
    dim: int

    def embed(self, texts: list[str]) -> "np.ndarray":
        """float32 rows, one per text, each of unit length."""


_lock = threading.Lock()
_cache = {}            # (kind, folder) -> Embedder
_why = ""
_used = 0.0


def folder(kind="minilm"):
    """Where the installer puts the model's files: <data folder>/models/<kind>/."""
    return lucy_config.data_dir()/"models"/kind


_folder = folder   # load()'s folder argument shadows the name


def pins(kind="minilm"):
    """{"model": sha256, "tokenizer": sha256} pinned in knowledge.models.<kind> ("" = not pinned); KeyError if unknown."""
    entry = lucy_config.get("knowledge.models")[kind]
    return {name: str(entry.get(f"sha256_{name}") or "").strip().lower() for name in FILES}


def reason():
    """Why the last load() returned None ("" after a successful load)."""
    return _why


def last_used():
    """time.monotonic() of the last load or embed."""
    return _used


def _touch():
    global _used
    _used = time.monotonic()


def _read(path):
    """The file's bytes: no symlink followed, a regular file, at most MAX_FILE bytes. OSError otherwise."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(f"{path.name} is not a regular file")
        if st.st_size > MAX_FILE:
            raise OSError(f"{path.name} is larger than {MAX_FILE >> 20} MB")
        chunks, size = [], 0
        while size <= MAX_FILE:
            chunk = os.read(fd, 1 << 22)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        if size > MAX_FILE:
            raise OSError(f"{path.name} grew past {MAX_FILE >> 20} MB")
        return b"".join(chunks)
    finally:
        os.close(fd)


def tokens(text):
    """A rough token count, as the indexers chunk (indexers/base.py tokens): a word or four characters, whichever is more."""
    text = str(text)
    return max(len(text.split()), len(text)//4)


def slices(texts, size):
    """Index lists of at most size texts each: in order, or (knowledge.sort_by_length) shortest first, so each slice
    holds texts of about one length and pads little (design 38 §3.4)."""
    order = list(range(len(texts)))
    if lucy_config.get("knowledge.sort_by_length"):
        order.sort(key=lambda i: tokens(texts[i]))
    return [order[i:i+size] for i in range(0, len(order), max(1, int(size)))]


def truncate(text, kind):
    """text cut to knowledge.truncate.<kind> tokens (a word or four characters each), at a word boundary; unchanged
    for a kind without a cut. Short kinds (statement, change) never pay for a long tail."""
    most = (lucy_config.get("knowledge.truncate") or {}).get(kind)
    text = str(text)
    if not most or tokens(text) <= int(most):
        return text
    out = " ".join(text.split()[:int(most)])
    if len(out) > 4*int(most):
        out = out[:4*int(most)].rsplit(" ", 1)[0] if " " in out[:4*int(most)] else out[:4*int(most)]
    return out


class MiniLM:
    """One ONNX session and its tokenizer; embed() runs in slices of knowledge.embed_batch, mean-pools over the attention mask and normalises."""

    def __init__(self, kind, session, tokenizer):
        self.model, self._session, self._tokenizer = kind, session, tokenizer
        self._inputs = {i.name for i in session.get_inputs()}
        last = session.get_outputs()[0].shape[-1]
        self.dim = last if isinstance(last, int) else 384

    def embed(self, texts):
        """Rows for texts, run in slices of knowledge.embed_batch texts, so peak memory is bounded whatever len(texts).
        With knowledge.sort_by_length the slices are cut from the texts sorted by length (design 38 §3.4), so a slice is
        not padded to one long outlier; the rows come back in the order of texts."""
        import numpy as np
        texts = [str(t) for t in texts]
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        size = max(1, int(lucy_config.get("knowledge.embed_batch")))
        out = np.empty((len(texts), self.dim), dtype=np.float32)
        for rows in slices(texts, size):
            out[rows] = self._batch([texts[i] for i in rows])
        _touch()
        return out

    def _batch(self, texts):
        import numpy as np
        enc = self._tokenizer.encode_batch(texts)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        given = {"input_ids": np.array([e.ids for e in enc], dtype=np.int64), "attention_mask": mask,
                 "token_type_ids": np.array([e.type_ids for e in enc], dtype=np.int64)}
        hidden = self._session.run(None, {k: v for k, v in given.items() if k in self._inputs})[0]
        weights = mask[..., None].astype(np.float32)
        pooled = (hidden*weights).sum(axis=1)/np.clip(weights.sum(axis=1), 1e-9, None)
        return pooled/np.clip(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12, None)


def _build(kind, model, tokenizer, threads, max_tokens):
    """An Embedder from the checked bytes (model) and text (tokenizer.json). Raises on any runtime failure."""
    import onnxruntime as ort
    from tokenizers import Tokenizer
    tok = Tokenizer.from_str(tokenizer)
    tok.enable_truncation(max_length=max_tokens)
    pad = tok.token_to_id("[PAD]")
    tok.enable_padding(pad_id=0 if pad is None else pad, pad_token="[PAD]")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads, opts.inter_op_num_threads = threads, 1
    opts.log_severity_level = 3
    return MiniLM(kind, ort.InferenceSession(model, sess_options=opts, providers=["CPUExecutionProvider"]), tok)


class OllamaEmbedder:
    """Embeddings from the registry's loopback ollama (llm/adapters/http.py Ollama.embed): one bounded request per
    slice of knowledge.embed_batch texts. model is "ollama:<name>" (its vectors never mix with another model's); dim is
    0 until the first answer gives it, and an answer of another size afterwards is refused."""

    def __init__(self, adapter, name, timeout=None, keep_alive=None):
        self.adapter, self.name, self.model, self.dim = adapter, str(name), f"ollama:{name}", 0
        self.timeout, self.keep_alive = timeout, keep_alive
        self.digest = None
        if self.name.startswith("qwen3-embedding"):
            self.digest = str(lucy_config.get("knowledge.qwen.digest") or "")
            self.model += "@"+self.digest

    def embed(self, texts):
        import numpy as np
        texts = [str(t) for t in texts]
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        size = max(1, int(lucy_config.get("knowledge.embed_batch")))
        timeout = self.timeout if self.timeout is not None else float(lucy_config.get("knowledge.ollama_timeout"))
        parts = []
        for start in range(0, len(texts), size):
            pin = {"digest": self.digest} if self.digest is not None else {}
            rows = np.asarray(self.adapter.embed(texts[start:start+size], self.name, timeout, self.keep_alive, **pin), dtype=np.float64)
            if self.dim and rows.shape[1] != self.dim:
                raise ValueError(f"{self.model} answered {rows.shape[1]} dimensions, expected {self.dim}")
            self.dim = int(rows.shape[1])
            parts.append(rows)
        rows = np.concatenate(parts)
        norms = np.linalg.norm(rows, axis=1, keepdims=True)
        _touch()
        return (rows/np.where(norms > 0, norms, 1.0)).astype(np.float32)


def _ollama(name=None):
    """An OllamaEmbedder over the registry's ollama entry (kept, so its dim stays known); None with reason() set when
    there is no such adapter or its base is not loopback."""
    global _why
    import lucytop.llm.gateway as lucy_llm
    from lucytop.llm.adapters.http import Ollama, loopback
    name = str(name or lucy_config.get("knowledge.ollama_model") or "").strip()
    adapter = lucy_llm.ADAPTERS.get("ollama")
    if not name or not isinstance(adapter, Ollama):
        _why = "knowledge.embedder ollama: no ollama adapter or no knowledge.ollama_model — keyword-only"
        return None
    if not loopback(adapter.base):
        _why = f"knowledge.embedder ollama: {adapter.base} is not loopback — keyword-only"
        return None
    with _lock:
        key = ("ollama", adapter.base, name, lucy_config.get("knowledge.qwen.digest"))
        hit = _cache.get(key)
        if hit is None:
            hit = _cache[key] = OllamaEmbedder(adapter, name)
    _why = ""
    return hit


def load(kind=None, folder=None, digests=None):
    """The embedder for kind (None: knowledge.embedder), loaded once and kept (one session); None with reason() set
    when LucyTop must stay keyword-only. For minilm, folder/digests default to <data folder>/models/<kind>/ and the pins
    in knowledge.models.<kind>; ollama is OllamaEmbedder (no file, no download); none is keyword-only."""
    global _why
    if kind is None:
        kind = str(lucy_config.get("knowledge.embedder") or "minilm")
    if kind == "none":
        _why = "knowledge.embedder is none — keyword-only"
        return None
    if kind == "ollama":
        return _ollama()
    with _lock:
        try:
            want = digests if digests is not None else pins(kind)
        except (KeyError, TypeError, AttributeError):
            _why = f"no model {kind!r} in knowledge.models — keyword-only"
            return None
        where = os.fspath(folder if folder is not None else _folder(kind))
        hit = _cache.get((kind, where))
        if hit is not None:
            _touch()
            _why = ""
            return hit
        if not all(want.get(name) for name in FILES):
            _why = f"knowledge model {kind} not pinned (knowledge.models.{kind} sha256 empty) — keyword-only"
            return None
        try:
            import numpy  # noqa: F401
            import onnxruntime  # noqa: F401
            import tokenizers  # noqa: F401
        except ImportError as exc:
            _why = f"numpy/onnxruntime/tokenizers not installed ({exc}) — keyword-only"
            return None
        got = {}
        for name, file in FILES.items():
            path = Path(where)/file
            try:
                got[name] = _read(path)
            except FileNotFoundError:
                _why = f"knowledge model {kind}: missing {file} in {where} — keyword-only (./install.sh offers it)"
                return None
            except OSError as exc:
                _why = f"knowledge model {kind}: cannot read {file} ({exc.strerror or exc}) — keyword-only"
                return None
            if hashlib.sha256(got[name]).hexdigest() != want[name].lower():
                _why = f"knowledge model {kind}: {file} sha256 differs from the pin — keyword-only"
                return None
        try:
            emb = _build(kind, got["model"], got["tokenizer"].decode("utf-8"), int(lucy_config.get("knowledge.threads")),
                         int(lucy_config.get("knowledge.max_tokens")))
        except Exception as exc:   # onnxruntime and tokenizers raise their own types: any failure means keyword-only
            _why = f"knowledge model {kind} could not load ({type(exc).__name__}: {str(exc)[:200]}) — keyword-only"
            return None
        _cache[(kind, where)] = emb
        _touch()
        _why = ""
        return emb


def unload():
    """Drop every loaded session (the next load() reads and checks the files again)."""
    with _lock:
        _cache.clear()


def idle_check(now=None):
    """Unload after knowledge.idle_unload_s without a load or embed (the librarian calls this from its loop)."""
    if _cache and (time.monotonic() if now is None else now)-_used > float(lucy_config.get("knowledge.idle_unload_s")):
        unload()


# ---- the switch (plan 35 T3): one kind at a time, built beside the old vectors, swapped when complete ---------------

SWITCH, ACTIVE, DECLINED = "embed.switch", "embed.active", "embed.declined"   # library meta keys (JSON)
REEMBED = "reembed"   # the model Decision's verb (plane/actions.py LIBRARIAN_VERBS: the librarian carries it, not the runner)
CLOSED = ("rejected", "expired", "stale", "failed", "unknown")


def _json(kdb, key, default):
    import json
    import lucytop.knowledge.library as lucy_library
    raw = lucy_library.meta(kdb, key)
    try:
        got = json.loads(raw) if raw else default
    except ValueError:
        return default
    return got if isinstance(got, type(default)) else default


def _put(kdb, key, value):
    import json
    import lucytop.knowledge.library as lucy_library
    with lucy_library.write(kdb):
        lucy_library.set_meta(kdb, key, None if value is None else json.dumps(value, sort_keys=True))


def active(kdb) -> dict:
    """{kind: target} the library serves now (a kind not listed is served by the default target)."""
    routes = {str(k): str(v) for k, v in _json(kdb, ACTIVE, {}).items()}
    name = str(lucy_config.get("knowledge.ollama_model"))
    if "long" in routes.values() and name.startswith("qwen3-embedding"):
        key = name+"@"+str(lucy_config.get("knowledge.qwen.digest"))
        if not kdb.execute("SELECT 1 FROM spaces WHERE space=? AND state='active' AND coverage=1", (key,)).fetchone():
            return {k: v for k, v in routes.items() if v != "long"}
    return routes


def _counts(kdb, kind, model):
    total = kdb.execute("SELECT COUNT(DISTINCT hash) FROM chunks WHERE kind=? AND archived=0", (kind,)).fetchone()[0]
    have = kdb.execute("SELECT COUNT(DISTINCT c.hash) FROM chunks c JOIN vecs v ON v.hash=c.hash AND v.model=? "
                       "WHERE c.kind=? AND c.archived=0", (model, kind)).fetchone()[0]
    return {"have": int(have), "total": int(total)}


def switching(kdb, models=None) -> dict:
    """{"active": {kind: target}, "switch": {action, state, moves, enable} | None, "declined": {...} | None,
    "progress": {kind: {have, total}}} (progress only for the moving kinds whose target's model is in models)."""
    sw = _json(kdb, SWITCH, {}) or None
    progress = {}
    for kind, target in ((sw or {}).get("moves") or {}).items():
        emb = (models or {}).get(target)
        if emb is not None:
            progress[kind] = _counts(kdb, kind, emb.model)
    return {"active": active(kdb), "switch": sw, "declined": _json(kdb, DECLINED, {}) or None, "progress": progress}


def propose_switch(kdb, sdb, moves, enable=(), source="librarian", title=None) -> int | None:
    """Open the `model` Decision for moving kinds to new targets ({kind: target}); one switch at a time. Returns the
    action id (the open one when the same moves are already proposed), or None when nothing moves, another switch is
    open, or the owner declined exactly these moves before (not asked again until the wish changes)."""
    import lucytop.plane.actions as lucy_actions
    moves = {str(k): str(v) for k, v in dict(moves).items() if active(kdb).get(str(k)) != str(v)}
    if not moves:
        return None
    sw = _json(kdb, SWITCH, {})
    if sw:
        return sw.get("action") if sw.get("moves") == moves else None
    if (_json(kdb, DECLINED, {}) or {}).get("moves") == moves:
        return None
    enable = sorted({str(e) for e in enable})
    payload = {"verb": REEMBED, "moves": moves, "enable": enable}
    what = ", ".join(f"{k} → {v}" for k, v in sorted(moves.items()))
    i = lucy_actions.propose(sdb, "model", title or f"re-embed {what}"+(f" (turns on {', '.join(enable)})" if enable else ""),
                             "spends", source, payload)
    _put(kdb, SWITCH, {"action": i, "state": "proposed", "moves": moves, "enable": enable})
    _put(kdb, DECLINED, None)
    return i


def _missing(kdb, kind, model, limit):
    import lucytop.knowledge.library as lucy_library
    return [r[0] for r in kdb.execute(
        "SELECT DISTINCT c.hash FROM chunks c WHERE c.kind=? AND c.archived=0 AND NOT EXISTS "
        f"(SELECT 1 FROM vecs v WHERE v.hash=c.hash AND v.model=?) AND {lucy_library.VECTORLESS} LIMIT ?",
        (kind, model, int(limit)))]


def step_switch(kdb, sdb, models, stop=lambda: False, batch=None, on_enable=None) -> str | None:
    """One bounded piece of the open switch. models: {target: Embedder} that may run now (a target missing here
    waits). A proposed switch waits for the owner; approved, it is started (F12 holds it: actions.start) and finished at
    once (the work is the librarian's, tracked here, never retried by the runner), on_enable(space) runs for each
    space it turns on, and the moving kinds are embedded in slices of batch until stop(); when every moving kind has a
    vector for each of its chunks the kinds swap (active updated) and "swapped" is returned. A rejected, expired or stale
    Decision closes the switch ("declined"). None while waiting or not done."""
    import lucytop.knowledge.library as lucy_library
    import lucytop.plane.actions as lucy_actions
    sw = _json(kdb, SWITCH, {})
    if not sw:
        return None
    if sw.get("state") == "proposed":
        a = lucy_actions.get(sdb, sw.get("action"))
        if a is None or a.state in CLOSED or a.state == "done":
            _put(kdb, DECLINED, {"moves": sw.get("moves"), "state": a.state if a else "gone"})
            _put(kdb, SWITCH, None)
            return "declined"
        if a.state != "approved" or not lucy_actions.start(sdb, a.id, check=lucy_actions._model_check):
            return None
        lucy_actions.finish(sdb, a.id, True, note="re-embedding in the librarian (built beside the old vectors)")
        for space in sw.get("enable") or ():
            if on_enable is not None:
                on_enable(space)
        sw["state"] = "building"
        _put(kdb, SWITCH, sw)
    size = max(1, int(batch or lucy_config.get("knowledge.embed_batch")))
    for kind, target in sorted((sw.get("moves") or {}).items()):
        emb = models.get(target)
        if emb is None:
            return None
        tried = set()   # a vector put_vecs refuses (not finite) leaves its hash missing: tried once per call, then skipped
        while not stop():
            todo = [h for h in _missing(kdb, kind, emb.model, size+len(tried)) if h not in tried][:size]
            if not todo:
                break
            tried.update(todo)
            texts = lucy_library.texts(kdb, todo)
            todo = [h for h in todo if h in texts]
            if todo:
                lucy_library.put_vecs(kdb, emb.model, todo, embed_texts(emb, [texts[h] for h in todo], [kind]*len(todo)))
        if stop():
            return None
        if _missing(kdb, kind, emb.model, 1):
            return None
    long = models.get("long")
    kinds = [k for k, t in sw["moves"].items() if t == "long"]
    if kinds and getattr(long, "digest", None) is not None:
        from lucytop.knowledge import spaces
        if not spaces.compare(kdb, models, kinds, stop):
            if stop():
                return None
            _put(kdb, DECLINED, {"moves": sw["moves"], "state": "no measured improvement"})
            _put(kdb, SWITCH, None)
            return "declined"
    now = active(kdb)
    now.update(sw.get("moves") or {})
    _put(kdb, ACTIVE, now)
    _put(kdb, SWITCH, None)
    return "swapped"


def describe():
    """One line for the installer (--check too; read-only, never creates the library): the configured runtime, the
    kinds the library serves from another target, and the open switch."""
    import json
    import sqlite3
    import lucytop.storage.db as lucy_db
    kind = str(lucy_config.get("knowledge.embedder") or "minilm")
    line = f"knowledge embedder: {kind}" + (f" ({lucy_config.get('knowledge.ollama_model')})" if kind == "ollama" else "")
    path, got = lucy_config.data_dir()/"knowledge.sqlite3", {}
    if path.is_file() and not path.is_symlink():
        try:
            db = lucy_db.connect(path, "knowledge", "ro", .2)
            try:
                got = dict(db.execute("SELECT key, value FROM meta WHERE key IN (?, ?)", (SWITCH, ACTIVE)).fetchall())
            finally:
                db.close()
        except sqlite3.Error:
            got = {}
    try:
        sw, act = json.loads(got.get(SWITCH) or "{}"), json.loads(got.get(ACTIVE) or "{}")
    except ValueError:
        sw, act = {}, {}
    moved = ", ".join(f"{k} on {v}" for k, v in sorted(act.items())) if isinstance(act, dict) else ""
    what = ", ".join(f"{k} → {v}" for k, v in sorted((sw.get("moves") or {}).items())) if isinstance(sw, dict) else ""
    return (line + (f"; {moved}" if moved else "")
            + (f"; switch {sw.get('state')}: {what} (Decision #{sw.get('action')})" if what else "; no switch open"))


def embed_texts(embedder, texts, kinds=None):
    """embedder.embed(texts) after the per-kind cut (truncate; kinds: one kind per text, or None): the entry the
    library's own embedding goes through (indexers, the switch)."""
    texts = list(texts)
    if kinds is not None:
        texts = [truncate(t, k) for t, k in zip(texts, kinds)]
    return embedder.embed(texts)
