import json
import string
from pathlib import Path

import pytest
import yaml

import lucy_config
import lucy_settings

GOLDEN = json.loads((Path(__file__).parent/"fixtures"/"prompt_golden.json").read_text(encoding="utf-8"))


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
    assert path.read_text(encoding="utf-8") == base+"\nextra\n"
    assert lucy_config.prompt_layers("lazy_intent")["yours"] == base+"\nextra"
    lucy_settings.reset_prompt("lazy_intent")
    assert not path.exists()
