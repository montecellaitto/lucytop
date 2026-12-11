import pytest


@pytest.fixture(autouse=True)
def no_real_collector(monkeypatch):
    """main_page()/restore_main() start ensure_collector in a detached child; never let a test spawn one."""
    import lucytop
    monkeypatch.setattr(lucytop, "_spawn", lambda *a, **k: None, raising=False)
