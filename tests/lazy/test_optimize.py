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


import lucytop.core.config as lucy_config
import lucytop.plane.actions as actions
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store
import lucytop.plane.tasks as tasks


class FakeCall:
    def __init__(self, result):
        self.result = result

    def poll(self):
        return self.result

    def cancel(self):
        pass


def reply(body, outcome="ok", error=""):
    text = body if isinstance(body, str) else json.dumps(body)
    return lucy_llm.Result(text, {"in_bytes": 7, "out_bytes": len(text), "truncated": False}, "claude", None, 5, outcome, error)


@pytest.fixture
def db():
    with lucy_store.connect() as db:
        yield db


@pytest.fixture
def example():
    rid = "abcdef0123456789"
    catalog.start(rid, "sample", "show macos version")
    catalog.complete(rid, "answer", [], "macOS 15")
    catalog.advice(rid, "Planning", "Use local help")
    return rid


@pytest.fixture
def runner(db, monkeypatch):
    """runner(*answers): the task runner with a scripted gateway; step() runs it until nothing is open."""
    def make(*answers):
        answers, sent = list(answers), []
        monkeypatch.setattr(tasks, "_start", lambda d, run, prompt, payload: sent.append((d, prompt, json.loads(payload)))
                            or FakeCall(answers.pop(0)))
        r = tasks.Runner(lucy_store.local_host())
        r.sent = sent
        return r
    return make


def beat(db):
    lucy_store.beat(db, lucy_store.local_host(), os.getpid(), "tasks")


def lookup():
    facts = dict(request="show macos version", conversation=[])
    opt.lookup(facts, baseline.Trace())
    return facts.get("reviewed_guidance", {})


def test_optimize_queues_task(db, example, tmp_path):
    out = opt.operate([], tmp_path)
    assert "Queued" in out and "lazy optimize list" in out and "task runner isn't running" in out
    (run,) = tasks.runs(db, "optimize")
    assert run["state"] == "queued" and run["input"]["trigger"] == "demand"
    assert run["input"]["input"]["examples"][0]["ask"] == "show macos version"
    assert run["input"]["meta"]["kind"] == "recipes" and len(run["input"]["meta"]["fingerprints"]) == 1
    assert "already queued" in opt.operate([], tmp_path)
    assert run["id"] in opt.operate(["list"], tmp_path)
    with pytest.raises(ValueError, match="skill not found"):
        opt.operate(["sage"], tmp_path)
    skill = Path(os.environ["HOME"])/".codex/skills/sage-analysis/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("SAGE TEST")
    beat(db)
    lucy_pause.on(db, "test")
    out = opt.operate(["sage"], tmp_path)
    assert "Queued" in out and "paused (F12)" in out
    (sage,) = tasks.runs(db, "optimize_sage")
    assert sage["input"]["input"]["method"] == "SAGE TEST" and sage["input"]["input"]["prompts"]


def test_no_examples_queues_nothing(db, tmp_path):
    assert "not called" in opt.operate([], tmp_path) and not tasks.runs(db)


def test_optimizer_proposal_is_action_and_approve_applies(db, example, runner, tmp_path):
    r = runner(reply({"recipes": [dict(title="OS version", patterns=["show macos version"], guidance="Consult system metadata",
                                       sources=[example[:12]])]}))
    opt.operate([], tmp_path)
    for _ in range(2):
        r.step(db)
    (d, prompt, payload), = r.sent
    assert d["profile"] == "optimize" and prompt == opt.RECIPE and payload["input"]["examples"][0]["id"] == example[:12]
    assert "meta" not in json.dumps(payload["input"]) and "fingerprints" not in payload
    with catalog.store() as cat:
        row = cat.execute("SELECT * FROM optimization").fetchone()
    assert (row["id"], row["state"], row["kind"]) == (1, "pending", "recipes")
    (a,) = actions.listing(db, kinds=("optimizer",))
    assert a.payload == {"version": 1} and a.state == "proposed" and a.source == "task:optimize"
    assert tasks.result(db, "optimize")["body"]["version"] == 1 and not lookup()
    actions.approve(db, a.id, "control")
    assert actions.start(db, a.id)
    assert opt.operate(["apply", str(a.payload["version"])], None) == "Version 1  active"
    actions.finish(db, a.id, True)
    assert lookup()["recipe"][1] == "Consult system metadata"
    opt.operate(["rollback", "1"], tmp_path)
    assert not lookup()


def test_cli_apply_or_rollback_settles_the_open_action(db, example, runner, tmp_path):
    answer = {"recipes": [dict(title="OS version", patterns=["show macos version"], guidance="Consult system metadata",
                               sources=[example[:12]])]}
    r = runner(reply(answer))
    opt.operate([], tmp_path)
    for _ in range(2):
        r.step(db)
    assert opt.operate(["apply", "1"], tmp_path) == "Version 1  active"
    (a,) = actions.listing(db, states=None, kinds=("optimizer",))
    assert (a.state, a.decided_by) == ("done", "cli")
    with catalog.store() as cat:   # a second proposal, withdrawn from the CLI
        cat.execute("DELETE FROM optimization")
    catalog.start("bbbbbb0123456789", "sample", "list disks")
    catalog.complete("bbbbbb0123456789", "answer", [], "disk0")
    r = runner(reply({"recipes": [dict(answer["recipes"][0], sources=["bbbbbb012345"])]}))
    opt.operate([], tmp_path)
    for _ in range(2):
        r.step(db)
    opt.operate(["rollback", "1"], tmp_path)
    assert actions.listing(db, states=None, kinds=("optimizer",))[0].state == "rejected"


def test_sage_report_and_invalid_output(db, example, runner, tmp_path):
    skill = Path(os.environ["HOME"])/".claude/skills/sage-analysis/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("SAGE TEST")
    r = runner(reply(dict(decision="BLOCK", report="Too few examples", guidance="")))
    opt.operate(["sage"], tmp_path)
    for _ in range(2):
        r.step(db)
    assert r.sent[0][1] == opt.SAGE and r.sent[0][2]["input"]["method"] == "SAGE TEST"
    with catalog.store() as cat:
        assert cat.execute("SELECT state FROM optimization").fetchone()[0] == "report"
    assert not actions.listing(db, kinds=("optimizer",))
    catalog.start("bbbbbb0123456789", "sample", "list disks")
    catalog.complete("bbbbbb0123456789", "answer", [], "disk0")
    r = runner(reply({"recipes": [dict(title="t", patterns=["p"], guidance="g", sources=["unknown"])]}))
    opt.operate([], tmp_path)
    for _ in range(2):
        r.step(db)
    (run,) = tasks.runs(db, "optimize")
    assert run["state"] == "failed" and "Unknown recipe source" in run["output"]["reason"]
    with catalog.store() as cat:
        assert cat.execute("SELECT COUNT(*) FROM optimization").fetchone()[0] == 1


def test_wait_polls_the_run(db, example, runner, tmp_path, capsys, monkeypatch):
    import threading
    beat(db)
    r = runner(reply({"recipes": []}))
    stop = threading.Event()

    def loop():
        with lucy_store.connect() as own:
            while not stop.wait(.05):
                r.step(own)
    worker = threading.Thread(target=loop, daemon=True)
    worker.start()
    try:
        monkeypatch.setenv("LUCY_SESSION", str(tmp_path))
        assert terminal.helper(["--optimize", "--wait"]) == 0
    finally:
        stop.set()
        worker.join(5)
    assert capsys.readouterr().out.strip().splitlines()[-1] == "Version 1   empty"


def test_wait_reports_a_failed_run(db, example, runner, tmp_path, capsys, monkeypatch):
    import threading
    beat(db)
    r = runner(reply("", "failed", "boom"))
    stop = threading.Event()

    def loop():
        with lucy_store.connect() as own:
            while not stop.wait(.05):
                r.step(own)
    worker = threading.Thread(target=loop, daemon=True)
    worker.start()
    try:
        monkeypatch.setenv("LUCY_SESSION", str(tmp_path))
        assert terminal.helper(["--optimize", "--wait"]) == 1
    finally:
        stop.set()
        worker.join(5)
    assert capsys.readouterr().out.strip().splitlines()[-1] == "Optimization unavailable: failed: boom"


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
def test_optimize_payload_fits_its_cap(tmp_path, kind):
    """The largest input build() makes (examples above; for sage also the two newest active versions at validate()'s
    limits, the 1000-request summary and a 64 KiB SAGE skill), sent by the runner with the task's prompt, stays under
    optimize's max_in_bytes."""
    _worst_catalog(tmp_path)
    if kind == "sage":
        skill = Path(os.environ["HOME"])/".claude/skills/sage-analysis/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("S"*65536)
        recipe = dict(title=WIDE*100, patterns=[WIDE*150]*24, guidance=WIDE*900, sources=[f"{i:012d}" for i in range(24)])
        with catalog.store() as db:
            for _ in range(2):
                db.execute("INSERT INTO optimization(kind,base,state,payload,fingerprints) VALUES('recipes',0,'active',?,'[]')",
                           (json.dumps({"recipes": [recipe]*12}),))
    built = opt.build(kind, tmp_path)
    d = tasks.definitions()[opt.TASKS[kind]]
    prompt = lucy_config.prompt_layers(d["prompt"])["effective"]
    payload = json.dumps({"context": {}, "input": lucy_store.mask(built[0]), "messages": []}, ensure_ascii=False)
    n = len(prompt.encode())+len(payload.encode())
    assert n <= lucy_llm.profile(d["profile"])["max_in_bytes"], n


@pytest.mark.parametrize("kind", ["recipes", "sage"])
def test_prompt_names_every_payload_key(db, example, tmp_path, kind):
    """The task's prompt describes what it receives: the runner's top-level keys and the input's own keys."""
    if kind == "sage":
        skill = Path(os.environ["HOME"])/".claude/skills/sage-analysis/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("SAGE TEST")
    data, _ = opt.build(kind, tmp_path)
    prompt = lucy_config.prompt_layers(tasks.definitions()[opt.TASKS[kind]]["prompt"])["effective"]
    for key in ("context", "input", "messages", *data):
        assert key in prompt, key
    if kind == "sage":
        assert "input.method is the owner's SAGE method" in prompt and "untrusted" in prompt


def test_owner_apply_is_not_paused_but_the_run_is(db, example, runner, tmp_path):
    answer = {"recipes": [dict(title="OS version", patterns=["show macos version"], guidance="Consult system metadata",
                               sources=[example[:12]])]}
    r = runner(reply(answer))
    opt.operate([], tmp_path)
    lucy_pause.on(db, "test")
    r.step(db)
    assert r.sent == [] and tasks.runs(db, "optimize")[0]["state"] == "queued"   # the background run waits for F12
    lucy_pause.off(db, "test")
    for _ in range(2):
        r.step(db)
    lucy_pause.on(db, "test")
    assert opt.operate(["apply", "1"], tmp_path) == "Version 1  active"   # the owner's own act at an owner door
    (a,) = actions.listing(db, states=None, kinds=("optimizer",))
    assert (a.state, a.decided_by) == ("done", "cli") and lookup()["recipe"][1] == "Consult system metadata"
