"""The plugin contract for agent CLIs (codex, gemini, opencode later) and its loader. A CLIPlugin is an Adapter with an
id, a bounded version(), its lockdown for a private scratch folder (deny-all policy, read-only sandbox, scratch cwd and
config; a security boundary, kept in code) and the CLI's own login files, linked into the scratch home, never copied.
A plugin runs only when its id is listed in llm.plugins; it never has notools until the no-tools canary (llm/canary.py)
passed for its current version."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import lucytop.core.config as lucy_config
import lucytop.plane.store as lucy_store
from lucytop.llm.adapters import CAPS, Adapter

ID = re.compile(r"[a-z][a-z0-9_-]{0,31}")   # as the registry's ids
VERSION_SECONDS = 5   # most seconds `<cli> --version` may take
VERSION_CHARS = 80

_registered = {}   # id -> CLIPlugin subclass


class CLIPlugin(Adapter):
    """An agent CLI. Subclasses set id, name, cli (command or path) and caps, and define argv() and lockdown()."""
    id = ""
    cli = ""

    def available(self):
        return (True, "") if self.cli and shutil.which(self.cli) else (False, f"{self.cli or self.id} CLI not found")

    def version(self):
        """The first line of `<cli> --version` (bounded, no prompt), masked; "" when it cannot be read."""
        try:
            out = subprocess.run([self.cli, "--version"], stdin=subprocess.DEVNULL, capture_output=True,
                                 timeout=VERSION_SECONDS, start_new_session=True).stdout
        except (OSError, subprocess.SubprocessError):
            return ""
        line = (out.decode("utf-8", "replace").strip().splitlines() or [""])[0]
        return lucy_store.mask_text(line)[0][:VERSION_CHARS]

    def lockdown(self, scratch):
        """{"env": {...}, "cwd": a folder inside scratch, "args": [...]}: how this CLI runs with every built-in tool off."""
        raise NotImplementedError

    def login_files(self):
        """The CLI's own login files, linked (never copied) into the scratch home at their place under HOME."""
        return []


def register(cls):
    """Make a CLIPlugin subclass loadable under its id. ValueError for a bad id or capability."""
    if not (isinstance(cls, type) and issubclass(cls, CLIPlugin)):
        raise ValueError(f"{cls!r} is not a CLIPlugin")
    pid = cls.id
    if not (isinstance(pid, str) and ID.fullmatch(pid)):
        raise ValueError(f"plugin {cls.__name__}: bad id {pid!r}")
    if not set(cls.caps) <= CAPS:
        raise ValueError(f"plugin {pid}: unknown capabilities {sorted(set(cls.caps)-CAPS)}")
    _registered[pid] = cls


def load(enabled):
    """{id: adapter} for the registered plugins whose ids are listed in enabled (llm.plugins); others are left out."""
    return {pid: _registered[pid]() for pid in enabled or [] if pid in _registered}


def enabled():
    return load(lucy_config.get("llm.plugins") or [])


def prepare(adapter, scratch):
    """Lay out a private scratch for one run: <scratch>/home with the login files linked in, then the adapter's lockdown.
    Returns {"env", "cwd", "args"}: env is PATH plus the lockdown's env with HOME forced to the scratch home; cwd must lie
    inside scratch (ValueError otherwise)."""
    scratch = Path(scratch).resolve()
    home, real = scratch/"home", Path.home()
    home.mkdir(mode=0o700, exist_ok=True)
    for f in adapter.login_files():
        f = Path(f).expanduser()
        link = home/(f.relative_to(real) if f.is_relative_to(real) else f.name)
        link.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not link.is_symlink():
            os.symlink(f, link)
    spec = adapter.lockdown(scratch)
    cwd = Path(spec.get("cwd") or scratch).resolve()
    if not cwd.is_relative_to(scratch):
        raise ValueError(f"plugin {adapter.id}: lockdown cwd {cwd} is outside its scratch")
    env = {"PATH": os.environ.get("PATH", os.defpath), **{str(k): str(v) for k, v in (spec.get("env") or {}).items()},
           "HOME": str(home)}
    return {"env": env, "cwd": str(cwd), "args": [str(a) for a in spec.get("args") or []]}
