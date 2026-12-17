"""The owner's forget erases (doc 51 ruling (a), the owner: "removes it everywhere: text, history and vectors").

`erase(items, by=door)` is the one erase path every owner door calls (Lazy's `forget <id>`, Knowledge's F, `--stacks
erase`, the Mind line's `forget <what>` and an approved `erase` Decision); `plan(items)` is what its ⚠ names first
(`describe`: "will erase: 3 memories, 1 summary, 2 lines in people/x.md and their history"). Only an owner door (DOORS)
erases; a voice never does: its MCP `forget` archives (memory.forget, soft), and a voice that hears the owner ask
files an `erase` Decision (plane/actions.py: OWNER, LUCY_REFUSED) that an owner door approves.

What one erase removes, for memories `memory:<id>` (or `m:<id>`) and Stacks pages `stack:<kind>/<slug>[.md]` (or
passages of one):
- the memories and everything derived from them or citing them, followed through lineage (knowledge/lineage.py) and,
  for rows from before lineage, through a memory's history; for a page, every memory made from it (its gist); a
  memory that quotes an erased text (its whole text, or a sentence of at least SENTENCE characters) goes too; the
  explicit targets' superseded predecessors (their history) too. Their rows, links, lineage and cluster places are
  deleted; a memory a deleted one superseded comes back active (its successor is gone, it stays recallable);
- every other row of state.sqlite3 that holds an erased text or names an erased item (the journal and the streams,
  bus events, documents, actions, task runs and results, asks, chat): the matching column becomes a content-free
  tombstone, "forgotten #<id> by <door> at <time>" (JSON columns {"forgotten", "by", "at"}); the readings of the
  machine, versions and the collector's tables are exact records and never hold memory text (KEEP);
- in mind.sqlite3 and world.sqlite3 the ideas, and the nodes (the derived ones, the page's node), their edges, activation
  and anticipation, and any row holding an erased text;
- in the library and the vectors: the memory and page docs, every chunk holding an erased text, their FTS rows and
  vectors, and the engine rows, the snapshots rewritten at once: by the running librarian (a request on recall.sock
  naming a job written in state meta JOB in the same transaction, so the socket itself can erase nothing), else here;
- the views (<data folder>/views/*.md) where they quote it;
- the log (storage/log.py forget: a message goes, an act is emptied and keeps its place in the chain) and then every
  backup on this machine (storage/backup.py forget), owed in state meta COPIES until done. A copy elsewhere (another
  disk, Time Machine, a cloud) is out of reach;
- a page: removed from the tree and from every commit (stackgit.erase, the only history rewrite); a passage: cut from
  the page and from every version of it.
One journal tombstone per erase says who erased what and when, with no content. Nothing here calls a model."""
import contextlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.knowledge.lineage as lucy_lineage
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.storage.db as lucy_db
import lucytop.storage.graph as lucy_graph
import lucytop.storage.message as lucy_message

DOORS = ("lazy", "control", "cli", "owner-chat")   # the owner's doors (plane/actions.DOORS without lucy-prompt)
MIN_NEEDLE = 12          # shortest erased text matched inside other rows (shorter ones only as whole values)
SAID = 8                 # shortest selected line (find) erased wherever it is held
SENTENCE = 24            # an erased text's sentences at least this long are matched too
MAX_NEEDLES = 500        # texts and refs one erase matches at most
ROUNDS = 8               # closure rounds at most (derived of derived ...)
KEEP = ("memories", "memory_links", "lineage", "meta", "latest", "history", "changes", "metrics", "demand", "heartbeat",
        "cursors", "hosts", "llm_calls", "versions", "sqlite_sequence")   # handled apart, or exact machine records
EVALS = "erase.evals."   # state meta: the evaluation copies (knowledge/evals.py) an erase still owes, until done
COPIES = "erase.copies."  # state meta: what the log and the backups (storage/) still owe an erase, until done
COMPACT = "forget.compact"   # state meta: the live stores still have old bytes in their unused space
JOB = "erase.job."       # state meta: the library and vectors part an erase still owes (texts and ids), until done
PAGE_NEEDLES = 200       # paragraphs of an erased page matched elsewhere at most
MEMORY = "memory:"


class Refused(PermissionError):
    """Not an owner door, or a voice's pane."""


def _now_text(now):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))


def tombstone(target, by, now):
    return f"forgotten #{target} by {by} at {_now_text(now)}"


def _parse(items):
    """(memory ids, page rels) from refs: m:<id>, memory:m:<id>, stack:<kind>/<slug>[.md]."""
    mids, pages = [], []
    for item in items or ():
        item = str(item).strip()
        if item.startswith(MEMORY):
            item = item[len(MEMORY):]
        if item.startswith("m:"):
            mids.append(item)
        elif item.startswith("stack:"):
            rel = item[len("stack:"):]
            pages.append(rel if rel.endswith(".md") else rel+".md")
        elif item:
            raise ValueError(f"not a memory or a page: {item!r} (m:<id> or stack:<kind>/<slug>)")
    return list(dict.fromkeys(mids)), list(dict.fromkeys(pages))


def _sentences(text):
    text = str(text or "")
    out = [text] if len(text) >= MIN_NEEDLE else []
    out += [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if len(s.strip()) >= SENTENCE]
    return out


def _page(rel):
    """(page rel, its own needles): its paths and refs, its id ref, and its paragraphs."""
    import lucytop.knowledge.stacks as lucy_stacks
    stem = rel[:-3]
    out = [rel, stem, "stack:"+rel, "stack:"+stem]
    try:
        page = lucy_stacks.read(rel)
        if isinstance(page.meta.get("id"), str):
            out.append("stack:"+page.meta["id"])
        paras = [p.strip() for p in re.split(r"\n\s*\n", page.body or "") if len(p.strip()) >= MIN_NEEDLE]
        out += [s for p in paras[:PAGE_NEEDLES] for s in _sentences(p)][:PAGE_NEEDLES]
    except Exception:
        pass   # gone or unreadable: its paths still match
    return out


def _texts(row):
    """A memory's texts: its own and every earlier one in its history."""
    out = [row["text"]]
    for step in json.loads(row["history"] or "[]") if row["history"] else []:
        for f in (step.get("from") if isinstance(step, dict) else None) or []:
            if isinstance(f, dict) and f.get("text"):
                out.append(f["text"])
    return out


def _like_any(col, needles):
    return " OR ".join(f"instr({col}, ?) > 0" for _ in needles)


def _batches(needles, n=50):
    for i in range(0, len(needles), n):
        yield needles[i:i+n]


def _citing(db, rel, passages):
    """A passage's erase among what cites its page: (memories that go, memories kept). Machine-made gists and summaries
    of the page all go (rewritten from what is left); one the owner or a voice stated goes only when it holds the
    passage's meaning words or recall calls it a strong match for it (find's selection), else it is kept."""
    import lucytop.knowledge.recall as lucy_recall
    refs = {"stack:"+rel, "stack:"+rel[:-3]}
    ids = {r[0][len(MEMORY):] for r in db.execute(f"SELECT item FROM lineage WHERE source IN ({','.join('?'*len(refs))})",
                                                  sorted(refs)) if r[0].startswith(MEMORY+"m:")}
    for ref in refs:
        ids |= {r[0] for r in db.execute("SELECT id FROM memories WHERE instr(sources, ?) > 0", (json.dumps(ref),))}
    text = " ".join(passages)
    want = meaning(text)
    try:
        strong = {h.get("cite", "")[len(MEMORY):] for h in lucy_recall.recall(text, kinds=["memory"], k=FIND_K, local=True, quiet=True)
                  if h.get("strength") in TAKEN}
    except Exception:
        strong = set()
    go, keep = [], []
    for mid in sorted(ids):
        r = db.execute("SELECT text, sources, hints FROM memories WHERE id=?", (mid,)).fetchone()
        if r is None:
            continue
        first = (json.loads(r[1] or "[]") or [""])[0]
        hints = json.loads(r[2] or "{}") if (r[2] or "").startswith("{") else {}
        machine = first in ("auto", "librarian") or bool(hints.get("auto") or hints.get("summary"))
        (go if machine or says(want, r[0]) or mid in strong else keep).append(mid)
    return go, keep


def plan(items, *, passages=(), texts=(), db=None) -> dict:
    """What erasing items would remove, without writing anything: {"targets", "memories" (ids), "derived" (other refs),
    "revive" (ids that come back active), "pages", "passages", "needles", "rows" ({table: n} of tombstoned rows)}.
    passages: texts to cut from the one page in items instead of erasing the page; texts: the exact texts of the
    owner's earlier lines and experience items `forget <what>` selected (find), erased wherever they are held."""
    mids, pages = _parse(items)
    said = [t for t in dict.fromkeys(lucy_store.mask_text(str(t))[0].strip() for t in texts or ()) if len(t) >= SAID]
    passages = [lucy_store.mask_text(str(p))[0].strip() for p in passages or () if str(p).strip()]
    if passages and (mids or len(pages) != 1):
        raise ValueError("a passage is erased from exactly one page")
    import lucytop.storage.relay as lucy_relay
    own = db is None
    db = lucy_store.open_db() if own else db
    try:
        rows = {}
        for mid in mids:
            r = db.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
            if r is None:
                raise ValueError(f"no memory {mid}")
        erased, derived, needles = set(), [], list(said)
        for rel in pages:
            needles += passages or _page(rel)
        frontier = [MEMORY+m for m in mids]+["stack:"+rel for rel in pages]
        todo, kept, rewrite = set(mids), [], []
        if passages:   # the passage is forgotten, not the page (design partner): its machine gists go and are rewritten
            frontier = []
            gists, kept = _citing(db, pages[0], passages)
            todo |= set(gists)
            rewrite = sorted(gists)
        for mid in list(todo):   # the explicit targets' history: the memories they superseded
            stack = [mid]
            while stack:
                for (prev,) in db.execute("SELECT id FROM memories WHERE supersedes=?", (stack.pop(),)):
                    if prev not in todo:
                        todo.add(prev)
                        stack.append(prev)
        for _ in range(ROUNDS):
            new = {m for m in todo if m not in erased}
            for mid in new:
                r = db.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
                needles.append(mid)   # a part of a memory has no row of its own here: its id still goes
                if r is not None:
                    rows[mid] = r
                    needles += [MEMORY+mid]+[s for t in _texts(r) for s in _sentences(t)]
            erased |= new
            refs = frontier+[MEMORY+m for m in new]
            frontier = []
            found = lucy_lineage.derived(db, refs)
            for ref in found:
                if ref.startswith(MEMORY+"m:"):
                    todo.add(ref[len(MEMORY):])
                elif ref not in derived and not ref.startswith("stack:"):
                    derived.append(ref)
            for mid in new:   # rows from before lineage: their history names what they were made from
                for (other,) in db.execute("SELECT id FROM memories WHERE instr(history, ?) > 0", (json.dumps(mid),)):
                    todo.add(other)
            needles = list(dict.fromkeys(n for n in needles if n))[:MAX_NEEDLES]
            texts = [n for n in needles if len(n) >= MIN_NEEDLE]
            for batch in _batches(texts):   # a memory quoting an erased text goes too
                for (other,) in db.execute(f"SELECT id FROM memories WHERE {_like_any('text', batch)}", batch):
                    todo.add(other)
            for rel in pages if not passages else ():   # a page's gists and memories made from it
                for (other,) in db.execute("SELECT id FROM memories WHERE instr(sources, ?) > 0", (json.dumps("stack:"+rel[:-3], ensure_ascii=False),)):
                    todo.add(other)
                for (other,) in db.execute("SELECT id FROM memories WHERE instr(sources, ?) > 0", (json.dumps("stack:"+rel, ensure_ascii=False),)):
                    todo.add(other)
            led = [r[0] for r in db.execute("SELECT DISTINCT cause FROM graph.ideas WHERE cause IS NOT NULL")]   # an idea that came of a message that goes
            for batch in _batches(lucy_relay.log_of(db).holding(led, needles)):
                todo |= {r[0] for r in db.execute(f"SELECT id FROM graph.ideas WHERE cause IN ({','.join('?'*len(batch))})", batch)}
            if todo <= erased:
                break
        needles += derived
        needles = list(dict.fromkeys(said+[n for n in needles if n]))[:MAX_NEEDLES+len(said)]   # selected texts never cut
        revive = sorted(r[0] for r in db.execute(
            f"SELECT id FROM memories WHERE status='superseded' AND supersedes IN ({','.join('?'*len(erased)) or 'NULL'})",
            sorted(erased)) if r[0] not in erased)
        counts = {}
        for table, cols in _columns(db):
            n = _matching(db, table, cols, needles, count=True)
            if n:   # a line in the journal's old table and its own file is one line
                name = _name(table)
                counts[name] = max(counts.get(name, 0), n)
        return {"targets": [MEMORY+m for m in mids]+["stack:"+r for r in pages]+(["owner-words"] if said else []),
                "said": said, "memories": sorted(erased),
                "derived": derived, "revive": revive, "pages": pages, "passages": passages, "needles": needles,
                "rows": counts, "summaries": sorted(m for m in erased if m not in mids and m in rows),
                "rewrite": rewrite, "kept": [m for m in kept if m not in erased]}
    finally:
        if own:
            db.close()


def describe(p) -> str:
    """The ⚠ card's words: what the erase removes, e.g. "will erase: 3 memories, 1 summary, 2 lines in people/x.md and
    their history"."""
    bits = []
    own = len([m for m in p["memories"] if m not in p.get("summaries", ())])
    if own:
        bits.append(f"{own} memor{'y' if own == 1 else 'ies'}")
    made = len(p.get("summaries", ()))+len(p["derived"])
    if made:
        bits.append(f"{made} summar{'y' if made == 1 else 'ies'} or derived item{'' if made == 1 else 's'}")
    for rel in p["pages"]:
        bits.append(f"{len(p['passages'])} passage{'' if len(p['passages']) == 1 else 's'} in {rel}" if p["passages"]
                    else f"the page {rel}")
    lines = sum(p["rows"].values())
    if lines:
        bits.append(f"{lines} line{'' if lines == 1 else 's'} of journal, streams and events (tombstoned)")
    if not bits:
        return "nothing to erase"
    return "will erase: "+", ".join(bits)+" and their history"+(" (Stacks history rewritten)" if p["pages"] else "")


def _columns(db):
    """[(table, [text columns])] of state.sqlite3 rows an erase tombstones (KEEP left out; primary keys never)."""
    out = []
    for where in ("main", "record"):   # record: the journal's own file, beside the live store (storage/beside.py)
        if where not in {r[1] for r in db.execute("PRAGMA database_list")}:
            continue
        for (table,) in db.execute(f"SELECT name FROM {where}.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            if table in KEEP or table.endswith(("_fts", "_data", "_idx", "_config", "_docsize", "_content")):
                continue
            cols = [r[1] for r in db.execute(f"SELECT * FROM pragma_table_info('{table}', '{where}')")
                    if not r[5] and (r[2] or "").upper() in ("TEXT", "", "BLOB")]
            if cols:
                out.append((f'{where}."{table}"', cols))
    return out


def _name(table):
    return table.split('"')[1]


def _escaped(needles):
    """needles and their JSON-escaped forms (a payload stores "→" as \\u2192, a quote as \\")."""
    return list(dict.fromkeys([*needles, *(json.dumps(n)[1:-1] for n in needles)]))


def _matching(db, table, cols, needles, count=False):
    """Rowids (or their count) of table rows where one of cols holds one of needles (or its JSON form)."""
    needles = _escaped(needles)
    found = set()
    for col in cols:
        for batch in _batches(needles):
            found |= {r[0] for r in db.execute(f'SELECT rowid FROM {table} WHERE {_like_any(col, batch)}', batch)}
    return len(found) if count else found


def _scrub_state(db, needles, target, by, now):
    """Tombstone every column of state rows (KEEP aside) holding a needle. Returns {table: rows}."""
    stone, stone_json = tombstone(target, by, now), json.dumps({"forgotten": target, "by": by, "at": round(now, 3)})
    needles, counts = _escaped(needles), {}
    for table, cols in _columns(db):
        for col in cols:
            for batch in _batches(needles):
                rows = db.execute(f'SELECT rowid, "{col}" FROM {table} WHERE {_like_any(col, batch)}', batch).fetchall()
                for rowid, value in rows:
                    text = str(value or "").lstrip()
                    new = stone_json if text.startswith(("{", "[")) else stone
                    db.execute(f'UPDATE {table} SET "{col}"=? WHERE rowid=?', (new, rowid))
                    counts[_name(table)] = counts.get(_name(table), 0)+1
                if _name(table) == "actions" and rows:   # an open Decision that held it can never be carried out now
                    db.executemany("UPDATE actions SET state='stale', note=? WHERE rowid=? AND state IN "
                                   "('proposed','approved')", [(stone, r[0]) for r in rows])
    return counts


def _scrub_meta(db, needles, erased):
    """State meta: erased ids out of the memory clusters; other values holding a needle lose those keys or entries."""
    import lucytop.knowledge.memory as lucy_memory
    needles = _escaped(needles)
    for key, value in db.execute("SELECT key, value FROM meta").fetchall():
        if key.startswith(lucy_memory.CLUSTER):
            c = lucy_memory._loads(value, None)
            if isinstance(c, dict) and set(c.get("m") or ()) & erased:
                left = [m for m in c["m"] if m not in erased]
                if left:
                    db.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps({**c, "m": left}), key))
                else:
                    db.execute("DELETE FROM meta WHERE key=?", (key,))
                lucy_memory._set_meta(db, lucy_memory.DIRTY, True)
            continue
        if key.startswith((JOB, EVALS, COPIES)) or not any(n in str(value) for n in needles):
            continue
        got = lucy_memory._loads(value, None)
        if isinstance(got, dict):
            kept = {k: v for k, v in got.items() if not any(n in str(k) or n in json.dumps(v) for n in needles)}
            db.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps(kept), key))
        elif isinstance(got, list):
            kept = [v for v in got if not any(n in json.dumps(v) for n in needles)]
            db.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps(kept), key))
        else:
            db.execute("DELETE FROM meta WHERE key=?", (key,))


def _mind(p, now, db=None):
    """Erase from the mind's two files, the ideas (mind.sqlite3) and the machine as sensed (world.sqlite3), or from db, a connection to
    one of them, and the ideas beside it: the erased items' rows, nodes, edges, activation and anticipation, and every row holding an erased text.
    Returns rows deleted."""
    import lucytop.knowledge.mind as lucy_mind
    n = 0 if db is None else _mind_file(p, db)
    for file in (lucy_graph.path(), lucy_mind.path()) if db is None else [Path(r[2]) for r in db.execute("PRAGMA database_list") if r[1] == "graph"]:
        if file.is_file() and not file.is_symlink():
            with contextlib.closing(lucy_db.connect(file, "mind", "rw", timeout=lucy_config.number("mind.busy_timeout_ms", 5000)/1000)) as db:
                n += _mind_file(p, db)
    return n


def _mind_file(p, db):
    nodes = [MEMORY+m for m in p["memories"]]+list(p["derived"])+[n for rel in p["pages"] if not p["passages"]
                                                                   for n in ("stack:"+rel, "stack:"+rel[:-3])]
    n = 0
    with db:
        tables = [r[0] for r in db.execute("SELECT name FROM main.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        for table, cols in lucy_graph.TABLES.items() if "ideas" in tables else ():   # gone now; made again from the log once it has forgotten (copies)
            for col in {"ideas": ("id",), "idea_revisions": ("idea",), "links": ("src", "dst"), "lineage": ("item", "source")}.get(table, ("idea",)):
                for batch in _batches([*p["memories"], *(x.removeprefix(MEMORY) for x in p["derived"]), *nodes]):
                    n += db.execute(f"DELETE FROM main.{table} WHERE {col} IN ({','.join('?'*len(batch))})", batch).rowcount
        for batch in _batches(nodes) if "nodes" in tables else ():
            marks = ",".join("?"*len(batch))
            n += db.execute(f"DELETE FROM main.nodes WHERE id IN ({marks})", batch).rowcount
            n += db.execute(f"DELETE FROM main.edges WHERE src IN ({marks}) OR dst IN ({marks})", batch+batch).rowcount
        for table in tables:
            cols = [r[1] for r in db.execute(f"SELECT * FROM main.pragma_table_info('{table}')") if (r[2] or "").upper() in ("TEXT", "")]
            for col in cols:
                for batch in _batches(_escaped(p["needles"])):
                    if table == "nodes":
                        gone = [r[0] for r in db.execute(f"SELECT id FROM main.nodes WHERE {_like_any(col, batch)}", batch)]
                        for g in _batches(gone):
                            marks = ",".join("?"*len(g))
                            n += db.execute(f"DELETE FROM main.edges WHERE src IN ({marks}) OR dst IN ({marks})", g+g).rowcount
                    n += db.execute(f'DELETE FROM main."{table}" WHERE {_like_any(col, batch)}', batch).rowcount
    return n


def _marked(kdb, docs, needles):
    """The library items an erased correction marked (meta corrected_by: a doc job names or one holding its texts):
    [(doc id, meta, text, the corrections left standing)]. Their mark goes with the correction."""
    import lucytop.knowledge.recall as lucy_recall
    gone = set(docs)
    for batch in _batches(list(needles)):
        gone |= {d for (d,) in kdb.execute(f"SELECT DISTINCT doc FROM chunks WHERE {_like_any('text', batch)}", batch)}
    out = []
    for did, meta in kdb.execute("SELECT id, meta FROM docs WHERE instr(meta, '\"corrected_by\"') > 0").fetchall():
        m = json.loads(meta or "{}")
        by = lucy_recall.corrections(m)
        if set(by) & gone and did not in gone:
            text = kdb.execute("SELECT text FROM chunks WHERE doc=? LIMIT 1", (did,)).fetchone()
            out.append((did, m, text[0] if text else did, [c for c in by if c not in gone]))
    return out


def library(kdb, engines, job) -> set:
    """Erase from the library and the engines: the docs job names, every chunk holding one of its texts (FTS rows and
    unshared vectors with it), and their engine rows (memory:<id> and chunk rows). Returns the chunk ids dropped."""
    import lucytop.knowledge.library as lucy_library
    docs, needles = list(job.get("docs") or ()), list(job.get("needles") or ())
    with lucy_library.write(kdb):
        for did, m, _, left in _marked(kdb, docs, needles):   # only its marks go; with none left, the confidence before
            if left:
                m["corrected_by"] = left
            else:
                m["conf"] = m.pop("conf_was", None) or "unconfirmed"
                m.pop("corrected_by", None)
            kdb.execute("UPDATE docs SET meta=? WHERE id=?", (json.dumps(m, sort_keys=True), did))
        rows = set()
        for batch in _batches(docs):
            rows |= set(kdb.execute(f"SELECT rowid, id, hash FROM chunks WHERE doc IN ({','.join('?'*len(batch))})",
                                    batch).fetchall())
        for batch in _batches(needles):
            rows |= set(kdb.execute(f"SELECT rowid, id, hash FROM chunks WHERE {_like_any('text', batch)}", batch).fetchall())
        lucy_library._drop_chunks(kdb, sorted(rows))
        if kdb.execute("SELECT 1 FROM sqlite_master WHERE name='item_vecs'").fetchone():   # backups before M4 have neither
            lucy_library.drop_items(kdb, [MEMORY+m for m in job.get("memories") or ()])
            for batch in _batches(needles):
                kdb.execute(f"DELETE FROM fingerprints WHERE {_like_any('summary', batch)} OR {_like_any('key', batch)}", batch+batch)
        for batch in _batches(docs):
            kdb.execute(f"DELETE FROM docs WHERE id IN ({','.join('?'*len(batch))})", batch)
        for batch in _batches(needles):   # a doc whose title or meta held it
            kdb.execute(f"DELETE FROM docs WHERE {_like_any('title', batch)} OR {_like_any('meta', batch)}", batch+batch)
        kdb.execute("DELETE FROM docs WHERE id NOT IN (SELECT DISTINCT doc FROM chunks) AND source IN ('memories', 'stacks')")
    chunk_ids = {r[1] for r in rows}
    _drop_rows(engines, job, chunk_ids)
    return chunk_ids


def _drop_rows(engines, job, chunk_ids):
    gone = [MEMORY+m for m in job.get("memories") or ()]
    for engine in engines:
        if engine is not None:
            engine.remove(gone+[i for i in engine.ids() if i.rsplit(":", 1)[0] in chunk_ids])


def _files(job, chunk_ids, skip=()):
    """Rewrite each space's snapshot file (spaces in skip aside: a running librarian's own engines) without the job's
    memory rows and the dropped chunks' rows (same model and dim; numpy only when there is a file)."""
    import lucytop.knowledge.spaces as lucy_spaces
    for space in lucy_spaces.SPACES:
        path = lucy_spaces.snapshot(space)
        if space in skip or not path.exists():
            continue
        import numpy as np
        import lucytop.knowledge.engine as lucy_engine
        with np.load(path, allow_pickle=False) as snap:
            model, dim = str(snap["model"]), int(snap["dim"])
        engine = lucy_engine.NumpyEngine(model, dim)
        engine.load(path)
        before = engine.size
        _drop_rows([engine], job, chunk_ids)
        if engine.size != before:
            engine.save(path)


def _here(job):
    """No librarian: the library's part here (deleting chunks needs no model), then the snapshot files."""
    import lucytop.knowledge.library as lucy_library
    chunk_ids = set()
    if lucy_library.path().exists():
        kdb = lucy_library.connect()
        try:
            chunk_ids = library(kdb, [], job)
        finally:
            kdb.close()
    _files(job, chunk_ids)


def owe(db, key):
    """The library and vectors part of erase job key (state meta), or None when it is done."""
    row = db.execute("SELECT value FROM meta WHERE key=?", (JOB+str(key),)).fetchone()
    return json.loads(row[0]) if row else None


def serve(librarian, key):
    """The librarian's side (a recall.sock request {"erase": key}): the job in state meta, done on its engines under its
    lock and its snapshots saved at once; the job row deleted. A key with no job erases nothing."""
    import lucytop.knowledge.library as lucy_library
    db = lucy_store.open_db()
    try:
        job = owe(db, key)
        if job is None:
            return {"erased": 0}
        kdb = lucy_library.connect()
        try:
            with librarian.lock:
                gone = library(kdb, list(librarian.engines.values()), job)
        finally:
            kdb.close()
        librarian.dirty |= set(librarian.engines)
        librarian.save_snapshots(force=True)
        _files(job, gone)   # legacy caches can still exist after the vec0 migration
        n = len(gone)
        with db:
            db.execute("DELETE FROM meta WHERE key=?", (JOB+str(key),))
        return {"erased": n}
    finally:
        db.close()


def pending(librarian):
    """At the librarian's start: every erase job still owed (state meta JOB*) done on its engines and library."""
    db = lucy_store.open_db()
    try:
        keys = [k[len(JOB):] for (k,) in db.execute("SELECT key FROM meta WHERE key LIKE ?", (JOB+"%",))]
    finally:
        db.close()
    for key in keys:
        serve(librarian, key)
    db = lucy_store.open_db()
    try:
        evals(db)
    finally:
        db.close()


def evals(db, now=None):
    """Every erase the evaluation copies still owe, done on each file under <data folder>/evals (knowledge/evals.py forget)."""
    for key, value in db.execute("SELECT key, value FROM meta WHERE key LIKE ?", (EVALS+"%",)).fetchall():
        import lucytop.knowledge.evals as lucy_evals
        try:
            lucy_evals.forget(json.loads(value), now)
        except OSError:   # still owed: done at the next erase or librarian start
            continue
        with db:
            db.execute("DELETE FROM meta WHERE key=?", (key,))


def copies(db, now=None, backups=True):
    """What the log and the backups still owe the owner's erases. The log's part is done at once; the backups' can take
    minutes, so the collector does it (storage/backup.py Nightly) unless backups. How many erases are still owed."""
    import lucytop.storage.backup as lucy_backup
    import lucytop.storage.relay as lucy_relay
    owed = 0
    for key, value in db.execute("SELECT key, value FROM meta WHERE key LIKE ?", (COPIES+"%",)).fetchall():
        job = json.loads(value)
        try:
            if "log" not in job:
                job["log"] = lucy_relay.log_of(db).forget(job["needles"], by=job["by"], target=job["target"], now=now)
                lucy_graph.rebuild(lucy_relay.log_of(db))   # what is left of the log is what the graph holds
                with db:
                    db.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps(job), key))
            if backups:
                lucy_backup.forget(job, now)
            elif lucy_backup.any_kept():
                owed += 1
                continue
        except (sqlite3.Error, OSError, lucy_backup.Refused):   # in use, or the disk isn't there: later
            owed += 1
            continue
        with db:
            db.execute("DELETE FROM meta WHERE key=?", (key,))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?, '1')", (COMPACT,))
    if backups and db.execute("SELECT 1 FROM meta WHERE key=?", (COMPACT,)).fetchone():
        _compact(db)
    return owed


def _compact(db):
    """A deleted row's bytes can stay in its page and its words in the index: the stores are rewritten whole, after which
    none hold them (seconds; readers go on meanwhile). Not now when one is in use."""
    import lucytop.knowledge.mind as lucy_mind
    try:
        lucy_store.compact(db)
        for file, profile in ((lucy_config.data_dir()/"journal.sqlite3", "journal"), (lucy_graph.path(), "mind"), (lucy_mind.path(), "mind"), (lucy_config.data_dir()/"knowledge.sqlite3", "knowledge")):
            if file.is_file():
                with contextlib.closing(lucy_db.connect(file, profile, "rw")) as other:
                    if profile == "knowledge":
                        with other:
                            other.execute("INSERT INTO fts(fts) VALUES('optimize')")
                    other.execute("PRAGMA temp_store=FILE")
                    lucy_store.compact(other)
    except sqlite3.OperationalError:
        return
    with db:
        db.execute("DELETE FROM meta WHERE key=?", (COMPACT,))


def finish(db, key, wait=None):
    """Have the job done now: by the running librarian (bounded by knowledge.recall_wait x 4), else here."""
    import lucytop.knowledge.recall as lucy_recall
    if owe(db, key) is None:
        return "done"
    got = lucy_recall.ask({"erase": key}, wait if wait is not None else float(lucy_config.get("knowledge.recall_wait"))*4)
    if got is not None and owe(db, key) is None:
        return "librarian"
    try:
        _here(owe(db, key))
    except ImportError:   # no numpy here: the library can't be opened; the librarian does the job at its start
        return "owed"
    with db:
        db.execute("DELETE FROM meta WHERE key=?", (JOB+str(key),))
    return "here"


def _views(needles, stone):
    """The rebuildable views (<data folder>/views/*.md) lose every line that quotes an erased text."""
    import lucytop.plane.toolhost as lucy_toolhost
    lucy_toolhost.forget(needles)   # what tools printed and made (<data folder>/artifacts)
    folder = lucy_config.data_dir()/"views"
    if not folder.is_dir():
        return
    for path in folder.iterdir():
        if path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if any(n in text for n in needles):
            lines = [stone if any(n in line for n in needles) else line for line in text.split("\n")]
            path.write_text("\n".join(lines), encoding="utf-8")


def _in_voice_pane():
    import lucytop.plane.chat as lucy_chat
    try:
        return lucy_chat.in_voice_pane()
    except Exception:
        return True   # fail closed: unknown counts as a voice's pane


def erase(items, *, by, passages=(), texts=(), now=None, db=None, mind_db=None, library_db=None, engines=None) -> dict:
    """The owner's forget (module doc): plan, then erase everywhere. by: the owner door (DOORS); anything else, or a
    call from inside a voice's pane, is refused before anything is read. db, mind_db, library_db and engines: open
    stores to erase from (an in-process caller's; default the data folder's and the librarian's). Returns the plan with
    "done" counts."""
    import lucytop.knowledge.memory as lucy_memory
    if by not in DOORS:
        raise Refused(f"erasing is the owner's (from {', '.join(DOORS)}), not {by!r}'s: a voice files an erase Decision")
    if os.environ.get("LUCY_PANE") or _in_voice_pane():
        raise Refused("erasing is the owner's: refused inside a voice's pane")
    now = time.time() if now is None else now
    own = db is None
    db = lucy_store.open_db() if own else db
    try:
        p = plan(items, passages=passages, texts=texts, db=db)
        target = p["targets"][0] if p["targets"] else "?"
        erased = set(p["memories"])
        key = f"{int(now*1000)}-{os.getpid()}"
        with db:
            marks = ",".join("?"*len(erased)) or "NULL"
            ids = sorted(erased)
            for mid in p["revive"]:
                lucy_memory._change(db, mid, src=lucy_message.door(by), state="live")
            db.execute(f"DELETE FROM main.memory_links WHERE src IN ({marks}) OR dst IN ({marks})", ids+ids)
            db.execute(f"DELETE FROM main.memories WHERE id IN ({marks})", ids)
            lucy_lineage.drop(db, [MEMORY+m for m in erased]+p["derived"]+["stack:"+r for r in p["pages"] if not p["passages"]])
            rows = _scrub_state(db, p["needles"], target, by, now)
            _scrub_meta(db, p["needles"], erased)
            docs = [MEMORY+m for m in erased]+["stack:"+r for r in p["pages"] if not p["passages"]]
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (JOB+key, json.dumps(
                {"memories": ids, "docs": docs, "needles": p["needles"]})))
            whole = {"memories": ids, "derived": list(p["derived"]), "pages": list(p["pages"]), "passages": list(p["passages"]),
                     "docs": docs, "needles": p["needles"], "target": target, "by": by}
            if (lucy_config.data_dir()/"evals").is_dir():   # Beta 3 M0: the frozen copies forget too
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (EVALS+key, json.dumps(whole)))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (COPIES+key, json.dumps(whole)))   # M1b: the log and the backups
            lucy_journal.record_now(db, "user" if by != "control" else "control", "action", tombstone(target, by, now),
                                    refs={"forgotten": target, "by": by, "at": round(now, 3)})
            lucy_store.publish(db, "knowledge.erased", "owner", {"forgotten": target, "by": by, "at": round(now, 3),
                                                                 "memories": len(erased)}, commit=False, src=lucy_message.door(by))
        mind = _mind(p, now, mind_db)
        stacks = None
        for rel in p["pages"]:
            import lucytop.knowledge.stackgit as lucy_stackgit
            stacks = lucy_stackgit.erase(rel, by=by, passages=p["passages"])
            if p["passages"]:   # queue a fresh gist of what is left (stacktidy.gist: its record names no current version)
                import lucytop.knowledge.stacktidy as lucy_stacktidy
                with db:
                    got = lucy_stacktidy._meta(db, lucy_stacktidy.GISTS, {}) or {}
                    if got.pop(rel, None) is not None:
                        lucy_stacktidy._set(db, lucy_stacktidy.GISTS, got)
        if library_db is not None:   # an in-process caller's own library and engines
            library(library_db, list(engines or ()), owe(db, key))
            with db:
                db.execute("DELETE FROM meta WHERE key=?", (JOB+key,))
            where = "here"
        else:
            where = finish(db, key)
        _views(p["needles"], tombstone(target, by, now))
        evals(db, now)
        owed = copies(db, now, backups=False)
        return {**p, "done": {"rows": rows, "mind": mind, "library": where, "stacks": stacks, "owed": owed}}
    finally:
        if own:
            db.close()


# The owner's chat line `forget <what>` (the Mind line, door owner-chat; parsed locally, never by a voice) ----------

FIND_K = 8          # recall hits one `forget <what>` looks at
FIND_ROWS = 2000    # journal lines and library chunks one `forget <what>` reads at most
TAKEN = ("strong",)                                 # recall's calibrated verdict that selects an item by meaning alone
WORDED = ("weak", "unmeasured", "keywords", None)   # verdicts that select only when the text holds the words (rule 1)


def meaning(text) -> set:
    """The words that carry a text's meaning: recall's own terms (its stop words and single letters dropped)."""
    import lucytop.knowledge.recall as lucy_recall
    return set(lucy_recall.terms(text, most=64))


def says(want, text) -> bool:
    """Rule 1: text holds every meaning word of what the owner asked to forget (whole words, any order)."""
    import lucytop.knowledge.recall as lucy_recall
    return bool(want) and want <= {w.casefold() for w in lucy_recall._TERM.findall(str(text or ""))}


def find(what, k=FIND_K) -> dict:
    """What `forget <what>` selects, bounded, nothing written (run off any UI thread): {"what", "items" (memory ids),
    "passages" ({page rel: [lines]}), "said" (the owner's earlier lines and experience items: exact texts), "show"
    ([(kind, text)] for the ⚠ card), "left_out" ([text] of fair matches, listed, never erased)}. An item is selected
    when recall calls it a strong match (its calibrated verdict), or when a weaker, unmeasured or keyword match, or a
    memory, journal line, library item or page line read in so many words, holds every word that carries the meaning
    of what (says). A fair match never is."""
    import lucytop.knowledge.recall as lucy_recall
    import lucytop.knowledge.stacks as lucy_stacks
    what = lucy_store.mask_text(str(what or "").strip())[0]
    want = meaning(what)
    out = {"what": what, "items": [], "passages": {}, "said": [], "show": [], "left_out": []}
    if not want:
        return out
    items, pages, docs = [], [], []
    try:
        hits = lucy_recall.recall(what, k=k, local=True, quiet=True)
    except Exception:
        hits = []
    for h in hits:
        verdict, text = h.get("strength"), h.get("text") or ""
        if verdict not in TAKEN and not (verdict in WORDED and says(want, text)):
            if verdict == "fair":
                out["left_out"].append(text)
            continue
        found = re.search(r"m:[0-9a-f]{12}", " ".join(str(h.get(x) or "") for x in ("id", "ref", "cite")))
        if h.get("kind") == "memory" and found:
            items.append(found.group(0))
        elif h.get("kind") == "stack" and h.get("ref"):
            pages.append(str(h["ref"]))
        elif h.get("id"):
            docs.append(str(h["id"]))   # an experience item (a line, an act, an episode) or another library item
    first = max(want, key=len)
    with lucy_store.connect() as db:   # in so many words: memories and the journal (the owner's earlier lines)
        for mid, text in db.execute("SELECT id, text FROM memories WHERE instr(lower(text), ?) > 0 ORDER BY created DESC "
                                    "LIMIT ?", (first, FIND_ROWS)):
            if says(want, text):
                items.append(mid)
        lines = [t for (t,) in db.execute("SELECT text FROM journal WHERE instr(lower(text), ?) > 0 ORDER BY id DESC "
                                          "LIMIT ?", (first, FIND_ROWS)) if says(want, t) and "forgotten #" not in t]
        for (payload,) in db.execute("SELECT payload FROM events WHERE instr(lower(payload), ?) > 0 ORDER BY id DESC "
                                     "LIMIT ?", (first, FIND_ROWS)):   # bus events: the texts in them that say it
            lines += [t for t in _strings(payload) if says(want, t) and "forgotten #" not in t]
        items = [m for m in dict.fromkeys(items) if db.execute("SELECT 1 FROM memories WHERE id=?", (m,)).fetchone()]
    chunks = []
    try:   # the library's items (experience: lines, acts, episodes), read only
        kdb = lucy_recall.open_library()
        try:
            for doc in dict.fromkeys(docs):
                chunks += [t for (t,) in kdb.execute("SELECT text FROM chunks WHERE doc=?", (doc,))]
            chunks += [t for (t,) in kdb.execute("SELECT c.text FROM chunks c JOIN docs d ON d.id=c.doc WHERE "
                                                 "instr(lower(c.text), ?) > 0 AND d.source NOT IN ('memories', 'stacks') "
                                                 "LIMIT ?", (first, FIND_ROWS)) if says(want, t)]
        finally:
            kdb.close()
    except Exception:
        pass   # no library: nothing of it to erase there
    for rel in dict.fromkeys(pages):
        rel = rel if rel.endswith(".md") else rel+".md"
        try:
            body = lucy_stacks.read(rel).body or ""
        except Exception:
            continue
        cut = [ln.strip() for ln in body.split("\n") if ln.strip() and says(want, ln)]
        if cut:
            out["passages"][rel] = cut
    out["items"] = items
    out["said"] = list(dict.fromkeys(lines+chunks))
    return out


def _strings(payload):
    """The string values of a JSON payload (nested), else the payload itself."""
    try:
        stack, out = [json.loads(payload)], []
    except (TypeError, ValueError):
        return [str(payload or "")]
    while stack:
        x = stack.pop()
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            stack += list(x.values())
        elif isinstance(x, list):
            stack += x
    return out


def card(found, db=None) -> list:
    """The ⚠ card's lines: every item the erase removes, one line each (memories with what cites them, the owner's
    earlier lines and experience items, page lines), then the matches left out. Never fewer than it erases. The
    owner's own sentence comes first when the erase takes one."""
    plans = [plan(found["items"], texts=found["said"], db=db)] if found["items"] or found["said"] else []
    plans += [plan(["stack:"+rel], passages=cut, db=db) for rel, cut in found["passages"].items()]   # a passage's erase
    own = lucy_store.open_db() if db is None else db   # also takes the page's gists and memories quoting it: listed too
    try:
        out, seen = [], set()
        for p in plans:
            for mid in p["memories"]:
                if mid not in seen:
                    seen.add(mid)
                    r = own.execute("SELECT text FROM memories WHERE id=?", (mid,)).fetchone()
                    rel = p["pages"][0] if p["pages"] else ""
                    out.append(f"summary of {rel} (will be rewritten without it): " if mid in p.get("rewrite", ()) else
                               ("summary" if mid in p["summaries"] else "memory")+": ")
                    out[-1] += _line(r[0] if r else mid)
        out += ["made from it: "+_line(text) for text in _derived([r for p in plans for r in p["derived"]])]
        for p in plans:   # what cites the page but not the passage: named, kept
            for mid in p.get("kept", ()):
                r = own.execute("SELECT text FROM memories WHERE id=?", (mid,)).fetchone()
                out.append("cites this page, kept: "+_line(r[0] if r else mid))
        try:   # library items an erased correction marked: their mark goes with it
            import lucytop.knowledge.recall as lucy_recall
            kdb = lucy_recall.open_library()
            try:
                needles = [n for p in plans for n in p["needles"] if len(n) >= MIN_NEEDLE]
                docs = [MEMORY+m for p in plans for m in p["memories"]]
                out += ["was marked corrected by it, mark removed: "+_line(t) for _, _, t, _ in _marked(kdb, docs, needles)]
            finally:
                kdb.close()
        except Exception:
            pass   # no library: no marks
        mine = next((t for t in found["said"] if t in _owners(own, found["said"])), None)
        out = ([SAID_BY_YOU+_line(REMEMBERED.sub("", mine))] if mine else [])+out+["said: "+_line(REMEMBERED.sub("remembered: ", t)) for t in found["said"] if t != mine]
        out += [f"line in {rel}: "+_line(t) for rel, cut in found["passages"].items() for t in cut]
        rows = sum(n for p in plans for n in p["rows"].values())
        if rows:
            out.append(f"and {rows} journal, stream and event rows quoting them, each kept only as a tombstone")
        out += ["left out (fair match, kept): "+_line(t) for t in found["left_out"]]
        return out
    finally:
        if db is None:
            own.close()


def card_for(items, db=None) -> list:
    """card() for explicit items (Lazy's `forget <id>`, Knowledge's F): every item the erase removes, one line each."""
    return card({"items": list(items), "said": [], "passages": {}, "left_out": []}, db)


OWED = " (your backups follow in a minute or two)"
SAID_BY_YOU = "you said: "
REMEMBERED = re.compile(r"^remembered m:[0-9a-f]{6,}: ")   # the journal's line for a kept memory: no raw id on the card
KINDS = (("memory: ", "memory", "memories"), ("summary", "summary", "summaries"), ("made from it: ", "thing made from it", "things made from it"),
         ((SAID_BY_YOU, "said: "), "earlier line", "earlier lines"), ("line in ", "page line", "page lines"))


def counted(lines) -> str:
    """One line in words for a card's lines: "In all: 2 memories, 1 earlier line, and their history"."""
    out = []
    for head, one, many in KINDS:
        n = sum(x.startswith(head) for x in lines)
        if n:
            out.append(f"{n} {one if n == 1 else many}")
    return "In all: "+", ".join(out)+", and their history" if out else "In all: nothing"


def _owners(db, texts):
    """Those of texts the owner wrote (the journal's user lines and what they asked Lazy), read by exact text."""
    return {t for t in texts if db.execute("SELECT 1 FROM journal WHERE text=? AND (source='user' OR (source='lazy' AND "
                                           "kind IN ('request', 'command'))) LIMIT 1", (t,)).fetchone()}


def _derived(refs):
    """What each derived ref says: a mind node's words (an idea, a label), else its kind; never its raw id."""
    import lucytop.knowledge.mind as lucy_mind
    out, mdb = [], lucy_mind.read_only()
    try:
        for ref in dict.fromkeys(refs):
            row = mdb.execute("SELECT label FROM nodes WHERE id=?", (ref,)).fetchone() if mdb is not None else None
            kind = str(ref).partition(":")[0]
            said = str(row[0]) if row and row[0] and row[0] != ref else ""
            out.append(f"{kind}, {said}" if said else f"{kind} (its words are gone)")
        return out
    finally:
        if mdb is not None:
            mdb.close()


def _line(text):
    return " ".join(str(text or "").split())


def describe_found(found, db=None) -> str:
    """The ⚠ card's question and list for `forget <what>` (the Mind line shows the list scrollable; Lazy and Knowledge
    show it in their ⚠ text)."""
    lines = card(found, db)
    erased = [x for x in lines if not x.startswith("left out")]
    if not erased:
        return "nothing to erase"
    return f"will erase {len(erased)} item{'' if len(erased) == 1 else 's'} and their history:\n"+"\n".join(lines)


def erase_found(found, *, by) -> str:
    """Erase what find() selected (after the owner's y on the ⚠ card): the memories and the selected texts, then each
    page's lines."""
    done, owed = [], 0
    if found["items"] or found["said"]:
        got = erase(found["items"], by=by, texts=found["said"])
        owed = got["done"]["owed"]
        n, said = len(got["memories"]), len(found["said"])
        done += [f"{n} memor{'y' if n == 1 else 'ies'}"] if n else []
        done += [f"{said} earlier line{'' if said == 1 else 's'}"] if said else []
    for rel, lines in found["passages"].items():
        owed = erase(["stack:"+rel], by=by, passages=lines)["done"]["owed"] or owed
        done.append(f"{len(lines)} line{'' if len(lines) == 1 else 's'} in {rel}")
    return "erased everywhere: "+", ".join(done)+(OWED if owed else "") if done else "nothing to erase"
