"""Consolidation's steps (Beta 3 M3; 57 §6), run by the pipelines twins, merge and split (config/data/pipelines.yaml) while
dreaming. Two ideas that say the same in the same words become one: the surer stays, the other is replaced by it and kept on
the log. Merging several memories under one wording, or splitting one that speaks of several things, needs words, so a task
proposes them and the owner decides (dream.accept, dream.accept_fragment); nothing here words anything. `on` is the Dreamer."""
import re

import numpy as np

import lucytop.core.config as lucy_config
import lucytop.knowledge.dream as lucy_dream
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.mind.api as ideas
import lucytop.storage.message as lucy_message
from lucytop.knowledge.pipeline import step

SRC = "librarian:consolidate"
FILLER = frozenset("a an and are as at be by for from has have in is it its of on or so that the their then there this to was were will with".split())
OPS = {lucy_dream.TASK: "coalesce", lucy_dream.FRAGMENT: "fragment"}


# One thing thought twice ----------------------------------------------------------------------------------------------

def said(text):
    """The words that carry a claim, however they are ordered: "not", numbers and names stay, so "one copy" is never "two copies"."""
    return tuple(sorted(w for w in re.findall(r"[^\W_]+", str(text).lower()) if w not in FILLER))


@step("ideas.twins", gives={"pairs": "pairs"}, most=20)
def twins(on, db, most):
    """[(the one that goes, the one that stays)] among live ideas of one kind that say the same of the same things, neither the
    other's counterpart. The owner's, a pinned one and an open loop never go."""
    seen, pairs = {}, []
    for r in db.execute("SELECT id, text, words, kind, author, confidence, pinned, commitment, local_only FROM graph.ideas WHERE state='live' AND "
                        "valid_to IS NULL AND kind NOT IN ('composite', 'episode', 'conversation') ORDER BY created, id"):
        key = (r["kind"], r["local_only"], said(r["words"] or r["text"]))
        if len(key[2]) < 2:
            continue
        a = seen.setdefault(key, r)
        if a is r:
            continue
        kept = lambda i: lucy_message.owns(i["author"]) or i["pinned"] or i["commitment"] in ("tracked", "planned")
        stay, go = (r, a) if kept(r) and not kept(a) or kept(r) == kept(a) and r["confidence"] > a["confidence"] else (a, r)
        about = lambda i: {t for (t,) in db.execute("SELECT target FROM graph.refs WHERE idea=?", (i["id"],))}
        if kept(go) or not about(go) <= about(stay) or db.execute("SELECT 1 FROM graph.links WHERE type='contradicts' AND valid_to IS NULL AND ((src=? AND dst=?) OR (src=? AND dst=?))",
                                  (go["id"], stay["id"], stay["id"], go["id"])).fetchone():
            continue
        seen[key] = stay
        pairs.append([go["id"], stay["id"]])
        if len(pairs) >= int(most) or on is not None and on.stop():
            break
    return {"pairs": pairs} if pairs else None


@step("ideas.replace", takes={"pairs": "pairs"}, gives={"said": "text"})
def replace(on, db, pairs):
    """Each first one is replaced by the second, which takes over its links."""
    n, now = 0, on.clock() if on is not None else None
    for go, stay in pairs:
        a, b = ideas.get(db, go), ideas.get(db, stay)
        if not a or not b or a["state"] != "live" or b["state"] != "live":
            continue   # done already, or changed since
        with db:
            lucy_memory._repoint(db, [go], stay, now)
            ideas.supersede(db, go, stay, src=SRC)
            lucy_memory._set_meta(db, lucy_memory.DIRTY, True)
        n += 1
    return {"said": f"{n} said twice, now once"}


# Memories that belong together, or apart ------------------------------------------------------------------------------

def _room(on, db, task):
    """True when a task may be asked now: none of its kind under way or waiting on the owner, and within dream.calls_per_hour."""
    import lucytop.plane.tasks as lucy_tasks
    names = tuple(OPS)
    return task in lucy_tasks.definitions() and \
        not db.execute("SELECT 1 FROM tasks WHERE name=? AND state IN ('queued','running','waiting')", (task,)).fetchone() and \
        not db.execute("SELECT 1 FROM actions WHERE kind='memory' AND state IN ('proposed','approved','running') AND json_extract(payload,'$.op')=?",
                       (OPS[task],)).fetchone() and \
        db.execute("SELECT COUNT(*) FROM tasks WHERE name IN (?,?) AND created>=?", (*names, on.clock()-3600)).fetchone()[0] < int(lucy_dream._cfg("calls_per_hour"))


@step("memories.alike", gives={"items": "items"})
def alike(on, db):
    """The members of one cluster that all say nearly the same, for one wording."""
    if on.engine is None or not _room(on, db, lucy_dream.TASK):
        return None
    seen = lucy_memory._meta(db, lucy_dream.SEEN, [])
    group = _group(on, db, seen)
    if not group:
        return None
    with db:
        lucy_memory._set_meta(db, lucy_dream.SEEN, (seen+[lucy_dream._key(group)])[-lucy_config.number("dream.seen_keep", lucy_dream.SEEN_KEEP):])
    rows = [lucy_memory.get(db, m) for m in group]
    return {"items": {"members": [{"id": r["id"], "text": r["text"], "form": r["form"]} for r in rows]}}


@step("memories.mixed", gives={"items": "items"})
def mixed(on, db):
    """The first active, unpinned memory (by id, from where the last look stopped) whose sentences fall into two or more groups
    (memory.splits). Each is looked at once per text (meta FRAGMENTED); stop() is checked between memories."""
    if on.embedder is None or not _room(on, db, lucy_dream.FRAGMENT):
        return None
    seen = lucy_memory._meta(db, lucy_dream.FRAGMENTED, [])
    known, looked, found = set(seen), 0, None
    for r in _long(on, db):
        key = lucy_dream._key([r["id"], r["text"]])
        if key in known:
            continue
        if looked and on.stop():
            break
        looked, on.split_after = looked+1, r["id"]
        seen = (seen+[key])[-lucy_config.number("dream.seen_keep", lucy_dream.SEEN_KEEP):]
        known.add(key)
        if groups := lucy_memory.splits(r["text"], on.embedder):
            found = {"memory": {"id": r["id"], "text": r["text"], "form": r["form"]}, "groups": groups}
            break
    if looked:
        with db:
            lucy_memory._set_meta(db, lucy_dream.FRAGMENTED, seen)
    return found and {"items": found}


@step("tasks.ask", takes={"items": "items"}, gives={"said": "text"}, task="")
def ask(on, db, items, task):
    """Queue the task that words it; its answer is a Decision."""
    import lucytop.plane.tasks as lucy_tasks
    run = lucy_tasks.queue(db, task, "dream", on.clock(), input=items)
    if run is None:
        raise RuntimeError(f"{task} has a run waiting already")
    return {"said": f"queued {run}"}


def _group(on, db, seen):
    """Members of one cluster (merge candidates first, then the rest from where the last step stopped) that are all
    pairwise at least memory.merge_similarity alike, at least memory.merge_min of them, not sent before. Only the
    dream.group_max members nearest the centroid are examined, a cluster unchanged since it was last examined is
    skipped, and stop() is checked between clusters."""
    groups = lucy_memory.clusters(db)
    noted = [c for c in lucy_memory._meta(db, lucy_memory.MERGE, []) if c in groups]
    rest = sorted(c for c in groups if c not in noted)
    on.cursor %= max(1, len(rest))
    order = noted+rest[on.cursor:]+rest[:on.cursor]
    alike, least = lucy_memory.threshold("merge_similarity"), int(lucy_config.get("memory.merge_min"))
    most = int(lucy_dream._cfg("group_max"))
    active = {r[0] for r in db.execute("SELECT id FROM memories WHERE status='active'")}
    active -= lucy_memory.summarised(db)   # doc 51: a summary and its sources stay apart, never merged again
    examined, places = 0, {c: i for i, c in enumerate(rest)}
    for cid in order:
        members = [m for m in groups[cid]["members"] if m in active]
        looked = lucy_dream._key(members)
        if len(members) < least or on.looked.get(cid) == looked:
            continue   # too small or unchanged since examined: not a unit of work
        if examined and on.stop():
            break
        examined += 1
        if cid in places:
            on.cursor = (places[cid]+1) % max(1, len(rest))
        on.looked[cid] = looked
        pairs = [(m, v) for m in members if (v := on.engine.vector(lucy_memory.PREFIX+m)) is not None]
        if len(pairs) < least:
            continue
        vecs = np.array([v for _, v in pairs], dtype=np.float32)
        near = np.argsort(-lucy_memory._dot(vecs, groups[cid]["centroid"]), kind="stable")[:most]
        vecs, names = vecs[near], [pairs[i][0] for i in near]
        sims = lucy_memory._dot(vecs, vecs.T)
        best = []
        for i in range(len(names)):
            pick = [i]
            for j in np.argsort(-sims[i], kind="stable"):
                if j != i and sims[j, pick].min() >= alike:
                    pick.append(int(j))
            if len(pick) > len(best):
                best = pick
        group = sorted(names[i] for i in best)
        if len(group) >= least and lucy_dream._key(group) not in seen:
            with db:
                lucy_memory._set_meta(db, lucy_memory.MERGE, [c for c in noted if c != cid] or None)
            return group
    return None


def _long(on, db):
    """Active, unpinned, non-index memories of at least memory.fragment_min_chars, by id from the cursor round to it
    again, PAGE rows at a time."""
    least, start = int(lucy_config.get("memory.fragment_min_chars")), on.split_after
    for after, upto in ((start, None), ("", start or None)):
        while True:
            rows = db.execute("SELECT id, text, form FROM memories WHERE status='active' AND COALESCE(pinned,0)=0 AND "
                              "COALESCE(hard,0)=0 AND form!='index' AND length(text)>=? AND id>? ORDER BY id LIMIT ?",
                              (least, after, lucy_config.number("memory.page", lucy_memory.PAGE))).fetchall()
            rows = [r for r in rows if upto is None or r["id"] <= upto]
            if not rows:
                break
            yield from rows
            after = rows[-1]["id"]
        if not start:
            return
