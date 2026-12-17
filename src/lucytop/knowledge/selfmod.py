"""Guarded self-modification (design 26 §4.14, design 33 §F.5 I21 and §13.3): the one place a change an LLM proposed may
apply itself, boxed in. What it may touch is SCOPE, a security list in code (never in config): the memory prompts and a
few memory.* / mind.* thresholds, weights, durations and counts (plus the knowledge.half_life_days carve-out), each with a
range fixed here. An import-time check keeps SCOPE out of every
security list (DENIED, the never-read guard, ALLOWED, the approval rules, budgets, providers, the voices' own prompts and
the selfmod.* keys). Writes go only through lucy/settings.py with by="selfmod", which re-checks the scope, the range and
max_step. Every change is a numbered version (versions kind selfmod:<name>) that revert() puts back exactly; a checkpoint
holds every self-modifiable value, and restore() puts them all back in one go or none. freeze() sets selfmod.enabled false.
Decisions of what to promote (trials, probes, rollback) are T10's trial.py; this module is the guarded write path.

Self-tuning (plan 46 T3, design 45 §3, 45a §2): a tunable may now apply itself, the owner's new exception (23). tune(name)
checks the scope FIRST (a name outside TUNABLES never reaches a replay), then the freeze, F12, the pacing by evidence
(owner: "a continuous improvement and application"): a name changes again only once its last change has
selfmod.tune.min_samples new samples of its SIGNAL (signals.samples; a loss holds it for twice that); the owner's
selfmod.tune.min_days by CLASS, selfmod.tune.per_day and the trials' cooldown_days / max_per_week bind only when set
(0, the default, is no limit); and the tunable's SIGNAL (too few samples or under 7 days of baseline: nothing is
tried). Besides dreaming, kick() runs one pass in the background when T1 writes new samples (idle-gated, coalesced). It
replays the need-curve window (trial.replay) with the current value and one step toward the tunable's research prior
(PRIOR) until a trial toward it loses, then one step either way (the signal's gradient; so too at the prior), and
applies only a winner, as a selfmod:<name> version (op promote, via tune) carrying its evidence and its explanation in
one transaction. Every explanation goes through knowledge/explain.py (plan 46 T4): the librarian's stream, the
selfmod.explained bus act and, after the transaction, the Stacks journal journals/librarian.md. watch_tune() rolls the
change back (selfmod.rollback, explained) when its signal drops past selfmod.rollback_margin or owner corrections rise.
Every outcome (applied, kept, rolled back, skipped) is explained; a skip once per reason."""
import fnmatch
import itertools
import json
import math
import threading
import time
from types import MappingProxyType

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

PROMPTS = ("memory_propose", "memory_coalesce", "memory_fragment", "file_summary", "mind_reflect", "mind_label")
# The recall recency carve-out (plan 46 amendment, owner Dec 14): exactly these keys under knowledge.*, with these ranges
# (45a: default 7-90, memory 14-180, episode 2-30 days; a kind not listed reads default). Nothing else under knowledge.
KNOWLEDGE = MappingProxyType({"knowledge.half_life_days.default": (7, 90), "knowledge.half_life_days.memory": (14, 180),
                              "knowledge.half_life_days.episode": (2, 30)})
# name -> (lo, hi): the only values self-modification may set, inside the schema's range and around the repo default
# (45a §2.1 corrected ranges, §2.2 new names). Cosine thresholds are the per-space keys the code reads
# (memory.thresholds.fast.*, mind.thresholds.fast.*; plan 35 K-c), never their flat fallbacks; the weights are read
# flat. read() gives what the code uses. Ranges may be minutes, days or counts (an int setting moves by whole steps).
TUNABLES = MappingProxyType({
    "memory.thresholds.fast.novel_similarity": (0.65, 0.85), "memory.thresholds.fast.novel": (0.62, 0.82),
    "memory.thresholds.fast.join": (0.7, 0.9), "memory.thresholds.fast.merge_similarity": (0.8, 0.95),
    "memory.thresholds.fast.fragment_split": (0.45, 0.7),
    "memory.archive_floor": (0.02, 0.1), "memory.link_discount": (0.3, 0.7),
    "mind.thresholds.fast.similar": (0.65, 0.85), "mind.thresholds.fast.jump_similar": (0.6, 0.85),
    "mind.gain": (0.6, 1.0), "mind.share_gain": (0.1, 0.5), "mind.recall_gain": (0.3, 0.7),
    "mind.spread_factor": (0.3, 0.6), "mind.spread_min": (0.02, 0.1), "mind.floor": (0.005, 0.02),
    "mind.tau_minutes": (10, 120), "mind.working_set": (20, 60), "mind.edge_half_life_days": (3, 60),
    # doc 51 step 2 (Dec 14, ruling (b)): the two numbers. Accessibility's decay and spaced gain, and the step evidence
    # moves confidence by; they replace memory.reinforce, memory.half_life_days and the maturity counts (SUPERSEDED)
    "memory.access_half_life_days": (14, 120), "memory.access_gain": (0.1, 0.4), "memory.access_spacing_hours": (1, 48),
    "memory.access_growth": (0.3, 2.0), "memory.confidence_step": (0.1, 0.4),
    # doc 51 mechanism 1 (ruling b): surprise and habituation (knowledge/surprise.py)
    "mind.surprise_rate": (0.01, 0.2), "mind.surprise_floor": (0.25, 2.0), "mind.surprise_attend": (1.0, 2.0),
    "mind.surprise_raise": (2.0, 6.0), "mind.habituation_rate": (0.2, 0.8), "mind.habituation_minutes": (10, 240),
    # doc 51 mechanism 13: forecasts (the rhythm and trend of each stream's prediction)
    "mind.rhythm_rate": (0.02, 0.3), "mind.trend_rate": (0.05, 0.5), "mind.forecast_hours": (0.5, 24),
    # doc 51 mechanism 2: learned associations (it replaced mind.eta and mind.window_seconds: security.json superseded)
    "mind.association_rate": (0.05, 0.5),
    # doc 51 mechanism 7 (ruling b): the conversations' cluster split radius (plane/chat.py)
    "mind.split_radius": (0.4, 0.8),
    **KNOWLEDGE})
# Retired pins (ruling (b), doc 51 step 2, 2026-12-14): name -> (its old code range, when, why). Never in TUNABLES again;
# recorded in tests/structure/security.json so the list only grows by this record.
SUPERSEDED = MappingProxyType({
    "memory.reinforce": ((0.1, 0.4), "2026-12-14", "doc 51: memory.access_gain (accessibility rises by spaced use)"),
    "memory.half_life_days": ((14, 120), "2026-12-14", "doc 51: memory.access_half_life_days (accessibility decay)"),
    "memory.repeat_uses": ((2, 5), "2026-12-14", "doc 51: maturity counters retired; confidence (memory.confidence_step)"),
    "memory.established_successes": ((2, 5), "2026-12-14", "doc 51: maturity counters retired; confidence (memory.confidence_step)"),
    "mind.eta": ((0.05, 0.3), "2026-12-14", "doc 51: mechanism 2, mind.association_rate (learned associations)"),
    "mind.window_seconds": ((60, 600), "2026-12-14", "doc 51: mechanism 2, co-occurrence window retired (mind.association_rate)")})
# Pacing class of each tunable (45 §3, 45a §2.3): how long an effect needs before it can show. fast: gains, spread,
# attention fade; thresholds: cosines, link_discount; slow: forgetting, stability, archive floor, maturity, gist.
CLASS = MappingProxyType({**{n: "thresholds" for n in TUNABLES if ".thresholds." in n}, "memory.link_discount": "thresholds",
                          **{n: "thresholds" for n in ("mind.surprise_floor", "mind.surprise_attend", "mind.surprise_raise",
                                                       "mind.forecast_hours", "mind.split_radius")},
                          **{n: "fast" for n in ("mind.surprise_rate", "mind.habituation_rate", "mind.habituation_minutes",
                                                 "mind.rhythm_rate", "mind.trend_rate")},
                          **{n: "fast" for n in ("mind.association_rate", "mind.gain", "mind.share_gain", "mind.recall_gain",
                                                 "mind.spread_factor", "mind.spread_min", "mind.floor", "mind.tau_minutes",
                                                 "mind.working_set")},
                          **{n: "slow" for n in ("memory.access_gain", "memory.archive_floor", "mind.edge_half_life_days",
                                                 "memory.access_half_life_days", "memory.access_spacing_hours",
                                                 "memory.access_growth", "memory.confidence_step", *KNOWLEDGE)}})
# How long an effect needs to show, per class (45a §2.3). Never a pace (changes are paced by evidence,
# selfmod.tune.min_samples): only the cap of a watch whose signal cannot be read, so a dead signal never holds it
# forever.
WATCH_DAYS = MappingProxyType({"fast": 3, "thresholds": 7, "slow": 28})
# A whole-number tunable whose max_step x range is under 1 moves by exactly 1, never more (ruling, 23): only for a code
# range of at most COUNT_RANGE_MAX and only in the slow class; nothing moves while max_step is 0.
COUNT_RANGE_MAX = 10
# The signal (knowledge/signals.py NAMES) each tunable is judged and watched on (45a §2.1-2.3).
SIGNAL = MappingProxyType({
    **{n: "near_duplicate_share" for n in ("memory.thresholds.fast.novel_similarity", "memory.thresholds.fast.novel",
                                           "memory.thresholds.fast.join", "memory.thresholds.fast.merge_similarity")},
    "memory.thresholds.fast.fragment_split": "recall_usefulness", "memory.access_gain": "reuse",
    "memory.access_spacing_hours": "reuse", "memory.access_growth": "resurrection",
    "memory.archive_floor": "resurrection", "memory.link_discount": "recall_usefulness",
    **{n: "anticipation_hit" for n in ("mind.thresholds.fast.similar", "mind.thresholds.fast.jump_similar",
                                       "mind.association_rate", "mind.spread_factor", "mind.spread_min",
                                       "mind.working_set", "mind.edge_half_life_days")},
    "mind.gain": "working_set_hit", "mind.share_gain": "working_set_hit", "mind.recall_gain": "recall_usefulness",
    "mind.floor": "tick_p95_ms", "mind.tau_minutes": "working_set_hit", "memory.access_half_life_days": "resurrection",
    "memory.confidence_step": "established_contradictions",
    **{n: "working_set_hit" for n in ("mind.surprise_rate", "mind.surprise_floor", "mind.surprise_attend",
                                      "mind.surprise_raise", "mind.habituation_rate", "mind.habituation_minutes",
                                      "mind.rhythm_rate", "mind.trend_rate", "mind.forecast_hours", "mind.split_radius")},
    **{n: "recall_usefulness" for n in KNOWLEDGE}})
# The research prior of each tunable (45a §2.1-2.2, column Prior; its "=" is the repo value): self-tuning moves a value
# toward it until a trial toward it loses, then along its signal's gradient (meta_prompter.md "Self-tuning method",
# step 3; owner ruling).
PRIOR = MappingProxyType({
    "memory.thresholds.fast.novel_similarity": 0.75, "memory.thresholds.fast.novel": 0.72,
    "memory.thresholds.fast.join": 0.8, "memory.thresholds.fast.merge_similarity": 0.85,
    "memory.thresholds.fast.fragment_split": 0.6, "memory.access_gain": 0.2, "memory.archive_floor": 0.05,
    "memory.link_discount": 0.5, "mind.thresholds.fast.similar": 0.75, "mind.thresholds.fast.jump_similar": 0.7,
    "mind.association_rate": 0.2, "mind.gain": 1.0, "mind.share_gain": 0.3, "mind.recall_gain": 0.5, "mind.spread_factor": 0.5,
    "mind.spread_min": 0.05, "mind.floor": 0.01, "mind.tau_minutes": 30, "mind.working_set": 40,
    "mind.edge_half_life_days": 7, "memory.access_half_life_days": 30,
    "memory.access_spacing_hours": 12, "memory.access_growth": 1.0, "memory.confidence_step": 0.2,
    "knowledge.half_life_days.default": 30, "knowledge.half_life_days.memory": 60,
    "knowledge.half_life_days.episode": 7,
    "mind.surprise_rate": 0.05, "mind.surprise_floor": 1.0, "mind.surprise_attend": 1.2816, "mind.surprise_raise": 3.0,
    "mind.habituation_rate": 0.5, "mind.habituation_minutes": 60, "mind.rhythm_rate": 0.1, "mind.trend_rate": 0.2,
    "mind.forecast_hours": 3, "mind.split_radius": 0.6})
SCOPE = MappingProxyType({"prompts": PROMPTS, "tunables": TUNABLES})

# Never in scope, whatever SCOPE says: the voices' own prompts, the Meta Prompter's and the self-modification proposer's.
PROTECTED_PROMPTS = ("lucytop_claude", "luke", "lucy_control_claude", "lazy_agent", "lazy_intent", "meta_prompter",
                     "selfmod_propose", "selfmod_judge", "optimize_recipe", "optimize_sage", "laws", "laws_librarian")
# The Laws of LucyTop (doc 48, Law 8): owner-only. A voice or task may read them (current) but never draft them (propose).
OWNER_PROMPTS = ("laws", "laws_librarian")
# Tunables must sit under these (plus the KNOWLEDGE carve-out); everything else (budgets, providers, the guard, selfmod.*
# itself) is outside. stacks: plan 42's gist rule (stacks.gist.*), once its keys exist in the schema.
TUNABLE_ROOTS = ("memory", "mind", "stacks")
PROTECTED_KEYS = ("selfmod.*", "llm.*", "llm.profiles.*", "tasks.*", "knowledge.*", "knowledge.spaces.*",
                  "knowledge.embedder", "knowledge.embedder.*", "claude.*", "paths.*", "actions.*", "pause.*",
                  "*calls_per_day*", "*budget*", "*provider*", "*model*", "*embedder*", "*spaces*", "*allow*",
                  "*never*", "*guard*", "*mask*", "*secret*",
                  "memory.auto.*",   # automatic memories: the owner's ruling, never self-tuned (a memory with no Decision)
                  "initiative.*", "stacks.*")   # plan 42: initiative levels and budgets, and Stacks, are the owner's only
# The fallbacks of per-space thresholds: never in scope (writing them would not change what the code reads).
FLAT_FALLBACKS = ("memory.novel_similarity", "memory.novel", "memory.join", "memory.merge_similarity",
                  "memory.fragment_split", "mind.similar", "mind.jump_similar")
# Who may go back (revert, restore) or unfreeze: the owner, at the CLI or in Control; never a model, a voice or a task.
# A caller-asserted string: the CLI and Control pass a literal, never a value a model supplied (T12).
OWNER_DOORS = ("owner", "cli", "control")
UNFREEZE_DOORS = ("cli", "control")   # turning it back on: only from Control or the CLI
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
    import lucytop.knowledge.signals as lucy_signals
    for name, rng in tunables.items():
        key = f"lucytop.yaml:{name}"
        carved = name in KNOWLEDGE
        if not isinstance(name, str) or not (carved or name.split(".")[0] in TUNABLE_ROOTS):
            out.append(f"tunable {name!r}: only {', '.join(r+'.*' for r in TUNABLE_ROOTS)} and the knowledge carve-out")
            continue
        if carved and (tuple(rng) if isinstance(rng, (tuple, list)) else rng) != KNOWLEDGE[name]:
            out.append(f"tunable {name}: the carve-out's range is {KNOWLEDGE[name]}, fixed in code")
        if name in FLAT_FALLBACKS:
            out.append(f"tunable {name}: a flat fallback; name its per-space key (<section>.thresholds.fast.<name>)")
        parts = name.split(".")
        if len(parts) > 2 and not (carved or len(parts) == 4 and parts[1] == "thresholds" and parts[2] == "fast"
                                   or len(parts) == 3 and parts[0] == "stacks"):
            out.append(f"tunable {name}: only the fast space's thresholds (spaces stay out of scope)")
        for what, entries in lists.items():
            for entry in entries:
                entry = str(entry)
                if carved and what == "PROTECTED_KEYS" and entry == "knowledge.*":
                    continue   # the carve-out: exactly KNOWLEDGE's keys, every other list still applies
                if name == entry or fnmatch.fnmatchcase(key, entry) or fnmatch.fnmatchcase(name, entry) \
                        or entry.endswith("__"+name):
                    out.append(f"tunable {name}: on {what} ({entry})")
        if CLASS.get(name) not in WATCH_DAYS:
            out.append(f"tunable {name}: no pacing class")
        if SIGNAL.get(name) not in lucy_signals.NAMES:
            out.append(f"tunable {name}: no signal from knowledge/signals.py")
        prior = PRIOR.get(name)
        if isinstance(prior, bool) or not isinstance(prior, (int, float)) or not _within(prior, rng):
            out.append(f"tunable {name}: no research prior inside its range (selfmod.PRIOR)")
        entry = lucy_config.spec(key)   # the schema entry that covers it (a wildcard too), never a DENIED key
        if not entry or entry.get("type") not in ("int", "float") or "min" not in entry or "max" not in entry:
            out.append(f"tunable {name}: not a numeric setting in config/schema.yaml")
            continue
        try:
            lo, hi = (float(v) for v in rng)
        except (TypeError, ValueError):
            out.append(f"tunable {name}: range must be (lo, hi)")
            continue
        if entry["type"] == "int" and not (lo.is_integer() and hi.is_integer()):
            out.append(f"tunable {name}: a count's range must be whole numbers")
        if entry["type"] == "int" and hi-lo <= COUNT_RANGE_MAX and CLASS.get(name) != "slow":
            out.append(f"tunable {name}: a small count (range at most {COUNT_RANGE_MAX}) moves by 1, so only in the slow class")
        if not entry["min"] <= lo < hi <= entry["max"]:
            out.append(f"tunable {name}: range {lo}..{hi} is outside the schema's {entry['min']}..{entry['max']}")
    return out


def _within(value, rng):
    try:
        lo, hi = (float(v) for v in rng)
    except (TypeError, ValueError):
        return False
    return lo <= value <= hi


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


def max_move(name):
    """The largest move of tunable name in one change: selfmod.max_step of its code range; for a count whole steps, and
    exactly 1 when that share is under 1 (COUNT_RANGE_MAX, slow class); 0 while max_step is 0."""
    lo, hi = TUNABLES[name]
    share = step_share()
    if share <= 0:
        return 0.0
    most = share*(hi-lo)
    if (lucy_config.spec(f"lucytop.yaml:{name}") or {}).get("type") == "int":
        if most < 1:
            return 1.0 if hi-lo <= COUNT_RANGE_MAX and CLASS.get(name) == "slow" else 0.0
        return float(math.floor(most+1e-9))
    return most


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


def _decided(db, mark, verb, title, payload, kind="optimizer", by=None):
    """The event and a closed action (✓ self-applied, ↺ rolled back) in the caller's transaction, so the owner sees it in
    Command & Decisions. Recorded by the librarian, decided_by selfmod: never an owner door."""
    import lucytop.plane.actions as lucy_actions
    lucy_store.publish(db, f"selfmod.{verb}", "librarian", payload, commit=False, src=lucy_message.speaker(by) if by else None)
    lucy_actions.record_self_applied(db, kind, f"{mark} {title}"[:200], payload)


def _evidence(evidence):
    return lucy_store.mask(evidence if isinstance(evidence, (dict, list, str, int, float, type(None))) else str(evidence))


# Operations --------------------------------------------------------------------------------------------------------------

def _explained(db, name, kind, facts, version=None):
    """An outcome's explanation (plan 46: every outcome is explained), in the caller's transaction, through the one
    explainer (knowledge/explain.py record: the librarian's stream and the selfmod.explained bus act; the Stacks journal
    follows from its rows). kind: one of explain.KINDS; facts: what the sentence says (old, new, why, what to watch)."""
    import lucytop.knowledge.explain as lucy_explain
    return lucy_explain.record(db, name, kind, facts, version)


def apply(name, value, evidence, *, via=None, explain=None, guard=None) -> int:
    """One self-applied change: a tunable moved at most selfmod.max_step of its code range, or a prompt's whole text
    (masked before it is stored). Written through lucy_settings (by="selfmod", which re-checks all of it) with its
    version, a selfmod.promoted event and a closed ✓ action in one transaction. Returns the version number; ValueError
    (nothing changed) when frozen, out of scope, out of range or past the step. via: what decided it ("tune": a replay
    winner); explain(version, value) -> the facts explained with it (_explained, kind applied) in the same transaction; guard(db)
    runs first inside that transaction (the write lock held) and raises ValueError to refuse (nothing changes)."""
    import lucytop.lucy.settings as lucy_settings
    import lucytop.plane.pause as lucy_pause
    _kind(name)   # an out-of-scope name never reaches the settings
    if not enabled():
        raise ValueError("self-modification is frozen (selfmod.enabled is false)")
    with lucy_store.connect() as db:
        if lucy_pause.blocks(db, "task"):
            raise ValueError("paused (F12): nothing is self-applied")
    prior_set, prior = _override(name)
    evidence, out = _evidence(evidence), {}
    if name in PROMPTS:
        if prior_set and lucy_store.mask_text(prior)[1]:
            raise ValueError(f"{name}: your override holds a secret; it cannot be versioned exactly, so it is not changed")
        text = lucy_store.mask_text(value)[0] if isinstance(value, str) else value

        def also(db):
            if guard is not None:
                guard(db)
            out["n"] = _version(db, name, {"name": name, "op": "promote", "text": text, "set": True, "prior": prior,
                                           "prior_set": prior_set, "evidence": evidence})
            _decided(db, "✓", "promoted", f"self-applied prompt {name} v{out['n']}",
                     {"name": name, "version": out["n"], "chars": len(text), "evidence": evidence})
        lucy_settings.set_prompt(name, text, by="selfmod", also=also)
    else:
        key = f"lucytop.yaml:{name}"

        def also(db):
            if guard is not None:
                guard(db)
            new = lucy_settings.validate(key, value)
            out["n"] = _version(db, name, {"name": name, "op": "promote", "value": new, "set": True, "prior": prior,
                                           "prior_set": prior_set, "evidence": evidence, **({"via": via} if via else {})})
            _decided(db, "✓", "promoted", f"self-applied {name} = {new} v{out['n']}",
                     {"name": name, "version": out["n"], "value": new, "prior": prior, "evidence": evidence})
            if explain is not None:
                _explained(db, name, "applied", explain(out["n"], new), out["n"])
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


def rollback(name, version, evidence, explain=None):
    """The trial watch's automatic going back (knowledge/trial.py watch(), watch_tune(); ↺ with the evidence): like
    revert, but only of a promotion (op promote) that is still name's active version and still in effect. Never an owner
    door: it can only undo what self-modification itself applied, to the exact prior value. explain(version) -> the
    facts explained with it (kind rolled_back)."""
    with lucy_store.connect() as db:
        body = _row(db, name, version)
        active = db.execute("SELECT 1 FROM versions WHERE kind=? AND version=? AND active=1",
                            (_kind(name), str(int(version)))).fetchone()
    if body.get("op") != "promote" or not active:
        raise ValueError(f"{name} v{version} is not the active self-applied promotion; nothing rolled back")
    return _back(name, version, None, _evidence(evidence), explain)


def _back(name, version, by, evidence, explain=None):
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
                 kind="rollback", by=by)
        if explain is not None:
            _explained(db, name, "rolled_back", explain(out["n"]), out["n"])
    note = f"self-modification: {name} {'rolled back' if auto else 'reverted'}"
    if auto:
        lucy_settings.selfmod_rollback(name, int(version), evidence, also=also)
    elif name in PROMPTS:
        lucy_settings.selfmod_restore({}, {name: prior}, note, by=by, also=also)
    else:
        lucy_settings.selfmod_restore({name: prior}, {}, note, by=by, also=also)
    return out["n"]


def checkpoint(label=None, by=None):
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
        lucy_store.publish(db, "selfmod.checkpoint", "librarian", {"label": label}, commit=False,
                           src=lucy_message.speaker(by) if by else None)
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
    held, texts = body.get("tunables") or {}, body.get("prompts") or {}
    for name in TUNABLES:   # only the names the checkpoint holds: an older one never wipes a newer name's override
        if name in held and held[name] != _override(name)[1]:
            values[name] = held[name]
    for name in PROMPTS:
        if name in texts and texts[name] != _override(name)[1]:
            prompts[name] = texts[name]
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
                 {"checkpoint": str(label), "names": sorted((*values, *prompts))}, kind="rollback", by=by)
    lucy_settings.selfmod_restore(values, prompts, f"self-modification: checkpoint {label} restored", by=by, also=also)
    return sorted((*values, *prompts))


def freeze():
    """Stop self-modification: selfmod.enabled false (the owner's switch, a settings version like any other)."""
    import lucytop.lucy.settings as lucy_settings
    lucy_settings.set_value("lucytop.yaml:selfmod.enabled", False)
    with lucy_store.connect() as db:
        lucy_store.publish(db, "selfmod.frozen", "librarian", {"enabled": False}, src=lucy_message.door("control"))


def unfreeze(*, by):
    """Turn self-modification back on: the owner's act alone (by in UNFREEZE_DOORS: never a model, a voice or a task). By
    contract, callers (the CLI, Control) pass a literal door, never a value a model supplied."""
    import lucytop.lucy.settings as lucy_settings
    if by not in UNFREEZE_DOORS:
        raise ValueError(f"only the owner, from Control or the CLI, may unfreeze self-modification, not {by!r}")
    lucy_settings.set_value("lucytop.yaml:selfmod.enabled", True)
    with lucy_store.connect() as db:
        lucy_store.publish(db, "selfmod.frozen", "librarian", {"enabled": True}, src=lucy_message.speaker(by))


# Self-tuning (plan 46 T3; design 45 §3, 45a §2 and §5) -------------------------------------------------------------------

TUNE = "selfmod.tune"     # state meta: {"losses": {name: {at, toward}}, "said": {name: reason}, "watch": {...}}
DAY = 86400.0


def _limit(key, kind=float):
    """An owner limit; 0 (the default), negative or unreadable: no limit (owner: "this is a continuous improvement")."""
    try:
        return max(0, kind(lucy_config.get(key, 0) or 0))
    except (TypeError, ValueError):
        return 0


def min_days(name):
    """Days between two changes of name: the owner's selfmod.tune.min_days.<class>; 0 (the default) is none."""
    return float(_limit(f"selfmod.tune.min_days.{CLASS[name]}"))


def per_day():
    """Self-tuned changes allowed in any 24 h: selfmod.tune.per_day; 0 (the default) is no limit."""
    return _limit("selfmod.tune.per_day", int)


def min_samples(name):
    """New samples of name's SIGNAL its last change needs before name may change again
    (selfmod.tune.min_samples.<signal>, 45a §2.3; else signals.min_samples, the need-curve fit's own minimum)."""
    got = _limit(f"selfmod.tune.min_samples.{SIGNAL[name]}", int)
    return got or _limit("signals.min_samples", int)


def new_samples(name, since, now, signals=None):
    """Samples of name's SIGNAL taken after since (signals.samples: timestamped rows in [since, now]); 0 when now is
    before since (a clock gone back: the stored stamp still counts). signals(now, names, since) -> readings (tests)."""
    if now <= since:
        return 0
    sig = SIGNAL[name]
    got = (signals or _read_signals)(now, (sig,), since=since)
    try:
        return max(0, int((got.get(sig) or {}).get("n") or 0))
    except (TypeError, ValueError):
        return 0


def _whole(name):
    return (lucy_config.spec(f"lucytop.yaml:{name}") or {}).get("type") == "int"


def _tmeta(db):
    import lucytop.knowledge.trial as lucy_trial
    got = lucy_trial._meta(db, TUNE, {})
    return got if isinstance(got, dict) else {}


def _tput(db, **changes):
    import lucytop.knowledge.trial as lucy_trial
    with db:
        lucy_trial._put(db, TUNE, {**_tmeta(db), **changes})


def paced(db, name, now, signals=None):
    """Why name may not change at now (None: it may), from stored timestamps only (a clock that jumped back still
    counts a newer stamp as recent): its last version without min_samples(name) new samples of its signal (or within
    the owner's min_days); a lost replay without twice that; and, only when the owner set them (0 is no limit),
    per_day() self-tuned changes in the last 24 h and the trials' selfmod.cooldown_days and max_per_week over every
    promotion."""
    days, need = min_days(name), min_samples(name)
    last = db.execute("SELECT MAX(created) FROM versions WHERE kind=?", (KIND+name,)).fetchone()[0]
    if last is not None:
        if now-float(last) < days*DAY:
            return f"{name} changed under {days:g} days ago ({CLASS[name]} class)"
        got = new_samples(name, float(last), now, signals)
        if got < need:
            return f"{name}'s last change waits for {need} new {SIGNAL[name]} samples"   # the count: numbers
    lost = _lost(db, name)
    lost = lost.get("at") if lost else None
    if lost is not None:
        if now-float(lost) < 2*days*DAY:
            return f"{name} lost a replay under {2*days:g} days ago"
        got = new_samples(name, float(lost), now, signals)
        if got < 2*need:
            return f"{name} lost a replay and waits for {2*need} new {SIGNAL[name]} samples"
    most = per_day()
    if most:
        n = db.execute("SELECT COUNT(*) FROM versions WHERE kind LIKE ? AND created>? AND "
                       "json_extract(body, '$.via')='tune'", (KIND+"%", now-DAY)).fetchone()[0]
        if n >= most:
            return f"{n} self-tuned change{'' if n == 1 else 's'} in the last 24 h (at most {most})"
    count, newest = db.execute("SELECT COUNT(*), MAX(created) FROM versions WHERE kind LIKE ? AND created>=? AND "
                               "json_extract(body, '$.op')='promote'", (KIND+"%", now-7*DAY)).fetchone()
    cool = _limit("selfmod.cooldown_days")*DAY
    if newest is not None and cool > 0 and now-float(newest) < cool:
        return "cooldown: the last promotion is under selfmod.cooldown_days old"
    week = _limit("selfmod.max_per_week", int)
    if week and count >= week:
        return f"weekly cap: {count} promotions in 7 days"
    return None


def _blocked(db, name, now, signals=None):
    import lucytop.knowledge.trial as lucy_trial
    import lucytop.plane.pause as lucy_pause
    if not enabled():
        return "frozen (selfmod.enabled is false)"
    if lucy_pause.blocks(db, "task"):
        return "paused (F12)"
    if lucy_trial._meta(db, lucy_trial.TRIAL) or lucy_trial._meta(db, lucy_trial.WATCH) or _tmeta(db).get("watch"):
        return "another change is still on trial or watched"
    return paced(db, name, now, signals)


def _read_signals(now, names, since=None):
    """signals.compute's readings; with since, {name: {"n": new samples since}} (signals.samples)."""
    import lucytop.knowledge.signals as lucy_signals
    if since is not None:
        return {k: {"n": n} for k, n in lucy_signals.samples(tuple(names), since, now).items()}
    return lucy_signals.compute(now, names=tuple(names))


def _signals(signals, now, name):
    """(signal name, its reading, the owner_corrections reading); signals(now, names) -> {name: reading} (tests)."""
    sig = SIGNAL[name]
    got = (signals or _read_signals)(now, (sig, "owner_corrections"))
    return sig, dict(got.get(sig) or {}), dict(got.get("owner_corrections") or {})


def candidates(name, current=None):
    """The values one step either way from current (max_move: selfmod.max_step of the code range, whole steps for a
    count, 1 for a small slow count), clipped to the range; () when current is outside the range or no step fits."""
    lo, hi = TUNABLES[name]
    current = read(name) if current is None else current
    if isinstance(current, bool) or not isinstance(current, (int, float)) or not lo <= current <= hi:
        return ()
    most = max_move(name)
    if most <= 0:
        return ()
    out = []
    for v in (current-most, current+most):
        v = min(hi, max(lo, v))
        v = int(round(v)) if _whole(name) else v
        if v != current and v not in out:
            out.append(v)
    return tuple(out)


def _lost(db, name):
    """name's recorded replay loss (tune's own record in TUNE losses): {at, toward} (toward: a trial toward the prior
    lost), or None. An older record (a bare time) counts as not toward."""
    got = (_tmeta(db).get("losses") or {}).get(name)
    return got if isinstance(got, dict) else {"at": got, "toward": False} if got is not None else None


def proposal(name, current=None, lost=False):
    """The values tune tries (meta_prompter.md "Self-tuning method", step 3, owner ruling): one step toward the
    research prior (PRIOR), never past it, until a trial toward the prior loses (lost: tune's recorded loss, _lost);
    then, and at the prior, one step either way, so the replay follows the signal's gradient. Inside the code range,
    at most max_move (candidates()); () when no step fits."""
    current = read(name) if current is None else current
    options, prior = candidates(name, current), PRIOR[name]
    if not options or lost or math.isclose(float(current), float(prior), rel_tol=0, abs_tol=1e-9):
        return options
    toward = [v for v in options if (v-current)*(prior-current) > 0]
    if not toward:
        return ()
    v = toward[0]
    v = min(v, prior) if prior > current else max(v, prior)
    return (int(round(v)) if _whole(name) else v,)


def _skip(db, name, why, numbers, kind="skipped", version=None, facts=None):
    """A skip, explained once per reason and name (a fresh install says why once, not every step)."""
    said = _tmeta(db).get("said") or {}
    if said.get(name) != why:
        with db:
            _explained(db, name, kind, {"why": why, **(facts or {})}, version)
        _tput(db, said={**said, name: why})
    return "skipped", {**numbers, "why": why}


def tune(name, now=None, window=None, signals=None):
    """One self-tuning attempt on tunable name (see the module doc): ("applied" | "kept" | "skipped", numbers).
    ValueError, before anything else (no replay, no store read), when name is outside TUNABLES. window: replay rows
    (default: trial.need_window); signals(now, names, since=None) -> {name: signals.compute reading} (default:
    signals.compute; with since, {name: {"n": new samples since}} from signals.samples)."""
    if name not in TUNABLES:
        raise ValueError(f"{name!r} is outside self-modification's scope")
    import lucytop.knowledge.trial as lucy_trial
    now = time.time() if now is None else float(now)
    numbers = {"name": name, "class": CLASS[name], "signal": SIGNAL[name]}
    counted = {}

    def counting(at, names, since=None):   # the sample counts pacing read, kept for the guard (no reads inside it)
        counted[since] = got = (signals or _read_signals)(at, names, since=since)
        return got
    with lucy_store.connect() as db:
        why = _blocked(db, name, now, counting)
        if counted:   # the live count stays out of the reason (a skip is said once per reason)
            numbers["samples"] = [(got.get(SIGNAL[name]) or {}).get("n") for got in counted.values()][-1]
        if why is None:
            sig, got, corrections = _signals(signals, now, name)
            numbers.update(value=got.get("value"), n=got.get("n"), baseline=got.get("baseline"),
                           corrections=corrections.get("value"))
            if got.get("value") is None or got.get("reason"):
                why = f"{sig} cannot be judged yet ({got.get('reason') or 'no reading'})"
        if why is None:
            current = read(name)
            lost = bool((_lost(db, name) or {}).get("toward"))
            options = proposal(name, current, lost=lost)
            toward = not lost and not math.isclose(float(current), float(PRIOR[name]), rel_tol=0, abs_tol=1e-9)
            if not options:
                why = "no step fits inside its range"
        if why is not None:
            return _skip(db, name, why, numbers)
    rows = list(itertools.islice(lucy_trial.need_window(now, name) if window is None else (window or ()),
                                 max(0, int(lucy_config.get("trial.replay.max_rows")))))
    results = [lucy_trial.replay(name, current, v, rows) for v in options]
    best = max((r for r in results if r.win), key=lambda r: r.delta, default=None)
    numbers.update(current=current, rows=len(rows), replay=[r._asdict() for r in results])
    back = float(lucy_config.get("selfmod.rollback_margin"))
    with lucy_store.connect() as db:
        if best is None:
            reasons = [f"{r.candidate:g}: {r.reason}" for r in results]
            with db:
                _explained(db, name, "rejected", {"old": current, "prior": PRIOR[name], "rows": len(rows),
                                                  "reasons": reasons, "wait": wait(name, 2)})
            _tput(db, losses={**(_tmeta(db).get("losses") or {}),
                              name: {"at": now, "toward": toward or bool((_lost(db, name) or {}).get("toward"))}})
            return "kept", numbers
        import lucytop.plane.pause as lucy_pause
        why = "frozen" if not enabled() else "paused (F12)" if lucy_pause.blocks(db, "task") else None
        if why is not None:   # frozen or paused during the replay: the trial is discarded
            return _skip(db, name, f"{why}, during the replay: nothing applied", numbers)
    evidence = {"via": "tune", "class": CLASS[name], "signal": SIGNAL[name], "value": numbers["value"],
                "baseline": numbers["baseline"], "n": numbers["n"], "rows": len(rows), "replay": best._asdict()}
    prior_set, prior = _override(name)
    back_to = _back_to(prior_set, prior, current)

    def say(n, new):
        return {"old": current, "new": new, "prior": PRIOR[name], "signal": SIGNAL[name], "value": numbers["value"],
                "baseline": numbers["baseline"], "rows": best.pairs, "delta": f"{best.delta:+.4f}", "margin": back,
                "wait": wait(name), "back_to": back_to}
    watch = {"name": name, "at": now, "signal": SIGNAL[name], "value": numbers["value"],
             "corrections": numbers["corrections"], "prior": prior, "prior_set": prior_set, "current": current}

    def guard(db):   # inside apply's transaction, the write lock held: pacing and the watch re-read, the watch written
        import lucytop.knowledge.trial as lucy_trial
        why = paced(db, name, now, lambda _at, _names, since=None: counted.get(since) or {}) \
            or ("another change is still watched" if _tmeta(db).get("watch") else None)
        if why:
            raise ValueError(why)
        lucy_trial._put(db, TUNE, {**_tmeta(db), "watch": {**watch, "version": _next(db, KIND+name)}})
    try:
        with _tune_lock():
            n = apply(name, best.candidate, evidence, via="tune", explain=say, guard=guard)
    except ValueError as exc:
        with lucy_store.connect() as db:
            return _skip(db, name, f"not applied: {exc}", numbers)
    return "applied", {**numbers, "version": n, "candidate": best.candidate}


def wait(name, times=1):
    """What a change of name waits for before it is judged or tried again, said in an explanation."""
    need, days = min_samples(name)*times, min_days(name)*times
    return f"{need} new {SIGNAL[name]} samples" + (f" and {days:g} days" if days else "")


def _read_or(name, default):
    try:
        return read(name)
    except Exception:
        return default


def _back_to(prior_set, prior, effective):
    """The value a revert puts back, as the owner would see it: their override, or the repo default."""
    return f"{prior:g}" if prior_set and isinstance(prior, (int, float)) else \
        str(prior) if prior_set else f"the default ({effective:g})"


class _tune_lock:
    """One self-tuning apply at a time across processes (settings.yaml is written before the transaction): an
    exclusive, non-blocking flock on <data folder>/selfmod-tune.lock; busy -> ValueError (that attempt is skipped)."""
    def __enter__(self):
        import fcntl
        import os
        self.fd = os.open(lucy_config.data_dir()/"selfmod-tune.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.fd)
            raise ValueError("another self-tuning change is being applied") from None
        return self

    def __exit__(self, *exc):
        import os
        os.close(self.fd)   # closing releases the lock
        return False


def watch_tune(now=None, signals=None):
    """The watch on the newest self-tuned change: ("rolled back" | "watching" | "over" | None, numbers). Its signal
    worse than at apply by more than selfmod.rollback_margin (signals.worse), or owner corrections higher, rolls it back
    exactly (rollback, explained); once the signal has min_samples(name) new samples since the change (and the
    owner's min_days, if set) the watch is over (explained). An unreadable signal is unknown, never good: the watch goes
    on (said once) until twice that, or at most 2 x the class's WATCH_DAYS, then ends explained. Works while frozen."""
    import lucytop.knowledge.signals as lucy_signals
    now = time.time() if now is None else float(now)
    with lucy_store.connect() as db:
        w = _tmeta(db).get("watch")
    if not isinstance(w, dict):
        return None, {}
    name = w["name"]
    days, need, cap = min_days(name), min_samples(name), 2*max(min_days(name), WATCH_DAYS[CLASS[name]])
    sig, got, corrections = _signals(signals, now, name)
    back = float(lucy_config.get("selfmod.rollback_margin"))
    drop = lucy_signals.worse(sig, w.get("value"), got.get("value"))
    numbers = {"name": name, "version": w["version"], "signal": sig, "at_apply": w.get("value"), "value": got.get("value"),
               "drop": drop}
    back_to = _back_to(w.get("prior_set"), w.get("prior"), w.get("current", 0))
    age = now-float(w["at"])

    def end(kind, facts):
        with lucy_store.connect() as db:
            with db:
                text = _explained(db, name, kind, facts, w["version"])
            _tput(db, watch=None)
        return "over", {**numbers, "why": text}
    why = None
    if drop > back:
        why = f"{sig} fell {drop:g} past the {back:g} margin ({w.get('value')} -> {got.get('value')})"
    elif corrections.get("value") is not None and w.get("corrections") is not None \
            and float(corrections["value"]) > float(w["corrections"]):
        why = f"owner corrections rose ({w['corrections']} -> {corrections['value']})"
    if why is not None:
        tuned = _read_or(name, None)   # the self-tuned value, read before the rollback puts the prior back

        def say(n):
            return {"old": tuned, "new": back_to, "why": why, "wait": wait(name)}
        try:
            rollback(name, int(w["version"]), {**numbers, "why": why}, explain=say)
        except ValueError:   # the owner changed it since: their value stands
            return end("owner_changed", {"why": why})
        with lucy_store.connect() as db:
            _tput(db, watch=None)
        return "rolled back", {**numbers, "why": why}
    samples = numbers["samples"] = new_samples(name, float(w["at"]), now, signals)
    if got.get("value") is None:   # unknown: neither a drop nor a pass
        unjudged = f"{2*need} new {sig} samples or {cap:g} days"
        if (samples >= 2*need and age >= 2*days*DAY) or age >= cap*DAY:
            return end("over", {"signal": sig, "wait": unjudged, "back_to": back_to})
        with lucy_store.connect() as db:
            _skip(db, name, f"{sig} cannot be read while watching v{w['version']}; still watching", numbers,
                  kind="unknown", version=w["version"], facts={"signal": sig, "wait": unjudged})
        return "watching", {**numbers, "unknown": True}
    if samples >= need and age >= days*DAY:
        return end("over", {"signal": sig, "value": got.get("value"), "was": w.get("value"), "wait": wait(name),
                            "back_to": back_to})
    return "watching", numbers


def tune_step(now=None, signals=None, window=None):
    """The librarian's one self-tuning step (45a §5): watch an open change; else try ONE tunable trial.replay has a model
    for: those whose signal misses its target (ok False) first, then those that cannot be judged yet (each skip
    explained once). The first attempt that is not a skip ends the step. (outcome, numbers), or (None, {}). One step
    at a time in this process (dreaming and kick()): a step while another runs does nothing."""
    if not _stepping.acquire(blocking=False):
        return None, {"why": "another self-tuning step is running"}
    try:
        return _tune_step(now, signals, window)
    finally:
        _stepping.release()


def _tune_step(now, signals, window):
    import lucytop.knowledge.trial as lucy_trial
    now = time.time() if now is None else float(now)
    seen = watch_tune(now, signals)
    if seen[0] is not None:
        return seen
    names = [n for n in lucy_trial.replayable() if n in TUNABLES]
    got = (signals or _read_signals)(now, tuple(sorted({SIGNAL[n] for n in names} | {"owner_corrections"})))
    def cached(at, wanted, since=None):   # the step's one reading; a count since a change is its own read
        return {k: got.get(k) for k in wanted} if since is None else (signals or _read_signals)(at, wanted, since=since)
    order = [n for n in names if (got.get(SIGNAL[n]) or {}).get("ok") is False] \
        + [n for n in names if (got.get(SIGNAL[n]) or {}).get("ok") is None]
    last = (None, {})
    for name in order:
        last = tune(name, now, window, cached)
        if last[0] != "skipped":
            return last
    return last


_stepping = threading.Lock()   # one tune_step at a time in this process
_kicked = threading.Lock()     # at most one event-driven pass in flight


def _idle():
    import lucytop.knowledge.dream as lucy_dream
    return lucy_dream.idle()[0]


def kick(stop=None, idle=None):
    """Event-driven self-tuning (owner: "a continuous improvement and application"): T1 wrote new samples (the
    need-curve flush or the day's signal values), so one tune_step runs on a background thread, never the caller's.
    Coalesced: at most one pass in flight (a kick while one runs is dropped; the next flush kicks again). Only when not
    frozen, and idle (dream.idle: not paused by F12, the owner away, CPU and power); bounded as tune_step is (one
    tunable, trial.replay.max_rows). stop() ends it before the step. The thread, or None when none was started."""
    if not enabled() or not _kicked.acquire(blocking=False):
        return None

    def run():
        try:
            if not (stop and stop()) and (idle or _idle)() and enabled() and not (stop and stop()):
                with lucy_message.work(why="new samples of how LucyTop does"):
                    tune_step()
        except Exception as exc:
            lucy_config.warn(f"selfmod: event-driven tune failed: {lucy_store.mask_text(repr(exc))[0][:200]}")
        finally:
            _kicked.release()
    try:
        thread = threading.Thread(target=run, name="lucytop-selfmod-tune", daemon=True)
        thread.start()
    except Exception:
        _kicked.release()
        raise
    return thread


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
            text = f"checkpoint {checkpoint(rest[0] if rest else None, by='cli')} taken"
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
