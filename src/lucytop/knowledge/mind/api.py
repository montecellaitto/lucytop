"""The only way to change the graph of ideas (Beta 3 M3): each call publishes one idea.* message in the caller's
transaction; when that commits, the message goes to the log and the graph is brought up to it (settle), so the caller reads
its own change. db is a store connection."""
import contextlib
import json
import secrets
import sqlite3

import lucytop.knowledge.mind.policy as lucy_policy
import lucytop.plane.store as lucy_store
import lucytop.storage.graph as lucy_graph
import lucytop.storage.message as lucy_message


class Refused(ValueError):
    """Not an idea, or not yours to change; the text says why."""


def new_id():
    return "m:"+secrets.token_hex(6)


def settle(db):
    """The graph up to everything committed so far. When the log can't be written now, the messages wait in the store and
    the next settle (the librarian's, at the latest) takes them."""
    import lucytop.storage.relay as lucy_relay
    try:
        log = lucy_relay.log_of(db)
        lucy_relay.drain(db, log)
        lucy_graph.fold(log, log.data)
    except (sqlite3.Error, OSError):
        return False
    return True


def say(db, kind, body, src, commit=True, **given):
    """Publish one change; its outbox id. commit=False: in the caller's transaction, whether it has begun or not."""
    if kind == "idea.form" and "related" not in body and src != "lucytop:carry":
        from lucytop.knowledge import ladder
        contexts = [n.removeprefix("memory:") for n in ladder.context(body.get("for"))]
        contexts = [c for c in contexts if ladder._idea(db, c, False, None)]
        if contexts:
            body = {**body, "related": contexts[:50]}   # the message contract's bound
    given.setdefault("item", "idea:"+str(body["id"] if "id" in body else body["from"] if "from" in body else body["ids"][0]))
    body = {k: v for k, v in body.items() if v is not None or k in ("half_life", "valid_to")}
    with (db if commit and not db.in_transaction else contextlib.nullcontext()):
        n = lucy_store.publish(db, kind, src.partition(":")[0], body, commit=False, src=src, **given)
        db.after(settle)
    return n


def get(db, id):
    """An idea as a dict with its links and refs, or None."""
    row = db.execute("SELECT * FROM graph.ideas WHERE id=?", (id,)).fetchone()
    if row is None:
        return None
    out = {**dict(row), **{k: json.loads(row[k]) if row[k] else None for k in lucy_graph.JSONS}}
    out["refs"] = [r[0] for r in db.execute("SELECT target FROM graph.refs WHERE idea=? ORDER BY target", (id,))]
    out["links"] = [dict(r) for r in db.execute("SELECT src, dst, type, confidence FROM graph.links WHERE (src=? OR dst=?) AND valid_to IS NULL "
                                                "ORDER BY type, src, dst", (id, id))]
    out["may_act"] = lucy_policy.may_act(out)
    return out


def _need(db, *ids):
    for id in ids:
        if db.execute("SELECT 1 FROM graph.ideas WHERE id=?", (id,)).fetchone() is None:
            raise Refused(f"there is no idea {id}")


def _evidence(ref):
    from lucytop.knowledge import recall

    if isinstance(ref, str) and 0 < len(ref) <= lucy_policy.CLAIM_CHARS and lucy_store.mask_text(ref)[0] == ref:
        try:
            with contextlib.closing(recall.open_library()) as library:
                rows = library.execute("SELECT c.id FROM docs d JOIN chunks c ON c.doc=d.id "
                                       "WHERE coalesce(nullif(d.ref,''),d.id)=? AND c.archived=0 LIMIT 1", (ref,)).fetchall()
                for hit in recall._chunks(library, [r[0] for r in rows]).values():
                    if not hit.get("hidden") and not hit.get("local_only") and hit.get("status") != recall.ARCHIVED:
                        return {"kind": "document", "locator": ref}
        except (OSError, sqlite3.Error):
            pass
    raise Refused("evidence needs a visible document reference from recall")


def form(db, claim, *, src, about, source, kind="claim", confidence=0.5, form=None, memory="episode", via=None,
         evidence=None, **more):
    """A new idea; its id. about: [{"ref": thing} | {"link": {"type", "to"}}]; source: [{"kind", "locator"}]."""
    claim = lucy_store.mask_text(" ".join(str(claim or "").split()))[0]
    about = [{"ref": a} if isinstance(a, str) else a for a in about or ()]
    source = [lucy_policy.origin(s) if isinstance(s, str) else s for s in source or ()]
    if evidence is not None:
        source.append(_evidence(evidence))
    if why := lucy_policy.refusal(claim, kind, about, source, confidence):
        raise Refused(why)
    if more.get("pinned") and not lucy_message.owns(src):
        raise Refused("only the owner pins")
    _need(db, *(a["link"]["to"] for a in about if "link" in a))
    id = new_id()
    if via is not None:
        from lucytop.knowledge import ladder
        rows, heard, _ = ladder.follow(db, via)
        parts = [r["id"] for r in rows]
        if len(set(parts)) < 2:
            raise Refused("a saved path needs two distinct ideas")
        source.extend(lucy_policy.origin(f"idea:{r['id']} log#{r['bus_last']}") for r in rows)
        source.extend(lucy_policy.origin(f"{e['voice']}:{e['ref']}") for e in heard)
        if len(source) > 50:
            raise Refused("shorten the path to fit its evidence")
        kind = "composite"
        more.update(meta={"via": parts}, related=parts, made_from=["memory:"+i for i in parts]+[e["ref"] for e in heard])
    with db if not db.in_transaction else contextlib.nullcontext():
        cause = say(db, "idea.form", {"id": id, "claim": claim, "kind": kind, "author": src, "about": about, "source": source,
                                     "confidence": float(confidence), "form": form, "memory": memory, **more}, src, commit=False)
        if via is not None:
            say(db, "idea.compose", {"id": id, "parts": parts}, "librarian:ideas", commit=False, cause=cause)
    return id


def revise(db, id, claim=None, *, src, source=(), **more):
    """New words for an idea (the old ones are kept as a revision), or new evidence for it."""
    _need(db, id)
    old = get(db, id)
    if old["author"].startswith("owner") and claim is not None and not lucy_message.owns(src):
        raise Refused("those are the owner's words: form an idea of your own that refines it")
    if claim is not None:
        claim = lucy_store.mask_text(" ".join(str(claim).split()))[0]
        if why := lucy_policy.refusal(claim, old["kind"], old["about"], old["source"], more.get("confidence", old["confidence"])):
            raise Refused(why)
        if claim == old["text"]:
            raise Refused("it says that already")
    new = [lucy_policy.origin(s) if isinstance(s, str) else s for s in source]
    say(db, "idea.revise", {"id": id, "claim": claim, "author": src, **({"source": (old["source"]+new)[-50:]} if new else {}), **more}, src)


def link(db, a, kind, b, *, src, confidence=0.5, **more):
    if kind not in lucy_policy.LINKS:
        raise Refused(f"a link is one of {', '.join(lucy_policy.LINKS)}")
    if a == b:
        raise Refused("an idea can't be linked to itself")
    _need(db, a, b)
    say(db, "idea.link", {"from": a, "type": kind, "to": b, "author": src, "confidence": float(confidence), **more}, src)


def unlink(db, a, kind, b, *, src):
    _need(db, a, b)
    say(db, "idea.unlink", {"from": a, "type": kind, "to": b, "author": src}, src)


def commit(db, id, commitment, *, src, cue=None, holder=None):
    """Hold an idea as an open loop (tracked, planned), or close it (done, dropped, none)."""
    if commitment not in lucy_policy.COMMITMENTS:
        raise Refused(f"a commitment is one of {', '.join(lucy_policy.COMMITMENTS)}")
    _need(db, id)
    if db.execute("SELECT state FROM graph.ideas WHERE id=?", (id,)).fetchone()[0] == lucy_graph.SUPERSEDED:
        raise Refused(f"{id} was replaced by a later idea: track that one")
    say(db, "idea.commit", {"id": id, "commitment": commitment, "cue": cue, "holder": holder}, src)


def compose(db, id, parts, *, src):
    _need(db, id, *parts)
    say(db, "idea.compose", {"id": id, "parts": list(parts)}, src)


def supersede(db, id, by, *, src):
    _need(db, id, by)
    say(db, "idea.supersede", {"id": id, "by": by}, src)


def pin(db, id, pinned=True, *, src, **more):
    """The owner's: a pinned idea never fades."""
    _need(db, id)
    say(db, "idea.pin", {"id": id, "pinned": bool(pinned), **more}, src)
