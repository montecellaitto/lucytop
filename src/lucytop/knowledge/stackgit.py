"""Versions in git (design 41, plan 42 T2): every Stacks change is a commit in a local git repo in the Stacks folder,
authored owner, lucy, luke or librarian. History, diff and revert come from git; a revert is a new commit.

The boundaries here are in code (security list; pinned in tests/structure/security.json "stacks.git"):
- ARGV: the only git command lines, as fixed tuples with {placeholders}. They run with shell=False, a bounded
  timeout (stacks.git_timeout, never above stacks.CAPS), and the minimal ENV (no system or global config, a scratch
  HOME, GIT_DIR and GIT_WORK_TREE pinned to the Stacks folder so no parent repo is ever found). PREFIX turns off
  repo hooks, fsmonitor, signing, auto gc and symlink checkout on every call; commits also pass --no-verify. "--"
  comes before every path (cat-file takes one object name "<hex rev>:<path>", which never reads as an option).
- Values are checked before they reach an argv: the author is in stacks.AUTHORS, a rev is hex, a path is relative,
  inside the folder and never under .git, the message is masked (store.mask_text) and one line ("lucy: write x").
- Adoption (open ruling 7): an empty folder is initialised and marked (stacks.MARKER); a folder carrying the marker is
  adopted; a git repo without the marker, or a non-empty folder without it, is refused with the reason.
- instructions/ (stacks.OWNER_KINDS) is committed only as the owner; a revert only through an owner door, as the owner.
- One fcntl lock per repo (in the data folder), waited for at most stacks.lock_wait: a caller that cannot get it is
  refused, never blocked.
- git missing or unusable (ruling 8): stacks.versioned() refuses every author but the owner before the disk is
  touched; the owner's writes continue unversioned (commit() returns None); status() gives the reason for Control.
- The owner's forget (doc 51 ruling (a)) is the only history rewrite: erase() removes a page, or one passage of it, from
  the tree AND from every commit, through the ERASE verbs of ARGV only (plumbing on a private temporary index, the
  rewritten commits keeping their authors, dates and messages), then expires the reflog and prunes the old objects. Only
  an owner door (erase.DOORS) calls it, after a ⚠ naming what it erases; never a voice."""
import fcntl
import hashlib
import os
import re
import shutil
import stat
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

import lucytop.core.config as lucy_config
import lucytop.knowledge.selfmod as lucy_selfmod
import lucytop.knowledge.stacks as lucy_stacks
import lucytop.plane.store as lucy_store

PREFIX = ("git", "--no-pager", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=", "-c", "commit.gpgsign=false",
          "-c", "gc.auto=0", "-c", "maintenance.auto=false", "-c", "core.symlinks=false",
          "-c", "core.attributesFile=/dev/null")
EMAIL = "{who}@lucytop.local"
ARGV = MappingProxyType({
    "version": ("version",),
    "init": ("init", "-q", "--initial-branch=main"),
    "add": ("add", "-A", "--", "{paths}"),
    "staged": ("diff", "--cached", "--quiet", "--no-ext-diff", "--", "{paths}"),
    "commit": ("-c", "user.name={who}", "-c", "user.email="+EMAIL, "commit", "-q", "--no-verify",
               "--author={who} <"+EMAIL+">", "-m", "{message}", "--", "{paths}"),
    "mv": ("mv", "--", "{src}", "{dst}"),
    "log": ("log", "-n", "{n}", "--format=%H%x1f%an%x1f%aI%x1f%s", "--", "{paths}"),
    "changes": ("log", "-n", "{n}", "--name-only", "--no-renames", "--format=%x1e%H%x1f%an%x1f%aI%x1f%s", "--", "{paths}"),
    "show": ("show", "--no-ext-diff", "--no-textconv", "--format=%H%x1f%an%x1f%aI%x1f%s", "{rev}", "--", "{path}"),
    "diff": ("diff", "--no-ext-diff", "--no-textconv", "{rev}", "--", "{path}"),
    "checkout": ("checkout", "-q", "{rev}", "--", "{path}"),
    "cat-file": ("cat-file", "blob", "{rev}:{path}"),
    "config": ("config", "--file", ".git/config", "--no-includes", "--name-only", "--list"),   # the repo's own names
    # doc 51 ruling (a), the owner's forget: the only history rewrite (erase()); add-only, pinned in security.json
    "rev-list": ("rev-list", "--reverse", "--topo-order", "HEAD", "--", "{paths}"),
    "commit-meta": ("cat-file", "commit", "{rev}"),
    "ls-tree": ("ls-tree", "-r", "-z", "--full-tree", "{rev}"),
    "read-tree": ("read-tree", "{rev}"),
    "rm-cached": ("rm", "--cached", "-q", "--ignore-unmatch", "--", "{paths}"),
    "hash-object": ("hash-object", "-w", "--stdin"),
    "update-index": ("update-index", "--add", "--cacheinfo", "{mode},{blob},{path}"),
    "write-tree": ("write-tree",),
    "commit-tree": ("commit-tree", "{tree}", "{parents}", "-F", "-"),
    "update-ref": ("update-ref", "refs/heads/main", "{rev}"),
    "reflog-expire": ("reflog", "expire", "--expire=now", "--expire-unreachable=now", "--all"),
    "prune": ("gc", "--prune=now", "-q"),
    # Beta 3 M1b, backups: the whole history as one file, and back into a new folder (storage/backup.py)
    "bundle": ("bundle", "create", "-q", "{file}", "main"),
    "unbundle": ("fetch", "-q", "--no-tags", "--update-head-ok", "{file}", "+refs/heads/main:refs/heads/main"),
    "reset": ("reset", "-q", "--hard", "main"),
})
ERASE = ("rev-list", "commit-meta", "ls-tree", "read-tree", "rm-cached", "hash-object", "update-index", "write-tree",
         "commit-tree", "update-ref", "reflog-expire", "prune")   # the verbs only erase() runs
ENV = ("PATH", "HOME", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_DIR", "GIT_WORK_TREE", "GIT_TERMINAL_PROMPT",
       "LC_ALL", "GIT_LITERAL_PATHSPECS")
ERASE_ENV = (   # erase() only: a private temporary index, and a rewritten commit's own author and committer
       "GIT_INDEX_FILE", "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_AUTHOR_DATE", "GIT_COMMITTER_NAME",
       "GIT_COMMITTER_EMAIL", "GIT_COMMITTER_DATE")
UNKNOWN = "unknown"   # commit()'s answer when the commit was made but its id could not be read
REV = re.compile(r"[0-9a-f]{7,40}")
ODD = ("*", "?", "[", "]", "\\", "\0", "\n", "\r")   # never in a path git sees (with GIT_LITERAL_PATHSPECS as well)
# A repo config that sets one of these could run a program or read another file: the folder is never used then.
UNSAFE_CONFIG = re.compile(r"^(filter\.|include|core\.(hookspath|fsmonitor|askpass|sshcommand)$)")
LOG_CAP = 500           # entries one log() returns at most
MESSAGE_CHARS = 200     # a commit subject's length at most (after "<who>: ")
IGNORED = (".DS_Store",)   # Finder's own file: never makes a folder "non-empty"
Refused = lucy_stacks.Refused


class Entry(NamedTuple):
    sha: str
    author: str
    at: str
    subject: str


# Values and argv ----------------------------------------------------------------------------------------------------

def _author(who):
    if who != "mike" and who not in lucy_stacks.AUTHORS:
        raise Refused(f"author must be one of {', '.join(lucy_stacks.AUTHORS)}, not {who!r}")
    return who


def _rev(rev):
    if not isinstance(rev, str) or not REV.fullmatch(rev):
        raise Refused(f"not a commit id: {rev!r}")
    return rev


def _rel(root, path):
    """A path as git sees it: relative to root, inside it, never .git or an option."""
    p = Path(path)
    if p.is_absolute():
        try:
            p = p.relative_to(root)
        except ValueError:
            raise Refused(f"{path}: outside the Stacks folder") from None
    parts = p.parts
    if not parts or any(part in ("", ".", "..") for part in parts) or parts[0] == ".git" or parts[0].startswith("-"):
        raise Refused(f"{path}: not a Stacks path")
    if any(ch in str(p) for ch in ODD):
        raise Refused(f"{path!r}: not a Stacks path (wildcards, backslashes and control characters are refused)")
    return p.as_posix()


def subject(who, message):
    """The commit message: masked, its first line only, capped, after "<who>: "."""
    line = next((s.strip() for s in lucy_store.mask_text(str(message or ""))[0].splitlines() if s.strip()), "")
    if not line:
        raise Refused("a commit needs a message")
    return f"{_author(who)}: {line[:MESSAGE_CHARS]}"


def argv(verb, **values):
    """The full command line for verb (PREFIX + ARGV[verb]) with values put in: {paths} expands to one word per path;
    any other placeholder is replaced inside its word. A list, for subprocess.run(shell=False)."""
    out = list(PREFIX)
    for word in ARGV[verb]:
        if word in ("{paths}", "{parents}"):   # one word per value (parents: "-p <sha>" pairs)
            out.extend(values.get(word[1:-1]) or ())
        else:
            out.append(word.format(**values) if "{" in word else word)
    return out


def timeout():
    """Seconds one git call may take: stacks.git_timeout, never above stacks.CAPS."""
    return max(1.0, min(float(lucy_config.number("stacks.git_timeout", 10)), lucy_stacks.CAPS["git_timeout"]))


def _git():
    return shutil.which("git")


_USABLE = {}   # git path -> None (works) or the reason it does not


def _env(root, read_only=False):
    """git's environment; read_only (--audit): HOME is the repo's own .git, nothing is made or chmodded."""
    home = Path(root)/".git" if read_only else lucy_config.private_folder(lucy_config.data_dir()/"stacks-git-home")
    return {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_DIR": str(Path(root)/".git"), "GIT_WORK_TREE": str(root),
            "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", "GIT_LITERAL_PATHSPECS": "1",
            **({"GIT_OPTIONAL_LOCKS": "0"} if read_only else {})}   # a read never refreshes the index


def _run(root, verb, ok=(0,), read_only=False, env=None, input=None, **values):
    """One ARGV line; env: ERASE_ENV names (erase() only); input: bytes on stdin (else none)."""
    exe = _git()
    if not exe:
        raise Refused("git is missing (install the Xcode command line tools)")
    words = argv(verb, **values)
    words[0] = exe
    started = time.time()
    try:
        extra = {k: str(v) for k, v in (env or {}).items() if k in ERASE_ENV}
        got = subprocess.run(words, shell=False, cwd=str(root), env={**_env(root, read_only), **extra}, capture_output=True,
                             timeout=timeout(), **({"input": input} if input is not None else {"stdin": subprocess.DEVNULL}))
        if isinstance(got.stdout, bytes):   # bytes again: .encode(..., "surrogateescape")
            got.stdout = got.stdout.decode("utf-8", errors="surrogateescape")
        if isinstance(got.stderr, bytes):
            got.stderr = got.stderr.decode("utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        if not read_only:   # a read never made an index.lock to clean
            _stale_lock(root, started)
        raise Refused(f"git {verb} took longer than {timeout():g}s (stacks.git_timeout)") from None
    except OSError as exc:
        raise Refused(f"git {verb} did not start: {exc}") from None
    if got.returncode not in ok:
        tail = (got.stderr or got.stdout or "").strip().splitlines()
        raise Refused(f"git {verb} failed: {tail[-1] if tail else got.returncode}")
    return got


_CLEARED = []   # a stale index.lock cleared: journaled once per process


def _stale_lock(root, started):
    """After a timed-out call (subprocess.run killed it; callers hold the repo lock, so no other LucyTop git runs
    here): remove .git/index.lock when that call made it (a regular file no older than the call). An older lock is
    another git's and is left alone. One unlink, journaled once."""
    lock = Path(root)/".git"/"index.lock"
    try:
        st = os.lstat(lock)
    except OSError:
        return
    if not stat.S_ISREG(st.st_mode) or st.st_mtime < started-1:
        return
    try:
        os.unlink(lock)
    except OSError:
        return
    if not _CLEARED:
        _CLEARED.append(str(lock))
        try:
            import lucytop.plane.journal as lucy_journal
            lucy_journal.record("librarian", "finding", f"Stacks: cleared a stale git index.lock after a timeout ({lock})")
        except Exception:   # the journal is best effort here: never fail the refusal over it
            pass


def status():
    """Why Stacks changes are not versioned now ("" when they are): git missing or unusable (ruling 8)."""
    exe = _git()
    if not exe:
        return "git is missing (install the Xcode command line tools): changes are not versioned"
    if exe not in _USABLE:
        try:
            _run(Path(lucy_config.data_dir()), "version")
            _USABLE[exe] = None
        except Refused as exc:
            _USABLE[exe] = str(exc)
    return f"{_USABLE[exe]}: changes are not versioned" if _USABLE[exe] else ""


def available():
    """True when git works here. Autonomous writers stop when it does not (there would be no revert)."""
    return not status()


# The lock and adoption ----------------------------------------------------------------------------------------------

@contextmanager
def locked(root):
    """One fcntl lock per repo (a file in the data folder keyed by the folder's path), waited for at most
    stacks.lock_wait (never above stacks.CAPS); refused past that, never blocked."""
    data = lucy_config.private_folder(lucy_config.data_dir())
    name = data/f"stacks-git-{hashlib.sha256(os.fsencode(str(root))).hexdigest()[:12]}.lock"
    wait = min(float(lucy_config.number("stacks.lock_wait", 5.0)), lucy_stacks.CAPS["lock_wait"])
    fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    deadline = time.monotonic()+wait
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise Refused("the Stacks repo is busy (another git call holds its lock)") from None
                time.sleep(0.02)
        yield root
    finally:
        os.close(fd)


def _files(root):
    """Every file in root (relative, posix), .git left out; symlinks count as files and are never followed."""
    out = []
    for top, dirs, files in os.walk(root, followlinks=False):
        if Path(top) == Path(root):
            dirs[:] = [d for d in dirs if d != ".git"]
        out += [(Path(top)/name).relative_to(root).as_posix() for name in files if name not in IGNORED]
        out += [(Path(top)/d).relative_to(root).as_posix() for d in dirs if os.path.islink(Path(top)/d)]
    return out


def _safe_config(dot):
    """Refuse a repo whose own config sets an UNSAFE_CONFIG name, read by git itself (ARGV "config": that one file,
    includes never followed), so every form git accepts is seen; a config git cannot read is refused too."""
    cfg = dot/"config"
    if os.path.islink(cfg):
        raise Refused(f"{cfg}: a symlink; this folder is not adopted")
    if not os.path.lexists(cfg):
        return
    names = _run(dot.parent, "config").stdout.split()
    bad = sorted({n.lower() for n in names if UNSAFE_CONFIG.match(n.lower())})
    if bad:
        raise Refused(f"{cfg} sets {', '.join(bad)}: this folder is not adopted")


def _ensure(root):
    root = Path(root)
    marker, dot = root/lucy_stacks.MARKER, root/".git"
    for p in (marker, dot):
        if os.path.islink(p):
            raise Refused(f"{p}: a symlink; this folder is not adopted")
    has_marker, has_git = os.path.lexists(marker), os.path.lexists(dot)
    if has_marker and not marker.is_file():
        raise Refused(f"{marker}: not a file; this folder is not adopted")
    if has_git and not stat.S_ISDIR(os.lstat(dot).st_mode):
        raise Refused(f"{dot}: not a folder (a gitfile points elsewhere); this folder is not adopted")
    if has_git and has_marker:
        _safe_config(dot)
        return root
    if has_git:
        raise Refused(f"{root}: a git repo LucyTop did not make (no {lucy_stacks.MARKER}): never adopted; "
                      f"point stacks.folder at an empty folder")
    others = sorted(set(_files(root)) - {lucy_stacks.MARKER})
    if not has_marker:
        if others:
            raise Refused(f"{root} is not empty and carries no {lucy_stacks.MARKER}: not adopted; point stacks.folder "
                          f"at an empty folder, or add the marker file to adopt this one")
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("LucyTop Stacks: this folder is versioned by LucyTop (knowledge/stackgit.py).\n")
    _run(root, "init")
    _safe_config(dot)
    first = [lucy_stacks.MARKER, *others]
    _run(root, "add", paths=first)
    _run(root, "commit", who=lucy_stacks.OWNER, message=subject(lucy_stacks.OWNER, "start the Stacks repo"), paths=first)
    return root


def ensure(root=None):
    """Make root (default stacks.folder()) LucyTop's Stacks repo, or refuse it: an empty folder is marked and
    initialised; a marked folder is adopted (its files committed by the owner); a foreign repo or an unmarked non-empty
    folder is refused with the reason (open ruling 7). Returns root."""
    root = Path(root or lucy_stacks.folder())
    with locked(root):
        return _ensure(root)


# Commits, history, revert -------------------------------------------------------------------------------------------

def _commit(root, rels, who, message):
    _run(root, "add", paths=rels)
    if _run(root, "staged", ok=(0, 1), paths=rels).returncode == 0:
        return None   # nothing changed
    _run(root, "commit", who=who, message=subject(who, message), paths=rels)   # these paths only, never the whole index
    try:   # saved: the commit's exit status alone decides; its id is read apart
        return _run(root, "log", n="1", paths=[]).stdout.split("\x1f", 1)[0].strip() or UNKNOWN
    except Refused:
        return UNKNOWN


def commit(root, paths, *, author, message):
    """Commit paths (relative to root, or absolute inside it) as author: the stacks.write/archive hook. Returns the new
    commit id, or None when nothing changed or git is not usable here (status() says why). A non-owner commit that
    touches an owner-only kind (instructions/) is refused. The first commit adopts the folder (ensure)."""
    _author(author)
    root = Path(root)
    rels = [_rel(root, p) for p in paths]
    if not rels:
        raise Refused("a commit needs at least one path")
    if author == "mike" and set(rels)-{"self/mike.md", "self/dials.toml"}:
        raise Refused("Mike may only commit his perceptions and watched dials")
    if author != lucy_stacks.OWNER:
        for rel in rels:
            parts = rel.split("/")
            kind = parts[1] if parts[0] == lucy_stacks.ARCHIVE and len(parts) > 1 else parts[0]
            if kind == "self" and author not in ("mike","librarian"):
                raise Refused("only the owner, Mike and the librarian version the self")
            if kind in lucy_stacks.OWNER_KINDS:
                raise Refused(f"{kind}/ is owner-only: {author} never commits there")
    if not available():
        return None
    with locked(root):
        _ensure(root)   # adopted already by stacks.versioned() before the disk was touched; re-checked here
        return _commit(root, rels, author, message)


def _parse_log(text):
    out = []
    for line in text.splitlines():
        bits = line.split("\x1f")
        if len(bits) == 4:
            out.append(Entry(*bits))
    return out


def log(path=None, n=20, *, root=None):
    """The newest n commits (at most LOG_CAP), for one page when path is given: [Entry(sha, author, at, subject)]."""
    root = Path(root or lucy_stacks.folder())
    n = max(1, min(int(n), LOG_CAP))
    if not available() or not os.path.isdir(root/".git"):
        return []
    with locked(root):
        return _parse_log(_run(root, "log", n=str(n), paths=[_rel(root, path)] if path else []).stdout)


def changes(n=20, *, root=None, read_only=False):
    """The newest n commits (at most LOG_CAP) with the pages each touched: [(Entry, [paths])] (plan 42 T10: Control's
    recent changes and --stacks log). An archive move names both paths; a commit's paths keep git's order. read_only
    (--audit): no lock (git log needs none), no probe and no folder made or chmodded: it only reads."""
    root = Path(root or lucy_stacks.folder())
    n = max(1, min(int(n), LOG_CAP))
    if read_only:
        if not _git() or not os.path.isdir(root/".git"):
            return []
        text = _run(root, "changes", read_only=True, n=str(n), paths=[]).stdout
    else:
        if not available() or not os.path.isdir(root/".git"):
            return []
        with locked(root):
            text = _run(root, "changes", n=str(n), paths=[]).stdout
    out = []
    for block in text.split("\x1e"):
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        head = _parse_log(lines[0])
        if head:
            out.append((head[0], [line.strip() for line in lines[1:]]))
    return out


def show(rev, path, *, root=None):
    """The commit rev and its change to path (header line, then the patch)."""
    root = Path(root or lucy_stacks.folder())
    with locked(root):
        return _run(root, "show", rev=_rev(rev), path=_rel(root, path)).stdout


def diff(rev, path, *, root=None):
    """How path differs now from commit rev (a unified diff; "" when the same)."""
    root = Path(root or lucy_stacks.folder())
    with locked(root):
        return _run(root, "diff", rev=_rev(rev), path=_rel(root, path)).stdout


def revert(path, rev, *, by):
    """Put a page back to its text at commit rev, exactly, as a new commit authored owner. Only an owner door
    (selfmod.OWNER_DOORS) reverts; a voice proposes instead. An uncommitted edit to the page (the owner's $EDITOR) is
    committed first, so nothing is lost. Returns the new commit id (None when the page already has that text)."""
    if by not in lucy_selfmod.OWNER_DOORS:
        raise Refused(f"a revert is the owner's (from {', '.join(lucy_selfmod.OWNER_DOORS)}), not {by!r}'s: propose it instead")
    rev = _rev(rev)
    root, parts = lucy_stacks._confined(path)
    if parts[0] == lucy_stacks.ARCHIVE:
        raise Refused("archived pages are read-only (archive is a move, never a write)")
    rel = "/".join(parts)
    reason = status()
    if reason:
        raise Refused(reason)
    owner = lucy_stacks.OWNER
    with lucy_stacks.locked(root), locked(root):
        _ensure(root)
        if os.path.lexists(root.joinpath(*parts)):
            _commit(root, [rel], owner, f"keep the edit to {rel[:-3]} before a revert")
        _run(root, "cat-file", rev=rev, path=rel)   # refused here when the page did not exist at rev
        _run(root, "checkout", rev=rev, path=rel)
        made = _commit(root, [rel], owner, f"revert {rel[:-3]} to {rev[:12]}")
    try:   # the owner put this text back through an owner door: its fixed text is the owner's (stacks.record_fixed)
        lucy_stacks.record_fixed(rel, root.joinpath(*parts).read_bytes(), by)
    except OSError:
        pass
    return made


# The owner's forget: the only history rewrite (doc 51 ruling (a)) ----------------------------------------------------

def _variants(rel, names):
    """The page rel and its archived copies (archive/<kind>/<slug>.md, archive/<kind>/<slug> (n).md) among names."""
    stem = rel[:-3] if rel.endswith(".md") else rel
    arch = f"{lucy_stacks.ARCHIVE}/{stem}"
    return [n for n in names if n == rel or n == arch+".md" or (n.startswith(arch+" (") and n.endswith(").md"))]


def _tree(root, rev):
    """{path: (mode, blob)} of commit rev's files."""
    out = {}
    for entry in _run(root, "ls-tree", rev=rev).stdout.split("\0"):
        head, _, path = entry.partition("\t")
        bits = head.split()
        if path and len(bits) == 3 and bits[1] == "blob":
            out[path] = (bits[0], bits[2])
    return out


def _meta(root, rev):
    """(parents, author env, message) of commit rev, read with cat-file commit (its raw header)."""
    text = _run(root, "commit-meta", rev=rev).stdout
    head, _, message = text.partition("\n\n")
    parents, env = [], {}
    for line in head.splitlines():
        key, _, value = line.partition(" ")
        if key == "parent":
            parents.append(value.strip())
        elif key in ("author", "committer"):
            name, _, rest = value.partition(" <")
            email, _, when = rest.partition("> ")
            who = "AUTHOR" if key == "author" else "COMMITTER"
            env.update({f"GIT_{who}_NAME": name, f"GIT_{who}_EMAIL": email, f"GIT_{who}_DATE": "@"+when.strip()})
    return parents, env, message


def _cut(text, passages):
    for p in passages:
        text = text.replace(p, "")
    return text


def erase(rel, *, by, passages=(), root=None):
    """The owner's forget of a Stacks page (passages empty: the page and its archived copies) or of passages in it:
    removed from the tree AND from every commit that held them (the rewritten commits keep their authors, dates and
    messages; a whole page's path in a message becomes "(forgotten)"), then the reflog expired and the old objects
    pruned, so no commit, blob or reflog entry of it remains. Only an owner door (knowledge/erase.DOORS) erases.
    Returns {"commits": rewritten, "paths": [paths erased or cut]}; nothing rewritten when no commit held it."""
    import lucytop.knowledge.erase as lucy_erase
    if by not in lucy_erase.DOORS:
        raise Refused(f"erasing Stacks history is the owner's (from {', '.join(lucy_erase.DOORS)}), not {by!r}'s")
    root = Path(root or lucy_stacks.folder())
    rel = _rel(root, rel)
    passages = [p for p in (lucy_store.mask_text(str(x))[0] for x in passages or ()) if p.strip()]
    reason = status()
    if reason:
        raise Refused(reason)
    home = lucy_config.private_folder(lucy_config.data_dir()/"stacks-git-home")
    index = home/f"erase-{os.getpid()}.index"
    with lucy_stacks.locked(root), locked(root):
        _ensure(root)
        names = {p for p in _files(root)}
        touched = _variants(rel, names)
        for name in touched:   # the tree first: the page gone, or its passages cut
            path = root/name
            if passages:
                data = path.read_bytes().decode("utf-8", "surrogateescape")
                path.write_bytes(_cut(data, passages).encode("utf-8", "surrogateescape"))
            else:
                path.unlink()
        stem = rel[:-3] if rel.endswith(".md") else rel
        arch = f"{lucy_stacks.ARCHIVE}/{stem}"
        try:   # every commit from the first that held the page (or its archived copies) on
            hist = [c for c in _run(root, "rev-list", paths=[rel, arch+".md"]).stdout.split() if REV.fullmatch(c)]
            every = [c for c in _run(root, "rev-list", paths=[]).stdout.split() if REV.fullmatch(c)]
        except Refused:
            hist, every = [], []
        archived = any(n.startswith(arch+" (") for n in names)
        first = every.index(hist[0]) if hist else (0 if archived and every else None)
        mapped, done, paths = {}, 0, set(touched)
        if first is not None:
            try:
                for old in every[first:]:
                    parents, env, message = _meta(root, old)
                    tree = _tree(root, old)
                    mine = _variants(rel, tree)
                    _run(root, "read-tree", env={"GIT_INDEX_FILE": index}, rev=old)
                    if mine and not passages:
                        _run(root, "rm-cached", env={"GIT_INDEX_FILE": index}, paths=mine)
                    for name in mine if passages else ():
                        mode, blob = tree[name]
                        data = _run(root, "cat-file", rev=old, path=name).stdout
                        cut = _cut(data, passages)
                        if cut != data:
                            new = _run(root, "hash-object", input=cut.encode("utf-8", "surrogateescape")).stdout.strip()
                            _run(root, "update-index", env={"GIT_INDEX_FILE": index}, mode=mode, blob=new, path=name)
                    paths |= set(mine)
                    made = _run(root, "write-tree", env={"GIT_INDEX_FILE": index}).stdout.strip()
                    if not passages:
                        for name in sorted(set(mine) | {rel}, key=len, reverse=True):
                            message = message.replace(name[:-3] if name.endswith(".md") else name, "(forgotten)")
                    words = [w for p in parents for w in ("-p", mapped.get(p, p))]
                    mapped[old] = _run(root, "commit-tree", env=env, input=message.encode("utf-8", "surrogateescape"),
                                       tree=made, parents=words).stdout.strip()
                    done += 1
                if mapped:
                    _run(root, "update-ref", rev=mapped[every[-1]])
                    _run(root, "read-tree", rev="HEAD")   # the real index follows the rewritten head
                    _run(root, "reflog-expire")
                    for stale in ("ORIG_HEAD", "FETCH_HEAD"):
                        (root/".git"/stale).unlink(missing_ok=True)
                    _run(root, "prune")
            finally:
                index.unlink(missing_ok=True)
    return {"commits": done, "paths": sorted(paths)}


def bundle(file):
    """Every commit of the Stacks in one file, for a backup. False when git is missing or nothing was committed yet."""
    root = lucy_stacks.folder()
    if not (root/".git").is_dir() or status():
        return False
    with lucy_stacks.locked(root), locked(root):
        if not (root/".git"/"refs"/"heads"/"main").is_file() and not (root/".git"/"packed-refs").is_file():
            return False
        _run(root, "bundle", file=str(file))
    os.chmod(file, 0o600)
    return True


def unbundle(file, root):
    """A bundle's history and pages, into the empty folder root."""
    _run(root, "init")
    _run(root, "unbundle", file=str(file))
    _run(root, "reset")
