"""Read-only diagnosis. Fixes are offered for an owner Decision, never applied by a probe."""
import sqlite3
import sys
from contextlib import closing, nullcontext

from lucytop.core import config, install
from lucytop.models import jobs
from lucytop.plane import models, store
from lucytop.storage import db as storage


def report():
    lines = [f"Python {sys.version.split()[0]}"]
    sqlite = install._sqlite()
    lines.append(sqlite)
    if "searched with numpy" in sqlite:
        lines.append("  Fix: Decision required to install sqlite-vec or use a Python with SQLite extension loading; numpy recall still works.")
    claude = config.claude_cli()
    lines.append("Claude CLI: present (login not checked)" if claude else "Claude CLI: missing; the terminal and tier-0 recall still work.")
    if not claude:
        lines.append("  Fix: install Claude Code and sign in at an owner terminal; diagnosis never starts a login.")
    minilm = install._minilm()
    lines.append(minilm)
    if "optional-absent" in minilm or "missing" in minilm:
        lines.append("  Fix: request a Decision for the pinned MiniLM model; keyword recall works until it is available.")
    try:
        context = closing(storage.connect(store.path(), "state", "ro")) if store.path().is_file() else nullcontext(None)
        with context as db:
            if db is not None:
                db.row_factory = sqlite3.Row
            hardware = models.hardware(db)
            found = jobs.state(db)["servers"] if db is not None else []
            lines.append(f"Models: tier 0, no local LLM; suggested hardware tier {hardware['suggested_tier']} (opt-in).")
            free = hardware["disk_free_bytes"]
            lines.append("Free disk: unknown" if free is None else f"Free disk: {free/(1 << 30):.1f} GiB")
            for entry in models.registry(found):
                lines.append(f"Server {entry['id']}: {'last observed up' if entry['up'] else 'optional, not observed running'}; tier 0 needs no local LLM.")
    except (OSError, ValueError, sqlite3.Error) as exc:
        lines.append(f"Model/store diagnosis unavailable: {store.mask(str(exc))}")
        lines.append("  Fix: request a Decision to repair the reported store or registry; no files were changed.")
    return [store.mask_text(line)[0] for line in lines]


def run_cli(out=None):
    print("\n".join(report()), file=out or sys.stdout)
    return 0


def fix(piece):
    import shlex
    from lucytop.plane import actions
    if piece == "minilm":
        command = [sys.executable, str(config.ROOT/"lucytop.py"), "--init", "librarian"]
    elif piece == "extensions":
        command = [str(config.ROOT/"install.sh"), "--user-tools"]
    elif piece == "claude":
        command = ["claude", "auth", "login"]
    else:
        entry = next((e for e in models.registry([]) if e["id"] == piece), None)
        if entry is None or not isinstance(entry["install"], dict) or "brew" not in entry["install"]:
            raise ValueError("no automatic install recipe; install this adopted server at its own terminal")
        command = ["brew", "install", entry["install"]["brew"]]
    with store.connect() as db:
        return {"decision":actions.propose(db, "command", f"doctor: fix {piece}", "spends", "owner",
                {"command":shlex.join(command), "why":"Owner terminal step; approval drafts it without Enter. Review download/disk estimates before running it."})}
