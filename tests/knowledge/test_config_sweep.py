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


# Every module's tunables: each default validates against its schema.yaml entry and config/README.md names it. One row
# per module (it replaced the per-module *_tunables_in_schema_and_readme tests); how README names a key varies by
# section: `rest` (after the top segment), `full`, `last` (the leaf), `rest|last`, `mind.<group>.` + `leaf`, or the full
# key without backticks (`plain`); None checks no README text (a wildcard's children).
def _keys(prefix, names):
    return [f"{prefix}.{n}" for n in names]


def _leaves(prefix):
    return [f"{prefix}.{k}" for k, _ in lucy_config.leaves(lucy_config.get(prefix))]


def _reflect_keys():
    import lucytop.knowledge.reflect as reflect
    return _keys("mind", reflect.TUNABLES)


TUNABLES = {   # module: [(keys(), readme form), ...], extra README words, extra check
    "install": ([(lambda: _keys("install", ("venv_timeout", "pip_timeout", "tool_timeout", "swift_timeout", "verify_timeout",
                                             "heartbeat_wait", "git_timeout", "offer_linger", "min_columns", "min_rows",
                                             "providers.timeout", "providers.total_seconds", "probe_timeout")), "rest")],
                ("`venv`", "`tmux`", "`data_dir_default`", "data/llm_providers.yaml", "data/install.yaml")),
    "library": ([(lambda: _keys("knowledge", ("max_mb", "target_pct", "evict_batch", "pass_seconds", "busy_timeout_ms")), "rest")], ()),
    "embed": ([(lambda: _keys("knowledge", ("threads", "idle_unload_s", "max_tokens", "embed_batch", "max_file_kb", "tool_timeout",
                                            "tool_output_kb")), "rest")], ()),
    "guard": ([(lambda: _keys("knowledge", ("max_file_kb", "tool_timeout", "tool_output_kb")), "rest")], ()),
    "indexers": ([(lambda: _keys("knowledge", ("walk_batch", "chunk_tokens", "app_dirs", "doc_dirs", "settings_dirs",
                                               "settings_files", "lucytop_docs")), "rest")], ()),
    "filemap_usage": ([(lambda: _keys("knowledge", ("roots", "exclude", "project_markers", "readme_chars", "project_scan",
                                                    "usage.w_spot", "usage.w_journal", "usage.w_shell", "usage.w_git",
                                                    "usage.half_life_days", "usage.days", "usage.spot_files", "usage.max_repos",
                                                    "usage.journal_rows")), "rest|last")], ()),
    "librarian": ([(lambda: _keys("knowledge", ("enabled", "recall_wait", "fallback_wait", "max_clients", "client_seconds",
                                                "sweep_hours", "progress_seconds", "access_flush_seconds", "recall_candidates",
                                                "query_terms", "rrf_k", "w_recency", "w_importance", "hit_chars")), "rest"),
                   (lambda: _keys("knowledge.half_life_days", lucy_config.get("knowledge.half_life_days")), None),
                   (lambda: _keys("librarian", ("restart_seconds", "restart_max_seconds")), "full")], ()),
    "init": ([(lambda: _keys("init", ("first_start", "idle_wait_minutes", "step_seconds")), "full")], ()),
    "dream": ([(lambda: _keys("dream", lucy_config.get("dream")), "rest")], ()),
    "memory": ([(lambda: _leaves("memory"), "last")], ()),
    "mind": ([(lambda: _leaves("mind"), "mind")], ()),
    "reflect": ([(_reflect_keys, "full")], ()),
    "hypotest": ([(lambda: _keys("mind", ("hypotest_batch", "hypotest_scan")), "plain")], ()),
    "snapshot": ([(lambda: _keys("mind", ("snapshots_per_day", "snapshot_chars")), "plain")], ()),
}


def _named(key, form, readme):
    rest, last = key.split(".", 1)[1], key.rsplit(".", 1)[-1]
    if form == "mind" and "." in rest:   # per-space thresholds (plan 35 K-c): `mind.thresholds.<space>.*` and the leaf's own name
        return f"`mind.{rest.split('.')[0]}." in readme and f"`{last}`" in readme
    return {"rest": f"`{rest}`" in readme, "full": f"`{key}`" in readme, "last": f"`{last}`" in readme,
            "rest|last": f"`{rest}`" in readme or f"`{last}`" in readme, "mind": f"`{key}`" in readme,
            "plain": key in readme}[form]


@pytest.mark.parametrize("module", sorted(TUNABLES))
def test_tunables_in_schema_and_readme(module):
    schema = lucy_config.schema()
    readme = (lucy_config.ROOT/"config/README.md").read_text(encoding="utf-8")
    groups, words = TUNABLES[module]
    for keys, form in groups:
        for key in keys():
            entry = schema.get(f"lucytop.yaml:{key}") if form else lucy_config.spec(f"lucytop.yaml:{key}")
            assert entry is not None, key
            value = lucy_config.get(key)
            assert lucy_config.validate_value(entry, value) == value, key
            assert form is None or _named(key, form, readme), key
    for word in words:
        assert word in readme, word
    if module == "filemap_usage":
        assert lucy_config.get("knowledge.roots") == ["~", "/Applications", "/opt/homebrew", "/usr/local"]
    if module == "memory":
        import math
        assert math.isclose(lucy_memory.threshold("novel"), 0.72) and lucy_config.get("memory.novel_min_neighbours") == 3
