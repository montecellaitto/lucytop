"""Who spoke, when, and which conversation a line belongs to (doc 51 mechanism 7): the arithmetic plane/chat.py files, wakes
and catches loops by, and the words every reader of the streams shares. Nothing here writes."""
import time

import lucytop.core.config as lucy_config
import lucytop.knowledge.monologue as lucy_monologue

def _said_by(e):
    """Who spoke a stream entry: the owner or a task when it says so (from), else its voice or pane."""
    return e.get("from") or (e.get("voice") if e.get("voice") in lucy_monologue.STREAMS else lucy_monologue.PANES.get(e.get("pane")))


def since_setting(key):
    return lucy_config.get("context.since."+key)


def ago(seconds):
    """A short elapsed time: "under a minute", "12 min", "2 h", "3 d"."""
    s = max(0.0, float(seconds))
    return "under a minute" if s < 60 else f"{int(s//60)} min" if s < 3600 else f"{int(s//3600)} h" if s < 86400 else f"{int(s//86400)} d"


def _since_words(key, **values):
    import string
    return string.Template(str((since_setting("words") or {}).get(key) or "")).safe_substitute(values)


# -- conversations (doc 51 mechanism 7): the arithmetic plane/chat.py files, wakes and catches loops by -------------

OWNER_VOICE = "owner"   # the owner's lines in a conversation (plane/chat.py OWNER)


def conversation_name(text):
    """The librarian's name for a conversation: its first line's first content words (recall.terms), joined by "-"."""
    import lucytop.knowledge.recall as lucy_recall
    return "-".join(lucy_recall.terms(text, 3)) or "chat"


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def conversation_place(line, vec, convs, cur, vecs):
    """(conversation id or None, candidate ids) for line ({at, who owner|lucy|luke, to: addressed voices}; vec its unit
    vector or None), among the live conversations (no line for mind.focus_idle_hours: over; closed: over):
    1. those within mind.split_radius (cosine distance) of one of their lines (an owner line any, a voice's only one it
       is in) win, most alike first;
    2. else the speaker's latest one while it is fresh (its last line within journal.episode_gap_seconds; for an owner
       line only unaddressed or addressed to exactly its voices);
    3. else None, a new conversation (a group splits easily), with every live one the line's people are in as
       candidates, so the voice can ask once which it meant."""
    radius, horizon = float(lucy_monologue.setting("split_radius")), float(lucy_monologue.setting("focus_idle_hours"))*3600
    live = {c["id"]: c for c in sorted(convs.values(), key=lambda c: -c["last"])
            if not c["closed"] and line["at"]-c["last"] <= horizon}
    near = sorted(((max(_dot(vec, vecs[j]) for j in c["lines"]), c["id"]) for c in live.values()
                   if vec is not None and (line["who"] == OWNER_VOICE or line["who"] in c["people"])), reverse=True)
    near = [cid for s, cid in near if s >= 1-radius]
    if near:
        return near[0], near
    c = live.get(cur.get(line["who"]))
    if c is not None and line["at"]-c["last"] <= float(lucy_config.get("journal.episode_gap_seconds")) and \
            (line["who"] != OWNER_VOICE or not line["to"] or set(line["to"]) == c["people"]):
        return c["id"], [c["id"]]
    return None, [cid for cid, c in live.items() if (line["who"] in c["people"] if line["who"] != OWNER_VOICE
                                                     else not line["to"] or set(line["to"]) & c["people"])]


def _join(line, cid, convs, cur, i):
    c = convs[cid]
    c["lines"].append(i)
    c["last"] = max(c["last"], line["at"])
    c["people"] |= ({line["who"]} if line["who"] != OWNER_VOICE else
                    set(line["to"]) or (set(lucy_monologue.PANES.values()) if len(c["lines"]) == 1 else set()))
    cur[line["who"]] = cid
    for v in (c["people"] if line["who"] == OWNER_VOICE else ()):
        cur[v] = cid


def conversations(lines, vecs, said):
    """The online grouping of lines (oldest first, each {id, at, who, to, text, tag}; vecs their unit vectors, None: by
    time and people only; said: ({id: into} merges, {closed ids})): ({id: conversation {id, topic, people, lines
    (indexes), last, closed}}, each speaker's latest conversation). A tagged line stays where it was filed; a merge is
    Luke's word only, never similarity. A conversation's id is its first line's id."""
    merged, closed = said
    alias = lambda cid: merged.get(cid, cid)
    convs, cur = {}, {}
    for i, line in enumerate(lines):
        cid = alias(line["tag"]["id"]) if line["tag"] else None
        if cid is None:
            cid, _ = conversation_place(line, vecs[i] if vecs else None, convs, cur, vecs)
        cid = cid if cid is not None else alias(line["id"])
        if cid not in convs:
            topic = line["tag"]["topic"] if line["tag"] and line["tag"]["id"] == cid else conversation_name(line["text"])
            convs[cid] = {"id": cid, "topic": topic, "people": set(), "lines": [], "last": line["at"], "closed": cid in closed}
        _join(line, cid, convs, cur, i)
    return convs, cur


def thread_tag(refs):
    """ "#<name> · " for a line of a conversation (refs or payload "thread": {id, topic}, plane/chat.py), else ""."""
    t = refs.get("thread") if isinstance(refs, dict) else None
    return f"#{lucy_monologue.clean(str(t.get('topic') or t.get('id')), 48, False)} · " if isinstance(t, dict) and t.get("id") is not None else ""


def _ask(e):
    """The owner's line could belong to several conversations (refs ask, plane/chat.say): each with its latest line,
    so the voice asks once which; else ""."""
    ask = e.get("ask") if isinstance(e.get("ask"), list) else []
    return " "+_since_words("ask", list=" · ".join(f"#{lucy_monologue.clean(str(a.get('topic')), 48, False)}: «{lucy_monologue.clean(str(a.get('last')), 300, False)}»"
                                                    for a in ask if isinstance(a, dict))) if ask else ""
