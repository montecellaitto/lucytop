"""The guard every indexer goes through before touching a file or running a tool (design 26 §4.3, plan 29 Task 3).

A security list, so it lives in code (never in config; knowledge.* settings only tune sizes and time limits):
- NEVER: places never read, listed or stored. Patterns starting with ~/ are HOME-relative, with / absolute (each a
  place and everything under it); any other pattern is a name matched against every path component. Paths are
  compared NFC-normalised and, on macOS, case-folded (APFS is case- and normalisation-insensitive). The path parts of Lazy's SENSITIVE (NAME_RULES) and the secret shapes
  of SECRET_RULES (a path that masking would change) are refused too, reused from their modules, never copied.
- allowed(path, purpose): (1) lexical check of the path as given (no syscall on it), which the walk also uses on a
  name before any stat; (2) realpath, re-checked with HOME and the data folder resolved too (/var -> /private/var);
  (3) lstat of the real path: a regular file (or for "list" a folder), not an iCloud dataless placeholder, and for
  "read" at most knowledge.max_file_kb. FIFOs, sockets and devices are refused before anything opens them.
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


# Paths are compared in one canonical form: NFC, and on macOS also case-folded (APFS/HFS+ are case-insensitive by
# default and fold ſ to s, K to k; str.casefold does too). Folding on a case-sensitive volume only refuses more.
_FOLD = sys.platform == "darwin"


def _canon(text):
    text = unicodedata.normalize("NFC", text)
    return text.casefold() if _FOLD else text


_ROOTS = {}


def _roots():
    """HOME and the data folder, as given and resolved, in canonical form (cached per HOME and data folder)."""
    home, data = str(Path.home()), str(lucy_config.data_dir())
    key = (home, data)
    if key not in _ROOTS:
        _ROOTS.clear()
        _ROOTS[key] = ({_canon(home), _canon(_kernel_path(home))}, {_canon(data), _canon(_kernel_path(data))})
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


def _check(text, homes, data):
    """Why an absolute, normalised path text is refused, or None. Pure string work: no syscall on the path."""
    if secret_clean(text) != text:
        return "secret in path"
    text = _canon(text)
    if any(_under(text, d) for d in data):
        return "data folder"
    parts = Path(text).parts[1:]
    rel = [Path(text).relative_to(h).parts for h in homes if _under(text, h) and text != h]
    for pattern, folded in _PATTERNS:
        if folded.startswith("~/"):
            hit = any(_prefix(r, Path(folded[2:]).parts) for r in rel)
        elif folded.startswith("/"):
            hit = _prefix(parts, Path(folded).parts[1:])
        else:
            hit = any(fnmatch.fnmatchcase(p, folded) for p in parts)
        if hit:
            return f"never: {pattern}"
    found = NAME_RULES.search(text+"/")
    return f"never: {found.group(0)}" if found else None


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


def _vet(path, purpose, meta):
    """(why, fd, canonical path): why is None when allowed, and then fd is open on the checked file (the caller
    closes it). Order: lexical check; realpath and re-check; lstat (type, links, dataless) before any open; open with
    O_NOFOLLOW|O_NONBLOCK (a swapped-in symlink fails, a FIFO cannot block); fstat must be the same file; the
    kernel's own spelling of the open file is checked once more; then the size cap."""
    try:
        roots = _roots()
        why = _check(os.path.abspath(os.fspath(path)), *roots)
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
        why = _check(real, *roots)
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
            why = _check(canon, *roots) if canon else "cannot canonicalise"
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


def read(path, meta=None):
    """The only way an indexer reads a file: checked and opened in one step (see _vet), then at most
    knowledge.max_file_kb bytes read from that descriptor. Refused when the guard says no."""
    why, fd, _ = _vet(path, "read", meta)
    if why:
        raise Refused(f"{os.fspath(path)}: {why}")
    try:
        cap, out = _cap(), bytearray()
        while len(out) < cap:
            chunk = os.read(fd, min(1 << 20, cap-len(out)))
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
MDLS_NAMES = ("kMDItemUseCount", "kMDItemLastUsedDate", "kMDItemTextContent")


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
                elif proc.poll() is not None:   # exited; whatever still holds stdout is a leftover child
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


# roff instructions that read a file, run a command, write a file or change how they are recognised (so a later line
# could smuggle one of these in). mandoc ignores most of them as insecure; .so it would resolve from its working
# folder. A control line naming one (at its start, or after a conditional's space or brace) is dropped, as is one whose
# request name is computed (an escape where the name goes; a comment \" or \# and a block end \} are kept). .so is
# resolved here, never by mandoc.
UNSAFE_REQUESTS = ("so", "mso", "nx", "rd", "pso", "sy", "open", "opena", "cf", "trf", "pi", "als", "rn", "do", "cc", "c2",
                   "ec", "eo", "lf", "rm", "substring", "chop", "af")
_UNSAFE = re.compile(rb"(?:^|[\s{])[.'][ \t]*(?:\\(?![\"#}])|(?:" + b"|".join(r.encode() for r in UNSAFE_REQUESTS)
                     + rb")(?![^\s\\]))")
_SO = re.compile(rb"^[.'][ \t]*so[ \t]+([^\s\\]+)[ \t]*$")
SO_DEPTH = 4   # nested .so includes followed at most


# mandoc expands strings, macro arguments and registers BEFORE it decides whether a line is a request, so a line that
# begins with such an escape (or a conditional whose body does) could become any request, and a string could carry a
# control character. Fail closed: at the head of a line (or of a conditional's body) only escapes that print or format
# and can never yield a control character pass (BENIGN_ESCAPES), and a string \*X, whose every kept definition starts
# with no control character, only when the line without it is safe too (the string may be empty or undefined); a definition (.ds/.as/.de/.am and their variants)
# whose value holds any other escape, an unsafe request name, or (for strings) a control character starting a word is
# dropped; so is a control line whose request name holds an escape (.s\*O). \. at a line head is a control character
# to mandoc.
BENIGN_ESCAPES = "&\"#}{([fse-|^0c%hvozlLD'`_~:/,tapudrkx "
_BENIGN = frozenset(BENIGN_ESCAPES.encode())
_NAME_ESC = re.compile(rb"(?:^|[\s{])[.'][ \t]*(?!\\[\"#}])[^\s\\]*\\")
_COND = re.compile(rb"[.'][ \t]*(if|ie|while|el|nop)(?=[\s\\]|$)")
_DEFS = re.compile(rb"[.'][ \t]*(ds1?|as1?|de1?|dei1?|am1?|ami1?)(?=[\s\\]|$)(.*)", re.S)
_WORDS = re.compile(rb"(?<![A-Za-z0-9])(?:" + b"|".join(r.encode() for r in UNSAFE_REQUESTS) + rb")(?![A-Za-z0-9])")


def _escapes_ok(text):
    """True when every escape in text is a benign one (a backslash pair counts as an escape too, and is not benign)."""
    i = text.find(b"\\")
    while i >= 0:
        if i+1 >= len(text) or text[i+1] not in _BENIGN:
            return False
        i = text.find(b"\\", i+2)
    return True


def _skip_condition(rest):
    """What follows a conditional's condition, or None when the condition cannot be read (then the line is dropped)."""
    r = rest.lstrip(b" \t")
    if r.startswith(b"!"):
        r = r[1:]
    if not r:
        return None
    c = r[:1]
    if c in b"ntoev" and r[1:2] in (b"", b" ", b"\t", b"\\"):
        return r[1:]
    if c in b"cdrmFS" and r[1:2] in (b" ", b"\t"):
        r = r[1:].lstrip(b" \t")
        end = re.search(rb"[ \t]", r)
        return r[end.start():] if end else b""
    if c.isdigit() or c in b"(-+\\":   # a numeric expression, one word (a \w'...' width may hide a space: refused)
        end = re.search(rb"[ \t]", r)
        word = r[:end.start()] if end else r
        if b"'" in word or not _escapes_ok(word.replace(b"\\n", b"\\f")):
            return None
        return r[len(word):]
    parts = r[1:].split(c, 2)   # 'a'b' string comparison with any delimiter
    if len(parts) < 3 or not _escapes_ok(parts[0]+parts[1]):
        return None
    return parts[2]


_STRING = re.compile(rb"\\\*(?:\(..|\[([^\]\\\s]*)\]|[^(\[\\\s])")


def _after_string(s):
    """The line after a leading string escape (\\*X, \\*(XX, \\*[name]), or None when it cannot be read."""
    found = _STRING.match(s)
    if not found or b"\\" in found.group(0)[2:]:
        return None
    return s[found.end():]


def _line_unsafe(line, depth=0):
    return bool(_UNSAFE.search(line) or _NAME_ESC.search(line) or _expands_to_request(line, depth))


def _expands_to_request(line, depth=0):
    """True when a line could turn into a request only after expansion, or defines a string or macro that could
    carry one (see BENIGN_ESCAPES). Errs towards True."""
    if depth > 8:
        return True
    s = line.lstrip(b" \t")
    if s.startswith(b"\\*"):   # a string: every kept definition starts with no control character (see _DEFS), so
        rest = _after_string(s)   # the line is a request only if it is one without the string (an empty string)
        return rest is None or _line_unsafe(rest, depth+1)
    if s.startswith(b"\\"):
        return not _escapes_ok(s[:2])
    if s[:1] not in (b".", b"'"):
        return False
    cond = _COND.match(s)
    if cond:
        rest = s[cond.end():]
        if cond.group(1) in (b"if", b"ie", b"while"):
            rest = _skip_condition(rest)
            if rest is None:
                return True
        rest = rest.lstrip(b" \t")
        while rest.startswith(b"\\{"):
            rest = rest[2:].lstrip(b" \t")
        return bool(rest) and _line_unsafe(rest, depth+1)
    found = _DEFS.match(s)
    if found:
        value = found.group(2)
        if not _escapes_ok(value) or _WORDS.search(value):
            return True
        return found.group(1).startswith((b"ds", b"as")) and bool(re.search(rb"(?:^|[\s\"])[.']", value.strip()))
    return False


def roff_safe(data, root=None, depth=0, budget=None):
    """roff text with no request that could make the formatter read another file or run anything. A .so naming a page
    inside root (relative to root as man resolves it, or absolute) is read through this guard (every check, the target's
    kernel path must still be inside root) and inlined, nested up to SO_DEPTH; any other .so is dropped. The whole text
    stays within knowledge.max_file_kb."""
    budget = [_cap()] if budget is None else budget
    data = re.sub(rb"\\\r?\n", b"", data)   # continuation lines joined: a request cannot be split across them
    out = []
    for line in data.split(b"\n"):
        so = _SO.match(line)
        if so and root is not None and depth < SO_DEPTH:
            out.append(_include(so.group(1), root, depth, budget))
        elif not _line_unsafe(line):
            out.append(line)
    text = b"\n".join(out)
    if depth == 0 and len(text) > _cap():
        raise Refused("page too big with its includes")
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
