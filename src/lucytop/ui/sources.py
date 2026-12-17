"""What Lucy Control's sections (ui/sections/*.py) read that is not merged on this branch yet, and the plumbing they share.

Every stub is merged: nothing here returns "not available in this build" data any more. Merged (no longer stubs): mind_window and open_mind_window (Track K's Mind window, ui/mindwindow.py), knowledge_data, knowledge_lines, knowledge_view, librarian_role and set_librarian (plan 29's
Librarian, indexer, Mind and Thoughts rows, ui/control.py), memories_data, memories_view and dismiss_ask (plan 29's
memories and asks), models_gpu (Track M, models/jobs.py state()), plan_steps (plan 36 Task 6, handoff.steps) and ask_lucy (Task 7, column.ask_lucy: `?` goes
to Lucy, never to the CC pane, which is Luke since Task 5).
Everything here that reads runs on a section's pool, never on the curses thread."""
import re
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Callable, NamedTuple

import lucytop.core.config as lucy_config
import lucytop.core.text as lucy_layout
import lucytop.plane.store as lucy_store
from lucytop.core.keys import DESTRUCTIVE, VERBS

NOT_AVAILABLE = "not available in this build"


# ---- plumbing shared by the sections
def done(value):
    """A finished Future holding value (a message for the console, or a Path for the leaf pane)."""
    f = Future()
    f.set_result(value)
    return f


def view_path(section, key):
    """The leaf pane's document for a section row: <data folder>/views/control/<section>-<key>.md."""
    slug = re.sub(r"[^A-Za-z0-9._@-]+", "_", str(key))[:80] or "_"
    return lucy_config.data_dir()/"views"/"control"/f"{section.lower().replace('·', '-')}-{slug}.md"


def write_view(path, text):
    """Write a leaf document, masked, owner-only; returns its path. A leaf pane showing it in place is flagged local
    before a fenced text lands, and cleared after a text that is not (ui.leafpane.rewriting)."""
    import lucytop.ui.leafpane as lucy_leafpane
    text = lucy_store.mask_text(text)[0]
    lucy_config.private_folder(path.parent)
    clear = lucy_leafpane.rewriting(path, text)
    lucy_config.write_private(path, text)
    lucy_leafpane.rewritten(clear)
    return path


def pick(text, selected, width, style="norm"):
    """(text, style) of one selectable row: ▶ and the select style when selected."""
    return (lucy_layout.fit(("▶ " if selected else "  ")+text, width), "select" if selected else style)


class Step(NamedTuple):
    """What a row verb does: job runs on the pool (None: nothing to run, text is the refusal); text is the question the
    console asks first (question()), the ⚠ y/n when the verb needs one."""
    text: str
    job: Callable[[], object] | None


class Run(NamedTuple):
    """A row verb that runs at once, with no question (job on the pool)."""
    job: Callable[[], object]


class Failed(str):
    """What an action says when it did not happen: the console shows it red."""


class Base:
    """A Section's plumbing (ui/sections/__init__.py protocol, as Task 3 settles it): load() reads on the console's pool
    and keeps the result, so a verb acts on what the owner saw. Each section's step(verb, key, value) says what a verb
    does without doing it: a Step (asked first: question() gives its text, the console's ⚠ y/n), a Run, a Future, or
    None. act() never confirms itself: the console asks question() first for a destructive verb (keys.dispatch), then
    act() runs the job on the pool and returns its Future; a refusal comes back as a finished Future with its text."""
    name, index = "", 0
    ASKED = DESTRUCTIVE | {"toggle"}   # verbs whose question() comes from step(); step() never acts for these

    def __init__(self):
        self.pool, self.data = None, None

    def read(self):
        raise NotImplementedError

    def load(self, pool):
        self.pool = pool
        future = pool.submit(self.read)
        future.add_done_callback(self._keep)
        return future

    def _keep(self, future):
        if not future.cancelled() and future.exception() is None:
            self.data = future.result()

    def submit(self, fn, *args):
        if self.pool is None:
            self.pool = ThreadPoolExecutor(max_workers=1)
        return self.pool.submit(fn, *args)

    def step(self, verb, key, value=None):
        return None

    def question(self, verb, key):
        """The confirmation text for verb on row key (non-acting): the item and what will happen, or why it can't."""
        out = self.step(verb, key) if verb in self.ASKED else None
        return out.text if isinstance(out, Step) else f"{VERBS.get(verb, verb)}: {key}?"

    def needs_confirm(self, verb, key):
        """True when verb on key asks first: every destructive verb, and a toggle that confirms today (o on access,
        journal, task runner, a task, the collector going off)."""
        return verb in DESTRUCTIVE or isinstance(self.step(verb, key) if verb in self.ASKED else None, Step)

    def act(self, verb, key, value=None):
        """Do verb on row key (after the console's confirmation when it needs one): a Future, or None (not this row's verb)."""
        out = self.step(verb, key, value)
        if isinstance(out, Step):
            return self.submit(out.job) if out.job else done(out.text)
        if isinstance(out, Run):
            return self.submit(out.job)
        return out

    @staticmethod
    def confirm(text, fn, *args):
        """A verb that asks text first, then runs fn(*args) on the pool."""
        return Step(text, lambda: fn(*args))

    @staticmethod
    def refuse(text):
        """A verb that cannot act on this row: said (as the question, and as act()'s result), with nothing to run."""
        return Step(f"⊘ {text}", None)

    def show(self, key, text_fn):
        """Enter: write the row's document on the pool; the Future gives its path (the leaf pane follows doc(key))."""
        return self.submit(lambda: write_view(view_path(self.name, key), text_fn()))

    def doc(self, key):
        return view_path(self.name, key)

    def initial(self, verb, key):
        """The text an input line starts with for a verb that takes typed input (= set, / find); None: no input."""
        return None


# ---- plan 29 (knowledge, memories, mind) and Track M (model servers, GPU), merged
def _alone(fn):
    """fn() or {"error": why}: each source fails alone, so one unreadable part never blanks a section."""
    try:
        return fn()
    except Exception as exc:
        return {"error": lucy_store.mask_text(str(exc) or type(exc).__name__)[0][:200]}


def knowledge_data():
    """{"knowledge": control.knowledge_row(), "mind": control.mind_row()}, each failing alone."""
    import lucytop.ui.control as control
    return {"knowledge": _alone(control.knowledge_row), "mind": _alone(control.mind_row)}


def knowledge_lines(extra, width, now=None):
    """control.knowledge_lines: [(row key, [lines])] for Librarian, its indexers, Mind and Thoughts."""
    import lucytop.ui.control as control
    return control.knowledge_lines(extra, width, now)


def knowledge_view(key):
    """Enter on the Librarian or an indexer row (--knowledge status), Mind (--mind show), Thoughts (the stream) or
    Memories (the active memories)."""
    import lucytop.ui.control as control
    if key == "memories":
        return memories_view()
    return {"mind": control.mind_view, "thoughts": control.thoughts_view}.get(key, control.knowledge_view)()


def librarian_role(extra):
    """The librarian's AI role row text: its embedder (model <name>), "keyword only: <reason>", or not running; None
    while its state is unreadable."""
    got = extra.get("knowledge")
    if not got or "error" in got:
        return None
    st = got.get("status") or {}
    if not st.get("up"):
        return "not running · recall by keywords only"+("" if got.get("enabled") else " · knowledge.enabled off")
    return f"keyword only: {st.get('reason') or 'no model'}" if st.get("keyword_only") else f"model {st.get('model')} · {st.get('vectors', 0)} vectors"


def librarian_on(extra):
    """The state o on the Librarian row turns to: the opposite of knowledge.enabled as last read (on when unknown)."""
    got = extra.get("knowledge") or {}
    return True if "error" in got or "enabled" not in got else not got["enabled"]


def librarian_question(extra):
    on = librarian_on(extra)
    return f"Turn the librarian {'on' if on else 'off'}? (knowledge.enabled: indexing, embedding, recall by meaning)"


def set_librarian(on):
    """o on the Librarian row, after its ⚠: control._set_knowledge(on); returns what to say."""
    import lucytop.ui.control as control
    return control._set_knowledge(on)


def memories_data():
    """Plan 29's memories: {"active", "pinned", "asks": [open asks, oldest first]}; empty before the store exists."""
    import lucytop.knowledge.memory as lucy_memory
    if not lucy_store.path().exists():   # never create the store just to show it
        return {"active": 0, "pinned": 0, "asks": []}
    with lucy_store.connect() as db:
        active, pinned = db.execute("SELECT COUNT(*), COALESCE(SUM(pinned), 0) FROM memories WHERE status='active'").fetchone()
        asks = [{"id": a["id"], "text": lucy_store.mask_text(a["text"] or "")[0], "voice": a.get("voice"), "at": a.get("at")}
                for a in lucy_memory.asks(db)]
    return {"active": int(active), "pinned": int(pinned), "asks": asks}


def memories_view():
    """Enter on the Memories row: the active memories (id, form, strength now, pinned) as text for the leaf pane."""
    import lucytop.knowledge.memory as lucy_memory
    if not lucy_store.path().exists():
        return "# Memories · view only\n\nNo memories yet.\n"
    now = time.time()
    with lucy_store.connect() as db:
        rows = lucy_memory.listing(db)
    lines = [f"- {r['id']} · {r.get('form') or '?'} · strength {lucy_memory.strength(r, now):.2f}"+(" · pinned" if r.get("pinned") else "")
             +f"\n  {r['text']}" for r in rows]
    return f"# Memories · {len(rows)} active · view only\n\n"+("\n".join(lines) if lines else "No memories yet.")+"\n"


def dismiss_ask(id):
    """x on an ask row, after its ⚠: dismiss it without remembering anything (as MCP dismiss_ask does)."""
    import lucytop.knowledge.memory as lucy_memory
    lucy_memory.dismiss_ask(id)
    return f"dismissed {id}"


def models_gpu():
    """Track M's Models·GPU data (models/jobs.py state() through control.models_row: servers, models, gpu, memory, from
    the stored readings, never a probe), or {"error"}; the empty shape before the store exists."""
    import lucytop.models.jobs as lucy_model_jobs
    import lucytop.ui.control as control
    if not lucy_store.path().exists():   # never create the store just to show it
        return {"servers": [], "models": [], "gpu": {}, "memory": {**lucy_model_jobs.memory_free(()), "threshold": lucy_model_jobs.threshold()}}
    return _alone(control.models_row)


# ---- Stage 4b (plan 35): the mind's ideas, reflections, labels, anticipation; norms; embedding spaces; model tiers
def _library():
    """A read-only-use connection to the existing library, or None (never created to be shown)."""
    import lucytop.knowledge.recall as lucy_recall
    try:
        return lucy_recall.open_library(wait=.5)
    except FileNotFoundError:
        return None


def mind_extra(now=None):
    """{ideas (open), reflections, reflections_cap, labels, labels_cap (today), anticipation (share used, or None),
    norms (jobs with a norm), signals ({name: value} of the newest recorded day, knowledge/signals.py)}; a part that
    cannot be read is None."""
    import lucytop.knowledge.mind as lucy_mind
    import lucytop.knowledge.norms as lucy_norms
    import lucytop.knowledge.reflect as lucy_reflect
    now = time.time() if now is None else now
    out = {"ideas": None, "reflections": None, "labels": None, "anticipation": None, "norms": None, "signals": None,
           "reflections_cap": int(lucy_reflect.setting("reflections_per_day")), "labels_cap": int(lucy_reflect.setting("labels_per_day"))}
    mdb = lucy_mind.open_read()
    if mdb is not None:
        try:
            if any(r[1] == "graph" for r in mdb.execute("PRAGMA database_list")):
                out["ideas"] = mdb.execute("SELECT COUNT(*) FROM graph.ideas WHERE state='live' AND json_extract(meta, '$.status')='open'").fetchone()[0]
            out["anticipation"] = lucy_mind.Mind(db=mdb, clock=lambda: now).anticipation_rate()
            if mdb.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='signal_days'").fetchone():
                out["signals"] = {n: v for n, v in mdb.execute("SELECT name, value FROM signal_days WHERE day="
                                                               "(SELECT MAX(day) FROM signal_days)")}
                import lucytop.knowledge.signals as lucy_signals   # doc 51 mechanism 14: the Getting smarter row's days
                out["smarter"] = {}
                for day, n, v in mdb.execute(f"SELECT day, name, value FROM signal_days WHERE day>=? AND name IN "
                                             f"({','.join('?'*len(lucy_signals.GROWTH))}) ORDER BY day",
                                             (time.strftime("%Y-%m-%d", time.localtime(now-(TREND_DAYS-1)*86400)), *lucy_signals.GROWTH)):
                    out["smarter"].setdefault(n, []).append((day, v))
        finally:
            mdb.close()
    if lucy_store.path().exists():
        with lucy_store.connect() as db:
            out["reflections"] = lucy_reflect._today(db, lucy_reflect.REFLECT, now)
            out["labels"] = lucy_reflect._today(db, lucy_reflect.LABEL, now)
    kdb = _library()
    if kdb is not None:
        try:
            out["norms"] = len(lucy_norms.covered(kdb))
        finally:
            kdb.close()
    return out


TREND_DAYS = 14   # doc 51 §6: "over two weeks"
SMARTER = (("prediction_error", "prediction error", False), ("handled_without_voice", "handled without a voice", True),
           ("false_wakes", "false wakes", True), ("proposals_accepted", "proposals accepted", True))


def _trend(days, pct, sign):
    """The newest value of [(day, value)] (pct: as a share) with its trend over the days: ↑ ↓ → (newest against the
    mean of the days before), ✓ or ✗ for better or worse in the measure's direction (sign, signals.DIRECTION)."""
    vals = [v for _, v in days if v is not None]
    if not vals:
        return "—"
    last = vals[-1]
    shown = f"{last*100:.0f}%" if pct else f"{last:.2g}"
    if len(vals) < 2:
        return shown
    past = sum(vals[:-1])/len(vals[:-1])
    if abs(last-past) <= 1e-9:
        return shown+" →"
    return shown+(" ↑" if last > past else " ↓")+(" ✓" if (last > past) == (sign > 0) else " ✗")


def smarter_line(got):
    """The Getting smarter row (doc 51 mechanism 14): each measure's newest daily value with its trend over TREND_DAYS."""
    import lucytop.knowledge.signals as lucy_signals
    if not got or "error" in got:
        return f"Getting smarter  {(got or {}).get('error') or 'checking…'}"
    days = got.get("smarter") or {}
    if not any(days.values()):
        return "Getting smarter  none recorded yet"
    parts = [f"{label} {_trend(days.get(n) or [], pct, lucy_signals.DIRECTION[n])}" for n, label, pct in SMARTER]
    return f"Getting smarter  {' · '.join(parts)}  ({TREND_DAYS} d)"


def smarter_view(got, now=None):
    """Enter on the Getting smarter row: each measure per day over TREND_DAYS, and Decisions approved / filed per kind."""
    import lucytop.knowledge.signals as lucy_signals
    now = time.time() if now is None else now
    days = (got or {}).get("smarter") or {}
    lines = [f"# Getting smarter · the last {TREND_DAYS} days", "", "Read-only measures (doc 51 mechanism 14), never tuned.", "",
             "| day | "+" | ".join(label for _, label, _ in SMARTER)+" |", "|---"*(len(SMARTER)+1)+"|"]
    table = {}
    for n, _, _ in SMARTER:
        for day, v in days.get(n) or ():
            table.setdefault(day, {})[n] = v
    lines += ["| "+day+" | "+" | ".join("—" if table[day].get(n) is None else f"{table[day][n]:.3g}" for n, _, _ in SMARTER)+" |"
              for day in sorted(table)]
    if lucy_store.path().exists():
        with lucy_store.connect() as db:
            kinds = lucy_signals.proposals(db, now-TREND_DAYS*86400, now)
        lines += ["", "Proposals accepted per kind (approved / filed):", ""]
        lines += [f"- {k}: {a} / {f}" for k, (a, f) in sorted(kinds.items())] or ["- none filed"]
    return "\n".join(lines)+"\n"


def mind_extra_line(got):
    """The Mind row's Stage 4b line."""
    if not got or "error" in got:
        return f"  unavailable: {(got or {}).get('error') or 'checking…'}"
    def n(v):
        return "?" if v is None else str(v)
    rate = got.get("anticipation")
    return (f"  ideas {n(got.get('ideas'))} open · reflections {n(got.get('reflections'))}/{got.get('reflections_cap')} today"
            f" · labels {n(got.get('labels'))}/{got.get('labels_cap')} today"
            f" · anticipation {'—' if rate is None else f'{rate*100:.0f}%'} · norms {n(got.get('norms'))}")


def signals_line(got):
    """The Signals row (plan 46 T4e): how many of the newest day's signals are off their targets, and the two read-only
    measures (the voices' agreement rate, their confidence calibration error and their models/ mismatch rate); — until
    there is a value."""
    import lucytop.knowledge.signals as lucy_signals
    if not got or "error" in got:
        return f"Signals    {(got or {}).get('error') or 'checking…'}"
    vals = got.get("signals")
    if vals is None:
        return "Signals    none recorded yet"
    def off(name):
        lo, hi = lucy_signals.targets(name)
        v = vals.get(name)
        return v is not None and ((lo is not None and v < lo) or (hi is not None and v > hi))
    def show(name):
        v = vals.get(name)
        return "—" if v is None else f"{v:g}"+(" ⚑" if off(name) else "")
    return (f"Signals    {sum(off(n) for n in vals)} of {len(vals)} off target · agreement {show('agreement_rate')}"
            f" · calibration {show('confidence_calibration')} · models {show('model_mismatch')}"
            f" · surprise wakes {show('surprise_wakes')}")


def norms_view():
    """Enter on the Norms row: each job's norm (what is normal for it, learnt from history) as text for the leaf pane."""
    import json as _json
    import lucytop.knowledge.norms as lucy_norms
    kdb = _library()
    if kdb is None:
        return "# Norms · view only\n\nNo library yet (the librarian builds it).\n"
    try:
        rows = kdb.execute("SELECT ref, version, meta FROM docs WHERE kind=? AND source=? ORDER BY ref", (lucy_norms.KIND, lucy_norms.SOURCE)).fetchall()
    finally:
        kdb.close()
    lines = []
    for ref, version, meta in rows:
        try:
            window = _json.loads(meta or "{}").get("window") or []
        except ValueError:
            window = []
        when = time.strftime("%Y-%m-%d", time.localtime(float(window[1]))) if len(window) > 1 else "?"
        lines.append(f"- {ref} · window {version or '?'} · to {when}")
    return f"# Norms · {len(rows)} jobs · view only\n\nWhat is normal for each job, learnt from the collector's history (no model).\n\n"+("\n".join(lines) or "None built yet (dreaming builds them).")+"\n"


def spaces_data():
    """{spaces: [{name, runtime, enabled, serves}], routes: [{kind, wish, serving, pinned}], switch, declined}: the
    embedding spaces (knowledge/spaces.py) as the library serves them; read-only, never creates the library."""
    import lucytop.knowledge.embed as lucy_embed
    import lucytop.knowledge.spaces as lucy_spaces
    kdb = _library()
    try:
        sw = lucy_embed.switching(kdb) if kdb is not None else {"active": {}, "switch": None, "declined": None}
        enabled = {sp: (lucy_spaces.enabled(kdb, sp) if kdb is not None else (sp == lucy_spaces.DEFAULT or bool(lucy_spaces.cfg(sp).get("enabled"))))
                   for sp in lucy_spaces.names()}
        kinds = sorted(set(lucy_config.get("knowledge.route") or {}) | set(sw["active"]) | set(lucy_spaces.PINNED))
        routes = [{"kind": k, "wish": lucy_spaces.route(k), "serving": lucy_spaces.PINNED.get(k) or sw["active"].get(k, lucy_spaces.DEFAULT),
                   "pinned": k in lucy_spaces.PINNED} for k in kinds]
    finally:
        if kdb is not None:
            kdb.close()
    spaces = [{"name": sp, "runtime": rt, "enabled": enabled[sp], "serves": sum(r["serving"] == sp for r in routes)}
              for sp, rt in lucy_spaces.SPACES.items()]
    return {"spaces": spaces, "routes": routes, "switch": sw.get("switch"), "declined": sw.get("declined")}


def set_route(kind, space):
    """= on a route row: knowledge.route.<kind> through lucy_settings (the schema refuses what it must); the librarian
    then files the `model` Decision that re-embeds the kind (and turns its space on). Returns what to say."""
    import lucytop.lucy.settings as lucy_settings
    got = lucy_settings.set_value(f"lucytop.yaml:knowledge.route.{kind}", space)
    return (f"saved knowledge.route.{kind} = {got['value']} · the librarian files a model Decision to re-embed it;"
            " nothing moves before you approve it in Decisions")


def model_tiers():
    """[{profile, provider, model, tasks}] for every LLM profile a task uses (design 38 §4: the right model per task)."""
    import lucytop.llm.gateway as lucy_llm
    import lucytop.plane.tasks as lucy_tasks
    users = {}
    for name, d in sorted(lucy_tasks.definitions().items()):
        users.setdefault(str(d.get("profile")), []).append(name)
    out = []
    for profile, tasks in sorted(users.items()):
        try:
            p = lucy_llm.profile(profile)
        except Exception:
            continue
        out.append({"profile": profile, "provider": p.get("provider"), "model": p.get("model"), "tasks": tasks})
    return out


# ---- Track K: the initialization recipes
def init_data():
    """Plan 35 T14: the initialization recipes as the Initialize rows show them: {done, cursor, consent, action,
    recipes: [{name, steps: [step ids], purpose}], refused: {name: [why]}}; read on the pool, never creates the store."""
    import lucytop.knowledge.init as lucy_init
    good, bad = lucy_init.load_all()
    recipes = []
    for name, chain in good.items():
        try:
            recipes.append({"name": name, "steps": [st.id for st in lucy_init.plan(name, good)[1]], "purpose": chain.purpose})
        except ValueError as exc:
            bad.setdefault(name, []).append(str(exc))
    st = {"done": None, "cursor": None, "consent": None, "action": None}
    if lucy_store.path().exists():
        with lucy_store.connect() as db:
            st = lucy_init.status(db)
    return {**st, "recipes": recipes, "refused": {k: [lucy_store.mask_text(w)[0] for w in v[:3]] for k, v in bad.items()}}


def init_status(recipe, got):
    """One recipe's state from the run cursor and the first baseline's marker (init_data)."""
    cur, done = got.get("cursor") or {}, got.get("done") or {}
    steps = recipe["steps"]
    if cur.get("recipe") == recipe["name"]:
        left = [s for s in cur.get("steps") or () if s not in (cur.get("done") or ())]
        return f"running {len(cur.get('done') or ())}/{len(cur.get('steps') or ())}"+(f" · next {left[0]}" if left else "")
    if cur and set(steps) <= set(cur.get("steps") or ()):
        return f"{sum(1 for s in steps if s in (cur.get('done') or ()))}/{len(steps)} done in {cur['recipe']}"
    if done and (done.get("recipe") == recipe["name"] or set(steps) <= set(next((r["steps"] for r in got.get("recipes") or ()
                                                                                    if r["name"] == done.get("recipe")), ()))):
        return f"done {time.strftime('%m-%d %H:%M', time.localtime(done['at']))}" + (" (keyword-only)" if done.get("keyword_only") else "")
    return "not run yet"


def run_init(name):
    """g on an Initialize row (after ⚠): ask the librarian to run the recipe (store event init.run, by control)."""
    import lucytop.knowledge.init as lucy_init
    with lucy_store.connect() as db:
        got = lucy_init.request(db, name, "control")
    return f"asked the librarian to run {got} (resumable; unchanged sources are skipped)"


def init_view(name, got):
    """Enter on an Initialize row: the recipe (or every recipe), its steps and state, view only."""
    import lucytop.knowledge.init as lucy_init
    recipes = [r for r in (got or {}).get("recipes") or () if name in (None, r["name"])]
    lines = ["# Initialization recipes · view only", "", "Edit one as the file target init/<name>.yaml (yours in the data folder; "
             "a broken one is refused and the shipped one kept).", ""]
    for r in recipes:
        lines += [f"## {r['name']} · {init_status(r, got)}", "", r.get("purpose") or "", "", "steps: "+", ".join(r["steps"]), ""]
        if name is not None:
            lines += ["```yaml", lucy_init.text_of(f"init/{r['name'].removeprefix('init.')}.yaml").rstrip(), "```", ""]
    for n, why in ((got or {}).get("refused") or {}).items():
        lines.append(f"- {n} (yours) refused: {'; '.join(why)}")
    return "\n".join(lines)+"\n"


def mind_window():
    """The Mind window's state: {"open": bool, "panes": [kinds open], "key": its F-key or None} (one bounded tmux call)."""
    import lucytop.core.keys as lucy_keys
    import lucytop.ui.control as control
    import lucytop.ui.mindwindow as lucy_mindwindow
    try:
        got = control.tmux_call("list-panes", "-t", "main:"+lucy_mindwindow.WINDOW, "-F", "#{@lucy_title}",
                                timeout=float(lucy_config.get("ui.marks_timeout")))
    except Exception:
        got = ""
    titles = set(got.splitlines())
    whole = lucy_mindwindow.TITLES[lucy_mindwindow.LAYOUT] in titles   # plan 44 T2: one view holding all three
    panes = [k for k in lucy_mindwindow.KINDS if whole or lucy_mindwindow.TITLES[k] in titles]
    return {"open": bool(panes), "panes": panes, "key": lucy_keys.fkey("mind")}


def open_mind_window(spawn=None):
    """Enter on Knowledge's Mind window row: build or heal main:Mind and select it (`lucytop.py --mind-window`, a
    detached child: the console never waits on it); returns what to say."""
    import subprocess
    import sys
    import lucytop.core.keys as lucy_keys
    spawn = spawn or subprocess.Popen
    spawn([sys.executable, str(lucy_config.ROOT/"lucytop.py"), "--mind-window"], start_new_session=True,
          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    key = lucy_keys.fkey("mind")
    return "opening the Mind window (mind, thoughts, bus)" + (f" · {key} opens it from any window" if key else "")


def plan_steps(path):
    """A Luke plan's steps [{step, text, state}] (plane.handoff.steps, masked), or None when it is not a readable plan."""
    import lucytop.plane.handoff as lucy_handoff
    try:
        return lucy_handoff.steps(Path(path).stem)
    except (ValueError, OSError):
        return None


def ask_lucy(text):
    """`?` in Lucy Control: bring Lucy into Control's AI column and type text into her input without Enter, after her
    pane checks (column.ask_lucy; nothing is typed when they fail). Never the CC pane: that is Luke. Returns "typed"."""
    import lucytop.ui.column as lucy_column
    return lucy_column.ask_lucy(text, "control")


# ---- real sources
def plans():
    """Luke's plans (<data folder>/plans/*.md, kind luke) then the project's design docs and plans (docs/design/*Plan*,
    kind design), each {name, path, kind, steps}; steps from plan_steps (None until Task 6 merges)."""
    out = []
    for kind, folder, pattern in (("luke", lucy_config.data_dir()/"plans", "*.md"), ("design", lucy_config.ROOT/"docs"/"design", "*Plan*")):
        for path in sorted(folder.glob(pattern)) if folder.is_dir() else ():
            if path.is_file() and not path.is_symlink() and (kind == "luke" or re.search(r"Plan(?!e)", path.name)):   # not "Plane"
                out.append({"name": path.stem, "path": path, "kind": kind, "steps": plan_steps(path) if kind == "luke" else None})
    return out
