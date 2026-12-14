"""The action lifecycle: one row in the store's actions table for everything that waits on the owner (drafts, tool and
command elevations, rollbacks, optimizer proposals), plus rows recorded already decided (Lucy's native tool calls,
dashboard_confirm answers). Payloads are masked before they are stored, hashed, published or journaled. Only an owner
door (DOORS) decides; every transition publishes action.<verb> and journals kind approval."""
import hashlib
import json
import time
from typing import Callable, NamedTuple

import lucytop.core.config as lucy_config
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store

KINDS = ("draft", "tool", "model", "command", "rollback", "shortcut", "optimizer")
RISKS = ("safe", "spends", "deletes")
OPEN = ("proposed", "approved", "running")
STATES = OPEN+("rejected", "expired", "stale", "done", "failed", "unknown")
DOORS = ("control", "lucy-prompt", "lazy", "cli")
JOURNAL_SOURCE = {"control": "control", "lucy-prompt": "lucy-claude", "lazy": "lazy", "cli": "user"}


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
    """pause.blocks(db, "action") once plan 20 Task 2 adds plane/pause.py; until then nothing pauses actions."""
    try:
        import lucytop.plane.pause as lucy_pause
    except ModuleNotFoundError as exc:
        if exc.name != "lucytop.plane.pause":
            raise
        return False
    return lucy_pause.blocks(db, "action")


def digest(payload):
    """sha256 of the masked payload as sorted JSON: what an approval binds to."""
    return hashlib.sha256(json.dumps(lucy_store.mask(payload), sort_keys=True).encode()).hexdigest()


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


def _log(db, a, verb, source, payload=None):
    """Inside the caller's transaction: the action.<verb> event and one journal approval entry."""
    lucy_store.publish(db, f"action.{verb}", source, {"id": a.id, "kind": a.kind, "risk": a.risk, "state": a.state,
                                                       "title": a.title, **(payload or {})}, commit=False)
    lucy_journal.record_now(db, source, "approval", f"{verb} {a.kind} #{a.id}: {a.title}", refs={"action": a.id})


def _check(kind, risk, by=None):
    if kind not in KINDS:
        raise ValueError(f"unknown action kind {kind!r}")
    if risk not in RISKS:
        raise ValueError(f"unknown action risk {risk!r}")
    if by is not None and by not in DOORS:
        raise ValueError(f"not an owner door: {by!r}")


def _insert(db, kind, title, risk, source, payload, target_base, created, expires, state, decided_at=None, decided_by=None):
    payload = lucy_store.mask(payload)
    return db.execute("INSERT INTO actions(kind,title,risk,source,payload,args_hash,target_base,created,expires,state,"
                      "decided_at,decided_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      (kind, _text(title), risk, _text(source), json.dumps(payload, sort_keys=True), digest(payload),
                       target_base, created, expires, state, decided_at, decided_by)).lastrowid


def propose(db, kind, title, risk, source, payload: dict, *, target_base: str | None = None, ttl: float | None = None) -> int:
    _check(kind, risk)
    now = _now()
    with db:
        i = _insert(db, kind, title, risk, source, payload, target_base, now,
                    now+float(ttl or lucy_config.get("actions.ttl_seconds")), "proposed")
        _log(db, get(db, i), "proposed", "control")
    return i


def _move(db, id, frm, to, verb, by=None, note=None, **cols):
    """One transition inside the caller's transaction: only from a state in frm. Returns the updated Action."""
    sets = {"state": to, **cols, **({"note": _text(note)} if note is not None else {})}
    if db.execute(f"UPDATE actions SET {', '.join(k+'=?' for k in sets)} WHERE id=? AND state IN ({','.join('?'*len(frm))})",
                  (*sets.values(), id, *frm)).rowcount != 1:
        a = get(db, id)
        raise ValueError("no such action" if a is None else f"action #{id} is {a.state}")
    a = get(db, id)
    _log(db, a, verb, JOURNAL_SOURCE.get(by, "control"))
    return a


def approve(db, id, by, check: Callable[[Action], str | None] | None = None) -> Action:
    """Only from proposed and only through an owner door. Past its expiry it turns expired; a check reason turns it
    stale (note = the reason). Both raise ValueError."""
    if by not in DOORS:
        raise ValueError(f"not an owner door: {by!r}")
    a = get(db, id)
    if a is None or a.state != "proposed":
        raise ValueError("no such action" if a is None else f"action #{id} is {a.state}")
    now = _now()
    if now > a.expires:
        with db:
            _move(db, id, ("proposed",), "expired", "expired", by)
        raise ValueError("expired")
    reason = check(a) if check else None
    if reason:
        with db:
            _move(db, id, ("proposed",), "stale", "stale", by, note=reason)
        raise ValueError(reason)
    with db:
        return _move(db, id, ("proposed",), "approved", "approved", by, decided_at=now, decided_by=by)


def reject(db, id, by) -> Action:
    if by not in DOORS:
        raise ValueError(f"not an owner door: {by!r}")
    with db:
        return _move(db, id, ("proposed", "approved"), "rejected", "rejected", by, decided_at=_now(), decided_by=by)


def expire(db, now) -> int:
    ids = [r[0] for r in db.execute("SELECT id FROM actions WHERE state='proposed' AND expires<?", (now,))]
    with db:
        for i in ids:
            _move(db, i, ("proposed",), "expired", "expired")
    return len(ids)


def start(db, id) -> bool:
    """approved -> running; False while actions are paused or the row is not approved."""
    if _blocked(db):
        return False
    try:
        with db:
            _move(db, id, ("approved",), "running", "started")
    except ValueError:
        return False
    return True


def finish(db, id, ok: bool, result_ref=None, note="") -> None:
    with db:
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


def reconcile(db) -> int:
    """Every running action (its runner died) -> unknown, note "interrupted"; never retried."""
    ids = [r[0] for r in db.execute("SELECT id FROM actions WHERE state='running'")]
    with db:
        for i in ids:
            _move(db, i, ("running",), "unknown", "finished", note="interrupted")
    return len(ids)


def counts(db, now) -> dict:
    """{"open", "soon" (proposed, expiring within actions.soon_seconds), "deletes" (open with risk deletes)}."""
    soon = now+float(lucy_config.get("actions.soon_seconds"))
    r = db.execute("SELECT COUNT(*), SUM(state='proposed' AND expires>=? AND expires<=?), SUM(risk='deletes') FROM actions "
                   f"WHERE state IN ({','.join('?'*len(OPEN))})", (now, soon, *OPEN)).fetchone()
    return {"open": r[0] or 0, "soon": r[1] or 0, "deletes": r[2] or 0}
