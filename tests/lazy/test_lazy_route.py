import os
import tempfile
import unittest
from pathlib import Path

from lucytop.lazy.route import decide


class RouteTests(unittest.TestCase):
    def route(self, line, kind="command", **kw):
        return decide(line, kind, kw.pop("cwd", "."), **kw)[0]

    def test_commands_run_without_claude(self):
        for line, kind in [("ls", "command"), ("ls -la", "command"), ("git status", "command"),
                           ("docker ps -a", "command"), ("cd ~/Downloads", "builtin"),
                           ("python3 -m pytest -q", "command"), ("FOO=1 make", ""),
                           ("for f in *.txt; do echo $f; done", "reserved"),
                           ("brew install ripgrep", "command"), ("rm -rf build", "command"),
                           ("./run.sh", ""), ("top", "command")]:
            with self.subTest(line=line):
                self.assertEqual(self.route(line, kind), "run")

    def test_requests_go_to_lazy(self):
        for line, kind in [("why is port 5432 busy", ""), ("show me the running containers", ""),
                           ("what is the folder running lucytop", ""),
                           ("find all large files in downloads", "command"),
                           ("which port is in use", "command"), ("say hello to the world", "command"),
                           ("start an ubuntu container", "")]:
            with self.subTest(line=line):
                self.assertEqual(self.route(line, kind), "ask")

    def test_write_a_command(self):
        for line in ("?? tar up this folder", "how do I find files bigger than 1GB",
                     "what's the command to flush dns", "give me a command for listing ports"):
            with self.subTest(line=line):
                self.assertEqual(self.route(line, ""), "write")

    def test_prefixes_always_win(self):
        self.assertEqual(self.route("? ls -la"), "ask")
        self.assertEqual(self.route("?? ls -la"), "write")

    def test_ambiguous_lines_reach_the_classifier(self):
        for line in ("rm old logs", "kill it", "cat the machine.md", "kill the process on port 3000"):
            with self.subTest(line=line):
                self.assertEqual(self.route(line), "unsure")

    def test_short_replies_continue_a_conversation(self):
        self.assertEqual(self.route("yes", conversation=True), "ask")
        self.assertEqual(self.route("the second one", "", conversation=True), "ask")
        self.assertEqual(self.route("yes"), "run")  # /usr/bin/yes with no conversation pending

    def test_existing_file_counts_as_command_syntax(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "notes").write_text("x")
            self.assertEqual(self.route("cat notes", cwd=tmp), "run")

    def test_invalid_syntax_is_a_request(self):
        self.assertEqual(self.route("what's up with docker", "command"), "ask")

    def test_never_runs_unknown_words(self):
        self.assertEqual(self.route("ubuntu", ""), "ask")
        self.assertEqual(self.route("headless", ""), "ask")


if __name__ == "__main__":
    unittest.main()
