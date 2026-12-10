"""YAML settings loader and shared helpers (Claude finder, data folder, tmux socket)."""
import os
import shutil
import string
import sys
from functools import lru_cache
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("LucyTop needs PyYAML: pip install pyyaml")

ROOT = Path(__file__).resolve().parent
MAIN = "config/lucytop.yaml"


@lru_cache(maxsize=None)
def load(relpath):
    with open(ROOT/relpath, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def config():
    return load(MAIN)


def reset():
    load.cache_clear()


def get(path):
    node = config()
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(f"{MAIN}: {path}")
        node = node[part]
    return node


def claude_cli():
    dirs = []
    for entry in get("claude.search_paths"):
        entry = os.path.expanduser(str(entry))
        if not os.path.isabs(entry):
            raise ValueError(f"{MAIN}: claude.search_paths entry must be absolute: {entry}")
        if os.path.isdir(entry):
            dirs.append(entry)
    return (shutil.which("claude", path=os.pathsep.join(dirs)) if dirs else None) or shutil.which("claude")


def data_dir():
    return Path(os.path.expanduser(str(get("paths.data_dir"))))


def tmux_socket():
    return str(get("paths.tmux_socket"))


def prompt(name, **values):
    return string.Template(load(f"prompts/{name}.yaml")["text"]).substitute(values)
