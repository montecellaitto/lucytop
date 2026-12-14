"""The `lucytop` indexer (design 26 §4.3): LucyTop's own documentation as hard docs, kind "lucytop": the operating
book, the prompts, the config README and the design docs, i.e. the checkout files the globs in knowledge.lucytop_docs
name (relative to the checkout). Read through the guard (so personal copies in the data folder never are), masked,
chunked at Markdown headings into about knowledge.chunk_tokens tokens. Ids are the path within the checkout, so moving
the checkout re-reads nothing; versioned by mtime and size."""
import glob
import os
import re
import stat as statmod
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.knowledge.guard as lucy_guard
from lucytop.knowledge.indexers.base import chunk_markdown, setting, stat, stopper, version

TITLE = re.compile(r"(?m)^#\s+(.+)$")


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

    def read(self, src):
        data = lucy_guard.read(src["path"])
        if b"\0" in data[:8192]:
            return None
        text = lucy_guard.clean(data)
        body = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)   # front matter is metadata, not prose
        found = TITLE.search(body)
        title = found.group(1).strip() if found else src["rel"]
        chunks = chunk_markdown(body if body.strip() else text)
        return {"kind": self.kind, "title": title[:200], "meta": {"path": src["rel"]}}, chunks
