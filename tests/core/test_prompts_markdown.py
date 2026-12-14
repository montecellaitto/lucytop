import json
import string
from pathlib import Path

import pytest
import yaml

import lucytop.core.config as lucy_config
import lucytop.lucy.settings as lucy_settings

GOLDEN = json.loads((Path(__file__).parents[1]/"fixtures"/"prompt_golden.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    lucy_config.reset()
    monkeypatch.setenv("HOME", str(tmp_path))
    yield tmp_path
    lucy_config.reset()


def test_markdown_prompts_match_yaml_golden():
    assert set(GOLDEN) == {p.stem for p in (lucy_config.ROOT/"config"/"prompts").glob("*.md")}
    assert not list((lucy_config.ROOT/"config"/"prompts").glob("*.yaml"))
    for name, item in GOLDEN.items():
        assert lucy_config.prompt(name, **item["values"]) == item["text"], name


def test_front_matter_optional(tmp_path):
    plain = tmp_path/"a.md"
    plain.write_text("hello $x\n", encoding="utf-8")
    assert lucy_config.read_prompt_file(plain) == ({}, "hello $x")
    both = tmp_path/"b.md"
    both.write_text("---\ndescription: One\nmeta: true\n---\nline1\nline2\n", encoding="utf-8")
    assert lucy_config.read_prompt_file(both) == ({"description": "One", "meta": True}, "line1\nline2")


def test_bad_front_matter_raises(tmp_path):
    for text in ("---\ndescription: [oops\n---\nbody\n", "---\n- a\n- b\n---\nbody\n", "---\ndescription: x\nbody without close\n"):
        path = tmp_path/"c.md"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            lucy_config.read_prompt_file(path)


def test_yaml_override_migrates_once():
    before = lucy_config.prompt_layers("lazy_intent")["base"]
    folder = lucy_config.data_dir()/"prompts"
    folder.mkdir(parents=True)
    old = folder/"lazy_intent.yaml"
    old.write_text(yaml.safe_dump({"text": before+" mine"}), encoding="utf-8")
    assert lucy_config.prompt_layers("lazy_intent")["effective"] == before+" mine"
    assert (folder/"lazy_intent.md").exists()
    assert not old.exists()
    assert (folder/"lazy_intent.yaml.migrated").exists()
    assert lucy_config.prompt_layers("lazy_intent")["yours"] == before+" mine"
    assert lucy_config.read_prompt_file(folder/"lazy_intent.md")[1] == before+" mine"


def test_prompt_meta_flag():
    assert lucy_config.prompt_meta("optimize_recipe")["meta"] is True
    assert lucy_config.prompt_meta("optimize_sage")["meta"] is True
    for name in ("lazy_agent", "lazy_intent", "log_summary", "lucytop_claude"):
        assert lucy_config.prompt_meta(name)["meta"] is False
    for name in GOLDEN:
        assert lucy_config.prompt_meta(name)["description"].strip()


def test_set_prompt_writes_md():
    base = lucy_config.prompt_layers("lazy_intent")["base"]
    lucy_settings.set_prompt("lazy_intent", base+"\nextra")
    path = lucy_config.data_dir()/"prompts"/"lazy_intent.md"
    assert path.read_text(encoding="utf-8") == "---\n---\n"+base+"\nextra\n"
    assert (path.stat().st_mode & 0o777) == 0o600
    assert lucy_config.prompt_layers("lazy_intent")["yours"] == base+"\nextra"
    lucy_settings.reset_prompt("lazy_intent")
    assert not path.exists()


def test_override_starting_with_rule_round_trips():
    # lazy_intent has no placeholders, so any text is allowed
    text = "---\nA\n---\nB"
    lucy_settings.set_prompt("lazy_intent", text)
    assert lucy_config.prompt_layers("lazy_intent")["yours"] == text
    lucy_settings.set_prompt("lazy_intent", "---\nunclosed")
    assert lucy_config.prompt_layers("lazy_intent")["yours"] == "---\nunclosed"


def test_override_crlf_round_trips():
    text = "one\r\ntwo\r\n"
    lucy_settings.set_prompt("lazy_intent", text)
    assert lucy_config.prompt_layers("lazy_intent")["effective"] == text


def test_failed_migration_leaves_no_md(monkeypatch):
    folder = lucy_config.data_dir()/"prompts"
    folder.mkdir(parents=True)
    (folder/"lazy_intent.yaml").write_text(yaml.safe_dump({"text": "mine"}), encoding="utf-8")

    def boom(*a, **k):
        raise OSError("disk full")
    base = lucy_config.read_prompt_file(lucy_config.ROOT/"config"/"prompts"/"lazy_intent.md")[1]
    with monkeypatch.context() as m:
        m.setattr(lucy_config.os, "replace", boom)
        assert lucy_config.prompt_layers("lazy_intent")["effective"] == base
    assert not (folder/"lazy_intent.md").exists()
    assert (folder/"lazy_intent.yaml").exists()
    assert not [p for p in folder.iterdir() if p.name.endswith(".tmp")]
    assert lucy_config.prompt_layers("lazy_intent")["effective"] == "mine"


def test_voice_prompts_describe_the_rebuilt_layout():
    """Plan 36 T11: Lucy's and Luke's prompts name the rebuilt layout (the Home grid and its tiles, Lucy Control's
    console sections, the AI column) and the old pane keys as aliases; no prompt describes the replaced panes."""
    lucy = lucy_config.prompt_layers("lucytop_claude")["base"]
    luke = lucy_config.prompt_layers("luke")["base"]
    for text in (lucy, luke):
        for word in ("grid", "console", "tile", "section", "F9"):
            assert word in text, word
        for old in ("Rail (F6)  Rail pane", "T    (F3)  Connections:", "Logs (F7)  Logs pane", "Dashboard pane",
                    "(Home, T, C, B, Rail, Logs)", "Settings, Services & Tasks, Context & Prompts, Command & Decisions"):
            assert old not in text, old
    assert 'read_pane("services")' in lucy and "dashboard_key(\"console\"" in lucy
    assert "restart_pane(key)  restart a dead grid" in lucy


def test_personal_prompt_override_is_picked_up_and_removing_it_restores_the_base():
    """Prompts are files, not code: a personal <data folder>/prompts/<name>.md is used by the next prompt() call, and
    removing it restores the repo prompt. A prompt exists only as a repo file (config/prompts/*.md is the list), so a
    personal file can only override one."""
    import lucytop.ui.control as lucy_control
    names = lucy_control.prompt_names()
    assert names == sorted(p.stem for p in (lucy_config.ROOT/"config"/"prompts").glob("*.md")) and "log_summary" in names
    base = lucy_config.prompt_layers("log_summary")["base"]
    folder = lucy_config.data_dir()/"prompts"
    folder.mkdir(parents=True)
    mine = folder/"log_summary.md"
    mine.write_text(lucy_config.prompt_file_text(base+"\nPersonal line."), encoding="utf-8")
    assert lucy_config.prompt("log_summary").endswith("Personal line.") and lucy_config.prompt_layers("log_summary")["yours"]
    mine.unlink()
    assert lucy_config.prompt("log_summary") == string.Template(base).substitute() and lucy_config.prompt_layers("log_summary")["yours"] is None
    (folder/"only_mine.md").write_text("not a repo prompt\n", encoding="utf-8")
    assert "only_mine" not in lucy_control.prompt_names()
    with pytest.raises(OSError):
        lucy_config.prompt("only_mine")
