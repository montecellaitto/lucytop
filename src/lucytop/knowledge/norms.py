"""norms (plan 35 T6; design 26 §4.11 step 4, design 33 §F.5): what is normal for each job, learnt from the collector's
own history with no model.

build(state_db, kdb, now) reads the window of the last `norms.window_days` whole days (UTC midnights, so a rebuild on
the same day is the same window) from state.sqlite3:
- `metrics` (the per-minute, hourly and daily rollups): each (job, label) is bucketed by hour and gives the mean, p10
  and p90 of its hourly averages (labels with fewer than `norms.min_samples` hours are left out);
- `changes`: how many rows each (job, label) added, removed or changed, as a typical rate per day;
- `history`: how many changed readings the job stored, per day.
Jobs are discovered from those rows (nothing is named in code). Each job's baseline is ONE hard doc in the library,
`norm:<job>` (kind `norm`, source `collector`: hard by source), versioned by its window (`<days>d@<last day>`), its
text masked like every doc. With a Mind, each job also gets the statement `job:<job> has norm:<job>`, a `fact` written
by the collector (I3: only trusted sources write facts). Reads are bounded (`norms.max_rows`) and halt() is checked
between jobs, so a dreaming step stays small.

fold(kdb, now) archives (never deletes, I8) the change-batch chunks (docs of a kind in `norms.fold_kinds` whose meta
names their `job`) older than the window once a norm covers their job, at most `norms.fold_batch` per call; it returns
the archived chunk ids so the librarian can drop them from the engine."""
import json
import math
import time

import lucytop.core.config as lucy_config
import lucytop.knowledge.grammar as lucy_grammar
import lucytop.knowledge.library as lucy_library
import lucytop.plane.store as lucy_store

DAY = 86400.0
KIND, SOURCE = "norm", "collector"


def setting(key):
    return lucy_config.get("norms."+key)


def window(now, days=None):
    """(start, end, version): the last `days` whole days (UTC) before the midnight at or before now."""
    days = max(1, int(days if days is not None else setting("window_days")))
    end = math.floor(float(now)/DAY)*DAY
    return end-days*DAY, end, f"{days}d@{time.strftime('%Y-%m-%d', time.gmtime(end-DAY))}"


def percentile(values, q):
    """The q-th percentile (0..100) of values by linear interpolation between the closest ranks."""
    xs = sorted(values)
    if not xs:
        return None
    pos = (len(xs)-1)*max(0.0, min(100.0, float(q)))/100
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo]+(xs[hi]-xs[lo])*(pos-lo)


def _num(x):
    return f"{x:.4g}"


def baselines(state_db, start, end, host=None):
    """{job: {"metrics": {label: {mean, p10, p90, hours}}, "changes": {label: per_day}, "readings_per_day": x}} over
    [start, end) for host (default this host); every query bounded by norms.max_rows."""
    host = host or lucy_store.local_host()
    days, most, least = max(1e-9, (end-start)/DAY), int(setting("max_rows")), int(setting("min_samples"))
    out = {}

    def job(name):
        return out.setdefault(str(name), {"metrics": {}, "changes": {}, "readings_per_day": 0.0})
    hourly = {}
    for name, label, value in state_db.execute(
            "SELECT job, label, AVG(avg) FROM metrics WHERE host=? AND minute>=? AND minute<? AND avg IS NOT NULL "
            "GROUP BY job, label, minute/60 LIMIT ?", (host, int(start//60), int(end//60), most)):
        if value is not None and math.isfinite(float(value)):
            hourly.setdefault((str(name), str(label)), []).append(float(value))
    for (name, label), values in sorted(hourly.items()):
        if len(values) >= least:
            job(name)["metrics"][label] = {"mean": sum(values)/len(values), "p10": percentile(values, 10),
                                           "p90": percentile(values, 90), "hours": len(values)}
    for name, label, count in state_db.execute(
            "SELECT job, label, COUNT(*) FROM changes WHERE host=? AND at>=? AND at<? GROUP BY job, label "
            "ORDER BY COUNT(*) DESC LIMIT ?", (host, start, end, most)):
        job(name)["changes"][str(label)] = count/days
    for name, count in state_db.execute("SELECT job, COUNT(*) FROM history WHERE host=? AND at>=? AND at<? GROUP BY job "
                                        "LIMIT ?", (host, start, end, most)):
        if name in out or count:
            job(name)["readings_per_day"] = count/days
    return out


def render(job, norm, version):
    """The rule text of one job's norm: one line per label, the busiest first, at most norms.max_labels of each part.
    The sentences are the narratives' (config/data/narratives.yaml prose sources norm, norm.metric, norm.change)."""
    cap = int(setting("max_labels"))
    def say(source, rows):
        return [st.text for st in lucy_grammar.narrate_records(rows, lucy_grammar.narratives(source))] if rows else []
    lines = say("norm", [{"job": job, "version": version, "per_day": _num(norm["readings_per_day"])}])
    lines += say("norm.metric", [{"job": job, "label": label, "mean": _num(m["mean"]), "p10": _num(m["p10"]),
                                  "p90": _num(m["p90"]), "hours": m["hours"]} for label, m in list(norm["metrics"].items())[:cap]])
    lines += say("norm.change", [{"job": job, "label": label, "per_day": _num(rate)}
                                 for label, rate in sorted(norm["changes"].items(), key=lambda kv: (-kv[1], kv[0]))[:cap]])
    return lines


def _chunks(lines):
    size = max(1, int(setting("chunk_lines")))
    return ["\n".join(lines[i:i+size]) for i in range(0, len(lines), size)]


def build(state_db, kdb, now=None, mind=None, embedder=None, halt=None):
    """Write each job's norm doc for the current window (see the module doc); with mind, the collector's fact that the
    job has that norm; with embedder, the docs' missing vectors. Returns {"version", "jobs", "docs"}."""
    now = time.time() if now is None else float(now)
    start, end, version = window(now)
    found, jobs = baselines(state_db, start, end), []
    for job, norm in sorted(found.items()):
        if halt is not None and halt():
            break
        if not norm["metrics"] and not norm["changes"]:
            continue
        doc = {"id": f"norm:{job}", "kind": KIND, "source": SOURCE, "ref": f"norms:{job}", "hard": True,
               "title": f"What is normal for {job}", "version": version, "at": end,
               "meta": {"job": job, "window": [start, end], "labels": len(norm["metrics"])+len(norm["changes"])}}
        try:
            missing = lucy_library.upsert_doc(kdb, doc, _chunks(render(job, norm, version)),
                                              model=getattr(embedder, "model", None))
        except ValueError:   # a job name that masking would change is never stored
            continue
        if embedder is not None and missing:
            lucy_library.put_vecs(kdb, embedder.model, missing,
                                  embedder.embed(list(lucy_library.texts(kdb, missing).values())))
        if mind is not None:
            with mind.db:
                mind.node(f"job:{job}", "entity", job, now=now, type="job")
                rate = norm["readings_per_day"]   # plan 44 T4c: how often a reading comes and how many rows one changes
                mind.node(f"norm:{job}", "concept", f"what is normal for {job}", ref=doc["id"], now=now, version=version,
                          every=round(DAY/rate, 3) if rate else None,
                          per_reading=round(sum(norm["changes"].values())/rate, 3) if rate else None)
                mind.edge(f"job:{job}", f"norm:{job}", "has", "norms", now, created_by=SOURCE, rel="has", status="fact")
        jobs.append(job)
    return {"version": version, "jobs": jobs, "docs": len(jobs)}


def covered(kdb):
    """{job: window start} of every norm in the library."""
    out = {}
    for meta, in kdb.execute("SELECT meta FROM docs WHERE kind=? AND source=?", (KIND, SOURCE)):
        try:
            m = json.loads(meta or "{}")
            out[str(m["job"])] = float(m["window"][0])
        except (ValueError, KeyError, TypeError, IndexError):
            continue
    return out


def fold(kdb, now=None):
    """Archive change-batch chunks older than their job's norm window (see the module doc). Returns the chunk ids."""
    kinds = [str(k) for k in (setting("fold_kinds") or [])]
    jobs = covered(kdb)
    if not kinds or not jobs:
        return []
    left, out = max(1, int(setting("fold_batch"))), []
    marks = ",".join("?"*len(kinds))
    for job, start in sorted(jobs.items()):
        if left <= 0:
            break
        rows = [r[0] for r in kdb.execute(
            f"SELECT c.id FROM chunks c JOIN docs d ON d.id=c.doc WHERE c.archived=0 AND c.hard=0 AND c.kind IN ({marks}) "
            "AND json_extract(d.meta, '$.job')=? AND COALESCE(c.at, 0)<? ORDER BY c.at LIMIT ?", [*kinds, job, start, left])]
        if rows:
            with lucy_library.write(kdb):
                kdb.executemany("UPDATE chunks SET archived=1 WHERE id=?", [(r,) for r in rows])
            out += rows
            left -= len(rows)
    return out
