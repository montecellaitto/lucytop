import json
import os
import sqlite3
import time
from unittest.mock import patch

import lucytop.lazy.baseline as baseline
import lucytop.lazy.machine as lazy_machine
import lucytop.lazy.optimize as opt
import lucytop.core.config as lucy_config
import lucytop.plane.store as store


def seed(core_age=0, sections=None):
    host = store.local_host()
    now = time.time()
    with store.connect() as db:
        with db:
            rows = [("core", "core", "Core: macOS test machine", now-core_age)]
            for name, text in (sections or {}).items():
                rows.append((name, "section", text, now-core_age))
            for ref, tier, text, at in rows:
                db.execute("INSERT OR REPLACE INTO documents(id,kind,ref,host,at,text,meta) VALUES(?,?,?,?,?,?,?)",
                           (f"summary:{host}:{ref}", "summary", ref, host, now, text,
                            json.dumps({"tier": tier, "as_of": at, "chars": len(text), "priority": 0})))


def machine_md():
    path = baseline.database().with_name("Machine.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    for folder in (path.parent, path.parent.parent):
        folder.chmod(0o700)
    return path


def lookup(request):
    facts = dict(request=request, conversation=[])
    opt.lookup(facts, baseline.Trace())
    return facts.get("machine_reference")


def test_lazy_uses_summary_core():
    seed()
    ref = lookup("show macos version")
    assert ref["source"] == "summary"
    assert "macOS test machine" in ref["core"]
    assert isinstance(ref["as_of"], float)


def test_lazy_picks_matching_sections():
    seed(sections={"docker": "docker: 3 containers", "network": "wifi: up", "storage": "disk: 40%"})
    ref = lookup("is docker running")
    assert list(ref["sections"]) == ["docker"]
    assert "3 containers" in ref["sections"]["docker"]


def test_lazy_section_limit(monkeypatch):
    seed(sections={"docker a": "x", "docker b": "x", "docker c": "x"})
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda k, *a: 1 if k == "summary.lazy_sections" else real(k, *a))
    assert len(lookup("docker")["sections"]) == 1


def test_lazy_falls_back_to_machine_md():
    path = machine_md()
    path.write_text("## macOS and hardware\nProductVersion 15\n")
    assert not store.path().exists()
    ref = lookup("show macos version")
    assert ref["source"] == "machine_md"
    assert not store.path().exists()


def test_lazy_store_locked_falls_back():
    seed()
    path = machine_md()
    path.write_text("## macOS and hardware\nProductVersion 15\n")
    with patch.object(store, "connect", side_effect=sqlite3.OperationalError("database is locked")):
        assert lookup("show macos version")["source"] == "machine_md"


def test_schedule_skips_with_fresh_summary():
    seed(core_age=10)
    with patch.object(lazy_machine.subprocess, "Popen") as proc:
        lazy_machine.schedule("rm x")
        proc.assert_not_called()


def test_schedule_runs_with_old_summary():
    seed(core_age=10**6)
    with patch.object(lazy_machine.subprocess, "Popen") as proc:
        lazy_machine.schedule("rm x")
        proc.assert_called_once()


def test_schedule_does_not_create_store():
    with patch.object(lazy_machine.subprocess, "Popen") as proc:
        lazy_machine.schedule("rm x")
        proc.assert_called_once()
    assert not store.path().exists()


def test_matched_flag_guards_support():
    seed(sections={"docker": "docker: 3 containers", "storage": "disk: 40%"})
    assert lookup("is docker running")["matched"] is True
    assert lookup("zzqx flurb")["matched"] is False


def test_summary_read_uses_one_connection():
    seed(sections={"docker": "docker: up", "network": "wifi: up"})
    real = store.connect
    with patch.object(store, "connect", side_effect=real) as c:
        lookup("is docker running")
    assert c.call_count == 1


def test_schedule_survives_bad_meta():
    seed()
    with store.connect() as db:
        with db:
            db.execute("UPDATE documents SET meta='{bad'")
    with patch.object(lazy_machine.subprocess, "Popen") as proc:
        lazy_machine.schedule("rm x")
        proc.assert_called_once()
