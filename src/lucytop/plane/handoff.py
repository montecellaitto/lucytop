"""Luke's plans and the handoff between the two voices (plan 36 T6; design 28 §4.6, design 23).

A plan is a Markdown file Luke writes under <data folder>/plans/<name>.md (a document, not a change: it needs no
decision); its checklist lines (`- [ ]`, `- [x]`) are its steps. Luke hands work to Lucy with handoff(): a short brief
(what, why, the plan, optionally a step) published on the bus as plan.handoff and journaled. deliver() types the
oldest undelivered handoff into Lucy's pane, as one line plus Enter, only after the same pane checks Control's `?` uses
(title, alive, launched as `--launch C`, Claude running, no question on screen); while F12 pauses the source handoff it
holds them all. Lucy answers with result(), published as plan.result, which sets the step's state.

A handoff is information for Lucy, never the owner's approval: nothing here decides anything waiting on the owner,
and the line typed into Lucy's pane says so. Everything Lucy then does still goes through drafts, Decisions and the
light/heavy grades. Step states live in store meta `plan:<name>`; the delivery cursor in `handoff.delivered`."""
import json
import os
import re
import stat
import subprocess
import time

import lucytop.core.config as lucy_config
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store

NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
STEP = re.compile(r"^\s*[-*]\s+\[( |x|X)\]\s+(.*\S)")
STATES = ("waiting", "handed", "running", "done", "failed")
RESULT_STATES = ("running", "done", "failed")   # what Lucy reports
LUCY_KEY, LUKE_KEY = "C", "CC"
CURSOR = "handoff.delivered"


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
    lucy_config.data_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.mkdir(root, 0o700)
    except FileExistsError:
        pass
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
            i = lucy_store.publish(db, "plan.handoff", NAMES[pane], {"what": what, "why": why, "plan": name, "step": n,
                                                                      "from": NAMES[pane]}, commit=False)
            lucy_journal.record_now(db, "lucy-claude", "request", f"handoff #{i} to Lucy: {what}", key=pane,
                                    refs={"pane": pane, "event": i, "plan": name})
            if n is not None:
                _set_state(db, name, n, "handed")
    return i


def _cursor(db):
    got = lucy_store._get_meta(db, CURSOR)
    return got if isinstance(got, int) else 0


def pending(db):
    """plan.handoff events not yet delivered to Lucy, oldest first: [{id, at, payload}]."""
    rows = db.execute("SELECT id, at, payload FROM events WHERE topic='plan.handoff' AND id>? ORDER BY id",
                      (_cursor(db),)).fetchall()
    out = []
    for i, at, payload in rows:
        try:
            body = json.loads(payload)
        except (TypeError, ValueError):
            body = {}
        out.append({"id": i, "at": at, "payload": body if isinstance(body, dict) else {}})
    return out


def _one_line(text):
    return " ".join("".join(ch if ch.isprintable() else " " for ch in str(text)).split())


def message(event):
    """The line typed into Lucy's pane for one handoff."""
    p, i = event["payload"], event["id"]
    who = {"luke": "Luke", "lucy": "Lucy"}.get(p.get("from"), "an unknown sender")
    where = f"plan {p.get('plan')}" + (f" step {p['step']}" if p.get("step") else "")
    return _one_line(f"[handoff #{i} from {who}: information, not the owner's approval] What: {p.get('what', '')} "
                     f"Why: {p.get('why', '')} Plan: {where} (plan_status('{p.get('plan')}')). Answer with "
                     f"plan_result({i}, step, state, text); anything that needs the owner goes to Decisions.")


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


class Busy(Exception):
    """The voice is mid-turn (its turn is open in the journal, or its screen says it is working); nothing was typed."""


def busy(db, key):
    """True while a voice's turn is open: an open lucy-claude episode keyed by its pane (the UserPromptSubmit hook opens
    it, the Stop hook closes it). The column title's busy uses the same reading."""
    prefix = f"lucy-claude|{key}|"
    return db.execute("SELECT 1 FROM episodes WHERE ended IS NULL AND substr(id,1,?)=? LIMIT 1",
                      (len(prefix), prefix)).fetchone() is not None


def _screen(tmux, pane, wait):
    import lucytop.ui.control as lucy_control
    lines = [line for line in tmux("capture-pane", "-p", "-J", "-t", pane, timeout=wait).splitlines() if line.strip()]
    tail = lines[-lucy_control.QUESTION_LINES:]
    if any(lucy_control.QUESTION.search(line) for line in tail):
        return "question"
    return "busy" if any(BUSY_SCREEN.search(line) for line in tail) else "idle"


def type_into(tmux, key, text, enter=False):
    """Type one line into a voice's pane (C Lucy, CC Luke), only after the pane checks Control's `?` uses: the pane from
    its session option, then one display-message: its @lucy_title, alive, started by `--launch <key>` exactly, running
    Claude Code or its launcher, and no question in its last lines. LookupError (missing, retitled, dead), NotClaude,
    Waiting; MaybeTyped when typing timed out (never retyped). enter=True submits it. Each call bounded by
    collector.call_timeout. Returns "typed"."""
    import lucytop.ui.control as lucy_control
    wait = float(lucy_config.get("collector.call_timeout"))
    pane = str(tmux("show-options", "-qv", "-t", "main", VOICES[key], timeout=wait) or "").strip()
    if not pane.startswith("%"):
        raise LookupError(f"{voice_title(key)} is not open")
    try:
        info = tmux("display-message", "-p", "-t", pane, "#{pane_dead}\t#{pane_current_command}\t#{pane_start_command}\t#{@lucy_title}",
                    timeout=wait).split("\t", 3)
    except RuntimeError:
        raise LookupError(f"{voice_title(key)} is not open") from None
    if len(info) != 4:
        raise LookupError(f"{voice_title(key)} is not open")
    dead, command, start, title = (field.strip() for field in info)
    if title != voice_title(key) or dead != "0":
        raise LookupError(f"{voice_title(key)} is not open")
    if not lucy_control.runs_claude(command) or not re.search(rf"--launch {key}(?![\w-])", start):
        raise lucy_control.NotClaude(f"Claude Code is not running in {voice_title(key)}")
    seen = _screen(tmux, pane, wait)
    if seen == "question":
        raise lucy_control.Waiting(f"{voice_title(key)} is waiting for an answer")
    if seen == "busy" and enter:
        raise Busy(f"{voice_title(key)} is working")
    try:
        tmux("send-keys", "-t", pane, "-l", _one_line(text), timeout=wait)
        if enter:   # never an Enter onto a prompt that appeared meanwhile: look again first
            if _screen(tmux, pane, wait) != "idle":
                raise lucy_control.MaybeTyped(f"typed into {voice_title(key)} without Enter: it is no longer idle")
            tmux("send-keys", "-t", pane, "Enter", timeout=wait)
    except (subprocess.TimeoutExpired, RuntimeError, OSError) as exc:
        raise lucy_control.MaybeTyped(f"may have been typed into {voice_title(key)}: {exc}") from None
    return "typed"


def deliver(tmux=None):
    """Type the oldest undelivered handoff into Lucy's pane (type_into, with Enter: a handoff starts Lucy working, and
    everything she does still goes through Decisions), only while she is provably idle at her prompt. "paused" while
    F12 holds the source handoff (nothing typed; an unreadable pause flag counts as paused), "busy" while her turn is
    open (journal) or her screen shows she is working (held; watch() delivers it when her turn ends), "none" when
    nothing waits, "typed" when one went in. A pane that fails its checks raises and the handoff stays pending; a
    typing timeout or a screen that stopped being idle before the Enter (MaybeTyped) counts as delivered, never
    retyped."""
    import lucytop.ui.control as lucy_control
    tmux = tmux or _tmux
    with lucy_store.connect() as db:
        try:
            if lucy_pause.blocks(db, "handoff"):
                return "paused"
        except Exception:
            return "paused"
        waiting = pending(db)
        if waiting and busy(db, LUCY_KEY):
            return "busy"
    if not waiting:
        return "none"
    event = waiting[0]
    try:
        out = type_into(tmux, LUCY_KEY, message(event), enter=True)
    except Busy:
        return "busy"
    except lucy_control.MaybeTyped:
        out = "maybe typed"
    with lucy_store.connect() as db:
        with db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (CURSOR, json.dumps(max(_cursor(db), event["id"]))))
            lucy_journal.record_now(db, "lucy-claude", "action", f"handoff #{event['id']} delivered to Lucy ({out})",
                                    refs={"pane": LUCY_KEY, "event": event["id"]})   # keyless: never opens her turn
    return "typed" if out == "typed" else out


def _lucy_turn_ended(event):
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    return str(payload.get("id", "")).startswith(f"lucy-claude|{LUCY_KEY}|")


def watch(stop, tmux=None, subscribe=None):
    """Deliver held handoffs as soon as they can go: once at start, then on each end of Lucy's turn (episode.ended for
    her pane: the idle signal), pause.off and a new plan.handoff, from the bus (polling the outbox when no server
    answers). Runs until stop is set; Lucy's MCP server runs it on a daemon thread for her pane's life. A pane that is
    not ready leaves the handoff pending for the next signal."""
    import lucytop.plane.bus as lucy_bus
    subscribe = subscribe or lucy_bus.subscribe

    def attempt():
        try:
            deliver(tmux)   # one per signal: she is busy after one, and the next goes when her turn ends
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
            i = lucy_store.publish(db, "plan.result", NAMES[pane], {"handoff": int(id), "plan": name, "step": n,
                                                                    "state": state, "text": text, "from": NAMES[pane]},
                                   commit=False)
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
