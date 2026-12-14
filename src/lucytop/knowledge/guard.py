"""The guard every indexer goes through before touching a file or running a tool (design 26 §4.3, plan 29 Task 3).

A security list, so it lives in code (never in config; knowledge.* settings only tune sizes and time limits):
- NEVER: places never read, listed or stored. Patterns starting with ~/ are HOME-relative, with / absolute (each a
  place and everything under it); any other pattern is a name matched against every path component. Paths are
  compared NFC-normalised and, on macOS, case-folded (APFS is case- and normalisation-insensitive). The path parts of Lazy's SENSITIVE (NAME_RULES) and the secret shapes
  of SECRET_RULES (a path that masking would change) are refused too, reused from their modules, never copied.
- allowed(path, purpose): (1) lexical check of the path as given (no syscall on it), which the walk also uses on a
  name before any stat; (2) realpath, re-checked with HOME and the data folder resolved too (/var -> /private/var);
  (3) lstat of the real path: a regular file (or for "list" a folder), not an iCloud dataless placeholder, and for
  "read" at most knowledge.max_file_kb ("tail": any size; read(tail=True) takes only its last max_file_kb). FIFOs, sockets and devices are refused before anything opens them.
- TOOLS: the only programs an indexer runs, each an argv builder with fixed argument shapes; run() is the only way
  to start one (own process group, stdin closed, bounded time, capped output, the whole group killed at the end).
  mandoc is handed the checked file's text as /dev/fd/N (gzip unpacked, roff instructions that read files dropped and
  .so includes resolved here through the guard), never a path it would reopen; every tool runs in an empty folder.
- read(): the one read primitive (checked, opened O_NOFOLLOW|O_NONBLOCK, fstat and the kernel's path re-checked, capped).
- clean(): decode, strip man overstrike, mask private key blocks, then store.mask_text, before anything is chunked,
  embedded or stored."""
import errno
import fcntl
import fnmatch
import os
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
import zlib
from pathlib import Path

import lucytop.core.config as lucy_config
from lucytop.core.secrets import clean as secret_clean
from lucytop.lazy.catalog import SENSITIVE

SF_DATALESS = 0x40000000   # macOS st_flags: an iCloud placeholder whose contents are fetched on first read

_BROWSERS = ("com.apple.Safari", "com.google.Chrome", "org.mozilla.firefox", "com.brave.Browser", "com.microsoft.edgemac",
             "company.thebrowser.Browser", "org.chromium.Chromium")
_VAULTS = ("com.agilebits.onepassword", "com.1password.1password", "com.bitwarden.desktop", "org.keepassxc.keepassxc")
NEVER = (
    # keys, tokens and credentials
    "~/.ssh", "~/.gnupg", "~/.aws", "~/.config/gcloud", "~/.kube", "~/.docker/config.json", "~/.netrc", "~/.claude",
    "~/.config/gh", "~/.password-store", "~/.local/share/keyrings", "~/.pypirc", "~/.azure", "~/.config/op",
    "~/.vault-token", "~/.oci", "~/.config/doctl",
    ".env*", "*.pem", "*.key", "*.p12", "*.kdbx", "*.keystore", "id_*", ".npmrc", ".git-credentials", ".pgpass",
    ".netrc", "*.keychain", "*.keychain-db",
    # keychains and macOS private stores
    "~/Library/Keychains", "/Library/Keychains", "/System/Library/Keychains", "/private/var/db/SystemKeychain",
    "~/Library/Mail", "~/Library/Messages", "~/Library/Containers", "~/Library/Group Containers", "~/Library/Cookies",
    # password managers
    "~/Library/Application Support/1Password", "~/Library/Application Support/Bitwarden",
    "~/Library/Application Support/KeePassXC", "~/.config/Bitwarden", "~/.config/keepassxc",
    *(f"~/Library/Preferences/{bundle}*" for bundle in _VAULTS),
    # browser profiles
    "~/Library/Safari", "~/Library/Application Support/Google/Chrome", "~/Library/Application Support/Firefox",
    "~/Library/Application Support/BraveSoftware", "~/Library/Application Support/Microsoft Edge",
    "~/Library/Application Support/Arc", "~/Library/Application Support/Chromium",
    *(f"~/Library/Preferences/{bundle}*" for bundle in _BROWSERS),
    # LucyTop's own data (the configured data folder is refused as well, wherever paths.data_dir puts it)
    "~/Library/Application Support/LucyTop",
)


def _alternatives(pattern):
    """Top-level alternatives of SENSITIVE's (?i)(?:a|b|...) group, split with escapes, groups and classes respected."""
    body = re.sub(r"^\(\?i\)\(\?:", "", pattern)[:-1]
    out, depth, klass, cur, i = [], 0, False, "", 0
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            cur, i = cur+body[i:i+2], i+2
            continue
        if klass:
            klass = ch != "]"
        elif ch == "[":
            klass = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "|" and depth == 0:
            out.append(cur)
            cur, i = "", i+1
            continue
        cur, i = cur+ch, i+1
    return out+[cur]


# The path parts of SENSITIVE (a dotenv file, an .ssh folder, a keychain, credentials), chosen from its alternatives:
# if SENSITIVE stops naming one of them, the import fails instead of the guard quietly losing it.
_PATH_PARTS = (r"\.env\b", r"\.ssh/", "keychain", "credentials")
_PICKED = [alt for alt in _alternatives(SENSITIVE.pattern) if alt in _PATH_PARTS]
assert sorted(_PICKED) == sorted(_PATH_PARTS), f"SENSITIVE lost a path part: {sorted(set(_PATH_PARTS)-set(_PICKED))}"
NAME_RULES = re.compile("(?i)"+"|".join(_PICKED))


class Refused(ValueError):
    """A tool, argument or path the guard does not allow."""


class UnsafePage(RuntimeError):
    """A man page whose sanitised text fails its own final check: never handed to a tool (counted as an error)."""


# Paths are compared in one canonical form: NFC, and on macOS also case-folded (APFS/HFS+ are case-insensitive by
# default and fold ſ to s, K to k; str.casefold does too). Folding on a case-sensitive volume only refuses more.
_FOLD = sys.platform == "darwin"


def _canon(text):
    text = unicodedata.normalize("NFC", text)
    return text.casefold() if _FOLD else text


_ROOTS = {}


STACKS = "stacks folder"   # never(): the Stacks folder (plan 42 T3); only the Stacks indexer reads it (T4a's exception)


def _roots():
    """HOME, the data folder and the Stacks folder (stacks.folder, empty: inside the data folder), as given and
    resolved, in canonical form (cached per HOME, data folder and stacks.folder)."""
    home, data = str(Path.home()), str(lucy_config.data_dir())
    raw = str(lucy_config.get("stacks.folder", "") or "").strip()
    key = (home, data, raw)
    if key not in _ROOTS:
        _ROOTS.clear()
        stacks = os.path.abspath(os.path.expanduser(raw)) if raw else os.path.join(os.path.abspath(data), "stacks")
        _ROOTS[key] = ({_canon(home), _canon(_kernel_path(home))}, {_canon(data), _canon(_kernel_path(data))},
                       {_canon(stacks), _canon(os.path.realpath(stacks))})
    return _ROOTS[key]


def _kernel_path(path):
    """The path as the kernel spells it (macOS F_GETPATH, Linux /proc/self/fd), else realpath; for HOME and the data
    folder only (they are opened as folders, never read)."""
    real = os.path.realpath(path)
    try:
        fd = os.open(real, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_DIRECTORY", 0) | os.O_CLOEXEC)
    except OSError:
        return real
    try:
        return _fd_path(fd) or real
    finally:
        os.close(fd)


def _fd_path(fd):
    if hasattr(fcntl, "F_GETPATH"):
        try:
            return os.fsdecode(fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).split(b"\0", 1)[0])
        except OSError:
            return None
    try:
        return os.readlink(f"/proc/self/fd/{fd}")
    except OSError:
        return None


def _under(path, base):
    return path == base or path.startswith(base.rstrip(os.sep)+os.sep)


def _prefix(parts, pattern_parts):
    return len(parts) >= len(pattern_parts) and all(fnmatch.fnmatchcase(p, q) for p, q in zip(parts, pattern_parts))


_PATTERNS = [(p, _canon(p)) for p in NEVER]


def _extra():
    """knowledge.guard.extra_never_read: more never-read patterns (same forms as NEVER), added after the built-in
    ones. Config can only add: NEVER, NAME_RULES and the data folder are checked first and no setting can drop
    them. An unreadable or malformed setting adds nothing."""
    try:
        extra = lucy_config.get("knowledge.guard.extra_never_read")
    except Exception:
        return []
    if not isinstance(extra, (list, tuple)):
        return []
    return [(str(p), _canon(str(p))) for p in extra if isinstance(p, str) and p.strip()]


def _check(text, homes, data, stacks=()):
    """Why an absolute, normalised path text is refused, or None. Pure string work: no syscall on the path. Every
    other reason wins over STACKS, so a Stacks folder in a never-read place is still refused as such."""
    if secret_clean(text) != text:
        return "secret in path"
    text = _canon(text)
    if any(_under(text, d) for d in data):
        return "data folder"
    parts = Path(text).parts[1:]
    rel = [Path(text).relative_to(h).parts for h in homes if _under(text, h) and text != h]
    for pattern, folded in _PATTERNS+_extra():
        if folded.startswith("~/"):
            hit = any(_prefix(r, Path(folded[2:]).parts) for r in rel)
        elif folded.startswith("/"):
            hit = _prefix(parts, Path(folded).parts[1:])
        else:
            hit = any(fnmatch.fnmatchcase(p, folded) for p in parts)
        if hit:
            return f"never: {pattern}"
    found = NAME_RULES.search(text+"/")
    if found:
        return f"never: {found.group(0)}"
    return STACKS if any(_under(text, s) for s in stacks) else None


def never(path):
    """The lexical check alone: why this path (as given, not resolved) is never read, or None. No syscall touches it,
    so a walk calls this on each entry before any stat."""
    try:
        return _check(os.path.abspath(os.fspath(path)), *_roots())
    except Exception:   # fail closed: a path that cannot be checked counts as never-read
        return "check failed"


def access_key(path):
    """The meta key recording that macOS refused a folder: access.<first folder under HOME>, else access.<parent>."""
    text = os.path.abspath(os.fspath(path))
    for home in sorted({str(Path.home()), os.path.realpath(Path.home())}, key=len, reverse=True):
        if _under(text, home) and text != home:
            return "access."+Path(text).relative_to(home).parts[0]
    return "access."+os.path.dirname(text)


def _refused_access(path, meta):
    if meta is not None:
        meta[access_key(path)] = "needed"
    return "access"


def _vet(path, purpose, meta, check=None):
    """(why, fd, canonical path): why is None when allowed, and then fd is open on the checked file (the caller
    closes it). Order: lexical check; realpath and re-check; lstat (type, links, dataless) before any open; open with
    O_NOFOLLOW|O_NONBLOCK (a swapped-in symlink fails, a FIFO cannot block); fstat must be the same file; the
    kernel's own spelling of the open file is checked once more; then the size cap."""
    try:
        roots = _roots()
        check = check or (lambda text: _check(text, *roots))
        why = check(os.path.abspath(os.fspath(path)))
    except Exception:   # fail closed
        return "check failed", None, None
    if why:
        return why, None, None
    try:
        real = os.path.realpath(os.fspath(path), strict=True)
    except PermissionError:
        return _refused_access(path, meta), None, None
    except OSError as exc:   # missing, not a folder, a symlink loop
        return (_refused_access(path, meta) if exc.errno in (errno.EPERM, errno.EACCES) else "missing"), None, None
    except Exception:        # fail closed: a path that cannot be resolved is never read
        return "cannot canonicalise", None, None
    try:
        why = check(real)
    except Exception:
        return "check failed", None, None
    if why:
        return why, None, None
    try:
        st = os.lstat(real)
    except PermissionError:
        return _refused_access(path, meta), None, None
    except OSError:
        return "missing", None, None
    why = _kind(st, purpose)
    if why:
        return why, None, None
    try:
        fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except PermissionError:
        return _refused_access(path, meta), None, None
    except OSError as exc:
        return ("changed" if exc.errno == errno.ELOOP else "missing"), None, None
    canon = None
    try:   # fail closed: anything that goes wrong after the open refuses the file
        now = os.fstat(fd)
        if (now.st_dev, now.st_ino) != (st.st_dev, st.st_ino):
            why = "changed"
        else:
            why = _kind(now, purpose)
        if not why:
            canon = _fd_path(fd)
            why = check(canon) if canon else "cannot canonicalise"
        if not why and purpose == "read" and now.st_size > _cap():
            why = "too big"
    except OSError:
        why = "missing"
    except Exception:
        why = "check failed"
    if why:
        os.close(fd)
        return why, None, None
    return None, fd, canon


def _kind(st, purpose):
    mode = st.st_mode
    if not (stat.S_ISREG(mode) or (purpose == "list" and stat.S_ISDIR(mode))):
        return "not a regular file"
    if getattr(st, "st_flags", 0) & SF_DATALESS:
        return "dataless"
    if stat.S_ISREG(mode) and st.st_nlink > 1:   # another name, maybe in a never-read place, cannot be ruled out
        return "hard link"
    if purpose == "read" and st.st_size > _cap():
        return "too big"
    return None


def _cap():
    return int(lucy_config.get("knowledge.max_file_kb"))*1024


def allowed(path, purpose="read", meta=None):
    """(True, "ok") when an indexer may read (purpose "read") or list/inspect (purpose "list") this path, else
    (False, reason). Reasons: "never: <pattern>", "data folder", "secret in path", "missing", "access" (macOS refused:
    meta, when given, gets access.<folder> = "needed"), "not a regular file", "dataless", "hard link", "too big",
    "changed" (swapped while being checked), "cannot canonicalise" and "check failed" (fail closed). A verdict only: readers use read(), tools get run()'s checked path."""
    why, fd, _ = _vet(path, purpose, meta)
    if fd is not None:
        os.close(fd)
    return (False, why) if why else (True, "ok")


def checked_path(path, purpose="read", meta=None):
    """The kernel's spelling of the checked file or folder (what a tool is handed), or Refused."""
    why, fd, canon = _vet(path, purpose, meta)
    if why:
        raise Refused(f"{os.fspath(path)}: {why}")
    os.close(fd)
    return canon


def read(path, meta=None, tail=False):
    """The only way an indexer reads a file: checked and opened in one step (see _vet), then at most
    knowledge.max_file_kb bytes read from that descriptor. Refused when the guard says no. tail=True (a log-like file
    such as the shell history) reads the LAST knowledge.max_file_kb bytes of a longer file instead of refusing it;
    every other check is the same."""
    why, fd, _ = _vet(path, "tail" if tail else "read", meta)
    if why:
        raise Refused(f"{os.fspath(path)}: {why}")
    try:
        cap, out = _cap(), bytearray()
        start = max(0, os.fstat(fd).st_size-cap) if tail else 0
        while len(out) < cap:
            chunk = os.pread(fd, min(1 << 20, cap-len(out)), start+len(out))
            if not chunk:
                break
            out += chunk
        return bytes(out)
    finally:
        os.close(fd)


def _stack_check(root):
    """The check of read_stack(): a path strictly inside the Stacks folder root (canonical, as stacks.folder() gave it),
    whose own part below root passes every name rule (NEVER names, NAME_RULES, secret shapes), checked rooted at "/"
    like knowledge/stacks.py's own confinement. Anything else is refused, whatever the folder's own reason."""
    base = _canon(root)

    def check(text):
        canon = _canon(text)
        if not _under(canon, base) or canon == base:
            return "outside the Stacks folder"
        rel = os.path.relpath(canon, base)
        if rel.startswith("..") or any(part.startswith(".") for part in Path(rel).parts):
            return "outside the Stacks folder"
        homes, data, _ = _roots()
        return _check("/"+rel, homes, data, ())
    return check


def read_stack(path):
    """The narrow exception to never() for the Stacks folder (plan 42 T4a): the librarian's Stacks indexer
    (knowledge/indexers/stacks.py) reads its pages through this, and nothing else does. The folder is the configured
    one, validated by knowledge/stacks.py folder() (never a never-read place, HOME or above, a symlink); the page is
    checked and read like read() (realpath, lstat, O_NOFOLLOW, fstat, the kernel's own path, the size cap), with the
    one difference that its place inside the Stacks folder (the data folder's stacks/ by default) is no refusal; its
    own name still is. Refused otherwise."""
    import lucytop.knowledge.stacks as lucy_stacks
    try:
        root = lucy_stacks.folder()
    except Exception as exc:   # fail closed
        raise Refused(f"{os.fspath(path)}: no Stacks folder ({exc})") from None
    why, fd, _ = _vet(path, "read", None, _stack_check(str(root)))
    if why:
        raise Refused(f"{os.fspath(path)}: {why}")
    try:
        cap, out = _cap(), bytearray()
        while len(out) < cap:
            chunk = os.pread(fd, min(1 << 20, cap-len(out)), len(out))
            if not chunk:
                break
            out += chunk
        return bytes(out)
    finally:
        os.close(fd)


def path_text(path):
    """The path as text when it may be stored as is; None when masking would change it (never stored raw)."""
    text = os.fspath(path)
    return text if secret_clean(text) == text else None


# Tools ---------------------------------------------------------------------------------------------------------------

_NAME = re.compile(r"[\w.+:-]+")
_SINCE = re.compile(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?Z?)?")
QUERIES = {"used": "kMDItemUseCount >= 1", "recent": "kMDItemLastUsedDate >= $time.today(-30)"}   # mdfind shapes
MDLS_NAMES = ("kMDItemUseCount", "kMDItemLastUsedDate")   # usage metadata only: never kMDItemTextContent


def _name(value):
    value = str(value)
    if not _NAME.fullmatch(value) or value.startswith("-"):
        raise Refused(f"not a plain name: {value!r}")
    return value


def _abs(value):
    value = os.fspath(value)
    if not os.path.isabs(value) or value.startswith("-") or "\n" in value or "\0" in value:
        raise Refused(f"not an absolute path: {value!r}")
    return value


def _man_w(page=None):
    return ["man", "-w"]+([_name(page)] if page is not None else [])


def _mdfind(root, query):
    if query not in QUERIES:
        raise Refused(f"not a fixed mdfind query: {query!r}")
    return ["mdfind", QUERIES[query], "-onlyin", _abs(root)]


def _mdls(file):
    return ["mdls", *(w for name in MDLS_NAMES for w in ("-name", name)), _abs(file)]


def _git(repo, since):
    if not _SINCE.fullmatch(str(since)):
        raise Refused(f"not an ISO date: {since!r}")
    # the repo's own config is not trusted: no signature checks (gpg.program), fsmonitor, external diff or textconv
    return ["git", "-c", "core.fsmonitor=", "-c", "log.showSignature=false", "-C", _abs(repo), "log", "--no-show-signature",
            "--no-ext-diff", "--no-textconv", "--name-only", f"--since={since}", "--format="]


TOOLS = {
    "man_w": _man_w,
    "man": lambda page: ["man", _name(page)],
    "mandoc": lambda file: ["mandoc", "-T", "utf8", _abs(file)],
    "mdfind": _mdfind,
    "mdls": _mdls,
    "brew": lambda: ["brew", "info", "--json=v2", "--installed"],
    "git": _git,
}
_PATHS = {"mdfind": "list", "mdls": "list", "git": "list"}   # tools whose first argument is a path (the checked spelling)
_FDS = ("mandoc",)   # tools handed the checked file itself as /dev/fd/N: never reopened by name (preflight F8)
_ENV = {"MANPAGER": "cat", "PAGER": "cat", "GIT_PAGER": "cat", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1",
        "HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_ANALYTICS": "1", "LC_ALL": "C"}
_KEEP = ("PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "MANPATH")   # all a tool gets from the librarian's environment


def run(tool, *args, timeout, root=None):
    """Run one of TOOLS with its fixed argument shape and return stdout (utf-8, errors replaced), cut at
    knowledge.tool_output_kb. timeout is capped by knowledge.tool_timeout; past it the tool's whole process group is
    killed and TimeoutError raised. When the tool exits, children it left behind are killed and not waited for.
    Every tool runs in a fresh, empty, private (0700) working folder, removed afterwards, so nothing it resolves by a
    relative name can be found. mandoc gets the page as sanitised text (see roff_safe): root, the man folder the page
    came from, is the only place a .so include may be taken from (through this guard); without it every .so is dropped."""
    if tool not in TOOLS:
        raise Refused(f"not an indexer tool: {tool!r}")
    if not isinstance(timeout, (int, float)) or timeout <= 0:
        raise Refused("timeout must be a positive number of seconds")
    if root is not None and tool not in _FDS:
        raise Refused(f"{tool}: no root argument")
    fds, work = [], None
    try:
        try:
            try:
                TOOLS[tool](*args)   # shape first: nothing is touched for a malformed call
                if tool in _FDS:     # the checked text itself, open: a path swapped after the check cannot redirect it
                    fds.append(_handoff(args[0], root))
                    args = (f"/dev/fd/{fds[0]}", *args[1:])
                elif tool in _PATHS:   # the tool gets the checked file's own spelling, never the path as asked
                    args = (checked_path(args[0], _PATHS[tool]), *args[1:])
                argv = TOOLS[tool](*args)
            except TypeError:
                raise Refused(f"{tool}: wrong arguments") from None
            limit = min(float(timeout), float(lucy_config.get("knowledge.tool_timeout")))
            cap = int(lucy_config.get("knowledge.tool_output_kb"))*1024
            work = tempfile.mkdtemp(prefix="lucy-tool-")   # 0700, ours, empty
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    start_new_session=True, pass_fds=tuple(fds), cwd=work,
                                    env={**{k: v for k, v in os.environ.items() if k in _KEEP}, **_ENV})
        finally:
            for fd in fds:   # the child holds its own copy
                os.close(fd)
        out, deadline, timed_out = bytearray(), time.monotonic()+limit, False
        try:
            fd = proc.stdout.fileno()
            while len(out) < cap:
                left = deadline-time.monotonic()
                if left <= 0:
                    timed_out = True
                    break
                ready, _, _ = select.select([fd], [], [], min(left, 0.05))
                if ready:
                    chunk = os.read(fd, min(65536, cap-len(out)))
                    if not chunk:
                        break
                    out += chunk
                elif proc.poll() is not None:   # exited: what it wrote before is read now (it may have written and
                    while len(out) < cap and select.select([fd], [], [], 0)[0]:   # exited after the select timed out);
                        chunk = os.read(fd, min(65536, cap-len(out)))           # whatever still holds stdout after
                        if not chunk:                                           # that is a leftover child
                            break
                        out += chunk
                    break
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc.stdout.close()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
    if timed_out:
        raise TimeoutError(f"{tool} took longer than {limit:g}s")
    return out.decode("utf-8", errors="replace")


def _content(fd, path):
    """The bytes of an open checked file (at most knowledge.max_file_kb), gunzipped when gzipped (the unpacked text
    capped too: a bomb is refused)."""
    cap, data = _cap(), bytearray()
    while len(data) < cap:
        chunk = os.pread(fd, min(1 << 20, cap-len(data)), len(data))
        if not chunk:
            break
        data += chunk
    if bytes(data[:2]) != b"\x1f\x8b":
        return bytes(data)
    unzip = zlib.decompressobj(wbits=31)
    try:
        out = unzip.decompress(bytes(data), cap+1)
    except zlib.error:
        raise Refused(f"{os.fspath(path)}: not a gzip file") from None
    if len(out) > cap or unzip.unconsumed_tail:
        raise Refused(f"{os.fspath(path)}: too big")
    return out


def _checked_bytes(path):
    why, fd, canon = _vet(path, "read", None)
    if why:
        raise Refused(f"{os.fspath(path)}: {why}")
    try:
        return _content(fd, path), canon
    finally:
        os.close(fd)


# What mandoc gets of a man page (preflight F8; review rounds 1-4): an allowlist, never a denylist.
# 0. Normalised before anything is classified (normalise): no BOM, no CR, no control or invisible format character a
#    formatter could skip in front of a control character, so a line's first visible byte is its first byte.
# 1. Canonical lines next: every form mandoc joins or drops at the input level is resolved here, the same way, and the
#    resolved text is what mandoc is handed, so the lines checked are the lines it parses: a backslash-newline joins two
#    lines, \# drops the rest of the line WITH its newline (joining the next), \" drops the rest of the line. A line
#    still holding one of these afterwards (or \E, the escape character in copy mode) is dropped.
# 2. A request line (its first character . or ', or \. which mandoc also reads as a control character) is kept only when
#    its name is in ROFF_REQUESTS: the man(7) and mdoc(7) macros and the formatting instructions real pages use. Nothing that
#    reads a file, runs a command, defines or renames a string or macro, tests a condition or changes the control or
#    escape character is in it; a name holding an escape is never a match. A .so line is resolved by this guard (inside
#    the page's man root only, see _include) and never handed over.
# 3. A text line may begin with an escape only when it is one of BENIGN_ESCAPES (they print or format and can never yield
#    a control character); one that begins with a string, register, argument or any other escape is dropped.
ROFF_REQUESTS = frozenset((
    # man(7)
    "TH", "SH", "SS", "LP", "PP", "P", "IP", "TP", "TQ", "HP", "RS", "RE", "B", "I", "BI", "BR", "IB", "IR", "RB", "RI",
    "SB", "SM", "EX", "EE", "OP", "SY", "YS", "UR", "UE", "MT", "ME", "PD", "AT", "UC", "DT", "IX",
    # mdoc(7)
    "Dd", "Dt", "Os", "Sh", "Ss", "Pp", "Lp", "Bl", "El", "It", "Bd", "Ed", "D1", "Dl", "Ql", "Bf", "Ef", "Bk", "Ek",
    "Em", "Sy", "No", "Nm", "Nd", "Ar", "Fl", "Cm", "Ic", "Op", "Oo", "Oc", "Xr", "Pa", "Ev", "Er", "Va", "Ft", "Fn",
    "Fo", "Fc", "Fa", "Vt", "Dv", "Lb", "In", "Cd", "Ad", "An", "Lk", "Mt", "Ms", "Sx", "Tn", "Ux", "Bx", "Bsx", "Fx",
    "Nx", "Ox", "Dx", "At", "St", "Rv", "Ex", "Ap", "Ns", "Sm", "Pf", "Li", "Dq", "Do", "Dc", "Sq", "So", "Sc", "Qq",
    "Qo", "Qc", "Ql", "Pq", "Po", "Pc", "Bq", "Bo", "Bc", "Brq", "Bro", "Brc", "Aq", "Ao", "Ac", "Eo", "Ec", "Es", "En",
    "Xo", "Xc", "Ta", "Rs", "Re", "%A", "%B", "%C", "%D", "%I", "%J", "%N", "%O", "%P", "%Q", "%R", "%T", "%U", "%V",
    "Bt", "Ud", "Hf", "Fr", "Ot", "Db", "Tg", "Dx", "Mt", "Ad",
    # formatting instructions and table blocks
    "br", "sp", "nf", "fi", "ad", "na", "ce", "in", "ti", "ll", "ne", "ta", "ft", "hy", "nh", "ns", "rs", "ps", "vs",
    "ul", "TS", "TE", "T&",
))
BENIGN_ESCAPES = "&}{([fse-|^0c%hvozlLD'`_~:/,tapudrkx "
_BENIGN = frozenset(BENIGN_ESCAPES.encode())
_SO = re.compile(rb"^(?:[.']|\\\.)[ \t]*so[ \t]+([^\s\\]+)[ \t]*$")
SO_DEPTH = 4   # nested .so includes followed at most
_REQUEST = re.compile(rb"^(?:[.']|\\\.)[ \t]*(\S*)")
_LEFT = re.compile(rb"\\$|\\#|\\\"|\\E")   # join or copy-mode forms still present after canonical(): refused


def canonical(data):
    r"""The input lines mandoc would parse: backslash-newline joined, \# ... newline dropped (joining the next line),
    \" ... dropped to the end of the line. Any other escape is kept as its two characters."""
    out, i, n = bytearray(), 0, len(data)
    while i < n:
        ch = data[i]
        if ch != 0x5c:   # not a backslash
            out.append(ch)
            i += 1
            continue
        nxt = data[i+1:i+2]
        if nxt == b"\n":
            i += 2
        elif nxt == b"#":
            end = data.find(b"\n", i)
            i = n if end < 0 else end+1
        elif nxt == b'"':
            end = data.find(b"\n", i)
            i = n if end < 0 else end
        elif nxt == b"\r" and data[i+2:i+3] == b"\n":
            i += 3
        else:
            out += data[i:i+2]
            i += 2
    return bytes(out)


def _text_head_ok(s):
    """A text line that cannot become a request once expanded: it begins with no escape, or with a benign one."""
    s = s.lstrip(b" \t")
    if s[:1] in (b".", b"'"):
        return _request_ok(s)
    return not s.startswith(b"\\") or (s[1:2] != b"" and s[1] in _BENIGN)


def _request_ok(line):
    found = _REQUEST.match(line)
    name = found.group(1) if found else b""
    if not name:
        return True   # a lone control character: an empty request
    if b"\\" in name or name.decode("latin-1") not in ROFF_REQUESTS:
        return False
    return not (name == b"Bd" and b"-file" in line)


def _line_ok(line):
    if _LEFT.search(line):
        return False
    s = line.lstrip(b" \t")
    if s[:1] in (b".", b"'") or s.startswith(b"\\."):
        return _request_ok(s)
    return _text_head_ok(s)


def normalise(data):
    """The page as text with nothing a formatter might skip or treat as a line break unseen: decoded (utf-8, errors
    replaced), every BOM / U+FEFF removed, CRLF and lone CR made LF, and every other control character (C0 and C1 but
    LF and TAB), U+00A0 and every format, line-separator and paragraph-separator character (Cf, Zl, Zp) deleted.
    Returned as utf-8 bytes; idempotent."""
    text = bytes(data).decode("utf-8", errors="replace").replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    return "".join(ch for ch in text if ch in "\n\t" or not _DROPPED(ch)).encode("utf-8")


def _DROPPED(ch):
    o = ord(ch)
    return o < 0x20 or 0x7f <= o <= 0x9f or o == 0xa0 or unicodedata.category(ch) in ("Cf", "Zl", "Zp")


def roff_safe(data, root=None, depth=0, budget=None):
    """roff text with no request that could make the formatter read another file or run anything (see ROFF_REQUESTS).
    First normalise() (before anything is classified), then canonical(), then each line is kept or dropped.
    A .so naming a page inside root (relative to root as man resolves it, or absolute) is read through this guard (every
    check, the target's kernel path must still be inside root) and inlined, nested up to SO_DEPTH; any other .so is
    dropped. The whole text stays within knowledge.max_file_kb. Last, the output is checked again as a whole (normalised,
    canonical, every line kept by the same rules): any line that would now be dropped refuses the whole page
    (UnsafePage), so a gap in the steps above fails closed."""
    budget = [_cap()] if budget is None else budget
    out = []
    for line in canonical(normalise(data)).split(b"\n"):
        so = _SO.match(line)
        if so:
            if root is not None and depth < SO_DEPTH:
                out.append(_include(so.group(1), root, depth, budget))
        elif _line_ok(line):
            out.append(line)
    text = b"\n".join(out)
    if depth == 0:
        if len(text) > _cap():
            raise Refused("page too big with its includes")
        if normalise(text) != text or canonical(text) != text or not all(
                _line_ok(line) and not _SO.match(line) for line in text.split(b"\n")):
            raise UnsafePage("roff output failed its own check: page dropped")
    return text


def _include(target, root, depth, budget):
    try:
        target = os.fsdecode(target)
        if ".." in Path(target).parts:
            return b""
        path = target if os.path.isabs(target) else os.path.join(root, target)
        base = _kernel_path(root) if not never(root) else None
        if base is None or never(path):
            return b""
        data, canon = _checked_bytes(path)
        if not canon or not _under(_canon(canon), _canon(base)):
            return b""
        budget[0] -= len(data)
        if budget[0] < 0:
            raise Refused("page too big with its includes")
        return roff_safe(data, root, depth+1, budget)
    except Refused as exc:
        if "too big with its includes" in str(exc):
            raise
        return b""
    except (OSError, ValueError):
        return b""


def _handoff(path, root=None):
    """An open descriptor for a tool to read as /dev/fd/N (the caller closes it): the checked file's text (gunzipped
    when gzipped, refused past knowledge.max_file_kb), made safe by roff_safe, in an unlinked temporary file."""
    data, _ = _checked_bytes(path)
    data = roff_safe(data, root)
    with tempfile.TemporaryFile() as tmp:   # unlinked: nothing else can open it by name
        tmp.write(data)
        tmp.flush()
        out = os.dup(tmp.fileno())
    os.lseek(out, 0, os.SEEK_SET)
    return out


# Masking -------------------------------------------------------------------------------------------------------------

_OVERSTRIKE = re.compile(r".\x08")
# A private key block, whole (to its END line, or to the end of the text when cut): store.mask_text has no rule for it.
PRIVATE_KEY = re.compile(r"-----BEGIN ([A-Z0-9 ]*PRIVATE KEY[A-Z ]*)-----.*?(?:-----END \1-----|\Z)", re.S)


def clean(text):
    """What an indexer may keep: bytes decoded (errors replaced), man overstrike removed (as col -b), then masked by
    store.mask_text, private key blocks first. Overstrike goes first: masking turns a backspace into a space."""
    from lucytop.plane.store import mask_text
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode("utf-8", errors="replace")
    return mask_text(PRIVATE_KEY.sub("[redacted private key]", _OVERSTRIKE.sub("", text)))[0]
