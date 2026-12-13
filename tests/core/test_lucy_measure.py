import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import lucytop.core.measure as lucy_measure


def entry(kind, content, **extra):
    return json.dumps({"type": kind, "message": {"content": content}, **extra})


def use(name, **inp):
    return entry("assistant", [{"type": "tool_use", "name": name, "input": inp}])


class MeasureTests(unittest.TestCase):
    def test_is_discovery_rules(self):
        d = lucy_measure.is_discovery
        self.assertTrue(d("Bash", {"command": "ls ~/x"}, "/repo"))
        self.assertFalse(d("Bash", {"command": "git status"}, "/repo"))
        self.assertFalse(d("Bash", {"command": "timeout 100 python3 -m pytest -q"}, "/repo"))
        self.assertFalse(d("Read", {"file_path": "/repo/a.py"}, "/repo"))
        self.assertTrue(d("Read", {"file_path": "/etc/hosts"}, "/repo"))
        self.assertTrue(d("mcp__lucytop__snapshot", {}, "/repo"))
        self.assertFalse(d("mcp__lucytop__focus", {}, "/repo"))

    def test_turns_counts_until_first_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"s.jsonl"
            path.write_text("\n".join([
                entry("user", "hello", timestamp="t1"), use("Bash", command="ls"),
                use("mcp__lucytop__snapshot"), use("Edit", file_path="/repo/a.py"),
                use("Bash", command="ls"),
                entry("user", [{"type": "tool_result", "content": "x"}]),
                entry("user", "again", timestamp="t2"), use("Read", file_path="/etc/hosts")]))
            got = lucy_measure.turns(path, "/repo")
        self.assertEqual([t["discovery"] for t in got], [2, 1])
        self.assertEqual([t["tools"] for t in got], [3, 1])

    def test_lazy_checks_includes_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp)/"b.sqlite3"
            con = sqlite3.connect(db)
            con.executescript("CREATE TABLE requests(id TEXT PRIMARY KEY);"
                              "CREATE TABLE stages(request_id TEXT, seq INTEGER, stage TEXT, input_bytes INTEGER);"
                              "INSERT INTO requests VALUES('r1'),('r2'),('r3');"
                              "INSERT INTO stages VALUES('r1',1,'check.port',1),('r1',2,'check.files',1),('r2',1,'claude',9);")
            con.commit(); con.close()
            self.assertEqual(sorted(lucy_measure.lazy_checks(db)), [0, 0, 2])

    def test_cpu_percent_uses_time_delta(self):
        outs = iter(["12 0:01.00 python3 lucytop.py --overview --main-pane\n 5 0:09.00 other\n",
                     "12 0:04.00 python3 lucytop.py --overview --main-pane\n 5 0:20.00 other\n"])
        run = lambda *a, **k: type("R", (), {"stdout": next(outs)})()
        self.assertAlmostEqual(lucy_measure.cpu_percent("--overview --main-pane", 10, run=run, sleep=lambda s: None), 30.0)

    def test_cpu_percent_ignores_tmux(self):
        tm = "7 %s /opt/homebrew/bin/tmux -L x new-session python3 lucytop.py --overview --main-pane\n"
        outs = iter([tm % "0:01.00" + "12 0:01.00 python3 lucytop.py --overview --main-pane\n",
                     tm % "0:50.00" + "12 0:03.00 python3 lucytop.py --overview --main-pane\n"])
        run = lambda *a, **k: type("R", (), {"stdout": next(outs)})()
        self.assertAlmostEqual(lucy_measure.cpu_percent("--overview --main-pane", 10, run=run, sleep=lambda s: None), 20.0)

    def test_socket_cpu_counts_only_that_server_and_its_collector(self):
        def ps(home, rail, coll, live, child):
            return (f" 50     1 {live} tmux -L lucytop-main new-session\n"
                    f" 51    50 {live} python3 lucytop.py --overview --main-pane\n"
                    f" 70     1 0:09.00 tmux -L lucytest new-session\n"
                    f" 71    70 {home} python3 lucytop.py --overview --main-pane\n"
                    f" 72    70 {rail} python3 lucytop.py --overview --main-pane --rail\n"
                    f" 73    70 0:05.00 python3 lucytop.py --connections-pane\n"
                    f" 90     1 {coll} python3 lucytop.py --collector run --scope service\n"
                    f" 91    90 {child} LucySensors\n"
                    f" 95     1 0:01.00 python3 lucytop.py --collector run --scope service\n")
        outs = iter([ps("0:01.00", "0:02.00", "0:10.00", "0:00.00", "0:00.50"),
                     ps("0:02.00", "0:03.00", "0:13.00", "0:50.00", "0:01.50")])
        def run(cmd, **kw):
            if cmd[0] == "tmux":
                self.assertEqual(cmd[1:3], ["-L", "lucytest"])
                return type("R", (), {"stdout": "70\n", "returncode": 0})()
            return type("R", (), {"stdout": next(outs), "returncode": 0})()
        got = lucy_measure.socket_cpu("lucytest", "--overview --main-pane", 10, [90], run=run, sleep=lambda s: None)
        self.assertEqual(got, {"Dashboard+Rail": 20.0, "Collector": 40.0, "Collector+Dashboard+Rail": 60.0})

    def test_cpu_time_parsing(self):
        self.assertEqual(lucy_measure.cpu_seconds("1:02:03.50"), 3723.5)
        self.assertEqual(lucy_measure.cpu_seconds("0:01.25"), 1.25)


if __name__ == "__main__":
    unittest.main()
