"""Dreaming tidies the Stacks (plan 42 T9): the librarian's idle-time steps over the Stacks, run by knowledge/dream.py
between interruptible steps, each at most once per dream().

- stacks_index: `<kind>/_index.md` per stack, a list of its pages, no model call; rewritten only when it would change.
- stacks_merge: two pages at least `stacks.tidy.dup_similar` alike (fast-space cosine) become a `stack_merge` proposal:
  a `stack` draft (Decisions) folding one into the other, never an automatic merge.
- stacks_gist (mind → memory): a page that entered attention (an assembled turn context, note_attention) in
  `stacks.gist.min_episodes` distinct episodes on `min_days` distinct days within `window_days` gets one short gist
  memory, extractive (no model call), admitted through the auto gate or a `memory` Decision, never directly; a page
  change makes its gist stale. A page no cloud model may see gets a local-only gist.
- stacks_cohere: a page that entered attention recently, which a newer memory or page overlaps
  (`stacks.cohere.overlap`), is queued for the `stacks_refresh` task (the cloud boundary on its route; the task's novelty
  gate and daily budget). Its answer (accept) is applied as one librarian commit to a page a voice or the librarian wrote;
  an owner page, `instructions/`, a shrink past `stacks.cohere.max_shrink` becomes a `stack` draft; changed fixed text,
  front matter or a stale page drops it.
- stacks_concepts: the concept nodes the reflect and labels tasks made become `concepts/<slug>.md` pages citing the same
  existing ids (examples, analogies, a statements block: hypotheses).
- stacks_sets: a strong memory cluster is proposed as a set: a `stack` draft for the owner, never a set made here.

Every write is authored `librarian`, committed (stackgit; refused without git), counts against `stacks.writes_per_hour`
(stacks.spend), journaled and narrated (stack.write, spoken as the Librarian) and revertable (revert(): the page as it
was before the librarian's newest commit, through an owner door). Nothing runs (blocked()) while F12 pauses, with
`stacks.tidy.enabled` or `stacks.autonomous` off, or without git; the Dreamer stops between units when the owner is back.
"""
import hashlib
import json
import os
import re
import time
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.knowledge.memory as lucy_memory
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.journal as lucy_journal
import lucytop.plane.pause as lucy_pause
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

AUTHOR = "librarian"
TASK = "stacks_refresh"
INDEX = "_index"                 # <kind>/_index.md: the stack's index page
ATTENTION = "stacks.attention"   # state meta {page path: [[at, episode], ...]}: when a page entered a turn's context
GISTS = "stacks.gists"           # state meta {page path: {sha, at, memory | action}}: the page's gist and its version
MERGED = "stacks.merged"         # state meta [pair keys]: duplicate pairs already proposed
CONCEPTS = "stacks.concepts"     # state meta {node id: signature}: concept nodes written as pages
SETS = "stacks.sets"             # state meta [cluster keys]: clusters already proposed as sets
TODAY = "stacks.tidy.today"      # state meta {day, merges, sets, cohere}: the per-day counts
CURSOR = "stacks.tidy.cursor"    # state meta: where the duplicate scan goes on from
# Floors and caps in code (config may lower, never exceed): pages one dream looks at, gists per dream, per-day counts
CAPS = {"pages_per_dream": 200, "gist_per_dream": 10, "merges_per_day": 20, "sets_per_day": 20, "cohere_per_day": 50,
        "concepts_per_dream": 3}
MIN_INTERVAL_FLOOR = 1.0         # hours: stacks.cohere.min_interval never below
KEEP_EPISODES, KEEP_PAGES, KEEP_KEYS = 50, 2000, 500
RELATED_MAX, RELATED_CHARS = 5, 1200
EXAMPLE_RELS = ("about", "example_of", "supports", "derived_from")


class Skipped(Exception):
    """A tidy unit that is not done now (the reason is the message)."""


class HandEdited(lucy_stacks.Refused):
    """The page held an uncommitted hand edit (the owner's $EDITOR): it was committed as the owner's, and the librarian
    does not write over it (a draft instead, where there is one)."""


def _cfg(key, default):
    return lucy_config.get("stacks."+key, default)


def _num(key, default, cap=None):
    value = float(lucy_config.number("stacks."+key, default))
    return min(value, cap) if cap is not None else value


def _meta(db, key, default):
    return lucy_memory._meta(db, key, default)


def _set(db, key, value):
    with db:
        lucy_memory._set_meta(db, key, value)


def _day(now):
    return time.strftime("%Y-%m-%d", time.localtime(now))


def _count(db, what, now, cap):
    """True (and counted) while today's count of what stays under cap."""
    got = _meta(db, TODAY, {}) or {}
    if got.get("day") != _day(now):
        got = {"day": _day(now)}
    if int(got.get(what, 0)) >= cap:
        return False
    got[what] = int(got.get(what, 0))+1
    _set(db, TODAY, got)
    return True


def _key(*parts):
    return hashlib.sha256("\n".join(sorted(map(str, parts))).encode()).hexdigest()[:16]


def blocked(db) -> str | None:
    """Why no tidy step may write now, else None: stacks.tidy.enabled or stacks.autonomous off, F12 (an unreadable
    pause flag counts as paused), or no git (no revert path)."""
    if _cfg("tidy.enabled", True) is not True:
        return "tidy off (stacks.tidy.enabled)"
    if _cfg("autonomous", True) is not True:
        return "autonomous Stacks writes off (stacks.autonomous)"
    try:
        if lucy_pause.blocks(db, "task"):
            return "paused"
    except Exception:
        return "paused"
    import lucytop.knowledge.stackgit as lucy_stackgit
    if not lucy_stackgit.available():
        return lucy_stacks.NO_GIT
    return None


# Pages ---------------------------------------------------------------------------------------------------------------

def pages(most=None, stop=None):
    """[(path, Page)] of the active pages (no archive/, no index page), kind by kind in config order, symlinks and dot
    names never followed, at most stacks.index.max_pages; stop() (checked between pages) ends the read early: None."""
    most = int(most if most is not None else lucy_config.number("stacks.index.max_pages", 20000))
    root, out = lucy_stacks.folder(), []
    for kind in lucy_stacks.kinds():
        top = root/kind
        if not top.is_dir() or top.is_symlink():
            continue
        for here, dirs, files in os.walk(top, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not os.path.islink(os.path.join(here, d)))
            for name in sorted(files):
                if not name.endswith(".md") or name.startswith(".") or name == INDEX+".md":
                    continue
                if stop is not None and stop():
                    return None
                rel = Path(here, name).relative_to(root).as_posix()
                try:
                    out.append((rel, lucy_stacks.read(rel)))
                except (OSError, lucy_stacks.Refused):
                    continue
                if len(out) >= most:
                    return out
    return out


def _updated(page):
    """The page's last change (front matter updated.at) as seconds, else 0."""
    stamp = page.meta.get("updated") if isinstance(page.meta.get("updated"), dict) else {}
    try:
        import datetime
        return datetime.datetime.strptime(str(stamp.get("at")), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _title(rel, page):
    title = page.meta.get("title")
    return title.strip() if isinstance(title, str) and title.strip() else Path(rel).stem


def _commit_of(rel):
    import lucytop.knowledge.stackgit as lucy_stackgit
    got = lucy_stackgit.log(rel, 1)
    return got[0].sha if got else None


def keep_hand_edit(rel):
    """Commit an uncommitted hand edit of the page (or a page written by hand and never committed) as the owner's, the
    way stackgit.revert keeps one, so no librarian write ever loses it. Returns the commit id, or None when the page is
    clean or missing."""
    import lucytop.knowledge.stackgit as lucy_stackgit
    root, parts = lucy_stacks._confined(rel)
    if not os.path.lexists(root.joinpath(*parts)) or not lucy_stackgit.available():
        return None
    path = "/".join(parts)
    with lucy_stacks.locked(root), lucy_stackgit.locked(root):
        lucy_stackgit._ensure(root)
        return lucy_stackgit._commit(root, [path], lucy_stacks.OWNER, f"keep the hand edit to {path[:-3]} before a librarian write")


def write(db, rel, body, meta, why, *, base=None, now=None):
    """One librarian write: a hand edit on disk is first committed as the owner's and then never written over
    (HandEdited); the hourly budget (refunded when the write fails), stacks.write (masked, committed), then
    the journal line and the bus act (stack.write, spoken as the Librarian) with the commit before and after, so one
    owner key puts it back (revert). Returns the new commit id."""
    import lucytop.knowledge.grammar as lucy_grammar
    now = time.time() if now is None else now
    if keep_hand_edit(rel):
        raise HandEdited(f"{rel}: the owner's hand edit was kept (committed); the librarian does not write over it")
    if not lucy_stacks.spend(now, db):
        raise Skipped(f"too many Stacks writes this hour (stacks.writes_per_hour {lucy_stacks.writes_limit()})")
    try:
        before = _commit_of(rel) if base else None
        lucy_stacks.write(rel, body, meta, author=AUTHOR, base=base, why=why)
    except BaseException:
        lucy_stacks.refund(now, db)
        raise
    rev = _commit_of(rel)
    ref = lucy_stacks.ref(rel)
    record = {"by": "Librarian", "voice": AUTHOR, "ref": ref, "kind": ref.split("/")[0], "why": why, "own": "",
              "rev": rev, "before": before}
    with db:
        lucy_journal.record_now(db, "librarian", "action", lucy_grammar.say("stack.write", record),
                                refs={"stack": ref, "act": "stack.write", "by": AUTHOR, "rev": rev, "before": before})
        lucy_store.publish(db, "stack.write", AUTHOR, record, commit=False)
    return rev


def revert(rel, *, by):
    """The one-key revert of the librarian's newest change to a page: back to the commit before it, exactly, as a new
    owner commit (stackgit.revert, an owner door only). Refused when the newest commit is not the librarian's."""
    import lucytop.knowledge.stackgit as lucy_stackgit
    entries = lucy_stackgit.log(rel, 2)
    if not entries or entries[0].author != AUTHOR:
        raise lucy_stacks.Refused(f"{rel}: its newest change is not the librarian's")
    if len(entries) < 2:
        raise lucy_stacks.Refused(f"{rel}: the librarian made it; archive it instead")
    return lucy_stackgit.revert(rel, entries[1].sha, by=by)


MERGE_WHY = re.compile(r"stack_merge: (\S+) duplicates (\S+) \(")   # duplicates()'s why: the folded page, then the kept one


def folded(why, target):
    """The page an approved stack_merge draft folded into target (kind/slug.md), or None: the why duplicates() wrote,
    naming target as the page kept."""
    got = MERGE_WHY.match(str(why or ""))
    if not got:
        return None
    try:
        fold, keep = lucy_stacks.ref(got.group(1)), lucy_stacks.ref(got.group(2))
    except lucy_stacks.Refused:
        return None
    return fold+".md" if keep == lucy_stacks.ref(target) and fold != keep and not fold.startswith(lucy_stacks.ARCHIVE+"/") else None


def archive_folded(fold, keep, draft_id, door):
    """After the owner approved a stack_merge draft (an owner door): the folded page is put away as the owner's
    archive (a move, never a delete), journaled and published (stack.archive). Returns the archived path."""
    import lucytop.knowledge.grammar as lucy_grammar
    import lucytop.knowledge.selfmod as lucy_selfmod
    if door not in lucy_selfmod.OWNER_DOORS+("lazy",):   # lazy: the owner approving at the Lazy Terminal
        raise lucy_stacks.Refused(f"only the owner archives a folded page, not {door!r}")
    dest = lucy_stacks.archive(fold, author=lucy_stacks.OWNER,
                               why=f"folded into {lucy_stacks.ref(keep)} (approved draft {draft_id})")
    ref, to = lucy_stacks.ref(fold), lucy_stacks.ref(dest)
    record = {"by": "You", "voice": lucy_stacks.OWNER, "ref": ref, "kind": ref.split("/")[0], "to": to, "own": "",
              "why": f"folded into {lucy_stacks.ref(keep)}"}
    with lucy_store.connect() as db:
        with db:
            lucy_journal.record_now(db, "control" if door == "control" else "user", "action",
                                    lucy_grammar.say("stack.archive", record),
                                    refs={"stack": ref, "act": "stack.archive", "by": lucy_stacks.OWNER, "door": door,
                                          "draft": draft_id})
            lucy_store.publish(db, "stack.archive", lucy_stacks.OWNER, record, commit=False, src=lucy_message.speaker(door))
    return dest


def _draft(target, text, why, run=None):
    import lucytop.lucy.drafts as lucy_drafts
    return lucy_drafts.create("stack", target, text, why, source=AUTHOR, run=run).id


# stacks_index ----------------------------------------------------------------------------------------------------------

def index(db, stop, now=None):
    """Rewrite each stack's _index.md (not an owner-only kind, not one the owner took over) when its page list
    changed; stop() between kinds. A result line, or None."""
    if not _cfg("tidy.index_pages", True) or blocked(db):
        return None
    by_kind, got = {}, pages(stop=stop)
    if got is None:
        return None
    for rel, page in got:
        by_kind.setdefault(rel.split("/")[0], []).append((rel, page))
    done = []
    for kind in lucy_stacks.kinds():
        if kind in lucy_stacks.OWNER_KINDS or not by_kind.get(kind):
            continue
        if stop() or blocked(db):
            break
        rel = f"{kind}/{INDEX}.md"
        lines = sorted((_title(r, p), Path(r).relative_to(kind).as_posix()) for r, p in by_kind[kind])
        body = f"# {kind.capitalize()}\n\n" + "\n".join(f"- [{t.replace(']', ')')}]({path})" for t, path in lines) + "\n"
        try:
            old = lucy_stacks.read(rel)
        except FileNotFoundError:
            old = None
        except lucy_stacks.Refused:
            continue
        if old is not None and (lucy_stacks.owners(old) or old.body.strip() == body.strip()):
            continue
        try:
            write(db, rel, body, {"title": f"{kind} index", "tags": ["index"]}, f"index {kind}",
                  base=old.sha if old else "", now=now)
        except Skipped:
            break
        except lucy_stacks.Refused:
            continue   # (e.g. titles that read like a log): that kind keeps its old index
        done.append(kind)
    return f"indexed {', '.join(done)}" if done else None


# stacks_merge ----------------------------------------------------------------------------------------------------------

def page_vectors(engine, kdb=None):
    """{page path: unit fast-space vector} of the active pages the library holds (mean of their chunks' engine rows)."""
    import numpy as np
    import lucytop.knowledge.library as lucy_library
    import lucytop.knowledge.recall as lucy_recall
    if engine is None:
        return {}
    own = kdb is None
    kdb = lucy_library.connect() if own else kdb
    try:
        rows = kdb.execute("SELECT d.ref, c.id, c.hash FROM chunks c JOIN docs d ON d.id=c.doc WHERE d.kind=? AND "
                           "c.archived=0", (lucy_stacks.HIT_KIND,)).fetchall()
    finally:
        if own:
            kdb.close()
    sums = {}
    for ref, chunk, digest in rows:
        if not ref or ref.startswith(lucy_stacks.ARCHIVE+"/") or Path(ref).stem == INDEX:
            continue
        vec = engine.vector(lucy_recall.engine_id(chunk, digest))
        if vec is not None:
            sums[ref] = sums.get(ref, 0)+vec
    out = {}
    for ref, vec in sums.items():
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            out[ref] = vec/norm
    return out


def duplicates(db, stop, vectors, now=None):
    """Propose one stack_merge per duplicate pair (at least stacks.tidy.dup_similar alike), at most
    stacks.tidy.merges_per_day a day, each pair once: a stack draft folding the shorter page into the longer. Never
    merges. Pages no cloud model may see are left out (a draft's text shows in Decisions). A result line, or None."""
    import numpy as np
    now = time.time() if now is None else now
    if blocked(db) or not vectors:
        return None
    alike = float(_num("tidy.dup_similar", 0.92))
    most = int(_num("tidy.pages_per_dream", 20, CAPS["pages_per_dream"]))
    per_day = int(_num("tidy.merges_per_day", 3, CAPS["merges_per_day"]))
    refs = sorted(r for r in vectors if lucy_stacks.cloud_ok(r))
    if len(refs) < 2:
        return None
    seen = list(_meta(db, MERGED, []) or [])
    start = int(_meta(db, CURSOR, 0) or 0) % len(refs)
    look = (refs[start:]+refs[:start])[:most]
    mat = np.array([vectors[r] for r in refs], dtype=np.float32)
    made = []
    for i, ref in enumerate(look):
        if i and stop():
            break
        _set(db, CURSOR, (start+i+1) % len(refs))
        sims = mat @ np.asarray(vectors[ref], dtype=np.float32)
        for j in np.argsort(-sims, kind="stable"):
            if sims[j] < alike:
                break
            other = refs[int(j)]
            if other == ref:
                continue
            pair = _key(ref, other)
            if pair in seen:
                continue
            try:
                a, b = lucy_stacks.read(ref), lucy_stacks.read(other)
            except (OSError, lucy_stacks.Refused):
                continue
            keep, fold = ((ref, a), (other, b)) if len(a.body) >= len(b.body) else ((other, b), (ref, a))
            if not _count(db, "merges", now, per_day):
                return f"proposed {len(made)} merges" if made else None
            text = (keep[1].body.rstrip("\n")+f"\n\n## Merged from {_title(*fold)}\n\n"+fold[1].body.strip()+"\n")
            why = (f"stack_merge: {lucy_stacks.ref(fold[0])} duplicates {lucy_stacks.ref(keep[0])} (similarity "
                   f"{float(sims[j]):.2f}); approving folds it in, then archive {lucy_stacks.ref(fold[0])}")
            try:
                made.append(_draft(lucy_stacks.ref(keep[0]), text, why))
            except ValueError:
                continue   # (e.g. too many open drafts): proposed again another day
            seen = (seen+[pair])[-KEEP_KEYS:]
            _set(db, MERGED, seen)
    return f"proposed {len(made)} merges" if made else None


# stacks_gist and the attention record ----------------------------------------------------------------------------------

def note_attention(db, voice, placed, now=None):
    """Record that these pages (the Relevant pages that went into a turn's assembled context: the librarian's context
    answer) entered attention: one [at, episode] per page, the episode the voice's open journal episode (else a half
    hour of that voice). Bounded per page and in all. Never raises."""
    now = time.time() if now is None else now
    try:
        refs = [p.get("ref") for p in placed or () if isinstance(p, dict) and isinstance(p.get("ref"), str)]
        if not refs:
            return
        row = db.execute("SELECT id FROM episodes WHERE ended IS NULL AND source='lucy-claude' ORDER BY started DESC "
                         "LIMIT 1").fetchone()
        episode = row[0] if row else f"{voice}:{int(now//1800)}"
        got = _meta(db, ATTENTION, {}) or {}
        cut = now-CAPS_WINDOW_DAYS*86400
        for ref in refs:
            seen = [e for e in got.get(ref, []) if isinstance(e, list) and len(e) == 2 and e[0] >= cut]
            if not any(e[1] == episode for e in seen):
                seen.append([now, episode])
            got[ref] = seen[-KEEP_EPISODES:]
        if len(got) > KEEP_PAGES:
            got = dict(sorted(got.items(), key=lambda kv: max(e[0] for e in kv[1]) if kv[1] else 0)[-KEEP_PAGES:])
        lucy_memory._set_meta(db, ATTENTION, got)   # inside the journal writer's batch transaction
    except Exception as exc:   # never fails the journal's batch; said once in the log
        import logging
        logging.getLogger(__name__).warning("Stacks attention not recorded: %s: %s", type(exc).__name__, exc)


CAPS_WINDOW_DAYS = 365   # the attention record keeps a year at most, whatever stacks.gist.window_days says


def _used(entries, now):
    """(distinct episodes, distinct days) of a page's attention entries within stacks.gist.window_days."""
    cut = now-float(_num("gist.window_days", 30, CAPS_WINDOW_DAYS))*86400
    recent = [e for e in entries if isinstance(e, list) and len(e) == 2 and e[0] >= cut]
    return len({e[1] for e in recent}), len({_day(e[0]) for e in recent})


def gist_text(rel, page, most):
    """The gist: the page's title and lead (its first paragraphs, no headings, fences or references), cut to most
    characters, then a reference back to the page for detail."""
    pointer = f" [[stack:{page.meta['id']}]]" if isinstance(page.meta.get("id"), str) else f" (stack:{rel})"
    lead, fence = [], False
    for line in page.body.splitlines():
        s = line.strip()
        if s.startswith("```"):
            fence = not fence
            continue
        if fence or not s or s.startswith("#") or s.startswith("[["):
            continue
        lead.append(s.lstrip("-* ").strip())
        if sum(map(len, lead)) > most:
            break
    text = re.sub(r"\s+", " ", f"{_title(rel, page)}: {' '.join(lead)}").strip()
    room = max(20, most-len(pointer))
    if len(text) > room:
        text = text[:room-1].rstrip()+"…"
    return text+pointer


def gist(db, stop, now=None):
    """Gist the pages used enough (stacks.gist.*) that have no gist of their current version, at most
    stacks.gist.per_dream: the auto gate ("small") keeps it as an automatic memory, else it is a memory Decision. Never
    a memory written directly. A result line, or None."""
    now = time.time() if now is None else now
    if blocked(db):
        return None
    episodes, days = int(_num("gist.min_episodes", 3)), int(_num("gist.min_days", 3))
    most = int(_num("gist.max_chars", 400))
    room = int(_num("gist.per_dream", 2, CAPS["gist_per_dream"]))
    attention, gists, made = _meta(db, ATTENTION, {}) or {}, _meta(db, GISTS, {}) or {}, []
    for rel in sorted(attention):
        if len(made) >= room or (made and stop()):
            break
        n, d = _used(attention[rel], now)
        if n < max(1, episodes) or d < max(1, days):
            continue
        try:
            page = lucy_stacks.read(rel)
        except (OSError, lucy_stacks.Refused):
            continue
        if (gists.get(rel) or {}).get("sha") == page.sha:
            continue   # its gist is of this version (a page change makes it stale)
        text = gist_text(rel, page, most)
        local = not lucy_stacks.cloud_ok(rel)
        sources = [f"doc:stacks/{rel}", f"stack:{rel}"]
        record = {"sha": page.sha, "at": now}
        small = lucy_memory.auto_verdict(db, text, None, now) == "small"
        if local and not small:   # a Decision's text can be rendered to a voice: a local page's gist is small or none
            gists[rel] = {**record, "skipped": "local"}
            _set(db, GISTS, gists)
            continue
        if small:
            try:
                record["memory"] = lucy_memory.auto_write(db, text, "small", sources=sources, now=now, local_only=local)
            except ValueError:
                pass
        if "memory" not in record:
            import lucytop.plane.actions as lucy_actions
            record["action"] = lucy_actions.propose(
                db, "memory", f"remember the gist of {lucy_stacks.ref(rel)}"[:120], "safe", AUTHOR,
                {"op": "add", "text": text, "form": "episode", "links": [], "sources": sources,
                 **({"local_only": True} if local else {})},
                ttl=float(lucy_config.get("memory.ask_ttl_hours"))*3600)
        gists[rel] = record
        _set(db, GISTS, gists)
        with db:
            lucy_store.publish(db, "stack.gist", AUTHOR, {"by": "Librarian", "ref": lucy_stacks.ref(rel),
                                                          **{k: v for k, v in record.items() if k in ("memory", "action")}},
                               commit=False)
        made.append(rel)
    return f"gist of {', '.join(made)}" if made else None


# stacks_cohere (task stacks_refresh) ---------------------------------------------------------------------------------

def _routes():
    import lucytop.llm.gateway as lucy_gateway
    d = __import__("lucytop.plane.tasks", fromlist=["definitions"]).definitions().get(TASK) or {}
    try:
        return [p for p, _ in lucy_gateway.route(d.get("profile"))]
    except Exception:
        return []


def _related(db, rel, page, vectors, engine, routes):
    """[{ref, text}] of the memories and pages newer than the page that overlap it (stacks.cohere.overlap), each one
    the route may carry; the page's own gists left out."""
    import numpy as np
    vec = vectors.get(rel)
    if vec is None:
        return []
    overlap, since, out = float(_num("cohere.overlap", 0.8)), _updated(page), []
    if engine is not None:
        for eid, score in engine.search(vec, RELATED_MAX*3, mask={"kinds": [lucy_memory.KIND], "since": since}):
            if score < overlap or not str(eid).startswith(lucy_memory.PREFIX):
                continue
            row = lucy_memory.get(db, str(eid)[len(lucy_memory.PREFIX):])
            if row is None or row["status"] != "active" or row["created"] <= since:
                continue
            sources = json.loads(row["sources"]) if isinstance(row["sources"], str) else (row["sources"] or [])
            if any(isinstance(s, str) and s.endswith(rel) for s in sources):
                continue   # its own gist
            item = {"kind": "memory", "hints": row["hints"], "sources": sources}
            if lucy_stacks.cloud_ok(item, route=routes):
                out.append({"ref": f"memory:{row['id']}", "text": str(row["text"])[:RELATED_CHARS]})
    for other, ovec in vectors.items():
        if other == rel or len(out) >= RELATED_MAX:
            continue
        if float(np.dot(np.asarray(vec), np.asarray(ovec))) < overlap or not lucy_stacks.cloud_ok(other, route=routes):
            continue
        try:
            o = lucy_stacks.read(other)
        except (OSError, lucy_stacks.Refused):
            continue
        if _updated(o) > since:
            out.append({"ref": f"stack:{other}", "text": o.body[:RELATED_CHARS]})
    return out[:RELATED_MAX]


def cohere(db, stop, vectors, engine=None, now=None):
    """Queue one stacks_refresh run for the first page that entered attention within stacks.gist.window_days, was not
    revised within stacks.cohere.min_interval hours, and that newer items overlap; at most stacks.cohere.per_day a
    day, one run at a time. A page the task's route may not carry (a kept-local kind unless every route is loopback) is skipped;
    one it may carry only locally goes with the local-only mark (the gateway then refuses any cloud fallback)."""
    import lucytop.plane.tasks as lucy_tasks
    now = time.time() if now is None else now
    if blocked(db) or not vectors or TASK not in lucy_tasks.definitions():
        return None
    if db.execute("SELECT 1 FROM tasks WHERE name=? AND state IN ('queued','running','waiting')", (TASK,)).fetchone():
        return None
    gap = max(MIN_INTERVAL_FLOOR, float(_num("cohere.min_interval", 24)))*3600
    per_day = int(_num("cohere.per_day", 6, CAPS["cohere_per_day"]))
    attention, routes = _meta(db, ATTENTION, {}) or {}, _routes()
    for i, rel in enumerate(sorted(attention)):
        if i and stop():
            break
        if _used(attention[rel], now)[0] < 1:
            continue
        try:
            page = lucy_stacks.read(rel)
        except (OSError, lucy_stacks.Refused):
            continue
        if now-_updated(page) < gap or not lucy_stacks.cloud_ok(rel, page.meta, route=routes):
            continue
        related = _related(db, rel, page, vectors, engine, routes)
        if not related:
            continue
        if not _count(db, "cohere", now, per_day):
            return None
        local = not lucy_stacks.cloud_ok(rel, page.meta)
        body = (lucy_stacks.LOCAL_MARK+"\n" if local else "")+page.body
        run = lucy_tasks.queue(db, TASK, "dream", now,
                               input={"page": {"path": rel, "title": _title(rel, page), "body": body}, "related": related},
                               meta={"path": rel, "sha": page.sha, "local": local})
        return f"queued {run} (cohere {lucy_stacks.ref(rel)})" if run else None
    return None


def accept(db, run, body, got):
    """The task runner's handler for a valid stacks_refresh answer. Dropped (a reason): Stacks tidy blocked now, the
    page changed since, an empty body or one with front matter, or a change to fixed text. A page a voice or the
    librarian wrote gets one librarian commit (body["applied"]: the commit); an owner page, instructions/, or a shrink
    past stacks.cohere.max_shrink becomes a stack draft (body["drafted"]); a local-only page's draft is dropped
    instead (a draft's text shows in Decisions)."""
    meta = (run.get("input") or {}).get("meta") or {}
    rel, sha = meta.get("path"), meta.get("sha")
    if not isinstance(rel, str) or not rel:
        return "the run carries no page"
    if (why := blocked(db)):
        return why
    try:
        page = lucy_stacks.read(rel)
    except (OSError, lucy_stacks.Refused) as exc:
        return f"page unreadable: {exc}"
    if page.sha != sha:
        return "stale: the page changed since the run was queued"
    new = str(body.get("body") or "").replace(lucy_stacks.LOCAL_FENCE, "").replace(lucy_stacks.LOCAL_FENCE_ASCII, "")
    new = lucy_store.mask_text(new)[0].strip("\n")
    if not new.strip() or new.lstrip().startswith("---"):
        return "no body, or a body with front matter (id, kind and author are never the model's)"
    if lucy_stacks.fixed_spans(page.body) != lucy_stacks.fixed_spans(new) or page.meta.get("fixed") is True:
        return "fixed text changed: dropped (fixed bytes stay identical)"
    summary = " ".join(str(body.get("summary") or "revised").split())[:200]
    why = f"cohere: {summary}"
    share = max(0.0, min(1.0, float(_num("cohere.max_shrink", 0.5))))
    old_len, new_len = len(page.body.strip()), len(new.strip())
    shrinks = old_len and new_len < old_len*(1-share)
    kind = rel.split("/")[0]
    if lucy_stacks.owners(page) or kind in lucy_stacks.OWNER_KINDS or shrinks:
        if meta.get("local"):
            return "a local-only page's revision would be a draft: dropped"
        try:
            body["drafted"] = _draft(lucy_stacks.ref(rel), new+"\n", why, run=run.get("id"))
        except ValueError as exc:
            return str(exc)
        return None
    try:
        body["applied"] = write(db, rel, new+"\n", {}, why, base=page.sha)
    except HandEdited as exc:   # the hand edit is the owner's now: the revision is a draft against it, never over it
        if meta.get("local"):
            return str(exc)
        try:
            body["drafted"] = _draft(lucy_stacks.ref(rel), new+"\n", why, run=run.get("id"))
        except ValueError as err:
            return str(err)
    except (Skipped, lucy_stacks.Refused) as exc:
        return str(exc)
    return None


# stacks_concepts -------------------------------------------------------------------------------------------------------

def _slug(label):
    slug = re.sub(r"[^a-z0-9]+", "-", str(label).casefold()).strip("-")[:80]
    return slug or "concept"


def concept_page(mind, node_id):
    """(slug, title, body, signature) of the concept node's page, or None: its definition, Examples (each cited node,
    a memory by its [[memory:<id>]] reference), Analogies (its like edges) and a statements block, all hypotheses.
    Only nodes the cloud boundary lets through are cited."""
    import lucytop.knowledge.grammar as lucy_grammar
    import lucytop.knowledge.mind as lucy_mind
    row = mind.db.execute("SELECT label, meta FROM nodes WHERE id=?", (node_id,)).fetchone()
    if row is None:
        return None
    label, info = row[0], json.loads(row[1] or "{}")
    text = str(info.get("text") or info.get("summary") or "").strip()
    examples, analogies, lines = [], [], []
    for dst, rel, edge_text in mind.db.execute(
            "SELECT dst, COALESCE(rel, kind), text FROM edges WHERE src=? AND valid_to IS NULL ORDER BY dst", (node_id,)):
        if not mind.cloud_node(dst):
            continue
        got = mind.db.execute("SELECT label, kind, ref FROM nodes WHERE id=?", (dst,)).fetchone()
        if got is None:
            continue
        other, okind, oref = got
        cite = f"[[memory:{oref}]] " if okind == "memory" and oref else ""
        if rel == "like":
            analogies.append(f"- like {cite}{other}" + (f": {edge_text}" if edge_text else ""))
        elif rel in EXAMPLE_RELS:
            examples.append(f"- {cite}{other}")
        else:
            continue
        st = lucy_mind.statement(other if rel == "example_of" else label, rel if rel in ("like", "example_of") else "about",
                                 label if rel == "example_of" else other, status="hypothesis")
        lines.append(lucy_grammar.render(st))
    if not examples and not analogies:
        return None
    body = f"# {label}\n\n{text}\n\n" + ("## Examples\n\n"+"\n".join(examples)+"\n\n" if examples else "") + \
        ("## Analogies\n\n"+"\n".join(analogies)+"\n\n" if analogies else "") + \
        "```statements\n"+"\n".join(lines)+"\n```\n"
    return _slug(label), str(label)[:200], body, _key(body)


def concepts(db, stop, mind=None, now=None):
    """Write or revise the concept pages of the concept nodes the reflect and labels tasks made (created_by model), at
    most CAPS concepts_per_dream, each only when it changed, never one the owner took over. A result line, or None."""
    if blocked(db) or "concepts" not in lucy_stacks.kinds():
        return None
    own = mind is None
    if own:
        import lucytop.knowledge.mind as lucy_mind
        mind = lucy_mind.Mind(state=db)
    try:
        done_sigs, made = dict(_meta(db, CONCEPTS, {}) or {}), []
        ids = [r[0] for r in mind.db.execute("SELECT id FROM nodes WHERE kind='concept' AND "
                                             "json_extract(meta,'$.created_by')='model' ORDER BY id")]
        for node_id in ids:
            if len(made) >= CAPS["concepts_per_dream"] or (made and stop()):
                break
            got = concept_page(mind, node_id)
            if got is None or done_sigs.get(node_id) == got[3]:
                continue
            slug, title, body, sig = got
            rel = f"concepts/{slug}.md"
            try:
                old = lucy_stacks.read(rel)
            except FileNotFoundError:
                old = None
            except lucy_stacks.Refused:
                continue
            done_sigs[node_id] = sig
            _set(db, CONCEPTS, done_sigs)
            if old is not None and lucy_stacks.owners(old):
                continue
            try:
                write(db, rel, body, {"title": title}, f"concept {title}", base=old.sha if old else "", now=now)
            except Skipped:
                break
            except lucy_stacks.Refused:
                continue
            made.append(rel)
        return f"concept pages {', '.join(made)}" if made else None
    finally:
        if own:
            mind.close()


def _with_mind(mind, fn):
    if mind is not None:
        return fn(mind)
    import lucytop.knowledge.mind as lucy_mind
    own = lucy_mind.Mind()
    try:
        return fn(own)
    finally:
        own.close()


# stacks_sets -----------------------------------------------------------------------------------------------------------

def sets(db, stop, mind=None, now=None):
    """Propose one set from a strong memory cluster (at least stacks.tidy.set_min active members, each one a cloud
    model may see): a stack draft for sets/<slug> with its title and members, at most stacks.tidy.sets_per_day, each
    cluster once. Never a set made here. A result line, or None."""
    now = time.time() if now is None else now
    if blocked(db) or "sets" not in lucy_stacks.kinds():
        return None
    least = max(2, int(_num("tidy.set_min", 4)))
    per_day = int(_num("tidy.sets_per_day", 1, CAPS["sets_per_day"]))
    seen = list(_meta(db, SETS, []) or [])
    for cid, c in sorted(lucy_memory.clusters(db).items()):
        if stop():
            break
        rows = [r for m in c["members"] if (r := lucy_memory.get(db, m)) is not None and r["status"] == "active"]
        key = _key(*[r["id"] for r in rows])
        if len(rows) < least or key in seen:
            continue
        if not all(lucy_stacks.cloud_ok({"kind": "memory", "hints": r["hints"], "sources": r["sources"]}) for r in rows):
            continue
        label = None
        try:
            got = _with_mind(mind, lambda m: m.db.execute("SELECT label FROM nodes WHERE id=?",
                                                          (f"concept:cluster:{cid}",)).fetchone())
            label = got[0] if got else None
        except Exception:
            pass
        title = str(label or f"memories {cid}")[:120]
        if not _count(db, "sets", now, per_day):
            return None
        seen = (seen+[key])[-KEEP_KEYS:]
        _set(db, SETS, seen)
        members = [f"memory:{r['id']}" for r in rows]
        import yaml
        text = "---\n"+yaml.safe_dump({"title": title, "members": members}, allow_unicode=True, sort_keys=False)+"---\n" + \
            f"Memories that belong together (proposed by the librarian from a memory cluster).\n"
        try:
            draft = _draft(f"sets/{_slug(title)}", text, f"set proposal: {title} ({len(members)} memories)")
        except ValueError:
            continue
        return f"proposed set {title} ({draft})"
    return None
