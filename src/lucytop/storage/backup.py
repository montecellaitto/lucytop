"""Backups (Beta 3 M1b, 57 §13, 60 §3.6): a nightly snapshot of every store, the Stacks and your own files, a weekly
restore drill, and restore into an empty folder.

<backup folder>/YYYY-MM-DD/ holds one snapshot: each SQLite file through VACUUM INTO (a consistent copy while LucyTop
runs), stacks.bundle (git), files/ (FILES) and manifest.json, written last, so a folder without one is not a snapshot.
<backup folder>/bus/ holds each closed log segment once. Everything is 0700/0600. The collector runs it as a niced child
(Nightly), preferring an idle machine on mains power, and anyway once backup.late_hours late. Your forget reaches every
snapshot (knowledge/erase.py); a copy on another disk is out of its reach."""
import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import date
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store
import lucytop.storage.db as lucy_db
import lucytop.storage.graph as lucy_graph
import lucytop.storage.log as lucy_log

STORES = ("state.sqlite3", "journal.sqlite3", "mind.sqlite3", "world.sqlite3", "knowledge.sqlite3", "baseline.sqlite3", "catalog.sqlite3")   # state before the log: restored, the log is never behind it
FILES = ("settings.yaml", "prompts", "knowledge", "init", "plans", "drafts", "tools", "claude_sessions.json", "install.json")
RETRY = 3600   # seconds after a failed night before the next try
TOOLCHAIN = ("env", "bin", "micromamba")   # tools/: what the installer fetched, not yours
MANIFEST, STACKS = "manifest.json", "stacks.bundle"
_PROFILE = {"journal.sqlite3": "journal", "mind.sqlite3": "mind", "world.sqlite3": "mind", "knowledge.sqlite3": "knowledge", "state.sqlite3": "state"}


class Refused(RuntimeError):
    """A backup, drill or restore that would not be safe; the text says why."""


def folder():
    """backup.folder, else the platform's: <data folder>/backups on macOS, $XDG_STATE_HOME/lucytop/backups on Linux."""
    named = str(lucy_config.get("backup.folder", "") or "").strip()
    if named:
        return Path(os.path.expanduser(named))
    if sys.platform == "darwin":
        return lucy_config.data_dir()/"backups"
    base = os.environ.get("XDG_STATE_HOME", "")
    return (Path(base) if os.path.isabs(base) else Path.home()/".local"/"state")/"lucytop"/"backups"


def _root():
    root = folder()
    if not root.parent.is_dir() and lucy_config.get("backup.folder", ""):
        raise Refused(f"{root.parent} isn't there (is the disk mounted?)")
    lucy_config.private_folder(root)
    if not lucy_store.private_dir(root):
        raise Refused(f"{root} is not a private folder of yours")
    return root


@contextlib.contextmanager
def locked(wait=0):
    """One backup, drill or forget at a time, across processes."""
    root = _root()
    fd = os.open(root/".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        end = time.monotonic()+wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= end:
                    raise Refused("another backup is running") from None
                time.sleep(.1)
        yield root
    finally:
        os.close(fd)


def _day(name):
    try:
        return date.fromisoformat(name)
    except ValueError:
        return None


def snapshots(root=None):
    """The finished snapshots, newest first."""
    root = root or folder()
    if not root.is_dir():
        return []
    return sorted((p for p in root.iterdir() if _day(p.name) and not p.is_symlink() and (p/MANIFEST).is_file()), reverse=True)


def manifest(snap):
    return json.loads((snap/MANIFEST).read_text(encoding="utf-8"))


def sha256(file):
    with open(file, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _note(path, value):
    """A small JSON file replaced whole, on disk before it counts."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(value, f, indent=1)
    lucy_db.sync_file(tmp)
    os.replace(tmp, path)


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _segments(data):
    """(open files, closed segments) of the log: a closed segment is read-only and never changes."""
    files = sorted((data/"bus").glob("*.sqlite3")) if (data/"bus").is_dir() else []
    closed = [f for f in files if not f.stat().st_mode & 0o200]
    return [f for f in files if f not in closed], closed


def _copy_db(src, dst):
    """src without its free pages, consistent while it is written to."""
    os.close(os.open(dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    with contextlib.closing(lucy_db.connect(src, _PROFILE.get(src.name, "lazy"), "ro", 10, isolation_level=None)) as db:
        db.execute("PRAGMA query_only=OFF")   # VACUUM INTO counts as a write; the file itself is open read-only
        db.execute("VACUUM INTO ?", (str(dst),))
    lucy_db.sync_file(dst)


def _counts(file):
    with contextlib.closing(lucy_db.connect(file, "lazy", "immutable")) as db:
        names = [n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND sql NOT LIKE 'CREATE VIRTUAL%' "
                                          "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {n: db.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}


def _copy_tree(src, dst, skip=()):
    """Plain files and folders only, 0600/0700; links are left out."""
    if src.is_symlink():
        return
    if src.is_dir():
        dst.mkdir(mode=0o700)
        for p in sorted(src.iterdir()):
            if p.name not in skip:
                _copy_tree(p, dst/p.name)
    elif src.is_file():
        shutil.copyfile(src, dst)
        os.chmod(dst, 0o700 if src.stat().st_mode & 0o100 else 0o600)


def _bundle(dst):
    """The Stacks with their history; None when there is nothing to keep (no repo yet, no commit)."""
    import lucytop.knowledge.stackgit as lucy_stackgit
    return lucy_stackgit.bundle(dst)


def _need(data):
    return sum(f.stat().st_size for n in STORES if (f := data/n).is_file())+sum(f.stat().st_size for f in _segments(data)[0])


def owed(like="erase.%"):
    """How many erases are unfinished somewhere: a snapshot taken then would keep what you forgot."""
    if not lucy_store.path().is_file():
        return 0
    with contextlib.closing(lucy_store.open_db(create=False)) as db:
        return db.execute("SELECT COUNT(*) FROM meta WHERE key LIKE ?", (like,)).fetchone()[0]


def settle_owed():
    """Finish what the log and the backups owe your forgets (knowledge/erase.py copies). How many are still owed."""
    import lucytop.knowledge.erase as lucy_erase
    with contextlib.closing(lucy_store.open_db()) as db:
        return lucy_erase.copies(db)


def any_kept():
    """Whether a forget has anything to do here. A chosen folder whose disk is away counts."""
    root = folder()
    return bool(snapshots(root) or (root/"bus").is_dir()) or bool(lucy_config.get("backup.folder", "")) and not root.is_dir()


def take(now=None):
    """Today's snapshot (an earlier one from today is replaced), old ones thinned. Its folder; Refused with the reason."""
    now, data = time.time() if now is None else now, lucy_config.data_dir()
    if not lucy_store.path().is_file():
        raise Refused("there is no LucyTop store yet")
    if owed("erase.copies.%"):
        settle_owed()
    with locked() as root:
        for old in root.glob(".part-*"):   # a run that died
            shutil.rmtree(old, ignore_errors=True)
        if owed():
            raise Refused("something you forgot is still being erased: try again in a minute")
        need, free, keep = _need(data), shutil.disk_usage(root).free, float(lucy_config.get("backup.min_free_gb"))*2**30
        if free-need < keep:
            raise Refused(f"not enough room: {need/2**30:.1f} GB needed, {free/2**30:.1f} GB free, and "
                          f"{keep/2**30:.0f} GB stays free (backup.min_free_gb)")
        part = lucy_config.private_folder(root/f".part-{os.getpid()}")
        try:
            files = {}
            for name in STORES:
                if (data/name).is_file() and not (data/name).is_symlink():
                    _copy_db(data/name, part/name)
                    files[name] = None
            if (data/"bus").is_dir():
                lucy_log.Log(data).settle()
            opened, closed = _segments(data)   # after the state store: the log may be ahead of it, never behind
            for f in opened:
                lucy_config.private_folder(part/"bus")
                _copy_db(f, part/"bus"/f.name)
                files[f"bus/{f.name}"] = None
            for name in files:
                files[name] = {"sha256": sha256(part/name), "bytes": (part/name).stat().st_size, "rows": _counts(part/name)}
            if _bundle(part/STACKS):
                files[STACKS] = {"sha256": sha256(part/STACKS), "bytes": (part/STACKS).stat().st_size}
            (part/"files").mkdir(mode=0o700)
            for name in FILES:
                if (data/name).exists():
                    _copy_tree(data/name, part/"files"/name, TOOLCHAIN if name == "tools" else ())
            _note(part/MANIFEST, {"at": now, "files": files, "closed": _keep_closed(root, closed)})
            where = root/time.strftime("%Y-%m-%d", time.localtime(now))
            aside = root/f".part-old-{os.getpid()}"
            if where.exists():
                os.rename(where, aside)
            os.rename(part, where)
            shutil.rmtree(aside, ignore_errors=True)
        finally:
            shutil.rmtree(part, ignore_errors=True)
        thin(root)
    return where


def _keep_closed(root, closed):
    """Each closed log segment copied once, checked by its hash: {name: sha256}."""
    out = {}
    for f in closed:
        kept, want = lucy_config.private_folder(root/"bus")/f.name, sha256(f)
        if not kept.is_file() or sha256(kept) != want:
            tmp = kept.with_name(f".{f.name}.tmp")
            tmp.unlink(missing_ok=True)
            shutil.copyfile(f, tmp)
            if sha256(tmp) != want:
                raise Refused(f"{f.name} could not be copied whole")
            os.chmod(tmp, 0o600)
            lucy_db.sync_file(tmp)
            os.replace(tmp, kept)
        out[f.name] = want
    return out


def kept(days, daily, weekly, monthly):
    """Which snapshot days stay: the newest daily ones, then the newest of each of the last weekly weeks and monthly months."""
    days = sorted(days, reverse=True)
    stay = set(days[:max(1, daily)])
    for n, key in ((weekly, lambda d: d.isocalendar()[:2]), (monthly, lambda d: (d.year, d.month))):
        seen = {}
        for d in days:
            seen.setdefault(key(d), d)
        stay |= set(list(seen.values())[:max(0, n)])
    return stay


def thin(root):
    snaps = snapshots(root)
    stay = kept([_day(p.name) for p in snaps], *(int(lucy_config.get(f"backup.{k}")) for k in ("daily", "weekly", "monthly")))
    once = set(lucy_config.get("backup.latest_only") or ()) & set(STORES)
    for n, snap in enumerate(snaps):
        if _day(snap.name) not in stay:
            shutil.rmtree(snap, ignore_errors=True)
        elif n and any((snap/name).exists() for name in once):
            got = manifest(snap)
            for name in once:
                (snap/name).unlink(missing_ok=True)
                got["files"].pop(name, None)
            _note(snap/MANIFEST, got)


# Restore and the drill ------------------------------------------------------------------------------------------------

def _find(root, day):
    snaps = snapshots(root)
    if not snaps:
        raise Refused(f"no backups yet in {root}")
    if not day:
        return snaps[0]
    hit = next((s for s in snaps if s.name == day), None)
    if hit is None:
        raise Refused(f"no backup from {day}; there are: {', '.join(s.name for s in snaps)}")
    return hit


def _checked(src, dst, want):
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o600)
    if sha256(dst) != want:
        raise Refused(f"{src.name} in this backup is damaged (its hash changed)")


def _unpack(root, snap, into):
    got = manifest(snap)
    for name, about in got["files"].items():
        if name != STACKS:
            lucy_config.private_folder((into/name).parent)
            _checked(snap/name, into/name, about["sha256"])
    for name, want in got["closed"].items():
        lucy_config.private_folder(into/"bus")
        _checked(root/"bus"/name, into/"bus"/name, want)
        os.chmod(into/"bus"/name, 0o400)
    return got


def restore(into, day=None):
    """A snapshot unpacked into a new or empty folder laid out as a data folder; never into the live one. The folder."""
    into, live = Path(os.path.expanduser(str(into))).absolute(), lucy_config.data_dir().resolve()
    if into.resolve() == live or into.resolve().is_relative_to(live) or live.is_relative_to(into.resolve()):
        raise Refused("that is LucyTop's own data folder: restore into another one, look at it, then move it yourself")
    if into.is_symlink() or into.exists() and (not into.is_dir() or any(into.iterdir())):
        raise Refused(f"{into} isn't empty")
    with locked(5) as root:
        snap = _find(root, day)
        lucy_config.private_folder(into)
        got = _unpack(root, snap, into)
        if STACKS in got["files"]:
            _checked(snap/STACKS, into/STACKS, got["files"][STACKS]["sha256"])
            import lucytop.knowledge.stackgit as lucy_stackgit
            lucy_stackgit.unbundle(into/STACKS, lucy_config.private_folder(into/"stacks"))
            (into/STACKS).unlink()
        for p in sorted((snap/"files").iterdir()):
            _copy_tree(p, into/p.name)
    _new_identity(into)
    return into


def _new_identity(into):
    """The restored store counts its events on from an older id, so the log must not take it for the store it came from:
    a new name, with what that store had already passed on."""
    import lucytop.storage.relay as lucy_relay
    if not (into/"state.sqlite3").is_file():
        return
    with contextlib.closing(lucy_db.connect(into/"state.sqlite3", "state", "rw")) as db:
        log, old, name = lucy_log.Log(into), lucy_relay.store_id(db), uuid.uuid4().hex
        through = log.cursor(old)
        if through:
            lucy_relay.adopt(log, name, min(through[1], db.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]))
        lucy_graph.rebuild(log, into)   # the graph of the log it comes back with
        with db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (lucy_relay.STORE, json.dumps(name)))
    lucy_db.close_all()


def check(where, about):
    """Problems in an unpacked snapshot: each file's integrity and its rows against the manifest."""
    bad = []
    for name, want in about["files"].items():
        if name == STACKS:
            continue
        try:
            with contextlib.closing(lucy_db.connect(where/name, "lazy", "immutable")) as db:
                got = [r[0] for r in db.execute("PRAGMA integrity_check")]
            if got != ["ok"]:
                bad.append(f"{name}: {'; '.join(got[:3])}")
            elif _counts(where/name) != want["rows"]:
                bad.append(f"{name}: its rows are not the ones backed up")
        except sqlite3.Error as exc:
            bad.append(f"{name}: {exc}")
    return bad


def drill(now=None):
    """The restore drill: the newest snapshot unpacked into a scratch folder, checked and read back, then deleted.
    {"at", "day", "ok", "why"}, kept for status and --audit."""
    now = time.time() if now is None else now
    with locked() as root:
        snap = _find(root, None)
        where = Path(tempfile.mkdtemp(prefix=".part-drill-", dir=root))
        try:
            bad = check(where, _unpack(root, snap, where))
            if (snap/STACKS).is_file():
                import lucytop.knowledge.stackgit as lucy_stackgit
                lucy_stackgit.unbundle(snap/STACKS, lucy_config.private_folder(where/"stacks"))
        except (Refused, OSError, RuntimeError) as exc:
            bad = [str(exc)]
        finally:
            shutil.rmtree(where, ignore_errors=True)
        got = {"at": now, "day": snap.name, "ok": not bad, "why": "; ".join(bad)[:500]}
        _note(root/"drill.json", got)
    return got


# The owner's forget ---------------------------------------------------------------------------------------------------

def forget(job, now=None):
    """Take what the owner erased (knowledge/erase.py copies) out of every snapshot. A file that can't be cleaned is deleted:
    nothing forgotten stays because of a damaged copy. Refused or OSError: try again later."""
    import lucytop.knowledge.evals as lucy_evals
    now, live, log = time.time() if now is None else now, lucy_config.data_dir()/"bus", lucy_log.Log()
    if not any_kept():
        return
    with locked(5) as root:
        for old in root.glob(".part-*"):
            shutil.rmtree(old, ignore_errors=True)
        closed = {}
        for f in sorted((root/"bus").glob("*.sqlite3")):
            fresh = live/f.name
            if fresh.is_file() and not fresh.stat().st_mode & 0o200:   # already cleaned: the same file again
                closed.update(_keep_closed(root, [fresh]))
            elif _cleaned(f, lambda f=f: log.clean(f, job["log"], job["by"], job["target"], now)):
                closed[f.name] = sha256(f)
        bundle = root/f".part-bundle-{os.getpid()}"
        try:
            for snap in snapshots(root):
                got = manifest(snap)
                for name in list(got["files"]):
                    file = snap/name
                    if name == STACKS:
                        if not job["pages"]:
                            continue
                        if not bundle.exists() and not _bundle(bundle):   # its history as it is now, without the page
                            file.unlink(missing_ok=True)
                        else:
                            shutil.copyfile(bundle, file)
                    elif name in _PROFILE:
                        _cleaned(file, lambda: lucy_evals.forget_db(file, job, now, job["target"]))
                    elif name.startswith("bus/bus-2"):
                        _cleaned(file, lambda: log.clean(file, job["log"], job["by"], job["target"], now))
                    else:
                        continue
                    if not file.exists():
                        del got["files"][name]
                        continue
                    got["files"][name] = {"sha256": sha256(file), "bytes": file.stat().st_size, **({"rows": _counts(file)} if name != STACKS else {})}
                got["closed"] = {n: closed[n] for n in got["closed"] if n in closed}
                _note(snap/MANIFEST, got)
        finally:
            bundle.unlink(missing_ok=True)


def _cleaned(file, work):
    try:
        work()
        return True
    except Exception as exc:
        print(f"backup: {file.parent.name}/{file.name} could not be cleaned, so it was deleted ({type(exc).__name__})", file=sys.stderr)
        for side in ("", "-wal", "-shm", "-journal"):
            file.with_name(file.name+side).unlink(missing_ok=True)
        return False


# When, status and the CLI ---------------------------------------------------------------------------------------------

def due(now=None):
    """"" (nothing to do), "due" (today's is missing) or "late" (none for backup.late_hours past a day)."""
    now = time.time() if now is None else now
    if not lucy_config.get("backup.enabled") or not lucy_store.path().is_file():
        return ""
    snaps = snapshots()
    if not snaps:
        return "due"
    if snaps[0].name == time.strftime("%Y-%m-%d", time.localtime(now)):
        return ""
    return "late" if now-manifest(snaps[0])["at"] > (24+float(lucy_config.get("backup.late_hours")))*3600 else "due"


class Nightly(threading.Thread):
    """The collector's backup thread: when a snapshot is due and the machine is idle (or it is late), the work in a niced
    child process. Nothing runs while one is not due."""
    def __init__(self, stop):
        super().__init__(name="lucytop-backup", daemon=True)
        self.halt, self.child = stop, None

    def run(self):
        look = 0.0
        while not self.halt.wait(min(60.0, float(lucy_config.get("backup.check_seconds")))):
            try:
                if owed("erase.copies.%") or owed("forget.compact"):   # your forget doesn't wait for the night
                    self.go("forget")
                if time.monotonic() >= look:
                    look = time.monotonic()+float(lucy_config.get("backup.check_seconds"))
                    if self.wanted():
                        self.go("nightly")
            except Exception as exc:
                print(f"collector backup failed: {lucy_store.mask(str(exc))}", file=sys.stderr, flush=True)

    @staticmethod
    def wanted():
        last, state = _read(folder()/"last.json"), due()
        if last and not last["ok"] and time.time()-last["at"] < RETRY:
            return False
        if state != "due":
            return state == "late"
        import lucytop.knowledge.dream as lucy_dream
        return lucy_dream.idle()[0]

    def go(self, work):
        self.child = subprocess.Popen([sys.executable, str(lucy_config.ROOT/"lucytop.py"), "--backup", work],
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        while self.child.poll() is None:
            if self.halt.wait(1):
                self.child.terminate()   # its half-made folder is swept by the next run
                self.child.wait(10)


def start(stop):
    t = Nightly(stop)
    t.start()
    return t


def nightly(now=None):
    """The child's work: the snapshot, then the drill when it is drill_days old. What happened is kept and announced."""
    os.nice(10)
    now = time.time() if now is None else now
    last = {"at": now, "ok": True, "why": ""}
    try:
        take(now)
        tested = _read(folder()/"drill.json") or {}
        if now-float(tested.get("at") or 0) > float(lucy_config.get("backup.drill_days"))*86400:
            got = drill(now)
            last.update(ok=got["ok"], why=got["why"] and f"restore drill: {got['why']}")
    except (Refused, OSError, sqlite3.Error, RuntimeError) as exc:
        last.update(ok=False, why=lucy_store.mask(str(exc)))
    with contextlib.suppress(OSError):
        _note(folder()/"last.json", last)
    with contextlib.suppress(sqlite3.Error, OSError), lucy_store.connect() as db:
        lucy_store.publish(db, "backup.done" if last["ok"] else "backup.failed", "collector", {"why": last["why"]})
    return last


def problems(now=None):
    """Why your backups can't be relied on just now, [] when they can: for status and --audit."""
    now, root, out = time.time() if now is None else now, folder(), []
    if not lucy_config.get("backup.enabled"):
        return ["backups are off (backup.enabled)"]
    n = owed("erase.copies.%")
    if n:
        out.append(f"{n} forget{'' if n == 1 else 's'} not yet carried out in the backups"+("" if root.is_dir() else f": {root} isn't there"))
    snaps, last, tested = snapshots(root), _read(root/"last.json"), _read(root/"drill.json")
    if not snaps:
        out.append("no backup yet")
    elif now-manifest(snaps[0])["at"] > 2*86400:
        out.append(f"the newest backup is from {snaps[0].name}")
    if last and not last["ok"]:
        out.append(f"the last one failed: {last['why']}")
    if tested and not tested["ok"]:
        out.append(f"the last restore drill failed on {tested['day']}: {tested['why']}")
    return out


def status_lines(now=None):
    root, snaps = folder(), snapshots()
    size = sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) if root.is_dir() else 0
    tested = _read(root/"drill.json")
    lines = [f"Backups in {root}: {len(snaps)}, {size/2**30:.1f} GB"]
    lines += [f"  {s.name}  {sum(f['bytes'] for f in manifest(s)['files'].values())/2**20:,.0f} MB" for s in snaps]
    lines.append(f"Restore drill: {'passed' if tested['ok'] else 'FAILED'} on the backup of {tested['day']}" if tested else "Restore drill: not run yet")
    return lines+[f"⚠ {p}" for p in problems(now)]


def add_flags(parser):
    parser.add_argument("--backup", nargs="+", metavar="CMD", help="Backups: now | status | drill | restore FOLDER [DAY] (into an empty folder, never the live one)")


def wanted(args):
    return bool(getattr(args, "backup", None))


def run_cli(args, out=None):
    out = out or sys.stdout
    cmd, *rest = args.backup
    try:
        if cmd == "forget" and not rest:
            os.nice(10)
            return 1 if settle_owed() else 0
        if cmd == "nightly" and not rest:
            return 0 if nightly()["ok"] else 1
        if cmd == "now" and not rest:
            print(f"Backed up to {take()}", file=out)
        elif cmd == "status" and not rest:
            print("\n".join(status_lines()), file=out)
            return 1 if problems() else 0
        elif cmd == "drill" and not rest:
            got = drill()
            print(f"Restore drill on the backup of {got['day']}: {'passed' if got['ok'] else 'FAILED: '+got['why']}", file=out)
            return 0 if got["ok"] else 1
        elif cmd == "restore" and len(rest) in (1, 2):
            print(f"Restored into {restore(*rest)}. LucyTop still uses {lucy_config.data_dir()}.", file=out)
        else:
            print("--backup now | status | drill | restore FOLDER [DAY]", file=out)
            return 2
    except (Refused, OSError, sqlite3.Error) as exc:
        print(f"Error: {lucy_store.mask(str(exc))}", file=out)
        return 1
    return 0
