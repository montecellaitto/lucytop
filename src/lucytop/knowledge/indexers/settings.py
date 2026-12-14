"""The `settings` indexer (design 26 §4.3): preference files and tool configs, hard docs (true by source), kind
"setting", always masked. Sources: the files under knowledge.settings_dirs (~/Library/Preferences, /Library/Preferences,
~/.config: a bounded walk) and the files knowledge.settings_files names (~/.zshrc, ~/.gitconfig, ...). A plist (by name
or by its header) is parsed with plistlib (never `defaults`) and flattened to `key.path = value` lines, binary values as
their size only; any other file is read as text (a file with NUL bytes is skipped). Everything is read through the guard
(browser and password-manager preferences, ~/.config/gh, .env files, FIFOs, files over knowledge.max_file_kb are never
read) and masked (lucy_guard.clean) before chunking. Versioned by mtime and size."""
import datetime
import itertools
import os
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.knowledge.guard as lucy_guard
from lucytop.knowledge.indexers.base import folders, pack, parse_plist, stat, version, walk

DEPTH = 12   # nesting levels of a plist flattened; deeper values are summarised


def flatten(value, prefix="", out=None, level=0):
    """`key.path = value` lines of a parsed plist."""
    out = [] if out is None else out
    if isinstance(value, dict):
        if level >= lucy_config.number("knowledge.plist_depth", DEPTH):
            out.append(f"{prefix} = <{len(value)} keys>")
            return out
        for key in sorted(value, key=str):
            flatten(value[key], f"{prefix}.{key}" if prefix else str(key), out, level+1)
    elif isinstance(value, (list, tuple)):
        if level >= lucy_config.number("knowledge.plist_depth", DEPTH):
            out.append(f"{prefix} = <{len(value)} items>")
            return out
        for i, item in enumerate(value):
            flatten(item, f"{prefix}[{i}]", out, level+1)
    elif isinstance(value, (bytes, bytearray)):
        out.append(f"{prefix} = <{len(value)} bytes>")
    elif isinstance(value, datetime.datetime):
        out.append(f"{prefix} = {value.isoformat()}")
    else:
        out.append(f"{prefix} = {value}")
    return out


def _plist(path, data):
    return path.endswith(".plist") or data.startswith((b"bplist", b"<?xml"))


class Settings:
    name, kind, hard = "settings", "setting", True

    def discover(self, stop=None, report=None):
        done = set()
        paths = itertools.chain((p for root in folders("settings_dirs") for p in walk(root, stop, depth=4)),
                                folders("settings_files"))
        for path in paths:
            st = stat(path)
            if st is None or (st.st_dev, st.st_ino) in done or lucy_guard.path_text(path) is None:
                continue
            done.add((st.st_dev, st.st_ino))
            yield {"id": f"setting:{path}", "ref": path, "version": version(st), "path": path}

    def read(self, src):
        path = src["path"]
        data = lucy_guard.read(path)
        if _plist(path, data):
            try:
                text = "\n".join(flatten(parse_plist(data)))
            except (ValueError, RecursionError, OverflowError) as exc:
                raise ValueError(f"{path}: not a property list") from exc
            title = Path(path).stem
        else:
            if b"\0" in data[:8192]:
                return None   # binary
            text, title = data.decode("utf-8", errors="replace"), Path(path).name
        text = lucy_guard.clean(text)
        if not text.strip():
            return None
        lines = [l for l in text.split("\n") if l.strip()]
        return {"kind": self.kind, "title": title[:200]}, pack(lines, head=lucy_guard.clean(f"{title}:"), sep="\n")
