"""Seeds (plan 42 T12; design 23, Dec 14: "LucyTop's own theory of mind should be things that are in stacks and
memories"): the owner's starting pages and memories, shipped in the repo and written at install or upgrade.

- **Pages:** config/data/stacks/seed/<kind>/<slug>.md (kinds in stacks.kinds only; the book books/how-our-mind-works,
  the owner's profile people/owner and the starting models/ pages, hypotheses only) are written through stacks.write
  as the owner, through the owner door that
  ran the install or upgrade (selfmod.OWNER_DOORS: cli, control), so the book's ```fixed text is recorded as the
  owner's (stacks.record_fixed) and its statements become owner facts. A page that is there is never overwritten,
  unless it is exactly what the seeder last wrote (its sha, store meta stacks.seed.<path>) and the seed itself changed:
  then the new seed replaces it (base = that sha: an edit in between makes it stale and it is kept). A page the owner
  archived (archive/<kind>/<slug>.md) is never seeded again; one that is missing is.
- **Memories:** config/data/memory/seed.yaml: pinned, explicit, source owner, provenance seed:<key> and
  stack:<page path> plus a [[stack:<page id>]] reference in the text. A key already in any memory's sources (active,
  archived or forgotten) is never written again. They carry no statements: owner facts come only from the fixed text.
- Never from a tool or a voice: run() refuses a door outside OWNER_DOORS, and no MCP tool calls it."""
import hashlib
import json
import os
import re
import time

import yaml

import lucytop.core.config as lucy_config
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

PAGES = lucy_config.ROOT/"config"/"data"/"stacks"/"seed"
MEMORIES = lucy_config.ROOT/"config"/"data"/"memory"/"seed.yaml"
META = "stacks.seed."      # store meta META+<path>: {"sha": page sha as written, "seed": sha256 of the seed file}
KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
WHY = "seed: {ref} (shipped with LucyTop)"


def _door(door):
    import lucytop.knowledge.selfmod as lucy_selfmod
    if door not in lucy_selfmod.OWNER_DOORS:
        raise ValueError(f"seeding is the owner's (from {', '.join(lucy_selfmod.OWNER_DOORS)}), not {door!r}'s")


def pages():
    """[(kind/slug.md, seed bytes)] of the shipped seed pages whose kind is in stacks.kinds, in name order."""
    out = []
    for kind in lucy_stacks.kinds():
        folder = PAGES/kind
        if folder.is_dir():
            out += [(f"{kind}/{p.name}", p.read_bytes()) for p in sorted(folder.glob("*.md")) if p.is_file()]
    return out


def _recorded(db, rel):
    row = db.execute("SELECT value FROM meta WHERE key=?", (META+rel,)).fetchone()
    try:
        got = json.loads(row[0]) if row else {}
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def _plan(db):
    """[(rel, seed bytes, what, sha now or "")] for each seed page: what is "wrote" (missing), "updated" (exactly as the seeder last
    wrote it, and the seed changed), "kept" (there: an edit, the owner's own page or this very seed) or "archived"
    (the owner put it away: never brought back). Reads only."""
    root, out = lucy_stacks.folder(), []
    for rel, data in pages():
        try:
            current = lucy_stacks.read(rel)
        except FileNotFoundError:
            current = None
        was = _recorded(db, rel)
        if current is None:
            what = "archived" if os.path.lexists(root/lucy_stacks.ARCHIVE/rel) else "wrote"
        else:
            what = "updated" if current.sha == was.get("sha") and was.get("seed") != _sha(data) else "kept"
        out.append((rel, data, what, current.sha if current else ""))
    return out


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def seed_pages(door, db):
    """Write the seed pages that are missing (or unedited and changed in the seed); {path: wrote|updated|kept|archived}."""
    _door(door)
    out = {}
    for rel, data, what, base in _plan(db):
        out[rel] = what
        if what not in ("wrote", "updated"):
            continue
        meta, body = lucy_stacks.parse(data.decode("utf-8"))
        meta = {k: v for k, v in meta.items() if k in ("title", "tags", "links", "people", "project", "fixed", "cloud")}
        sha = lucy_stacks.write(rel, body, meta, author=lucy_stacks.OWNER, base=base, why=WHY.format(ref=rel[:-3]), door=door)
        with db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (META+rel, json.dumps({"sha": sha, "seed": _sha(data)})))
            lucy_store.publish(db, "stack.write", "owner", {"by": "Owner", "ref": rel[:-3], "kind": rel.split("/")[0],
                                                             "why": "seed"}, commit=False, src=lucy_message.door("install"))
    return out


def memories():
    """The seed memories of seed.yaml: [{key, text, page}], checked (a unique key, text, a page path)."""
    got = yaml.safe_load(MEMORIES.read_text(encoding="utf-8")) if MEMORIES.is_file() else {}
    items, keys = (got or {}).get("memories") or [], set()
    for item in items:
        if not (isinstance(item, dict) and isinstance(item.get("key"), str) and KEY.fullmatch(item["key"])
                and isinstance(item.get("text"), str) and item["text"].strip() and isinstance(item.get("page"), str)):
            raise ValueError(f"{MEMORIES.name}: each memory needs key (a-z0-9-), text and page: {item!r}")
        if item["key"] in keys:
            raise ValueError(f"{MEMORIES.name}: key {item['key']} twice")
        keys.add(item["key"])
    return items


def _seeded(db, mark):
    return db.execute("SELECT 1 FROM memories m, json_each(CASE WHEN json_valid(m.sources) THEN m.sources ELSE '[]' END) "
                      "s WHERE s.value=? LIMIT 1", (mark,)).fetchone() is not None


def seed_memories(door, db, now=None):
    """Write each seed memory whose key no memory carries yet; returns the new ids."""
    import lucytop.knowledge.memory as lucy_memory
    import lucytop.plane.journal as lucy_journal
    _door(door)
    now, out = time.time() if now is None else now, []
    for item in memories():
        mark = "seed:"+item["key"]
        if _seeded(db, mark):
            continue
        rel = item["page"].removesuffix(".md")+".md"
        text = item["text"].strip()
        try:
            text += f" [[{lucy_stacks.reference(rel)}]]"
        except (lucy_stacks.Refused, FileNotFoundError, OSError):
            pass   # the page isn't there (or has no id yet): the provenance still names it
        with db:
            id = lucy_memory._insert(db, lucy_memory._text(text), "relation", pinned=True, explicit=True,
                                     sources=["owner", mark, lucy_stacks.STACK_REF+rel], now=now)
            lucy_journal.record_now(db, "user", "finding", f"seeded {id}: {text}", refs={"memory": id, "seed": item["key"]})
        out.append(id)
    return out


def fingerprint():
    """sha256 over every seed page and seed.yaml: the installer seeds again when it changes (install.json "seeds")."""
    h = hashlib.sha256()
    for rel, data in pages():
        h.update(rel.encode()+b"\0"+data+b"\0")
    h.update(MEMORIES.read_bytes() if MEMORIES.is_file() else b"")
    return h.hexdigest()


def present():
    """Every seed page is in the Stacks, live or archived (files only: nothing is opened for writing)."""
    root = lucy_stacks.folder()
    return all(os.path.lexists(root/rel) or os.path.lexists(root/lucy_stacks.ARCHIVE/rel) for rel, _ in pages())


def preview():
    """(pages, memories) a run would write now, for --install --check: nothing is created or written (the Stacks folder
    is not made, the store is read immutable: an estimate that may miss what only its WAL holds)."""
    import sqlite3
    import lucytop.storage.db as lucy_db
    root, path = lucy_stacks._given(), lucy_store.path()
    db = None
    if path.is_file():
        try:
            db = lucy_db.connect(path, "state", "immutable")
        except sqlite3.Error:
            db = None
    try:
        n = 0
        for rel, data in pages():
            if os.path.lexists(root/lucy_stacks.ARCHIVE/rel):
                continue
            if not os.path.lexists(root/rel):
                n += 1
                continue
            try:
                was = _recorded(db, rel) if db is not None else {}
                n += hashlib.sha256((root/rel).read_bytes()).hexdigest() == was.get("sha") and was.get("seed") != _sha(data)
            except (OSError, sqlite3.Error):
                pass
        try:
            m = sum(1 for item in memories() if db is None or not _seeded(db, "seed:"+item["key"]))
        except sqlite3.Error:
            m = len(memories())
        return n, m
    finally:
        if db is not None:
            db.close()


def run(door):
    """Seed pages, then memories, through owner door door (install or upgrade). {"pages": {...}, "memories": [ids]}."""
    _door(door)
    with lucy_store.connect() as db:
        return {"pages": seed_pages(door, db), "memories": seed_memories(door, db)}
