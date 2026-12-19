import os

import pytest

from lucytop.models import jobs
from lucytop.plane import models, store


@pytest.mark.parametrize("platform", ["darwin", "linux"])
@pytest.mark.parametrize("memory,suggested", [(8,0), (16,1), (32,2), (64,3), (128,4)])
def test_hardware_suggests_without_selecting_or_installing(platform, memory, suggested, monkeypatch):
    monkeypatch.setattr(jobs, "state", lambda db: {"memory":{"total":memory << 30, "free":4 << 30},
                                                "gpu":{}, "servers":[], "models":[]})
    with store.connect() as db:
        before = db.execute("SELECT COUNT(*) FROM actions").fetchone()[0]
        got = models.hardware(db, platform=platform)
        assert got["platform"] == platform and got["suggested_tier"] == suggested
        assert got["tier"] == 0 and got["local_llm"] is False
        assert got["disk_free_bytes"] > 0
        assert db.execute("SELECT COUNT(*) FROM actions").fetchone()[0] == before


def test_unknown_memory_is_tier_zero(monkeypatch):
    monkeypatch.setattr(jobs, "state", lambda db: {"memory":{"total":None, "free":None}, "gpu":{}, "servers":[], "models":[]})
    monkeypatch.setattr(os, "sysconf", lambda name: (_ for _ in ()).throw(ValueError("unknown")))
    with store.connect() as db:
        got = models.hardware(db)
    assert got["suggested_tier"] == got["tier"] == 0
    assert got["memory"]["total"] is None


def test_registry_adopts_discovered_servers_without_claiming_ownership():
    found = [{"id":"personal", "kind":"openai", "base":"http://127.0.0.1:9999/v1", "up":True}]
    got = models.registry(found)
    personal = next(s for s in got if s["id"] == "personal")
    assert personal["ownership"] == "adopted" and personal["install"] == "found"
    assert personal["start"] is None
    assert next(s for s in got if s["id"] == "ollama")["ownership"] == "adopted"


def test_registry_refuses_remote_and_unpinned_install_metadata(monkeypatch):
    from lucytop.core import config
    original = config.base
    for entry in [
        {"id":"bad", "kind":"ollama", "base":"http://outside.example:11434", "install":"found"},
        {"id":"bad", "kind":"ollama", "base":"http://127.0.0.1:11434", "install":{"url":"https://example.com/server"}},
    ]:
        monkeypatch.setattr(config, "base", lambda path: {"servers":[entry]} if path == "config/data/servers.yaml" else original(path))
        with pytest.raises(ValueError):
            models.registry([])


@pytest.mark.parametrize("server", ["ollama", "lmstudio", "llamacpp"])
def test_owner_endpoint_override_updates_health_and_rejects_remote(settings, server):
    from urllib.parse import urlsplit
    settings(**{"models.server_bases":{server:"http://127.0.0.1:24881"}})
    entry = next(e for e in models.registry([]) if e["id"] == server)
    assert entry["base"] == "http://127.0.0.1:24881"
    assert urlsplit(entry["health"]).netloc == urlsplit(entry["base"]).netloc
    settings(**{"models.server_bases":{server:"http://outside.example:24881"}})
    with pytest.raises(ValueError, match="loopback"):
        models.registry([])
