"""Opening SQLite files: the one place LucyTop does it (Beta 3 M1b, 57 §3). connect() applies a profile's pragmas
(PROFILES; sizes in config storage.profiles). pooled() lends this thread's kept connection to a file.

- **Durable commits.** The stores run synchronous=NORMAL, so a commit can be lost in a power cut. A caller that just
  wrote something acknowledged (a durable event, plane/store.publish) calls Connection.durable(): the commit that ends
  that transaction returns only once the WAL is on disk (F_FULLFSYNC on macOS, where fsync stops at the drive's cache).
  Every other commit costs what it did. checkpoint_fullfsync is on everywhere, so a checkpoint keeps that promise.
- The log itself (storage/log.py) runs synchronous=FULL with fullfsync: every commit is on disk."""
import contextlib
import fcntl
import os
import sqlite3
import threading
import time
import weakref
from pathlib import Path

import lucytop.core.config as lucy_config

PROFILES = {"log": "FULL", "state": "NORMAL", "journal": "NORMAL", "mind": "NORMAL", "knowledge": "NORMAL", "lazy": "NORMAL"}   # synchronous
SIZES = {"cache_mb": 8, "mmap_mb": 64}   # used where config storage.profiles has no value
_local = threading.local()


def size(profile, key):
    return max(0, int(lucy_config.number(f"storage.profiles.{profile}.{key}", SIZES[key])))


def sync_file(path):
    """Put a file's bytes on the disk itself; a file that isn't there has nothing to put."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        return
    try:
        if hasattr(fcntl, "F_FULLFSYNC"):
            try:
                fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
                return
            except OSError:   # a volume without it (a network share)
                pass
        os.fsync(fd)
    finally:
        os.close(fd)


class Connection(sqlite3.Connection):
    _wal = _due = _then = None
    _cursors = None

    def durable(self):
        """What this transaction wrote must be on disk when its commit returns (now, when it already committed)."""
        self._due = True
        self._settle()

    def after(self, fn):
        """fn(self) once this transaction has committed (now, when none is open); once, however often it is asked for."""
        self._then = [*(f for f in self._then or () if f is not fn), fn]
        self._settle()

    def _settle(self):
        if self._due and not self.in_transaction:
            self._due = None
            if self._wal:
                try:
                    sync_file(self._wal)
                except OSError as exc:   # the caller must not take it as acknowledged
                    raise sqlite3.OperationalError(f"disk I/O error: {exc}") from exc
        if self._then and not self.in_transaction:
            then, self._then = self._then, None
            for fn in then:
                fn(self)

    def commit(self):
        super().commit()
        self._settle()

    def rollback(self):
        super().rollback()
        self._due = self._then = None

    def execute(self, *args):
        got = super().execute(*args)
        if self._cursors is not None:
            self._cursors.add(got)
        if self._due or self._then:
            self._settle()
        return got

    def __exit__(self, kind, value, trace):
        got = super().__exit__(kind, value, trace)
        if kind is not None:
            self._due = self._then = None
        self._settle()
        return got

    def cursor(self, *args, **kw):
        c = super().cursor(*args, **kw)
        if self._cursors is not None:
            self._cursors.add(c)
        return c


def connect(file, profile, mode="rwc", timeout=None, *, isolation_level="", check_same_thread=True):
    """A connection the caller closes. mode: rwc (made when missing), rw (must exist), ro (query only, must exist) or
    immutable (ro, and the file is promised not to change: a closed log segment, an estimate). timeout: seconds to wait
    on a lock, default storage.busy_timeout_ms."""
    file = Path(file).absolute()
    wait = lucy_config.number("storage.busy_timeout_ms", 5000)/1000 if timeout is None else float(timeout)
    uri = file.as_uri()+("?mode=ro&immutable=1" if mode == "immutable" else f"?mode={mode}")
    db = sqlite3.connect(uri, uri=True, timeout=wait, isolation_level=isolation_level, check_same_thread=check_same_thread,
                         factory=Connection)
    try:
        db._wal = None if mode in ("ro", "immutable") else file.with_name(file.name+"-wal")
        db.execute(f"PRAGMA busy_timeout={max(1, int(wait*1000))}")
        if mode == "rwc":
            wal(db)
        for line in pragmas(profile, mode):
            db.execute("PRAGMA "+line)
        if profile == "state" and mode in ("ro", "immutable"):
            import lucytop.storage.beside as lucy_beside
            lucy_beside.attach(db, file.parent, mode)
        return db
    except BaseException:
        db.close()
        raise


def plain(file, timeout=10):
    """An untuned autocommit connection to a file only its maker uses (a copy being written or scrubbed): no WAL beside it."""
    return sqlite3.connect(file, isolation_level=None, timeout=timeout, factory=Connection)


def pragmas(profile, mode="rwc"):
    read = mode in ("ro", "immutable")
    out = [f"cache_size={-1024*size(profile, 'cache_mb')}", f"mmap_size={size(profile, 'mmap_mb')*1024*1024}", "temp_store=MEMORY"]
    if read:
        return out+["query_only=ON"]
    full = PROFILES[profile] == "FULL"
    return out+[f"synchronous={PROFILES[profile]}", "foreign_keys=ON", "checkpoint_fullfsync=ON",
                f"fullfsync={'ON' if full else 'OFF'}", "journal_size_limit=67108864"]


def wal(db):
    try:
        db.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError as exc:   # two openers of a fresh file may both try
        if "locked" not in str(exc):
            raise
        time.sleep(.03)
        db.execute("PRAGMA journal_mode=WAL")


def _inode(file):
    try:
        st = os.stat(file)
        return os.getpid(), st.st_dev, st.st_ino   # never a connection from before a fork, or to a file since replaced
    except OSError:
        return None


@contextlib.contextmanager
def pooled(file, opener):
    """This thread's kept connection to file, made by opener() when there is none. A nested use gets its own, closed at
    its end, so two users never share a transaction. It is given back clean: nothing open, the opener's settings."""
    pool, key = _local.__dict__.setdefault("pool", {}), str(file)
    kept = pool.pop(key, None)
    if kept is not None and not _open(kept[0]):   # closed by the one who borrowed it last
        kept = None
    if kept is not None and (kept[1] is None or kept[1] != _inode(file)):
        if kept[1] and kept[1][0] == os.getpid():
            kept[0].close()
        kept = None
    db = kept[0] if kept else opener()
    if db._cursors is None:
        db._cursors = weakref.WeakSet()
        db._given = (db.row_factory, db.execute("PRAGMA busy_timeout").fetchone()[0])
    try:
        yield db
    finally:
        if key in pool or not _clean(db):
            db.close()
        else:
            while len(pool) >= max(1, int(lucy_config.number("storage.pool_files", 4))):
                pool.pop(next(iter(pool)))[0].close()
            pool[key] = (db, _inode(file))


def _open(db):
    try:
        return db.total_changes >= 0
    except sqlite3.ProgrammingError:
        return False


def _clean(db):
    try:
        for c in list(db._cursors):
            c.close()
        db.rollback()
        db.row_factory, wait = db._given
        db.text_factory = str
        db.set_progress_handler(None, 0)
        db.execute(f"PRAGMA busy_timeout={wait}")
        return True
    except sqlite3.Error:   # closed by its user, or broken: not kept
        return False


def drop(file):
    """Close this thread's kept connection to a file."""
    kept = (_local.__dict__.get("pool") or {}).pop(str(file), None)
    if kept is not None:
        kept[0].close()


def close_all():
    """Close this thread's kept connections (tests; a process about to replace a store file)."""
    pool = _local.__dict__.get("pool") or {}
    while pool:
        pool.popitem()[1][0].close()
