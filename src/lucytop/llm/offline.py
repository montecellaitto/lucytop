"""AI offline (owner beta B48): when a provider answers "unavailable" (no CLI, not signed in, auth refused), background
model work backs off and the views say so, instead of retrying every few seconds and showing "ready" or "idle".

The task runner (plane/tasks.py) marks a provider on an unavailable outcome: store meta `llm.offline`
{provider: {since, at, streak, reason, until}}, the hold doubling from llm.unavailable_backoff_seconds up to
llm.unavailable_backoff_max_seconds (floors in code). While a provider is held its background runs wait queued (so dreaming
and the mind loop queue nothing new: one open run per task); once the hold is over the next run is the probe. Any ok call
to that provider after the mark (a task, Lazy, a probe) ends the outage: settle() clears it and says so once; signing in
(the voices' provider's local account record appearing) ends the wait at once (B58).

state() is what the views read (status line, Home, the Mind window, F8 AI): the mark while no ok call came after it, else
the provider's newest decisive call when that was unavailable. Wording: llm.offline.* (config)."""
import json
import time

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store

META = "llm.offline"
FLOOR_SECONDS, FLOOR_MAX = 5.0, 60.0   # floors in code under llm.unavailable_backoff_seconds and _max_seconds
DECISIVE = ("ok", "failed", "timeout", "unavailable")   # outcomes that say something about the provider


def delay(streak) -> float:
    """Seconds a provider is held after its streak-th unavailable answer in a row: base x 2^(streak-1), capped."""
    base = max(FLOOR_SECONDS, float(lucy_config.get("llm.unavailable_backoff_seconds")))
    most = max(base, FLOOR_MAX, float(lucy_config.get("llm.unavailable_backoff_max_seconds")))
    return min(most, base*2**min(30, max(0, int(streak)-1)))


def entries(db) -> dict:
    got = lucy_store._get_meta(db, META)
    return got if isinstance(got, dict) else {}


def _save(db, got):
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (META, json.dumps(got)))


def mark(db, provider, reason, now=None, signed=None) -> dict:
    """One more unavailable answer from provider (inside the caller's transaction): its entry, streak and until.
    signed: whether the provider looked signed in then (None: unknown); held() ends the wait once it does (B58)."""
    now = time.time() if now is None else now
    got = entries(db)
    old = got.get(provider) or {}
    streak = int(old.get("streak") or 0)+1
    got[provider] = entry = {"since": old.get("since") or now, "at": now, "streak": streak, "until": now+delay(streak),
                             "reason": lucy_store.mask_text(str(reason or "unavailable"))[0][:200], "signed": signed}
    _save(db, got)
    return entry


def clear(db, provider) -> dict | None:
    """Forget provider's outage (inside the caller's transaction); its entry when it had one."""
    got = entries(db)
    entry = got.pop(provider, None)
    if entry is not None:
        _save(db, got)
    return entry


def _answered(db, provider, at):
    return db.execute("SELECT 1 FROM llm_calls WHERE provider=? AND outcome='ok' AND at>? LIMIT 1", (provider, at)).fetchone()


def settle(db) -> list:
    """Providers whose outage an ok call ended after their mark (any caller's): cleared; returns [(provider, entry)]."""
    out = [(p, e) for p, e in entries(db).items() if _answered(db, p, float(e.get("at") or 0))]
    for p, _ in out:
        clear(db, p)
    return out


def held(db, provider, now=None, signed_in=None) -> bool:
    """True while provider's background runs wait (its hold not over and no ok call since). signed_in (B58): a check
    that the provider is signed in now; when it was not at the mark and is now, the wait ends (the next run probes)."""
    e = entries(db).get(provider)
    now = time.time() if now is None else now
    if not (e and now < float(e.get("until") or 0)) or _answered(db, provider, float(e.get("at") or 0)):
        return False
    try:
        return not (e.get("signed") is False and signed_in is not None and signed_in())
    except Exception:
        return True


def state(db, provider=None, now=None) -> dict | None:
    """None while provider (default llm.offline.provider, the voices' own) is available as far as anyone knows; else
    {reason, since, until (None: nothing held), held}."""
    provider = provider or str(lucy_config.get("llm.offline.provider"))
    now = time.time() if now is None else now
    e = entries(db).get(provider)
    if e and not _answered(db, provider, float(e.get("at") or 0)):
        return {"reason": e.get("reason"), "since": e.get("since"), "until": e.get("until"), "held": now < float(e.get("until") or 0)}
    q = ",".join("?"*len(DECISIVE))
    row = db.execute(f"SELECT outcome, at, task FROM llm_calls WHERE provider=? AND outcome IN ({q}) ORDER BY id DESC LIMIT 1",
                     (provider, *DECISIVE)).fetchone()
    if row is None or row[0] != "unavailable":
        return None
    why = db.execute("SELECT error FROM tasks WHERE id=?", (row[2],)).fetchone() if row[2] else None
    reason = str(why[0]).partition("unavailable: ")[2] if why and why[0] else ""
    return {"reason": reason or "unavailable", "since": row[1], "until": None, "held": False}


def down(db) -> bool:
    """True while the voices' provider is unavailable (state() for llm.offline.provider): the banners read this."""
    try:
        return state(db) is not None
    except Exception:
        return False


def words(key, **values) -> str:
    """llm.offline.<key> with ${name} values filled in (string.Template, missing ones left as written)."""
    from string import Template
    return Template(str(lucy_config.get("llm.offline."+key))).safe_substitute(**values)


def doing(task) -> str:
    """What a task does, for the explained line ("couldn't reflect"): llm.offline.doing, else "run <task>"."""
    return str((lucy_config.get("llm.offline.doing") or {}).get(task) or f"run {task}")
