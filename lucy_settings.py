"""Personal overrides: what the owner may change (config/schema.yaml), how a change is validated, written,
versioned and undone. Overrides are values only and live in <data folder>/settings.yaml; nothing here writes
to the repo's config/. Prompt text is data: it is only ever substituted into a template."""
import copy
import json
import os
import threading
import string
import time

import yaml

import lucy_config
import lucy_store
from lazy_baseline import private

MAX_PROMPT_CHARS = 20000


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


def entries():
    """Every leaf of every config file: {key, file, path, default, yours, effective, editable, desc, apply}."""
    mine = lucy_config.overrides()
    config = lucy_config.ROOT/"config"
    files = sorted(p.relative_to(config).as_posix() for pattern in ("*.yaml", "data/*.yaml") for p in config.glob(pattern)
                   if p.name != "schema.yaml")
    rows = []
    for name in files:
        rel = f"config/{name}"
        effective = lucy_config.load(rel)
        for dotted, default in lucy_config.leaves(lucy_config.base(rel)):
            key = f"{name}:{dotted}"
            entry = spec(key)
            yours = _lookup(mine.get(name, {}), dotted) if entry else None
            rows.append({"key": key, "file": name, "path": dotted, "default": default, "yours": yours,
                         "effective": _lookup(effective, dotted), "editable": entry is not None,
                         "desc": entry["desc"] if entry else "", "apply": entry["apply"] if entry else ""})
    return rows


def validate(key, value):
    entry = spec(key)
    if entry is None:
        raise ValueError("not editable")
    return lucy_config.validate_value(entry, value)


def _write(path, text):
    """Atomic, owner-only."""
    lucy_config.data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)  # the store insists on a private folder
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    private(path)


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


def _record(db, kind, body, text, topic, payload):
    """One versions row (the newest is the active one), one control journal row, one event."""
    now = time.time()
    if kind.startswith("prompt:"):  # prompts keep their line breaks; a version that hit redaction is flagged and cannot be restored
        stored, redacted = lucy_store.mask_text(body)
        meta = json.dumps({"redacted": redacted})
    else:
        stored, meta = lucy_store.mask(body), None
    with db:
        db.execute("UPDATE versions SET active=0 WHERE kind=?", (kind,))
        db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,?,1,?)",
                   (kind, str(time.time_ns()), now, stored, meta))
        db.execute("INSERT INTO journal(at,host,source,kind,episode,text,refs) VALUES(?,?,?,?,NULL,?,NULL)",
                   (now, lucy_store.local_host(), "control", "setting", lucy_store.mask(text)))
    lucy_store.publish(db, topic, "control", payload)


def _effective(key):
    relpath, dotted = _split(key)
    return _lookup(lucy_config.load(f"config/{relpath}"), dotted)


def set_value(key, value):
    value = validate(key, value)
    relpath, dotted = _split(key)
    current = _current()
    _set_leaf(current.setdefault(relpath, {}), dotted, value)
    _store(current)
    with lucy_store.connect() as db:
        _record(db, "settings", json.dumps(lucy_store.mask(current)), f"{key} = {value}", "settings.changed", {"key": key, "value": value})
    return {"key": key, "value": value, "effective": _effective(key)}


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
            _record(db, "settings", json.dumps(lucy_store.mask(current)), f"{key} reset to default", "settings.changed", {"key": key, "value": None})
    return {"key": key, "effective": _effective(key)}


def undo():
    """Roll back to the previous settings version. None when there is nothing to undo. Refuses (ValueError) when
    settings.yaml no longer matches the active recorded version, so a hand edit is never silently overwritten."""
    with lucy_store.connect() as db:
        rows = db.execute("SELECT rowid, body FROM versions WHERE kind='settings' ORDER BY rowid").fetchall()
        if not rows:
            return None
        on_disk = json.loads(lucy_store.mask(json.dumps(lucy_store.mask(_current()))))  # masked as _record stores it
        if on_disk != json.loads(rows[-1]["body"]):
            raise ValueError("settings.yaml was edited by hand since the last change; undo would overwrite it. "
                             "Edit it by hand, or reset single settings with r")
        restored = json.loads(rows[-2]["body"]) if len(rows) > 1 else {}
        _store(restored)
        with db:
            db.execute("DELETE FROM versions WHERE rowid=?", (rows[-1]["rowid"],))
            if len(rows) > 1:
                db.execute("UPDATE versions SET active=1 WHERE rowid=?", (rows[-2]["rowid"],))
            db.execute("INSERT INTO journal(at,host,source,kind,episode,text,refs) VALUES(?,?,?,?,NULL,?,NULL)",
                       (time.time(), lucy_store.local_host(), "control", "setting", "settings undone"))
        lucy_store.publish(db, "settings.changed", "control", {"key": "undo", "value": None})
    return {"overrides": restored}


def _check_prompt_name(name):
    if not isinstance(name, str) or not lucy_config._NAME.fullmatch(name):
        raise ValueError(f"bad prompt name: {name!r}")
    try:
        return lucy_config.base(f"config/prompts/{name}.yaml")["text"]
    except (OSError, KeyError):
        raise ValueError(f"unknown prompt: {name}") from None


def set_prompt(name, text):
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
    _write(lucy_config.data_dir()/"prompts"/f"{name}.yaml", yaml.safe_dump({"text": text}, allow_unicode=True))
    with lucy_store.connect() as db:
        _record(db, f"prompt:{name}", text, f"prompt {name} changed", "settings.changed", {"key": f"prompt:{name}", "chars": len(text)})


def reset_prompt(name):
    _check_prompt_name(name)
    path = lucy_config.data_dir()/"prompts"/f"{name}.yaml"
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
