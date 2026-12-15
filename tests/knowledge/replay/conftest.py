"""The replay harness's marker (doc 51 §6): `replay` tests report a score and never fail the suite on it."""


def pytest_configure(config):
    config.addinivalue_line("markers", "replay: doc 51's replay harness (51c): reports its score, asserts only that it ran")
