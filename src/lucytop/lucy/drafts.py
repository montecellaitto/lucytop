"""Drafts: changes Lucy proposes (propose()) that apply only when the owner approves them in Decisions (F8, section 0).
A draft is <data folder>/drafts/<id>.md: front matter (id, kind, target, why, base_hash, created, source), then the
proposed text. It is validated when made, with the checks the apply path uses, and applied only through
lucy_settings (versioned, undoable) and only while its target still has the text it was drafted against.
Kind "stack" (plan 42 T5): target a Stacks page (kind/slug), text its whole proposed body; the owner-only route for
instructions/, fixed text and owner pages. Approved, it is written by knowledge/stacks.py with author owner."""
import difflib
import hashlib
import os
import re
import secrets
import time
from pathlib import Path
from typing import NamedTuple

import yaml

import lucytop.core.config as lucy_config
import lucytop.lucy.settings as lucy_settings
import lucytop.plane.store as lucy_store
import lucytop.plane.summary as lucy_summary
import lucytop.storage.message as lucy_message

KINDS = ("prompt", "setting", "file", "spec", "stack")
CHANGED = "Changed since this draft — ask Lucy again"
_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")


class Draft(NamedTuple):
    id: str
    kind: str
    target: str
    why: str
    base_hash: str
    created: float
    text: str
    path: str


def folder(*parts):
    return lucy_config.data_dir().joinpath("drafts", *parts)


def _stack_path(target):
    """A stack draft's page (kind/slug.md), confined as every Stacks write is; never an archived page."""
    import lucytop.knowledge.stacks as lucy_stacks
    try:
        ref = lucy_stacks.ref(target)
    except lucy_stacks.Refused as exc:
        raise ValueError(str(exc)) from None
    if ref.startswith(lucy_stacks.ARCHIVE+"/"):
        raise ValueError("archived pages are read-only")
    return ref+".md"


def _text(kind, target):
    """The target's current text: lucy_settings.target_text, or a Stacks page's body ("" while it does not exist)."""
    if kind != "stack":
        return lucy_settings.target_text(kind, target)
    import lucytop.knowledge.stacks as lucy_stacks
    try:
        return lucy_stacks.read(_stack_path(target)).body
    except FileNotFoundError:
        return ""
    except lucy_stacks.Refused as exc:
        raise ValueError(str(exc)) from None


STACK_DRAFT_FIELDS = ("title", "members")   # front matter a stack draft's text may carry (a proposed set, plan 42 T9)


def stack_facts(draft):
    """(fixed blocks, members) a stack draft's approval records as the owner's facts (written by the owner's door)."""
    import lucytop.knowledge.stacks as lucy_stacks
    meta, body = _stack_text(draft.text)
    members = meta.get("members") if isinstance(meta.get("members"), list) else []
    return len(lucy_stacks.fixed_spans(body)), len([m for m in members if isinstance(m, str)])


def _stack_text(text):
    """(front matter, body) of a stack draft's text: a leading --- block sets only STACK_DRAFT_FIELDS (a proposed
    set's title and members); any other text is the whole body."""
    import lucytop.knowledge.stacks as lucy_stacks
    if not text.startswith("---\n"):
        return {}, text
    try:
        meta, body = lucy_stacks.parse(text)
    except lucy_stacks.Refused:
        return {}, text
    return {k: meta[k] for k in STACK_DRAFT_FIELDS if k in meta}, body


def _hash(kind, target):
    return hashlib.sha256(_text(kind, target).encode("utf-8")).hexdigest()


def _check(kind, target, text):
    """The apply path's own validation, writing nothing. Raises ValueError with the reason."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if not isinstance(target, str) or not target:
        raise ValueError("target is required")
    if kind == "stack":
        import lucytop.knowledge.stacks as lucy_stacks
        _stack_path(target)
        refused = lucy_stacks.log_like(text)
        if refused:
            raise ValueError(refused)
        return
    if kind == "prompt":
        import lucytop.knowledge.selfmod as lucy_selfmod
        from lucytop.knowledge import self as identity
        if target in identity.HYPER:
            raise ValueError("only the owner changes a hyper prompt")
        if target in lucy_selfmod.OWNER_PROMPTS:
            raise ValueError(f"{target} holds the Laws of LucyTop: only the owner changes them (Law 8), in Control")
        lucy_settings.check_prompt(target, text)
    elif kind == "setting":
        lucy_settings.check_value(target, text)
    elif kind == "spec":
        lucy_settings.check_spec(target, text)
    else:
        lucy_settings.check_file(target, text)
    lucy_settings.check_owner_only(kind, target, text)   # plan 42: initiative.* and stacks.* are never drafted


def _no_new_secret(kind, target, text):
    """Refuse text that brings in what looks like a secret the target's current text does not already hold."""
    if lucy_store.mask_text(text)[1] and not lucy_store.mask_text(_text(kind, target))[1]:
        raise ValueError("draft contains what looks like a secret; propose it without the secret")


def _open_count():
    return sum(1 for _ in folder().glob("*.md")) if folder().exists() else 0


def _prune():
    cutoff = time.time() - float(lucy_config.get("meta.keep_days"))*86400
    for sub in ("applied", "rejected"):
        for path in folder(sub).glob("*.md") if folder(sub).exists() else ():
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                pass


def _journal(text, topic, payload, by):
    with lucy_store.connect() as db:
        with db:
            lucy_settings.journal(db, text, kind="action")
        lucy_store.publish(db, topic, "control", payload, src=lucy_message.speaker(by, "drafts"), item=f"draft:{payload['id']}")


def create(kind, target, text, why, source="lucy-control", run=None):
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError("text must be plain text")
    most = int(lucy_config.get("meta.draft_bytes"))
    if len(text.encode("utf-8")) > most:
        raise ValueError(f"draft is larger than meta.draft_bytes ({most} bytes)")
    why = " ".join(str(why or "").split())[:300]
    if not why:
        raise ValueError("why is required: one line on what the change is for")
    _check(kind, target, text)
    _no_new_secret(kind, target, text)
    _prune()
    if _open_count() >= int(lucy_config.get("meta.max_open")):
        raise ValueError(f"too many open drafts (meta.max_open {lucy_config.get('meta.max_open')}); apply or reject some first")
    now = time.time()
    draft_id = f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}-{secrets.token_hex(3)}"
    path = folder(f"{draft_id}.md")
    meta = {"id": draft_id, "kind": kind, "target": target, "why": lucy_store.mask(why), "base_hash": _hash(kind, target),
            "created": now, "source": str(source)}
    lucy_config.write_private(path, "---\n"+yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)+"---\n"+text+"\n")
    try:
        _propose(meta, run)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    _journal(f"draft {kind} {target}: {meta['why']}", "draft.created", {"id": draft_id, "kind": kind, "target": target}, source)
    return _read(path)


def _propose(meta, run=None):
    """The draft's one action row (kind draft, target_base = its base hash), open as long as the draft is kept; run
    links a task's draft to the run that wrote it."""
    import lucytop.plane.actions as lucy_actions
    with lucy_store.connect() as db:
        lucy_actions.propose(db, "draft", f"{meta['kind']} {meta['target']}: {meta['why']}", "safe", meta["source"],
                             {"draft": meta["id"], "kind": meta["kind"], "target": meta["target"],
                              **({"run": run} if run is not None else {})},
                             target_base=meta["base_hash"], ttl=float(lucy_config.get("meta.keep_days"))*86400)


def _action(db, draft_id):
    """The open action of a draft, or None (a draft made before actions, or one whose action closed)."""
    import lucytop.plane.actions as lucy_actions
    row = db.execute("SELECT id FROM actions WHERE kind='draft' AND state IN ('proposed','approved') "
                     "AND json_extract(payload,'$.draft')=? ORDER BY id DESC LIMIT 1", (draft_id,)).fetchone()
    return None if row is None else lucy_actions.get(db, row[0])


def _read(path):
    meta, text = lucy_config.read_prompt_file(path)
    if not _ID.fullmatch(str(meta["id"])) or str(meta["id"]) != os.path.basename(str(path))[:-3]:
        raise ValueError(f"draft id {meta['id']!r} does not match its file {os.path.basename(str(path))}")
    return Draft(str(meta["id"]), str(meta["kind"]), str(meta["target"]), str(meta.get("why") or ""), str(meta["base_hash"]),
                 float(meta["created"]), text, str(path))


def list_drafts():
    """Open drafts, newest first. An unreadable draft file is skipped with a warning."""
    out = []
    for path in folder().glob("*.md") if folder().exists() else ():
        try:
            out.append(_read(path))
        except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
            lucy_config.warn(f"ignoring draft {path}: {exc!r}"[:300])
    return sorted(out, key=lambda d: (d.created, d.id), reverse=True)


def load(draft_id):
    if not isinstance(draft_id, str) or not _ID.fullmatch(draft_id):
        raise ValueError(f"bad draft id: {draft_id!r}")
    path = folder(f"{draft_id}.md")
    if not path.exists():
        raise ValueError(f"no open draft {draft_id}")
    try:
        return _read(path)
    except (KeyError, TypeError) as exc:
        raise ValueError(f"draft {draft_id} is unreadable: {exc!r}") from None


NO_NEWLINE = "\\ No newline at end of file"


def diff(draft):
    """Unified diff of the target's current effective text against the draft."""
    try:
        current = _text(draft.kind, draft.target)
    except (OSError, ValueError):
        current = ""
    # As diff -u does: a last line with no newline gets its own note, so it never runs into the next line and a
    # change of the final newline alone still shows.
    out = []
    for line in difflib.unified_diff(current.splitlines(keepends=True), draft.text.splitlines(keepends=True),
                                     f"{draft.target} (current)", f"{draft.target} (draft {draft.id})"):
        out.append(line if line.endswith("\n") else f"{line}\n{NO_NEWLINE}\n")
    return "".join(out).rstrip("\n")


def _move(path, sub):
    dest = folder(sub, os.path.basename(path))
    lucy_config.private_folder(dest.parent)
    os.replace(path, dest)
    os.utime(dest)  # keep_days counts from the decision
    return dest


def _decide(draft_id, verb, by):
    """apply/reject through the draft's open action (actions.decide), else directly."""
    import lucytop.plane.actions as lucy_actions
    load(draft_id)
    with lucy_store.connect() as db:
        a = _action(db, draft_id)
        if a is not None:
            return lucy_actions.decide(db, a.id, verb, by)
    return carry(draft_id, verb, by)


def apply(draft_id, by="control"):
    return _decide(draft_id, "approve", by)


def reject(draft_id, by="control"):
    return _decide(draft_id, "reject", by)


def carry(draft_id, verb, by="control"):
    """The apply ("apply") or reject ("reject") itself; actions.decide calls it once the draft's action is decided, by
    the door that decided it (control, lazy or cli: journaled as is)."""
    return _apply(draft_id, by) if verb == "apply" else _reject(draft_id, by)


def _apply(draft_id, by="control"):
    draft = load(draft_id)
    if draft.kind == "stack" and by not in STACK_DOORS:
        raise ValueError(f"approve stack drafts in Lucy Control (F8), not {by!r}")
    if _hash(draft.kind, draft.target) != draft.base_hash:
        raise ValueError(CHANGED)
    _no_new_secret(draft.kind, draft.target, draft.text)  # the draft file may have been edited since
    try:   # who filed it: a librarian stack_merge folds a page, put away once the merge is written
        source = str(lucy_config.read_prompt_file(draft.path)[0].get("source") or "")
    except (OSError, ValueError, KeyError, TypeError):
        source = ""
    folds = []
    try:
        claimed = _move(draft.path, "applied")  # one apply only, even if two race
    except FileNotFoundError:
        raise ValueError(f"no open draft {draft_id}") from None
    try:
        if draft.kind == "prompt":
            lucy_settings.set_prompt(draft.target, draft.text)
        elif draft.kind == "setting":
            lucy_settings.set_value(draft.target, draft.text)
        elif draft.kind == "file":
            lucy_settings.set_file(draft.target, draft.text)
        elif draft.kind == "spec":
            lucy_settings.check_spec(draft.target, draft.text)
            lucy_summary.save_spec(draft.text)
        elif draft.kind == "stack":   # the owner's approval: written as the owner (plan 42 safety amendment rule 2)
            import lucytop.knowledge.stacks as lucy_stacks
            try:
                meta, body = _stack_text(draft.text)
                lucy_stacks.write(_stack_path(draft.target), body, meta, author=lucy_stacks.OWNER,
                                  why=f"approved draft {draft.id}: {draft.why}", door=_write_door(by))
            except lucy_stacks.Refused as exc:
                raise ValueError(str(exc)) from None
            folds.append(source == "librarian")
        else:
            raise ValueError(f"unknown kind: {draft.kind!r}")
    except BaseException:
        os.replace(claimed, draft.path)
        raise
    _journal(f"draft applied {draft.kind} {draft.target}: {draft.why}", "draft.applied",
             {"id": draft.id, "kind": draft.kind, "target": draft.target, "door": by}, by)
    said = f"Applied draft {draft.id}: {draft.kind} {draft.target}"
    if folds and folds[0]:
        said += _archive_folded(draft, by)
    return said


STACK_DOORS = ("control", "lazy", "cli", "owner")   # the owner's doors a stack draft is approved at (never lucy-prompt)


def _write_door(by):
    """The stacks.write door for an approval at by: an owner door as is; the Lazy Terminal is the owner's ("owner")."""
    import lucytop.knowledge.selfmod as lucy_selfmod
    return by if by in lucy_selfmod.OWNER_DOORS else "owner"


def _archive_folded(draft, by="control"):
    """An approved stack_merge (the librarian's draft): the folded page is archived as the owner's (T9 carry). The merge
    is written already: a failure here is said, never undone."""
    import lucytop.knowledge.stacks as lucy_stacks
    import lucytop.knowledge.stacktidy as lucy_stacktidy
    target = _stack_path(draft.target)
    fold = lucy_stacktidy.folded(draft.why, target)
    if fold is None:
        return ""
    try:
        dest = lucy_stacktidy.archive_folded(fold, target, draft.id, by)
    except (OSError, lucy_stacks.Refused) as exc:
        return f"; {lucy_stacks.ref(fold)} was not archived: {exc}"
    return f"; archived {lucy_stacks.ref(fold)} (kept as {lucy_stacks.ref(dest)})"


def _reject(draft_id, by="control"):
    draft = load(draft_id)
    try:
        _move(draft.path, "rejected")
    except FileNotFoundError:
        raise ValueError(f"no open draft {draft_id}") from None
    _journal(f"draft rejected {draft.kind} {draft.target}: {draft.why}", "draft.rejected",
             {"id": draft.id, "kind": draft.kind, "target": draft.target}, by)
    return f"Rejected draft {draft.id}: {draft.kind} {draft.target}"


def changed(draft):
    """True when the draft's target no longer has the text the draft was made against (apply would refuse)."""
    try:
        return _hash(draft.kind, draft.target) != draft.base_hash
    except (OSError, ValueError):
        return True


def decided(limit=10):
    """The last applied or rejected drafts, newest decision first: [(status, Draft, decided at)]."""
    found = []
    for sub in ("applied", "rejected"):
        for path in folder(sub).glob("*.md") if folder(sub).exists() else ():
            try:
                found.append((path.stat().st_mtime, sub, _read(path)))
            except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
                lucy_config.warn(f"ignoring draft {path}: {exc!r}"[:300])
    found.sort(key=lambda f: (f[0], f[2].created), reverse=True)
    return [(sub, draft, when) for when, sub, draft in found[:limit]]


def revise(draft_id, text):
    """The owner's edit of an open draft's proposed text: validated as create() does, written into the same draft
    (same id, why and base hash, so apply still refuses a target that changed). Raises ValueError when refused."""
    draft = load(draft_id)
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError("text must be plain text")
    if text.endswith("\n") and not draft.text.endswith("\n"):
        text = text[:-1]  # the newline an editor adds on save
    most = int(lucy_config.get("meta.draft_bytes"))
    if len(text.encode("utf-8")) > most:
        raise ValueError(f"draft is larger than meta.draft_bytes ({most} bytes)")
    meta = lucy_config.read_prompt_file(draft.path)[0]
    _check(draft.kind, draft.target, text)
    _no_new_secret(draft.kind, draft.target, text)
    if not os.path.exists(draft.path):  # applied or rejected while this edit was checked
        raise ValueError(f"no open draft {draft_id}")
    lucy_config.write_private(Path(draft.path), "---\n"+yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)+"---\n"+text+"\n")
    _journal(f"draft revised {draft.kind} {draft.target}: {draft.why}", "draft.revised",
             {"id": draft.id, "kind": draft.kind, "target": draft.target}, "control")
    return f"revised draft {draft.id}: {draft.kind} {draft.target}"
