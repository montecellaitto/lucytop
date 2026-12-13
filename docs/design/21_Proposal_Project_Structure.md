# Proposal: project structure for LucyTop (for review before anything moves)

Status: **built on `feature/stage2-summary` (unmerged) · Dec 13 note (25 §D2):** the tmux layout code lives in `src/lucytop/cli.py`, not a `layout/` package; design 24 adds a `src/lucytop/llm/` subpackage (gateway, adapters, tool catalog, recipes); `lucy/log_summary.py` becomes a task in plan 20. Originally: proposal, applied to the Stage 2 branch after Task 13, before the merge to main.

## Why

The repo root holds 37 Python modules, 2 Swift sources, a zip, a plan, the zsh rc and the `lazy` script side by side; tests are one flat folder of 46 files; docs live in two folders (`docs/`, `development_docs/`). Module prefixes (`lucy_`, `lazy_`) do the job a package would.

## Proposed tree (standard `src/` layout, run from the checkout, no install step)

```
LucyTop/
├── lucytop.py            # front door (kept): 10-line launcher → lucytop.cli.main
├── lazy                  # front door (kept): the Lazy CLI, symlinked from ~/.local/bin/lazy
├── pyproject.toml        # new: name, python>=3.11, deps (PyYAML, mcp), pytest config (pythonpath=src, testpaths)
├── requirements.txt      # kept (pyproject is the source; this stays for pip -r users)
├── README.md             # new: what it is, how to run, where things are
├── CLAUDE.md
├── config/               # unchanged (settings, prompts, data, schema, runbook)
├── src/lucytop/
│   ├── __init__.py
│   ├── cli.py            # argparse + main() from lucytop.py
│   ├── layout/           # (not built: this lives in cli.py) tmux windows and panes: main_page, restore_main, reflow, control_page, resize
│   ├── llm/              # (added by design 24) gateway.py, adapters/, tools.py, canary.py, recipes.py
│   ├── core/             # config.py, python.py (ensure), secrets.py, text.py (was lucy_layout: fit/wrap/columns), measure.py
│   ├── plane/            # store.py, collector.py, service.py, readers.py (was lucy_plane), summary.py, access.py
│   ├── jobs/             # collectors: metrics.py, storage.py, connections.py, apps.py, account.py
│   ├── ui/               # curses panes: overview.py, explorer.py, services.py, network.py, docker.py, system_log.py, control.py
│   ├── lucy/             # Lucy Claude: panes.py, mcp.py, drafts.py, settings.py, log_summary.py
│   ├── lazy/             # Lazy Terminal: terminal.py, terminal.zsh, route.py, baseline.py, catalog.py, header.py, machine.py, optimize.py
│   └── native/           # LucySensors.swift, LucyApps.swift
├── tests/                # mirrors src: tests/plane/, tests/ui/, tests/lucy/, tests/lazy/, tests/core/, tests/jobs/, tests/layout/
│   ├── conftest.py, fixtures/
│   └── structure/        # new guard tests (below)
└── docs/
    ├── design/           # was development_docs/ (numbered docs, plans, HTML pages)
    ├── superpowers/      # unchanged
    └── LucyTop-Plan.md   # moved from the root
```

Full old → new module map: one row per module, generated and checked by a test (`tests/structure/module_map.yaml`), so nothing is left behind.

## What must keep working (and how)

| Outside reference | Today | Plan |
|---|---|---|
| Live tmux panes (start commands point at `lucytop.py`, `lucy_panes.py`, `lazy_terminal.py`, `lazy_header.py`) | file paths in pane commands | **Shims** at the old paths for one release (3–5 line files that forward to the package); `restore_main()` already upgrades old panes once — it rewrites their commands to the new entry points on the next reattach |
| LaunchAgent plist (`lucytop.py --collector run`) | path in ProgramArguments | `lucytop.py` stays, so nothing changes |
| `~/.claude.json` / `settings.json` (if `--claude-access on`): `lucy_mcp.py --profile native`, `lucytop.py --summary core` hook | paths | `lucytop.py` stays; `lucy_mcp.py` shim; `--claude-access on` rewrites to the new path, `status` reports an old path |
| Lucy panes' MCP config (`lucy_mcp.py`) | path | shim; new launches use the package path |
| `~/.local/bin/lazy` symlink | `<repo>/lazy` | `lazy` stays at the root |
| Swift helpers compiled into the repo's `__pycache__` | next to the source | compiled into `<data folder>/bin/` instead (the repo stays clean; rebuilt once) |
| Collector job names (`lucy_config.resolve`) | bare names looked up in 3 modules | same names, looked up in the new modules |

Shims get removed in Stage 3 once a reattach has upgraded every pane (a test lists them so none lingers past that).

## Decisions for you

1. **Package name `lucytop` under `src/`** (standard) — the root launcher is also `lucytop.py`; a guard test makes sure `import lucytop` always means the package. Alternative: package `lucy`.
2. **Drop the `lucy_`/`lazy_` prefixes inside the package** (`lucytop.plane.store`, not `lucytop.plane.lucy_store`). Alternative: keep file names, only move them (smaller diff, less churn in docs).
3. **`development_docs/` → `docs/design/`**, and the untracked pages and plans (13–21) get committed there. Alternative: leave docs where they are.
4. **`LucyTop-Explorer.zip`** (148 KB, root): remove from the repo (superseded by `17_LucyTop_Explorer.html`), or move to `docs/design/archive/`.
5. **Swift build cache → data folder** (`<data folder>/bin/`), not the repo's `__pycache__`.
6. **When:** after Task 13 is reviewed, before the merge (as you asked). It is one mechanical commit of moves (`git mv`, history kept) plus one commit of import rewrites — no behaviour change in either.

## Tests that prove nothing broke

Written and passing **before** anything moves, then run after:

1. **Same suite, same count.** Every existing test passes after the move; a guard compares the collected test ids before/after (only paths may change, never fewer tests).
2. **Public surface manifest.** Before the move, a script records every module's public names (functions, classes, constants); after, every name is reachable at its mapped new location. Fixture: `tests/structure/surface.json`.
3. **Module map complete.** Every `.py` in `src/` is in the map, every old module has a new home, no old flat module (`lucy_*.py`, `lazy_*.py`) remains at the root except the listed shims, and no code imports an old name.
4. **Entry points run** (subprocess, scratch HOME, PATH without claude): `python3 lucytop.py --help`, `--snapshot info`, `--summary validate`; `./lazy doctor`, `./lazy route "ls"`; `lucy_mcp.py --profile native` lists exactly brief/summary/changes; each shim forwards (same output as the new path).
5. **Pane commands.** The tmux start commands `main_page()`/`control_page()` build point at files that exist; an old-path pane command (from a fixture of today's commands) is upgraded by `restore_main()` to the new one.
6. **Paths resolve.** `config/` and every prompt/data file load; the Swift sources are found and the build target is in the data folder; `lucy_config.resolve` finds every job named in `config/lucytop.yaml`.
7. **Plist and Claude access.** The generated LaunchAgent arguments and the `--claude-access` hook/server commands point at existing files.
8. **Security lists unchanged.** `CHECKS`, `ALLOWED`, `DENIED`, the confirmation guard and masking are byte-identical in content before/after (compared as data, not by file path).
9. **Live check** in a scratch layout (`LUCYTOP_SOCKET`, scratch HOME, test collector label): start from scratch, then start from a layout created with the **old** paths and reattach with the new code — every pane upgrades, nothing restarts that shouldn't.

## Cost / risk

- Large diff (mostly renames), but mechanical; history kept with `git mv`.
- The live session keeps running old code until it restarts; shims make a mid-way restart safe.
- Plan 19 (Stage 3) names old module paths; it gets a find-and-replace pass to the new ones.
