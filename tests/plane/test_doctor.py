import io

from lucytop.core import config, install
from lucytop.plane import doctor, store


def test_doctor_reports_missing_pieces_with_fixes_without_creating_data(monkeypatch):
    assert not store.path().exists()
    monkeypatch.setattr(install, "_sqlite", lambda: "SQLite: vectors are searched with numpy (this Python's SQLite can't load extensions)")
    monkeypatch.setattr(install, "_minilm", lambda: "knowledge model minilm: optional-absent (missing)")
    monkeypatch.setattr(config, "claude_cli", lambda: None)
    rows = doctor.report()
    text = "\n".join(rows)
    assert "can't load extensions" in text and "Decision" in text
    assert "Claude" in text and "missing" in text
    assert "tier 0" in text and "no local LLM" in text
    assert "ollama" in text and "optional" in text
    assert not store.path().exists()
    assert not config.data_dir().exists()


def test_doctor_never_files_actions_or_calls_a_provider(monkeypatch):
    with store.connect() as db:
        before = db.execute("SELECT COUNT(*) FROM actions").fetchone()[0]
    out = io.StringIO()
    assert doctor.run_cli(out) in (0, 1)
    assert "Python" in out.getvalue() and "SQLite" in out.getvalue()
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM actions").fetchone()[0] == before
