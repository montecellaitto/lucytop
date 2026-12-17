"""Initialization recipes (plan 35 T14, execution correction 9): the first baseline of the machine, its documentation,
apps and help docs, built from what already exists. Nothing here reads the machine itself, and nothing here lists the
recipes: they are data.

- **The recipes** are plan 20 tool chains (llm/chains.py validates them) in `config/data/init/<stem>.yaml`, public name
  `init.<stem>` (the chain's own name `init_<stem>`: chain names hold no dot), in the format
  `config/data/schemas/init.yaml`. A personal copy `<data folder>/init/<stem>.yaml` wins over the shipped one or adds a
  new recipe; a broken personal copy is refused with its reason and the shipped one keeps working. Saved through
  lucy_settings (kind `file`, target `init/<stem>.yaml`: validated, versioned as `init:<stem>`, undone by a reset) and
  draftable by Lucy's propose() with that same kind and target. The recipe holds the steps, their order, their targets
  (an indexer by name: its folders stay in the knowledge.* settings; a baseline job; another recipe), the pacing (`idle`,
  `idle_wait_minutes`, `batch`, `wait`, the recipe's `nice`), the consent items and the narration templates.
- **The boundary in code:** every step is a `tool` step naming a catalog tool (llm/tools.py). `init_step` reaches only
  the librarian's indexers (knowledge/indexers REGISTRY plus `summaries`) and JOBS below; any other tool must be a
  read-grade task tool, run through tools.dispatch as a task chain would run it. No shell, no paths.
- **Who runs them:** the librarian (knowledge/librarian.py), the only writer of knowledge.sqlite3, at nice 10 (or the
  recipe's higher `nice`) with throttled disk I/O, one step at a time from its loop. A step never starts while F12
  pauses (`task`); an indexer step halts between sources on F12 and resumes. An `idle` step starts only under the dream
  idle gate (knowledge/dream.py idle), or after waiting its idle_wait_minutes. Jobs and plain tool steps run on a worker
  thread, bounded by `init.step_seconds`.
- **When:** once on first start (the librarian starts the recipe `init.first_start` names when the store meta
  `init.done` is absent, in the background: LucyTop's startup never waits on it); on demand with `lucytop.py --init NAME`,
  Lucy's `chain_run init.NAME` or a chain step `init_step` (all publish `init.run {name, by}`).
- **Resumable and idempotent:** the store meta `init.cursor` ({recipe, steps, done, by, at}) is written after every
  step; a librarian that stops mid-run resumes at the first step not done. The indexers skip unchanged sources.
- **Consent:** one up-front Decision (kind model, verb install, carried out by the librarian: plane/actions.py
  LIBRARIAN_VERBS) bundles the recipe's consent items: the MiniLM download when the pinned model is missing (plan 29's
  own install path, core/install.py step_model: HTTPS, sha256 pins; no new download) and the note on the folders macOS
  will ask about. Without a yes the recipes run keyword-only and say so. No root, no Full Disk Access.
- **Progress:** `knowledge.progress {indexer: <recipe>, step, done, total}` after each step (beside the indexers' own),
  the step's narrated thought with its statement (knowledge/monologue.py narrate) and a journal entry (source
  librarian) for every step."""
import json
import os
import string
import threading
import time
from pathlib import Path
from typing import NamedTuple

import yaml

import lucytop.core.config as lucy_config
import lucytop.plane.journal as lucy_journal
import lucytop.plane.store as lucy_store
import lucytop.storage.message as lucy_message

DIR, SCHEMA = "config/data/init", "config/data/schemas/init.yaml"
PREFIX, CHAIN_PREFIX = "init.", "init_"
TOOL = "init_step"
TOPIC = "init.run"
CURSOR, DONE, CONSENT = "init.cursor", "init.done", "init.consent"
TARGETS = ("index", "job", "recipe")
DOORS = {"cli": "user", "lucy": "lucy-claude", "luke": "lucy-claude", "chain": "chain", "first-start": "librarian", "control": "control"}
MAX_TEXT = 64_000   # bytes of one recipe file


def setting(key):
    return lucy_config.get("init."+key)


def personal_dir():
    return lucy_config.data_dir()/"init"


class Step(NamedTuple):
    id: str        # index:apps, job:machine_md, tool:summary#3
    kind: str      # index, job, tool
    target: str
    args: dict


# -- the baseline jobs (the only code init_step may reach besides the indexers) ---------------------------------------

def _collector_pass(runner, args):
    """The collector's full first pass: wait (at most args wait) until every job it runs unasked has a stored reading. A
    collector that is not running is said, not waited for: its first pass comes when it starts."""
    import lucytop.plane.collector as lucy_collector
    host = lucy_store.local_host()
    jobs = set(lucy_collector.default_jobs()) - set(lucy_config.get("collector.on_demand") or [])
    deadline = time.monotonic()+float(args.get("wait") or 0)
    with lucy_store.connect() as db:
        if not lucy_store.alive(db, host, float(lucy_config.get("collector.alive_age")), ("all", "service", "interactive")):
            return 0, "the collector is not running: its first pass comes when it starts"
        while True:
            have = {r[0] for r in db.execute("SELECT DISTINCT job FROM latest WHERE host=?", (host,))} & jobs
            if have >= jobs or time.monotonic() >= deadline or runner.stopping.is_set():
                return len(have), f"the collector's first pass holds {len(have)} of {len(jobs)} jobs"
            runner.stopping.wait(1.0)


def _summary_build(runner, args):
    import lucytop.plane.summary as lucy_summary
    lucy_summary.build()
    with lucy_store.connect() as db:
        n = db.execute("SELECT COUNT(*) FROM documents WHERE kind='summary' AND host=?", (lucy_store.local_host(),)).fetchone()[0]
    return n, f"the state summary was built ({n} sections)"


def _machine_md(runner, args):
    import lucytop.lazy.machine as lucy_machine
    path = lucy_machine.build()
    return 1, f"Machine.md was written ({path.stat().st_size} bytes)"


JOBS = {"collector_pass": _collector_pass, "summary_build": _summary_build, "machine_md": _machine_md}


def indexers():
    """The indexer names init_step may name: the librarian's ORDER (its REGISTRY plus its own summaries step)."""
    import lucytop.knowledge.librarian as lucy_librarian
    return lucy_librarian.ORDER


# -- loading and validating -----------------------------------------------------------------------------------------

def _schema():
    return lucy_config.base(SCHEMA)


def _typed(spec, value, at):
    """Problems with one value against its schema entry (int, bool, text, strlist; min, max, max_length, choices)."""
    t, why = spec.get("type"), []
    if t == "int" and (isinstance(value, bool) or not isinstance(value, int)):
        return [f"{at}: a whole number"]
    if t == "bool" and not isinstance(value, bool):
        return [f"{at}: true or false"]
    if t == "text" and not isinstance(value, str):
        return [f"{at}: text"]
    if t == "strlist" and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
        return [f"{at}: a list of text"]
    if t == "int":
        if "min" in spec and value < spec["min"] or "max" in spec and value > spec["max"]:
            why.append(f"{at}: between {spec.get('min')} and {spec.get('max')}")
    if "max_length" in spec and len(value) > spec["max_length"]:
        why.append(f"{at}: at most {spec['max_length']} {'characters' if t == 'text' else 'items'}")
    if t == "text" and isinstance(value, str) and not string.Template(value).is_valid():
        why.append(f"{at}: a bad $ placeholder (write $$ for a literal $)")
    if "choices" in spec:
        bad = [v for v in (value if isinstance(value, list) else [value]) if v not in spec["choices"]]
        if bad:
            why.append(f"{at}: {', '.join(map(str, bad))} not one of {', '.join(spec['choices'])}")
    return why


def check(chain, stem, others=None):
    """Problems with one recipe (a Chain) named init.<stem>: the chain format (llm/chains.py validate, role task), the
    init schema, and the boundary (catalog tools only; init_step reaches only the indexers, JOBS and, one level deep,
    another known recipe that names none itself; any other tool a read-grade task tool). others: {name: Chain}."""
    import lucytop.llm.chains as lucy_chains
    import lucytop.llm.tools as lucy_tools
    schema, why = _schema(), []
    why += lucy_chains.validate(chain, "task")
    if chain.name != CHAIN_PREFIX+stem:
        why.append(f"name must be {CHAIN_PREFIX+stem}")
    if chain.role != "task":
        why.append("role must be task")
    inputs = chain.inputs if isinstance(chain.inputs, dict) else {}
    for key, value in inputs.items():
        spec = schema["inputs"].get(key)
        why += [f"inputs.{key}: unknown"] if spec is None else _typed(spec, value, f"inputs.{key}")
    known = set(indexers())
    for i, s in enumerate(chain.steps if isinstance(chain.steps, list) else []):
        at = f"step {i+1}"
        if not isinstance(s, dict) or "tool" not in s:
            why.append(f"{at}: only tool steps (a catalog tool), never if/for_each/while/set/stop")
            continue
        name, args = s["tool"], s.get("args") if isinstance(s.get("args"), dict) else {}
        t = lucy_tools.CATALOG.get(name) if isinstance(name, str) else None
        if t is None:
            why.append(f"{at}: {name!r} is not in the tool catalog (recipes call catalog tools only; no shell)")
            continue
        if name != TOOL:
            if t.grade != "read" or "task" not in t.roles:
                why.append(f"{at}: {name} is a {t.grade} tool; a recipe calls only read-grade task tools besides {TOOL}")
            for key in schema["tool_step"]["args"]:
                if key in args:
                    why += _typed(schema["init_step"]["args"][key], args[key], f"{at} {key}")
            continue
        given = [k for k in TARGETS if k in args]
        if len(given) != 1:
            why.append(f"{at}: {TOOL} takes exactly one of {', '.join(TARGETS)}")
            continue
        for key, value in args.items():
            spec = schema["init_step"]["args"].get(key)
            why += [f"{at}: unknown argument {key}"] if spec is None else _typed(spec, value, f"{at} {key}")
        target = args[given[0]]
        if given[0] == "index" and target not in known:
            why.append(f"{at}: unknown indexer {target!r} (one of {', '.join(sorted(known))})")
        elif given[0] == "job" and target not in JOBS:
            why.append(f"{at}: unknown job {target!r} (one of {', '.join(JOBS)})")
        elif given[0] == "recipe":
            sub = (others or {}).get(target)
            if sub is None:
                why.append(f"{at}: unknown recipe {target!r}")
            elif target == PREFIX+stem or any(isinstance(x, dict) and isinstance(x.get("args"), dict) and "recipe" in x["args"]
                                              for x in sub.steps or []):
                why.append(f"{at}: {target} names a recipe itself (one level only)")
    return why


def parse(text, stem, others=None):
    """(Chain, problems) for a recipe's text."""
    import lucytop.llm.chains as lucy_chains
    if not isinstance(text, str) or len(text.encode()) > MAX_TEXT:
        return None, [f"a recipe is YAML text of at most {MAX_TEXT} bytes"]
    try:
        chain = lucy_chains.load(text)
    except ValueError as exc:
        return None, [str(exc)]
    return chain, check(chain, stem, others)


def _files():
    """{stem: (shipped path or None, personal path or None)} by discovery."""
    out = {}
    for which, folder in ((0, lucy_config.ROOT/DIR), (1, personal_dir())):
        if folder.is_dir():
            for p in sorted(folder.glob("*.yaml")):
                if p.is_file() and not p.is_symlink() and lucy_config._NAME.fullmatch(p.stem):
                    out.setdefault(p.stem, [None, None])[which] = p
    return out


def _read(path):
    try:
        return path.read_text(encoding="utf-8") if path is not None else None
    except (OSError, UnicodeError):
        return None


def load_all():
    """({init.<stem>: Chain} usable now, {init.<stem>: [problems]} refused). A personal copy wins when it is valid; a
    broken one is refused (its reasons kept) and the shipped one is used. Checked twice so recipes may name each other."""
    files = _files()
    texts = {}
    for stem, (shipped, mine) in files.items():
        texts[stem] = [(src, t) for src, t in (("yours", _read(mine)), ("shipped", _read(shipped))) if t is not None]
    import lucytop.llm.chains as lucy_chains
    loose = {}
    for stem, opts in texts.items():
        for _, t in opts:
            try:
                loose[PREFIX+stem] = lucy_chains.load(t)
                break
            except ValueError:
                continue
    good, bad = {}, {}
    for stem, opts in texts.items():
        for src, t in opts:
            chain, why = parse(t, stem, loose)
            if not why:
                good[PREFIX+stem] = chain
                break
            bad.setdefault(PREFIX+stem, []).extend(f"{src}: {w}" for w in why)
    return good, bad


def recipes():
    return load_all()[0]


def canonical(name, found=None):
    """init.apps, init_apps or apps -> init.apps; an indexer or job name stays itself (a one-step run)."""
    name = str(name or "").strip()
    found = recipes() if found is None else found
    for cand in (name, PREFIX+name.removeprefix(CHAIN_PREFIX), PREFIX+name.removeprefix(PREFIX)):
        if cand in found:
            return cand
    if name in indexers() or name in JOBS:
        return name
    bad = load_all()[1].get(PREFIX+name.removeprefix(PREFIX).removeprefix(CHAIN_PREFIX))
    raise ValueError(f"recipe {name!r} is refused: " + "; ".join(bad[:4]) if bad else
                     f"unknown initialization recipe {name!r} (one of {', '.join(n[len(PREFIX):] for n in found)})")


def _steps(chain, found):
    for i, s in enumerate(chain.steps):
        args = dict(s.get("args") or {})
        if s["tool"] != TOOL:
            yield Step(f"tool:{s['tool']}#{i+1}", "tool", s["tool"], args)
        elif "recipe" in args:
            yield from _steps(found[args["recipe"]], found)
        else:
            kind = "index" if "index" in args else "job"
            yield Step(f"{kind}:{args[kind]}", kind, args[kind], args)


def plan(name, found=None):
    """(canonical name, [Step]) a recipe (or one indexer or job) runs, in order, each step once."""
    found = recipes() if found is None else found
    name = canonical(name, found)
    if name not in found:
        kind = "index" if name in indexers() else "job"
        return name, [Step(f"{kind}:{name}", kind, name, {kind: name})]
    out = {}
    for st in _steps(found[name], found):
        out.setdefault(st.id, st)
    return name, list(out.values())


def inputs(name, found=None):
    found = recipes() if found is None else found
    chain = found.get(name)
    return dict(chain.inputs) if chain is not None and isinstance(chain.inputs, dict) else {}


# -- editing (lucy_settings kind file, target init/<stem>.yaml) -------------------------------------------------------

def target_stem(target):
    stem = str(target or "").removeprefix("init/").removesuffix(".yaml")
    if not str(target or "").startswith("init/") or not lucy_config._NAME.fullmatch(stem):
        raise ValueError(f"an initialization recipe target is init/<name>.yaml, not {target!r}")
    return stem


def text_of(target):
    """The effective text of a recipe (yours when valid, else the shipped one); "" for a new one."""
    stem = target_stem(target)
    shipped, mine = _files().get(stem, (None, None))
    good, _ = load_all()
    if mine is not None and good.get(PREFIX+stem) is not None and _read(mine) is not None:
        chain, why = parse(_read(mine), stem, good)
        if not why:
            return _read(mine)
    return _read(shipped) or ""


def check_text(target, text):
    """Raise ValueError unless text may be saved as the recipe (format, schema, boundary). Writes nothing."""
    stem = target_stem(target)
    good, _ = load_all()
    _, why = parse(text, stem, good)
    if why:
        raise ValueError(f"init.{stem} refused: " + "; ".join(why[:6]))


def save(target, text):
    """Save a personal recipe (validated, 0600 in <data folder>/init/), versioned as init:<stem>."""
    import lucytop.lucy.settings as lucy_settings
    check_text(target, text)
    stem = target_stem(target)
    lucy_config.write_private(personal_dir()/f"{stem}.yaml", text)
    with lucy_store.connect() as db:
        lucy_settings._record(db, f"init:{stem}", text, f"recipe init.{stem} changed", "settings.changed",
                              {"key": f"init:{stem}", "chars": len(text)})
    return {"file": target, "changed": [f"init.{stem}"], "version": None}


def reset(target):
    import lucytop.lucy.settings as lucy_settings
    stem = target_stem(target)
    path = personal_dir()/f"{stem}.yaml"
    if path.exists():
        path.unlink()
        with lucy_store.connect() as db:
            lucy_settings._record(db, f"init:{stem}", "", f"recipe init.{stem} reset to the shipped one", "settings.changed",
                                  {"key": f"init:{stem}", "chars": 0})


# -- the store meta --------------------------------------------------------------------------------------------------

def meta(db, key):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    try:
        got = json.loads(row[0]) if row else None
    except (TypeError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def put(db, key, value):
    with db:
        if value is None:
            db.execute("DELETE FROM meta WHERE key=?", (key,))
        else:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, json.dumps(value)))


def request(db, name, by):
    """Ask the librarian to run a recipe (or one indexer or job): publishes init.run {name, by} and journals it.
    Returns the canonical name; ValueError when unknown or refused."""
    name, _ = plan(name)
    with db:
        lucy_journal.record_now(db, DOORS.get(by, "user"), "request", f"init {name} asked ({by})", refs={"init": name})
    lucy_store.publish(db, TOPIC, by, {"name": name, "by": by}, src=lucy_message.speaker(by, "init"))
    return name


def status(db):
    """{done, cursor, consent, action}: the first baseline's marker, the run in hand, the consent Decision."""
    consent = meta(db, CONSENT)
    action = None
    if consent and consent.get("action"):
        row = db.execute("SELECT state FROM actions WHERE id=?", (consent["action"],)).fetchone()
        action = row[0] if row else None
    return {"done": meta(db, DONE), "cursor": meta(db, CURSOR), "consent": consent, "action": action}


# -- the consent Decision --------------------------------------------------------------------------------------------

def model_missing():
    """True when the pinned MiniLM's files are not in its folder (the install path would offer them). False when the
    model is there, not pinned, or the embedder is not MiniLM."""
    import lucytop.knowledge.embed as lucy_embed
    if str(lucy_config.get("knowledge.embedder") or "minilm") != "minilm":
        return False
    try:
        pins = lucy_embed.pins("minilm")
    except KeyError:
        return False
    if not all(pins.values()):
        return False
    folder = lucy_embed.folder("minilm")
    return not all((folder/f).is_file() for f in lucy_embed.FILES.values())


def folders_note(folders):
    return ("macOS may ask once whether LucyTop may read " + (", ".join(map(str, folders)) or "your folders")
            + ": the file map lists names, sizes and times only; Don't Allow leaves a folder out. No Full Disk Access, "
              "nothing runs as root.")


def install_model():
    """The approved download, through plan 29's own install path (core/install.py step_model: HTTPS, sha256 pins).
    Returns (ok, lines)."""
    import lucytop.core.install as lucy_install
    lines = []
    ctx = lucy_install.Ctx(answer=lambda question: "y", out=lines.append)
    ok = lucy_install.step_model(ctx, {})
    return bool(ok) and not ctx.failed, lines


def fill(template, values):
    """A narration template with $name placeholders filled (string.Template: never evaluated), masked."""
    if not template:
        return ""
    try:
        text = string.Template(str(template)).safe_substitute({k: str(v) for k, v in values.items()})
    except ValueError:
        text = str(template)
    return lucy_store.mask_text(" ".join(text.split()))[0][:300]


# -- the runner (inside the librarian) -------------------------------------------------------------------------------

class Runner:
    """One recipe run at a time, driven by the librarian's loop: next() hands it the next indexer or runs a job or a
    read tool on a worker thread; indexed() records a finished indexer step. Requests made meanwhile wait their turn."""

    def __init__(self, lib, jobs=None, clock=time.time):
        self.lib, self.jobs, self.clock = lib, dict(JOBS if jobs is None else jobs), clock
        self.cursor, self.steps, self.current, self.pending = None, {}, None, []
        self.worker, self.started, self.waiting_since, self.why = None, None, None, ""
        self.installing, self.stopping = None, threading.Event()

    @property
    def active(self):
        return self.cursor is not None

    def _db(self):
        return self.lib._state()

    def journal(self, text, kind="finding", **refs):
        db = self._db()
        with db:
            lucy_journal.record_now(db, "librarian", kind, text, refs={"init": (self.cursor or {}).get("recipe"), **refs})

    def narrate(self, text, statement=None):
        import lucytop.knowledge.monologue as lucy_monologue
        try:
            lucy_monologue.narrate(text, [statement] if statement else (), db=self._db())
        except Exception as exc:
            self.lib.report("init thought", exc)

    def save(self):
        put(self._db(), CURSOR, self.cursor)

    # -- starting -----------------------------------------------------------------------------------------------------
    @lucy_message.because("LucyTop sets itself up")
    def boot(self):
        """At the librarian's start: resume an unfinished run, else start the init.first_start recipe once when the first
        baseline was never made (store meta init.done absent). True when a run is active."""
        db = self._db()
        cur = meta(db, CURSOR)
        if cur and isinstance(cur.get("done"), list) and cur.get("recipe"):
            try:
                name, steps = plan(cur["recipe"])
            except ValueError as exc:
                self.journal(f"init {cur['recipe']} cannot resume: {exc}", kind="error")
                put(db, CURSOR, None)
                return False
            self._begin(name, steps, cur.get("by") or "resume", cur["done"], cur.get("at"))
            left = [s.id for s in steps if s.id not in cur["done"]]
            self.journal(f"init {name} resumes at {left[0] if left else 'its end'} ({len(steps)-len(left)} of {len(steps)} steps done)",
                         kind="action")
            self.consent()
            return True
        first = str(setting("first_start") or "").strip()
        if first and meta(db, DONE) is None:
            try:
                self.start(first, "first-start")
            except ValueError as exc:
                self.journal(f"init: the first-start recipe {first} is refused: {exc}", kind="error")
                return False
            return True
        return False

    def _begin(self, name, steps, by, done=(), at=None):
        self.steps = {s.id: s for s in steps}
        self.cursor = {"recipe": name, "steps": [s.id for s in steps], "done": [d for d in done if d in self.steps],
                       "by": str(by), "at": at or self.clock(), "first": name == canonical_first()}
        self.save()
        nice = inputs(name).get("nice")
        if isinstance(nice, int):
            try:
                now = os.getpriority(os.PRIO_PROCESS, 0)
                if nice > now:
                    os.nice(nice-now)   # only ever raised (an unprivileged process cannot lower it again)
            except OSError:
                pass

    def start(self, name, by):
        """Start a recipe now, or queue it behind the run in hand (the same recipe is never queued twice)."""
        name, steps = plan(name)
        if self.cursor is not None:
            if name != self.cursor["recipe"] and name not in [n for n, _ in self.pending]:
                self.pending.append((name, by))
            return
        self._begin(name, steps, by)
        self.journal(f"init {name} started: {', '.join(s.id for s in steps)} ({by})", kind="action")
        self.consent()

    def consent(self):
        """The one up-front Decision (once ever) for the recipe's consent items: the MiniLM download when missing, with
        the folders note. Without a model the run goes on keyword-only and says so."""
        import lucytop.plane.actions as lucy_actions
        db = self._db()
        want = inputs(self.cursor["recipe"])
        items, folders = list(want.get("consent") or []), list(want.get("prompt_folders") or [])
        c = meta(db, CONSENT)
        if c is None and items:
            note = folders_note(folders) if "folders" in items else ""
            if "model" in items and self.lib.engine is None and model_missing():
                aid = lucy_actions.propose(db, "model", "Initialize: download MiniLM for search by meaning"
                                           + ("; macOS may ask for folders" if note else ""), "spends", "librarian",
                                           {"verb": "install", "model": "minilm", "folders": folders if note else [],
                                            "why": f"{self.cursor['recipe']} indexes this machine. MiniLM (about 90 MB, HTTPS, "
                                                   "checked against the sha256 pinned in config/lucytop.yaml) lets recall search "
                                                   "by meaning; without it recall is keyword-only. "+note})
                c = {"action": aid, "at": self.clock(), "state": "asked"}
            else:
                c = {"action": None, "at": self.clock(), "state": "noted"}
                if note:
                    self.journal("init: "+note)
            put(db, CONSENT, c)
        if self.lib.engine is None:
            why = (f"the MiniLM download waits for your yes (Decision #{c['action']})" if c and c.get("action") and c.get("state") == "asked"
                   else f"no model: {self.lib.reason or 'keyword-only'}")
            self.journal(f"init runs keyword-only: {why}")
            self.narrate(f"init runs keyword-only: {why}")

    # -- stepping -----------------------------------------------------------------------------------------------------
    def next(self, kdb):
        """One look at the run (the librarian calls it while its own queue is empty and F12 is off): ("index", name,
        batch) to run that indexer, ("done", recipe, first) when the run just ended, else None (a job running, waiting)."""
        c = self.cursor
        if c is None:
            return None
        if self.worker is not None:
            step, thread, box = self.worker
            if thread.is_alive() and time.monotonic()-self.started < float(setting("step_seconds")):
                return None
            self.worker = None
            if thread.is_alive():
                self.finish(step, {"result": f"{step.id} took longer than init.step_seconds; left running"}, ok=False)
            elif "error" in box:
                self.finish(step, {"result": f"{step.id} failed: {box['error']}"}, ok=False)
            else:
                self.finish(step, {"count": box["n"], "result": box["text"]})
            return None
        left = [self.steps[i] for i in c["steps"] if i not in c["done"]]
        if not left:
            return self.complete()
        step = left[0]
        if step.args.get("idle"):
            if not self.lib.idle():
                self.waiting_since = self.waiting_since or time.monotonic()
                most = step.args.get("idle_wait_minutes", setting("idle_wait_minutes"))
                if time.monotonic()-self.waiting_since < float(most)*60:
                    self.why = f"{step.id} waits for idle (dream gate)"
                    return None
            self.waiting_since, self.why = None, ""
        self.current = step
        self.journal(f"init {c['recipe']}: {step.id} started", kind="action", step=step.id)
        if step.kind == "index":
            return ("index", step.target, step.args.get("batch"))
        box = {}

        def work():
            try:
                if step.kind == "job":
                    box["n"], box["text"] = self.jobs[step.target](self, step.args)
                else:
                    import lucytop.llm.tools as lucy_tools
                    args = {k: v for k, v in step.args.items() if k not in ("narrate", "statement")}
                    out = lucy_tools.dispatch(step.target, args, role="task")
                    if out.startswith("Error"):
                        raise ValueError(out)
                    box["n"], box["text"] = len(out.splitlines()), f"{step.target}: {out[:200]}"
            except Exception as exc:
                box["error"] = lucy_store.mask_text(f"{type(exc).__name__}: {exc}")[0][:300]
        thread = threading.Thread(target=lucy_message.carried(work), name=f"lucytop-init-{step.target}", daemon=True)
        self.worker, self.started = (step, thread, box), time.monotonic()
        thread.start()
        return None

    @lucy_message.because("LucyTop sets itself up")
    def indexed(self, kdb, name):
        """The librarian finished indexer name: the run's step when it is the one in hand."""
        step = self.current
        if self.cursor is None or step is None or step.kind != "index" or step.target != name:
            return
        import lucytop.knowledge.library as lucy_library
        try:
            counts = json.loads(lucy_library.meta(kdb, f"pass.{name}") or "{}")
        except ValueError:
            counts = {}
        self.finish(step, {**{k: int(counts.get(k) or 0) for k in ("seen", "changed", "removed", "errors")},
                           "count": int(counts.get("seen") or 0), "result": f"{name}: seen {int(counts.get('seen') or 0)}"})

    def finish(self, step, values, ok=True):
        c = self.cursor
        if step.id not in c["done"]:
            c["done"].append(step.id)
        self.current = None
        self.save()
        values = {"seen": 0, "changed": 0, "removed": 0, "errors": 0, "count": 0, "result": "", **values,
                  "step": step.target, "recipe": c["recipe"]}
        said = fill(step.args.get("narrate"), values) if ok else ""
        said = said or f"init {c['recipe']}: {values['result'] or step.id}"
        self.journal(f"init {c['recipe']}: {step.id} {'done' if ok else 'not done'}: {said}", kind="finding" if ok else "error",
                     step=step.id)
        try:
            lucy_store.publish(self._db(), "knowledge.progress", "librarian",
                               {"indexer": c["recipe"], "step": step.id, "done": len(c["done"]), "total": len(c["steps"])})
        except Exception as exc:
            self.lib.report("init progress", exc)
        self.narrate(said, fill(step.args.get("statement"), values) if ok else None)

    def complete(self):
        c, db = self.cursor, self._db()
        keyword = self.lib.engine is None
        if c.get("first"):
            put(db, DONE, {"at": self.clock(), "by": c["by"], "recipe": c["recipe"], "keyword_only": keyword,
                           "steps": len(c["steps"])})
        put(db, CURSOR, None)
        self.cursor, self.steps = None, {}
        said = f"init {c['recipe']} done: {len(c['steps'])} steps" + (" (keyword-only)" if keyword else "")
        self.journal(said, recipe=c["recipe"])
        self.narrate(said)
        if self.pending:
            name, by = self.pending.pop(0)
            try:
                self.start(name, by)
            except ValueError as exc:
                self.lib.report("init", exc)
        return ("done", c["recipe"], bool(c.get("first")))

    # -- the approved download ----------------------------------------------------------------------------------------
    def consent_step(self, kdb):
        """Carry out an approved consent Decision (F12 holds it: actions.start). True once the model was installed
        and loaded (the librarian then embeds what is missing)."""
        import lucytop.plane.actions as lucy_actions
        db = self._db()
        c = meta(db, CONSENT)
        if not c or c.get("state") != "asked" or not c.get("action"):
            return False
        if self.installing is not None:
            thread, box = self.installing
            if thread.is_alive():
                return False
            self.installing = None
            ok, lines = box.get("result", (False, [box.get("error", "failed")]))
            lucy_actions.finish(db, c["action"], ok, note="installed" if ok else lucy_store.mask_text(" ".join(lines[-2:]))[0][:200])
            c["state"] = "installed" if ok else "failed"
            put(db, CONSENT, c)
            if ok:
                self.lib.load_model(kdb)
            said = ("MiniLM installed: recall searches by meaning; embedding what init indexed" if ok and self.lib.engine is not None
                    else f"MiniLM not installed ({' '.join(lines[-1:])}): recall stays keyword-only")
            self.journal(f"init: {said}", kind="finding" if ok else "error")
            self.narrate(f"init: {said}")
            return ok and self.lib.engine is not None
        a = lucy_actions.get(db, c["action"])
        if a is None or a.state in ("rejected", "expired", "stale", "failed", "done", "unknown"):
            c["state"] = "declined"
            put(db, CONSENT, c)
            self.journal("init: no yes for the MiniLM download: recall stays keyword-only (rerun ./install.sh to add it)")
            self.narrate("init: no yes for MiniLM: recall stays keyword-only")
            return False
        if a.state != "approved" or not lucy_actions.start(db, a.id, check=lucy_actions._model_check):
            return False
        box = {}

        def work():
            try:
                box["result"] = install_model()
            except Exception as exc:
                box["error"] = lucy_store.mask_text(f"{type(exc).__name__}: {exc}")[0][:300]
        thread = threading.Thread(target=lucy_message.carried(work), name="lucytop-init-install", daemon=True)
        self.installing = (thread, box)
        thread.start()
        self.journal(f"init: installing MiniLM (Decision #{a.id} approved)", kind="action")
        return False


def canonical_first():
    first = str(setting("first_start") or "").strip()
    try:
        return canonical(first) if first else None
    except ValueError:
        return None


# -- the command line ------------------------------------------------------------------------------------------------

def run_cli(name, out=None):
    """--init: the status; --init NAME: ask the librarian to run init.NAME."""
    import sys
    out = out or sys.stdout
    try:
        with lucy_store.connect() as db:
            if name:
                got = request(db, name, "cli")
                print(f"asked the librarian to run {got} (lucytop.py --init shows its progress)", file=out)
                return 0
            st = status(db)
    except ValueError as exc:
        print(f"init: {exc}", file=sys.stderr)
        return 2
    done, cur, consent = st["done"], st["cursor"], st["consent"]
    print("first baseline: " + (f"done {time.strftime('%Y-%m-%d %H:%M', time.localtime(done['at']))}"
                                + (" (keyword-only)" if done.get("keyword_only") else "") if done else "not done yet"), file=out)
    if cur:
        left = [s for s in cur["steps"] if s not in cur["done"]]
        print(f"running: {cur['recipe']}, {len(cur['done'])} of {len(cur['steps'])} steps done"
              + (f", next {left[0]}" if left else ""), file=out)
    if consent and consent.get("action"):
        print(f"MiniLM download: Decision #{consent['action']} {st['action'] or 'gone'} ({consent.get('state')})", file=out)
    good, bad = load_all()
    print("recipes: " + ", ".join(n[len(PREFIX):] for n in good), file=out)
    for n, why in bad.items():
        print(f"  {n} (yours) refused: {'; '.join(why[:3])}", file=out)
    return 0
