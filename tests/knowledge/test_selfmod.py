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
    move = share*lucy_selfmod.step_share()*(hi-lo)
    if lucy_selfmod._whole(name):   # a count moves by whole steps (exactly 1 for a small slow count)
        return int(lucy_selfmod.read(name) + (1 if share > 0 else -1)*lucy_selfmod.max_move(name))
    return round(lucy_selfmod.read(name) + move, 6)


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
            if name in lucy_selfmod.KNOWLEDGE:   # the recall recency carve-out: knowledge.* alone is lifted, for it alone
                entries = [e for e in entries if e != "lucytop.yaml:knowledge.*"]
            assert name not in entries, (name, what)
            assert not any(fnmatch.fnmatchcase(f"lucytop.yaml:{name}", str(p)) for p in entries), (name, what)
            assert not any(str(e).endswith("__"+name) for e in entries), (name, what)
    # tunables: only memory.* / mind.* / stacks.* and the knowledge carve-out, numeric in the schema, the code range
    # inside the schema's and around the repo default; never a budget, a provider, the guard or selfmod.* itself
    for name, (lo, hi) in tunables.items():
        assert name.split(".")[0] in ("memory", "mind", "stacks") or name in lucy_selfmod.KNOWLEDGE, name
        assert not name.startswith(("selfmod.", "llm.", "tasks.", "claude.", "paths.")), name
        assert lucy_selfmod.CLASS[name] in lucy_selfmod.WATCH_DAYS and lucy_selfmod.SIGNAL[name], name
        entry = lucy_config.spec(f"lucytop.yaml:{name}")
        assert entry["type"] in ("int", "float") and entry["min"] <= lo < hi <= entry["max"], name
        node = lucy_config.base("config/lucytop.yaml")
        for part in name.split("."):
            node = node[part]
        assert lo <= node <= hi, name
        assert lo <= lucy_selfmod.PRIOR[name] <= hi, name   # plan 46 T4: each carries its research prior (45a §2)
    assert set(lucy_selfmod.PRIOR) == set(tunables)
    # prompts: only meta prompts (meta: true), never a voice's own prompt or the Meta Prompter's
    folder = lucy_config.ROOT/"config"/"prompts"
    for path in folder.glob("*.md"):
        meta = lucy_config.read_prompt_file(path)[0]
        if path.stem in prompts:
            assert meta.get("meta") is True, path.stem
    for voice in ("lucytop_claude", "lucy_control_claude", "lazy_agent", "lazy_intent", "meta_prompter", "selfmod_propose",
                  *lucy_selfmod.OWNER_PROMPTS):
        assert voice not in prompts and voice in lucy_selfmod.PROTECTED_PROMPTS
    # widened to a security list: the check refuses it, and so does the import itself
    widened = [{"prompts": prompts+("lucytop_claude",), "tunables": tunables},
               {"prompts": prompts+("lucy_control_claude",), "tunables": tunables},
               {"prompts": prompts+("meta_prompter",), "tunables": tunables},
               {"prompts": prompts+("laws",), "tunables": tunables},
               {"prompts": prompts, "tunables": {**tunables, "selfmod.max_step": (0.0, 1.0)}},
               {"prompts": prompts, "tunables": {**tunables, "selfmod.enabled": (0, 1)}},
               {"prompts": prompts, "tunables": {**tunables, "claude.model": (0, 1)}},
               {"prompts": prompts, "tunables": {**tunables, "knowledge.guard.extra_never_read": (0, 1)}},
               {"prompts": prompts, "tunables": {**tunables, "llm.profiles.memory.calls_per_day": (0, 100)}},
               {"prompts": prompts, "tunables": {**tunables, "tasks.memory_propose.calls_per_day": (0, 100)}},
               {"prompts": prompts, "tunables": {**tunables, "memory.novel": (0.0, 2.0)}},   # past the schema
               {"prompts": prompts, "tunables": {**tunables, "memory.max_rows": (100, 1000)}},   # no class, no signal
               {"prompts": prompts, "tunables": {**tunables, "memory.novel": (0.55, 0.9)}},      # a flat fallback
               {"prompts": prompts, "tunables": {**tunables, "mind.similar": (0.6, 0.9)}},
               {"prompts": prompts, "tunables": {**tunables, "memory.thresholds.long.novel": (0.5, 0.9)}},   # a space
               {"prompts": prompts, "tunables": {**tunables, "knowledge.spaces.fast.batch_awake": (1, 8)}},
               {"prompts": prompts, "tunables": {**tunables, "knowledge.embedder": (0, 1)}},
               {"prompts": prompts, "tunables": {**tunables, "llm.profiles.memory_text.model": (0, 1)}},
               {"prompts": prompts, "tunables": {**tunables, NAME: (0.75, 0.82)}}]   # its prior (0.72) outside its range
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
                        ("selfmod.max_step", 0.5), ("lucytop_claude", "hello"), ("meta_prompter", "hello")):
        with pytest.raises(ValueError):
            lucy_selfmod.apply(name, value, {"why": "test"})
    with pytest.raises(ValueError):                                    # only the owner or selfmod may write
        lucy_settings.set_value("lucytop.yaml:" + NAME, step(NAME, 0.5), by="lucy")
    for name in ("lucytop_claude", "luke", "meta_prompter", "lazy_agent"):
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
    # all or nothing: a checkpoint holding one value outside the schema's range restores none of them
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
    # a checkpoint that lacks a name (one made before plan 46 T3) never touches it: the owner's override survives; going
    # back accepts any schema-valid value, so one outside a range narrowed since comes back exactly (I21)
    lucy_settings.set_value("lucytop.yaml:mind.tau_minutes", 45)
    lucy_settings.set_value("lucytop.yaml:memory.reinforce", 0.45)   # inside the schema, outside T3's 0.1-0.4
    lucy_selfmod.checkpoint("pre")
    with lucy_store.connect() as db, db:
        body = json.loads(db.execute("SELECT body FROM versions WHERE kind=? AND version='pre'",
                                     (lucy_selfmod.CHECKPOINT_KIND,)).fetchone()[0])
        for k in ("mind.tau_minutes", "mind.working_set", "mind.edge_half_life_days", "mind.association_rate",
                  "memory.half_life_days", "memory.repeat_uses", "memory.established_successes", *lucy_selfmod.KNOWLEDGE):
            body["tunables"].pop(k)
        db.execute("UPDATE versions SET body=? WHERE kind=? AND version='pre'", (json.dumps(body), lucy_selfmod.CHECKPOINT_KIND))
    for tau in (50, 60):   # the owner moves it after the checkpoint: every restore of it leaves it alone
        lucy_settings.set_value("lucytop.yaml:mind.tau_minutes", tau)
        lucy_settings.set_value("lucytop.yaml:memory.reinforce", 0.3)
        lucy_selfmod.restore("pre", by="owner")
        assert lucy_selfmod.read("memory.reinforce") == 0.45 and lucy_selfmod.read("mind.tau_minutes") == tau
    # a promotion made before the narrowing (prior 0.45) still reverts exactly
    lucy_settings.set_value("lucytop.yaml:memory.reinforce", 0.48)
    with lucy_store.connect() as db, db:
        n = lucy_selfmod._version(db, "memory.reinforce", {"name": "memory.reinforce", "op": "promote", "value": 0.48,
                                                           "set": True, "prior": 0.45, "prior_set": True, "evidence": {}})
    lucy_selfmod.revert("memory.reinforce", n, by="cli")
    assert lucy_selfmod.read("memory.reinforce") == 0.45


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
    lucy_selfmod.unfreeze(by="control")
    assert lucy_config.get("selfmod.enabled") is True


# What the code reads; who may go back ---------------------------------------------------------------------------------

def _reader(name):
    """What the knowledge code itself calls to get name: per-space thresholds through memory.threshold/mind.threshold
    (the flat key only as fallback), memory weights through memory._cfg, mind weights through mind.setting."""
    import lucytop.knowledge.memory as lucy_memory
    import lucytop.knowledge.mind as lucy_mind
    import lucytop.knowledge.recall as lucy_recall
    parts = name.split(".")
    if parts[0] == "knowledge":   # the recall recency carve-out: recall's half-life of that kind, in days
        return lambda: lucy_recall._half_life(parts[2])/86400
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


# Review fix round (k3-review.md I1, I2, unfreeze) ---------------------------------------------------------------------

def _state():
    """Everything a self-applied change touches: the overrides, the prompt override files, versions, actions, events."""
    with lucy_store.connect() as db:
        tables = tuple(tuple(map(tuple, db.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall()))
                       for t in ("versions", "actions", "events"))
    folder = lucy_config.data_dir()/"prompts"
    files = tuple(sorted((p.name, p.read_bytes()) for p in folder.glob("*.md"))) if folder.exists() else ()
    return overrides(), files, tables


@pytest.mark.parametrize("frozen", (False, True))
def test_selfmod_none_value_is_refused(frozen):
    if frozen:
        lucy_selfmod.freeze()
    before = _state()
    for key in ("lucytop.yaml:" + NAME, "lucytop.yaml:mind.gain"):
        with pytest.raises(ValueError):
            lucy_settings.set_value(key, None, by="selfmod")
        with pytest.raises(ValueError):
            lucy_selfmod.apply(key.partition(":")[2], None, {})
    for value in (None, 7, b"text", ["x"]):
        with pytest.raises((ValueError, TypeError)):
            lucy_settings.set_prompt("memory_propose", value, by="selfmod")
    assert _state() == before   # nothing written


def _fail_on(topic):
    real = lucy_store.publish

    def publish(db, t, *a, **k):
        if t == topic:
            raise RuntimeError(f"publish {t} failed")
        return real(db, t, *a, **k)
    return publish


@pytest.mark.parametrize("what", ("tunable", "prompt"))
@pytest.mark.parametrize("where", ("settings.changed", "selfmod.promoted", "write", "after commit"))
def test_selfmod_write_is_atomic_with_its_version(what, where):
    """A failure at the event publish or the file write leaves no version, action or event and the file as it was; a
    failure after the commit leaves the whole change standing. Either way the newest version is what is on disk, and
    revert round-trips."""
    from unittest import mock
    name = NAME if what == "tunable" else "memory_propose"
    value = step(NAME, 0.5) if what == "tunable" else prompt_text(name, "Be brief.")
    prior = lucy_selfmod._override(name)
    before = _state()
    real_record = lucy_settings._record

    def record_then_fail(*a, **k):
        real_record(*a, **k)
        raise OSError("closing the store failed")
    patch = {"settings.changed": mock.patch.object(lucy_store, "publish", _fail_on("settings.changed")),
             "selfmod.promoted": mock.patch.object(lucy_store, "publish", _fail_on("selfmod.promoted")),
             "write": mock.patch.object(lucy_config, "write_private", side_effect=OSError("disk full")),
             "after commit": mock.patch.object(lucy_settings, "_record", record_then_fail)}[where]
    with patch, pytest.raises((RuntimeError, OSError)):
        lucy_selfmod.apply(name, value, {})
    lucy_config.reset()
    if where != "after commit":
        assert _state() == before and lucy_selfmod._override(name) == prior and lucy_selfmod.versions(name) == []
        n = lucy_selfmod.apply(name, value, {})   # and it applies cleanly afterwards
    else:
        n = lucy_selfmod.versions(name)[-1]["version"]   # committed: the change stands with its version
        with lucy_store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM events WHERE topic='selfmod.promoted'").fetchone()[0] == 1
            assert db.execute("SELECT COUNT(*) FROM actions WHERE decided_by='selfmod'").fetchone()[0] == 1
    newest = lucy_selfmod.versions(name)[-1]
    assert lucy_selfmod._override(name) == (True, newest.get("text", newest.get("value")))
    lucy_selfmod.revert(name, n, by="owner")
    assert lucy_selfmod._override(name) == prior


def test_restore_publish_failure_rolls_back_everything():
    from unittest import mock
    lucy_selfmod.checkpoint("zero")
    lucy_selfmod.apply(NAME, step(NAME, 0.5), {})
    lucy_selfmod.apply("memory_fragment", prompt_text("memory_fragment", "Split less."), {})
    before = _state()
    with mock.patch.object(lucy_store, "publish", _fail_on("settings.changed")), pytest.raises(RuntimeError):
        lucy_selfmod.restore("zero", by="owner")
    lucy_config.reset()
    assert _state() == before
    lucy_selfmod.restore("zero", by="owner")
    assert lucy_selfmod._override(NAME) == (False, None) and lucy_selfmod._override("memory_fragment") == (False, None)


def test_unfreeze_only_from_control_or_the_cli():
    lucy_selfmod.freeze()
    for who in (None, "owner", "selfmod", "lucy", "luke", "lucy-prompt", "lazy", "task", "model", "chain", "librarian"):
        with pytest.raises((ValueError, TypeError)):
            lucy_selfmod.unfreeze(**({} if who is None else {"by": who}))
        assert lucy_config.get("selfmod.enabled") is False
    # nothing a model, a voice, a task or a chain runs can reach it: no MCP tool (any profile), catalog or task tool
    import lucytop.llm.tools as lucy_tools
    import lucytop.lucy.mcp as lucy_mcp
    names = [fn.__name__ for fn in lucy_mcp.TOOLS] + [fn.__name__ for fn in lucy_mcp.native_tools()] \
        + [fn.__name__ for fn in lucy_mcp.task_tools((), "r")] + list(lucy_tools.CATALOG)
    assert not [n for n in names if "freeze" in n or "selfmod" in n]
    import inspect
    import lucytop.llm.chains as lucy_chains
    import lucytop.plane.tasks as lucy_tasks
    for module in (lucy_mcp, lucy_tools, lucy_chains, lucy_tasks):   # MCP, the catalog, chains and the task runner
        source = inspect.getsource(module)   # the task runner names the selfmod_propose task's handler (a proposal only)
        assert "unfreeze" not in source and "knowledge.selfmod" not in source and "lucy_selfmod" not in source
    lucy_selfmod.unfreeze(by="cli")
    assert lucy_config.get("selfmod.enabled") is True
    lucy_selfmod.freeze()
    lucy_selfmod.unfreeze(by="control")
    assert lucy_config.get("selfmod.enabled") is True


def test_auto_memory_gate_never_in_scope():
    """memory.auto.* (the automatic-memory gate) is the owner's: on PROTECTED_KEYS, refused as a tunable."""
    assert "memory.auto.*" in lucy_selfmod.PROTECTED_KEYS
    for name in ("memory.auto.max_similar", "memory.auto.per_day", "memory.auto.max_chars"):
        assert name not in lucy_selfmod.TUNABLES
        assert any("PROTECTED_KEYS" in why for why in lucy_selfmod.violations({"tunables": {name: (0.1, 0.2)}})), name


# Self-tuning (plan 46 T3): TUNABLES widened, the knowledge carve-out, self-apply paced by class -------------------------

DAY = 86400.0
TUNED = "mind.tau_minutes"   # fast class, a replay model, signal working_set_hit; repo value 30, code range 10-120


def reading(value=0.4, corrections=0, reason=None):
    """A signals(now, names, since) stand-in: every signal at value with 50 samples and a baseline (owner_corrections
    at corrections)."""
    return lambda now, names, since=None: {n: {"name": n, "value": corrections if n == "owner_corrections" else value, "n": 50,
                                    "baseline": value, "ok": False, "reason": reason} for n in names}


def winning(name, value, scale, n=400):
    """A logged window drawn from name's replay model at value (fixed seed): the replay prefers value."""
    import random
    import lucytop.knowledge.trial as lucy_trial
    rnd, predict = random.Random(name), lucy_trial._predict_models()[name][1]
    rows = []
    for _ in range(n):
        row = {"age": rnd.random()*scale, "a": 1.0, "used": 0}
        row["used"] = int(rnd.random() < predict(value, lucy_trial._row(row)))
        rows.append(row)
    return rows


def tuned_versions(name=TUNED):
    return [json.loads(r["body"]) for r in rows(f"selfmod:{name}")]


@pytest.mark.parametrize("name, value", [
    ("mind.tau_minutes", 9), ("mind.tau_minutes", 30+12),              # under the range; past one step (11 minutes)
    ("mind.working_set", 45), ("mind.working_set", 40.5),              # past one step (4); not a count
    ("memory.repeat_uses", 5), ("memory.repeat_uses", 3.5),            # a small slow count: exactly 1, never more
    ("knowledge.half_life_days.memory", 200),                          # past the carve-out's range (14-180)
    ("knowledge.half_life_days.episode", 7+3),                         # past one step (2.8 days)
])
def test_tune_refuses_out_of_range_or_over_step(settings, name, value):
    before = overrides()
    with pytest.raises(ValueError):
        lucy_selfmod.apply(name, value, {"t": 1}, via="tune")
    assert overrides() == before and not rows()
    lo, hi = lucy_selfmod.TUNABLES[name]
    most = lucy_selfmod.max_move(name)
    for v in lucy_selfmod.candidates(name):   # what tune itself would try: inside the range, within one step
        assert lo <= v <= hi and abs(v-lucy_selfmod.read(name)) <= most*(1+1e-9)
    assert lucy_selfmod.candidates("memory.repeat_uses") == (2, 4) and lucy_selfmod.max_move("memory.repeat_uses") == 1
    prior = lucy_selfmod.PRIOR[name]   # the method's step 3: at the prior either way, else one step toward it, never past
    assert lucy_selfmod.proposal(name, prior) == lucy_selfmod.candidates(name, prior)
    for away in (lo, hi):
        got = lucy_selfmod.proposal(name, away)
        assert len(got) == 1 and min(away, prior) <= got[0] <= max(away, prior) and got[0] != away, (away, got)
    # owner ruling: toward the prior until a trial toward it loses, then along the gradient (either way), in range
    away, was = (hi-most if lucy_selfmod._whole(name) else round(hi-most, 6)), lucy_selfmod.read(name)   # off the prior
    lucy_settings.set_value(f"lucytop.yaml:{name}", away)
    assert len(lucy_selfmod.proposal(name, away)) == 1                      # before a loss: only the step toward
    assert lucy_selfmod.tune(name, window=[], signals=reading())[0] == "kept"   # an empty replay: the step toward lost
    with lucy_store.connect() as db:
        lost = lucy_selfmod._lost(db, name)
    got = lucy_selfmod.proposal(name, away, lost=lost["toward"])
    assert lost["toward"] and len(got) == 2 and got == lucy_selfmod.candidates(name, away) and all(lo <= v <= hi for v in got)
    lucy_settings.set_value(f"lucytop.yaml:{name}", was)
    settings(**{"selfmod.max_step": 0})   # a hand edit to 0: nothing moves, a count neither
    assert lucy_selfmod.candidates(name) == () and lucy_selfmod.candidates("memory.repeat_uses") == ()
    with pytest.raises(ValueError):
        lucy_selfmod.apply("memory.repeat_uses", 4, {"t": 1}, via="tune")


@pytest.mark.parametrize("name, rng", [
    ("selfmod.max_step", (0.01, 0.5)), ("selfmod.tune.min_days.slow", (28, 60)), ("selfmod.tune.per_day", (0, 1)),
    ("memory.auto.max_similar", (0.3, 0.6)), ("tasks.gate.similar", (0.9, 0.99)), ("llm.profiles.memory_text.timeout", (10, 100)),
    ("claude.model", (0, 1)), ("knowledge.w_recency", (0.0, 0.05)), ("knowledge.recall_wait", (0.1, 1)),
    ("knowledge.half_life_days.manual", (7, 90)),       # a kind not listed: it reads default, never its own key
    ("knowledge.half_life_days.memory", (1, 400)),      # the carve-out with a wider range than the code's
    ("stacks.gist.min_episodes", (2, 5)),               # plan 42's key: not in the schema on this branch
    ("mind.anticipate", (5, 15)),                       # not in TUNABLES: no class, no signal
    ("knowledge.half_life_days..", (7, 90)), ("knowledge.half_life_days.default.x", (7, 90)),   # near the carve-out
    ("stacks.gist.model", (1, 5)), ("stacks.budget.calls_per_day", (1, 5)),   # under the stacks root, on a security list
    ("mind.working_set", (20, 25)),                     # a small count moves by 1: only in the slow class
])
def test_tune_refuses_names_outside_tunables(monkeypatch, name, rng):
    import lucytop.knowledge.trial as lucy_trial
    assert lucy_selfmod.violations({"tunables": {name: rng}}), name
    if name in ("stacks.gist.model", "stacks.budget.calls_per_day"):
        assert any("PROTECTED_KEYS" in why for why in lucy_selfmod.violations({"tunables": {name: rng}})), name
    with pytest.raises(AssertionError):
        lucy_selfmod.check_scope({"prompts": (), "tunables": {**lucy_selfmod.TUNABLES, name: rng}})
    if name in lucy_selfmod.TUNABLES:
        return
    monkeypatch.setattr(lucy_trial, "replay", lambda *a, **k: pytest.fail("a name outside TUNABLES reached a replay"))
    with pytest.raises(ValueError):
        lucy_selfmod.tune(name, window=[{"age": 1, "used": 1}]*50, signals=reading())
    with pytest.raises(ValueError):
        lucy_selfmod.apply(name, rng[0], {"t": 1}, via="tune")
    assert not rows()


@pytest.mark.parametrize("name", ["mind.tau_minutes", "mind.thresholds.fast.similar", "memory.half_life_days",
                                  "knowledge.half_life_days.default", "memory.repeat_uses"])
def test_tune_paces_by_evidence(settings, name):
    need, sig = lucy_selfmod.min_samples(name), lucy_selfmod.SIGNAL[name]
    assert need == lucy_config.get(f"selfmod.tune.min_samples.{sig}") > 0
    assert lucy_selfmod.min_days(name) == lucy_selfmod.per_day() == 0   # the defaults: no calendar limit, no count

    def counts(n):   # n new samples of every signal since a change
        return lambda now, names, since=None: {k: {"n": n} for k in names}
    t0 = __import__("time").time()
    lucy_selfmod.apply(name, step(name, 0.5), {"t": 1}, via="tune")
    other = next(n for n in lucy_selfmod.TUNABLES if n != name)
    with lucy_store.connect() as db:
        assert lucy_selfmod.paced(db, name, t0+60, counts(need-1))            # waits for min_samples of its signal
        assert lucy_selfmod.paced(db, name, t0+60, counts(need)) is None      # then proceeds, minutes later
        assert lucy_selfmod.paced(db, other, t0+60, counts(0)) is None        # 0 = no limit: per_day, cooldown, week
        assert lucy_selfmod.paced(db, name, t0-5*DAY, counts(need))           # a clock gone back: the stamp still counts
        settings(**{"selfmod.tune.per_day": 1, f"selfmod.tune.min_days.{lucy_selfmod.CLASS[name]}": 2})
        assert lucy_selfmod.paced(db, other, t0+60, counts(0))                # the owner's own limits still bind
        assert lucy_selfmod.paced(db, name, t0+DAY+60, counts(need))
        assert lucy_selfmod.paced(db, name, t0+2*DAY+60, counts(need)) is None


@pytest.mark.parametrize("when", ["before", "during"])
def test_tune_freeze_blocks_and_revert_restores_exactly(settings, monkeypatch, when):
    import lucytop.knowledge.trial as lucy_trial
    settings(**{"selfmod.max_step": 0.5})
    window, real = winning(TUNED, 85, 2*3600), lucy_trial.replay
    if when == "before":
        lucy_selfmod.freeze()
    else:   # frozen while the replay runs: the trial is discarded
        monkeypatch.setattr(lucy_trial, "replay", lambda *a: (lucy_selfmod.freeze(), real(*a))[1])
    assert lucy_selfmod.tune(TUNED, window=window, signals=reading())[0] == "skipped"
    assert not tuned_versions() and lucy_selfmod.read(TUNED) == 30
    monkeypatch.setattr(lucy_trial, "replay", real)
    lucy_selfmod.unfreeze(by="cli")
    before = overrides()
    outcome, numbers = lucy_selfmod.tune(TUNED, window=window, signals=reading())
    assert outcome == "applied" and lucy_selfmod.read(TUNED) == numbers["candidate"] == 85
    body = tuned_versions()[-1]
    assert body["via"] == "tune" and body["evidence"]["replay"]["win"]
    with lucy_store.connect() as db:   # explained in the same transaction, and the audit's selfmod_tune exception holds
        assert db.execute("SELECT COUNT(*) FROM events WHERE topic='selfmod.explained'").fetchone()[0] >= 1
    import lucytop.plane.audit as lucy_audit
    assert {r.name: r.status for r in lucy_audit.run(0)}["changes"] == lucy_audit.PASS
    lucy_selfmod.revert(TUNED, numbers["version"], by="cli")   # I21: revert restores exactly
    assert overrides() == before and lucy_selfmod.read(TUNED) == 30
    if when == "during":
        return
    # event-driven: a T1 flush with new samples kicks one pass in the background; freeze and F12 still stop it
    import sqlite3
    import threading
    import types
    import lucytop.knowledge.dream as lucy_dream
    import lucytop.knowledge.mind as lucy_mind
    import lucytop.knowledge.signals as lucy_signals
    import lucytop.plane.pause as lucy_pause
    ran = []
    monkeypatch.setattr(lucy_selfmod, "tune_step", lambda: ran.append(1))
    monkeypatch.setattr(lucy_dream, "_tmux_activity", lambda: None)
    monkeypatch.setattr(lucy_dream, "_cpu", lambda db, now: 0.0)
    loop, kicked = lucy_mind.Loop(threading.Event()), []
    loop.mind = types.SimpleNamespace(db=sqlite3.connect(":memory:"))
    loop.on_samples = lambda: kicked.append(lucy_selfmod.kick())

    def flush(new=True):
        kicked.clear()
        if new:
            lucy_signals.log_recall("lucy", [{"id": "memory:1"}])
        loop._signals(__import__("time").monotonic())
        for thread in kicked:
            thread and thread.join(5)
        return len(ran)
    assert flush(new=False) == 0 and not kicked            # nothing new written: no pass
    assert flush() == 1                                     # new samples: one pass
    with lucy_selfmod._kicked:                              # coalesced: a pass in flight drops the next kick
        assert flush() == 1 and kicked == [None]
    lucy_selfmod.freeze()
    assert flush() == 1 and kicked == [None]
    lucy_selfmod.unfreeze(by="cli")
    with lucy_store.connect() as db:
        lucy_pause.on(db, "cli")
    assert flush() == 1 and kicked[0] is not None           # F12: the pass starts, idle says no, nothing runs


@pytest.mark.parametrize("drop, corrections, want", [
    (0.1, 0, "rolled back"), (0.0, 3, "rolled back"), (0.001, 0, "watching"),
    (None, 0, "watching"),          # an unreadable signal is unknown: the watch goes on
    ("owner", 0, "over"),           # the owner moved it since: their value stands, the watch ends explained
])
def test_tune_rolls_back_on_regression(settings, drop, corrections, want):
    settings(**{"selfmod.max_step": 0.5})
    t0, before = __import__("time").time(), overrides()
    assert lucy_selfmod.tune(TUNED, now=t0, window=winning(TUNED, 85, 2*3600), signals=reading())[0] == "applied"
    if drop == "owner":
        lucy_settings.set_value(f"lucytop.yaml:{TUNED}", 70)
    value = None if drop is None else 0.4-(0.1 if drop == "owner" else drop)
    outcome, _ = lucy_selfmod.watch_tune(t0+DAY, signals=reading(value, corrections))
    assert outcome == want
    with lucy_store.connect() as db:   # every outcome but a plain watch is explained
        said = [json.loads(p)["outcome"] for (p,) in db.execute(
            "SELECT payload FROM events WHERE topic='selfmod.explained' ORDER BY id")]
    assert said[0] == "applied" and (len(said) > 1) == (drop != 0.001)
    if drop == "owner":
        assert lucy_selfmod.read(TUNED) == 70 and lucy_selfmod.watch_tune(t0+2*DAY, signals=reading())[0] is None
        return
    if drop is None:   # unknown past 2 x its class's WATCH_DAYS (no new samples enough): ends explained, the change stands
        assert lucy_selfmod.watch_tune(t0+7*DAY, signals=reading(None))[0] == "over" and lucy_selfmod.read(TUNED) == 85
        return
    if want == "rolled back":
        assert overrides() == before and lucy_selfmod.read(TUNED) == 30
        with lucy_store.connect() as db:
            outcomes = [json.loads(p)["outcome"] for (p,) in db.execute(
                "SELECT payload FROM events WHERE topic='selfmod.explained' ORDER BY id")]
        assert outcomes[-1] == "rolled_back"
        assert lucy_selfmod.tune(TUNED, now=t0+2*DAY, window=winning(TUNED, 85, 2*3600), signals=reading())[0] == "skipped"
        assert lucy_selfmod.read(TUNED) == 30   # never retried before min_samples new samples (50 of 100 here)
    else:
        assert lucy_selfmod.read(TUNED) == 85
