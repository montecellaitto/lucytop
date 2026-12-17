"""What this Python's SQLite can do, and the fallbacks (60 §3.6): JSONB needs 3.45, STRICT tables 3.37, deleting from a
contentless FTS5 table 3.43. Nothing else in LucyTop depends on the version."""
import re
import sqlite3
from typing import NamedTuple


class Features(NamedTuple):
    version: tuple
    jsonb: bool
    strict: bool
    fts_delete: bool

    def table(self, sql):
        """A CREATE TABLE statement this SQLite accepts: STRICT left out where it isn't known."""
        return sql if self.strict else re.sub(r"\)\s*STRICT\s*,\s*", ") ", re.sub(r"\)\s*STRICT\s*$", ")", sql))

    @property
    def body(self):
        """The SQL that stores a JSON text parameter as a body."""
        return "jsonb(?)" if self.jsonb else "CAST(? AS BLOB)"

    def text(self, column="body"):
        """The SQL that reads a body back as JSON text."""
        return f"json({column})" if self.jsonb else f"CAST({column} AS TEXT)"


def of(version=None):
    v = tuple(version or sqlite3.sqlite_version_info)
    return Features(v, v >= (3, 45), v >= (3, 37), v >= (3, 43))
