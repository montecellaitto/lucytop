#!/usr/bin/env python3
"""Shim, remove in Stage 3: moved to src/lucytop/lucy/mcp.py. Live panes, Lazy shells and ~/.claude.json may still
run this path; it runs the new file with the same arguments (restore_main upgrades panes on respawn)."""
import os
import runpy
import sys

if __name__ != "__main__":
    raise ImportError("lucy_mcp.py moved to src/lucytop/lucy/mcp.py: import lucytop.lucy.mcp")
sys.argv[0] = os.path.join(os.path.dirname(os.path.realpath(__file__)), "src", "lucytop", "lucy", "mcp.py")
runpy.run_path(sys.argv[0], run_name="__main__")
