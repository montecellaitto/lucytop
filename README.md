# LucyTop

A macOS terminal dashboard (Python curses + tmux) with an AI shell (Lazy Terminal) and a LucyTop-aware Claude Code pane (Lucy Claude). One collector per host keeps the readings in a local SQLite store; the panes, `--snapshot` and the MCP tools read it.

## Run

Needs Python 3.11+ with PyYAML (`mcp` for Lucy Claude's tools): `python3 -m pip install -r requirements.txt`. No install step; run from the checkout.

```sh
python3 lucytop.py                       # start or reattach the tmux layout
python3 lucytop.py --snapshot resources  # read-only status
python3 lucytop.py --help                # every flag
./lazy                                   # Lazy Terminal on its own (./lazy doctor checks the setup)
python3 -m pytest -q                     # the test suite
```

## Layout

```
lucytop.py        launcher -> lucytop.cli (panes, the login service and Claude Code hooks run it)
lazy              the standalone Lazy Terminal CLI
config/           settings, prompts, data tables, schema and the operating book (config/README.md)
src/lucytop/
  cli.py          command line and the tmux layout (main_page, restore_main, control_page)
  core/           config, python (interpreter check), secrets, text, measure
  plane/          store, collector, service (login service), readers, summary, access
  jobs/           collector jobs: metrics, storage, connections, apps, account
  ui/             curses panes: overview, explorer, services, network, docker, system_log, control
  lucy/           Lucy Claude: panes (launcher), mcp (MCP server), drafts, settings, log_summary
  lazy/           Lazy Terminal: terminal (+ terminal.zsh), route, baseline, catalog, header, machine, optimize
  native/         Swift helpers, compiled on demand into <data folder>/bin/
tests/            mirrors src/lucytop; tests/structure/ guards the layout
docs/design/      architecture, plans and design notes
```

`lucy_panes.py`, `lucy_mcp.py`, `lazy_terminal.py`, `lazy_header.py` and `lazy_machine.py` at the root are shims for panes started before the move (`tests/structure/shims.yaml`); they go in Stage 3. See `CLAUDE.md` for the architecture.
