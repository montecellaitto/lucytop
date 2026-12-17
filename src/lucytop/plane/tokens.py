"""Tokens per day (design 43 Phase 2, cost): lucytop.py --tokens [--days N], read-only. One row per local day and source:
background calls by task name (llm_calls joined to tasks; a call with no task by its role), Lucy and Luke (their turns
in the journal). Counts are measured where they were reported: llm_calls tokens_in/out/cache_read from the provider
adapter, and for Lucy and Luke the usage Claude Code wrote in the turn's transcript, read by the Stop hook into the
reply row's refs (lucy/panes.py turn_usage). Elsewhere they are estimated: bytes (llm_calls) or the journaled prompt and
reply text (cut at journal.entry_chars: a lower bound) divided by llm.token_estimate characters per token, and the row
says so in its basis column (measured, estimate or mixed)."""
import json
import sqlite3
import sys
import time
from contextlib import closing

import lucytop.core.config as lucy_config
import lucytop.storage.db as lucy_db
import lucytop.plane.store as lucy_store

COUNTED = ("ok", "failed", "timeout", "cancelled")   # outcomes that reached a provider (paused, refused, gate skips did not)
VOICES = {"C": "Lucy", "CC": "Luke"}                  # lucy/panes.py LUCY and CONTROL


def _cpt():
    try:
        return max(1.0, float(lucy_config.get("llm.token_estimate", 4)))
    except (TypeError, ValueError):
        return 4.0


def _day(at):
    return time.strftime("%Y-%m-%d", time.localtime(at))


def _cell(out, day, source):
    return out.setdefault((day, source), {"day": day, "source": source, "calls": 0, "in": 0, "out": 0, "cache_read": 0,
                                          "measured": 0, "estimated": 0})


def _background(db, since, cpt, out):
    names = {}
    try:
        names = dict(db.execute("SELECT id, name FROM tasks").fetchall())
    except sqlite3.Error:
        pass
    rows = db.execute(f"SELECT at, role, task, in_bytes, out_bytes, tokens_in, tokens_out, tokens_cache_read FROM llm_calls "
                      f"WHERE at>=? AND outcome IN ({','.join('?'*len(COUNTED))})", (since, *COUNTED)).fetchall()
    for at, role, task, inb, outb, tin, tout, tcache in rows:
        source = names.get(task) or ("task" if task and role == "task" else f"({role or 'other'})")
        c = _cell(out, _day(at), source)
        c["calls"] += 1
        if tin is not None or tout is not None:
            c["in"] += int(tin or 0)
            c["out"] += int(tout or 0)
            c["cache_read"] += int(tcache or 0)
            c["measured"] += 1
        else:
            c["in"] += round((inb or 0)/cpt)
            c["out"] += round((outb or 0)/cpt)
            c["estimated"] += 1


def _voices(db, since, cpt, out):
    """Lucy's and Luke's turns: each reply row ends a turn; its tokens from refs when the hook read them, else the
    turn's request and reply text over cpt."""
    rows = db.execute("SELECT at, kind, episode, text, refs FROM journal WHERE source='lucy-claude' AND kind IN "
                      "('request','reply') AND at>=? ORDER BY at, id", (since,)).fetchall()
    asked = {}
    for at, kind, episode, text, refs in rows:
        try:
            refs = json.loads(refs) if refs else {}
        except ValueError:
            refs = {}
        voice = VOICES.get(refs.get("pane")) if isinstance(refs, dict) else None
        if voice is None:
            continue
        if kind == "request":
            asked[episode] = asked.get(episode, 0)+len(text or "")
            continue
        c = _cell(out, _day(at), voice)
        c["calls"] += 1
        used = refs.get("tokens")
        if isinstance(used, dict) and not used.get("partial"):
            c["in"] += int(used.get("in") or 0)
            c["out"] += int(used.get("out") or 0)
            c["cache_read"] += int(used.get("cache_read") or 0)
            c["measured"] += 1
        else:
            c["in"] += round(asked.pop(episode, 0)/cpt)
            c["out"] += round(len(text or "")/cpt)
            c["estimated"] += 1


def measure(db, days, now=None):
    """[{day, source, calls, in, out, cache_read, basis}] for the last days local days (today included), day then
    source order."""
    now = time.time() if now is None else now
    start = time.localtime(now)
    since = time.mktime((start.tm_year, start.tm_mon, start.tm_mday-(max(1, int(days))-1), 0, 0, 0, 0, 0, -1))
    out, cpt = {}, _cpt()
    _background(db, since, cpt, out)
    _voices(db, since, cpt, out)
    rows = []
    for key in sorted(out):
        c = out[key]
        basis = "measured" if not c["estimated"] else "estimate" if not c["measured"] else "mixed"
        rows.append({k: c[k] for k in ("day", "source", "calls", "in", "out", "cache_read")} | {"basis": basis})
    return rows


def format_rows(rows):
    head = f"{'day':<10}  {'source':<22} {'calls':>6} {'tokens in':>11} {'out':>9} {'cache read':>11}  basis"
    lines = [head]
    for r in rows:
        lines.append(f"{r['day']:<10}  {r['source'][:22]:<22} {r['calls']:>6} {r['in']:>11} {r['out']:>9} "
                     f"{r['cache_read']:>11}  {r['basis']}")
    return lines


def _read_only(file):
    if file.is_symlink() or not file.is_file():
        return None
    return lucy_db.connect(file, "state", "ro", 2)


def add_flags(parser):
    parser.add_argument("--tokens", action="store_true", help="Print tokens per day by source (background tasks, Lucy, Luke) and exit; read-only")
    parser.add_argument("--days", type=int, metavar="N", help="With --tokens: this many days (default soak.tokens_days)")


def wanted(args):
    return bool(getattr(args, "tokens", False))


def run_cli(args, out=None):
    out = out or sys.stdout
    say = lambda text: print(text, file=out)
    days = args.days or int(lucy_config.get("soak.tokens_days"))
    db = _read_only(lucy_store.path())
    if db is None:
        say("No LucyTop store yet: nothing measured.")
        return 1
    try:
        with closing(db):
            rows = measure(db, days)
    except sqlite3.Error as exc:
        say(f"Cannot read the LucyTop store: {lucy_store.mask_text(str(exc))[0]}")
        return 1
    for line in format_rows(rows) if rows else [f"No model calls or voice turns in the last {days} day(s)."]:
        say(line)
    say(f"estimate: {_cpt():g} characters per token (llm.token_estimate); Lucy/Luke measured from Claude Code's "
        "transcript usage read by the turn hook, else estimated from the journaled text (a lower bound)")
    return 0
