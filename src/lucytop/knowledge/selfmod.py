"""Guarded self-modification (design 26 §4.14, design 33 §F.5 I21 and §13.3): the one place a change an LLM proposed may
apply itself, boxed in. What it may touch is SCOPE, a security list in code (never in config): the memory prompts and a
few memory.* / mind.* thresholds and weights, each with a range fixed here. An import-time check keeps SCOPE out of every
security list (DENIED, the never-read guard, ALLOWED, the approval rules, budgets, providers, the voices' own prompts and
the selfmod.* keys). Writes go only through lucy/settings.py with by="selfmod", which re-checks the scope, the range and
max_step. Every change is a numbered version (versions kind selfmod:<name>) that revert() puts back exactly; a checkpoint
holds every self-modifiable value, and restore() puts them all back in one go or none. freeze() sets selfmod.enabled false.
Decisions of what to promote (trials, probes, rollback) are T10's trial.py; this module is the guarded write path."""
import fnmatch
import json
import time
from types import MappingProxyType

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store

PROMPTS = ("memory_propose", "memory_coalesce", "memory_fragment", "file_summary", "mind_reflect", "mind_label")
# name -> (lo, hi): the only values self-modification may set, inside the schema's range and around the repo default.
# Cosine thresholds are the per-space keys the code reads (memory.thresholds.fast.*, mind.thresholds.fast.*; plan 35
# K-c), never their flat fallbacks; the weights are read flat. read() gives what the code uses.
TUNABLES = MappingProxyType({
    "memory.thresholds.fast.novel_similarity": (0.6, 0.9), "memory.thresholds.fast.novel": (0.55, 0.9),
    "memory.thresholds.fast.join": (0.65, 0.95), "memory.thresholds.fast.merge_similarity": (0.75, 0.97),
    "memory.thresholds.fast.fragment_split": (0.4, 0.8),
    "memory.reinforce": (0.05, 0.5), "memory.archive_floor": (0.01, 0.2), "memory.link_discount": (0.2, 0.8),
    "mind.thresholds.fast.similar": (0.6, 0.9), "mind.thresholds.fast.jump_similar": (0.55, 0.9),
    "mind.eta": (0.02, 0.5), "mind.gain": (0.2, 1.0), "mind.share_gain": (0.05, 0.6), "mind.recall_gain": (0.1, 0.8),
    "mind.spread_factor": (0.2, 0.8), "mind.spread_min": (0.01, 0.2), "mind.floor": (0.001, 0.05)})
SCOPE = MappingProxyType({"prompts": PROMPTS, "tunables": TUNABLES})

# Never in scope, whatever SCOPE says: the voices' own prompts, the Meta Prompter's and the self-modification proposer's.
PROTECTED_PROMPTS = ("lucytop_claude", "luke", "lucy_control_claude", "lazy_agent", "lazy_intent", "meta_prompter",
                     "selfmod_propose", "selfmod_judge", "optimize_recipe", "optimize_sage", "laws", "laws_librarian")
# The Laws of LucyTop (doc 48, Law 8): owner-only. A voice or task may read them (current) but never draft them (propose).
OWNER_PROMPTS = ("laws", "laws_librarian")
# Tunables must sit under these; everything else (budgets, providers, the guard, selfmod.* itself) is outside.
TUNABLE_ROOTS = ("memory", "mind")
PROTECTED_KEYS = ("selfmod.*", "llm.*", "llm.profiles.*", "tasks.*", "knowledge.*", "knowledge.spaces.*",
                  "knowledge.embedder", "knowledge.embedder.*", "claude.*", "paths.*", "actions.*", "pause.*",
                  "*calls_per_day*", "*budget*", "*provider*", "*model*", "*embedder*", "*spaces*", "*allow*",
                  "*never*", "*guard*", "*mask*", "*secret*",
                  "memory.auto.*")   # automatic memories: the owner's ruling, never self-tuned (a memory with no Decision)
# The fallbacks of per-space thresholds: never in scope (writing them would not change what the code reads).
FLAT_FALLBACKS = ("memory.novel_similarity", "memory.novel", "memory.join", "memory.merge_similarity",
                  "memory.fragment_split", "mind.similar", "mind.jump_similar")
# Who may go back (revert, restore) or unfreeze: the owner, at the CLI or in Control; never a model, a voice or a task.
# A caller-asserted string: the CLI and Control pass a literal, never a value a model supplied (T12).
OWNER_DOORS = ("owner", "cli", "control")
UNFREEZE_DOORS = ("cli", "control")   # turning it back on: only from Control or the CLI
# Tunables are thresholds and weights: numbers in [0, 1] in the schema.
MAX_STEP_CAP = 0.5        # however selfmod.max_step is set (a hand edit skips the schema), no change moves further
CHECKPOINT_KIND = "selfmod-checkpoint"
KIND = "selfmod:"


def _security_lists():
    """The security lists SCOPE must stay out of, read from the code that holds them."""
    import lucytop.knowledge.guard as lucy_guard
    import lucytop.lucy.panes as lucy_panes
    return {"DENIED": lucy_config.DENIED, "NEVER": lucy_guard.NEVER, "ALLOWED": lucy_panes.ALLOWED,
            "PROTECTED_KEYS": PROTECTED_KEYS}


def violations(scope):
    """Why scope widens past what self-modification may touch ([] when it does not)."""
    out, lists = [], _security_lists()
    prompts, tunables = tuple(scope.get("prompts", ())), dict(scope.get("tunables", {}))
    schema = lucy_config.schema()
    for name in prompts:
        if not isinstance(name, str) or not lucy_config._NAME.fullmatch(name):
            out.append(f"prompt {name!r}: bad name")
        elif name in PROTECTED_PROMPTS:
            out.append(f"prompt {name}: protected (a voice's own prompt or the Meta Prompter's)")
        else:   # a repo prompt must be a meta prompt (front matter meta: true); one not built yet is checked once it is
            path = lucy_config.ROOT/"config"/"prompts"/f"{name}.md"
            try:
                meta = lucy_config.read_prompt_file(path)[0] if path.exists() else {"meta": True}
            except (OSError, ValueError):
                meta = {}
            if meta.get("meta") is not True:
                out.append(f"prompt {name}: not a meta prompt (meta: true)")
    for name, rng in tunables.items():
        key = f"lucytop.yaml:{name}"
        if not isinstance(name, str) or name.split(".")[0] not in TUNABLE_ROOTS:
            out.append(f"tunable {name!r}: only memory.* and mind.*")
            continue
        if name in FLAT_FALLBACKS:
            out.append(f"tunable {name}: a flat fallback; name its per-space key (<section>.thresholds.fast.<name>)")
        parts = name.split(".")
        if len(parts) > 2 and not (len(parts) == 4 and parts[1] == "thresholds" and parts[2] == "fast"):
            out.append(f"tunable {name}: only the fast space's thresholds (spaces stay out of scope)")
        for what, entries in lists.items():
            for entry in entries:
                entry = str(entry)
                if name == entry or fnmatch.fnmatchcase(key, entry) or fnmatch.fnmatchcase(name, entry) \
                        or entry.endswith("__"+name):
                    out.append(f"tunable {name}: on {what} ({entry})")
        entry = schema.get(key)
        if not entry or entry.get("type") not in ("int", "float") or "min" not in entry or "max" not in entry:
            out.append(f"tunable {name}: not a numeric setting in config/schema.yaml")
            continue
        if entry["min"] < 0 or entry["max"] > 1:
            out.append(f"tunable {name}: not a threshold or weight (schema range outside [0, 1])")
        try:
            lo, hi = (float(v) for v in rng)
        except (TypeError, ValueError):
            out.append(f"tunable {name}: range must be (lo, hi)")
            continue
        if not entry["min"] <= lo < hi <= entry["max"]:
            out.append(f"tunable {name}: range {lo}..{hi} is outside the schema's {entry['min']}..{entry['max']}")
    return out


def check_scope(scope):
    """Raise AssertionError (never stripped by -O) when scope widens past what self-modification may touch."""
    problems = violations(scope)
    if problems:
        raise AssertionError("selfmod.SCOPE widened: " + "; ".join(problems))


check_scope(SCOPE)   # import-time: a widened scope never loads


# Reading ----------------------------------------------------------------------------------------------------------------

def enabled():
    return lucy_config.get("selfmod.enabled", False) is True


def step_share():
    """selfmod.max_step as a share of a range, clamped to [0, MAX_STEP_CAP]."""
    try:
        return min(max(float(lucy_config.get("selfmod.max_step")), 0.0), MAX_STEP_CAP)
    except (TypeError, ValueError, KeyError):
        return 0.0


def read(name):
    """The value the code uses for tunable name: a per-space threshold through memory.threshold (its flat fallback
    applied), anything else as lucy_config reads it."""
    parts = name.split(".")
    if len(parts) == 4 and parts[1] == "thresholds":
        import lucytop.knowledge.memory as lucy_memory
        return lucy_memory.threshold(parts[3], parts[0], parts[2])
    return lucy_config.get(name)


def _owner(by):
    if by not in OWNER_DOORS:
        raise ValueError(f"only the owner may go back (by one of {', '.join(OWNER_DOORS)}), not {by!r}")


def _override(name):
    """(set, value): the personal override of a tunable, or of a prompt (its text), as it stands now."""
    if name in PROMPTS:
        try:
            text = lucy_config.prompt_layers(name)["yours"]
        except (OSError, ValueError, KeyError):
            return False, None
        return text is not None, text
    mine = lucy_config.overrides(fresh=True).get("lucytop.yaml", {})
    node = mine
    for part in name.split("."):
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node


def _kind(name):
    if name not in PROMPTS and name not in TUNABLES:
        raise ValueError(f"{name!r} is outside self-modification's scope")
    return KIND + name


def _next(db, kind):
    return db.execute("SELECT COUNT(*) FROM versions WHERE kind=?", (kind,)).fetchone()[0] + 1


def _row(db, name, version):
    r = db.execute("SELECT body FROM versions WHERE kind=? AND version=?", (_kind(name), str(int(version)))).fetchone()
    if r is None:
        raise ValueError(f"{name} has no self-modification version {version}")
    return json.loads(r["body"])


def versions(name):
    """Every self-modification version of name, oldest first: {version, created, active, op, value, prior, ...}."""
    kind = _kind(name)
    with lucy_store.connect() as db:
        rows = db.execute("SELECT version, created, active, body FROM versions WHERE kind=? ORDER BY rowid", (kind,)).fetchall()
    return [{"version": int(r["version"]), "created": r["created"], "active": bool(r["active"]), **json.loads(r["body"])}
            for r in rows]


def checkpoints():
    with lucy_store.connect() as db:
        rows = db.execute("SELECT version, created, body FROM versions WHERE kind=? ORDER BY rowid", (CHECKPOINT_KIND,)).fetchall()
    return [{"label": r["version"], "created": r["created"], **json.loads(r["body"])} for r in rows]


# Recording (inside the settings write's transaction) -------------------------------------------------------------------

def _masked(name, body):
    """A version body masked for storing; a prompt's texts line by line (mask_text keeps their line breaks)."""
    out = lucy_store.mask({k: v for k, v in body.items() if not (name in PROMPTS and k in ("text", "prior"))})
    if name in PROMPTS:
        for k in ("text", "prior"):
            if k in body:
                out[k] = lucy_store.mask_text(body[k])[0] if isinstance(body[k], str) else body[k]
    return out


def _version(db, name, body):
    kind = _kind(name)
    n = _next(db, kind)
    db.execute("UPDATE versions SET active=0 WHERE kind=?", (kind,))
    db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,?,1,NULL)",
               (kind, str(n), time.time(), json.dumps(_masked(name, body), sort_keys=True)))
    return n


def _decided(db, mark, verb, title, payload, kind="optimizer"):
    """The event and a closed action (✓ self-applied, ↺ rolled back) in the caller's transaction, so the owner sees it in
    Command & Decisions. Recorded by the librarian, decided_by selfmod: never an owner door."""
    import lucytop.plane.actions as lucy_actions
    lucy_store.publish(db, f"selfmod.{verb}", "librarian", payload, commit=False)
    lucy_actions.record_self_applied(db, kind, f"{mark} {title}"[:200], payload)


def _evidence(evidence):
    return lucy_store.mask(evidence if isinstance(evidence, (dict, list, str, int, float, type(None))) else str(evidence))


# Operations --------------------------------------------------------------------------------------------------------------

def apply(name, value, evidence) -> int:
    """One self-applied change: a tunable moved at most selfmod.max_step of its code range, or a prompt's whole text
    (masked before it is stored). Written through lucy_settings (by="selfmod", which re-checks all of it) with its
    version, a selfmod.promoted event and a closed ✓ action in one transaction. Returns the version number; ValueError
    (nothing changed) when frozen, out of scope, out of range or past the step."""
    import lucytop.lucy.settings as lucy_settings
    _kind(name)   # an out-of-scope name never reaches the settings
    if not enabled():
        raise ValueError("self-modification is frozen (selfmod.enabled is false)")
    prior_set, prior = _override(name)
    evidence, out = _evidence(evidence), {}
    if name in PROMPTS:
        if prior_set and lucy_store.mask_text(prior)[1]:
            raise ValueError(f"{name}: your override holds a secret; it cannot be versioned exactly, so it is not changed")
        text = lucy_store.mask_text(value)[0] if isinstance(value, str) else value

        def also(db):
            out["n"] = _version(db, name, {"name": name, "op": "promote", "text": text, "set": True, "prior": prior,
                                           "prior_set": prior_set, "evidence": evidence})
            _decided(db, "✓", "promoted", f"self-applied prompt {name} v{out['n']}",
                     {"name": name, "version": out["n"], "chars": len(text), "evidence": evidence})
        lucy_settings.set_prompt(name, text, by="selfmod", also=also)
    else:
        key = f"lucytop.yaml:{name}"

        def also(db):
            new = lucy_settings.validate(key, value)
            out["n"] = _version(db, name, {"name": name, "op": "promote", "value": new, "set": True, "prior": prior,
                                           "prior_set": prior_set, "evidence": evidence})
            _decided(db, "✓", "promoted", f"self-applied {name} = {new} v{out['n']}",
                     {"name": name, "version": out["n"], "value": new, "prior": prior, "evidence": evidence})
        lucy_settings.set_value(key, value, by="selfmod", also=also)
    every = int(lucy_config.number("selfmod.checkpoint_every", 5) or 0)
    if every > 0:
        with lucy_store.connect() as db:
            done = db.execute("SELECT COUNT(*) FROM versions WHERE kind LIKE ? AND json_extract(body, '$.op')='promote'",
                              (KIND+"%",)).fetchone()[0]
        if done % every == 0:   # the promotion stands: a checkpoint that cannot be taken never undoes or fails it
            try:
                checkpoint(_free_label(f"auto-{done}"))
            except Exception as exc:
                lucy_config.warn(f"self-modification: auto checkpoint after {name} v{out['n']} not taken: {exc!r}"[:300])
    return out["n"]


def _free_label(label):
    with lucy_store.connect() as db:
        taken = {r[0] for r in db.execute("SELECT version FROM versions WHERE kind=? AND version LIKE ?",
                                          (CHECKPOINT_KIND, label+"%"))}
    n, out = 1, label
    while out in taken:
        n, out = n+1, f"{label}.{n+1}"
    return out


def revert(name, version, *, by):
    """Put name back to the exact value it had before version (its override, or no override at all). Owner only (by in
    OWNER_DOORS: never a model, a voice or a task). Refused (ValueError) when name changed since that version. Works
    while frozen: going back is always allowed."""
    _owner(by)
    return _back(name, version, by, None)


def rollback(name, version, evidence):
    """The trial watch's automatic going back (knowledge/trial.py watch(), ↺ with the evidence): like revert, but only of
    a promotion (op promote) that is still name's active version and still in effect. Never an owner door: it can only
    undo what self-modification itself applied, to the exact prior value."""
    with lucy_store.connect() as db:
        body = _row(db, name, version)
        active = db.execute("SELECT 1 FROM versions WHERE kind=? AND version=? AND active=1",
                            (_kind(name), str(int(version)))).fetchone()
    if body.get("op") != "promote" or not active:
        raise ValueError(f"{name} v{version} is not the active self-applied promotion; nothing rolled back")
    return _back(name, version, None, _evidence(evidence))


def _back(name, version, by, evidence):
    import lucytop.lucy.settings as lucy_settings
    with lucy_store.connect() as db:
        body = _row(db, name, version)
    now_set, now = _override(name)
    mine = body.get("text") if name in PROMPTS else body.get("value")
    if (now_set, now) != (bool(body.get("set")), mine if body.get("set") else None):
        raise ValueError(f"{name} changed since version {version}; revert refused (restore a checkpoint instead)")
    prior = body.get("prior") if body.get("prior_set") else None
    out = {}
    auto = evidence is not None

    def also(db):
        record = {"name": name, "op": "rollback" if auto else "revert", "reverts": int(version), "set": prior is not None,
                  "prior": mine if body.get("set") else None, "prior_set": bool(body.get("set")),
                  **({"evidence": evidence} if auto else {})}
        record.update({"text": prior} if name in PROMPTS else {"value": prior})
        out["n"] = _version(db, name, record)
        _decided(db, "↺", "rolled_back" if auto else "reverted",
                 f"{'rolled back' if auto else 'reverted'} {name} to before v{version} (v{out['n']})",
                 {"name": name, "version": out["n"], "reverts": int(version), **({"evidence": evidence} if auto else {})},
                 kind="rollback")
    note = f"self-modification: {name} {'rolled back' if auto else 'reverted'}"
    if auto:
        lucy_settings.selfmod_rollback(name, int(version), evidence, also=also)
    elif name in PROMPTS:
        lucy_settings.selfmod_restore({}, {name: prior}, note, by=by, also=also)
    else:
        lucy_settings.selfmod_restore({name: prior}, {}, note, by=by, also=also)
    return out["n"]


def checkpoint(label=None):
    """A named snapshot of every self-modifiable prompt and tunable (their overrides; None = the repo default).
    Labels are unique. Returns the label."""
    with lucy_store.connect() as db:
        count = db.execute("SELECT COUNT(*) FROM versions WHERE kind=?", (CHECKPOINT_KIND,)).fetchone()[0]
    label = str(label or f"checkpoint-{count+1}")[:80]
    tunables = {name: _override(name)[1] for name in TUNABLES}
    prompts, redacted = {}, []
    for name in PROMPTS:
        text = _override(name)[1]
        if text is not None:
            text, hit = lucy_store.mask_text(text)
            if hit:
                redacted.append(name)
        prompts[name] = text
    with lucy_store.connect() as db, db:
        if db.execute("SELECT 1 FROM versions WHERE kind=? AND version=?", (CHECKPOINT_KIND, label)).fetchone():
            raise ValueError(f"checkpoint {label!r} exists")
        db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,?,0,NULL)",
                   (CHECKPOINT_KIND, label, time.time(), json.dumps({**lucy_store.mask({"tunables": tunables}),
                                                                     "prompts": prompts, "redacted": redacted}, sort_keys=True)))
        lucy_store.publish(db, "selfmod.checkpoint", "librarian", {"label": label}, commit=False)
    return label


def restore(label, *, by):
    """Put every self-modifiable prompt and tunable back as checkpoint label holds them: all of them in one go, or none
    (ValueError, nothing changed). Owner only (by in OWNER_DOORS). Each name that moves gets a version; works while
    frozen."""
    import lucytop.lucy.settings as lucy_settings
    _owner(by)
    with lucy_store.connect() as db:
        r = db.execute("SELECT body FROM versions WHERE kind=? AND version=?", (CHECKPOINT_KIND, str(label))).fetchone()
    if r is None:
        raise ValueError(f"no checkpoint {label!r}")
    body = json.loads(r["body"])
    if body.get("redacted"):
        raise ValueError(f"checkpoint {label!r} holds prompts with secrets ({', '.join(body['redacted'])}); not restored")
    values, prompts = {}, {}
    for name in TUNABLES:
        want, now = body.get("tunables", {}).get(name), _override(name)[1]
        if want != now:
            values[name] = want
    for name in PROMPTS:
        want, now = body.get("prompts", {}).get(name), _override(name)[1]
        if want != now:
            prompts[name] = want
    if not values and not prompts:
        return []
    before = {name: _override(name)[1] for name in (*values, *prompts)}

    def also(db):
        for name, want in (*values.items(), *prompts.items()):
            record = {"name": name, "op": "restore", "checkpoint": str(label), "set": want is not None, "prior": before[name],
                      "prior_set": before[name] is not None}
            record.update({"text": want} if name in PROMPTS else {"value": want})
            _version(db, name, record)
        _decided(db, "↺", "restored", f"restored checkpoint {label} ({len(values)+len(prompts)} changed)",
                 {"checkpoint": str(label), "names": sorted((*values, *prompts))}, kind="rollback")
    lucy_settings.selfmod_restore(values, prompts, f"self-modification: checkpoint {label} restored", by=by, also=also)
    return sorted((*values, *prompts))


def freeze():
    """Stop self-modification: selfmod.enabled false (the owner's switch, a settings version like any other)."""
    import lucytop.lucy.settings as lucy_settings
    lucy_settings.set_value("lucytop.yaml:selfmod.enabled", False)
    with lucy_store.connect() as db:
        lucy_store.publish(db, "selfmod.frozen", "librarian", {"enabled": False})


def unfreeze(*, by):
    """Turn self-modification back on: the owner's act alone (by in UNFREEZE_DOORS: never a model, a voice or a task). By
    contract, callers (the CLI, Control) pass a literal door, never a value a model supplied."""
    import lucytop.lucy.settings as lucy_settings
    if by not in UNFREEZE_DOORS:
        raise ValueError(f"only the owner, from Control or the CLI, may unfreeze self-modification, not {by!r}")
    lucy_settings.set_value("lucytop.yaml:selfmod.enabled", True)
    with lucy_store.connect() as db:
        lucy_store.publish(db, "selfmod.frozen", "librarian", {"enabled": True})


# The command line (an owner door: by="cli") -----------------------------------------------------------------------------

CLI_USAGE = "--selfmod status | versions [NAME] | revert NAME V | checkpoint [LABEL] | restore LABEL | freeze | unfreeze"


def _when(t):
    return time.strftime("%m-%d %H:%M", time.localtime(float(t))) if t else "?"


def status_lines(st):
    """The status as lines (the CLI; Control draws its own row from the same trial.status())."""
    out = ["self-modification: " + ("enabled" if st["enabled"] else "FROZEN (unfreeze from Control or --selfmod unfreeze)")]
    t = st.get("trial")
    if t:
        cand = t["candidate"] if t["kind"] == "prompt" else f"{t['current']} -> {t['candidate']}"
        out.append(f"trial: {t['name']} ({t['kind']}) {cand} · since {_when(t['started'])} · {t['candidate_runs']}/{t['runs']}"
                   f" candidate runs of its task · {t.get('pairs', 0)} held-out pairs")
    else:
        out.append("trial: none")
    w = st.get("watch")
    if w:
        out.append(f"watching: {w['name']} v{w['version']} · {len(w.get('runs') or [])} runs · probe {w.get('probe')}")
    last = st.get("last")
    if last:
        out.append(f"last: {last['op'].replace('_', ' ')} {last.get('name', '')}" + (f" v{last['version']}" if last.get("version") else "")
                   + f" · {_when(last.get('at'))}" + (f" · {last['why']}" if last.get("why") else ""))
    for n in st.get("names") or ():
        out.append(f"  {n['name']}: v{n['version']} {n['op']} {_when(n['created'])}")
    if st.get("checkpoints"):
        out.append("checkpoints: " + ", ".join(c["label"] for c in st["checkpoints"][:10]))
    return out


def _show(value):
    text = json.dumps(value) if not isinstance(value, str) else value
    return text if len(text) <= 200 else text[:199]+"…"


def versions_text(name=None):
    """Every self-modified name's versions (or one name's), each with its diff from the value before it."""
    import difflib
    names = [name] if name else [n for n in (*PROMPTS, *TUNABLES) if versions(n)]
    out = []
    for n in names:
        rows = versions(n)
        out.append(f"{n}: {len(rows)} version{'' if len(rows) == 1 else 's'}")
        for v in rows:
            mark = "*" if v["active"] else " "
            out.append(f" {mark} v{v['version']} {v.get('op')} {_when(v['created'])}"
                       + (f" (reverts v{v['reverts']})" if v.get("reverts") else "") + (f" ({v['checkpoint']})" if v.get("checkpoint") else ""))
            if n in PROMPTS:
                before, after = (v.get("prior") or "").splitlines(), (v.get("text") or "").splitlines()
                out += ["     "+line for line in list(difflib.unified_diff(before, after, "before", "after", lineterm="", n=1))[2:]]
            else:
                out.append(f"     {_show(v.get('prior') if v.get('prior_set') else '(default)')} -> "
                           f"{_show(v.get('value') if v.get('set') else '(default)')}")
    return "\n".join(out) if out else "no self-modification versions"


def run_cli(args, out=None):
    """--selfmod: the owner's door at the command line (by "cli"). Exit 0, or 2 with the reason."""
    import sys
    out = out or sys.stdout
    cmd, rest = args.selfmod[0], list(args.selfmod[1:])
    try:
        if cmd == "status" and not rest:
            import lucytop.knowledge.trial as lucy_trial
            text = "\n".join(status_lines(lucy_trial.status()))
        elif cmd == "versions" and len(rest) <= 1:
            if rest:
                _kind(rest[0])
            text = versions_text(rest[0] if rest else None)
        elif cmd == "revert" and len(rest) == 2:
            n = revert(rest[0], int(rest[1]), by="cli")
            text = f"reverted {rest[0]} to before v{rest[1]} (v{n})"
        elif cmd == "checkpoint" and len(rest) <= 1:
            text = f"checkpoint {checkpoint(rest[0] if rest else None)} taken"
        elif cmd == "restore" and len(rest) == 1:
            moved = restore(rest[0], by="cli")
            text = f"restored checkpoint {rest[0]}: " + (", ".join(moved) if moved else "nothing differed")
        elif cmd == "freeze" and not rest:
            freeze()
            text = "self-modification frozen: nothing is self-applied (--selfmod unfreeze turns it back on)"
        elif cmd == "unfreeze" and not rest:
            unfreeze(by="cli")
            text = "self-modification enabled"
        else:
            print(f"usage: lucytop.py {CLI_USAGE}", file=out, flush=True)
            return 2
    except (ValueError, KeyError) as exc:
        print(f"refused: {exc}", file=out, flush=True)
        return 2
    print(text, file=out, flush=True)
    return 0
