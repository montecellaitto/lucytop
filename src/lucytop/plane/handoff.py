"""Luke's plans and the handoff between the two voices (plan 36 T6; design 28 §4.6, design 23).

A plan is a Markdown file Luke writes under <data folder>/plans/<name>.md (a document, not a change: it needs no
decision); its checklist lines (`- [ ]`, `- [x]`) are its steps. Luke hands work to Lucy with handoff(): a short brief
(what, why, the plan, optionally a step) published on the bus as plan.handoff, journaled and queued (table handoffs,
state host for a hosted turn, pending for a pane). The host schedules hosted work on its original conversation.
The pane queue holds at most plans.max_held. Lucy's watcher (watch(), in her pane MCP server) calls
deliver(), which claims one handoff atomically and types it into her pane as one line plus Enter, only on positive
evidence that she is idle at an empty prompt (see deliver); while F12 pauses the source handoff it holds them all. Lucy answers with result(), published as plan.result, which sets the step's state.

A handoff is information for Lucy, never the owner's approval: nothing here decides anything waiting on the owner,
and the line typed into Lucy's pane says so. Everything Lucy then does still goes through drafts, Decisions and the
light/heavy grades. Step states live in store meta `plan:<name>`; delivery states in the table handoffs.

Initiative (plan 42 T8): a handoff Luke makes in an initiative turn is stamped in its event payload ({initiative:
{sender, level, event}}, so it survives an F12 hold). deliver() then holds it while F12 pauses initiative, drops it at
Lucy's level 0, and in the claim's own transaction marks her next turn an initiative turn capped at min(stamped, her
level), with the handoff as origin; the line starts with initiative.MARK and the mark's nonce."""
import json
import os
import re
import stat
import subprocess
import time

import lucytop.core.config as lucy_config
import lucytop.core.text as lucy_layout
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store

NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
STEP = re.compile(r"^\s*[-*]\s+\[( |x|X)\]\s+(.*\S)")
STATES = ("waiting", "handed", "running", "done", "failed")
RESULT_STATES = ("running", "done", "failed")   # what Lucy reports
LUCY_KEY, LUKE_KEY = "C", "CC"


def folder():
    return lucy_config.data_dir()/"plans"


def _limit(key):
    return int(lucy_config.get(f"plans.{key}"))


def _name(plan):
    """A plan's name from "name" or "name.md": lowercase letters, digits, _ and -, 1-64 long."""
    text = str(plan or "").strip()
    text = text[:-3] if text.endswith(".md") else text
    if not NAME.fullmatch(text):
        raise ValueError("plan name must be 1-64 of a-z, 0-9, _ and - (optionally .md), starting with a letter or digit")
    return text


def path(plan):
    return folder()/f"{_name(plan)}.md"


def _private_folder():
    root = folder()
    lucy_config.private_folder(root)
    if not lucy_store.private_dir(root):
        raise ValueError(f"{root} is not a private folder of this user (or is a link); nothing written")
    return root


def save(plan, text):
    """Write Luke's plan (whole text) to <data folder>/plans/<name>.md: 0600 in a private 0700 folder, never through a
    link, at most plans.plan_bytes; replaced atomically. Returns the path."""
    name = _name(plan)
    if not isinstance(text, str) or not text.strip():
        raise ValueError("plan text is required")
    if lucy_store.mask_text(text)[1]:   # as drafts do: a plan never stores what looks like a secret
        raise ValueError("plan contains what looks like a secret; save it without the secret")
    data = text.encode("utf-8")
    if len(data) > _limit("plan_bytes"):
        raise ValueError(f"plan is over plans.plan_bytes ({_limit('plan_bytes')} bytes)")
    root = _private_folder()
    dest = root/f"{name}.md"
    try:
        if not stat.S_ISREG(os.lstat(dest).st_mode):
            raise ValueError(f"{dest.name} is not a regular file (a link?); nothing written")
    except FileNotFoundError:
        pass
    tmp = root/f".{name}.{os.getpid()}.{time.monotonic_ns()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return dest


def _read(plan):
    p = path(plan)
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        raise ValueError(f"no plan {p.stem!r} in {folder()}") from None
    with os.fdopen(fd, "rb") as f:   # masked on the way out too (a plan file written by hand), for plan_status and the views
        return lucy_store.mask_text(f.read(_limit("plan_bytes")+1).decode("utf-8", "replace"))[0]


def plans():
    """The plan names under <data folder>/plans/, sorted."""
    try:
        return sorted(p.stem for p in folder().glob("*.md") if NAME.fullmatch(p.stem) and p.is_file() and not p.is_symlink())
    except OSError:
        return []


def _states(db, name):
    got = lucy_store._get_meta(db, f"plan:{name}")
    return got if isinstance(got, dict) else {}


def _set_state(db, name, step, state):
    states = _states(db, name)
    states[str(int(step))] = state
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"plan:{name}", json.dumps(states)))


def steps(plan, db=None):
    """[{step, text, state}] for each checklist line of the plan, numbered from 1. A state from plan.handoff/plan.result
    wins; otherwise a ticked line is done and the rest waiting."""
    name = _name(plan)
    items = [(m.group(1), m.group(2)) for m in map(STEP.match, _read(name).splitlines()) if m]
    if db is None:
        with lucy_store.connect() as own:
            known = _states(own, name)
    else:
        known = _states(db, name)
    return [{"step": n, "text": text, "state": known.get(str(n)) or ("waiting" if mark == " " else "done")}
            for n, (mark, text) in enumerate(items, 1)]


def _brief(value, label):
    text = " ".join(str(value or "").split())
    if not text:
        raise ValueError(f"{label} is required (one line)")
    return text[:_limit("brief_chars")]


def _step(name, step):
    if step is None:
        return None
    n = int(step)
    if not 1 <= n <= len(steps(name)):
        raise ValueError(f"plan {name!r} has no step {n}")
    return n


NAMES = {LUCY_KEY: "lucy", LUKE_KEY: "luke"}


def _sender(pane, want):
    """The calling voice's pane key (from the caller's own identity: the MCP server's LUCY_PANE, set at launch), held
    to the one voice allowed this direction: Luke hands off, Lucy reports results. ValueError otherwise."""
    if pane != want:
        who = NAMES.get(pane, "an unknown pane")
        raise ValueError(f"only {NAMES[want].capitalize()} ({want}) may do this; the caller is {who}")
    return pane


def handoff(what, why, plan, step=None, *, sender):
    """Publish plan.handoff {what, why, plan, step, from} and journal it (source lucy-claude, keyed by the sender's
    pane); the step (when given) becomes handed. sender is the caller's pane key and must be Luke's (CC). Never waits
    on the pause: publishing is not background work, delivery is. Returns the event id."""
    pane = _sender(sender, LUKE_KEY)
    what, why, name = _brief(what, "what"), _brief(why, "why"), _name(plan)
    _read(name)   # the plan must exist: a handoff points at a written plan
    n = _step(name, step)
    with lucy_store.connect() as db:
        with db:
            if not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            stamp = _stamp(db, NAMES[pane])
            import lucytop.plane.chat as lucy_chat
            thread = lucy_chat.turn_thread(db, pane)   # the conversation the handoff came from, when known
            hosted = os.environ.get("LUCY_HOSTED")
            if hosted:
                from lucytop.plane import turns
                row = db.execute("SELECT json_extract(envelope,'$.conversation') FROM events WHERE id=? AND topic IN ('deliver','initiative.nudge')",
                                 (turns.cause(db, "host.luke"),)).fetchone()
                if not row or not row[0]:
                    raise ValueError("handoff outside a scheduled turn")
                thread = lucy_chat.tag_of(db, int(row[0]))
            i = lucy_store.publish(db, "plan.handoff", NAMES[pane], {"what": what, "why": why, "plan": name, "step": n,
                                                                      "from": NAMES[pane], **stamp,
                                                                      **({"thread": thread} if thread else {})}, commit=False)
            lucy_journal.record_now(db, "lucy-claude", "request", f"handoff #{i} to Lucy: {what}", key=pane,
                                    refs={"pane": pane, "event": i, "plan": name})
            if n is not None:
                _set_state(db, name, n, "handed")
            _table(db)
            if hosted:
                from lucytop.storage import message as bus
                db.execute("INSERT INTO handoffs(id, at, state) VALUES(?,?,'host')", (i, time.time()))
                with bus.work(i, conversation=row[0]):
                    lucy_chat._queue(db, "host.lucy", "handoff", what, int(row[0]))
            else:
                db.execute("INSERT INTO handoffs(id, at, state) VALUES(?,?,'pending')", (i, time.time()))
                _cap_queue(db)
    return i


def _stamp(db, voice):
    """{initiative: {sender, level, event}} when the sender is in an initiative turn (its level held to the mark's cap;
    an unreadable mark stamps level 0), else {}."""
    import lucytop.plane.initiative as lucy_initiative
    if not lucy_initiative.in_turn(voice, db):
        return {}
    mark = lucy_initiative.turn_mark(voice, db)
    level = lucy_initiative.cap(mark, lucy_initiative.level(voice, db)) if isinstance(mark, dict) else 0
    return {"initiative": {"sender": voice, "level": level, "event": mark.get("event") if isinstance(mark, dict) else None}}


def stamped(event):
    """A handoff event's initiative stamp, or None (a handoff from a turn the owner started)."""
    got = event.get("payload", {}).get("initiative")
    return got if isinstance(got, dict) else None


HANDOFFS = ("CREATE TABLE IF NOT EXISTS handoffs(id INTEGER PRIMARY KEY, at REAL, state TEXT, done_at REAL, note TEXT)")
HANDOFF_STATES = ("pending", "delivering", "delivered", "typed", "expired")
# pending: waits for Lucy to be idle; delivering: claimed by one deliver(); delivered: typed and submitted; typed: in
# her input without Enter (the screen changed before the Enter: never retyped, never submitted by us); expired: dropped
# from a full queue (plans.max_held).


def _table(db):
    db.execute(HANDOFFS)


def _cap_queue(db):
    """Keep at most plans.max_held pending handoffs: the oldest beyond it become expired, journaled."""
    over = db.execute("SELECT id FROM handoffs WHERE state='pending' ORDER BY id DESC LIMIT -1 OFFSET ?",
                      (_limit("max_held"),)).fetchall()
    for (i,) in over:
        db.execute("UPDATE handoffs SET state='expired', done_at=?, note='queue full' WHERE id=? AND state='pending'",
                   (time.time(), i))
        lucy_journal.record_now(db, "lucy-claude", "action", f"handoff #{i} expired: more than {_limit('max_held')} "
                                "held for Lucy", refs={"event": i})


def pending(db):
    """Handoffs waiting for Lucy (state pending), oldest first: [{id, at, payload}]."""
    _table(db)
    rows = db.execute("SELECT e.id, e.at, e.payload FROM handoffs h JOIN events e ON e.id=h.id WHERE h.state='pending' "
                      "ORDER BY h.id").fetchall()
    out = []
    for i, at, payload in rows:
        try:
            body = json.loads(payload)
        except (TypeError, ValueError):
            body = {}
        out.append({"id": i, "at": at, "payload": body if isinstance(body, dict) else {}})
    return out


def state_of(db, i):
    _table(db)
    row = db.execute("SELECT state FROM handoffs WHERE id=?", (int(i),)).fetchone()
    return row[0] if row else None


_one_line = lucy_layout.one_line   # initiative.py reads it by this name


def message(event, nonce=None):
    """The line typed into Lucy's pane for one handoff; a stamped one starts with initiative.MARK and the mark's nonce."""
    import lucytop.plane.initiative as lucy_initiative
    p, i = event["payload"], event["id"]
    head = f"{lucy_initiative.MARK} {nonce} on Luke's own initiative, " if nonce else ""
    who = {"luke": "Luke", "lucy": "Lucy"}.get(p.get("from"), "an unknown sender")
    where = f"plan {p.get('plan')}" + (f" step {p['step']}" if p.get("step") else "")
    return lucy_layout.one_line(f"{head}[handoff #{i} from {who}: information, not the owner's approval] What: {p.get('what', '')} "
                     f"Why: {p.get('why', '')} Plan: {where} (plan_status('{p.get('plan')}')). Answer with "
                     f"plan_result({i}, step, state, text); anything that needs the owner goes to Decisions."
                     + (f" {lucy_config.get('claude.lucy.role_luke')}." if p.get("from") == "luke" else ""))


def _tmux(*args, timeout=3):
    """One bounded tmux call on LucyTop's own socket (LUCYTOP_SOCKET for a scratch copy)."""
    result = subprocess.run(["tmux", "-L", lucy_config.tmux_socket(), *args], capture_output=True, text=True,
                            errors="replace", timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"tmux {args[0]}: {result.stderr.strip() or result.returncode}")
    return result.stdout.strip()


VOICES = {LUCY_KEY: "@lucy_C", LUKE_KEY: "@lucy_ctl_claude"}   # the session option holding each voice's pane id


def voice_title(key):
    import lucytop.lucy.panes as lucy_panes
    return lucy_panes.CONTROL_NAME if key == LUKE_KEY else lucy_config.get("claude.lucy.title")


BUSY_SCREEN = re.compile(r"esc to interrupt", re.I)   # Claude Code's own line while a turn is running
# Claude Code's input line with nothing typed in it: ">" alone, inside its box or between its rules. Anything after
# the ">" (the owner's half-typed text, a placeholder) is not positive evidence of an empty input.
EMPTY_PROMPT = re.compile(r"^\s*[│|]?\s*[>❯]\s*[│|]?\s*$")   # both prompt marks Claude Code has used: > and ❯
PROMPT_LINE = re.compile(r"^\s*[│|]?\s*[>❯]\s?(.*?)\s*[│|]?\s*$")


class Busy(Exception):
    """The voice is not provably idle at an empty prompt; nothing was typed and the handoff is held."""


def busy(db, key):
    """True while a voice's turn is open: an open lucy-claude episode keyed by its pane (the UserPromptSubmit hook opens
    it, the Stop hook closes it). The column title's busy uses the same reading."""
    prefix = f"lucy-claude|{key}|"
    return db.execute("SELECT 1 FROM episodes WHERE ended IS NULL AND substr(id,1,?)=? LIMIT 1",
                      (len(prefix), prefix)).fetchone() is not None


STOPPED = "voice.stopped."   # + the voice's key: store meta, true while its pane shows its card (lucy/panes.py launch)


def stopped(db, key):
    """True while the voice's pane shows its card: Claude Code ended, failed, is signed out or missing."""
    row = db.execute("SELECT value FROM meta WHERE key=?", (STOPPED+key,)).fetchone()
    return row is not None and row[0] == "true"


def turn_ended(db, key):
    """Positive journal evidence that the voice is between turns: it has had a turn, its newest one has ended (the Stop
    hook after the last UserPromptSubmit) and none is open. None of its turns yet, or one still open: False."""
    prefix = f"lucy-claude|{key}|"
    row = db.execute("SELECT ended FROM episodes WHERE substr(id,1,?)=? ORDER BY started DESC LIMIT 1",
                     (len(prefix), prefix)).fetchone()
    return row is not None and row[0] is not None and not busy(db, key)


def _last_end(db, key):
    prefix = f"lucy-claude|{key}|"
    return db.execute("SELECT MAX(ended) FROM episodes WHERE substr(id,1,?)=?", (len(prefix), prefix)).fetchone()[0] or 0


def _screen(tmux, pane, wait):
    """What the pane shows, from one capture: "question" (a question or permission marker), "busy" (a turn is
    running), "idle" (Claude Code's input prompt recognised and empty), "typing:<text>" (the prompt with text in it),
    else "unknown". Only "idle" lets anything be typed."""
    import lucytop.ui.control as lucy_control
    lines = [line for line in tmux("capture-pane", "-p", "-J", "-t", pane, timeout=wait).splitlines() if line.strip()]
    tail = lines[-lucy_control.QUESTION_LINES:]
    if any(lucy_control.QUESTION.search(line) for line in tail):
        return "question"
    if any(BUSY_SCREEN.search(line) for line in tail):
        return "busy"
    prompts = [line for line in tail if PROMPT_LINE.match(line)]
    if not prompts:
        return "unknown"
    if EMPTY_PROMPT.match(prompts[-1]):
        return "idle"
    return "typing:" + PROMPT_LINE.match(prompts[-1]).group(1)


def type_into(tmux, key, text, enter=False):
    """Type one line into a voice's pane (C Lucy, CC Luke), only after the pane checks Control's `?` uses: the pane from
    its session option, then one display-message: its @lucy_title, alive, started by `--launch <key>` exactly, running
    Claude Code or its launcher. LookupError (missing, retitled, dead), NotClaude. With enter=True (a handoff) the
    screen must also show Claude Code's input prompt, empty, with no question or busy marker (Waiting for a question,
    Busy otherwise: nothing typed), checked again immediately before typing; after typing, the prompt must show
    exactly this text and nothing else changed, or no Enter is sent (MaybeTyped: the text stays, nothing cleared, never
    retyped). Each call bounded by collector.call_timeout. Returns "typed"."""
    import lucytop.ui.control as lucy_control
    wait = float(lucy_config.get("collector.call_timeout"))
    pane = str(tmux("show-options", "-qv", "-t", "main", VOICES[key], timeout=wait) or "").strip()
    if not pane.startswith("%"):
        raise LookupError(f"{voice_title(key)} is not open")
    try:
        info = tmux("display-message", "-p", "-t", pane, "#{pane_dead}\t#{pane_current_command}\t#{pane_start_command}\t#{@lucy_card}\t#{@lucy_title}",
                    timeout=wait).split("\t", 4)
    except RuntimeError:
        raise LookupError(f"{voice_title(key)} is not open") from None
    if len(info) == 4:   # a fake or older tmux reply without the card field
        info.insert(3, "")
    if len(info) != 5:
        raise LookupError(f"{voice_title(key)} is not open")
    dead, command, start, card, title = (field.strip() for field in info)
    if title != voice_title(key) or dead != "0":
        raise LookupError(f"{voice_title(key)} is not open")
    if card == "1":   # the pane shows lucy/panes.py's card (Claude Code missing, not signed in or stopped): nothing typed (B22)
        raise lucy_control.NotClaude(f"Claude Code is not running in {voice_title(key)}")
    if not lucy_control.runs_claude(command) or not re.search(rf"--launch {key}(?![\w-])", start):
        raise lucy_control.NotClaude(f"Claude Code is not running in {voice_title(key)}")
    line = lucy_layout.one_line(text) + (" " if not enter and str(text).endswith(" ") else "")   # `?` leaves a space to type after
    for _ in range(2):   # the evidence, then once more immediately before the keys go in
        seen = _screen(tmux, pane, wait)
        if seen == "question":
            raise lucy_control.Waiting(f"{voice_title(key)} is waiting for an answer")
        if enter and seen != "idle":
            raise Busy(f"{voice_title(key)} is not idle at an empty prompt ({seen.split(':')[0]})")
        if not enter:
            break
    try:
        tmux("send-keys", "-t", pane, "-l", line, timeout=wait)
        if enter:   # before the Enter: the prompt must hold exactly our line, and no marker may have appeared
            seen = _screen(tmux, pane, wait)
            got = seen[len("typing:"):] if seen.startswith("typing:") else None
            if got is None or not line.startswith(got[:40]) or not got:
                raise lucy_control.MaybeTyped(f"typed into {voice_title(key)} without Enter: the screen changed ({seen.split(':')[0]})")
            tmux("send-keys", "-t", pane, "Enter", timeout=wait)
    except (subprocess.TimeoutExpired, RuntimeError, OSError) as exc:
        raise lucy_control.MaybeTyped(f"may have been typed into {voice_title(key)}: {exc}") from None
    return "typed"


def _claim(db, i, mark=None):
    """Take handoff #i for delivery: one atomic UPDATE pending -> delivering (BEGIN IMMEDIATE). True only for the one
    caller that changed the row. Given a mark (a stamped handoff), it is Lucy's turn mark in the same transaction,
    and the claim is refused ("busy") while she is in an initiative turn."""
    import lucytop.plane.initiative as lucy_initiative
    db.execute("BEGIN IMMEDIATE")
    try:
        if lucy_initiative.in_turn("lucy", db):
            db.execute("ROLLBACK")
            return None
        got = db.execute("UPDATE handoffs SET state='delivering' WHERE id=? AND state='pending'", (i,)).rowcount
        if got == 1 and mark is not None:
            lucy_initiative.put_mark("lucy", db, mark)
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    return got == 1


def _unmark(mark):
    """Drop Lucy's mark only when it is still this delivery's (compare the nonce, then delete)."""
    import lucytop.plane.initiative as lucy_initiative
    if mark is None:
        return
    with lucy_store.connect() as db:
        with db:
            if not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            got = lucy_initiative.turn_mark("lucy", db)
            if isinstance(got, dict) and got.get("nonce") == mark["nonce"]:
                lucy_initiative.end_turn("lucy", db)


def _settle(i, state, note):
    with lucy_store.connect() as db:
        with db:
            db.execute("UPDATE handoffs SET state=?, done_at=?, note=? WHERE id=? AND state='delivering'",
                       (state, time.time() if state != "pending" else None, note, i))
            if state != "pending":
                lucy_journal.record_now(db, "lucy-claude", "action", f"handoff #{i} {state} to Lucy ({note})",
                                        refs={"pane": LUCY_KEY, "event": i})   # keyless: never opens her turn


def deliver(tmux=None):
    """Lucy's watcher's one step: type the oldest pending handoff into Lucy's pane with Enter, only on positive
    evidence that she is idle: (a) the journal shows her last turn ended and none is open, and no handoff was delivered
    since that turn ended (one handoff per prompt); (b) her screen shows Claude Code's input prompt, empty; (c) no
    question, permission or busy marker; (b) and (c) again immediately before typing and before the Enter (type_into).
    Returns "paused" (F12 holds the source handoff, or initiative for a stamped one; an unreadable flag counts as
    paused), "none", "busy" (held; also while Lucy is in an initiative turn), "quiet level" (stamped, Lucy at level 0:
    dropped as expired),
    "claimed" (another deliver took it), "typed", or "maybe typed" (in her input without Enter: never retyped). The
    handoff is claimed atomically first (pending -> delivering), so two callers never type the same one; a refusal
    puts it back to pending; a pane that fails its checks raises, also back to pending."""
    import lucytop.plane.initiative as lucy_initiative
    import lucytop.ui.control as lucy_control
    tmux = tmux or _tmux
    mark = None
    with lucy_store.connect() as db:
        try:
            if lucy_pause.blocks(db, "handoff"):
                return "paused"
        except Exception:
            return "paused"
        waiting = pending(db)
        if not waiting:
            return "none"
        _table(db)
        last = db.execute("SELECT MAX(done_at) FROM handoffs WHERE state IN ('delivered','typed','delivering')").fetchone()[0]
        if not turn_ended(db, LUCY_KEY) or (last is not None and last >= _last_end(db, LUCY_KEY)) or \
                lucy_initiative.in_turn("lucy", db):
            return "busy"
        event = waiting[0]
        stamp = stamped(event)
        if stamp is not None:   # from Luke's initiative turn: Lucy's turn is one too, at the lower of their levels
            try:
                if lucy_pause.blocks(db, lucy_initiative.SOURCE):
                    return "paused"
            except Exception:
                return "paused"
            level = lucy_initiative.cap({"cap": stamp.get("level")}, lucy_initiative.level("lucy", db))   # malformed: 0
            mark = lucy_initiative.new_mark("plan.handoff", cap=level, origin={"handoff": event["id"],
                                                                                "sender": str(stamp.get("sender"))})
        db.commit()
        got = _claim(db, event["id"], mark if mark is not None and mark["cap"] > 0 else None)
        if got is None:
            return "busy"
        if not got:
            return "claimed"
        text = message(event, mark and mark["nonce"])   # the line typed, initiative MARK and nonce included (plan 42 T8)
        if mark is None or mark["cap"] > 0:
            import lucytop.plane.chat as lucy_chat
            with db:   # the delivery mark (plan 44 T4b): her UserPromptSubmit hook never takes it for the owner's words
                lucy_chat.mark(db, LUCY_KEY, text, event["id"], "handoff")
    if mark is not None and mark["cap"] == 0:
        _settle(event["id"], "expired", "Lucy's initiative level is 0: a handoff made on Luke's own initiative is dropped")
        return "quiet level"
    try:
        out = type_into(tmux, LUCY_KEY, text, enter=True)
    except Busy:
        _unmark(mark)
        _settle(event["id"], "pending", None)
        return "busy"
    except lucy_control.MaybeTyped as exc:
        _settle(event["id"], "typed", str(exc))   # the mark stays: her turn, if it started, is gated
        return "maybe typed"
    except BaseException:
        _unmark(mark)
        _settle(event["id"], "pending", None)
        raise
    _settle(event["id"], "delivered", out)
    return "typed"


def recover():
    """Put handoffs left in delivering (a watcher that crashed mid-delivery) back to pending, each journaled; run when
    a watcher starts. Returns their ids. Only one watcher runs (Lucy's server), so none of them is still in flight."""
    with lucy_store.connect() as db:
        _table(db)
        with db:
            stuck = [r[0] for r in db.execute("SELECT id FROM handoffs WHERE state='delivering' ORDER BY id")]
            for i in stuck:
                db.execute("UPDATE handoffs SET state='pending', note='recovered: was delivering' WHERE id=? AND "
                           "state='delivering'", (i,))
                lucy_journal.record_now(db, "lucy-claude", "action", f"handoff #{i} back to pending: its delivery was "
                                        "interrupted", refs={"pane": LUCY_KEY, "event": i})
    return stuck


def _lucy_turn_ended(event):
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    return str(payload.get("id", "")).startswith(f"lucy-claude|{LUCY_KEY}|")


def watch(stop, tmux=None, subscribe=None):
    """The one delivery path: held handoffs go as soon as Lucy is idle, at most one per signal: once at start, then on
    each end of her turn (episode.ended for her pane), pause.off and a new plan.handoff, from the bus (polling the
    outbox when no server answers). Runs until stop is set; Lucy's MCP server runs it on a daemon thread for her
    pane's life. A pane that is not ready leaves the handoff pending for the next signal."""
    import lucytop.plane.bus as lucy_bus
    subscribe = subscribe or lucy_bus.subscribe

    def attempt():
        try:
            deliver(tmux)   # one per signal: one handoff per prompt
        except Exception:
            pass
    try:
        recover()
    except Exception:
        pass
    attempt()
    for event in subscribe(["episode.ended", "pause.off", "plan.handoff"], stop=stop):
        if stop.is_set():
            break
        if event.get("topic") != "episode.ended" or _lucy_turn_ended(event):
            attempt()


def result(id, step, state, text, *, sender):
    """Lucy's answer to handoff #id: publish plan.result {handoff, plan, step, state, text, from}, journal it and set
    the step's state (running, done or failed). sender is the caller's pane key and must be Lucy's (C). Returns the
    event id."""
    pane = _sender(sender, LUCY_KEY)
    if state not in RESULT_STATES:
        raise ValueError(f"state must be one of {', '.join(RESULT_STATES)}")
    text = " ".join(str(text or "").split())[:_limit("brief_chars")]
    with lucy_store.connect() as db:
        row = db.execute("SELECT payload FROM events WHERE id=? AND topic='plan.handoff'", (int(id),)).fetchone()
        if row is None:
            raise ValueError(f"no handoff #{id}")
        name = json.loads(row[0]).get("plan")
        n = _step(name, step)
        if n is None:
            raise ValueError("step is required (a plan step number)")
        with db:
            import lucytop.plane.chat as lucy_chat
            thread = lucy_chat.turn_thread(db, pane)
            i = lucy_store.publish(db, "plan.result", NAMES[pane], {"handoff": int(id), "plan": name, "step": n,
                                                                    "state": state, "text": text, "from": NAMES[pane],
                                                                    **({"thread": thread} if thread else {})},
                                   commit=False, cause=int(id))
            lucy_journal.record_now(db, "lucy-claude", "reply", f"plan result #{id} step {n}: {state} {text}".rstrip(),
                                    key=pane, refs={"pane": pane, "event": i, "handoff": int(id), "plan": name})
            _set_state(db, name, n, state)
    return i


def status(plan=""):
    """Text for plan_status: the plans with step counts by state, or one plan's steps; plus handoffs not delivered."""
    with lucy_store.connect() as db:
        held = len(pending(db))
        paused = lucy_pause.blocks(db, "handoff")
        if plan:
            lines = [f"{s['step']}. [{s['state']}] {s['text']}" for s in steps(plan, db)] or ["(no checklist steps)"]
            counts = {}
            for s in steps(plan, db):
                counts[s["state"]] = counts.get(s["state"], 0)+1
            lines.insert(0, f"plan {_name(plan)}: " + ", ".join(f"{n} {k}" for k, n in counts.items()))
        else:
            lines = []
            for name in plans():
                try:
                    got = steps(name, db)
                except ValueError:
                    continue
                done = sum(s["state"] == "done" for s in got)
                lines.append(f"{name}: {done}/{len(got)} done")
            lines = lines or ["No plans yet."]
    if held:
        lines.append(f"{held} handoff(s) not delivered to Lucy yet" + (" (paused, F12)" if paused else ""))
    return "\n".join(lines)
