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


if __name__ == "__main__":
    unittest.main()
