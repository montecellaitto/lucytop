"""Find a Python new enough for LucyTop and Lazy Terminal.

Keep this module importable by old interpreters (macOS ships 3.9): no match
statements, no new typing syntax, no newer regex features.
"""
import os
import shutil
import sys

MINIMUM = (3, 11)
# Re-execs run the script with -P (3.11+, as every target here is): the script's folder, the checkout, is not put first
# on sys.path, so a stray file there (json.py) can't shadow the stdlib; lucytop.py puts src/ on sys.path itself.
VERSIONS = ("python3.14", "python3.13", "python3.12", "python3.11")
# On PATH first, then the usual install folders, for launches with a minimal PATH.
CANDIDATES = VERSIONS + tuple(f"{folder}/{name}" for folder in ("/opt/homebrew/bin", "/usr/local/bin")
                              for name in VERSIONS + ("python3",)) + ("python3",)
GUARD = "LUCY_PYTHON_REEXEC"
# The checkout's main settings file, read as text here (PyYAML may not be importable yet); see setting().
CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
                      "config", "lucytop.yaml")


# Third-party modules LucyTop cannot start without (see requirements.txt).
REQUIRED = ("yaml",)
PROBE = ("import sys, importlib.util as u;"
         "print(*sys.version_info[:2], all(u.find_spec(m) for m in %r))" % (REQUIRED,))


def probe(path):
    """(major, minor, has required modules) for an interpreter, or () if it cannot run."""
    import subprocess
    try:
        out = subprocess.run([path, "-c", PROBE], capture_output=True, text=True, timeout=5).stdout.split()
        return (int(out[0]), int(out[1]), out[2] == "True")
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return ()


def version_of(path):
    return probe(path)[:2]


def usable(info):
    return bool(info) and info[:2] >= MINIMUM and info[2]


def has_modules():
    import importlib.util
    return all(importlib.util.find_spec(m) for m in REQUIRED)


def find():
    preferred = os.environ.get("LUCY_PYTHON")
    seen = set()
    for name in ((preferred,) if preferred else ()) + CANDIDATES:
        path = shutil.which(name) if name else None
        if not path or os.path.realpath(path) in seen:
            continue
        seen.add(os.path.realpath(path))
        if usable(probe(path)):
            return path
    return None


def setting(dotted, path=None):
    """One value of config/lucytop.yaml, or None: parsed with PyYAML when it is importable, else read as text (block
    keys nested by two spaces, one per line; a trailing comment and surrounding quotes removed)."""
    try:
        import yaml
    except ImportError:
        yaml = None
    if yaml is not None:
        try:
            with open(path or CONFIG, encoding="utf-8") as f:
                node = yaml.safe_load(f)
        except (OSError, yaml.YAMLError):
            node = None
        if node is not None:
            for part in dotted.split("."):
                node = node.get(part) if isinstance(node, dict) else None
            return node
    return _text_setting(dotted, path)


def _text_setting(dotted, path=None):
    want, keys = dotted.split("."), []
    try:
        with open(path or CONFIG, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in lines:
        text = line.lstrip(" ")
        if not text or text.startswith("#") or ":" not in text:
            continue
        depth = (len(line)-len(text))//2
        key, _, value = text.partition(":")
        keys = keys[:depth]+[key.strip()]
        if keys == want:
            value = value.split(" #")[0].strip()
            return value[1:-1] if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'" else value
    return None


def platform_key(platform=None):
    platform = platform or sys.platform
    return "darwin" if platform == "darwin" else "linux" if platform.startswith("linux") else platform


def resolve_data_dir(explicit, defaults, platform=None, environ=None):
    """The data folder: an explicit paths.data_dir wins; else the platform's paths.data_dir_default (Linux: XDG)."""
    if explicit:
        return os.path.expanduser(str(explicit))
    environ = os.environ if environ is None else environ
    default = (defaults or {}).get(platform_key(platform)) or (defaults or {}).get("linux") or ""
    xdg = environ.get("XDG_DATA_HOME") or ""
    xdg = xdg if os.path.isabs(xdg) else "~/.local/share"   # XDG: a relative value is invalid and ignored
    return os.path.expanduser(str(default).replace("$XDG_DATA_HOME", xdg))


def data_dir(platform=None, path=None):
    """The data folder from the config read as text (for ensure() and install.sh-era code; lucy_config.data_dir() is
    the same answer read with PyYAML)."""
    defaults = {k: setting("paths.data_dir_default."+k, path) for k in ("darwin", "linux")}
    return resolve_data_dir(setting("paths.data_dir", path), defaults, platform)


def venv_dir(path=None):
    """The installer's private environment (paths.venv, relative to the data folder), or None when not configured."""
    name = setting("paths.venv", path)
    return os.path.join(data_dir(path=path), os.path.expanduser(name)) if name else None


def venv_python(venv):
    return os.path.join(venv, "bin", "python3")


def in_venv(venv):
    return os.path.realpath(sys.prefix) == os.path.realpath(venv)


def temporary():
    """True when running in install.sh's throwaway PyYAML environment (LUCYTOP_BOOT_ENV), which is deleted after."""
    boot = os.environ.get("LUCYTOP_BOOT_ENV")
    return bool(boot) and (os.path.realpath(sys.prefix)+os.sep).startswith(os.path.realpath(boot)+os.sep)


def chosen():
    """The interpreter ensure() settles on, for commands that outlive this process (login service, Claude Code hook,
    MCP server): LUCY_PYTHON, else the private environment when usable, else this one, else find(); never the
    temporary bootstrap environment. None when there is none."""
    preferred = os.environ.get("LUCY_PYTHON")
    if preferred and shutil.which(preferred) and usable(probe(shutil.which(preferred))):
        return shutil.which(preferred)
    try:
        venv = venv_dir()
    except (OSError, ValueError):
        venv = None
    if venv and os.path.exists(venv_python(venv)) and usable(probe(venv_python(venv))):
        return venv_python(venv)
    if not temporary() and sys.version_info[:2] >= MINIMUM and has_modules():
        return sys.executable
    return find()


def ensure(script=None):
    """Re-run the current program under Python 3.11+ with PyYAML, or exit with a clear message.
    The installer's private environment is preferred when present and usable (LUCY_PYTHON still wins); without one
    nothing changes."""
    try:
        venv = venv_dir()
    except (OSError, ValueError):
        venv = None
    if venv and not os.environ.get(GUARD) and not os.environ.get("LUCY_PYTHON") and not in_venv(venv) and os.path.exists(venv_python(venv)) \
            and usable(probe(venv_python(venv))):
        os.environ[GUARD] = "1"
        target = os.path.realpath(script or sys.argv[0])
        os.execv(venv_python(venv), [venv_python(venv), "-P", target, *sys.argv[1:]])   # -P: safe path (note at MINIMUM)
    if sys.version_info[:2] >= MINIMUM and has_modules():
        os.environ.pop(GUARD, None)
        return
    have = ".".join(map(str, sys.version_info[:3]))
    need = ".".join(map(str, MINIMUM))
    wants = f"Python {need} or newer with {', '.join(REQUIRED)} installed"
    if os.environ.get(GUARD):
        raise SystemExit(f"LucyTop needs {wants}; {sys.executable} is {have}.")
    python = find()
    if not python:
        raise SystemExit(f"LucyTop needs {wants}, and none was found ({sys.executable} is {have}).\n"
                         "Run ./install.sh from the checkout (it never uses sudo), or set LUCY_PYTHON to a suitable Python.")
    os.environ[GUARD] = "1"
    target = os.path.realpath(script or sys.argv[0])
    os.execv(python, [python, "-P", target, *sys.argv[1:]])
