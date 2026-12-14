import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import lucytop.core.config as lucy_config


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
        with mock.patch.dict(os.environ):
            os.environ.pop("LUCYTOP_SOCKET", None)  # the test session sets a scratch socket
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
        import lucytop.ui.network as lucy_network, lucytop.ui.services as lucy_services, lucytop.ui.system_log as lucy_system_log
        self.assertEqual(lucy_services.PURPOSES, lucy_config.load("config/data/services.yaml")["purposes"])
        self.assertEqual(lucy_services.PROGRAMS, lucy_config.load("config/data/services.yaml")["programs"])
        self.assertEqual(lucy_network.ROLES, lucy_config.load("config/data/network.yaml")["roles"])
        self.assertTrue(lucy_system_log.application_log(Path("/Library/Logs/Foo/x.log")))
        self.assertFalse(lucy_system_log.application_log(Path("/Library/Logs/compliance_benchmark_1/x.log")))
        self.assertFalse(lucy_system_log.application_log(Path("/Library/Logs/Xsan/x.log")))


if __name__ == "__main__":
    unittest.main()


class UiConfigTests(unittest.TestCase):
    def test_resolve_rejects_unknown(self):
        for name in ("os.system", "os", "subprocess", "nope", "_x"):
            with self.assertRaisesRegex(ValueError, "unknown job"):
                lucy_config.resolve(name)

    def test_resolve_finds_metrics_then_storage(self):
        import lucytop.jobs.metrics as lucy_metrics, lucytop.jobs.storage as lucy_storage
        self.assertIs(lucy_config.resolve("cpu"), lucy_metrics.cpu)
        self.assertIs(lucy_config.resolve("health"), lucy_storage.health)

    def test_jobs_from_yaml(self):
        import lucytop.jobs.metrics as m
        self.assertTrue(m.JOBS[m.cpu] == 2 and m.JOBS[m.hardware] == 600)
        self.assertEqual(len(m.JOBS), 25+1)  # intervals.jobs (with explorer_index, model_servers, model_list) plus connections (cadence from connections.yaml)

    def test_action_colors(self):
        import curses
        import lucytop.ui.system_log as lucy_system_log
        self.assertEqual(lucy_system_log.ACTION_COLORS["FAIL"], curses.COLOR_RED)

    def test_layout_shapes(self):
        import lucytop.ui.overview as o
        self.assertEqual(len(o.PANELS), 7)
        self.assertEqual(list(o.GROUPS), list(o.PANELS))
        self.assertEqual((o.ORDER, o.RAIL, o.CENTER), ((1,5,0,2,3,4,6), (1,5,6), (0,2,3,4)))
        self.assertEqual(lucy_config.get("ui.commands")["pause"], " ")


class UsabilitySettingsTest(unittest.TestCase):
    def setUp(self):
        lucy_config.reset()

    def test_lazy_and_layout_settings_live_in_yaml(self):
        self.assertEqual(lucy_config.get("lazy.timeouts.total"), 120)
        self.assertEqual(lucy_config.get("llm.profiles.lazy_classify.model"), "haiku")
        self.assertEqual(lucy_config.get("lazy.context.keep_hours"), 4)
        self.assertEqual(lucy_config.get("ui.layout.rail_min"), 22)
        self.assertIn("detach", lucy_config.get("ui.status_drop_narrow"))
        words = lucy_config.load("config/data/lazy_route.yaml")
        self.assertIn("rm", words["careful"].split())

    def test_socket_env_overrides_config(self):
        with mock.patch.dict(os.environ, {"LUCYTOP_SOCKET": "lucytest"}):
            self.assertEqual(lucy_config.tmux_socket(), "lucytest")


class OverrideConfigTests(unittest.TestCase):
    def setUp(self):
        lucy_config.reset()
        self.addCleanup(lucy_config.reset)

    def test_load_is_cached_and_base_is_unmerged(self):
        self.assertIs(lucy_config.load("config/lucytop.yaml"), lucy_config.load("config/lucytop.yaml"))
        self.assertIs(lucy_config.base("config/lucytop.yaml"), lucy_config.load("config/lucytop.yaml"))

    def test_data_dir_ignores_overrides(self):
        folder = lucy_config.data_dir()
        folder.mkdir(parents=True)
        (folder/"settings.yaml").write_text('{"lucytop.yaml": {paths: {data_dir: "/tmp/x"}}}')
        self.assertEqual(lucy_config.data_dir(), folder)


class MidPathWildcardTests(unittest.TestCase):
    TABLE = {"lucytop.yaml:llm.profiles.*.model": {"type": "str", "desc": "m", "apply": "live"},
             "lucytop.yaml:intervals.jobs.*": {"type": "int", "desc": "j", "apply": "live"},
             "lucytop.yaml:a.*.b.*": {"type": "int", "desc": "two", "apply": "live"}}
    BASE = {"llm": {"profiles": {"p1": {"model": None, "role": "task"}}}, "intervals": {"jobs": {"cpu": 2}},
            "a": {"x": {"b": {"y": 1}}}}

    def spec(self, key):
        with mock.patch.object(lucy_config, "schema", return_value=self.TABLE), \
                mock.patch.object(lucy_config, "base", return_value=self.BASE):
            return lucy_config.spec(key)

    def test_star_matches_one_segment_anywhere(self):
        self.assertEqual(self.spec("lucytop.yaml:llm.profiles.p1.model")["desc"], "m")
        self.assertEqual(self.spec("lucytop.yaml:intervals.jobs.cpu")["desc"], "j")
        self.assertEqual(self.spec("lucytop.yaml:a.x.b.y")["desc"], "two")
        for key in ("lucytop.yaml:llm.profiles.p1.x.model", "lucytop.yaml:llm.profiles..model", "lucytop.yaml:llm.profiles.model",
                    "lucytop.yaml:llm.profiles.p1.provider"):
            self.assertIsNone(self.spec(key), key)

    def test_profile_must_exist_in_shipped_file(self):
        self.assertIsNone(self.spec("lucytop.yaml:llm.profiles.typo.model"))
        self.assertIsNone(self.spec("lucytop.yaml:a.z.b.y"))

    def test_denied_mid_path_beats_schema(self):
        table = dict(self.TABLE, **{"lucytop.yaml:llm.profiles.*.role": {"type": "str", "desc": "r", "apply": "live"}})
        with mock.patch.object(lucy_config, "schema", return_value=table), \
                mock.patch.object(lucy_config, "base", return_value=self.BASE):
            self.assertIsNone(lucy_config.spec("lucytop.yaml:llm.profiles.p1.role"))
        for field in ("role", "needs", "timeout"):
            self.assertIsNone(lucy_config.spec(f"lucytop.yaml:llm.profiles.lazy_answer.{field}"))
        for field in ("provider", "model", "fallbacks", "max_in_bytes", "max_out_bytes"):
            self.assertIsNotNone(lucy_config.spec(f"lucytop.yaml:llm.profiles.lazy_answer.{field}"), field)

    def test_moved_override_ignored_quietly(self):
        folder = lucy_config.data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder/"settings.yaml").write_text('{"lucytop.yaml": {lazy: {models: {answer: sonnet}}, collector: {nope: 1}}}')
        lucy_config.reset()
        with mock.patch.object(lucy_config, "warn") as warn:
            self.assertIsNone(lucy_config.get("llm.profiles.lazy_answer.model"))
        self.assertEqual([c.args[0] for c in warn.call_args_list], ["ignoring override lucytop.yaml:collector.nope: not an editable setting"])
        lucy_config.reset()
