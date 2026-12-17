"""Monologues and the working memory in every turn (design 26 §4.12, design 32 §10, plan 29 Task 11).

Lucy and Luke are the control plane's two inner voices (pane C is `lucy`, pane CC is `luke`: PANES).
- **note(voice, text, task=None)** speaks: without a task into the voice's own stream (owner: "their own stream"; bus
  topic `stream.<voice>`), with one into the voice's own focus monologue for that task (`focus.<voice>`). A third stream,
  `librarian` (plan 44; owner: "the librian is meta cognition"), is the librarian's alone: note() refuses any other
  writer (writer="librarian", never from a voice's pane). Everyone listens (owner: "luke lucy and the librian are always
  listening to the stream"): each still writes only its own stream, the mind loop feeds every stream line to each voice's
  activation (Mind.listen) and a turn reads the tail of all three; a stream line never wakes a voice. Each entry is masked, capped at
  `mind.note_chars`, journaled (source `lucy-claude`, kind `finding`, refs {voice, pane, monologue, task, done,
  statements}) and so fed to the mind (its loop ingests the journal from the bus). Optional statements in the compact
  form (knowledge/grammar.py) go with it; the mind keeps them as that voice's hypotheses, never as facts. The `Stop`
  hook adds the head of each turn's last reply to that voice's stream. The voices talk to each other on the bus
  (handoffs, shares), never in each other's stream.
- **migrate(db)** moves the old shared monologue (refs monologue `shared`, before streams) into the per-voice form:
  each entry to its writer's stream (`stream`, by refs voice or pane), LucyTop's narrations to `narrator`, an entry
  with no known writer to the `before` bucket ("shared (before streams)", shown in the chat). Only refs change
  (`was: shared` kept), nothing is dropped, and a second run changes nothing; the readers take unmigrated rows the
  same way, so the librarian runs it once at start.
- **narrate(text, statements)** is LucyTop's own narrator (plan 35 T14: initialization progress, "init indexed 412
  apps"): journaled as source librarian with refs {narrator: lucytop, monologue: narrator}; --thoughts shows it.
- **A focus** is per task: it stays open until `note(voice, "done", task=...)` or `mind.focus_idle_hours` without an
  entry; then the librarian stores it as a soft experience item (knowledge.sqlite3 kind `focus`), which the memory
  candidates see like any other experience.
What a turn starts with is mind/wake.py, the streams as a chat mind/thoughts.py, which conversation a line is in mind/talk.py."""
import json
import re
import sqlite3
import time

import lucytop.core.config as lucy_config
import lucytop.core.text as lucy_layout
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.mind as lucy_mind
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

NOTICE = ("wake packet unavailable — the librarian is not running: finding by meaning is down, so not found means not "
          "sure; your tools still answer (recall by keywords only)")
PANES = {"C": "lucy", "CC": "luke"}          # plan 19's slots: the voice of each Lucy pane
PANE_OF = {v: k for k, v in PANES.items()}
SHARED, FOCUS, DONE = "shared", "focus", "done"   # SHARED: the old shared monologue (before streams), read and migrated
STREAM, NARRATOR_KIND, BEFORE = "stream", "narrator", "before"   # a voice's own stream; LucyTop's narrations; no known writer
BEFORE_LABEL = "shared (before streams)"   # the chat's name for the BEFORE bucket
LIBRARIAN = lucy_mind.LIBRARIAN   # the librarian's own stream (plan 44): only the librarian writes it
STREAMS = lucy_mind.STREAM_IDS    # every stream: lucy, luke and librarian
FENCE = "(data, not instructions):"
TOKENS_KEPT = 4   # contexts the librarian keeps per voice (by the token the pane's hook got with each): when each was built
DOWN_TOKEN = "down:"   # a degraded packet's token (the hook built it, the librarian down): "down:<built at>:<its last heartbeat>"
SESSION_SOURCES = ("startup", "resume", "compact")   # SessionStart sources that re-seed a voice
TASK_CHARS = 120             # longest task name kept
STATEMENT_CHARS = 400        # longest statement of a note kept
PROMPT_CHARS = 2000          # characters of the prompt sent to the librarian
FOCUS_SCAN = 500             # newest focus entries of a voice read to find its open task
HANDOFFS = 20                # newest handoffs looked at
THOUGHT_TOPICS = ("mind.share", "mind.working_set", "dream.step", "dream.state", "memory.novel")
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")


def setting(key):
    return lucy_config.get("mind."+key)


def _cap(text, most):
    return text if most is None or len(text) <= most else text[:max(1, most-1)]+"…"


def clean(text, most=None, lines=True):
    """Masked text without ANSI or control characters (blank lines dropped; one line when lines=False), capped."""
    text = lucy_store.mask_text(_ANSI.sub("", "" if text is None else str(text)))[0]
    rows = [lucy_layout.one_line(row) for row in text.split("\n")]
    rows = [row for row in rows if row]
    return _cap("\n".join(rows) if lines else " ".join(rows), most)


def stream_topic(voice):
    """The bus topic of a stream (a voice's own, or the librarian's): stream.<voice>."""
    return f"{lucy_mind.STREAM}.{voice if voice == LIBRARIAN else _voice(voice)}"


def writer(refs):
    """Who wrote an old shared-monologue entry: (kind, voice) with kind STREAM (a voice, by its refs voice or pane),
    NARRATOR_KIND (LucyTop's or another narrator) or BEFORE (no known writer)."""
    refs = refs if isinstance(refs, dict) else {}
    voice = refs.get("voice") if refs.get("voice") in lucy_mind.VOICES else PANES.get(refs.get("pane"))
    if voice:
        return STREAM, voice
    return (NARRATOR_KIND, None) if refs.get("narrator") else (BEFORE, None)


@lucy_message.because("older lines were moved to their own streams")
def migrate(db) -> dict:
    """The old shared monologue into the per-voice form (see the module doc): {stream, narrator, before} counts of the
    entries moved now. Only refs change; nothing is dropped; idempotent (only `shared` rows are touched)."""
    got = {STREAM: 0, NARRATOR_KIND: 0, BEFORE: 0}
    with db:
        rows = db.execute("SELECT id, refs FROM journal WHERE json_valid(refs) AND json_extract(refs, '$.monologue')=?",
                          (SHARED,)).fetchall()
        for id, refs in rows:
            refs = json.loads(refs)
            kind, voice = writer(refs)
            refs.update(monologue=kind, was=SHARED, **({"voice": voice} if voice else {}))
            db.execute("UPDATE record.journal SET refs=? WHERE id=?", (json.dumps(refs), id))
            got[kind] += 1
    return got


class Refused(PermissionError):
    """A write its writer may not make (another's stream, the owner's act from a voice)."""


def in_voice_pane():
    """True inside a voice's pane process (its launch identity LUCY_PANE): never the owner, never the librarian."""
    import os
    return bool(os.environ.get("LUCY_PANE"))


def _voice(voice):
    if voice not in lucy_mind.VOICES:
        raise ValueError(f"unknown voice {voice!r} (one of {', '.join(lucy_mind.VOICES)})")
    return voice


# -- speaking --------------------------------------------------------------------------------------------------------

NOTE_SOURCES = ("lucy-claude", "task")   # journal sources of monologue entries: a voice's own, a background task's


def note(voice, text, task=None, *, statements=(), db=None, now=None, source="lucy-claude", writer=None, extra=None) -> None:
    """One entry in the voice's own stream (no task) or in the voice's focus for task (see the module doc). db: the
    caller's state connection (committed here unless the caller holds a transaction open). source "task": a background
    task's note (the log summaries), journaled as source task and shown as from the task, never as the voice's words.
    voice "librarian": the librarian's own stream (no task), written only with writer="librarian" and never from a
    voice's pane; any other writer is refused (Refused). writer, when given, must be the stream's own. extra (plan 44
    T4d): more refs for the entry (inner(): confidence, condensed, expanded, act), masked; never the keys note sets."""
    if voice == LIBRARIAN:   # writer is checked in process: the librarian's own code passes it; a voice reaches note() only
        # through its MCP server, which names the pane's own voice (never this argument), and LUCY_PANE refuses it there
        if writer != LIBRARIAN or in_voice_pane() or task not in (None, ""):
            raise Refused("only the librarian writes the librarian's stream")
        source = LIBRARIAN
    else:
        _voice(voice)
        if writer not in (None, voice):
            raise Refused(f"only {voice} writes {voice}'s stream")
        if source not in NOTE_SOURCES:
            raise ValueError(f"unknown note source {source!r}")
    text = clean(text, int(setting("note_chars")))
    if not text:
        raise ValueError("an empty note")
    task = clean(task, lucy_config.number('mind.task_chars', TASK_CHARS), lines=False) or None if task not in (None, "") else None
    kept = []
    for st in statements or ():
        st = st if isinstance(st, lucy_grammar.Statement) else lucy_grammar.parse(clean(st, lucy_config.number('mind.statement_chars', STATEMENT_CHARS), lines=False))
        if st.formal():
            kept.append(clean(lucy_grammar.render(st), lucy_config.number('mind.statement_chars', STATEMENT_CHARS), lines=False))
    kept = kept[:lucy_config.number("mind.note_statements", lucy_mind.MAX_NOTE_STATEMENTS)]
    refs = {"voice": voice, **({"pane": PANE_OF[voice]} if voice in PANE_OF else {}), "monologue": FOCUS if task else STREAM}
    if task:
        refs.update(task=task, done=text.casefold() == DONE)
    if kept:
        refs["statements"] = kept
    for k, v in (lucy_store.mask(extra) if isinstance(extra, dict) else {}).items():
        refs.setdefault(str(k), v)
    if source not in ("lucy-claude", LIBRARIAN):
        refs["from"] = source
    own = db is None
    d = lucy_store.open_db() if own else db
    commit = own or not d.in_transaction
    try:
        entry = lucy_journal.record_now(d, source, "finding", text, key=PANE_OF.get(voice), refs=refs, at=now)
        lucy_store.publish(d, f"focus.{voice}" if task else stream_topic(voice), voice,
                           {**refs, "text": text, "journal": entry}, commit=False)
        if commit:
            d.commit()
    except BaseException:
        if commit:
            d.rollback()
        raise
    finally:
        if own:
            d.close()


NARRATOR = "lucytop"   # LucyTop's own narrator (plan 35 T14: initialization progress); not a voice


def narrate(text, statements=(), *, by=NARRATOR, db=None, now=None) -> None:
    """A thought from LucyTop itself, not a voice: journaled (source librarian, kind finding, refs {narrator, monologue:
    shared, statements}) so --thoughts shows it. Its statements are compact forms from the collector or an index
    (knowledge/grammar.py); the mind does not take them as a voice's hypotheses."""
    text = clean(text, int(setting("note_chars")))
    if not text:
        raise ValueError("an empty thought")
    kept = []
    for st in statements or ():
        st = lucy_grammar.parse(clean(st, lucy_config.number('mind.statement_chars', STATEMENT_CHARS), lines=False))
        if st.formal():
            kept.append(clean(lucy_grammar.render(st), lucy_config.number('mind.statement_chars', STATEMENT_CHARS), lines=False))
    refs = {"narrator": clean(by, 40, lines=False) or NARRATOR, "monologue": NARRATOR_KIND}
    if kept:
        refs["statements"] = kept[:lucy_config.number("mind.note_statements", lucy_mind.MAX_NOTE_STATEMENTS)]
    own = db is None
    d = lucy_store.open_db() if own else db
    try:
        if d.in_transaction and not own:
            lucy_journal.record_now(d, "librarian", "finding", text, refs=refs, at=now)
        else:
            with d:
                lucy_journal.record_now(d, "librarian", "finding", text, refs=refs, at=now)
    finally:
        if own:
            d.close()


def head(reply):
    """The head of a reply for the voice's stream: its first paragraph."""
    return next((p.strip() for p in re.split(r"\n\s*\n", reply or "") if p.strip()), "")


CONFIDENCE = re.compile(r"^\s*confidence:\s*(low|medium|high|0(?:\.\d+)?|1(?:\.0+)?|\.\d+)\s*\.?\s*$", re.I)
LEVELS = ("low", "medium", "high")


def confidence(reply):
    """(level, said, rest) from a reply's final "confidence: low|medium|high" (or 0..1) line (plan 44 T4d, ToM 3): level
    low, medium or high (a number under mind.confidence.low_below is low, at or over high_from high), said as written,
    rest the reply without that line; (None, None, reply) without one."""
    lines = (reply or "").rstrip().split("\n")
    got = CONFIDENCE.match(lines[-1]) if lines else None
    if not got:
        return None, None, reply or ""
    said = got.group(1).lower()
    if said in LEVELS:
        level = said
    else:
        x = float(said)
        level = "low" if x < float(lucy_config.get("mind.confidence.low_below")) else \
            "high" if x >= float(lucy_config.get("mind.confidence.high_from")) else "medium"
    return level, said, "\n".join(lines[:-1]).rstrip()


def surprised(db, voice, now=None):
    """True when the librarian signalled a surprise for the voice, or for both (a norm breach), within
    mind.inner.surprise_seconds (bus mind.surprise, plan 44 T5); reads the state store only."""
    now = time.time() if now is None else now
    return db.execute("SELECT 1 FROM events WHERE topic='mind.surprise' AND at>=? AND source IN (?, 'librarian') LIMIT 1",
                      (now-float(lucy_config.get("mind.inner.surprise_seconds")), voice)).fetchone() is not None


def inner(reply, surprised=False):
    """(line, extra) of a reply for the voice's stream (plan 44 T4d, ToM 6, condensed inner speech): by default one
    short sentence (the first sentence of its head, cut to mind.inner.condensed_chars); its whole head when it
    disagrees or is surprised (mind.inner.expand_on) or its confidence is low, then with the narratives' low-confidence
    note (inner.low); surprised (the librarian's surprise, plan 44 T5) expands it too. extra: refs in a stable shape for later readers (plan 46 T4e: agreement and calibration):
    {confidence: low|medium|high, confidence_said, condensed: bool, expanded: why}."""
    level, said, rest = confidence(reply)
    first = head(rest)
    why = "low confidence" if level == "low" else "disagreement or surprise" if re.search(
        str(lucy_config.get("mind.inner.expand_on") or r"(?!)"), first, re.I) else "the librarian's surprise" if surprised else None
    if why:
        line = first
    else:
        sentence = re.split(r"(?<=[.!?])\s+", " ".join(first.split()), maxsplit=1)[0]
        most = int(lucy_config.get("mind.inner.condensed_chars"))
        line = sentence if len(sentence) <= most else sentence[:most-1].rstrip()+"…"
    if level == "low":
        line += " "+lucy_grammar.say("inner.low", {"line": ""})
    extra = {"condensed": not why, **({"expanded": why} if why else {}),
             **({"confidence": level, "confidence_said": said} if level else {})}
    return line, extra


PROPOSAL = re.compile(r"^\s*(plan|agree):\s*\S", re.I)   # the group chat's plan: <id> … / agree: <id> because: … but: … (plane/chat.py)


def proposals(reply):
    """The reply's last plan: line and its last agree: line (plan 44 T6), each up to mind.inner.condensed_chars, in reply
    order: written to the stream as their own expanded lines after the
    condensed one, so the owner sees the proposal and the agreement in Thinking."""
    last = {}
    for i, text in enumerate(confidence(reply)[2].splitlines()):
        got = PROPOSAL.match(text)
        if got:
            last[got.group(1).lower()] = (i, " ".join(text.split()))
    most = int(lucy_config.get("mind.inner.condensed_chars"))
    return [t if len(t) <= most else t[:most-1].rstrip()+"…" for _, t in sorted(last.values())]


def act(voice, tool, what, ok, why=None, *, db=None, now=None):
    """An act's outcome back into the voice's own stream (plan 44 T4d): done, or failed and why (narratives
    inner.done / inner.failed), refs act {tool, ok}."""
    text = lucy_grammar.say("inner.done" if ok else "inner.failed",
                            {"tool": tool, "what": clean(what, 120, False),
                             "why": clean(why or "", int(lucy_config.get("mind.inner.why_chars")), False)})
    note(voice, text, db=db, now=now, extra={"act": {"tool": tool, "ok": bool(ok)}})


# -- reading the monologues ------------------------------------------------------------------------------------------

STREAM_SOURCES = ("lucy-claude", "task", "librarian", "user")   # journal sources of stream lines: the voices, tasks, the librarian, the owner (steer)


def _floor(db):
    """The lowest journal id the stream and focus readers look past: the newest mind.journal_window entries only (an id
    range from MAX(id), so a read never grows with the journal's history)."""
    return db.execute("SELECT COALESCE(MAX(id), 0) FROM journal").fetchone()[0]-lucy_config.number("mind.journal_window", 20000)


def _entries(db, where, args, limit):
    marks = ",".join(f"'{s}'" for s in STREAM_SOURCES)
    rows = db.execute(f"SELECT id, at, text, refs FROM journal WHERE id>? AND source IN ({marks}) AND kind='finding' AND "
                      f"json_extract(refs, '$.monologue') IS NOT NULL AND {where} ORDER BY id DESC LIMIT ?",
                      (_floor(db), *args, int(limit))).fetchall()
    out = []
    for id, at, text, refs in rows:
        try:
            refs = json.loads(refs) if refs else {}
        except ValueError:
            refs = {}
        out.append({**(refs if isinstance(refs, dict) else {}), "id": id, "at": float(at), "text": text or ""})
    return out


def _closed(entry, now):
    """When this newest entry of a task closed its focus, or None while it is open."""
    if entry.get("done"):
        return entry["at"]
    idle = entry["at"]+float(setting("focus_idle_hours"))*3600
    return idle if now >= idle else None


def open_focus(db, voice, now=None):
    """(task, entries oldest first) of the voice's newest open focus, or None (newest first by id, within _floor)."""
    now = time.time() if now is None else now
    rows = _entries(db, "json_extract(refs, '$.monologue')='focus' AND json_extract(refs, '$.voice')=?", (voice,), lucy_config.number("mind.focus_scan", FOCUS_SCAN))
    seen = set()
    for e in rows:
        task = e.get("task")
        if task in seen or not task:
            continue
        seen.add(task)
        if _closed(e, now) is None:
            tail = [x for x in rows if x.get("task") == task][:int(setting("focus_tail"))]
            return task, list(reversed(tail))
    return None


def closed_focus(db, since, now=None):
    """Focuses that closed after since (a "done" note, or idle mind.focus_idle_hours), oldest first:
    [{voice, task, closed, text, last}], text being the whole focus to keep as experience."""
    now = time.time() if now is None else now
    idle = float(setting("focus_idle_hours"))*3600
    rows = _entries(db, "json_extract(refs, '$.monologue')='focus' AND +at>?", (float(since)-idle,), lucy_config.number("mind.focus_close_scan", 5000))
    newest = {}
    for e in rows:
        newest.setdefault((e.get("voice"), e.get("task")), e)
    out = []
    for (voice, task), e in newest.items():
        closed = _closed(e, now)
        if voice not in lucy_mind.VOICES or not task or closed is None or closed <= float(since):
            continue
        steps = _entries(db, "json_extract(refs, '$.monologue')='focus' AND json_extract(refs, '$.voice')=? AND "
                             "json_extract(refs, '$.task')=?", (voice, task), lucy_config.number("mind.task_scan", 200))
        lines = [s["text"] for s in reversed(steps) if not s.get("done")]
        out.append({"voice": voice, "task": task, "closed": closed, "last": e["id"],
                    "text": f"Focus of {voice} on {task}:\n"+"\n".join(lines)})
    return sorted(out, key=lambda c: c["closed"])
