"""What counts as an idea (Beta 3 M3; 60 §3.1): one claim, readable on its own, tied to what it is about, with where it
came from. Rules read by eye, not by a model: they refuse some good ideas, and always say why."""
import re

import lucytop.storage.message as lucy_message

CLAIM_CHARS = 400   # a claim's longest wording (config/data/schemas/messages/mind.json)
KINDS = ("claim", "question", "intent", "preference", "composite", "episode", "conversation", "know_how")
GROUPS = ("composite", "episode", "conversation")   # made of other ideas, or of lines of the log: not one claim themselves
LINKS = ("part_of", "supports", "contradicts", "predicts", "refines", "about", "similar", "answers")
COMMITMENTS = ("none", "tracked", "planned", "done", "dropped")
ACTORS = ("collector", "index")   # with the owner: whose claims may lead to an act (knowledge/grammar.py ACTORS)
WORDS = 3           # a claim says something about something
_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]*[A-Z0-9])|\s*;\s+|\n+")
_SHORT = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|approx|no|Mr|Ms|Dr|St|a\.m|p\.m)|\b[A-Z])\.$")
_BARE = re.compile(r"\b(?:node|idea|memory|episode|entity|event|job|process|m)[:#]\s*[0-9a-f]{3,}\b|(?<![\w.])#\d+\b|\b[0-9a-f]{12,}\b|\bpids?\s*[:#]?\s*\d+", re.I)

_LEANS = re.compile(r"(?:(?:it|its|they|their|he|she|and|but|which|so(?! far))\b|(?:this|that|these|those) (?:is|are|was|were|will|would|can|means?|does|do|did|has|have|had)\b)", re.I)


def claims(text):
    """The claims of a text, each in its own words."""
    out = []
    for part in _END.split(str(text)):
        part = " ".join((part or "").split()).lstrip("-*•· ")
        if not part:
            continue
        if out and (_SHORT.search(out[-1]) or len(part.split()) < WORDS):   # an abbreviation's dot; a trailing scrap
            out[-1] += " "+part
        else:
            out.append(part)
    return out


def single(text):
    text = str(text)
    return len(text) <= CLAIM_CHARS and len(claims(text)) <= 1


def short(text, most=CLAIM_CHARS):
    """The first claim, to stand for a longer text."""
    first = (claims(text) or [" ".join(str(text).split())])[0]
    return first if len(first) <= most else first[:most-1].rstrip()+"…"


def unreadable(text):
    """Why a person could not read this claim by itself, or None."""
    if len(text) > CLAIM_CHARS:
        return f"it is {len(text)} characters long; a claim has at most {CLAIM_CHARS}"
    if len(re.findall(r"[^\W\d_]{2,}", text)) < WORDS:
        return "it doesn't say anything yet: write it as a sentence"
    if hit := _BARE.search(text):
        return f"'{hit.group(0)}' means nothing by itself: name the thing in words, and put the id in what it is about"
    if hit := _LEANS.match(text):
        return f"it starts with '{hit.group(0)}', which leans on something said before: name what it is about"
    return None


def refusal(claim, kind="claim", about=(), source=(), confidence=0.5):
    """Why this is not an idea, or None."""
    claim = str(claim or "").strip()
    if not claim:
        return "an idea needs its claim"
    if kind not in KINDS:
        return f"kind is one of {', '.join(KINDS)}"
    if not about:
        return "an idea needs something it is about: a thing, or a link to another idea"
    if not source:
        return "an idea needs its source: where it came from"
    if not 0 <= float(confidence) <= 1:
        return "confidence is between 0 and 1"
    if kind not in GROUPS and len(found := claims(claim)) > 1:
        return f"it makes {len(found)} claims: one idea each, then group them (“{found[0][:60]}” · “{found[1][:60]}”)"
    return unreadable(claim)


def may_act(idea):
    """True when an idea may lead to an act: a claim that still holds, said by the owner or read off the machine. Worked out
    from where it came from each time; never stored, and never from how sure it is."""
    author = str(idea["author"])
    return idea["kind"] == "claim" and idea["state"] == "live" and not idea["stale"] and idea["valid_to"] is None and \
        (lucy_message.owns(author) or author.partition(":")[0] in ACTORS)


def kind_of(text, form=None, preference=False):
    """The kind of a remembered text."""
    if form == "snapshot":
        return "episode"
    if form == "index" or not single(text):
        return "composite"
    if text.rstrip().endswith("?"):
        return "question"
    return "preference" if preference else "claim"


def anchor(text, about=None, sources=(), author=""):
    """What a remembered text is about: what it says it is, else the first thing it names, else what it was made from, else
    who said it."""
    if about:
        return [{"ref": str(about)[:CLAIM_CHARS]}]
    if hit := re.search(r"(?<![\w/~])~?/[\w.@+-]+(?:/[\w.@+-]+)+", text):
        return [{"ref": "path:"+hit.group(0)[:300]}]
    for s in sources:
        if ":" in str(s) and not str(s).startswith(("seed:", "task:")):
            return [{"ref": str(s)[:CLAIM_CHARS]}]
    return [{"ref": "person:"+(author.partition(":")[0] if author.startswith("owner") else author.rpartition(":")[2] or "lucytop")}]


def origin(locator):
    """A source of a memory ("owner", "journal:12", a path) as {kind, locator}."""
    locator = str(locator)[:CLAIM_CHARS]
    head, colon, _ = locator.partition(":")
    return {"kind": "path" if locator.startswith(("/", "~")) else head if colon else "who", "locator": locator}
