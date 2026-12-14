"""Plan 29 config sweep: the bounds that were constants in knowledge/* and llm/chains.py are settings whose defaults are
the old constants (behaviour unchanged), validated by schema.yaml and named in config/README.md; the never-read list
stays in code and config can only add to it."""
from pathlib import Path

import pytest

import lucytop.core.config as lucy_config
import lucytop.knowledge.facts as lucy_facts
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.guard as lucy_guard
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.knowledge.recall as lucy_recall
import lucytop.llm.chains as lucy_chains

# setting -> the constant it replaced (its default)
MOVED = {
    **{f"knowledge.facts.{k}": v for k, v in lucy_facts._DEFAULTS.items()},
    **{f"thought.grammar.max_{k}": v for k, v in lucy_grammar._DEFAULTS.items()},
    "knowledge.request_bytes": lucy_recall.REQUEST_MAX, "knowledge.query_chars": lucy_recall.QUERY_MAX,
    "knowledge.recall_kinds_max": lucy_recall.KINDS_MAX, "knowledge.recall_k_max": lucy_recall.K_MAX,
    "memory.max_sources": lucy_memory.MAX_SOURCES, "memory.max_statements": lucy_memory.MAX_STATEMENTS,
    "memory.link_discount": lucy_memory.LINK_DISCOUNT, "memory.field_chars": lucy_memory.FIELD_CHARS,
    "memory.page": lucy_memory.PAGE, "mind.note_statements": lucy_mind.MAX_NOTE_STATEMENTS,
    "mind.default_conf": lucy_mind.DEFAULT_CONF, "mind.task_chars": lucy_monologue.TASK_CHARS,
    "mind.statement_chars": lucy_monologue.STATEMENT_CHARS, "mind.prompt_chars": lucy_monologue.PROMPT_CHARS,
    "mind.focus_scan": lucy_monologue.FOCUS_SCAN, "mind.handoffs": lucy_monologue.HANDOFFS,
    "chains.max_terms": lucy_chains.MAX_TERMS, "chains.max_pattern": lucy_chains.MAX_PATTERN,
    "chains.similar_chars": lucy_chains.SIMILAR_CHARS,
}


def test_moved_constants_are_settings_with_the_old_defaults():
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    for key, old in MOVED.items():
        value = lucy_config.get(key)
        assert value == old, key   # behaviour unchanged
        assert lucy_config.validate_value(schema[f"lucytop.yaml:{key}"], value) == value, key
        assert key.rsplit(".", 1)[1] in readme, key
    assert lucy_config.get("knowledge.guard.extra_never_read") == []


def test_settings_take_effect_where_used(settings):
    settings(**{"knowledge.recall_k_max": 7, "chains.max_terms": 2, "knowledge.facts.max_keys": 1})
    assert lucy_recall.k_max() == 7
    with pytest.raises(ValueError, match="more than 2 terms"):
        lucy_chains.parse_cond("${a} == 1 and ${b} == 2 and ${c} == 3")
    with pytest.raises(ValueError):
        lucy_facts.pattern("{rel: is_a, obj: tool}")


def test_number_falls_back_to_the_default():
    assert lucy_config.number("knowledge.no_such_setting", 42) == 42
    assert lucy_config.get("knowledge.no_such_setting", None) is None
    with pytest.raises(KeyError):
        lucy_config.get("knowledge.no_such_setting")


PROTECTED = ["~/.ssh/id_ed25519", "~/.aws/credentials", "~/.gnupg/secring.gpg", "~/Library/Keychains/login.keychain-db"]


def test_extra_never_read_only_adds(settings, tmp_path):
    home = str(Path.home())
    paths = [p.replace("~", home, 1) for p in PROTECTED]
    assert all(lucy_guard.never(p) for p in paths), [p for p in paths if not lucy_guard.never(p)]
    mine = f"{home}/Private/plans.txt"
    assert lucy_guard.never(mine) is None
    settings(**{"knowledge.guard.extra_never_read": ["~/Private"]})
    assert lucy_guard.never(mine) and all(lucy_guard.never(p) for p in paths)   # added; nothing built-in dropped


@pytest.mark.parametrize("hostile", [
    {"knowledge.guard.extra_never_read": []},
    {"knowledge.guard.extra_never_read": ["!~/.ssh", "!~/.aws", "!*"]},
    {"knowledge.guard.extra_never_read": "~/.ssh"},           # not a list: adds nothing, removes nothing
    {"knowledge.guard.extra_never_read": [None, 3, ""]},
    {"knowledge.exclude": ["!~/.ssh", "!~/.aws", "!~/Library/Keychains"]},
    {"knowledge.settings_files": PROTECTED, "knowledge.settings_dirs": ["~/.ssh", "~/.aws"], "knowledge.roots": ["~/.ssh"]},
])
def test_no_setting_removes_a_built_in_protection(settings, hostile):
    """A built-in never-read path stays refused whatever the settings say: config can widen the list, never narrow it."""
    settings(**hostile)
    home = str(Path.home())
    for p in PROTECTED:
        assert lucy_guard.never(p.replace("~", home, 1)), (p, hostile)


def test_security_lists_have_no_setting():
    """The never-read list, the roff requests and the chain grades stay in code: no setting names them."""
    keys = set(lucy_config.schema())
    guard = {k for k in keys if k.startswith("lucytop.yaml:knowledge.guard.")}
    assert guard == {"lucytop.yaml:knowledge.guard.extra_never_read"}
    for word in ("never_read.", "NEVER", "roff", "ROFF", "CHECKS", "ALLOWED", "SECRET", "chains.direct", "chains.never"):
        assert not [k for k in keys if word in k.split(":", 1)[1] and not k.endswith("extra_never_read")], word
