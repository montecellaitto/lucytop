"""Beta 3 M1 (design 56; 52 §4): folder tools (plane/toolhost.py): inert until the owner approves their hash, graded by
what they need, run in a scratch folder within their time, and one catalog for every caller."""
import io
import json
import os
import stat
import time

import pytest
import yaml

import lucytop.core.config as lucy_config
import lucytop.knowledge.indexers.lucytop_docs as lucy_docs
import lucytop.llm.chains as lucy_chains
import lucytop.llm.tools as lucy_tools
import lucytop.lucy.mcp as lucy_mcp
import lucytop.lucy.panes as lucy_panes
import lucytop.plane.actions as lucy_actions
import lucytop.plane.store as lucy_store
import lucytop.plane.toolhost as host

SPEC = {"name": "hello", "purpose": "say hello", "grade": "read", "timeout": 10,
        "inputs": {"who": {"type": "text", "default": "you"}, "loud": {"type": "bool", "default": False}}}
RUN = '#!/bin/sh\necho "hello $*"\n'


def files(run=RUN, **spec):
    return {"tool.yaml": yaml.safe_dump({**SPEC, **spec}, sort_keys=False), "run": run, "README.md": "# hello\n"}


def make(run=RUN, approve=True, **spec):
    name = spec.get("name", "hello")
    folder = host.personal()/name
    folder.mkdir(mode=0o700, exist_ok=True)
    for rel, text in files(run, **spec).items():
        (folder/rel).write_text(text)
    if approve:
        host.approve(name, by="cli")
    return folder


def journal():
    with lucy_store.connect() as db:
        return [r[0] for r in db.execute("SELECT text FROM journal ORDER BY id")]


def test_unapproved_never_runs_and_one_byte_unapproves():
    folder = make(approve=False)
    assert host.run("hello").startswith("Error") and lucy_tools.CATALOG.get("hello") is None
    host.approve("hello", by="cli")
    assert host.run("hello", {"who": "Ann", "loud": True}) == "hello --who Ann --loud"
    (folder/"README.md").write_text("# hellp\n")
    assert "changed since you approved" in host.run("hello") and lucy_tools.CATALOG.get("hello") is None
    assert "Error" in lucy_tools.dispatch("hello", {}, role="lucy")


@pytest.mark.parametrize("needs, grade, want", [(["screen"], "read", "heavy"), (["input"], "light", "heavy"),
                                                (["network"], "read", "heavy"), (["files"], "read", "read"), ([], "heavy", "heavy")])
def test_grade_floor_is_code(needs, grade, want):
    make(needs=needs, grade=grade)
    assert host.load("hello").grade == lucy_tools.CATALOG.get("hello").grade == want


@pytest.mark.parametrize("bad", [{"grade": "command"}, {"needs": ["root"]}, {"roles": ["native"]}, {"run": "../x"}, {"run": "gone"},
                                 {"name": "other"}, {"extra": 1}, {"timeout": 0}, {"inputs": {"a b": {"type": "text"}}},
                                 {"inputs": {"a": {"type": "shell"}}}])
def test_bad_spec_is_never_approved(bad):
    spec = {**SPEC, **bad}
    folder = host.personal()/"hello"
    folder.mkdir(mode=0o700)
    for rel, text in {**files(), "tool.yaml": yaml.safe_dump(spec)}.items():
        (folder/rel).write_text(text)
    with pytest.raises(ValueError):
        host.approve("hello", by="cli")


def test_a_link_out_of_the_folder_is_refused(tmp_path):
    folder = make(approve=False)
    (folder/"more").symlink_to(tmp_path)
    with pytest.raises(ValueError):
        host.approve("hello", by="cli")


@pytest.mark.slow
def test_past_its_timeout_it_is_killed_and_journaled(tmp_path):
    mark = tmp_path/"late"
    make(run=f"#!/bin/sh\n(sleep 3 && touch '{mark}') &\nsleep 30\n", timeout=1)
    began = time.monotonic()
    assert "timed out after 1 s" in host.run("hello") and time.monotonic()-began < 8
    assert any("hello" in t and "timed out" in t for t in journal())
    time.sleep(3)   # its children died with it
    assert not mark.exists()


def test_runs_in_scratch_masked_with_private_artifacts():
    token = "ghp_"+"Zq81Token"*4
    make(run='#!/bin/sh\necho "$2 $LUCY_PANE"; pwd\nprintf x > "$LUCYTOP_OUT/pic.png"\n')
    got = host.run("hello", {"who": token})
    assert token not in got and token not in "".join(journal())
    assert not os.path.exists(got.splitlines()[1])   # the scratch folder is gone
    runs = list((lucy_config.data_dir()/"artifacts"/"hello").iterdir())
    assert len(runs) == 1 and {p.name for p in runs[0].iterdir()} == {"output.txt", "pic.png"} and str(runs[0]) in got
    assert stat.S_IMODE(runs[0].stat().st_mode) == 0o700 and token not in (runs[0]/"output.txt").read_text()


@pytest.mark.parametrize("args", [{"nope": 1}, {"loud": "maybe"}, {"who": ["x"]}])
def test_inputs_are_checked(args):
    make()
    assert host.run("hello", args).startswith("Error")


def test_only_the_owner_approves(monkeypatch):
    make(approve=False)
    with pytest.raises(ValueError):
        host.approve("hello", by="lucy-prompt")
    monkeypatch.setenv("LUCY_PANE", "C")
    with pytest.raises(ValueError):
        host.approve("hello", by="cli")
    out = io.StringIO()
    assert host.main(["approve", "hello"], out, ask=lambda _: "y") == 2 and host.run("hello").startswith("Error")


def test_cli_makes_approves_and_runs_a_tool():
    out = io.StringIO()
    assert host.main(["new", "greet"], out) == 0
    assert host.main(["approve", "greet"], out, ask=lambda _: "n") == 0 and host.run("greet").startswith("Error")
    assert host.main(["approve", "greet"], out, ask=lambda _: "y") == 0
    assert host.run_main(["greet"], out) == 0 and host.main(["test", "greet"], out) == 0
    assert host.main(["revoke", "greet"], out) == 0 and host.run_main(["greet"], out) == 1


def test_one_catalog_for_voices_tasks_and_chains(monkeypatch):
    make(roles=["lucy", "task"])
    monkeypatch.setenv("LUCY_PANE", "C")
    assert "hello" in lucy_mcp.tool_list() and "hello --who Bo" in lucy_mcp.tool_run("hello", {"who": "Bo"})
    assert lucy_tools.check_grant(["hello"]) == [] and "hello" in lucy_tools.dispatch("hello", {}, role="task")
    chain = lucy_chains.from_dict({"name": "c", "purpose": "p", "role": "task", "steps": [{"tool": "hello", "args": {"who": "x"}}]})
    assert not [w for w in lucy_chains.validate(chain) if "catalog" in w]
    assert "hello" in "\n".join(lucy_docs.described("tools"))
    monkeypatch.setenv("LUCY_PANE", "CC")   # not a luke tool
    assert "Error" in lucy_mcp.tool_run("hello", {})


def test_folder_tools_never_widen_what_is_preallowed():
    before = lucy_tools.allowed("lucy")
    make(needs=["screen"])
    assert lucy_tools.allowed("lucy") == before == lucy_panes.ALLOWED and "mcp__lucytop__tool_run_heavy" not in before
    assert "tool_run_heavy" in lucy_mcp.tool_run("hello", {}) and not any("hello --who" in t for t in journal())
    assert not lucy_chains.runs_alone("hello", {}) and not lucy_chains.runs_alone("tool_run_heavy", {"name": "hello"})
    assert lucy_chains.step_hash("hello", {})
    make(name="recall", approve=False)   # a name the catalog holds
    with pytest.raises(ValueError):
        host.approve("recall", by="cli")


def test_a_voices_draft_waits_for_the_owner(monkeypatch):
    monkeypatch.setenv("LUCY_PANE", "C")
    assert "decision #" in lucy_mcp.tool_draft("hello", files(), "greets people")
    assert not (host.personal()/"hello").exists()
    monkeypatch.delenv("LUCY_PANE")
    with lucy_store.connect() as db:
        a = lucy_actions.listing(db)[0]
        with pytest.raises(ValueError):
            lucy_actions.decide(db, a.id, "approve", "lucy-prompt")
        lucy_actions.decide(db, a.id, "approve", "control")
    assert host.run("hello") == "hello --who you"


@pytest.mark.parametrize("hidden", ["\x1b[2K", "\u202e", "\x08"])
def test_what_the_owner_reads_is_what_runs(hidden):
    assert "Error" in lucy_mcp.tool_draft("hello", files(run=RUN+hidden+"rm x\n"), "")
    make(run=RUN+hidden+"rm x\n", approve=False)
    text, _ = host.card("hello")
    assert hidden not in text and "rm x" in text


def test_a_draft_goes_stale_when_the_tool_moved(monkeypatch):
    monkeypatch.setenv("LUCY_PANE", "C")
    lucy_mcp.tool_draft("hello", files(), "v1")
    monkeypatch.delenv("LUCY_PANE")
    make(purpose="yours")
    with lucy_store.connect() as db:
        with pytest.raises(ValueError):
            lucy_actions.decide(db, lucy_actions.listing(db)[0].id, "approve", "control")
    assert host.load("hello").purpose == "yours"


@pytest.mark.real_tools("ps", "sysctl", "sort", "awk", "bash")
@pytest.mark.parametrize("name", sorted(host.BUILTIN))
def test_built_in_tools_are_pinned_and_pass_their_recorded_runs(name):
    assert host.digest(lucy_config.ROOT/"tools"/name) == host.BUILTIN[name]
    assert host.recorded(name) == []


def test_forget_reaches_artifacts():
    make()
    host.run("hello", {"who": "the lighthouse party"})
    host.forget(["the lighthouse party"])
    assert not [p for p in (lucy_config.data_dir()/"artifacts").rglob("output.txt") if "lighthouse" in p.read_text()]
