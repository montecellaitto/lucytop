"""What a message on the machine bus is (Beta 3 M2; 52 §3, 60 §3.3; docs/message-protocol.md): its kind, who may send it,
who it is for, and what led to it.

Code publishes by topic, as before (plane/store.publish); config/data/message_kinds.yaml says which kind a topic is. The
envelope's fields are those publish() is given, or follow from the topic and source, so a row written by code from before
M2 reads the same way. Why a message was sent is mostly not passed along: work() says once, where work begins (a voice's
turn, a tool call, a task's run), what it answers, and everything published inside it inherits that."""
import contextlib
import contextvars
import fnmatch
import functools
import json
import sqlite3
import threading
from functools import lru_cache
from typing import NamedTuple

import lucytop.core.config as lucy_config

REGISTRY = "config/data/message_kinds.yaml"
OWNER = "owner"
OWNER_ONLY = ("say", "decide", "forget", "pause", "initiative", "laws", "grant", "act", "steer", "idea.pin", "pad.input")   # only an owner door sends these, whatever REGISTRY says
DOORS = ("control", "cli", "lazy", "owner-chat", "lucy-prompt", "mind", "pane", "install")   # the function part of an owner's `from`; a bare "owner" is a door not named
FIELDS = ("src", "dst", "cause", "conversation", "loop", "intent", "item", "rev", "prev", "confidence", "local_only", "refs")
UNRECORDED = "cause not recorded"   # the observe a message hangs from when nothing said what led to it
VOICES = ("lucy", "luke", "mike")
SOURCES = {"lucy-claude": "session:lucy", "lucytop": "session:host", "ideas": "librarian:ideas", "task": "tasks",
           "reader": "lucytop", "dashboard": "lucytop:dashboard", "summary": "collector:summary"}   # today's source -> component[:function]
EVERYONE = "all"
QUIET = ("tool.", "recall.", "deliver", "response", "utterance", "say", "observe")   # how the work gets done: never news to the mind


class Refused(ValueError):
    """A message the machine bus doesn't take; the text says why."""


class Kind(NamedTuple):
    name: str
    family: str
    lane: str
    sender: tuple
    to: str | None = None
    ask: bool = False
    root: bool = False
    topics: tuple = ()
    function: dict = {}
    since: str | None = None


# The registry -----------------------------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _load():
    kinds = {name: Kind(name, d["family"], d["lane"], tuple(d["from"]), d.get("to"), bool(d.get("ask")), bool(d.get("root")),
                        tuple(dict.fromkeys((name, *d.get("topics", ())))), d.get("as") or {}, d.get("since"))
             for name, d in lucy_config.base(REGISTRY).items()}   # the shipped file: a contract is not a setting
    exact, wild = {}, []
    for k in kinds.values():
        for t in k.topics:
            if set(t) & set("*?["):
                wild.append((t, k))
            else:
                exact[t] = k
    return kinds, exact, sorted(wild, key=lambda p: -len(p[0]))


def kinds():
    return _load()[0]


@lru_cache(maxsize=1024)
def kind_of(topic):
    """The Kind of a topic (or of a kind's own name); None for one REGISTRY doesn't know."""
    _, exact, wild = _load()
    return exact.get(topic) or next((k for p, k in wild if fnmatch.fnmatchcase(topic, p)), None)


def topics_of(patterns):
    """patterns, with the topics of every kind one of them names: a listener may ask for say or for stream.owner."""
    out = [str(p) for p in patterns or ("*",)]
    for k in kinds().values():
        if any(fnmatch.fnmatchcase(k.name, p) for p in tuple(out)):
            out += [t for t in k.topics if t not in out]
    return out


# The envelope -----------------------------------------------------------------------------------------------------------

@lru_cache(maxsize=1024)
def sender(topic, source):
    """component:function for a topic and the source it is published with today."""
    source, kind = str(source or "unknown"), kind_of(topic)
    if ":" in source:
        return source
    name = source.lower()
    owners = kind is not None and OWNER in kind.sender
    if name == OWNER:
        return OWNER
    if name in DOORS and (owners or name == "control"):
        return f"{OWNER}:{name}"
    if name in VOICES:
        return f"session:{name}"
    name = SOURCES.get(name, name)
    if ":" in name:
        return name
    say = (kind.function if kind else {})
    function = next((f for p, f in say.items() if fnmatch.fnmatchcase(topic, p)), None) or topic.split(".")[0]
    return name if function == name else f"{name}:{function}"


NAMED = {"lucy-control": "session:lucy", "lucy-claude": "session:lucy", "mind": "librarian:mind", "dream": "librarian:dream", "dreaming": "librarian:dream", "selfmod-trial": "librarian:selfmod",
         "chain": "tasks:chain", "user": f"{OWNER}:cli", "dashboard": f"{OWNER}:control", OWNER: f"{OWNER}:control"}


def speaker(source, function="host"):
    """component:function for a name the code keeps for who did something (an action's or a draft's source, a by): a
    voice, an owner door, task:<name>, librarian."""
    head, _, rest = str(source or "unknown").lower().partition(":")
    if head in VOICES:
        return f"session:{head}"
    if head in NAMED:
        return NAMED[head]
    if head in DOORS:
        return f"{OWNER}:{head}"
    return f"{SOURCES.get(head, head)}:{rest or function}"


def door(name):
    """owner:<door>, for the code of an owner door only."""
    if name not in DOORS:
        raise Refused(f"not an owner door: {name!r}")
    return f"{OWNER}:{name}"


def owns(src):
    """True when src is an owner door."""
    component, _, function = str(src or "").partition(":")
    return component == OWNER and (not function or function in DOORS)


def may_start(kind, src):
    """True when nothing has to have led to it: the owner, at any door, or a kind that is the world speaking."""
    return owns(src) or (kind is not None and kind.root)


def check(topic, src):
    """Refused when src may not send this kind: the owner's kinds come from the owner's doors, whatever the caller is."""
    kind = kind_of(topic)
    if kind is None:
        return
    if (kind.name in OWNER_ONLY or kind.sender == (OWNER,)) and not owns(src):
        raise Refused(f"only an owner door sends {kind.name}, not {src}")
    if str(src).partition(":")[0] == OWNER and not owns(src):
        raise Refused(f"not an owner door: {src}")


def of(topic, source, given=None):
    """(kind name, its fields) of an outbox row: what the sender said, completed from the topic and the source."""
    got = {k: v for k, v in (given or {}).items() if k in FIELDS and v is not None}
    kind = kind_of(topic)
    got.setdefault("src", sender(topic, source))
    if kind is not None and kind.to:
        got.setdefault("dst", kind.to)
    return kind.name if kind else topic, got


def decode(text):
    """An outbox row's envelope column; {} for a row from before M2."""
    try:
        got = json.loads(text) if text else {}
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


# What the code running now answers --------------------------------------------------------------------------------------

class Work:
    """cause: an outbox id, or "#<id>" for one of the log. why: what to say the world did, when nothing asked for it and
    something kept needs a cause; the observe is made then, once."""
    __slots__ = ("cause", "conversation", "why", "made", "lock")

    def __init__(self, cause=None, conversation=None, why=None):
        self.cause, self.conversation, self.why, self.made, self.lock = cause, conversation, why, None, threading.Lock()


_work = contextvars.ContextVar("lucytop-work", default=None)


def current():
    return _work.get()


@contextlib.contextmanager
def work(cause=None, conversation=None, why=None, like=None):
    """Everything published inside answers cause. like: a Work kept earlier (current()), for another thread."""
    token = _work.set(like if like is not None else Work(cause, None if conversation is None else str(conversation), why))
    try:
        yield _work.get()
    finally:
        _work.reset(token)


def because(why):
    """A function whose own clock starts it: what it publishes answers why, unless it was called in the course of other work."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*a, **kw):
            if current() is not None:
                return fn(*a, **kw)
            with work(why=why):
                return fn(*a, **kw)
        return inner
    return wrap


def carried(fn):
    """fn, to run on another thread with what this one is answering."""
    context = contextvars.copy_context()
    return lambda *a, **kw: context.run(fn, *a, **kw)


def cause_now(db):
    """What the running work answers, as a kept message; made now when the work only has a why. None: nothing is known."""
    return lead(db, None, "")[0]


def lead(db, kind, src, cause=None):
    """(cause, conversation) for a message about to be published: the given cause, else the work's. A cause that isn't
    kept is followed back to what led to it. (None, …) when nothing is known: the relay says so on the log."""
    now = _work.get()
    conversation = now.conversation if now is not None else None
    if cause is None and now is not None:
        cause = now.cause
        if cause is None and now.why and (kind is None or kind.lane == "durable") and not may_start(kind, src):
            cause = _observed(db, now)
    if kind is not None and kind.lane == "live":   # not kept itself: what it names is followed back once something kept needs it
        return cause, conversation
    return _kept(db, cause), conversation


def _observed(db, now):
    import lucytop.plane.store as lucy_store
    with now.lock:
        if now.made and db.execute("SELECT 1 FROM events WHERE id=? AND at=? AND topic='observe'", now.made).fetchone():
            return now.made[0]   # else its transaction was rolled back
        id = lucy_store.publish(db, "observe", "lucytop:clock", {"why": now.why}, commit=False, cause=None)
        now.made = (id, db.execute("SELECT at FROM events WHERE id=?", (id,)).fetchone()[0])
        return id


def _kept(db, cause, steps=8):
    """cause, or the nearest kept message behind it. A routine machine event with nothing behind it is said once, as an
    observe, and remembered on its row."""
    import lucytop.plane.store as lucy_store
    while isinstance(cause, int) and steps:
        row = db.execute("SELECT topic, source, envelope FROM events WHERE id=?", (cause,)).fetchone()
        if row is None:
            return cause   # pruned: it is on the log, if it was kept
        kind = kind_of(row[0])
        if kind is None or kind.lane == "durable":
            return cause
        given = decode(row[2])
        if given.get("cause") is None:
            if not kind.root:
                return None
            with work():   # it starts something: never itself the answer to the work that led here
                made = lucy_store.publish(db, "observe", "lucytop:clock", {"why": row[0], "event": cause}, commit=False)
            db.execute("UPDATE events SET envelope=? WHERE id=?", (json.dumps({**given, "cause": made}), cause))
            return made
        cause, steps = given["cause"], steps-1
    return cause


def line(db, entry):
    """The message that carried a line of a stream, by the line's journal id; None for one long gone."""
    row = db.execute("SELECT id FROM events WHERE id>(SELECT MAX(id) FROM events)-? AND (topic GLOB 'stream.*' OR topic GLOB 'focus.*') AND "
                     "json_valid(payload) AND json_extract(payload, '$.journal')=? ORDER BY id DESC LIMIT 1", (LINES, entry)).fetchone()
    return row and row[0]


LINES = 20000   # how far back line() looks, in outbox rows


def about(db, item, topics=("*",)):
    """The newest message about an item ("action:12"), as a cause: an outbox id, else one of the log, else None."""
    marks = " OR ".join("topic GLOB ?" for _ in topics)
    row = db.execute(f"SELECT id FROM events WHERE json_extract(envelope, '$.item')=? AND envelope IS NOT NULL AND ({marks}) "
                     "ORDER BY id DESC LIMIT 1", (item, *topics)).fetchone()
    if row:
        return row[0]
    import lucytop.storage.relay as lucy_relay
    try:
        got = [m for m in lucy_relay.log_of(db).query(item=item, limit=20) if any(fnmatch.fnmatchcase(m["topic"], t) for t in topics)]
    except (OSError, sqlite3.Error):
        return None
    return f"#{got[0]['id']}" if got else None
