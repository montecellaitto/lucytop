import json
import os
import stat

import pytest

from lucytop.plane import api, auth, pause, store
from lucytop.lucy import panes


def test_owner_capability_is_private_rotated_and_never_granted_by_role(tmp_path):
    server = api.Server(tmp_path/"api.sock")
    try:
        assert server.start()
        first = auth.read()
        assert stat.S_IMODE(auth.path().stat().st_mode) == 0o600
        assert stat.S_IMODE(auth.path().parent.stat().st_mode) == 0o700
        with api.Client(server.path, owner=True) as owner:
            assert "owner" in owner.capabilities
            owner.request("pause", {"state":True})
        with store.connect() as db:
            assert pause.state(db)
    finally:
        server.stop()
    second = api.Server(tmp_path/"api.sock")
    try:
        assert second.start()
        assert auth.read() != first
        from tests.plane.test_api import connect, exchange
        with connect(second) as sock, sock.makefile("rwb", buffering=0) as stream:
            got = exchange(stream, {"type":"connect", "version":api.VERSION, "owner_key":first, "role":"owner"})
            assert got == {"type":"error", "code":"authority"}
    finally:
        second.stop()


def test_voice_cannot_load_owner_key_and_native_read_is_denied(tmp_path, monkeypatch):
    server = api.Server(tmp_path/"api.sock")
    try:
        assert server.start()
        monkeypatch.setenv("LUCY_PANE", "tool")
        with pytest.raises(ValueError, match="owner"):
            auth.read()
        for mode in ("guard", "strict"):
            monkeypatch.setattr(panes, "sandbox_mode", lambda: mode)
            assert str(auth.path().parent.resolve()) in panes.sandbox_settings()["filesystem"]["denyRead"]
        flags = panes.branding()
        permissions = json.loads(flags[flags.index("--settings")+1])["permissions"]
        assert any("auth" in rule for rule in permissions["deny"])
    finally:
        server.stop()


def test_auth_symlink_never_followed(tmp_path):
    target = tmp_path/"keep"
    target.write_text("keep")
    auth.path().parent.mkdir(parents=True, mode=0o700)
    auth.path().symlink_to(target)
    with pytest.raises(OSError):
        auth.issue()
    assert target.read_text() == "keep"


def test_auth_folder_symlink_never_followed(tmp_path):
    target = tmp_path/"keep-folder"
    target.mkdir(mode=0o700)
    auth.path().parent.parent.mkdir(parents=True, exist_ok=True)
    auth.path().parent.symlink_to(target, target_is_directory=True)
    with pytest.raises(PermissionError):
        auth.issue()
    assert list(target.iterdir()) == []
