"""Open loops (Beta 3 M3; 57 §6, 60 §3.1): an idea held as tracked or planned, with a cue that brings it back to mind.

A cue is a time (`at`), a machine stream (`stream`: a collector job or a bus topic, `*` allowed) or words (`heard`: a line of
the owner's or a voice's that has them all). due() finds the loops whose cue came, fire() brings them back: one idea.rehydrate
that answers the idea.commit which set the cue, and a line in the librarian's stream, so both voices hear it on their next
turn. Bringing one back starts no voice (M5) and calls no model. A time comes once; a stream or words bring a loop back
again only after mind.focus_idle_hours, so a busy stream doesn't repeat it."""
import fnmatch
import json
import re
import string
import time
from datetime import datetime, timedelta

import lucytop.core.config as lucy_config
import lucytop.knowledge.mind.api as ideas
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

OPEN = "SELECT id, text, cue, cued, committed FROM graph.ideas WHERE commitment IN ('tracked','planned') AND cue IS NOT NULL AND state!='superseded'"
SRC = "librarian:loops"
UNITS = {"m": 60, "min": 60, "minute": 60, "h": 3600, "hour": 3600, "d": 86400, "day": 86400, "w": 604800, "week": 604800}
USAGE = 'a cue is "in 2 min", "tomorrow 9:00", "18:30", a date like 2026-12-20T09:00, stream:NAME or words:"…"'


def parse(db, text, now=None):
    """What --when says, as a cue; ideas.Refused when it can't be read."""
    now, text = time.time() if now is None else now, " ".join(str(text or "").split())
    head, colon, rest = text.partition(":")
    if colon and head == "stream" and rest.strip():
        return {"stream": _stream(db, rest.strip())}
    if colon and head == "words" and (words := _words(rest)):
        return {"heard": " ".join(words)}
    if m := re.fullmatch(r"in (\d+(?:\.\d+)?) ?([a-z]+?)s?", text.lower()):
        if m[2] in UNITS:
            return {"at": now+float(m[1])*UNITS[m[2]]}
    if m := re.fullmatch(r"(tomorrow)?(?:^| )?(\d{1,2}):(\d{2})|tomorrow", text.lower()):
        day = datetime.fromtimestamp(now)
        if m[2] and (int(m[2]) > 23 or int(m[3]) > 59):
            raise ideas.Refused(USAGE)
        at = day.replace(hour=int(m[2]), minute=int(m[3]), second=0, microsecond=0) if m[2] else day
        if text.lower().startswith("tomorrow") or at.timestamp() <= now:
            at += timedelta(days=1)
        return {"at": at.timestamp()}
    try:
        at = datetime.fromisoformat(text).timestamp()
    except ValueError:
        raise ideas.Refused(USAGE) from None
    if at <= now:
        raise ideas.Refused("that time has passed")
    return {"at": at}


def _stream(db, name):
    """A stream this machine has: a job the collector reads, or a topic of the bus."""
    jobs = {j for (j,) in db.execute("SELECT DISTINCT job FROM latest")}
    if name in jobs or lucy_message.kind_of(name) is not None or any(fnmatch.fnmatchcase(j, name) for j in jobs):
        return name
    near = sorted(j for j in jobs if name.lower() in j.lower() or j.lower() in name.lower())
    raise ideas.Refused(f"no stream is called {name}: name a collector job ({', '.join((near or sorted(jobs))[:8])}, …) or a bus topic")


def _words(text):
    return re.findall(r"\w+", str(text).lower())


def cue_text(cue):
    """A cue in words."""
    if not cue:
        return "no cue"
    if "at" in cue:
        return "at "+time.strftime("%b %d %H:%M", time.localtime(cue["at"]))
    return f"when {cue['stream']} moves" if "stream" in cue else f"when someone says “{cue['heard']}”"


def _moved(events):
    """The names of the streams a batch of events is about: their topics, the jobs that were read anew, what surprised."""
    out = set()
    for e in events:
        topic, p = str(e.get("topic") or ""), e.get("payload") if isinstance(e.get("payload"), dict) else {}
        out.add(topic)
        if topic.startswith("state.changed."):
            out.add(topic.removeprefix("state.changed."))
        if topic == "mind.surprise" and p.get("stream"):
            out |= {str(p["stream"]), *str(p["stream"]).split(":")[1:2]}
    return out


def _said(events):
    """Lines of the owner and the voices in a batch, as sets of words."""
    return [(e.get("at") or 0, set(_words(e["payload"].get("text")))) for e in events if isinstance(e.get("payload"), dict)
            and e.get("topic") in ("stream.owner", "stream.lucy", "stream.luke")]


def due(db, events=(), now=None):
    """[(id, claim, why, the log id of the commit that set the cue)] of the open loops whose cue came."""
    now = time.time() if now is None else now
    rows = db.execute(OPEN).fetchall()
    if not rows:
        return []
    moved, said, out = _moved(events), _said(events), []
    quiet = lucy_config.number("mind.focus_idle_hours", 8)*3600
    for id, text, cue, cued, committed in rows:
        cue = json.loads(cue)
        if "at" in cue:
            came = cued is None and cue["at"] <= now
        elif cued is not None and now-cued < quiet:
            came = False
        elif "stream" in cue:
            came = any(fnmatch.fnmatchcase(m, cue["stream"]) for m in moved)
        else:
            came = any(set(_words(cue["heard"])) <= line for _, line in said)
        if came:
            out.append((id, text, _why(cue), committed))
    return out


def _why(cue):
    return _say("time", at=time.strftime("%H:%M", time.localtime(cue["at"]))) if "at" in cue else \
        _say("stream", stream=cue["stream"]) if "stream" in cue else _say("heard", heard=cue["heard"])


def _say(key, **values):
    return string.Template(str(lucy_config.get("mind.loops."+key))).safe_substitute(values)


def fire(db, events=(), now=None):
    """Bring back each loop whose cue came; their ids. In one transaction each: the message and the line."""
    import lucytop.knowledge.monologue as lucy_monologue
    out = []
    if not due(db, events, now) or not ideas.settle(db):   # the graph not up to the log: one just brought back could look due
        return out
    for id, text, why, committed in due(db, events, now):
        with lucy_message.work(cause=f"#{committed}"), db:
            ideas.say(db, "idea.rehydrate", {"ids": [id], "cue": why, "at": time.time() if now is None else now}, SRC, commit=False)
            lucy_monologue.note(lucy_monologue.LIBRARIAN, _say("back", claim=text, why=why), db=db, now=now, writer=lucy_monologue.LIBRARIAN,
                                extra={"loop": id})
        out.append(id)
    return out


def listing(db, closed=False):
    """The loops, open ones first, the latest first."""
    rows = db.execute("SELECT id, text, commitment, cue, cued, holder, updated FROM graph.ideas WHERE commitment!='none' AND state!='superseded' "
                      "ORDER BY commitment IN ('tracked','planned') DESC, updated DESC").fetchall()
    return [{**dict(zip(("id", "text", "commitment", "cue", "cued", "holder", "updated"), r)), "cue": json.loads(r[3]) if r[3] else None}
            for r in rows if closed or r[2] in ("tracked", "planned")]
