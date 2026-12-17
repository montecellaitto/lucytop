"""The stream of consciousness, read (design 32 §10): the streams, the bus record and the ideas as one chat (chat) or as
written (raw), for `--thoughts`, the Mind window and views/thoughts.md. Nothing here calls a model or writes the mind.

- **The stream of consciousness** (design 32 §10): thoughts() reads the journal (notes), the bus record (shares,
  working-set changes, dreaming steps, memory proposals) and the mind's statements, one line each:
  `time · voice/source · compact statement or sentence · from`. `lucytop.py --thoughts [--voice V] [--since S]
  [--follow]` prints it; the librarian's mind loop rewrites `<data_dir>/views/thoughts.md` on thought events.
  Nothing here ever calls a model, and nothing is summarised before the owner sees it."""
import json
import re
import sqlite3
import sys
import threading
import time

import lucytop.core.config as lucy_config
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.mind as lucy_mind
import lucytop.knowledge.mind.talk as lucy_talk
import lucytop.knowledge.monologue as lucy_monologue
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.store as lucy_store

# -- the stream of consciousness -------------------------------------------------------------------------------------

def _line(at, who, what, source):
    most = int(lucy_monologue.setting("thought_chars"))
    what = lucy_monologue.clean(what, None, lines=False)
    line = " · ".join([time.strftime("%m-%d %H:%M:%S", time.localtime(at)), lucy_monologue.clean(who, 40, False) or "?", what,
                       lucy_monologue.clean(source, 80, False)])
    return lucy_monologue._cap(line, most)


# The chat form (beta round 1, B18; owner: "a readable view that looks like a chat between people luke lucy and the
# collector"): each line a speaker (ui.mind_chat.speakers, coloured by ui.mind_chat.styles), a short time and a plain
# sentence; one speaker's consecutive lines under one name, repeats folded (× n, within bus.collapse_window lines).
# The Thoughts and Bus panes and --thoughts share it; the raw form (--raw, t in the panes) is the stream as written.

def chat_setting(key):
    return lucy_config.get("ui.mind_chat."+key)


def speaker(who):
    """(name, style) of who said something: ui.mind_chat.speakers (lucy -> Lucy, collector -> Collector, ...), else
    ui.mind_chat.default_speaker; its colour from ui.mind_chat.styles."""
    names = chat_setting("speakers") or {}
    name = str(names.get(str(who or "").strip().lower()) or chat_setting("default_speaker"))
    return name, str((chat_setting("styles") or {}).get(name) or "norm")


def chat_line(name, at, said, n=1, width=None):
    """One chat line: the speaker's name (blank when it continues the same speaker), HH:MM, the sentence, × n."""
    try:
        clock = time.strftime("%H:%M", time.localtime(float(at)))
    except (TypeError, ValueError, OverflowError):
        clock = "--:--"
    text = f"{name:<{int(chat_setting('name_width'))}} {clock}  {said}" + (f" × {n}" if n > 1 else "")
    return text if width is None or len(text) <= width else text[:max(0, width-1)]+"…"


def fold(items, key, window=None):
    """Repeats folded: an item whose key(item) matches one of the last window groups joins it and moves down to the
    newest: [{"item": the newest, "n": how many}] in order."""
    window = max(1, int(lucy_config.get("bus.collapse_window") if window is None else window))
    out = []
    for it in items:
        k = key(it)
        at = next((i for i in range(len(out)-1, max(-1, len(out)-1-window), -1) if out[i]["key"] == k), None)
        if at is None:
            out.append({"key": k, "item": it, "n": 1})
        else:
            g = out.pop(at)
            out.append({"key": k, "item": it, "n": g["n"]+1})
    return out


def chat(items, width=None, last=None):
    """Thoughts ({at, who, said}, oldest first) as chat lines [(text, style)]; last: the speaker shown just before
    (a following batch continues under the same name)."""
    out = []
    for g in fold([it for it in items if not it.get("raw_only")], lambda it: (speaker(it.get("who"))[0], it.get("said"))):
        name, style = speaker(g["item"].get("who"))
        out.append((chat_line("" if name == last else name, g["item"].get("at"), g["item"].get("said"), g["n"], width), style))
        last = name
    return out


def _thought(at, who, what, where, said=None, internal=False, nodes=None):
    """One thought: the raw line (_line) and what the chat says (said, else what), with who said it. internal: plumbing
    (a collector's fact, a pid's process) the Thinking pane leaves out unless asked (plan 44 B51). nodes: the mind
    nodes (ids or labels) the thought is about, when it names them (the Mind window steers by them, plan 44 T4)."""
    return {"at": at, "who": who, "what": what, "where": where, "said": lucy_monologue.clean(said or what, None, lines=False),
            "line": _line(at, who, what, where), **({"internal": True} if internal else {}),
            **({"nodes": [str(n) for n in nodes]} if nodes else {})}


def _diary(source, fallback, **record):
    """The chat's first-person sentence for a thought (plan 44 T3, the diary voice): narratives `thought.<source>`, the
    first template whose fields all find something; fallback when the narratives say nothing (a personal copy without
    the source)."""
    record = {k: (v.rstrip(" .") if isinstance(v, str) else v) for k, v in record.items() if v not in (None, "", [], ())}
    try:
        if lucy_grammar.narratives("thought."+source) is not None:
            got = lucy_grammar.say("thought."+source, record)
            if got and got != lucy_grammar.plain(record).text:
                return got
    except Exception:
        pass
    return fallback


def _internal_label(label):
    """A raw internal by its label (mind.attention.internal_labels: "pid 42", "claude (pid 4611)")."""
    import fnmatch
    return any(fnmatch.fnmatchcase(str(label), p) for p in lucy_config.get("mind.attention.internal_labels") or ())


def _gather(state, mind_db, since, voice, cursors, limit):
    """[(at, line)] after the cursors ({journal, events, edges, closed}), which it advances (the raw stream)."""
    return [(at, t["line"]) for at, t in _gather_items(state, mind_db, since, voice, cursors, limit)]


def _gather_items(state, mind_db, since, voice, cursors, limit):
    """[(at, thought)]: each {at, who, what, where, said, line} (said: the sentence the chat shows), after the cursors."""
    out = []
    rows = state.execute("SELECT id, at, text, refs FROM journal WHERE source IN ('lucy-claude','librarian','task','user') AND kind='finding' AND id>? AND at>=? "
                         "AND json_extract(refs, '$.monologue') IS NOT NULL ORDER BY id DESC LIMIT ?",
                         (cursors["journal"], since, limit)).fetchall()
    for id, at, text, refs in rows:
        cursors["journal"] = max(cursors["journal"], id)
        try:
            refs = json.loads(refs) if refs else {}
        except ValueError:
            refs = {}
        kind = refs.get("monologue")
        if kind == lucy_monologue.SHARED and not refs.get("task"):   # unmigrated (before streams): read as migrate() files it
            kind, known = lucy_monologue.writer(refs)
            refs = {**refs, **({"voice": known} if known else {})}
        who = refs.get("voice") or refs.get("narrator") or (lucy_monologue.BEFORE if kind == lucy_monologue.BEFORE else "lucy-claude")
        if voice and who != voice and voice not in (refs.get("to") or ()):   # the owner's line to this voice too (plan 44 T4b)
            continue
        stream = lucy_monologue.BEFORE_LABEL if kind == lucy_monologue.BEFORE else f"stream of {who}" if kind == lucy_monologue.STREAM else "narration"
        if not lucy_stacks.cloud_ok({k: refs.get(k) for k in ("source", "page", "sources", "local_only", "hints")}):
            text = str(lucy_config.get("mind.now.kept_local"))+(f": {lucy_monologue.clean(refs['title'], 120, False)}" if refs.get("title") else "")   # plan 42 x 44:
            refs = {**refs, "statements": ()}   # a line from a kept-local page: its title only
        tag = lucy_talk.thread_tag(refs)   # a conversation's line: its name shows (doc 51 mechanism 7)
        if refs.get("from"):   # a task's note (or the owner's steering): its own line, never the voice's words
            th = _thought(at, refs["from"], text, f"{stream}, from {refs['from']}", said=tag+text if tag else None)
            if refs.get("voice") == "owner" and refs.get("from") == "owner":
                th["journal"] = id   # the owner's line: the Mind window can move it (J, chat.refile)
            out.append((at, th))
            continue
        where = f"focus: {refs['task']}"+(", done" if refs.get("done") else "") if refs.get("task") else stream
        said = _diary("done" if refs.get("done") else "focus", None, task=refs["task"], text=text) if refs.get("task") else (tag+text if tag else None)
        out.append((at, _thought(at, who, text, where, said=said)))
        out += [(at, _thought(at, who, s, "note statement")) for s in refs.get("statements") or ()]
    marks = ",".join("?"*len(lucy_monologue.THOUGHT_TOPICS))
    rows = state.execute(f"SELECT id, at, topic, source, payload FROM events WHERE topic IN ({marks}) AND id>? AND at>=? "
                         "ORDER BY id DESC LIMIT ?", (*lucy_monologue.THOUGHT_TOPICS, cursors["events"], since, limit)).fetchall()
    for id, at, topic, source, payload in rows:
        cursors["events"] = max(cursors["events"], id)
        try:
            p = json.loads(payload)
        except ValueError:
            continue
        p = p if isinstance(p, dict) else {}
        if topic == "mind.share":
            if voice and voice not in (p.get("from"), p.get("to")):
                continue
            seen = lucy_mind.Mind(db=mind_db).cloud_node if mind_db is not None else (lambda n: lucy_stacks.cloud_ok({"src": n}))
            nodes = [n for n in (p.get("nodes") or [])[:8] if seen(str(n))]   # the one boundary
            labels = [_label(mind_db, n) for n in nodes]
            things = ", ".join(labels)
            shown = ", ".join(x for x in labels if not _internal_label(x))
            out.append((at, _thought(at, p.get("from"), f"shares with {p.get('to')}: {things} because {p.get('reason')}", "mind.share",
                                     said=_diary("share", None, things=shown, to=speaker(p.get("to"))[0], reason=p.get("reason")),
                                     internal=bool(labels) and not shown, nodes=nodes)))
        elif topic == "mind.working_set":
            if voice and p.get("voice") != voice:
                continue
            said = [f"now holding {', '.join(p['entered'])}" if p.get("entered") else "",
                    f"let go of {', '.join(p['left'])}" if p.get("left") else ""]
            came, went = ([str(x) for x in p.get(k) or () if not _internal_label(x)] for k in ("entered", "left"))
            import lucytop.knowledge.attention as lucy_attention   # a record (an error, a remembered memory) in words, as Attention says it
            words = lambda labels: ", ".join(dict.fromkeys(lucy_attention.episode_text(None, x) for x in labels))
            bare = (came or went) and not [x for x in came+went if not SNAPSHOT.search(x)]   # only snapshots moved
            came, went = ([x for x in xs if bare or not SNAPSHOT.search(x)] for xs in (came, went))
            out.append((at, _thought(at, p.get("voice"), "; ".join(s for s in said if s), "working set",
                                     said=_diary("working_set", None, entered=words(came), left=words(went)),
                                     internal=not came and not went, nodes=came+went)))
        elif not voice:
            if topic == "dream.step":
                out.append((at, _thought(at, "dreaming", f"{p.get('name')}: {p.get('result')}", "dream",
                                         said=_diary("dream_step", None, name=p.get("name"), result=p.get("result")))))
            elif topic == "dream.state":
                out.append((at, _thought(at, "dreaming", " ".join(str(p[k]) for k in ("state", "why") if p.get(k)), "dream",
                                         said=_diary("dream_state", None, state=p.get("state"), why=p.get("why")))))
            else:
                item = p.get("item") if isinstance(p.get("item"), dict) else p
                out.append((at, _thought(at, source, f"something new, a memory may be proposed: {item.get('text') or item.get('id')}",
                                      "memory", said=_diary("novel", None, text=item.get("text")))))
    if mind_db is not None:
        soft = ",".join(f"'{k}'" for k in lucy_mind.SOFT)
        try:
            rows = mind_db.execute(f"SELECT rowid, valid_from, created_by, roles, text, source, status, src, dst FROM main.edges WHERE kind NOT IN ({soft}) "
                                   "AND rowid>? AND valid_from>=? ORDER BY rowid DESC LIMIT ?",
                                   (cursors["edges"], since, limit)).fetchall()
            for rowid, at, by, roles, text, source, status, src, dst in rows:   # a statement by someone who speaks in a stream is a thought; the rest is plumbing
                cursors["edges"] = max(cursors["edges"], rowid)
                if lucy_stacks.STACK_REF in str(source or "") and not lucy_stacks.cloud_ok({"source": source}):
                    continue   # the one boundary: a kept-local page's fact never reaches the stream
                if not voice or by == voice:
                    said = _diary("idea", text, text=text) if status == "hypothesis" else text
                    out.append((at, _thought(at, by, roles or text, source, said=said, internal=by not in (*lucy_monologue.STREAMS, "owner"),
                                             nodes=[src, dst])))
            top = cursors["closed"]
            for at, by, roles, text, status, source in mind_db.execute(
                    "SELECT valid_to, created_by, roles, text, status, source FROM main.edges WHERE status IN ('contradicted',"
                    "'retired') AND valid_to>? AND valid_to>=? ORDER BY valid_to DESC LIMIT ?", (top, since, limit)).fetchall():
                cursors["closed"] = max(cursors["closed"], at)
                if lucy_stacks.STACK_REF in str(source or "") and not lucy_stacks.cloud_ok({"source": source}):
                    continue
                if not voice or by == voice:
                    out.append((at, _thought(at, by, roles or text, status, said=_diary(status, text, text=text),
                                             internal=by not in (*lucy_monologue.STREAMS, "owner"))))
        except sqlite3.Error:
            pass
    seen = lucy_mind.Mind(db=mind_db).cloud_node if mind_db is not None else (lambda n: False)
    for _, t in out:   # the chat: a snapshot of a state of mind stays in the raw view; raw ids and roles in words
        if SNAPSHOT.search(t["said"]) or any(SNAPSHOT.search(str(_label(mind_db, n))) for n in t.get("nodes") or ()
                                             if t["where"] != "working set"):
            t["raw_only"] = True
        t["said"] = _in_words(t["said"], mind_db, seen)
    return out


SNAPSHOT = re.compile(r"State of mind of \w+ at \d{4}-")   # knowledge/snapshot.py text_of
_MEMORY_ID = re.compile(r"\b(?:memory:)?m:[0-9a-f]{6,}\b")
_ROLES = re.compile(r"\s*\{(\w+: [^{}]*)\}")


def _in_words(text, mind_db, seen):
    """A thought's sentence without raw memory ids (the memory's own words, or "a memory" when it has none here or no
    cloud model may see it) and without the compact form's {role: value} braces."""
    def memory(m):
        node = "memory:"+m.group(0).removeprefix("memory:")
        label = str(_label(mind_db, node)) if seen(node) else node
        return "a memory" if label == node else f"“{lucy_monologue._cap(lucy_monologue.clean(label, None, False), 60)}”"
    text = _MEMORY_ID.sub(memory, str(text))
    return _ROLES.sub(lambda m: " ("+", ".join(f"{k} {v}" for k, _, v in (p.partition(": ") for p in m.group(1).split(", ")))+")", text)


def _label(mind_db, node):
    if mind_db is not None:
        try:
            row = mind_db.execute("SELECT label FROM nodes WHERE id=?", (node,)).fetchone()
            if row:
                return row[0]
        except sqlite3.Error:
            pass
    return str(node)


def _cursors():
    return {"journal": 0, "events": 0, "edges": 0, "closed": float("-inf")}


def thoughts(since=None, voice=None, *, state=None, mind_db=None, limit=None, now=None, items=False):
    """The stream of consciousness since a time (default the last 24 hours), oldest first, at most limit
    (mind.thoughts_lines) newest lines (items: the thought dicts, for the chat). Reads only; never a model."""
    now = time.time() if now is None else now
    since = now-86400 if since is None else float(since)
    limit = int(lucy_monologue.setting("thoughts_lines") if limit is None else limit)
    own_state, own_mind = state is None, mind_db is None
    state = lucy_store.open_db(create=False) if own_state else state
    mind_db = lucy_mind.read_only() if own_mind else mind_db
    try:
        got = _gather_items(state, mind_db, since, voice, _cursors(), limit)
    finally:
        if own_state:
            state.close()
        if own_mind and mind_db is not None:
            mind_db.close()
    got.sort(key=lambda t: t[0])
    return [t if items else t["line"] for _, t in got[-limit:]]


def view_text(state=None, mind_db=None):
    lines = [l.replace("```", "'''") for l in thoughts(state=state, mind_db=mind_db)]
    return "\n".join(["# Stream of consciousness", "", "Every thought as it was written: notes, focus, statements, shares, "
                      "what each voice holds, dreaming and memory proposals. Newest last; read-only, never summarised. "
                      f"Updated {time.strftime('%H:%M:%S')}.", "", "```text", *(lines or ["(no thoughts yet)"]), "```", ""])


def write_view(state=None, mind_db=None):
    """Rewrite <data_dir>/views/thoughts.md (the librarian's mind loop, on thought events)."""
    return lucy_mind.write_view("thoughts.md", view_text(state, mind_db))


def follow(stop, voice=None, since=None, say=print, poll=None, raw=True):
    """Print new thoughts as they are written until stop is set (the history from since first, when given); raw: the
    stream as written, else the chat form."""
    last = None
    poll = float(lucy_config.get("bus.poll_seconds")) if poll is None else poll
    limit = int(lucy_monologue.setting("thoughts_lines"))
    state, mind_db, cursors = lucy_store.open_db(create=False), None, _cursors()
    try:
        start = time.time() if since is None else float(since)
        if since is None:   # from now: skip what is already there
            for key, sql in (("journal", "SELECT COALESCE(MAX(id), 0) FROM journal"), ("events", "SELECT COALESCE(MAX(id), 0) FROM events")):
                cursors[key] = state.execute(sql).fetchone()[0]
        while not stop.is_set():
            if mind_db is None:
                mind_db = lucy_mind.read_only()
                if mind_db is not None and since is None and cursors["edges"] == 0:
                    cursors["edges"] = mind_db.execute("SELECT COALESCE(MAX(rowid), 0) FROM main.edges").fetchone()[0]
                    cursors["closed"] = time.time()
            got = [t for _, t in sorted(_gather_items(state, mind_db, start, voice, cursors, limit), key=lambda t: t[0])]
            got = got if raw else [t for t in got if not t.get("raw_only")]
            if raw:
                for t in got:
                    say(t["line"])
            elif got:
                for text, _ in chat(got, last=last):
                    say(text)
                last = speaker(got[-1].get("who"))[0]
            stop.wait(poll)
    finally:
        state.close()
        if mind_db is not None:
            mind_db.close()


def add_flags(parser):
    parser.add_argument("--thoughts", action="store_true",
                        help="The stream of consciousness (with --voice, --since, --follow); read-only, never a model")
    parser.add_argument("--follow", action="store_true", help="With --thoughts: keep printing new thoughts (Ctrl-C ends)")
    parser.add_argument("--raw", action="store_true", help="With --thoughts: the stream as written (default: the chat form)")


def wanted(args):
    return bool(getattr(args, "thoughts", False))


def run_cli(args, out=None, stop=None):
    import lucytop.plane.readers as lucy_readers
    out = out or sys.stdout
    say = lambda text: print(text, file=out, flush=True)
    voice, given = getattr(args, "voice", None), getattr(args, "since", "") or ""
    try:
        since = lucy_readers.parse_since(given, time.time()) if given or not args.follow else None
    except ValueError as exc:
        say(str(exc))
        return 2
    if not lucy_store.path().exists():
        say("no thoughts yet (no store)")
        return 0
    try:
        raw = bool(getattr(args, "raw", False))
        if not args.follow:
            got = thoughts(since, voice, items=True)
            for text in ([t["line"] for t in got] if raw else [text for text, _ in chat(got)]):
                say(text)
            if not got:
                say("no thoughts in that time")
            return 0
        follow(stop or threading.Event(), voice, since, say, raw=raw)
    except KeyboardInterrupt:
        pass
    return 0
