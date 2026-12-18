"""What a voice's turn answers, and the tools used on the way (Beta 3 M2; docs/message-protocol.md "A voice's turn").

The pane's UserPromptSubmit hook knows what started the turn: the owner's own line, or one LucyTop typed (a delivery mark,
plane/chat.py). It keeps that in state meta turn.<key>; that voice's MCP server and Stop hook, other processes, read it
there, so a tool call and the reply name what they answer. Nothing is guessed: a start the hook could not write leaves the
turn's cause unknown, and the log says so."""
import contextlib
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store
import lucytop.storage.db as lucy_db
import lucytop.storage.message as lucy_message

META = "turn."
HOST = "session:host"
VOICE = {"C": "lucy", "CC": "luke"}
WAIT = .5   # seconds a tool waits for its tool.call to be written; a busy store never stops it
_writer = ThreadPoolExecutor(1, thread_name_prefix="lucytop-tool-calls")


# The turn -------------------------------------------------------------------------------------------------------------

def put(db, key, event=None, mark=None, ask=False):
    """Inside the caller's transaction: pane key's turn answers event (an outbox id), or what delivery mark mark turns out
    to carry (a nudge is published just after it is typed; until then, what it is about). ask: it wants a response."""
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (META+key, json.dumps({"event": event, "mark": mark, "ask": ask, "at": time.time()})))


def end(db, key):
    db.execute("DELETE FROM meta WHERE key=?", (META+key,))


def _turn(db, key):
    """(what pane key's turn answers, whether that wants a response). No turn at all: the voice went on by itself (a
    background job of its own ended, a Stop came twice), which is said once."""
    got = lucy_store._get_meta(db, META+key) if key in VOICE or key in ("host.lucy", "host.luke") else None
    if not isinstance(got, dict):
        return (unsure(db, key, "a voice went on by itself, with no new prompt seen") if key in VOICE else None), False
    event = got.get("event")
    if event is None and got.get("mark") is not None:
        row = db.execute("SELECT event FROM delivery_marks WHERE id=?", (got["mark"],)).fetchone()
        event = row and row[0]
    return event, bool(got.get("ask"))


def cause(db, key):
    """What pane key's turn answers, as a cause; None when nothing recorded it."""
    with (contextlib.nullcontext() if db.in_transaction else db):
        return _turn(db, key)[0]


def delivered(db, key, mark, typed):
    """The hook's part for a line LucyTop typed (mark: its row {id, event, of}): a deliver with the words it carries,
    which the turn answers. A nudge is its own message (wake)."""
    if mark["of"] == "wake":
        return put(db, key, mark=mark["id"])
    import lucytop.plane.chat as lucy_chat
    of, text, note = mark["of"] or "note", typed, None
    if of == "say":
        row = db.execute("SELECT payload FROM events WHERE id=?", (mark["event"],)).fetchone()
        said = json.loads(row[0]).get("text") if row else None
        if isinstance(said, str):
            text, note = said, lucy_chat.OWNER_HEAD.strip()
        else:
            of = "note"
    body = {"of": of, "note": note, **sized("text", text)}
    put(db, key, lucy_store.publish(db, "deliver", "lucytop", body, commit=False, src=HOST, dst=f"session:{VOICE[key]}", cause=mark["event"]), ask=True)


def unsure(db, key, why):
    """The turn was started by something that is not a line on the log; why says what, without its words."""
    with lucy_message.work():
        event = lucy_store.publish(db, "observe", "lucytop", {"why": why}, commit=False, src="lucytop:hook")
    put(db, key, event)
    return event


def answered(db, key, text):
    """The Stop hook's part: the turn's whole reply, as the response to what asked for it (a nudge asks nothing: an
    utterance). Its outbox id, which everything that follows from the reply answers; a silent turn's is what it answered."""
    event, ask = _turn(db, key)
    end(db, key)
    if not text:
        return event
    voice = VOICE[key]
    if ask:
        return lucy_store.publish(db, "response", voice, {"status": "answered", **sized("answer", text)}, commit=False, cause=event)
    return lucy_store.publish(db, "utterance", voice, {"voice": voice, "pane": key, **sized("text", text)}, commit=False, cause=event)


# Sizes ----------------------------------------------------------------------------------------------------------------

def sized(name, text, keep=True):
    """{name: text}; its {bytes, sha256} when it is too long for a message; only its {bytes} when it is not to be kept (a
    short text can be guessed from its hash)."""
    text = lucy_store.mask_text(str(text))[0]
    if not keep:
        return {"bytes": len(text.encode())}
    if len(json.dumps(text).encode()) <= int(lucy_config.get("bus.message_bytes"))-ROOM:
        return {name: text}
    raw = text.encode()
    return {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


ROOM = 4096   # bytes of a message left for its other fields


def _sensitive(text):
    import lucytop.lazy.catalog as lazy_catalog
    return bool(lazy_catalog.SENSITIVE.search(text))   # the journal's own rule: what it would blank is not kept here either


def asked(tool, args):
    """The body of a tool.call."""
    args = args if isinstance(args, dict) else {"input": args}
    text = json.dumps(args, default=str, sort_keys=True)
    got = sized("args", text, keep=not _sensitive(text))
    return {"tool": tool, **({"args": json.loads(text)} if "args" in got else got)}


def gave(tool, ok, ms, out, keep=True):
    """The body of a tool.result. keep=False: only the size of what it gave."""
    text = out if isinstance(out, str) else json.dumps(out, default=str)
    return {"tool": tool, "ok": bool(ok), "ms": ms, **sized("text", text, keep=keep and not _sensitive(text))}


# Tools ----------------------------------------------------------------------------------------------------------------

def called(tool, args, run, *, src, lead=None, like=None):
    """run(), with tool.call written before it and tool.result after, and everything it publishes answering the call.
    lead(db): what the call answers; like: the Work it belongs to, instead. Neither write can stop the tool: a busy store
    is waited for WAIT seconds, and then the call is written when the store is free."""
    file, box = lucy_store.path(), {}
    if not file.is_file():
        return run()

    def before():
        with lucy_db.pooled(file, lambda: lucy_store.open_db(file, create=False)) as db:
            box["lead"] = lead(db) if lead else None
            with lucy_message.work(box["lead"], like=like):
                box["call"] = lucy_store.publish(db, "tool.call", src, asked(tool, args), src=src)

    def after(ok, ms, out):
        if "call" in box and file.is_file():
            with lucy_db.pooled(file, lambda: lucy_store.open_db(file, create=False)) as db:
                lucy_store.publish(db, "tool.result", "tools", gave(tool, ok, ms, out), src=f"tools:{tool}", dst=src,
                                   cause=box["call"], local_only=_kept_local(out) or None)
    with contextlib.suppress(Exception):
        _writer.submit(lucy_message.carried(before)).result(WAIT)
    began, out, ok = time.monotonic(), "", False
    try:
        with lucy_message.work(box.get("call") or box.get("lead"), like=None if box.get("call") else like):
            out = run()
        ok = not (isinstance(out, str) and out.startswith("Error:"))
        return out
    except Exception as exc:
        out = f"Error: {type(exc).__name__}: {exc}"
        raise
    finally:
        with contextlib.suppress(RuntimeError):   # the process is ending
            _writer.submit(after, ok, round((time.monotonic()-began)*1000, 1), out)


def _kept_local(out):
    import lucytop.knowledge.stacks as lucy_stacks
    return isinstance(out, str) and lucy_stacks.fenced(out)


def flush(wait=5.0):
    """Wait for the writes queued so far."""
    _writer.submit(lambda: None).result(wait)


def _private(value):
    if isinstance(value, dict):
        return bool(value.get("local_only")) or any(_private(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_private(item) for item in value)
    return _kept_local(value)


def hosted(voice, tool, args, run):
    """A headless tool must have a scheduled turn and a durable call before it can act."""
    from lucytop.plane import pause, usage
    from lucytop.llm import gateway
    if tool not in gateway.voice_tools(voice) or _private(args):
        return "Error: tool unavailable"
    with lucy_store.connect() as db:
        key = "host."+voice
        delivery = cause(db, key)
        row = db.execute("SELECT json_extract(envelope,'$.conversation') FROM events WHERE id=? AND topic IN ('deliver','initiative.nudge') "
                         "AND json_extract(envelope,'$.dst')=?", (delivery, "session:"+voice)).fetchone()
        if not row or not row[0] or pause.state(db):
            return "Error: paused or outside a scheduled turn"
        cid = row[0]
        if usage.trip(db, cid, delivery):
            return "Error: no progress. Waiting for the owner."
        src = "session:"+voice
        call = lucy_store.publish(db, "tool.call", voice, asked(tool, args), src=src, cause=delivery, conversation=cid)
        began, out, ok = time.monotonic(), "Error: interrupted", False
        try:
            with lucy_message.work(call, conversation=cid):
                if pause.state(db) or cause(db, key) != delivery:
                    return "Error: turn held"
                out = run()
                if _private(out):
                    out = "Error: kept local"
                out = lucy_store.mask(out)
                ok = not (isinstance(out, str) and out.startswith("Error:"))
                return out
        finally:
            result = gave(tool, ok, round((time.monotonic()-began)*1000, 1), out)
            with db:
                for topic, body in (("tool.result", result), ("response", {"status":"answered" if ok else "failed",
                                                                          "answer":result.get("text", tool)})):
                    lucy_store.publish(db, topic, "tools", body, src="tools:"+tool, dst=src, cause=call,
                                       conversation=cid, commit=False)
