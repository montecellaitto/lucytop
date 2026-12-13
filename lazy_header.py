#!/usr/bin/env python3
"""Shim, remove in Stage 3: moved to src/lucytop/lazy/header.py. Live panes, Lazy shells and ~/.claude.json may still
run this path; it runs the new file with the same arguments (restore_main upgrades panes on respawn)."""
import os
import runpy
import sys

if __name__ != "__main__":
    raise ImportError("lazy_header.py moved to src/lucytop/lazy/header.py: import lucytop.lazy.header")
sys.argv[0] = os.path.join(os.path.dirname(os.path.realpath(__file__)), "src", "lucytop", "lazy", "header.py")
runpy.run_path(sys.argv[0], run_name="__main__")
