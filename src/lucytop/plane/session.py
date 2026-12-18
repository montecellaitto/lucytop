"""One supervised host. A voice's saved session is a resume handle, never the record of a turn."""
import json
import os
import re
import selectors
import signal
import subprocess
import time
from contextlib import closing

from lucytop.core import config
from lucytop.llm import gateway
from lucytop.lucy import panes
from lucytop.plane import pause, store, usage
from lucytop.storage import message


class Held(Exception):
    """No delivery while paused, stopping or kept local."""


class Offline(Exception):
    """No reliable answer from the engine."""


class Missing(Offline):
    """Only this failure lets us replace a saved session."""


def result(event):
    if event.get("is_error") or event.get("subtype", "success") != "success":
        errors = [event.get("result"), *event.get("errors", [])]
        if any(str(e).startswith("No conversation found with session ID:") for e in errors):
            raise Missing()
        if "Not logged in" in str(errors):
            raise Offline("Claude Code needs a login")
        raise Offline("Claude Code did not finish the turn")
    return str(event.get("result", ""))


class Voice:
    def __init__(self, name):
        self.name = name
        self.proc = None

    def close(self):
        proc, self.proc = self.proc, None
        if proc is None:
            return
        gateway._signal(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            gateway._signal(proc.pid, signal.SIGKILL)
            proc.wait()
        finally:
            proc.stdin.close()
            proc.stdout.close()

    def turn(self, db, text, system, stop, *, local_only=False, receive=None):
        if local_only or gateway._fenced(system, text):
            raise Held("kept local")
        key = "host."+self.name
        try:
            for new in (False, True):
                if stop.is_set() or pause.state(db):
                    raise Held("paused")
                if self.proc is None or self.proc.poll() is not None or system != self.system:
                    self.close()
                    resume = not new and key in panes._saved()
                    self.sid = panes.session_id(key, new=new)
                    self.proc = gateway.start_voice(self.name, system, self.sid, resume)
                    self.system = system
                try:
                    return self.exchange(db, store.mask_text(text)[0], stop, receive)
                except Missing:
                    self.close()
                    if new:
                        raise
        except BaseException:
            self.close()
            raise

    def exchange(self, db, text, stop, receive):
        packet = {"type": "user", "message": {"role": "user", "content": text},
                  "session_id": self.sid, "parent_tool_use_id": None}
        data = memoryview((json.dumps(packet)+"\n").encode())
        buffer = bytearray()
        deadline = time.monotonic()+config.get("session.timeout")
        beat = time.monotonic()+config.get("session.heartbeat")
        with selectors.DefaultSelector() as sel:
            sel.register(self.proc.stdout, selectors.EVENT_READ)
            sel.register(self.proc.stdin, selectors.EVENT_WRITE)
            while time.monotonic() < deadline:
                if stop.is_set() or pause.state(db):
                    raise Held("paused")
                if time.monotonic() >= beat:
                    store.beat(db, store.local_host(), os.getpid(), "session")
                    beat = time.monotonic()+config.get("session.heartbeat")
                work = message.current()
                if work and store._get_meta(db, "session.trip."+str(work.conversation)):
                    raise Held("no progress")
                for key, mask in sel.select(.1):
                    if mask == selectors.EVENT_WRITE:
                        data = data[os.write(key.fd, data[:512]):]
                        if not data:
                            sel.unregister(key.fd)
                        continue
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        raise Offline("voice disconnected")
                    buffer.extend(chunk)
                    if len(buffer) > config.get("journal.hook_stdin_kb")*1024:
                        raise Offline("oversized voice event")
                    while b"\n" in buffer:
                        line, _, buffer = buffer.partition(b"\n")
                        event = json.loads(line)
                        if not isinstance(event, dict) or event.get("session_id", self.sid) != self.sid:
                            raise Offline("wrong voice session")
                        if receive:
                            receive(event)
                        if event.get("type") == "result":
                            return result(event)
        raise Offline("voice timed out")


def online(db):
    # A killed host leaves its last heartbeat behind until the supervisor restarts it.
    cutoff = time.time()-2*config.get("session.heartbeat")
    row = db.execute("SELECT pid FROM heartbeat WHERE host=? AND scope='session' AND at>=?",
                     (store.local_host(), cutoff)).fetchone()
    if not row or type(row[0]) is not int or row[0] <= 0:
        return False
    try:
        os.kill(row[0], 0)
    except (OSError, OverflowError):
        return False
    return True


def respond(db, ask, answer, origin, status="answered", **more):
    from lucytop.plane import turns
    body = {"status": status, **turns.sized("answer", answer), "origin": origin, **more}
    return store.publish(db, "response", "mike", body, cause=ask, commit=False)


def response(db, ask):
    row = db.execute("SELECT body FROM responses WHERE ask=?", (ask,)).fetchone()
    if row:
        return json.loads(row[0])
    from lucytop.storage import relay
    log = relay.log_of(db)
    cause = log.at(relay.store_id(db), ask)
    if cause:
        if replies := log.query(kind="response", cause=cause, limit=1):
            return replies[0]["body"]
    raise ValueError("unknown ask")


def listing(db):
    from lucytop.knowledge.mind import loops
    from lucytop.plane import actions, handoff, tasks
    rows = [f"Decision #{a.id} · {a.state} · {a.title}" for a in actions.listing(db)]
    rows.extend(f"{l['id']} · {l['holder']} · {l['text']}" for l in loops.listing(db))
    rows.extend("Plan "+p for p in handoff.plans())
    rows.extend(f"Run {r['id']} · {r['name']} · {r['state']}" for r in tasks.runs(db))
    rows.extend(f"Question #{i} · {text}" for i,text in db.execute(
        "SELECT ask,json_extract(body,'$.answer') FROM responses WHERE json_extract(body,'$.origin')='question' "
        "AND json_extract(body,'$.status')='needs_you'"))
    rows.extend(f"Task {name} · grants {', '.join(d.get('tools') or []) or 'none'}" for name, d in tasks.definitions().items())
    rows.extend(f"{source} · {topic}" for source, topic in db.execute(
        "SELECT source,topic FROM events WHERE topic IN ('deliver','response','tool.call','plan.handoff','schedule') ORDER BY id DESC LIMIT 5"))
    return "\n".join(rows) or "Nothing pending."


def accept(db, text, door, override):
    from lucytop.knowledge.mind import api, loops
    from lucytop.plane import chat
    if not isinstance(text, str) or not text.strip():
        raise ValueError("nothing to say")
    text = store.mask_text(text)[0]
    kind, dst = chat.route(db, text, override)
    to = [dst]
    if kind == "prompt" and (address := re.match(r"^\s*((?:@(?:luke|lucy|mike)\b[, ]*)+)", text, re.I)):
        to = list(dict.fromkeys(re.findall(r"@(\w+)", address[1].lower())))
    local = gateway._fenced("", text)
    usage.start(db)
    filed = chat.file_line(text, to) if not local else None
    conv = (filed or {}).get("conv")
    thread = chat.tag(conv["id"], conv["topic"]) if conv else None
    chat._table(db)
    queued = not local and kind not in ("question", "context", "answer", "task")
    with db:
        entry, ask = chat._owner_line(db, text, to, door, thread=thread, new=None if thread else chat.name(text), intent=kind,
                                     local_only=local or None, correction=override)
        cid = thread["id"] if thread else entry
        if override:
            key = "route."+chat.digest(text.strip().casefold().replace("’", "'"))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps({"kind":kind, "journal":entry})))
            if entry:
                ids = store._get_meta(db, "route.corrections")
                ids = ids if isinstance(ids, list) else []
                limit = max(0, int(config.get("session.route_examples")))
                ids = (ids+[entry])[-limit:] if limit else []
                db.execute("INSERT OR REPLACE INTO meta VALUES('route.corrections',?)", (json.dumps(ids),))
        with message.work(ask, conversation=str(cid)):
            usage.join(db, ask, cid, dst)
            if queued:
                answer = _queue(db, ask, cid, text, dst)
                for guest in to[1:]:
                    usage.join(db, ask, cid, guest)
                    chat._queue(db, "host."+guest, "owner", chat.OWNER_HEAD+text, cid)
    with message.work(ask, conversation=str(cid)):
        if local:
            answer = "Kept local. No voice delivery."
        elif kind == "question":
            answer = listing(db)
        elif kind in ("context", "task", "answer"):
            open_loops = loops.listing(db) if kind == "answer" else []
            target = next((l for l in open_loops if l["id"] in text), None)
            if not target and len(open_loops) == 1:
                target = open_loops[0]
            about = [{"link": {"type": "answers", "to": target["id"]}}] if target else ["conversation:"+str(cid)]
            try:
                claim = text if kind != "answer" else "The owner answered "+text
                idea = api.form(db, claim, kind="intent" if kind == "task" else "claim", src=message.door(door),
                                about=about, source=[f"journal:{entry}"], confidence=1)
                if kind == "task":
                    api.commit(db, idea, "tracked", src=message.door(door), holder="session:"+dst,
                               cue=loops.parse(db, "words:"+text))
                answer = "Filed "+idea+(" against "+target["id"] if target else "")
                if kind == "task":
                    with db:
                        answer = _queue(db, ask, cid, text, dst)
                        queued = True
                if kind == "answer":
                    pending = db.execute("SELECT ask FROM responses WHERE json_extract(body,'$.status')='needs_you' "
                                         "AND json_extract(body,'$.origin')='question' ORDER BY ask DESC").fetchall()
                    link = next((x for x, in pending if f"#{x}" in text), None)
                    if link is None and len(pending) == 1 and not target:
                        link = pending[0][0]
                    if link is not None:
                        with db:
                            respond(db, link, text, "owner")
                        answer += f" for #{link}"
            except api.Refused as exc:
                answer = "Could not file the idea: "+str(exc)
        if not queued:
            with db:
                respond(db, ask, answer, "code")
    return {"ask": ask, "journal": entry, "thread": cid, "intent": kind, "to": to, "status": answer, "settled": None}


def _queue(db, ask, cid, text, dst):
    from lucytop.plane import chat
    answer = "Queued" if online(db) else "Session host offline · routed by code, queued"
    if pause.state(db):
        answer += " · paused (F12)"
    chat._queue(db, "host."+dst, "owner", chat.OWNER_HEAD+text, cid)
    respond(db, ask, answer, "code", "working")
    return answer


def step(db, voices, stop):
    if stop.is_set() or pause.state(db):
        return False
    row = db.execute("SELECT id,key,event,thread FROM chat_out WHERE key LIKE 'host.%' AND state='pending' "
                     "ORDER BY kind='owner' DESC,kind='wake',id LIMIT 1").fetchone()
    return deliver(db, row, voices, stop) if row else False


def recover(db):
    """A turn interrupted after claiming work may already have acted. Never run it twice."""
    from lucytop.plane import turns, initiative
    with db:
        for name in initiative.VOICES:
            mark = initiative.turn_mark(name, db)
            if isinstance(mark, dict) and "host" in mark.get("origin", {}):
                initiative.end_turn(name, db)
            turns.end(db, "host."+name)
        for i, key, ask, kind in db.execute("SELECT id,key,event,kind FROM chat_out WHERE key LIKE 'host.%' AND state='delivering'").fetchall():
            turns.end(db, key)
            db.execute("UPDATE chat_out SET state='failed',done_at=? WHERE id=?", (time.time(),i))
            if kind == "wake":
                continue
            respond(db, ask, "Host stopped during delivery. Check the log before retrying.", "code", "needs_you")


def run(stop):
    from lucytop.plane import chat
    voices = {v: Voice(v) for v in ("mike", "lucy", "luke")}
    try:
        with closing(store.open_db()) as db:
            chat._table(db)
            usage.start(db)
            recover(db)
            beat = 0
            while not stop.is_set():
                if time.monotonic() >= beat:
                    store.beat(db, store.local_host(), os.getpid(), "session")
                    beat = time.monotonic()+config.get("session.heartbeat")
                    usage.listen(db)
                    if not pause.state(db):
                        from lucytop.knowledge import self as identity
                        identity.watch(db)
                if not step(db, voices, stop):
                    stop.wait(config.get("session.poll_seconds"))
    finally:
        for voice in voices.values():
            voice.close()


def stream(db, voice, event):
    """The server owns tool.call/result. Record what the engine actually reported alongside them."""
    from lucytop.plane import turns
    usage.meter(db, voice, event)
    kind = event.get("type")
    if kind in ("assistant", "user"):
        for part in event.get("message", {}).get("content", []):
            if not isinstance(part, dict):
                continue
            tag = part.get("type")
            if tag in ("thinking", "text"):
                body = turns.sized("text", part.get(tag, ""))
            elif tag in ("tool_use", "tool_result"):
                body = {"act":{"tool":str(part.get("name") or part.get("tool_use_id")), "ok":not part.get("is_error", False)}}
            else:
                continue
            store.publish(db, "utterance", voice, {"voice":voice, "monologue":tag, **body}, dst="session:"+voice)
    elif kind in ("result", "rate_limit_event"):
        store.publish(db, "utterance", voice, {"voice":voice, "signal":kind, "text":kind, "value":event.get("usage") or event.get("rate_limit_info", {})},
                      dst="session:"+voice)


def finish(db, name, answer, delivery, idle):
    from lucytop.knowledge.mind import api, block
    from lucytop.plane import turns
    answer = store.mask_text(answer)[0]
    delta = re.search(r"(?ms)^```(?:ya?ml|json)?\s*\n(ideas:.*?|\{\s*\"ideas\":.*?\})\n```\s*\Z", answer)
    if delta:
        answer = answer[:delta.start()].rstrip()
        try:
            results = block.take(db, delta[1], src="session:"+name, source=[f"turn:{delivery}"])
        except api.Refused as exc:
            results = [(False, str(exc))]
        errors = [note for ok, note in results if not ok]
        store._set_meta(db, "session.feedback."+name, errors)
    with db:
        if idle:
            event = store.publish(db, "utterance", name, {"voice":name, **turns.sized("text", answer)}, cause=delivery, commit=False)
        else:
            event = store.publish(db, "response", name, {"status":"answered", **turns.sized("answer", answer)},
                                  cause=delivery, commit=False)
        turns.end(db, "host."+name)
    return answer, event


def schedule(db, ask, cid, dest, intent, owner):
    from lucytop.knowledge import ladder, dream, self as identity
    from lucytop.plane import initiative
    from lucytop.storage import relay
    idle = dest == "idle"
    if idle and not dream.idle(db=db)[0]:
        return None
    subs = usage.listen(db)
    log = relay.log_of(db)
    recent = log.query(conversation=str(cid), limit=config.get("context.since.event_window"))
    topic = "topic/mind.surprise" if idle else "conv/"+str(cid)
    if not owner and usage.trip(db, cid, ask):
        return "tripped"
    candidates = {v for v, topics in subs.items() if topics.get(topic) == "speak"}
    if idle:
        candidates = {v for v in candidates if v in initiative.VOICES and initiative.level(v, db)
                      and not initiative.in_turn(v, db)}
    else:
        candidates.add(dest)
    last = next((m["dst"] for m in recent if m["kind"] == "deliver"), None)
    scores = {}
    attention = identity.dials()["attention"]
    for v in sorted(candidates):
        activation = min(1, len(ladder.context(v))/max(1, config.get("mind.working_set")))
        scores[v] = .3 + .4*attention + .4*activation + (v == dest) + .35*(intent == "task") - .25*(last == "session:"+v)
    left = usage.remaining(db)
    why = {"owner":dest if owner else None, "addressed":None if idle else dest,
           "intent":intent, "remaining":left, "threshold":usage.threshold(left)}
    body = {"topic":topic, "candidates":[{"who":v, "score":s} for v,s in scores.items()], "why":json.dumps(why)}
    chosen = usage.replay(body)
    previous = next((m["body"] for m in recent if m["kind"] == "schedule"), None)
    if chosen != "wait" or previous != {**body, "chosen":chosen}:
        store.publish(db, "schedule", "mike", {**body, "chosen":chosen}, cause=ask)
    return None if chosen == "wait" else chosen


def _original(db, ask):
    raw = db.execute("SELECT topic,payload,envelope FROM events WHERE id=?", (ask,)).fetchone()
    if raw:
        return raw[0], json.loads(raw[1]), json.loads(raw[2] or "{}")
    from lucytop.storage import relay
    rows = relay.log_of(db).relayed(relay.store_id(db), ask-1, ask)
    if rows:
        _, item = rows[0]
        return item["topic"], item["body"], item
    return None, {}, {}


def deliver(db, row, voices, stop):
    from lucytop.plane import chat, turns
    from lucytop.lucy import mcp
    from lucytop.plane import handoff, initiative
    i, key, ask, cid = row
    dest = key.removeprefix("host.")
    topic, body, fields = _original(db, ask)
    if not topic or not isinstance(body, dict) or "forgotten" in body:
        with db:
            db.execute("UPDATE chat_out SET state='expired' WHERE id=?", (i,))
        return True
    idle = dest == "idle"
    intent = fields.get("intent") or ("wake" if idle else "handoff")
    owner = topic == chat.TOPIC
    event = {"id":ask, "payload":body}
    stamp = handoff.stamped(event)
    text = body["text"] if owner else "" if idle else handoff.message(event)
    if dest in ("lucy", "luke") and initiative.in_turn(dest, db):
        return False
    with message.work(ask, conversation=str(cid)):
        if dest in ("terminal", "lazy"):
            chosen = dest
        else:
            chosen = schedule(db, ask, cid, dest, intent, owner)
            if not chosen:
                return False
        with db:
            if pause.state(db) or not db.execute("UPDATE chat_out SET state='delivering' WHERE id=? AND state='pending'", (i,)).rowcount:
                return False
        previous = response(db, ask) if owner and len(body.get("to", ())) > 1 else {}
        heard = previous.get("more", {}).get("voices", {})
        marked = delivery = None
        finished = False
        status, state, extra = "answered", "delivered", {}
        try:
            if idle and chosen != "tripped":
                n = initiative.level(chosen, db)
                if not n or not initiative.use(chosen, "nudges_per_hour", db=db):
                    raise Held("initiative held")
                event.update(topic=topic, source="librarian")
                text = initiative.nudge_line(chosen, n, event)
                stamp = {"level":n}
            if fields.get("local_only") or gateway._fenced("", text) or stop.is_set() or pause.state(db):
                raise Held("delivery held")
            if chosen == "tripped":
                answer, status, state = f"No progress. Resume with --resume-loop {cid}", "needs_you", "tripped"
            elif chosen in ("terminal", "lazy"):
                answer = mcp.lazy_put(text.removeprefix("$ ")) if chosen == "terminal" else mcp.lazy_request(text.removeprefix("?? "), True)
                ok = not answer.startswith("Error:")
                store.publish(db, "exec.out", "tools", {"action":chosen, "ok":ok}, src="tools:terminal")
                if not ok:
                    status = "failed"
            else:
                if stamp is not None:
                    level = initiative.cap({"cap":stamp.get("level", 0)}, initiative.level(chosen, db))
                    if not level:
                        raise Held("initiative is off")
                    marked = initiative.begin_turn(chosen, topic, db, cap=level, origin={"nudge" if idle else "handoff":ask, "host":i})
                with db:
                    if idle:
                        delivery = store.publish(db, "initiative.nudge", chosen, {"voice":chosen.capitalize(), "event":topic,
                                                 "why":initiative._why(event)}, src="librarian:initiative", dst="session:"+chosen, commit=False)
                    else:
                        delivery = store.publish(db, "deliver", "lucytop", {"of":"say" if owner else "handoff", "text":text, "note":intent},
                                                 src="session:host", dst="session:"+chosen, commit=False)
                    turns.put(db, "host."+chosen, delivery, ask=True)
                with message.work(delivery, conversation=str(cid)):
                    from lucytop.knowledge import self as identity
                    system, packet, hits = identity.wake(db, chosen, text, intent)
                    if heard:
                        context = "\n".join(f"> {v} (data): {a}" for v,a in heard.items())
                        packet = packet[:-len(text)]+context+"\n"+text
                    answer = voices[chosen].turn(db, packet, system, stop, receive=lambda event: stream(db, chosen, event))
                    if stop.is_set() or pause.state(db):
                        raise Held("paused")
                    if chosen == "mike" and owner:
                        answer, rev = reflect(db, ask, answer)
                        if rev:
                            extra["changes"] = [{"self":rev, "undo":rev}]
                            store.publish(db, "exec.out", "tools", {"action":"perception", "ok":True, "changed":True,
                                          "undo":rev}, src="tools:self")
                    answer, event = finish(db, chosen, answer, delivery, idle)
                    finished = True
                    if intent == "meta" and chosen == "mike" and "prompt" in text.lower():
                        from lucytop.lucy import drafts
                        draft = drafts.create("stack", f"references/prompt-{ask}", answer,
                                              f"Prompt catalog suggestion for #{ask}", source="mike")
                        extra.setdefault("changes", []).append({"draft":draft.id})
                    tools = [{"id":r[0], "tool":r[1], "ok":bool(r[2])} for r in db.execute(
                        "SELECT r.id,json_extract(r.payload,'$.tool'),json_extract(r.payload,'$.ok') "
                        "FROM events r JOIN events c ON c.id=json_extract(r.envelope,'$.cause') "
                        "WHERE r.id>? AND r.topic='tool.result' AND json_extract(c.envelope,'$.cause')=? ORDER BY r.id",
                        (delivery, delivery))]
                    extra.update(more={"turn":event, "tools":tools}, hits=hits)
        except (Offline, Held, OSError, ValueError, subprocess.SubprocessError) as exc:
            answer = str(exc) if isinstance(exc, (Offline, Held)) else "Could not complete the voice turn"
            status, state = "failed", "failed"
        if store._get_meta(db, "session.trip."+str(cid)):
            answer, status, state = f"No progress. Resume with --resume-loop {cid}", "needs_you", "tripped"
        with db:
            if delivery and not finished and not idle:
                store.publish(db, "response", chosen, {"status":status, "answer":answer}, cause=delivery, commit=False)
            if marked and initiative.turn_mark(chosen, db) == marked:
                initiative.end_turn(chosen, db)
            turns.end(db, "host."+chosen)
            if not owner and not idle and state != "tripped":
                db.execute("UPDATE handoffs SET state=?,done_at=? WHERE id=? AND state='host'",
                           ("delivered" if state == "delivered" else "expired", time.time(), ask))
            db.execute("UPDATE chat_out SET state=?,done_at=? WHERE id=?", (state,time.time(),i))
            if idle:
                if state != "delivered":
                    store.publish(db, "utterance", "mike", {"text":answer}, commit=False)
                return True
            if previous:
                heard[chosen] = answer
                extra.setdefault("more", {})["voices"] = heard
                answer = "\n".join(f"{v.capitalize()}: {a}" for v,a in heard.items())
                if len(heard) < len(body["to"]) and status == "answered":
                    status = "working"
            if status == "answered" and chosen == "mike" and answer.rstrip().endswith("?"):
                question = store.publish(db, "ask", chosen, {"text":answer}, cause=delivery, commit=False)
                respond(db, question, answer, "question", "needs_you")
                extra["next"] = {"ask":question}
                status = "needs_you"
            respond(db, ask, answer, chosen, status, **extra)
    return True


def reflect(db, ask, answer):
    """Only Mike's typed self block can add a perception. Its quote must be in this owner line."""
    from lucytop.knowledge import self as identity
    words, start, tail = answer.rpartition("\n```self\n")
    if not start or not tail.rstrip().endswith("\n```"):
        return answer, None
    try:
        data = json.loads(tail.rstrip()[:-3])
        if not isinstance(data, dict) or set(data) != {"perception", "quote"}:
            raise ValueError("invalid change")
        quote = data["quote"]
        row = db.execute("SELECT payload FROM events WHERE topic='stream.owner' AND id=?", (ask,)).fetchone()
        if not row or not isinstance(quote, str) or len(quote.split()) < 3 or quote not in json.loads(row[0]).get("text", ""):
            raise ValueError("missing evidence")
        return words.rstrip(), identity.change(db, "perceptions", data["perception"], by="mike", evidence=ask)
    except (ValueError, OSError):
        return words.rstrip()+"\nPerception change refused.", None


def resume(db, cid, *, by):
    from lucytop.knowledge import selfmod
    from lucytop.storage import relay
    selfmod._owner(by)
    key = "session.trip."+str(cid)
    trip = store._get_meta(db, key)
    if not trip:
        raise ValueError("no such stopped conversation")
    relay.drain(db)
    after = relay.log_of(db).last()
    with db:
        if not db.execute("UPDATE chat_out SET state='pending',done_at=NULL WHERE thread=? AND state='tripped' AND key LIKE 'host.%'", (cid,)).rowcount:
            raise ValueError("waiting for the turn to end")
        db.execute("DELETE FROM meta WHERE key=?", (key,))
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("session.resume."+str(cid), json.dumps(after)))
        store.publish(db, "exec.out", "owner", {"action":"resume", "ok":True}, src="owner:cli",
                      cause=trip, conversation=str(cid), commit=False)
    return "Resumed"


def undo(db, ask, *, by):
    from lucytop.knowledge import self as identity, selfmod
    selfmod._owner(by)
    body = response(db, ask)
    revision = next((c["self"] for c in body.get("changes", []) if c.get("self") and c.get("undo") == c["self"]), None)
    if not revision:
        raise ValueError("no reversible change")
    with message.work(ask):
        restored = identity.restore(db, f"before #{ask}", by=by, undo=revision)
        with db:
            store.publish(db, "exec.out", "owner", {"action":"undo", "ok":True, "changed":True, "before":revision,
                          "after":restored}, src="owner:cli", commit=False)
            respond(db, ask, body.get("answer","")+"\nSelf change undone.", body["origin"], more=body.get("more"))
    return restored
