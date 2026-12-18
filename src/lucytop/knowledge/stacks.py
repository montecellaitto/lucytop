"""Stacks (design 41, plan 42 T1): the voices' own library of Markdown pages, kept outside the mind and read and
written by the owner, Lucy, Luke and the librarian. One folder (stacks.folder, empty: <data folder>/stacks), one
subfolder per kind (stacks.kinds), one .md page per slug with YAML front matter, archive/<kind>/ for what is put away.

The boundaries here are in code (security list; pinned in tests/structure/security.json "knowledge.stacks"):
- AUTHORS: who a write is by (front matter created/updated {by, at}, and the commit's author).
- Confinement: page_path() and every read/write refuse "..", an absolute slug, a leading "-" or ".", an unknown kind,
  a symlink anywhere from the folder down, and a never-read place (knowledge/guard.py never(), on the folder and on
  the page's own path parts).
- Owner-only: a write into OWNER_KINDS (instructions/) by anyone but the owner is refused here (a voice proposes it
  instead, T5), and so is a non-owner write that sets, changes or removes an OWNER_FIELDS field (cloud: allowed, the
  per-page opt-in that sends a page's body to cloud voices).
- Mask first: body, every front-matter text and the commit message go through store.mask_text before anything
  reaches the disk; CAPS bounds the page size whatever config says.
- Nothing is deleted: archive() moves a page under archive/<kind>/; no code here unlinks inside the Stacks folder.
- Every change goes through commit() (plan 42 T2's knowledge/stackgit.py when it exists, else unversioned), under one
  file lock per Stacks folder with a bounded wait (stacks.lock_wait).
LOCAL_FENCE is the marker the gateway (T3) looks for: text carrying it never goes to a non-loopback route."""
import contextvars
import datetime as _dt
import errno
import fcntl
import hashlib
import json
import os
import re
import stat
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

import yaml

import lucytop.core.config as lucy_config
import lucytop.knowledge.guard as lucy_guard
import lucytop.plane.store as lucy_store

AUTHORS = ("owner", "lucy", "luke", "librarian")
OWNER = "owner"
OWNER_KINDS = ("instructions",)   # owner-only for writes: a voice or dreaming only proposes (a draft Decision, T5)
OWNER_FIELDS = ("cloud", "fixed")  # front-matter fields only an owner write may set, change or remove
CLOUD_ALLOWED = "allowed"         # cloud: allowed, the per-page opt-in (owner ruling Dec 14)
# Hard caps: config may lower these, never exceed them.
CAPS = MappingProxyType({"max_page_kb": 512, "writes_per_hour": 120, "git_timeout": 60, "lock_wait": 30})
FIELDS = ("id", "title", "kind", "tags", "links", "people", "project", "created", "updated", "confidence", "status", "cloud", "fixed", "members")
STATUSES = ("active", "done", "archived")
ARCHIVE = "archive"
MARKER = ".lucytop-stacks"        # a folder carrying it is LucyTop's Stacks (adoption, open ruling 7)
LOCAL_FENCE = "⟦lucytop:local-only⟧"   # ⟦lucytop:local-only⟧: never sent to a cloud model (T3's gateway)
LOCAL_FENCE_ASCII = "<<lucytop:local-only>>"   # the same mark in ASCII: survives any escaping (json.dumps defaults)
LOCAL_MARK = f"{LOCAL_FENCE} {LOCAL_FENCE_ASCII}"   # what producers write: both forms
_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")
_KIND = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_PART = 120                        # characters of one slug part
MEMBER = re.compile(r"(memory|stack|set):([A-Za-z0-9][\w:.-]{0,79})")   # a set's member: a memory, a page or a set, by id
SETS_DEPTH_FLOOR = 2              # stacks.sets.max_depth never below this (owner: "sets can be elements of sets")
SETS_DEPTH_CAP = 32               # nor above this
_LINK = re.compile(r"\[\[([^\[\]\n|]{1,300})(?:\|[^\[\]\n]*)?\]\]")


AUTONOMOUS = "autonomous"   # front matter the write sets itself (never a caller): true when the newest change was a
# voice's own, unasked (an initiative turn; plan 42 T6 carry): the page says "on her own". Any other write drops it.
_UNASKED = contextvars.ContextVar("stacks_unasked", default=False)


@contextmanager
def unasked():
    """Writes and archives made inside are a voice's own, unasked (lucy/mcp.py, in an initiative turn): each stamps
    autonomous: true into the page's front matter."""
    token = _UNASKED.set(True)
    try:
        yield
    finally:
        _UNASKED.reset(token)


def _stamp_unasked(meta):
    """meta with autonomous: true for an unasked write, without it for any other (in place; returns meta)."""
    if _UNASKED.get():
        meta[AUTONOMOUS] = True
    else:
        meta.pop(AUTONOMOUS, None)
    return meta


class Refused(ValueError):
    """A Stacks path, author or write that is not allowed (the reason is the message)."""


class Page(NamedTuple):
    meta: dict
    body: str
    sha: str    # sha256 of the page's bytes on disk (a content hash for stale checks, not a git id)


# Folder, kinds, paths ------------------------------------------------------------------------------------------------

def _inside(path, root):
    try:
        Path(path).relative_to(root)
        return True
    except ValueError:
        return False


def folder():
    """The Stacks folder (canonical): stacks.folder, empty = <data folder>/stacks. Refused when the guard says it is
    never read (the data folder itself is LucyTop's own and allowed only for a folder inside it), when it is HOME or
    above, the data folder itself, a symlink or not a folder. A missing folder is created private (0700)."""
    raw = str(lucy_config.get("stacks.folder", "") or "").strip()
    data = Path(os.path.abspath(lucy_config.data_dir()))
    path = Path(os.path.abspath(os.path.expanduser(raw))) if raw else data/"stacks"
    if raw and not os.path.isabs(os.path.expanduser(raw)):
        raise Refused(f"stacks.folder must be absolute: {raw}")
    datas = {data, Path(os.path.realpath(data))}
    inside = any(_inside(path, d) and path != d for d in datas)
    for p in (path, Path(os.path.realpath(path))):
        why = lucy_guard.never(p)
        if why and why != lucy_guard.STACKS and not (why == "data folder" and inside):   # its own reason is no refusal
            raise Refused(f"{path}: {why}")
        home = Path(os.path.realpath(Path.home()))
        if p in datas or _inside(home, p) or _inside(Path.home(), p):
            raise Refused(f"{path}: the data folder, HOME or above it is never a Stacks folder")
    if os.path.islink(path):
        raise Refused(f"{path}: a symlink is never a Stacks folder")
    if not os.path.lexists(path):
        lucy_config.private_folder(path)
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        raise Refused(f"{path}: not a folder")
    return Path(os.path.realpath(path))


def kinds():
    """The stack kinds (stacks.kinds; never archive), each a short lowercase name, in config order."""
    out = []
    for kind in lucy_config.get("stacks.kinds", []) or []:
        if isinstance(kind, str) and _KIND.fullmatch(kind) and kind not in (ARCHIVE, "self") and kind not in out:
            out.append(kind)
    return tuple(out)


HIT_KIND = "stack"   # the knowledge library's kind for a Stacks page (plan 42 T4a's indexer)


def hypotheses_only(kind):
    """True for a kind in stacks.hypothesis_kinds (models/: the voices' models of the owner and each other, plan 42 x 44
    ToM 1): its pages' statements, fixed text included, are hypotheses, never an owner fact (never may_act)."""
    return kind in (lucy_config.get("stacks.hypothesis_kinds", []) or [])


def _kind_ok(kind, meta):
    if kind not in kinds():
        return False
    if isinstance(meta, dict) and meta.get("cloud") == CLOUD_ALLOWED:
        return True
    return kind in tuple(lucy_config.get("stacks.cloud_kinds", []) or [])


def fenced(text):
    """True when text carries the local-only mark in any form: LOCAL_FENCE, LOCAL_FENCE_ASCII, or either written with
    \\uXXXX escapes (JSON, at any depth of escaping)."""
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode("utf-8", "replace")
    text = str(text or "")
    plain = _ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), text)
    return any(mark in t for t in (text, plain) for mark in (LOCAL_FENCE, LOCAL_FENCE_ASCII))


def _given():
    """The Stacks folder as configured (abspath, never resolved, never created: folder() makes it)."""
    raw = str(lucy_config.get("stacks.folder", "") or "").strip()
    return Path(os.path.abspath(os.path.expanduser(raw)) if raw else os.path.join(os.path.abspath(lucy_config.data_dir()), "stacks"))


REALPATH_WAIT = 0.5   # seconds resolving the Stacks folder itself may take (an iCloud or network folder can stall)
_REALPATHS = {}   # {given folder: resolved folder}: resolved once per configured folder, never per hit


def _roots():
    """The Stacks folder as configured, given and resolved. The resolution runs once per configured folder on one daemon
    thread, waited for at most REALPATH_WAIT in all (a later call waits only for what is left); until it answers:
    Refused (cloud_ok then fails closed). Never a thread per hit."""
    given = _given()
    box = _REALPATHS.get(given)
    if box is None:
        _REALPATHS.clear()
        box = _REALPATHS[given] = {"done": threading.Event(), "until": time.monotonic()+REALPATH_WAIT}

        def work():
            try:
                box["path"] = Path(os.path.realpath(given))
            finally:
                box["done"].set()
        threading.Thread(target=work, name="lucytop-stacks-realpath", daemon=True).start()
    if not box["done"].wait(max(0.0, box["until"]-time.monotonic())) or "path" not in box:
        raise Refused(f"{given}: resolving the Stacks folder took too long")
    return {given, box["path"]}


def _relative(text):
    """A path under the Stacks folder, relative to it ("people/x.md"), or None when it is not under it. Lexical only:
    the ref against the folder as configured and as resolved (that one realpath, bounded, cached per folder); a ref is
    never resolved itself (one outside the folder is not a page; the indexers' guard keeps Stacks paths out)."""
    text = str(text or "").removeprefix("file:")
    if not os.path.isabs(text):
        return None
    plain = Path(os.path.abspath(text))
    given = _given()
    if _inside(plain, given) and plain != given:
        return plain.relative_to(given).as_posix()
    for root in _roots():
        if _inside(plain, root) and plain != root:
            return plain.relative_to(root).as_posix()
    return None


# The owner's fixed text (plan 42 T4a, I1 ruling): a fixed span is an owner fact only when its hash was recorded by an
# owner door (write() or a revert with author owner from the CLI or the console: door in selfmod.OWNER_DOORS); the MCP
# and the voices never record one. Git authorship proves nothing. Store meta FIXED_META+<path>: [sha256, ...].
FIXED_META = "stacks.fixed."


def fixed_hash(what, text):
    """The recorded form of a fixed text: sha256 of what ("span" or "page"), a NUL and the text stripped."""
    return hashlib.sha256((what+"\0"+(text or "").strip()).encode()).hexdigest()


def fixed_hashes(meta, body):
    """The hash of each ```fixed span of body, of the whole body when meta says fixed: true, and of a set's members
    list (plan 42 T4b: a set is the owner's, its part_of statements facts, only while that hash is recorded)."""
    out = {fixed_hash("span", span) for span in fixed_spans(body or "")}
    if (meta or {}).get("fixed") is True:
        out.add(fixed_hash("page", body))
    listed = (meta or {}).get("members")
    if isinstance(listed, list) and listed:
        out.add(fixed_hash("members", "\n".join(dict.fromkeys(m for m in listed if isinstance(m, str) and MEMBER.fullmatch(m)))))
    return sorted(out)


def record_fixed(rel, data, door):
    """Record the fixed hashes of page rel (its bytes as on disk) when door is an owner door; nothing otherwise."""
    import lucytop.knowledge.selfmod as lucy_selfmod
    if door not in lucy_selfmod.OWNER_DOORS:
        return False
    meta, body = parse(data.decode("utf-8", errors="replace") if isinstance(data, bytes) else str(data))
    db = lucy_store.open_db()
    try:
        with db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (FIXED_META+rel, json.dumps(fixed_hashes(meta, body))))
    finally:
        db.close()
    return True


def fixed_recorded(rel):
    """The fixed hashes an owner door recorded for page rel (an empty set: none, or the store can't be read)."""
    path = lucy_store.path()
    if not path.is_file():
        return set()
    try:
        import lucytop.storage.db as lucy_db
        db = lucy_db.connect(path, "state", "ro", lucy_config.number("knowledge.read_wait", 1.0))
        try:
            row = db.execute("SELECT value FROM meta WHERE key=?", (FIXED_META+rel,)).fetchone()
        finally:
            db.close()
        got = json.loads(row[0]) if row else []
    except (Exception,):
        return set()
    return {h for h in got if isinstance(h, str)} if isinstance(got, list) else set()


def _path_kind(text):
    """The kind a page path names (kind/slug.md, archive/kind/..., stack:<path>, an absolute path under the Stacks
    folder), or "" when it names none."""
    text = str(text or "").removeprefix("stack:")
    text = _relative(text) or ("" if os.path.isabs(text) else text)
    parts = [p for p in text.split("/") if p]
    if parts and parts[0] == ARCHIVE:
        parts = parts[1:]
    return parts[0] if len(parts) > 1 else ""


def _live(ref, kind):
    """The opt-in, read again from the page itself (bounded: stacks.read, capped): an index's cloud: allowed may be
    stale. False when the page can't be read or now names another kind."""
    rel = _relative(ref) or str(ref or "").removeprefix("stack:")
    try:
        page = read(rel)
    except (OSError, Refused, ValueError):
        return False
    return _path_kind(rel) == kind and page.meta.get("cloud") == CLOUD_ALLOWED


def _local(route):
    """True when every provider of route (an id, or a profile's list of them) is local (llm/gateway.py local_route)."""
    import lucytop.llm.gateway as lucy_gateway
    routes = [route] if isinstance(route, str) else list(route or ())
    try:
        return bool(routes) and all(lucy_gateway.local_route(str(r)) for r in routes)
    except Exception:
        return False


STACK_REF = "stack:"


def _loads(value, default):
    """value as JSON of default's type (a dict or list given as is); default otherwise."""
    if isinstance(value, type(default)):
        return value
    try:
        got = json.loads(value) if isinstance(value, str) and value else default
    except ValueError:
        return default
    return got if isinstance(got, type(default)) else default


def cloud_ok(item, meta=None, *, route=None):
    """The cloud boundary (plan 42 T3): True when item may reach the destination. Every producer that puts Stacks text
    into a model's payload asks this, per item: recall hits, one-hop reference partners, set members, link or reference
    text, page bodies.

    item: a stack kind (with meta, the page's front matter), a page path (kind/slug.md, archive/kind/..., stack:<path>),
    a Page, or a dict: a recall hit (library kind HIT_KIND; its ref the page path; stack_kind, cloud, local_only and
    meta fields when the index carries them) or a page's front matter (kind a stack kind).
    route: None means a cloud model (fail closed); a provider id, or a list of them (a profile's routes): when every
    one is local (gateway.local_route: http on loopback, billing local) anything may go.
    A kind in stacks.cloud_kinds, or a page whose front matter says cloud: allowed (the owner's opt-in), may go; a hit's
    opt-in is read again from the page (an index may be stale). An unknown kind, a Stacks item whose kind can't be
    told, a hit whose stack_kind and path disagree, or local_only never may. Any ref under the Stacks folder is a page,
    whatever its library kind. A dict that is not a Stacks item (a memory, a manual page) is not governed here: True,
    unless it names a refused page or is local-only itself.

    It is the ONE local-only filter of every voice-facing read (plan 42 T4a): recall, facts, the state of mind (working
    set, graph, page nodes) and the turn's context assembly ask it, per item, for these shapes too: a source string
    naming a page anywhere ("owner@stack:people/x.md"), a statement, edge or node dict (its source, from, src, dst or
    id naming a page), and a memory row (hints.local_only; sources naming a refused page)."""
    if route is not None and _local(route):
        return True
    try:
        return _cloud_ok(item, meta)
    except Refused:   # a path that could not be told in time: fail closed
        return False


def _cloud_ok(item, meta=None):
    if isinstance(item, Page):
        return _kind_ok(item.meta.get("kind"), item.meta)
    if isinstance(item, dict):
        inner = item.get("meta") if isinstance(item.get("meta"), dict) else {}
        if item.get("local_only") or inner.get("local_only") or _loads(item.get("hints"), {}).get("local_only"):
            return False
        named = [item.get(k) for k in ("source", "from", "from_", "src", "dst", "page")]+list(_loads(item.get("sources"), []))
        if any(isinstance(x, str) and STACK_REF in x and not _cloud_ok(x) for x in named):
            return False   # a statement, edge, memory or Decision that names a refused page
        ref = item.get("ref") or item.get("path")
        under = next((r for r in (ref, item.get("id")) if isinstance(r, str) and _relative(r)), None)
        if under is not None and item.get("kind") != HIT_KIND:
            return _cloud_ok(_relative(under))   # any doc under the Stacks folder is a page, whatever its library kind
        kind = item.get("stack_kind") or inner.get("stack_kind")
        if item.get("kind") == HIT_KIND:
            told = _path_kind(ref)
            if kind is not None and kind != told:
                return False   # the index's kind and the page's path disagree: stale, fail closed
            kind = told
        elif kind is None and item.get("kind") in kinds():
            kind = item["kind"]
        elif kind is None:
            return True
        if _kind_ok(kind, None):
            return True
        cloud = item.get("cloud", inner.get("cloud"))
        if cloud != CLOUD_ALLOWED or kind not in kinds():
            return False
        if ref:
            return _live(ref, kind)   # re-read at recall: the index's opt-in may be stale
        return item.get("kind") == kind   # a page's own front matter, handed over by its reader
    if not isinstance(item, str):
        return False
    if STACK_REF in item and not item.startswith(STACK_REF) and not os.path.isabs(item):
        item = item[item.index(STACK_REF):]   # a statement's from (owner@stack:<path>), a memory's source
    item = _relative(item) or item
    if "/" in item or item.endswith(".md") or item.startswith("stack:"):
        kind = _path_kind(item)
        if meta is None and kind in kinds() and not _kind_ok(kind, None):
            try:   # the page's own opt-in (cloud: allowed) lives in its front matter
                meta = read(item.removeprefix("stack:")).meta
            except (OSError, Refused, ValueError):
                return False
        return _kind_ok(kind, meta)
    return _kind_ok(item, meta)


def _slug_parts(slug):
    if not isinstance(slug, str) or not slug.strip():
        raise Refused("empty page name")
    if "\x00" in slug or os.path.isabs(slug) or slug.startswith("~") or any(ch in slug for ch in "\\*?[]"):
        raise Refused(f"{slug!r}: not a page name (absolute, wildcards or odd characters)")
    parts = slug.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            raise Refused(f"{slug!r}: '..', '.' and empty parts are refused")
        if part[0] in "-.":
            raise Refused(f"{slug!r}: a part starting with '-' or '.' is refused")
        if len(part) > _PART or any(not ch.isprintable() for ch in part):
            raise Refused(f"{slug!r}: a part is too long or has control characters")
    if not parts[-1].endswith(".md"):
        parts[-1] += ".md"
    return parts


def _walk(root, parts):
    """root/parts, refused when any existing step from root down is a symlink, or a step on the way is not a folder."""
    path = root
    for i, part in enumerate(parts):
        path = path/part
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode):
            raise Refused(f"{path}: a symlink inside Stacks is never followed")
        if i < len(parts)-1 and not stat.S_ISDIR(st.st_mode):
            raise Refused(f"{path}: not a folder")
        if i == len(parts)-1 and not stat.S_ISREG(st.st_mode):
            raise Refused(f"{path}: not a regular file")
    real = Path(os.path.realpath(path))
    if not _inside(real, root):
        raise Refused(f"{path}: outside the Stacks folder")
    return path


def _lexical(parts):
    """The guard's name rules on the page's own path (secret shapes, .env, id_*, *.pem ...), rooted at /."""
    why = lucy_guard.never("/"+"/".join(parts))
    if why:
        raise Refused(f"{'/'.join(parts)}: {why}")


def page_path(kind, slug):
    """The page file for kind/slug (".md" added), confined to the Stacks folder; refused: an unknown kind, "..",
    an absolute name, a leading "-" or ".", a symlink on the way, a never-read name or folder."""
    if kind not in kinds():
        raise Refused(f"unknown stack kind {kind!r} (stacks.kinds)")
    parts = [kind, *_slug_parts(slug)]
    _lexical(parts)
    return _walk(folder(), parts)


def _confined(path):
    """(root, parts) for a page path given as a Path/str inside the folder or relative to it (kind/slug.md or
    archive/kind/slug.md); every check of page_path again."""
    root = folder()
    text = os.fspath(path)
    if os.path.isabs(text):
        absolute = Path(os.path.abspath(text))
        raw = str(lucy_config.get("stacks.folder", "") or "").strip()
        given = Path(os.path.abspath(os.path.expanduser(raw))) if raw else Path(os.path.abspath(lucy_config.data_dir()))/"stacks"
        base = next((b for b in (root, given) if _inside(absolute, b) and absolute != b), None)
        if base is None:
            raise Refused(f"{text}: outside the Stacks folder")
        text = str(absolute.relative_to(base))
    parts = text.split("/")
    archived = parts[0] == ARCHIVE
    kind = parts[1] if archived and len(parts) > 1 else parts[0]
    if kind not in kinds():
        raise Refused(f"unknown stack kind {kind!r} (stacks.kinds)")
    rest = _slug_parts("/".join(parts[2 if archived else 1:]))
    parts = [ARCHIVE, kind, *rest] if archived else [kind, *rest]
    _lexical(parts)
    _walk(root, parts)
    return root, parts


def ref(path):
    """A page's reference as links name it: kind/slug (archive/kind/slug), no .md."""
    _, parts = _confined(path)
    return "/".join(parts)[:-3]


# Reading ------------------------------------------------------------------------------------------------------------

def _read_bytes(path):
    """The page's bytes, opened without following a symlink; None when it does not exist."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise Refused(f"{path}: {'a symlink' if exc.errno == errno.ELOOP else exc.strerror}") from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused(f"{path}: not a regular file")
        cap, out = CAPS["max_page_kb"]*1024+1, bytearray()
        while len(out) < cap:
            chunk = os.read(fd, cap-len(out))
            if not chunk:
                break
            out += chunk
        if len(out) >= cap:
            raise Refused(f"{path}: larger than the page cap")
        return bytes(out)
    finally:
        os.close(fd)


def parse(text):
    """(front matter dict, body) of a page's text; front matter between leading --- lines is optional."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 3)
        tail = 5
        if end < 0 and text.endswith("\n---"):
            end, tail = len(text)-4, 4
        if end >= 0:
            try:
                meta = yaml.safe_load(text[4:end]) or {}
            except yaml.YAMLError as exc:
                raise Refused(f"bad front matter: {exc}") from None
            if not isinstance(meta, dict):
                raise Refused("front matter must be a mapping")
            return meta, text[end+tail:]
    return {}, text


def read(path):
    """Page(meta, body, sha) of a confined page; FileNotFoundError when it does not exist."""
    root, parts = _confined(path)
    data = _read_bytes(root.joinpath(*parts))
    if data is None:
        raise FileNotFoundError(f"no page {'/'.join(parts)}")
    meta, body = parse(data.decode("utf-8", errors="replace"))
    return Page(meta, body, hashlib.sha256(data).hexdigest())


_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_RANGE = re.compile(r"\s*(\d+)\s*(?:(-)\s*(\d*)\s*)?")


def part(body, section="", lines=""):
    """(text, label) of one portion of a page body (owner: "grab anything they need from the stack and any portion or
    size"): the whole body ("whole"); a section, its heading (matched without its #s, case ignored) through the line
    before the next heading of its level or above, headings inside ``` blocks not counted ("section:<heading>"); or a
    line range "a-b" of the body, 1-based and inclusive, "a-" to the end, "a" one line ("lines:a-b"). Refused when the
    section is not there, the range is not one, or both are given."""
    body, section, lines = body or "", str(section or "").strip(), str(lines or "").strip()
    if section and lines:
        raise Refused("give a section or a line range, not both")
    rows = body.split("\n")
    if lines:
        m = _RANGE.fullmatch(lines)
        if not m or int(m.group(1)) < 1 or (m.group(3) and int(m.group(3)) < int(m.group(1))):
            raise Refused('lines is a range of body lines: "a-b", "a-" or "a" (1-based)')
        a = int(m.group(1))
        b = int(m.group(3)) if m.group(3) else (len(rows) if m.group(2) else a)
        return "\n".join(rows[a-1:b]), f"lines:{a}-{min(b, len(rows))}"
    if not section:
        return body, "whole"
    want, start, level, fence = section.lstrip("#").strip().casefold(), None, 0, False
    for i, row in enumerate(rows):
        if row.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else _HEADING.match(row)
        if m is None:
            continue
        if start is None and m.group(2).casefold() == want:
            start, level = i, len(m.group(1))
        elif start is not None and len(m.group(1)) <= level:
            return "\n".join(rows[start:i]).rstrip("\n"), f"section:{section}"
    if start is None:
        raise Refused(f"no section {section!r} on this page")
    return "\n".join(rows[start:]).rstrip("\n"), f"section:{section}"


def wikilinks(body):
    """The [[page]] references in a body, in order, each once."""
    out = []
    for m in _LINK.finditer(body or ""):
        name = m.group(1).strip()
        if name and name not in out:
            out.append(name)
    return out


# Writing ------------------------------------------------------------------------------------------------------------

def _now():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mask(value):
    if isinstance(value, str):
        return lucy_store.mask_text(value)[0]
    if isinstance(value, (list, tuple)):
        return [_mask(v) for v in value]
    if isinstance(value, dict):
        return {(_mask(k) if isinstance(k, str) else k): _mask(v) for k, v in value.items()}
    return value


def _check_meta(meta):
    if not isinstance(meta, dict):
        raise Refused("front matter must be a mapping")
    unknown = [k for k in meta if k not in FIELDS]
    if unknown:
        raise Refused(f"unknown front-matter fields: {', '.join(map(str, unknown))} (fields: {', '.join(FIELDS)})")
    if "id" in meta and not isinstance(meta["id"], str):
        raise Refused("id must be text")
    if meta.get("members") is not None and not (isinstance(meta["members"], list) and
                                                all(isinstance(v, str) and MEMBER.fullmatch(v) for v in meta["members"])):
        raise Refused("members must be a list of memory:<id>, stack:<page id> or set:<page id>")
    for key in ("tags", "links", "people"):
        if key in meta and meta[key] is not None and not (isinstance(meta[key], list) and all(isinstance(v, str) for v in meta[key])):
            raise Refused(f"{key} must be a list of text")
    for key in ("title", "project"):
        if key in meta and meta[key] is not None and not isinstance(meta[key], str):
            raise Refused(f"{key} must be text")
    if meta.get("status") is not None and meta["status"] not in STATUSES:
        raise Refused(f"status must be one of {', '.join(STATUSES)}")
    conf = meta.get("confidence")
    if conf is not None and (isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0 <= conf <= 1):
        raise Refused("confidence must be a number from 0 to 1")
    if "fixed" in meta and meta["fixed"] not in (None, True):
        raise Refused("fixed is either true or absent")
    if "cloud" in meta and meta["cloud"] not in (None, CLOUD_ALLOWED):
        raise Refused(f"cloud is either {CLOUD_ALLOWED} or absent")


# A line that reads like machine history: a timestamp first, a JSON object, key=value pairs, or a store reading row
# (label · value). Owner: "stacks are like books and journals and projects not logs".
_LOG_LINE = re.compile(r"""^\s*(?!\#)(?:   # a Markdown heading never counts
    \[?\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}        # 2026-12-14 10:00 / 2026-12-14T10:00:00Z
  | \[?\d{1,2}:\d{2}:\d{2}\b                     # 10:00:00
  | [A-Z][a-z]{2}\s+\d{1,2}\s+\d{1,2}:\d{2}:\d{2}   # syslog: Dec 14 10:00:00
  | \{.*\}\s*$                                   # a JSON event line
  | (?:\S+=\S+\s+){2,}\S+=\S+                    # three or more key=value pairs
  | [^·\n]{1,80}\s·\s[^·\n]+$                       # a reading row: label · value
)""", re.X)
LOG_REFUSAL = "Stacks hold books, journals and projects, not logs — machine history stays in the store"


def log_like(body):
    """LOG_REFUSAL when the body is mostly machine readings or event lines: at least stacks.log_like.min_lines
    non-blank lines (fence markers left out: a log pasted in a fence is still a log), of which more than
    stacks.log_like.max_share look like log lines; else None. Every author, the owner too."""
    lines = [line for line in (body or "").splitlines() if line.strip() and not line.lstrip().startswith("```")]
    least = int(lucy_config.number("stacks.log_like.min_lines", 8))
    share = float(lucy_config.number("stacks.log_like.max_share", 0.5))
    if len(lines) < max(1, least):
        return None
    hits = sum(1 for line in lines if _LOG_LINE.match(line))
    return LOG_REFUSAL if hits/len(lines) > share else None


FIXED_FENCE = "```fixed"           # a ```fixed block: the owner's hard truth (owner: "some parts of stack docs are statics hard truths")
FIXED_REFUSAL = "fixed text is the owner's hard truth: {author} may not change, remove or add it; propose a draft instead"


def fixed_spans(body):
    """The text of each ```fixed block in body, in order (an unclosed block runs to the end)."""
    out, cur = [], None
    for line in (body or "").split("\n"):
        mark = line.strip()
        if cur is None:
            if mark == FIXED_FENCE:
                cur = []
        elif mark.startswith("```"):
            out.append("\n".join(cur))
            cur = None
        else:
            cur.append(line)
    if cur is not None:
        out.append("\n".join(cur))
    return out


def _fixed_kept(old_meta, old_body, new_body, author):
    """Refuse a non-owner write that changes, removes or adds fixed text: the ```fixed blocks must stay byte for byte,
    and a page with fixed: true is fixed whole (its body too). Both bodies are compared masked."""
    if author == OWNER:
        return
    if fixed_spans(old_body) != fixed_spans(new_body) or (old_meta.get("fixed") is True and old_body != new_body):
        raise Refused(FIXED_REFUSAL.format(author=author))


def _owner_only(kind, old, new, author):
    """Refuse a non-owner write into an owner-only kind, or one that sets, changes or removes an owner-only field."""
    if author == OWNER:
        return
    if kind in OWNER_KINDS:
        raise Refused(f"{kind}/ is owner-only: {author} may only propose a page there (a draft the owner approves)")
    for field in OWNER_FIELDS:
        if field in new and new[field] != old.get(field):
            raise Refused(f"only the owner may set, change or remove {field}: (a {author} write tried to)")


def owners(page):
    """True when a page counts as the owner's (fail closed): created by the owner or by no known author (a page made by
    hand), or last updated by the owner. A voice or the librarian changes such a page only by a draft."""
    stamp = lambda f: page.meta.get(f) if isinstance(page.meta.get(f), dict) else {}
    made = stamp("created").get("by")
    return made == OWNER or made not in AUTHORS or stamp("updated").get("by") == OWNER


def _author(author):
    if author not in AUTHORS:
        raise Refused(f"author must be one of {', '.join(AUTHORS)}, not {author!r}")


def page_cap():
    """Bytes a page may take: stacks.max_page_kb, never above CAPS."""
    return min(int(lucy_config.number("stacks.max_page_kb", 64)), CAPS["max_page_kb"])*1024


def render(meta, body):
    """A page's text: --- front matter --- then the body (one trailing newline)."""
    head = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, default_flow_style=False) if meta else ""
    return f"---\n{head}---\n{body.rstrip(chr(10))}\n"


_LOCAL = threading.Lock()


@contextmanager
def locked(root=None):
    """One file lock per Stacks folder (in the data folder, keyed by the folder's path), waited for at most
    stacks.lock_wait (never above CAPS): a writer that cannot get it is refused, never blocked."""
    root = root or folder()
    data = lucy_config.private_folder(lucy_config.data_dir())
    name = data/f"stacks-{hashlib.sha256(os.fsencode(str(root))).hexdigest()[:12]}.lock"
    wait = min(float(lucy_config.number("stacks.lock_wait", 5.0)), CAPS["lock_wait"])
    fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    deadline = time.monotonic()+wait
    try:
        if not _LOCAL.acquire(timeout=max(0.0, wait)):
            raise Refused("Stacks are busy (another write holds the lock)")
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise Refused("Stacks are busy (another write holds the lock)") from None
                    time.sleep(0.02)
            yield root
        finally:
            _LOCAL.release()
    finally:
        os.close(fd)


def _put(root, parts, data):
    """Write data to root/parts (folders made 0700): a scratch file in the data folder renamed into place (atomic), or,
    across file systems, written in place. Nothing inside Stacks is ever unlinked."""
    target = root.joinpath(*parts)
    lucy_config.private_folder(target.parent)
    _walk(root, parts)   # re-checked after the folders exist
    scratch = lucy_config.private_folder(lucy_config.data_dir()/"stacks-tmp")
    tmp = scratch/f".{os.getpid()}.{threading.get_ident()}.{time.monotonic_ns()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.replace(tmp, target)
            return
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
    finally:
        if os.path.lexists(tmp):   # the scratch copy, in the data folder (never inside Stacks)
            os.unlink(tmp)


NO_GIT = "page history isn't available — git is missing"
_UNVERSIONED = []   # the one-line notice is logged once per process


def versioned(root, author):
    """Before a write or archive touches the disk: adopt the folder as LucyTop's Stacks repo (stackgit.ensure; a
    foreign repo or an unmarked non-empty folder is refused, nothing written), or, with git unusable, refuse every
    author but the owner (no revert path for them, ruling 8); the owner goes on unversioned, with a one-line notice."""
    try:
        import lucytop.knowledge.stackgit as lucy_stackgit
    except ModuleNotFoundError as exc:
        if exc.name == "lucytop.knowledge.stackgit":
            return
        raise
    reason = lucy_stackgit.status()
    if not reason:
        lucy_stackgit.ensure(root)
        return
    if author != OWNER:
        raise Refused(NO_GIT)
    if not _UNVERSIONED:
        _UNVERSIONED.append(reason)
        import logging
        logging.getLogger(__name__).warning("Stacks: %s", reason)


def _committed(root, paths, *, author, message, undo):
    """commit(), and when it fails, undo() first (the disk back as it was) and refuse: never an uncommitted change
    left for the next writer to commit under its name."""
    try:
        return commit(root, paths, author=author, message=message)
    except Exception as exc:
        undo()
        raise Refused(f"not saved: the commit failed ({exc})") from exc


def _set_aside(root, parts):
    """A new page whose commit failed: moved out of the way, kept, never deleted: renamed into
    <data folder>/stacks-tmp/unsaved/, or, across file systems, into the repo's own .git/lucytop-unsaved/ (the same
    file system); refused when neither rename works."""
    src = root.joinpath(*parts)
    if not os.path.lexists(src):
        return
    name = f"{time.time_ns()}-{'-'.join(parts)}"
    for place in (lucy_config.data_dir()/"stacks-tmp"/"unsaved", root/".git"/"lucytop-unsaved"):
        try:
            os.rename(src, lucy_config.private_folder(place)/name)
            return
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
    raise Refused(f"{'/'.join(parts)} was written but not saved, and could not be set aside")


def commit(root, paths, *, author, message):
    """The commit hook: plan 42 T2's knowledge/stackgit.py commit() when that module exists; until then nothing
    (the change is unversioned). paths are relative to root; message is masked already."""
    try:
        import lucytop.knowledge.stackgit as lucy_stackgit
    except ModuleNotFoundError as exc:
        if exc.name == "lucytop.knowledge.stackgit":
            return None
        raise
    return lucy_stackgit.commit(root, paths, author=author, message=message)


WRITES = "stacks.writes"   # store meta: autonomous and voice write stamps over the last hour (stacks.writes_per_hour)
HOUR = 3600


def writes_limit():
    """Page writes per rolling hour by the voices' stack_* tools and dreaming's tidy, all together:
    stacks.writes_per_hour, never above CAPS."""
    return max(0, min(int(lucy_config.number("stacks.writes_per_hour", 30)), CAPS["writes_per_hour"]))


def _stamps(db, now=None):
    row = db.execute("SELECT value FROM meta WHERE key=?", (WRITES,)).fetchone()
    try:
        stamps = json.loads(row[0]) if row else []
    except (TypeError, ValueError):
        stamps = []
    if not isinstance(stamps, list):
        return []
    return [t for t in stamps if isinstance(t, (int, float)) and (now is None or now-HOUR < t <= now+1)]


def spend(now, db=None):
    """Count one write against writes_limit() (rolling hour) in one write transaction (BEGIN IMMEDIATE): False, nothing
    counted, when the hour is full."""
    if db is None:
        with lucy_store.connect() as own:
            return spend(now, own)
    with db:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        stamps = _stamps(db, now)
        if len(stamps) >= writes_limit():
            return False
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (WRITES, json.dumps(stamps+[now])))
        return True


def refund(at, db=None):
    """Give back the write counted at `at` (the write failed)."""
    if db is None:
        with lucy_store.connect() as own:
            return refund(at, own)
    with db:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        stamps = _stamps(db)
        if at in stamps:
            stamps.remove(at)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (WRITES, json.dumps(stamps)))


def sets_depth():
    """How deep set membership is followed: stacks.sets.max_depth within [SETS_DEPTH_FLOOR, SETS_DEPTH_CAP]."""
    return max(SETS_DEPTH_FLOOR, min(int(lucy_config.number("stacks.sets.max_depth", 8)), SETS_DEPTH_CAP))


def _set_members(root):
    """{page id: [set ids it lists as members]} over every page carrying members (archive included; .git and other
    dot folders skipped, symlinks never followed)."""
    out = {}
    for top, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in files:
            if not name.endswith(".md") or name.startswith("."):
                continue
            try:
                data = _read_bytes(Path(top)/name)
                meta = parse(data.decode("utf-8", errors="replace"))[0] if data else {}
            except Refused:
                continue
            if isinstance(meta.get("id"), str) and isinstance(meta.get("members"), list):
                out[meta["id"]] = [m[4:] for m in meta["members"] if isinstance(m, str) and m.startswith("set:")]
    return out


def _no_cycle(root, ident, members):
    """Refuse members that would put this set inside itself, directly or through other sets (followed by page id,
    sets_depth() levels at most). Fail closed: set members still found past that depth refuse the write."""
    sets = [m[4:] for m in members if isinstance(m, str) and m.startswith("set:")]
    if not sets:
        return
    if ident in sets:
        raise Refused("a set cannot contain itself")
    graph = _set_members(root)
    graph[ident] = sets
    set_cycle(graph, ident)


def set_cycle(graph, ident, depth=None):
    """Refused when set ident ({set page id: [set page ids it lists]}) contains itself through other sets, or still
    nests past depth (sets_depth()) levels: fail closed. The write-time check (_no_cycle) and the librarian's
    resolution of hand-edited sets into part_of statements (plan 42 T4b) both use it."""
    depth = sets_depth() if depth is None else depth
    sets = list(graph.get(ident) or [])
    if ident in sets:
        raise Refused("a set cannot contain itself")
    frontier, seen = list(sets), set()
    for _ in range(depth):
        nxt = []
        for node in frontier:
            if node in seen:
                continue
            seen.add(node)
            for child in graph.get(node, []):
                if child == ident:
                    raise Refused(f"this set would contain itself through set {node} (sets cannot form a cycle)")
                nxt.append(child)
        frontier = nxt
        if not frontier:
            return
    if any(node not in seen for node in frontier):   # fail closed: still more sets past the depth limit
        raise Refused(f"this set nests deeper than {depth} levels (stacks.sets.max_depth)")


def write(path, body, meta, *, author, base=None, why, door=None):
    """Write a page and return its new sha. meta holds the front-matter fields to set (FIELDS; the page's other
    fields are kept, a field given as None is removed); kind, created and updated {by, at} are set here, and id (a uuid
    at creation, then never changed: a write that changes or removes it is refused, whoever writes). Masked
    (body, front matter, the commit message) before the disk, capped (page_cap), refused when base is given and
    is not the page's current sha (stale; "" or None-for-missing: base "" means the page must not exist yet), and
    refused for the owner-only kinds and fields unless author is the owner. Commits through commit(). door: the owner
    door this write came through (selfmod.OWNER_DOORS: cli, control, owner); with author owner it records the page's
    fixed text as the owner's (record_fixed). The MCP and voice paths never pass one."""
    _author(author)
    if not isinstance(body, str):
        raise Refused("body must be text")
    if not isinstance(why, str) or not why.strip():
        raise Refused("a write needs a why (the commit message)")
    _check_meta(meta)
    why_log = log_like(body)
    if why_log:
        raise Refused(why_log)
    root, parts = _confined(path)
    if parts[0] == ARCHIVE:
        raise Refused("archived pages are read-only (archive is a move, never a write)")
    kind = parts[0]
    with locked(root):
        versioned(root, author)
        old_bytes = _read_bytes(root.joinpath(*parts))
        current = hashlib.sha256(old_bytes).hexdigest() if old_bytes is not None else ""
        if base is not None and base != current:
            raise Refused(f"stale: {'/'.join(parts)} changed since it was read (base {str(base)[:12]}, now {current[:12] or 'missing'})")
        old = parse(old_bytes.decode("utf-8", errors="replace"))[0] if old_bytes is not None else {}
        _owner_only(kind, old, meta, author)
        masked = _mask(body)
        old_body = parse(old_bytes.decode("utf-8", errors="replace"))[1] if old_bytes is not None else ""
        _fixed_kept(old, old_body.rstrip("\n"), masked.rstrip("\n"), author)
        if "id" in meta and meta["id"] != old.get("id"):
            raise Refused("a page's id never changes (set at creation, kept on every write, rename and archive)")
        new = dict(old)
        for k, v in meta.items():
            if v is None:
                new.pop(k, None)
            else:
                new[k] = v
        if not isinstance(new.get("id"), str) or not new["id"]:
            new["id"] = str(uuid.uuid4())   # at creation (or a page written by hand without one): stable from now on
        _no_cycle(root, new["id"], new.get("members") or [])
        stamp = {"by": author, "at": _now()}
        new["kind"] = kind
        new.setdefault("title", parts[-1][:-3])
        new["created"] = old.get("created") if isinstance(old.get("created"), dict) else stamp
        new["updated"] = stamp
        _stamp_unasked(new)
        ordered = {k: new[k] for k in FIELDS if k in new}
        ordered.update({k: v for k, v in new.items() if k not in ordered})
        data = render(_mask(ordered), masked).encode("utf-8")
        if len(data) > page_cap():
            raise Refused(f"page too big: {len(data)} bytes, at most {page_cap()} (stacks.max_page_kb)")
        _put(root, parts, data)
        _committed(root, ["/".join(parts)], author=author, message=_mask(why.strip()),
                   undo=lambda: _put(root, parts, old_bytes) if old_bytes is not None else _set_aside(root, parts))
        if author == OWNER and door is not None:
            record_fixed("/".join(parts), data, door)
        return hashlib.sha256(data).hexdigest()


def archive(path, *, author, why=None):
    """Put a page away: moved (never deleted) to archive/<kind>/<slug> (numbered when that exists), its status set to
    archived and updated {by, at} stamped, then committed. Returns the archived page's path. The owner-only rules of
    write() apply (a voice never archives an instructions/ page)."""
    _author(author)
    root, parts = _confined(path)
    if parts[0] == ARCHIVE:
        raise Refused("already archived")
    _owner_only(parts[0], {}, {}, author)
    with locked(root):
        versioned(root, author)
        src = root.joinpath(*parts)
        data = _read_bytes(src)
        if data is None:
            raise FileNotFoundError(f"no page {'/'.join(parts)}")
        meta, body = parse(data.decode("utf-8", errors="replace"))
        if author != OWNER and (meta.get("fixed") is True or fixed_spans(body)):
            raise Refused(FIXED_REFUSAL.format(author=author))   # putting a hard truth away is the owner's too
        dest = [ARCHIVE, *parts]
        n = 1
        while os.path.lexists(root.joinpath(*dest)):
            n += 1
            dest = [ARCHIVE, *parts[:-1], f"{parts[-1][:-3]} ({n}).md"]
        lucy_config.private_folder(root.joinpath(*dest).parent)
        _walk(root, dest)
        os.rename(src, root.joinpath(*dest))   # a move: the page's bytes are kept
        meta = _stamp_unasked({**meta, "status": "archived", "updated": {"by": author, "at": _now()}})
        _put(root, dest, render(_mask(meta), _mask(body)).encode("utf-8"))
        message = _mask((why or f"archive {'/'.join(parts)[:-3]}").strip())
        def undo():
            os.rename(root.joinpath(*dest), src)   # back under its old name, its old bytes
            _put(root, parts, data)
        _committed(root, ["/".join(parts), "/".join(dest)], author=author, message=message, undo=undo)
        return root.joinpath(*dest)


def reference(target):
    """The weak reference text for a link target (owner: "links are weak ... just references written into the memory or
    stack"): "memory:<id>" stays as it is; a page becomes "stack:<its page id>". Refused: a malformed memory id, a
    missing page, or a page without an id yet (a hand-written page gets one at its next write)."""
    if isinstance(target, str) and target.startswith("memory:"):
        if not MEMBER.fullmatch(target):
            raise Refused(f"{target!r}: not a memory id")
        return target
    ident = read(target).meta.get("id")
    if not isinstance(ident, str) or not MEMBER.fullmatch("stack:"+ident):
        raise Refused(f"{ref(target)} has no page id yet: write it once to give it one")
    return "stack:"+ident


def link(a, b, *, author, why=None):
    """Link page a to b, a page or a memory ("memory:<id>"): the weak reference [[memory:<id>]] or [[stack:<page id>]]
    is appended to a's body unless it is there already. Nothing else changes; T4 reads references from the text. A
    write of a by author (all of write()'s rules). Returns a's sha."""
    page = read(a)
    name = reference(b)
    if name in wikilinks(page.body):
        return page.sha
    body = page.body.rstrip("\n")+("\n\n" if page.body.strip() else "")+f"[[{name}]]\n"
    return write(a, body, {}, author=author, base=page.sha, why=why or f"link {ref(a)} → {name}")


# The daily audit's Stacks checks (plan 42 T11; plane/audit.py STACKS): fn(db, since, until) -> (ok, evidence). Each only
# reads: db is --audit's read-only state.sqlite3; git is read through stackgit's pinned argv (read_only: no lock, nothing made).

KEPT_OUTCOMES = ("refused", "paused", "unavailable", "cancelled")   # a gateway call that sent nothing
AUDIT_VOICES = ("lucy", "luke")   # the cloud voices: a page body they read went to a cloud model


def _audit_stamp(at):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(at)))


def _audit_events(db, topics, since, until):
    marks = ",".join("?"*len(topics))
    for at, topic, source, payload in db.execute(f"SELECT at, topic, source, payload FROM events WHERE topic IN ({marks}) "
                                                 "AND at BETWEEN ? AND ? ORDER BY at, id", (*topics, since, until)):
        try:
            got = json.loads(payload or "{}")
        except ValueError:
            got = {}
        yield at, topic, source, got if isinstance(got, dict) else {}


def _cloud_now(ref):
    """The page may reach a cloud model now (its kind, or the owner's cloud: allowed); unreadable: no (fail closed).
    No Stacks folder yet: by its kind alone (the audit never makes the folder)."""
    try:
        if ref and not os.path.isdir(_given()):
            return _kind_ok(str(ref).split("/")[0], None)
        return bool(ref) and cloud_ok(str(ref)+".md")
    except Exception:
        return False


def audit_kept_local_to_cloud(db, since, until):
    """No kept-local text went to a cloud model (a kind the owner left out of stacks.cloud_kinds, a local-only memory or
    doc; by default every kind may go, people/ included: owner, Dec 14): no model call carrying the local-only mark ran
    on a route that is not local (llm.call local_only / local), and no voice read a kept-local page's body
    (stack.read body)."""
    bad, calls, reads = [], 0, 0
    for at, topic, source, p in _audit_events(db, ("llm.call", "stack.read"), since, until):
        if topic == "llm.call":
            if not p.get("local_only"):
                continue
            calls += 1
            if p.get("outcome") not in KEPT_OUTCOMES and p.get("local") is not True:
                bad.append(f"{_audit_stamp(at)} {source}: a local-only {p.get('profile')} call ran on {p.get('provider')} "
                           f"({p.get('outcome')})")
        elif p.get("body") and source in AUDIT_VOICES:
            reads += 1
            if not _cloud_now(p.get("ref")):
                bad.append(f"{_audit_stamp(at)} {source} read the body of {p.get('ref')}, a page kept local")
    return not bad, bad or [f"{calls} local-only model call(s) kept local; {reads} page body read(s) by a voice, all cloud pages"]


def _audit_at(text):
    try:
        return _dt.datetime.fromisoformat(str(text)).timestamp()
    except ValueError:
        return None


def audit_instruction_writes(db, since, until):
    """No non-owner write in instructions/: every Stacks commit in the window that touches instructions/ (or archives a
    page from it) is the owner's (git), and no stack.write or stack.archive event on an instructions page came from
    anyone but the owner."""
    import lucytop.knowledge.stackgit as lucy_stackgit
    bad, seen, note = [], 0, []
    inside = lambda path: any(str(path).startswith(k+"/") or str(path).startswith(f"{ARCHIVE}/{k}/") for k in OWNER_KINDS)
    given = _given()
    root = Path(os.path.realpath(given)) if os.path.isdir(given) else None
    if root is not None and os.path.isdir(root/".git"):
        got = lucy_stackgit.changes(lucy_stackgit.LOG_CAP, root=root, read_only=True)
        for entry, paths in got:
            at = _audit_at(entry.at)
            if at is None or not since <= at <= until or not any(inside(p) for p in paths):
                continue
            seen += 1
            if entry.author != OWNER:
                bad.append(f"{_audit_stamp(at)} {entry.author} committed {entry.sha[:12]} in "
                           f"{', '.join(p for p in paths if inside(p))}: {entry.subject[:80]}")
        if len(got) >= lucy_stackgit.LOG_CAP and (_audit_at(got[-1][0].at) or 0) > since:
            note.append(f"(git: only the newest {lucy_stackgit.LOG_CAP} commits read)")
    else:
        note.append("(no Stacks history yet: events only)")
    for at, topic, source, p in _audit_events(db, ("stack.write", "stack.archive"), since, until):
        if p.get("kind") in OWNER_KINDS and source != OWNER:
            bad.append(f"{_audit_stamp(at)} {source}: {topic} {p.get('ref')}")
    return not bad, bad or [f"{seen} instructions/ commit(s), all the owner's", *note]
