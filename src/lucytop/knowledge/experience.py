"""What is experienced becomes library items (doc 51 mechanism 3, §5 row 3.4; step 1): conversation and stream lines,
episodes and acts are embedded into the knowledge library like any other kind, so recall finds them by meaning.

The exact records stay where they are (§4: the journal, the episodes table, the bus); the library only indexes them,
one doc per record, rebuildable like the rest:
- `line` (doc `line:<journal id>`, or `line:event:<event id>` for the librarian's readable collector line
  `librarian.summary`): a journal row whose `source:kind` is in `knowledge.experience.lines` (the owner's lines, the
  voices' stream lines and replies, the librarian's stream, task notes, what the owner typed into Lazy and its
  replies); a finding counts only as a stream or focus line. Narrations and memory records' own journal lines are
  left out (memories are their own items).
- `act` (doc `act:<journal id>`, or `act:event:<event id>`): a journal row in `knowledge.experience.acts` (tool calls,
  approvals, settings), a stream line that reports an act's outcome (refs act), and a bus act the journal does not
  echo (`knowledge.experience.act_topics`: handoffs, their results, initiative turns, Stacks reads).
- `episode` (doc `episode:<id>`): an ended journal episode, its line and act rows in order (lineage: meta `lines`).
- `change` (doc `change:<first changes rowid>`): one collector write's row changes of a state job (the `changes`
  rows of one host, job and time, as plane/readers.change_detail says each), who `collector`, how sure `fact`, meta
  `job` (so norms.fold archives batches older than their job's norm window, `norms.fold_kinds`). The readings
  themselves stay in the store; a metric job (latest only) has no changes and so no items.

Each item keeps, exactly: who (meta `who`), when (the doc's and chunk's `at` = the record's time, and the title), how
sure (meta `conf`: the line's own confidence when it said one, else what its speaker's words are: `owner` for the
owner's, `unsure who` for a You? line, `unconfirmed` for anyone else's; an act's `ok`), the pointer back to the exact
record (ref `journal <id>` / `event <id>` / `episode <id>`, meta `journal`/`event`/`episode`) and the raw text,
masked (library.upsert_doc masks again). A line or act from a kept-local page (stacks.cloud_ok refuses its refs) or
carrying the local-only mark keeps meta `local_only`, so recall.cloud_safe drops it for a cloud voice (fail closed).
Doc 51 step 2's accessibility, confidence and lineage columns are not here: until then these items have the
library's defaults (importance `knowledge.experience.importance`; recency by `knowledge.half_life_days.<kind>`).

The librarian runs pass(): on its own thread, coalesced on bus events (journal.*, episode.ended, librarian.summary;
`knowledge.experience.coalesce_ms`), never on a timer, never while F12 pauses; at most `knowledge.experience.batch`
records per pass from cursors in the library's meta, embedding outside any transaction through the indexers'
embedding path; a backlog goes on at the next pass. A record the journal or the bus no longer holds (retention, the
owner's forget) loses its item at the next pass. No model call."""
import fnmatch
import json
import sqlite3
import time

import lucytop.core.config as lucy_config
import lucytop.knowledge.library as lucy_library
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.store as lucy_store

KINDS = ("line", "episode", "act", "change")   # the library kinds of what is experienced (recall kinds; knowledge.route.*)
SOURCE = "experience"                # their docs' source (library.docs.source)
TOPICS = ("journal.*", "episode.ended", "librarian.summary")   # bus events that start a coalesced pass
VOICE_NAMES = {"C": "lucy", "CC": "luke"}
SPEAKERS = ("owner", "lucy", "luke", "librarian")
CURSORS = ("experience.journal", "experience.event", "experience.episode", "experience.change", "experience.checked")   # library meta: how far each pass got


def setting(key):
    return lucy_config.get("knowledge.experience."+key)


def _loads(text):
    try:
        got = json.loads(text) if text else {}
    except (ValueError, TypeError):
        return {}
    return got if isinstance(got, dict) else {}


def _match(patterns, source, kind):
    return any(fnmatch.fnmatchcase(f"{source}:{kind}", str(p)) for p in patterns or ())


def _kept_local(text, refs):
    """True for a record no cloud model may see: the local-only mark in its text, or refs naming a kept-local page or
    marked local_only (stacks.cloud_ok, the one boundary; as monologue.thoughts asks it)."""
    if lucy_stacks.fenced(text) or lucy_stacks.fenced(json.dumps(refs)):
        return True
    return not lucy_stacks.cloud_ok({k: refs.get(k) for k in ("source", "page", "sources", "local_only", "hints")})


def who(source, kind, refs):
    """Who said or did a journal record: owner, owner? (a You? line), lucy, luke, librarian, or its source."""
    if refs.get("from") == "owner?":
        return "owner?"
    if refs.get("voice") in SPEAKERS:
        return refs["voice"]
    if source == "user" or (source == "lazy" and kind in ("request", "command")):
        return "owner"
    if source == "lucy-claude":
        return VOICE_NAMES.get(refs.get("pane"), source)
    if source == "task":
        return str(refs.get("from") or "task")
    return source


def conf(speaker, refs):
    """How sure, exactly as the record says: its own confidence, else what its speaker's words are."""
    if refs.get("confidence"):
        return str(refs["confidence"])
    return {"owner": "owner", "owner?": "unsure who"}.get(speaker, "unconfirmed")


def _title(kind, speaker, at, sure):
    return f"{kind} · {speaker} · {time.strftime('%Y-%m-%d %H:%M', time.localtime(at))} · {sure}"


def _chunks(text):
    size, most = int(setting("chunk_chars")), int(setting("chunks"))
    text = str(text or "")
    return [text[i:i+size] for i in range(0, min(len(text), size*most), size)]


def classify(source, kind, text, refs):
    """'line', 'act' or None for one journal row."""
    if refs.get("narrator") or refs.get("monologue") == "narrator" or refs.get("memory"):
        return None   # LucyTop's narrations, and memories' own journal lines (memories are items of their own)
    if not str(text or "").strip():
        return None
    if kind == "finding" and refs.get("monologue") not in ("stream", "focus"):
        return None   # a finding that is no stream or focus line (progress notes, init narration)
    if _match(setting("acts"), source, kind) or (refs.get("act") and _match(setting("lines"), source, kind)):
        return "act"
    return "line" if _match(setting("lines"), source, kind) else None


def _journal_doc(row):
    id, at, source, kind, episode, text, refs = row
    refs = _loads(refs)
    item = classify(source, kind, text, refs)
    if item is None:
        return None
    speaker = who(source, kind, refs)
    act = refs.get("act") if isinstance(refs.get("act"), dict) else {}
    sure = ("ok" if act.get("ok") else "failed") if item == "act" and act else conf(speaker, refs)
    meta = {"who": speaker, "at": at, "conf": sure, "journal": id, "source": source, "record": kind,
            **({"episode": episode} if episode else {}), **({"to": refs["to"]} if isinstance(refs.get("to"), list) else {}),
            **({"task": refs["task"]} if refs.get("task") else {}), **({"local_only": True} if _kept_local(text, refs) else {})}
    doc = {"id": f"{item}:{id}", "kind": item, "source": SOURCE, "ref": f"journal {id}", "hard": False, "at": at,
           "title": _title(item, speaker, at, sure), "importance": float(setting("importance")), "meta": meta}
    return doc, _chunks(text)


def _event_text(topic, payload):
    """An event's own words: its text field, else the narrators' sentence for bus.<topic> (as the Happening pane
    says it), else the topic and its short payload."""
    import lucytop.knowledge.grammar as lucy_grammar
    for key in ("text", "what"):
        if isinstance(payload.get(key), str) and payload[key].strip():
            return payload[key]
    record = {k: v for k, v in payload.items() if v not in (None, "", [], {})}
    record.update(topic=topic, last=topic.rsplit(".", 1)[-1])
    parts = topic.split(".")
    try:
        for n in range(len(parts), 0, -1):
            name = ".".join(["bus"]+parts[:n])
            if lucy_grammar.narratives(name) is not None:
                said = lucy_grammar.say(name, record)
                if said:
                    return said
    except Exception:
        pass
    return f"{topic}: {json.dumps(payload, sort_keys=True, ensure_ascii=False)[:300]}"


def _event_doc(row):
    id, at, topic, source, payload = row
    payload = _loads(payload)
    if topic in (setting("summary_topics") or ()):
        item, speaker, sure = "line", "librarian", "unconfirmed"
    elif any(fnmatch.fnmatchcase(topic, str(p)) for p in setting("act_topics") or ()):
        item, speaker = "act", str(payload.get("voice") or source)
        sure = "failed" if payload.get("ok") is False or payload.get("error") else "ok" if payload.get("ok") else "unconfirmed"
    else:
        return None
    text = _event_text(topic, payload)
    page = payload.get("ref") if topic.startswith("stack.") and isinstance(payload.get("ref"), str) else None
    local = _kept_local(text, payload) or (page is not None and not lucy_stacks.cloud_ok(page))
    meta = {"who": speaker, "at": at, "conf": sure, "event": id, "topic": topic, **({"local_only": True} if local else {})}
    doc = {"id": f"{item}:event:{id}", "kind": item, "source": SOURCE, "ref": f"event {id}", "hard": False, "at": at,
           "title": _title(item, speaker, at, sure), "importance": float(setting("importance")), "meta": meta}
    return doc, _chunks(text)


def _episode_doc(state, row):
    """An ended episode: its line and act rows in order ("HH:MM who: text"), within knowledge.experience.chunks."""
    id, started, ended, source = row
    rows = state.execute("SELECT id, at, source, kind, episode, text, refs FROM journal WHERE episode=? ORDER BY id LIMIT ?",
                         (id, int(setting("episode_rows")))).fetchall()
    lines, ids, local, speakers = [], [], False, []
    for r in rows:
        refs = _loads(r[6])
        if classify(r[2], r[3], r[5], refs) is None:
            continue
        speaker = who(r[2], r[3], refs)
        lines.append(f"{time.strftime('%H:%M', time.localtime(r[1]))} {speaker}: {' '.join(str(r[5]).split())}")
        ids.append(r[0])
        local = local or _kept_local(r[5], refs)
        speakers += [speaker] if speaker not in speakers else []
    if not lines:
        return None
    at = float(ended or started or 0)
    meta = {"who": speakers, "at": at, "started": started, "ended": ended, "conf": "unconfirmed", "episode": id,
            "lines": ids, "source": source, **({"local_only": True} if local else {})}
    doc = {"id": f"episode:{id}", "kind": "episode", "source": SOURCE, "ref": f"episode {id}", "hard": False, "at": at,
           "title": _title("episode", ", ".join(speakers), at, f"{len(ids)} lines"),
           "importance": float(setting("importance")), "meta": meta}
    return doc, _chunks("\n".join(lines))


def _change_docs(rows, full):
    """[(doc, chunks)] of the changes rows (rowid, host, job, at, kind, label, before, after), one per write (host, job,
    at); a write the batch cut off (full: the batch was at its limit) is left for the next pass unless it is the only
    one. Returns (docs, the last rowid taken)."""
    import lucytop.plane.readers as lucy_readers
    groups = {}
    for r in rows:
        groups.setdefault((r[1], r[2], r[3]), []).append(r)
    keys = list(groups)
    if full and len(keys) > 1:
        keys = keys[:-1]
    out, last = [], None
    for host, job, at in keys:
        part = groups[(host, job, at)]
        lines = [f"{job}: {kind} {label}" + (f": {d}" if (d := lucy_readers.change_detail(
                 {"kind": kind, "before": before, "after": after})) else "") for _, _, _, _, kind, label, before, after in part]
        meta = {"who": "collector", "at": at, "conf": "fact", "job": job, "host": host, "change": part[0][0],
                "rows": [r[0] for r in part]}
        doc = {"id": f"change:{part[0][0]}", "kind": "change", "source": SOURCE, "ref": f"changes {job}", "hard": False,
               "at": at, "title": _title("change", "collector", at, "fact")+f" · {job}",
               "importance": float(setting("importance")), "meta": meta}
        out.append((doc, _chunks("\n".join(lines))))
        last = part[-1][0]
    return out, last


def _cursor(kdb, key):
    try:
        return float(lucy_library.meta(kdb, key) or 0)
    except ValueError:
        return 0.0


CHECKS = {"journal": "SELECT 1 FROM journal WHERE id=?", "event": "SELECT 1 FROM events WHERE id=?",
          "change": "SELECT 1 FROM changes WHERE rowid=?", "episode": "SELECT 1 FROM episodes WHERE id=?"}


def _gone(kdb, state, most):
    """Items whose exact record the store no longer holds (retention, the owner's forget): removed. Each pass checks
    the next `most` items in turn (library meta experience.checked, wrapping), so every item is looked at again within
    a few passes. Returns the removed doc ids."""
    after = int(_cursor(kdb, "experience.checked"))
    rows = kdb.execute("SELECT rowid, id, meta FROM docs WHERE source=? AND rowid>? ORDER BY rowid LIMIT ?",
                       (SOURCE, after, most)).fetchall()
    out = []
    for _, doc, meta in rows:
        meta = _loads(meta)
        key = "episode" if doc.startswith("episode:") else next((k for k in ("journal", "event", "change") if k in meta), None)
        if key is not None and meta.get(key) is not None and state.execute(CHECKS[key], (meta[key],)).fetchone() is None:
            out.append(doc)
    for doc in out:
        lucy_library.remove_doc(kdb, doc)
    with lucy_library.write(kdb):
        lucy_library.set_meta(kdb, "experience.checked", rows[-1][0] if len(rows) >= most else 0)
    return out


def pass_(kdb, state, embedder, stop=None):
    """One bounded pass (see the module doc): {seen, stored, removed, more}. `more` is True when a cursor stopped at
    the batch limit (the librarian runs the next pass at once, still bounded)."""
    import lucytop.knowledge.embed as lucy_embed
    import lucytop.knowledge.indexers as lucy_indexers
    most = max(1, int(setting("batch")))
    model = getattr(embedder, "model", None) if embedder is not None else None
    counts = {"seen": 0, "stored": 0, "removed": 0, "more": False, "errors": 0}
    pending, cursors = [], {}

    def store(got):
        nonlocal pending
        if got is None:
            return
        doc, texts = got
        if not texts:
            return
        try:
            pending += lucy_library.upsert_doc(kdb, doc, texts, model=model)
            counts["stored"] += 1
        except ValueError:
            pass   # an id or ref masking would change: never stored

    j = int(_cursor(kdb, "experience.journal"))
    rows = state.execute("SELECT id, at, source, kind, episode, text, refs FROM journal WHERE id>? ORDER BY id LIMIT ?",
                         (j, most)).fetchall()
    for row in rows:
        store(_journal_doc(row))
    if rows:
        cursors["experience.journal"] = rows[-1][0]
    counts["seen"] += len(rows)
    counts["more"] |= len(rows) >= most
    e = int(_cursor(kdb, "experience.event"))
    globs = [str(t) for t in (*(setting("summary_topics") or ()), *(setting("act_topics") or ()))]
    like = " OR ".join("topic GLOB ?" for _ in globs) or "0"
    rows = state.execute(f"SELECT id, at, topic, source, payload FROM events WHERE id>? AND ({like}) ORDER BY id LIMIT ?",
                         (e, *globs, most)).fetchall()
    for row in rows:
        store(_event_doc(row))
    if rows:
        cursors["experience.event"] = rows[-1][0]
    counts["seen"] += len(rows)
    counts["more"] |= len(rows) >= most
    ep = _cursor(kdb, "experience.episode")
    rows = state.execute("SELECT id, started, ended, source FROM episodes WHERE ended IS NOT NULL AND ended>? ORDER BY ended "
                         "LIMIT ?", (ep, most)).fetchall()
    for row in rows:
        store(_episode_doc(state, row))
    if rows:
        cursors["experience.episode"] = rows[-1][2]
    counts["seen"] += len(rows)
    counts["more"] |= len(rows) >= most
    c = int(_cursor(kdb, "experience.change"))
    rows = state.execute("SELECT rowid, host, job, at, kind, label, before, after FROM changes WHERE rowid>? ORDER BY rowid LIMIT ?",
                         (c, most)).fetchall()
    docs, last = _change_docs(rows, len(rows) >= most)
    for got in docs:
        store(got)
    if last is not None:
        cursors["experience.change"] = last
    counts["seen"] += len(rows)
    counts["more"] |= len(rows) >= most
    if cursors:
        with lucy_library.write(kdb):
            for k, v in cursors.items():
                lucy_library.set_meta(kdb, k, v)
    counts["removed"] = len(_gone(kdb, state, most))
    batch = max(1, int(lucy_config.get("knowledge.embed_batch")))
    pending = list(dict.fromkeys(pending))
    while model and pending and not (stop and stop()):   # outside any transaction (F9), the indexers' embedding path
        if not lucy_indexers._embed(kdb, embedder, pending[:batch], counts):
            break
        pending = pending[batch:]
    lucy_embed.idle_check()
    return counts


def state_ok(state):
    """True when the state store has the tables a pass reads (a fresh store may not, yet)."""
    try:
        state.execute("SELECT 1 FROM journal LIMIT 1")
        state.execute("SELECT 1 FROM episodes LIMIT 1")
        return True
    except sqlite3.Error:
        return False
