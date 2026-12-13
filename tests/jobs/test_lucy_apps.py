import unittest
import lucytop.jobs.apps as apps
from lucytop.jobs.metrics import python_task

class AppFamilies(unittest.TestCase):
    def test_lineage(self):
        def read(*args):
            if args[0]=="ps":
                return """10 1 2.0 1024 ?? S /Applications/Editor.app/Contents/MacOS/Editor
11 10 1.0 1024 ?? S /bin/zsh
12 11 0.5 2048 ttys1 S /bin/python3
13 1 0.0 512 ?? S /bin/python3
14 1 0.0 512 ttys2 R /bin/zsh
15 14 1.0 512 ttys2 R /bin/python3"""
            if args[0]=="tmux":
                return "14 demo:1.2"
            return "p12\nn/work/project"
        sample=apps.collect([dict(name="Editor",state="Front",pid="10",path="/Applications/Editor.app"),
                             dict(name="Python",state="Open",pid="12")],[],read,
                            lambda pid:["python","bridge.py"],python_task)
        self.assertEqual(sample.procs["12"]["owner"][1],"Editor")
        self.assertEqual(sample.procs["13"]["owner"][1],"Unclassified Python")
        self.assertEqual(sample.procs["15"]["owner"][1],"tmux demo:1.2")
        lines,targets=apps.display(sample,40)
        self.assertEqual(lines[0],("Front","Editor"))
        self.assertEqual(targets[0],("app","Editor"))
        self.assertIn(("workload",("Python bridge.py",("12","13","15"))),targets.values())
        sample.procs["12"]["task"]="lucytop.py"
        sample.procs["15"]["task"]="http.server"
        lines,targets=apps.display(sample,40)
        self.assertIn(("Open","Python LucyTop"),lines)
        self.assertIn(("Runnable","Python http.server"),lines)
        self.assertIn(("Sleeping","Python bridge.py"),lines)
        self.assertEqual(targets[lines.index(("Runnable","Python http.server"))],("pid","15"))

    def test_workloads(self):
        from lucytop.ui.explorer import Index,workload_view
        sample=apps.Inventory()
        sample.apps=[dict(name="ChatGPT",pid="1",state="Front")]
        sample.procs={str(i):dict(task="terminal_bridge.py" if i<5 else "lucytop.py",
                      owner=("app","ChatGPT"),state="Open") for i in range(2,8)}
        lines,targets=apps.display(sample,40)
        self.assertEqual(lines,[("Front","ChatGPT"),("Open","Python LucyTop")])
        idx=Index()
        for row,expected in [(0,{"1","2","3","4"}),(1,{"5","6","7"})]:
            node=workload_view(idx,targets[row][1],sample)
            self.assertEqual({p for kind,p in idx.links[node] if kind=="pid"},expected)
