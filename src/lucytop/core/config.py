"""YAML settings loader and shared helpers (Claude finder, data folder, tmux socket)."""
import copy
import fnmatch
import os
import re
import shutil
import string
import sys
import threading
import time
from functools import lru_cache
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("LucyTop needs PyYAML: pip install pyyaml")

ROOT = Path(__file__).resolve().parents[3]   # the checkout (src/lucytop/core/config.py): config/ and lucytop.py live here
NATIVE = Path(__file__).resolve().parents[1]/"native"   # the Swift helpers' sources
MAIN = "config/lucytop.yaml"


# Security boundary, in code on purpose: no override may touch these, whatever the schema file says.
DENIED = ("lucytop.yaml:paths.*", "lucytop.yaml:claude.*", "lucytop.yaml:collector.label", "lucytop.yaml:collector.background",
          "lucytop.yaml:collector.metric", "lucytop.yaml:collector.interactive", "lucytop.yaml:ui.commands.*",
          "lucytop.yaml:ui.panels.*", "lucytop.yaml:ui.groups.*", "lucytop.yaml:panes.*",
          # LLM profiles: what a profile is for, what it needs from a provider and how long it may run stay fixed.
          "lucytop.yaml:llm.profiles.*.role", "lucytop.yaml:llm.profiles.*.needs", "lucytop.yaml:llm.profiles.*.timeout",
          "lucytop.yaml:models.light_free_mb_min",   # the free-memory threshold's floor: Lucy's free loads never go below it
          # what the installer downloads for the knowledge library (URLs) and the sha256 each file must match.
          "lucytop.yaml:knowledge.models.*",
          # plan 35 K-e: an embedding space is turned on only by an approved model Decision (knowledge/spaces.py)
          "lucytop.yaml:knowledge.spaces.*.enabled",
          # data tables: what feeds a safety or privacy judgement stays in the repo file.
          "data/lazy_route.yaml:careful", "data/lazy_route.yaml:careful.*",          # destructive commands (second opinion)
          "data/connections.yaml:telemetry", "data/connections.yaml:telemetry.*",    # what is flagged as telemetry
          "data/connections.yaml:sharing_ports", "data/connections.yaml:sharing_ports.*",  # remote screen-sharing detection
          "data/connections.yaml:sensors", "data/connections.yaml:sensors.*",        # mic/camera/speaker in use
          "data/connections.yaml:tailscale_app")                                     # a program LucyTop runs
_NAME = re.compile(r"[a-z][a-z0-9_]*")
# Overrides of keys that moved; llm.gateway reads them (read-only) until llm.gateway.migrate() moves them.
MOVED_KEYS = {"lucytop.yaml:lazy.models.answer": "lucytop.yaml:llm.profiles.lazy_answer.model",
              "lucytop.yaml:lazy.models.classify": "lucytop.yaml:llm.profiles.lazy_classify.model"}


def warn(message):
    print(f"LucyTop: {message}", file=sys.stderr)


@lru_cache(maxsize=None)
def base(relpath):
    """The repo's YAML, without personal overrides."""
    with open(ROOT/relpath, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _relkey(relpath):
    return str(relpath).removeprefix("config/")


def schema():
    return base("config/schema.yaml")


_wild = [None, ()]


def _wildcards(table):
    """The schema's wildcard keys as (relpath:segments, entry); "*" stands for exactly one segment, anywhere."""
    if _wild[0] is not table:
        _wild[:] = [table, tuple((k.split("."), v) for k, v in table.items() if "*" in k)]
    return _wild[1]


def spec(key):
    """The schema entry that covers "<relpath>:<dotted.path>", or None. Denied keys are never covered."""
    if any(fnmatch.fnmatchcase(key, pattern) for pattern in DENIED):
        return None
    table = schema()
    if key in table:
        return table[key]
    parts = key.split(".")
    entry = table.get(key.rpartition(".")[0]+".*") if len(parts) > 1 and parts[-1] else None
    if entry is None:
        entry = next((v for pattern, v in _wildcards(table) if len(pattern) == len(parts) and
                      all(p == "*" and q or p == q or p.endswith(":*") and q.startswith(p[:-1]) and q != p[:-1]
                          for p, q in zip(pattern, parts))), None)   # "file.yaml:*" also matches a top-level key
    if entry is None:
        return None
    # A wildcard covers only children that exist in the base file, so a typo cannot add a new job, profile or key.
    relpath, _, dotted = key.partition(":")
    node = base(f"config/{relpath}")
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return entry


def validate_value(entry, value):
    """Coerce value to the schema entry's type or raise ValueError with the reason."""
    kind = entry.get("type")
    if kind == "bool":
        if isinstance(value, str) and value.strip().lower() in ("true", "false", "yes", "no", "on", "off"):
            value = value.strip().lower() in ("true", "yes", "on")
        if not isinstance(value, bool):
            raise ValueError("expected true or false")
        return value
    if kind in ("int", "float"):
        what = "a whole number" if kind == "int" else "a number"
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValueError(f"expected {what}")
        try:
            number = value if not isinstance(value, str) else (int(value) if re.fullmatch(r"\s*[-+]?\d+\s*", value) else float(value))
        except ValueError:
            raise ValueError(f"expected {what}") from None
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError("expected a finite number")
        if kind == "int":
            if number != int(number):
                raise ValueError(f"expected {what}")
            number = int(number)
        else:
            number = float(number)
        if "min" in entry and number < entry["min"]:
            raise ValueError(f"must be at least {entry['min']}")
        if "max" in entry and number > entry["max"]:
            raise ValueError(f"must be at most {entry['max']}")
        return number
    if kind == "choice":
        if value not in entry["choices"]:
            raise ValueError("must be one of " + ", ".join(map(str, entry["choices"])))
        return value
    if kind == "str":
        if entry.get("nullable") and (value is None or value in ("null", "~")):
            return None
        if not isinstance(value, str):
            raise ValueError("expected text")
        if "pattern" in entry and not re.fullmatch(entry["pattern"], value):
            raise ValueError("not an allowed value")
        return value
    if kind == "strlist":
        if isinstance(value, str):
            try:
                value = yaml.safe_load(value)
            except yaml.YAMLError:
                raise ValueError("expected a list like [a, b]") from None
        if not isinstance(value, list):
            raise ValueError("expected a list like [a, b]")
        if not all(_text(item, 200) for item in value):
            raise ValueError("list items must be text (1-200 characters; quote words like On or Off)")
        if "item_pattern" in entry and not all(re.fullmatch(entry["item_pattern"], item) for item in value):
            raise ValueError("a list item is not an allowed value")
        if len(value) > entry.get("max_length", 500):
            raise ValueError(f"list may have at most {entry.get('max_length', 500)} items")
        return list(value)
    if kind == "routes":   # LLM fallbacks: "id" / "id:model" text, or {provider, model, allow_metered}
        if isinstance(value, str):
            try:
                value = yaml.safe_load(value)
            except yaml.YAMLError:
                raise ValueError("expected a list like [a, b:model, {provider: a, allow_metered: true}]") from None
        if not isinstance(value, list):
            raise ValueError("expected a list like [a, b:model, {provider: a, allow_metered: true}]")
        for item in value:
            if isinstance(item, dict):
                if not set(item) <= {"provider", "model", "allow_metered"} or not isinstance(item.get("provider"), str) \
                        or not isinstance(item.get("allow_metered", False), bool) \
                        or not (item.get("model") is None or isinstance(item["model"], str)):
                    raise ValueError("a mapping item has provider (text), optional model (text) and allow_metered (true/false)")
                text = item["provider"]+(f":{item['model']}" if item.get("model") is not None else "")
            elif _text(item, 200):
                text = item
            else:
                raise ValueError("list items must be text or {provider, model, allow_metered}")
            if "item_pattern" in entry and not re.fullmatch(entry["item_pattern"], text):
                raise ValueError("a list item is not an allowed value")
        if len(value) > entry.get("max_length", 500):
            raise ValueError(f"list may have at most {entry.get('max_length', 500)} items")
        return copy.deepcopy(value)
    if kind == "strmap":
        if isinstance(value, str):
            try:
                value = yaml.safe_load(value)
            except yaml.YAMLError:
                raise ValueError("expected a mapping like {key: text}") from None
        if not isinstance(value, dict):
            raise ValueError("expected a mapping like {key: text}")
        if len(value) > entry.get("max_length", 1000):
            raise ValueError(f"at most {entry.get('max_length', 1000)} entries")
        for k, v in value.items():
            if not _text(k, 200) or not _text(v, 300):
                raise ValueError(f"entry {k!r}: keys and values must be text (quote words like On or Off)")
            if "key_pattern" in entry and not re.fullmatch(entry["key_pattern"], k):
                raise ValueError(f"entry {k!r}: not an allowed key")
            if "choices" in entry and v not in entry["choices"]:
                raise ValueError(f"entry {k!r}: must be one of " + ", ".join(entry["choices"]))
        return dict(value)
    if kind == "regex":
        if not _text(value, entry.get("max_chars", 2000)):
            raise ValueError("expected a regular expression as text")
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"not a valid regular expression: {exc}") from None
        return value
    if kind == "list":
        if isinstance(value, str):
            try:
                value = yaml.safe_load(value)
            except yaml.YAMLError:
                raise ValueError("expected a list like [1, 2]") from None
        if not isinstance(value, list):
            raise ValueError("expected a list like [1, 2]")
        items = []
        for item in value:
            if isinstance(item, bool) or not isinstance(item, int):
                raise ValueError("list items must be whole numbers")
            if item < entry.get("item_min", item) or item > entry.get("item_max", item):
                raise ValueError(f"list items must be {entry.get('item_min')}..{entry.get('item_max')}")
            items.append(item)
        if entry.get("unique") and len(set(items)) != len(items):
            raise ValueError("list items must be distinct")
        if "length" in entry and len(items) != entry["length"]:
            raise ValueError(f"list must have {entry['length']} items")
        if len(items) > entry.get("max_length", len(items)):
            raise ValueError(f"list may have at most {entry['max_length']} items")
        if entry.get("length") and sorted(items) != list(range(entry["item_min"], entry["item_min"]+entry["length"])):
            raise ValueError("list must use every index once")
        return items
    raise ValueError("unknown setting type")


def _text(value, most):
    return isinstance(value, str) and 0 < len(value) <= most and not any(ch in value for ch in "\x00\r")


def whole(name):
    """For a config file name: True for a dotted path that is one value (a mapping replaced whole, type strmap), so
    leaves() stops there; its keys may hold dots (service labels)."""
    def stop(dotted):
        entry = spec(f"{name}:{dotted}") if dotted else None
        return bool(entry) and entry.get("type") == "strmap"
    return stop


def overrides_path():
    return data_dir()/"settings.yaml"


_overrides_cache = {}
STAT_EVERY = 1.0  # seconds between stats of settings.yaml on the hot path (config can't configure its own reader)
_clock = time.monotonic  # bound here so tests that mock time.monotonic don't drive the config cache


def overrides(fresh=False):
    """Personal overrides keyed by config relpath. Cached on the file's mtime, which is checked at most every
    STAT_EVERY seconds unless fresh; never raises."""
    path = overrides_path()
    hit = _overrides_cache.get(path)
    if hit and not fresh and _clock()-hit[2] < STAT_EVERY:
        return hit[1]
    try:
        st = os.stat(path)
        stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
    except FileNotFoundError:
        stamp = None
    except OSError as exc:
        stamp = ("error", str(exc))
    if hit and hit[0] == stamp:
        _overrides_cache[path] = (stamp, hit[1], _clock())
        return hit[1]
    if stamp is None:
        _overrides_cache[path] = (stamp, {}, _clock())
        return _overrides_cache[path][1]
    data = {}
    try:
        if stamp[0] == "error":
            raise OSError(stamp[1])
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, dict) for k, v in data.items()):
            raise ValueError("expected a mapping of file name to settings")
    except (OSError, ValueError, yaml.YAMLError, UnicodeDecodeError) as exc:
        warn(f"ignoring {path}: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}")
        data = {}
    _overrides_cache[path] = (stamp, data, _clock())
    return data


def leaves(node, prefix="", stop=None):
    """(dotted path, value) for every leaf: lists, scalars and empty mappings are leaves, and so is any path stop()
    accepts (see whole())."""
    if isinstance(node, dict) and node and not (stop and prefix and stop(prefix)):
        for key, value in node.items():
            yield from leaves(value, f"{prefix}.{key}" if prefix else str(key), stop)
    else:
        yield prefix, node


def _merged(relpath, mine):
    out = copy.deepcopy(base(relpath))
    name = _relkey(relpath)
    for dotted, value in leaves(mine, stop=whole(name)):
        if f"{name}:{dotted}" in MOVED_KEYS:
            continue  # read by llm.gateway until migrate() moves it; no warning
        entry = spec(f"{name}:{dotted}")
        try:
            if entry is None:
                raise ValueError("not an editable setting")
            value = validate_value(entry, value)
        except ValueError as exc:
            warn(f"ignoring override {name}:{dotted}: {exc}")
            continue
        node = out
        parts = dotted.split(".")
        for part in parts[:-1]:
            if not isinstance(node.get(part), dict):
                node[part] = {}
            node = node[part]
        node[parts[-1]] = value
    return out


_loaded = {}


def load(relpath):
    """The base YAML with personal overrides merged in. Cached; edits to settings.yaml apply by mtime."""
    mine = overrides().get(_relkey(relpath))
    if not mine:
        return base(relpath)
    hit = _loaded.get(relpath)
    if hit and hit[0] is mine:
        return hit[1]
    merged = _merged(relpath, mine)
    _loaded[relpath] = (mine, merged)
    return merged


def config():
    return load(MAIN)


def reset():
    base.cache_clear()
    _overrides_cache.clear()
    _loaded.clear()


load.cache_clear = reset


_REQUIRED = object()


def get(path, default=_REQUIRED):
    """The value at a dotted path of lucytop.yaml (personal overrides applied); KeyError when it is missing, unless a
    default is given (the value code used before the setting existed, so behaviour is unchanged without it)."""
    node = config()
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            if default is not _REQUIRED:
                return default
            raise KeyError(f"{MAIN}: {path}")
        node = node[part]
    return node


def number(path, default):
    """get(path, default) as the default's type (int or float): a tunable read where it is used."""
    try:
        value = get(path)
    except KeyError:
        return default
    try:
        return type(default)(value)
    except (TypeError, ValueError):
        return default


def claude_cli():
    dirs = []
    for entry in get("claude.search_paths"):
        entry = os.path.expanduser(str(entry))
        if not os.path.isabs(entry):
            raise ValueError(f"{MAIN}: claude.search_paths entry must be absolute: {entry}")
        if os.path.isdir(entry):
            dirs.append(entry)
    return (shutil.which("claude", path=os.pathsep.join(dirs)) if dirs else None) or shutil.which("claude")


def data_dir(platform=None):
    """paths.data_dir when set, else the platform default (macOS ~/Library/Application Support/LucyTop/Lazy, Linux
    $XDG_DATA_HOME/lucytop). From the base file: paths are not overridable, and reading overrides needs the data folder."""
    from lucytop.core.python import resolve_data_dir
    paths = base(MAIN)["paths"]
    return Path(resolve_data_dir(paths.get("data_dir"), paths.get("data_dir_default"), platform or sys.platform))


def venv_dir():
    """The installer's private Python environment (paths.venv, relative to the data folder)."""
    return data_dir()/os.path.expanduser(str(base(MAIN)["paths"]["venv"]))


def tools_dir():
    """The user-space toolchain the installer may put in place (micromamba and its env/), never root."""
    return data_dir()/"tools"


def tmux():
    """The tmux LucyTop runs: paths.tmux when set; else tmux on PATH; else the installer's user-space tmux; else "tmux"."""
    explicit = str(base(MAIN)["paths"].get("tmux") or "")
    if explicit:
        return os.path.expanduser(explicit)
    found = shutil.which("tmux")
    if found:
        return found
    local = tools_dir()/"env"/"bin"/"tmux"
    return str(local) if os.access(local, os.X_OK) else "tmux"


def use_tmux():
    """Put the chosen tmux's folder first on PATH, so every `tmux` LucyTop and its panes run is that one."""
    chosen = tmux()
    found = shutil.which("tmux")
    if os.path.isabs(chosen) and not (found and os.path.realpath(found) == os.path.realpath(chosen)):
        folder = os.path.dirname(chosen)
        parts = os.environ.get("PATH", os.defpath).split(os.pathsep)
        if parts[:1] != [folder]:
            os.environ["PATH"] = os.pathsep.join([folder, *[p for p in parts if p != folder]])
    return chosen


def bin_dir():
    """Where the Swift helpers are compiled (built on demand, never in the checkout)."""
    return data_dir()/"bin"


def tmux_socket():
    # LUCYTOP_SOCKET overrides the config so tests and a second copy can run beside the live one.
    return os.environ.get("LUCYTOP_SOCKET") or str(base(MAIN)["paths"]["tmux_socket"])


def read_prompt_file(path):
    """(front matter dict, body) of a prompt .md file. The front matter between leading --- lines is optional;
    the body is the rest with one trailing newline removed. Raises ValueError on bad front matter."""
    with open(path, encoding="utf-8", newline="") as f:  # byte-exact: no newline translation
        raw = f.read()
    meta = {}
    if raw.startswith("---\n"):
        end = raw.find("\n---\n", 3)
        if end < 0 and raw.endswith("\n---"):
            end = len(raw)-4
        if end < 0:
            raise ValueError(f"{path}: front matter is not closed with ---")
        try:
            meta = yaml.safe_load(raw[4:end]) or {}
        except yaml.YAMLError as exc:
            raise ValueError(f"{path}: bad front matter: {exc}") from None
        if not isinstance(meta, dict):
            raise ValueError(f"{path}: front matter must be a mapping")
        raw = raw[end+5:]
    return meta, raw[:-1] if raw.endswith("\n") else raw


def private_folder(path):
    """Make folder path private (0700) and return it: every missing folder on the way is created 0700 (Path.mkdir with
    parents=True leaves the parents at the umask's 0755), and a folder of LucyTop's own inside the data folder that a
    looser create left open is repaired to 0700: only a real directory (never a symlink) owned by this uid. Anything
    else (a symlink, another owner's folder) is left as found for the caller's private check to refuse."""
    import stat
    path = Path(path)
    missing, p = [], path
    while not os.path.lexists(p) and p != p.parent:
        missing.append(p)
        p = p.parent
    for p in reversed(missing):
        try:
            os.mkdir(p, 0o700)
        except FileExistsError:
            pass
    root = data_dir()
    try:
        inside = path.relative_to(root)
    except ValueError:
        return path
    for p in [root.joinpath(*inside.parts[:n]) for n in range(len(inside.parts), 0, -1)]:
        try:
            st = os.lstat(p)
            if stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and st.st_mode & 0o077:
                os.chmod(p, 0o700, **({"follow_symlinks": False} if os.chmod in os.supports_follow_symlinks else {}))
        except (OSError, NotImplementedError):
            continue
    return path


def private(path):
    """Create or tighten a data file to owner-only. SQLite copies the mode to -wal and -shm."""
    if not path.exists():
        os.close(os.open(path,os.O_CREAT|os.O_WRONLY,0o600))
    for item in (path,path.with_name(path.name+"-wal"),path.with_name(path.name+"-shm")):
        try:
            if item.exists() and not item.is_symlink() and item.stat().st_mode & 0o077:
                os.chmod(item,0o600)
        except OSError:
            pass
    return path


def write_private(path, text):
    """Atomic, owner-only write (0600 file in a 0700 data folder); text is written byte-exact."""
    private_folder(data_dir())  # the store insists on a private folder
    private_folder(path.parent)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    private(path)


UI_STATE = "ui_state.json"   # <data folder>/ui_state.json: the views' small remembered facts (Home's strip, the Mind legend)


def ui_state(key, value=None, wait=2.0):
    """A remembered UI fact in <data folder>/ui_state.json: read when value is None, else set. A write is a
    read-modify-write under an flock on ui_state.lock (every view process shares it), so no writer loses another's
    key; it waits at most wait seconds for the lock, then raises. Off the curses thread only."""
    import fcntl
    import json
    path = data_dir()/UI_STATE

    def read():
        try:
            got = json.loads(path.read_text())
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}
    if value is None:
        return read().get(key)
    private_folder(data_dir())
    with open(data_dir()/"ui_state.lock", "a+") as handle:
        deadline = time.monotonic()+float(wait)
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("ui_state.json is busy")
                time.sleep(.01)
        try:
            state = read()
            state[key] = value
            write_private(path, json.dumps(state)+"\n")
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
    return value


def prompt_file_text(body):
    """An override file: an empty front matter block, then the body, so any body round-trips exactly."""
    return "---\n---\n"+body+"\n"


def migrate_prompt_override(name):
    """A <name>.yaml override with no .md beside it becomes <name>.md; the old file is kept as .yaml.migrated."""
    folder = data_dir()/"prompts"
    old, new = folder/f"{name}.yaml", folder/f"{name}.md"
    if not old.exists() or new.exists():
        return
    try:
        with open(old, encoding="utf-8") as f:
            text = (yaml.safe_load(f) or {})["text"]
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        write_private(new, prompt_file_text(text))
        os.replace(old, folder/f"{name}.yaml.migrated")
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError, UnicodeDecodeError) as exc:
        warn(f"ignoring prompt override {old}: {exc!r}"[:300])


def prompt_meta(name):
    """The repo prompt's front matter (description, meta)."""
    if not _NAME.fullmatch(name):
        raise ValueError(f"bad prompt name: {name}")
    return read_prompt_file(ROOT/"config"/"prompts"/f"{name}.md")[0]


def prompt_layers(name):
    """{"base": repo text, "yours": your override text or None, "effective": what prompt() uses}."""
    if not _NAME.fullmatch(name):
        raise ValueError(f"bad prompt name: {name}")
    text = read_prompt_file(ROOT/"config"/"prompts"/f"{name}.md")[1]
    yours = None
    folder = data_dir()/"prompts"
    migrate_prompt_override(name)
    path = folder/f"{name}.md"
    if path.exists():
        try:
            candidate = read_prompt_file(path)[1]
            if not string.Template(candidate).is_valid():
                raise ValueError("invalid $ placeholder")
            if set(string.Template(candidate).get_identifiers()) != set(string.Template(text).get_identifiers()):
                raise ValueError("placeholders differ from the repo prompt")
            yours = candidate
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            warn(f"ignoring prompt override {path}: {exc!r}"[:300])
    return {"base": text, "yours": yours, "effective": yours if yours is not None else text}


def prompt(name, **values):
    return string.Template(prompt_layers(name)["effective"]).substitute(values)


def resolve(name):
    import inspect
    import lucytop.jobs.metrics as lucy_metrics, lucytop.jobs.storage as lucy_storage, lucytop.ui.explorer as lucy_explorer
    import lucytop.models.jobs as lucy_model_jobs
    for module in (lucy_metrics, lucy_storage, lucy_explorer, lucy_model_jobs):
        fn = vars(module).get(name)
        if inspect.isfunction(fn) and fn.__module__ == module.__name__ and not name.startswith("_"):
            return fn
    raise ValueError(f"unknown job: {name}")
