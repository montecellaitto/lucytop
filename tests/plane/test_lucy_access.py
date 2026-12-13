"""--claude-access: opt-in read-only plane access for plain Claude Code. Every test runs under a scratch HOME and a
scratch PATH holding only a fake `claude` that records its argv; the real ~/.claude and claude CLI are never reached."""
import asyncio
import json
import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import lucytop.plane.access as lucy_access
import lucytop.core.config as lucy_config
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.store as store

REPO = Path(lucy_access.__file__).resolve().parents[3]

FAKE = r'''#!{python}
import json, os, sys, time
home = os.environ["HOME"]
with open(os.path.join(home, "claude-calls.jsonl"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
if os.environ.get("FAKE_SLEEP"):
    time.sleep(float(os.environ["FAKE_SLEEP"]))
cfg = os.path.join(home, ".claude.json")
data = json.load(open(cfg)) if os.path.exists(cfg) else {{}}
servers = data.setdefault("mcpServers", {{}})
args = sys.argv[1:]
if args[:2] == ["mcp", "add"]:
    name = args[args.index("--scope")+2]
    if name in servers or os.environ.get("FAKE_EXISTS"):
        print(f"MCP server {{name}} already exists in user config", file=sys.stderr); sys.exit(1)
    rest = args[args.index("--")+1:]
    servers[name] = {{"type": "stdio", "command": rest[0], "args": rest[1:]}}
elif args[:2] == ["mcp", "remove"]:
    name = args[-1]
    if name not in servers:
        print(f"No user-scoped MCP server found with name: {{name}}", file=sys.stderr); sys.exit(1)
    del servers[name]
json.dump(data, open(cfg, "w"))
'''


class AccessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)/"home"
        self.bin = Path(tmp.name)/"bin"
        self.home.mkdir()
        self.bin.mkdir()
        p = mock.patch.dict(os.environ, HOME=str(self.home), PATH=str(self.bin))
        p.start()
        self.addCleanup(p.stop)
        self.settings = self.home/".claude"/"settings.json"
        self.ours = shlex.join([sys.executable, str(REPO/"lucytop.py"), "--summary", "core", "--quiet"])

    def fake_claude(self):
        claude = self.bin/"claude"
        claude.write_text(FAKE.format(python=sys.executable))
        claude.chmod(0o755)

    def calls(self):
        log = self.home/"claude-calls.jsonl"
        return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []

    def hooks(self, name="SessionStart"):
        return json.loads(self.settings.read_text()).get("hooks", {}).get(name, [])

    def ours_count(self):
        return sum(1 for g in self.hooks() for h in g.get("hooks", []) if h.get("command") == self.ours)

    def test_access_on_registers_and_hooks(self):
        self.fake_claude()
        self.settings.parent.mkdir()
        self.settings.write_text(json.dumps({"theme": "dark", "permissions": {"allow": ["Bash(ls)"]}}))
        self.settings.chmod(0o640)
        out = lucy_access.on()
        self.assertNotIn("Error", out)
        self.assertEqual(self.calls(), [["mcp", "add", "--scope", "user", "lucytop-plane", "--",
                                         sys.executable, str(REPO/"src"/"lucytop"/"lucy"/"mcp.py"), "--profile", "native"]])
        data = json.loads(self.settings.read_text())
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(data["permissions"], {"allow": ["Bash(ls)"]})
        self.assertEqual(data["hooks"]["SessionStart"], [{"hooks": [{"type": "command", "command": self.ours}]}])
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o640)
        backup = self.settings.with_name("settings.json.lucytop-bak")
        self.assertEqual(json.loads(backup.read_text()), {"theme": "dark", "permissions": {"allow": ["Bash(ls)"]}})
        self.assertEqual(lucy_access.status(), {"cli": True, "server": True, "hook": True})

    def test_access_on_creates_missing_settings(self):
        self.fake_claude()
        lucy_access.on()
        self.assertEqual(json.loads(self.settings.read_text()),
                         {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": self.ours}]}]}})
        self.assertFalse(self.settings.with_name("settings.json.lucytop-bak").exists())

    def test_access_on_twice_is_idempotent(self):
        self.fake_claude()
        lucy_access.on()
        backup = self.settings.with_name("settings.json.lucytop-bak")
        first = self.settings.read_text()
        out = lucy_access.on()
        self.assertNotIn("Error", out)
        self.assertEqual(self.ours_count(), 1)
        self.assertEqual(self.settings.read_text(), first)
        self.assertEqual(len([c for c in self.calls() if c[:2] == ["mcp", "add"]]), 1)
        self.assertFalse(backup.exists())  # nothing to back up the first time, and the second run changed nothing

    def test_access_on_when_add_says_already_exists(self):
        self.fake_claude()
        with mock.patch.dict(os.environ, FAKE_EXISTS="1"):
            out = lucy_access.on()
        self.assertNotIn("Error", out)
        self.assertEqual(self.ours_count(), 1)

    def test_access_backup_never_overwritten(self):
        self.fake_claude()
        self.settings.parent.mkdir()
        self.settings.write_text("{}")
        backup = self.settings.with_name("settings.json.lucytop-bak")
        backup.write_text('{"older": true}')
        lucy_access.on()
        lucy_access.off()
        self.assertEqual(backup.read_text(), '{"older": true}')

    def test_access_off_keeps_other_hooks(self):
        self.fake_claude()
        self.settings.parent.mkdir()
        user_start = {"matcher": "startup", "hooks": [{"type": "command", "command": "echo hi"}]}
        stop = {"hooks": [{"type": "command", "command": "say done"}]}
        self.settings.write_text(json.dumps({"model": "opus", "hooks": {"SessionStart": [user_start], "Stop": [stop]}}))
        lucy_access.on()
        self.assertEqual(self.ours_count(), 1)
        out = lucy_access.off()
        self.assertNotIn("Error", out)
        self.assertIn(["mcp", "remove", "--scope", "user", "lucytop-plane"], self.calls())
        data = json.loads(self.settings.read_text())
        self.assertEqual(data, {"model": "opus", "hooks": {"SessionStart": [user_start], "Stop": [stop]}})
        self.assertEqual(lucy_access.status(), {"cli": True, "server": False, "hook": False})

    def test_access_off_drops_empty_session_start(self):
        self.fake_claude()
        self.settings.parent.mkdir()
        self.settings.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]}}))
        lucy_access.on()
        lucy_access.off()
        self.assertEqual(json.loads(self.settings.read_text()),
                         {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]}})

    def test_access_on_off_round_trip_leaves_empty_settings(self):
        self.fake_claude()
        lucy_access.on()
        lucy_access.off()
        self.assertEqual(json.loads(self.settings.read_text()), {})

    def test_access_off_when_already_off(self):
        self.fake_claude()
        out = lucy_access.off()
        self.assertNotIn("Error", out)
        self.assertFalse(self.settings.exists())

    def test_access_without_cli(self):
        self.settings.parent.mkdir()
        self.settings.write_text(json.dumps({"hooks": {"SessionStart": [{"hooks": [{"type": "command",
                                                                                     "command": self.ours}]}]}}))
        before = self.settings.read_text()
        self.assertEqual(lucy_access.on(), "Claude Code CLI not found; nothing changed")
        self.assertEqual(lucy_access.off(), "Claude Code CLI not found; nothing changed")
        self.assertEqual(self.settings.read_text(), before)
        self.assertFalse(lucy_access.status()["cli"])

    def test_access_bad_settings_json_untouched(self):
        self.fake_claude()
        self.settings.parent.mkdir()
        self.settings.write_text('{"theme": "dark",')
        for fn in (lucy_access.on, lucy_access.off):
            out = fn()
            self.assertTrue(out.startswith("Error"), out)
            self.assertIn("settings.json", out)
        self.assertEqual(self.settings.read_text(), '{"theme": "dark",')
        self.assertEqual(self.calls(), [])  # the MCP server was not touched either
        self.assertFalse(self.settings.with_name("settings.json.lucytop-bak").exists())
        self.assertFalse(lucy_access.status()["hook"])

    def test_access_cli_timeout_is_a_message(self):
        self.fake_claude()
        real = lucy_config.get
        with mock.patch.dict(os.environ, FAKE_SLEEP="5"), \
                mock.patch.object(lucy_config, "get", lambda k, *a: 0.3 if k == "collector.call_timeout" else real(k, *a)):
            out = lucy_access.on()
        self.assertIn("timed out", out)
        self.assertFalse(self.settings.exists())

    def test_access_on_reports_registered_elsewhere(self):
        self.fake_claude()
        (self.home/".claude.json").write_text(json.dumps({"mcpServers": {"lucytop-plane": {
            "type": "stdio", "command": sys.executable, "args": ["/old/place/lucy_mcp.py", "--profile", "native"]}}}))
        out = lucy_access.on()
        self.assertIn("already registered", out)
        self.assertIn("(run --claude-access off, then on, to re-register at this path)", out)
        self.assertEqual(self.calls(), [])
        lucy_access.off()
        self.fake_claude()
        lucy_access.on()
        self.assertNotIn("re-register", lucy_access.on())

    def test_access_status_reports_the_old_path_and_on_moves_it(self):
        """Registered before the src layout (the lucy_mcp.py shim): status says so, on re-registers at the new path."""
        self.fake_claude()
        (self.home/".claude.json").write_text(json.dumps({"mcpServers": {"lucytop-plane": {
            "type": "stdio", "command": sys.executable, "args": [str(REPO/"lucy_mcp.py"), "--profile", "native"]}}}))
        status = lucy_access.status()
        self.assertTrue(status["server"])
        self.assertIn(str(REPO/"lucy_mcp.py"), status["server_path"])
        out = lucy_access.on()
        self.assertIn("registered (user scope) at its new path", out)
        self.assertEqual(self.calls(), [["mcp", "remove", "--scope", "user", "lucytop-plane"],
                                        ["mcp", "add", "--scope", "user", "lucytop-plane", "--", *lucy_access.server_argv()]])
        server = json.loads((self.home/".claude.json").read_text())["mcpServers"]["lucytop-plane"]
        self.assertEqual(server["args"], [str(REPO/"src"/"lucytop"/"lucy"/"mcp.py"), "--profile", "native"])
        self.assertNotIn("server_path", lucy_access.status())

    def test_access_on_keeps_a_concurrent_settings_change(self):
        """settings.json is read again after the (slow) claude call, so an edit made meanwhile is kept."""
        self.fake_claude()
        self.settings.parent.mkdir()
        self.settings.write_text("{}")
        real = lucy_access._claude

        def claude(*a):
            got = real(*a)
            self.settings.write_text(json.dumps({"model": "edited meanwhile"}))
            return got
        with mock.patch.object(lucy_access, "_claude", claude):
            self.assertNotIn("Error", lucy_access.on())
        data = json.loads(self.settings.read_text())
        self.assertEqual(data["model"], "edited meanwhile")
        self.assertEqual(self.ours_count(), 1)

    def test_access_on_settings_broken_during_cli_call(self):
        self.fake_claude()
        real = lucy_access._claude

        def claude(*a):
            got = real(*a)
            self.settings.parent.mkdir(exist_ok=True)
            self.settings.write_text("{broken")
            return got
        with mock.patch.object(lucy_access, "_claude", claude):
            self.assertTrue(lucy_access.on().startswith("Error"))
        self.assertEqual(self.settings.read_text(), "{broken")

    def test_access_symlink_loop_is_an_error(self):
        self.fake_claude()
        self.settings.parent.mkdir()
        os.symlink(self.settings.name, self.settings)  # points at itself
        for fn in (lucy_access.on, lucy_access.off):
            self.assertTrue(fn().startswith("Error"))
        self.assertTrue(self.settings.is_symlink())
        self.assertEqual(sorted(p.name for p in self.settings.parent.iterdir()), ["settings.json"])

    def test_settings_path_follows_home_at_call_time(self):
        self.assertEqual(lucy_access.settings_path(), self.home/".claude"/"settings.json")

    def test_status_writes_nothing(self):
        self.fake_claude()
        self.assertEqual(lucy_access.status(), {"cli": True, "server": False, "hook": False})
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.home/".claude").exists())

    def test_cli_flag(self):
        self.fake_claude()
        import io
        out = io.StringIO()
        self.assertEqual(lucy_access.run_cli("status", out), 0)
        self.assertIn("cli: True", out.getvalue())
        self.assertEqual(lucy_access.run_cli("on", out), 0)
        self.assertEqual(lucy_access.run_cli("off", out), 0)
        os.unlink(self.bin/"claude")
        self.assertEqual(lucy_access.run_cli("on", out), 1)


class NativeProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.dict(os.environ, HOME=tmp.name), mock.patch.object(store, "local_host", lambda: "nhost")):
            p.start()
            self.addCleanup(p.stop)

    def test_native_profile_tools_only(self):
        app = lucy_mcp.build(profile="native")
        self.assertEqual({t.name for t in asyncio.run(app.list_tools())}, {"brief", "summary", "changes"})
        full = {t.name for t in asyncio.run(lucy_mcp.build().list_tools())}
        self.assertIn("lazy_request", full)

    def test_native_calls_journaled(self):
        app = lucy_mcp.build(profile="native")
        asyncio.run(app.call_tool("summary", {"section": "token ghp_abcdefghijklmnopqrstuvwxyz0123456789"}))
        asyncio.run(app.call_tool("changes", {"job": "x" * 900}))
        asyncio.run(app.call_tool("brief", {}))
        with store.connect() as db:
            rows = db.execute("SELECT host, source, kind, text FROM journal ORDER BY id").fetchall()
            cursors = [r[0] for r in db.execute("SELECT client FROM cursors")]
        self.assertEqual([r[:3] for r in rows], [("nhost", "claude-code", "request")] * 3)
        self.assertTrue(rows[0][3].startswith("summary"))
        self.assertNotIn("ghp_", rows[0][3])
        self.assertTrue(rows[1][3].startswith("changes"))
        self.assertLessEqual(len(rows[1][3]), 500)
        self.assertTrue(rows[2][3].startswith("brief"))
        self.assertNotIn("lucy", cursors)  # plain Claude Code keeps its own brief cursor

    def test_native_brief_takes_no_client(self):
        app = lucy_mcp.build(profile="native")
        tool = next(t for t in asyncio.run(app.list_tools()) if t.name == "brief")
        self.assertEqual(tool.inputSchema.get("properties", {}), {})
        with store.connect() as db:
            with db:
                db.execute("INSERT INTO cursors(client,host,last_change) VALUES('lucy','nhost',123.0)")
        asyncio.run(app.call_tool("brief", {}))
        asyncio.run(app.call_tool("brief", {"client": "lucy"}))  # an extra argument never reaches brief
        with store.connect() as db:
            self.assertEqual([tuple(r) for r in db.execute("SELECT last_change FROM cursors WHERE client='lucy'")], [(123.0,)])

    def test_unknown_profile_rejected(self):
        with self.assertRaises(ValueError):
            lucy_mcp.build(profile="everything")


if __name__ == "__main__":
    unittest.main()
