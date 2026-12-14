"""Shared pieces of the baseline indexers (plan 29 Task 4): bounded folder walks that ask the guard before any stat,
source versions, the stop flag, and chunking into about knowledge.chunk_tokens tokens.

Nothing here reads a file: indexers read only through lucy_guard.read() and run tools only through lucy_guard.run()."""
import os
import plistlib
import re
import stat as statmod

import lucytop.core.config as lucy_config
import lucytop.knowledge.guard as lucy_guard


MAX_LINKS = 32   # symlinks followed by stat() before giving up


def setting(key):
    return lucy_config.get("knowledge."+key)


def stopper(stop):
    """A callable for the stop flag: None (never), a threading.Event, or a callable returning true to stop."""
    if stop is None:
        return lambda: False
    return stop.is_set if hasattr(stop, "is_set") else stop


def folders(key):
    """The folders a setting lists (strlist), ~ expanded, as given (never resolved: the guard checks the real path)."""
    return [os.path.expanduser(str(p)) for p in (setting(key) or []) if str(p).strip()]


def version(st):
    """A file's source version: mtime (ns) and size."""
    return f"{st.st_mtime_ns}:{st.st_size}"


def stat(path):
    """The stat of what path leads to, or None: the guard's lexical check runs on the path, and on each symlink target
    (read with readlink, no stat), before any lstat touches it, so a never-read path (or a symlink straight into one)
    is never stat'ed. Folder symlinks inside a target are resolved by the kernel during the lstat (metadata only; every
    read still goes through the guard's checked primitive)."""
    path = os.path.abspath(os.fspath(path))
    for _ in range(lucy_config.number("knowledge.max_links", MAX_LINKS)):
        if lucy_guard.never(path):
            return None
        try:
            st = os.lstat(path)
            if not statmod.S_ISLNK(st.st_mode):
                return st
            path = os.path.normpath(os.path.join(os.path.dirname(path), os.readlink(path)))
        except OSError:
            return None
    return None


def is_dir(path):
    st = stat(path)
    return st is not None and statmod.S_ISDIR(st.st_mode)


def is_file(path):
    st = stat(path)
    return st is not None and statmod.S_ISREG(st.st_mode)


def walk(root, stop=None, depth=6, descend=None, files=None):
    """Paths under root, folders first-level before deeper ones: each entry is checked by the guard's lexical check
    before any stat (a symlink's target too, see stat()), symlinked folders are never followed, a folder that cannot be listed is skipped.
    descend(path, level) decides which folders to enter (default all, to depth); files(path) which files to yield
    (default all regular files and symlinks to them). stop is checked every knowledge.walk_batch entries."""
    stopped, batch, seen = stopper(stop), max(1, int(setting("walk_batch"))), 0
    root = os.fspath(root)
    if not is_dir(root):   # lexical check of root (and of a symlink's target) before anything touches it
        return
    queue = [(root, 0)]
    while queue:
        folder, level = queue.pop(0)
        try:
            with os.scandir(folder) as found:
                entries = sorted(found, key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            seen += 1
            if seen % batch == 0 and stopped():
                return
            if lucy_guard.never(entry.path):
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    if level+1 < depth and (descend is None or descend(entry.path, level+1)):
                        queue.append((entry.path, level+1))
                    continue
            except OSError:
                continue
            if not is_file(entry.path):   # a symlink's target is checked lexically before it is stat'ed
                continue
            if files is None or files(entry.path):
                yield entry.path


def parse_plist(data):
    """plistlib.loads, with any parse failure (ExpatError, InvalidFileException, AttributeError, IndexError, ...) as
    ValueError: one bad file is that file's error, never the pass's."""
    try:
        return plistlib.loads(data)
    except Exception as exc:
        raise ValueError(f"not a property list: {type(exc).__name__}") from None


def tokens(text):
    """A rough token count: a word or four characters, whichever is more."""
    return max(len(text.split()), len(text)//4)


def _pieces(paragraph, limit):
    """Cut one paragraph into pieces of at most about limit tokens, at word boundaries (an over-long word is cut)."""
    words = []
    for word in paragraph.split():
        words += [word[i:i+limit*4] for i in range(0, len(word), limit*4)] or [word]
    out, cur, size = [], [], 0
    for word in words:
        cost = max(1, len(word)//4)
        if cur and size+cost > limit:
            out.append(" ".join(cur))
            cur, size = [], 0
        cur.append(word)
        size += cost
    return out+([" ".join(cur)] if cur else [])


def pack(paragraphs, limit=None, head="", sep="\n\n"):
    """Paragraphs packed into chunks of about limit tokens (knowledge.chunk_tokens), joined by sep, each starting with
    head."""
    limit = max(8, int(limit or setting("chunk_tokens")))
    room = max(4, limit-tokens(head))
    out, cur = [], []
    for para in (p for p in paragraphs if p.strip()):
        for piece in ([para] if tokens(para) <= room else _pieces(para, room)):
            if cur and tokens(sep.join(cur+[piece])) > room:
                out.append(cur)
                cur = []
            cur.append(piece)
    if cur:
        out.append(cur)
    return [(head+"\n" if head else "")+sep.join(c) for c in out]


def paragraphs(text):
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def chunk(text, limit=None):
    """Plain text in chunks of about knowledge.chunk_tokens tokens, split at blank lines."""
    return pack(paragraphs(text), limit)


_HEADING = re.compile(r"(?m)^(?=#{1,6} )")


def chunk_markdown(text, limit=None):
    """Markdown in chunks of about knowledge.chunk_tokens tokens: a heading always starts a new chunk."""
    return [c for part in _HEADING.split(text) for c in pack(paragraphs(part), limit)]
