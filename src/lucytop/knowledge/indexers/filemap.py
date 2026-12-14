"""The `filemap` indexer (design 26 §4.3, plan 29 Task 5, preflight F6/F10/F11/F12): a metadata-only map of the folders in
knowledge.roots, written to the library's `files` table (path, kind file|dir, size, mtime, owner; score is the usage
pass's), with one FTS row per path (title = the name, path = the path's tokens, ref `file:<path>`, kind file|dir) at a
NEGATIVE rowid derived from the path, so it never meets a chunk's rowid. A folder holding a project marker
(knowledge.project_markers) also gets a small hard doc (kind "project": name, path, file types by extension, README
head), which run() embeds outside any write transaction like every other indexer's docs.

What is never touched: a never-read folder is not listed and a never-read file is not recorded at all (the guard's
lexical check runs on each name before any stat); knowledge.exclude globs are skipped the same way (a name, a trailing
path a/b, or anchored at ~/ or /; "!pattern" takes back an earlier exclusion, never the guard's); symlinks are neither
followed nor recorded; FIFOs, sockets, devices and iCloud dataless placeholders (files or folders) are refused; a path
that masking would change is skipped (never stored raw, F11). No file is opened or read, except the README head of a
project folder, through the guard's checked read (lucy_guard.read), masked.
Spellings: each root is walked under its real path (the guard's checked spelling, re-spelled under HOME as configured
when it lies in HOME), so a symlinked root gets the same never-read list and ~/ exclusions; and every folder entered is
compared by (st_dev, st_ino) with the never-read places and HOME: one of them under another spelling (a firmlink such as
/System/Volumes/Data/..., an alias) is neither listed nor recorded.

Incremental by folder mtime: a folder whose mtime matches its row is not listed again (its children come from the map);
a changed one is listed (after its lstat), its children's rows written and the rows of children gone removed with
everything under them. A folder's own mtime is written only after its children, so a stopped walk resumes. A change of
roots, exclude, markers or the never-read list walks every folder once more. A folder is read lazily and its rows
written in chunks of knowledge.walk_batch entries (one short transaction each, so a huge folder is never one listing or
one transaction); the stop flag is checked every walk_batch entries, and a folder stopped midway is resumed (meta
filemap.partial: its children already written are taken as they are).

Folder access: a folder macOS refuses (EPERM/EACCES) under HOME is skipped and recorded as meta access.<folder> =
"needed" (guard.access_key); a complete walk clears every access.* key it did not set again."""
import fnmatch
import hashlib
import json
import os
import pwd
import stat as statmod
import time
from collections import Counter, deque
from pathlib import Path

import lucytop.knowledge.guard as lucy_guard
import lucytop.knowledge.library as lucy_library
import lucytop.core.config as lucy_config
from lucytop.knowledge.indexers.base import pack, paragraphs, setting, stopper
from lucytop.plane.store import mask_text

COUNTED = 12   # file types (extensions) named in a project doc


def fts_rowid(path):
    """The file map's FTS rowid for a path: negative (chunks use positive ones), from its sha256 (56 bits)."""
    return -(int.from_bytes(hashlib.sha256(path.encode("utf-8", "surrogateescape")).digest()[:7], "big")+1)


def excluder(patterns, home=None):
    """excluded(path) for knowledge.exclude: a pattern without "/" matches the name, "a/b" the path's last parts, "~/..."
    and "/..." exactly that place (folders under it are never reached); the last matching pattern wins, "!" re-includes."""
    home, rules = home or os.path.expanduser("~"), []
    for raw in patterns:
        raw = str(raw).strip()
        neg = raw.startswith("!")
        pat = raw[1:] if neg else raw
        pat = pat.rstrip("/")
        if not pat:
            continue
        if pat.startswith("~/"):
            rules.append((neg, "at", Path(home, pat[2:]).parts))
        elif pat.startswith("/"):
            rules.append((neg, "at", Path(pat).parts))
        elif "/" in pat:
            rules.append((neg, "tail", Path(pat).parts))
        else:
            rules.append((neg, "name", pat))

    def excluded(path):
        parts, out = Path(path).parts, False
        for neg, kind, pat in rules:
            if kind == "name":
                hit = fnmatch.fnmatchcase(parts[-1], pat)
            elif kind == "tail":
                hit = len(parts) >= len(pat) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(parts[-len(pat):], pat))
            else:
                hit = len(parts) == len(pat) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(parts, pat))
            if hit:
                out = not neg
        return out
    return excluded


def _entry_stat(entry):
    """lstat of a folder entry (never follows a symlink)."""
    return entry.stat(follow_symlinks=False)


def _identity(path, folder=False):
    """(st_dev, st_ino) of what path leads to (symlinks followed), or None; folder=True: only for a folder."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return None if folder and not statmod.S_ISDIR(st.st_mode) else (st.st_dev, st.st_ino)


def _dataless(st):
    return bool(getattr(st, "st_flags", 0) & lucy_guard.SF_DATALESS)


def _clean(path):
    """True when the path may be stored as is: utf-8 encodable and unchanged by masking."""
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return mask_text(path)[0] == path


class _Walk:
    """One walk of the roots against db (see the module doc). run() -> the project folders found, or None if stopped."""

    def __init__(self, db, stop):
        self.db, self.stopped = db, stopper(stop)
        self.batch = max(1, int(setting("walk_batch")))
        self.home = os.path.normpath(os.path.expanduser("~"))
        self.patterns = [str(p) for p in (setting("exclude") or [])]
        self.excluded = excluder(self.patterns, self.home)
        self.markers = [str(m) for m in (setting("project_markers") or [])]
        self.ops, self.pending, self.seen, self.checks = [], 0, 0, 0
        self.failed, self.projects, self.owners = set(), [], {}
        self.stats = {"files": 0, "dirs": 0, "listed": 0, "masked": 0, "refused": 0, "collisions": 0, "aliases": 0}
        self.home_id = _identity(self.home)
        self.never_ids = self._never_ids()
        self.roots = self._roots()

    # roots and identities --------------------------------------------------------------------------------------------

    def _never_ids(self):
        """(st_dev, st_ino) of every never-read folder the guard names by place (and the data folder): a folder reached
        under another spelling (a firmlink such as /System/Volumes/Data/..., an alias root) is still refused. Only these
        places themselves are stat'ed, never listed."""
        ids = set()
        for pattern in lucy_guard.NEVER:
            if pattern.startswith("~/"):
                place = os.path.join(self.home, pattern[2:])
            elif pattern.startswith("/"):
                place = pattern
            else:
                continue
            if not any(c in place for c in "*?["):
                ids.add(_identity(place, folder=True))
        ids.add(_identity(str(lucy_config.data_dir()), folder=True))
        ids.discard(None)
        return ids

    def _roots(self):
        """Each configured root as its real path (the guard's checked spelling, after its full check), spelled under
        HOME as configured when it lies inside HOME (whatever spelling the kernel gives HOME): the never-read list and
        the ~/ exclusions then apply to everything walked under it. A missing root keeps its resolved spelling (its rows
        go); a refused one is left out."""
        out = []
        for raw in (setting("roots") or []):
            root = os.path.normpath(os.path.expanduser(str(raw)))
            if not str(raw).strip() or self._skip(root):   # lexical, before anything touches it
                continue
            ok, why = lucy_guard.allowed(root, "list")
            if ok:
                try:
                    root = lucy_guard.checked_path(root, "list")
                except lucy_guard.Refused:
                    continue
            elif why == "missing":
                root = os.path.realpath(root)
            else:
                continue
            out.append(self._respell(os.path.normpath(root)))
        return list(dict.fromkeys(out))

    def _respell(self, path):
        """path re-spelled under HOME as configured when it or an ancestor is HOME under another spelling."""
        if self.home_id is None:
            return path
        parts = Path(path).parts
        for n in range(len(parts), 0, -1):
            head = os.path.join(*parts[:n])
            if head == self.home:
                return path
            if _identity(head) == self.home_id:
                return os.path.join(self.home, *parts[n:]) if n < len(parts) else self.home
        return path

    def _alias(self, path, st):
        """True for a folder that is a never-read place, or HOME, under another spelling: not listed, not recorded."""
        ident = (st.st_dev, st.st_ino)
        if ident in self.never_ids or (ident == self.home_id and path != self.home):
            self.stats["aliases"] += 1
            return True
        return False

    # walking ---------------------------------------------------------------------------------------------------------

    def run(self):
        self._reconfigure()
        queue, visited = deque((r, True) for r in self.roots), set()
        while queue:
            folder, is_root = queue.popleft()
            if folder in visited:
                continue
            visited.add(folder)
            kids = self._folder(folder, is_root)
            if kids is None:
                self._flush()
                return None
            queue.extend((k, False) for k in kids)
        self._flush()
        with lucy_library.write(self.db):
            for (key,) in self.db.execute("SELECT key FROM meta WHERE key LIKE 'access.%'").fetchall():
                if key not in self.failed:
                    lucy_library.set_meta(self.db, key, None)
            lucy_library.set_meta(self.db, "filemap.done", time.time())
            lucy_library.set_meta(self.db, "filemap.last", json.dumps(self.stats, sort_keys=True))
        return self.projects

    def _tick(self, n=1):
        """Count entries looked at; every walk_batch of them, ask the stop flag. True = stop."""
        self.seen += n
        if self.seen//self.batch > self.checks:
            self.checks = self.seen//self.batch
            return bool(self.stopped())
        return False

    def _skip(self, path):
        return bool(lucy_guard.never(path)) or self.excluded(path)

    def _folder(self, folder, is_root):
        """Walk one folder: the child folders to queue ([] when skipped), None when the stop flag is set."""
        if self._skip(folder):   # lexical: before anything touches it
            return []
        if not _clean(folder):
            self.stats["masked"] += 1
            return []
        try:
            if is_root and not os.path.lexists(folder):
                self._op(self._drop, folder, True)   # a root that is gone takes its rows with it
                return []
            # roots are real paths already (_roots), and nothing below them is a symlink; a root still spelled through an
            # alias the kernel keeps (a firmlink) is stat'ed through it, and the identity check below still applies
            st = os.stat(folder) if is_root else os.lstat(folder)
        except PermissionError:
            self._refused(folder)
            return []
        except OSError:
            return []
        if not statmod.S_ISDIR(st.st_mode) or _dataless(st) or self._alias(folder, st):
            return []
        row = self.db.execute("SELECT mtime, kind FROM files WHERE path=?", (folder,)).fetchone()
        if row is not None and row[1] == "dir" and row[0] is not None and row[0] == st.st_mtime:
            kids = self._children(folder)   # unchanged: never listed again
            if self._tick(len(kids)):
                return None
            self._project(folder, [os.path.basename(p) for p, _ in kids])
            return [p for p, kind in kids if kind == "dir" and not self._skip(p)]
        try:
            listing = os.scandir(folder)
        except PermissionError:
            self._refused(folder)
            return []
        except OSError:
            return []
        self.stats["listed"] += 1
        # Read lazily, written in chunks of walk_batch: a huge folder is never one giant listing or transaction. Stopped
        # midway, the chunks written stay and meta filemap.partial names the folder; the next listing of it takes the
        # children already in the map as they are (no stat) and goes on. The folder's mtime is written only at the end.
        existing = dict(self._children(folder))
        resume = lucy_library.meta(self.db, "filemap.partial") == folder
        names, kids, chunk = {}, [], []
        with listing:
            while True:
                try:
                    entry = next(listing)
                except StopIteration:
                    break
                except OSError:   # the listing broke off: what was read is kept, the folder is listed again next time
                    self._op(self._put, chunk, existing)
                    return kids
                if self._tick():
                    self._op(self._put, chunk, existing)
                    self._op(lucy_library.set_meta, self.db, "filemap.partial", folder)
                    return None
                path = entry.path
                if self._skip(path):
                    continue
                if not _clean(path):
                    self.stats["masked"] += 1
                    continue
                if resume and path in existing:   # written by the stopped listing: checked then
                    names[path] = existing[path]
                    if existing[path] == "dir":
                        kids.append(path)
                    continue
                try:
                    if entry.is_symlink():
                        continue
                    est = _entry_stat(entry)
                except OSError:
                    continue
                if _dataless(est):
                    continue
                if statmod.S_ISDIR(est.st_mode):
                    if self._alias(path, est):
                        continue
                    kind = "dir"
                    kids.append(path)
                elif statmod.S_ISREG(est.st_mode):
                    kind = "file"
                else:
                    continue
                names[path] = kind
                chunk.append((path, kind, est))
                if len(chunk) >= self.batch:
                    self._op(self._put, chunk, existing)
                    chunk = []
                    self._flush()
        self._op(self._put, chunk, existing)
        self._op(self._finish, folder, st, existing, names)
        self._project(folder, [os.path.basename(p) for p in names])
        if self.pending >= self.batch:
            self._flush()
        return kids

    def _refused(self, folder):
        self.stats["refused"] += 1
        if folder == self.home or folder.startswith(self.home.rstrip(os.sep)+os.sep):
            key = lucy_guard.access_key(folder)
            self.failed.add(key)
            self._op(lucy_library.set_meta, self.db, key, "needed")

    def _project(self, folder, names):
        markers = sorted(n for n in names if any(fnmatch.fnmatchcase(n, m) for m in self.markers))
        if markers:
            readme = sorted(n for n in names if n.lower().startswith("readme"))
            self.projects.append((folder, markers, os.path.join(folder, readme[0]) if readme else None))

    # writing ---------------------------------------------------------------------------------------------------------

    def _op(self, fn, *args):
        self.ops.append((fn, args))
        self.pending += 1+(len(args[0]) if fn == self._put else 0)

    def _flush(self):
        if not self.ops:
            return
        with lucy_library.write(self.db):
            for fn, args in self.ops:
                fn(*args)
        self.ops, self.pending = [], 0

    def _owner(self, uid):
        if uid not in self.owners:
            try:
                self.owners[uid] = pwd.getpwuid(uid).pw_name
            except (KeyError, OverflowError):
                self.owners[uid] = str(uid)
        return self.owners[uid]

    def _put(self, chunk, existing):
        """Inside the batch transaction: rows for a chunk of a folder's children [(path, kind, lstat)]."""
        db = self.db
        for path, kind, est in chunk:
            if existing.get(path) == "dir" and kind == "file":
                self._drop(path, False)
            owner = self._owner(est.st_uid)
            if kind == "file":
                db.execute("INSERT INTO files(path, kind, size, mtime, owner) VALUES(?,?,?,?,?) ON CONFLICT(path) DO UPDATE "
                           "SET kind=excluded.kind, size=excluded.size, mtime=excluded.mtime, owner=excluded.owner",
                           (path, "file", est.st_size, est.st_mtime, owner))
                self.stats["files"] += 1
            else:   # a folder's mtime is written when the folder itself is walked
                db.execute("INSERT INTO files(path, kind, size, mtime, owner) VALUES(?,'dir',?,NULL,?) ON CONFLICT(path) DO "
                           "UPDATE SET mtime=CASE WHEN files.kind='dir' THEN files.mtime ELSE NULL END, kind='dir', "
                           "size=excluded.size, owner=excluded.owner", (path, est.st_size, owner))
            if existing.get(path) != kind:
                self._fts(path, kind)

    def _finish(self, folder, st, existing, names):
        """Inside the batch transaction, after the folder's last chunk: rows of children gone are removed (with
        everything under them), then the folder's own row and mtime."""
        db = self.db
        for path in existing:
            if path not in names:
                self._drop(path, True)
        if lucy_library.meta(db, "filemap.partial") == folder:
            lucy_library.set_meta(db, "filemap.partial", None)
        before = db.execute("SELECT kind FROM files WHERE path=?", (folder,)).fetchone()
        db.execute("INSERT INTO files(path, kind, size, mtime, owner) VALUES(?,'dir',?,?,?) ON CONFLICT(path) DO UPDATE "
                   "SET kind='dir', size=excluded.size, mtime=excluded.mtime, owner=excluded.owner",
                   (folder, st.st_size, st.st_mtime, self._owner(st.st_uid)))
        self.stats["dirs"] += 1
        if before is None or before[0] != "dir":
            self._fts(folder, "dir")

    def _fts(self, path, kind):
        """Add (or re-kind) the path's FTS row; a rowid already holding another path is a collision, counted."""
        rowid, ref = fts_rowid(path), "file:"+path
        got = self.db.execute("SELECT ref FROM fts WHERE rowid=?", (rowid,)).fetchone()
        if got is None:
            self.db.execute("INSERT INTO fts(rowid, title, path, body, ref, kind) VALUES(?,?,?,?,?,?)",
                            (rowid, os.path.basename(path) or path, path, "", ref, kind))
        elif got[0] == ref:
            self.db.execute("UPDATE fts SET kind=? WHERE rowid=?", (kind, rowid))
        else:
            self.stats["collisions"] += 1

    def _unfts(self, path):
        self.db.execute("DELETE FROM fts WHERE rowid=? AND ref=?", (fts_rowid(path), "file:"+path))

    def _drop(self, path, itself):
        """Remove the rows under path (and path's own when itself) with their FTS rows."""
        lo, hi = path.rstrip(os.sep)+os.sep, path.rstrip(os.sep)+"0"   # "0" follows "/": the whole subtree
        for (p,) in self.db.execute("SELECT path FROM files WHERE path>=? AND path<?", (lo, hi)).fetchall():
            self._unfts(p)
        self.db.execute("DELETE FROM files WHERE path>=? AND path<?", (lo, hi))
        if itself:
            self._unfts(path)
            self.db.execute("DELETE FROM files WHERE path=?", (path,))

    def _children(self, folder):
        """[(path, kind)] of the folder's direct children in the map: an index seek per child, skipping each child's
        own subtree (paths under a/ sort between "a/" and "a0")."""
        prefix = folder.rstrip(os.sep)+os.sep
        hi, out, lo, op = folder.rstrip(os.sep)+"0", [], prefix, ">"
        while True:
            row = self.db.execute(f"SELECT path, kind FROM files WHERE path{op}? AND path<? ORDER BY path LIMIT 1",
                                  (lo, hi)).fetchone()
            if row is None:
                return out
            name = row[0][len(prefix):].split(os.sep, 1)[0]
            child = prefix+name
            if row[0] == child:
                out.append((child, row[1]))
                lo, op = child, ">"
            else:   # inside a child's subtree: that child's own row is missing; list it so the walk heals it
                if not out or out[-1][0] != child:
                    out.append((child, "dir"))
                lo, op = child+"0", ">="

    def _reconfigure(self):
        """A change of roots, exclude, markers or the never-read list: every folder is listed again (mtimes cleared)
        and rows outside the roots go."""
        digest = hashlib.sha256(json.dumps([self.roots, self.patterns, self.markers, list(lucy_guard.NEVER)]).encode()
                                ).hexdigest()
        if lucy_library.meta(self.db, "filemap.config") == digest:
            return
        outside = [p for (p,) in self.db.execute("SELECT path FROM files")
                   if not any(p == r or p.startswith(r.rstrip(os.sep)+os.sep) for r in self.roots)]
        with lucy_library.write(self.db):
            self.db.execute("UPDATE files SET mtime=NULL WHERE kind='dir'")
            for p in outside:
                self._unfts(p)
                self.db.execute("DELETE FROM files WHERE path=?", (p,))
            lucy_library.set_meta(self.db, "filemap.config", digest)

    # project docs ----------------------------------------------------------------------------------------------------

    def sources(self, projects):
        """One source per project folder, versioned by what its doc is made of (all from the map: no extra stat)."""
        scan = max(1, int(setting("project_scan")))
        for folder, markers, readme in projects:
            prefix = folder.rstrip(os.sep)+os.sep
            types = Counter()
            for p, kind in self.db.execute("SELECT path, kind FROM files WHERE path>? AND path<? LIMIT ?",
                                           (prefix, folder.rstrip(os.sep)+"0", scan)):
                rel = p[len(prefix):].split(os.sep)
                ext = os.path.splitext(rel[-1])[1][1:].lower()
                if kind == "file" and ext and len(ext) <= 10 and not any(part.startswith(".") for part in rel):
                    types[ext] += 1
            types = dict(sorted(types.items(), key=lambda kv: (-kv[1], kv[0]))[:lucy_config.number("knowledge.project_types", COUNTED)])
            mtime = self.db.execute("SELECT mtime FROM files WHERE path=?", (folder,)).fetchone()
            seen = self.db.execute("SELECT size, mtime FROM files WHERE path=?", (readme,)).fetchone() if readme else None
            version = hashlib.sha256(json.dumps([mtime and mtime[0], markers, readme, seen and list(seen), types,
                                                 int(setting("readme_chars"))]).encode()).hexdigest()[:24]
            yield {"id": "project:"+folder, "ref": folder, "version": version, "path": folder, "markers": markers,
                   "readme": readme, "types": types}


class Filemap:
    """The file map (see the module doc). discover() walks (writing the map) and then yields the project folders;
    read() makes a project's doc. run() passes the library connection (uses_db)."""
    name, kind, hard, uses_db = "filemap", "project", True, True

    def __init__(self):
        self.last = {}

    def discover(self, stop=None, report=None, db=None):
        if db is None:
            return
        walk = _Walk(db, stop)
        projects = walk.run()
        self.last = dict(walk.stats)
        if projects is None:
            return   # stopped: nothing yielded, and run() removes no doc
        yield from walk.sources(projects)

    def read(self, src):
        folder, head = src["path"], ""
        name = os.path.basename(folder.rstrip(os.sep)) or folder
        most = int(setting("readme_chars"))
        if src.get("readme") and most > 0:
            try:
                data = lucy_guard.read(src["readme"])
            except lucy_guard.Refused:
                data = b""
            if b"\0" not in data[:8192]:
                head = lucy_guard.clean(data)[:most].strip()   # masked whole, then cut: a cut never splits a secret
        types = ", ".join(f"{ext} {n}" for ext, n in src["types"].items()) or "none counted"
        card = f"Project {name}\nPath: {folder}\nMarkers: {', '.join(src['markers'])}\nFile types: {types}"
        meta = {"path": folder, "markers": src["markers"], "languages": src["types"]}
        return {"kind": self.kind, "title": name[:200], "meta": meta}, pack([card]+paragraphs(head))
