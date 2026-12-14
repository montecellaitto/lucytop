"""End to end with fakes only: a queued task runs through the real gateway with its grant (the task tool server in the
fake claude's argv); the fake model calls request_tool over the real MCP stdio server, which creates one action; the
owner approves it in Control while F12 pauses (held), then resumes (the run resumes once with the tool's result); F12
cancels an in-flight call."""
import json
import os
import sys
import time
from pathlib import Path

import pytest

import lucytop.plane.actions as actions
import lucytop.plane.bus as lucy_bus
import lucytop.plane.pause as pause
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as tasks

pytestmark = pytest.mark.slow   # real child processes: the fake claude and the MCP task tool server

SECRET = "ghp_" + "e"*36
SUMMARY = {"overview": "all quiet", "entries": [{"kind": "event", "component": "x", "state": "INFO", "text": "ok",
                                                 "evidence": [1]}]}

FAKE = r'''
import json, os, select, subprocess, sys, time
d = os.environ["FAKE_DIR"]
argv, payload = sys.argv[1:], sys.stdin.read()
n = len([f for f in os.listdir(d) if f.startswith("call")])+1
mode = open(os.path.join(d, "mode")).read().strip()
seen = {"argv": argv, "payload": payload, "mode": mode, "pid": os.getpid()}
def save():
    with open(os.path.join(d, f"call{n}.json"), "w") as f:
        json.dump(seen, f)
save()
if mode == "slow":
    time.sleep(30)
elif mode == "ask":
    srv = json.loads(argv[argv.index("--mcp-config")+1])["mcpServers"]["lucytop"]
    proc = subprocess.Popen([srv["command"], *srv["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True)
    def send(obj):
        proc.stdin.write(json.dumps(obj)+"\n"); proc.stdin.flush()
    def reply(want, deadline=time.monotonic()+40):
        while time.monotonic() < deadline:
            if select.select([proc.stdout], [], [], 1)[0]:
                msg = json.loads(proc.stdout.readline())
                if msg.get("id") == want:
                    return msg
        raise SystemExit("no MCP reply")
    send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05",
          "capabilities": {}, "clientInfo": {"name": "fake-claude", "version": "1"}}})
    reply(1)
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    seen["tools"] = sorted(t["name"] for t in reply(2)["result"]["tools"])
    send({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "request_tool", "arguments": {
          "name": "read_file", "args": {"path": os.environ["FAKE_TARGET"]}, "why": "need the file"}}})
    seen["asked"] = reply(3)["result"]["content"][0]["text"]
    proc.kill()
    save()
    print(seen["asked"])
else:
    print(json.dumps(SUMMARY))
'''.replace("SUMMARY", repr(SUMMARY).replace("'", '"'))


@pytest.fixture
def fake(fake_cli, tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    folder = tmp_path/"fake"
    folder.mkdir()
    (folder/"fake.py").write_text(FAKE)
    (folder/"mode").write_text("ask")
    target = tmp_path/"notes.txt"
    target.write_text("the notes token=" + SECRET + "\n")
    monkeypatch.setenv("FAKE_DIR", str(folder))
    monkeypatch.setenv("FAKE_TARGET", str(target))
    fake_cli.claude(f'exec "{sys.executable}" "{folder/"fake.py"}" "$@"')
    task = {"prompt": "log_summary", "profile": "log_summary", "recipe": "log_summary", "trigger": {"demand": "t"},
            "tools": ["summary"], "output": {"schema": "log_summary"}, "destination": "result",
            "budget": {"calls_per_day": 200, "in_bytes_per_day": 20000000}, "enabled": True}
    monkeypatch.setattr(tasks, "_raw", lambda: {"t": task})
    return folder


def calls(folder):
    return [json.loads((folder/f"call{i}.json").read_text()) for i in range(1, 99) if (folder/f"call{i}.json").exists()]


def run_until(runner, db, done, seconds=60):
    """Step the runner (with the bus events, like its own loop) until done() or the bound; a condition poll."""
    deadline = time.monotonic()+seconds
    while time.monotonic() < deadline:
        events = lucy_bus.events_since(db, runner.cursor, ["*"])
        if events:
            runner.cursor = events[-1]["id"]
        runner.step(db, events)
        if done():
            return
        time.sleep(.05)
    raise AssertionError("condition not reached in time")


def state(db, run):
    return tasks._get(db, run)["state"]


def test_task_grant_request_approve_pause_resume(fake):
    runner = tasks.Runner("h")
    with lucy_store.connect() as db:
        run = tasks.queue(db, "t", "demand")
        run_until(runner, db, lambda: state(db, run) == "waiting")
        first = calls(fake)
        assert len(first) == 1 and first[0]["tools"] == ["request_tool", "summary"]
        argv = first[0]["argv"]
        assert argv[argv.index("--tools")+1] == "" and "--strict-mcp-config" in argv
        config = json.loads(argv[argv.index("--mcp-config")+1])
        assert list(config["mcpServers"]) == ["lucytop"]
        server = config["mcpServers"]["lucytop"]
        assert [server["command"], *server["args"]] == tasks.task_server(("summary",), run)
        assert argv[argv.index("--allowedTools")+1] == "mcp__lucytop__summary,mcp__lucytop__request_tool"
        asked = actions.listing(db)
        assert len(asked) == 1 and first[0]["asked"].startswith(f"requested #{asked[0].id}")
        a = asked[0]
        assert (a.kind, a.risk, a.state, a.source, a.payload["tool"], a.payload["run"]) == \
            ("tool", "spends", "proposed", "task:t", "read_file", run)
        assert tasks._get(db, run)["input"]["waiting_action"] == a.id

        pause.on(db, "control")   # F12, then the owner approves in Control: held, not run
        (fake/"mode").write_text("answer")
        assert actions.WAITING in actions.decide(db, a.id, "approve", "control")
        for _ in range(5):
            runner.step(db)
        assert actions.get(db, a.id).state == "approved" and state(db, run) == "waiting" and len(calls(fake)) == 1

        pause.off(db, "control")   # resume: the tool runs once and the run resumes once with its result
        run_until(runner, db, lambda: state(db, run) == "done")
        assert actions.get(db, a.id).state == "done" and len(calls(fake)) == 2
        messages = json.loads(calls(fake)[1]["payload"])["messages"]
        results = [m for m in messages if m["role"] == "tool"]
        assert len(results) == 1 and results[0]["tool"] == "read_file" and "the notes" in results[0]["text"]
        assert SECRET not in calls(fake)[1]["payload"]
        assert tasks.result(db, "t")["body"] == SUMMARY and tasks._get(db, run)["input"]["calls"] == 2

        (fake/"mode").write_text("slow")   # F12 cancels the in-flight call
        slow = tasks.queue(db, "t", "demand")
        run_until(runner, db, lambda: len(calls(fake)) == 3)
        pid = calls(fake)[2]["pid"]
        pause.on(db, "control")
        runner.step(db)
        got = tasks._get(db, slow)
        assert (got["state"], got["error"]) == ("cancelled", "paused") and not runner.inflight
        deadline = time.monotonic()+10
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(.05)
        else:
            raise AssertionError("the paused call's process is still alive")
        pause.off(db, "control")
