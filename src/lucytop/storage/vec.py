"""Transactional sqlite-vec indexes and their read-only worker (57 §10)."""
import sqlite3
import time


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


def table(model, related=False):
    import hashlib
    return ("related_" if related else "vec_")+hashlib.sha256(model.encode()).hexdigest()[:24]


def put(db, model, dim, rows, related=False):
    """Maintain the exact index in the transaction writing its authoritative rows."""
    if not db.vec:
        db.execute("INSERT OR REPLACE INTO meta VALUES('vec.dirty','1')")
        return
    name = table(model, related)
    db.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS {name} USING vec0(item TEXT PRIMARY KEY, "
               f"embedding float[{int(dim)}] distance_metric=cosine)")
    for key, v in rows:
        db.execute(f"DELETE FROM {name} WHERE item=?", (key,))
        db.execute(f"INSERT INTO {name} VALUES(?,?)", (key, v))


def remove(db, rows):
    for model, key, related in rows:
        if db.vec:
            db.execute(f"DELETE FROM {table(model, related)} WHERE item=?", (key,))
        else:
            db.execute("INSERT OR REPLACE INTO meta VALUES('vec.dirty','1')")


def rebuild(db):
    for model, dim in db.execute("SELECT DISTINCT model,dim FROM vecs UNION SELECT model,dim FROM item_vecs").fetchall():
        for related in (False, True):
            name = table(model, related)
            db.execute(f"DROP TABLE IF EXISTS {name}")
            if not related:
                put(db, model, dim, db.execute("SELECT hash,vec FROM vecs WHERE model=?", (model,)))
            put(db, model, dim, db.execute("SELECT item,vec FROM item_vecs WHERE model=? AND (space='related')=?", (model, related)), related)
    db.execute("DELETE FROM meta WHERE key='vec.dirty'")


def serve():
    """Read-only child. No model, daemon connection, or access to the caller's writer."""
    import json
    import select
    import sys
    from lucytop.storage.db import connect
    db = connect(sys.argv[1], "knowledge", "ro", .05)
    if not load(db)[0]:
        return
    print("ready", flush=True)
    while select.select([sys.stdin], [], [], float(sys.argv[2]))[0]:
        line = sys.stdin.readline()
        if not line:
            break
        model, related, vector, k = json.loads(line)
        try:
            rows = db.execute(f"SELECT item, distance FROM {table(model, related)} WHERE embedding MATCH ? AND k=? "
                              "ORDER BY distance", (bytes.fromhex(vector), k)).fetchall()
        except sqlite3.Error:
            rows = None
        print(json.dumps(rows), flush=True)


class Worker:
    """One pipe per engine, serialized by the librarian's engine lock."""
    process = None

    def __init__(self, path):
        self.path = path

    @property
    def pid(self):
        return self.process and self.process.pid

    def close(self):
        if self.process:
            p, self.process = self.process, None
            if p.poll() is None:
                p.terminate()
            p.wait()
            p.stdin.close()
            p.stdout.close()

    def query(self, model, vector, k, related=False, deadline=None):
        import json
        import select
        import subprocess
        import sys
        from pathlib import Path
        from lucytop.core import config
        try:
            if not self.process or self.process.poll() is not None:
                self.close()
                self.process = subprocess.Popen([sys.executable, "-c", "from lucytop.storage.vec import serve; serve()",
                                                  self.path, str(config.get("knowledge.vector_idle_seconds"))],
                                                 cwd=Path(__file__).resolve().parents[2], stdin=subprocess.PIPE,
                                                 stdout=subprocess.PIPE, text=True)
                self.ready = False
            p = self.process
            if not self.ready:
                # Search the in-memory rows during cold startup, without queuing a stale request.
                if not select.select([p.stdout], [], [], 0)[0]:
                    return None
                if p.stdout.readline().strip() != "ready":
                    self.close()
                    return None
                self.ready = True
            p.stdin.write(json.dumps([model, related, vector.tobytes().hex(), k])+"\n")
            p.stdin.flush()
            wait = float(config.get("knowledge.recall_deadline"))
            if deadline is not None:
                wait = min(wait, max(0., deadline-time.monotonic()))
            if select.select([p.stdout], [], [], wait)[0]:
                return json.loads(p.stdout.readline())
        except (OSError, ValueError):
            pass
        self.close()
        return None
