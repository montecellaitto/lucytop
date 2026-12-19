"""Owner input and group chat. The session host uses route() and session.accept() for --say and for a connected
Mind window. A leading list of @names addresses those voices in order. The pane delivery rules below still apply to
pane prompts, an offline Mind window and the session.enabled=false fallback.

- **The owner's stream** (`stream.owner`, speaker "You") is written only by the owner's doors (DOORS): the Mind
  window's "Say to everyone ›" line (door mind), `lucytop.py --say` (door cli: refused from inside a voice's pane, by
  LUCY_PANE or by process ancestry) and a prompt typed into a voice's pane (door pane: the UserPromptSubmit hook writes
  its head as "→ Lucy: …"). A line the hook can't tell from a delivery is written as "You?" (UNSURE), dim, as data. No
  MCP tool writes it: monologue.note refuses any stream but the caller's own voice.
- **Addressing.** "@lucy" or "@luke" at the start addresses one voice; any other line goes to both.
- **Delivery** follows plane/handoff.py's rules: queued (table chat_out), then typed into the voice's pane as one line
  plus Enter only on positive evidence that it is idle at an empty prompt (no question, not busy, the owner not typing
  there: handoff.type_into), one delivery per prompt, never retyped after a timeout (state typed), held while F12
  pauses handoffs. Each typed line is marked first (table delivery_marks, by digest), so the hook never writes it to
  stream.owner. Each voice's MCP server runs watch() for its own pane; the Mind window and --say try once at once.
- **Conversations** (doc 51 principle 7, mechanism 7): lines group online by meaning (the fast embedder, recall.sock
  `similar`), nearness in time (a conversation with no line for mind.focus_idle_hours is over) and who is in them
  (_group, _place). A line joins the conversations within mind.split_radius of one of their lines (the owner's lines
  any; a voice's only one it is in), and the one it continues: the owner's (or that voice's) latest conversation, for
  an owner line unaddressed or addressed to exactly its voices. Anything else starts one: a group splits easily, and
  merges only when Luke says so ("merge: #a #b", the owner asks him); Luke's done:/open: closes one. A conversation's
  id is its first line's journal id; the librarian names it by that line's content words (name()). say() files the
  owner's line (bounded by knowledge.recall_wait; down, slow or an error: a new conversation) and it wakes the voices
  of its conversation (a new one: both; "@lucy": Lucy). A line that could belong to more than one carries them
  (refs ask), so the voice it reaches asks once which. Bus events of a conversation carry "thread": {id, topic}.
  Loops (loops(), on the librarian's thread): when a conversation's last three exchanges look like circles (replies
  alike, chat.loop.similar, and no new concrete detail), Luke gets them once and is asked whether it is getting
  anywhere: a hint, never a verdict; nothing closes unless he says so.
  Grouping and loops are never use.
- **Conversation, not turn-taking.** A voice speaks only to add something: a delivered line never requires a reply,
  a silent turn relays nothing (and releases what it was held from). Luke's final line "done: <what was settled>" or
  "open: <what's left> — <who has it>" (by the hook's pane, CC only) closes the conversation of the line delivered to
  him; "recap: …" is a line like any other.
- **Consensus.** In a thread (an owner line to both voices) each voice's reply (its Stop hook: heard()) reaches the
  other fenced as data, a proposal; its first line is written before it receives the other's (blind: a relay waits
  until its recipient has spoken or ended a turn silent). A voice states a plan with a line "plan: <id>"; the OTHER
  voice agrees with a final line "agree: <id> because: … but: …" (by the hook's pane, never the text's claim). A
  changed plan names its evidence ("because:" or "evidence:"), else the old one stands. Agreement says "✓ agreed:
  <plan>" and asks Luke to turn it into plan_save / plan_handoff (the existing channel). The owner settles at any time
  with "go" ("go lucy", "go luke", "go <plan>"); a thread ended by chat.per_day with plans on the table says both views.
- **Voice lines** go through spend(voice): chat.per_day in all (owner-only).

Nothing here calls a model, and nothing here decides a Decision: "approve #N" is parsed only by the Mind window's line
(ui/mindwindow.py, ⚠ card, actions.decide by owner-chat); --say and the voices' text never decide."""
import hashlib
import json
import os
import re
import subprocess
import time

import lucytop.core.config as lucy_config
import lucytop.plane.handoff as lucy_handoff
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

OWNER = "owner"          # the owner's stream: bus topic stream.owner, speaker You (ui.mind_chat.speakers)
UNSURE = "owner?"        # a pane prompt the hook could not tell from a delivery: You?, dim, data
TOPIC = "stream.owner"
UNSURE_TOPIC = "stream.unsure"   # and its lines' topic: not the owner's proven words
DOORS = ("mind", "cli", "pane")   # the only writers of stream.owner: the Mind line, --say, a prompt typed into a voice pane
VOICES = ("lucy", "luke")
KEY = {"lucy": lucy_handoff.LUCY_KEY, "luke": lucy_handoff.LUKE_KEY}
VOICE = {k: v for v, k in KEY.items()}
NAME = {"lucy": "Lucy", "luke": "Luke"}
ADDRESS = re.compile(r"^\s*@(lucy|luke)\b[\s,:]*", re.I)
DECIDE = re.compile(r"^\s*(approve|reject|a|x)\s+#(\d+)\s*$", re.I)   # the Mind line only (never --say, never a voice)
FORGET = re.compile(r"^\s*forget\s+(\S.*?)\s*$", re.I | re.S)   # doc 51 ruling (a): the Mind line only: the owner's erase, ⚠ first
PLAN_ID = r"([a-z0-9][a-z0-9_-]{0,63})"
GO = re.compile(r"^\s*go(?:[\s,:]+"+PLAN_ID+r")?\s*[.!]?\s*$", re.I)   # "go", "go lucy", "go <plan id>": nothing more
PLAN = re.compile(r"^\s*plan:\s*"+PLAN_ID+r"\b", re.I | re.M)
AGREE = re.compile(r"^\s*agree:\s*"+PLAN_ID+r"\b(.*)$", re.I)
EVIDENCE = re.compile(r"\b(because|evidence):", re.I)
RECAP = re.compile(r"^\s*recap:\s*\S", re.I)   # Luke's recap: a line like any other, relayed, never a close
DONE = re.compile(r"^\s*(done|open):\s*(\S.*)$", re.I)   # Luke's final line closes the conversation: settled, or what's left
MERGE = re.compile(r"^\s*merge:\s*#?([\w-]+)\s+(?:into\s+)?#?([\w-]+)\s*$", re.I)   # Luke's final line: the first joins the second
VOICE_MARK = re.compile(r"^\s*(?:(rule):\s*yes|corrected:\s*(\S.*?))\s*$", re.I)   # a voice marks the owner's line: rule: yes / corrected: <words>
ARROW = re.compile(r"^→ (\w+): ")   # an addressed owner line as the door writes it
LOOP_ASKS = 3    # a conversation's last exchanges the loop check compares (_circles)
NUMBER_WORDS = {"two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "half"}   # concrete as digits are
PRONOUNS = {"I", "I'm", "I'd", "I'll"}   # capitalised mid-sentence, never a name
OWNER_HEAD = "[the owner]: "
# How a delivered line starts: a prompt starting so with no fresh mark is unsure (You?), never the owner's own words
DELIVERY_HEADS = ("[the owner]", "[handoff #", "[Lucy's proposal", "[Luke's proposal", "[LucyTop",
                  "[initiative]")   # 42x44: a nudge's or a stamped handoff's head too (initiative.MARK)
RELAY_BUDGET = "nudges_per_hour"   # 42x44 (§4.3 item 9): a relayed round is an unprompted turn of the voice it reaches
THREAD = "chat.thread"   # store meta: the consensus of the latest conversation an owner line reached both voices in


class Refused(PermissionError):
    """Not an owner door (a voice's pane, an unknown door)."""


def setting(key):
    return lucy_config.get("chat."+key)


def words(key, **values):
    from string import Template
    return Template(str((setting("words") or {}).get(key) or key)).safe_substitute(values)


def _one_line(text):
    return " ".join("".join(ch if ch.isprintable() else " " for ch in str(text or "")).split())


def _clean(text, most=None):
    import lucytop.knowledge.monologue as lucy_monologue
    return lucy_monologue.clean(text, most or int(setting("line_chars")), lines=False)


def _table(db):
    db.execute("CREATE TABLE IF NOT EXISTS chat_out(id INTEGER PRIMARY KEY, at REAL, thread INTEGER, key TEXT, kind TEXT, "
               "text TEXT, state TEXT, done_at REAL, note TEXT, event)")
    db.execute("CREATE TABLE IF NOT EXISTS delivery_marks(id INTEGER PRIMARY KEY, at REAL, key TEXT, digest TEXT, used REAL, event, of TEXT)")
    for table, columns in (("chat_out", ("event",)), ("delivery_marks", ("event", "of TEXT"))):   # from before M2: what a line carries
        have = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        for column in columns:
            if column.split()[0] not in have:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")


# -- the delivery mark ---------------------------------------------------------------------------------------------

def digest(text):
    return hashlib.sha256(_one_line(text).encode()).hexdigest()


def mark(db, key, text, event=None, of=None):
    """Record that LucyTop is about to type text into a voice's pane (a handoff, a chat delivery, an initiative nudge):
    the pane's UserPromptSubmit hook then knows it for a delivery, never the owner's words. Inside the caller's
    transaction. The one "LucyTop typed this" mechanism (42x44): a digest of the exact text, honoured once, within
    chat.mark_seconds; an initiative turn also needs its turn mark's nonce at the text's start (initiative.on_prompt
    asks marked() only when the nonce matches, so a replayed or forged line begins nothing). event, of: the message it
    carries (an outbox id) and what that is (say, response, handoff, wake, note), for plane/turns.py."""
    _table(db)
    return db.execute("INSERT INTO delivery_marks(at, key, digest, event, of) VALUES(?,?,?,?,?)", (time.time(), key, digest(text), event, of)).lastrowid


def used(db, key, prompt, since):
    """The mark row {id, event, of} marked() took for this prompt since a time, or None (the owner typed it)."""
    _table(db)
    row = db.execute("SELECT id, event, of FROM delivery_marks WHERE key=? AND digest=? AND used>=? ORDER BY used DESC LIMIT 1",
                     (key, digest(prompt), since)).fetchone()
    return dict(zip(("id", "event", "of"), row)) if row else None


def unmark(db, i):
    """Drop mark() row i while unused (a line that was never typed). Inside the caller's transaction."""
    _table(db)
    db.execute("DELETE FROM delivery_marks WHERE id=? AND used IS NULL", (i,))


def marked(db, key, prompt):
    """True (and the mark used) when prompt is a delivery LucyTop typed into this pane within chat.mark_seconds."""
    _table(db)
    row = db.execute("SELECT id FROM delivery_marks WHERE key=? AND digest=? AND used IS NULL AND at>=? ORDER BY id LIMIT 1",
                     (key, digest(prompt), time.time()-float(setting("mark_seconds")))).fetchone()
    if row is None:
        return False
    db.execute("UPDATE delivery_marks SET used=? WHERE id=?", (time.time(), row[0]))
    return True


# -- the owner's doors ---------------------------------------------------------------------------------------------

def _tmux(*args, timeout=None):
    return lucy_handoff._tmux(*args, timeout=timeout or float(lucy_config.get("collector.call_timeout")))


def voice_pane_pids(tmux=None):
    """The pids of the voices' panes (the launcher that runs claude), from @lucy_C and @lucy_ctl_claude; {} when tmux
    can't say (LucyTop not running)."""
    tmux = tmux or _tmux
    out = {}
    for key, option in lucy_handoff.VOICES.items():
        try:
            pane = str(tmux("show-options", "-qv", "-t", "main", option) or "").strip()
            pid = str(tmux("display-message", "-p", "-t", pane, "#{pane_pid}") or "").strip() if pane.startswith("%") else ""
        except (RuntimeError, OSError, subprocess.SubprocessError):
            continue
        if pid.isdigit():
            out[int(pid)] = key
    return out


def _ancestors(pid=None):
    """This process and its ancestors (one bounded ps)."""
    try:
        rows = subprocess.run(["/bin/ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return [os.getpid()]
    parent = {}
    for line in rows.splitlines():
        got = line.split()
        if len(got) == 2 and got[0].isdigit() and got[1].isdigit():
            parent[int(got[0])] = int(got[1])
    chain, pid = [], os.getpid() if pid is None else pid
    while pid and pid not in chain and len(chain) < 64:
        chain.append(pid)
        pid = parent.get(pid)
    return chain


def in_voice_pane(tmux=None, ancestors=None):
    """True inside a voice's pane: its launch identity (LUCY_PANE), or a voice pane's process among this process's
    ancestors (a shell the voice started)."""
    if os.environ.get("LUCY_PANE"):
        return True
    pids = voice_pane_pids(tmux)
    return bool(pids) and any(p in pids for p in (ancestors if ancestors is not None else _ancestors()))


def _thread(db):
    got = lucy_store._get_meta(db, THREAD)
    return got if isinstance(got, dict) else None


def _save_thread(db, t):
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (THREAD, json.dumps(lucy_store.mask(t))))


# -- conversations (doc 51 mechanism 7) ----------------------------------------------------------------------------

def name(text):
    """The librarian's name for a conversation (mind/talk.py conversation_name)."""
    import lucytop.knowledge.mind.talk as lucy_talk
    return lucy_talk.conversation_name(ARROW.sub("", _one_line(text)))


def tag(cid, topic):
    """A conversation's tag on bus payloads and stream lines: {id, topic}."""
    return {"id": int(cid), "topic": str(topic or "")}


def tag_of(db, cid):
    """tag() of conversation cid (its first line's journal id), or None."""
    if cid is None:
        return None
    row = db.execute("SELECT text, refs FROM journal WHERE id=?", (int(cid),)).fetchone()
    if row is None:
        return None
    try:
        t = (json.loads(row[1] or "{}") or {}).get("thread")
    except ValueError:
        t = None
    return tag(cid, t["topic"] if isinstance(t, dict) and t.get("id") == int(cid) and t.get("topic") else name(row[0]))


def _horizon():
    return float(lucy_config.get("mind.focus_idle_hours"))*3600


def _lines(db, now, since=None):
    """The conversation lines within the horizon, oldest first (by time: a dated line takes its place), at most knowledge.similar_max-1: the owner's and the
    voices' stream lines (never a You? line, a task's note or the librarian's): {id, at, who, to (addressed), text, tag}."""
    most = max(1, int(lucy_config.number("knowledge.similar_max", 64))-1)
    rows = db.execute("SELECT id, at, text, refs FROM journal WHERE at>=? AND kind='finding' AND json_valid(refs) AND "
                      "json_extract(refs,'$.monologue')='stream' AND json_extract(refs,'$.voice') IN (?,?,?) "
                      "ORDER BY at DESC, id DESC LIMIT ?", (now-_horizon() if since is None else since, OWNER, *VOICES, most)).fetchall()
    out = []
    for i, at, text, refs in reversed(rows):
        refs = json.loads(refs)
        if refs.get("from") not in (None, OWNER):
            continue
        arrow = ARROW.match(text or "")
        to = [v for v, n in NAME.items() if arrow and n == arrow.group(1)]
        t = refs.get("thread")
        out.append({"id": i, "at": at, "who": refs["voice"], "to": to, "text": ARROW.sub("", text or ""),
                    "tag": tag(t["id"], t.get("topic")) if isinstance(t, dict) and t.get("id") is not None else None})
    return out


def _said(db):
    """({id: into} merges, {closed ids}): Luke's merge: and done:/open: (chat.merged, chat.closed) among the newest
    context.since.event_window events."""
    merged, closed = {}, set()
    floor = db.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]-int(lucy_config.get("context.since.event_window"))
    for topic, payload in db.execute("SELECT topic, payload FROM events WHERE id>? AND topic IN ('chat.merged','chat.closed') "
                                     "ORDER BY id", (floor,)):
        try:
            p = json.loads(payload or "{}")
            if topic == "chat.merged":
                merged[int(p["from"]["id"])] = int(p["into"]["id"])
            else:
                closed.add(int(p["thread"]["id"]))
        except (ValueError, KeyError, TypeError):
            continue
    return merged, closed


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def _place(line, vec, convs, cur, vecs):
    import lucytop.knowledge.mind.talk as lucy_talk
    return lucy_talk.conversation_place(line, vec, convs, cur, vecs)


def _group(lines, vecs, said):
    import lucytop.knowledge.mind.talk as lucy_talk
    return lucy_talk.conversations(lines, vecs, said)


def _vectors(texts):
    import lucytop.knowledge.recall as lucy_recall
    got = lucy_recall.similar(texts, float(lucy_config.get("knowledge.recall_wait")))
    return got["vectors"] if got else None


def file_line(body, to, now=None):
    """Where the owner's new line goes (say(), outside any write, bounded by knowledge.recall_wait): {conv, cands,
    lines, own} (conv None: a new conversation; own: the owner's latest conversation). Down, slow, empty or an error:
    None, a new conversation (fail open)."""
    now = time.time() if now is None else now
    try:
        with lucy_store.connect() as db:
            lines, said = _lines(db, now), _said(db)
        if not lines:
            return None
        vecs = _vectors([x["text"] for x in lines]+[body])
        if not vecs:
            return None
        convs, cur = _group(lines, vecs[:-1], said)
        line = {"id": None, "at": now, "who": OWNER, "to": list(to) if len(to) == 1 else [], "text": body}
        cid, cands = _place(line, vecs[-1], convs, cur, vecs)
        return {"conv": convs.get(cid), "cands": [convs[c] for c in cands], "lines": lines, "own": cur.get(OWNER)}
    except Exception:
        return None


def loops(db, vectors, now=None, after=0, read=None):
    """The librarian's loop check (on its own thread; vectors(texts) -> unit vectors or None, its fast embedder): when a
    conversation's last LOOP_ASKS exchanges look like circles (_circles) and nothing new was filed meanwhile (no
    reading placed for it since the run's first ask, read: {journal id of a waking line: the newest reading its wake
    packet placed}; no act or Decision), Luke gets those exchanges once and is asked whether it is getting anywhere
    (a hint: a loop row, delivered like a relay, within his Initiative budget and held by F12; chat.loop). Nothing
    closes unless he says so. Only when a line newer than after came. Never counted as use. Returns (newest line id,
    hinted conversation ids)."""
    now = time.time() if now is None else now
    lines = _lines(db, now)
    newest = max((x["id"] for x in lines), default=after)
    if newest <= after:
        return after, []
    vecs = vectors([x["text"] for x in lines]) if len(lines) >= 2*LOOP_ASKS-1 else None
    if not vecs:
        return newest, []
    convs, caught = _group(lines, vecs, _said(db))[0], []
    _table(db)
    for c in convs.values():
        conv = [lines[j] for j in c["lines"]]
        if c["closed"] or len(conv) < 2*LOOP_ASKS-1 or conv[-1]["id"] <= after or db.execute(
                "SELECT 1 FROM chat_out WHERE kind='loop' AND thread=?", (c["id"],)).fetchone():
            continue   # at most once per conversation
        got = _circles(conv, vectors)
        if got is None:
            continue
        since, turn, run = got
        if any((read or {}).get(x["id"], 0) > since for x in conv):
            continue   # a reading made or read again for this conversation since the run's first ask
        if db.execute("SELECT 1 FROM journal WHERE at>? AND (kind IN ('action', 'command', 'approval') OR (json_valid(refs) "
                      "AND json_extract(refs, '$.act') IS NOT NULL)) LIMIT 1", (since,)).fetchone() or db.execute(
                "SELECT 1 FROM actions WHERE created>? OR decided_at>? LIMIT 1", (since, since)).fetchone():
            continue   # an act or a Decision meanwhile
        th = tag(c["id"], c["topic"])
        text = " / ".join(f"{NAME.get(x['who'], 'the owner')}: {x['text']}" for x in run).replace("[", "(").replace("]", ")")
        with db:
            event = lucy_store.publish(db, "chat.loop", "librarian", {"thread": th, "why": "hint", "turn": turn}, commit=False,
                                       cause=lucy_message.line(db, conv[-1]["id"]))
            with lucy_message.work(event):
                _queue(db, lucy_handoff.LUKE_KEY, "loop", words("loop_ask", topic=th["topic"], exchanges=text), c["id"])
        caught.append(c["id"])
    return newest, caught


def _concrete(text):
    """The concrete details a line holds: numbers, paths and identifiers, proper names mid-sentence, number words."""
    out = {x.rstrip(".:,") for x in re.findall(r"\d[\d.:,]*", text)}
    out |= {x.lower() for x in re.findall(r"[~/][\w/.~-]+|\w+_\w+", text)}
    for sentence in re.split(r"(?<=[.!?;:])\s+", text):
        out |= {w.lower() for w in re.findall(r"[A-Za-z][\w'-]*", sentence)[1:] if w[0].isupper() and w not in PRONOUNS}
    return out | {w.lower() for w in re.findall(r"\b\w+\b", text) if w.lower() in NUMBER_WORDS}


def _circles(conv, vectors):
    """(the first ask's time, the last reply's line id, the run's lines) when a conversation's (lines oldest first: who,
    text, id, at) last LOOP_ASKS exchanges look like circles, else None: the asking side is the owner (else who spoke
    first); an exchange is its turn and the other side's (a side's consecutive lines are one turn). The lines after the
    first exchange add no concrete detail (_concrete) the run had not held (the owner's lines and lines ending in "?"
    aside; between two voices both sides count), the replies after the first are each, by their best cosine
    (vectors(texts) -> unit vectors, the fast space) to an earlier reply of the run, chat.loop.similar alike on average
    (judged only once the latest exchange has its reply), and the owner corrected nothing in the run (outcomes.correction_words, correct_patterns)."""
    import lucytop.knowledge.memory as lucy_memory
    asker, turns = OWNER if any(x["who"] == OWNER for x in conv) else conv[0]["who"], []
    for x in conv:
        if turns and turns[-1][0] == (x["who"] == asker):
            turns[-1][1].append(x)
        else:
            turns.append((x["who"] == asker, [x]))
    asks = [i for i, t in enumerate(turns) if t[0]]
    run = turns[asks[-LOOP_ASKS]:] if len(asks) >= LOOP_ASKS else []
    if not run or run[-1][0]:
        return None   # never on an asking line alone: only after a reply
    seen = _concrete(" ".join(x["text"] for t in run[:2] for x in t[1]))
    for x in (x for t in run[2:] for x in t[1]):
        if x["who"] != OWNER and not x["text"].rstrip().endswith("?") and _concrete(x["text"])-seen:
            return None   # a new concrete detail
        seen |= _concrete(x["text"])
    words_ = [str(w).casefold() for w in lucy_config.get("outcomes.correction_words") or ()]
    if any(x["who"] == OWNER and (lucy_memory._matches(x["text"], "correct_patterns") or any(
            re.match(re.escape(w)+r"\b", x["text"].strip().casefold()) for w in words_)) for t in run for x in t[1]):
        return None   # the owner corrected something
    replies = [" ".join(x["text"] for x in t[1]) for t in run if not t[0]]
    v = vectors(replies)
    if not v or sum(max(_dot(v[n], w) for w in v[:n]) for n in range(1, len(v)))/(len(v)-1) < float(setting("loop.similar")):
        return None
    lines = [x for t in run for x in t[1]]
    return lines[0]["at"], run[-1][1][0]["id"], lines


def _owner_line(db, text, to, door, unsure=False, thread=None, new=None, ask=None, at=None, intent=None, local_only=None, correction=None):
    """One line in the owner's stream (journal source user, refs voice owner, monologue stream) and its bus event: (the
    journal id, the event id). A You? line is not the owner's word for it: an utterance on UNSURE_TOPIC, from the pane.
    thread: the tag() of the conversation it joins; new: the name of the one it starts (its id is this line's journal
    id); ask: the conversations it could belong to ({topic, last}), so the voice asks once; at: when it was said."""
    refs = {"voice": OWNER, "monologue": "stream", "from": UNSURE if unsure else OWNER, "to": list(to), "door": door,
            **({"thread": thread} if thread else {}), **({"ask": ask} if ask else {}),
            **({"correction": correction} if correction else {}), **({"local_only": True} if local_only else {})}
    entry = lucy_journal.record_now(db, "user", "finding", text, refs=refs, at=at)
    if new is not None:   # the line starts its conversation: tagged with its own id
        refs["thread"] = tag(entry, new)
        db.execute("UPDATE record.journal SET refs=? WHERE id=?", (json.dumps(lucy_store.mask(refs)), entry))
    body = {**refs, "text": text, "journal": entry}
    if unsure:
        return entry, lucy_store.publish(db, UNSURE_TOPIC, OWNER, body, commit=False, src=f"pane:{to[0]}", cause=lucy_store.publish(
            db, "observe", "lucytop", {"why": "a line in a voice's pane that looks typed by LucyTop but isn't proven to be"}, commit=False, src="lucytop:hook"))
    return entry, lucy_store.publish(db, TOPIC, OWNER, body, commit=False, src=lucy_message.door(door), intent=intent,
                                     local_only=local_only, conversation=str(refs["thread"]["id"]) if intent else None)


def _asked(line):
    """A conversation's last line waits on the owner: a voice's question."""
    return line.get("who") in VOICES and str(line.get("text") or "").rstrip().endswith("?")


def address(text):
    """(voices, text without the address): "@lucy …" or "@luke …" to one voice, anything else to both."""
    m = ADDRESS.match(text or "")
    return ((m.group(1).lower(),), text[m.end():]) if m else (VOICES, text)


def say(text, door, *, tmux=None, intent=None):
    # door "mind" is trusted as the owner's because no voice can reach the Mind window's line: MCP dashboard_key and
    # dashboard_click refuse the window (and `>` is in VOICE_REFUSED); keep it that way
    """The owner says text into the stream from an owner door (DOORS but the pane's, which is the hook's: prompted()):
    the "You" line, filed in its conversation (file_line(), before any write), and one delivery queued as "[the
    owner]: …" per voice it wakes: "@lucy"/"@luke" that one; else the voices of its conversation, both for a new one
    (doc 51 principle 8). A line reaching both opens that conversation's consensus thread unless it is open already
    (the thread before it ends where it stood); "go …" settles the open thread. Never parses decision verbs. Refused
    (Refused) for an unknown door, and for --say (cli) from inside a voice's pane. Returns {to, journal, thread,
    settled}."""
    if door not in DOORS or door == "pane":
        raise Refused(f"not an owner door: {door!r}")
    if door == "cli" and in_voice_pane(tmux):
        raise Refused("--say is the owner's: it is refused inside a voice's pane")
    if lucy_config.get("session.enabled"):
        from lucytop.plane import session
        with lucy_store.connect() as db:
            if door == "cli" or session.online(db):
                return session.accept(db, text, door, intent)
    to, body = address(str(text or ""))
    body = _clean(body)
    if not body:
        raise ValueError("nothing to say")
    shown = body if len(to) > 1 else f"→ {NAME[to[0]]}: {body}"
    go = GO.match(body) if len(to) > 1 else None
    at = time.time()   # when the owner said it: filing takes a moment, the line keeps its time
    filed = file_line(body, to, at) or {}   # bounded, outside any write; None: a new conversation
    conv = filed.get("conv")
    several = conv is None and len(filed.get("cands") or ()) > 1
    asks = [c for c in filed["cands"] if c["id"] == filed.get("own")] if several else []
    waiting = [c for c in filed["cands"] if _asked(filed["lines"][c["lines"][-1]])] if several else []
    wake = list(to) if len(to) == 1 else [v for v in VOICES if any(v in c.get("people", ()) for c in waiting)] or \
        [v for v in VOICES if v in (conv or (asks or [{}])[0]).get("people", ())] or list(VOICES)
    # a new line that could belong to several live ones: the voices of each one waiting on the owner's answer (its last
    # line a voice's question), else those of the owner's latest one, ask once (else both)
    ask = [{"topic": c["topic"], "last": _clean(filed["lines"][c["lines"][-1]]["text"], 300)}
           for c in filed.get("cands") or ()] if len(filed.get("cands") or ()) > 1 else None
    with lucy_store.connect() as db:
        _table(db)
        with db:
            t = _thread(db)
            if go and t and t.get("state") == "open":   # the owner settles the thread: the line first, then the note
                thread = t["id"]
                entry, event = _owner_line(db, shown, to, door, thread=tag_of(db, thread), at=at)
                with lucy_message.work(event):
                    for v in to:
                        _queue(db, KEY[v], "owner", OWNER_HEAD+body, thread)
                    settled = _settle(db, t, (go.group(1) or "").lower())
                return {"to": list(to), "journal": entry, "thread": thread, "settled": settled}
            entry, event = _owner_line(db, shown, wake, door, thread=tag(conv["id"], conv["topic"]) if conv else None,
                                       new=None if conv else name(body), ask=ask, at=at)
            thread = conv["id"] if conv else entry
            if len(wake) > 1 and not (t and t.get("id") == thread and t.get("state") == "open"):
                if t:
                    _drop(db, t["id"])
                _save_thread(db, {"id": thread, "at": time.time(), "to": wake, "state": "open", "spoke": [],
                                  "plans": {}, "authors": {}, "last": {}})
            with lucy_message.work(event):
                for v in wake:
                    _queue(db, KEY[v], "owner", OWNER_HEAD+body, thread)
    return {"to": wake, "journal": entry, "thread": thread, "settled": None}


def voice_mark(db, key, reply):
    """The Stop hook's part (after heard()): the reply's last "rule: yes" or "corrected: <words>" line (VOICE_MARK), by the
    hook's pane. Both point at the owner line that woke the voice (the newest addressed to it since its last turn, the
    owner's own: never You?). rule: yes: its exact words join the standing rules (monologue._rules); it grants
    nothing else. corrected: the voice's own earlier stream line within the conversation's horizon (same conversation
    when both are tagged) holding those words is marked corrected by it (the librarian links it as _corrected does);
    never an owner line, the other voice's or a reading. Each mark is a line in the voice's stream (refs mark) and a
    chat.marked event; the owner undoes it (undo_mark). Returns the mark, or None (none or refused)."""
    import lucytop.knowledge.monologue as lucy_monologue
    voice = VOICE.get(key)
    said = [m for m in map(VOICE_MARK.match, str(reply or "").splitlines()) if m]
    if voice is None or not said:
        return None
    owner = next(((i, t, r) for i, t, r in ((i, t, json.loads(r)) for i, t, r in db.execute(
        "SELECT id, text, refs FROM journal WHERE source='user' AND kind='finding' AND at>? AND json_valid(refs) AND "
        "json_extract(refs,'$.monologue')='stream' AND json_extract(refs,'$.voice')=? ORDER BY id DESC LIMIT 20",
        (lucy_handoff._last_end(db, key), OWNER))) if voice in (r.get("to") or ())), None)
    if owner is None or owner[2].get("from") != OWNER:
        return None
    if said[-1].group(1):
        got, text = {"kind": "rule", "line": owner[0]}, words("marked_rule", text=ARROW.sub("", owner[1]))
    else:
        wrong, th = _clean(said[-1].group(2), 120), (owner[2].get("thread") or {}).get("id")
        target = next(((i, t) for i, t, r in ((i, t, json.loads(r)) for i, t, r in db.execute(
            "SELECT id, text, refs FROM journal WHERE id<? AND at>=? AND kind='finding' AND json_valid(refs) AND "
            "json_extract(refs,'$.monologue')='stream' AND json_extract(refs,'$.voice')=? AND json_extract(refs,'$.from') "
            "IS NULL AND json_extract(refs,'$.mark') IS NULL ORDER BY id DESC LIMIT ?",
            (owner[0], time.time()-_horizon(), voice, int(lucy_config.get("context.since.lines")))))
            if wrong.casefold() in str(t).casefold() and (th is None or (r.get("thread") or {}).get("id") in (None, th))), None)
        if target is None:
            return None
        got = {"kind": "corrected", "line": target[0], "by": owner[0], "words": wrong}
        text = words("marked_corrected", text=_clean(target[1], 200), words=wrong)
    lucy_monologue.note(voice, text, db=db, extra={"mark": got, "condensed": False})
    got["journal"] = db.execute("SELECT MAX(id) FROM journal").fetchone()[0]
    lucy_store.publish(db, "chat.marked", voice, {"voice": voice, **got}, commit=False)
    return got


def undo_mark(journal_id, door="mind"):
    """U, the owner's undo of a voice's mark (VOICE_REFUSED unmark): the mark line says undone, a "You" line in the
    voice's stream (steer unmark) and a chat.unmarked event; the librarian takes a corrected link back. Returns the
    mark line's id, or None when it is not a live mark."""
    if door not in DOORS or door == "pane" or in_voice_pane():
        raise Refused("undoing a mark is the owner's act")
    import lucytop.knowledge.monologue as lucy_monologue
    with lucy_store.connect() as db:
        with db:
            row = db.execute("SELECT refs FROM journal WHERE id=?", (int(journal_id),)).fetchone()
            refs = json.loads(row[0]) if row and row[0] else {}
            got = refs.get("mark") if isinstance(refs, dict) else None
            if not isinstance(got, dict) or refs.get("voice") not in VOICES or got.get("undone"):
                return None
            got["undone"] = True
            db.execute("UPDATE record.journal SET refs=? WHERE id=?", (json.dumps(refs), int(journal_id)))
            voice = refs["voice"]
            lucy_journal.record_now(db, "user", "finding", words("unmarked", name=NAME[voice]), key=lucy_monologue.PANE_OF[voice],
                                    refs={"voice": voice, "pane": lucy_monologue.PANE_OF[voice], "monologue": lucy_monologue.STREAM,
                                          "from": OWNER, "steer": "unmark", "item": int(journal_id)})
            lucy_store.publish(db, "chat.unmarked", OWNER, {"voice": voice, "by": door, "journal": int(journal_id), **got},
                               commit=False, src=lucy_message.door(door))
    return int(journal_id)


def refile(journal_id, door="mind"):
    """J, the owner's "move line" (VOICE_REFUSED refile): the owner's own chat line leaves the conversation it was filed
    in and starts its own (named by the librarian from it). Only the tag changes, never the text. Returns the new
    conversation id, or None when it is not the owner's line."""
    if door not in DOORS or door == "pane":
        raise Refused(f"not an owner door: {door!r}")
    with lucy_store.connect() as db:
        with db:
            row = db.execute("SELECT text, refs FROM journal WHERE id=? AND source='user'", (int(journal_id),)).fetchone()
            refs = json.loads(row[1]) if row and row[1] else {}
            if not isinstance(refs, dict) or refs.get("voice") != OWNER or refs.get("from") != OWNER:
                return None
            refs["thread"] = tag(journal_id, name(row[0]))
            refs.pop("ask", None)
            db.execute("UPDATE record.journal SET refs=? WHERE id=?", (json.dumps(refs), int(journal_id)))
            lucy_store.publish(db, "chat.filed", OWNER, {"journal": int(journal_id), "by": door, "thread": refs["thread"]},
                               commit=False, src=lucy_message.door(door))
    return int(journal_id)


def turn_thread(db, key):
    """tag() of the conversation a voice's pane works on now: that of the line delivered to it since its last turn
    ended, else None. Its reply and the acts it publishes meanwhile (handoffs, results, Stacks and initiative acts)
    carry it."""
    try:
        _table(db)
        row = db.execute("SELECT thread, done_at FROM chat_out WHERE key=? AND thread IS NOT NULL AND state IN "
                         "('delivered','typed','delivering') ORDER BY done_at DESC, id DESC LIMIT 1", (key,)).fetchone()
        if row is None or (row[1] or 0) < lucy_handoff._last_end(db, key):
            return None
        return tag_of(db, row[0])
    except Exception:
        return None


def prompted(db, key, prompt, text):
    """The UserPromptSubmit hook's owner door, inside its transaction: a prompt typed into a voice's pane. A delivery
    LucyTop typed (marked()) is skipped; one that starts like a delivery but has no fresh mark is written as You?
    (UNSURE, data); else "→ Lucy: <head>" as the owner's. text: the prompt as the journal keeps it (masked, held).
    Returns the journal id written, or None."""
    import lucytop.knowledge.monologue as lucy_monologue
    voice = VOICE.get(key)
    if voice is None or not isinstance(prompt, str) or not prompt.strip() or marked(db, key, prompt):
        return None
    unsure = prompt.lstrip().startswith(DELIVERY_HEADS)
    head = _clean(lucy_monologue.head(text))
    if not head:
        return None
    entry, event = _owner_line(db, f"→ {NAME[voice]}: {head}", (voice,), "pane", unsure=unsure)
    import lucytop.plane.turns as lucy_turns
    lucy_turns.put(db, key, event, ask=not unsure)
    return entry


# -- delivery (plane/handoff.py's rules) --------------------------------------------------------------------------

OF = {"owner": "say", "relay": "response"}   # what a queued line carries, by its kind; any other is LucyTop's own note


def _queue(db, key, kind, text, thread, state="pending"):
    """Queue a line for a pane, with the message it carries: what the running work answers (message.work)."""
    _table(db)
    now = lucy_message.current()
    i = db.execute("INSERT INTO chat_out(at, thread, key, kind, text, state, event) VALUES(?,?,?,?,?,?,?)",
                   (time.time(), thread, key, kind, _one_line(lucy_store.mask_text(text)[0]), state, now and now.cause)).lastrowid
    if state == "pending":
        lucy_store.publish(db, "chat.queued", "lucytop", {"key": key, "kind": kind, "id": i, "thread": tag_of(db, thread)},
                           commit=False)
    return i


def pending(db, key=None):
    _table(db)
    sql = "SELECT id, key, kind, text, state FROM chat_out WHERE state IN ('pending','blind')"+(" AND key=?" if key else "")
    return [dict(zip(("id", "key", "kind", "text", "state"), r)) for r in db.execute(sql+" ORDER BY id", (key,) if key else ())]


def _last_delivery(db, key):
    rows = [db.execute("SELECT MAX(done_at) FROM chat_out WHERE key=? AND state IN ('delivered','typed','delivering')",
                       (key,)).fetchone()[0]]
    if key == lucy_handoff.LUCY_KEY:
        lucy_handoff._table(db)
        rows.append(db.execute("SELECT MAX(done_at) FROM handoffs WHERE state IN ('delivered','typed','delivering')").fetchone()[0])
    rows = [r for r in rows if r is not None]
    return max(rows) if rows else None


def _settle_row(i, state, note):
    with lucy_store.connect() as db:
        with db:
            db.execute("UPDATE chat_out SET state=?, done_at=?, note=? WHERE id=? AND state='delivering'",
                       (state, time.time() if state != "pending" else None, note, i))


def deliver(key, tmux=None):
    """One step for a voice's pane: type its oldest pending chat line with Enter, only when F12 does not hold handoffs,
    no turn of the voice is open, nothing was delivered to it since its last turn ended (one per prompt) and its screen
    shows Claude Code's prompt, empty (handoff.type_into: no question, not busy, the owner not typing there). A relay
    (the other voice's round) goes only while _relay_spend() allows it: else it stays pending ("held") until the voice's
    Initiative level and budget allow it, and the oldest pending line that is not a relay goes instead. Returns "paused", "none", "busy",
    "held", "claimed", "typed" or "maybe typed" (never retyped)."""
    import lucytop.ui.control as lucy_control
    tmux = tmux or lucy_handoff._tmux
    with lucy_store.connect() as db:
        try:
            if lucy_pause.blocks(db, "handoff"):
                return "paused"
        except Exception:
            return "paused"
        _table(db)
        row = db.execute("SELECT id, text FROM chat_out WHERE key=? AND state='pending' ORDER BY id LIMIT 1", (key,)).fetchone()
        if row is None:
            db.commit()
            return "none"
        last = _last_delivery(db, key)
        if lucy_handoff.busy(db, key) or (last is not None and last >= lucy_handoff._last_end(db, key)):
            db.commit()
            return "busy"
        db.commit()
        i, text = row
        kind = db.execute("SELECT kind FROM chat_out WHERE id=?", (i,)).fetchone()[0]
        spent = None
        db.execute("BEGIN IMMEDIATE")
        try:
            if kind in ("relay", "loop"):   # a loop hint is an unprompted turn of Luke's too
                spent = _relay_spend(db, VOICE[key])
                if spent is None:   # held: the owner's own lines (and notices) never wait behind it
                    other = db.execute("SELECT id, text, kind FROM chat_out WHERE key=? AND state='pending' AND "
                                       "kind NOT IN ('relay', 'loop') ORDER BY id LIMIT 1", (key,)).fetchone()
                    if other is None:
                        db.execute("COMMIT")
                        return "held"
                    i, text, kind = other
            got = db.execute("UPDATE chat_out SET state='delivering', done_at=? WHERE id=? AND state='pending'",
                             (time.time(), i)).rowcount
            if got == 1:
                mark(db, key, text, db.execute("SELECT event FROM chat_out WHERE id=?", (i,)).fetchone()[0], OF.get(kind, "note"))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        if got != 1:
            if spent is not None:   # another deliver took it: our round is given back
                _relay_refund(VOICE[key], spent)
            return "claimed"
    try:
        out = lucy_handoff.type_into(tmux, key, text, enter=True)
    except lucy_handoff.Busy:
        _settle_row(i, "pending", None)
        if spent is not None:   # not typed: the round is given back (a maybe-typed one stays spent)
            _relay_refund(VOICE[key], spent)
        return "busy"
    except lucy_control.MaybeTyped as exc:
        _settle_row(i, "typed", str(exc))
        return "maybe typed"
    except BaseException:
        _settle_row(i, "pending", None)
        if spent is not None:
            _relay_refund(VOICE[key], spent)
        raise
    _settle_row(i, "delivered", out)
    return "typed"


def _relay_spend(db, voice):
    """A relayed round may reach voice (42x44, §4.3 item 9): its Initiative level is not 0 (Quiet), F12 does not hold
    initiative, and one unprompted turn fits its Initiative budget (RELAY_BUDGET), which this spends. The spend's stamp,
    or None (held; unreadable: held)."""
    import lucytop.plane.initiative as lucy_initiative
    try:
        if lucy_initiative.level(voice, db) == 0 or lucy_pause.blocks(db, lucy_initiative.SOURCE):
            return None
        now = time.time()
        return now if lucy_initiative.spend(db, voice, RELAY_BUDGET, now=now) else None
    except Exception:
        return None


def _relay_refund(voice, at):
    """Give back the RELAY_BUDGET spend stamped at (a relay that was not typed), never a nudge's."""
    import lucytop.plane.initiative as lucy_initiative
    lucy_initiative.refund(voice, RELAY_BUDGET, at)


def try_now(keys, tmux=None):
    """One delivery attempt per voice key, each bounded by its tmux calls; {key: outcome or the error's words}."""
    out = {}
    for key in keys:
        try:
            out[key] = deliver(key, tmux)
        except Exception as exc:
            out[key] = f"{type(exc).__name__}: {exc}"
    return out


def watch(stop, key, tmux=None, subscribe=None):
    """A voice's server's delivery loop for its own pane: one attempt at start, then on the end of its turn, pause.off
    and a chat line queued for it (the bus, else polling the outbox). Runs until stop is set."""
    import lucytop.plane.bus as lucy_bus
    subscribe = subscribe or lucy_bus.subscribe

    def attempt():
        try:
            deliver(key, tmux)
        except Exception:
            pass
    attempt()
    for event in subscribe(["episode.ended", "pause.off", "chat.queued"], stop=stop):
        if stop.is_set():
            break
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        topic = event.get("topic")
        if topic == "pause.off" or (topic == "chat.queued" and payload.get("key") == key) or \
                (topic == "episode.ended" and str(payload.get("id", "")).startswith(f"lucy-claude|{key}|")):
            attempt()


# -- consensus -----------------------------------------------------------------------------------------------------

def _day():
    return time.strftime("%Y-%m-%d")


def spend(voice, db=None):
    """The one door for a voice's line in a thread (plan 44 T4b; wired to the Initiative budgets at the 42×44 merge):
    True, and the line counted, while the day's lines are fewer than chat.per_day; else False. Inside the caller's
    transaction (db). Loops are caught by meaning (loops()), never by a count."""
    own = db is None
    d = lucy_store.open_db() if own else db
    try:
        key = f"chat.spent.{_day()}"
        spent = int(lucy_store._get_meta(d, key) or 0)
        if spent >= int(setting("per_day")):
            return False
        d.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(spent+1)))
        if own:
            d.commit()
        return True
    finally:
        if own:
            d.close()


def _narrate(db, text):
    import lucytop.knowledge.monologue as lucy_monologue
    lucy_monologue.narrate(text, db=db)


def _agreed(db, t, plan, by, author):
    t.update(state="agreed", agreed={"plan": plan, "by": by, "author": author})
    _drop(db, t["id"])
    _narrate(db, words("agreed", plan=plan))
    event = lucy_store.publish(db, "chat.agreed", "lucytop", {"thread": tag_of(db, t["id"]), "plan": plan, "by": by, "author": author},
                               commit=False, src=None if by == OWNER else f"session:{by}")
    who = "the owner" if by == OWNER else NAME.get(by, by)
    with lucy_message.work(event):
        _queue(db, lucy_handoff.LUKE_KEY, "notice", words("to_luke", plan=plan, who=who), t["id"])


def _settle(db, t, choice):
    """The owner settles the thread ("go", "go lucy", "go <plan>"): the chosen plan is agreed by the owner. Returns
    the plan, or None when the choice is unclear (the line still goes to both voices)."""
    plans = {v: p for v, p in (t.get("plans") or {}).items() if p}
    if choice in VOICES:
        plan = plans.get(choice)
    elif choice:
        plan = choice if choice in plans.values() else None
    else:
        plan = next(iter(set(plans.values()))) if len(set(plans.values())) == 1 else None
    if plan is None:
        return None
    _agreed(db, t, plan, OWNER, (t.get("authors") or {}).get(plan))
    _save_thread(db, t)
    return plan


def _drop(db, thread, kinds=("relay",)):
    """A thread ended or superseded: the relays it still held are cancelled, never released into a new one. The owner's
    own lines are never dropped (owner ruling: the owner's words are never lost; an undelivered one still goes, in
    order), nor the note to Luke of an agreed plan."""
    _table(db)
    db.execute(f"UPDATE chat_out SET state='cancelled', done_at=?, note='thread over' WHERE thread=? AND state IN "
               f"('pending','blind') AND kind IN ({','.join('?'*len(kinds))})", (time.time(), thread, *kinds))


def _end(db, cid, th, why="per_day", t=None):
    """The day's lines spent in conversation cid: its open thread ends (no more relays; both views
    when plans were put forward) and Luke is asked to close it (done:/open:)."""
    t = t if t is not None else _thread(db)
    if t and t.get("id") == cid and t.get("state") == "open":
        t["state"] = "ended"
        _drop(db, cid)
        if any((t.get("plans") or {}).values()):
            say = lambda v: (t.get("plans") or {}).get(v) or (t.get("last") or {}).get(v) or words("nothing")
            _narrate(db, words("no_agreement", lucy=say("lucy"), luke=say("luke")))
        _save_thread(db, t)
    _queue(db, lucy_handoff.LUKE_KEY, "close", words("close_ask", topic=th["topic"]), cid)
    lucy_store.publish(db, "chat.ended", "lucytop", {"thread": th, "why": why, "plans": (t or {}).get("plans") or {}},
                       commit=False)


def _close(db, cid, how, what):
    """Luke's final done:/open: line closes conversation cid: nothing more relays on it, no line joins it."""
    what = _clean(what, 200)
    t = _thread(db)
    if t and t.get("id") == cid:
        t.update(state="closed", closed={"how": how, "what": what})
        _save_thread(db, t)
    _drop(db, cid, kinds=("relay", "close", "loop"))
    _narrate(db, words(how, what=what))
    lucy_store.publish(db, "chat.closed", "lucytop", {"thread": tag_of(db, cid) or tag(cid, ""), "how": how, "what": what},
                       commit=False, src="session:luke")
    return "closed"


def _merge(db, a, b):
    """Luke's "merge: #a #b": conversation a joins b from now on (an id or a name; the newest of that name)."""
    lines = _lines(db, time.time())
    convs = _group(lines, None, _said(db))[0]
    pick = lambda ref: int(ref) if ref.isdigit() else next((c["id"] for c in sorted(convs.values(), key=lambda c: -c["last"])
                                                            if c["topic"] == ref.lower()), None)
    src, into = pick(a), pick(b)
    if src is None or into is None or src == into:
        return None
    lucy_store.publish(db, "chat.merged", "librarian", {"from": tag_of(db, src) or tag(src, a), "into": tag_of(db, into) or tag(into, b),
                                                        "by": "luke"}, commit=False, src="session:luke")
    return "merged"


def _relay(voice, head, extra, th):
    text = _clean(" ".join([head, *extra])).replace("[", "(").replace("]", ")")   # never a fence or an "[the owner]:" inside
    other = next(v for v in VOICES if v != voice)
    return words("relay", name=NAME[voice], other=NAME[other], text=text,
                 thread=f"#{th['topic']}".replace("[", "(").replace("]", ")") if th else "")


def _release(db, key, t):
    """This voice has spoken (or ended a turn silent): what it was held from (blind) comes."""
    voice = VOICE[key]
    if voice not in t.setdefault("spoke", []):
        t["spoke"].append(voice)
    for (i,) in db.execute("SELECT id FROM chat_out WHERE key=? AND thread=? AND state='blind'", (key, t["id"])).fetchall():
        db.execute("UPDATE chat_out SET state='pending' WHERE id=?", (i,))
        lucy_store.publish(db, "chat.queued", "lucytop", {"key": key, "kind": "relay", "id": i, "thread": tag_of(db, t["id"])},
                           commit=False)


def thread_refs(db, key):
    """{thread: tag} of the conversation a voice's reply joins (turn_thread()), for the Stop hook's stream line, or {}."""
    th = turn_thread(db, key)
    return {"thread": th} if th else {}


def heard(db, key, reply):
    """The Stop hook's part, inside its transaction. Luke's final done:/open: line (pane CC only) closes the
    conversation of the line delivered to him ("closed"); his "merge: #a #b" merges two ("merged"). In the open owner
    thread a silent turn relays nothing and releases what the voice was held from ("silent"); a reply spends a line
    (spend(), the day's cap: spent out, the thread ends), states or changes its plan, agrees with the OTHER voice's plan
    (the writer is the hook's pane, never the text), or is relayed to the other voice fenced as a proposal (held, blind,
    until that voice has spoken or ended a turn silent). Returns what happened, or None."""
    import lucytop.knowledge.monologue as lucy_monologue
    voice = VOICE.get(key)
    if voice is None:
        return None
    _table(db)
    reply = str(reply or "")
    final = next((line for line in reversed(lucy_monologue.confidence(reply)[2].splitlines()) if line.strip()), "") \
        if reply.strip() else ""   # a trailing confidence line (T4d) never hides agree:, done: or merge:
    t = _thread(db)
    if voice == "luke" and (DONE.match(final) or MERGE.match(final)):   # the referee is Luke, by the hook's pane
        close, merge = DONE.match(final), MERGE.match(final)
        if merge:
            return _merge(db, merge.group(1), merge.group(2))
        cid = (turn_thread(db, key) or {}).get("id") or (t or {}).get("id")
        return _close(db, cid, close.group(1).lower(), close.group(2)) if cid is not None else None
    if not t or t.get("state") != "open" or voice not in (t.get("to") or ()):
        return None
    if not reply.strip():   # silence is fine
        _release(db, key, t)
        _save_thread(db, t)
        return "silent"
    other = next(v for v in VOICES if v != voice)
    if not spend(voice, db):
        _end(db, t["id"], tag_of(db, t["id"]) or tag(t["id"], ""), why="per_day", t=t)
        return "spent"
    head = _clean(lucy_monologue.head(reply))
    t.setdefault("last", {})[voice] = _clean(head, 120)
    said = PLAN.findall(reply)
    plans, authors = t.setdefault("plans", {}), t.setdefault("authors", {})
    if said:
        plan = said[-1].lower()
        if plans.get(voice) in (None, plan) or EVIDENCE.search(reply):   # a changed position names its evidence
            plans[voice] = plan
            authors.setdefault(plan, voice)
    agree = AGREE.match(final)
    if agree and re.search(r"\bbecause:\s*\S", agree.group(2), re.I) and re.search(r"\bbut:\s*\S", agree.group(2), re.I):
        plan = agree.group(1).lower()
        author = authors.get(plan)
        if author is not None and author != voice:   # agreeing to one's own plan never counts
            _agreed(db, t, plan, voice, author)
            _save_thread(db, t)
            return "agreed"
    if other in (t.get("to") or ()):
        extra = [line.strip() for line in reply.splitlines() if (PLAN.match(line) or AGREE.match(line) or RECAP.match(line))
                 and line.strip() not in head]
        _queue(db, KEY[other], "relay", _relay(voice, head, extra, tag_of(db, t["id"])), t["id"],
               state="pending" if other in (t.get("spoke") or ()) else "blind")
    _release(db, key, t)
    _save_thread(db, t)
    return "relayed"


# -- the command line ----------------------------------------------------------------------------------------------

def add_flags(parser):
    parser.add_argument("--say", metavar="TEXT", help="Say TEXT through Mike. Only an owner door decides.")
    parser.add_argument("--kind", choices=tuple(ROUTES), help="Correct the input kind for --say")
    parser.add_argument("--self", nargs="*", metavar="ARG", help="Self pages, log, gauges, add SECTION TEXT, dial NAME STEP, tag NAME, restore NAME")
    parser.add_argument("--resume-loop", type=int, metavar="ID", help="Resume a conversation held for lack of progress")
    parser.add_argument("--undo", type=int, metavar="ASK", help="Undo a linked self change if it is still current")
    parser.add_argument("--reply", type=int, metavar="ASK", help="Read Mike's latest response for ASK")


def wanted(args):
    return any(getattr(args, k, None) is not None for k in ("say", "reply", "self", "resume_loop", "undo", "kind"))


def run_cli(args, out=None, tmux=None):
    import sys
    out = out or sys.stdout
    try:
        if getattr(args, "kind", None) and getattr(args,"say",None) is None:
            raise ValueError("--kind needs --say")
        if getattr(args, "self", None) is not None:
            from lucytop.knowledge import self as identity
            if in_voice_pane(tmux):
                raise Refused("the self is an owner door")
            with lucy_store.connect() as db:
                print(identity.command(db, args.self), file=out)
            return 0
        for name in ("undo", "resume_loop"):
            if getattr(args, name, None) is not None:
                from lucytop.plane import session
                if in_voice_pane(tmux):
                    raise Refused("only the owner can undo or resume")
                with lucy_store.connect() as db:
                    fn = session.undo if name == "undo" else session.resume
                    print(fn(db, getattr(args, name), by="cli"), file=out)
                return 0
        if getattr(args, "reply", None) is not None:
            from lucytop.plane import session
            if in_voice_pane(tmux):
                raise Refused("only the owner reads the Reply")
            with lucy_store.connect() as db:
                print(json.dumps(session.response(db, args.reply), ensure_ascii=False, indent=2), file=out)
            return 0
        got = say(args.say, "cli", tmux=tmux, intent=getattr(args, "kind", None))
    except (Refused, ValueError) as exc:
        print(f"Error: {exc}", file=out)
        return 2
    if "status" in got:
        print(f"#{got['ask']} {got['intent']} → {', '.join(got['to'])} · {got['status']}", file=out)
        return 0
    keys = [KEY[v] for v in got["to"]]
    done = try_now(keys, tmux)
    names = " and ".join(NAME[v] for v in got["to"])
    held = [VOICE[k] for k, r in done.items() if r not in ("typed",)]
    print(words("said", names=names) if not held else words("held", names=names), file=out)
    return 0


ROUTES = {"shell": "terminal", "lazy": "lazy", "plan": "luke", "act": "lucy", "task": "luke",
          "prompt": "mike", "context": "mind", "meta": "mike", "internal": "lucy", "question": "log",
          "answer": "loop", "discussion": "mike", "other": "mike"}
RULES = (
    ("internal", r"^(?:/(?!\w+/)|(?:lucytop\b|pause|resume|initiative|approve|reject|forget|open the system map|set initiative)\b)"),
    ("shell", r"^\$ "),
    ("lazy", r"^(?:\?\?|(?:write|draft|show me|give me) (?:a |the )?(?:shell )?command|what(?:'s| is) eating)"),
    ("meta", r"^(?:.*\b(?:meta ?prompt|(?:make|write|create|repair|generate|draft|improve) (?:a |the )?prompt)\b|how (?:are|do) you (?:decid|think)|explain_self)"),
    ("task", r"^(?:task\b|remind me|every\b|schedule\b)|\b(?:by|every|each) (?:tomorrow|next|\w+day|week|month|\d)"),
    ("plan", r"^(?:plan|design|outline|work out|figure out|come up with|help me plan|think through|how (?:can|should) (?:we|i))\b"),
    ("act", r"^(?:(?:please|can you|could you) )?(?:empty|delete|remove|move|copy|rename|open|close|tidy|clean|fix|check|install|restart|run|start|stop|save|create|find|update|change)\b"),
    ("context", r"^(?:context\b|remember\b|for context|fyi\b|note that|i prefer|my .+ is |the .+ (?:is|was|will be) )"),
    ("answer", r"^(?:yes|no|yep|nope|the (?:first|second|third|last) one|answer:)\b"),
    ("discussion", r"^(?:i(?:'m| am| think| wonder| feel)|let's|maybe|we should|what if|discuss|tell me about|hello|hi)\b"),
    ("question", r"^(?:what|when|where|who|which|how|why|is|are|status|tasks|decisions|approvals|show (?:me )?(?:the )?(?:tasks|queue|approvals))\b"),
    ("prompt", r"^(?:prompt|summari[sz]e|translate|compare|describe|explain|write|list|review)\b")
)


def route(db, text, override=None):
    """One intent and its first destination. Corrections never change anyone's permissions."""
    import shutil
    from lucytop.lazy import route as lazy
    line = text.strip().casefold().replace("’", "'")
    address = re.match(r"@(lucy|luke|mike)\b", line)
    kind = override or lucy_store._get_meta(db, "route."+digest(line))
    if isinstance(kind, dict):
        row = db.execute("SELECT text,refs FROM record.journal WHERE id=?", (kind.get("journal"),)).fetchone()
        try:
            refs = json.loads(row[1] or "{}") if row else {}
        except (ValueError, TypeError):
            refs = {}
        kind = (kind.get("kind") if row and row[0].strip().casefold().replace("’", "'") == line
                and isinstance(refs, dict) and refs.get("correction") == kind.get("kind") else None)
    if not kind:
        if address:
            kind = "prompt"
        else:
            first = line.split()[0]
            kind = next((k for k, pattern in RULES if re.search(pattern, line)), "other")
            if kind == "other" and not first.startswith(("/", "$", "?")):
                executable = first in ("cd", "pwd", "echo", "export", "du", "df", "ps", "ls", "git", "grep", "cat", "top") or shutil.which(first)
                if executable and lazy.decide(line, "command", check_syntax=False)[0] == "run":
                    kind = "shell"
            if kind in ("other", "discussion", "prompt") and not line.startswith(("/", "$", "?")):
                kind = corrected_kind(db, line) or kind
    if kind not in ROUTES:
        raise ValueError("unknown input kind")
    return kind, address[1] if address and kind == "prompt" else ROUTES[kind]


def corrected_kind(db, line):
    """Recent explicit corrections only. Read the original records so forget needs no new cache."""
    from lucytop.llm import gateway
    if gateway._fenced("", line):
        return None
    words = set(re.findall(r"\w+", line))
    best, labels, seen = 0, set(), set()
    limit = max(0, int(lucy_config.get("session.route_examples")))
    ids = lucy_store._get_meta(db, "route.corrections")
    if not limit or not isinstance(ids, list):
        return None
    ids = [i for i in ids[-limit:] if type(i) is int]
    if not ids:
        return None
    # shortcut: lexical overlap misses synonyms, measure owner examples before adding a semantic classifier.
    rows = db.execute("SELECT text,refs,source FROM record.journal WHERE id IN ("+
                      ",".join("?" for _ in ids)+") ORDER BY id DESC", ids).fetchall()
    for text, raw, source in rows:
        try:
            refs = json.loads(raw or "{}")
        except (ValueError, TypeError):
            continue
        if not isinstance(refs, dict):
            continue
        kind = refs.get("correction")
        normalized = text.strip().casefold().replace("’", "'")
        if normalized in seen:
            continue
        if source != "user" or kind not in ROUTES or refs.get("voice") != OWNER or refs.get("door") not in ("cli", "mind"):
            continue
        seen.add(normalized)
        if kind in ("shell", "act", "internal") or refs.get("local_only") or gateway._fenced("", text):
            continue
        other = set(re.findall(r"\w+", normalized))
        shared = len(words & other)
        score = shared / max(1, len(words | other)) if shared >= 2 else 0
        if score > best:
            best, labels = score, {kind}
        elif score == best:
            labels.add(kind)
    if best and best >= lucy_config.get("session.route_similarity") and len(labels) == 1:
        return labels.pop()
