"""Guarded self-modification (plan 35 T9; design 26 §4.14, design 33 §F.5 I21): the scope in code, the by="selfmod"
write path in lucy/settings.py, versions, revert, checkpoints and freeze. Each test runs in its own scratch HOME."""
import fnmatch
import json
from pathlib import Path

import pytest
import yaml

import lucytop.core.config as lucy_config
import lucytop.knowledge.selfmod as lucy_selfmod
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.store as lucy_store

SECRET = "ghp_" + "a"*36
NAME = "memory.thresholds.fast.novel"


@pytest.fixture(autouse=True)
def fresh():
    lucy_config.data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    lucy_config.reset()
    yield
    lucy_config.reset()


def overrides():
    return lucy_config.overrides(fresh=True)


def step(name, share=1.0):
    """A move of share x max_step of name's code range from its effective value."""
    lo, hi = lucy_selfmod.SCOPE["tunables"][name]
    return round(lucy_selfmod.read(name) + share*lucy_selfmod.step_share()*(hi-lo), 6)


def prompt_text(name, extra):
    return lucy_config.prompt_layers(name)["effective"] + "\n" + extra


def rows(kind_like="selfmod%"):
    with lucy_store.connect() as db:
        return db.execute("SELECT kind, version, body FROM versions WHERE kind LIKE ? ORDER BY rowid", (kind_like,)).fetchall()


# The scope ------------------------------------------------------------------------------------------------------------

def _security_lists():
    """Every security list the scope must stay out of, discovered from the code and the repo's config."""
    import lucytop.knowledge.guard as lucy_guard
    import lucytop.lucy.mcp as lucy_mcp
    import lucytop.lucy.panes as lucy_panes
    import lucytop.plane.actions as lucy_actions
    budgets = tuple(f"lucytop.yaml:tasks.{t}.calls_per_day" for t in lucy_config.base("config/data/tasks.yaml")) \
        + ("lucytop.yaml:llm.*", "lucytop.yaml:tasks.*", "lucytop.yaml:knowledge.*", "lucytop.yaml:selfmod.*")
    return {"DENIED": lucy_config.DENIED, "NEVER": lucy_guard.NEVER, "ALLOWED": lucy_panes.ALLOWED,
            "BLOCKED_KEYS": lucy_mcp.BLOCKED_KEYS, "NAMED_KEYS": lucy_mcp.NAMED_KEYS, "DOORS": lucy_actions.DOORS,
            "OWNER": lucy_actions.OWNER, "LUCY_REFUSED": lucy_actions.LUCY_REFUSED,
            "budgets, providers, the guard, selfmod.*": budgets}


def test_scope_excludes_security_lists():
    scope = lucy_selfmod.SCOPE
    assert lucy_selfmod.violations(scope) == []
    prompts, tunables = scope["prompts"], scope["tunables"]
    lists = _security_lists()
    # no scope name is, or is covered by, an entry of a security list
    for name in (*prompts, *tunables):
        for what, entries in lists.items():
            assert name not in entries, (name, what)
            assert not any(fnmatch.fnmatchcase(f"lucytop.yaml:{name}", str(p)) for p in entries), (name, what)
            assert not any(str(e).endswith("__"+name) for e in entries), (name, what)
    # tunables: only memory.* / mind.* thresholds and weights, numeric in the schema, the code range inside the schema's
    # and around the repo default; never a budget, a provider, the guard or selfmod.* itself
    schema = lucy_config.schema()
    for name, (lo, hi) in tunables.items():
        assert name.split(".")[0] in ("memory", "mind"), name
        assert not name.startswith(("selfmod.", "llm.", "tasks.", "knowledge.", "claude.", "paths.")), name
        entry = schema[f"lucytop.yaml:{name}"]
        assert entry["type"] in ("int", "float") and entry["min"] <= lo < hi <= entry["max"], name
        node = lucy_config.base("config/lucytop.yaml")
        for part in name.split("."):
            node = node[part]
        assert lo <= node <= hi, name
    # prompts: only meta prompts (meta: true), never a voice's own prompt or the Meta Prompter's
    folder = lucy_config.ROOT/"config"/"prompts"
    for path in folder.glob("*.md"):
        meta = lucy_config.read_prompt_file(path)[0]
        if path.stem in prompts:
            assert meta.get("meta") is True, path.stem
    for voice in ("lucytop_claude", "lucy_control_claude", "lazy_agent", "lazy_intent", "meta_prompter", "selfmod_propose"):
        assert voice not in prompts and voice in lucy_selfmod.PROTECTED_PROMPTS
    # widened to a security list: the check refuses it, and so does the import itself
    widened = [{"prompts": prompts+("lucytop_claude",), "tunables": tunables},
               {"prompts": prompts+("lucy_control_claude",), "tunables": tunables},
               {"prompts": prompts+("meta_prompter",), "tunables": tunables},
               {"prompts": prompts, "tunables": {**tunables, "selfmod.max_step": (0.0, 1.0)}},
               {"prompts": prompts, "tunables": {**tunables, "selfmod.enabled": (0, 1)}},
               {"prompts": prompts, "tunables": {**tunables, "claude.model": (0, 1)}},
               {"prompts": prompts, "tunables": {**tunables, "knowledge.guard.extra_never_read": (0, 1)}},
               {"prompts": prompts, "tunables": {**tunables, "llm.profiles.memory.calls_per_day": (0, 100)}},
               {"prompts": prompts, "tunables": {**tunables, "tasks.memory_propose.calls_per_day": (0, 100)}},
               {"prompts": prompts, "tunables": {**tunables, "memory.novel": (0.0, 2.0)}},   # past the schema
               {"prompts": prompts, "tunables": {**tunables, "memory.max_rows": (100, 1000)}},   # not a threshold
               {"prompts": prompts, "tunables": {**tunables, "memory.novel": (0.55, 0.9)}},      # a flat fallback
               {"prompts": prompts, "tunables": {**tunables, "mind.similar": (0.6, 0.9)}},
               {"prompts": prompts, "tunables": {**tunables, "memory.thresholds.long.novel": (0.5, 0.9)}},   # a space
               {"prompts": prompts, "tunables": {**tunables, "knowledge.spaces.fast.batch_awake": (1, 8)}},
               {"prompts": prompts, "tunables": {**tunables, "knowledge.embedder": (0, 1)}},
               {"prompts": prompts, "tunables": {**tunables, "llm.profiles.memory_text.model": (0, 1)}}]
    for scope in widened:
        assert lucy_selfmod.violations(scope), scope
        with pytest.raises(AssertionError):
            lucy_selfmod.check_scope(scope)
    source = Path(lucy_selfmod.__file__).read_text(encoding="utf-8")
    bad = source.replace('PROMPTS = (', 'PROMPTS = ("lucytop_claude", ', 1)
    assert bad != source
    with pytest.raises(AssertionError):
        exec(compile(bad, "selfmod_widened.py", "exec"), {"__name__": "selfmod_widened"})


def test_scope_is_immutable():
    with pytest.raises(TypeError):
        lucy_selfmod.SCOPE["tunables"]["claude.model"] = (0, 1)
    with pytest.raises(TypeError):
        lucy_selfmod.SCOPE["prompts"] = ()


# The write path -------------------------------------------------------------------------------------------------------

def test_selfmod_refuses_out_of_scope_and_out_of_range():
    lo, hi = lucy_selfmod.SCOPE["tunables"][NAME]
    before = (overrides(), lucy_selfmod.read(NAME), rows("%"))
    refused = [("lucytop.yaml:collector.floor_seconds", 120),          # not in scope
               ("lucytop.yaml:selfmod.enabled", False),                # its own switch
               ("lucytop.yaml:selfmod.max_step", 0.5),
               ("lucytop.yaml:memory.merge_min", 4),                   # a memory key, not in scope
               ("lucytop.yaml:claude.model", "x"),                     # DENIED
               ("data/tasks.yaml:memory_propose.calls_per_day", 99),   # a budget
               ("lucytop.yaml:" + NAME, hi + 0.01),                    # out of the code range
               ("lucytop.yaml:" + NAME, lo - 0.01),
               ("lucytop.yaml:" + NAME, step(NAME, 1.5)),               # a step past max_step
               ("lucytop.yaml:" + NAME, "lots"), ("lucytop.yaml:" + NAME, float("nan"))]
    for key, value in refused:
        with pytest.raises(ValueError):
            lucy_settings.set_value(key, value, by="selfmod")
    for name, value in ((NAME, hi + 0.01), (NAME, step(NAME, 1.5)), ("collector.floor_seconds", 120),
                        ("selfmod.max_step", 0.5), ("lucytop_claude", "hello")):
        with pytest.raises(ValueError):
            lucy_selfmod.apply(name, value, {"why": "test"})
    with pytest.raises(ValueError):                                    # only the owner or selfmod may write
        lucy_settings.set_value("lucytop.yaml:" + NAME, step(NAME, 0.5), by="lucy")
    for name in ("lucytop_claude", "lucy_control_claude", "meta_prompter", "lazy_agent"):
        with pytest.raises(ValueError):
            lucy_settings.set_prompt(name, lucy_config.prompt_layers(name)["effective"], by="selfmod")
    assert (overrides(), lucy_selfmod.read(NAME), rows("%")) == before   # refused: nothing changed
    # inside scope, range and step: accepted, as the owner path would store it
    value = step(NAME, 1.0)
    out = lucy_settings.set_value("lucytop.yaml:" + NAME, value, by="selfmod")
    assert out["effective"] == value and lucy_selfmod.read(NAME) == value
    # the owner keeps the ordinary path, any in-schema value
    lucy_settings.set_value("lucytop.yaml:" + NAME, 0.99)
    assert lucy_selfmod.read(NAME) == 0.99


def test_apply_versions_event_and_decided_action():
    prior = lucy_selfmod.read(NAME)
    value = step(NAME, -1.0)
    n = lucy_selfmod.apply(NAME, value, {"probe": 0.05, "note": f"saw {SECRET}"})
    assert n == 1 and lucy_selfmod.read(NAME) == value
    (kind, version, body), = rows()
    body = json.loads(body)
    assert kind == f"selfmod:{NAME}" and version == "1"
    assert body["value"] == value and body["prior_set"] is False and body["op"] == "promote"
    assert SECRET not in json.dumps(body)
    with lucy_store.connect() as db:
        events = [r["topic"] for r in db.execute("SELECT topic FROM events WHERE topic LIKE 'selfmod.%'")]
        action = db.execute("SELECT * FROM actions ORDER BY id DESC LIMIT 1").fetchone()
    assert events == ["selfmod.promoted"]
    assert action["state"] == "done" and action["decided_by"] == "selfmod" and "✓" in action["title"]
    assert SECRET not in action["payload"]
    assert lucy_selfmod.versions(NAME)[-1]["version"] == 1
    lucy_selfmod.revert(NAME, 1, by="owner")
    assert lucy_selfmod.read(NAME) == prior and "memory" not in overrides().get("lucytop.yaml", {})


def test_prompt_change_is_masked_before_it_is_stored():
    name = "memory_propose"
    text = prompt_text(name, f"Never echo tokens like {SECRET}.")
    n = lucy_selfmod.apply(name, text, {"why": "clarity"})
    stored = lucy_config.prompt_layers(name)["yours"]
    assert SECRET not in stored and "Never echo tokens like" in stored
    assert SECRET not in (lucy_config.data_dir()/"prompts"/f"{name}.md").read_text()
    for _, _, body in rows("%"):
        assert SECRET not in body
    lucy_selfmod.revert(name, n, by="owner")
    assert lucy_config.prompt_layers(name)["yours"] is None


def test_revert_refuses_when_changed_since():
    n = lucy_selfmod.apply(NAME, step(NAME, 0.5), {})
    lucy_settings.set_value("lucytop.yaml:" + NAME, 0.9)   # the owner changed it since
    with pytest.raises(ValueError):
        lucy_selfmod.revert(NAME, n, by="owner")
    assert lucy_selfmod.read(NAME) == 0.9


# Checkpoints and freeze ----------------------------------------------------------------------------------------------

def test_checkpoint_restore_all():
    others = ("mind.thresholds.fast.similar", "memory.reinforce")
    start = {k: lucy_selfmod.read(k) for k in (NAME, *others)}
    lucy_selfmod.checkpoint("start")
    lucy_selfmod.apply(NAME, step(NAME, 1.0), {})
    for k in others:
        lucy_selfmod.apply(k, step(k, -1.0), {})
    lucy_selfmod.apply("memory_coalesce", prompt_text("memory_coalesce", "Keep it short."), {})
    assert {k: lucy_selfmod.read(k) for k in start} != start
    before = rows("%")
    lucy_selfmod.restore("start", by="owner")
    assert {k: lucy_selfmod.read(k) for k in start} == start
    assert lucy_config.prompt_layers("memory_coalesce")["yours"] is None
    assert overrides().get("lucytop.yaml", {}).get("memory", {}) == {}
    assert len(rows("%")) > len(before)   # each restored name got a version
    # a multi-line prompt held by a checkpoint comes back byte for byte
    lucy_selfmod.apply("memory_coalesce", prompt_text("memory_coalesce", "Line one.\n\tLine two."), {})
    mid = lucy_config.prompt_layers("memory_coalesce")["yours"]
    lucy_selfmod.checkpoint("mid")
    lucy_selfmod.apply("memory_coalesce", prompt_text("memory_coalesce", "Other."), {})
    lucy_selfmod.restore("mid", by="owner")
    assert lucy_config.prompt_layers("memory_coalesce")["yours"] == mid
    # all or nothing: a checkpoint holding one value outside the code range restores none of them
    lucy_selfmod.apply(NAME, step(NAME, 1.0), {})
    lucy_selfmod.checkpoint("bad")
    with lucy_store.connect() as db, db:
        body = json.loads(db.execute("SELECT body FROM versions WHERE kind=? AND version='bad'",
                                     (lucy_selfmod.CHECKPOINT_KIND,)).fetchone()[0])
        body["tunables"]["mind.thresholds.fast.similar"] = 5.0
        db.execute("UPDATE versions SET body=? WHERE kind=? AND version='bad'", (json.dumps(body), lucy_selfmod.CHECKPOINT_KIND))
    lucy_selfmod.apply(NAME, step(NAME, 1.0), {})
    now, count = {k: lucy_selfmod.read(k) for k in start}, len(rows("%"))
    with pytest.raises(ValueError):
        lucy_selfmod.restore("bad", by="owner")
    assert {k: lucy_selfmod.read(k) for k in start} == now and len(rows("%")) == count
    with pytest.raises(ValueError):
        lucy_selfmod.restore("no such checkpoint", by="owner")


def test_checkpoint_every_promotions(settings):
    settings(**{"selfmod.checkpoint_every": 2})
    for share in (0.5, 0.5, 0.5):
        lucy_selfmod.apply(NAME, step(NAME, share), {})
    assert [c["label"] for c in lucy_selfmod.checkpoints()] == ["auto-2"]


def test_freeze_stops_promotion():
    n = lucy_selfmod.apply(NAME, step(NAME, 0.5), {})
    lucy_selfmod.freeze()
    assert lucy_config.get("selfmod.enabled") is False
    value = lucy_selfmod.read(NAME)
    with pytest.raises(ValueError):
        lucy_selfmod.apply(NAME, step(NAME, 0.5), {})
    with pytest.raises(ValueError):
        lucy_settings.set_value("lucytop.yaml:" + NAME, step(NAME, 0.5), by="selfmod")
    with pytest.raises(ValueError):
        lucy_selfmod.apply("memory_propose", prompt_text("memory_propose", "x"), {})
    assert lucy_selfmod.read(NAME) == value
    lucy_selfmod.revert(NAME, n, by="owner")   # going back still works while frozen
    assert "memory" not in overrides().get("lucytop.yaml", {})
    lucy_selfmod.unfreeze()
    assert lucy_config.get("selfmod.enabled") is True


# What the code reads; who may go back ---------------------------------------------------------------------------------

def _reader(name):
    """What the knowledge code itself calls to get name: per-space thresholds through memory.threshold/mind.threshold
    (the flat key only as fallback), memory weights through memory._cfg, mind weights through mind.setting."""
    import lucytop.knowledge.memory as lucy_memory
    import lucytop.knowledge.mind as lucy_mind
    parts = name.split(".")
    if parts[1] == "thresholds":
        return (lambda: lucy_memory.threshold(parts[3])) if parts[0] == "memory" else (lambda: lucy_mind.threshold(parts[3]))
    return (lambda: lucy_memory._cfg(parts[1])) if parts[0] == "memory" else (lambda: lucy_mind.setting(parts[1]))


def test_scope_tunables_are_what_the_code_reads():
    source = "\n".join(p.read_text(encoding="utf-8") for p in (lucy_config.ROOT/"src/lucytop/knowledge").glob("*.py")
                       if p.name != "selfmod.py")
    for name in lucy_selfmod.SCOPE["tunables"]:
        parts = name.split(".")
        assert name not in lucy_selfmod.FLAT_FALLBACKS
        if parts[1] == "thresholds":   # the per-space key the code reads, never its flat fallback
            assert parts[2] == "fast" and f'threshold("{parts[3]}"' in source, name
        else:                          # read where it is used
            assert f'_cfg("{parts[1]}")' in source or f'setting("{parts[1]}")' in source \
                or f'"{name}"' in source, name
        read = _reader(name)
        assert read() == lucy_selfmod.read(name)
        value = step(name, 1.0 if lucy_selfmod.read(name) < lucy_selfmod.SCOPE["tunables"][name][1] else -1.0)
        lucy_settings.set_value(f"lucytop.yaml:{name}", value, by="selfmod")
        assert read() == pytest.approx(value), name   # a self-applied change is what the code then uses
    # a flat fallback is outside the scope
    for flat in lucy_selfmod.FLAT_FALLBACKS:
        with pytest.raises(ValueError):
            lucy_settings.set_value(f"lucytop.yaml:{flat}", 0.7, by="selfmod")


def test_scope_keeps_spaces_and_models_out():
    for name in lucy_selfmod.SCOPE["tunables"]:
        for pattern in ("knowledge.spaces.*", "knowledge.embedder*", "llm.profiles.*", "llm.*", "*model*", "*embedder*",
                        "*spaces*"):
            assert not fnmatch.fnmatchcase(name, pattern), (name, pattern)
    for pattern in ("knowledge.spaces.*", "knowledge.embedder", "llm.profiles.*"):
        assert pattern in lucy_selfmod.PROTECTED_KEYS


def test_going_back_is_owner_only():
    n = lucy_selfmod.apply(NAME, step(NAME, 0.5), {})
    lucy_selfmod.checkpoint("c")
    state = (overrides(), rows("%"))
    for who in (None, "selfmod", "lucy", "luke", "lucy-prompt", "task", "model", "librarian", "chain"):
        with pytest.raises((ValueError, TypeError)):
            lucy_selfmod.revert(NAME, n, **({} if who is None else {"by": who}))
        with pytest.raises((ValueError, TypeError)):
            lucy_selfmod.restore("c", **({} if who is None else {"by": who}))
        with pytest.raises((ValueError, TypeError)):
            lucy_settings.selfmod_restore({NAME: None}, {}, "x", **({} if who is None else {"by": who}))
    assert (overrides(), rows("%")) == state
    # no model, voice or task can reach it: no MCP tool, catalog tool or task tool names self-modification
    import lucytop.llm.tools as lucy_tools
    import lucytop.lucy.mcp as lucy_mcp
    names = [fn.__name__ for fn in lucy_mcp.TOOLS] + [fn.__name__ for fn in lucy_mcp.task_tools((), "r")] \
        + list(lucy_tools.CATALOG)
    assert not [n for n in names if any(w in n for w in ("selfmod", "revert", "restore", "checkpoint", "freeze"))]
    for door in lucy_selfmod.OWNER_DOORS:
        assert door not in ("lucy-prompt", "task", "selfmod")
