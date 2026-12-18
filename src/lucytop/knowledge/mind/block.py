"""What a voice hands in as ideas (Beta 3 M3; 60 §3.2): a short YAML block of changes to the graph.

    ideas:
      - new: {text: "The nightly backup slows the disk", kind: claim, about: [job:storage, link: {supports: m:…}], confidence: 0.6}
      - revise: {id: m:…, text: "…"}
      - link: {from: m:…, type: contradicts, to: m:…}
      - commit: {id: m:…, commitment: tracked, cue: {stream: storage}}

Each is taken or refused by itself, with the reason, so a voice can word it better at once. Who says it and what it answers
come from the turn, never from the block. The `ideas` tool reads it now; from M5 the end of a reply does."""
import re

import yaml

import lucytop.core.config as lucy_config
import lucytop.knowledge.mind.api as api
import lucytop.knowledge.mind.loops as loops
import lucytop.knowledge.mind.policy as lucy_policy
import lucytop.storage.graph as lucy_graph
import lucytop.storage.message as lucy_message

MOST, BYTES = 8, 16384   # changes in one block; its size
FIELDS = {"new": {"via", "evidence", "text", "kind", "about", "confidence"}, "revise": {"id", "text", "confidence"}, "link": {"from", "type", "to", "confidence"},
          "commit": {"id", "commitment", "cue"}}


def read(text):
    """The block's changes, [(verb, fields)]; api.Refused when it can't be read."""
    if len(str(text).encode()) > BYTES:
        raise api.Refused(f"the block is over {BYTES} bytes")
    body = re.sub(r"\A\s*```\w*\n|\n```\s*\Z", "", str(text or ""))
    try:
        got = yaml.safe_load(body)
    except yaml.YAMLError as exc:
        at = getattr(exc, "problem_mark", None)
        raise api.Refused(f"the block isn't YAML{f' (line {at.line+1})' if at else ''}: put each text in double quotes") from None
    got = got.get("ideas") if isinstance(got, dict) and "ideas" in got else got
    got = [got] if isinstance(got, dict) else got
    if not isinstance(got, list) or not got:
        raise api.Refused("a block is a list: ideas: [new: {…}, revise: {…}, link: {…}, commit: {…}]")
    if len(got) > MOST:
        raise api.Refused(f"{len(got)} changes; a block has at most {MOST}")
    return [next(iter(x.items())) if isinstance(x, dict) and len(x) == 1 else (None, x) for x in got]


def _id(db, value):
    id = str(value or "").strip().lstrip("#").removeprefix("memory:").removeprefix("idea:")
    if api.get(db, id) is None:
        raise api.Refused(f"there is no idea {id or '(no id)'}")
    return id


def _about(db, given):
    """About, as the graph takes it: a thing ("job:storage", {ref: …}) or a tie to an idea ({link: {supports: m:…}})."""
    out = []
    for a in given if isinstance(given, list) else [given] if given else []:
        if isinstance(a, dict) and isinstance(a.get("link"), dict) and a["link"]:
            link = a["link"]
            kind, to = (link["type"], link["to"]) if set(link) == {"type", "to"} else next(iter(link.items()))
            if kind not in lucy_policy.LINKS:
                raise api.Refused(f"a link is one of {', '.join(lucy_policy.LINKS)}")
            out.append({"link": {"type": kind, "to": _id(db, to)}})
        elif ref := str((a.get("ref") if isinstance(a, dict) else a) or "").strip():
            out.append({"link": {"type": "about", "to": _id(db, ref)}} if re.match(r"#?(?:memory:|idea:)?m:[0-9a-f]+$", ref) else {"ref": ref[:400]})
    return out


def _sure(fields, default):
    try:
        return min(1.0, max(0.0, float(fields.get("confidence", default))))
    except (TypeError, ValueError):
        raise api.Refused("confidence is a number from 0 to 1") from None


def _cue(db, given, now):
    if not given:
        return None
    if isinstance(given, dict) and len(given) == 1:
        (k, v), = given.items()
        given = f"{ {'heard': 'words'}.get(k, k)}:{v}" if k in ("stream", "words", "heard") else str(v)
    return loops.parse(db, str(given), now)


def _one(db, verb, f, src, source, now):
    if verb not in FIELDS:
        raise api.Refused(f"each change is one of {', '.join(FIELDS)} with its fields, like {{\"new\": {{\"text\": …, \"about\": […]}}}}")
    if not isinstance(f, dict) or set(f)-FIELDS[verb]:
        raise api.Refused(f"{verb} takes {', '.join(sorted(FIELDS[verb]))}")
    if verb == "new":
        text = " ".join(str(f.get("text") or "").split())
        same = db.execute("SELECT id FROM graph.ideas WHERE lower(text)=lower(?) AND state!='superseded' LIMIT 1", (text,)).fetchone()
        if same:
            raise api.Refused(f"{same[0]} says that already")
        id = api.form(db, text, src=src, via=f.get("via"), evidence=f.get("evidence"), about=_about(db, f.get("about")),
                      source=source, kind=str(f.get("kind") or ("question" if text.endswith("?") else "claim")),
                      confidence=_sure(f, lucy_config.get("memory.confidence_prior")["voice"]), half_life=float(lucy_config.get("memory.access_half_life_days")))
        return f"new {id}"
    if verb == "link":
        a, b = _id(db, f.get("from")), _id(db, f.get("to"))
        api.link(db, a, str(f.get("type")), b, src=src, confidence=_sure(f, .5))
        return f"linked {a} {f['type']} {b}"
    id = _id(db, f.get("id"))
    if verb == "revise":
        api.revise(db, id, f.get("text"), src=src, source=source, state=lucy_graph.LIVE, **({"confidence": _sure(f, .5)} if "confidence" in f else {}))
        return f"revised {id}"
    old = api.get(db, id)
    if old["commitment"] in lucy_graph.OPEN and lucy_message.owns(old["holder"] or ""):
        raise api.Refused("the owner holds that loop: tell them, they close it (--loops)")
    cue = _cue(db, f.get("cue"), now)
    api.commit(db, id, str(f.get("commitment") or "tracked"), src=src, cue=cue)
    return f"{f.get('commitment') or 'tracked'} {id}"+(f", back to mind {loops.cue_text(cue)}" if cue else "")


def take(db, text, *, src, source, now=None):
    """Apply a block for src (session:lucy): [(taken, what happened or why not)], one per change."""
    out = []
    for verb, fields in read(text):
        try:
            out.append((True, _one(db, verb, fields, src, source, now)))
        except api.Refused as exc:
            what = fields.get("text") or fields.get("id") if isinstance(fields, dict) else None
            out.append((False, f"{verb or 'a change'}{f' “{str(what)[:60]}”' if what else ''}: {exc}"))
    return out
