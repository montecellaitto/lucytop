"""The baseline indexers and their registry (design 26 §4.3, plan 29 Task 4, preflight F9/F10).

An Indexer discovers sources and reads one into a doc and its chunk texts; run() drives it against knowledge.sqlite3:
a source whose version is unchanged is skipped (never read, never embedded again), a changed one is read and written
in one short transaction (library.upsert_doc), and the texts lacking a vector are embedded in knowledge.embed_batch
slices OUTSIDE any write transaction, each slice's vectors then written in its own short transaction (F9). After a
complete pass the docs this indexer no longer saw are removed; a stopped pass, or one whose discovery failed, removes
nothing. A Pass (REGISTRY may hold one) only runs: run(db, stop) -> the same counts (usage scores, Task 5). An indexer
with uses_db (filemap) gets the library connection in discover(db=...): its walk writes the file map as it goes.

Indexing belongs to the librarian (Task 7) only, never a UI or collector thread. Progress is a callback; bus events wait
for Task 7. embedder=None indexes keyword-only (docs and FTS, no vectors)."""
from typing import Callable, Iterable, Protocol

import lucytop.knowledge.embed as lucy_embed
import lucytop.knowledge.guard as lucy_guard
import lucytop.knowledge.library as lucy_library
from lucytop.knowledge.indexers import apps, filemap, lucytop_docs, manuals, settings, stacks, usage
from lucytop.knowledge.indexers.base import setting, stopper
from lucytop.plane.store import mask_text

Source = dict   # {id, ref, version, path?, ...}: what discover() yields and read() is given


class Indexer(Protocol):
    name: str
    hard: bool

    def discover(self, stop=None, report=None) -> Iterable[Source]: ...

    def read(self, src: Source) -> "tuple[dict, list[str]] | None": ...


class Pass(Protocol):
    name: str

    def run(self, db, stop) -> dict: ...


REGISTRY = {ix.name: ix for ix in (manuals.Manuals(), apps.Apps(), settings.Settings(), lucytop_docs.LucytopDocs(),
                                    stacks.Stacks(), stacks.Memories(), filemap.Filemap(), usage.Usage())}

# What a read may raise and still leave the pass going: anything but the guard's refusal (and BaseExceptions such as
# KeyboardInterrupt). The source is counted as an error and its stored doc kept: one bad file never ends a pass.
SKIPPED = (Exception,)


def run(name, db, embedder, stop, progress: "Callable[[str, dict], None] | None" = None, batch=None, priority=None):
    """One pass of indexer `name` over db: {seen, changed, removed, errors}. stop (None, an Event or a callable) is
    checked between sources and between embedding slices; progress(name, counts) is called after each changed source
    and at the end. batch: texts embedded at once (default knowledge.embed_batch; an initialization recipe's step may set it)."""
    ix = REGISTRY[name]
    if not hasattr(ix, "discover"):
        return ix.run(db, stop)
    stopped = stopper(stop)
    counts, seen, complete, pending = {"seen": 0, "changed": 0, "removed": 0, "errors": 0}, set(), True, []
    model = getattr(embedder, "model", None) if embedder is not None else None
    batch = max(1, int(batch or setting("embed_batch")))
    known = dict(db.execute("SELECT id, version FROM docs WHERE source=?", (name,)).fetchall())

    def part(hashes):
        if priority:
            priority(db)
        return _embed(db, embedder, hashes, counts)

    def failed(_why=None):
        nonlocal complete
        counts["errors"] += 1
        complete = False

    def tell():
        if progress:
            try:
                progress(name, dict(counts))
            except Exception:
                pass

    for src in _sources(ix, stop, failed, db):
        if stopped():
            complete = False
            break
        id = str(src["id"])
        if id in seen:
            continue
        if src.get("version") is not None and id in known and known[id] == mask_text(str(src["version"]))[0]:
            seen.add(id)
            counts["seen"] += 1
            continue
        try:
            got = ix.read(src)
        except lucy_guard.Refused:
            continue   # the guard says no (now): not seen, so a stored copy goes with the orphans
        except SKIPPED:
            counts["errors"] += 1
            if id in known:
                seen.add(id)   # keep the stored version; the next pass tries again
            continue
        if not got or not got[1]:
            continue
        doc, texts = got
        doc = {"id": id, "ref": src.get("ref"), "version": src.get("version"), "source": name,
               "hard": int(bool(getattr(ix, "hard", True))), **doc}
        try:
            vectorless = isinstance(doc.get("meta"), dict) and doc["meta"].get("vectorless")
            pending += lucy_library.upsert_doc(db, doc, texts, model=None if vectorless else model)
        except ValueError:   # an id or ref that masking would change: never stored
            continue
        seen.add(id)
        counts["seen"] += 1
        counts["changed"] += 1
        while len(pending) >= batch and not stopped():
            pending = pending[batch:] if part(pending[:batch]) else []
        tell()
    if model and not stopped():   # this pass's leftovers, then any hash a stopped pass left without a vector
        todo = list(dict.fromkeys(pending+lucy_library.missing(db, model)))
        while todo and not stopped():
            if not part(todo[:batch]):
                break
            todo = todo[batch:]
    if complete and not stopped():
        counts["removed"] = lucy_library.orphans(db, seen, name)
    tell()
    return counts


def _sources(ix, stop, failed, db=None):
    """ix.discover(), with a discovery that raises counted as an error (the pass is then incomplete: nothing removed)."""
    try:
        yield from ix.discover(stop=stop, report=failed, **({"db": db} if getattr(ix, "uses_db", False) else {}))
    except Exception:
        failed("discover")


def _embed(db, embedder, hashes, counts):
    """Embed one slice outside any transaction, then store it in one short transaction. False when the embedder fails
    (the rest stays missing: keyword-only until a later pass)."""
    texts = lucy_library.texts(db, hashes)
    hashes = [h for h in hashes if h in texts]
    if not hashes:
        return True
    kinds = dict(db.execute(f"SELECT hash, kind FROM chunks WHERE hash IN ({','.join('?'*len(hashes))})", hashes).fetchall())
    try:   # the per-kind cut (knowledge.truncate) and the length-sorted slices (knowledge/embed.py)
        vecs = lucy_embed.embed_texts(embedder, [texts[h] for h in hashes], [kinds.get(h) for h in hashes])
    except Exception:
        counts["errors"] += 1
        return False
    lucy_library.put_vecs(db, embedder.model, hashes, vecs)
    return True
