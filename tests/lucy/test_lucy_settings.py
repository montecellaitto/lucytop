import io
import os
import subprocess
import sys
from contextlib import redirect_stderr
from pathlib import Path

import pytest
import yaml

import lucytop.core.config as lucy_config
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.store as lucy_store


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.reset()
    yield
    lucy_config.reset()


def settings_file():
    return lucy_config.data_dir()/"settings.yaml"


def write_overrides(text):
    lucy_config.data_dir().mkdir(parents=True, exist_ok=True)
    settings_file().write_text(text)
    os.utime(settings_file(), ns=(os.stat(settings_file()).st_mtime_ns + 5_000_000,)*2)


def test_override_merges_over_base():
    write_overrides('{"lucytop.yaml": {collector: {floor_seconds: 120}}}')
    assert lucy_config.get("collector.floor_seconds") == 120
    assert lucy_config.base("config/lucytop.yaml")["collector"]["floor_seconds"] == 300
    assert lucy_config.get("collector.demand_ttl") == 10


def test_overrides_stat_is_throttled():
    from unittest.mock import patch
    write_overrides('{"lucytop.yaml": {collector: {floor_seconds: 120}}}')
    lucy_config.get("collector.floor_seconds")
    with patch.object(lucy_config.os, "stat", wraps=os.stat) as stat:
        for _ in range(200):
            lucy_config.get("collector.floor_seconds")
    assert stat.call_count <= 1
    assert lucy_config.overrides(fresh=True)["lucytop.yaml"]["collector"]["floor_seconds"] == 120


def test_override_edit_applies_without_restart(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(lucy_config, "_clock", lambda: now[0])
    write_overrides('{"lucytop.yaml": {collector: {floor_seconds: 120}}}')
    assert lucy_config.get("collector.floor_seconds") == 120
    write_overrides('{"lucytop.yaml": {collector: {floor_seconds: 90}}}')
    assert lucy_config.get("collector.floor_seconds") == 120  # the file is checked at most every STAT_EVERY
    now[0] += lucy_config.STAT_EVERY
    assert lucy_config.get("collector.floor_seconds") == 90


def test_malformed_overrides_fall_back():
    write_overrides("::bad")
    err = io.StringIO()
    with redirect_stderr(err):
        assert lucy_config.get("collector.floor_seconds") == 300
    assert "settings.yaml" in err.getvalue()
    write_overrides("[1, 2")
    with redirect_stderr(io.StringIO()):
        assert lucy_config.get("collector.floor_seconds") == 300


def test_unreadable_overrides_fall_back():
    settings_file().parent.mkdir(parents=True, exist_ok=True)
    settings_file().mkdir()  # a directory where the file should be
    err = io.StringIO()
    with redirect_stderr(err):
        assert lucy_config.get("collector.floor_seconds") == 300
    assert "settings.yaml" in err.getvalue()


def test_wrong_type_override_ignored_with_warning():
    write_overrides('{"lucytop.yaml": {collector: {floor_seconds: "soon", demand_ttl: 20}}}')
    err = io.StringIO()
    with redirect_stderr(err):
        assert lucy_config.get("collector.floor_seconds") == 300
        assert lucy_config.get("collector.demand_ttl") == 20
    assert "floor_seconds" in err.getvalue()


def test_validate_rejects_out_of_range():
    with pytest.raises(ValueError):
        lucy_settings.validate("lucytop.yaml:collector.floor_seconds", 1)
    with pytest.raises(ValueError):
        lucy_settings.validate("lucytop.yaml:collector.floor_seconds", "abc")
    assert lucy_settings.validate("lucytop.yaml:collector.floor_seconds", "120") == 120
    assert lucy_settings.validate("lucytop.yaml:collector.viewers", "local") == "local"
    with pytest.raises(ValueError):
        lucy_settings.validate("lucytop.yaml:collector.viewers", "cloud")
    assert lucy_settings.validate("lucytop.yaml:ui.rail", "[1, 5]") == [1, 5]
    with pytest.raises(ValueError):
        lucy_settings.validate("lucytop.yaml:ui.order", [1, 1, 0, 2, 3, 4, 5])
    with pytest.raises(ValueError):
        lucy_settings.validate("lucytop.yaml:llm.profiles.lazy_answer.model", "--dangerously-skip-permissions")


def test_unschema_key_not_editable():
    with pytest.raises(ValueError, match="not editable"):
        lucy_settings.set_value("lucytop.yaml:ui.commands.quit", "x")
    with pytest.raises(ValueError, match="not editable"):
        lucy_settings.set_value("nonsense", 1)
    assert not settings_file().exists()


def test_paths_not_overridable():
    for key in ("paths.data_dir", "paths.tmux_socket"):
        with pytest.raises(ValueError, match="not editable"):
            lucy_settings.set_value(f"lucytop.yaml:{key}", "/tmp/x")
    # A hand-edited file cannot move the data folder or change a denied key either.
    write_overrides('{"lucytop.yaml": {paths: {data_dir: "/tmp/evil"}, collector: {label: "evil"}, claude: {search_paths: ["/tmp"]}}}')
    with redirect_stderr(io.StringIO()):
        assert lucy_config.get("paths.data_dir") == lucy_config.base("config/lucytop.yaml")["paths"]["data_dir"]
        assert lucy_config.get("collector.label") == "io.lucytop.collector"
        assert lucy_config.get("claude.search_paths") == ["~/.local/bin"]
        assert str(lucy_config.data_dir()).endswith("LucyTop/Lazy")


def test_no_security_key_is_editable():
    editable = {e["key"] for e in lucy_settings.entries() if e["editable"]}
    forbidden = ("paths.", "collector.label", "collector.background", "collector.metric", "collector.interactive",
                 "claude.", "ui.commands", "ui.panels", "ui.groups", "panes.", "search_paths", "runbook")
    bad = [k for k in editable if any(f in k for f in forbidden)]
    assert not bad
    # The data tables are editable except what feeds a safety or privacy judgement.
    locked = ("data/lazy_route.yaml:careful", "data/connections.yaml:telemetry", "data/connections.yaml:tailscale_app",
              "data/connections.yaml:sharing_ports", "data/connections.yaml:sensors")
    assert not [k for k in editable if k.startswith(locked)]
    for key in locked:
        assert lucy_settings.spec(key) is None
    for key in ("lucytop.yaml:collector.label", "lucytop.yaml:claude.lucy.runbook", "lucytop.yaml:claude.search_paths"):
        assert lucy_settings.spec(key) is None
    # Even a wildcard cannot cover a denied leaf.
    assert lucy_settings.spec("lucytop.yaml:llm.profiles.lazy_answer.model") is not None
    for key in ("lucytop.yaml:llm.profiles.lazy_answer.role", "lucytop.yaml:llm.profiles.lazy_answer.needs",
                "lucytop.yaml:llm.profiles.lazy_answer.timeout"):
        assert lucy_settings.spec(key) is None
    assert lucy_settings.spec("lucytop.yaml:intervals.jobs.cpu") is not None


def test_entries_shape():
    rows = {e["key"]: e for e in lucy_settings.entries()}
    row = rows["lucytop.yaml:collector.floor_seconds"]
    assert row["file"] == "lucytop.yaml" and row["path"] == "collector.floor_seconds"
    assert row["default"] == 300 and row["yours"] is None and row["effective"] == 300
    assert row["editable"] and row["apply"] == "restart" and row["desc"]  # the collector reads it at start
    assert not rows["lucytop.yaml:paths.data_dir"]["editable"]
    assert rows["lucytop.yaml:intervals.jobs.cpu"]["editable"]
    assert "data/connections.yaml" in {e["file"] for e in rows.values()}
    lucy_settings.set_value("lucytop.yaml:collector.floor_seconds", 120)
    row = {e["key"]: e for e in lucy_settings.entries()}["lucytop.yaml:collector.floor_seconds"]
    assert (row["default"], row["yours"], row["effective"]) == (300, 120, 120)


def versions(kind="settings"):
    with lucy_store.connect() as db:
        return [dict(r) for r in db.execute("SELECT * FROM versions WHERE kind=? ORDER BY rowid", (kind,))]


def test_set_undo_reset_cycle():
    key = "lucytop.yaml:collector.floor_seconds"
    out = lucy_settings.set_value(key, 100)
    assert out["effective"] == 100 and lucy_config.get("collector.floor_seconds") == 100
    assert oct(settings_file().stat().st_mode & 0o777) == "0o600"
    lucy_settings.set_value(key, 200)
    assert lucy_config.get("collector.floor_seconds") == 200
    assert len(versions()) == 2
    lucy_settings.undo()
    assert lucy_config.get("collector.floor_seconds") == 100
    lucy_settings.reset(key)
    assert lucy_config.get("collector.floor_seconds") == 300
    assert lucy_settings.undo() is not None
    assert lucy_config.get("collector.floor_seconds") == 100
    assert lucy_settings.undo() is not None
    assert lucy_config.get("collector.floor_seconds") == 300
    assert lucy_settings.undo() is None


def test_undo_refuses_to_overwrite_hand_edits():
    """Hand-editing settings.yaml is a documented path: undo must not silently wipe it."""
    key = "lucytop.yaml:collector.floor_seconds"
    lucy_settings.set_value(key, 100)
    lucy_settings.set_value(key, 200)
    write_overrides('{"lucytop.yaml": {collector: {floor_seconds: 250, demand_ttl: 20}}}')
    with pytest.raises(ValueError, match="edited by hand"):
        lucy_settings.undo()
    assert "250" in settings_file().read_text() and "demand_ttl" in settings_file().read_text()
    assert len(versions()) == 2
    lucy_config.reset()
    assert lucy_config.get("collector.floor_seconds") == 250


def test_set_records_journal_and_event():
    lucy_settings.set_value("lucytop.yaml:collector.floor_seconds", 100)
    with lucy_store.connect() as db:
        j = db.execute("SELECT * FROM journal WHERE source='control'").fetchall()
        ev = db.execute("SELECT * FROM events WHERE topic='settings.changed'").fetchall()
    assert len(j) == 1 and "floor_seconds" in j[0]["text"]
    assert len(ev) == 1 and 'floor_seconds' in ev[0]["payload"] and "100" in ev[0]["payload"]


def test_control_journal_goes_through_the_journal():
    lucy_settings.set_value("lucytop.yaml:collector.floor_seconds", 100)
    with lucy_store.connect() as db:
        row = db.execute("SELECT episode FROM journal WHERE source='control'").fetchone()
        ev = db.execute("SELECT * FROM events WHERE topic='journal.control'").fetchall()
    assert row["episode"].startswith("control||") and len(ev) == 1


def test_prompt_override_requires_same_placeholders():
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    assert "$checks" in base
    with pytest.raises(ValueError):
        lucy_settings.set_prompt("lazy_agent", base.replace("$checks_per_round", "x").replace("$checks_total", "y"))
    with pytest.raises(ValueError):
        lucy_settings.set_prompt("lazy_agent", base + " $extra")
    with pytest.raises(ValueError):
        lucy_settings.set_prompt("../evil", "x")
    values = dict(checks="C", checks_per_round=1, rounds=2, checks_total=3, lazy_context=4)
    plain = lucy_config.prompt("lazy_agent", **values)
    lucy_settings.set_prompt("lazy_agent", "MINE " + base)
    assert lucy_config.prompt("lazy_agent", **values) == "MINE " + plain
    layers = lucy_config.prompt_layers("lazy_agent")
    assert layers["base"] == base and layers["yours"] == "MINE " + base and layers["effective"] == "MINE " + base
    assert len(lucy_settings.prompt_versions("lazy_agent")) == 1
    assert versions("prompt:lazy_agent")
    lucy_settings.reset_prompt("lazy_agent")
    assert lucy_config.prompt("lazy_agent", **values) == plain
    assert lucy_config.prompt_layers("lazy_agent")["yours"] is None


def test_broken_prompt_override_falls_back():
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    path = lucy_config.data_dir()/"prompts"/"lazy_agent.md"
    path.parent.mkdir(parents=True)
    path.write_text("---\nbad: [\n---\nx")
    with redirect_stderr(io.StringIO()) as err:
        assert lucy_config.prompt_layers("lazy_agent")["effective"] == base
        assert "lazy_agent" in err.getvalue()
    path.write_text("no placeholders\n")
    with redirect_stderr(io.StringIO()):
        assert lucy_config.prompt_layers("lazy_agent")["effective"] == base


def test_mcp_setting_not_preallowed():
    import lucytop.lucy.mcp as lucy_mcp
    import lucytop.lucy.panes as lucy_panes
    assert "mcp__lucytop__setting" not in lucy_panes.ALLOWED
    assert lucy_mcp.setting in lucy_mcp.TOOLS
    assert lucy_mcp.setting("lucytop.yaml:collector.floor_seconds", "150").startswith("OK")
    assert lucy_config.get("collector.floor_seconds") == 150
    assert lucy_mcp.setting("lucytop.yaml:paths.data_dir", "/tmp").startswith("Error")
    assert lucy_mcp.setting("lucytop.yaml:collector.floor_seconds", "1").startswith("Error")


@pytest.mark.real_tools("git")
def test_runtime_never_writes_repo_config():
    root = Path(lucy_config.ROOT)
    def status():
        return subprocess.run(["git", "status", "--porcelain", "config/"], cwd=root, capture_output=True, text=True).stdout
    before = status()
    lucy_settings.set_value("lucytop.yaml:collector.floor_seconds", 150)
    lucy_settings.set_prompt("lazy_agent", lucy_config.prompt_layers("lazy_agent")["base"] + "\nextra")
    lucy_settings.reset("lucytop.yaml:collector.floor_seconds")
    lucy_settings.reset_prompt("lazy_agent")
    assert status() == before


def test_wildcard_covers_only_known_children():
    for key in ("lucytop.yaml:intervals.jobs.typo", "lucytop.yaml:intervals.jobs.", "lucytop.yaml:llm.profiles.other.model",
                "lucytop.yaml:intervals.jobs.cpu.x"):
        assert lucy_settings.spec(key) is None, key
        with pytest.raises(ValueError, match="not editable"):
            lucy_settings.set_value(key, 5)
    assert lucy_settings.spec("lucytop.yaml:intervals.jobs.cpu") is not None
    assert not settings_file().exists()


def test_hand_edited_unknown_job_dropped_and_metrics_imports():
    write_overrides('{"lucytop.yaml": {intervals: {jobs: {typo: 5, cpu: 3}}}}')
    err = io.StringIO()
    with redirect_stderr(err):
        jobs = lucy_config.get("intervals.jobs")
    assert "typo" not in jobs and jobs["cpu"] == 3 and "typo" in err.getvalue()
    out = subprocess.run([sys.executable, "-c", "import lucytop.jobs.metrics"], cwd=lucy_config.ROOT, capture_output=True, text=True,
                         env={**os.environ, "HOME": str(lucy_config.data_dir().parents[3])})
    assert out.returncode == 0, out.stderr


def test_failed_write_leaves_cache_and_versions_unchanged(monkeypatch):
    lucy_settings.set_value("lucytop.yaml:collector.floor_seconds", 100)
    before = {e["key"]: e["yours"] for e in lucy_settings.entries()}
    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(lucy_settings, "_write", boom)
    with pytest.raises(OSError):
        lucy_settings.set_value("lucytop.yaml:collector.floor_seconds", 200)
    with pytest.raises(OSError):
        lucy_settings.reset("lucytop.yaml:collector.floor_seconds")
    assert {e["key"]: e["yours"] for e in lucy_settings.entries()} == before
    assert lucy_config.get("collector.floor_seconds") == 100
    assert len(versions()) == 1


def test_reordered_placeholders_accepted_and_used():
    base = lucy_config.prompt_layers("lazy_agent")["base"]
    text = "$rounds first. " + base
    lucy_settings.set_prompt("lazy_agent", text)
    assert lucy_config.prompt_layers("lazy_agent")["effective"] == text


def test_store_bodies_are_masked():
    secret = "sk-ant-api03-" + "A"*40
    lucy_settings.set_prompt("lazy_agent", lucy_config.prompt_layers("lazy_agent")["base"] + f"\nkey {secret}")
    with lucy_store.connect() as db:
        rows = db.execute("SELECT body FROM versions").fetchall()
    assert rows and all(secret not in r["body"] for r in rows)


def test_prompt_version_keeps_line_breaks_and_restores_byte_identical():
    base = lucy_config.prompt_layers("lazy_intent")["base"]
    text = "First line.\n\nSecond\tline with a tab.\n" + base.strip() + "\nLast line.\n"
    lucy_settings.set_prompt("lazy_intent", text)
    version = lucy_settings.prompt_versions("lazy_intent")[-1]
    assert version["text"].count("\n") == text.count("\n") and not version["redacted"]
    lucy_settings.reset_prompt("lazy_intent")
    import lucytop.ui.control as lucy_control
    lucy_control._restore("lazy_intent", version)
    assert lucy_config.prompt_layers("lazy_intent")["yours"] == text


def test_prompt_version_with_secret_is_masked_flagged_and_not_restorable():
    base = lucy_config.prompt_layers("lazy_intent")["base"]
    secret = "sk-ant-api03-ABCDEFGHIJKLMNOP1234"
    lucy_settings.set_prompt("lazy_intent", base + "\nkey " + secret + "\n")
    version = lucy_settings.prompt_versions("lazy_intent")[-1]
    assert secret not in version["text"] and "[redacted]" in version["text"] and version["redacted"]
    import lucytop.ui.control as lucy_control
    with pytest.raises(ValueError, match="redacted"):
        lucy_control._restore("lazy_intent", version)
    assert secret in lucy_config.prompt_layers("lazy_intent")["yours"]  # the live text is untouched


# ---- whole-file edits (Control's file view)
def edited(name, change):
    data = yaml.safe_load(lucy_settings.file_text(name))
    change(data)
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


def test_file_text_round_trips_with_no_change_for_every_file():
    for name in lucy_settings.file_names():
        out = lucy_settings.set_file(name, lucy_settings.file_text(name))
        assert out["version"] is None and out["changed"] == []
    assert not settings_file().exists() and versions() == []


def test_file_edit_valid_change_saves_one_version():
    def change(d):
        d["intervals"]["jobs"]["cpu"] = 7
        d["collector"]["floor_seconds"] = 120
    out = lucy_settings.set_file("lucytop.yaml", edited("lucytop.yaml", change))
    assert out["changed"] == ["collector.floor_seconds", "intervals.jobs.cpu"] and out["version"] == 1
    assert len(versions()) == 1
    assert lucy_config.get("intervals.jobs.cpu") == 7 and lucy_config.get("collector.floor_seconds") == 120
    assert lucy_settings.undo() is not None and lucy_config.get("intervals.jobs.cpu") == 2


def test_file_edit_locked_key_refused_nothing_written():
    def change(d):
        d["intervals"]["jobs"]["cpu"] = 7
        d["paths"]["data_dir"] = "/tmp/evil"
    with pytest.raises(ValueError, match=r"paths\.data_dir.*locked"):
        lucy_settings.set_file("lucytop.yaml", edited("lucytop.yaml", change))
    assert not settings_file().exists() and versions() == []


def test_file_edit_destructive_list_refused():
    def change(d):
        d["careful"] = "ls"
    with pytest.raises(ValueError, match="careful"):
        lucy_settings.set_file("data/lazy_route.yaml", edited("data/lazy_route.yaml", change))
    with pytest.raises(ValueError, match="not editable"):
        lucy_settings.set_value("data/lazy_route.yaml:careful", "ls")
    assert not settings_file().exists()


def test_file_edit_unknown_key_refused():
    def change(d):
        d["intervals"]["jobs"]["bogus"] = 5
    with pytest.raises(ValueError, match=r"intervals\.jobs\.bogus.*new key"):
        lucy_settings.set_file("lucytop.yaml", edited("lucytop.yaml", change))
    assert not settings_file().exists()


def test_file_edit_bad_yaml_refused():
    with pytest.raises(ValueError, match="YAML"):
        lucy_settings.set_file("lucytop.yaml", "a: [unclosed")
    assert not settings_file().exists()


def test_file_edit_deleting_a_key_resets_it_locked_delete_refused():
    lucy_settings.set_value("lucytop.yaml:collector.floor_seconds", 120)
    out = lucy_settings.set_file("lucytop.yaml", edited("lucytop.yaml", lambda d: d["collector"].pop("floor_seconds")))
    assert out["changed"] == ["collector.floor_seconds"] and lucy_config.get("collector.floor_seconds") == 300
    with pytest.raises(ValueError, match=r"collector\.label"):
        lucy_settings.set_file("lucytop.yaml", edited("lucytop.yaml", lambda d: d["collector"].pop("label")))


def test_data_tables_replace_lists_and_maps_whole():
    def change(d):
        d["purposes"]["com.example.thing"] = "Does a thing"
    lucy_settings.set_file("data/services.yaml", edited("data/services.yaml", change))
    purposes = lucy_config.load("config/data/services.yaml")["purposes"]
    assert purposes["com.example.thing"] == "Does a thing" and "com.apple.finder" in purposes
    lucy_settings.set_value("data/system_logs.yaml:extensions", "[.log, .txt]")
    assert lucy_config.load("config/data/system_logs.yaml")["extensions"] == [".log", ".txt"]
    with pytest.raises(ValueError):
        lucy_settings.set_value("data/system_logs.yaml:extensions", "[1, 2]")
    with pytest.raises(ValueError, match="regular expression"):
        lucy_settings.set_value("data/lazy_route.yaml:write", "(unclosed")
    rows = {e["key"] for e in lucy_settings.entries()}
    assert "data/services.yaml:purposes" in rows and not any(k.startswith("data/services.yaml:purposes.") for k in rows)


def test_undo_keeps_a_hand_edit_made_before_the_last_change():
    """hand edit → dashboard change → u: only the dashboard change's key is reverted; the hand edit stays on disk."""
    key = "lucytop.yaml:collector.floor_seconds"
    lucy_settings.set_value(key, 100)
    write_overrides('{"lucytop.yaml": {collector: {floor_seconds: 100, demand_ttl: 20}}}')
    lucy_config.reset()
    lucy_settings.set_value(key, 200)
    assert lucy_settings.undo() is not None
    lucy_config.reset()
    assert lucy_config.get("collector.floor_seconds") == 100
    assert lucy_config.get("collector.demand_ttl") == 20
    assert "demand_ttl" in settings_file().read_text()


def test_undo_of_a_first_change_keeps_other_hand_edits():
    lucy_config.data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    write_overrides('{"lucytop.yaml": {collector: {demand_ttl: 20}}}')
    lucy_config.reset()
    lucy_settings.set_value("lucytop.yaml:collector.floor_seconds", 120)
    assert lucy_settings.undo() is not None
    lucy_config.reset()
    assert lucy_config.get("collector.floor_seconds") == 300
    assert lucy_config.get("collector.demand_ttl") == 20


def test_outbound_buckets_is_editable_int_list():
    import pytest
    key = "data/connections.yaml:outbound_buckets"
    assert lucy_settings.validate(key, [5, 10, 20, 50]) == [5, 10, 20, 50]
    for bad in (["five"], [1], [5, 5]):
        with pytest.raises(ValueError):
            lucy_settings.validate(key, bad)
    assert lucy_settings.spec(key)["apply"] == "restart"


def test_spec_doc_layers_versions_and_target_text():
    import lucytop.plane.summary as lucy_summary
    base = lucy_summary.SPEC.read_text()
    assert lucy_settings.doc_kind("summary_spec") == "spec" and lucy_settings.doc_kind("lazy_agent") == "prompt"
    layers = lucy_settings.doc_layers("summary_spec")
    assert layers == {"base": base, "yours": None, "effective": base}
    assert lucy_settings.target_text("spec", "summary") == base
    mine = base.replace("max_rows: 8,  max_chars: 500}", "max_rows: 7,  max_chars: 500}", 1)
    lucy_settings.set_doc("summary_spec", mine)
    assert lucy_settings.doc_layers("summary_spec")["yours"] == mine and lucy_settings.target_text("spec", "summary") == mine
    lucy_settings.reset_doc("summary_spec")
    assert not lucy_summary.spec_path().exists()
    assert [v["text"] for v in lucy_settings.doc_versions("summary_spec")] == [mine, ""]
    with pytest.raises(ValueError):
        lucy_settings.target_text("spec", "other")
    with pytest.raises(ValueError, match="unknown job"):
        lucy_settings.check_spec("summary", base.replace("jobs: [hardware]", "jobs: [nosuchjob]", 1))
    assert not lucy_summary.spec_path().exists()
