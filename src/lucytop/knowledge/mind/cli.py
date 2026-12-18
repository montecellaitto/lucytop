"""`--ideas` and `--loops`: the owner reads, makes and revises ideas and open loops from the shell (door cli). Changing
anything is refused inside a voice's pane: a voice hands in ideas through its own tool."""
import sys
import time

import lucytop.knowledge.mind.api as ideas
import lucytop.knowledge.mind.loops as loops
import lucytop.knowledge.mind.policy as lucy_policy
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

IDEAS = ("new TEXT --about THING", "revise ID TEXT", "show ID", "sample [N]")
LOOPS = ('track ID [--when "in 2 min" | stream:NAME | words:"…"]', "done ID", "drop ID")


def add_flags(parser):
    parser.add_argument("--evidence", metavar="REF", help="With --ideas new: a visible document reference from recall")
    parser.add_argument("--ideas", nargs="*", metavar="WHAT", help="The ideas in mind, newest first; or "+" | ".join(IDEAS))
    parser.add_argument("--about", action="append", metavar="THING", help="With --ideas new: what it is about (disk:Data, app:Photos, path:~/x, "
                                                                          "person:owner, or idea:ID); may be given more than once")
    parser.add_argument("--loops", nargs="*", metavar="WHAT", help="Your open loops; or "+" | ".join(LOOPS))
    parser.add_argument("--when", metavar="CUE", help="With --loops track: what brings it back to mind ("+loops.USAGE+")")


def wanted(args):
    return getattr(args, "ideas", None) is not None or getattr(args, "loops", None) is not None


def run_cli(args, out=None):
    out = out or sys.stdout
    src = lucy_message.door("cli")
    try:
        db = lucy_store.open_db()
        try:
            if args.ideas is not None:
                return _ideas(db, args.ideas, args.about, src, out, getattr(args, "via", None), getattr(args, "evidence", None))
            return _loops(db, args.loops, args.when, src, out)
        finally:
            db.close()
    except (ideas.Refused, ValueError) as exc:
        print(f"Error: {exc}", file=out)
        return 2


def _find(db, id):
    """The idea an id, or the start of one, names."""
    id = str(id)
    got = [r[0] for r in db.execute("SELECT id FROM graph.ideas WHERE id IN (?,?) OR substr(id,1,?)=? OR substr(id,1,?)=? LIMIT 3",
                                    (id, "m:"+id, len(id), id, len(id)+2, "m:"+id))]
    if id in got or len(got) == 1:
        return id if id in got else got[0]
    raise ideas.Refused(f"more than one idea starts with {id}" if got else f"there is no idea {id}")


def _mine():
    import lucytop.plane.chat as lucy_chat
    if lucy_chat.in_voice_pane():
        raise ideas.Refused("not from a voice's pane: this is the owner's door")


def _line(r):
    flags = "".join(f" · {w}" for w, on in (("pinned", r["pinned"]), (r["state"], r["state"] != "live"), (r["commitment"], r["commitment"] != "none"),
                                            ("stale", r["stale"])) if on)
    return f"{r['id']}  {r['text']}  ({r['kind']}, {r['author']}, {round(100*r['confidence'])}% sure{flags})"


def _ideas(db, words, about, src, out, via=None, evidence=None):
    verb, rest = (words[0], words[1:]) if words else ("", [])
    if not verb or verb == "sample":
        n = int(rest[0]) if rest else 10 if verb else 20
        rows = db.execute(f"SELECT * FROM graph.ideas WHERE state='live' ORDER BY {'random()' if verb else 'created DESC, id'} LIMIT ?", (n,)).fetchall()
        print("\n".join(_line(r) for r in rows) or "no ideas yet: --ideas new \"…\" --about THING", file=out)
        return 0
    if verb == "show" and len(rest) == 1:
        return _show(db, ideas.get(db, _find(db, rest[0])), out)
    if verb == "new" and rest:
        _mine()
        refs = [{"link": {"type": "about", "to": _find(db, a.removeprefix("idea:"))}} if a.startswith("idea:") else {"ref": a} for a in about or ()]
        text = " ".join(rest)
        id = ideas.form(db, text, src=src, about=refs, source=[src], via=via, evidence=evidence,
                        kind=lucy_policy.kind_of(text), confidence=1.0)
        print(f"new idea {id}", file=out)
        return 0
    if verb == "revise" and len(rest) > 1:
        _mine()
        id = _find(db, rest[0])
        ideas.revise(db, id, " ".join(rest[1:]), src=src)
        print(f"revised {id} (revision {ideas.get(db, id)['rev']}; the earlier words are kept)", file=out)
        return 0
    raise ideas.Refused("--ideas "+" | ".join(IDEAS))


def _show(db, got, out):
    stamp = lambda at: time.strftime("%b %d %H:%M", time.localtime(at))
    print(_line(got), file=out)
    if got["words"] and got["words"] != got["text"]:
        print("in full: "+got["words"], file=out)
    print(f"about: {', '.join(got['refs']) or 'the ideas it is linked to'}\nfrom: {', '.join(s['locator'] for s in got['source'])} · formed {stamp(got['created'])}", file=out)
    for l in got["links"]:
        other = l["dst"] if l["src"] == got["id"] else l["src"]
        row = db.execute("SELECT text FROM graph.ideas WHERE id=?", (other,)).fetchone()
        print(f"{'→' if l['src'] == got['id'] else '←'} {l['type']} {other}  {row[0] if row else ''}", file=out)
    for rev, text, author, at in db.execute("SELECT rev, text, author, at FROM graph.idea_revisions WHERE idea=? AND rev<? ORDER BY rev DESC",
                                            (got["id"], got["rev"])):
        print(f"was ({rev}, {author}, {stamp(at)}): {text}", file=out)
    if got["commitment"] != "none":
        print(f"loop: {got['commitment']} · {loops.cue_text(got['cue'])}"+(f" · back to mind {stamp(got['cued'])}" if got["cued"] else ""), file=out)
    return 0


def _loops(db, words, when, src, out):
    verb, rest = (words[0], words[1:]) if words else ("", [])
    if not verb:
        for l in loops.listing(db):
            back = f" · back to mind {time.strftime('%b %d %H:%M', time.localtime(l['cued']))}" if l["cued"] else ""
            print(f"{l['id']}  {l['text']}  ({l['commitment']}, {loops.cue_text(l['cue'])}{back})", file=out)
        if not loops.listing(db):
            print("no open loops: --loops track ID --when \"in 2 min\"", file=out)
        return 0
    if verb not in ("track", "done", "drop") or len(rest) != 1:
        raise ideas.Refused("--loops "+" | ".join(LOOPS))
    _mine()
    id = _find(db, rest[0])
    cue = loops.parse(db, when) if when and verb == "track" else None
    ideas.commit(db, id, {"track": "tracked", "done": "done", "drop": "dropped"}[verb], src=src, cue=cue)
    print({"track": f"tracking {id}: back to mind {loops.cue_text(cue)}" if cue else f"tracking {id}, with no cue", "done": f"done: {id}",
           "drop": f"dropped: {id}"}[verb], file=out)
    return 0
