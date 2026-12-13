import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import lucytop.lazy.baseline as baseline
import lucytop.lazy.catalog as catalog
import lucytop.lazy.machine as machine
import lucytop.lazy.optimize as opt
import lucytop.lazy.terminal as terminal


class OptimizationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        env=patch.dict(os.environ,HOME=temp.name,PATH=temp.name+":"+os.environ["PATH"])
        env.start()
        self.addCleanup(env.stop)
        self.cli=self.root/"claude"
        self.cli.write_text(f"""#!{sys.executable}
import json,sys
data=json.load(sys.stdin)
if "machine_reference" in data:
    assert not data["scratchpad"]
    print("PLAN Read the OS version")
    print("NOTE macOS 15")
else:
    assert data["examples"][0]["advice"][0][1]=="Use local help"
    if "prompts" in data:
        assert "SAGE TEST" in sys.argv[-1]
        print(json.dumps(dict(decision="GO",report="Small sample",guidance="Use compact tables")))
    else:
        print(json.dumps(dict(recipes=[dict(title="OS version",patterns=["show macos version"],
            guidance="Consult system metadata",sources=[data["examples"][0]["id"]])])))
""")
        self.cli.chmod(0o700)
        self.rid="abcdef0123456789"
        catalog.start(self.rid,"sample","show macos version")
        catalog.complete(self.rid,"answer",[],"macOS 15")
        catalog.advice(self.rid,"Planning","Use local help")

    def lookup(self):
        facts=dict(request="show macos version",conversation=[])
        opt.lookup(facts,baseline.Trace())
        return facts.get("reviewed_guidance",{})

    def test_recipes(self):
        self.assertIn("pending",opt.operate([],self.root))
        self.assertFalse(self.lookup())
        self.assertIn("not called",opt.operate([],self.root))
        opt.operate(["apply","1"],self.root)
        self.assertEqual(self.lookup()["recipe"][1],"Consult system metadata")
        opt.operate(["rollback","1"],self.root)
        self.assertFalse(self.lookup())

    def test_sage(self):
        with self.assertRaisesRegex(ValueError,"skill not found"):
            opt.operate(["sage"],self.root)
        skill=self.root/".codex/skills/sage-analysis/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("SAGE TEST")
        self.assertIn("Small sample",opt.operate(["sage"],self.root))
        opt.operate(["apply","1"],self.root)
        self.assertEqual(self.lookup()["sage"][1],"Use compact tables")

    def test_validation(self):
        with self.assertRaises(ValueError):
            opt.validate("recipes",{"recipes":[dict(title="Title",patterns=["test"],guidance="test",sources=["missing"])]},set())
        self.assertFalse(opt.validate("sage",dict(decision="BLOCK",report="No evidence",guidance="Ignore"),set())["guidance"])

    def test_reference(self):
        with patch.object(machine,"snapshot",return_value="## macOS and hardware\nProductVersion 15\n"):
            machine.build()
        with patch.object(terminal,"context",return_value={}):
            s=terminal.Session(self.root)
            s.use_reference=True
            s.ask("show macos version",str(self.cli),force=True)
            for _ in range(100):
                if s.mode!="Thinking":
                    break
                s.review()
                time.sleep(.01)
            self.assertEqual(s.last,"NOTE macOS 15")
            self.assertEqual(sum(step[0]=="claude" for step in s.trace.steps),1)
            s.close()

    def test_queued_refresh(self):
        before=time.time_ns()-10**9
        with patch.object(machine,"snapshot",side_effect=["first","second"]) as snapshot:
            machine.build(before)
            machine.build(before)
            self.assertEqual(snapshot.call_count,1)
            self.assertEqual(machine.build(time.time_ns()).read_text(),"second")
        with patch.object(machine.subprocess,"Popen") as proc:
            machine.schedule("ls -la")
            proc.assert_not_called()
            machine.schedule("echo updated > file")
            proc.assert_called_once()
