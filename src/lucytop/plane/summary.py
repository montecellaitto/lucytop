"""The state summary (design 08 §5.6): sections rendered from the store by a declarative spec, a core that fits a token
budget, saved as documents. It never collects: every reader here is a bounded store read."""
import json
import re
import os
import sqlite3
import sys
import time
from typing import NamedTuple

import yaml

import lucytop.core.config as lucy_config
import lucytop.plane.store as store

SPEC = lucy_config.ROOT/"config"/"summary_spec.yaml"
TIERS = ("core", "section")
SOURCES = ("changes", "journal", "logs", "memories")   # logs: the log summaries (lucy/log_summary.py summary_lines); memories: new automatic memories
LATER_JOBS = ("exit_log",)  # collected outside lucy_metrics.JOBS
FIELDS = {"name", "tier", "priority", "jobs", "from", "since", "labels", "max_rows", "max_chars"}
_NAME = re.compile(r"[a-z][a-z0-9_]*")
KIND = "spec:summary"
CORE_JOIN = "\n\n"  # between the core sections in summary:<host>:core


class Section(NamedTuple):
    name: str
    tier: str
    text: str
    as_of: float | None
    chars: int


def spec_path():
    return lucy_config.data_dir()/"knowledge"/"summary_spec.yaml"


def _parse(text):
    spec = yaml.safe_load(text)
    if not isinstance(spec, dict):
        raise ValueError("the summary spec must be a mapping with version and sections")
    return spec


def schema_errors(text):
    """Why a spec text cannot be used at all (YAML, shape, fields, known jobs); empty when it can. No budget or
    test-render checks: those are check_text's, for a save."""
    try:
        return _schema(_parse(text))
    except (ValueError, yaml.YAMLError) as exc:
        return [" ".join(str(exc).split())]


def usable(text):
    """The one "effective spec" rule: a personal copy is used when it reads and passes the schema checks."""
    return not schema_errors(text)


def layers(warn=False):
    """{"base": the repo spec text, "yours": the personal copy's text or None, "effective": yours when usable(), else
    base}. load_spec, lucy_settings and Context & Prompts all read the spec in use through this."""
    base, path = SPEC.read_text(encoding="utf-8"), spec_path()
    try:
        yours = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        yours = None
    except (OSError, ValueError) as exc:  # unreadable: the default is used, as for an unusable copy
        yours = None
        if warn:
            lucy_config.warn(f"ignoring {path}: {exc}"[:300])
    effective = base
    if yours is not None:
        errors = schema_errors(yours)
        if not errors:
            effective = yours
        elif warn:
            lucy_config.warn(f"ignoring {path}: {'; '.join(errors)[:300]}")
    return {"base": base, "yours": yours, "effective": effective}


def load_spec():
    """The personal copy when it reads and passes the schema checks (usable), else the repo default."""
    return _parse(layers(warn=True)["effective"])


def _known_jobs():
    import lucytop.jobs.metrics as lucy_metrics
    return {fn.__name__ for fn in lucy_metrics.JOBS} | set(LATER_JOBS)


def _int(value, low):
    return isinstance(value, int) and not isinstance(value, bool) and value >= low


def _schema(spec):
    if not isinstance(spec, dict) or not isinstance(spec.get("sections"), list) or not spec["sections"]:
        return ["the summary spec needs a non-empty sections list"]
    errors = [] if _int(spec.get("version"), 1) else ["version must be a positive whole number"]
    known, seen = _known_jobs(), set()
    for i, s in enumerate(spec["sections"]):
        if not isinstance(s, dict):
            errors.append(f"section {i+1}: must be a mapping")
            continue
        name = s.get("name")
        where = f"section {name}" if isinstance(name, str) else f"section {i+1}"
        if not isinstance(name, str) or not _NAME.fullmatch(name) or name == "core":
            errors.append(f"{where}: name must be lowercase letters, digits or _ (and not core)")
        elif name in seen:
            errors.append(f"duplicate section name: {name}")
        seen.add(name)
        if set(s)-FIELDS:
            errors.append(f"{where}: unknown fields {', '.join(sorted(set(s)-FIELDS))}")
        if s.get("tier") not in TIERS:
            errors.append(f"{where}: tier must be core or section")
        for key, low in (("priority", 0), ("max_rows", 1), ("max_chars", 20)):
            if not _int(s.get(key), low):
                errors.append(f"{where}: {key} must be a whole number of at least {low}")
        for key in ("max_rows", "max_chars"):  # a ceiling: a personal or drafted spec cannot make an unbounded section
            high = int(lucy_config.get(f"summary.section_{key}"))
            if _int(s.get(key), 1) and s[key] > high:
                errors.append(f"{where}: {key} must be at most {high} (summary.section_{key})")
        jobs, source = s.get("jobs"), s.get("from")
        if (jobs is None) == (source is None):
            errors.append(f"{where}: give either jobs or from")
        elif source is not None:
            if source not in SOURCES:
                errors.append(f"{where}: from must be one of {', '.join(SOURCES)}")
            import lucytop.plane.readers as lucy_plane
            try:
                lucy_plane.parse_since(str(s.get("since", "")), time.time())
            except ValueError as exc:
                errors.append(f"{where}: since: {exc}")
        elif not isinstance(jobs, list) or not jobs or not all(isinstance(j, str) for j in jobs):
            errors.append(f"{where}: jobs must be a list of job names")
        else:
            errors += [f"{where}: unknown job {j}" for j in jobs if j not in known]
        labels = s.get("labels")
        if labels is not None and (not isinstance(labels, list) or not all(isinstance(x, str) and x for x in labels)):
            errors.append(f"{where}: labels must be a list of text")
    return errors


def validate_spec(spec, render=None):
    """Problems with a spec, empty when it is valid. render: the test render to check for secrets (a {name: Section}
    dict, or a callable taking the spec); None renders from the local store."""
    errors = _schema(spec)
    if errors:
        return errors
    budget = int(lucy_config.get("summary.core_tokens"))
    core = sum(s["max_chars"] for s in spec["sections"] if s["tier"] == "core")
    if core//4 > budget:
        errors.append(f"core sections allow {core} characters (~{core//4} tokens), over summary.core_tokens {budget}")
    if render is None:
        with store.connect() as db:
            render = globals()["render"](db, store.local_host(), spec, time.time())
    elif callable(render):
        render = render(spec)
    errors += [f"section {s.name}: test render still holds a secret" for s in render.values() if store.mask_text(s.text)[0] != s.text]
    return errors


def _ago(at, now):
    seconds = max(0, int(now-at))
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{seconds//size}{unit} ago"
    return f"{seconds}s ago"


def _job_lines(db, host, s):
    readings = store.read(db, host, s["jobs"])
    labels, lines = s.get("labels"), []
    for job in s["jobs"]:
        r = readings.get(job)
        if r is None:
            if readings:
                lines.append(f"{job}: no data")
            continue
        if r.error is not None:
            lines.append(f"{job}: unavailable — {r.error}")
            continue
        for row in r.rows:
            label = store.row_key(row)
            if labels and not any(x in label for x in labels):
                continue
            lines.append(f"{label}: {store.row_value(row)}")
    return list(readings.values()), lines


def _change(c, now):
    import lucytop.plane.readers as lucy_plane
    detail = lucy_plane.change_detail(c)  # a changed row: only its changed fields
    line = f"{c['job']} {c['label']}: {c['kind']}{' '+detail if detail else ''}"
    width = int(lucy_config.get("summary.change_line_chars"))
    return (line if len(line) <= width else line[:width-1]+"…")+f" ({_ago(c['at'], now)})"


# The journal kinds Lucy's brief shows (allow-list): dashboard selections, actions and Lazy output never crowd it.
_BRIEF_KINDS = ("setting", "approval", "finding", "error", "request", "reply")


def _source_lines(db, host, s, now):
    import lucytop.plane.readers as lucy_plane
    """(lines, total): the newest max_rows items of a source and how many there are since the spec's since."""
    since, limit = lucy_plane.parse_since(str(s.get("since", "")), now), s["max_rows"]
    if s["from"] == "logs":
        import lucytop.lucy.log_summary as lucy_log_summary
        return lucy_log_summary.summary_lines(db, since, limit, now)
    if s["from"] == "memories":   # the automatic memories kept with no Decision since (knowledge/memory.py auto_recent)
        import lucytop.knowledge.memory as lucy_memory
        total = db.execute("SELECT COUNT(*) FROM memories WHERE status='active' AND json_extract(hints, '$.auto') IS NOT NULL "
                           "AND created>=?", (since,)).fetchone()[0]
        import lucytop.knowledge.stacks as lucy_stacks
        return [f"{r['id']} ({r['why']}): {r['text'] if lucy_stacks.cloud_ok(r) else '(local only)'} ({_ago(r['created'], now)})"
                for r in lucy_memory.auto_recent(db, since, limit)], total   # the one boundary: a local-only gist stays
    if s["from"] == "changes":
        total = db.execute("SELECT COUNT(*) FROM changes WHERE host=? AND at>=?", (host, since)).fetchone()[0]
        return [_change(c, now) for c in lucy_plane.changes(None, since, host, limit)], total
    where = f"FROM journal WHERE (host=? OR host IS NULL) AND at>=? AND kind IN ({','.join('?'*len(_BRIEF_KINDS))})"
    total = db.execute(f"SELECT COUNT(*) {where}", (host, since, *_BRIEF_KINDS)).fetchone()[0]
    found = db.execute(f"SELECT at, source, kind, text {where} ORDER BY at DESC, id DESC LIMIT ?", (host, since, *_BRIEF_KINDS, limit)).fetchall()
    head = lambda r: (r["text"] or "").split("\n")[0] if r["kind"] in ("request", "reply") else r["text"]
    return [f"{r['source']} {r['kind']}: {head(r)} ({_ago(r['at'], now)})" for r in found], total


def _compose(header, lines, rows, chars, total=None):
    """Text of a section with at most rows lines and chars characters. What is left out is counted on a "… N more"
    line; a row too long for the room left is cut (ending in …) rather than lost. total: how many lines there are in
    all, when lines holds only the first of them."""
    shown, total = lines[:rows], max(len(lines), total or 0)
    more = lambda kept: f"\n… {total-kept} more" if total > kept else ""
    for k in range(len(shown), -1, -1):  # the most whole rows that fit, each time trying to add the next one cut
        base = "\n".join([header]+shown[:k])
        if k < len(shown):
            room = chars-len(base)-1-len(more(k+1))
            if room >= 20:
                return base+"\n"+shown[k][:room-1]+"…"+more(k+1)
        if len(base)+len(more(k)) <= chars:
            return base+more(k)
    return header if len(header) <= chars else header[:max(0, chars-1)]+"…"[:chars]


def _render_one(db, host, s, now):
    """(header, lines, as_of, total) for one spec section; masked."""
    total = None
    if s.get("from"):
        (lines, total), as_of = _source_lines(db, host, s, now), now
        lines = lines or [f"none since {s.get('since') or '24h'}"]
        header = f"## {s['name']} (as of {_ago(as_of, now)})"
    else:
        readings, lines = _job_lines(db, host, s)
        if not readings:
            return f"## {s['name']} (as of —)", ["no data"], None, None
        as_of = min(r.collected_at for r in readings)
        slowest = max(max(r.expires_at-r.collected_at, 0) for r in readings)
        stale = now-as_of > float(lucy_config.get("collector.stale_factor"))*slowest
        header = f"## {s['name']} (as of {_ago(as_of, now)}{', stale' if stale else ''})"
    return header, [store.mask_text(line)[0].replace("\n", " ") for line in lines], as_of, total


def render(db, host, spec, now):
    """{name: Section} in priority order. Core sections are trimmed, lowest priority first (rows, then characters),
    until the core fits summary.core_tokens."""
    order = sorted(spec["sections"], key=lambda s: s["priority"])
    parts = {s["name"]: _render_one(db, host, s, now) for s in order}
    limits = {s["name"]: [s["max_rows"], s["max_chars"]] for s in order}
    text = lambda n: _compose(parts[n][0], parts[n][1], *limits[n], parts[n][3])
    texts = {n: text(n) for n in parts}
    core = [s["name"] for s in order if s["tier"] == "core"]
    budget = int(lucy_config.get("summary.core_tokens"))*4-len(CORE_JOIN)*max(0, len(core)-1)  # the joined core fits
    excess = lambda: sum(len(texts[n]) for n in core)-budget
    for n in reversed(core):  # rows first, down to one each
        while excess() > 0 and limits[n][0] > 1:
            limits[n][0] -= 1
            texts[n] = text(n)
    for n in reversed(core):  # then characters: the rows that still fit, cut, with "… N more"
        if excess() > 0:
            limits[n][1] = max(len(parts[n][0]), len(texts[n])-excess())
            texts[n] = text(n)
    for n in reversed(core):  # a budget too small even for the headers
        if excess() > 0:
            texts[n] = texts[n][:max(0, len(texts[n])-excess())]
    tier = {s["name"]: s["tier"] for s in order}
    return {n: Section(n, tier[n], texts[n], parts[n][2], len(texts[n])) for n in parts}


def _join_core(secs):
    core = [s for s in secs.values() if s.tier == "core"]
    text = CORE_JOIN.join(s.text for s in core)
    ages = [s.as_of for s in core if s.as_of is not None]
    return Section("core", "core", text, min(ages) if ages else None, len(text))


def build(host=None, db=None):
    """Render every section and save it (and the joined core) as documents; publishes summary.built."""
    if db is None:
        with store.connect() as db:
            return build(host, db)
    host, now = host or store.local_host(), time.time()
    spec = load_spec()
    secs = render(db, host, spec, now)
    prio = {s["name"]: s["priority"] for s in spec["sections"]}
    docs = list(secs.values())+[_join_core(secs)]
    with db:
        db.execute(f"DELETE FROM documents WHERE kind='summary' AND host=? AND id NOT IN ({','.join('?'*len(docs))})",
                   (host, *[f"summary:{host}:{s.name}" for s in docs]))
        db.executemany("INSERT OR REPLACE INTO documents(id,kind,ref,host,at,text,meta) VALUES(?,?,?,?,?,?,?)",
                       [(f"summary:{host}:{s.name}", "summary", s.name, host, now, s.text,
                         json.dumps({"tier": s.tier, "as_of": s.as_of, "chars": s.chars, "priority": prio.get(s.name, 0)})) for s in docs])
    store.publish(db, "summary.built", "summary", {"host": host, "sections": len(secs), "core_chars": docs[-1].chars})
    return secs


def _section(row, text=True):
    meta = json.loads(row["meta"] or "{}")
    return Section(row["ref"], meta.get("tier", "section"), row["text"] if text else "", meta.get("as_of"), meta.get("chars", len(row["text"])))


def section(name, host=None):
    host = host or store.local_host()
    with store.connect() as db:
        row = db.execute("SELECT ref, text, meta FROM documents WHERE id=?", (f"summary:{host}:{name}",)).fetchone()
    return None if row is None else _section(row)


def core(host=None):
    """The joined core. Its as_of is the data age of its oldest section, not the build time."""
    return section("core", host)


def peek(call, *args, host=None):
    """call(*args, host=host) for a reader that must not create the store or wait on it: None when the store is missing, locked or unreadable."""
    try:
        return call(*args, host=host) if store.path().exists() else None
    except (sqlite3.Error, OSError, ValueError):
        return None


def everything(host=None):
    """(core, sections with text) read over one store connection; (None, []) when nothing is stored."""
    host = host or store.local_host()
    with store.connect() as db:
        rows = db.execute("SELECT ref, text, meta FROM documents WHERE kind='summary' AND host=?", (host,)).fetchall()
    secs = [_section(r) for r in rows]
    return next((s for s in secs if s.name == "core"), None), [s for s in secs if s.name != "core"]


def index(host=None):
    """Every saved section (not the core), in priority order, text left empty."""
    host = host or store.local_host()
    with store.connect() as db:
        rows = db.execute("SELECT ref, '' AS text, meta FROM documents WHERE kind='summary' AND host=? AND ref!='core'", (host,)).fetchall()
    rows = sorted(rows, key=lambda r: (json.loads(r["meta"] or "{}").get("priority", 0), r["ref"]))
    return [_section(r, text=False) for r in rows]


def _activate(body, text, payload, apply):
    """Record body as the active spec:summary version (body "" is the repo default) and apply it to the personal copy
    inside the same transaction, so a failed write records nothing. One control journal row and one event, as
    lucy_settings records a change. Every activation (a save or a rollback) is a row, so the rows are the history."""
    import lucytop.plane.journal as lucy_journal
    stored, redacted = store.mask_text(body)
    version, now = str(time.time_ns()), time.time()
    with store.connect() as db:
        with db:
            db.execute("UPDATE versions SET active=0 WHERE kind=?", (KIND,))
            db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,?,1,?)",
                       (KIND, version, now, stored, json.dumps({"redacted": redacted})))
            lucy_journal.record_now(db, "control", "setting", text, at=now)
            apply()
        store.publish(db, "summary.spec", "control", payload)
    return version


def check_text(text):
    """The spec a text holds, or ValueError with every problem."""
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError("the summary spec must be text")
    try:
        spec = _parse(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"the summary spec is not valid YAML: {exc}") from None
    errors = validate_spec(spec)
    if errors:
        raise ValueError("; ".join(errors))
    return spec


def save_spec(text):
    """Validate a spec text, make it the personal copy (0600) and the active version. Returns the version."""
    check_text(text)
    return _activate(text, "summary spec changed", {"key": KIND, "chars": len(text)},
                     lambda: lucy_config.write_private(spec_path(), text))


def reset_spec():
    """Remove the personal copy: the repo default is in use again, recorded as an active version with body "" (as a
    rollback to the default is). None when there is no personal copy."""
    if not spec_path().exists():
        return None
    return _activate("", "summary spec reset to the repo default", {"key": KIND, "reset": True},
                     lambda: spec_path().unlink(missing_ok=True))


def versions():
    """Every spec:summary version, oldest first, in the shape lucy_settings.prompt_versions uses:
    {version, created, text ("" is the repo default), active, redacted}."""
    with store.connect() as db:
        rows = db.execute("SELECT version, created, body, active, metrics FROM versions WHERE kind=? ORDER BY rowid", (KIND,)).fetchall()
    return [{"version": r["version"], "created": r["created"], "text": r["body"], "active": bool(r["active"]),
             "redacted": bool(json.loads(r["metrics"] or "{}").get("redacted"))} for r in rows]


def rollback():
    """Make the spec that was active just before the current one active again (the repo default when the current one
    is the first saved). Recorded as a new version, so a second rollback returns to where the first began. Returns it."""
    with store.connect() as db:
        rows = db.execute("SELECT version, body, metrics FROM versions WHERE kind=? ORDER BY rowid", (KIND,)).fetchall()
    if not rows:
        raise ValueError("no earlier summary spec version")
    prev = rows[-2] if len(rows) > 1 else {"version": "default", "body": "", "metrics": None}
    if json.loads(prev["metrics"] or "{}").get("redacted"):
        raise ValueError("the earlier summary spec version was stored masked and cannot be restored")
    body = prev["body"]
    if body:
        errors = schema_errors(body)
        if errors:
            raise ValueError("; ".join(errors))
    apply = (lambda: lucy_config.write_private(spec_path(), body)) if body else (lambda: spec_path().unlink(missing_ok=True))
    return _activate(body, f"summary spec rolled back to {'the repo default' if not body else prev['version']}",
                     {"key": KIND, "rollback": prev["version"]}, apply)


def check():
    """(source, errors) for the spec in use: the personal copy itself when one exists (never the silent fallback)."""
    path = spec_path()
    if not path.exists():
        return str(SPEC), validate_spec(load_spec())
    try:
        check_text(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return str(path), [str(exc)]
    return str(path), []


def add_flags(parser):
    parser.add_argument("--summary", nargs="+", metavar="CMD",
                        help="State summary: show [SECTION] | core | build | validate | rollback")
    parser.add_argument("--quiet", action="store_true",
                        help="With --summary core: print nothing and exit 0 when there is no summary (hook use)")


def _quiet_core(say):
    """The SessionStart hook form: the core summary, or nothing at all (exit 0, no folders created). Nothing in a Lucy
    pane (LUCY_PANE set): it gets its working memory through its own hook (plan 29 correction 10)."""
    if os.environ.get("LUCY_PANE"):
        return 0
    try:
        if not store.path().exists():
            return 0
        found = core()
    except (ValueError, sqlite3.Error, OSError):
        return 0
    if found is not None and found.text:
        say(found.text)
    return 0


def run_cli(args, out=None):
    """--summary: show/core read the saved documents; build renders from the store (it never collects)."""
    out = out or sys.stdout
    say = lambda text: print(text, file=out)
    cmd, rest = args.summary[0], args.summary[1:]
    if cmd not in ("show", "core", "build", "validate", "rollback") or (rest and cmd != "show") or len(rest) > 1:
        say("Usage: --summary show [SECTION] | core | build | validate | rollback")
        return 2
    if cmd == "core" and getattr(args, "quiet", False):
        return _quiet_core(say)
    try:
        if cmd == "validate":
            source, errors = check()
            for e in errors:
                say(e)
            say(f"summary spec valid: {source}" if not errors else f"{source} is not valid (the repo default is used meanwhile)")
            return 1 if errors else 0
        if cmd == "rollback":
            say(f"summary spec rolled back (version {rollback()})")
            return 0
        if cmd == "build":
            secs = build()
            size = _join_core(secs).chars
            say(f"built {len(secs)} sections; core {size} characters (~{size//4} tokens)")
            return 0
        if not store.path().exists():
            say("No LucyTop store yet. Start LucyTop (or run --collector once), then --summary build.")
            return 1
        if cmd == "core" or rest:
            found = core() if cmd == "core" else section(rest[0])
            if found is None:
                say("No summary yet. Run --summary build." if cmd == "core" else f"No section {rest[0]}.")
                return 1
            say(found.text)
            return 0
        listed, now = index(), time.time()
        for s in listed:
            say(f"{s.name:<14} {s.tier:<8} {s.chars:>6} chars  {'as of '+_ago(s.as_of, now) if s.as_of else 'no data'}")
        if not listed:
            say("No summary yet. Run --summary build.")
        return 0
    except ValueError as exc:
        say(str(exc))
        return 1
    except (sqlite3.Error, OSError) as exc:  # a store failure is a message, never a traceback
        say(f"Cannot read the LucyTop store: {store.mask(str(exc))}")
        return 1
