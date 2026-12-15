"""The group chat (plan 44 T4b): the owner talks into the stream as a person, and Lucy and Luke both hear it.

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
- **Consensus.** In a thread (an owner line to both voices) each voice's reply (its Stop hook: heard()) reaches the
  other fenced as data, a proposal; its first line is written before it receives the other's (blind: a relay waits
  until its recipient has spoken). A voice states a plan with a line "plan: <id>"; the OTHER voice agrees with a final
  line "agree: <id> because: … but: …" (by the hook's pane, never the text's claim). A changed plan names its evidence
  ("because:" or "evidence:"), else the old one stands. Agreement says "✓ agreed: <plan>" and asks Luke to turn it into
  plan_save / plan_handoff (the existing channel). No agreement within chat.rounds ends the thread with "no agreement:
  …; your call"; the owner settles at any time with "go" ("go lucy", "go luke", "go <plan>").
- **Rounds** go through spend(voice): chat.rounds per voice per thread and chat.per_day in all (owner-only settings).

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

OWNER = "owner"          # the owner's stream: bus topic stream.owner, speaker You (ui.mind_chat.speakers)
UNSURE = "owner?"        # a pane prompt the hook could not tell from a delivery: You?, dim, data
TOPIC = "stream.owner"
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
OWNER_HEAD = "[the owner]: "
# How a delivered line starts: a prompt starting so with no fresh mark is unsure (You?), never the owner's own words
DELIVERY_HEADS = ("[the owner]", "[handoff #", "[Lucy's proposal", "[Luke's proposal", "[LucyTop",
                  "[initiative]")   # 42x44: a nudge's or a stamped handoff's head too (initiative.MARK)
RELAY_BUDGET = "nudges_per_hour"   # 42x44 (§4.3 item 9): a relayed round is an unprompted turn of the voice it reaches
THREAD = "chat.thread"   # store meta: the current owner thread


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
               "text TEXT, state TEXT, done_at REAL, note TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS delivery_marks(id INTEGER PRIMARY KEY, at REAL, key TEXT, digest TEXT, used REAL)")


# -- the delivery mark ---------------------------------------------------------------------------------------------

def digest(text):
    return hashlib.sha256(_one_line(text).encode()).hexdigest()


def mark(db, key, text):
    """Record that LucyTop is about to type text into a voice's pane (a handoff, a chat delivery, an initiative nudge):
    the pane's UserPromptSubmit hook then knows it for a delivery, never the owner's words. Inside the caller's
    transaction. The one "LucyTop typed this" mechanism (42x44): a digest of the exact text, honoured once, within
    chat.mark_seconds; an initiative turn also needs its turn mark's nonce at the text's start (initiative.on_prompt
    asks marked() only when the nonce matches, so a replayed or forged line begins nothing)."""
    _table(db)
    return db.execute("INSERT INTO delivery_marks(at, key, digest) VALUES(?,?,?)", (time.time(), key, digest(text))).lastrowid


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


def _owner_line(db, text, to, door, unsure=False, thread=None):
    """One line in the owner's stream (journal source user, refs voice owner, monologue stream) and its bus event."""
    refs = {"voice": OWNER, "monologue": "stream", "from": UNSURE if unsure else OWNER, "to": list(to), "door": door,
            **({"thread": thread} if thread else {})}
    entry = lucy_journal.record_now(db, "user", "finding", text, refs=refs)
    lucy_store.publish(db, TOPIC, OWNER, {**refs, "text": text, "journal": entry}, commit=False)
    return entry


def address(text):
    """(voices, text without the address): "@lucy …" or "@luke …" to one voice, anything else to both."""
    m = ADDRESS.match(text or "")
    return ((m.group(1).lower(),), text[m.end():]) if m else (VOICES, text)


def say(text, door, *, tmux=None):
    # door "mind" is trusted as the owner's because no voice can reach the Mind window's line: MCP dashboard_key and
    # dashboard_click refuse the window (and `>` is in VOICE_REFUSED); keep it that way
    """The owner says text into the stream from an owner door (DOORS but the pane's, which is the hook's: prompted()):
    the "You" line, a new thread when it goes to both voices (or, "go …", the current thread settled), and one
    delivery queued per addressed voice as "[the owner]: …". Never parses decision verbs. Refused (Refused) for an
    unknown door, and for --say (cli) from inside a voice's pane. Returns {to, journal, thread, settled}."""
    if door not in DOORS or door == "pane":
        raise Refused(f"not an owner door: {door!r}")
    if door == "cli" and in_voice_pane(tmux):
        raise Refused("--say is the owner's: it is refused inside a voice's pane")
    to, body = address(str(text or ""))
    body = _clean(body)
    if not body:
        raise ValueError("nothing to say")
    shown = body if len(to) > 1 else f"→ {NAME[to[0]]}: {body}"
    settled = None
    with lucy_store.connect() as db:
        _table(db)
        with db:
            t = _thread(db)
            go = GO.match(body) if len(to) > 1 else None
            if go and t and t.get("state") == "open":   # the owner settles the thread: the line first, then the note
                thread = t["id"]
                entry = _owner_line(db, shown, to, door, thread=thread)
                for v in to:
                    _queue(db, KEY[v], "owner", OWNER_HEAD+body, thread)
                settled = _settle(db, t, (go.group(1) or "").lower())
                return {"to": list(to), "journal": entry, "thread": thread, "settled": settled}
            else:
                entry = _owner_line(db, shown, to, door)
                thread = None
                if len(to) > 1:   # an owner line to both: a new thread (the one before it ends where it stood)
                    if t:
                        _drop(db, t["id"])
                    thread = entry
                    _save_thread(db, {"id": entry, "at": time.time(), "to": list(to), "state": "open", "lines": {},
                                      "plans": {}, "authors": {}, "last": {}})
            for v in to:
                _queue(db, KEY[v], "owner", OWNER_HEAD+body, thread)
    return {"to": list(to), "journal": entry, "thread": thread, "settled": settled}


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
    return _owner_line(db, f"→ {NAME[voice]}: {head}", (voice,), "pane", unsure=unsure)


# -- delivery (plane/handoff.py's rules) --------------------------------------------------------------------------

def _queue(db, key, kind, text, thread, state="pending"):
    _table(db)
    i = db.execute("INSERT INTO chat_out(at, thread, key, kind, text, state) VALUES(?,?,?,?,?,?)",
                   (time.time(), thread, key, kind, _one_line(lucy_store.mask_text(text)[0]), state)).lastrowid
    if state == "pending":
        lucy_store.publish(db, "chat.queued", "lucytop", {"key": key, "kind": kind, "id": i, "thread": thread}, commit=False)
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
            if kind == "relay":
                spent = _relay_spend(db, VOICE[key])
                if spent is None:   # held: the owner's own lines (and notices) never wait behind it
                    other = db.execute("SELECT id, text, kind FROM chat_out WHERE key=? AND state='pending' AND "
                                       "kind IS NOT 'relay' ORDER BY id LIMIT 1", (key,)).fetchone()
                    if other is None:
                        db.execute("COMMIT")
                        return "held"
                    i, text, kind = other
            got = db.execute("UPDATE chat_out SET state='delivering', done_at=? WHERE id=? AND state='pending'",
                             (time.time(), i)).rowcount
            if got == 1:
                mark(db, key, text)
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


def spend(voice, db=None, thread=None):
    """The one door for a round (plan 44 T4b; wired to the Initiative budgets at the 42×44 merge): True, and the round
    counted, while the voice has spoken fewer than chat.rounds lines in the thread and the day's lines are fewer than
    chat.per_day; else False. Inside the caller's transaction (db); thread is changed in place."""
    own = db is None
    d = lucy_store.open_db() if own else db
    try:
        key = f"chat.spent.{_day()}"
        spent = int(lucy_store._get_meta(d, key) or 0)
        lines = (thread or {}).setdefault("lines", {})
        if lines.get(voice, 0) >= int(setting("rounds")) or spent >= int(setting("per_day")):
            return False
        lines[voice] = lines.get(voice, 0)+1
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
    lucy_store.publish(db, "chat.agreed", "lucytop", {"thread": t["id"], "plan": plan, "by": by, "author": author}, commit=False)
    who = "the owner" if by == OWNER else NAME.get(by, by)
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


def _end(db, t):
    t["state"] = "ended"
    _drop(db, t["id"])
    say = lambda v: (t.get("plans") or {}).get(v) or (t.get("last") or {}).get(v) or words("nothing")
    text = words("no_agreement", lucy=say("lucy"), luke=say("luke"))
    _narrate(db, text)
    lucy_store.publish(db, "chat.ended", "lucytop", {"thread": t["id"], "plans": t.get("plans") or {}}, commit=False)


def _relay(voice, head, extra):
    text = _clean(" ".join([head, *extra])).replace("[", "(").replace("]", ")")   # never a fence or an "[the owner]:" inside
    other = next(v for v in VOICES if v != voice)
    return words("relay", name=NAME[voice], other=NAME[other], text=text)


def heard(db, key, reply):
    """The Stop hook's part, inside its transaction: the voice's reply in the open owner thread spends a round
    (spend()), states or changes its plan, agrees with the OTHER voice's plan (the writer is the hook's pane, never the
    text), or is relayed to the other voice fenced as a proposal (held, blind, until that voice has spoken its own first
    line). Rounds out with no agreement: the thread ends with both views. Returns what happened, or None."""
    import lucytop.knowledge.monologue as lucy_monologue
    voice = VOICE.get(key)
    _table(db)
    t = _thread(db)
    if voice is None or not t or t.get("state") != "open" or voice not in (t.get("to") or ()) or not str(reply or "").strip():
        return None
    other = next(v for v in VOICES if v != voice)
    if not spend(voice, db, t):
        if all((t.get("lines") or {}).get(v, 0) >= int(setting("rounds")) for v in VOICES) or \
                int(lucy_store._get_meta(db, f"chat.spent.{_day()}") or 0) >= int(setting("per_day")):
            _end(db, t)
        _save_thread(db, t)
        return "spent"
    reply = str(reply)
    head = _clean(lucy_monologue.head(reply))
    t.setdefault("last", {})[voice] = _clean(head, 120)
    said = PLAN.findall(reply)
    plans, authors = t.setdefault("plans", {}), t.setdefault("authors", {})
    if said:
        plan = said[-1].lower()
        if plans.get(voice) in (None, plan) or EVIDENCE.search(reply):   # a changed position names its evidence
            plans[voice] = plan
            authors.setdefault(plan, voice)
    final = next((line for line in reversed(lucy_monologue.confidence(reply)[2].splitlines()) if line.strip()), "")   # a trailing confidence line (T4d) never hides agree:
    agree = AGREE.match(final)
    if agree and re.search(r"\bbecause:\s*\S", agree.group(2), re.I) and re.search(r"\bbut:\s*\S", agree.group(2), re.I):
        plan = agree.group(1).lower()
        author = authors.get(plan)
        if author is not None and author != voice:   # agreeing to one's own plan never counts
            _agreed(db, t, plan, voice, author)
            _save_thread(db, t)
            return "agreed"
    extra = [line.strip() for line in reply.splitlines() if (PLAN.match(line) or AGREE.match(line)) and line.strip() not in head]
    _queue(db, KEY[other], "relay", _relay(voice, head, extra), t["id"],
           state="pending" if (t.get("lines") or {}).get(other, 0) else "blind")
    for (i,) in db.execute("SELECT id FROM chat_out WHERE key=? AND thread=? AND state='blind'", (key, t["id"])).fetchall():
        db.execute("UPDATE chat_out SET state='pending' WHERE id=?", (i,))   # this voice has spoken: what it was held from comes
        lucy_store.publish(db, "chat.queued", "lucytop", {"key": key, "kind": "relay", "id": i, "thread": t["id"]}, commit=False)
    if all((t.get("lines") or {}).get(v, 0) >= int(setting("rounds")) for v in VOICES):
        _end(db, t)
    _save_thread(db, t)
    return "relayed"


# -- the command line ----------------------------------------------------------------------------------------------

def add_flags(parser):
    parser.add_argument("--say", metavar="TEXT", help="Say TEXT to Lucy and Luke (\"@lucy …\" or \"@luke …\" for one); "
                                                      "refused inside a voice's pane; never decides anything")


def wanted(args):
    return getattr(args, "say", None) is not None


def run_cli(args, out=None, tmux=None):
    import sys
    out = out or sys.stdout
    try:
        got = say(args.say, "cli", tmux=tmux)
    except (Refused, ValueError) as exc:
        print(f"Error: {exc}", file=out)
        return 2
    keys = [KEY[v] for v in got["to"]]
    done = try_now(keys, tmux)
    names = " and ".join(NAME[v] for v in got["to"])
    held = [VOICE[k] for k, r in done.items() if r not in ("typed",)]
    print(words("said", names=names) if not held else words("held", names=names), file=out)
    return 0
