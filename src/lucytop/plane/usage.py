"""M5 subscriptions and ignition. Only a scheduled delivery spends a turn."""
import fnmatch
import json
import time

from lucytop.core import config
from lucytop.plane import store
from lucytop.storage import relay


def replay(body):
    why = json.loads(body["why"])
    scores = {c["who"]:c["score"] for c in body["candidates"]}
    return choose(scores, why["remaining"], why["owner"], why["addressed"], why["threshold"]) or "wait"


def threshold(remaining):
    return config.get("session.ignition") + (1-remaining)*config.get("session.reserve")


def choose(scores, remaining, owner=None, addressed=None, minimum=None):
    if owner in scores:
        return owner
    minimum = threshold(remaining) if minimum is None else minimum
    return max((v for v in scores if scores[v] >= minimum),
               key=lambda v: (v == addressed, scores[v], v), default=None)


def stuck(rows, window):
    """Chronological links since progress. Counting identical outcomes twice hides a loop."""
    chain, outcomes = [], set()
    for row in rows:
        kind = row["kind"]
        if kind in ("say", "idea.form", "idea.link", "idea.revise"):
            chain.clear()
            outcomes.clear()
        elif kind in ("app.in", "tool.result", "action.decided"):
            outcome = (kind, (row["body"].get("text") or row["body"].get("state") or row["body"].get("fingerprint")))
            outcome = kind, json.dumps(outcome[1], sort_keys=True) if outcome[1] else None
            if outcome[1] and outcome not in outcomes:
                outcomes.add(outcome)
                chain.clear()
        elif kind in ("deliver", "tool.call", "exec.out"):
            chain.append(row["id"])
    return chain if len(chain) >= window else []


def meter(db, voice, event):
    if event.get("type") == "rate_limit_event":
        info = event.get("rate_limit_info", {})
        used = info.get("utilization")
        if type(used) not in (int, float):
            used = {"rejected": 1, "allowed_warning": .9}.get(info.get("status"))
            if used is None:
                return
        store._set_meta(db, "session.allowance", {"remaining": max(0, 1-min(1, used)), "reset": info.get("resetsAt")})
    if event.get("type") == "result":
        used = event.get("usage") or {}
        with db:
            db.execute("INSERT INTO llm_calls(at,role,provider,outcome,tokens_in,tokens_out,tokens_cache_read) VALUES(?,?,?,?,?,?,?)",
                       (time.time(), voice, "claude-code", "failed" if event.get("is_error") else "ok",
                        used.get("input_tokens"), used.get("output_tokens"), used.get("cache_read_input_tokens")))


def remaining(db):
    info = store._get_meta(db, "session.allowance") or {}
    reset = info.get("reset")
    return 1 if isinstance(reset, (float, int)) and reset <= time.time() else info.get("remaining", 1)


def start(db):
    """Subscribe once. No wake or replay of an old surprise on first install."""
    if store._get_meta(db, "session.initialized"):
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        if store._get_meta(db, "session.initialized"):
            return
        ask = store.publish(db, "observe", "lucytop", {"why":"session host subscriptions"}, src="lucytop:session", commit=False)
        if not store._get_meta(db, "session.listeners"):
            cursor = {"last": relay.log_of(db).last(), "subs":{}}
            db.execute("INSERT INTO meta VALUES('session.listeners',?)", (json.dumps(cursor),))
        for participant, subscriptions in config.get("session.subscriptions").items():
            for topic, level in subscriptions.items():
                store.publish(db, "sub", "mike", {"participant": participant, "topic": topic, "level": level}, cause=ask, commit=False)
        db.execute("INSERT OR REPLACE INTO meta VALUES('session.initialized','true')")
        db.execute("INSERT OR REPLACE INTO meta VALUES('session.first',?)", (str(ask),))


def join(db, ask, cid, voice):
    for name in dict.fromkeys(("mike", voice)):
        if name in ("lucy", "luke", "mike"):
            store.publish(db, "sub", "mike", {"participant": name, "topic": f"conv/{cid}", "level":"speak"}, cause=ask, commit=False)


def listen(db):
    """Fold subscriptions and cursor together. Live attention never creates another durable input."""
    log = relay.log_of(db)
    relay.drain(db, log)
    state = store._get_meta(db, "session.listeners") or {"last": 0, "subs": {}}
    from lucytop.knowledge import self as identity
    settings = identity.dials()
    subs = state.setdefault("subs", {})
    first = store._get_meta(db, "session.first")
    state.setdefault("last", 0)
    while rows := log.read(after=state["last"]):
        with db:
            for row in rows:
                kind, body = row["kind"], row["body"]
                if not isinstance(body, dict) or "forgotten" in body:
                    state["last"] = row["id"]
                    continue
                if kind in ("sub", "unsub") and "participant" in body and "topic" in body:
                    patterns = subs.setdefault(body["participant"], {})
                    if kind == "sub":
                        patterns[body["topic"]] = body["level"]
                    else:
                        patterns.pop(body["topic"], None)
                elif kind in ("say", "utterance", "idea.form", "idea.link", "observe", "handoff", "response", "wake"):
                    hear(db, subs, row, settings)
                    if row["topic"] == "mind.surprise" and first and not row["local_only"] and not body.get("local_only") and body.get("wake") is True:
                        from lucytop.plane import chat
                        from lucytop.storage import message
                        outbox = row["outbox"] or ""
                        if outbox.startswith(relay.store_id(db)+":") and (event := int(outbox.split(":")[-1])) > first:
                            with message.work(event, conversation=str(-event)):
                                chat._queue(db, "host.idle", "wake", "machine surprise", -event)
                state["last"] = row["id"]
            db.execute("INSERT OR REPLACE INTO meta VALUES('session.listeners',?)", (json.dumps(state),))
    return subs


def hear(db, subs, row, settings):
    from lucytop.knowledge import stacks
    text = row["body"].get("text") or row["body"].get("claim") or row["body"].get("answer")
    if row["local_only"] or row["body"].get("local_only") or stacks.fenced(text):
        text = None
    for voice, level in matching(subs, row).items():
        if voice == row["src"].removeprefix("session:"):
            continue
        heat = 1.0 if level == "speak" else .7 if level == "murmur" else .3
        heat = min(1, heat*(.5+settings["attention"]))
        cause = "#"+str(row["id"])
        node = (row["item"] or "").removeprefix("idea:") or "message:"+str(row["id"])
        store.publish(db, "attend", "librarian", {"participant": voice, "in": [{"id":node, "heat":heat}]},
                      src="librarian:hear", cause=cause, commit=False)
        if level == "murmur" and text and heat*(.5+settings["murmur"]) >= config.get("session.murmur"):
            store.publish(db, "mind.now", "librarian", {"by":"mike", "voice":voice, "for":voice, "what":text},
                          src="librarian:murmur", cause=cause, commit=False)


def matching(subs, row):
    topics = ["topic/"+row["topic"], "kind/"+row["kind"], "conv/"+str(row["conversation"]), "src/"+row["src"].split(":")[0],
              "voice/"+(row["dst"] or "").removeprefix("session:")]
    if row["item"]:
        topics.append(row["item"].replace(":", "/", 1))
    if row["src"].startswith("owner:"):
        topics.append("owner")
    found = {}
    for name, patterns in subs.items():
        for pattern, level in sorted(patterns.items(), key=lambda p: len(p[0].rstrip("*"))):
            if any(fnmatch.fnmatchcase(topic, pattern) for topic in topics):
                found[name] = level
    return found


def trip(db, cid, cause):
    """The scheduler and the MCP gate both see completed work, including other processes' calls."""
    from lucytop.knowledge import self as identity
    key = "session.trip."+str(cid)
    if store._get_meta(db, key):
        return True
    log = relay.log_of(db)
    relay.drain(db, log)
    after = store._get_meta(db, "session.resume."+str(cid)) or 0
    rows = log.query(conversation=str(cid), since_id=after, limit=config.get("context.since.event_window"))
    window = max(1, round(config.get("session.breaker")*(1.5-identity.dials()["breaker"])))
    chain = stuck(reversed(rows), window)
    if not chain:
        return False
    with db:
        event = store.publish(db, "breaker.tripped", "mike", {"chain":chain, "why":"no new idea, link or outcome"},
                              conversation=str(cid), cause=cause, commit=False)
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(event)))
    return True
