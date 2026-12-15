"""The explainer (plan 46 T4; design 45 §3, 45a §5 step 7): every self-tuning outcome is said in one plain sentence, in
one place. selfmod.py hands it the outcome's kind and its facts; the wording lives in config (narratives
`selfmod.explain.<kind>`, config/data/narratives.yaml), never here.

- KINDS: applied, rejected (a replay found no better step), rolled_back, over (a watch ended), owner_changed (the owner
  moved the value since: their value stands), unknown (the signal cannot be read while watching) and skipped (nothing
  tried, said once per reason). Each sentence says what changed (old -> new), why, and what to watch.
- record(db, name, kind, facts, version) writes it inside the caller's transaction, so it lands with the change or not
  at all: one line in the librarian's stream (the third stream of plan 44: a journal row, source librarian, kind
  finding, refs {voice: librarian, monologue: stream, selfmod, outcome, version}, and the `stream.librarian` bus act),
  plus the `selfmod.explained` bus act {selfmod, outcome, version, text}. Only the librarian writes its stream: inside
  a voice's pane (LUCY_PANE) it is refused.
- journal(db) appends the explained rows not yet there to Stacks `journals/librarian.md` (author librarian, a dated
  heading per entry marked with its row id, append-only: the page's old body is kept byte for byte and the new entries
  go after it; an entry already there is never written twice), at most `selfmod.explain.journal_batch` a call, from a
  cursor in state meta. Rows the store pruned first (journal.days; the cap wins) are counted from each row's serial
  (state meta explain.written) and said in one entry. It runs after the transaction (a Stacks write
  takes its own lock and commit), from the dream step. Stacks is plan 42's (`knowledge.stacks`); until it is on this
  branch the call does nothing and says so once, and the cursor stays, so nothing explained is lost.
Everything written is masked."""
import importlib
import os
import re
import time

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store

KINDS = ("applied", "rejected", "rolled_back", "over", "owner_changed", "unknown", "skipped")
SOURCE = "selfmod.explain."              # + kind: the narratives source of each sentence
LIBRARIAN = "librarian"                  # the librarian's own stream, and its only writer
STREAM = "stream"                        # refs monologue of a stream line (knowledge/monologue.py STREAM)
TOPIC = "selfmod.explained"
JOURNAL = "journals/librarian.md"        # the librarian's journal in Stacks
CURSOR = "explain.journal"               # state meta {id, serial, at}: the newest explained row already in the Stacks journal
WRITTEN = "explain.written"              # state meta: explanations recorded so far (each row's refs serial; never pruned)
STACKS = "lucytop.knowledge.stacks"
_absent = []                             # said once: Stacks is not here yet (True), and each write refusal


class Refused(PermissionError):
    """A write to the librarian's stream from anyone but the librarian."""


def _term(value):
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, (list, tuple)):
        return "; ".join(_term(v) for v in value)
    return value


def sentence(kind, name, facts=None, version=None) -> str:
    """The one sentence of an outcome (narratives selfmod.explain.<kind>), masked. ValueError for an unknown kind."""
    import lucytop.knowledge.grammar as lucy_grammar
    if kind not in KINDS:
        raise ValueError(f"unknown outcome {kind!r} (one of {', '.join(KINDS)})")
    record = {k: _term(v) for k, v in {**(facts or {}), "name": name, "version": version}.items() if v not in (None, "")}
    return lucy_store.mask_text(lucy_grammar.say(SOURCE+kind, record))[0]


def record(db, name, kind, facts=None, version=None, now=None) -> str:
    """The outcome explained, in db's open transaction (see the module doc): the stream line and the bus acts. Returns
    the sentence."""
    import lucytop.plane.journal as lucy_journal
    if os.environ.get("LUCY_PANE"):
        raise Refused("only the librarian writes the librarian's stream")
    text = sentence(kind, name, facts, version)
    now = time.time() if now is None else float(now)
    import lucytop.knowledge.trial as lucy_trial
    tag = {"selfmod": name, "outcome": kind, **({"version": int(version)} if version is not None else {})}
    serial = int(lucy_trial._meta(db, WRITTEN, 0) or 0)+1   # in the transaction: counts what pruning may take later
    refs = {"voice": LIBRARIAN, "monologue": STREAM, **tag, "serial": serial}
    entry = lucy_journal.record_now(db, LIBRARIAN, "finding", text, refs=refs, at=now)
    if entry is not None:
        lucy_trial._put(db, WRITTEN, serial)
    lucy_store.publish(db, f"{STREAM}.{LIBRARIAN}", LIBRARIAN, {**refs, "text": text, "journal": entry}, commit=False)
    lucy_store.publish(db, TOPIC, LIBRARIAN, {**tag, "text": text}, commit=False)
    return text


def stacks():
    """Plan 42's Stacks module, or None while it is not on this branch."""
    try:
        return importlib.import_module(STACKS)
    except ModuleNotFoundError:
        return None


MARK = re.compile(r"<!-- e:([\w:-]+) -->")   # each entry's mark on its heading: its journal row id (or pruned:A-B)


def _when(at):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(at)))


def _entry(mark, at, title, text):
    return lucy_store.mask_text(f"## {_when(at)}, {title} <!-- e:{mark} -->\n\n{' '.join(str(text).split())}\n")[0]


def journal(db=None, now=None) -> int:
    """Append the explained rows newer than the cursor to Stacks journals/librarian.md (see the module doc). Returns
    the entries appended; 0 when there are none, Stacks is absent (said once) or the write is refused (tried again
    next time). Idempotent: an entry whose mark (its row id) the page already holds is not written again. The store
    prunes old journal rows (journal.days, its cap wins); explanations pruned before they reached the page are counted
    from their serial numbers and said in one honest entry (narratives selfmod.explain.pruned)."""
    import json
    import lucytop.knowledge.grammar as lucy_grammar
    import lucytop.knowledge.trial as lucy_trial
    if db is None:
        with lucy_store.connect() as own:
            return journal(own, now)
    mod = stacks()
    if mod is None:
        if True not in _absent:
            _absent.append(True)
            lucy_config.warn("explainer: Stacks (knowledge.stacks) is not here yet; journals/librarian.md is not written")
        return 0
    now = time.time() if now is None else float(now)
    cur = lucy_trial._meta(db, CURSOR, {})
    cur = cur if isinstance(cur, dict) else {"id": int(cur or 0)}
    after, last, since = int(cur.get("id") or 0), int(cur.get("serial") or 0), cur.get("at")
    rows = [(r[0], r[1], r[2], json.loads(r[3])) for r in db.execute(
        "SELECT id, at, text, refs FROM journal WHERE source=? AND kind='finding' AND id>? AND json_valid(refs) AND "
        "json_extract(refs, '$.selfmod') IS NOT NULL ORDER BY id LIMIT ?",
        (LIBRARIAN, after, int(lucy_config.number("selfmod.explain.journal_batch", 20))))]
    serials = [int(r[3]["serial"]) for r in rows if isinstance(r[3].get("serial"), int)]
    total = int(lucy_trial._meta(db, WRITTEN, 0) or 0)
    upto = serials[0]-1 if serials else (total if not rows else last)   # serials before the oldest row still here
    planned = []
    if upto > last:   # pruned before they reached the page
        first = next((r[1] for r in rows if isinstance(r[3].get("serial"), int)), now)
        text = lucy_grammar.say("selfmod.explain.pruned", {"count": upto-last, "from": _when(since) if since else "the start",
                                                           "to": _when(first)})
        planned.append((f"pruned:{last+1}-{upto}", first, "pruned explanations", text))
    planned += [(str(r[0]), r[1], f"{r[3].get('selfmod', '?')} ({r[3].get('outcome', '?')})", r[2]) for r in rows]
    if not planned:
        return 0
    done = {"id": rows[-1][0] if rows else after, "serial": max([last, upto, *serials]),
            "at": rows[-1][1] if rows else since}
    try:
        try:
            page = mod.read(JOURNAL)
            old, base, meta = page.body, page.sha, {}
        except FileNotFoundError:
            old, base, meta = "", "", {"title": "Librarian"}
        there = set(MARK.findall(old))
        new = [_entry(*p) for p in planned if p[0] not in there]   # a crash after the write never duplicates
        if new:
            body = old+("" if not old or old.endswith("\n") else "\n")+("\n" if old else "")+"\n".join(new)
            mod.write(JOURNAL, body, meta, author=LIBRARIAN, base=base,
                      why=f"librarian journal: {len(new)} self-tuning explanation{'' if len(new) == 1 else 's'}")
    except (ValueError, OSError) as exc:   # stale, refused, locked: the cursor stays, the next call tries again
        said = f"explainer: journals/librarian.md not written: {lucy_store.mask_text(str(exc))[0][:200]}"
        if said not in _absent:   # each reason said once (git missing would repeat on every call)
            _absent.append(said)
            lucy_config.warn(said)
        return 0
    with db:
        lucy_trial._put(db, CURSOR, done)
    return len(new)
