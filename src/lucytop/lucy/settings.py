"""Personal overrides: what the owner may change (config/schema.yaml), how a change is validated, written,
versioned and undone. Overrides are values only and live in <data folder>/settings.yaml; nothing here writes
to the repo's config/. Prompt text is data: it is only ever substituted into a template."""
import copy
import json
import os
import string
import time

import yaml

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

MAX_PROMPT_CHARS = 20000
# plan 42: Initiative and Stacks settings are the owner's: never changed from a voice's server (LUCY_PANE set) nor
# through a draft (a voice's proposal route); Control and the CLI still change them. So are the backups' (fewer deletes some).
OWNER_ONLY = ("lucytop.yaml:initiative.*", "lucytop.yaml:stacks.*", "lucytop.yaml:backup.*", "lucytop.yaml:models.server_bases")
OWNER_ONLY_REFUSAL = "owner-only — change it in Lucy Control"


def owner_only(key) -> bool:
    import fnmatch
    return str(key).startswith("lucytop.yaml:session.") or any(fnmatch.fnmatchcase(str(key), pattern) for pattern in OWNER_ONLY)


def voice_door() -> bool:
    """True inside a voice's MCP server (LUCY_PANE is set at its launch): its setting calls and approvals."""
    return bool(os.environ.get("LUCY_PANE"))


def owner_only_changed(name, mine):
    """The owner-only keys a whole-file overrides tree (check_file) changes against the current overrides."""
    stop = lucy_config.whole(name)
    now = dict(lucy_config.leaves(_current().get(name) or {}, stop=stop))
    got = dict(lucy_config.leaves(mine or {}, stop=stop))
    return sorted(f"{name}:{d}" for d in set(now) | set(got) if now.get(d) != got.get(d) and owner_only(f"{name}:{d}"))


def check_owner_only(kind, target, text):
    """A draft's refusal (ValueError) when it would change an owner-only setting."""
    if kind == "setting" and owner_only(target):
        raise ValueError(f"{target}: {OWNER_ONLY_REFUSAL}")
    if kind == "file" and isinstance(target, str) and not _init(target) and not _narratives(target):
        keys = owner_only_changed(target, check_file(target, text))
        if keys:
            raise ValueError(f"{', '.join(keys[:3])}: {OWNER_ONLY_REFUSAL}")


def schema():
    """config/schema.yaml: {"<relpath>:<dotted.path>": {type, min?, max?, choices?, desc, apply}}."""
    return lucy_config.schema()


def spec(key):
    """The schema entry that covers key, or None (not editable). Denied keys are never covered."""
    return lucy_config.spec(key) if isinstance(key, str) and ":" in key else None


def _split(key):
    relpath, _, dotted = key.partition(":")
    return relpath, dotted


def _lookup(tree, dotted):
    node = tree
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def file_names():
    """The config files the owner may override: lucytop.yaml and each data/*.yaml (never schema.yaml or prompts)."""
    config = lucy_config.ROOT/"config"
    return sorted(p.relative_to(config).as_posix() for pattern in ("*.yaml", "data/*.yaml") for p in config.glob(pattern)
                  if p.name != "schema.yaml")


def entries():
    """Every leaf of every config file: {key, file, path, default, yours, effective, editable, desc, apply}, plus the
    schema's type, min, max and choices when it gives them.
    A strmap setting (a mapping replaced whole) is one row."""
    mine = lucy_config.overrides()
    rows = []
    for name in file_names():
        rel = f"config/{name}"
        effective = lucy_config.load(rel)
        for dotted, default in lucy_config.leaves(lucy_config.base(rel), stop=lucy_config.whole(name)):
            key = f"{name}:{dotted}"
            entry = spec(key)
            yours = _lookup(mine.get(name, {}), dotted) if entry else None
            rows.append({"key": key, "file": name, "path": dotted, "default": default, "yours": yours,
                         "effective": _lookup(effective, dotted), "editable": entry is not None,
                         "desc": entry["desc"] if entry else "", "apply": entry["apply"] if entry else "",
                         **{f: entry[f] for f in ("type", "min", "max", "choices") if entry and f in entry}})
    return rows


def _model_defaults(value):
    """models.defaults: each "<server> · <model>" value must parse into load options check_opts accepts, so a saved
    default can never make every later load of that model fail."""
    import lucytop.models.actions as lucy_model_actions
    import lucytop.models.servers as lucy_models
    for name, text in value.items():
        if " · " not in str(name):
            raise ValueError(f"{name}: a key is \"<server> · <model>\"")
        opts = lucy_model_actions.parse_defaults(text)
        if not opts or len(opts) != len(str(text).split()):
            raise ValueError(f"{name}: options are key=value words (num_ctx=8192 keep_alive=30m)")
        try:
            lucy_models.check_opts(opts)
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from None
    return value


CHECKS = {"lucytop.yaml:models.defaults": _model_defaults}   # values the schema type alone cannot check


def validate(key, value):
    entry = spec(key)
    if entry is None:
        raise ValueError("not editable")
    value = lucy_config.validate_value(entry, value)
    return CHECKS[key](value) if key in CHECKS else value


def _write(path, text):
    """Atomic, owner-only."""
    lucy_config.write_private(path, text)


def _store(overrides):
    _write(lucy_config.overrides_path(), yaml.safe_dump(overrides, allow_unicode=True, sort_keys=True))
    lucy_config.reset()


def _current():
    mine = lucy_config.overrides(fresh=True)  # never build on a stale view of a hand-edited file
    return copy.deepcopy(mine)


def _set_leaf(tree, dotted, value):
    parts = dotted.split(".")
    for part in parts[:-1]:
        tree = tree.setdefault(part, {})
    tree[parts[-1]] = value


def _drop_leaf(tree, dotted):
    parts = dotted.split(".")
    trail = [tree]
    for part in parts[:-1]:
        if not isinstance(trail[-1].get(part), dict):
            return False
        trail.append(trail[-1][part])
    if parts[-1] not in trail[-1]:
        return False
    del trail[-1][parts[-1]]
    for node, part in zip(reversed(trail[:-1]), reversed(parts[:-1])):  # prune emptied parents
        if not node[part]:
            del node[part]
    return True


def _src(by=None):
    """Who changed a setting: self-modification, else the owner, at a door (a voice's pane: the prompt they answered there)."""
    import lucytop.knowledge.selfmod as lucy_selfmod
    if by is not None and by not in lucy_selfmod.OWNER_DOORS:
        return "librarian:selfmod"
    return lucy_message.speaker("lucy-prompt" if os.environ.get("LUCY_PANE") else by or "control")


def _record(db, kind, body, text, topic, payload, keys=None, also=None, committed=None, by=None):
    """One versions row (the newest is the active one), one control journal row, one event.
    keys: for settings, the "<file>:<dotted>" keys this change touched, so undo reverts only those.
    also(db): more writes in the same transaction (guarded self-modification records its version there); then the event
    is published inside that transaction too, so the change's version, action and event commit together or not at all.
    committed: a dict marked {"done": True} the moment that transaction commits (a caller rolls its files back only
    before then)."""
    now = time.time()
    if kind.startswith("prompt:"):  # prompts keep their line breaks; a version that hit redaction is flagged and cannot be restored
        stored, redacted = lucy_store.mask_text(body)
        meta = json.dumps({"redacted": redacted})
    else:
        stored, meta = lucy_store.mask(body), (json.dumps({"keys": list(keys)}) if keys is not None else None)
    with db:
        db.execute("UPDATE versions SET active=0 WHERE kind=?", (kind,))
        db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,?,1,?)",
                   (kind, str(time.time_ns()), now, stored, meta))
        journal(db, text, at=now)
        if also is not None:
            also(db)
            lucy_store.publish(db, topic, "control", payload, commit=False, src=_src(by))
    if committed is not None:
        committed["done"] = True
    if also is None:
        lucy_store.publish(db, topic, "control", payload, src=_src(by))


def journal(db, text, kind="setting", at=None):
    """One masked control journal row (source "control", never switched off); the caller holds the transaction."""
    import lucytop.plane.journal as lucy_journal
    lucy_journal.record_now(db, "control", kind, text, at=at)


def _effective(key):
    relpath, dotted = _split(key)
    return _lookup(lucy_config.load(f"config/{relpath}"), dotted)


# Who may write through this module: the owner (None, through an owner door) or guarded self-modification ("selfmod",
# knowledge/selfmod.py), which is held to selfmod.SCOPE, its code ranges and selfmod.max_step. Nothing else.
WRITERS = (None, "selfmod")


def _writer(by):
    if by not in WRITERS:
        raise ValueError(f"unknown writer {by!r}: only the owner or self-modification (selfmod) may change settings")


def _selfmod_scope():
    import lucytop.knowledge.selfmod as lucy_selfmod
    return lucy_selfmod


def _selfmod_tunable(key, value, step):
    """The by="selfmod" gate for a setting: a SCOPE tunable, valid for the schema, inside its code range. A step (a
    promotion, step=True): only while selfmod.enabled, only a concrete value (never None: removing an override is going
    back, selfmod_restore's alone), from an in-range value and at most selfmod.max_step of the range away; every check
    runs, none returns early. Going back (step=False): None means no override, the repo default, and any schema-valid
    value is accepted (see below)."""
    sm = _selfmod_scope()
    relpath, name = _split(key) if isinstance(key, str) else (None, None)
    if relpath != "lucytop.yaml" or name not in sm.SCOPE["tunables"]:
        raise ValueError(f"{key}: outside self-modification's scope")
    if step and not sm.enabled():
        raise ValueError("self-modification is frozen (selfmod.enabled is false)")
    if value is None:
        if step:
            raise ValueError(f"{key}: a self-applied change needs a value (only the owner may go back to the default)")
        return None
    value = validate(key, value)   # the schema's range, always
    lo, hi = sm.SCOPE["tunables"][name]
    # The code range binds forward moves only. Going back (revert, restore, rollback: step=False) puts back a value that
    # stood before, which may lie outside a range narrowed since (plan 46 T3 narrowed them): any schema-valid value is
    # accepted then, so I21 (revert restores exactly) holds for versions and checkpoints made before the narrowing.
    if step and not lo <= value <= hi:
        raise ValueError(f"{key}: {value} is outside self-modification's range {lo}..{hi}")
    if step:
        current = sm.read(name)   # what the code uses (a per-space threshold's flat fallback applied)
        if isinstance(current, bool) or not isinstance(current, (int, float)) or not lo <= current <= hi:
            raise ValueError(f"{key}: the current value {current!r} is outside self-modification's range {lo}..{hi}")
        most = sm.max_move(name)   # max_step of the code range (a count: whole steps, or exactly 1; 0: nothing moves)
        if abs(value-current) > most*(1+1e-9)+1e-12:
            raise ValueError(f"{key}: a move of {abs(value-current):.6g} is past selfmod.max_step ({most:.6g})")
    return value


def _selfmod_prompt(name, step):
    sm = _selfmod_scope()
    if name not in sm.SCOPE["prompts"]:
        raise ValueError(f"prompt {name}: outside self-modification's scope")
    if step and not sm.enabled():
        raise ValueError("self-modification is frozen (selfmod.enabled is false)")


def set_value(key, value, by=None, also=None):
    """One setting. by="selfmod": only a selfmod.SCOPE tunable, in its code range, one step (_selfmod_tunable); also(db)
    joins the version's transaction, and a failed record puts settings.yaml back."""
    _writer(by)
    if voice_door() and owner_only(key):
        raise ValueError(f"{key}: {OWNER_ONLY_REFUSAL}")
    value = validate(key, value) if by is None else _selfmod_tunable(key, value, step=True)
    relpath, dotted = _split(key)
    current = _current()
    before = copy.deepcopy(current)
    _set_leaf(current.setdefault(relpath, {}), dotted, value)
    _store(current)
    committed = {}   # versions, action and event in: the change stands, whatever fails after that
    try:
        with lucy_store.connect() as db:
            _record(db, "settings", json.dumps(lucy_store.mask(current)), f"{key} = {value}" + (" (self-modification)" if by else ""),
                    "settings.changed", {"key": key, "value": value, **({"by": by} if by else {})}, [key], also=also,
                    committed=committed, by=by)
    except BaseException:
        if by is not None and not committed:
            _store(before)
        raise
    return {"key": key, "value": value, "effective": _effective(key)}


def move_key(old, new):
    """Move a personal override from a key that moved (lucy_config.MOVED_KEYS) to its new key, as one settings version
    (journaled; undo puts it back). A value already at new wins; a value new's schema refuses is dropped. False when
    there is nothing to move."""
    current = _current()
    value = _leaf(current, old)
    if value is _MISSING:
        return False
    snapshot = copy.deepcopy(current)
    relpath, dotted = _split(old)
    _drop_leaf(current[relpath], dotted)
    if not current[relpath]:
        del current[relpath]
    note = f"{old} moved to {new}"
    if _leaf(current, new) is not _MISSING:
        note = f"{old} dropped ({new} is already set)"
    else:
        try:
            value = validate(new, value)
            _set_leaf(current.setdefault(_split(new)[0], {}), _split(new)[1], value)
        except ValueError as exc:
            note = f"{old} dropped ({exc})"
    _store(current)
    with lucy_store.connect() as db:
        _snapshot(db, snapshot, [old])
        _record(db, "settings", json.dumps(lucy_store.mask(current)), note, "settings.changed", {"key": new, "moved_from": old}, [old, new])
    return True


def _snapshot(db, before, keys):
    """Before a move: when the active settings version does not hold the override being moved (it was written by hand),
    record the settings as they were, so undo of the move brings the override back."""
    row = db.execute("SELECT body FROM versions WHERE kind='settings' AND active=1 ORDER BY rowid DESC LIMIT 1").fetchone()
    try:
        active = json.loads(row["body"]) if row else {}
    except (TypeError, ValueError):
        active = {}
    stored = json.loads(json.dumps(lucy_store.mask(before)))
    if any(_leaf(active, k) != _leaf(stored, k) for k in keys):
        _record(db, "settings", json.dumps(lucy_store.mask(before)), "settings before moving " + ", ".join(keys),
                "settings.changed", {"key": "snapshot", "keys": keys}, keys)


def _carry_moved(name, current, mine):
    """A whole-file save of name keeps every not yet migrated override of a moved key (lucy_config.MOVED_KEYS): the
    file shows the new key at its default, so the old value is carried there unless the save set the new key itself.
    Returns the old keys carried (or dropped as invalid)."""
    out = []
    for old, new in lucy_config.MOVED_KEYS.items():
        value = _leaf(current, old)
        if _split(old)[0] != name or value is _MISSING:
            continue
        out.append(old)
        tree = {name: mine}
        if _leaf(tree, new) is _MISSING and _split(new)[0] == name:
            try:
                _set_leaf(mine, _split(new)[1], validate(new, value))
            except ValueError:
                pass
    return out


def reset(key):
    if spec(key) is None:
        raise ValueError("not editable")
    relpath, dotted = _split(key)
    current = _current()
    if relpath in current and _drop_leaf(current[relpath], dotted):
        if not current[relpath]:
            del current[relpath]
        _store(current)
        with lucy_store.connect() as db:
            _record(db, "settings", json.dumps(lucy_store.mask(current)), f"{key} reset to default", "settings.changed", {"key": key, "value": None}, [key])
    return {"key": key, "effective": _effective(key)}


_MISSING = object()


def _leaf(tree, key):
    """The value at "<file>:<dotted>" in an overrides tree, or _MISSING."""
    relpath, dotted = _split(key)
    node = tree.get(relpath, _MISSING) if isinstance(tree, dict) else _MISSING
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return _MISSING
        node = node[part]
    return node


def _changed_keys(before, after):
    """Keys that differ between two recorded versions: for versions recorded without their keys."""
    out = []
    for name in set(before) | set(after):
        stop = lucy_config.whole(name)
        a = dict(lucy_config.leaves(before.get(name) or {}, stop=stop)) if before.get(name) else {}
        b = dict(lucy_config.leaves(after.get(name) or {}, stop=stop)) if after.get(name) else {}
        out += [f"{name}:{k}" for k in set(a) | set(b) if a.get(k, _MISSING) != b.get(k, _MISSING)]
    return out


def undo():
    """Revert the last recorded settings change: only its key(s) go back to their previous values, applied to the
    current settings.yaml, so other hand edits stay on disk. None when there is nothing to undo. Refuses (ValueError)
    when one of those keys was edited by hand since the change, so a hand edit is never silently overwritten."""
    with lucy_store.connect() as db:
        rows = db.execute("SELECT rowid, body, metrics FROM versions WHERE kind='settings' ORDER BY rowid").fetchall()
        if not rows:
            return None
        last = json.loads(rows[-1]["body"])
        previous = json.loads(rows[-2]["body"]) if len(rows) > 1 else {}
        try:
            keys = json.loads(rows[-1]["metrics"] or "null")["keys"]
        except (TypeError, ValueError, KeyError):
            keys = _changed_keys(previous, last)
        restored = _current()
        on_disk = json.loads(lucy_store.mask(json.dumps(lucy_store.mask(restored))))  # masked as _record stores it
        if any(_leaf(on_disk, k) != _leaf(last, k) for k in keys):
            raise ValueError("settings.yaml was edited by hand since the last change; undo would overwrite it. "
                             "Edit it by hand, or reset single settings with r")
        for key in keys:
            relpath, dotted = _split(key)
            value = _leaf(previous, key)
            if value is _MISSING:
                if relpath in restored and _drop_leaf(restored[relpath], dotted) and not restored[relpath]:
                    del restored[relpath]
            else:
                _set_leaf(restored.setdefault(relpath, {}), dotted, copy.deepcopy(value))
        _store(restored)
        with db:
            db.execute("DELETE FROM versions WHERE rowid=?", (rows[-1]["rowid"],))
            if len(rows) > 1:
                db.execute("UPDATE versions SET active=1 WHERE rowid=?", (rows[-2]["rowid"],))
            journal(db, "settings undone")
        lucy_store.publish(db, "settings.changed", "control", {"key": "undo", "value": None}, src=_src())
    return {"overrides": restored}


def file_text(name):
    """The effective YAML of one config file (repo base merged with your overrides), for editing as a whole file; an
    initialization recipe's effective text (init/<stem>.yaml)."""
    if _init(name):
        import lucytop.knowledge.init as lucy_init
        return lucy_init.text_of(name)
    if _narratives(name):
        import lucytop.knowledge.grammar as lucy_grammar
        return lucy_grammar.narratives_text()
    if name not in file_names():
        raise ValueError(f"unknown config file: {name}")
    head = (f"# {name}: your effective settings (the repo file merged with your overrides; comments are in config/{name}).\n"
            "# Saving makes each changed value a personal override. Locked keys and new keys are refused, and then nothing\n"
            "# is saved. Deleting an editable key resets it to the default. Lists and mappings are replaced whole.\n")
    return head + yaml.safe_dump(lucy_config.load(f"config/{name}"), allow_unicode=True, sort_keys=False, width=110)


def _why_locked(key):
    import fnmatch
    if any(fnmatch.fnmatchcase(key, pattern) for pattern in lucy_config.DENIED):
        return "locked (security boundary)"
    return "locked (not in config/schema.yaml)"


def _init(name):
    """An initialization recipe target (init/<stem>.yaml, knowledge/init.py) rather than a config file."""
    return isinstance(name, str) and name.startswith("init/")


def _narratives(name):
    """The narratives file target (data/narratives.yaml, knowledge/grammar.py): saved whole into the data folder."""
    import lucytop.knowledge.grammar as lucy_grammar
    return name == lucy_grammar.TARGET


NARRATIVES_VERSION = "narratives"   # versions kind of your narratives file


def save_narratives(text):
    """Save your narratives (validated against config/data/schemas/narratives.yaml, 0600 <data folder>/narratives.yaml),
    versioned as `narratives`; they apply within a second. A broken text is refused with every reason, nothing saved."""
    import lucytop.knowledge.grammar as lucy_grammar
    lucy_grammar.check_narratives_text(text)
    if text == lucy_grammar.narratives_text():
        return {"file": lucy_grammar.TARGET, "changed": [], "version": None}   # the text in use: nothing to save
    lucy_config.write_private(lucy_grammar.personal_narratives(), text)
    with lucy_store.connect() as db:
        _record(db, NARRATIVES_VERSION, text, "narratives changed", "settings.changed",
                {"key": f"file:{lucy_grammar.TARGET}", "chars": len(text)})
    lucy_grammar.narratives_loaded(fresh=True)
    return {"file": lucy_grammar.TARGET, "changed": ["narratives"], "version": None}


def reset_narratives():
    """Remove your narratives: the shipped file is used again (versioned as an empty `narratives` version)."""
    import lucytop.knowledge.grammar as lucy_grammar
    path = lucy_grammar.personal_narratives()
    if path.exists() and not path.is_symlink():
        path.unlink()
        with lucy_store.connect() as db:
            _record(db, NARRATIVES_VERSION, "", "narratives reset to the shipped file", "settings.changed",
                    {"key": f"file:{lucy_grammar.TARGET}", "chars": 0})
    lucy_grammar.narratives_loaded(fresh=True)


def check_file(name, text):
    """The overrides tree a whole edited config file stands for, validated all or nothing (schema, DENIED, YAML);
    raises ValueError with every reason. Writes nothing. An initialization recipe (init/<stem>.yaml) is checked by
    knowledge/init.py (format, schema, the catalog-only boundary) instead, the narratives (data/narratives.yaml) by
    knowledge/grammar.py (config/data/schemas/narratives.yaml)."""
    if _init(name):
        import lucytop.knowledge.init as lucy_init
        return lucy_init.check_text(name, text)
    if _narratives(name):
        import lucytop.knowledge.grammar as lucy_grammar
        return lucy_grammar.check_narratives_text(text)
    if name not in file_names():
        raise ValueError(f"unknown config file: {name}")
    if not isinstance(text, str) or len(text) > 1_000_000:
        raise ValueError("expected YAML text")
    try:
        new = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError("YAML error: " + " ".join(str(exc).split())[:200]) from None
    if not isinstance(new, dict):
        raise ValueError("YAML error: expected a mapping at the top level")
    stop = lucy_config.whole(name)
    base = dict(lucy_config.leaves(lucy_config.base(f"config/{name}"), stop=stop))
    got = dict(lucy_config.leaves(new, stop=stop))
    errors = [f"{dotted}: new key, not in config/{name}" for dotted in sorted(set(got)-set(base))]
    mine = {}
    for dotted, default in base.items():
        key = f"{name}:{dotted}"
        entry = spec(key)
        if dotted not in got:
            if entry is None:
                errors.append(f"{dotted}: {_why_locked(key)}, cannot be removed")
            continue  # an editable key removed: back to its default
        if got[dotted] == default:
            continue  # the repo value: no override
        if entry is None:
            errors.append(f"{dotted}: {_why_locked(key)}")
            continue
        try:
            value = validate(key, got[dotted])
        except ValueError as exc:
            errors.append(f"{dotted}: {exc}")
            continue
        if value != default:
            _set_leaf(mine, dotted, value)
    if errors:
        raise ValueError("nothing saved: " + "; ".join(errors[:6]) + (f" (+{len(errors)-6} more)" if len(errors) > 6 else ""))
    return mine


def set_file(name, text):
    """Save a whole edited config file as personal overrides, all or nothing: every leaf that differs from the repo
    goes through the schema and DENIED; a locked change, a new key or a locked key removed refuses the whole file.
    An editable key that was deleted goes back to its default. One settings version is recorded (undo works).
    An initialization recipe (init/<stem>.yaml) is saved whole into <data folder>/init/, versioned as init:<stem>; the
    narratives (data/narratives.yaml) whole into <data folder>/narratives.yaml, versioned as narratives."""
    if _init(name):
        import lucytop.knowledge.init as lucy_init
        return lucy_init.save(name, text)
    if _narratives(name):
        return save_narratives(text)
    mine = check_file(name, text)
    if voice_door() and owner_only_changed(name, mine):
        raise ValueError(f"{', '.join(owner_only_changed(name, mine)[:3])}: {OWNER_ONLY_REFUSAL}")
    stop = lucy_config.whole(name)
    current = _current()
    snapshot, moved = copy.deepcopy(current), _carry_moved(name, current, mine)
    before = current.get(name) or {}
    old = dict(lucy_config.leaves(before, stop=stop)) if before else {}
    now = dict(lucy_config.leaves(mine, stop=stop)) if mine else {}
    changed = sorted(k for k in set(old) | set(now) if old.get(k) != now.get(k))
    if not changed:
        return {"file": name, "changed": [], "version": None}
    if mine:
        current[name] = mine
    else:
        current.pop(name, None)
    _store(current)
    with lucy_store.connect() as db:
        if moved:
            _snapshot(db, snapshot, moved)
        _record(db, "settings", json.dumps(lucy_store.mask(current)), f"{name} edited: {', '.join(changed)[:300]}",
                "settings.changed", {"key": f"file:{name}", "changed": changed[:50]}, [f"{name}:{k}" for k in changed])
        count = db.execute("SELECT COUNT(*) FROM versions WHERE kind='settings'").fetchone()[0]
    return {"file": name, "changed": changed, "version": count}


def _check_prompt_name(name):
    if voice_door():
        from lucytop.knowledge import self as identity
        if name in identity.HYPER:
            raise ValueError(OWNER_ONLY_REFUSAL)
    if not isinstance(name, str) or not lucy_config._NAME.fullmatch(name):
        raise ValueError(f"bad prompt name: {name!r}")
    try:
        return lucy_config.read_prompt_file(lucy_config.ROOT/"config"/"prompts"/f"{name}.md")[1]
    except (OSError, KeyError):
        raise ValueError(f"unknown prompt: {name}") from None


def check_prompt(name, text):
    """Raise ValueError unless text may replace prompt name (known name, size, same $ placeholders). Writes nothing."""
    base = _check_prompt_name(name)
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_PROMPT_CHARS or "\x00" in text:
        raise ValueError(f"prompt must be 1-{MAX_PROMPT_CHARS} characters of text")
    if not string.Template(text).is_valid():
        raise ValueError("prompt has an invalid $ placeholder (write $$ for a literal $)")
    want, got = string.Template(base).get_identifiers(), string.Template(text).get_identifiers()
    if set(want) != set(got):
        missing, extra = sorted(set(want)-set(got)), sorted(set(got)-set(want))
        raise ValueError("placeholders must stay the same"+(f"; missing: {', '.join('$'+m for m in missing)}" if missing else "")
                         + (f"; unknown: {', '.join('$'+m for m in extra)}" if extra else ""))


def _prompt_path(name):
    return lucy_config.data_dir()/"prompts"/f"{name}.md"


def _put_prompt(name, raw):
    """raw bytes of an override file, or None: no override."""
    path = _prompt_path(name)
    if raw is None:
        path.unlink(missing_ok=True)
    else:
        _write(path, raw.decode("utf-8"))


def _prompt_raw(name):
    path = _prompt_path(name)
    return path.read_bytes() if path.exists() else None


def set_prompt(name, text, by=None, also=None):
    """A prompt override. by="selfmod": only a selfmod.SCOPE prompt, masked before it is stored; also(db) joins the
    version's transaction, and a failed record puts the old file back."""
    _writer(by)
    if by is not None:
        _selfmod_prompt(name, step=True)
        if not isinstance(text, str):
            raise ValueError(f"prompt {name}: a self-applied change needs text")
        text = lucy_store.mask_text(text)[0]
    check_prompt(name, text)
    old = _prompt_raw(name)
    _write(_prompt_path(name), lucy_config.prompt_file_text(text))
    committed = {}
    try:
        with lucy_store.connect() as db:
            _record(db, f"prompt:{name}", text, f"prompt {name} changed" + (" (self-modification)" if by else ""),
                    "settings.changed", {"key": f"prompt:{name}", "chars": len(text), **({"by": by} if by else {})}, also=also,
                    committed=committed, by=by)
    except BaseException:
        if by is not None and not committed:
            _put_prompt(name, old)
        raise


def selfmod_restore(values, prompts, note, *, by, also=None):
    """Guarded self-modification going back (selfmod.revert, selfmod.restore): values {tunable: value or None} and
    prompts {name: text or None} (None: no override, the repo default). Every entry must be in selfmod.SCOPE and every
    value inside its code range (no step limit: a checkpoint may be several steps away; not refused while frozen). All
    are checked before anything is written; then settings.yaml and the prompt files are written, and their versions plus
    also(db) recorded in one transaction. Any failure puts every file back: all or nothing."""
    sm = _selfmod_scope()
    if by not in sm.OWNER_DOORS:   # going back is the owner's act: never a model, a voice or a task
        raise ValueError(f"only the owner may revert or restore self-modification, not {by!r}")
    return _selfmod_back(values, prompts, note, also, by)


def selfmod_rollback(name, version, evidence, *, also=None):
    """The trial watch's automatic going back (selfmod.rollback, plan 35 T10), narrow on purpose: ONE selfmod.SCOPE name
    back to the exact prior value recorded by version, and only when version is the most recent version of that name,
    made by self-modification itself (op promote, active), still in effect (the owner has not changed the name since),
    and evidence is the watch's (a dict with its why). The value is read here from that version, never passed in.
    Anything else is refused (ValueError, nothing written): an owner's version or change, an older version, a name
    outside the scope, no evidence. Allowed while frozen: going back is always safe."""
    sm = _selfmod_scope()
    if name not in sm.PROMPTS and name not in sm.TUNABLES:
        raise ValueError(f"{name!r} is outside self-modification's scope")
    if not isinstance(evidence, dict) or not str(evidence.get("why") or "").strip():
        raise ValueError("a rollback needs the watch's evidence (its why)")
    with lucy_store.connect() as db:
        row = db.execute("SELECT version, active, body FROM versions WHERE kind=? ORDER BY rowid DESC LIMIT 1",
                         (sm.KIND+name,)).fetchone()
    if row is None or str(row["version"]) != str(int(version)):
        raise ValueError(f"{name} v{version} is not its most recent self-modification version; nothing rolled back")
    body = json.loads(row["body"])
    if not row["active"] or body.get("op") != "promote":
        raise ValueError(f"{name} v{version} is not a self-applied promotion; nothing rolled back")
    mine = body.get("text") if name in sm.PROMPTS else body.get("value")
    if sm._override(name) != (bool(body.get("set")), mine if body.get("set") else None):
        raise ValueError(f"{name} changed since v{version} (the owner's value stands); nothing rolled back")
    prior = body.get("prior") if body.get("prior_set") else None
    if name in sm.PROMPTS:
        return _selfmod_back({}, {name: prior}, _rollback_note(name), also)
    return _selfmod_back({name: prior}, {}, _rollback_note(name), also)


def _rollback_note(name):
    return f"self-modification: {name} rolled back (watch)"


def _selfmod_back(values, prompts, note, also, by="selfmod"):
    """selfmod_restore's and selfmod_rollback's write: all checked first, then all written, or none."""
    values, prompts = dict(values or {}), dict(prompts or {})
    checked, texts = {}, {}
    for name, value in values.items():
        checked[name] = _selfmod_tunable(f"lucytop.yaml:{name}", value, step=False)
    for name, text in prompts.items():
        _selfmod_prompt(name, step=False)
        if text is not None:
            text = lucy_store.mask_text(text)[0] if isinstance(text, str) else text
            check_prompt(name, text)
        texts[name] = text
    current = _current()
    before = copy.deepcopy(current)
    for name, value in checked.items():
        if value is None:
            if "lucytop.yaml" in current and _drop_leaf(current["lucytop.yaml"], name) and not current["lucytop.yaml"]:
                del current["lucytop.yaml"]
        else:
            _set_leaf(current.setdefault("lucytop.yaml", {}), name, value)
    old = {name: _prompt_raw(name) for name in texts}
    keys = [f"lucytop.yaml:{name}" for name in checked]
    committed = False
    try:
        if checked:
            _store(current)
        for name, text in texts.items():
            _put_prompt(name, None if text is None else lucy_config.prompt_file_text(text).encode("utf-8"))
        with lucy_store.connect() as db:
            now = time.time()
            with db:
                for name, text in texts.items():
                    kind = f"prompt:{name}"
                    stored, redacted = lucy_store.mask_text(text or "")
                    db.execute("UPDATE versions SET active=0 WHERE kind=?", (kind,))
                    db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,?,1,?)",
                               (kind, str(time.time_ns()), now, stored, json.dumps({"redacted": redacted})))
                if checked:
                    db.execute("UPDATE versions SET active=0 WHERE kind='settings'")
                    db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,?,1,?)",
                               ("settings", str(time.time_ns()), now, json.dumps(lucy_store.mask(current)),
                                json.dumps({"keys": keys})))
                journal(db, note, at=now)
                if also is not None:
                    also(db)
                lucy_store.publish(db, "settings.changed", "control", {"key": "selfmod", "keys": keys,
                                                                        "prompts": sorted(texts)}, commit=False, src=_src(by))
            committed = True   # files, versions, action and event all in: nothing after this rolls the files back
    except BaseException:
        if not committed:
            if checked:
                _store(before)
            for name, raw in old.items():
                _put_prompt(name, raw)
        raise
    return {"values": checked, "prompts": sorted(texts)}


def reset_prompt(name):
    _check_prompt_name(name)
    lucy_config.migrate_prompt_override(name)
    path = lucy_config.data_dir()/"prompts"/f"{name}.md"
    if not path.exists():
        return
    path.unlink(missing_ok=True)
    with lucy_store.connect() as db:
        _record(db, f"prompt:{name}", "", f"prompt {name} reset to default", "settings.changed", {"key": f"prompt:{name}", "chars": 0})


def prompt_versions(name):
    _check_prompt_name(name)
    with lucy_store.connect() as db:
        rows = db.execute("SELECT version, created, body, active, metrics FROM versions WHERE kind=? ORDER BY rowid", (f"prompt:{name}",))
        return [{"version": r["version"], "created": r["created"], "text": r["body"], "active": bool(r["active"]),
                 "redacted": bool(json.loads(r["metrics"]).get("redacted")) if r["metrics"] else False} for r in rows]


def check_value(key, value):
    """validate() with the reason a key is not editable: unknown, or locked (and why)."""
    if not isinstance(key, str) or ":" not in key or _split(key)[0] not in file_names():
        raise ValueError(f"unknown setting: {key!r}")
    if spec(key) is None:
        relpath, dotted = _split(key)
        if _lookup(lucy_config.base(f"config/{relpath}"), dotted) is None:
            raise ValueError(f"unknown setting: {key}")
        raise ValueError(f"{key}: {_why_locked(key)}")
    return validate(key, value)


SPEC_DOC = "summary_spec"   # the summary spec's name in Context & Prompts (after the prompts)
SPEC_TARGET = "summary"     # its draft target (kind "spec")


def doc_kind(name):
    """What a Context & Prompts entry is: "spec" (the summary spec, saved through lucy_summary) or "prompt"."""
    return "spec" if name == SPEC_DOC else "prompt"


def spec_layers():
    """The summary spec as Context & Prompts shows it: lucy_summary.layers() (base, yours, effective by its one rule)."""
    import lucytop.plane.summary as lucy_summary
    return lucy_summary.layers()


def spec_versions():
    import lucytop.plane.summary as lucy_summary
    return lucy_summary.versions()


def check_spec(target, text):
    """Raise ValueError unless text may replace the summary spec (parse + lucy_summary.validate_spec). Writes nothing."""
    import lucytop.plane.summary as lucy_summary
    if target != SPEC_TARGET:
        raise ValueError(f"unknown spec: {target!r} (the summary spec is target {SPEC_TARGET!r})")
    lucy_summary.check_text(text)


def doc_layers(name):
    return spec_layers() if doc_kind(name) == "spec" else lucy_config.prompt_layers(name)


def set_doc(name, text):
    """Save a Context & Prompts entry: the summary spec through lucy_summary.save_spec (validated, versioned), a prompt
    through set_prompt."""
    if doc_kind(name) == "spec":
        import lucytop.plane.summary as lucy_summary
        return lucy_summary.save_spec(text)
    return set_prompt(name, text)


def reset_doc(name):
    if doc_kind(name) == "spec":
        import lucytop.plane.summary as lucy_summary
        return lucy_summary.reset_spec()
    return reset_prompt(name)


def doc_versions(name):
    return spec_versions() if doc_kind(name) == "spec" else prompt_versions(name)


def target_text(kind, target):
    """The current effective text of a draft target: a prompt's body, a setting's value (text as-is, anything else
    as JSON with sorted keys), a config file's effective YAML (file_text) or the effective summary spec."""
    if kind == "spec":
        if target != SPEC_TARGET:
            raise ValueError(f"unknown spec: {target!r} (the summary spec is target {SPEC_TARGET!r})")
        return spec_layers()["effective"]
    if kind == "prompt":
        _check_prompt_name(target)
        return lucy_config.prompt_layers(target)["effective"]
    if kind == "setting":
        if spec(target) is None:
            check_value(target, None)  # raises with the reason
        value = _effective(target)
        return value if isinstance(value, str) else json.dumps(value, sort_keys=True, ensure_ascii=False)
    if kind == "file":
        return file_text(target)
    raise ValueError(f"unknown kind: {kind!r}")
