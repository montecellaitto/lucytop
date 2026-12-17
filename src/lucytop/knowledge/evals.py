"""The evaluation harness (Beta 3 M0; design 56): `lucytop --evals run|report|rebaseline|record|status`, so every later
change to the mind is judged against one baseline.

Parts of a run (PARTS), each in its own child process with a scratch HOME, data folder and PATH, no model call, and the
same numbers every time (replay.deterministic, a fixed hash seed, deadlines lifted so load never changes an answer: live, a busy librarian can answer worse than this, by keywords alone):
- day: doc 51's 16 moments (config/data/evals/day.yaml; knowledge/replay.py) with the shipped example questions asked
  at the day's end;
- machine: the five-day machine-only run (machine_day.yaml; knowledge/replay_machine.py);
- real: the recorded real day (knowledge/replay_real.py);
- questions: the owner's questions (<data>/evals/questions.yaml) against the recording's frozen library.

Files, all under <data>/evals/ (0700, files 0600; never the repo): real-day-<date>/ (record(): the live stores read
only, the state masked as it is copied), questions.yaml, latest.json, baseline.json. The first report writes the
baseline; later ones compare with it and never replace it (rebaseline does). Each part is compared only when its input
is the baseline's, and a baseline is taken only from a whole run. Reports hold ids, ranks and numbers, never what was found.

The owner's forget (knowledge/erase.py) reaches every file here: forget(job), owed in state meta until done. A copy
that can't be cleaned is deleted.

Questions (config/data/schemas/evals.yaml; load_questions): type single, multi_hop (two or more expected items, all
needed) or unanswerable (nothing expected: the right answer is "don't know"). An expected item is found when a hit is
its `ref` or its title and text hold one of its `text` phrases. Scores (score()): hit_at_5, the share of answerable
questions with an expected item in the top 5 (all_at_5: every expected item); mrr, the mean of 1/rank of the first
expected item in the top `evals.k`; don't know: recall "knows" when a hit is strong or fair
(knowledge.calibration.*); calibration is the mean of the share of unanswerable questions it doesn't know and the share
of answerable ones whose expected item it found and stood by (found, but every hit weak: a false doubt)."""
import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.plane.store as lucy_store

FORMAT = 1
AT = 5
TYPES = ("single", "multi_hop", "unanswerable")
PARTS = ("day", "machine", "real", "questions")
EXAMPLES = lucy_config.ROOT/"config"/"data"/"evals"/"questions.yaml"
SCHEMA = lucy_config.ROOT/"config"/"data"/"schemas"/"evals.yaml"
USAGE = "--evals run [PART ...] | report | rebaseline | record | status"
KNOWS = ("strong", "fair")
# metric -> +1 higher is better, -1 lower is better, 0 shown only
DIRECTION = {
    "day.hit_rate": 1, "day.recalled": 1, "day.checks_failed": -1,
    "examples.hit_at_5": 1, "examples.all_at_5": 1, "examples.mrr": 1, "examples.dont_know": 1,
    "machine.false_wakes_per_day": -1, "machine.missed_wakes": -1, "machine.forecast_hits": 1, "machine.handled_without_voice": 1,
    "machine.model_calls": -1,
    "real.wakes": 0, "real.false_wakes_per_day": -1, "real.handled_without_voice": 1, "real.model_runs_asked": -1,
    "real.recorded_turns_per_outcome": 0,
    "questions.hit_at_5": 1, "questions.all_at_5": 1, "questions.mrr": 1, "questions.dont_know": 1,
    "questions.multi_hop_all_at_5": 1}


def folder():
    return lucy_config.private_folder(lucy_config.data_dir()/"evals")


def save(path, obj):
    """obj as JSON, 0600, whole or not at all."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".evals-")   # 0600
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def _read(path):
    try:
        got = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and got.get("format") == FORMAT else None


@contextlib.contextmanager
def _locked():
    """One recording or forget at a time: a forget that comes during a recording waits, then cleans what it wrote."""
    with open(folder()/".lock", "a", encoding="utf-8") as f:
        os.chmod(f.name, 0o600)
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


# -- the questions ----------------------------------------------------------------------------------------------------

def _check(value, rule, where):
    """value against one schema rule ({type, required, choices, max, fields, items}); ValueError names the place."""
    kind = {"text": str, "list": list, "map": dict}[rule["type"]]
    if not isinstance(value, kind):
        raise ValueError(f"{where}: expected {rule['type']}")
    if len(value) > rule.get("max", 10**6) or len(value) < rule.get("min", 0):
        raise ValueError(f"{where}: from {rule.get('min', 0)} to {rule.get('max')} long")
    if "choices" in rule and value not in rule["choices"]:
        raise ValueError(f"{where}: one of {', '.join(rule['choices'])}")
    if kind is list:
        for i, item in enumerate(value):
            _check(item, rule["items"], f"{where}[{i}]")
    elif kind is dict:
        extra, missing = set(value)-set(rule["fields"]), {k for k, r in rule["fields"].items() if r.get("required")}-set(value)
        if extra or missing:
            raise ValueError(f"{where}: " + "; ".join([f"unknown {k}" for k in sorted(map(str, extra))]+[f"no {k}" for k in sorted(missing)]))
        for k, v in value.items():
            _check(v, rule["fields"][k], f"{where}.{k}")


def load_questions(path):
    """The questions of a file, checked against config/data/schemas/evals.yaml and the rules of their type (ValueError)."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{Path(path).name}: not YAML ({str(exc).splitlines()[0]})") from None
    _check(data, yaml.safe_load(SCHEMA.read_text(encoding="utf-8")), Path(path).name)
    seen = set()
    for q in data["questions"]:
        want = {"single": (1, None), "multi_hop": (2, None), "unanswerable": (0, 0)}[q["type"]]
        n = len(q.get("expect") or ())
        if n < want[0] or (want[1] is not None and n > want[1]):
            raise ValueError(f"{q['id']}: a {q['type']} question expects " + ("nothing" if want[1] == 0 else f"at least {want[0]} item(s)"))
        if not all(e.get("ref") or e.get("text") for e in q.get("expect") or ()):
            raise ValueError(f"{q['id']}: an expected item needs a ref or text")
        if q["id"] in seen:
            raise ValueError(f"{q['id']}: used twice")
        seen.add(q["id"])
    return data["questions"]


def _found(item, hit):
    text = f"{hit.get('title') or ''} {hit.get('text') or ''}".casefold()
    return bool(item.get("ref")) and item["ref"] in (hit.get("id"), hit.get("ref"), hit.get("cite")) or \
        any(t.casefold() in text for t in item.get("text") or ())


def score(answers):
    """The scores (module doc) of [(question, hits best first)]."""
    rows, mean = [], lambda xs: round(sum(xs)/len(xs), 4) if xs else None
    for q, hits in answers:
        ranks = [next((i for i, h in enumerate(hits, 1) if _found(e, h)), None) for e in q.get("expect") or ()]
        got = [r for r in ranks if r]
        knows = any(h.get("strength") in KNOWS for h in hits)
        rows.append({"id": q["id"], "type": q["type"], "ranks": ranks, "knows": knows, "hit": bool(got) and min(got) <= AT,
                     "all": bool(ranks) and len(got) == len(ranks) and max(got) <= AT, "rr": 1/min(got) if got else 0.0})
    able, not_able = [r for r in rows if r["type"] != "unanswerable"], [r for r in rows if r["type"] == "unanswerable"]
    multi = [r for r in able if r["type"] == "multi_hop"]
    doubt = sum(1 for r in able if r["rr"] and not r["knows"])
    right = sum(not r["knows"] for r in not_able)
    stood = sum(1 for r in able if r["rr"] and r["knows"])
    parts = ([right/len(not_able)] if not_able else [])+([stood/len(able)] if able else [])
    return {"questions": len(rows), "hit_at_5": mean([r["hit"] for r in able]), "all_at_5": mean([r["all"] for r in able]),
            "mrr": mean([r["rr"] for r in able]), "multi_hop_all_at_5": mean([r["all"] for r in multi]),
            "dont_know": {"right": right, "of": len(not_able), "false_doubt": doubt, "answerable": len(able), "calibration": mean(parts)},
            "rows": rows}


# -- recording --------------------------------------------------------------------------------------------------------

def _masked(value):
    if not isinstance(value, str):
        return value
    if value[:1] in ("{", "["):
        try:
            got = json.loads(value)
        except ValueError:
            return lucy_store.mask_text(value)[0]
        clean = lucy_store.mask_lines(got)
        return value if clean == got else json.dumps(clean, ensure_ascii=False)
    return lucy_store.mask_text(value)[0]


def _ro(path):
    return lucy_db.connect(path, "knowledge", "ro", 10, isolation_level=None)


def _private_file(path):
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))


def _copy_state(src, dst):
    """Every table of a state store, each text masked again on the way, in one read transaction."""
    _private_file(dst)
    with contextlib.closing(_ro(src)) as s, contextlib.closing(lucy_db.plain(dst)) as d:
        s.execute("BEGIN")
        d.execute("BEGIN")
        for name, sql in s.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            d.execute(sql)
            rows = s.execute(f'SELECT * FROM "{name}"')
            put = f'INSERT INTO "{name}" VALUES({",".join("?"*len(rows.description))})'
            while batch := rows.fetchmany(2000):
                if name == "meta":   # an erase job holds the forgotten text itself
                    batch = [r for r in batch if not str(r[0]).startswith("erase.")]
                d.executemany(put, [[_masked(v) for v in r] for r in batch])
        for (sql,) in s.execute("SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall():
            d.execute(sql)
        d.execute("COMMIT")


def _copy_whole(src, dst):
    """A database whose text is masked already (the library, the mind), without its free pages (VACUUM INTO)."""
    _private_file(dst)
    with contextlib.closing(_ro(src)) as s:
        s.execute("PRAGMA query_only=OFF")   # VACUUM INTO counts as a write; the file itself is open read-only
        s.execute("VACUUM INTO ?", (str(dst),))
    os.chmod(dst, 0o600)


def record(out):
    """Copy the live stores into <data>/evals/real-day-<today>/, read only; a part that is there already is kept. The
    folder."""
    with _locked():
        with contextlib.closing(lucy_store.open_db()) as db:
            if db.execute("SELECT 1 FROM meta WHERE key LIKE 'erase.job.%' LIMIT 1").fetchone():
                raise ValueError("something you forgot is still being erased: try again in a minute")
        return _record(out)


def _record(out):
    where = lucy_config.private_folder(folder()/time.strftime("real-day-%Y-%m-%d"))
    for name, copy in (("state", _copy_state), ("journal", _copy_state), ("knowledge", _copy_whole), ("mind", _copy_whole)):
        src, dst = lucy_config.data_dir()/f"{name}.sqlite3", where/f"{name}.sqlite3"
        if dst.exists() or not src.is_file():
            print(f"{name}: {'kept' if dst.exists() else 'none yet'}", file=out)
            continue
        part = dst.with_name(dst.name+".part")
        part.unlink(missing_ok=True)
        try:
            copy(src, part)
            os.replace(part, dst)
        finally:
            part.unlink(missing_ok=True)
        print(f"{name}: {dst.stat().st_size/2**20:.0f} MiB", file=out)
    print(where, file=out)
    return where


def recordings():
    """The recordings with a state store, oldest first."""
    root = lucy_config.data_dir()/"evals"
    return sorted(p for p in root.glob("real-day-*") if (p/"state.sqlite3").is_file()) if root.is_dir() else []


def _recording():
    """The recording runs use: the baseline's while it is there (so numbers compare), else the newest."""
    have = {p.name: p for p in recordings()}
    base = _read(lucy_config.data_dir()/"evals"/"baseline.json") or {}
    return have.get((base.get("inputs") or {}).get("real")) or (list(have.values()) or [None])[-1]


# -- the owner's forget -----------------------------------------------------------------------------------------------

def forget(job, now=None):
    """Erase an owner's forget (knowledge/erase.py erase: its memories, derived items, pages, docs and needles) from every
    file here. A copy that can't be cleaned is deleted: nothing forgotten stays because of a damaged file."""
    import lucytop.knowledge.erase as lucy_erase
    _sweep()
    root = lucy_config.data_dir()/"evals"
    if not root.is_dir():
        return
    now, needles = time.time() if now is None else now, lucy_erase._escaped(job["needles"])
    with _locked():
        for file in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink() and p.name != ".lock"):
            if file.name == "questions.yaml":
                _forget_questions(file, needles)
                continue
            try:
                if file.suffix == ".sqlite3":
                    forget_db(file, job, now)
                elif file.suffix == ".part" or any(n.encode() in file.read_bytes() for n in needles):   # .part: a recording that died
                    file.unlink(missing_ok=True)
            except Exception as exc:
                print(f"evals: {file.name} could not be cleaned, so it was deleted ({type(exc).__name__})", file=sys.stderr)
                for side in ("", "-wal", "-shm", "-journal"):
                    file.with_name(file.name+side).unlink(missing_ok=True)


def _forget_questions(file, needles):
    """The owner's own file: only the questions (in a file that isn't YAML just now, the lines) holding a needle go."""
    text = file.read_text(encoding="utf-8", errors="replace")
    held = lambda t: any(n in t for n in needles)
    try:
        asked = yaml.safe_load(text)["questions"]
        kept = [q for q in asked if not held(json.dumps(q, ensure_ascii=False))]
        if len(kept) == len(asked) and not held(text):
            return
        new = yaml.safe_dump({"questions": kept}, allow_unicode=True, sort_keys=False) if kept else ""
    except (yaml.YAMLError, KeyError, TypeError):
        if not held(text):
            return
        new = "".join(line for line in text.splitlines(True) if not held(line))
    if not new:
        file.unlink()
        return
    fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=".evals-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(new)
    os.replace(tmp, file)


def forget_db(file, job, now, what="evals copy"):
    """An owner's forget in a private copy of a store (here, or a backup: storage/backup.py)."""
    import lucytop.knowledge.erase as lucy_erase
    with contextlib.closing(lucy_db.plain(file)) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA secure_delete=ON")   # the freed pages are zeroed too
        if file.name == "state.sqlite3":
            db.execute("BEGIN")
            ids = set(job["memories"])
            for batch in lucy_erase._batches(job["needles"]):
                ids |= {r[0] for r in db.execute(f"SELECT id FROM memories WHERE {lucy_erase._like_any('text', batch)}", batch)}
            for batch in lucy_erase._batches(sorted(ids)):
                marks = ",".join("?"*len(batch))
                db.execute(f"DELETE FROM memory_links WHERE src IN ({marks}) OR dst IN ({marks})", batch+batch)
                db.execute(f"DELETE FROM memories WHERE id IN ({marks})", batch)
            import lucytop.knowledge.lineage as lucy_lineage
            lucy_lineage.drop(db, ["memory:"+m for m in ids]+list(job["derived"])+list(job["docs"]))
            lucy_erase._scrub_state(db, job["needles"], what, "owner", now)
            lucy_erase._scrub_meta(db, job["needles"], ids)
            db.execute("DELETE FROM meta WHERE key LIKE 'erase.%'")   # jobs the live store owed when it was copied
            db.execute("COMMIT")
        elif file.name == "journal.sqlite3":
            lucy_erase._scrub_state(db, job["needles"], what, "owner", now)
        elif file.name in ("mind.sqlite3", "world.sqlite3"):
            db.isolation_level = ""
            lucy_erase._mind(job, now, db)
        elif file.name == "knowledge.sqlite3":
            from lucytop.storage import vec
            db.vec = vec.load(db)[0] if db.execute("SELECT 1 FROM sqlite_master WHERE name='item_vecs'").fetchone() else None
            with contextlib.suppress(sqlite3.Error):   # FTS5 from SQLite 3.42: deleted words leave its index at once
                db.execute("INSERT INTO fts(fts, rank) VALUES('secure-delete', 1)")
            lucy_erase.library(db, [], job)
        else:
            raise ValueError("not a copy this harness makes")
        db.commit()
        db.execute("VACUUM")   # secure_delete leaves a moved row's old bytes in its page


# -- running ----------------------------------------------------------------------------------------------------------

def _model():
    """The installed MiniLM's folder, or None (the fake embedder stands in)."""
    where = lucy_config.data_dir()/"models"/"minilm"
    return where if (where/"model.onnx").is_file() and (where/"tokenizer.json").is_file() else None


def _sweep():
    """Delete the scratch folders (copies of the owner's stores) of runs that died without cleaning up."""
    for old in Path(tempfile.gettempdir()).glob("lucytop-evals-*-*"):
        try:
            os.kill(int(old.name.split("-")[2]), 0)
        except ProcessLookupError:
            shutil.rmtree(old, ignore_errors=True)
        except (ValueError, PermissionError):
            pass


def child(part, embedder=None, source=None, questions=None, seed="0"):
    """One part in its own process, on a scratch HOME (so a scratch data folder) that is deleted after; its result."""
    model = None if embedder == "fake" else _model()
    home = Path(tempfile.mkdtemp(prefix=f"lucytop-evals-{os.getpid()}-")).resolve()   # 0700
    try:
        tools = home/"bin"
        tools.mkdir()
        if shutil.which("git"):   # the one tool a replay runs (the Stacks); nothing else is on its PATH
            os.symlink(shutil.which("git"), tools/"git")
        spec = {"part": part, "model": str(model) if model else None, "source": str(source) if source else None,
                "questions": str(questions) if questions else None, "result": str(home/"result.json")}
        env = {k: v for k, v in os.environ.items() if k in ("LANG", "LC_ALL", "TZ", "TMPDIR")}
        env.update(HOME=str(home), PATH=f"{tools}:/usr/bin:/bin" if sys.platform != "darwin" else str(tools), PYTHONHASHSEED=seed,
                   PYTHONPATH=str(lucy_config.ROOT/"src"), PYTHONDONTWRITEBYTECODE="1", LUCYTOP_SOCKET="lucytop-evals",
                   LUCYTOP_COLLECTOR_LABEL="io.lucytop.collector.test")
        got = subprocess.run([sys.executable, "-m", "lucytop.knowledge.evals", "--child", json.dumps(spec)], cwd=home, env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                             timeout=float(lucy_config.get("evals.timeout_seconds")))
        if got.returncode:
            raise RuntimeError(f"{part}: {lucy_store.mask_text(got.stderr.strip()[-1500:])[0] or got.returncode}")
        return json.loads((home/"result.json").read_text(encoding="utf-8"))
    finally:
        shutil.rmtree(home, ignore_errors=True)


def _ask(lib, questions):
    """Each question through the librarian's own answer(), as a voice's recall asks it (the cloud view)."""
    k = int(lucy_config.get("evals.k"))
    return score([(q, lib.answer({"query": q["question"], "k": k}).get("hits") or []) for q in questions])


def _child(spec):
    """The child process: the scratch data folder proven, time and randomness fixed, one part run."""
    home, data = Path(os.environ["HOME"]).resolve(), Path(lucy_config.data_dir()).resolve()
    if not home.name.startswith("lucytop-evals-") or not data.is_relative_to(home):
        raise SystemExit("evals: refused, the data folder is not this run's scratch one (paths.data_dir is set)")
    import lucytop.knowledge.replay as replay
    import lucytop.knowledge.recall as lucy_recall
    os.nice(10)
    lucy_config.private_folder(data)
    real = lucy_config.get
    lifted = {"knowledge.recall_deadline": 600, "knowledge.recall_wait": 600, "knowledge.fallback_wait": 600}
    lucy_config.get = lambda key, *a: lifted[key] if key in lifted else real(key, *a)
    lucy_recall._clock = lambda: 0.0
    embedder = replay.HashEmbedder()
    if spec["model"]:
        import lucytop.knowledge.embed as lucy_embed
        embedder = lucy_embed.load("minilm", folder=Path(spec["model"]))
        if embedder is None:
            raise SystemExit(f"evals: {lucy_embed.reason()}")
    clock = replay.Clock(time.time())
    time.time = clock
    with replay.deterministic():
        got = {"day": _day, "machine": _machine, "real": _real, "questions": _questions}[spec["part"]](spec, clock, embedder)
    Path(spec["result"]).write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")


def _day(spec, clock, embedder):
    import lucytop.knowledge.replay as replay
    data = replay.load()
    day = replay.Replay(data, clock, embedder)
    try:
        day.seed()
        for m in data["moments"]:
            day.moment(m)
        return {**day.report(), "examples": _ask(day.lib, load_questions(EXAMPLES))}
    finally:
        day.close()


def _machine(spec, clock, embedder):
    import lucytop.knowledge.replay_machine as machine
    import lucytop.ui.services as lucy_services
    lucy_services._run = machine.launchctl   # the day's machine's launchd, never the real one
    day = machine.MachineDay(machine.load(), clock, embedder)
    try:
        day.run()
        return {**day.score(), "days": (day.t1-day.at(day.data["score"]["from"]))/86400}
    finally:
        day.close()


def _real(spec, clock, embedder):
    import lucytop.knowledge.replay_real as real
    day = real.RealDay(Path(spec["source"])/"state.sqlite3", clock, embedder)
    try:
        day.run()
        return day.score()
    finally:
        day.close()


def _clone(src, dst):
    """A copy that shares its blocks where the file system can (APFS)."""
    if sys.platform == "darwin" and subprocess.run(["/bin/cp", "-c", str(src), str(dst)], stderr=subprocess.DEVNULL).returncode == 0:
        return
    shutil.copyfile(src, dst)


def _questions(spec, clock, embedder):
    """The owner's questions on a clone of the recording's stores, opened (and upgraded) by this code."""
    import lucytop.knowledge.librarian as lucy_librarian
    import lucytop.knowledge.library as lucy_library
    source = Path(spec["source"])
    for name in ("state", "journal", "knowledge", "mind"):
        if (source/f"{name}.sqlite3").is_file():
            _clone(source/f"{name}.sqlite3", lucy_config.data_dir()/f"{name}.sqlite3")
            os.chmod(lucy_config.data_dir()/f"{name}.sqlite3", 0o600)
    with contextlib.closing(lucy_store.open_db()) as db:
        clock.set(db.execute("SELECT MAX(at) FROM events").fetchone()[0] or clock.t)
        from lucytop.knowledge.mind import carry
        carry.up_to_date(db)   # older recordings hold ideas and links in the state store
    kdb = lucy_library.connect()
    lib = lucy_librarian.Librarian(lucy_store.local_host(), registry={}, embedder=embedder, clock=clock)
    lib._load_engine(kdb)
    while lib.memories(kdb):
        pass
    lib.sync(kdb)
    lib.calibrate(kdb)
    questions = load_questions(spec["questions"])
    scores = _ask(lib, questions)
    multi = [q for q in questions if q["type"] == "multi_hop"]
    for mode in ("spread", "plain"):
        lib.recall_mode = mode
        scores[mode] = _ask(lib, multi)["multi_hop_all_at_5"]
    return scores


def _metrics(part, got):
    """One part's result as {metric: number or None}."""
    if part == "day":
        ex = got["examples"]
        return {"day.hit_rate": got["rate"], "day.recalled": round(got["recalled"]/got["items"], 3), "day.checks_failed": got["checks"]["fail"],
                "examples.hit_at_5": ex["hit_at_5"], "examples.all_at_5": ex["all_at_5"], "examples.mrr": ex["mrr"],
                "examples.dont_know": ex["dont_know"]["calibration"]}
    if part == "machine":
        return {"machine.false_wakes_per_day": round(got["false_wakes"]/got["days"], 3), "machine.missed_wakes": got["missed_wakes"],
                "machine.forecast_hits": got["forecast_hits"], "machine.handled_without_voice": got["handled_without_voice"],
                "machine.model_calls": got["llm_calls"]}
    if part == "real":
        return {**{"real."+k: got[k] for k in ("wakes", "false_wakes_per_day", "handled_without_voice", "model_runs_asked")},
                "real.recorded_turns_per_outcome": got["recorded"]["turns_per_outcome"]}
    return {**{"questions."+k: got[k] for k in ("hit_at_5", "all_at_5", "mrr", "multi_hop_all_at_5")},
            "questions.dont_know": got["dont_know"]["calibration"],
            "questions.one_hop": got.get("spread"), "questions.without_related": got.get("plain")}


def run(parts, out):
    """Run the parts side by side; write latest.json. 0, or 1 when a part failed."""
    import lucytop.knowledge.replay as replay
    from concurrent.futures import ThreadPoolExecutor
    _sweep()
    where, recording = folder(), _recording()
    mine = where/"questions.yaml"
    jobs, inputs = {}, {}
    for part in parts:
        if part == "day":
            jobs[part], inputs[part] = {}, _digest(replay.DAY)+_digest(EXAMPLES)
        elif part == "machine":
            jobs[part], inputs[part] = {}, _digest(replay.DATA/"machine_day.yaml")
        elif recording is None:
            print(f"{part}: skipped, no recording yet (--evals record)", file=out)
        elif part == "real":
            jobs[part], inputs[part] = {"source": recording}, recording.name
        elif not mine.is_file():
            print(f"questions: skipped, write them in {mine}", file=out)
        elif not (recording/"knowledge.sqlite3").is_file():
            print("questions: skipped, the recording has no library (--evals record)", file=out)
        else:
            load_questions(mine)
            jobs[part], inputs[part] = {"source": recording, "questions": mine}, f"{recording.name} {_digest(mine)}"
    report = {"format": FORMAT, "at": time.time(), "embedder": "minilm" if _model() else "fake-384", "inputs": inputs, "metrics": {}, "detail": {}}
    failed = 0
    with ThreadPoolExecutor(max_workers=len(PARTS)) as pool:
        futures = {part: pool.submit(child, part, **kw) for part, kw in jobs.items()}
        for part, future in futures.items():
            try:
                got = future.result()
            except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
                failed, _ = 1, print(f"{part}: FAILED {exc}", file=out)
                inputs.pop(part)
                continue
            report["metrics"].update(_metrics(part, got))
            if part == "day":
                got["moments"] = [{k: v for k, v in m.items() if k != "packet"} for m in got["moments"]]
            report["detail"][part] = got
            print(f"{part}: done", file=out)
    report["partial"] = bool(failed or set(PARTS)-set(parts))
    save(where/"latest.json", report)
    return failed


# -- reporting --------------------------------------------------------------------------------------------------------

def _show(value):
    return "n/a" if value is None else f"{value:g}" if isinstance(value, (int, float)) else str(value)


def _whole(latest, out):
    """A baseline is taken only from a run of every part that could run."""
    if latest.get("partial"):
        print("the latest run left parts out or failed: lucytop --evals run, then this again", file=out)
    return not latest.get("partial")


def report(out):
    """The latest run against the baseline (written from it the first time). 0 no worse, 1 worse, 2 nothing to compare."""
    where = folder()
    latest, base = _read(where/"latest.json"), _read(where/"baseline.json")
    if latest is None:
        print("no run yet: lucytop --evals run", file=out)
        return 2
    if base is None:
        if (where/"baseline.json").exists():
            print("baseline.json can't be read; fix it, or replace it with --evals rebaseline", file=out)
            return 2
        if not _whole(latest, out):
            return 2
        save(where/"baseline.json", latest)
        for name, value in sorted(latest["metrics"].items()):
            print(f"  {name:34} {_show(value):>8}", file=out)
        print(f"baseline written: {where/'baseline.json'}", file=out)
        return 0
    same = {p for p, v in (latest.get("inputs") or {}).items() if (base.get("inputs") or {}).get(p) == v} \
        if latest.get("embedder") == base.get("embedder") else set()
    worse, compared = [], 0
    for name in sorted(set(base["metrics"]) | set(latest["metrics"])):
        a, b, part = base["metrics"].get(name), latest["metrics"].get(name), name.split(".")[0].replace("examples", "day")
        verdict = ""
        if name not in latest["metrics"]:
            verdict = "not run"
        elif part not in same:
            verdict = "not comparable (another input or embedder)"
        else:
            compared += 1
            sign = DIRECTION.get(name, 0)
            if a is not None and b is None and sign:
                verdict = "worse (no longer measured)"
            elif a is not None and b is not None and a != b and sign:
                verdict = "better" if (b-a)*sign > 0 else "worse"
            if verdict.startswith("worse"):
                worse.append(name)
        print(f"  {name:34} {_show(a):>8} -> {_show(b):>8}  {verdict}", file=out)
    if not compared:
        print("not comparable with the baseline: --evals rebaseline takes the latest run as the new one", file=out)
        return 2
    apart = len(set(base["metrics"]) | set(latest["metrics"]))-compared
    if apart:
        print(f"{apart} numbers were not compared", file=out)
    print(f"{len(worse)} worse: {', '.join(worse)}" if worse else "no metric is worse than the baseline", file=out)
    return 1 if worse else 0


def rebaseline(out):
    latest = _read(folder()/"latest.json")
    if latest is None:
        print("no run yet: lucytop --evals run", file=out)
        return 2
    if not _whole(latest, out):
        return 2
    save(folder()/"baseline.json", latest)
    print("the latest run is the new baseline", file=out)
    return 0


def status(out):
    root = lucy_config.data_dir()/"evals"
    print(f"folder: {root}", file=out)
    for p in recordings():
        print(f"recording: {p.name} ({', '.join(f.stem for f in sorted(p.glob('*.sqlite3')))})", file=out)
    try:
        counts = {t: 0 for t in TYPES}
        for q in load_questions(root/"questions.yaml"):
            counts[q["type"]] += 1
        print("questions: "+", ".join(f"{n} {t}" for t, n in counts.items()), file=out)
    except FileNotFoundError:
        print("questions: none yet", file=out)
    except ValueError as exc:
        print(f"questions: {exc}", file=out)
        return 2
    for name in ("baseline", "latest"):
        got = _read(root/f"{name}.json")
        print(f"{name}: "+(time.strftime("%Y-%m-%d %H:%M", time.localtime(got["at"])) if got else "none"), file=out)
    return 0


# -- command line -----------------------------------------------------------------------------------------------------

def add_flags(parser):
    parser.add_argument("--evals", nargs="*", metavar="CMD", help="The mind's evaluation: "+USAGE.removeprefix("--evals "))


def wanted(args):
    return getattr(args, "evals", None) is not None


def run_cli(args, out=None):
    return main(args.evals, out)


def main(argv, out=None):
    out = out or sys.stdout
    verb, rest = (argv[0], argv[1:]) if argv else ("", [])
    if verb == "run" and set(rest) <= set(PARTS) or verb in ("", "report", "rebaseline", "record", "status") and not rest:
        if verb in ("run", "record", "rebaseline", ""):
            import lucytop.plane.chat as lucy_chat
            if lucy_chat.in_voice_pane():
                print("--evals: the baseline and recordings are the owner's, refused inside a voice's pane", file=sys.stderr)
                return 2
        try:
            if verb == "":   # the milestone check: run everything, then report
                return run(PARTS, out) or report(out)
            if verb == "run":
                return run(rest or PARTS, out)
            if verb == "record":
                record(out)
                return 0
            return {"report": report, "rebaseline": rebaseline, "status": status}[verb](out)
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(f"--evals: {exc}", file=sys.stderr)
            return 2
    print("usage: "+USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        _child(json.loads(sys.argv[2]))
    else:
        raise SystemExit(main(sys.argv[1:]))
