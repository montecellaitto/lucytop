"""How well the mind works (plan 46 T1; design 45 §4, design 45a §2.3 and §3 #1): the signals the librarian's
self-tuning reads, and the need-curve log it fits its decay models on. Read-only over the stores, except the two
librarian-only tables below in mind.sqlite3 (written through the librarian's own mind connection). No model is ever
called; every step is bounded (row caps, LIMITs, a fixed fit grid).

- compute(now) -> {name: Signal}: each signal of NAMES (the existing measures of knowledge/trial.py plus the new ones of
  45 §4) as {name, value, n, baseline, days, target, ok, reason}. value is over the last `signals.window_days`; n is
  its sample count, and under `signals.min_samples` the value is None with reason NOT_ENOUGH (never a division by
  zero). baseline is the mean of the daily values record() kept for the `signals.baseline_days` days before today,
  None (reason NO_HISTORY) until that many days exist. target is (at least, at most) from config `signals.at_least.*`
  and `signals.at_most.*`; a signal with neither (reuse, owner_corrections) is judged by its DIRECTION against its
  baseline within `selfmod.rollback_margin`. ok is True, False, or None when it cannot be judged yet.
- record(db, now): the librarian keeps today's values in `signal_days(day, name, value, n, at)`, pruned past
  `signals.keep_days`.
- The need-curve log (`need_curve(id, at, voice, ref, rank, age, uses, spacing, used)`): one row per top-3 item a voice
  recalled, with the item's age since its last use (days), its prior uses and their mean spacing (days), read from the
  log itself, and whether the voice's turn used it. log_recall() and note_used() only queue (no I/O, safe on the
  recall socket's thread); flush(db) writes the queue on the librarian's mind connection and prunes the table to
  `signals.need_curve.max_rows` rows and `signals.need_curve.keep_days` days.
- fit(db) fits P(used) on the settled log rows with three need-odds models, logit P = a + f(age, uses, spacing):
  exponential (f = ln Σ exp(-t_j/h)), power-law (FSRS retrievability, f = ln (1 + 19/81·t/(S·n))^-0.5) and ACT-R
  base-level (f = ln Σ t_j^-d), one shape parameter on a fixed grid and the intercept by Newton, compared by
  log-likelihood. Offline (a dream step) and bounded by `signals.need_curve.fit_rows`.
- Two read-only theory-of-mind measures (plan 46 T4e, design 33 §14.11 items 2 and 3), never tuned (no TUNABLES):
  agreement_rate, the share of the newest signals.agreement_threads owner threads (plane/chat.py, ended by
  chat.agreed or chat.ended) the two voices agreed on (an owner's "go" counts as a thread, not an agreement); and
  confidence_calibration, the ECE over BINS bins of the voices' confidence lines (monologue.confidence: a number as
  said, a level through signals.confidence_levels) against their turn's act outcomes (accuracy 1 when every act of
  the turn succeeded, 0 when one failed); a turn with no act has no outcome and is not counted. A third (plan 42 x 44,
  ToM item 1): model_mismatch, the share of the voices' model hypotheses (statements from signals.model_sources, the
  models/ pages) resolved within signals.model_days that were contradicted. Doc 51 step 3 adds two (SURPRISE, no
  target, never flagged): surprise_wakes and forecast_hits. explain(): when one is
  flagged (off its target with enough samples), one line in the librarian's stream, once per new value.
- skip_sample(db, now): the week's sample of `signals.skip_sample` novelty-gate skips for the owner's false-skip audit
  (stable within a week). The owner's verdicts live in state meta SKIP_AUDIT ({run id: true when a false skip}); the
  false_skips signal reads them."""
import collections
import hashlib
import json
import math
import re
import time

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store

DAY = 86400.0
NOT_ENOUGH = "not enough data yet"
NO_HISTORY = "not enough history yet"
SKIP_AUDIT = "signals.skip_audit"   # state meta: {task run id: true (a false skip) | false}, the owner's verdicts
# +1 higher is better, -1 lower is better, 0 a band (its targets only). The first eight exist (knowledge/trial.py).
DIRECTION = {"anticipation_hit": 1, "working_set_hit": 1, "reuse": 1, "near_duplicate_share": -1, "singleton_share": 0,
             "owner_corrections": -1, "recall_p95_ms": -1, "tick_p95_ms": -1,
             "recall_usefulness": 1, "resurrection": -1, "gist_adoption": 1, "hypothesis_calibration": -1,
             "established_contradictions": -1, "false_skips": -1, "focus_flicker": -1,
             "agreement_rate": -1, "confidence_calibration": -1, "model_mismatch": -1}
# Doc 51 step 3 (surprise-gated perception and forecasts, knowledge/surprise.py): read-only measures, never tuned, no
# target (direction 0: never flagged). surprise_wakes: voice turns woken by a machine surprise in the window (a count;
# n the machine surprises raised to wake). forecast_hits: the share of forecasts made in the window that were hit with
# lead time (the stream crossed the forecast bound before the horizon; n the forecasts made).
# anticipation_hit keeps its meaning (doc 51 §5: anticipation becomes forecasts): the forecast hit rate for turns, what
# the next turn needs (Mind.anticipate); forecast_hits is the same for the machine's streams.
SURPRISE = {"surprise_wakes": 0, "forecast_hits": 0}
DIRECTION.update(SURPRISE)
# Doc 51 mechanism 14 (getting smarter, measured; its functions are the last block of this file): read-only, never tuned.
GROWTH = {"prediction_error": -1, "handled_without_voice": 1, "false_wakes": -1, "proposals_accepted": 1}
DIRECTION.update(GROWTH)
NAMES = tuple(DIRECTION)
RATES = ("forecast_hits", "anticipation_hit", "working_set_hit", "reuse", "near_duplicate_share", "singleton_share", "recall_usefulness",
         "resurrection", "gist_adoption", "hypothesis_calibration", "established_contradictions", "false_skips",
         "agreement_rate", "confidence_calibration", "model_mismatch")
READ_ONLY = ("agreement_rate", "confidence_calibration", "model_mismatch")   # measures only (plan 46 T4e): explained when flagged, never tuned
READ_ONLY += tuple(SURPRISE)   # doc 51 step 3
READ_ONLY += tuple(GROWTH)     # doc 51 mechanism 14
RATES += ("handled_without_voice", "false_wakes", "proposals_accepted")
THREAD_ENDS = ("chat.agreed", "chat.ended")                 # bus topics that end an owner thread (plane/chat.py)
MODELS = ("exponential", "power", "actr")
QUEUE_MAX = 2000    # queued recalls and uses between flushes (the oldest drop first)
TRACES = 50         # past uses one row's model strength sums at most
T_MIN = 0.01        # days: the youngest trace age a model sees (t^-d stays finite)
BINS = 5            # confidence bins of the hypothesis calibration
SCAN = 5000         # rows one signal query reads at most
SCHEMA = """
CREATE TABLE IF NOT EXISTS need_curve(id INTEGER PRIMARY KEY, at REAL, voice TEXT, ref TEXT, rank INTEGER, age REAL,
  uses INTEGER, spacing REAL, used INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS need_curve_ref ON need_curve(ref, used, at);
CREATE INDEX IF NOT EXISTS need_curve_at ON need_curve(at);
CREATE TABLE IF NOT EXISTS signal_days(day TEXT, name TEXT, value REAL, n INTEGER, at REAL, PRIMARY KEY(day, name));
"""
_queue = collections.deque(maxlen=QUEUE_MAX)   # ("recall"|"used", voice, items, at); deque appends are thread-safe
TICKS = collections.deque(maxlen=1000)         # (at, ms) of the mind loop's ticks (note_tick)


def setting(key):
    return lucy_config.get("signals."+key)


def _mask(text):
    return lucy_store.mask_text(str(text))[0]


def _voices():
    import lucytop.knowledge.mind as lucy_mind
    return lucy_mind.VOICES


def ensure(db):
    """The two tables, on a writable mind.sqlite3 connection (the librarian's)."""
    db.executescript(SCHEMA)


def _has(db, table):
    return db is not None and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()


# -- the need-curve log ---------------------------------------------------------------------------------------------

def log_recall(agent, hits, now=None, db=None):
    """A recall's top-3 (signals.need_curve.top) hits for a voice, queued (other agents are not turns of a voice);
    with db, flushed at once. The call site: knowledge/recall.py answer(), beside on_recall."""
    if agent not in _voices() or not isinstance(hits, (list, tuple)):
        return
    top = [(rank, _mask(h["id"]), float(h.get("at") or 0)) for rank, h in
           enumerate([h for h in hits if isinstance(h, dict) and isinstance(h.get("id"), str)][:int(setting("need_curve.top"))])]
    if top:
        _queue.append(("recall", agent, top, time.time() if now is None else float(now)))
    if db is not None:
        flush(db, now)


def note_used(voice, refs, now=None, db=None):
    """What a voice's turn used (as Mind.mark_used gets it), queued; with db, flushed at once."""
    if voice in _voices():
        refs = [_mask(r) for r in refs if isinstance(r, str)][:QUEUE_MAX]
        if refs:
            _queue.append(("used", voice, refs, time.time() if now is None else float(now)))
    if db is not None:
        flush(db, now)


def note_tick(ms, now=None):
    """One mind tick's duration (the tick_p95_ms guard)."""
    TICKS.append((time.time() if now is None else float(now), float(ms)))


def _history(db, ref, before):
    """(uses, last use, mean spacing in days) of a ref from its earlier used rows (newest TRACES)."""
    ats = [r[0] for r in db.execute("SELECT at FROM need_curve WHERE ref=? AND used=1 AND at<? ORDER BY at DESC LIMIT ?",
                                    (ref, before, TRACES))]
    spacing = (ats[0]-ats[-1])/(len(ats)-1)/DAY if len(ats) > 1 else None
    return len(ats), (ats[0] if ats else None), spacing


def flush(db, now=None):
    """Write the queued recalls and uses (oldest first) on the librarian's mind connection, then prune. Rows written."""
    ensure(db)
    window, wrote = float(setting("need_curve.used_window_seconds")), 0
    with db:
        while _queue:
            kind, voice, items, at = _queue.popleft()
            if kind == "used":
                for ref in items:
                    db.execute("UPDATE need_curve SET used=1 WHERE voice=? AND ref=? AND used=0 AND at>=? AND at<=?",
                               (voice, ref, at-window, at))
                continue
            for rank, ref, hit_at in items:
                uses, last, spacing = _history(db, ref, at)
                last = max(x for x in (last, hit_at, 0.0) if x is not None) or at
                db.execute("INSERT INTO need_curve(at, voice, ref, rank, age, uses, spacing, used) VALUES(?,?,?,?,?,?,?,0)",
                           (at, voice, ref, rank, max(0.0, at-last)/DAY, uses, spacing))
                wrote += 1
        prune(db, now)
    return wrote


def prune(db, now=None):
    """The log kept to its newest signals.need_curve.max_rows rows and keep_days days, the daily values to keep_days."""
    now = time.time() if now is None else float(now)
    db.execute("DELETE FROM need_curve WHERE at<?", (now-float(setting("need_curve.keep_days"))*DAY,))
    db.execute("DELETE FROM need_curve WHERE id<=(SELECT id FROM need_curve ORDER BY id DESC LIMIT 1 OFFSET ?)",
               (int(setting("need_curve.max_rows")),))
    db.execute("DELETE FROM signal_days WHERE at<?", (now-float(setting("keep_days"))*DAY,))


def _settled(now):
    return now-float(setting("need_curve.used_window_seconds"))


# -- the fit --------------------------------------------------------------------------------------------------------

def _traces(np, rows):
    """(N, TRACES) trace ages in days (nan past a row's uses) and the use counts: n = max(1, uses) traces at
    age + j·spacing."""
    out, counts = np.full((len(rows), TRACES), np.nan), np.zeros(len(rows))
    for i, (age, uses, spacing, _) in enumerate(rows):
        n = min(TRACES, max(1, int(uses or 0)))
        out[i, :n] = np.maximum(T_MIN, float(age or 0)+np.arange(n)*float(spacing or 0))
        counts[i] = n
    return out, counts


def _intercept(np, f, y):
    """The intercept a maximising Σ y(a+f) - ln(1+e^(a+f)) (Newton), and that log-likelihood."""
    a = math.log(max(y.mean(), 1e-6)/max(1-y.mean(), 1e-6))-float(np.mean(f))
    for _ in range(25):
        p = 1/(1+np.exp(-np.clip(a+f, -40, 40)))
        h = float(np.sum(p*(1-p)))
        if h <= 1e-12:
            break
        step = float(np.sum(y-p))/h
        a += max(-5.0, min(5.0, step))
        if abs(step) < 1e-9:
            break
    z = np.clip(a+f, -40, 40)
    return a, float(np.sum(y*z-np.logaddexp(0, z)))


def _grids(np):
    return {"exponential": ("h_days", np.geomspace(0.05, 365, 120)), "power": ("s_days", np.geomspace(0.05, 365, 120)),
            "actr": ("d", np.round(np.arange(0.05, 1.501, 0.01), 2))}


def _feature(np, model, x, t, counts):
    if model == "actr":
        return np.log(np.nansum(t**-x, axis=1))
    if model == "exponential":
        m = np.nan_to_num(-t/x, nan=-np.inf)
        top = m.max(axis=1)
        return top+np.log(np.sum(np.exp(m-top[:, None]), axis=1))
    return -0.5*np.log1p((19/81)*t[:, 0]/(x*counts))


def fit(db=None, now=None, rows=None, halt=None):
    """The need-curve fit (see the module doc): {"n", "models": {model: {"param", "value", "intercept", "loglik"}},
    "best"}, or {"n", "reason": NOT_ENOUGH} under signals.min_samples settled rows or without both used and unused
    rows. rows: [(age, uses, spacing, used)] instead of the log. halt() is checked between grid points."""
    import numpy as np
    now = time.time() if now is None else float(now)
    if rows is None:
        rows = [] if not _has(db, "need_curve") else db.execute(
            "SELECT age, uses, spacing, used FROM need_curve WHERE at<=? ORDER BY id DESC LIMIT ?",
            (_settled(now), int(setting("need_curve.fit_rows")))).fetchall()
    rows = list(rows)[:int(setting("need_curve.fit_rows"))]
    y = np.array([float(bool(r[3])) for r in rows])
    if len(rows) < int(setting("min_samples")) or y.min() == y.max():
        return {"n": len(rows), "reason": NOT_ENOUGH}
    t, counts = _traces(np, rows)
    out = {"n": len(rows), "models": {}}
    for model, (param, grid) in _grids(np).items():
        best = None
        for x in grid:
            if halt is not None and halt():
                return {"n": len(rows), "reason": "stopped"}
            a, ll = _intercept(np, _feature(np, model, float(x), t, counts), y)
            if best is None or ll > best[2]:
                best = (float(x), a, ll)
        out["models"][model] = {"param": param, "value": round(best[0], 4), "intercept": round(best[1], 4),
                                "loglik": round(best[2], 3)}
    out["best"] = max(out["models"], key=lambda m: out["models"][m]["loglik"])
    return out


# -- the signals ----------------------------------------------------------------------------------------------------

def _share(a, b):
    return None if not b else round(a/b, 4)


def _pct(values, q):
    values = sorted(values)
    return round(values[min(len(values)-1, max(0, int(math.ceil(q*len(values)))-1))], 3) if values else None


def _existing(state, mind_db, since, now):
    """{name: (value, n)} of the measures knowledge/trial.py already computes, with their sample counts."""
    import lucytop.knowledge.mind as lucy_mind
    import lucytop.knowledge.trial as lucy_trial
    mind = lucy_mind.Mind(db=mind_db, state=state, clock=lambda: now) if mind_db is not None else None
    got = lucy_trial.measures(since, now, state, mind) if mind is not None else lucy_trial.measures(since, now, state, _NoMind())
    active = state.execute("SELECT COUNT(*) FROM memories WHERE status='active'").fetchone()[0]
    made = 0
    ws = 0
    if mind is not None:
        for v in lucy_mind.VOICES:
            row = mind_db.execute("SELECT value FROM meta WHERE key=?", (f"anticipated.{v}",)).fetchone()
            made += int((json.loads(row[0]) if row else {}).get("made", 0))
            ws += sum(n["id"].startswith("memory:") for n in mind.working_set(v, now=now))
    decided = state.execute(
        "SELECT (SELECT COUNT(*) FROM actions WHERE kind='memory' AND state IN ('approved','rejected','done') AND "
        "decided_at>=?) + (SELECT COUNT(*) FROM journal WHERE at>=? AND (text LIKE 'forgot %' OR text LIKE 'owner forgot %'))",
        (since, since)).fetchone()[0]
    import lucytop.knowledge.recall as lucy_recall
    recalls = sum(1 for at, _ in list(lucy_recall.LATENCIES) if since <= at <= now)
    ticks = [ms for at, ms in list(TICKS) if since <= at <= now]
    return {"anticipation_hit": (got.get("anticipation_hit"), made), "working_set_hit": (got.get("working_set_hit"), ws),
            "reuse": (got.get("reuse"), active), "near_duplicate_share": (got.get("near_duplicate_share"), active),
            "singleton_share": (got.get("singleton_share"), active),
            "owner_corrections": (got.get("owner_corrections"), decided),
            "recall_p95_ms": (got.get("recall_p95_ms"), recalls), "tick_p95_ms": (_pct(ticks, .95), len(ticks))}


class _NoMind:
    """No mind.sqlite3 yet: the mind's measures have no data (trial.measures never creates the file through this)."""
    def anticipation_rate(self):
        return None

    def working_set(self, voice, now=None):
        return []


def _usefulness(mind_db, since, now):
    if not _has(mind_db, "need_curve"):
        return None, 0
    n, used = mind_db.execute("SELECT COUNT(*), COALESCE(SUM(used), 0) FROM need_curve WHERE at>=? AND at<=?",
                              (since, _settled(now))).fetchone()
    return _share(used, n), n


def _used_refs(mind_db, refs, until=None):
    """The refs among these with a used need-curve row (before until)."""
    if not refs or not _has(mind_db, "need_curve"):
        return set()
    refs = list(refs)[:SCAN]
    sql = f"SELECT DISTINCT ref FROM need_curve WHERE used=1 AND ref IN ({','.join('?'*len(refs))})"
    return {r[0] for r in mind_db.execute(sql+(" AND at<=?" if until else ""), refs+([until] if until else []))}


def _norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def _resurrection(state, mind_db, since, now, similar):
    """Archived memories last used within signals.resurrection_days before the window that came back: a used top-3
    recall, an active memory created after with the same text, or (with similar(text, k) -> [(ref, cosine)]) one at
    least signals.resurrection_similar alike."""
    days = float(setting("resurrection_days"))*DAY
    gone = state.execute("SELECT id, text, COALESCE(last_used, created, 0) FROM memories WHERE status='archived' AND "
                         "COALESCE(last_used, created, 0)>=? ORDER BY 3 DESC LIMIT ?", (since-days, SCAN)).fetchall()
    if not gone:
        return None, 0
    newer = state.execute("SELECT id, text, created FROM memories WHERE status='active' AND created>=? LIMIT ?",
                          (min(r[2] for r in gone), SCAN)).fetchall()
    texts, created = {}, {r[0]: float(r[2] or 0) for r in newer}
    for r in newer:
        texts.setdefault(_norm(r[1]), []).append(float(r[2] or 0))
    back = _used_refs(mind_db, ["memory:"+r[0] for r in gone])
    cos, came = float(setting("resurrection_similar")), 0
    for mid, text, last in gone:
        hit = "memory:"+mid in back or any(c > last for c in texts.get(_norm(text), ()))
        if not hit and similar is not None:
            try:
                near = list(similar(text, 5))[:5]
            except Exception:
                near = []
            hit = any(float(s) >= cos and created.get(str(r).removeprefix("memory:"), 0) > last for r, s in near)
        came += hit
    return _share(came, len(gone)), len(gone)


def _gist(state, mind_db, since, now):
    """Gist memories (a source starting with one of signals.gist_sources) created within signals.adoption_days: the
    share recalled-and-used (a use, or a used need-curve row) within adoption_days of their creation."""
    days = float(setting("adoption_days"))*DAY
    prefixes = [str(p) for p in setting("gist_sources") or []]
    if not prefixes:
        return None, 0
    likes = " OR ".join("sources LIKE ? ESCAPE '\\'" for _ in prefixes)
    rows = state.execute(f"SELECT id, created, uses, last_used FROM memories WHERE created>=? AND ({likes}) LIMIT ?",
                         (now-days, *('%"'+re.sub(r"([\\%_])", r"\\\1", p)+'%' for p in prefixes), SCAN)).fetchall()
    if not rows:
        return None, 0
    back = _used_refs(mind_db, ["memory:"+r[0] for r in rows])
    adopted = sum(1 for mid, created, uses, last in rows if "memory:"+mid in back or
                  (int(uses or 0) > 0 and last is not None and float(last) <= float(created or 0)+days))
    return _share(adopted, len(rows)), len(rows)


def _calibration(mind_db, since, now):
    """Over the newest resolved hypotheses (confirmed or contradicted): the bin-weighted mean of |mean confidence -
    confirmed rate| over BINS confidence bins."""
    if mind_db is None:
        return None, 0
    rows = mind_db.execute("SELECT confidence, status FROM main.edges WHERE status IN ('confirmed', 'contradicted') "
                           "ORDER BY rowid DESC LIMIT ?", (int(setting("calibration_rows")),)).fetchall()
    return _ece([(0.5 if conf is None else conf, status == "confirmed") for conf, status in rows])


def _ece(pairs):
    """(Σ_b n_b/n·|mean confidence_b - accuracy_b| over BINS equal confidence bins, n) of [(confidence, correct)]."""
    bins = {}
    for conf, ok in pairs:
        c = min(1.0, max(0.0, float(conf)))
        bins.setdefault(min(BINS-1, int(c*BINS)), []).append((c, bool(ok)))
    if not pairs:
        return None, 0
    gap = sum(len(b)*abs(sum(c for c, _ in b)/len(b)-sum(ok for _, ok in b)/len(b)) for b in bins.values())
    return round(gap/len(pairs), 4), len(pairs)


def _agreement(state, now):
    """The newest signals.agreement_threads owner threads that ended (THREAD_ENDS, one per thread): the share the
    voices agreed on (chat.agreed by a voice; the owner settling it with "go" is a thread, not an agreement)."""
    rows = state.execute(f"SELECT payload, topic FROM events WHERE at<=? AND topic IN ({','.join('?'*len(THREAD_ENDS))}) "
                         f"ORDER BY at DESC, id DESC LIMIT ?", (now, *THREAD_ENDS, SCAN)).fetchall()
    want, seen, agreed = int(setting("agreement_threads")), set(), 0
    for payload, topic in rows:
        try:
            p = json.loads(payload) if payload else {}
        except ValueError:
            continue
        thread = p.get("thread") if isinstance(p, dict) else None
        thread = thread.get("id") if isinstance(thread, dict) else thread   # a conversation's tag {id, topic}
        if thread is None or thread in seen:
            continue
        seen.add(thread)
        agreed += topic == "chat.agreed" and p.get("by") in _voices()
        if len(seen) >= want:
            break
    return _share(agreed, len(seen)), len(seen)


def _conf(said):
    """A confidence line's number: as said (0..1), or its level through signals.confidence_levels; None if neither."""
    try:
        return min(1.0, max(0.0, float(said)))
    except (TypeError, ValueError):
        got = (setting("confidence_levels") or {}).get(str(said).lower())
        return None if got is None else float(got)


def _turns(state, since, now):
    """[(confidence, correct)] of the voices' turns in [since, now] with a confidence line and an outcome: a turn is a
    voice's stream line from its Stop hook (refs condensed; monologue.inner), its acts the act lines (refs act {ok})
    of that voice since its previous turn; correct when none failed. A turn with no act is not counted."""
    rows = state.execute("SELECT refs FROM journal WHERE source='lucy-claude' AND kind='finding' AND at>=? AND at<=? "
                         "ORDER BY id DESC LIMIT ?", (since, now, SCAN)).fetchall()
    acts, out = {}, []
    for (refs,) in reversed(rows):
        try:
            r = json.loads(refs) if refs else {}
        except ValueError:
            continue
        voice = r.get("voice") if isinstance(r, dict) else None
        if voice not in _voices() or r.get("monologue") != "stream":
            continue
        if isinstance(r.get("act"), dict):
            acts.setdefault(voice, []).append(bool(r["act"].get("ok")))
        elif "condensed" in r:
            done, conf = acts.pop(voice, []), _conf(r.get("confidence_said", r.get("confidence")))
            if done and conf is not None:
                out.append((conf, all(done)))
    return out


def _models(mind_db, now):
    """The voices' model hypotheses (edge source starting with one of signals.model_sources) resolved within
    signals.model_days: (share contradicted, count). A contradicted one is dated by its close (valid_to), a confirmed
    one by when it was last seen (else made)."""
    prefixes = [str(p) for p in (setting("model_sources") or []) if p]
    if mind_db is None or not prefixes or not _has(mind_db, "edges"):
        return None, 0
    since, like = now-float(setting("model_days"))*DAY, " OR ".join("source LIKE ? ESCAPE '\\'" for _ in prefixes)
    rows = mind_db.execute(
        f"SELECT status FROM edges WHERE ({like}) AND ((status='contradicted' AND valid_to>=? AND valid_to<=?) OR "
        f"(status='confirmed' AND COALESCE(seen, valid_from)>=? AND COALESCE(seen, valid_from)<=?)) LIMIT ?",
        (*[p.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")+"%" for p in prefixes],
         since, now, since, now, SCAN)).fetchall()
    return _share(sum(s == "contradicted" for (s,) in rows), len(rows)), len(rows)


def _wakes(state, since, now):
    """Doc 51 §6 "reacts to real machine surprises": voice turns woken by a machine surprise in the window (initiative
    nudges typed on a mind.surprise); n is the machine surprises raised to wake (bus mind.surprise with wake true)."""
    woke = state.execute("SELECT COUNT(*) FROM (SELECT 1 FROM events WHERE topic='initiative.nudge' AND at>=? AND at<=? AND "
                         "json_extract(payload, '$.event')='mind.surprise' LIMIT ?)", (since, now, SCAN)).fetchone()[0]
    raised = state.execute("SELECT COUNT(*) FROM (SELECT 1 FROM events WHERE topic='mind.surprise' AND at>=? AND at<=? AND "
                           "json_extract(payload, '$.wake')=1 LIMIT ?)", (since, now, SCAN)).fetchone()[0]
    return woke, raised


def _forecast_hits(state, since, now):
    """Doc 51 mechanism 13: (share of the forecasts made in the window that were hit, forecasts made). A hit is the
    loop's mind.forecast_hit for the same stream and made time (the bound crossed with lead time)."""
    made = state.execute("SELECT json_extract(payload, '$.stream'), json_extract(payload, '$.at') FROM events WHERE "
                         "topic='mind.forecast' AND at>=? AND at<=? LIMIT ?", (since, now, SCAN)).fetchall()
    if not made:
        return None, 0
    hit = {(r[0], r[1]) for r in state.execute(
        "SELECT json_extract(payload, '$.stream'), json_extract(payload, '$.made') FROM events WHERE "
        "topic='mind.forecast_hit' AND at>=? LIMIT ?", (since, SCAN))}
    return _share(sum((m[0], m[1]) in hit for m in made), len(made)), len(made)


def _contradictions(state, since, now):
    """Confident active memories (doc 51: confidence at least memory.confidence_established; before doc 51, maturity
    established): the share contradicted (a contradicts link to one) within contradiction_days."""
    ids = [r[0] for r in state.execute("SELECT id FROM memories WHERE status='active' AND (COALESCE(confidence, -1)>=? OR "
                                       "(confidence IS NULL AND maturity='established')) LIMIT ?",
                                       (float(lucy_config.get("memory.confidence_established")), SCAN))]
    if not ids:
        return None, 0
    hit = state.execute(f"SELECT COUNT(DISTINCT dst) FROM memory_links WHERE kind='contradicts' AND at>=? AND "
                        f"dst IN ({','.join('?'*len(ids))})",
                        (now-float(setting("contradiction_days"))*DAY, *ids)).fetchone()[0]
    return _share(hit, len(ids)), len(ids)


def _audit(state):
    row = state.execute("SELECT value FROM meta WHERE key=?", (SKIP_AUDIT,)).fetchone()
    try:
        got = json.loads(row[0]) if row else {}
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def _false_skips(state, since, now):
    """The owner's audited skips (SKIP_AUDIT) among the gate's skips since the window began a week back: the share
    that were false skips."""
    audit = _audit(state)
    if not audit:
        return None, 0
    ids = list(audit)[:SCAN]
    have = {r[0] for r in state.execute(f"SELECT id FROM tasks WHERE created>=? AND id IN ({','.join('?'*len(ids))})",
                                        (min(since, now-7*DAY), *ids))}
    verdicts = [bool(audit[i]) for i in ids if i in have]
    return _share(sum(verdicts), len(verdicts)), len(verdicts)


def _flicker(state, since, now):
    """A→B→A focus changes of one voice within two ticks (mind.tick_seconds), per hour of the window; n is the focus
    changes seen (events of signals.focus_topics with payload {voice, what} (mind.now) or {voice, focus})."""
    topics = [str(t) for t in setting("focus_topics") or []]
    if not topics:
        return None, 0
    rows = state.execute(f"SELECT at, payload FROM events WHERE at>=? AND at<=? AND topic IN ({','.join('?'*len(topics))}) "
                         f"ORDER BY at, id LIMIT ?", (since, now, *topics, SCAN)).fetchall()
    seq = {}
    for at, payload in rows:
        try:
            p = json.loads(payload) if payload else {}
        except ValueError:
            continue
        what = p.get("what", p.get("focus")) if isinstance(p, dict) else None
        if what is not None:
            seq.setdefault(str(p.get("voice")), []).append((float(at), str(what)))
    n = sum(len(s) for s in seq.values())
    span = 2*float(lucy_config.get("mind.tick_seconds"))
    flicks = sum(1 for s in seq.values() for i in range(2, len(s))
                 if s[i][1] == s[i-2][1] != s[i-1][1] and s[i][0]-s[i-2][0] <= span)
    return round(flicks/max(1e-9, (now-since)/3600), 4), n


def targets(name):
    """(at least, at most) of a signal from config (None for none)."""
    lo, hi = (setting("at_least") or {}).get(name), (setting("at_most") or {}).get(name)
    return (None if lo is None else float(lo)), (None if hi is None else float(hi))


def worse(name, base, value):
    """How much worse value is than base in the signal's direction (rates: the absolute change; others relative to
    base); 0 when not worse or not comparable."""
    sign = DIRECTION.get(name, 0)
    if base is None or value is None or not sign:
        return 0.0
    gap = (base-value) if sign > 0 else (value-base)
    if name not in RATES:
        gap = gap/max(abs(float(base)), 1.0)
    return max(0.0, round(float(gap), 4))


def _ok(name, value, base):
    if value is None:
        return None
    lo, hi = targets(name)
    if lo is None and hi is None:
        return None if base is None else worse(name, base, value) <= float(lucy_config.get("selfmod.rollback_margin"))
    return (lo is None or value >= lo) and (hi is None or value <= hi)


def _day(at):
    return time.strftime("%Y-%m-%d", time.localtime(at))


def baseline(mind_db, name, now=None):
    """(mean of the recorded daily values of the signals.baseline_days days before today, days found); the mean is None
    until that many days exist."""
    now = time.time() if now is None else float(now)
    want = int(setting("baseline_days"))
    if not _has(mind_db, "signal_days"):
        return None, 0
    days = {_day(now-i*DAY) for i in range(1, want+1)}
    vals = [r[0] for r in mind_db.execute(f"SELECT value FROM signal_days WHERE name=? AND value IS NOT NULL AND "
                                          f"day IN ({','.join('?'*len(days))})", (name, *sorted(days)))]
    return (round(sum(vals)/len(vals), 4) if len(vals) >= want else None), len(vals)


def compute(now=None, state=None, mind_db=None, similar=None, names=NAMES) -> dict:
    """{name: {name, value, n, baseline, days, target, ok, reason}} (see the module doc). state: a state.sqlite3
    connection (else one is opened); mind_db: a mind.sqlite3 connection (else a read-only one, or none yet)."""
    if state is None:
        with lucy_store.connect() as own:
            return compute(now, own, mind_db, similar, names)
    own = None
    if mind_db is None:
        import lucytop.knowledge.mind as lucy_mind
        mind_db = own = lucy_mind.read_only()
    try:
        return _compute(time.time() if now is None else float(now), state, mind_db, similar, names)
    finally:
        if own is not None:
            own.close()


def _compute(now, state, mind_db, similar, names):
    since = now-float(setting("window_days"))*DAY
    raw = _existing(state, mind_db, since, now) if set(names) & set(NAMES[:8]) else {}
    new = {"recall_usefulness": lambda: _usefulness(mind_db, since, now),
           "resurrection": lambda: _resurrection(state, mind_db, since, now, similar),
           "gist_adoption": lambda: _gist(state, mind_db, since, now),
           "hypothesis_calibration": lambda: _calibration(mind_db, since, now),
           "established_contradictions": lambda: _contradictions(state, since, now),
           "false_skips": lambda: _false_skips(state, since, now),
           "focus_flicker": lambda: _flicker(state, since, now),
           "agreement_rate": lambda: _agreement(state, now),
           "confidence_calibration": lambda: _ece(_turns(state, since, now)),
           "model_mismatch": lambda: _models(mind_db, now),
           "surprise_wakes": lambda: _wakes(state, since, now), "forecast_hits": lambda: _forecast_hits(state, since, now),
           **{n: (lambda n=n: _GROWTH[n](state, since, now)) for n in GROWTH}}   # doc 51 mechanism 14
    least, out = int(setting("min_samples")), {}
    for name in names:
        value, n = raw[name] if name in raw else new[name]()
        reason = None
        if value is None or n < least:
            value, reason = None, NOT_ENOUGH
        base, days = baseline(mind_db, name, now)
        if reason is None and base is None:
            reason = NO_HISTORY
        out[name] = {"name": name, "value": value, "n": int(n), "baseline": base, "days": days,
                     "target": targets(name), "ok": _ok(name, value, base), "reason": reason}
    return out


def _count(db, sql, args):
    if db is None:
        return 0
    return db.execute(f"SELECT COUNT(*) FROM (SELECT {sql} LIMIT {SCAN})", args).fetchone()[0]


# The rows that are new evidence for a signal, each with its own timestamp in [since, now] (self-tuning's pacing).
# compute()'s n is not that: several of its counts are running totals or the whole store. A signal with no timestamped
# source of its own takes its nearest one; one without any counts 0 (never more than it saw).
SAMPLES = {
    # turns: one recall logs up to signals.need_curve.top rows at one time, so a turn is a distinct at (settled)
    **{n: ("mind", "DISTINCT at FROM need_curve WHERE at>=? AND at<=?", "settled")
       for n in ("anticipation_hit", "working_set_hit")},
    "recall_usefulness": ("mind", "1 FROM need_curve WHERE at>=? AND at<=?", "settled"),      # recalled top items
    "near_duplicate_share": ("state", "1 FROM memories WHERE created>=? AND created<=?", "now"),   # new candidates
    "singleton_share": ("state", "1 FROM memories WHERE created>=? AND created<=?", "now"),
    # memories used since, after their creation (a new memory's last_used is its created: not a use)
    "reuse": ("state", "1 FROM memories WHERE last_used>=? AND last_used<=? AND last_used>created", "now"),
    "resurrection": ("state", "1 FROM memories WHERE status='archived' AND COALESCE(last_used, created, 0)>=? AND "
                              "COALESCE(last_used, created, 0)<=?", "now"),               # archived after use since
    "established_contradictions": ("state", "1 FROM memory_links WHERE kind='contradicts' AND at>=? AND at<=?", "now"),
    "agreement_rate": ("state", "DISTINCT json_extract(payload, '$.thread') FROM events WHERE at>=? AND at<=? AND "
                                "topic IN ('chat.agreed', 'chat.ended')", "now"),            # owner threads ended since
    # confidence_calibration: its turns with an outcome since (_turns), counted in samples()
}


def samples(names, since, now=None, state=None, mind_db=None) -> dict:
    """{name: rows of new evidence for the signal taken in [since, now]} (SAMPLES; tick_p95_ms: this process's ticks;
    any other signal 0), each count bounded by SCAN. state / mind_db as compute()."""
    now = time.time() if now is None else float(now)
    if state is None:
        with lucy_store.connect() as own:
            return samples(names, since, now, own, mind_db)
    own = None
    if mind_db is None:
        import lucytop.knowledge.mind as lucy_mind
        mind_db = own = lucy_mind.read_only()
    try:
        out = {}
        for name in names:
            if name == "tick_p95_ms":
                out[name] = min(SCAN, sum(1 for at, _ in list(TICKS) if since <= at <= now))
                continue
            if name == "confidence_calibration":
                out[name] = len(_turns(state, since, now))
                continue
            where, sql, until = SAMPLES.get(name, (None, None, None))
            db = state if where == "state" else mind_db if _has(mind_db, "need_curve") else None
            out[name] = _count(db, sql, (since, _settled(now) if until == "settled" else now)) if sql else 0
        return out
    finally:
        if own is not None:
            own.close()


def record(db, now=None, values=None, similar=None, state=None):
    """The librarian keeps today's value of each signal (values: compute()'s, else computed now) in signal_days."""
    now = time.time() if now is None else float(now)
    ensure(db)
    values = values if values is not None else compute(now, state=state, mind_db=db, similar=similar)
    with db:
        db.executemany("INSERT OR REPLACE INTO signal_days(day, name, value, n, at) VALUES(?,?,?,?,?)",
                       [(_day(now), s["name"], s["value"], s["n"], now) for s in values.values()])
        prune(db, now)
    return values


def explain(state, mind_db, values, now=None):
    """The READ_ONLY signals of values (compute()'s) that are flagged (ok False: off target with enough samples) and
    changed since the last recorded day: one line each in the librarian's stream (narratives signals.flag.<name>,
    monologue.note by the librarian), on state. Read-only otherwise: nothing is tuned. Returns the lines."""
    import lucytop.knowledge.grammar as lucy_grammar
    import lucytop.knowledge.monologue as lucy_monologue
    now = time.time() if now is None else float(now)
    out = []
    for name in READ_ONLY:
        got = (values or {}).get(name) or {}
        if got.get("ok") is not False:
            continue
        before = mind_db.execute("SELECT value FROM signal_days WHERE name=? AND day<? ORDER BY day DESC LIMIT 1",
                                 (name, _day(now))).fetchone() if _has(mind_db, "signal_days") else None
        if before is not None and before[0] == got["value"]:
            continue
        lo, hi = got.get("target") or (None, None)
        text = lucy_grammar.say("signals.flag."+name, {"value": got["value"], "n": got["n"], "target": hi if lo is None else lo})
        lucy_monologue.note(lucy_monologue.LIBRARIAN, text, db=state, now=now, writer=lucy_monologue.LIBRARIAN,
                            extra={"signal": name, "value": got["value"], "n": got["n"]})
        out.append(text)
    return out


# -- the false-skip audit -------------------------------------------------------------------------------------------

def skip_sample(db, now=None, n=None):
    """The week's sample (stable within a week) of at most signals.skip_sample runs the novelty gate skipped in the
    last 7 days: [{id, name, created, input (masked, cut), verdict (the owner's, or None)}], oldest first."""
    import lucytop.plane.tasks as lucy_tasks
    now = time.time() if now is None else float(now)
    n = int(setting("skip_sample") if n is None else n)
    week, audit = int(now//(7*DAY)), _audit(db)
    rows = db.execute("SELECT id, name, created, input FROM tasks WHERE state='skipped' AND error=? AND created>=? "
                      "AND created<=? ORDER BY created DESC LIMIT ?", (lucy_tasks.GATE_ERROR, now-7*DAY, now, SCAN)).fetchall()
    pick = sorted(rows, key=lambda r: hashlib.sha256(f"{week}:{r[0]}".encode()).hexdigest())[:max(0, n)]
    return [{"id": r[0], "name": r[1], "created": r[2], "input": _mask(r[3] or "")[:300],
             "verdict": audit.get(r[0])} for r in sorted(pick, key=lambda r: (r[2] or 0, r[0]))]


# -- doc 51 mechanism 14: getting smarter, measured (read-only, never tuned; Control's Getting smarter row) ----------
# prediction_error: the mean departure, in norm bands, of the window's readings from the norm of the norms.window_days
#   before it (a metric's hourly average from the label's mean over its p10-p90 width; a changed reading's change rows
#   from the job's usual per reading, over max(usual, 1)), each capped at ERR_CAP, plus 1 for each forecast made and
#   resolved (older than mind.forecast_hours) that missed, 0 for each hit; n the readings and forecasts.
# handled_without_voice: of the machine surprises raised to wake (mind.surprise wake true, or handed to an approved
#   habit: payload habit, mechanism 12), the share answered within outcomes.window_seconds by an act that was not a
#   voice's (knowledge/outcomes.py; a habit's chain step) with no voice nudged meanwhile.
# false_wakes: of the voices' initiative wakes (initiative.nudge) settled (older than outcomes.window_seconds), the share
#   whose turn produced nothing (no act or proposal of that voice) and that no owner act or owner line followed.
# proposals_accepted: Decisions approved over Decisions filed in the window (rows born decided not counted); per kind:
#   proposals().
ERR_CAP = 10.0
VOICE_SOURCES = ("lucy", "luke")


def _win():
    return float(lucy_config.get("outcomes.window_seconds"))


def _prediction_error(state, since, now):
    import lucytop.knowledge.norms as lucy_norms
    host, errs = lucy_store.local_host(), []
    base = lucy_norms.baselines(state, since-float(lucy_config.get("norms.window_days"))*DAY, since, host)
    for job, label, avg in state.execute("SELECT job, label, AVG(avg) FROM metrics WHERE host=? AND minute>=? AND minute<? "
                                         "GROUP BY job, label, minute/60 LIMIT ?", (host, int(since//60), int(now//60), SCAN)):
        m = (base.get(job) or {}).get("metrics", {}).get(label)
        if m and avg is not None:
            errs.append(min(ERR_CAP, abs(avg-m["mean"])/max(m["p90"]-m["p10"], abs(m["mean"])*.05, 1e-9)))
    for job, n in state.execute("SELECT h.job, (SELECT COUNT(*) FROM changes c WHERE c.host=h.host AND c.at=h.at AND "
                                "c.job=h.job) FROM history h WHERE h.host=? AND h.at>=? AND h.at<? LIMIT ?", (host, since, now, SCAN)):
        b = base.get(job)
        if b and b["readings_per_day"]:
            usual = sum(b["changes"].values())/b["readings_per_day"]
            errs.append(min(ERR_CAP, abs(n-usual)/max(usual, 1.0)))
    settled = now-float(lucy_config.get("mind.forecast_hours"))*3600
    hit = {r for r in state.execute("SELECT json_extract(payload, '$.stream'), json_extract(payload, '$.made') FROM events "
                                    "WHERE topic='mind.forecast_hit' AND at>=? LIMIT ?", (since, SCAN))}
    errs += [0.0 if r in hit else 1.0 for r in state.execute(
        "SELECT json_extract(payload, '$.stream'), json_extract(payload, '$.at') FROM events WHERE topic='mind.forecast' "
        "AND at>=? AND at<=? LIMIT ?", (since, settled, SCAN))]
    return (round(sum(errs)/len(errs), 4) if errs else None), len(errs)


def _acts(state, lo, hi, voice=None, others=False):
    """Outcomes (knowledge/outcomes.py) in (lo, hi]: of voice, or (others) of anyone but the voices; 0 before the table."""
    if not state.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='outcomes'").fetchone():
        return 0
    marks = ",".join("?"*len(VOICE_SOURCES))
    who, args = (f"who NOT IN ({marks})", VOICE_SOURCES) if others else ("who=?", (voice,))
    return state.execute(f"SELECT COUNT(*) FROM (SELECT 1 FROM outcomes WHERE at>? AND at<=? AND {who} LIMIT 1)",
                         (lo, hi, *args)).fetchone()[0]


def _handled(state, since, now):
    w, out = _win(), []
    for (at,) in state.execute("SELECT at FROM events WHERE topic='mind.surprise' AND (json_extract(payload, '$.wake')=1 OR "
                               "json_extract(payload, '$.habit') IS NOT NULL) AND at>=? AND at<=? LIMIT ?",
                               (since, now, SCAN)).fetchall():
        nudged = state.execute("SELECT 1 FROM events WHERE topic='initiative.nudge' AND at>? AND at<=? LIMIT 1",
                               (at, at+w)).fetchone()
        out.append(bool(_acts(state, at, at+w, others=True)) and not nudged)
    return _share(sum(out), len(out)), len(out)


def _false_wakes(state, since, now):
    w, out = _win(), []
    for at, voice in state.execute("SELECT at, source FROM events WHERE topic='initiative.nudge' AND at>=? AND at<=? LIMIT ?",
                                   (since, now-w, SCAN)).fetchall():
        made = _acts(state, at, at+w, voice=voice) or state.execute(
            "SELECT 1 FROM actions WHERE created>? AND created<=? AND (source=? OR source LIKE ?) LIMIT 1",
            (at, at+w, voice, voice+":%")).fetchone()
        owner = _acts(state, at, at+w, others=True) or state.execute(
            "SELECT 1 FROM journal WHERE at>? AND at<=? AND source='user' AND json_extract(refs, '$.from')='owner' LIMIT 1",
            (at, at+w)).fetchone()
        out.append(not made and not owner)
    return _share(sum(out), len(out)), len(out)


APPROVED = ("approved", "running", "done", "failed")


def proposals(state, since, now) -> dict:
    """{kind: (approved, filed)}: Decisions filed in [since, now] (not rows born decided) and how many were approved."""
    out = {}
    for kind, state_ in state.execute("SELECT kind, state FROM actions WHERE created>=? AND created<=? AND NOT "
                                      "(decided_at IS NOT NULL AND decided_at=created) LIMIT ?", (since, now, SCAN)):
        a, f = out.get(kind, (0, 0))
        out[kind] = (a+(state_ in APPROVED), f+1)
    return out


def _accepted(state, since, now):
    got = proposals(state, since, now).values()
    return _share(sum(a for a, _ in got), sum(f for _, f in got)), sum(f for _, f in got)


_GROWTH = {"prediction_error": _prediction_error, "handled_without_voice": _handled, "false_wakes": _false_wakes,
           "proposals_accepted": _accepted}


def session(db, now=None):
    """Live behaviour gauges over retained events. The subscription is shared across all voices."""
    from lucytop.plane import usage
    from lucytop.knowledge import ladder
    now = time.time() if now is None else now
    today = time.mktime((*time.localtime(now)[:3], 0, 0, 0, -1, -1, -1))
    tokens = dict(db.execute("SELECT role,sum(coalesce(tokens_in,0)+coalesce(tokens_out,0)) FROM llm_calls "
                             "WHERE at>=? AND provider='claude-code' GROUP BY role", (today,)))
    counts = dict(db.execute("SELECT topic,count(*) FROM events WHERE at>=? AND topic IN "
                             "('self.changed','breaker.tripped','schedule') GROUP BY topic", (now-7*86400,)))
    voices = ("mike","lucy","luke")
    lengths = dict(db.execute("SELECT source,round(avg(length(json_extract(payload,'$.answer')))) FROM events "
                              "WHERE at>=? AND topic='response' AND json_extract(payload,'$.origin') IS NULL "
                              "GROUP BY source", (now-86400,)))
    return {"tokens_today":tokens, "remaining":usage.remaining(db),
            "reset":(lucy_store._get_meta(db, "session.allowance") or {}).get("reset"),
            "front_of_mind":{v:len(ladder.context(v)) for v in voices},
            "wakes_last_hour":db.execute("SELECT count(*) FROM events WHERE at>=? AND topic='initiative.nudge'", (now-3600,)).fetchone()[0],
            "open_loops":db.execute("SELECT count(*) FROM graph.ideas WHERE commitment IN ('tracked','planned') AND state!='superseded'").fetchone()[0],
            "decisions":db.execute("SELECT count(*) FROM actions WHERE state='proposed'").fetchone()[0],
            "mean_reply_chars":lengths, "self_changes":counts.get("self.changed",0),
            "breaker_trips":counts.get("breaker.tripped",0),
            "paused_loops":db.execute("SELECT count(*) FROM meta WHERE key LIKE 'session.trip.%'").fetchone()[0],
            "watch":lucy_store._get_meta(db, "self.watch"), "last_watch":lucy_store._get_meta(db, "self.watch_result")}
