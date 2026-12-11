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


class McpControlTests(unittest.TestCase):
    def test_dashboard_key_refuses_shell_pane(self):
        with mock.patch("lucy_mcp.tmux") as tmux:
            for pane in ("C", "B", "feed", "header", "x"):
                self.assertTrue(lucy_mcp.dashboard_key(pane, ["1"]).startswith("Error:"), pane)
            tmux.assert_not_called()

    def test_dashboard_key_refuses_text(self):
        with mock.patch("lucy_mcp.tmux") as tmux:
            for keys in (["ls\n"], ["rm"], ["2", "Down", "-l"], [], "ls", ["1"]*21, [1], ["Q"]):
                self.assertTrue(lucy_mcp.dashboard_key("Home", keys).startswith("Error:"), keys)
            tmux.assert_not_called()

    def test_dashboard_key_sends_each(self):
        with mock.patch("lucy_mcp.tmux", side_effect=["%1\n", "", ""]) as tmux:
            self.assertTrue(lucy_mcp.dashboard_key("Home", ["2", "Down"]).startswith("OK"))
        self.assertEqual([c.args for c in tmux.call_args_list[1:]], [("send-keys", "-t", "%1", "2"), ("send-keys", "-t", "%1", "Down")])

    def test_restart_only_dead(self):
        with mock.patch("lucy_mcp.tmux", side_effect=["%1\n", "0\n"]) as tmux:
            self.assertTrue(lucy_mcp.restart_pane("Rail").startswith("Error:"))
        self.assertEqual(len(tmux.call_args_list), 2)
        with mock.patch("lucy_mcp.tmux", side_effect=["%1\n", "1\n", ""]) as tmux:
            self.assertTrue(lucy_mcp.restart_pane("Logs").startswith("OK"))
        self.assertEqual(tmux.call_args_list[2].args, ("respawn-pane", "-t", "%1", *lucy_mcp.RESTART["Logs"]))
        with mock.patch("lucy_mcp.tmux") as tmux:
            self.assertTrue(lucy_mcp.restart_pane("C").startswith("Error:"))
            tmux.assert_not_called()

    def test_focus_and_zoom(self):
        with mock.patch("lucy_mcp.tmux", side_effect=["%3\n", "", ""]) as tmux:
            self.assertTrue(lucy_mcp.focus("C").startswith("OK"))
        self.assertEqual(tmux.call_args_list[2].args, ("select-pane", "-t", "%3"))
        with mock.patch("lucy_mcp.tmux", side_effect=["%3\n", "", "", ""]) as tmux:
            self.assertTrue(lucy_mcp.zoom("C").startswith("OK"))
        self.assertEqual(tmux.call_args_list[3].args, ("resize-pane", "-Z", "-t", "%3"))
        self.assertTrue(lucy_mcp.zoom("nope").startswith("Error:"))

    def test_run_tests_argv(self):
        with mock.patch("subprocess.run", return_value=done("\n".join(map(str, range(100))))) as run:
            out = lucy_mcp.run_tests()
            self.assertEqual(out.splitlines()[0], "40")
            lucy_mcp.run_tests("foo or bar")
            self.assertTrue(lucy_mcp.run_tests("--co").startswith("Error:"))
            self.assertTrue(lucy_mcp.run_tests("a;b").startswith("Error:"))
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[0], [lucy_mcp.sys.executable, "-m", "pytest", "-q", "tests"])
        self.assertEqual(run.call_args_list[1].args[0][-2:], ["-k", "foo or bar"])
        self.assertEqual(run.call_args_list[0].kwargs["timeout"], 300)
        self.assertEqual(run.call_args_list[0].kwargs["cwd"], lucy_mcp.LUCYTOP.parent)

    def test_report_import_error_is_error_text(self):
        with mock.patch.dict("sys.modules", {"lucytop": None}):
            self.assertTrue(lucy_mcp.report("x").startswith("Error:"))

    def test_tmux_failure_includes_stderr(self):
        bad = subprocess.CompletedProcess([], 1, "", "no server running on /tmp/x\n")
        with mock.patch("subprocess.run", return_value=bad):
            self.assertIn("no server running", lucy_mcp.read_pane("Home"))

    def lazy(self, state, line):
        sent=[]
        def tmux(*args):
            sent.append(args)
            return {"show-options":"%5\n","display-message":state,"capture-pane":line+"\n"}.get(args[0],"")
        with mock.patch("lucy_mcp.tmux", side_effect=tmux), mock.patch("lucy_mcp._shell_idle", return_value=state.split()[0]!="busy"):
            result=lucy_mcp.lazy_request("why is the fan loud")
        return result,[a for a in sent if a[0]=="send-keys"]

    def test_lazy_request_types_a_question_at_an_empty_prompt(self):
        result,keys=self.lazy("123 22 4","ish@mac ~/Downloads % ")
        self.assertTrue(result.startswith("OK"),result)
        self.assertEqual(keys,[("send-keys","-t","%5","-l","? why is the fan loud"),("send-keys","-t","%5","Enter")])
        with mock.patch("lucy_mcp.tmux", side_effect=lambda *a:{"show-options":"%5\n","display-message":"123 2 0",
                                                                "capture-pane":"% \n"}.get(a[0],"")) as tmux, \
                mock.patch("lucy_mcp._shell_idle", return_value=True):
            lucy_mcp.lazy_request("list big files", write_command=True)
        self.assertIn(("send-keys","-t","%5","-l","?? list big files"),[c.args for c in tmux.call_args_list])

    def test_lazy_request_never_interrupts(self):
        for state,line in (("123 30 4","ish@mac ~ % git sta"),       # the user is typing
                           ("busy 0 0","anything"),                 # a program is running
                           ("123 15 4","Review ~ % rm -rf x"),       # a draft waits for approval
                           ("123 8 4","Reply › ")):                  # Lazy asked the user something
            result,keys=self.lazy(state,line)
            self.assertTrue(result.startswith("Error"),(state,line,result))
            self.assertEqual(keys,[],(state,line))

    def test_lazy_request_rejects_control_text(self):
        with mock.patch("lucy_mcp.tmux") as tmux:
            for bad in ("", "a\nrm -rf ~", "\x1b[31m", "?? sneaky", "x"*501, None):
                self.assertTrue(lucy_mcp.lazy_request(bad).startswith("Error"), repr(bad))
            tmux.assert_not_called()

    def test_shell_idle_reads_foreground_group(self):
        ps=("  10     1    10    10 Python\n  11    10    11    11 -zsh\n")
        busy=ps.replace("  11    10    11    11 -zsh","  11    10    11    12 -zsh\n  12    11    12    12 vim")
        for table,idle in ((ps,True),(busy,False),("  10 1 10 10 Python\n",False)):
            with mock.patch("lucy_mcp.subprocess.run", return_value=subprocess.CompletedProcess([],0,table,"")):
                self.assertEqual(lucy_mcp._shell_idle("10"), idle, table)

    def test_connections_reachable(self):
        self.assertIn("connections", lucy_mcp.SECTIONS)
        with mock.patch("lucy_mcp.tmux", side_effect=["%2\n", "Connections     F3\n", ""]) as tmux:
            self.assertTrue(lucy_mcp.dashboard_key("T", ["A"]).startswith("OK"))
        self.assertEqual(tmux.call_args_list[-1].args, ("send-keys", "-t", "%2", "A"))
        with mock.patch("lucy_mcp.tmux", side_effect=["%2\n", "Terminal     F3\n"]) as tmux:
            self.assertTrue(lucy_mcp.dashboard_key("T", ["1"]).startswith("Error"))
        self.assertEqual(len(tmux.call_args_list), 2)

    def test_tools_registered(self):
        names = {f.__name__ for f in lucy_mcp.TOOLS}
        self.assertTrue({"focus", "zoom", "dashboard_key", "restart_pane", "run_tests"} <= names)


if __name__ == "__main__":
    unittest.main()
