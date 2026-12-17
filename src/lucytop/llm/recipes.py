"""Context recipes: per LLM profile, which context fields its payload carries (config/data/context_recipes.yaml, its
header is the recipe schema). Each field comes from one source in SOURCES, is masked and cut at a line boundary to its
max_bytes before any JSON encoding, so a payload is never cut. Store reads share one connection per assemble(), never
create the store, and give nothing when it is missing, locked or unreadable. Reads of the summary, the journal and the
changes are cached per source until an event that changes them (summary.built, journal.*, state.changed.*).

The cloud boundary (plan 42 T3): recall and stacks hit only what knowledge/stacks.py cloud_ok allows, unless every
route of the profile is local (llm/gateway.py local_profile); then a hit a cloud model may not see is kept, under
stacks.LOCAL_MARK (both forms of the local-only fence), so the gateway refuses it on any non-loopback route. The route
is the profile the payload is sent through (assemble's llm_profile: a task's own profile), not the recipe's name."""
import json
import re
import sqlite3
import threading
import time

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.store as lucy_store

FILE = "config/data/context_recipes.yaml"
FIELD = re.compile(r"[a-z][a-z0-9_]{0,39}")
ARG = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}")
MIN_BYTES = 64
NEEDS_ARG = ("summary.section", "task_result", "tool")
STACKS_K = 3   # default of stacks.context.k
RECALL_K, RECALL_K_MAX, MEMORIES_K, MEMORIES_K_MAX = 5, 20, 20, 50
KINDS = re.compile(r"[a-z][a-z0-9_]{0,39}(?:\s*,\s*[a-z][a-z0-9_]{0,39}){0,19}")
VOICES = ("lucy", "luke")
# The cached reads and the event topics that invalidate them.
TOPICS = {"summary": ("summary.built",), "journal": ("journal.*",), "changes": ("state.changed.*",)}

_lock = threading.Lock()
_cache = {}   # (store path, read key) -> (stamp, data)


def recipe(profile):
    """The recipe for a profile (base file plus personal overrides); ValueError when there is none."""
    found = (lucy_config.load(FILE).get("recipes") or {}).get(profile)
    if not isinstance(found, dict):
        raise ValueError(f"no context recipe for {profile!r}")
    return found


def _stamp(db, kind):
    return tuple(db.execute("SELECT MAX(id) FROM events WHERE topic GLOB ?", (t,)).fetchone()[0] for t in TOPICS[kind])


def _cached(ctx, kind, key, read):
    """read(db) once per (store, key) until an event of kind's topics arrives."""
    db = ctx["db"]
    if db is None:
        return None
    stamp, slot = _stamp(db, kind), (ctx["path"], kind, key)
    with _lock:
        hit = _cache.get(slot)
    if hit and hit[0] == stamp:
        return hit[1]
    data = read(db)
    with _lock:
        _cache[slot] = (stamp, data)
    return data


def _summary(ctx):
    """(core, [sections]) as lucy_summary.everything reads them, over the assemble's connection."""
    import lucytop.plane.summary as lucy_summary

    def read(db):
        rows = db.execute("SELECT ref, text, meta FROM documents WHERE kind='summary' AND host=?", (ctx["host"],)).fetchall()
        secs = [lucy_summary._section(r) for r in rows]
        return next((s for s in secs if s.name == "core"), None), [s for s in secs if s.name != "core"]
    return _cached(ctx, "summary", "all", read) or (None, [])


def _core(ctx, arg, entry):
    core = _summary(ctx)[0]
    return core.text if core else ""


def _section(ctx, arg, entry):
    sec = next((s for s in _summary(ctx)[1] if s.name == arg), None)
    return sec.text if sec else ""


def _matched(ctx, arg, entry):
    """Lazy's machine_reference: the core plus the summary.lazy_sections sections sharing a term with the request, or
    None (no summary, or no terms in the request)."""
    from lucytop.lazy.optimize import terms
    keys = terms(ctx["request"] or "")
    core, secs = _summary(ctx)
    if not keys or not core or not core.text:
        return None
    scored = []
    for sec in secs:
        labels = set()
        for line in sec.text.splitlines():
            if not line.startswith("## "):
                labels |= terms(re.split(r"[:=]|\s{2,}", line, maxsplit=1)[0])
        score = len(keys & (terms(sec.name) | labels))
        if score:
            scored.append((-score, sec.name, sec.text))
    limit, room, sections = int(lucy_config.get("summary.lazy_sections")), int(entry["sections_bytes"]), {}
    for _, name, text in sorted(scored)[:max(0, limit)]:
        text = cut(mask(text), room) if room >= MIN_BYTES else ""
        room -= len(text.encode())
        sections[mask(name)] = text
    return {"source": "summary", "as_of": core.as_of, "core": cut(mask(core.text), int(entry["max_bytes"])),
            "matched": bool(scored or keys & terms(core.text)), "sections": sections}


def _since(entry):
    import lucytop.plane.readers as lucy_plane
    return lucy_plane.parse_since(str(entry.get("since") or "24h"), time.time())


def _journal(ctx, arg, entry):
    import lucytop.plane.journal as lucy_journal
    rows = _cached(ctx, "journal", "rows", lambda db: [dict(r) for r in db.execute(
        "SELECT id, at, source, kind, episode, text FROM journal WHERE host=? ORDER BY at DESC, id DESC LIMIT ?",
        (ctx["host"], int(lucy_config.get("journal.view_rows")))).fetchall()]) or []
    since = _since(entry)
    return "\n".join(lucy_journal.format_timeline([r for r in reversed(rows) if r["at"] >= since], time.time()))


def _changes(ctx, arg, entry):
    import lucytop.plane.readers as lucy_plane
    limit = int(lucy_config.get("summary.changes_rows"))
    rows = _cached(ctx, "changes", "rows", lambda db: [dict(r) for r in db.execute(
        "SELECT at, job, kind, label, before, after FROM changes WHERE host=? ORDER BY at DESC, rowid DESC LIMIT ?",
        (ctx["host"], limit)).fetchall()]) or []
    since = _since(entry)
    found = [r for r in rows if r["at"] >= since]
    return "\n".join(lucy_plane.format_changes(found, time.time(), total=int(lucy_config.get("summary.changes_chars"))))


def _events(ctx, arg, entry):
    import lucytop.plane.bus as lucy_bus
    if ctx["db"] is None:
        return ""
    rows = ctx["db"].execute("SELECT id, at, topic, source, payload FROM events WHERE topic GLOB ? ORDER BY id DESC LIMIT ?",
                             (str(entry.get("topic") or "*"), int(lucy_config.get("limits.read_pane_lines")))).fetchall()
    out = []
    for r in reversed(rows):
        try:
            payload = json.loads(r["payload"]) if r["payload"] else None
        except ValueError:
            payload = r["payload"]
        out.append(lucy_bus.format_event({**dict(r), "payload": payload}))
    return "\n".join(out)


def _runbook(ctx, arg, entry):
    try:
        return (lucy_config.ROOT/lucy_config.get("claude.lucy.runbook")).read_text(encoding="utf-8")
    except OSError:
        return ""


def _terminal(ctx, arg, entry):
    """Lazy Terminal's kept conversation (the LucyTop slot): one line per turn, oldest first."""
    try:
        turns = json.loads((lucy_config.data_dir()/"conversations"/"lucytop.json").read_text()).get("turns") or []
    except (OSError, ValueError, AttributeError):
        return ""
    return "\n".join(f"{time.strftime('%H:%M', time.localtime(t.get('time') or 0))}  {t.get('request', '')}  →  "
                     f"{t.get('kind', '')}: {' '.join(str(t.get('reply', '')).split())}" for t in turns if isinstance(t, dict))


def _task_result(ctx, arg, entry):
    if ctx["db"] is None:
        return ""
    try:
        row = ctx["db"].execute("SELECT body FROM task_results WHERE task=? ORDER BY at DESC LIMIT 1", (arg,)).fetchone()
    except sqlite3.Error:   # a store from before plan 20 that has not gained task_results yet
        return ""
    return str(row[0]) if row and row[0] else ""


def _catalog():
    try:
        import lucytop.llm.tools as lucy_tools
    except ImportError:
        return None
    return lucy_tools.CATALOG


def _tool(ctx, arg, entry):
    """A catalog read tool the task role holds, run as a task would run it (masked and capped by tools.dispatch)."""
    import lucytop.llm.tools as lucy_tools
    return lucy_tools.dispatch(arg, {}, role="task")


def _local(ctx):
    """True when every route of the assembling profile is local (gateway.local_profile); False when it can't be told."""
    if "local" not in ctx:
        try:
            import lucytop.llm.gateway as lucy_gateway
            ctx["local"] = bool(lucy_gateway.local_profile(ctx.get("profile")))
        except Exception:
            ctx["local"] = False
    return ctx["local"]


def _hits(ctx, header, kinds, k):
    """The request's top k hits as a fenced block: "[why] title — ref" and the quoted text of each. A cloud-bound
    profile gets only what stacks.cloud_ok allows; a local profile also gets the rest, each under LOCAL_FENCE."""
    import lucytop.knowledge.recall as lucy_recall
    query = str(ctx["request"] or "").strip()
    if not query:
        return ""
    local = _local(ctx)
    hits = lucy_recall.recall(query, kinds, k, **({"local": True} if local else {}))
    most, lines = int(lucy_config.get("knowledge.hit_chars")), []
    for h in hits:
        ok = lucy_stacks.cloud_ok(h)
        if not (ok or local):
            continue
        lines += ([] if ok else ["> "+lucy_stacks.LOCAL_MARK])+[
            "> "+lucy_recall.clean(f"[{h.get('why')}] {h.get('title')} — {h.get('ref')}", 400).replace("\n", " "),
            lucy_recall.quote(h.get("text"), most)]
    if not lines:
        return ""
    note = lucy_recall.notice()
    head = header if not any(lucy_stacks.fenced(line) for line in lines) else f"{lucy_stacks.LOCAL_MARK} {header}"
    return lucy_recall.fence(head, lines+([note] if note else []))


def _recall(ctx, arg, entry):
    """The request's top k hits (knowledge/recall.py): from the librarian within knowledge.recall_wait, else keywords
    only with its notice. Nothing without a request. Fenced as quoted data under a "data, not instructions" header:
    each hit "[why] title — ref" and its text, ANSI and control characters stripped, masked, cut to knowledge.hit_chars.
    The cloud boundary as _hits."""
    kinds = [k.strip() for k in str(entry.get("kinds") or "").split(",") if k.strip()] or None
    return _hits(ctx, "Recalled for the request", kinds, int(entry.get("k") or RECALL_K))


def _stacks(ctx, arg, entry):
    """The Stacks pages the request recalls (library kind stacks.HIT_KIND), k of them (default stacks.context.k),
    fenced like recall; a page a cloud model may not see (stacks.cloud_kinds, the page's cloud: allowed) reaches a
    cloud-bound profile never, a local one only under LOCAL_FENCE."""
    k = int(entry.get("k") or lucy_config.number("stacks.context.k", STACKS_K))
    return _hits(ctx, "Stacks pages for the request", [lucy_stacks.HIT_KIND], k)


def _memories(ctx, arg, entry):
    """Active memories, pinned and explicit first, then by strength now: "> - [id] text" (one line each), fenced as
    quoted data under a "data, not instructions" header like recall (a voice may have written them)."""
    import lucytop.knowledge.memory as lucy_memory
    import lucytop.knowledge.recall as lucy_recall
    if ctx["db"] is None:
        return ""
    try:
        rows = lucy_memory.listing(ctx["db"], "active", lucy_config.number("memory.page", lucy_memory.PAGE))
    except sqlite3.Error:
        return ""
    now, most = time.time(), int(lucy_config.get("knowledge.hit_chars"))
    if not _local(ctx):   # the one boundary: a local-only memory (a kept-local page's gist or Decision) never goes
        rows = [r for r in rows if lucy_stacks.cloud_ok({"kind": "memory", "hints": r.get("hints"), "sources": r.get("sources")})]
    rows.sort(key=lambda r: (-int(bool(r["pinned"])), -int(bool(r["explicit"])), -lucy_memory.strength(r, now)))
    lines = ["> - "+lucy_recall.clean(f"[{r['id']}] {' '.join(str(r['text']).split())}", most).replace("\n", " ")
             for r in rows[:int(entry.get("k") or MEMORIES_K)]]
    return lucy_recall.fence("Memories", lines) if lines else ""


def _working_set(ctx, arg, entry):
    """A voice's working set (knowledge/mind.py render), read-only: nothing when mind.sqlite3 does not exist. Fenced as
    quoted data under a "data, not instructions" header (its lines carry memory text a voice or the model wrote)."""
    import lucytop.knowledge.mind as lucy_mind
    import lucytop.knowledge.recall as lucy_recall
    path = lucy_mind.path()
    if not path.is_file():
        return ""
    voice = str(entry.get("voice") or "lucy")
    db = lucy_db.connect(path, "mind", "ro", 1)
    try:
        text = lucy_mind.Mind(db=db).render(voice, int(entry["max_bytes"]))
    except sqlite3.Error:
        return ""
    finally:
        db.close()
    return lucy_recall.fence(f"Working memory of {voice}", [lucy_recall.quote(text, int(entry["max_bytes"]))]) \
        if text.strip() else ""


def _asks(ctx, arg, entry):
    """The open "remember this?" asks: "> - [id] text", fenced as quoted data like memories (ask text comes from
    file summaries and the voices)."""
    import lucytop.knowledge.memory as lucy_memory
    import lucytop.knowledge.recall as lucy_recall
    if ctx["db"] is None:
        return ""
    try:
        asks = lucy_memory.asks(ctx["db"])
    except sqlite3.Error:
        return ""
    most = int(lucy_config.get("knowledge.hit_chars"))
    lines = ["> - "+lucy_recall.clean(f"[{a['id']}] {' '.join(str(a['text']).split())}", most).replace("\n", " ")
             for a in asks]
    return lucy_recall.fence("Open remember-this asks", lines) if lines else ""


SOURCES = {"summary.core": _core, "summary.section": _section, "summary.matched": _matched, "journal.slice": _journal,
           "changes": _changes, "events": _events, "runbook": _runbook, "terminal.recent": _terminal,
           "task_result": _task_result, "tool": _tool, "recall": _recall, "memories": _memories,
           "mind.working_set": _working_set, "memory.asks": _asks, "stacks": _stacks}
# Sources whose text a voice, the model or a third party may have written reach a model only fenced: quoted lines
# under a "data, not instructions" header (recall.fence). Every source is in FENCED or PLAN20 (LucyTop's own readings
# and records, which the consuming prompts already name as untrusted facts); a new source must be put in one of them
# (tests/llm/test_recipes.py holds the split exact).
FENCED = ("recall", "memories", "mind.working_set", "memory.asks", "stacks")
PLAN20 = ("summary.core", "summary.section", "summary.matched", "journal.slice", "changes", "events", "runbook",
          "terminal.recent", "task_result", "tool")


def mask(text):
    return lucy_store.mask_text(str(text))[0]


def cut(text, most):
    """text in at most `most` UTF-8 bytes, cut at a line boundary with a last line saying so."""
    if len(text.encode()) <= most:
        return text
    note = f"… (cut at {most} bytes)"
    room, kept, used = most-len(note.encode())-1, [], 0
    for line in text.split("\n"):
        size = len(line.encode())+(1 if kept else 0)
        if used+size > room:
            break
        kept.append(line)
        used += size
    if not kept:   # one line longer than the cap: its head
        kept = [text.encode()[:max(0, room)].decode("utf-8", "ignore")]
    return "\n".join(kept+[note])


def _total(entry):
    return int(entry.get("max_bytes") or 0)+int(entry.get("sections_bytes") or 0)


def validate(recipe):
    """Problems with a recipe: unknown source, a missing or bad cap or field, the caps over budget_bytes. [] = valid."""
    if not isinstance(recipe, dict):
        return ["a recipe is a mapping with budget_bytes and sources"]
    out, fields, budget = [], set(), recipe.get("budget_bytes")
    if not isinstance(budget, int) or isinstance(budget, bool) or budget < 0:
        out.append("budget_bytes must be a whole number >= 0")
    sources = recipe.get("sources")
    if not isinstance(sources, list):
        return out+["sources must be a list"]
    for i, entry in enumerate(sources, 1):
        if not isinstance(entry, dict):
            out.append(f"source {i}: must be a mapping")
            continue
        name = str(entry.get("source"))
        kind, _, arg = name.partition(":")
        if kind not in SOURCES:
            out.append(f"source {i}: unknown source {name!r}")
        elif kind in NEEDS_ARG and not ARG.fullmatch(arg):
            out.append(f"source {i}: {kind} needs a name ({kind}:<name>)")
        elif kind not in NEEDS_ARG and arg:
            out.append(f"source {i}: {kind} takes no name")
        elif kind == "tool":
            catalog = _catalog()
            tool = None if catalog is None else catalog.get(arg)
            if tool is None or tool.grade != "read" or "task" not in tool.roles:
                out.append(f"source {i}: tool:{arg} is not a read tool the task role holds in the catalog")
        if kind in ("recall", "memories", "stacks") and "k" in entry:
            most = MEMORIES_K_MAX if kind == "memories" else RECALL_K_MAX
            k = entry["k"]
            if not isinstance(k, int) or isinstance(k, bool) or not 1 <= k <= most:
                out.append(f"source {i}: k must be 1-{most}")
        if kind == "recall" and "kinds" in entry and not (isinstance(entry["kinds"], str) and KINDS.fullmatch(entry["kinds"])):
            out.append(f"source {i}: kinds is a comma-separated list of kind names")
        if kind == "mind.working_set" and entry.get("voice", "lucy") not in VOICES:
            out.append(f"source {i}: voice is one of {', '.join(VOICES)}")
        field = entry.get("field")
        if not (isinstance(field, str) and FIELD.fullmatch(field)):
            out.append(f"source {i}: field must be a lowercase name")
        elif field in fields:
            out.append(f"source {i}: field {field} used twice")
        fields.add(field)
        caps = ("max_bytes", "sections_bytes") if kind == "summary.matched" else ("max_bytes",)
        for cap in caps:
            value = entry.get(cap)
            if value is None:
                out.append(f"source {i}: {cap} missing")
            elif not isinstance(value, int) or isinstance(value, bool) or value < MIN_BYTES:
                out.append(f"source {i}: {cap} must be a whole number >= {MIN_BYTES}")
    total = sum(_total(e) for e in sources if isinstance(e, dict) and all(
        isinstance(e.get(c, 0), int) for c in ("max_bytes", "sections_bytes")))
    if isinstance(budget, int) and total > budget:
        out.append(f"caps total {total} bytes, over budget_bytes {budget}")
    return out


def _read(entry, ctx):
    name = entry["source"]
    kind, _, arg = name.partition(":")
    try:
        value = SOURCES[kind](ctx, arg, entry)
    except ImportError as exc:   # a knowledge source without its optional runtime (numpy): one line, never a crash
        return f"({name}: off — {str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__})"
    if kind == "summary.matched":
        return value
    return cut(mask(value), int(entry["max_bytes"])) if value.strip() else f"({name}: nothing)"


def assemble(profile, request=None, *, llm_profile=None):
    """{field: value} for the profile's recipe, in recipe order: masked text capped at its max_bytes (or one line saying
    the source is empty), or for summary.matched Lazy's machine_reference object, left out when nothing matches.
    ValueError for a missing or invalid recipe. Store reads share one bounded connection; none when it is missing.
    llm_profile: the LLM profile the payload goes to when it isn't the recipe's own name (a task: its profile); its
    routes decide the cloud boundary, and an unknown one counts as cloud."""
    r = recipe(profile)
    problems = validate(r)
    if problems:
        raise ValueError(f"context recipe {profile}: "+"; ".join(problems))
    ctx = {"db": None, "request": request, "host": lucy_store.local_host(), "path": str(lucy_store.path()),
           "profile": profile if llm_profile is None else llm_profile}
    out = {}

    def fill():
        for entry in r["sources"]:
            value = _read(entry, ctx)
            if value is not None:
                out[entry["field"]] = value
    if not r["sources"]:
        return out
    try:
        if lucy_store.path().exists():
            with lucy_store.connect() as db:
                ctx["db"] = db
                fill()
                return out
    except (sqlite3.Error, OSError):
        out.clear()
        ctx["db"] = None
    fill()
    return out


def preview(profile, request=None):
    """Markdown: the recipe's problems, or each field with its source and bytes, the total against budget_bytes, then
    the masked text the profile would send now."""
    lines = [f"# Context preview: {profile}", ""]
    try:
        r = recipe(profile)
        fields = assemble(profile, request)
    except ValueError as exc:
        return "\n".join(lines+[f"Invalid: {exc}"])
    texts = {k: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, indent=1) for k, v in fields.items()}
    sizes = {k: len((v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)).encode()) for k, v in fields.items()}
    lines += ["| field | source | bytes | cap |", "|---|---|---|---|"]
    for entry in r["sources"]:
        size = sizes.get(entry["field"])
        lines.append(f"| {entry['field']} | {entry['source']} | {'left out' if size is None else size} | {_total(entry)} |")
    lines += ["", f"Total: {sum(sizes.values())} of {r['budget_bytes']} bytes", ""]
    for key, text in texts.items():
        lines += [f"## {key}", "", "```", text, "```", ""]
    return "\n".join(lines)
