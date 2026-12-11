import os
from pathlib import Path

import pytest

# Captured before any test patches HOME: the user's real data folder, which no test may change.
REAL = Path(os.path.expanduser("~"))/"Library/Application Support/LucyTop"


def listing(root):
    found = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs + files:
            path = os.path.join(folder, name)
            try:
                found[path] = os.lstat(path).st_mtime_ns
            except OSError:
                pass
    return found


def pytest_configure(config):
    config.addinivalue_line("markers", "real_start_collector: keep lucytop.start_collector (its spawn stays stubbed)")


def pytest_sessionstart(session):
    session.config._real_before = listing(REAL)


def pytest_sessionfinish(session, exitstatus):
    before, after = session.config._real_before, listing(REAL)
    changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    if changed:
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        lines = [f"The real data folder {REAL} changed during the test session:"] + [f"  {p}" for p in changed]
        if reporter:
            reporter.write_line("\n".join(lines), red=True)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    """Every test gets its own HOME, so lucy_config.data_dir() and ~ never reach the real folders."""
    home = tmp_path/"home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


@pytest.fixture(autouse=True)
def no_real_collector(request, monkeypatch):
    """main_page()/restore_main() start ensure_collector in a detached child; never let a test spawn one."""
    import lucytop
    monkeypatch.setattr(lucytop, "_spawn", lambda *a, **k: None)
    if not request.node.get_closest_marker("real_start_collector"):
        monkeypatch.setattr(lucytop, "start_collector", lambda: None)
