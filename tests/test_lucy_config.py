import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import lucy_config


def fake_claude(folder):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/"claude"
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return str(path)


class ConfigTests(unittest.TestCase):
    def test_get_missing_key_names_file_and_key(self):
        with self.assertRaisesRegex(KeyError, "lucytop.yaml: nope.x"):
            lucy_config.get("nope.x")

    def test_claude_cli_prefers_local_bin(self):
        with tempfile.TemporaryDirectory() as t:
            home = Path(t)/"home"
            local = fake_claude(home/".local/bin")
            other = fake_claude(Path(t)/"other")
            with mock.patch.dict(os.environ, {"HOME": str(home), "PATH": str(Path(other).parent)}):
                self.assertEqual(lucy_config.claude_cli(), local)

    def test_claude_cli_falls_back_to_path(self):
        with tempfile.TemporaryDirectory() as t:
            home = Path(t)/"home"
            home.mkdir()
            other = fake_claude(Path(t)/"other")
            with mock.patch.dict(os.environ, {"HOME": str(home), "PATH": str(Path(other).parent)}):
                self.assertEqual(lucy_config.claude_cli(), other)

    def test_relative_search_path_rejected(self):
        with mock.patch.object(lucy_config, "config", return_value={"claude": {"search_paths": ["bin"]}}):
            with self.assertRaises(ValueError):
                lucy_config.claude_cli()

    def test_data_dir_follows_home(self):
        with tempfile.TemporaryDirectory() as t:
            with mock.patch.dict(os.environ, {"HOME": t}):
                self.assertEqual(lucy_config.data_dir(), Path(t)/"Library/Application Support/LucyTop/Lazy")

    def test_tmux_socket(self):
        self.assertEqual(lucy_config.tmux_socket(), "lucytop-main")



class LookupTableTests(unittest.TestCase):
    def test_tables_match_previous_values(self):
        services = lucy_config.load("config/data/services.yaml")
        self.assertEqual(len(services["purposes"]), 37)
        self.assertEqual(services["purposes"]["com.apple.finder"], "Browses files and manages the desktop")
        self.assertEqual(services["purposes"]["homebrew.mxcl.ollama"], "Serves local AI models")
        self.assertEqual(len(services["programs"]), 10)
        self.assertEqual(services["programs"]["cupsd"], "Manages print queues")
        self.assertEqual(list(services["programs"])[:2], ["com.docker.backend", "controlcenter"])
        roles = lucy_config.load("config/data/network.yaml")["roles"]
        self.assertEqual(list(roles), ["lo", "utun", "awdl", "llw", "bridge", "gif", "stf", "ap", "nan", "en", "anpi", "vlan", "ipsec", "p2p"])
        self.assertEqual(roles["utun"], "Virtual tunnel used by apps or system services")
        logs = lucy_config.load("config/data/system_logs.yaml")
        self.assertEqual(logs["excluded"], ["DiagnosticReports", "CrashReporter", "WindowServer", "Xsan", "hidfw-crashlogs", "LKDC-setup.log", "MCXTools.log"])
        self.assertEqual(logs["excluded_prefixes"], ["compliance_benchmark_"])
        self.assertEqual(logs["extensions"], [".log", ".out", ".err", ".jsonl", ".ndjson", ".txt", ".ips", ".crash", ".panic", ".diag", ".spin"])

    def test_modules_use_yaml_tables(self):
        import lucy_network, lucy_services, lucy_system_log
        self.assertEqual(lucy_services.PURPOSES, lucy_config.load("config/data/services.yaml")["purposes"])
        self.assertEqual(lucy_services.PROGRAMS, lucy_config.load("config/data/services.yaml")["programs"])
        self.assertEqual(lucy_network.ROLES, lucy_config.load("config/data/network.yaml")["roles"])
        self.assertTrue(lucy_system_log.application_log(Path("/Library/Logs/Foo/x.log")))
        self.assertFalse(lucy_system_log.application_log(Path("/Library/Logs/compliance_benchmark_1/x.log")))
        self.assertFalse(lucy_system_log.application_log(Path("/Library/Logs/Xsan/x.log")))


if __name__ == "__main__":
    unittest.main()
