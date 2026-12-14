"""Shared fixtures for the knowledge library tests (plan 29). No test here downloads or loads a real model: FakeEmbedder
stands in for MiniLM everywhere except the one test marked needs_model (LUCYTOP_TEST_MODEL_DIR, skipped without it)."""
import hashlib
import os
import re
import unicodedata
from pathlib import Path

import numpy as np
import pytest

DIM = 384


def _norm(text):
    return unicodedata.normalize("NFKC", str(text)).casefold()


class FakeEmbedder:
    """Deterministic stand-in for MiniLM: each normalised token is hashed (sha256) into one of 384 buckets with a sign,
    the buckets are summed and the row made unit length, so texts sharing tokens get similar vectors. A text without
    tokens gets the hash of its whole normalised text. Same Embedder shape: model, dim, embed(texts) -> float32 rows."""
    model, dim = "fake-384", DIM

    def __init__(self):
        self.calls = []

    def _row(self, text):
        vec, tokens = np.zeros(DIM, dtype=np.float32), re.findall(r"\w+", _norm(text)) or [_norm(text)]
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            vec[int.from_bytes(digest[:4], "big") % DIM] += 1.0 if digest[4] & 1 else -1.0
            vec[int.from_bytes(digest[5:9], "big") % DIM] += 0.5 if digest[9] & 1 else -0.5
        norm = float(np.linalg.norm(vec))
        return vec/norm if norm else np.full(DIM, 1/np.sqrt(DIM), dtype=np.float32)

    def embed(self, texts):
        texts = list(texts)
        self.calls.append(texts)
        return np.array([self._row(t) for t in texts], dtype=np.float32).reshape(len(texts), DIM)


@pytest.fixture
def fake_embedder():
    return FakeEmbedder()


@pytest.fixture
def library_dir(tmp_path):
    """A scratch folder for a knowledge.sqlite3 (never the data folder)."""
    folder = tmp_path/"library"
    folder.mkdir(mode=0o700)
    return folder


@pytest.fixture
def model_dir():
    """The real MiniLM files for needs_model tests: only LUCYTOP_TEST_MODEL_DIR, never the data folder or a download."""
    folder = os.environ.get("LUCYTOP_TEST_MODEL_DIR")
    if not folder or not (Path(folder)/"model.onnx").is_file() or not (Path(folder)/"tokenizer.json").is_file():
        pytest.skip("needs_model: set LUCYTOP_TEST_MODEL_DIR to a folder with model.onnx and tokenizer.json")
    return Path(folder)
