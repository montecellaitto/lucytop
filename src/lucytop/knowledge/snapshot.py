"""State-of-mind snapshots on notable events (plan 35 T5; design 26 §4.2 "a snapshot of a state of mind", design 33 §F.5).

On a NOTABLE event (in code: a focus closed, an approved Decision, an episode that ended in an error, the owner's pin)
snapshot(voice, reason) keeps what the voice had in mind at that moment: its working set (mind.working_set) and its
focus (the open one, or the named task's) become ONE memory of form `snapshot`, dormant from the start, written through memory.remember (rule 2
of design 33 §F.5: the core is written only through core operations), source the voice, with an `about` link to every
memory the working set cites (memory nodes and their pointers, resolved through supersedes). The text is masked by
remember and cut at `mind.snapshot_chars`; at most `mind.snapshots_per_day` snapshots are written per (local) day, the
rest are skipped (None). Nothing is deleted (I8), no model is called, and an empty mind writes nothing.
Wiring into the mind loop is plan 35 T11's job."""
import time

import lucytop.core.config as lucy_config
import lucytop.core.text as lucy_layout
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.monologue as lucy_monologue

NOTABLE = {"focus_closed": "focus closed", "decision_approved": "a Decision approved",
           "episode_error": "an episode ended in an error", "pin": "the owner pinned something"}
FORM = "snapshot"


def setting(key):
    return lucy_config.get("mind."+key)


def today(state, now):
    """Snapshots written since the local midnight at or before now."""
    return state.execute("SELECT COUNT(*) FROM memories WHERE form=? AND created>=?",
                         (FORM, lucy_memory._day(now))).fetchone()[0]


def _focus(state, voice, task, now):
    """(task, entries oldest first): the named task's newest entries (a closed focus too), else the open focus."""
    if task:
        rows = lucy_monologue._entries(state, "json_extract(refs, '$.monologue')='focus' AND json_extract(refs, '$.voice')=? "
                                       "AND json_extract(refs, '$.task')=?", (voice, task), int(setting("focus_tail")))
        rows = [r for r in rows if not r.get("done")]
        return (task, list(reversed(rows))) if rows else None
    return lucy_monologue.open_focus(state, voice, now)


def _cited(state, items):
    """The memory ids the working set cites (its memory nodes, then their pointers), resolved, each once."""
    out = []
    for item in items:
        for ref in [item["id"]]+list(item.get("pointers") or []):
            if not str(ref).startswith(lucy_memory.PREFIX):
                continue
            mid, seen = str(ref)[len(lucy_memory.PREFIX):], set()
            while mid and mid not in seen:   # follow supersedes to the memory that holds it now
                seen.add(mid)
                row = state.execute("SELECT supersedes FROM memories WHERE id=?", (mid,)).fetchone()
                if row is None:
                    mid = None
                    break
                if row[0] is None:
                    break
                mid = row[0]
            if mid and mid not in out:
                out.append(mid)
    return out


def text_of(voice, reason, items, focus, now):
    lines = [f"State of mind of {voice} at {time.strftime('%Y-%m-%d %H:%M', time.localtime(now))} ({NOTABLE[reason]})."]
    if items:
        lines.append("Working set:")
        lines += [f"- {i['label']}" + (f": {i['line']}" if i.get("line") and i["line"] != i["label"] else "") for i in items]
    if focus:
        lines.append(f"Focus: {focus[0]}")
        lines += [f"- {e['text']}" for e in focus[1]]
    text, most = "\n".join(lines), max(20, int(setting("snapshot_chars")))
    return lucy_layout.cap(text, most)


def snapshot(voice, reason, *, mind_db, state, task=None, now=None) -> str | None:
    """Keep the voice's state of mind as a snapshot memory on a NOTABLE reason (see the module doc). ValueError for an
    unknown voice or reason; None when today's cap is reached or there is nothing in mind. Returns the memory id."""
    if voice not in lucy_mind.VOICES:
        raise ValueError(f"unknown voice {voice!r} (one of {', '.join(lucy_mind.VOICES)})")
    if reason not in NOTABLE:
        raise ValueError(f"not a notable event: {reason!r} (one of {', '.join(NOTABLE)})")
    now = time.time() if now is None else float(now)
    if today(state, now) >= int(setting("snapshots_per_day")):
        return None
    mind = lucy_mind.Mind(db=mind_db, state=state, clock=lambda: now)
    items = mind.working_set(voice, now=now)
    focus = _focus(state, voice, task, now)
    if not items and not focus:
        return None
    links = [(mid, "about") for mid in _cited(state, items)]
    return lucy_memory.remember(text_of(voice, reason, items, focus, now), FORM, False, voice, links, db=state, now=now, state="dormant")   # a list of what was in mind, not a thought: found, never in mind itself
