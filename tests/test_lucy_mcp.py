import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import lucy_mcp


def done(out="", code=0):
    return subprocess.CompletedProcess([], code, out, "")


class McpReadTests(unittest.TestCase):
    def test_inspect_rejects_bad_query(self):
        with mock.patch("subprocess.run") as run:
            for q in ("port:1; rm -rf /", "port:", "pid:12345678", "x:1", "port:1\n"):
                self.assertTrue(lucy_mcp.inspect(q).startswith("Error:"), q)
            run.assert_not_called()

    def test_inspect_argv(self):
        with mock.patch("subprocess.run", return_value=done("ok\n")) as run:
            self.assertEqual(lucy_mcp.inspect("pid:1"), "ok\n")
        self.assertEqual(run.call_args.args[0][1:], [str(lucy_mcp.LUCYTOP), "--inspect", "pid:1"])

    def test_snapshot_rejects_unknown_section(self):
        with mock.patch("subprocess.run") as run:
            self.assertTrue(lucy_mcp.snapshot("rm -rf").startswith("Error:"))
            run.assert_not_called()

    def test_snapshot_argv(self):
        with mock.patch("subprocess.run", return_value=done("data")) as run:
            self.assertEqual(lucy_mcp.snapshot("docker"), "data")
        self.assertEqual(run.call_args.args[0], [lucy_mcp.sys.executable, str(lucy_mcp.LUCYTOP), "--snapshot", "docker"])

    def test_snapshot_timeout_is_error_text(self):
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("x", 1)):
            self.assertTrue(lucy_mcp.snapshot("all").startswith("Error:"))

    def test_report_matches_title_case_insensitively(self):
        with mock.patch("lucytop.section", return_value=["a", "b"]) as sec:
            self.assertEqual(lucy_mcp.report("udp PORTS"), "a\nb")
        self.assertEqual(sec.call_args.args[0][0], "UDP ports")
        self.assertTrue(lucy_mcp.report("nope").startswith("Error:"))

    def test_read_pane_unknown_key(self):
        with mock.patch("lucy_mcp.tmux") as tmux:
            self.assertTrue(lucy_mcp.read_pane("zsh; id").startswith("Error:"))
            tmux.assert_not_called()

    def test_read_pane_resolves_and_captures(self):
        calls = []
        def fake(*a):
            calls.append(a)
            return "%3\n" if a[0] == "show-options" else "text\n"
        with mock.patch("lucy_mcp.tmux", side_effect=fake):
            self.assertEqual(lucy_mcp.read_pane("Logs", 99999), "text\n")
        self.assertEqual(calls[0], ("show-options", "-qv", "-t", "main", "@lucy_Logs"))
        self.assertEqual(calls[1], ("capture-pane", "-p", "-J", "-t", "%3", "-S", "-5000"))

    def test_read_pane_not_found(self):
        with mock.patch("lucy_mcp.tmux", return_value="\n"):
            self.assertTrue(lucy_mcp.read_pane("Logs").startswith("Error:"))
        with mock.patch("lucy_mcp.tmux", side_effect=OSError("no tmux")):
            self.assertTrue(lucy_mcp.read_pane("Logs").startswith("Error:"))

    def test_layout_lists_panes(self):
        def fake(*a):
            return {"show-options": "%7\n", "display-message": "Logs title\n"}[a[0]]
        with mock.patch("lucy_mcp.tmux", side_effect=fake):
            out = lucy_mcp.layout()
        self.assertIn("Logs: %7 Logs title", out)

    def test_lazy_feed_missing_session(self):
        with mock.patch("lucy_mcp.tmux", return_value="\n"):
            self.assertEqual(lucy_mcp.lazy_feed(), "Error: Lazy Terminal session not found")

    def test_lazy_feed_tails_log(self):
        with tempfile.TemporaryDirectory() as t:
            Path(t, "activity.log").write_text("".join(f"l{i}\n" for i in range(10)))
            with mock.patch("lucy_mcp.tmux", side_effect=["%2\n", t+"\n"]) as tmux:
                self.assertEqual(lucy_mcp.lazy_feed(3), "l7\nl8\nl9")
            self.assertEqual(tmux.call_args_list[1].args, ("show-options", "-pqv", "-t", "%2", "@lucy_session_dir"))
            with mock.patch("lucy_mcp.tmux", side_effect=["%2\n", t+"/missing\n"]):
                self.assertTrue(lucy_mcp.lazy_feed().startswith("Error:"))


if __name__ == "__main__":
    unittest.main()
