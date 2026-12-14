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
(knowledge/mind.py fixed()); an archived page's are hypotheses only.

`memories` (kind "memory", hard): every memory of state.sqlite3, active or not, pinned or not (seed, gist, auto,
owner, voice), one doc `memory:<id>` whose ref is the same id; versioned by its text, status and pin. An active
memory's vector is the engine's `memory:<id>` row (knowledge/memory.py index, as today); recall folds its chunk into
that key. An archived one's vector comes from its library chunk (engine kind ARCHIVED_MEMORY)."""
import hashlib
import json
import os
import sqlite3
import stat as statmod
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.guard as lucy_guard
import lucytop.knowledge.stacks as lucy_stacks
from lucytop.knowledge.indexers.base import chunk_markdown, stopper, version

DEPTH = 8                          # folders below a kind's folder walked at most
MEMORY_KIND = "memory"
ARCHIVED_MEMORY = "memory.archived"   # engine meta kind of an archived memory's chunk (memory.py's own rows keep "memory")


def _owner_facts(lines, source):
    """Compact statements among the lines of the owner's fixed text: owner facts (may_act), from owner@<source>."""
    out = []
    for st in lucy_grammar.md_statements("```statements\n"+"\n".join(lines)+"\n```", source):
        st.status, st.from_ = "fact", f"{lucy_stacks.OWNER}@{source}"
        st.text = lucy_grammar.narrate(st)
        out.append(st)
    return out


def statements(meta, body, rel, archived=False):
    """(hypotheses, owner facts) of a page: rendered compact lines. The fixed text's statements are owner facts unless
    the page is archived (then hypotheses like the rest)."""
    source = f"stack:{rel}"
    whole = meta.get("fixed") is True
    fixed_lines = body.splitlines() if whole else [line for span in lucy_stacks.fixed_spans(body) for line in span.splitlines()]
    facts = _owner_facts([line for line in fixed_lines if not line.strip().startswith("```")], source)
    guesses = [] if whole else lucy_grammar.md_statements(body, source)
    if archived:
        for st in facts:
            st.status, st.from_ = "hypothesis", source
        guesses, facts = guesses+facts, []
    return [lucy_grammar.render(st) for st in guesses], [lucy_grammar.render(st) for st in facts]


class Stacks:
    name, kind, hard = "stacks", lucy_stacks.HIT_KIND, True

    def discover(self, stop=None, report=None):
        stopped = stopper(stop)
        root = lucy_stacks.folder()   # Refused: the pass is incomplete, nothing indexed is removed
        for kind in lucy_stacks.kinds():
            for top in (root/kind, root/lucy_stacks.ARCHIVE/kind):
                for path in self._walk(top, stopped):
                    rel = path.relative_to(root).as_posix()
                    st = os.lstat(path)
                    yield {"id": f"stack:{rel}", "ref": rel, "version": version(st), "path": str(path), "rel": rel,
                           "stack_kind": kind}

    def _walk(self, top, stopped):
        """.md files under top (depth DEPTH): no symlink followed, no dot name, the guard's name rules on each."""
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
                    if level+1 < DEPTH:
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
        guesses, facts = statements(meta, body, rel, archived)
        info = {"stack_kind": kind, "path": rel, "page_id": ident, "status": "archived" if archived else "active",
                "by": updated.get("by") if updated.get("by") in lucy_stacks.AUTHORS else None,
                "fixed": meta.get("fixed") is True or bool(lucy_stacks.fixed_spans(body))}
        if meta.get("cloud") == lucy_stacks.CLOUD_ALLOWED:
            info["cloud"] = lucy_stacks.CLOUD_ALLOWED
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
        return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=lucy_config.number("knowledge.read_wait", 1.0))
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
            rows = db.execute("SELECT id, text, form, status, COALESCE(pinned,0), sources, created FROM memories "
                              "ORDER BY rowid").fetchall()
        except sqlite3.Error:
            if report:
                report("memories")
            return
        finally:
            db.close()
        for id, text, form, status, pinned, sources, created in rows:
            if stopped():
                return
            if not id or not text:
                continue
            mark = hashlib.sha256(json.dumps([text, form, status, int(pinned)]).encode()).hexdigest()[:32]
            yield {"id": f"memory:{id}", "ref": f"memory:{id}", "version": mark, "memory": id, "text": text,
                   "form": form, "status": status or "active", "pinned": bool(pinned), "sources": sources, "created": created}

    def read(self, src):
        try:
            sources = json.loads(src.get("sources") or "[]")
        except ValueError:
            sources = []
        meta = {"memory": src["memory"], "status": "active" if src["status"] == "active" else "archived",
                "pinned": src["pinned"], "form": src.get("form"),
                "sources": [str(s)[:200] for s in sources[:5]] if isinstance(sources, list) else []}
        return {"kind": self.kind, "title": str(src.get("form") or "memory")[:200], "meta": meta,
                "at": float(src.get("created") or 0) or None}, chunk_markdown(lucy_guard.clean(src["text"].encode()))
