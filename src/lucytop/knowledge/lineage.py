"""Lineage (doc 51 mechanism 8): what every summary or derived item was made from, so the owner's forget can erase
everything that came from an item (knowledge/erase.py).

`lineage(item, source, at)`, one row per (item, source): an idea's is in the graph (Beta 3 M3, its messages' made_from), the
rest in state.sqlite3's table; read as one (storage/beside.py). Both
ends are refs "<kind>:<id>": `memory:<memory id>`, `stack:<page path>`, `doc:<library doc id>`, a mind node id
(`idea:…`, `concept:…`, `memory:…`), `event:<bus event id>`, `journal:<journal id>`. Writers: coalesce and fragment
(knowledge/memory.py), automatic and approved memories (their sources), Stacks gists (knowledge/stacktidy.py, through
auto_write and the memory Decision's sources), reflections, bridge ideas, labels and the librarian's ideas (mind nodes:
knowledge/reflect.py, knowledge/ideas.py) and the bus digests (knowledge/digest.py). Everything stored is masked.
Nothing reads lineage to decide an action; it only says where an item came from, and what to erase with it."""
import time

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store

MAX_SOURCES = 50       # sources one item records at most (a digest of a busy window, a label of a big group)
MAX_CLOSURE = 10000    # items derived() follows at most (a bound in code: never a whole-store walk)
PROVENANCE = ("auto", "owner", "user", "lucy", "luke", "librarian", "collector", "seed")   # who, not what: never a source


def ref(value):
    """A memory id ("m:…") as its ref ("memory:m:…"); a ref ("<kind>:<id>") as it is; None for a provenance word or a
    task name ("task:…"), which say who made an item, not what it was made from."""
    value = str(value or "").strip()
    if not value or value in PROVENANCE or value.startswith("task:") or ":" not in value:
        return None
    return "memory:"+value if value.startswith("m:") else value


def refs(item, sources):
    """The refs among sources that say what item was made from: masked, no repeats, at most lineage.max_sources."""
    out = []
    for s in sources or ():
        s = ref(s)
        if s and s != item and s not in out:
            out.append(s)
    return [lucy_store.mask_text(s)[0] for s in out[:lucy_config.number("lineage.max_sources", MAX_SOURCES)]]


def record(db, item, sources, now=None, *, commit=False):
    """item was made from sources: one row each (masked, deduplicated, at most lineage.max_sources), inside the caller's
    transaction unless commit. Sources that are not refs (ref() None) and the item itself are skipped. Returns how many
    rows were new."""
    item = ref(item)
    if item is None:
        return 0
    now = time.time() if now is None else now
    rows = refs(item, sources)
    if not rows:
        return 0
    def write(d):
        return sum(d.execute("INSERT OR IGNORE INTO main.lineage(item, source, at) VALUES(?,?,?)",
                             (lucy_store.mask_text(item)[0], s, now)).rowcount for s in rows)
    if commit:
        with db:
            return write(db)
    return write(db)


def sources(db, item) -> list:
    """What item was made from, oldest first."""
    return [r[0] for r in db.execute("SELECT source FROM lineage WHERE item=? ORDER BY at, rowid", (ref(item) or item,))]


def derived(db, refs) -> list:
    """Every item made, directly or through other derived items, from any of refs (refs themselves left out), in the
    order found; at most MAX_CLOSURE."""
    seen, out, todo = set(refs), [], [ref(r) or r for r in refs]
    seen |= set(todo)
    while todo and len(out) < MAX_CLOSURE:
        batch, todo = todo[:500], todo[500:]
        marks = ",".join("?"*len(batch))
        for (item,) in db.execute(f"SELECT DISTINCT item FROM lineage WHERE source IN ({marks})", batch):
            if item not in seen:
                seen.add(item)
                out.append(item)
                todo.append(item)
    return out[:MAX_CLOSURE]


def drop(db, refs) -> int:
    """Inside the caller's transaction: every row naming one of refs as item or source (the owner's erase only)."""
    refs = list(dict.fromkeys(ref(r) or r for r in refs))
    n = 0
    for i in range(0, len(refs), 500):
        batch = refs[i:i+500]
        marks = ",".join("?"*len(batch))
        n += db.execute(f"DELETE FROM main.lineage WHERE item IN ({marks}) OR source IN ({marks})", batch+batch).rowcount
    return n


def note(mind, item, sources, now=None):
    """Record a mind-made item's sources (an idea, a reflection, a concept label) in the state's lineage, best effort: a
    state that can't be written now never stops the mind (its rows still name what they cite, which an erase also
    scans)."""
    try:
        st = mind.state()
        own = not st.in_transaction
        record(st, item, sources, now)
        if own:
            st.commit()
    except Exception:
        pass
