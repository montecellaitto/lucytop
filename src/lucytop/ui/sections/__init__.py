"""Lucy Control's sections (design 28 §2.2), one module each, shown by the console (ui/console.py).
Plan 36 Task 1 stubs only the protocol, so sections can be written against it; Task 3 adds the registry."""
from concurrent.futures import Future
from pathlib import Path
from typing import Protocol

from lucytop.core.keys import Confirm


class Section(Protocol):
    name: str    # its heading, e.g. "Decisions"
    index: int   # its digit key, 0-8

    def load(self, pool) -> Future:
        """Read the section's data on the view's pool (never on the tick)."""

    def lines(self, data, w: int, sel) -> list:
        """The section body for width w, the row keyed sel selected."""

    def rows(self, data) -> list:
        """The selectable rows' keys (item ids), in display order: rows are bound by key, never by position."""

    def act(self, verb: str, key) -> "Confirm | Future | None":
        """Do verb (core/keys.VERBS) on row key. A destructive verb (keys.DESTRUCTIVE) returns a Confirm (keys.guard)."""

    def doc(self, key) -> Path:
        """The file the leaf pane shows for row key."""
