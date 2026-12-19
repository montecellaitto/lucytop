from lucytop.plane import api, readers, store
from lucytop.jobs import metrics
from tests.helpers import until


def test_one_shot_client_never_collects_when_daemon_is_absent(monkeypatch):
    from lucytop.plane import collector
    def forbidden(*args, **kwargs):
        raise AssertionError("a client must not collect")
    monkeypatch.setattr(collector, "collect_once", forbidden)
    assert readers.fetch([metrics.cpu]) == {}


def test_curses_cache_gets_snapshot_and_changed_state_through_api(monkeypatch, settings):
    settings(**{"bus.poll_seconds":.02, "bus.reconnect_seconds":.05})
    def forbidden(*args, **kwargs):
        raise AssertionError("a client must not collect")
    monkeypatch.setattr(readers, "spawn_collector", forbidden)
    server = api.Server()
    sample = None
    try:
        assert server.start(), server.error
        with store.connect() as db:
            store.write(db, store.local_host(), "cpu", [("CPU","1%")], 2)
        sample = readers.ApiSamples([metrics.cpu], "test")
        def shows(text):
            sample.tick()
            return sample.rows(metrics.cpu) == [("CPU",text)]
        assert until(lambda: shows("1%"))
        with store.connect() as db:
            store.write(db, store.local_host(), "cpu", [("CPU","2%")], 2)
        assert until(lambda: shows("2%"))
        with store.connect() as db:
            assert "cpu" in store.wanted(db, store.local_host(), __import__('time').time())
    finally:
        if sample is not None:
            sample.close()
        server.stop()
