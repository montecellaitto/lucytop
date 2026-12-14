"""The guard every indexer goes through before touching a file or running a tool (design 26 §4.3, plan 29 Task 3).

A security list, so it lives in code (never in config; knowledge.* settings only tune sizes and time limits):
- NEVER: places never read, listed or stored. Patterns starting with ~/ are HOME-relative, with / absolute (each a
  place and everything under it); any other pattern is a name matched against every path component. Matching is
  case-insensitive (macOS file systems are). The path parts of Lazy's SENSITIVE (NAME_RULES) and the secret shapes
  of SECRET_RULES (a path that masking would change) are refused too, reused from their modules, never copied.
- allowed(path, purpose): (1) lexical check of the path as given (no syscall on it), which the walk also uses on a
  name before any stat; (2) realpath, re-checked with HOME and the data folder resolved too (/var -> /private/var);
  (3) lstat of the real path: a regular file (or for "list" a folder), not an iCloud dataless placeholder, and for
  "read" at most knowledge.max_file_kb. FIFOs, sockets and devices are refused before anything opens them.
- TOOLS: the only programs an indexer runs, each an argv builder with fixed argument shapes; run() is the only way
  to start one (own process group, stdin closed, bounded time, capped output, the whole group killed at the end).
- clean(): decode, strip man overstrike, then store.mask_text, before anything is chunked, embedded or stored."""
import errno
import fnmatch
import os
import re
import select
import signal
import stat
import subprocess
import time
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
    "~/.config/gh", "~/.password-store", "~/.local/share/keyrings",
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


def _homes():
    home = Path.home()
    return {str(home), os.path.realpath(home)}


def _data():
    data = lucy_config.data_dir()
    return {str(data), os.path.realpath(data)}


def _under(path, base):
    return path == base or path.startswith(base.rstrip(os.sep)+os.sep)


def _prefix(parts, pattern_parts):
    return len(parts) >= len(pattern_parts) and all(fnmatch.fnmatchcase(p.lower(), q.lower())
                                                    for p, q in zip(parts, pattern_parts))


def _check(text, homes, data):
    """Why an absolute, normalised path text is refused, or None. Pure string work: no syscall on the path."""
    if secret_clean(text) != text:
        return "secret in path"
    if any(_under(text, d) for d in data):
        return "data folder"
    parts = Path(text).parts[1:]
    rel = [Path(text).relative_to(h).parts for h in homes if _under(text, h) and text != h]
    for pattern in NEVER:
        if pattern.startswith("~/"):
            hit = any(_prefix(r, Path(pattern[2:]).parts) for r in rel)
        elif pattern.startswith("/"):
            hit = _prefix(parts, Path(pattern).parts[1:])
        else:
            hit = any(fnmatch.fnmatchcase(p.lower(), pattern.lower()) for p in parts)
        if hit:
            return f"never: {pattern}"
    if NAME_RULES.search(text+"/"):
        return f"never: {NAME_RULES.search(text+'/').group(0)}"
    return None


def never(path):
    """The lexical check alone: why this path (as given, not resolved) is never read, or None. No syscall touches it,
    so a walk calls this on each entry before any stat."""
    return _check(os.path.abspath(os.fspath(path)), _homes(), _data())


def access_key(path):
    """The meta key recording that macOS refused a folder: access.<first folder under HOME>, else access.<parent>."""
    text = os.path.abspath(os.fspath(path))
    for home in sorted(_homes(), key=len, reverse=True):
        if _under(text, home) and text != home:
            return "access."+Path(text).relative_to(home).parts[0]
    return "access."+os.path.dirname(text)


def allowed(path, purpose="read", meta=None):
    """(True, "ok") when an indexer may read (purpose "read") or list/inspect (purpose "list") this path, else
    (False, reason). Reasons: "never: <pattern>", "data folder", "secret in path", "missing", "access" (macOS refused:
    meta, when given, gets access.<folder> = "needed"), "not a regular file", "dataless", "too big"."""
    why = never(path)
    if why:
        return False, why
    try:
        real = os.path.realpath(os.fspath(path), strict=True)
    except PermissionError:
        return _refused_access(path, meta)
    except (FileNotFoundError, NotADirectoryError):
        return False, "missing"
    except OSError as exc:   # a symlink loop and the like
        return False, "access" if exc.errno in (errno.EPERM, errno.EACCES) else "missing"
    why = _check(real, _homes(), _data())
    if why:
        return False, why
    try:
        st = os.lstat(real)
    except PermissionError:
        return _refused_access(path, meta)
    except OSError:
        return False, "missing"
    mode = st.st_mode
    if not (stat.S_ISREG(mode) or (purpose == "list" and stat.S_ISDIR(mode))):
        return False, "not a regular file"
    if getattr(st, "st_flags", 0) & SF_DATALESS:
        return False, "dataless"
    if purpose == "read" and st.st_size > int(lucy_config.get("knowledge.max_file_kb"))*1024:
        return False, "too big"
    return True, "ok"


def _refused_access(path, meta):
    if meta is not None:
        meta[access_key(path)] = "needed"
    return False, "access"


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
    return ["git", "-C", _abs(repo), "log", "--name-only", f"--since={since}", "--format="]


TOOLS = {
    "man_w": _man_w,
    "man": lambda page: ["man", _name(page)],
    "mandoc": lambda file: ["mandoc", "-T", "utf8", _abs(file)],
    "mdfind": _mdfind,
    "mdls": _mdls,
    "brew": lambda: ["brew", "info", "--json=v2", "--installed"],
    "git": _git,
}
_PATHS = {"mandoc": "read", "mdfind": "list", "mdls": "list", "git": "list"}   # tools whose first argument is a path
_ENV = {"MANPAGER": "cat", "PAGER": "cat", "GIT_PAGER": "cat", "GIT_TERMINAL_PROMPT": "0", "HOMEBREW_NO_AUTO_UPDATE": "1",
        "HOMEBREW_NO_ANALYTICS": "1", "LC_ALL": "C"}


def run(tool, *args, timeout):
    """Run one of TOOLS with its fixed argument shape and return stdout (utf-8, errors replaced), cut at
    knowledge.tool_output_kb. timeout is capped by knowledge.tool_timeout; past it the tool's whole process group is
    killed and TimeoutError raised. When the tool exits, children it left behind are killed and not waited for."""
    if tool not in TOOLS:
        raise Refused(f"not an indexer tool: {tool!r}")
    try:
        argv = TOOLS[tool](*args)
    except TypeError:
        raise Refused(f"{tool}: wrong arguments") from None
    if tool in _PATHS:
        ok, why = allowed(args[0], _PATHS[tool])
        if not ok:
            raise Refused(f"{tool}: {why}")
    if not isinstance(timeout, (int, float)) or timeout <= 0:
        raise Refused("timeout must be a positive number of seconds")
    limit = min(float(timeout), float(lucy_config.get("knowledge.tool_timeout")))
    cap = int(lucy_config.get("knowledge.tool_output_kb"))*1024
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            start_new_session=True, env={**os.environ, **_ENV})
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
    if timed_out:
        raise TimeoutError(f"{tool} took longer than {limit:g}s")
    return out.decode("utf-8", errors="replace")


# Masking -------------------------------------------------------------------------------------------------------------

_OVERSTRIKE = re.compile(r".\x08")


def clean(text):
    """What an indexer may keep: bytes decoded (errors replaced), man overstrike removed (as col -b), then masked by
    store.mask_text. Overstrike goes first: masking turns a backspace into a space."""
    from lucytop.plane.store import mask_text
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode("utf-8", errors="replace")
    return mask_text(_OVERSTRIKE.sub("", text))[0]
