import threading
from types import SimpleNamespace

import pytest

from lucytop.plane import models, store
from lucytop.models import actions


def test_model_operation_holds_connection_lease_until_exit(monkeypatch):
    from lucytop.plane import api
    from tests.helpers import until
    manager = models.Manager(threading.Event())
    monkeypatch.setattr(actions, "live", lambda server: ({"up":True, "kind":"ollama"}, SimpleNamespace()))
    def dispatch(method, params):
        if method == "lease.acquire":
            return manager.acquire(params["server"])
        manager.release(params["id"])
        return {}
    server = api.Server(dispatch=dispatch)
    try:
        assert server.start()
        with actions._lease("ollama"):
            assert list(manager.leases.values()) == ["ollama"]
            assert manager.idle == {}
        assert until(lambda:not manager.leases)
        assert "ollama" in manager.idle
    finally:
        server.stop()


def test_last_lease_idle_stop_requires_live_ownership_proof(monkeypatch, settings):
    settings(**{"models.idle_seconds":5})
    clock = [0]
    manager = models.Manager(threading.Event(), clock=lambda:clock[0])
    monkeypatch.setattr(actions, "live", lambda server: ({"up":True, "kind":"ollama"}, SimpleNamespace()))
    proof = [None]
    monkeypatch.setattr(actions, "proof", lambda *args: (proof[0], ""))
    stopped = []
    monkeypatch.setattr(actions, "_signal", lambda pid, sig:stopped.append(pid))
    first, second = manager.acquire("ollama"), manager.acquire("ollama")
    proof[0] = 42
    manager.release(first["id"])
    clock[0] = 10
    manager.step()
    assert stopped == []
    manager.release(second["id"])
    clock[0] = 16
    proof[0] = None  # adopted or PID reused since the lease
    manager.step()
    assert stopped == []
    proof[0] = 42
    lease = manager.acquire("ollama")
    manager.release(lease["id"])
    clock[0] = 22
    manager.step()
    assert stopped == [42]


def test_pause_and_missing_server_never_start_unasked(monkeypatch):
    from lucytop.plane import pause
    manager = models.Manager(threading.Event())
    monkeypatch.setattr(actions, "live", lambda server: ({"up":False, "kind":"ollama"}, None))
    with pytest.raises(ValueError, match="opt"):
        manager.acquire("ollama")
    with store.connect() as db:
        pause.on(db, "cli")
    with pytest.raises(ValueError, match="paused"):
        manager.acquire("ollama")


def test_exited_managed_child_is_reaped_and_reported_unhealthy():
    manager = models.Manager(threading.Event())
    manager.processes["ollama"] = SimpleNamespace(poll=lambda:1)
    manager.leases["active"] = "ollama"
    manager.step()
    assert manager.processes == {} and manager.phases["ollama"] == "unhealthy"
    assert manager.leases == {"active":"ollama"}


def test_failed_model_acquire_releases_lease_and_starts_idle_dial(monkeypatch):
    manager = models.Manager(threading.Event())
    monkeypatch.setattr(actions, "live", lambda server: ({"up":True, "kind":"ollama"}, SimpleNamespace(models=lambda:[])))
    with pytest.raises(ValueError, match="missing"):
        manager.acquire("ollama", "missing")
    assert manager.leases == {} and manager.phases["ollama"] == "idle"
    assert "ollama" in manager.idle


def test_default_switch_requires_real_evidence(monkeypatch):
    with pytest.raises(ValueError, match="eval"):
        models.check_switch({"recall":.8}, {"recall":.7}, True)
    with pytest.raises(ValueError, match="tool"):
        models.check_switch({"recall":.8}, {"recall":.9}, False)
    models.check_switch({"recall":.8}, {"recall":.9}, True)


def test_managed_start_record_resolves_to_durable_event_and_live_proof(monkeypatch):
    ready = iter([False, True])
    monkeypatch.setattr(actions, "live", lambda server: ({"up":next(ready, True), "kind":"ollama"}, SimpleNamespace()))
    proc = SimpleNamespace(pid=42, poll=lambda:None, wait=lambda timeout:0)
    monkeypatch.setattr(models.subprocess, "Popen", lambda *args, **kwargs:proc)
    monkeypatch.setattr(models.shutil, "which", lambda name:"/scratch/ollama")
    monkeypatch.setattr(actions, "_lstart", lambda pid:"same start time")
    monkeypatch.setattr(actions, "_listens", lambda *args:True)
    monkeypatch.setattr(actions, "_alive", lambda pid:True)
    monkeypatch.setattr(actions, "_argv0", lambda pid:"ollama")
    manager = models.Manager(threading.Event())
    lease = manager.acquire("ollama", enable=True)
    with store.connect() as db:
        assert actions.proof(db, "ollama", "ollama")[0] == 42
        monkeypatch.setattr(actions, "_lstart", lambda pid:"reused pid")
        assert actions.proof(db, "ollama", "ollama")[0] is None
    manager.release(lease["id"])


def test_switch_failure_leaves_profile_unchanged(tmp_path, monkeypatch):
    import json
    from lucytop.knowledge import evals
    from lucytop.llm import gateway
    from lucytop.lucy import settings
    report = {"format":1, "inputs":{"day":"same"}, "embedder":"fake", "metrics":{"day.hit_rate":1}}
    folder = tmp_path/"evals"
    folder.mkdir()
    for name in ("baseline.json", "latest.json"):
        (folder/name).write_text(json.dumps(report))
    monkeypatch.setattr(evals, "folder", lambda:folder)
    monkeypatch.setattr(evals, "run", lambda *args:0)
    monkeypatch.setattr(evals, "report", lambda *args:0)
    monkeypatch.setattr(gateway, "tool_probe", lambda *args:False)
    saved = []
    monkeypatch.setattr(settings, "set_file", lambda *args:saved.append(args))
    with pytest.raises(ValueError, match="tool"):
        models.switch("test", "ollama", "local", threading.Event())
    assert saved == []
