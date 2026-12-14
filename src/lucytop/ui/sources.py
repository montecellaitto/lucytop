"""What Lucy Control's sections (ui/sections/*.py) read that is not merged on this branch yet, and the plumbing they share.

Stubs: every function listed in STUBS returns "not available in this build" data in the shape its real source gives,
so a section renders it as an unavailable row. Each stub's body is replaced at merge (its name and return shape stay):
  knowledge_data, knowledge_lines, knowledge_view, librarian_role  plan 29's Librarian, Mind and Thoughts rows
                                                                  (ui/control.py knowledge_row, mind_row, knowledge_lines,
                                                                  knowledge_view/mind_view/thoughts_view)
  models_gpu                                                      Track M's model servers (until then the GPU and memory
                                                                  the collector already reads, and no servers)
  mind_window                                                     Track K's Mind window
  plan_steps                                                      plan 36 Task 6's handoff.steps(plan_path)
  ask_lucy                                                        plan 36 Task 7's column.ask_lucy(text)
Everything here that reads runs on a section's pool, never on the curses thread."""
import re
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.core.text as lucy_layout
import lucytop.plane.store as lucy_store
from lucytop.core.keys import Confirm

NOT_AVAILABLE = "not available in this build"
STUBS = ("knowledge_data", "knowledge_lines", "knowledge_view", "librarian_role", "models_gpu", "mind_window", "plan_steps", "ask_lucy")
YES = "  Y yes · any other key cancels"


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


class Base:
    """A Section's plumbing (ui/sections/__init__.py protocol): load() reads on the console's pool and keeps the result,
    so act() decides on what the owner saw; act() hands slow work back as a Future on the same pool, and a destructive
    verb always comes back as a Confirm (keys.guard): a refusal is a Confirm without ⚠ whose y does nothing."""
    name, index = "", 0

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

    def confirm(self, text, fn, *args):
        """⚠ text, then fn(*args) on the pool when the owner answers y (its Future is what the action returns)."""
        return Confirm(f"⚠ {text}{YES}", lambda: self.submit(fn, *args))

    @staticmethod
    def refuse(text):
        """A destructive verb that cannot act on this row: said, with nothing to run."""
        return Confirm(f"⊘ {text} · any key returns", lambda: None)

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


def plan_steps(path):
    """Stub for plan 36 Task 6 (handoff.steps(plan_path)): [{step, state}], or None while step state is not built."""
    return None


def ask_lucy(text):
    """Stub for plan 36 Task 7 (column.ask_lucy(text)): until the AI column merges, ? types into Lucy Claude · Control
    after its pane checks (control.send_request; nothing is typed when they fail). Returns "typed"."""
    import lucytop.ui.control as control
    return control.send_request(control.tmux_call, text)
