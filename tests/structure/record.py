#!/usr/bin/env python3
"""Record the before-move fixtures the structure guards compare against (run once, on the flat layout):
surface.json, collected.txt, security.json, entry.json and pane_commands.json.

    python3 tests/structure/record.py
"""
import json
import os
import shlex
import sys
import tempfile
from pathlib import Path
from unittest import mock

os.environ["HOME"] = tempfile.mkdtemp(prefix="lucytop-record-home-")  # never the real data folder
sys.path.insert(0, str(Path(__file__).resolve().parent))
import structure_helpers as h  # noqa: E402

sys.path.insert(0, str(h.REPO))


def pane_commands():
    """Today's tmux pane start commands, with the interpreter and checkout as {PY} and {REPO}."""
    cli, header, cfg = h.load("lucytop.py"), h.load("lazy_header.py"), h.load("lucy_config.py")
    with mock.patch.object(cfg, "claude_cli", return_value="/fake/claude"):
        argvs = {k: cli.pane_command(k) for k in ("Home", "T", "Rail", "Logs", "B", "C")}
        argvs.update({"ctl:"+k: cli.control_command(k) for k in ("settings", "services", "prompts", "meta", "claude")})
        argvs.update({"mind:"+k: cli.mind_command(k) for k in ("mind", "thoughts", "bus")})   # Track K: the Mind window
    argvs["header"] = [sys.executable, str(Path(header.__file__).resolve()), "/scratch/lazy", "%5"]
    return {k: shlex.join(v).replace(sys.executable, "{PY}").replace(str(h.REPO), "{REPO}") for k, v in argvs.items()}


def main():
    if h.MOVED:
        raise SystemExit("record.py records the flat layout; it already moved")
    out = h.HERE
    (out/"surface.json").write_text(json.dumps({old: h.surface(h.path(old)) for old in h.PY}, indent=1)+"\n")
    (out/"security.json").write_text(json.dumps(h.security(), indent=1, ensure_ascii=False)+"\n")
    (out/"collected.txt").write_text("\n".join(sorted(h.collected()))+"\n")
    with tempfile.TemporaryDirectory() as home:
        entry = h.entry_outputs(home)
        entry["native_tools"] = h.mcp_tools(h.path("lucy_mcp.py"), "native", home)
    (out/"entry.json").write_text(json.dumps(entry, indent=1, ensure_ascii=False)+"\n")
    (out/"pane_commands.json").write_text(json.dumps(pane_commands(), indent=1)+"\n")


if __name__ == "__main__":
    main()
