"""config/schema.yaml apply flags must tell the truth: a "live" key changes a running reader once settings.yaml
changes (lucy_config re-stats it about once a second); a "restart" key is read once when a process starts.
Each test pins a representative key to the code path that reads it."""
import time

import pytest

import lucytop.core.config as lucy_config
import lucytop.lucy.settings as lucy_settings


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    lucy_config.reset()
    yield
    lucy_config.reset()


def apply(key):
    return lucy_settings.spec(key)["apply"]


def change(key, value):
    lucy_settings.set_value(key, value)
    lucy_config.reset()  # what the ~1 s re-stat of settings.yaml does in a running process


def test_collector_beat_seconds_is_live():
    import lucytop.plane.collector as lucy_collector
    now = [100.0]
    c = lucy_collector.Collector("testhost", {}, "all", clock=lambda: now[0])
    try:
        c.step()
        change("lucytop.yaml:collector.beat_seconds", 60)
        now[0] += 30  # past the default beat (5 s), inside the new one: no heartbeat
        before = c.db.total_changes
        c.step()
        assert c.db.total_changes == before
    finally:
        c.close()
        c.pool.shutdown(wait=True)   # the beat's marks refresh opens the store on the pool: done before HOME goes
    assert apply("lucytop.yaml:collector.beat_seconds") == "live"


def test_collector_floor_seconds_is_read_when_the_collector_starts():
    import lucytop.plane.collector as lucy_collector
    c = lucy_collector.Collector("testhost", {}, "all")
    try:
        change("lucytop.yaml:collector.floor_seconds", 900)
        assert c.floor == 300
    finally:
        c.pool.shutdown(wait=True)
    assert apply("lucytop.yaml:collector.floor_seconds") == "restart"


def test_job_intervals_are_read_when_a_process_starts():
    import lucytop.plane.collector as lucy_collector
    import lucytop.jobs.metrics as m
    before = m.JOBS[m.cpu]
    change("lucytop.yaml:intervals.jobs.cpu", before+7)
    assert lucy_config.get("intervals.jobs.cpu") == before+7      # the config says so at once...
    assert lucy_collector.default_jobs()["cpu"][1] == before       # ...but the running collector's JOBS do not
    assert apply("lucytop.yaml:intervals.jobs.cpu") == "restart"


def test_control_refresh_seconds_is_live():
    import lucytop.ui.control as ctl
    c = ctl.Control("services", clock=lambda: 1000.0)
    change("lucytop.yaml:ui.control.refresh_seconds", 77)
    c._services({"status": {}}, None)
    assert c.due == 1077.0
    assert apply("lucytop.yaml:ui.control.refresh_seconds") == "live"


def test_layout_shares_are_read_at_each_resize():
    import unittest.mock as mock
    import lucytop.cli as lucytop
    calls = []
    change("lucytop.yaml:ui.layout.rail_min", 40)
    seen = {}
    real = lucy_config.get
    def spy(path):
        seen[path] = real(path)
        return seen[path]
    with mock.patch.object(lucytop, "main_call", lambda *a: calls.append(a) or ""), mock.patch.object(lucy_config, "get", spy):
        lucytop.size_main(268, 52, "%1", "%2", "%3", "", "", "%4")
    assert seen["ui.layout"]["rail_min"] == 40
    assert apply("lucytop.yaml:ui.layout.rail_min") == "live"


def test_lazy_models_are_read_per_request_and_limits_at_start():
    import inspect
    import lucytop.lazy.terminal as lazy_terminal
    # read per request: Session names the profile and the gateway reads its model on every start(), never a module constant
    import lucytop.llm.gateway as lucy_llm
    assert 'lucy_llm.start("lazy_answer"' in inspect.getsource(lazy_terminal.Session)
    assert "profile(name)" in inspect.getsource(lucy_llm._routes) and "_routes(name, model)" in inspect.getsource(lucy_llm.route)
    assert "_routes(name, model)" in inspect.getsource(lucy_llm.start)
    assert "lucy_config.get(\"lazy.context.selection_minutes\")" in inspect.getsource(lazy_terminal.Session)
    assert lazy_terminal.CALL_LIMIT and lazy_terminal.L
    assert apply("lucytop.yaml:llm.profiles.lazy_answer.model") == "live"
    assert apply("lucytop.yaml:lazy.timeouts.call") == "restart"     # CALL_LIMIT, a module constant
    assert apply("lucytop.yaml:limits.checks_total") == "restart"    # L, read at import into the agent prompt


def test_module_constants_are_restart():
    import lucytop.lucy.mcp as lucy_mcp
    import lucytop.ui.system_log as lucy_system_log
    lines = lucy_mcp.MAX_LINES
    change("lucytop.yaml:limits.read_pane_lines", lines+1)
    assert lucy_mcp.MAX_LINES == lines
    assert apply("lucytop.yaml:limits.read_pane_lines") == "restart"
    exts = list(lucy_system_log.LOGS["extensions"])
    change("data/system_logs.yaml:extensions", exts+["zzz"])
    assert list(lucy_system_log.LOGS["extensions"]) == exts
    assert apply("data/system_logs.yaml:extensions") == "restart"
