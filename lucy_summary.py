"""The state summary (design 08 §5.6): sections rendered from the store by a declarative spec, a core that fits a token
budget, saved as documents. It never collects: every reader here is a bounded store read."""
import json
import re
import sqlite3
import sys
import time
from typing import NamedTuple

import yaml

import lucy_config
import lucy_store as store

SPEC = lucy_config.ROOT/"config"/"summary_spec.yaml"
TIERS = ("core", "section")
SOURCES = ("changes", "journal")
LATER_JOBS = ("connections", "exit_log")  # collected outside lucy_metrics.JOBS (exit_log) or from Task 10 (connections)
FIELDS = {"name", "tier", "priority", "jobs", "from", "since", "labels", "max_rows", "max_chars"}
_NAME = re.compile(r"[a-z][a-z0-9_]*")
KIND = "spec:summary"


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


def load_spec():
    """The personal copy when it reads and passes the schema checks, else the repo default."""
    path = spec_path()
    if path.exists():
        try:
            spec = _parse(path.read_text(encoding="utf-8"))
            errors = _schema(spec)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            errors = [str(exc)]
        if not errors:
            return spec
        lucy_config.warn(f"ignoring {path}: {'; '.join(errors)[:300]}")
    return _parse(SPEC.read_text(encoding="utf-8"))


def _known_jobs():
    import lucy_metrics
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
        jobs, source = s.get("jobs"), s.get("from")
        if (jobs is None) == (source is None):
            errors.append(f"{where}: give either jobs or from")
        elif source is not None:
            if source not in SOURCES:
                errors.append(f"{where}: from must be one of {', '.join(SOURCES)}")
            import lucy_plane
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
    detail = c["after"] if c["kind"] == "added" else c["before"] if c["kind"] == "removed" else \
        " -> ".join(str(v) for v in (c["before"], c["after"]) if v is not None)
    return f"{c['job']} {c['label']}: {c['kind']}{' '+str(detail) if detail else ''} ({_ago(c['at'], now)})"


def _source_lines(db, host, s, now):
    import lucy_plane
    """(lines, total): the newest max_rows items of a source and how many there are since the spec's since."""
    since, limit = lucy_plane.parse_since(str(s.get("since", "")), now), s["max_rows"]
    if s["from"] == "changes":
        total = db.execute("SELECT COUNT(*) FROM changes WHERE host=? AND at>=?", (host, since)).fetchone()[0]
        return [_change(c, now) for c in lucy_plane.changes(None, since, host, limit)], total
    where = "FROM journal WHERE (host=? OR host IS NULL) AND at>=?"
    total = db.execute(f"SELECT COUNT(*) {where}", (host, since)).fetchone()[0]
    found = db.execute(f"SELECT at, source, kind, text {where} ORDER BY at DESC, id DESC LIMIT ?", (host, since, limit)).fetchall()
    return [f"{r['source']} {r['kind']}: {r['text']} ({_ago(r['at'], now)})" for r in found], total


def _compose(header, lines, rows, chars, total=None):
    """Text of a section with at most rows lines and chars characters (whole lines; a … line marks what was cut).
    total: how many lines there are in all, when lines holds only the first of them."""
    shown, total = lines[:rows], max(len(lines), total or 0)
    if total > rows:
        shown = shown+[f"… {total-rows} more"]
    text = "\n".join([header]+shown)
    if len(text) <= chars:
        return text
    kept = header
    for line in shown:
        if len(kept)+len(line)+3 > chars:
            room = chars-len(kept)-3
            if room >= 20:  # a row longer than the section is cut, not lost
                kept += "\n"+line[:room]
            break
        kept += "\n"+line
    return (kept+"\n…") if len(kept)+2 <= chars else kept[:max(0, chars-1)]+"…"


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
    budget = int(lucy_config.get("summary.core_tokens"))*4
    over = lambda: sum(len(texts[n]) for n in core) > budget
    for n in reversed(core):  # rows first
        while over() and limits[n][0] > 0:
            limits[n][0] -= 1
            texts[n] = text(n)
    for n in reversed(core):  # then characters, down to the header
        if over():
            limits[n][1] = max(len(parts[n][0]), len(texts[n])-(sum(len(texts[m]) for m in core)-budget))
            texts[n] = _compose(parts[n][0], [], 0, limits[n][1])
    for n in reversed(core):  # a budget too small even for the headers
        if over():
            texts[n] = texts[n][:max(0, len(texts[n])-(sum(len(texts[m]) for m in core)-budget))]
    tier = {s["name"]: s["tier"] for s in order}
    return {n: Section(n, tier[n], texts[n], parts[n][2], len(texts[n])) for n in parts}


def _join_core(secs):
    core = [s for s in secs.values() if s.tier == "core"]
    text = "\n\n".join(s.text for s in core)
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
    return section("core", host)


def index(host=None):
    """Every saved section (not the core), in priority order, text left empty."""
    host = host or store.local_host()
    with store.connect() as db:
        rows = db.execute("SELECT ref, '' AS text, meta FROM documents WHERE kind='summary' AND host=? AND ref!='core'", (host,)).fetchall()
    rows = sorted(rows, key=lambda r: (json.loads(r["meta"] or "{}").get("priority", 0), r["ref"]))
    return [_section(r, text=False) for r in rows]


def _record(db, body, text, payload):
    """One versions row (the newest saved is active), one control journal row, one event; as lucy_settings records."""
    now = time.time()
    stored, redacted = store.mask_text(body)
    version = str(time.time_ns())
    with db:
        db.execute("UPDATE versions SET active=0 WHERE kind=?", (KIND,))
        db.execute("INSERT INTO versions(kind,version,created,body,active,metrics) VALUES(?,?,?,?,1,?)",
                   (KIND, version, now, stored, json.dumps({"redacted": redacted})))
        db.execute("INSERT INTO journal(at,host,source,kind,episode,text,refs) VALUES(?,?,?,?,NULL,?,NULL)",
                   (now, store.local_host(), "control", "setting", store.mask(text)))
    store.publish(db, "summary.spec", "control", payload)
    return version


def save_spec(text):
    """Validate a spec text, write it as the personal copy (0600) and record it as the active version. Returns the version."""
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError("the summary spec must be text")
    try:
        spec = _parse(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"the summary spec is not valid YAML: {exc}") from None
    errors = validate_spec(spec)
    if errors:
        raise ValueError("; ".join(errors))
    lucy_config.write_private(spec_path(), text)
    with store.connect() as db:
        return _record(db, text, "summary spec changed", {"key": KIND, "chars": len(text)})


def rollback():
    """Reactivate the version before the active one and write it back as the personal copy. Returns its version."""
    with store.connect() as db:
        rows = db.execute("SELECT rowid, version, body, active, metrics FROM versions WHERE kind=? ORDER BY rowid", (KIND,)).fetchall()
        at = next((i for i, r in enumerate(rows) if r["active"]), len(rows)-1)
        if at < 1:
            raise ValueError("no earlier summary spec version")
        prev = rows[at-1]
        if json.loads(prev["metrics"] or "{}").get("redacted"):
            raise ValueError("the earlier summary spec version was stored masked and cannot be restored")
        errors = _schema(_parse(prev["body"]))
        if errors:
            raise ValueError("; ".join(errors))
        lucy_config.write_private(spec_path(), prev["body"])
        with db:
            db.execute("UPDATE versions SET active=0 WHERE kind=?", (KIND,))
            db.execute("UPDATE versions SET active=1 WHERE rowid=?", (prev["rowid"],))
            db.execute("INSERT INTO journal(at,host,source,kind,episode,text,refs) VALUES(?,?,?,?,NULL,?,NULL)",
                       (time.time(), store.local_host(), "control", "setting", "summary spec rolled back"))
        store.publish(db, "summary.spec", "control", {"key": KIND, "rollback": prev["version"]})
        return prev["version"]


def add_flags(parser):
    parser.add_argument("--summary", nargs="+", metavar="CMD",
                        help="State summary: show [SECTION] | core | build | validate | rollback")


def run_cli(args, out=None):
    """--summary: show/core read the saved documents; build renders from the store (it never collects)."""
    out = out or sys.stdout
    say = lambda text: print(text, file=out)
    cmd, rest = args.summary[0], args.summary[1:]
    if cmd not in ("show", "core", "build", "validate", "rollback") or (rest and cmd != "show") or len(rest) > 1:
        say("Usage: --summary show [SECTION] | core | build | validate | rollback")
        return 2
    try:
        if cmd == "validate":
            errors = validate_spec(load_spec())
            for e in errors:
                say(e)
            say("summary spec valid" if not errors else f"{len(errors)} problem(s)")
            return 1 if errors else 0
        if cmd == "rollback":
            say(f"summary spec rolled back to version {rollback()}")
            return 0
        if cmd == "build":
            secs = build()
            size = sum(s.chars for s in secs.values() if s.tier == "core")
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
