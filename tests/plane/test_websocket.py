import json

import pytest

from lucytop.plane import api, auth, websocket


@pytest.mark.slow
def test_loopback_transport_uses_same_version_and_authority(tmp_path):
    connect = pytest.importorskip("websockets.sync.client").connect
    unix = api.Server(tmp_path/"api.sock")
    bridge = websocket.Server(unix.path, port=0)
    try:
        assert unix.start(), unix.error
        bridge.path = unix.path
        bridge.start()
        with connect(f"ws://127.0.0.1:{bridge.port}", origin="tauri://localhost") as client:
            client.send(json.dumps({"type":"connect", "version":api.VERSION}))
            with pytest.raises(Exception, match="1008|capability"):
                client.recv()
        with connect(f"ws://127.0.0.1:{bridge.port}", origin="tauri://localhost") as client:
            client.send(json.dumps({"type":"connect", "version":api.VERSION, "owner_key":auth.read()}))
            assert "owner" in json.loads(client.recv())["capabilities"]
            client.send(json.dumps({"type":"req", "id":1, "method":"pause", "params":{"state":True}}))
            assert json.loads(client.recv())["result"] == {"paused":True}
        with pytest.raises(Exception, match="403|Origin"):
            connect(f"ws://127.0.0.1:{bridge.port}", origin="https://outside.example")
    finally:
        bridge.stop()
        unix.stop()


def test_base_import_does_not_load_desktop_transport():
    import ast
    from pathlib import Path
    tree = ast.parse(Path(websocket.__file__).read_text())
    assert not any(isinstance(node, (ast.Import, ast.ImportFrom)) and "websockets" in ast.unparse(node) for node in tree.body)
