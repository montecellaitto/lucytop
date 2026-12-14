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
imported lazily, so importing this module never needs them."""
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


class MiniLM:
    """One ONNX session and its tokenizer; embed() runs in slices of knowledge.embed_batch, mean-pools over the attention mask and normalises."""

    def __init__(self, kind, session, tokenizer):
        self.model, self._session, self._tokenizer = kind, session, tokenizer
        self._inputs = {i.name for i in session.get_inputs()}
        last = session.get_outputs()[0].shape[-1]
        self.dim = last if isinstance(last, int) else 384

    def embed(self, texts):
        """Rows for texts, run in slices of knowledge.embed_batch texts, so peak memory is bounded whatever len(texts)."""
        import numpy as np
        texts = [str(t) for t in texts]
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        size = max(1, int(lucy_config.get("knowledge.embed_batch")))
        out = np.empty((len(texts), self.dim), dtype=np.float32)
        for start in range(0, len(texts), size):
            out[start:start+size] = self._batch(texts[start:start+size])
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


def load(kind="minilm", folder=None, digests=None):
    """The embedder for kind, loaded once and kept (one session); None with reason() set when LucyTop must stay
    keyword-only. folder/digests default to <data folder>/models/<kind>/ and the pins in knowledge.models.<kind>."""
    global _why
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
