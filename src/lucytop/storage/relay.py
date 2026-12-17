"""The outbox relay (60 §3.6 item 3). plane/store.publish writes an event into the store's events table in the same
transaction as the act it tells of; step() copies the durable ones onto the log, in order.

The copies and the cursor (which outbox id is through) are one transaction of the log, so a crash anywhere neither loses
nor doubles a row, and any process may run it: two at once wait for each other on the log's lock. Before the cursor moves,
the store's own rows are on disk: after a power cut the store never gives an id again that the log has passed."""
import json
import uuid
from pathlib import Path

import lucytop.plane.store as lucy_store
import lucytop.storage.log as lucy_log
import lucytop.storage.message as lucy_message

STORE = "store.id"   # meta: which store this is; a restored one gets a new name (storage/backup.py)
BATCH = 500


def log_of(db):
    """The log beside a store."""
    return lucy_log.Log(Path(db.execute("PRAGMA database_list").fetchone()[2]).parent)


def store_id(db):
    got = lucy_store._get_meta(db, STORE)
    if not got:
        with db:
            db.execute("INSERT OR IGNORE INTO meta VALUES(?,?)", (STORE, json.dumps(uuid.uuid4().hex)))
        db.durable()
        got = lucy_store._get_meta(db, STORE)
    return got


def _rows(db, after):
    return db.execute("SELECT id, at, topic, source, payload, envelope FROM events WHERE id>? ORDER BY id LIMIT ?", (after, BATCH)).fetchall()


def step(db, log=None, whole=False):
    """Move up to BATCH outbox rows on; how many the cursor passed. Live rows alone don't move it until there are BATCH of
    them, or whole: there is nothing to keep, so nothing is written. db has no transaction open."""
    log, store = log or log_of(db), store_id(db)
    at = log.cursor(store)
    rows = db.execute("SELECT id, at, topic FROM events WHERE id>? ORDER BY id LIMIT ?", (at[1] if at else 0, BATCH)).fetchall()
    if at and at[1] > (rows[-1][0] if rows else db.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]):
        return _rewound(db, log)
    if not rows or not (whole or len(rows) == BATCH or any(lucy_log.durable(r[2]) for r in rows)):
        return 0
    with log.writing() as out:
        got = out.execute("SELECT first, last FROM relayed WHERE store=?", (store,)).fetchone()
        first, last = got or (rows[0][0], rows[0][0]-1)
        rows = _rows(db, last)   # again, inside the lock: another process may have moved some
        db.durable()             # they are on disk before the log says they are through
        for id, when, topic, source, payload, envelope in rows:
            if lucy_log.durable(topic):
                body, (_, given) = _body(payload), lucy_message.of(topic, source, lucy_message.decode(envelope))
                for name in ("cause", "prev"):
                    given[name] = _on_log(log, out, store, given.get(name), id)
                thread = body.get("thread") if isinstance(body, dict) else None
                if isinstance(thread, dict) and thread.get("id"):   # the conversation an owner's or a voice's line is filed in
                    given["conversation"] = str(thread["id"])
                log.put(out, when, topic, text=json.dumps(body, ensure_ascii=False), outbox=lucy_log.key(store, id),
                        refs=[tuple(r) if isinstance(r, list) else r for r in given.pop("refs", ())], **given)
        if rows:
            out.execute("INSERT OR REPLACE INTO relayed VALUES(?,?,?)", (store, first, rows[-1][0]))
    return len(rows)


def _on_log(log, out, store, name, before):
    """The log's id for a cause: "#<id>" is one, a number is this store's outbox row. None when it isn't there (forgotten, or
    not older than its effect)."""
    if isinstance(name, str):
        id = int(name[1:]) if name[1:].isdigit() else 0
        return id if 0 < id <= log._last(out) else None
    if not isinstance(name, int) or not 0 < name < before:
        return None
    return log.at(store, name, out)


def _body(payload):
    try:
        return json.loads(payload)
    except (TypeError, ValueError):
        return payload


def _rewound(db, log):
    """The store is behind its own cursor: an older copy was put in its place, so its next ids are not the ones the log
    has. It goes on as a new store; what it holds is on the log already."""
    top, name = db.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0], uuid.uuid4().hex
    adopt(log, name, top)
    with db:
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (STORE, json.dumps(name)))
    db.durable()
    return 0


def adopt(log, name, last):
    """A store under a new name whose rows up to last are through."""
    with log.writing() as out:
        out.execute("INSERT OR REPLACE INTO relayed VALUES(?,?,?)", (name, last+1, last))


def drain(db, log=None, whole=False):
    """step() until nothing is left; the outbox id everything is through to."""
    log = log or log_of(db)
    while step(db, log, whole) == BATCH:
        pass
    return passed(db, log)


def passed(db, log=None):
    got = (log or log_of(db)).cursor(store_id(db))
    return got[1] if got else 0
