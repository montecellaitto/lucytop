"""The message contracts as checks (Beta 3 M2; 52 §3.3, docs/message-protocol.md): what any recorded traffic must pass."""
import json
from functools import lru_cache

import jsonschema
from referencing import Registry, Resource

import lucytop.core.config as lucy_config
import lucytop.storage.message as lucy_message

FOLDER = lucy_config.ROOT/"config"/"data"/"schemas"/"messages"
FAMILIES = ("speech", "mind", "world", "control", "plumbing")
ASKS = tuple(k.name for k in lucy_message.kinds().values() if k.ask)


@lru_cache(maxsize=None)
def schema(name):
    return json.loads((FOLDER/f"{name}.json").read_text(encoding="utf-8"))


def body_schema(kind):
    return schema(lucy_message.kinds()[kind].family)["$defs"][kind]


@lru_cache(maxsize=None)
def validator(kind=None, part=None):
    files = Registry().with_resources([(f"{n}.json", Resource.from_contents(schema(n))) for n in ("envelope", *FAMILIES)])
    target = {"$ref": f"{lucy_message.kinds()[kind].family}.json#/$defs/{kind}"} if kind else \
        {"$ref": "envelope.json#/$defs/"+part} if part else {"$ref": "envelope.json"}
    return jsonschema.Draft202012Validator(target, registry=files)


def problems(m):
    """Why a message (a row of the log, or a live one as subscribe() gives it) breaks a contract by itself; [] when it doesn't."""
    out = [f"envelope: {e.json_path} {e.message}"[:300] for e in validator().iter_errors({"id": None, "topic": m["kind"], **m})]
    kind = lucy_message.kinds().get(m["kind"])
    if kind is None:
        return [*out, f"{m['kind']} is not a kind"]
    if lucy_message.kind_of(m["topic"]) is not kind:
        out.append(f"topic {m['topic']} is not a {kind.name}")
    if not (isinstance(m["body"], dict) and "forgotten" in m["body"] and validator(part="forgotten").is_valid(m["body"])):
        out += [f"{kind.name} body: {e.json_path} {e.message}"[:300] for e in validator(kind.name).iter_errors(m["body"])]
    if (m["id"] is not None) != (kind.lane == "durable"):
        out.append("on the wrong lane")
    component = str(m["src"]).partition(":")[0]
    if "any" not in kind.sender and component not in kind.sender:
        out.append(f"{m['src']} may not send a {kind.name}")
    if component == "owner" and not (lucy_message.owns(m["src"]) and ":" in m["src"]):
        out.append(f"{m['src']} names no owner door")
    return [f"#{m['id']} {m['topic']}: {x}" for x in out]


def broken(log, since=0):
    """Every contract the messages of a log after an id break (52 §3.3)."""
    rows = {m["id"]: m for m in log.read(0, limit=10**7)}
    out, answered = [], {}
    for m in rows.values():
        if m["id"] <= since:
            continue
        out += problems(m)
        kind = lucy_message.kinds().get(m["kind"])
        if not m["conversation"]:
            out.append(f"#{m['id']} {m['topic']}: no conversation")
        seen, at = set(), m
        while at is not None and at["cause"] is not None and at["id"] not in seen:      # back to the owner or the world
            seen.add(at["id"])
            if at["cause"] >= at["id"]:
                out.append(f"#{at['id']} {at['topic']}: caused by a later message")
                break
            at = rows.get(at["cause"])                                                  # None: forgotten
        if at is not None and not lucy_message.may_start(lucy_message.kinds().get(at["kind"]), at["src"]):
            out.append(f"#{m['id']} {m['topic']}: its causes end at #{at['id']} {at['topic']}")
        if at is not None and at is not m and at["kind"] == "observe" and at["body"].get("why") == lucy_message.UNRECORDED:
            out.append(f"#{m['id']} {m['topic']}: cause not recorded")
        ask = rows.get(m["cause"])
        if m["kind"] in ("response", "tool.result", "recall.decided"):
            if ask is not None and ask["kind"] not in ASKS:
                out.append(f"#{m['id']} {m['topic']}: answers a {ask['kind']}, which asks nothing")
            if m["kind"] == "response":
                before = answered.get(m["cause"])
                if (m["rev"], m["prev"]) != ((before["rev"] or 1)+1, before["id"]) if before else m["rev"] not in (None, 1):
                    out.append(f"#{m['id']} {m['topic']}: a second response to #{m['cause']} that isn't a revision")
                answered[m["cause"]] = m
        if m["kind"] == "deliver" and m["body"].get("of") == "say" and ask is not None and ask["kind"] == "say" and \
                m["body"]["text"] != ask["body"].get("text"):
            out.append(f"#{m['id']} deliver: not the owner's words")
    return out
