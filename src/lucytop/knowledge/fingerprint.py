"""Seen once, known. Guard a file before checking metadata, including on a cache hit."""
import hashlib
import os
import time

from lucytop.knowledge import guard, library
from lucytop.plane import store
from lucytop.storage import relay


def stamp(path):
    s = os.stat(guard.checked_path(path))
    return f"{s.st_dev}.{s.st_ino}.{s.st_size}.{s.st_mtime_ns}.{s.st_ctime_ns}"


def cached(db, path):
    try:
        fp = stamp(path)
        return db.execute("SELECT summary,bus_id FROM fingerprints WHERE key=? AND fp=?", ("path:"+path, fp)).fetchone()
    except (OSError, guard.Refused):
        return None


def look(db, state, path):
    if store.mask_text(path)[0] != path:
        return None
    try:
        fp = stamp(path)
        key = "path:"+path
        hit = db.execute("SELECT summary FROM fingerprints WHERE key=? AND fp=?", (key, fp)).fetchone()
        if hit:
            with library.write(db):
                library.set_meta(db, "looks_saved", str(int(library.meta(db, "looks_saved") or 0)+1))
            return hit[0]
        raw = guard.read(path)
        if stamp(path) != fp or b"\0" in raw[:8192]:
            return None
        text = guard.clean(raw.decode("utf-8"))
    except (guard.Refused, OSError, UnicodeDecodeError):
        return None
    if not text.strip():
        return None
    digest = hashlib.sha256(raw).hexdigest()
    with state:
        cause = store.publish(state, "exec.out", "librarian", {"action": "read", "ok": True, "source": key},
                              src="librarian:recall", local_only=True, commit=False)
        event = store.publish(state, "app.in", "tools", {"app": "file", "ref": key, "fp": digest, "bytes": len(raw)},
                              src="tools:file", cause=cause, local_only=True, commit=False)
    log = relay.log_of(state)
    relay.drain(state, log)
    bus = log.at(relay.store_id(state), event)
    if bus:
        with library.write(db):
            db.execute("INSERT OR REPLACE INTO fingerprints(key,fp,summary,item,bus_id,seen_at) VALUES(?,?,?,?,?,?)",
                       (key, fp, text, digest, bus, time.time()))
    return text
