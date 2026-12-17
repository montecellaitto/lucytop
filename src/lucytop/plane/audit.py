"""The daily read-only audit (design 43 Phase 2, beta exit): lucytop.py --audit [--since 24h]. One saved query: every
check in CHECKS runs on read-only connections (mode=ro; nothing is created, written or locked for long) and prints
PASS, FAIL or NOT BUILT with its evidence; the exit code is 1 when any check fails.

Applied changes (state.sqlite3, in the window):
- versions rows (settings, prompts, files, the summary spec, shortcuts, selfmod:<name>; never a selfmod checkpoint)
  and memories created there each need a decided action (actions decided_at within soak.match_seconds, of a kind that
  applies that change), or one of the owner's exceptions in EXCEPTIONS, with the journal row that shows it (a
  self-tuned version, via tune: selfmod_tune, with its evidence, its decided action and its selfmod.explained event);
- every action that ran (running, done, failed, unknown) was decided (decided_by and decided_at set).
Freezes: no ui.freeze event (plane/freeze.py) in the window.
Integrity: PRAGMA integrity_check on state.sqlite3, journal.sqlite3, mind.sqlite3, world.sqlite3 and knowledge.sqlite3 (a file not made yet is skipped).
Stacks (plan 42 T11): kept-local text never to a cloud model, instructions/ written only by the owner, initiative set only at an owner door.
A Stacks function is fn(db, since, until) -> (ok, [evidence lines])."""
import importlib
import importlib.util
import json
import sqlite3
import sys
import time
from contextlib import closing
from typing import Callable, NamedTuple

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.plane.store as lucy_store

PASS, FAIL, NOT_BUILT, SKIP = "PASS", "FAIL", "NOT BUILT", "SKIP"
DECIDED = ("approved", "running", "done", "failed", "unknown")
RAN = ("running", "done", "failed", "unknown")
DOORS = ("control", "lucy-prompt", "lazy", "cli", "owner-chat")   # plane/actions.py DOORS
CHECKPOINT = "selfmod-checkpoint"                    # knowledge/selfmod.py CHECKPOINT_KIND: a snapshot, not a change
SELF = ("optimizer", "rollback")                     # plane/actions.py SELF_APPLIED
CHANGE_KINDS = ("draft", "optimizer", "rollback", "shortcut")   # action kinds whose decision applies a versioned change
LEVEL_KIND = "initiative-level:"                     # plane/initiative.py LEVEL_KIND: an initiative level's audit row

# The owner's listed exceptions: an applied change with no decided action is still clean when one of these shows it.
EXCEPTIONS = {
    "owner_door": "the owner's own edit at an owner door (Control, CLI), or a voice's setting tool the owner approved at "
                  "Claude Code's permission prompt: the change's control journal row, not marked self-modification",
    "explicit_memory": "a memory on the owner's word (remember: the owner, or a voice on the owner's word; explicit)",
    "auto_memory": "an automatic memory (memory.auto, the owner's ruling: small or highly unique, soft, never acts)",
    "selfmod_tune": "a self-tuned tunable (plan 46, the owner's ruling in 23): its selfmod:<name> version (via tune, op "
                    "promote, a TUNABLES name) with its evidence, its decided action (optimizer, selfmod) and its "
                    "explanation (a selfmod.explained event naming that version)",
}


class Result(NamedTuple):
    name: str
    status: str
    evidence: list


class Check(NamedTuple):
    name: str
    title: str
    run: Callable   # run(ctx) -> Result


def read_only(file, wait=2.0):
    """A read-only connection (mode=ro) to an existing regular file, or None (absent; a link is refused: ValueError)."""
    if file.is_symlink():
        raise ValueError(f"{file.name} is a link: refused")
    if not file.is_file():
        return None
    db = lucy_db.connect(file, "state", "ro", wait)
    db.row_factory = sqlite3.Row
    return db


def _stamp(at):
    return time.strftime("%m-%d %H:%M:%S", time.localtime(at))


# Applied changes -------------------------------------------------------------------------------------------------------

def _action(db, at, kinds, match, by=None):
    sql = (f"SELECT id, kind, decided_by FROM actions WHERE state IN ({','.join('?'*len(DECIDED))}) AND decided_at "
           f"BETWEEN ? AND ? AND kind IN ({','.join('?'*len(kinds))})")
    args = [*DECIDED, at-match, at+match, *kinds]
    if by is not None:
        sql, args = sql+f" AND decided_by IN ({','.join('?'*len(by))})", args+list(by)
    return db.execute(sql+" ORDER BY ABS(decided_at-?) LIMIT 1", (*args, at)).fetchone()


def _control_row(db, at, match):
    return db.execute("SELECT id, text FROM journal WHERE source='control' AND kind IN ('setting','action') AND at BETWEEN ? "
                      "AND ? ORDER BY ABS(at-?) LIMIT 1", (at-match, at+match, at)).fetchone()


def _version(db, v, match):
    """(ok, evidence) for one versions row."""
    kind, at = v["kind"], v["created"]
    what = f"{_stamp(at)} version {kind}"
    if kind.startswith(LEVEL_KIND):   # its door is the Stacks check initiative_owner_door's to judge (by in the row)
        return True, f"{what}: an initiative level, checked by initiative_owner_door"
    selfmod = kind.startswith("selfmod:")
    row = _control_row(db, at, 1.0)
    if not selfmod and row is not None and "(self-modification)" in (row["text"] or ""):
        selfmod = True
    if selfmod and kind.startswith("selfmod:"):
        try:
            body = json.loads(v["body"] or "{}")
        except (ValueError, TypeError):
            body = {}
        if isinstance(body, dict) and body.get("via") == "tune":
            return _tuned(db, kind[len("selfmod:"):], v["version"], body, at, what, match)
    if selfmod:
        a = _action(db, at, SELF, match, by=("selfmod",))
        return (True, f"{what}: action #{a['id']} ({a['kind']}, selfmod)") if a else \
            (False, f"{what}: self-modification with no decided action")
    try:
        linked = (json.loads(v["metrics"] or "null") or {}).get("action")
    except (ValueError, AttributeError):
        linked = None
    if linked is not None:
        a = db.execute(f"SELECT id, kind, decided_by FROM actions WHERE id=? AND state IN ({','.join('?'*len(DECIDED))})",
                       (linked, *DECIDED)).fetchone()
        if a:
            return True, f"{what}: action #{a['id']} ({a['kind']}, {a['decided_by']})"
    a = _action(db, at, CHANGE_KINDS, match, by=DOORS)
    if a:
        return True, f"{what}: action #{a['id']} ({a['kind']}, {a['decided_by']})"
    if row is not None:
        return True, f"{what}: exception owner_door (journal #{row['id']})"
    return False, f"{what}: no decided action, no journaled owner act"


def _tuned(db, name, version, body, at, what, match):
    """The selfmod_tune exception: a self-tuned version of a TUNABLES name, op promote, needs its evidence, its decided
    ✓ action (optimizer, decided_by selfmod) and its explanation event."""
    import lucytop.knowledge.selfmod as lucy_selfmod
    if name not in lucy_selfmod.TUNABLES or body.get("op") != "promote":
        return False, f"{what}: self-tuned outside TUNABLES or not a promotion"
    if not body.get("evidence"):
        return False, f"{what}: self-tuned with no evidence"
    if not _action(db, at, ("optimizer",), match, by=("selfmod",)):
        return False, f"{what}: self-tuned with no decided action"
    for e in db.execute("SELECT id, payload FROM events WHERE topic='selfmod.explained' AND at BETWEEN ? AND ? ORDER BY id",
                        (at-1.0, at+1.0)):
        try:
            p = json.loads(e["payload"] or "{}")
        except ValueError:
            continue
        if p.get("selfmod") == name and p.get("outcome") == "applied" and str(p.get("version")) == str(version):
            return True, f"{what}: exception selfmod_tune (event #{e['id']})"
    return False, f"{what}: self-tuned with no explanation"


def _memory(db, m, match):
    at = m["created"]
    what = f"{_stamp(at)} memory {m['id']}"
    a = _action(db, at, ("memory",), match, by=DOORS)
    if a:
        return True, f"{what}: action #{a['id']} (memory, {a['decided_by']})"
    try:
        hints = json.loads(m["hints"] or "null") or {}
    except ValueError:
        hints = {}
    if isinstance(hints, dict) and hints.get("auto"):
        return True, f"{what}: exception auto_memory ({hints['auto']})"
    if m["explicit"]:
        return True, f"{what}: exception explicit_memory"
    return False, f"{what}: no decided memory action"


def check_changes(ctx):
    db, since, match = ctx["state"], ctx["since"], ctx["match"]
    if db is None:
        return Result("changes", FAIL, ["state.sqlite3 is missing"])
    found = []
    for v in db.execute("SELECT kind, version, created, metrics, body FROM versions WHERE created>=? AND kind<>? ORDER BY created",
                        (since, CHECKPOINT)):
        found.append(_version(db, v, match))
    for m in db.execute("SELECT id, created, explicit, hints FROM memories WHERE created>=? ORDER BY created", (since,)):
        found.append(_memory(db, m, match))
    for a in db.execute(f"SELECT id, kind, state FROM actions WHERE state IN ({','.join('?'*len(RAN))}) AND created>=? "
                        f"AND (decided_by IS NULL OR decided_at IS NULL)", (*RAN, since)):
        found.append((False, f"action #{a['id']} ({a['kind']}) {a['state']} with no decision"))
    bad = [e for ok, e in found if not ok]
    good = [e for ok, e in found if ok]
    return Result("changes", FAIL if bad else PASS,
                  bad + (good if not bad else []) or ["no applied changes in the window"])


def check_freezes(ctx):
    """No view froze past ui.freeze_ms (the freeze log's ui.freeze events, plane/freeze.py)."""
    db = ctx["state"]
    if db is None:
        return Result("freezes", FAIL, ["state.sqlite3 is missing"])
    rows = db.execute("SELECT at, payload FROM events WHERE topic='ui.freeze' AND at BETWEEN ? AND ? ORDER BY at",
                      (ctx["since"], ctx["until"])).fetchall()
    lines = []
    for r in rows:
        try:
            p = json.loads(r["payload"] or "{}")
        except ValueError:
            p = {}
        lines.append(f"{_stamp(r['at'])} {p.get('view')} {p.get('phase')} {p.get('ms')} ms")
    return Result("freezes", FAIL if rows else PASS, lines or ["no ui.freeze events in the window"])


# Integrity -------------------------------------------------------------------------------------------------------------

def _integrity(name):
    def run(ctx):
        file = lucy_config.data_dir()/name
        try:
            db = read_only(file)
        except ValueError as exc:
            return Result(f"integrity {name}", FAIL, [str(exc)])
        if db is None:
            return Result(f"integrity {name}", FAIL if name == "state.sqlite3" else SKIP, ["absent"])
        try:
            with closing(db):
                got = [r[0] for r in db.execute("PRAGMA integrity_check")]
        except sqlite3.Error as exc:
            return Result(f"integrity {name}", FAIL, [lucy_store.mask_text(str(exc))[0]])
        return Result(f"integrity {name}", PASS if got == ["ok"] else FAIL, got[:20])
    return run


# Stacks (plan 42) ------------------------------------------------------------------------------------------------------

STACKS = (   # (check name, title, module, function): T11 provides each function
    ("local_not_to_cloud", "no kept-local text sent to a cloud model", "lucytop.knowledge.stacks", "audit_kept_local_to_cloud"),
    ("instructions_owner_only", "no non-owner write in instructions/", "lucytop.knowledge.stacks", "audit_instruction_writes"),
    ("initiative_owner_door", "initiative changed only through the owner's door", "lucytop.plane.initiative", "audit_level_changes"),
)


def _stacks(name, module, function):
    def run(ctx):
        try:
            found = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            found = False
        fn = getattr(importlib.import_module(module), function, None) if found else None
        if fn is None:
            return Result(name, NOT_BUILT, [f"{module}.{function} not built yet (plan 42 T11)"])
        try:
            ok, evidence = fn(ctx["state"], ctx["since"], ctx["until"])
        except Exception as exc:
            return Result(name, FAIL, [f"{type(exc).__name__}: {lucy_store.mask_text(str(exc))[0]}"])
        return Result(name, PASS if ok else FAIL, list(evidence) or ["nothing found"])
    return run


def check_ideas(ctx):
    """The graph is what the log says, and every idea in it hangs on something and says where it came from."""
    import lucytop.storage.graph as lucy_graph
    import lucytop.storage.log as lucy_log
    folder = lucy_config.data_dir()
    if ctx["state"] is None or not lucy_graph.path(folder).is_file():
        return Result("ideas", SKIP, ["no ideas yet"])
    with closing(lucy_db.connect(lucy_graph.path(folder), "mind", "ro", 2.0)) as db, closing(lucy_db.plain(":memory:")) as again:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='ideas'").fetchone():
            return Result("ideas", SKIP, ["no ideas yet"])
        again.row_factory = sqlite3.Row
        lucy_graph.create(again)
        db.execute("BEGIN")   # one moment of the graph
        n, upto = db.execute("SELECT COUNT(*) FROM ideas").fetchone()[0], lucy_graph.folded_to(db)
        lucy_graph.fold(lucy_log.Log(folder), db=again, top=upto)
        bad = [] if lucy_graph.dump(db) == lucy_graph.dump(again) else ["the graph is not what replaying the log makes"]
        bad += [f"{r[0]} hangs on nothing" for r in db.execute(
            "SELECT id FROM ideas i WHERE source='[]' OR NOT EXISTS (SELECT 1 FROM refs WHERE idea=i.id) AND NOT EXISTS "
            "(SELECT 1 FROM links WHERE src=i.id OR dst=i.id) LIMIT 10")]
    return Result("ideas", FAIL if bad else PASS, bad or [f"{n} ideas, the same as the log replayed to #{upto}"])


def check_backup(ctx):
    import lucytop.storage.backup as lucy_backup
    if not lucy_config.get("backup.enabled"):
        return Result("backup", SKIP, ["off (backup.enabled)"])
    bad = lucy_backup.problems(ctx["until"])
    return Result("backup", FAIL if bad else PASS, bad or [lucy_backup.status_lines(ctx["until"])[0]])


CHECKS = (
    Check("changes", "every applied change has a decided action or is a listed exception", check_changes),
    Check("freezes", "no view frame or key over ui.freeze_ms", check_freezes),
    *(Check(f"integrity {n}", f"PRAGMA integrity_check on {n}", _integrity(n))
      for n in ("state.sqlite3", "journal.sqlite3", "mind.sqlite3", "world.sqlite3", "knowledge.sqlite3")),
    Check("ideas", "the graph of ideas is the log replayed, and every idea is anchored", check_ideas),
    Check("backup", "a backup from the last two days, and the last restore drill passed", check_backup),
    *(Check(n, t, _stacks(n, m, f)) for n, t, m, f in STACKS),
)


def run(since, until=None, checks=CHECKS):
    """[Result] for each check over [since, until]."""
    until = time.time() if until is None else until
    ctx = {"since": since, "until": until, "match": lucy_config.number("soak.match_seconds", 120.0), "state": None}
    out = []
    try:
        ctx["state"] = read_only(lucy_store.path())
    except ValueError:
        pass
    try:
        for c in checks:
            try:
                r = c.run(ctx)
            except sqlite3.Error as exc:
                r = Result(c.name, FAIL, [f"cannot read: {lucy_store.mask_text(str(exc))[0]}"])
            out.append(r)
    finally:
        if ctx["state"] is not None:
            ctx["state"].close()
    return out


def format_results(results, checks=CHECKS):
    titles = {c.name: c.title for c in checks}
    lines = []
    for r in results:
        lines.append(f"{r.status:<9}  {r.name}: {titles.get(r.name, '')}")
        lines += [f"           {e}" for e in r.evidence[:50]]
        if len(r.evidence) > 50:
            lines.append(f"           (+{len(r.evidence)-50} more)")
    return lines


def add_flags(parser):
    parser.add_argument("--audit", action="store_true", help="The daily read-only audit: PASS/FAIL per check with evidence (with --since); exit 1 on any FAIL")


def wanted(args):
    return bool(getattr(args, "audit", False))


def run_cli(args, out=None):
    import lucytop.plane.readers as lucy_plane
    out = out or sys.stdout
    now = time.time()
    try:
        since = lucy_plane.parse_since(args.since, now) if getattr(args, "since", "") else \
            now-lucy_config.number("soak.audit_hours", 24.0)*3600
    except ValueError as exc:
        print(str(exc), file=out)
        return 2
    results = run(since, now)
    print(f"LucyTop audit {_stamp(since)} → {_stamp(now)}", file=out)
    for line in format_results(results):
        print(line, file=out)
    failed = [r.name for r in results if r.status == FAIL]
    print(f"{'FAIL: '+', '.join(failed) if failed else 'clean'}", file=out, flush=True)
    return 1 if failed else 0
