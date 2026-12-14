"""What Lucy Control's sections (ui/sections/*.py) read that is not merged on this branch yet, and the plumbing they share.

Stubs: every function listed in STUBS returns "not available in this build" data in the shape its real source gives,
so a section renders it as an unavailable row. Each stub's body is replaced at merge (its name and return shape stay):
  knowledge_data, knowledge_lines, knowledge_view, librarian_role, set_librarian
                                                                  plan 29's Librarian, Mind and Thoughts rows
                                                                  (ui/control.py knowledge_row, mind_row, knowledge_lines,
                                                                  knowledge_view/mind_view/thoughts_view)
  models_gpu                                                      Track M's model servers (until then the GPU and memory
                                                                  the collector already reads, and no servers)
  mind_window, open_mind_window                                   Track K's Mind window
Merged (no longer stubs): plan_steps (plan 36 Task 6, handoff.steps) and ask_lucy (Task 7, column.ask_lucy: `?` goes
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
STUBS = ("knowledge_data", "knowledge_lines", "knowledge_view", "librarian_role", "set_librarian", "models_gpu", "mind_window", "open_mind_window",
         )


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
    """Write a leaf document, masked, owner-only; returns its path."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lucy_config.write_private(path, lucy_store.mask_text(text)[0])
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
        return self.submit(lambda: write_view(self.doc(key), text_fn()))

    def doc(self, key):
        return view_path(self.name, key)

    def initial(self, verb, key):
        """The text an input line starts with for a verb that takes typed input (= set, / find); None: no input."""
        return None


# ---- stubs (replaced at merge; see the module docstring)
def knowledge_data():
    """Stub for plan 29: {"knowledge": control.knowledge_row(), "mind": control.mind_row()}, each failing alone."""
    return {"knowledge": {"error": NOT_AVAILABLE}, "mind": {"error": NOT_AVAILABLE}}


def knowledge_lines(extra, width, now=None):
    """Stub for plan 29's control.knowledge_lines: [(row key, [lines])] for Librarian, its indexers, Mind and Thoughts."""
    why = (extra.get("knowledge") or {}).get("error") or NOT_AVAILABLE
    out = [("librarian", [f"Librarian  unavailable: {why}"]), ("mind", [f"Mind       unavailable: {why}"]),
           ("thoughts", [f"Thoughts   {NOT_AVAILABLE}"])]
    return [(key, [lucy_layout.fit(line, width) for line in lines]) for key, lines in out]


def knowledge_view(key):
    """Stub for plan 29's knowledge_view / mind_view / thoughts_view (Enter on the Librarian, Mind or Thoughts row)."""
    return f"# {key}\n\n{NOT_AVAILABLE}.\n"


def librarian_role(extra):
    """Stub for plan 29: the librarian's AI role row text (its embedder, or "keyword only: <reason>"), from
    knowledge_data(); None while there is no librarian."""
    return None


def librarian_on(extra):
    """The state o on the Librarian row turns to: the opposite of knowledge.enabled as last read (on when unknown)."""
    got = extra.get("knowledge") or {}
    return True if "error" in got or "enabled" not in got else not got["enabled"]


def librarian_question(extra):
    on = librarian_on(extra)
    return f"Turn the librarian {'on' if on else 'off'}? (knowledge.enabled: indexing, embedding, recall by meaning)"


def set_librarian(on):
    """Stub for plan 29's control._set_knowledge(on) (o on the Librarian row, after its ⚠); returns what to say."""
    return f"Librarian: {NOT_AVAILABLE}"


def models_gpu():
    """Stub for Track M (it replaces the body only): {"gpu": [(label, value)], "memory": [(label, value)],
    "servers": [], "note"}. Until then the GPU and memory readings the collector already stores, and no model servers."""
    out = {"gpu": [], "memory": [], "servers": [], "note": "no model servers yet", "age": None}
    if lucy_store.path().exists():   # never create the store just to show it
        with lucy_store.connect() as db:
            got = lucy_store.read(db, lucy_store.local_host(), ["gpu", "memory"])
        for job in ("gpu", "memory"):
            r = got.get(job)
            if r is not None:
                out[job] = [tuple(row)[:2] for row in r.rows if isinstance(row, (list, tuple)) and len(row) >= 2]
                out["age"] = max(out["age"] or 0, time.time()-r.collected_at)
    return out


def mind_window():
    """Stub for Track K: the Mind window's state ({"open": bool, ...}), or None while it is not built."""
    return None


def open_mind_window():
    """Stub for Track K: open the Mind window (Enter on Knowledge's Mind window row); returns what to say."""
    return f"Mind window: {NOT_AVAILABLE}"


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
