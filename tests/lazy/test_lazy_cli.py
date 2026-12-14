import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
LAZY = ROOT / "lazy"


def run(*args, env=None, cwd=None):
    return subprocess.run([sys.executable, str(LAZY), *args], capture_output=True, text=True,
                          timeout=30, env=env, cwd=cwd)


class CliTests(unittest.TestCase):
    def test_version_and_help(self):
        self.assertRegex(run("--version").stdout, r"^lazy \d+\.\d+\.\d+")
        out = run("--help").stdout
        for word in ("route", "doctor", "machine", "catalog", "timings", "--no-tmux", "Alt-Enter", "??"):
            self.assertIn(word, out)

    def test_route_explains_without_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = run("route", "touch", "created-by-test", cwd=tmp).stdout
            self.assertIn("run", out)
            self.assertFalse(Path(tmp, "created-by-test").exists())
        self.assertIn("ask", run("route", "why", "is", "port", "80", "busy").stdout)

    def test_refuses_nested_start(self):
        env = dict(os.environ, LUCY_SESSION="/nonexistent")
        result = run(env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Already inside Lazy Terminal", result.stderr)

    def test_doctor_reports_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = run("doctor", env=dict(os.environ, HOME=tmp)).stdout
            self.assertIn("Python", out)
            self.assertIn("created on first use", out)
            self.assertFalse(Path(tmp, "Library").exists())

    def test_symlinked_entry_point(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "lazy"
            link.symlink_to(LAZY)
            out = subprocess.run([sys.executable, str(link), "--version"], capture_output=True, text=True, timeout=30)
            self.assertEqual(out.returncode, 0, out.stderr)


class PythonGateTests(unittest.TestCase):
    def test_old_python_reexecs_or_explains(self):
        old = Path("/usr/bin/python3")
        if not old.exists():
            self.skipTest("No system Python")
        version = subprocess.run([str(old), "-c", "import sys;print(sys.version_info[:2]>=(3,11))"],
                                 capture_output=True, text=True).stdout.strip()
        if version == "True":
            self.skipTest("System Python is already new enough")
        result = subprocess.run([str(old), str(LAZY), "--version"], capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            self.assertRegex(result.stdout, r"^lazy ")
        else:
            self.assertIn("needs Python 3.11", result.stderr)

    def test_guard_prevents_loops(self):
        import lucytop.core.python as lucy_python
        with patch.object(lucy_python.sys, "version_info", (3, 9, 6)), \
             patch.dict(os.environ, {lucy_python.GUARD: "1"}):
            with self.assertRaises(SystemExit) as stop:
                lucy_python.ensure("x")
            self.assertIn("needs Python 3.11", str(stop.exception))


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        patch.dict(os.environ, {"HOME": str(self.home)}).start()
        os.environ.pop("LUCY_DASHBOARD", None)
        self.addCleanup(patch.stopall)
        import lucytop.lazy.terminal as lazy_terminal
        self.lazy = lazy_terminal
        self.folder = self.home / "session"
        self.folder.mkdir()

    def test_interrupted_turn_and_question_are_kept(self):
        history = self.folder / "conversation.json"
        saved = {"turns": [{"request": "start an ubuntu container", "kind": "question", "time": time.time()}],
                 "clarification": [{"question": "Which image?"}]}
        history.write_text(json.dumps(saved))

        class S:
            cwd = "/tmp"
            facts = {"scratchpad": [{"stage": "FINDING", "summary": "Docker running"}]}
        turns = list(saved["turns"])
        self.lazy.keep_interrupted(history, turns, saved, "ubuntu", S(), replying=True)
        data = json.loads(history.read_text())
        self.assertEqual(data["turns"][-1]["kind"], "interrupted")
        self.assertEqual(data["turns"][-1]["request"], "ubuntu")
        self.assertEqual(data["turns"][-1]["findings"], ["Docker running"])
        self.assertEqual(data["clarification"], [{"question": "Which image?"}])

    def test_context_survives_a_restart(self):
        self.lazy.save_history(self.folder / "conversation.json",
                               {"turns": [{"request": "a", "time": time.time()}], "clarification": [{"question": "Which?"}]})
        keep = self.lazy.memory_path()
        self.assertEqual(keep.stat().st_mode & 0o777, 0o600)
        fresh = self.home / "fresh"
        fresh.mkdir()
        data = self.lazy.restore_history(fresh)
        self.assertEqual(len(data["turns"]), 1)
        self.assertTrue((fresh / "conversation.json").exists())
        self.assertIn("Pending question: Which?", (fresh / "activity.log").read_text())

    def test_old_context_is_not_restored(self):
        self.lazy.save_history(self.folder / "conversation.json", {"turns": [{"request": "a", "time": 0}]})
        keep = self.lazy.memory_path()
        os.utime(keep, (time.time() - 5 * 3600,) * 2)
        self.assertIsNone(self.lazy.restore_history(self.home))

    def test_dashboard_and_standalone_keep_separate_context(self):
        standalone = self.lazy.memory_path()
        with patch.dict(os.environ, {"LUCY_DASHBOARD": "1"}):
            self.assertNotEqual(self.lazy.memory_path(), standalone)


class ModelFlagTests(unittest.TestCase):
    def test_tools_stay_disabled_with_a_model(self):
        from lucytop.llm.adapters.claude import ClaudeCLI
        args = ClaudeCLI().argv("P", "haiku", cli="claude")
        for flag in ("--tools", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"):
            self.assertIn(flag, args)
        self.assertEqual(args[args.index("--tools") + 1], "")
        self.assertEqual(args[-2:], ["--model", "haiku"])
        self.assertNotIn("--model", ClaudeCLI().argv("P", None, cli="claude"))


if __name__ == "__main__":
    unittest.main()
