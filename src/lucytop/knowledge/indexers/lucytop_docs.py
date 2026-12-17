"""The `lucytop` indexer (design 26 §4.3): LucyTop's own documentation as hard docs, kind "lucytop": the operating
book, the prompts, the config README and the design docs, i.e. the checkout files the globs in knowledge.lucytop_docs
name (relative to the checkout). Read through the guard (so personal copies in the data folder never are), masked,
chunked at Markdown headings into about knowledge.chunk_tokens tokens. Ids are the path within the checkout, so moving
the checkout re-reads nothing; versioned by mtime and size.

Design 32 §12: a document's statements (```statements blocks and lines wholly in the compact form,
grammar.md_statements) are kept in its meta as hypotheses `from: doc:<path>` (source `doc`, which never acts; the
runbook's Learned recipes, written by Lucy through runbook_save, as hers), the text staying narrative. Two more docs describe what LucyTop can do, so recall finds them:
`lucytop:tools` (the catalog's statements) and `lucytop:recipes` (context recipes, approved chains, runbook recipes),
narrated one statement per line, versioned by their text's hash."""
import glob
import hashlib
import os
import re
import stat as statmod
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.guard as lucy_guard
from lucytop.knowledge.indexers.base import chunk_markdown, setting, stat, stopper, version

TITLE = re.compile(r"(?m)^#\s+(.+)$")
LEARNED = "## Learned recipes"   # lucy/mcp.py runbook_save writes below it: Lucy's, not the owner's
SYNTHETIC = {"tools": "LucyTop tools", "recipes": "LucyTop recipes"}


def checkout():
    """The LucyTop checkout whose docs are indexed."""
    return Path(lucy_config.ROOT)


class LucytopDocs:
    name, kind, hard = "lucytop", "lucytop", True

    def discover(self, stop=None, report=None):
        stopped, root, done = stopper(stop), checkout(), set()
        for pattern in setting("lucytop_docs") or []:
            pattern = str(pattern)
            if os.path.isabs(pattern) or ".." in Path(pattern).parts:
                continue   # only files inside the checkout
            for path in sorted(glob.glob(str(root/pattern))):
                if stopped():
                    return
                rel = Path(path).relative_to(root).as_posix()
                st = stat(path)
                if rel in done or st is None or not statmod.S_ISREG(st.st_mode) or lucy_guard.path_text(path) is None:
                    continue
                done.add(rel)
                yield {"id": f"lucytop:{rel}", "ref": path, "version": version(st), "path": path, "rel": rel}
        for name in SYNTHETIC:
            if stopped():
                return
            lines = described(name)
            if lines:
                yield {"id": f"lucytop:{name}", "ref": f"lucytop:{name}", "lines": lines,
                       "version": hashlib.sha256("\n".join(lines).encode()).hexdigest()[:32]}

    def read(self, src):
        if "lines" in src:
            return {"kind": self.kind, "title": SYNTHETIC[src["id"].split(":", 1)[1]]}, chunk_markdown("\n\n".join(src["lines"]))
        data = lucy_guard.read(src["path"])
        if b"\0" in data[:8192]:
            return None
        text = lucy_guard.clean(data)
        body = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)   # front matter is metadata, not prose
        found = TITLE.search(body)
        title = found.group(1).strip() if found else src["rel"]
        chunks = chunk_markdown(body if body.strip() else text)
        meta = {"path": src["rel"]}
        book = src["rel"] == str(lucy_config.get("claude.lucy.runbook"))
        found = lucy_grammar.md_statements(body, f"doc:{src['rel']}", learned=(LEARNED, "lucy") if book else None)
        if found:
            meta["statements"] = [lucy_grammar.render(st) for st in found]
        return {"kind": self.kind, "title": title[:200], "meta": meta}, chunks


def described(name):
    """The narrated statements of `tools` or `recipes`, one per line (the statement's sentence, then its compact form)."""
    import lucytop.knowledge.facts as lucy_facts
    if name == "tools":
        sts = lucy_facts.tool_statements()
    else:
        db = _state()
        try:
            sts = lucy_facts.recipe_statements(db)
        finally:
            if db is not None:
                db.close()
    return [f"{st.text}\n{lucy_grammar.render(st)}" for st in sts]


def _state():
    """The state store, read-only, for the approved chains; None when it isn't there (never created)."""
    import sqlite3
    import lucytop.plane.store as lucy_store
    path = lucy_store.path()
    if not path.is_file():
        return None
    try:
        return lucy_db.connect(path, "state", "ro", lucy_config.number("knowledge.read_wait", 1.0))
    except sqlite3.Error:
        return None
