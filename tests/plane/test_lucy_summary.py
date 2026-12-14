import json
import os
import time
from unittest.mock import patch

import pytest
import yaml

import lucytop.plane.collector as lucy_collector
import lucytop.core.config as lucy_config
import lucytop.plane.store as store
import lucytop.plane.summary as lucy_summary

SECRET = "token=ghp_abcdefghijklmnopqrstuvwxyz0123456789"


@pytest.fixture
def settings(monkeypatch):
    """settings(core_tokens=300) overrides summary.* keys for one test."""
    values = {}
    real = lucy_config.get
    monkeypatch.setattr(lucy_config, "get", lambda k, *a: values[k[8:]] if k.startswith("summary.") and k[8:] in values else real(k, *a))
    return lambda **kw: values.update(kw)


@pytest.fixture
def empty_db():
    db = store.open_db()
    yield db
    db.close()


@pytest.fixture
def seeded_db(empty_db, monkeypatch):
    """Every spec job populated with many long rows; a secret inside a services row."""
    monkeypatch.setattr(store, "local_host", lambda: "h")
    for s in lucy_summary.load_spec()["sections"]:
        for job in s.get("jobs") or []:
            rows = [(f"{job} item {i}", "x"*70+f" value {i}") for i in range(40)]
            if job == "system_jobs":
                rows.insert(0, ("runner", f"/usr/bin/agent --config a {SECRET}"))
            store.write(empty_db, "h", job, [], 600 if job == "hardware" else 30, kind="state")  # baseline, so the rows below are changes
            store.write(empty_db, "h", job, rows, 600 if job == "hardware" else 30, kind="state")
    return empty_db


def test_core_within_budget(seeded_db, settings):
    settings(core_tokens=300)
    secs = lucy_summary.render(seeded_db, "h", lucy_summary.load_spec(), time.time())
    assert sum(s.chars for s in secs.values() if s.tier == "core") // 4 <= 300
    assert all(s.text.startswith(f"## {s.name} (as of ") for s in secs.values())
    assert secs["changes"].tier == "core" and secs["apps"].tier == "section"


def test_core_trims_lowest_priority_first(seeded_db, settings):
    spec, now = lucy_summary.load_spec(), time.time()
    full = lucy_summary.render(seeded_db, "h", spec, now)
    settings(core_tokens=600)
    secs = lucy_summary.render(seeded_db, "h", spec, now)
    assert sum(s.chars for s in secs.values() if s.tier == "core") // 4 <= 600
    assert secs["identity"].text == full["identity"].text and secs["changes"].chars < full["changes"].chars
    assert secs["apps"].text == full["apps"].text


def test_section_shows_age_and_stale(seeded_db):
    spec, now = lucy_summary.load_spec(), time.time()
    fresh = lucy_summary.render(seeded_db, "h", spec, now+60)["identity"]
    assert fresh.text.startswith("## identity (as of 1m ago)\n") and "stale" not in fresh.text.split("\n")[0]
    old = lucy_summary.render(seeded_db, "h", spec, now+3*600)["identity"]
    assert old.text.startswith("## identity (as of 30m ago, stale)\n")
    assert "hardware item 0: " in old.text and abs(old.as_of-now) < 5


def test_missing_job_says_no_data(empty_db):
    secs = lucy_summary.render(empty_db, "h", lucy_summary.load_spec(), time.time())
    assert secs["docker"].text == "## docker (as of —)\nno data"
    assert secs["docker"].as_of is None and secs["docker"].chars == len(secs["docker"].text)
    assert secs["connections"].text == "## connections (as of —)\nno data"


def test_validate_rejects_unknown_job_and_dupes():
    spec = lucy_summary.load_spec()
    assert lucy_summary.validate_spec(spec) == []
    spec["sections"][1]["jobs"] = ["storage", "nosuchjob"]
    spec["sections"].append(dict(spec["sections"][2]))
    errors = lucy_summary.validate_spec(spec)
    assert any("nosuchjob" in e and "storage" in e for e in errors)
    assert any("duplicate" in e and "network" in e for e in errors)


def test_validate_rejects_oversized_sections():
    """A personal or drafted spec cannot make a section (or the machine card) arbitrarily large."""
    spec = lucy_summary.load_spec()
    big = next(s for s in spec["sections"] if s["tier"] == "section")
    big["max_chars"] = lucy_config.get("summary.section_max_chars")+1
    big["max_rows"] = lucy_config.get("summary.section_max_rows")+1
    errors = lucy_summary.validate_spec(spec, render={})
    assert any(big["name"] in e and "max_chars" in e and "at most" in e for e in errors)
    assert any(big["name"] in e and "max_rows" in e and "at most" in e for e in errors)


def test_validate_rejects_core_over_budget_and_bad_fields(settings):
    settings(core_tokens=100)
    spec = lucy_summary.load_spec()
    assert any("core" in e and "100" in e for e in lucy_summary.validate_spec(spec))
    settings(core_tokens=1500)
    spec["sections"][0]["tier"] = "always"
    spec["sections"][1]["from"] = "nowhere"
    errors = lucy_summary.validate_spec(spec)
    assert any("identity" in e and "tier" in e for e in errors) and any("storage" in e for e in errors)


def test_validate_rejects_a_render_still_holding_a_secret():
    spec = lucy_summary.load_spec()
    leaked = {"services": lucy_summary.Section("services", "section", f"## services (as of —)\nrunner: {SECRET}", None, 60)}
    assert any("services" in e and "secret" in e for e in lucy_summary.validate_spec(spec, render=leaked))


def test_render_masks_secrets(seeded_db):
    text = lucy_summary.render(seeded_db, "h", lucy_summary.load_spec(), time.time())["services"].text
    assert "ghp_" not in text and "runner: " in text


def test_changes_section_lists_recent_changes(seeded_db):
    store.write(seeded_db, "h", "network", [("network item 0", "moved")]+[(f"network item {i}", "x"*70+f" value {i}") for i in range(1, 40)],
                30, kind="state")
    text = lucy_summary.render(seeded_db, "h", lucy_summary.load_spec(), time.time())["changes"].text
    assert text.split("\n")[1].startswith("network network item 0: changed xxx") and "-> moved (0s ago)" in text
    assert text.endswith("…") or "more" in text


def test_build_saves_documents_and_core(seeded_db):
    secs = lucy_summary.build("h", db=seeded_db)
    ids = {r[0] for r in seeded_db.execute("SELECT id FROM documents WHERE kind='summary'")}
    assert {"summary:h:core", "summary:h:identity", "summary:h:activity"} <= ids
    core = lucy_summary.core("h")
    names = [s["name"] for s in lucy_summary.load_spec()["sections"] if s["tier"] == "core"]
    assert core.text == "\n\n".join(secs[n].text for n in names) and core.chars == len(core.text)
    assert lucy_summary.section("identity", "h").text == secs["identity"].text
    assert lucy_summary.section("nope", "h") is None
    listed = lucy_summary.index("h")
    assert [s.name for s in listed][:2] == ["identity", "storage"] and all(s.text == "" for s in listed)
    assert "core" not in [s.name for s in listed] and listed[0].chars == secs["identity"].chars
    meta = json.loads(seeded_db.execute("SELECT meta FROM documents WHERE id='summary:h:identity'").fetchone()[0])
    assert meta["tier"] == "core" and meta["chars"] == secs["identity"].chars
    assert seeded_db.execute("SELECT COUNT(*) FROM events WHERE topic='summary.built'").fetchone()[0] == 1


def _spec_rows():
    with store.connect() as db:
        return [(r["body"], r["active"]) for r in db.execute("SELECT body, active FROM versions WHERE kind='spec:summary' ORDER BY rowid")]


def _variant(text, rows):
    out = text.replace("max_rows: 8,  max_chars: 500}", f"max_rows: {rows},  max_chars: 500}}", 1)
    assert out != text
    return out


def test_save_spec_versions_and_rollback():
    a = lucy_summary.SPEC.read_text()
    b, c = _variant(a, 7), _variant(a, 6)
    path = lucy_summary.spec_path()
    lucy_summary.save_spec(a)
    lucy_summary.save_spec(b)
    assert path.read_text() == b and path.stat().st_mode & 0o777 == 0o600
    assert lucy_summary.load_spec()["sections"][0]["max_rows"] == 7
    assert isinstance(lucy_summary.rollback(), str)
    assert path.read_text() == a                     # save A, save B, rollback -> A
    lucy_summary.save_spec(c)
    lucy_summary.rollback()
    assert path.read_text() == a                     # save C, rollback -> A (what was active just before C)
    assert _spec_rows()[-1] == (a, 1) and sum(active for _, active in _spec_rows()) == 1
    with pytest.raises(ValueError):
        lucy_summary.save_spec("version: 1\nsections: [{name: x, tier: core, priority: 1, jobs: [nosuchjob], max_rows: 1, max_chars: 100}]\n")
    assert path.read_text() == a


def test_rollback_from_first_save_restores_the_default():
    a = _variant(lucy_summary.SPEC.read_text(), 7)
    path = lucy_summary.spec_path()
    with pytest.raises(ValueError):
        lucy_summary.rollback()                      # nothing saved: nothing to roll back
    lucy_summary.save_spec(a)
    lucy_summary.rollback()
    assert not path.exists() and lucy_summary.load_spec()["sections"][0]["max_rows"] == 8
    assert _spec_rows() == [(a, 0), ("", 1)]         # the default is recorded as a version too
    lucy_summary.rollback()
    assert path.read_text() == a and _spec_rows()[-1] == (a, 1)


def test_save_spec_records_nothing_when_the_file_cannot_be_written(monkeypatch):
    def fail(path, text):
        raise OSError("disk full")
    monkeypatch.setattr(lucy_config, "write_private", fail)
    with pytest.raises(OSError):
        lucy_summary.save_spec(lucy_summary.SPEC.read_text())
    assert _spec_rows() == [] and not lucy_summary.spec_path().exists()


def test_stored_core_fits_budget_with_separators(seeded_db, settings):
    settings(core_tokens=150)
    lucy_summary.build("h", db=seeded_db)
    assert lucy_summary.core("h").chars <= 150*4


def test_tight_core_keeps_cut_rows(seeded_db, settings):
    settings(core_tokens=60)
    secs = lucy_summary.render(seeded_db, "h", lucy_summary.load_spec(), time.time())
    assert "hardware item 0: xxx" in secs["identity"].text and "more" in secs["identity"].text


def test_collector_rebuilds_on_change_not_timer(settings):
    settings(min_rebuild_seconds=10)
    clock, value, builds = [0.0], ["a"], []
    c = lucy_collector.Collector("h", {"storage": (lambda: [("disk", value[0])], 2)}, clock=lambda: clock[0])
    c.settle = 2.0
    with store.connect() as db:
        store.want(db, "t", "h", ["storage"], 10**6)

    def step(t):
        clock[0] = t
        c.step()
        if c.building is not None:
            c.building.result(timeout=5)

    try:
        with patch.object(lucy_summary, "build", lambda host=None, db=None: builds.append(clock[0])):
            step(0)                      # first reading: a silent baseline -> no build
            for t in (3, 6, 9, 12, 30):  # same rows every run: nothing changed -> no build
                step(t)
            assert builds == []
            value[0] = "b"
            step(33)                     # a change -> one build
            assert builds == [33]
            value[0] = "c"
            step(36)                     # inside min_rebuild_seconds: coalesced, not built yet
            value[0] = "d"
            step(39)
            assert builds == [33]
            step(44)                     # the window passed: one build for both changes
            step(47)
            assert builds == [33, 44]
    finally:
        c.pool.shutdown(wait=True)
        c.close()


def test_order_only_change_does_not_rebuild(settings):
    settings(min_rebuild_seconds=1)
    clock, flip, builds = [0.0], [False], []
    rows = [("disk a", "1"), ("disk b", "2")]
    c = lucy_collector.Collector("h", {"storage": (lambda: rows[::-1] if flip[0] else rows, 2)}, clock=lambda: clock[0])
    c.settle = 2.0
    with store.connect() as db:
        store.want(db, "t", "h", ["storage"], 10**6)
    try:
        with patch.object(lucy_summary, "build", lambda host=None, db=None: builds.append(clock[0])):
            for t in range(0, 30, 3):
                clock[0], flip[0] = float(t), not flip[0]
                c.step()
                if c.building is not None:
                    c.building.result(timeout=5)
        assert builds == []  # the first reading is a baseline; the order flips every run, changing nothing
    finally:
        c.pool.shutdown(wait=True)
        c.close()


def test_collector_logs_build_failure_masked(settings, capsys):
    settings(min_rebuild_seconds=0)
    clock, value = [0.0], ["1"]
    c = lucy_collector.Collector("h", {"storage": (lambda: [("disk", value[0])], 2)}, clock=lambda: clock[0])
    c.settle = 2.0

    def boom(host=None, db=None):
        raise RuntimeError(f"bad {SECRET}")
    try:
        with patch.object(lucy_summary, "build", boom):
            with store.connect() as db:
                store.want(db, "t", "h", ["storage"], 10**6)
            c.step()                     # baseline: no build
            value[0], clock[0] = "2", 3.0
            c.step()                     # a change: the build fails
            c.building.exception(timeout=5)
            c.step()
        err = capsys.readouterr().err
        assert "summary build failed" in err and "ghp_" not in err
    finally:
        c.pool.shutdown(wait=True)
        c.close()


def test_cli_build_core_show_validate(seeded_db, capsys):
    import argparse
    parser = argparse.ArgumentParser()
    lucy_summary.add_flags(parser)
    run = lambda *a: lucy_summary.run_cli(parser.parse_args(["--summary", *a]))
    assert run("core") == 1 and "No summary yet" in capsys.readouterr().out
    assert run("build") == 0 and "core" in capsys.readouterr().out
    assert run("core") == 0 and capsys.readouterr().out.startswith("## identity (as of ")
    assert run("show") == 0 and "services" in capsys.readouterr().out
    assert run("show", "docker") == 0 and capsys.readouterr().out.startswith("## docker")
    assert run("validate") == 0 and "valid" in capsys.readouterr().out
    assert run("rollback") == 1 and "no earlier" in capsys.readouterr().out
    assert run("bogus") == 2


def test_one_huge_row_is_cut_not_dropped(empty_db):
    store.write(empty_db, "h", "interface_details", [("ifconfig", "lo0: flags " + "y"*6000)], 15, kind="state")
    text = lucy_summary.render(empty_db, "h", lucy_summary.load_spec(), time.time())["interfaces"].text
    assert "ifconfig: lo0: flags yyy" in text and len(text) <= 4000 and text.endswith("… 1 more")


def test_cli_validate_checks_the_personal_copy(capsys):
    import argparse
    parser = argparse.ArgumentParser()
    lucy_summary.add_flags(parser)
    lucy_config.write_private(lucy_summary.spec_path(), lucy_summary.SPEC.read_text().replace("jobs: [hardware]", "jobs: [nosuchjob]"))
    assert lucy_summary.run_cli(parser.parse_args(["--summary", "validate"])) == 1
    out = capsys.readouterr().out
    assert "nosuchjob" in out and str(lucy_summary.spec_path()) in out
    lucy_config.write_private(lucy_summary.spec_path(), "sections: [unclosed\n")
    assert lucy_summary.run_cli(parser.parse_args(["--summary", "validate"])) == 1
    assert "YAML" in capsys.readouterr().out


def test_cli_core_quiet_is_silent_and_creates_nothing(tmp_path, capsys):
    """The SessionStart hook form: no store or no summary means no output, exit 0 and no folders created."""
    import argparse
    import subprocess
    import sys
    parser = argparse.ArgumentParser()
    lucy_summary.add_flags(parser)
    home = tmp_path/"quiet-home"
    home.mkdir()
    with patch.dict(os.environ, HOME=str(home)):
        assert lucy_summary.run_cli(parser.parse_args(["--summary", "core", "--quiet"])) == 0
        assert capsys.readouterr().out == "" and list(home.iterdir()) == []
        lucytop = os.path.join(os.path.dirname(lucy_summary.__file__), "..", "..", "..", "lucytop.py")
        got = subprocess.run([sys.executable, lucytop, "--summary", "core", "--quiet"], capture_output=True, text=True,
                             timeout=60, env={**os.environ, "HOME": str(home)})
        assert (got.returncode, got.stdout, got.stderr) == (0, "", "") and list(home.iterdir()) == []


def test_cli_core_quiet_with_store_but_no_summary(empty_db, capsys):
    import argparse
    parser = argparse.ArgumentParser()
    lucy_summary.add_flags(parser)
    assert lucy_summary.run_cli(parser.parse_args(["--summary", "core", "--quiet"])) == 0
    assert capsys.readouterr().out == ""


def test_cli_core_quiet_prints_the_summary(seeded_db, capsys):
    import argparse
    parser = argparse.ArgumentParser()
    lucy_summary.add_flags(parser)
    lucy_summary.build()
    assert lucy_summary.run_cli(parser.parse_args(["--summary", "core", "--quiet"])) == 0
    assert capsys.readouterr().out.startswith("## identity (as of ")


def test_layers_and_load_spec_share_one_rule(capsys):
    base = lucy_summary.SPEC.read_text()
    assert lucy_summary.layers() == {"base": base, "yours": None, "effective": base}
    broken = base.replace("tier: core,    priority: 1", "tier: nope,    priority: 1", 1)
    assert broken != base and not lucy_summary.usable(broken) and lucy_summary.usable(base)
    assert not lucy_summary.usable("version: [")
    path = lucy_summary.spec_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(broken)
    assert lucy_summary.layers()["effective"] == base and lucy_summary.layers()["yours"] == broken
    assert lucy_summary.load_spec() == yaml.safe_load(base)
    mine = _variant(base, 7)
    path.write_text(mine)
    assert lucy_summary.layers()["effective"] == mine and lucy_summary.load_spec() == yaml.safe_load(mine)
    with pytest.raises(ValueError, match="unknown job"):
        lucy_summary.check_text(base.replace("jobs: [hardware]", "jobs: [nosuchjob]", 1))


def test_versions_reader_shape():
    a = lucy_summary.SPEC.read_text()
    lucy_summary.save_spec(_variant(a, 7))
    lucy_summary.reset_spec()
    got = lucy_summary.versions()
    assert [set(v) for v in got] == [{"version", "created", "text", "active", "redacted"}]*2
    assert [v["text"] == "" for v in got] == [False, True] and [v["active"] for v in got] == [False, True]
    assert not any(v["redacted"] for v in got)


def test_cli_core_quiet_silent_in_a_lucy_pane(seeded_db, capsys, monkeypatch):
    """Plan 29 correction 10: a Lucy pane gets its context from its own hook, so the user-scope SessionStart hook
    (--summary core --quiet) prints nothing there."""
    import argparse
    parser = argparse.ArgumentParser()
    lucy_summary.add_flags(parser)
    lucy_summary.build()
    monkeypatch.setenv("LUCY_PANE", "C")
    assert lucy_summary.run_cli(parser.parse_args(["--summary", "core", "--quiet"])) == 0
    assert capsys.readouterr().out == ""


def test_personal_spec_section_is_picked_up_and_removing_the_copy_falls_back(seeded_db):
    """Recipes, not code: the sections come from the spec in use. A personal copy that adds a section and drops one
    wins at the next build; removing the copy falls back to the repo spec."""
    base = lucy_summary.SPEC.read_text()
    logs = next(line for line in base.splitlines() if "name: logs," in line)
    mine = base.replace(logs, "  - {name: recent, tier: section, priority: 15, from: changes, since: 6h, max_rows: 10, max_chars: 800}")
    path = lucy_summary.spec_path()
    lucy_config.write_private(path, mine)
    docs = lambda: {r[0] for r in seeded_db.execute("SELECT ref FROM documents WHERE kind='summary' AND host='h'")}
    assert set(lucy_summary.build("h", seeded_db)) >= {"recent"} and "recent" in docs() and "logs" not in docs()
    path.unlink()
    assert "recent" not in lucy_summary.build("h", seeded_db) and "logs" in docs() and "recent" not in docs()


def test_memories_section_lists_new_automatic_memories(seeded_db):
    """The brief mentions new automatic memories (core section memories, from: memories): kept with no Decision, so the
    owner sees them; an approved or the owner's own memory is not listed, nor an archived one."""
    import lucytop.knowledge.memory as lucy_memory
    mid = lucy_memory.auto_write(seeded_db, "the photo library moved to the Ark disk", "small", sources=["journal:1"])
    gone = lucy_memory.auto_write(seeded_db, "a forgotten one", "small")
    lucy_memory.forget(gone, db=seeded_db)
    lucy_memory.remember("the owner's own", db=seeded_db)
    spec = lucy_summary.load_spec()
    assert any(s["name"] == "memories" and s["tier"] == "core" and s["from"] == "memories" for s in spec["sections"])
    text = lucy_summary.render(seeded_db, "h", spec, time.time())["memories"].text
    assert f"{mid} (small): the photo library moved to the Ark disk" in text
    assert "forgotten" not in text and "owner's own" not in text
