import os
import plistlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import lucytop.plane.service as service
import lucytop.plane.store as store


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.dict(os.environ, HOME=self.tmp.name, LUCYTOP_COLLECTOR_LABEL="io.lucytop.test")
        p.start()
        self.addCleanup(p.stop)
        self.calls = []

    def run_(self, cmd, **kw):
        self.calls.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    @pytest.mark.slow
    @pytest.mark.serial
    def test_default_runner_is_bounded(self):
        """status/install/remove never wait on a hung launchctl longer than collector.call_timeout."""
        import subprocess
        import time
        import lucytop.core.config as lucy_config
        seen = []

        def hung(cmd, **kw):
            seen.append(kw.get("timeout"))
            if kw.get("timeout") is None:
                time.sleep(2)
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        with patch.object(service.subprocess, "run", hung):
            began = time.monotonic()
            self.assertFalse(service.status(platform="darwin")["loaded"])
            self.assertTrue(service.install(platform="darwin").startswith("Failed"))
            service.remove(platform="darwin")
            self.assertLess(time.monotonic()-began, 1)
        self.assertEqual(set(seen), {float(lucy_config.get("collector.call_timeout"))})

    def test_status_can_reuse_a_known_loaded_state(self):
        got = service.status(self.run_, "darwin", loaded=True)
        self.assertTrue(got["loaded"])
        self.assertEqual(self.calls, [])

    def test_label_env_override(self):
        self.assertEqual(service.label(), "io.lucytop.test")

    def test_launch_agent_plist_fields(self):
        data = service.launch_agent("io.lucytop.test", service.argv("service"), Path(self.tmp.name)/"c.log")
        plist = plistlib.loads(data)
        self.assertEqual(plist["Label"], "io.lucytop.test")
        self.assertEqual(plist["ProgramArguments"], service.argv("service"))
        self.assertIs(plist["KeepAlive"], True)
        self.assertIs(plist["RunAtLoad"], True)
        self.assertEqual(plist["ProcessType"], "Background")
        self.assertEqual(plist["Nice"], 10)
        self.assertEqual(plist["EnvironmentVariables"]["HOME"], self.tmp.name)
        self.assertEqual(set(plist["EnvironmentVariables"]) - {"HOME", "PATH", "LUCYTOP_SOCKET", "LUCYTOP_COLLECTOR_LABEL"}, set())
        self.assertEqual(plist["EnvironmentVariables"]["LUCYTOP_COLLECTOR_LABEL"], "io.lucytop.test")

    def test_service_env_carries_the_copy_isolation(self):
        """A test-label copy's collector keeps its socket, label, HOME and data folder: never the live lucytop-main."""
        with patch.dict(os.environ, LUCYTOP_SOCKET="lucytop-e2e-1", XDG_DATA_HOME="/tmp/scratch-xdg"):
            env = plistlib.loads(service.launch_agent("io.lucytop.test", service.argv("service"), Path(self.tmp.name)/"c.log"))["EnvironmentVariables"]
            unit = service.systemd_unit(service.argv("service"), Path(self.tmp.name)/"c.log")
        self.assertEqual(env["LUCYTOP_SOCKET"], "lucytop-e2e-1")
        self.assertEqual(env["LUCYTOP_COLLECTOR_LABEL"], "io.lucytop.test")
        self.assertEqual(env["XDG_DATA_HOME"], "/tmp/scratch-xdg")
        self.assertEqual(env["HOME"], self.tmp.name)
        self.assertIn('Environment="LUCYTOP_SOCKET=lucytop-e2e-1"', unit)
        self.assertIn('Environment="LUCYTOP_COLLECTOR_LABEL=io.lucytop.test"', unit)

    def test_install_remove_macos_calls(self):
        path = Path(self.tmp.name)/"Library/LaunchAgents/io.lucytop.test.plist"
        service.install(self.run_, "darwin")
        self.assertTrue(path.exists())
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.assertIn(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)], self.calls)
        service.remove(self.run_, "darwin")
        self.assertIn(["launchctl", "bootout", f"gui/{os.getuid()}/io.lucytop.test"], self.calls)
        self.assertFalse(path.exists())
        service.remove(self.run_, "darwin")

    def test_install_remove_linux_calls(self):
        path = Path(self.tmp.name)/".config/systemd/user/io.lucytop.test.service"
        service.install(self.run_, "linux")
        text = path.read_text()
        self.assertIn("ExecStart=", text)
        self.assertIn(["systemctl", "--user", "daemon-reload"], self.calls)
        self.assertIn(["systemctl", "--user", "enable", "--now", "io.lucytop.test.service"], self.calls)
        service.remove(self.run_, "linux")
        self.assertIn(["systemctl", "--user", "disable", "--now", "io.lucytop.test.service"], self.calls)
        self.assertFalse(path.exists())
        service.remove(self.run_, "linux")

    def test_remove_tolerates_failures(self):
        bad = lambda cmd, **kw: SimpleNamespace(returncode=3, stdout="", stderr="not loaded")
        service.remove(bad, "darwin")

    def test_off_sets_marker_on_clears(self):
        marker = Path(self.tmp.name)/"Library/Application Support/LucyTop/Lazy/collector.off"
        self.assertFalse(service.disabled())
        service.set_disabled(True)
        self.assertTrue(marker.exists())
        self.assertTrue(service.disabled())
        service.set_disabled(False)
        self.assertFalse(marker.exists())
        service.set_disabled(False)

    def test_cli_on_off(self):
        marker = service.marker()
        with patch.object(service, "install", return_value="ok") as i, patch.object(service, "remove", return_value="gone") as r:
            service.command("off")
            self.assertTrue(marker.exists())
            service.command("on")
            self.assertFalse(marker.exists())
        i.assert_called_once()
        r.assert_called_once()

    def failing(self, cmd, **kw):
        return SimpleNamespace(returncode=5, stdout="", stderr="Bootstrap failed: 5: Input/output error\n")

    def test_install_reports_failure(self):
        for platform in ("darwin", "linux"):
            msg = service.install(self.failing, platform)
            self.assertTrue(msg.startswith("Failed"), msg)
            self.assertIn("failed", msg)
        with patch.object(service, "install", return_value=msg):
            self.assertEqual(service.command("on"), 1)
        with patch.object(service, "install", return_value="Installed x"):
            self.assertEqual(service.command("on"), 0)

    def test_install_missing_command_fails(self):
        def boom(cmd, **kw):
            raise FileNotFoundError(cmd[0])
        self.assertTrue(service.install(boom, "darwin").startswith("Failed"))

    def test_status_survives_sqlite_error(self):
        import sqlite3
        with patch.object(store, "connect", side_effect=sqlite3.OperationalError("database is locked")):
            st = service.status(self.run_, "darwin")
        self.assertFalse(st["alive"])
        self.assertIsNone(st["beat_age"])

    def test_label_validated(self):
        for bad in ("../x", "a/b", "a b", "..", ""):
            with patch.dict(os.environ, LUCYTOP_COLLECTOR_LABEL=bad):
                if bad == "":
                    continue  # empty falls back to config
                with self.assertRaises(ValueError):
                    service.label()

    def test_status_reports_alive_from_heartbeat(self):
        st = service.status(self.run_, "darwin")
        self.assertFalse(st["alive"])
        self.assertIsNone(st["beat_age"])
        self.assertFalse(st["installed"])
        service.install(self.run_, "darwin")
        with store.connect() as db:
            store.beat(db, store.local_host(), 1, "service")
        st = service.status(self.run_, "darwin")
        self.assertTrue(st["installed"])
        self.assertTrue(st["loaded"])
        self.assertTrue(st["alive"])
        self.assertLess(st["beat_age"], 5)
        self.assertFalse(st["disabled"])

    # launchd's gui/<uid> domain (and the systemd user manager) is per uid, not per HOME ---------------------------

    def default_label(self):
        import lucytop.core.config as lucy_config
        return patch.dict(os.environ, LUCYTOP_COLLECTOR_LABEL=str(lucy_config.get("collector.label")))

    def login_home(self, home):
        return patch.object(service.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir=home))

    def test_fresh_install_boots_nothing_out(self):
        for platform in ("darwin", "linux"):
            self.calls.clear()
            self.assertFalse(service.install(self.run_, platform).startswith("Failed"))
            self.assertFalse([c for c in self.calls if "bootout" in c or "disable" in c], platform)

    def test_reinstall_boots_out_only_its_own_existing_label(self):
        service.install(self.run_, "darwin")
        self.calls.clear()
        service.install(self.run_, "darwin")
        self.assertEqual([c for c in self.calls if "bootout" in c], [["launchctl", "bootout", f"gui/{os.getuid()}/io.lucytop.test"]])

    def test_default_label_under_a_scratch_home_is_refused(self):
        with self.default_label(), self.login_home("/Users/somebody-else"):
            for platform in ("darwin", "linux"):
                for call in (lambda: service.install(self.run_, platform), lambda: service.remove(self.run_, platform),
                             lambda: service.restart(self.run_, platform, sleep=lambda s: None)):
                    self.assertEqual(call(), "Failed: refusing to change the default collector service from a non-login HOME")
            self.assertEqual(self.calls, [])
            self.assertFalse(Path(self.tmp.name, "Library/LaunchAgents").exists())
            self.assertIsNotNone(service.refusal())

    def test_test_label_under_a_scratch_home_still_works(self):
        with self.login_home("/Users/somebody-else"):
            self.assertIsNone(service.refusal())
            self.assertFalse(service.install(self.run_, "darwin").startswith("Failed"))
            self.assertIn("bootstrap", [c[1] for c in self.calls])

    def test_default_label_at_the_login_home_still_works(self):
        with self.default_label(), self.login_home(self.tmp.name):
            self.assertIsNone(service.refusal())
            self.assertFalse(service.install(self.run_, "darwin").startswith("Failed"))
            self.assertFalse(service.restart(self.run_, "darwin", sleep=lambda s: None).startswith("Failed"))
            self.assertFalse(service.remove(self.run_, "darwin").startswith("Failed"))
            self.assertIn("bootstrap", [c[1] for c in self.calls])


if __name__ == "__main__":
    unittest.main()
