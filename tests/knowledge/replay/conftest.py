"""The replay harness's marker (doc 51 §6): `replay` tests report a score and never fail the suite on it."""


def pytest_configure(config):
    config.addinivalue_line("markers", "replay: doc 51's replay harness (51c): reports its score, asserts only that it ran")


def embedder():
    """The days' embedder: the fake one, or the real MiniLM from LUCYTOP_TEST_MODEL_DIR (a copy, never the data folder or
    a download; doc 51's tag bar runs both days once on it)."""
    import hashlib
    import os
    from pathlib import Path

    from tests.knowledge.conftest import FakeEmbedder
    folder = os.environ.get("LUCYTOP_TEST_MODEL_DIR")
    if not folder:
        return FakeEmbedder()
    import lucytop.knowledge.embed as lucy_embed
    digests = {k: hashlib.sha256((Path(folder)/f).read_bytes()).hexdigest() for k, f in lucy_embed.FILES.items()}
    got = lucy_embed.load("minilm", folder=Path(folder), digests=digests)
    assert got is not None, lucy_embed.reason()
    return got
