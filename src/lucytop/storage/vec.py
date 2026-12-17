"""sqlite-vec, the vector tables inside SQLite (57 §10). M4 moves the vectors into them; until then, and wherever the
extension can't load, they are searched with numpy (knowledge/engine.py)."""
import sqlite3


def load(db):
    """(its version, None) once db can use vec0 tables, or (None, why not)."""
    try:
        import sqlite_vec
    except ImportError:
        return None, "sqlite-vec isn't installed"
    if not hasattr(db, "enable_load_extension"):   # how some Pythons are built (python.org's on macOS)
        return None, "this Python's SQLite can't load extensions"
    try:
        db.enable_load_extension(True)
        try:
            sqlite_vec.load(db)
        finally:
            db.enable_load_extension(False)
        return db.execute("SELECT vec_version()").fetchone()[0], None
    except sqlite3.Error as exc:
        return None, str(exc)
