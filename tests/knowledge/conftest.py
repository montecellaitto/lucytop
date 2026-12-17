"""Shared fixtures for the knowledge library tests (plan 29). No test here downloads or loads a real model: FakeEmbedder
stands in for MiniLM everywhere except the one test marked needs_model (LUCYTOP_TEST_MODEL_DIR, skipped without it)."""
import os
from pathlib import Path

import pytest

from lucytop.knowledge.replay import DIM, HashEmbedder as FakeEmbedder  # noqa: F401  (the replay's stand-in for MiniLM)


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
