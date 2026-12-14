import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import pytest

import lucytop.core.config as lucy_config
import lucytop.lucy.mcp as lucy_mcp
import lucytop.plane.collector as lucy_collector
import lucytop.ui.overview as lucy_overview
import lucytop.plane.store as store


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

    def test_subprocess_timeout_is_error_text(self):
        # snapshot("connections") reads the store now (McpPlaneTests); inspect still runs a bounded subprocess.
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("x", 1)):
            self.assertTrue(lucy_mcp.inspect("pid:1").startswith("Error:"))

    def test_report_matches_title_case_insensitively(self):
        with mock.patch("lucytop.cli.section", return_value=["a", "b"]) as sec:
            self.assertTrue(lucy_mcp.report("udp PORTS").endswith("\na\nb"))
        self.assertEqual(sec.call_args.args[0][0], "UDP ports")
        self.assertTrue(lucy_mcp.report("nope").startswith("Error:"))

    def test_read_pane_unknown_key(self):
        with mock.patch("lucytop.lucy.mcp.tmux") as tmux:
            self.assertTrue(lucy_mcp.read_pane("zsh; id").startswith("Error:"))
            tmux.assert_not_called()

    def test_read_pane_resolves_and_captures(self):
        calls = []
        def fake(*a):
            calls.append(a)
            return "%3\n" if a[0] == "show-options" else "text\n"
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=fake):
            self.assertEqual(lucy_mcp.read_pane("B", 99999), "text\n")
        self.assertEqual(calls[0], ("show-options", "-qv", "-t", "main", "@lucy_B"))
        self.assertEqual(calls[1], ("capture-pane", "-p", "-J", "-t", "%3", "-S", "-5000"))

    def test_read_pane_not_found(self):
        with mock.patch("lucytop.lucy.mcp.tmux", return_value="\n"):
            self.assertTrue(lucy_mcp.read_pane("B").startswith("Error:"))
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=OSError("no tmux")):
            self.assertTrue(lucy_mcp.read_pane("B").startswith("Error:"))

    def test_layout_lists_panes(self):
        def fake(*a):
            return {"show-options": "%7\n", "display-message": "Logs title\n"}[a[0]]
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=fake):
            out = lucy_mcp.layout()
        self.assertIn("Logs: %7 Logs title", out)

    def test_read_pane_control_keys(self):
        """Lucy Control's panes: console, leaf and CC (Luke) are captured; the old keys settings, services, prompts and
        meta are the console's sections, rendered off-screen (no tmux); none of them takes keys but the console."""
        options = {"@lucy_ctl_console": "%41", "@lucy_ctl_leaf": "%42", "@lucy_ctl_claude": "%44", "@lucy_ctl_meta": "%41"}
        calls = []
        def fake(*a):
            calls.append(a)
            if a[0] == "show-options":
                return options.get(a[-1], "") + "\n"
            if a[0] == "display-message":
                return "title of " + a[a.index("-t")+1] + "\n"
            return "screen of " + a[a.index("-t")+1]
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=fake):
            for key, pane in (("console", "%41"), ("leaf", "%42"), ("CC", "%44")):
                self.assertEqual(lucy_mcp.read_pane(key, 5), "screen of " + pane)
            calls.clear()
            for key, head in (("settings", "7 Settings"), ("services", "1 Running"), ("prompts", "5 Context"), ("meta", "0 Decisions")):
                self.assertTrue(lucy_mcp.read_pane(key, 400).startswith(head), key)
            self.assertFalse([c for c in calls if c[0] == "capture-pane"])
            out = lucy_mcp.layout()
            self.assertIn("CC: %44 title of", out)
            self.assertIn("meta: %41 title of %41 (alias: section 0 Decisions)", out)
            self.assertIn("settings: (not open)", out)
            self.assertIn("Home: (not open)", out)
            calls.clear()
            for key in ("settings", "services", "prompts", "meta", "CC", "leaf"):
                self.assertTrue(lucy_mcp.dashboard_key(key, ["1"]).startswith("Error:"), key)
                self.assertTrue(lucy_mcp.dashboard_click(key, "x").startswith("Error:"), key)
            self.assertEqual(calls, [])

    def test_lazy_feed_missing_session(self):
        with mock.patch("lucytop.lucy.mcp.tmux", return_value="\n"):
            self.assertEqual(lucy_mcp.lazy_feed(), "Error: Lazy Terminal session not found")

    def test_lazy_feed_tails_log(self):
        with tempfile.TemporaryDirectory() as t:
            Path(t, "activity.log").write_text("".join(f"l{i}\n" for i in range(10)))
            with mock.patch("lucytop.lucy.mcp.tmux", side_effect=["%2\n", t+"\n"]) as tmux:
                self.assertEqual(lucy_mcp.lazy_feed(3), "l7\nl8\nl9")
            self.assertEqual(tmux.call_args_list[1].args, ("show-options", "-pqv", "-t", "%2", "@lucy_session_dir"))
            with mock.patch("lucytop.lucy.mcp.tmux", side_effect=["%2\n", t+"/missing\n"]):
                self.assertTrue(lucy_mcp.lazy_feed().startswith("Error:"))


class McpControlTests(unittest.TestCase):
    def test_dashboard_key_refuses_shell_pane(self):
        with mock.patch("lucytop.lucy.mcp.tmux") as tmux:
            for pane in ("C", "B", "feed", "header", "x"):
                self.assertTrue(lucy_mcp.dashboard_key(pane, ["1"]).startswith("Error:"), pane)
            tmux.assert_not_called()

    def test_dashboard_key_refuses_control_text_and_quit(self):
        with mock.patch("lucytop.lucy.mcp.tmux") as tmux:
            for keys in (["ls\n"], ["\x1b[A"], [], ["1"]*41, [1], ["Q"], "4 Q", None, ["x"*61]):
                self.assertTrue(lucy_mcp.dashboard_key("Home", keys).startswith("Error:"), keys)
            tmux.assert_not_called()

    def test_dashboard_key_accepts_string_or_list(self):
        # Lucy Claude sent "4" and "Tab" as plain strings; both forms work.
        for keys in ("4", "Tab", "4 Enter", ["4", "Enter"], ["/", "docker", "Enter"], "p"):
            with mock.patch("lucytop.lucy.mcp.tmux", side_effect=lambda *a: "\n" if "@lucy_confirm" in a or "@lucy_modal" in a else "%1\n" if a[0]=="show-options" else "") as tmux:
                self.assertTrue(lucy_mcp.dashboard_key("Home", keys).startswith("OK"), keys)
        sent=[c.args for c in tmux.call_args_list if c.args[0]=="send-keys"]
        self.assertEqual(sent, [("send-keys", "-t", "%1", "-l", "p")])
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=lambda *a: "\n" if "@lucy_confirm" in a or "@lucy_modal" in a else "%1\n" if a[0]=="show-options" else "") as tmux:
            lucy_mcp.dashboard_key("Home", "/ docker Enter")
        self.assertEqual([c.args for c in tmux.call_args_list if c.args[0]=="send-keys"],
                         [("send-keys", "-t", "%1", "-l", "/"), ("send-keys", "-t", "%1", "-l", "docker"), ("send-keys", "-t", "%1", "Enter")])

    def screen(self, text):
        return lambda *a: "\n" if "@lucy_confirm" in a or "@lucy_modal" in a else {"show-options": "%2\n", "display-message": "Connections     F3\n", "capture-pane": text}.get(a[0], "")

    def test_y_is_refused_while_a_confirmation_shows(self):
        question = "list\n ⚠ Force kill python (123)?  [Y yes] [N no]\n"
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=self.screen(question)) as tmux, mock.patch("time.sleep"):
            self.assertIn("confirmation", lucy_mcp.dashboard_key("T", "y"))
            self.assertIn("confirmation", lucy_mcp.dashboard_key("T", ["k", "y"]))
            self.assertIn("confirmation", lucy_mcp.dashboard_click("T", "Y yes"))
        self.assertNotIn(("send-keys", "-t", "%2", "-l", "y"), [c.args for c in tmux.call_args_list])
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=self.screen("nothing pending\n")) as tmux, mock.patch("time.sleep"):
            self.assertTrue(lucy_mcp.dashboard_key("T", "/ yarn").startswith("OK"))
            self.assertTrue(lucy_mcp.dashboard_confirm("T").startswith("Error"))
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=self.screen(question)) as tmux:
            self.assertIn("Force kill python (123)?", lucy_mcp.dashboard_confirm("T"))
        self.assertIn(("send-keys", "-t", "%2", "-l", "y"), [c.args for c in tmux.call_args_list])

    def test_click_by_text_and_coordinates(self):
        screen = "┏━ ▸ 3 Compute ━┓\n┃ Docker  [e] expand ┃\n"
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=self.screen(screen)) as tmux:
            self.assertEqual(lucy_mcp.dashboard_click("T", "[e]"), "OK: left click at 11,1 on T")
        sent = [c.args for c in tmux.call_args_list if c.args[0] == "send-keys"]
        self.assertEqual(bytes.fromhex("".join(sent[0][4:])), b"\x1b[<0;12;2M")
        self.assertEqual(bytes.fromhex("".join(sent[1][4:])), b"\x1b[<0;12;2m")
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=self.screen(screen)) as tmux:
            self.assertTrue(lucy_mcp.dashboard_click("T", "3,0", "wheel_down").startswith("OK"))
            self.assertTrue(lucy_mcp.dashboard_click("T", "not there").startswith("Error"))
            self.assertTrue(lucy_mcp.dashboard_click("T", "[e]", "double").startswith("Error"))
        sent = [c.args for c in tmux.call_args_list if c.args[0] == "send-keys"]
        self.assertEqual([bytes.fromhex("".join(a[4:])) for a in sent], [b"\x1b[<65;4;1M"])

    def test_results_are_capped_and_filtered(self):
        text = "\n".join(["CPU"] + [f"proc {i} chrome" if i % 2 else f"proc {i} R" for i in range(1000)])
        with mock.patch("lucytop.ui.overview.snapshot_text", return_value=text):
            out = lucy_mcp.snapshot("all")
            self.assertEqual(len(out.splitlines()), lucy_config.get("claude.lucytop.result_lines") + 1)
            self.assertIn("more lines", out)
            out = lucy_mcp.snapshot("all", match="CHROME", max_lines=2000)
            self.assertTrue(all("chrome" in l or l == "CPU" for l in out.splitlines()))
            self.assertEqual(len(out.splitlines()), 501)

    def test_restart_only_dead(self):
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=["%1\n", "0\n"]) as tmux:
            self.assertTrue(lucy_mcp.restart_pane("Rail").startswith("Error:"))
        self.assertEqual(len(tmux.call_args_list), 2)
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=["%1\n", "1\n", ""]) as tmux:
            self.assertTrue(lucy_mcp.restart_pane("Logs").startswith("OK"))
        self.assertEqual(tmux.call_args_list[2].args, ("respawn-pane", "-t", "%1", *lucy_mcp.RESTART["Logs"]))
        with mock.patch("lucytop.lucy.mcp.tmux") as tmux:
            self.assertTrue(lucy_mcp.restart_pane("C").startswith("Error:"))
            tmux.assert_not_called()

    def test_focus_and_zoom(self):
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=["%3\n", "", ""]) as tmux:
            self.assertTrue(lucy_mcp.focus("C").startswith("OK"))
        self.assertEqual(tmux.call_args_list[2].args, ("select-pane", "-t", "%3"))
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=["%3\n", "", "", ""]) as tmux:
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
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=tmux), mock.patch("lucytop.lucy.mcp._shell_idle", return_value=state.split()[0]!="busy"):
            result=lucy_mcp.lazy_request("why is the fan loud")
        return result,[a for a in sent if a[0]=="send-keys"]

    def test_lazy_request_types_a_question_at_an_empty_prompt(self):
        result,keys=self.lazy("123 22 4","ish@mac ~/Downloads % ")
        self.assertTrue(result.startswith("OK"),result)
        self.assertEqual(keys,[("send-keys","-t","%5","-l","? why is the fan loud"),("send-keys","-t","%5","Enter")])
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=lambda *a:{"show-options":"%5\n","display-message":"123 2 0",
                                                                "capture-pane":"% \n"}.get(a[0],"")) as tmux, \
                mock.patch("lucytop.lucy.mcp._shell_idle", return_value=True):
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
        with mock.patch("lucytop.lucy.mcp.tmux") as tmux:
            for bad in ("", "a\nrm -rf ~", "\x1b[31m", "?? sneaky", "x"*501, None):
                self.assertTrue(lucy_mcp.lazy_request(bad).startswith("Error"), repr(bad))
            tmux.assert_not_called()

    def test_shell_idle_reads_foreground_group(self):
        ps=("  10     1    10    10 Python\n  11    10    11    11 -zsh\n")
        busy=ps.replace("  11    10    11    11 -zsh","  11    10    11    12 -zsh\n  12    11    12    12 vim")
        for table,idle in ((ps,True),(busy,False),("  10 1 10 10 Python\n",False)):
            with mock.patch("lucytop.lucy.mcp.subprocess.run", return_value=subprocess.CompletedProcess([],0,table,"")):
                self.assertEqual(lucy_mcp._shell_idle("10"), idle, table)

    def test_connections_reachable(self):
        """T (F3's old key) is the grid now: keys go to the grid pane (F3 zooms its Connections tile)."""
        self.assertIn("connections", lucy_mcp.SECTIONS)
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=lambda *a: "\n" if "@lucy_confirm" in a or "@lucy_modal" in a else "%2\n" if a[0] == "show-options" else "") as tmux:
            self.assertTrue(lucy_mcp.dashboard_key("T", ["A"]).startswith("OK"))
        self.assertEqual(tmux.call_args_list[0].args, ("show-options", "-qv", "-t", "main", "@lucy_T"))
        self.assertEqual(tmux.call_args_list[-1].args, ("send-keys", "-t", "%2", "-l", "A"))

    def test_runbook_save_adds_replaces_and_looks_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"config").mkdir()
            book = root/"config/lucy_runbook.md"
            book.write_text("# Book\n\n### Brief\nread_pane Rail\n\n## Learned recipes\n\n<!-- note -->\n")
            with mock.patch.object(lucy_config, "ROOT", root):
                self.assertEqual(lucy_mcp.runbook_save("Find open file", "inspect pid\n# not a heading"), "OK: saved recipe: Find open file")
                self.assertEqual(lucy_mcp.runbook_save("Docker size", "snapshot docker match=GB"), "OK: saved recipe: Docker size")
                self.assertEqual(lucy_mcp.runbook_save("find OPEN file", "report Open files match=x"), "OK: updated recipe: find OPEN file")
                text = book.read_text()
                self.assertEqual(text.count("### "), 3)
                self.assertNotIn("inspect pid", text)
                self.assertNotIn("# not a heading", text)
                self.assertIn("<!-- note -->", text)
                self.assertLess(text.index("### Docker size"), text.index("### find OPEN file"))
                self.assertEqual(lucy_mcp.runbook(), "Brief\nDocker size\nfind OPEN file")
                self.assertIn("match=GB", lucy_mcp.runbook("docker"))
                self.assertIn("No recipe", lucy_mcp.runbook("zzz"))
                for title, steps in (("x", "ok"), ("Two\nlines", "ok"), ("## sneaky", "ok"), ("Fine title", ""),
                                     ("Fine title", "a\x1b[31m"), ("Fine title", "x"*1501)):
                    self.assertTrue(lucy_mcp.runbook_save(title, steps).startswith("Error"), (title, steps))

    def test_fix_layout_runs_resize_then_reports(self):
        with mock.patch("lucytop.lucy.mcp._run", return_value="") as run, mock.patch("lucytop.lucy.mcp.layout", return_value="Home: %0"):
            self.assertEqual(lucy_mcp.fix_layout(), "Home: %0")
        self.assertEqual(run.call_args.args[0][-1], "--resize-main")
        self.assertIn("LUCYTOP_SOCKET="+lucy_config.tmux_socket(), run.call_args.args[0])

    def test_tools_registered(self):
        names = {f.__name__ for f in lucy_mcp.TOOLS}
        self.assertTrue({"focus", "zoom", "dashboard_key", "restart_pane", "run_tests"} <= names)


class McpPlaneTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.dict(os.environ, HOME=tmp.name), mock.patch.object(store, "local_host", lambda: "mcphost")):
            p.start()
            self.addCleanup(p.stop)
        with store.connect() as db:
            for job in lucy_overview.GROUPS["resources"]:
                store.write(db, "mcphost", job.__name__, [("L", "stored-"+job.__name__)], 2)

    @pytest.mark.slow
    @pytest.mark.serial
    def test_mcp_snapshot_fast_from_store(self):
        with mock.patch("subprocess.run") as run, \
                mock.patch.object(lucy_collector, "collect_once", side_effect=AssertionError("collected")):
            t = time.time()
            out = lucy_mcp.snapshot("resources")
            took = time.time()-t
        self.assertLess(took, 0.2)
        run.assert_not_called()
        self.assertIn("stored-cpu", out)
        self.assertTrue(out.startswith("As of"))

    @pytest.mark.slow
    @pytest.mark.serial
    def test_fresh_snapshot_does_not_hang_on_blocked_collect(self):
        release = threading.Event()
        self.addCleanup(release.set)
        def slow(names, host=None, source="reader"):
            release.wait(30)
            return {}
        with mock.patch.object(lucy_collector, "collect_once", side_effect=slow), \
                mock.patch.object(lucy_mcp, "FRESH_WAIT", 0.5):
            t = time.time()
            out = lucy_mcp.snapshot("resources", fresh=True)
            took = time.time()-t
        self.assertLess(took, 2.0)
        self.assertIn("(refresh still running)", out)
        self.assertIn("stored-cpu", out)

    @pytest.mark.slow
    @pytest.mark.serial
    def test_repeated_fresh_timeouts_start_one_collect(self):
        release = threading.Event()
        self.addCleanup(release.set)
        calls = []
        def slow(names, host=None, source="reader"):
            calls.append(1)
            release.wait(30)
            return {}
        with mock.patch.object(lucy_collector, "collect_once", side_effect=slow), \
                mock.patch.object(lucy_mcp, "FRESH_WAIT", 0.3):
            t = time.time()
            first = lucy_mcp.snapshot("resources", fresh=True)
            second = lucy_mcp.snapshot("resources", fresh=True)
            self.assertLess(time.time()-t, 2.0)
        self.assertEqual(len(calls), 1)
        for out in (first, second):
            self.assertIn("(refresh still running)", out)
            self.assertIn("stored-cpu", out)

    def test_fallback_read_never_collects(self):
        # empty store: a store-only fallback must not call collect_once
        with store.connect() as db:
            db.execute("DELETE FROM latest")
        release = threading.Event()
        self.addCleanup(release.set)
        calls = []
        def slow(names, host=None, source="reader"):
            calls.append(1)
            release.wait(30)
            return {}
        with mock.patch.object(lucy_collector, "collect_once", side_effect=slow), \
                mock.patch.object(lucy_mcp, "FRESH_WAIT", 0.3):
            out = lucy_mcp.snapshot("resources", fresh=True)
            lucy_mcp.snapshot("resources")
        self.assertEqual(len(calls), 1)
        self.assertIn("(refresh still running)", out)

    @pytest.mark.slow
    @pytest.mark.serial
    def test_snapshot_does_not_hang_on_blocked_store(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with mock.patch.object(lucy_overview, "snapshot_text", side_effect=lambda *a, **k: release.wait(30)), \
                mock.patch.object(lucy_mcp, "READ_WAIT", 0.3):
            t = time.time()
            out = lucy_mcp.snapshot("resources")
        self.assertLess(time.time()-t, 2.0)
        self.assertTrue(out.startswith("Error:"))

    def test_mcp_snapshot_connections_from_store(self):
        from lucytop.plane.store import Records
        with store.connect() as db:
            store.write(db, "mcphost", "connections", Records([("Wi-Fi · en0", "Connected")], [["Wi-Fi", "en0", "Connected", "home"]]), 3, kind="state")
        with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen, \
                mock.patch.object(lucy_collector, "collect_once", side_effect=AssertionError("collected")):
            out = lucy_mcp.snapshot("connections")
        run.assert_not_called()
        popen.assert_not_called()
        self.assertTrue(out.startswith("As of"), out)
        self.assertIn("en0", out)
        self.assertIn("WI-FI", out)

    def test_mcp_snapshot_all_leaves_out_on_demand_jobs(self):
        # explorer_index rows are raw index sizes, not status: "all" never shows (or asks for) on-demand jobs.
        from lucytop.plane.store import Records
        with store.connect() as db:
            store.write(db, "mcphost", "explorer_index", Records([("processes", "12 lines")], {"processes": ["1 0 x"]}), 5, kind="metric")
        with mock.patch.object(lucy_collector, "collect_once", side_effect=AssertionError("collected")):
            out = lucy_mcp.snapshot("all")
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                lucy_overview.snapshot("all", collect=False)
        for text in (out, buf.getvalue()):
            self.assertNotIn("EXPLORER_INDEX", text)
            self.assertNotIn("12 lines", text)

    def test_report_has_live_header(self):
        with mock.patch("lucytop.cli.section", return_value=["a", "b"]):
            out = lucy_mcp.report("udp PORTS")
        self.assertRegex(out.splitlines()[0], r"^Live \u00b7 collected \d\d:\d\d:\d\d$")
        self.assertTrue(out.endswith("a\nb"))


class McpSummaryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.dict(os.environ, HOME=tmp.name), mock.patch.object(store, "local_host", lambda: "sumhost")):
            p.start()
            self.addCleanup(p.stop)

    def seed(self, rows=(("a", "1"),), job="services"):
        with store.connect() as db:
            store.write(db, "sumhost", job, list(rows), 30, kind="state")

    def test_brief_without_store_says_so(self):
        self.assertTrue(lucy_mcp.brief().startswith("No summary yet"))

    def test_brief_builds_when_missing(self):
        import lucytop.plane.summary as lucy_summary
        job = next(j for s in lucy_summary.load_spec()["sections"] for j in (s.get("jobs") or []))
        self.seed([("row-one", "value-one")], job)
        with store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM documents").fetchone()[0], 0)
        text = lucy_mcp.brief()
        self.assertIn("row-one", text)
        self.assertIn("Sections for summary(name)", text)

    def test_brief_advances_cursor(self):
        import lucytop.plane.summary as lucy_summary
        job = next(j for s in lucy_summary.load_spec()["sections"] for j in (s.get("jobs") or []))
        self.seed([("first-row", "1")], job)
        first = lucy_mcp.brief()
        self.assertIn("first-row", first)
        self.assertIn("Changes in the last 24 h", first)
        time.sleep(0.02)
        self.seed([("first-row", "1"), ("second-row", "2")], job)
        second = lucy_mcp.brief()
        self.assertIn("Changes since your last brief", second)
        tail = second.split("Changes since your last brief")[1]
        self.assertIn("second-row", tail)
        self.assertNotIn("first-row", tail.split("Sections for")[0].replace("second-row", ""))
        with store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM cursors WHERE client='lucy'").fetchone()[0], 1)
        third = lucy_mcp.brief().split("Changes since your last brief")[1]
        self.assertIn("\n  none\n", third)

    @pytest.mark.slow
    @pytest.mark.serial
    def test_brief_under_200ms(self):
        import lucytop.plane.summary as lucy_summary
        for s in lucy_summary.load_spec()["sections"]:
            for job in s.get("jobs") or []:
                self.seed([(f"{job} {i}", "x"*40) for i in range(30)], job)
        lucy_summary.build()
        lucy_mcp.brief()  # warm-up: imports and first connection
        start = time.perf_counter()
        text = lucy_mcp.brief()
        self.assertLess(time.perf_counter()-start, 0.2)
        self.assertNotIn("No summary yet", text)

    def test_summary_lists_and_unknown(self):
        import lucytop.plane.summary as lucy_summary
        job = next(j for s in lucy_summary.load_spec()["sections"] for j in (s.get("jobs") or []))
        self.seed([("r", "v")], job)
        lucy_summary.build()
        listing = lucy_mcp.summary()
        name = listing.splitlines()[0].split()[0]
        self.assertIn("chars", listing)
        self.assertTrue(lucy_mcp.summary(name))
        bad = lucy_mcp.summary("nope")
        self.assertTrue(bad.startswith("Error:"))
        self.assertIn(name, bad)

    def test_changes_tool_since(self):
        self.seed([("one", "1")])
        time.sleep(0.02)
        self.seed([("one", "2")])
        out = lucy_mcp.changes("services", "1h")
        self.assertIn("one", out)
        self.assertEqual(lucy_mcp.changes("nojob", "1h"), "No changes in that window.")
        self.assertTrue(lucy_mcp.changes("", "bogus").startswith("Error:"))

    def test_new_tools_allowed(self):
        import lucytop.lucy.panes as lucy_panes
        for name in ("brief", "summary", "changes"):
            self.assertIn("mcp__lucytop__"+name, lucy_panes.ALLOWED)
            self.assertIn(name, [t.__name__ for t in lucy_mcp.TOOLS])

    def test_brief_rejects_bad_client_and_writes_nothing(self):
        self.seed()
        lucy_mcp.brief()
        def count():
            with store.connect() as db:
                return db.execute("SELECT count(*) FROM cursors").fetchone()[0]
        before = count()
        for bad in ("x"*10000, "a/b", "has space", "", "a"*65):
            self.assertTrue(lucy_mcp.brief(bad).startswith("Error:"), bad[:20])
        self.assertEqual(count(), before)
        self.assertFalse(lucy_mcp.brief("ok-client_1.x").startswith("Error:"))

    def test_brief_says_when_changes_were_truncated(self):
        import lucytop.plane.summary as lucy_summary
        job = next(j for s in lucy_summary.load_spec()["sections"] for j in (s.get("jobs") or []))
        self.seed([("seed", "0")], job)
        lucy_summary.build()
        for n in range(6):  # each write is capped, so several writes make >200 changes
            self.seed([(f"row{n}-{i}", "v") for i in range(45)], job)
        text = lucy_mcp.brief()
        self.assertRegex(text, r"\(\d+ older changes not shown; changes\(since=")


    def limits(self, **values):
        real = lucy_config.get
        p = mock.patch.object(lucy_config, "get", lambda k, *a: values[k[8:]] if k.startswith("summary.") and k[8:] in values else real(k, *a))
        p.start()
        self.addCleanup(p.stop)

    def test_changes_tool_caps_rows_and_says_so(self):
        """I2: the row cap takes effect and is flagged; it comes from summary.changes_rows."""
        self.limits(changes_rows=5)
        self.seed([])
        self.seed([(f"r{i}", "v") for i in range(12)])
        out = lucy_mcp.changes("services", "1h").splitlines()
        self.assertEqual(len(out), 6)
        self.assertRegex(out[-1], r"more changes not shown")

    def test_changes_and_brief_cap_characters(self):
        """I2: long values are cut per line and the change text stops at summary.changes_chars, with a note."""
        import lucytop.plane.summary as lucy_summary
        self.limits(change_line_chars=120, changes_chars=1500)
        job = next(j for s in lucy_summary.load_spec()["sections"] for j in (s.get("jobs") or []))
        self.seed([("seed", "0")], job)
        lucy_summary.build()
        self.seed([(f"big{i}", "y"*5000) for i in range(40)], job)
        out = lucy_mcp.changes(job, "1h")
        self.assertLessEqual(len(out), 1500)
        self.assertTrue(all(len(line) <= 120 for line in out.splitlines()))
        self.assertRegex(out, r"\(… \d+ more cut;")
        text = lucy_mcp.brief()
        part = text.split("Changes in the last 24 h")[1].split("Sections for summary")[0]
        self.assertLessEqual(len(part), 1500+10)
        self.assertRegex(part, r"\(… \d+ more cut;")

    def test_journal_cap_comes_from_config(self):
        self.assertEqual(lucy_mcp.journal_chars(), lucy_config.get("summary.journal_chars"))


def test_mcp_tool_calls_journaled_with_pane(monkeypatch):
    import asyncio
    import json
    import lucytop.plane.journal as lucy_journal
    monkeypatch.setenv("LUCY_PANE", "CC")
    secret = "ghp_" + "c"*36
    app = lucy_mcp.build()
    asyncio.run(app.call_tool("runbook", {"match": f"token={secret}"}))
    asyncio.run(app.call_tool("setting", {"key": "lucytop.yaml:paths.data_dir", "value": "/tmp/x"}))
    assert lucy_journal.flush(5) == 0
    with store.connect() as db:
        rows = [dict(r) for r in db.execute("SELECT source, kind, text, episode, refs FROM journal ORDER BY id")]
    assert [(r["source"], r["kind"]) for r in rows] == [("lucy-claude", "command"), ("lucy-claude", "approval"),
                                                        ("lucy-claude", "error")]
    assert rows[0]["text"] == "runbook [sensitive content omitted]"
    assert rows[1]["text"].startswith("setting {") and "paths.data_dir" in rows[1]["text"]
    assert rows[2]["text"].startswith("setting Error:")
    assert all(r["episode"].startswith("lucy-claude|CC|") and json.loads(r["refs"]) == {"pane": "CC"} for r in rows)


def test_broken_catalog_import_never_breaks_a_tool(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "lucytop.lazy.catalog", None)   # makes the import raise
    wrapped = lucy_mcp._lucy_journaled(lambda match="": "the normal result")
    assert wrapped(match="x") == "the normal result"


def test_mcp_tool_exception_journaled_and_raised(monkeypatch):
    import lucytop.plane.journal as lucy_journal
    monkeypatch.delenv("LUCY_PANE", raising=False)
    def boom(match: str = ""):
        raise RuntimeError("broken")
    boom.__name__ = "runbook"
    wrapped = lucy_mcp._lucy_journaled(boom)
    try:
        wrapped(match="x")
    except RuntimeError:
        pass
    else:
        raise AssertionError("the tool's exception is raised")
    lucy_journal.flush(5)
    with store.connect() as db:
        rows = db.execute("SELECT kind, text, refs FROM journal ORDER BY id").fetchall()
    assert [r[0] for r in rows] == ["command", "error"] and "RuntimeError" in rows[1][1] and rows[0][2] is None


SENSITIVE_TEXTS = ("my token is abc123def456", "the secret is swordfish", "cat ~/.ssh/id_rsa")


def test_mcp_sensitive_args_and_results_omitted(monkeypatch):
    import asyncio
    import lucytop.lazy.catalog as lazy_catalog
    import lucytop.plane.journal as lucy_journal
    monkeypatch.setenv("LUCY_PANE", "C")
    app = lucy_mcp.build()
    for i, text in enumerate(SENSITIVE_TEXTS):
        asyncio.run(app.call_tool("lazy_request", {"request": f"{text} {i}"}))
        lucy_mcp._lucy_journaled(lambda match="", text=text: f"Error: {text}")(match=f"plain {i}")
    lucy_journal.flush(5)
    with store.connect() as db:
        texts = [r[0] for r in db.execute("SELECT text FROM journal ORDER BY id")]
    assert texts and all(word not in t for t in texts for word in ("abc123def456", "swordfish", "id_rsa"))
    assert texts.count(f"lazy_request {lazy_catalog.OMIT}") == 3
    assert sum(t.endswith(lazy_catalog.OMIT) for t in texts if t.startswith("<lambda>")) == 3


NEW_LUCY_TOOLS = ("decisions", "tasks", "task_run", "task_cancel", "providers", "preview", "approve", "reject", "pause")


def test_mcp_new_tools_registered_and_allowed():
    import asyncio
    import lucytop.llm.tools as lucy_tools
    import lucytop.lucy.panes as lucy_panes
    served = {t.name for t in asyncio.run(lucy_mcp.build().list_tools())}
    assert set(NEW_LUCY_TOOLS) <= served
    for name in NEW_LUCY_TOOLS:
        assert lucy_tools.CATALOG[name].fn is getattr(lucy_mcp, name)
    for name in ("decisions", "tasks", "task_run", "task_cancel", "providers", "preview"):
        assert "mcp__lucytop__"+name in lucy_panes.ALLOWED
    assert "lazy_put" not in served


def test_approve_tool_is_not_preallowed():
    import lucytop.llm.tools as lucy_tools
    import lucytop.lucy.panes as lucy_panes
    for name in ("approve", "reject", "pause"):
        assert "mcp__lucytop__"+name not in lucy_panes.ALLOWED and lucy_tools.CATALOG[name].grade == "heavy"


def test_lucy_decisions_approve_reject():
    import lucytop.plane.actions as actions
    with store.connect() as db:
        t = actions.propose(db, "tool", "read hosts", "spends", "task:r1", {"tool": "read_file", "args": {}, "why": "w", "run": "r1"})
        c = actions.propose(db, "command", "list tmp", "spends", "task:r1", {"tool": "run_command", "args": {"cmd": "ls"},
                                                                         "why": "w", "run": "r1"})
    out = lucy_mcp.decisions()
    assert f"#{t}" in out and f"#{c}" in out and "read hosts" in out and "spends" in out
    with store.connect() as db:
        tag = actions.get(db, t).args_hash[:8]
    assert tag in out
    assert "approve commands in Lucy Control" in lucy_mcp.approve(c, "list tmp")
    for wrong in ("list tmp", "", "read", tag[:7], "deadbeef"):
        assert lucy_mcp.approve(t, wrong).startswith("Error"), wrong
    assert lucy_mcp.reject(c, "read hosts").startswith("Error")
    with store.connect() as db:
        assert actions.get(db, t).state == "proposed" and actions.get(db, c).state == "proposed"
    assert lucy_mcp.approve(t, tag.upper()).startswith("OK")
    assert lucy_mcp.reject(c, "list tmp").startswith("OK")
    assert lucy_mcp.approve(99999, "x").startswith("Error")
    with store.connect() as db:
        assert (actions.get(db, t).decided_by, actions.get(db, t).state) == ("lucy-prompt", "approved")
        assert actions.get(db, c).state == "rejected"
    assert f"#{t}" not in lucy_mcp.decisions("proposed") and f"#{c}" in lucy_mcp.decisions("all")


def test_lucy_tasks_run_cancel(monkeypatch):
    import lucytop.plane.pause as lucy_pause
    import lucytop.plane.tasks as lucy_tasks
    out = lucy_mcp.tasks()
    assert "log_summary  trigger event: logs.batch" in out and "optimize  trigger demand: optimize" in out
    got = lucy_mcp.task_run("optimize")
    assert got.startswith("OK: queued optimize run ")
    run = got.rsplit(" ", 1)[1]
    assert lucy_mcp.task_run("optimize") == "OK: optimize already has a queued run"
    assert lucy_mcp.task_run("nope").startswith("Error: no runnable task")
    assert lucy_mcp.task_run("log_summary").startswith("Error: log_summary runs on its logs.batch events")
    with store.connect() as db:
        lucy_pause.on(db, "control")
    out = lucy_mcp.tasks()
    assert out.startswith("Paused (F12)") and f"run {run}  queued" in out
    assert lucy_mcp.task_cancel(run) == f"OK: cancelled run {run}"
    assert lucy_mcp.task_cancel(run).startswith("Error: no open run")
    with store.connect() as db:
        assert lucy_tasks._get(db, run)["state"] == "cancelled"
    monkeypatch.setattr(lucy_tasks, "_raw", lambda: {"bad": {"profile": "nope"}})
    assert "bad  not run: unknown profile 'nope'" in lucy_mcp.tasks()


def test_lucy_providers_lists_registry_bounded(monkeypatch):
    import lucytop.llm.gateway as lucy_llm
    out = lucy_mcp.providers()
    lines = out.splitlines()
    assert [l.split()[0] for l in lines] == list(lucy_llm.ADAPTERS)
    assert all("billing: " in l and "canary: " in l and "caps: " in l for l in lines)
    http = [pid for pid, a in lucy_llm.ADAPTERS.items() if a.http]
    assert http and all("unavailable — " in l for l in lines if l.split()[0] in http)   # closed loopback port (conftest)
    gate = threading.Event()
    slow = next(iter(lucy_llm.ADAPTERS))
    real = lucy_mcp._provider_line
    def line(pid):
        if pid == slow:
            gate.wait(10)
        return real(pid)
    monkeypatch.setattr(lucy_mcp, "_provider_line", line)
    monkeypatch.setattr(lucy_mcp, "READ_WAIT", 0.05)
    monkeypatch.setattr(lucy_config, "get", lambda key, _get=lucy_config.get: 0.01 if key == "llm.probe_seconds" else _get(key))
    started = time.monotonic()
    out = lucy_mcp.providers()
    gate.set()
    assert time.monotonic()-started < 2 and f"{slow}  no answer within" in out


def test_lucy_preview_masked_and_capped(monkeypatch):
    import lucytop.llm.recipes as lucy_recipes
    text = "# Context preview: x\n" + "ghp_" + "c"*36 + "\n" + "y"*5000
    monkeypatch.setattr(lucy_recipes, "preview", lambda profile, request=None: text)
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda key: 1000 if key == "claude.lucytop.preview_bytes" else real(key))
    out = lucy_mcp.preview("x")
    assert "ghp_" not in out and len(out.encode()) <= 1000 and "cut at 1000 bytes" in out
    assert lucy_mcp.preview("").startswith("Error")
    monkeypatch.undo()
    assert "Invalid: no context recipe for 'nobody'" in lucy_mcp.preview("nobody")
    assert lucy_mcp.preview("lazy_answer").startswith("# Context preview: lazy_answer")


def test_dashboard_confirm_records_action():
    import lucytop.plane.actions as actions
    question = "list\n ⚠ Force kill python (123)?  [Y yes] [N no]\n"
    screen = lambda *a: "\n" if "@lucy_confirm" in a or "@lucy_modal" in a else {"show-options": "%2\n", "display-message": "Connections     F3\n", "capture-pane": question}.get(a[0], "")
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=screen):
        assert lucy_mcp.dashboard_confirm("T").startswith("OK")
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=lambda *a: "\n" if "@lucy_confirm" in a or "@lucy_modal" in a else {"show-options": "%2\n", "display-message": "Connections     F3\n",
                                                                     "capture-pane": "nothing\n"}.get(a[0], "")):
        assert lucy_mcp.dashboard_confirm("T").startswith("Error")
    with store.connect() as db:
        rows = actions.listing(db, states=None)
    assert [(a.state, a.decided_by, a.source, a.kind) for a in rows] == [("failed", "lucy-prompt", "lucy", "tool"),
                                                                       ("done", "lucy-prompt", "lucy", "tool")]
    assert "Force kill python" in rows[1].title


if __name__ == "__main__":
    unittest.main()


def test_approve_shows_what_it_binds_to():
    import asyncio
    tools = {t.name: t for t in asyncio.run(lucy_mcp.build().list_tools())}
    for name in ("approve", "reject"):
        assert tools[name].inputSchema["required"] == ["id", "expect"]


# ---- final review C-1: @lucy_confirm, read before keys and clicks, fail closed
def guard_tmux(option="", screen="rows\n", fail=False, calls=None, typing="", input_fail=False, owner="", owner_fail=False,
               modal="", modal_fail=False):
    """tmux for the guard tests: panes %1 (Home) and %2 (console); @lucy_confirm per pane (fail: unreadable);
    @lucy_input on the console (typing: set, find or ""; input_fail: unreadable); @lucy_owner_only on the console
    (owner: "1" while an owner-only row is selected; owner_fail: unreadable)."""
    def fake(*a):
        if calls is not None:
            calls.append(a)
        if a[0] == "show-options" and "@lucy_modal" in a:   # B12: a modal view open on Home (modal_fail: unreadable)
            if modal_fail:
                raise lucy_mcp.TmuxError("timed out")
            return (modal if a[a.index("-t")+1] == "%1" else "") + "\n"
        if a[0] == "show-options" and "@lucy_owner_only" in a:
            if owner_fail:
                raise lucy_mcp.TmuxError("timed out")
            return (owner if a[a.index("-t")+1] == "%2" else "") + "\n"
        if a[0] == "show-options" and "@lucy_input" in a:
            if input_fail:
                raise lucy_mcp.TmuxError("timed out")
            return (typing if a[a.index("-t")+1] == "%2" else "") + "\n"
        if a[0] == "show-options" and "@lucy_confirm" in a:
            if fail:
                raise lucy_mcp.TmuxError("timed out")
            return (option if a[a.index("-t")+1] == "%2" else "") + "\n"
        if a[0] == "show-options":
            return ("%2" if "ctl" in a[-1] else "%1") + "\n"
        if a[0] == "capture-pane":
            return screen
        return ""
    return fake


@pytest.mark.parametrize("width", [48, 80, 100])
def test_long_approve_question_refused_at_any_width(width):
    from tests.ui.test_console import long_confirm
    import lucytop.ui.console as console
    c, _ = long_confirm()
    screen = "\n".join(console.text(c, 24, width))+"\n"
    calls = []
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux("", screen, calls=calls)), mock.patch("time.sleep"):
        assert "confirmation" in lucy_mcp.dashboard_key("console", "y")          # the text layer alone sees the marker
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(c.confirm.text, "blank\n", calls=calls)), mock.patch("time.sleep"):
        for keys in ("y", "Y", "Enter", ["Down", "y"]):
            assert "confirmation" in lucy_mcp.dashboard_key("console", keys), keys
        assert "confirmation" in lucy_mcp.dashboard_click("console", "0,0")
        assert "confirmation" in lucy_mcp.dashboard_key("Home", "y")             # either view's confirm blocks
        assert not [a for a in calls if a[0] == "send-keys" and a[-1] in ("y", "Y", "Enter")]
        assert lucy_mcp.dashboard_confirm("console").startswith("OK")            # the owner's way stays open


def test_unreadable_confirm_option_fails_closed():
    calls = []
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(fail=True, calls=calls)), mock.patch("time.sleep"):
        for keys in ("y", "Enter"):
            out = lucy_mcp.dashboard_key("console", keys)
            assert out.startswith("Error") and "could not be read" in out, keys
        assert "could not be read" in lucy_mcp.dashboard_click("Rail", "0,0")
        for keys in ("Down", "F12", "Escape"):   # an unreadable mark refuses every key, navigation included
            assert "could not be read" in lucy_mcp.dashboard_key("console", keys), keys
    assert not [a for a in calls if a[0] == "send-keys"]


@pytest.mark.parametrize("view", ["console", "Home"])
def test_marked_confirm_refuses_every_key(view):
    """While @lucy_confirm is set (on either view) a voice can neither answer nor cancel the ⚠: F-keys, Escape, n,
    navigation and text are all refused and nothing is sent; dashboard_confirm stays the commander's way."""
    calls = []
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux("Pause background work?", "blank\n", calls=calls)), \
            mock.patch("time.sleep"):
        for keys in ("F12", "F10", "F8", "F6", "F7", "F1", "Escape", "n", "Down", "q", ["Down", "F12"]):
            out = lucy_mcp.dashboard_key(view, keys)
            assert out.startswith("Error") and "every key is refused" in out, (keys, out)
    assert not [a for a in calls if a[0] == "send-keys"]
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux("", "rows\n", calls=calls)), mock.patch("time.sleep"):
        assert lucy_mcp.dashboard_key(view, "F12").startswith("OK")           # no ⚠ marked: F-keys go through


def test_a_verb_then_y_in_one_call_is_refused_and_q_never_sent():
    calls = []
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(calls=calls)), mock.patch("time.sleep"):
        assert "dashboard_confirm" in lucy_mcp.dashboard_key("console", "a y")
        for keys in ("Q", ["/", "Qwen"], "q Q"):
            assert lucy_mcp.dashboard_key("console", keys).startswith("Error"), keys
    assert not [a for a in calls if a[0] == "send-keys" and ("Q" in a[-1] or a[-1] == "y")]


# ---- seam 5 I-1: a voice never edits, sets or saves through the views; I-2: no raw sequences
def sent_keys(calls):
    return [a[-1] for a in calls if a[0] == "send-keys"]


def test_console_set_edit_window_refused():
    calls = []
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(calls=calls)), mock.patch("time.sleep"):
        for keys in ("=", ["7", "="], "e", "w", ["Down", "=", "false", "Enter"], "C-e", "xe"):
            out = lucy_mcp.dashboard_key("console", keys)
            assert out.startswith("Error") and ("setting()" in out or "control" in out), (keys, out)
        assert lucy_mcp.dashboard_key("Home", "e").startswith("Error")             # any scope: the table's edit key
    assert sent_keys(calls) == ["7", "Down"]   # only what came before the refused key


def test_refused_keys_follow_the_key_table(settings):
    import lucytop.core.keys as lucy_keys
    settings(**{"ui.keys": {**lucy_keys.DEFAULTS, "common": {"Enter": "open", "Esc": "back", "E": "edit", "=": "find", "z": "set"}}})
    assert {"E", "z"} <= lucy_keys.voice_refused_keys() and "=" not in lucy_keys.voice_refused_keys()
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux()), mock.patch("time.sleep"):
        assert lucy_mcp.dashboard_key("console", "z").startswith("Error")
        assert lucy_mcp.dashboard_key("console", "E").startswith("Error")


def test_value_line_is_the_owners():
    calls = []
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(typing="set", calls=calls)), mock.patch("time.sleep"):
        for keys in ("Enter", "BSpace", "false", "1"):
            assert "value line" in lucy_mcp.dashboard_key("console", keys), keys
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(input_fail=True, calls=calls)), mock.patch("time.sleep"):
        assert lucy_mcp.dashboard_key("console", "Enter").startswith("Error")         # unreadable: fail closed
    assert sent_keys(calls) == []
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(typing="find", calls=calls)), mock.patch("time.sleep"):
        assert lucy_mcp.dashboard_key("console", ["floor_seconds", "Enter"]).startswith("OK")   # find text is text
    assert sent_keys(calls) == ["floor_seconds", "Enter"]


def test_raw_sequences_and_escape_tails_refused():
    calls = []
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(calls=calls)), mock.patch("time.sleep"):
        for _ in range(10):   # the seam 5 forge: Escape then an SGR mouse report, as separate tmux calls
            assert lucy_mcp.dashboard_key("Home", ["Escape", "[<0;10;5M"]).startswith("Error")
        for keys in (["[<0;10;5M"], ["[<0;10;5m"], ["[200~rm"], ["[1;5A"], ["Escape", "[A"], ["Escape", "OA"], ["M-x"]):
            assert lucy_mcp.dashboard_key("Home", keys).startswith("Error"), keys
        assert lucy_mcp.dashboard_key("Home", ["F3", "Escape", "Down"]).startswith("OK")   # named keys still work
    assert "[<0;10;5M" not in sent_keys(calls) and sent_keys(calls) == ["F3", "Escape", "Down"]


def test_value_line_on_screen_without_the_mark_is_refused():
    """@lucy_input fail-closed: the mark is unset (its write failed) but the console shows the = line: refused; a
    screen that cannot be read refuses too."""
    calls = []
    screen = "rows\n= collector.floor_seconds: 5▏  Enter saves · Esc cancels\n"
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(screen=screen, calls=calls)), mock.patch("time.sleep"):
        for keys in ("Enter", "BSpace", "7"):
            assert "value line" in lucy_mcp.dashboard_key("console", keys), keys
    assert not sent_keys(calls)
    base = guard_tmux(calls=calls)

    def blind(*a):
        if a[0] == "capture-pane":
            raise lucy_mcp.TmuxError("timed out")
        return base(*a)
    with mock.patch("lucytop.lucy.mcp.tmux", side_effect=blind), mock.patch("time.sleep"):
        assert lucy_mcp.dashboard_key("console", "Enter").startswith("Error")
    assert not sent_keys(calls)


def test_a_modal_view_on_home_refuses_every_key_and_click():
    """B12: while @lucy_modal is set on the Home pane (the classic dashboard, the Monitor, the Inspector, a zoom: a
    voice can't read_pane them) or cannot be read, every key and click on Home is refused, F-keys and Escape too;
    the console is not affected."""
    for kw in ({"modal": "the classic dashboard"}, {"modal_fail": True}):
        calls = []
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=guard_tmux(calls=calls, **kw)), mock.patch("time.sleep"):
            for keys in ("Down", "F6", "Escape", "t"):
                out = lucy_mcp.dashboard_key("Home", keys)
                assert out.startswith("Error") and ("is open on Home" in out or "could not be read" in out), (kw, keys)
            assert lucy_mcp.dashboard_click("Home", "0,0").startswith("Error")
            assert lucy_mcp.dashboard_key("console", "Down").startswith("OK")
        assert [a for a in calls if a[0] == "send-keys"] == [("send-keys", "-t", "%2", "Down")]


def test_console_footer_hints_are_not_clickable_by_a_voice():
    """Owner beta B14: a click on the console's footer hints runs their key, and some (e, =, w) are keys
    dashboard_key refuses, so dashboard_click refuses the footer row (and fails closed on an unreadable height)."""
    import lucytop.ui.console as console
    from tests.ui.test_console import make, settle
    c, _ = make(["d1"])
    settle(c)
    screen = "\n".join(console.text(c, 24, 90))+"\n"
    base = guard_tmux("", screen)
    def height(value):
        def fake(*a):
            if a[0] == "display-message" and "#{pane_height}" in a:
                if value is None:
                    raise lucy_mcp.TmuxError("timed out")
                return value+"\n"
            return base(*a)
        return fake
    with mock.patch("time.sleep"):
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=height("24")):
            assert "footer" in lucy_mcp.dashboard_click("console", "2,23")
            assert "footer" in lucy_mcp.dashboard_click("console", "F1")
            assert lucy_mcp.dashboard_click("console", "2,1").startswith("OK")   # a section still clicks
        with mock.patch("lucytop.lucy.mcp.tmux", side_effect=height(None)):
            assert "footer" in lucy_mcp.dashboard_click("console", "2,1")
