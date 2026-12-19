import json

import pytest

from lucytop.plane import api, actions, pause, store, toolhost
from lucytop.llm import tools


def test_heavy_owner_act_waits_for_matching_decision_and_resume(tmp_path, monkeypatch):
    ran = []
    tool = tools.Tool("m6_test", "test", "heavy", frozenset({"task"}), lambda:ran.append(True) or "OK")
    monkeypatch.setitem(tools.CATALOG, "m6_test", tool)
    server = api.Server(tmp_path/"api.sock")
    try:
        assert server.start()
        with api.Client(server.path, owner=True) as owner:
            id = owner.request("act", {"tool":"m6_test"})["decision"]
            assert ran == []
            with pytest.raises(api.Refused, match="expect"):
                owner.request("decide", {"id":id, "verb":"approve", "expect":"another action"})
            owner.request("decide", {"id":id, "verb":"approve", "expect":"run m6_test"})
            owner.request("pause", {"state":True})
            with store.connect() as db:
                toolhost.carry_act(db, actions.get(db, id))
                assert ran == [] and actions.get(db, id).state == "approved"
            owner.request("pause", {"state":False})
            with store.connect() as db:
                toolhost.carry_act(db, actions.get(db, id))
                assert ran == [True] and actions.get(db, id).state == "done"
                event = db.execute("SELECT payload FROM events WHERE topic='exec.out' ORDER BY id DESC LIMIT 1").fetchone()
                payload = json.loads(event[0])
                assert payload["before"] == {"tool":"m6_test", "args":{}}
                assert payload["after"] == {"result":"OK"} and payload["ok"]
    finally:
        server.stop()
