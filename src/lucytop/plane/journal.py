"""The activity journal: one masked, size-capped row per entry in the store's journal table, grouped into episodes.
UI processes record through a bounded background queue (record, later), so recording never waits on the store;
the collector, hooks and Control's edit history write inside their own transaction (record_now). Every entry
publishes journal.<source> ({id, kind, episode}, no text); ending an episode publishes episode.ended."""
import atexit
import json
import re
import sqlite3
import sys
import threading
import time
from collections import deque
from contextlib import closing
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store

SOURCES = ("dashboard", "lazy", "lucy-claude", "collector", "user", "control", "claude-code", "task", "chain",
           "librarian", "initiative")
KINDS = ("action", "command", "output", "request", "reply", "finding", "approval", "error", "setting")

_cv = threading.Condition()
_queue = deque()      # (file, home, write, source, folder existed): write(db) runs inside the writer's batch transaction
_inflight = 0         # items the writer has taken and not yet committed; they count toward journal.queue_max
_dropped = {}         # store file -> [entries dropped, source of the newest dropped entry, newest error text | None]
_last = {}            # (store file, source) -> (kind, text, time) of the newest entry, for dedupe
_writer = None
_indexed = set()
_atexit = []
last_error = None   # masked text of the newest error that dropped an entry (never printed: panes are curses)


def _num(key):
    return float(lucy_config.get(key))


def _on(source):
    if source == "control":
        return True   # the edit history is never switched off
    if not lucy_config.get("journal.enabled"):
        return False
    try:
        return bool(lucy_config.get(f"journal.sources.{source}"))
    except KeyError:   # a source not listed in journal.sources is on
        return True


def _check(source, kind):
    if source not in SOURCES:
        raise ValueError(f"unknown journal source {source!r}")
    if kind not in KINDS:
        raise ValueError(f"unknown journal kind {kind!r}")


def _clean(text, refs):
    text = lucy_store.mask_text(str(text))[0]
    most = int(_num("journal.entry_chars"))
    if len(text) > most:
        text = text[:max(0, most-1)]+"…"
    return text, None if refs is None else json.dumps(lucy_store.mask(refs), default=str)


def _ensure_index(db):
    file = db.execute("PRAGMA database_list").fetchone()[2]
    if file not in _indexed:
        db.execute("CREATE INDEX IF NOT EXISTS journal_episode ON journal(episode, at)")
        _indexed.add(file)


def _episode(db, source, key, host, at):
    """The open episode this entry joins, or a new one (inserted)."""
    if key is not None:
        prefix = f"{source}|{lucy_store.mask_text(str(key))[0].replace('|', '/')[:100]}|"
        row = db.execute("SELECT id FROM episodes WHERE ended IS NULL AND substr(id,1,?)=? ORDER BY started DESC LIMIT 1",
                         (len(prefix), prefix)).fetchone()
    else:
        prefix = f"{source}||"
        row = db.execute("SELECT e.id, (SELECT MAX(at) FROM journal WHERE episode=e.id) FROM episodes e WHERE ended IS NULL "
                         "AND source=? AND host=? AND substr(id,1,?)=? ORDER BY started DESC LIMIT 1",
                         (source, host, len(prefix), prefix)).fetchone()
        if row is not None and (row[1] is None or at-row[1] > _num("journal.episode_gap_seconds")):
            row = None
    if row is not None:
        return row[0]
    start = at
    while True:
        ident = f"{prefix}{start:.3f}"
        if db.execute("INSERT OR IGNORE INTO episodes(id,started,ended,host,source,summary) VALUES(?,?,NULL,?,?,NULL)",
                      (ident, at, host, source)).rowcount:
            return ident
        start += .001


def _end(db, ident, source, at):
    entries = db.execute("SELECT COUNT(*) FROM journal WHERE episode=?", (ident,)).fetchone()[0]
    db.execute("UPDATE episodes SET ended=? WHERE id=? AND ended IS NULL", (at, ident))
    lucy_store.publish(db, "episode.ended", source, {"id": ident, "source": source, "entries": entries}, commit=False)


def _write(db, source, kind, text, refs, key, end, host, at):
    """One entry (text and refs already masked and capped) inside the caller's transaction. Returns its id."""
    _ensure_index(db)
    episode = _episode(db, source, key, host, at)
    ident = db.execute("INSERT INTO journal(at,host,source,kind,episode,text,refs) VALUES(?,?,?,?,?,?,?)",
                       (at, host, source, kind, episode, text, refs)).lastrowid
    lucy_store.publish(db, f"journal.{source}", source, {"id": ident, "kind": kind, "episode": episode}, commit=False)
    if end:
        _end(db, episode, source, at)
    return ident


def record_now(db, source, kind, text, *, key=None, end=False, refs=None, host=None, at=None):
    """Write one entry now, inside the caller's connection and transaction (collector, hooks, Control's edit history).
    Never deduped. Returns the row id, or None when the journal or this source is switched off."""
    _check(source, kind)
    if not _on(source):
        return None
    text, refs = _clean(text, refs)
    return _write(db, source, kind, text, refs, key, end, host or lucy_store.local_host(), time.time() if at is None else at)


def record(source, kind, text, *, key=None, end=False, refs=None, host=None, at=None):
    """Queue one entry for the background writer; never waits on the store. Dropped when switched off, or when it
    repeats the newest entry of its source (same kind and text) within journal.dedupe_seconds."""
    _check(source, kind)
    if not _on(source):
        return
    text, refs = _clean(text, refs)
    file, now = lucy_store.path(), time.time()
    seen = _last.get((file, source))
    if seen is not None and seen[:2] == (kind, text) and now-seen[2] <= _num("journal.dedupe_seconds"):
        return
    _last[file, source] = (kind, text, now)
    host, at = host or lucy_store.local_host(), now if at is None else at
    _enqueue(file, lambda db: _write(db, source, kind, text, refs, key, end, host, at), source)


def action(view, text, target=None, ok=True):
    """One dashboard entry "<view>: <text>" on the queue: an action, or an error when it failed. Held to Lazy's catalog
    rule: text it would blank (SENSITIVE) is stored as its omit marker, and so is such a target value. Never raises."""
    try:
        import lucytop.lazy.catalog as lazy_catalog
        held = lambda value: lazy_catalog.OMIT if lazy_catalog.SENSITIVE.search(str(value)) else value
        target = {k: held(v) for k, v in target.items()} if target else None
        record("dashboard", "action" if ok else "error", f"{view}: {held(str(text))}", refs={"target": target} if target else None)
    except Exception:
        pass


def later(write):
    """Queue a small write(db) for the background writer (llm_calls accounting); same queue and bounds as record."""
    _enqueue(lucy_store.path(), write, None)


def _drop(file, source, why=None):
    got = _dropped.setdefault(file, [0, None, None])
    got[0] += 1
    got[1] = source or got[1]
    got[2] = why or got[2]


def _enqueue(file, write, source):
    global _writer
    with _cv:
        most = max(1, int(_num("journal.queue_max")))
        while _queue and len(_queue)+_inflight >= most:
            old = _queue.popleft()
            _drop(old[0], old[3])
        if len(_queue)+_inflight >= most:   # every slot is in the writer's batch
            _drop(file, source)
            return
        _queue.append((file, Path.home(), write, source, file.parent.is_dir()))
        if _writer is None or not _writer.is_alive():
            _writer = threading.Thread(target=_run, name="lucy-journal", daemon=True)
            _writer.start()
            if not _atexit:
                _atexit.append(atexit.register(lambda: flush(_num("journal.flush_wait"))))
        _cv.notify_all()


def _busy(exc):
    return isinstance(exc, sqlite3.OperationalError) and ("locked" in str(exc) or "busy" in str(exc))


def _lost(file, source, exc):
    """Count one item that cannot be written (it lands in the next "N entries dropped" row, with the newest reason).
    Nothing is printed: the writer runs inside curses panes and the Lazy relay."""
    global last_error
    with _cv:
        last_error = lucy_store.mask_text(str(exc) or type(exc).__name__)[0][:200]
        _drop(file, source, last_error)


def _gone(items):
    """The data folder these entries were recorded for no longer exists: drop them, counted, without a word."""
    with _cv:
        for item in items:
            _drop(item[0], item[3])


def _batch(db, items):
    """The items in one transaction; when one fails for any reason but a busy store, each item in its own transaction
    instead, so the failing one is dropped (counted) and the rest are written. Then one "N entries dropped" row for this
    store when any were dropped (filed under the newest dropped entry's source); a failed drop row keeps its count."""
    try:
        with db:
            for item in items:
                item[2](db)
    except Exception as exc:
        if _busy(exc):
            raise
        for item in items:
            try:
                with db:
                    item[2](db)
            except Exception as one:
                if _busy(one):
                    raise
                _lost(item[0], item[3], one)
    with _cv:
        n, source, why = _dropped.pop(items[0][0], [0, None, None])
    if n:
        try:
            with db:
                why = f" ({why})" if why else ""
                _write(db, source or "collector", "error", _clean(f"journal: {n} entries dropped{why}", None)[0], None,
                       None, False, lucy_store.local_host(), time.time())
        except sqlite3.Error:
            with _cv:
                _dropped.setdefault(items[0][0], [0, source, None])[0] += n


def _run():
    """The writer: takes the queued items for one store file, writes them in one transaction on its own connection.
    Only a locked or busy store keeps the batch and retries after collector.busy_timeout_ms (each try is bounded by the
    store's busy timeout); a store that cannot be opened for another reason drops the batch, counted."""
    global _inflight
    while True:
        with _cv:
            while not _queue:
                _cv.wait()
            items = [_queue.popleft()]
            while _queue and _queue[0][0] == items[0][0] and len(items) < 200:
                items.append(_queue.popleft())
            _inflight = len(items)
        try:
            _take(items)
        except Exception as exc:   # anything unexpected drops this batch, counted; the writer lives on
            for item in items:
                try:
                    _lost(item[0], item[3], exc)
                except Exception:
                    pass
        finally:
            with _cv:
                _inflight = 0
                _cv.notify_all()


def _take(items):
    """One batch: retried while the store is busy (each try bounded by its busy timeout), else written or dropped."""
    file, home = items[0][0], items[0][1]
    while True:
        if not Path(home).is_dir():   # the HOME it was recorded under is gone (a finished test): never recreate it
            _gone(items)
            break
        try:
            with closing(lucy_store.open_db(file, create=not items[0][4])) as db:   # a folder that existed is never remade
                _batch(db, items)
            break
        except FileNotFoundError:
            _gone(items)
            break
        except Exception as exc:
            if _busy(exc):
                time.sleep(_num("collector.busy_timeout_ms")/1000)
                continue
            for item in items:
                _lost(item[0], item[3], exc)
            break


def flush(wait):
    """Wait up to wait seconds for the queue to be written. Returns how many entries are left."""
    deadline = time.monotonic()+wait
    with _cv:
        while _queue or _inflight:
            left = deadline-time.monotonic()
            if left <= 0:
                break
            _cv.wait(left)
        return len(_queue)+_inflight


def reset():
    """Forget queued entries, drop counts and dedupe state (tests, between scratch homes)."""
    global last_error
    with _cv:
        _queue.clear()
        _dropped.clear()
        _last.clear()
        last_error = None


def sweep(db, now):
    """End open episodes whose newest entry is older than journal.episode_gap_seconds. Returns how many ended."""
    _ensure_index(db)
    cut = now-_num("journal.episode_gap_seconds")
    found = db.execute("SELECT e.id, e.source, e.started, (SELECT MAX(at) FROM journal WHERE episode=e.id) AS last "
                       "FROM episodes e WHERE ended IS NULL").fetchall()
    gone = [r for r in found if (r[3] if r[3] is not None else r[2]) < cut]
    if gone:
        with db:
            for ident, source, started, last in gone:
                _end(db, ident, source, last if last is not None else started)
    return len(gone)


def timeline(since, until=None, source=None, episode=None, host=None, limit=None):
    """Entries since a time, oldest first: the newest limit (journal.view_rows) of them."""
    sql, args = "SELECT id, at, source, kind, episode, text, refs FROM journal WHERE at>=?", [since]
    for column, value in (("source", source), ("episode", episode), ("host", host)):
        if value is not None:
            sql, args = sql+f" AND {column}=?", args+[value]
    if until is not None:
        sql, args = sql+" AND at<=?", args+[until]
    limit = int(_num("journal.view_rows")) if limit is None else int(limit)
    with lucy_store.connect() as db:
        found = db.execute(sql+" ORDER BY at DESC, id DESC LIMIT ?", (*args, limit)).fetchall()
    out = []
    for r in reversed(found):
        item = dict(r)
        try:
            item["refs"] = json.loads(item["refs"]) if item["refs"] else None
        except ValueError:
            pass
        out.append(item)
    return out


_CARRIED = re.compile(r"(?:started|finished) (\w+) #\d+")


def shown_source(item):
    """Who an entry shows as: its source, but an approved action's start and end (stored under whoever proposed it) as
    who carries it out (actions.carried_by: the owner's approval, or the task runner)."""
    got = _CARRIED.match(str(item["text"] or "")) if item["kind"] == "approval" else None
    if got is None:
        return item["source"]
    import lucytop.plane.actions as lucy_actions
    return {lucy_actions.OWNER_SOURCE: "user"}.get(lucy_actions.carried_by(got.group(1)), "task")


def format_timeline(items, now):
    """One line per entry ("14:02:11  lazy         request   is docker running"), a separator before each episode."""
    lines, current, today = [], object(), time.localtime(now)[:3]
    for item in items:
        if item["episode"] != current:
            current = item["episode"]
            lines += ([""] if lines else [])+[f"── episode {current or '-'} ──"]
        moment = time.localtime(item["at"])
        stamp = time.strftime("%H:%M:%S" if moment[:3] == today else "%m-%d %H:%M:%S", moment)
        text = " ".join(str(item["text"] or "").split("\n"))
        lines.append(f"{stamp}  {shown_source(item):<12} {item['kind']:<9} {text}")
    return lines


def add_flags(parser):
    parser.add_argument("--journal", action="store_true", help="Print the activity journal (with --since, --source, --episode) and exit")
    parser.add_argument("--source", choices=SOURCES, help="With --journal: only this source")
    parser.add_argument("--episode", metavar="ID", help="With --journal: only this episode")


def wanted(args):
    return bool(getattr(args, "journal", False))


def run_cli(args, out=None):
    """Print the timeline for --journal. Read-only: it never creates the store."""
    import lucytop.plane.readers as lucy_plane
    out = out or sys.stdout
    say = lambda text: print(text, file=out)
    now = time.time()
    try:
        since = lucy_plane.parse_since(args.since, now)
    except ValueError as exc:
        say(str(exc))
        return 2
    if not lucy_store.path().exists():
        say("No LucyTop store yet. Start LucyTop (or run --collector once) so the journal can be recorded.")
        return 1
    try:
        lines = format_timeline(timeline(since, source=args.source, episode=args.episode), now)
    except (sqlite3.Error, OSError) as exc:
        say(f"Cannot read the LucyTop store: {lucy_store.mask(str(exc))}")
        return 1
    for line in lines or [f"No journal entries since {time.strftime('%Y-%m-%d %H:%M', time.localtime(since))}."]:
        say(line)
    return 0
