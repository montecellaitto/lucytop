"""The action lifecycle: one row in the store's actions table for everything that waits on the owner (drafts, tool and
command elevations, rollbacks, optimizer proposals), plus rows recorded already decided (Lucy's native tool calls,
dashboard_confirm answers). Payloads are masked before they are stored, hashed, published or journaled. Only an owner
door (DOORS) decides; every transition publishes action.<verb> and journals kind approval."""
import hashlib
import json
import time
from contextlib import contextmanager
from typing import Callable, NamedTuple

import lucytop.core.config as lucy_config
import lucytop.plane.statusline as lucy_statusline
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

KINDS = ("draft", "tool", "model", "command", "rollback", "shortcut", "optimizer", "memory", "service", "erase", "newtool")   # service: B16 (ui/services.py);
# erase: doc 51 ruling (a), a voice asks the owner to forget something everywhere (knowledge/erase.py)
RISKS = ("safe", "spends", "deletes")
OPEN = ("proposed", "approved", "running")
STATES = OPEN+("rejected", "expired", "stale", "done", "failed", "unknown")
DOORS = ("control", "lucy-prompt", "lazy", "cli", "owner-chat")   # owner-chat: the Mind window's line, approve #N after its ⚠ (plan 44 T4b)
JOURNAL_SOURCE = {"control": "control", "lucy-prompt": "lucy-claude", "lazy": "lazy", "cli": "user", "owner-chat": "user"}
OWNER_SOURCE = "owner"   # B54: the bus source of an owner door's act (the Bus chat's "You"); nothing else speaks as it
# B54: who proposed (an action's source, its prefix before ":") -> who speaks on the bus and in the journal; an unknown
# proposer speaks as itself (the chat's default speaker, never "You")
SPEAKS_AS = {"lucy": ("lucy", "lucy-claude"), "lucy-claude": ("lucy", "lucy-claude"), "lucy-control": ("lucy", "lucy-claude"),
             "luke": ("luke", "lucy-claude"), "librarian": ("librarian", "librarian"), "mind": ("librarian", "librarian"),
             "dream": ("librarian", "librarian"), "dreaming": ("librarian", "librarian"), "task": ("task", "task"),
             "chain": ("chain", "chain"), "collector": ("collector", "collector")}


def speaker(a, by=None) -> tuple:
    """(bus source, journal source) of an act on action a: an owner door's (by) is the owner's; anything else is the
    proposer's own (B54: the librarian's proposal is the Librarian's, a task's the task's, never "You")."""
    if by in DOORS:
        return OWNER_SOURCE, JOURNAL_SOURCE[by]
    head = str(getattr(a, "source", "") or "").strip().lower().partition(":")[0]
    if head in SPEAKS_AS:
        return SPEAKS_AS[head]
    if head in JOURNAL_SOURCE or head in ("dashboard", "user", "owner"):   # filed by an owner door itself
        return OWNER_SOURCE, JOURNAL_SOURCE.get(head, "control" if head in ("owner",) else head)
    return head or "task", "task"


def carried_by(kind) -> str:
    """Who carries out an approved action, for display (Happening, Activity): the owner's door that approved it
    (AT_ONCE kinds), else the task runner. The stored started/finished rows keep the proposer's source."""
    return OWNER_SOURCE if kind in AT_ONCE else "task"


class Action(NamedTuple):
    id: int
    kind: str
    title: str
    risk: str
    source: str
    payload: dict
    args_hash: str
    target_base: str | None
    created: float
    expires: float
    state: str
    decided_at: float | None
    decided_by: str | None
    result_ref: str | None
    note: str | None


def _now():
    return time.time()


def _blocked(db):
    return lucy_pause.blocks(db, "action")


@contextmanager
def _write(db):
    """One transaction; once it commits, the tmux status marks are refreshed (bounded, best-effort)."""
    with db:
        yield
    lucy_statusline.refresh(db)


def digest(payload):
    """sha256 of the masked payload as sorted JSON: what an approval binds to."""
    return hashlib.sha256(json.dumps(lucy_store.mask_lines(payload), sort_keys=True).encode()).hexdigest()


def _text(value):
    return lucy_store.mask_text(str(value))[0]


def _row(r):
    return None if r is None else Action(*(json.loads(r["payload"] or "{}") if k == "payload" else r[k] for k in Action._fields))


def get(db, id):
    return _row(db.execute("SELECT * FROM actions WHERE id=?", (id,)).fetchone())


def listing(db, states=OPEN, kinds=None, limit=200):
    """Newest first; states=None or kinds=None means all."""
    sql, args = "SELECT * FROM actions WHERE 1", []
    for col, values in (("state", states), ("kind", kinds)):
        if values is not None:
            values = (values,) if isinstance(values, str) else tuple(values)
            sql, args = sql+f" AND {col} IN ({','.join('?'*len(values))})", args+list(values)
    return [_row(r) for r in db.execute(sql+" ORDER BY created DESC, id DESC LIMIT ?", (*args, int(limit)))]


def _log(db, a, verb, source, payload=None, bus=None, by=None):
    """Inside the caller's transaction: the action.<verb> event (from bus, else source) and one journal approval entry.
    Every step after the request answers the newest one before it, so a decision points at what was asked."""
    item = f"action:{a.id}"
    src = lucy_message.door(by) if by in DOORS else "lucytop:actions" if verb in ("expired", "stale") else lucy_message.speaker(a.source, "proposals")
    lucy_store.publish(db, f"action.{verb}", bus or source, {"id": a.id, "kind": a.kind, "risk": a.risk, "state": a.state,
                                                              "title": a.title, **(payload or {})}, commit=False, src=src, item=item,
                       cause=None if verb in ("proposed", "recorded") else lucy_message.about(db, item, ("action.*",)))
    lucy_journal.record_now(db, source, "approval", f"{verb} {a.kind} #{a.id}: {a.title}", refs={"action": a.id})


def _said(db, a, verb, by=None, payload=None):
    """_log as whoever did it (speaker(): the owner door, else the proposer)."""
    bus, source = speaker(a, by)
    _log(db, a, verb, source, payload, bus=bus, by=by)


def _check(kind, risk, by=None):
    if kind not in KINDS:
        raise ValueError(f"unknown action kind {kind!r}")
    if risk not in RISKS:
        raise ValueError(f"unknown action risk {risk!r}")
    if by is not None and by not in DOORS:
        raise ValueError(f"not an owner door: {by!r}")


def _insert(db, kind, title, risk, source, payload, target_base, created, expires, state, decided_at=None, decided_by=None):
    payload = lucy_store.mask_lines(payload)   # line breaks kept: a multi-line argument stays as the owner sees it
    return db.execute("INSERT INTO actions(kind,title,risk,source,payload,args_hash,target_base,created,expires,state,"
                      "decided_at,decided_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      (kind, _text(title), risk, _text(source), json.dumps(payload, sort_keys=True), digest(payload),
                       None if target_base is None else _text(target_base), created, expires, state, decided_at,
                       decided_by)).lastrowid


def propose(db, kind, title, risk, source, payload: dict, *, target_base: str | None = None, ttl: float | None = None) -> int:
    _check(kind, risk)
    now = _now()
    with _write(db):
        i = _insert(db, kind, title, risk, source, payload, target_base, now,
                    now+float(ttl or lucy_config.get("actions.ttl_seconds")), "proposed")
        _said(db, get(db, i), "proposed")
    return i


def _move(db, id, frm, to, verb, by=None, note=None, where="", args=(), strict=True, **cols):
    """One guarded transition inside the caller's transaction: only from a state in frm (and the extra `where`).
    Returns the updated Action; a row that is gone or already moved raises ValueError, or returns None (strict=False)."""
    sets = {"state": to, **cols, **({"note": _text(note)} if note is not None else {})}
    if db.execute(f"UPDATE actions SET {', '.join(k+'=?' for k in sets)} WHERE id=? AND state IN ({','.join('?'*len(frm))})"
                  + where, (*sets.values(), id, *frm, *args)).rowcount != 1:
        if not strict:
            return None
        raise _moved(db, id)
    a = get(db, id)
    _said(db, a, verb, by)
    return a


def _moved(db, id):
    a = get(db, id)
    return ValueError("no such action" if a is None else f"action #{id} is {a.state}")


def _expired(db, id, by):
    with _write(db):
        _move(db, id, ("proposed",), "expired", "expired", by, strict=False)
    return ValueError("expired")


def _stale(db, id, frm, by, reason):
    reason = _text(reason)
    with _write(db):
        if _move(db, id, frm, "stale", "stale", by, note=reason, strict=False) is None:
            raise _moved(db, id)
    return ValueError(reason)


def approve(db, id, by, check: Callable[[Action], str | None] | None = None) -> Action:
    """Only from proposed and only through an owner door. Past its expiry (also when check() outlasts it) it turns
    expired; a check reason turns it stale (note = the reason, masked). Both raise ValueError. Approval is not the
    last gate: start() takes the same check before an action runs, and a draft's apply re-checks its base hash."""
    if by not in DOORS:
        raise ValueError(f"not an owner door: {by!r}")
    a = get(db, id)
    if a is None or a.state != "proposed":
        raise _moved(db, id)
    if _now() > a.expires:
        raise _expired(db, id, by)
    reason = check(a) if check else None
    if reason:
        raise _stale(db, id, ("proposed",), by, reason)
    now = _now()
    with _write(db):
        a = _move(db, id, ("proposed",), "approved", "approved", by, where=" AND expires>=?", args=(now,), strict=False,
                  decided_at=now, decided_by=by)
    if a is not None:
        return a
    a = get(db, id)
    if a is not None and a.state == "proposed":
        raise _expired(db, id, by)
    raise _moved(db, id)


def reject(db, id, by) -> Action:
    if by not in DOORS:
        raise ValueError(f"not an owner door: {by!r}")
    with _write(db):
        return _move(db, id, ("proposed", "approved"), "rejected", "rejected", by, decided_at=_now(), decided_by=by)


def _ids(db, sql, args=()):
    return [r[0] for r in db.execute(sql, args)]


def expire(db, now) -> int:
    """Every proposed action past its expiry -> expired. Rows decided meanwhile are skipped. Returns rows moved."""
    ids = _ids(db, "SELECT id FROM actions WHERE state='proposed' AND expires<?", (now,))
    if not ids:
        return 0
    with _write(db):
        return sum(_move(db, i, ("proposed",), "expired", "expired", where=" AND expires<?", args=(now,), strict=False)
                   is not None for i in ids)


def start(db, id, check: Callable[[Action], str | None] | None = None) -> bool:
    """approved -> running; False while actions are paused or the row is not approved. A check reason (the target or
    arguments changed since approval) turns it stale instead, and it never runs."""
    if _blocked(db):
        return False
    return _begin(db, id, check)


def _begin(db, id, check=None):
    """approved -> running with start()'s re-check but no pause gate: an owner door carrying out its own approval
    (an optimizer proposal applied from the CLI)."""
    a = get(db, id)
    if a is None or a.state != "approved":
        return False
    reason = check(a) if check else None
    if reason:
        try:
            _stale(db, id, ("approved",), None, reason)
        except ValueError:
            pass
        return False
    with _write(db):
        return _move(db, id, ("approved",), "running", "started", strict=False) is not None


def finish(db, id, ok: bool, result_ref=None, note="") -> None:
    with _write(db):
        _move(db, id, ("running",), "done" if ok else "failed", "finished", note=note,
              result_ref=None if result_ref is None else _text(result_ref))


def record_decided(db, kind, title, risk, source, payload, by, ok: bool) -> int:
    """A row born closed (done/failed): Lucy's native tool calls, dashboard_confirm answers."""
    _check(kind, risk, by)
    now = _now()
    with db:
        i = _insert(db, kind, title, risk, source, payload, None, now, now, "done" if ok else "failed", now, by)
        _log(db, get(db, i), "recorded", JOURNAL_SOURCE[by])
    return i


SELF_APPLIED = ("optimizer", "rollback")   # the kinds a guarded self-modification row may have (✓ promoted, ↺ gone back)


def record_self_applied(db, kind, title, payload, source="librarian") -> int:
    """A row born done for a guarded self-modification (knowledge/selfmod.py): ✓ a promotion (kind optimizer) or ↺ a
    revert or restore (kind rollback), decided_by "selfmod", so the owner sees every self-applied change in Command &
    Decisions. Never an owner door, never open, never decided again. Inside the caller's transaction (its version rows
    and this row commit together)."""
    _check(kind, "safe")
    if kind not in SELF_APPLIED:
        raise ValueError(f"not a self-modification kind: {kind!r}")
    now = _now()
    i = _insert(db, kind, title, "safe", source, payload, None, now, now, "done", now, "selfmod")
    _log(db, get(db, i), "recorded", source)
    return i


def reconcile(db) -> int:
    """Every running action (its runner died) -> unknown, note "interrupted"; never retried."""
    ids = _ids(db, "SELECT id FROM actions WHERE state='running'")
    if not ids:
        return 0
    with _write(db):
        return sum(_move(db, i, ("running",), "unknown", "finished", note="interrupted", strict=False) is not None
                   for i in ids)


def counts(db, now) -> dict:
    """{"open", "soon" (proposed, expiring within actions.soon_seconds), "deletes" (open with risk deletes)}."""
    soon = now+float(lucy_config.get("actions.soon_seconds"))
    r = db.execute("SELECT COUNT(*), SUM(state='proposed' AND expires>=? AND expires<=?), SUM(risk='deletes') FROM actions "
                   f"WHERE state IN ({','.join('?'*len(OPEN))})", (now, soon, *OPEN)).fetchone()
    return {"open": r[0] or 0, "soon": r[1] or 0, "deletes": r[2] or 0}


VERBS = ("approve", "reject")
AT_ONCE = ("draft", "optimizer", "command", "shortcut", "memory", "service", "erase", "newtool")   # carried out by the deciding door itself; tool/model by
# the task runner
OWNER = ("draft", "command", "optimizer", "shortcut", "memory", "service", "erase", "newtool")   # the owner's own act at an owner door: never paused (a draft
# or an optimizer proposal applies, a command goes to Lazy, a shortcut is stored, a model's memory proposal is written);
# F12 pauses background AI work only
LUCY_REFUSED = ("command", "memory", "model", "service", "erase", "newtool")   # approved only at the owner's own doors, never through Lucy's approve (lucy-prompt):
# a command runs on the machine; a memory's model-written text would enter every voice's context; a model action spends
# the machine's memory or deletes (models/actions.py: Lucy files them, the owner decides); a service action starts, stops or
# restarts a launchd service (B16, ui/services.py: a voice only proposes, the owner decides); an erase removes things
# everywhere, history included (doc 51 ruling (a): only the owner forgets; a voice files the Decision); a newtool is code
# the voices will run (Beta 3 M1: only the owner approves a tool)
LUCY_REFUSED_DRAFTS = ("stack",)   # draft kinds approved only in Control (F8), never by a voice: an approved stack draft is
# written as the owner (plan 42 T5), so a voice approving its own would launder instructions/ or fixed text
WAITING = "paused (F12): waiting for resume"


def _command_text(a):
    args = a.payload.get("args")
    text = args.get("cmd") if isinstance(args, dict) else a.payload.get("command")
    if not isinstance(text, str) or not text:
        raise ValueError(f"action #{a.id} holds no command")
    return text


def _carry(db, a):
    """Run an approved draft/optimizer/command/shortcut/memory action now (start -> finish); ValueError (failed) when it
    cannot. What it publishes answers the decision."""
    with lucy_message.work(lucy_message.about(db, f"action:{a.id}", ("action.*",))):
        return _carried(db, a)


def _carried(db, a):
    check = _check_for(db, a)
    if not (_begin(db, a.id, check) if a.kind in OWNER else start(db, a.id, check)):
        raise _moved(db, a.id) if get(db, a.id).state != "approved" else ValueError(WAITING)
    try:
        if a.kind == "draft":
            import lucytop.lucy.drafts as lucy_drafts
            out, note = lucy_drafts.carry(a.payload.get("draft"), "apply", a.decided_by or "control"), ""
        elif a.kind == "optimizer":
            import lucytop.lazy.optimize as lazy_optimize
            out, note = lazy_optimize.operate(["apply", str(int(a.payload.get("version")))], None), ""
        elif a.kind == "shortcut":   # payload {name, chain (the parsed chain, masked), why, base}: stored, never run
            import lucytop.llm.chains as lucy_chains
            out, note = lucy_chains.save(db, a), "stored"
        elif a.kind == "memory":
            import lucytop.knowledge.memory as lucy_memory
            out = lucy_memory.carry(db, a.payload)
            note = out
        elif a.kind == "erase":   # doc 51 ruling (a): the owner's forget, at the owner door that approved it
            import lucytop.knowledge.erase as lucy_erase
            got = lucy_erase.erase(a.payload.get("items") or [], by=a.decided_by or "control",
                                   passages=a.payload.get("passages") or (), db=db)
            out = note = lucy_erase.describe(got).replace("will erase", "erased")
        elif a.kind == "newtool":   # Beta 3 M1: a voice's tool, written and approved by its hash (plane/toolhost.py)
            import lucytop.plane.toolhost as lucy_toolhost
            out = note = lucy_toolhost.carry(a, a.decided_by or "control")
        elif a.kind == "service":   # a user agent: ui/services.py act() (live re-check, the fixed launchctl line, journal)
            import lucytop.ui.services as lucy_services
            out = lucy_services.carry(a.payload, "control")
            note = out
        else:
            import lucytop.lucy.mcp as lucy_mcp
            from lucytop.plane import api
            try:
                with api.Client(owner=True) as client:
                    client.request("pty.draft", {"command":_command_text(a)})
                out = "OK: handed to daemon Lazy without Enter"
            except (FileNotFoundError, ConnectionRefusedError):
                out = lucy_mcp.lazy_put(_command_text(a))
            if out.startswith("Error"):
                raise ValueError(out.removeprefix("Error: "))
            out, note = "handed to Lazy: the owner's Enter runs it", "handed to Lazy"
    except Exception as exc:
        finish(db, a.id, False, note=f"{type(exc).__name__}: {exc}" if not isinstance(exc, ValueError) else str(exc))
        raise ValueError(str(exc)) from None
    finish(db, a.id, True, note=note)
    return out


def _check_for(db, a):
    """The re-check before an at-once action is approved and carried out: a draft's target unchanged, a shortcut's
    approved version unmoved (llm/chains.py check), a memory proposal's memories still there (knowledge/memory.py stale)."""
    if a.kind == "draft":
        return _draft_check
    if a.kind == "shortcut":
        import lucytop.llm.chains as lucy_chains
        return lucy_chains.check
    if a.kind == "model":
        return _model_check
    if a.kind == "memory":
        import lucytop.knowledge.memory as lucy_memory
        return lambda x: lucy_memory.stale(db, x.payload)
    if a.kind == "erase":   # what the owner saw is what is erased
        return lambda x: "arguments changed since approval" if x.args_hash != digest(x.payload) else None
    if a.kind == "newtool":   # what the owner read is what is approved
        import lucytop.plane.toolhost as lucy_toolhost
        return lambda x: "arguments changed since approval" if x.args_hash != digest(x.payload) else lucy_toolhost.stale(x)
    if a.kind == "service" or (a.kind == "command" and "service" in a.payload):   # B16: never-touch list, live re-check
        import lucytop.ui.services as lucy_services
        return lambda x: ("arguments changed since approval" if x.args_hash != digest(x.payload) else
                          lucy_services.stale(x.payload, x.kind))
    return None


MODEL_VERBS = ("load", "unload", "pull", "remove", "stop", "switch")   # what an approved model action may carry out (models/actions.py)
LIBRARIAN_VERBS = ("reembed", "install")   # model actions the librarian carries out itself (knowledge/embed.py step_switch), never the
MODEL_VERBS += LIBRARIAN_VERBS   # task runner: a re-embed of one or more kinds (plan 35 T3, design 26 §4.10); install: the
# initialization consent's MiniLM download through core/install.py step_model (plan 35 T14, knowledge/init.py)


def _model_check(a):
    """A model action at approval and again before it runs: its arguments unchanged since it was proposed and a verb
    the runner carries out. Whether the server still runs is re-checked live by the runner's carry (failed, never
    stale: "server not running")."""
    if a.args_hash != digest(a.payload):
        return "arguments changed since approval"
    if a.payload.get("verb") not in MODEL_VERBS:
        return f"unknown model verb {a.payload.get('verb')!r}"
    return None


def _draft_check(a):
    import lucytop.lucy.drafts as lucy_drafts
    try:
        d = lucy_drafts.load(a.payload.get("draft"))
    except ValueError as exc:
        return str(exc)
    return lucy_drafts.CHANGED if lucy_drafts.changed(d) else None


def decide(db, id, verb, by) -> str:
    """The one function every owner door calls. approve: a draft is applied (its target unchanged), an optimizer
    proposal applied, a command typed into Lazy without Enter, a model's memory proposal written (knowledge/memory.py)
    (commands, memory proposals and model actions are never approved through Lucy: by lucy-prompt is refused), a shortcut stored as
    the document chain:<name> (stale when the approved version moved since; never run here);
    tool/model rows are only approved, the task runner carries them out (it waits while F12 pauses). Drafts, optimizer
    proposals and commands (OWNER) are the owner's own act and are never paused. reject: the row is rejected and its
    draft or optimizer proposal withdrawn.
    Returns a one-line outcome; ValueError with the reason when refused."""
    if verb not in VERBS:
        raise ValueError(f"verb must be one of {', '.join(VERBS)}")
    if by not in DOORS:
        raise ValueError(f"not an owner door: {by!r}")
    a = get(db, id)
    if a is None:
        raise ValueError("no such action")
    if a.kind == "draft" and a.payload.get("kind") in LUCY_REFUSED_DRAFTS and by == "lucy-prompt":   # plan 42 T5, both verbs
        raise ValueError(f"{verb} {a.payload.get('kind')} drafts in Lucy Control (F8)")
    if a.kind in LUCY_REFUSED and by == "lucy-prompt":   # hotfix: a voice never decides these, approve or reject
        raise ValueError(f"{verb} " + {"command": "commands", "memory": "memories", "model": "model actions", "service": "service actions", "erase": "erases", "newtool": "new tools"}[a.kind] + " in Lucy Control")
    if a.kind == "shortcut" and a.payload.get("habit") and by == "lucy-prompt":   # doc 51 mechanism 12: a habit runs its
        raise ValueError(f"{verb} habits in Lucy Control")   # steps (commands too) with no voice: never a voice's approval
    if verb == "reject":
        reject(db, id, by)
        if a.kind == "draft":
            import lucytop.lucy.drafts as lucy_drafts
            try:
                return lucy_drafts.carry(a.payload.get("draft"), "reject")
            except ValueError:
                pass
        elif a.kind == "optimizer":
            import lucytop.lazy.optimize as lazy_optimize
            try:
                lazy_optimize.operate(["rollback", str(int(a.payload.get("version")))], None)
            except (ValueError, TypeError):
                pass
        return f"rejected #{id} {a.kind}: {a.title}"
    if a.kind in AT_ONCE:
        if a.kind not in OWNER and _blocked(db):
            raise ValueError(WAITING)
        return _carry(db, approve(db, id, by, _check_for(db, a)))
    if a.kind in ("tool", "model"):
        approve(db, id, by, _check_for(db, a))
        return f"approved #{id} {a.kind}: " + (WAITING if _blocked(db) else "the task runner carries it out")
    raise ValueError(f"{a.kind} actions are not decided yet")
