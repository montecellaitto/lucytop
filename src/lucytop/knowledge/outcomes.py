"""Outcomes (doc 51 mechanism 11, principle 11: "every act is checked against what happened next"): for every act, the
readings before and after it, labelled by the owner's Decisions and corrections. No model; nothing is copied: an
outcome points at the collector's own `history`, `changes` and `metrics` rows by rowid and time (51 §4: the readings
stay exact where they are).

**Acts** (step() finds them past its cursors, in time order):
- `tool`    a voice's tool call: the PostToolUse hook's journal row (refs.tool) or its act line (refs.act {tool, ok});
            a catalog tool unless it is read-grade, a native tool only if in `mind.inner.act_tools` (the rest read);
- `action`  an owner's Decision on an action (journal approval rows "approved|rejected <kind> #id"; the label is the
            Decision itself); its run's finish sets ok;
- `service` a service start/stop/restart carried out (bus service.action);
- `chain`   a chain's tool step (journal source chain, "tool <name> …");
- `lazy`    a command run in Lazy (journal source lazy, kind command, "<cmd> → exit N").

**Readings** of an act: the jobs it names or touches (a word of the act's text, MIN_WORD letters or more, in the
job's latest reading or its changes in the window before) and the jobs with a norm (norms.covered) that changed in that
window (the surprise the act most likely answered); those that changed first, then by words matched, at most
`outcomes.max_jobs`. Per job: before = the newest history row at or before the act, the changes and metric rows in
[at - window_seconds, at]; after = the same over (at, at + window_seconds], filled in once that has passed (state open
-> closed). Each part is {history: [rowid, at] | None, changes: [first, last rowid, n], metrics: [first, last rowid, n]}.

**Labels** (the owner's only): approved / rejected (a Decision), confirm / wrong (C/W on the Mind window: journal user
rows refs.steer, on the newest outcome of that voice within `outcomes.window_seconds`), corrected (an owner line in the
group chat that starts with one of `outcomes.correction_words`, on the newest outcome of a voice it was said to within
window_seconds). A later label replaces an earlier one; label_by and label_at say whose and when.

The table `outcomes` lives in state.sqlite3 (created by ensure(), written only by step(), on the librarian's loop:
bounded by BATCH rows per pass and per part, pruned past `outcomes.keep_days`). read() is the read-only API
(knowledge/facts.py outcomes(): habits and associations learn from it).

**Habits** (doc 51 mechanism 12; habits(), on the librarian's loop after step()): an owner's approved Decision on an act
(a tool, command or service action: its exact tool and args) whose outcome closed well (ok, label approved) within
window_seconds after a raised machine surprise (bus mind.surprise with wake) answers that kind of surprise
(knowledge/surprise.py kind). The same act answering the same kind well REPEATS times, with no rejection, failure or
correction of it, is proposed once as a habit: a shortcut Decision (llm/chains.py propose, source librarian) whose card
names its irreversible steps; it waits chains.HABIT_TTL (14 days) for the owner, and is never proposed again while
one waits. An approved habit's run is checked here too: an outcome of chain:<name> that failed or that the owner
rejected, marked wrong or corrected withdraws it (chains.withdraw). A withdrawn, rejected, expired or stale one may be
proposed again only from REPEATS new answers after that."""
import hashlib
import json
import re
import time

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store

KINDS = ("tool", "action", "service", "chain", "lazy")
LABELS = ("approved", "rejected", "confirm", "wrong", "corrected")
OPEN, CLOSED = "open", "closed"
CURSOR = "outcomes.cursor"   # state meta: {"journal": id, "events": id} past which acts were read
VOICE_OF_PANE = {"C": "lucy", "CC": "luke"}
WHAT_CHARS = 160
MIN_WORD = 3       # letters a word of an act's text needs to name a job
BATCH = 500        # journal rows, events, outcomes and pointer rows one pass reads at most
DEDUPE = 5.0       # seconds: a voice's tool call journaled twice (the hook's row and its act line) is one act
REPEATS = 3        # doc 51 mechanism 12, "again and again": good answers of one kind of surprise by one act before a habit
BAD = ("rejected", "wrong", "corrected")
READ_LIMIT = 200   # outcomes one read returns at most
SCHEMA = """
CREATE TABLE IF NOT EXISTS outcomes(id INTEGER PRIMARY KEY, at REAL, kind TEXT, act TEXT, what TEXT, who TEXT,
  ref TEXT UNIQUE, ok INTEGER, jobs TEXT, before TEXT, after TEXT, state TEXT, label TEXT, label_by TEXT, label_at REAL);
CREATE INDEX IF NOT EXISTS outcomes_act ON outcomes(act, at);
CREATE INDEX IF NOT EXISTS outcomes_kind ON outcomes(kind, at);
CREATE INDEX IF NOT EXISTS outcomes_state ON outcomes(state, at);
"""
_APPROVAL = re.compile(r"^(approved|rejected|finished) (\w+) #(\d+)")
_CHAIN_TOOL = re.compile(r"^(?P<chain>[^:]+): \S* ?tool (?P<tool>\w+)(?P<rest>.*)$")
_LAZY = re.compile(r"^(?P<cmd>.*?) → exit (?P<code>-?\d+)")


def setting(key):
    return lucy_config.get("outcomes."+key)


def _mask(text, n=WHAT_CHARS):
    return lucy_store.mask_text(str(text or "").replace("\n", " "))[0][:n]


def ensure(db):
    db.executescript(SCHEMA)


def _has(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='outcomes'").fetchone() is not None


def _json(text):
    try:
        got = json.loads(text) if text else {}
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


# -- acts --------------------------------------------------------------------------------------------------------------

def _skipped(tool):
    import lucytop.llm.tools as lucy_tools
    t = lucy_tools.CATALOG.get(tool)
    return t.grade == "read" if t is not None else tool not in (lucy_config.get("mind.inner.act_tools") or ())


def _act_of(row):
    """(kind, act, what, who, ok, label, action id) of one journal row, or None when it is not an act."""
    id, at, source, kind, text, refs = row
    refs = _json(refs)
    who = refs.get("voice") or VOICE_OF_PANE.get(refs.get("pane")) or source
    if isinstance(refs.get("act"), dict) or (kind in ("tool", "command") and refs.get("tool") and source == "lucy-claude"):
        tool = str((refs.get("act") or {}).get("tool") or refs.get("tool") or "")
        if not tool or _skipped(tool):
            return None
        ok = (refs.get("act") or {}).get("ok")
        return "tool", tool, text, who, ok, None, None
    if kind == "approval" and refs.get("action") is not None:
        m = _APPROVAL.match(text or "")
        if m:
            return "action", m.group(2), text, source, None, m.group(1), int(m.group(3))
        return None
    if source == "chain" and kind == "action":
        m = _CHAIN_TOOL.match(text or "")
        if m:
            return "chain", f"chain:{m.group('chain')}", f"{m.group('tool')}{m.group('rest')}", "chain", \
                "→ Error" not in m.group("rest"), None, None
        return None
    if source == "lazy" and kind == "command":
        m = _LAZY.match(text or "")
        if m:
            return "lazy", (m.group("cmd").split() or ["?"])[0], m.group("cmd"), "owner", m.group("code") == "0", None, None
    return None


NOT_CORRECTING = re.compile(r"no\s+(?:rush|thanks?|need|problem|worries|hurry)\b", re.IGNORECASE)   # "no" that corrects nothing


def corrects(head):
    """An owner's line starting with one of outcomes.correction_words ("no rush", "no thanks", "no need" never do)."""
    head = str(head or "").strip().casefold()
    words = [str(w).casefold() for w in setting("correction_words") or ()]
    return not NOT_CORRECTING.match(head) and any(head == w or re.match(re.escape(w)+r"\b", head) for w in words)


def _label_of(row):
    """(label, voices or None for any) of an owner's journal row that labels an earlier act, or None."""
    _, _, source, kind, text, refs = row
    refs = _json(refs)
    if source != "user" or kind != "finding" or refs.get("from") != "owner":
        return None
    if refs.get("steer") in ("confirm", "wrong"):
        return refs["steer"], [refs.get("voice")]
    if refs.get("monologue") == "stream" and not refs.get("steer"):
        if corrects(re.sub(r"^→ \w+: ", "", str(text or ""))):
            return "corrected", [v for v in refs.get("to") or () if v] or None
    return None


# -- readings ----------------------------------------------------------------------------------------------------------

def _words(text):
    return {w for w in re.split(r"[^0-9a-z_]+", str(text).casefold()) if len(w) >= MIN_WORD and not w.isdigit()}


def _open(db, at):
    """The jobs of the episodes open at `at` (DP ruling (b): a habit learns from an episode, not a wake): each kind's
    newest raised surprise that opened an episode (mind.surprise woken or handed to a habit, payload episode) before it,
    its episode not closed since (bus
    mind.episode, the mind loop's Loop._episodes), however long ago it was raised; a raise suppressed because its kind
    was open is that episode."""
    newest = {}
    for kind, stream, when in db.execute(
            "SELECT json_extract(payload, '$.kind'), json_extract(payload, '$.stream'), at FROM events WHERE "
            "topic='mind.surprise' AND at<=? AND json_extract(payload, '$.episode')=1 AND (json_extract(payload, '$.wake')=1 "
            "OR json_extract(payload, '$.habit') IS NOT NULL) ORDER BY id DESC LIMIT ?", (at, BATCH)):
        if kind and kind not in newest and ":" in str(stream):
            newest[kind] = (str(stream).split(":")[1], when)
    return {job for kind, (job, when) in newest.items() if not db.execute(
        "SELECT 1 FROM events WHERE topic='mind.episode' AND json_extract(payload, '$.kind')=? AND at>? AND at<=? LIMIT 1",
        (kind, when, at)).fetchone()}


def jobs_for(db, what, at, norm_jobs=(), host=None):
    """The jobs an act reads (see the module doc): named or touched by its text, or a norm job that changed (or any job
    whose machine surprise was raised) just before it; those that changed first, then by words matched."""
    host, words, since = host or lucy_store.local_host(), _words(what), at-float(setting("window_seconds"))
    changed = {job for (job,) in db.execute("SELECT DISTINCT job FROM changes WHERE host=? AND at>? AND at<=? LIMIT ?",
                                            (host, since, at, BATCH))}
    # a machine surprise raised in that window names its job: a metric job writes no changes rows, its surprise
    # (bus mind.surprise, stream metric:<job>:<label>, changes:<job>, ...) is how it changed
    surprised = {str(stream).split(":")[1] for (stream,) in db.execute(
        "SELECT json_extract(payload, '$.stream') FROM events WHERE topic='mind.surprise' AND at>? AND at<=? AND "
        "json_extract(payload, '$.wake')=1 LIMIT ?", (since, at, BATCH)) if ":" in str(stream)}
    surprised |= _open(db, at)
    changed |= surprised
    found = {}
    if words:
        texts = db.execute("SELECT job, rows FROM latest WHERE host=?", (host,)).fetchall() + db.execute(
            "SELECT job, label FROM changes WHERE host=? AND at>? AND at<=? LIMIT ?", (host, since, at, BATCH)).fetchall()
        for job, text in texts:
            text = str(text or "").casefold()
            found[job] = found.get(job, set()) | {w for w in words if w in text}
    score = {j: len(w) for j, w in found.items() if w}
    score.update({j: score.get(j, 0) for j in changed & (set(norm_jobs) | surprised)})
    return sorted(score, key=lambda j: (j not in changed, -score[j], j))[:int(setting("max_jobs"))]


def _span(db, table, job, lo, hi, host, col="at"):
    row = db.execute(f"SELECT MIN(rowid), MAX(rowid), COUNT(*) FROM (SELECT rowid FROM {table} WHERE host=? AND job=? "
                     f"AND {col}>? AND {col}<=? LIMIT ?)", (host, job, lo, hi, BATCH)).fetchone()
    return [row[0], row[1], row[2]] if row and row[2] else None


def readings(db, job, lo, hi, host=None):
    """Pointers to a job's readings in (lo, hi]: the newest history row at or before hi, the changes and metric rows."""
    host = host or lucy_store.local_host()
    h = db.execute("SELECT rowid, at FROM history WHERE host=? AND job=? AND at<=? ORDER BY at DESC LIMIT 1",
                   (host, job, hi)).fetchone()
    return {"history": list(h) if h else None, "changes": _span(db, "changes", job, lo, hi, host),
            "metrics": _span(db, "metrics", job, lo//60, hi//60, host, col="minute")}


# -- the step ----------------------------------------------------------------------------------------------------------

def _cursor(db):
    row = db.execute("SELECT value FROM meta WHERE key=?", (CURSOR,)).fetchone()
    got = _json(row[0]) if row else {}
    return {"journal": int(got.get("journal") or 0), "events": int(got.get("events") or 0)}


def _insert(db, at, kind, act, what, who, ref, ok, jobs, label=None, label_by=None):
    before = {j: readings(db, j, at-float(setting("window_seconds")), at) for j in jobs}
    db.execute("INSERT OR IGNORE INTO outcomes(at, kind, act, what, who, ref, ok, jobs, before, after, state, label, "
               "label_by, label_at) VALUES(?,?,?,?,?,?,?,?,?,NULL,?,?,?,?)",
               (at, kind, _mask(act, 80), _mask(what), _mask(who, 40), ref, None if ok is None else int(bool(ok)),
                json.dumps(jobs), json.dumps(before), OPEN, label, label_by, at if label else None))


def _label(db, label, voices, at, by="owner"):
    """The owner's label on the newest outcome of one of voices (any, when None) within outcomes.label_seconds."""
    since = at-float(setting("window_seconds"))
    sql, args = "SELECT id FROM outcomes WHERE at>=? AND at<=? AND kind IN ('tool','chain','service','action')", [since, at]
    if voices:
        sql += f" AND who IN ({','.join('?'*len(voices))})"
        args += list(voices)
    row = db.execute(sql+" ORDER BY at DESC, id DESC LIMIT 1", args).fetchone()
    if row:
        db.execute("UPDATE outcomes SET label=?, label_by=?, label_at=? WHERE id=?", (label, by, at, row[0]))
    return row is not None


def step(db, now=None, norm_jobs=(), host=None):
    """One bounded pass (the librarian's loop): new acts past the cursors become open outcomes with their readings
    before; the owner's labels land on them; outcomes whose after window has passed are closed with their readings
    after; rows past outcomes.keep_days are pruned. Returns {"new", "labelled", "closed"}."""
    now = time.time() if now is None else float(now)
    host = host or lucy_store.local_host()
    ensure(db)
    batch, cur = BATCH, _cursor(db)
    out = {"new": 0, "labelled": 0, "closed": 0}
    top = db.execute("SELECT COALESCE(MAX(id), 0) FROM journal").fetchone()[0]
    rows = db.execute("SELECT id, at, source, kind, text, refs FROM journal WHERE id>? AND id<=? AND (kind IN "
                      "('tool','command','approval','action') OR (kind='finding' AND (json_extract(refs, '$.act') IS NOT "
                      "NULL OR json_extract(refs, '$.from')='owner'))) ORDER BY id LIMIT ?", (cur["journal"], top, batch)).fetchall()
    etop = db.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
    events = db.execute("SELECT id, at, source, payload FROM events WHERE id>? AND id<=? AND topic='service.action' "
                        "ORDER BY id LIMIT ?", (cur["events"], etop, batch)).fetchall()
    dedupe, seen = DEDUPE, {}
    with db:
        for row in rows:
            id, at = row[0], float(row[1] or 0)
            label = _label_of(row)
            if label is not None:
                out["labelled"] += _label(db, label[0], label[1], at)
                continue
            got = _act_of(row)
            if got is None:
                continue
            kind, act, what, who, ok, verdict, action = got
            if kind == "action":
                a = db.execute("SELECT kind, title, source, decided_by, decided_at, state FROM actions WHERE id=?",
                               (action,)).fetchone()
                if a is None:
                    continue
                ref = f"action:{action}"
                if verdict == "finished":
                    db.execute("UPDATE outcomes SET ok=? WHERE ref=?", (int(a[5] == "done"), ref))
                    continue
                if db.execute("SELECT 1 FROM outcomes WHERE ref=?", (ref,)).fetchone():
                    db.execute("UPDATE outcomes SET label=?, label_by=?, label_at=? WHERE ref=?", (verdict, a[3], at, ref))
                    out["labelled"] += 1
                    continue
                jobs = jobs_for(db, a[1], at, norm_jobs, host)
                _insert(db, at, "action", a[0], a[1], str(a[2] or "").partition(":")[0] or "?", ref, None, jobs, verdict, a[3])
                out["new"] += 1
                continue
            key = (who, act)
            if kind == "tool" and key in seen and at-seen[key] <= dedupe:
                continue   # the hook's row and its act line are one act
            seen[key] = at
            if kind == "tool" and db.execute("SELECT 1 FROM outcomes WHERE kind='tool' AND who=? AND act=? AND at>=? AND at<=?",
                                             (who, act, at-dedupe, at)).fetchone():
                continue
            _insert(db, at, kind, act, what, who, f"journal:{id}", ok, jobs_for(db, f"{act} {what}", at, norm_jobs, host))
            out["new"] += 1
        for id, at, source, payload in events:
            p = _json(payload)
            what = f"{p.get('action') or ''} {p.get('label') or ''}".strip()
            _insert(db, float(at or 0), "service", f"service:{p.get('action') or '?'}", what, str(source or "?"),
                    f"event:{id}", p.get("ok"), jobs_for(db, what, float(at or 0), norm_jobs, host))
            out["new"] += 1
        j = rows[-1][0] if len(rows) >= batch else top
        e = events[-1][0] if len(events) >= batch else etop
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (CURSOR, json.dumps({"journal": j, "events": e})))
        after = float(setting("window_seconds"))
        for id, at, jobs in db.execute("SELECT id, at, jobs FROM outcomes WHERE state=? AND at<=? ORDER BY at LIMIT ?",
                                       (OPEN, now-after, batch)).fetchall():
            got = {j: readings(db, j, at, at+after, host) for j in json.loads(jobs or "[]")}
            db.execute("UPDATE outcomes SET after=?, state=? WHERE id=?", (json.dumps(got), CLOSED, id))
            out["closed"] += 1
        db.execute("DELETE FROM outcomes WHERE rowid IN (SELECT rowid FROM outcomes WHERE at<? LIMIT ?)",
                   (now-float(setting("keep_days"))*86400, batch))
    return out


# -- reading -----------------------------------------------------------------------------------------------------------

def read(db, act=None, kind=None, since=None, limit=None):
    """[{id, at, kind, act, what, who, ok, jobs, before, after, state, label, label_by, label_at}] newest first: the
    outcomes of one act (its name, e.g. a tool or chain:<name>) or kind (KINDS) since a time. Read-only; [] when the
    table does not exist yet."""
    if db is None or not _has(db):
        return []
    sql, args = "SELECT id, at, kind, act, what, who, ok, jobs, before, after, state, label, label_by, label_at FROM outcomes WHERE 1", []
    if act is not None:
        sql, args = sql+" AND act=?", args+[str(act)]
    if kind is not None:
        sql, args = sql+" AND kind=?", args+[str(kind)]
    if since is not None:
        sql, args = sql+" AND at>=?", args+[float(since)]
    rows = db.execute(sql+" ORDER BY at DESC, id DESC LIMIT ?", (*args, int(limit or READ_LIMIT))).fetchall()
    keys = ("id", "at", "kind", "act", "what", "who", "ok", "jobs", "before", "after", "state", "label", "label_by", "label_at")
    out = []
    for r in rows:
        d = dict(zip(keys, r))
        d["ok"] = None if d["ok"] is None else bool(d["ok"])
        for k in ("jobs", "before", "after"):
            d[k] = json.loads(d[k]) if d[k] else ({} if k != "jobs" else [])
        out.append(d)
    return out


# -- habits (doc 51 mechanism 12) ------------------------------------------------------------------------------------

def _step_of(db, action):
    """(role, tool, args) of an action an approved habit can repeat exactly (a tool or command Decision: its payload's
    tool and args; a service action: service_control with its label, domain and action), else None."""
    import lucytop.llm.tools as lucy_tools
    row = db.execute("SELECT kind, source, payload FROM actions WHERE id=?", (action,)).fetchone()
    if row is None:
        return None
    kind, source, p = row[0], str(row[1] or "").partition(":")[0], _json(row[2])
    source = "lucy" if source == "lucy-claude" else source   # ui/services.py files a voice's request as its journal source
    if isinstance(p.get("tool"), str) and kind in ("tool", "command"):
        tool, args = p["tool"], p.get("args") if p.get("args") is not None else {}
    elif kind == "service":   # ui/services.py's request, as propose files it (flat) or nested under "service"
        import lucytop.ui.services as lucy_services
        try:
            label, domain, action, _ = lucy_services._service(p)
        except ValueError:
            return None
        if lucy_services.untouchable(label) is not None:   # the never-touch list: never a habit's step
            return None
        tool, args = "service_control", {"label": label, "domain": domain, "action": action}
    else:
        return None
    t = lucy_tools.CATALOG.get(tool)
    if t is None:
        return None
    role = source if source in t.roles and source in VOICE_OF_PANE.values() else "task" if "task" in t.roles else None
    return None if role is None else (role, tool, args)


def habits(db, now=None):
    """One bounded habits pass (see the module doc): withdraw approved habits whose runs went badly, then propose the
    new ones. Returns {"proposed", "withdrawn"}."""
    import lucytop.knowledge.surprise as lucy_surprise
    import lucytop.llm.chains as lucy_chains
    now = time.time() if now is None else float(now)
    out = {"proposed": 0, "withdrawn": 0}
    if not _has(db):
        return out
    for name, h in lucy_chains.habits(db):
        bad = db.execute("SELECT 1 FROM outcomes WHERE at>=? AND ((act=? AND (ok=0 OR label IN (?,?,?))) OR (kind='action' "
                         "AND label IN (?,?,?) AND ref IN (SELECT 'action:'||id FROM actions WHERE source=?))) LIMIT 1",
                         (float(h.get("at") or 0), f"chain:{name}", *BAD, *BAD, f"chain:{name}")).fetchone()
        if bad:
            out["withdrawn"] += lucy_chains.withdraw(db, name, "a run of it went badly (its outcome)")
    window, since = float(setting("window_seconds")), now-float(setting("keep_days"))*86400
    surprises = [(at, _json(p)) for at, p in db.execute(
        "SELECT at, payload FROM events WHERE topic='mind.surprise' AND at>=? AND json_extract(payload, '$.wake')=1 "
        "ORDER BY at DESC LIMIT ?", (since, BATCH))]
    if not surprises:
        return out
    ends = [(at, _json(p).get("kind")) for at, p in db.execute(
        "SELECT at, payload FROM events WHERE topic='mind.episode' AND at>=? ORDER BY at DESC LIMIT ?", (since, BATCH))]
    still = lambda t, p, at: p.get("episode") and not any(k == p.get("kind") and t < c <= at for c, k in ends)   # its
    # episode (one the mind tracks: payload episode) open at the act
    answers = {}
    for at, ref, jobs, ok, label in db.execute(
            "SELECT at, ref, jobs, ok, label FROM outcomes WHERE kind='action' AND state=? AND at>=? AND ref LIKE 'action:%' "
            "ORDER BY at DESC LIMIT ?", (CLOSED, since, BATCH)).fetchall():
        p = next((p for t, p in surprises if at-window <= t <= at), None) or next(   # the newest raised surprise just
            (p for t, p in surprises if t <= at and still(t, p, at)), None)   # before it, else the open episode it acts in
        stream = str((p or {}).get("stream") or "")
        if p is None or (stream.startswith(("changes:", "metric:")) and stream.split(":")[1] not in json.loads(jobs or "[]")):
            continue
        step = _step_of(db, int(ref.partition(":")[2]))
        if step is None:
            continue
        kind = p.get("kind") or lucy_surprise.kind(stream, p.get("value"), p.get("expected"), p.get("lead"),
                                                bool(p.get("full")), p.get("bound"))
        good = ok == 1 and label == "approved"
        answers.setdefault((kind, json.dumps(step, sort_keys=True, default=str)), []).append((at, good))
    for (kind, key), seen in answers.items():
        role, tool, args = json.loads(key)
        name = "habit_"+hashlib.sha256(f"{kind} {key}".encode()).hexdigest()[:12]
        withdrawn = db.execute("SELECT MAX(at) FROM events WHERE topic='habit.withdrawn' AND json_extract(payload, '$.name')=?",
                               (name,)).fetchone()[0] or 0
        ended = db.execute("SELECT MAX(COALESCE(decided_at, expires)) FROM actions WHERE kind='shortcut' AND "
                           "json_extract(payload, '$.name')=? AND state IN ('rejected','expired','stale')", (name,)).fetchone()[0] or 0
        seen = [g for at, g in seen if at > max(withdrawn, ended)]   # a rejected (or lapsed) one only on new answers
        if len(seen) < REPEATS or not all(seen) or any(n == name for n, _ in lucy_chains.habits(db)) or db.execute(
                "SELECT 1 FROM actions WHERE kind='shortcut' AND json_extract(payload, '$.name')=? AND state IN "
                "('proposed','approved','running') LIMIT 1", (name,)).fetchone():   # one waiting is never proposed again
            continue
        what = f"{tool} {args if isinstance(args, str) else json.dumps(args, sort_keys=True, default=str)}"
        chain = {"name": name, "purpose": _mask(f"when {kind}: {what}", 100), "role": role, "inputs": {},
                 "steps": [{"tool": tool, "args": args}]}
        try:
            lucy_chains.propose(db, json.dumps(chain), f"{kind} was answered well by {_mask(what, 80)} {len(seen)} times, "
                                "never rejected or corrected", source="librarian",
                                habit={"kind": kind, "irreversible": lucy_chains.irreversible(tool, args)})
            out["proposed"] += 1
        except ValueError:
            continue
    return out
