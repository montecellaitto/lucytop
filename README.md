# LucyTop

A macOS terminal dashboard (Python curses + tmux) with an AI shell (Lazy Terminal) and a LucyTop-aware Claude Code pane (Lucy Claude). One collector per host keeps the readings in a local SQLite store; the panes, `--snapshot` and the MCP tools read it.

## Install

```sh
git clone <repo> ~/LucyTop && cd ~/LucyTop && ./install.sh
```

`install.sh` finds a Python 3.11+ and runs `python3 lucytop.py --install`, which works step by step (each step idempotent, shown as `✓ / → / ✗`): preflight, missing tools, the data folder (macOS `~/Library/Application Support/LucyTop/Lazy`, Linux `$XDG_DATA_HOME/lucytop`), a private Python environment in the data folder with PyYAML and mcp, the `lucytop` and `lazy` commands in `~/.local/bin`, the Swift helpers (macOS), the collector login service (asks, default yes), Claude Code access (asks, default **no**), LLM providers detected (`docs/llm-providers.md`), a verify run, and `<data folder>/install.json`. It never uses sudo: everything lives in your home; a missing tmux or Python comes from Homebrew (when its prefix is yours, asked per tool) or a user-space toolchain (micromamba 2.10.0-0, checked against the sha256 pinned in `config/lucytop.yaml`, then pinned conda-forge packages into the data folder), and system package commands are only printed. Existing `lucytop`/`lazy` commands that are not this checkout's are replaced only if you say yes (never with `--yes`), and `--uninstall` puts them back. A collector service you already had is pointed at the private environment only after a yes, and `--uninstall` puts its previous command back. Linux works the same way (systemd user unit; tested here only with fakes, not on a real Linux machine).

```sh
./install.sh --check                     # report what would change; change nothing
./install.sh --yes                       # accept the defaults (Claude Code access stays off)
python3 lucytop.py --upgrade             # after git pull (also F8 Services & Tasks, Install row, u)
python3 lucytop.py --uninstall           # undo what install did; your data folder stays
python3 lucytop.py --uninstall --purge   # also delete the data folder (asks you to type delete)
```

## Run

Without the installer: Python 3.11+ with PyYAML (`mcp` for Lucy Claude's tools; numpy, onnxruntime and tokenizers for the knowledge library's vector recall, else keyword-only): `python3 -m pip install -r requirements.txt`, and run from the checkout. Every dependency, download and permission: [docs/install-dependencies.md](docs/install-dependencies.md).

```sh
python3 lucytop.py                       # start or reattach the tmux layout
python3 lucytop.py --snapshot resources  # read-only status
python3 lucytop.py --help                # every flag
python3 lucytop.py --audit               # the beta soak's daily read-only audit (exit 1 on any FAIL)
python3 lucytop.py --tokens --days 3     # tokens per day: background tasks, Lucy, Luke (read-only)
python3 lucytop.py --mind-window         # the Mind window (F10): each voice's focus, Attention (m: the graph), Thinking, Happening
python3 lucytop.py --say "what grew?"    # your line to both voices (the Mind window's "Say to everyone ›"); never decides
./lazy                                   # Lazy Terminal on its own (./lazy doctor checks the setup)
python3 -m pytest -q                     # the test suite
```

Lucy Control (F8) is the second window: Settings, Services & Tasks (the collector, store, journal, bus, install, the task runner, each task with `g` run now, the global pause and the AI view: which provider and model each LLM profile uses, whether it is available, the recent calls), Context & Prompts, **Command & Decisions** (everything waiting on you, with a kind icon, risk word and state marker; `a` approve, `x` reject, `?` ask Lucy; F8 opens on it while decisions are open) and Lucy Claude · Control. F12 pauses background work.

## Layout

```
lucytop.py        launcher -> lucytop.cli (panes, the login service and Claude Code hooks run it)
lazy              the standalone Lazy Terminal CLI
install.sh        installer bootstrap (finds Python 3.11+, then lucytop.py --install; never sudo)
config/           settings, prompts, data tables, schema and the operating book (config/README.md)
src/lucytop/
  cli.py          command line and the tmux layout (main_page, restore_main, control_page)
  core/           config, python (interpreter check), install (--install/--upgrade/--uninstall), secrets, text, measure
  plane/          store, collector, service (login service), readers, summary, access
  jobs/           collector jobs: metrics, storage, connections, apps, account
  ui/             curses panes: overview, explorer, services, network, docker, system_log, control, mindwindow, mindgraph
  lucy/           Lucy Claude: panes (launcher), mcp (MCP server), drafts, settings, log_summary
  lazy/           Lazy Terminal: terminal (+ terminal.zsh), route, baseline, catalog, header, machine, optimize
  native/         Swift helpers, compiled on demand into <data folder>/bin/
tests/            mirrors src/lucytop; tests/structure/ guards the layout
docs/design/      architecture, plans and design notes (22_Proposal_Install.md: the installer)
docs/llm-providers.md  how LucyTop uses models and how to set up Claude, Codex, Gemini, Ollama and local servers
```

See `CLAUDE.md` for the architecture.
