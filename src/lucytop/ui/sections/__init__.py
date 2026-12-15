"""Lucy Control's sections (design 28 §2.2), one module each, shown by the console (ui/console.py).

A section module either is the section (module-level name, index, load, lines, rows, act, doc, optionally question)
or exposes one as SECTION. REGISTRY is discovered from this package's modules, never listed by hand: discover() imports each module
(names starting with _ are helpers), keeps one section per index 0-9 and reports what it could not use."""
import importlib
import pkgutil
from concurrent.futures import Future
from pathlib import Path
from typing import Protocol

from lucytop.core.keys import Confirm


class Section(Protocol):
    name: str    # its heading, e.g. "Decisions"
    index: int   # its digit key, 0-9

    def load(self, pool) -> Future:
        """Read the section's data on the view's pool (never on the tick)."""

    def lines(self, data, w: int, sel) -> list:
        """The section body for width w, the row keyed sel selected: str, (text, style) or (text, [(piece, style)])."""

    def rows(self, data) -> list:
        """The selectable rows' keys (item ids), in display order: rows are bound by key, never by position."""

    def act(self, verb: str, key) -> "Confirm | Future | None":
        """Do verb (core/keys.VERBS) on row key. A destructive verb (keys.DESTRUCTIVE) returns a Confirm (keys.guard);
        the console asks its own ⚠ first (keys.dispatch), so act runs only after the owner's y."""

    def doc(self, key) -> Path:
        """The file the leaf pane shows for row key."""

    def question(self, verb: str, key) -> str:
        """The ⚠ y/n text for verb on row key, asked before act runs; it never acts. Decisions repeats the exact item
        (id, kind, title, risk, h:<hash>). Optional: without it the console asks default_question()."""
        return default_question(self, verb, key)

    def needs_confirm(self, verb: str, key) -> bool:
        """True when verb on row key asks the ⚠ y/n first although the verb is not destructive: a row act that changes
        state (o on/off of the collector, librarian, a task, Pause …). The console then treats it like a destructive
        verb: question() is asked and act runs only after y. Optional: without it, False."""
        return False


def default_question(section, verb, key):
    """The generic ⚠ text: the verb's meaning, the section and the row key."""
    from lucytop.core.keys import VERBS
    return f"⚠ {VERBS.get(verb, verb)}: {section.name}" + (f" · {key}" if key is not None else "") + "?"


def question(section, verb, key):
    """section.question(verb, key) when the section has one (it must not act), else default_question()."""
    ask = getattr(section, "question", None)
    if ask is None:
        return default_question(section, verb, key)
    text = ask(verb, key)
    return text if isinstance(text, str) and text.strip() else default_question(section, verb, key)


def needs_confirm(section, verb, key):
    """section.needs_confirm(verb, key) when the section has one, else False; a failing check asks (True)."""
    check = getattr(section, "needs_confirm", None)
    if check is None:
        return False
    try:
        return bool(check(verb, key))
    except Exception:
        return True


def refusal(section, verb, key):
    """section.refusal(verb, key): why verb on row key is refused before its ⚠ is even asked (the never-touch list of
    service control), else None. Optional; a failing check refuses nothing here (the act re-checks)."""
    check = getattr(section, "refusal", None)
    if check is None:
        return None
    try:
        got = check(verb, key)
    except Exception:
        return None
    return got if isinstance(got, str) and got.strip() else None


PARTS = ("name", "index", "load", "lines", "rows", "act", "doc")


def _section(module):
    got = getattr(module, "SECTION", None)
    if got is None and all(hasattr(module, p) for p in PARTS):
        got = module
    return got


def discover(package=__name__):
    """(sections sorted by index, problems) from package's modules."""
    found, problems = {}, []
    pkg = importlib.import_module(package)
    for info in sorted(pkgutil.iter_modules(pkg.__path__), key=lambda i: i.name):
        if info.name.startswith("_"):
            continue
        try:
            module = importlib.import_module(f"{package}.{info.name}")
        except Exception as exc:
            problems.append(f"section {info.name}: {type(exc).__name__}: {exc}")
            continue
        sec = _section(module)
        if sec is None:
            continue   # a helper module without a section
        missing = [p for p in PARTS if not hasattr(sec, p)]
        index = getattr(sec, "index", None)
        if missing or not isinstance(index, int) or not 0 <= index <= 9:
            problems.append(f"section {info.name}: " + (f"missing {', '.join(missing)}" if missing else f"index {index!r} is not 0-9"))
        elif index in found:
            problems.append(f"section {info.name}: index {index} is already {found[index].name}")
        else:
            found[index] = sec
    return [found[i] for i in sorted(found)], problems


def registry():
    """The discovered sections (imported once per call; the console keeps its own copy)."""
    return discover()[0]


def __getattr__(name):
    if name == "REGISTRY":   # lazy: discovering imports the section modules, which import this package
        return registry()
    raise AttributeError(name)
