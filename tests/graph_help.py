"""Changing a memory as a test needs it: through the graph's messages, the only way there is (Beta 3 M3)."""
import json

import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind.api as lucy_ideas

STATE = {"active": "live", "archived": "dormant", "superseded": "superseded"}
NAMES = {"strength": "access", "last_used": "last_use", "half_life": "half_life", "uses": "uses", "confidence": "confidence", "valid_to": "valid_to"}


def set_memory(db, id, **cols):
    body, meta = {}, {}
    for k, v in cols.items():
        if k == "status":
            body["state"] = STATE[v]
        elif k == "sources":
            import lucytop.knowledge.mind.policy as lucy_policy
            body["source"] = [lucy_policy.origin(s) for s in (json.loads(v) if isinstance(v, str) else v)]
        elif k in NAMES:
            body[NAMES[k]] = v
        else:
            meta[k] = json.loads(v) if isinstance(v, str) else bool(v) if k in ("hard", "explicit") else v
    with db:
        lucy_memory._change(db, id, **body, **({"meta": meta} if meta else {}))


def idea(db, text, about="job:disk", **more):
    """An idea someone had: its node id."""
    given = {"src": "session:lucy", "source": ["journal:1"], "confidence": .5, **more}
    return "memory:"+lucy_ideas.form(db, text, about=[about] if isinstance(about, str) else about, **given)


def guess(db, text, about="job:disk", by="ideas", **meta):
    """An idea the mind made."""
    return idea(db, text, about, src="librarian:ideas", confidence=.3, memory="hypothesis", meta={"by": by, "status": "open", **meta})
