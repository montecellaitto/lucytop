"""The `stacks` and `memories` indexers (plan 42 T4a; owner: "all the things in the stacks and memories should be part
of the vector store for RAG"): every Stacks page of every kind and every memory become library docs, so they have
chunks, FTS rows and `fast` vectors (plus `long` when knowledge.route sends kind `stack` there; never mixed), and one
fused recall finds them.

`stacks` (kind HIT_KIND "stack", hard: never a memory candidate, never evicted): every `<kind>/**.md` and
`archive/<kind>/**.md` under the Stacks folder (knowledge/stacks.py folder(); kinds from stacks.kinds), read ONLY
through guard.read_stack (the one narrow exception to never() for the Stacks folder), masked (guard.clean), chunked at
headings. Media cards are their `.md` only: a linked binary is never read. Doc id `stack:<path>` (its mind node too;
meta page_id is the stable uuid references use, `[[stack:<id>]]`); ref the page path (`projects/x.md`, `archive/projects/x.md`);
versioned by mtime and size (the sweep backstop) and re-embedded only where a chunk's hash changed (library.upsert_doc).
meta (what knowledge/stacks.py cloud_ok and recall read): stack_kind, cloud (only "allowed"), status ("archived" under
archive/), page_id, path, by (the last author), fixed, statements. People pages are indexed like any other: the cloud
boundary is applied at recall (T3), never here. Statements: a page's ```statements and compact lines are hypotheses
`from: stack:<path>` (grammar.md_statements); the statements inside the owner's fixed text (```fixed blocks, or the whole
body of a `fixed: true` page) are owner facts (`from: owner@stack:<path>`, may_act), hard in the mind
(knowledge/mind.py fixed()), but only where an owner door recorded that text's hash (stacks.record_fixed: write() or a
revert by the owner from the CLI or the console; git authorship proves nothing): fixed text written any other way (plain
file access, the MCP, a voice) is a hypothesis, never acted on; so is an archived page's. Walks are bounded by stacks.index.max_depth and stacks.index.max_pages.

`memories` (kind "memory", hard): every memory of state.sqlite3, active or not, pinned or not (seed, gist, auto,
owner, voice), one doc `memory:<id>` whose ref is the same id; versioned by its text, status, pin, hints and sources. An
active memory's vector is the engine's `memory:<id>` row (knowledge/memory.py index, as today): its library chunk gets
none (doc "vectorless"); recall folds its chunk into that key. An archived one's vector comes from its library chunk
(engine kind ARCHIVED_MEMORY). meta local_only (stacks.cloud_ok: hints.local_only, or a source naming a Stacks page
it refuses) and hidden (superseded, or forgotten by the owner) go with it."""
import hashlib
import json
import os
import re
import sqlite3
import stat as statmod
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.guard as lucy_guard
import lucytop.knowledge.stacks as lucy_stacks
from lucytop.knowledge.indexers.base import chunk_markdown, stopper, version

DEPTH, PAGES = 8, 20000            # defaults of stacks.index.max_depth / max_pages (folders below a kind, pages a pass)
MEMORY_KIND = "memory"
REFS_MAX = 200   # references (and set members) one doc keeps in its meta, in order, each once (plan 42 T4b)
REF = re.compile(r"\[\[(memory|stack|set):([A-Za-z0-9][\w:.-]{0,79})(?:\|[^\[\]\n]{0,300})?\]\]")   # [[stack:<id>|path hint]]


def references(text):
    """The weak references a (masked) text carries, in order, each once, at most REFS_MAX: "memory:<id>" or
    "stack:<page id>" ([[set:<id>]] is a page too). A path after | is only a hint for the reader."""
    out = []
    for m in REF.finditer(text or ""):
        name = f"{'memory' if m.group(1) == 'memory' else 'stack'}:{m.group(2)}"
        if name not in out:
            out.append(name)
            if len(out) >= REFS_MAX:
                break
    return out


def members(meta):
    """A page's set members (front matter members: memory:<id>, stack:<page id>, set:<page id>), valid ones only, in
    order, each once, at most REFS_MAX."""
    got = meta.get("members") if isinstance(meta.get("members"), list) else []
    return list(dict.fromkeys(m for m in got if isinstance(m, str) and lucy_stacks.MEMBER.fullmatch(m)))[:REFS_MAX]
ARCHIVED_MEMORY = "memory.archived"   # engine meta kind of an archived memory's chunk (memory.py's own rows keep "memory")


def _owner_facts(lines, source):
    """Compact statements among the lines of the owner's fixed text: owner facts (may_act), from owner@<source>."""
    out = []
    for st in lucy_grammar.md_statements("```statements\n"+"\n".join(lines)+"\n```", source):
        if st.rel in lucy_grammar.HYPOTHESES_ONLY:
            continue   # an analogy or an example stays a hypothesis even in fixed text (statements() keeps it as one)
        st.status, st.from_ = "fact", f"{lucy_stacks.OWNER}@{source}"
        st.text = lucy_grammar.narrate(st)
        out.append(st)
    return out


def statements(meta, body, rel, archived=False, recorded=frozenset()):
    """(hypotheses, owner facts) of a page: rendered compact lines. recorded: the fixed hashes an owner door recorded
    for the page (stacks.fixed_recorded). The fixed text's statements are owner facts only where its hash is recorded
    (a whole fixed page: its body's; a block: that block's), and never for an archived page; any other fixed text's
    statements are hypotheses."""
    source = f"stack:{rel}"
    whole = meta.get("fixed") is True
    if whole:
        spans, trusted = [body], [body] if lucy_stacks.fixed_hash("page", body) in recorded else []
    else:
        spans = lucy_stacks.fixed_spans(body)
        trusted = [span for span in spans if lucy_stacks.fixed_hash("span", span) in recorded]
    lines = lambda chosen: [line for span in chosen for line in span.splitlines() if not line.strip().startswith("```")]
    facts = [] if archived else _owner_facts(lines(trusted), source)
    untrusted = [span for span in spans if archived or span not in trusted]
    guesses = ([] if whole else lucy_grammar.md_statements(body, source)) + \
        lucy_grammar.md_statements("```statements\n"+"\n".join(lines(untrusted))+"\n```", source) + \
        [st for st in lucy_grammar.md_statements("```statements\n"+"\n".join(lines(trusted))+"\n```", source)
         if not archived and st.rel in lucy_grammar.HYPOTHESES_ONLY]
    return [lucy_grammar.render(st) for st in guesses], [lucy_grammar.render(st) for st in facts]


class Stacks:
    name, kind, hard = "stacks", lucy_stacks.HIT_KIND, True

    def discover(self, stop=None, report=None):
        stopped = stopper(stop)
        root = lucy_stacks.folder()   # Refused: the pass is incomplete, nothing indexed is removed
        most, count = max(1, int(lucy_config.number("stacks.index.max_pages", PAGES))), 0
        for kind in lucy_stacks.kinds():
            for top in (root/kind, root/lucy_stacks.ARCHIVE/kind):
                for path in self._walk(top, stopped):
                    rel = path.relative_to(root).as_posix()
                    try:
                        st = os.lstat(path)
                    except OSError:
                        continue   # gone since it was listed
                    count += 1
                    if count > most:
                        if report:
                            report("stacks.index.max_pages")   # incomplete: nothing indexed is removed
                        return
                    yield {"id": f"stack:{rel}", "ref": rel, "version": version(st), "path": str(path), "rel": rel,
                           "stack_kind": kind}

    def _walk(self, top, stopped):
        """.md files under top (stacks.index.max_depth): no symlink followed (top itself neither), no dot name."""
        if os.path.islink(top):
            return
        depth = max(1, int(lucy_config.number("stacks.index.max_depth", DEPTH)))
        queue = [(top, 0)]
        while queue:
            folder, level = queue.pop(0)
            try:
                with os.scandir(folder) as found:
                    entries = sorted(found, key=lambda e: e.name)
            except OSError:
                continue
            for entry in entries:
                if stopped():
                    return
                if entry.name.startswith(".") or entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if level+1 < depth:
                        queue.append((Path(entry.path), level+1))
                elif entry.name.endswith(".md") and entry.is_file(follow_symlinks=False):
                    yield Path(entry.path)

    def read(self, src):
        data = lucy_guard.read_stack(src["path"])
        meta, body = lucy_stacks.parse(lucy_guard.clean(data))
        rel, kind = src["rel"], src["stack_kind"]
        archived = rel.startswith(lucy_stacks.ARCHIVE+"/") or meta.get("status") == "archived"
        title = meta.get("title") if isinstance(meta.get("title"), str) and meta["title"].strip() else Path(rel).stem
        ident = meta.get("id") if isinstance(meta.get("id"), str) and lucy_stacks.MEMBER.fullmatch("stack:"+meta["id"]) else None
        updated = meta.get("updated") if isinstance(meta.get("updated"), dict) else {}
        spans = meta.get("fixed") is True or bool(lucy_stacks.fixed_spans(body))
        listed = members(meta)
        recorded = lucy_stacks.fixed_recorded(rel) if (spans or listed) and not archived and not lucy_stacks.hypotheses_only(kind) \
            else frozenset()   # a hypotheses-only kind (models/): no owner fact, even in fixed text
        guesses, facts = statements(meta, body, rel, archived, recorded)
        info = {"stack_kind": kind, "path": rel, "page_id": ident, "status": "archived" if archived else "active",
                "by": updated.get("by") if updated.get("by") in lucy_stacks.AUTHORS else None, "fixed": spans}
        if meta.get("cloud") == lucy_stacks.CLOUD_ALLOWED:
            info["cloud"] = lucy_stacks.CLOUD_ALLOWED
        if meta.get(lucy_stacks.AUTONOMOUS) is True and info["by"] in ("lucy", "luke"):
            info[lucy_stacks.AUTONOMOUS] = True   # the voice's own, unasked change (the turn context: "on her own")
        if not lucy_stacks.cloud_ok(kind, meta):
            info["local_only"] = True   # its text, statements and facts stay local (recall and facts re-check live too)
        refs = references(body)
        if refs:
            info["refs"] = refs   # the weak references (plan 42 T4b): the librarian makes them mention edges
        if listed:   # a set: its members are part_of statements, the owner's only when an owner door recorded them
            info["members"] = listed
            info["owner_set"] = lucy_stacks.fixed_hash("members", "\n".join(listed)) in recorded
        if guesses or facts:
            info["statements"] = guesses+facts
        if facts:
            info["owner_facts"] = facts
        chunks = chunk_markdown(body) if body.strip() else [title]
        return {"kind": self.kind, "title": str(title)[:200], "meta": {k: v for k, v in info.items() if v is not None}}, chunks


def _state():
    """The state store read-only (memories live there); None when it isn't there (never created)."""
    import lucytop.plane.store as lucy_store
    path = lucy_store.path()
    if not path.is_file():
        return None
    try:
        return lucy_db.connect(path, "state", "ro", lucy_config.number("knowledge.read_wait", 1.0))
    except sqlite3.Error:
        return None


def memory_signature(db):
    """A cheap fingerprint of the memories table (the librarian re-runs `memories` when it changes; the sweep is the
    backstop)."""
    try:
        return tuple(db.execute("SELECT COUNT(*), MAX(rowid), SUM(status='active'), TOTAL(COALESCE(pinned,0)), "
                                "TOTAL(LENGTH(text)), TOTAL(LENGTH(COALESCE(status,''))) FROM memories").fetchone())
    except sqlite3.Error:
        return None


class Memories:
    name, kind, hard = "memories", MEMORY_KIND, True

    def discover(self, stop=None, report=None):
        stopped, db = stopper(stop), _state()
        if db is None:
            return
        try:
            rows = db.execute("SELECT id, text, form, status, COALESCE(pinned,0), sources, created, hints FROM memories "
                              "ORDER BY rowid").fetchall()
        except sqlite3.Error:
            if report:
                report("memories")
            return
        finally:
            db.close()
        for id, text, form, status, pinned, sources, created, hints in rows:
            if stopped():
                return
            if not id or not text:
                continue
            mark = hashlib.sha256(json.dumps([text, form, status, int(pinned), hints, sources]).encode()).hexdigest()[:32]
            yield {"id": f"memory:{id}", "ref": f"memory:{id}", "version": mark, "memory": id, "text": text, "hints": hints,
                   "form": form, "status": status or "active", "pinned": bool(pinned), "sources": sources, "created": created}

    def read(self, src):
        try:
            sources = json.loads(src.get("sources") or "[]")
        except ValueError:
            sources = []
        import lucytop.knowledge.recall as lucy_recall
        active = src["status"] == "active"
        meta = {"memory": src["memory"], "status": "active" if active else "archived",
                "pinned": src["pinned"], "form": src.get("form"),
                "sources": [str(s)[:200] for s in sources[:5]] if isinstance(sources, list) else []}
        if not lucy_stacks.cloud_ok({"kind": "memory", "hints": src.get("hints"), "sources": sources}):
            meta["local_only"] = True
        if lucy_recall.memory_hidden(src["status"], src.get("hints")):
            meta["hidden"] = True
        if active:
            meta["vectorless"] = True
        refs = references(lucy_guard.clean(src["text"].encode()))
        if refs:
            meta["refs"] = refs
        return {"kind": self.kind, "title": str(src.get("form") or "memory")[:200], "meta": meta,
                "at": float(src.get("created") or 0) or None}, chunk_markdown(lucy_guard.clean(src["text"].encode()))
