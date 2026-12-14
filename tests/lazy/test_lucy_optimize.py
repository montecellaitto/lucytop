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
        self.addCleanup(lambda: __import__("lucytop.plane.journal",fromlist=["flush"]).flush(3))   # runs before the folder goes: queued journal entries land first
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
            s.ask("show macos version",force=True)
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


# The optimizer calls its model only through the gateway (lucy_llm.call, profile optimize).
import pytest

import lucytop.llm.gateway as lucy_llm

WIDE = "\U0001F600"   # a 4-byte character: json.dumps(ensure_ascii=False) keeps it as 4 bytes


def _failed(*a, **k):
    return lucy_llm.Result("", {"in_bytes": 1, "out_bytes": 0, "truncated": False}, "claude", None, 5, "failed", "boom")


def test_optimize_via_gateway_error(tmp_path, monkeypatch, no_cli, capsys):
    seen = []
    monkeypatch.setattr(opt.lucy_llm, "call", lambda *a, **k: seen.append((a, k)) or _failed())
    rid = "abcdef0123456789"
    catalog.start(rid, "sample", "show macos version")
    catalog.complete(rid, "answer", [], "macOS 15")
    with pytest.raises(ValueError, match="^Optimization unavailable: boom$"):
        opt.generate("recipes", tmp_path)
    (name, prompt, payload), k = seen[0]
    assert (name, prompt, json.loads(payload)["examples"][0]["ask"]) == ("optimize", opt.RECIPE, "show macos version")
    assert k == {"cwd": tmp_path, "source": "lazy"}
    monkeypatch.setenv("LUCY_SESSION", str(tmp_path))
    assert terminal.helper(["--optimize"]) == 1
    assert capsys.readouterr().out.strip().splitlines()[-1] == "Optimization unavailable: boom"


def _worst_catalog(folder):
    """The largest evidence() can send: 24 distinct examples with every field at its sample() cap in 4-byte characters,
    10 steps, 4 advice notes and 3 comments each, the 2000 newest stages on those requests, and 1000 requests."""
    with catalog.store() as db:
        opt.setup(db)
        for i in range(24):
            rid = f"{i:016d}"
            db.execute("INSERT INTO examples(id,session,ask,cwd,status,steps,reply,executed,output,exit_code) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (rid, folder.name, catalog.sample(str(i)+WIDE*5000), "/", "answer",
                        json.dumps([["Finding", catalog.sample(WIDE*5000, 400)]]*10), catalog.sample(WIDE*5000),
                        catalog.sample(WIDE*5000), catalog.sample(WIDE*5000), 0))
            db.executemany("INSERT INTO advice(id,stage,note) VALUES(?,?,?)",
                           [(rid, catalog.sample(WIDE*5000), catalog.sample(WIDE*5000, 1000))]*4)
    with baseline.connect() as m:
        for i in range(1000):
            rid = f"{i:016d}"
            m.execute("INSERT INTO requests(id,session,started,revision,outcome,total_ms,calls,input_bytes,output_bytes,retries,review_ms,execution_ms,exit_code) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (rid, folder.name, "2026-01-01T00:00:00", f"{i:012x}", "cancelled", 1e12, 10**9, 10**12, 10**12, 10**6, 1e12, 1e12, 255))
        for i in range(24):
            rid = f"{i:016d}"
            m.executemany("INSERT INTO stages(request_id,seq,stage,offset_ms,duration_ms,status,input_bytes,output_bytes) VALUES(?,?,?,?,?,?,?,?)",
                          [(rid, seq, "advice wait", 1e9, 1e12, "timeout", 1, 1) for seq in range(84)])
            m.executemany("INSERT INTO comments(request_id,comment) VALUES(?,?)", [(rid, WIDE*1000)]*3)


@pytest.mark.parametrize("kind", ["recipes", "sage"])
def test_optimize_payload_fits_its_cap(tmp_path, monkeypatch, no_cli, kind):
    """The largest payload generate() can build (examples above; for sage also the two newest active versions at
    validate()'s limits, the 1000-request summary and a 64 KiB SAGE skill) stays under optimize's max_in_bytes."""
    _worst_catalog(tmp_path)
    if kind == "sage":
        skill = tmp_path/"home/.claude/skills/sage-analysis/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("S"*65536)
        recipe = dict(title=WIDE*100, patterns=[WIDE*150]*24, guidance=WIDE*900, sources=[f"{i:012d}" for i in range(24)])
        with catalog.store() as db:
            for _ in range(2):
                db.execute("INSERT INTO optimization(kind,base,state,payload,fingerprints) VALUES('recipes',0,'active',?,'[]')",
                           (json.dumps({"recipes": [recipe]*12}),))
    seen = []
    monkeypatch.setattr(opt.lucy_llm, "call", lambda name, prompt, payload, **k: seen.append((prompt, payload)) or _failed())
    with pytest.raises(ValueError):
        opt.generate(kind, tmp_path)
    prompt, payload = seen[0]
    n = len(prompt.encode())+len(payload.encode())
    assert n <= lucy_llm.profile("optimize")["max_in_bytes"], n
