# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

LucyTop is a macOS terminal dashboard (Python curses + tmux) with an AI shell (Lazy Terminal) and a LucyTop-aware Claude pane (Lucy Claude). Local git repo, no remote; work on `main` unless told otherwise.

## Commands

```sh
python3 -m pytest -q                                   # full suite (~10s); run from the repo root
python3 -m pytest -q tests/test_lucy_mcp.py -k confirm # one file / one test
python3 lucytop.py                                     # start or reattach the main tmux layout
python3 lucytop.py --snapshot resources                # read-only status (all|resources|info|docker|access|network|storage|apps|connections)
python3 lucytop.py --inspect port:5432                 # linked records for a port or pid
python3 lucytop.py --resize-main                       # re-fit the live layout (moves panes, restarts nothing)
./lazy doctor | ./lazy route <line> | ./lazy           # standalone Lazy Terminal CLI (symlinked to ~/.local/bin/lazy)
```

- Needs Python 3.11+ with PyYAML (`requirements.txt`; `mcp` is needed for Lucy Claude's tools). Entry points call `lucy_python.ensure()` first, which re-execs under a suitable interpreter, so never import 3.11-only modules before it.
- Swift helpers (`LucySensors.swift`, `LucyApps.swift`) are compiled on demand with `swiftc` into the data folder; there is no build step.
- One timing-sensitive Lazy shell test is occasionally flaky; rerun before chasing it.

## Never touch the live session

The user's LucyTop runs on tmux socket `lucytop-main`. To drive a real layout, start a separate copy with `LUCYTOP_SOCKET=<name>` (it overrides `paths.tmux_socket`). Also give it a scratch `HOME`/`PATH` without `claude`, because the F4 pane resumes the user's real Claude conversation from `claude_sessions.json`, and `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test` so any collector login service it installs uses the test label (without a label, a `LUCYTOP_SOCKET` copy never installs the service and runs a hidden collector window instead). Remove it afterwards with `--collector off` and `launchctl bootout gui/$(id -u)/io.lucytop.collector.test`. Never send keys to, kill or restart panes on `lucytop-main` unless asked.

## Architecture

- **Main layout** (`lucytop.py`): names follow `development_docs/12_Nomenclature.md` (Window → Pane → Panel). The **Home** window is tmux `main:LucyTop`; **Lucy Control** is `main:Control`. Pane ids are stored as session options `@lucy_<key>`, and titles as `@lucy_title`. The keys are internal and never renamed (the live session relies on them): key `Home` is the Dashboard pane.

  | Key | F-key | Pane | Started by |
  |---|---|---|---|
  | Home | F2 | Dashboard | `--overview --main-pane` |
  | T | F3 | Connections | `--connections-pane` |
  | C | F4 | Lucy Claude | `lucy_panes.py --launch C` |
  | B | F5 | Lazy Terminal (with `feed` and `header` companion panes) | `--lazy` |
  | Rail | F6 | Rail | `--rail` |
  | Logs | F7 | Logs (panels Summary state, Live summary, Live stream) | `--system-log-pane` |
  | Control | F8 | Lucy Control, the second window `main:Control`: Settings (personal overrides via `lucy_settings`; `=` quick-edits one value; Enter views and `e` edits the setting's whole file, saved all-or-nothing by `lucy_settings.set_file`), Services & Tasks (collector state, job cadence, `o` on/off, `f` refresh; rows Summary (core size against budget, last build; `b` rebuilds), Store (size, history/changes/metrics rows; `p` prunes after a `⚠` confirmation) and Claude Code access (`o` toggles `lucy_access` after a `⚠` confirmation), all read on the pool), Context & Prompts (the prompts, then `summary_spec`, saved through `lucy_summary.save_spec` (`lucy_settings.doc_kind` dispatches); Enter/`1` effective, `2` base, `3` yours, `4` diff, `e` edit, `v` versions, `r` restores one), the Meta Prompter under it (Lucy's drafts: `n` ask, Enter view, `a` apply, `x` reject, `e` edit) and Lucy Claude · Control on the right. leaf is not a split pane: it runs inside the Control pane (curses suspended, `q` returns), opened on a view-only 0400 copy (Enter) or an editable copy (`e`, Ctrl-E opens `ui.control.editor`); saves happen once the file is stable (same mtime and size on three polls, `ui.control.edit_watch`), through `lucy_settings`; a refused or interrupted save keeps the copy and names it. Without leaf, `$EDITOR` (default nano) | `--control`, `--control-pane <kind>`; made at start, F8 heals it |

  - `main_page()` creates the layout. `restore_main()` repairs it on reattach: it finds panes by title and upgrades panes from older layouts once. Titles that were only renamed (`RENAMED`: "LucyTop     F2" → "Dashboard     F2", "System Logs     F7" → "Logs     F7", "System   F6" → "Rail     F6") are retitled in place, never restarted for it.
  - `reflow_main()`, `size_main()` and `resize_current()` lay the panes out. A tmux resize hook calls `--resize-main`. Lazy creates its own feed and banner panes, and `rejoin_companions()` keeps them in Lazy's column.
  - Control panes (`lucy_control.py`) keep all store/service/settings I/O on a small pool and swap results in on the next tick; edits write only through `lucy_settings` (never the repo's `config/`). Prompts are Markdown (`config/prompts/*.md`, optional front matter `description`, `meta: true`); personal overrides are `<data folder>/prompts/<name>.md`.
  - The dashboard panes are curses viewers. They decode SGR mouse sequences themselves in `read_key`.
- **Dashboard** (`lucy_overview.py`): panels are defined in `config/lucytop.yaml` (`ui.panels`, `order`, `rail`, `center`). Their jobs resolve to functions in `lucy_metrics.py` and `lucy_storage.py` through `lucy_config.resolve`. Detail views live in `lucy_explorer.py`, `lucy_services.py`, `lucy_network.py` and `lucy_docker.py`. `lucy_layout.py` holds the text helpers (`fit`, `wrap`, `columns`). `@lucy_busy` marks an open sub-view, so keys forwarded from the rail aren't typed into it.
- **Lazy Terminal** (`lazy_terminal.py`, `lazy_terminal.zsh`, `lazy_route.py`, `lazy` CLI):
  - It's a real zsh, behind a Python relay, with a Python helper. `lazy_route.decide()` routes each line locally: run it, ask Lazy, write a command, or (when unsure) ask the Claude classifier.
  - Requests go through `claude -p` with tools disabled, in stages: PLAN → CHECK → FINDING → NOTE / COMMAND / ASK. CHECK runs only allowlisted read-only checks (`CHECKS`). The model never executes anything; the user approves a drafted COMMAND with Enter.
  - Helper exit codes drive the zsh side: 10 run natively, 0 review a draft, 1 done, 12 a question (Reply mode), 13 kept context after a timeout or failure.
  - Conversations persist per slot (`lucytop` or `standalone`) under the data folder.
- **Lucy Claude** (F4):
  - `lucy_panes.py` launches Claude Code with three things:
    - the `lucy_mcp.py` MCP server;
    - branding from `claude.lucy`;
    - a system prompt built from `config/prompts/lucytop_claude.md` with `config/lucy_runbook.md` (the operating book) appended.
  - `ALLOWED` lists the tools that need no approval. `dashboard_confirm`, `lazy_request`, `setting` and `run_tests` always ask the user. `propose` (pre-allowed; kinds prompt, setting, file, spec) only writes a validated draft to `<data folder>/drafts/` (`lucy_drafts`); the owner applies it later through `lucy_settings` (versioned, refused if the target changed since: base hash). `current(kind, target)` (pre-allowed, read-only) returns the target's effective text (override wins), masked, after the same target validation; Lucy reads prompts with it, not from the panes.
  - **Lucy Claude (Control)** (key `CC`, `lucy_panes.py --launch CC`): the right-hand column of `main:Control` (`ui.control.claude_share`, 38%, title `Lucy Claude · Control`, `@lucy_ctl_claude`; `control_page()` finds panes by title and, on start, reattach, or F8 when the window is gone, adds a missing CC or Meta Prompter pane alone; a missing Settings, Services or Context & Prompts rebuilds the window). Same MCP server, `ALLOWED` and branding under its own name; its own saved session id, never F4's; prompt `lucy_control_claude.md` with the runbook and `meta_prompter.md`. It drafts with `propose()` and never calls `setting()` unless the commander says "apply it now". MCP `read_pane`/`layout` also take the Lucy Control keys `settings`, `services`, `prompts`, `meta`, `CC` (read-only; `dashboard_key`/`dashboard_click` stay on the Home panes).
  - **Meta Prompter** (`@lucy_ctl_meta`, `lucy_control.py`): lists drafts, prompts with `meta: true` front matter and recent decisions. `n` types one request into Lucy Claude · Control, only after checking the pane: its `@lucy_title`, alive (not a `remain-on-exit` corpse), a real launcher (`--launch CC` in its start command, a Claude or Python process), and not waiting on a question. Otherwise nothing is typed ("not open — reopening; press n again" and the heal runs, the request is kept; "Claude Code is not running in Lucy Claude · Control" when the pane is open but runs something else, no heal; "waiting for an answer"). If typing itself times out, the request is dropped ("may have been typed … check there before pressing n again"), never retyped. `a`/`x` apply or reject after a `⚠` confirmation. Apply is refused with "Changed since this draft — ask Lucy again" when the target moved, and a draft that brings in a new secret is refused.
  - MCP tools never run arbitrary commands. While a y/n confirmation is on screen, `dashboard_key` and `dashboard_click` refuse `y` and clicks, and `Q` (quit) is never sent.
- **Collection plane** (`lucy_collector.py`, `lucy_store.py`, `lucy_service.py`, `lucy_plane.py`): one collector per host runs every dashboard job and writes `<data_dir>/state.sqlite3`; viewers, `--snapshot` and MCP read the store.
  - **Store** (`lucy_store`): WAL SQLite, `latest` readings plus `heartbeat`, `demand` and `events`. `alive(db, host, max_age, scope)` checks heartbeats (`"all"` = any scope; a name or tuple narrows it).
  - **State summary** (`lucy_summary`): sections rendered from the store by `config/summary_spec.yaml` (a personal copy in `<data_dir>/knowledge/` wins, versioned as `spec:summary`), saved as `documents` `summary:<host>:<name>` plus `summary:<host>:core` trimmed to `summary.core_tokens`. The collector rebuilds it on its pool after a step whose writes changed rows (a reorder alone does not count; coalesced, at most every `summary.min_rebuild_seconds`, never on a timer). `--summary show [SECTION]|core|build|validate|rollback`.
  - **History** (`lucy_store`, `lucy_collector`, read by `lucy_plane`): only the collector writes it. State jobs keep `history` (changed readings) and `changes` (added/removed/changed rows, at most `history.max_changes_per_write` per write; a failed or "No visible entries" reading records none). Rows are matched by identity, never position: a label that repeats in a reading is keyed `label · value`; `history.volatile` (per job) names gauges (`LABEL` or `LABEL | FIELD` for ` · ` fields) left out of the hash and the diff, so they write no history row, no change and no rebuild. A newest history row without the key-scheme marker (`extra.keys`, `lucy_store.KEY_SCHEME`) makes the next reading a fresh baseline with no change rows. Change text for an LLM is capped per line and per answer (`summary.change_line_chars`, `changes_chars`, `changes_rows`), and a changed row renders as its changed fields only (`lucy_plane.change_detail`); metric jobs in `history.rollup` keep per-minute min/avg/max in `metrics` (`Rollup`). Retention `history.days`/`history.metrics_days`, pruned every `history.prune_seconds` (Control Store `p`). CLI: `--changes [JOB]`, `--history JOB`, `--metrics JOB [--label L]`, each with `--since 30m|6h|2d|ISO`.
  - **On-demand jobs and Records**: jobs in `collector.on_demand` (`explorer_index`) run only while a viewer's demand names them. `Connections` and `explorer_index` are collector jobs; the F3 pane and the Inspector read the stored reading and only re-check live before an action. `lucy_store.Records` keeps row records in `latest` while `history` stores the display rows. A job whose detail is volatile follows that pattern: stable display rows keyed by identity, the full detail in `.records` (connections; docker: `Container · <name>` rows, JSON and stats in records, read by `lucy_docker.records`). Panels join their jobs' rows with `lucy_store.joined`, which keeps the records. system_jobs stores `System · <label>` rows; `lucy_services.launchd_rows` gives the tables the older shape.
  - **Readers of the summary**: MCP `brief(client)` (core plus changes since that client's cursor, advancing it; builds once if no summary exists), `summary(section)` and `changes(job, since)` (all bounded by `READ_WAIT`, under 200 ms from a populated store); Lazy adds the core plus up to `summary.lazy_sections` matching sections to its reference and falls back to `Machine.md` with no summary. `lucy_mcp.py --profile native` serves only brief, summary and changes (journaled, no keys, clicks, tasks or Lazy requests). `lucytop.py --claude-access on|off|status` (`lucy_access`, owner-run) registers it as the user-scope server `lucytop-plane` and adds one SessionStart hook (`--summary core --quiet`) to `~/.claude/settings.json`; `off` removes only those entries; without the `claude` CLI it changes nothing. Tests use a fake `claude` on a scratch `PATH`.
  - **Collector**: `lucytop.py --collector run --scope all|service|interactive` (`once` runs every job one time). Scopes `all` and `service` share the lock `collector-all.lock`; `interactive` has its own. A second `all`/`interactive` collector exits; the `service` one waits (`collector.lock_retry`) without a heartbeat and takes over when the other stops, so launchd's KeepAlive never loops.
  - **Service**: `--collector on|off|status` installs/removes a per-user LaunchAgent (systemd user unit on Linux) labelled `collector.label`, or `LUCYTOP_COLLECTOR_LABEL` for tests. `off` also sets the `collector.off` marker.
  - **LucyTop keeps one alive**: `main_page()`/`restore_main()` start `ensure_collector()` in a detached child (never blocking startup; launchctl calls bounded by `collector.call_timeout`). It returns `running` (an `all`/`service` heartbeat is alive), `service` (installs the LaunchAgent unless `collector.off` is set, the install fails, or `LUCYTOP_SOCKET` is set without `LUCYTOP_COLLECTOR_LABEL`; adds a hidden `collector-interactive` window if `collector.interactive` lists jobs), else `window`: a detached tmux window `collector` running scope `all`. An installed service counts only when loaded; one that isn't is installed again (re-bootstrapped). A launchctl call that times out is unknown (`status()["unknown"]`), never "not loaded": no reinstall, and the window only if no collector is alive (`ensure_collector` returns `unknown` otherwise). Its output goes to `<data_dir>/collector.log`.
  - **Viewer collectors**: a collector that isn't the login service (scope `all` or `interactive`) lives only while some viewer's demand is live; it leaves after `collector.idle_ttls` x `demand_ttl` of observed quiet (time the store can't be read doesn't count, so a failing store causes no leave/respawn churn), and a waiting service takes over within `lock_retry`. When no collector beats after `start_grace`, the Dashboard and Rail panes start one through the same tmux `collector` window (a detached process only when there is no LucyTop session), from their pool, one check at a time; a service that is loaded but not beating yet is waited for up to `collector.service_grace`. Readers never run jobs beside a live collector: `fresh` asks it (`want_now`) and waits up to `collector.fresh_wait`.
- **Persistence**: data lives in `~/Library/Application Support/LucyTop/Lazy` (`paths.data_dir`):
  - SQLite: `baseline.sqlite3` for timings, `catalog.sqlite3` for examples and advice;
  - `Machine.md`, the reference built on launch;
  - saved Claude session ids;
  - Lazy conversations.

  Files are kept 0600 through `lazy_baseline.private`.

## Conventions

- **Settings live in `config/`, not code.** This covers `config/lucytop.yaml`, `config/data/*.yaml` and `config/prompts/*.md`, all read through `lucy_config` (`get("a.b")`, `load()`, `prompt(name, **values)`, which is a `string.Template`, so a literal `$` must be written `$$`). Add any new tunable value there and list it in `config/README.md`.
- **Security boundaries stay in code:**
  - Lazy's `CHECKS` allowlist, the `claude_args` sandbox flags and the `SENSITIVE`/secret redaction;
  - the MCP server command and Lucy Claude's `ALLOWED` list;
  - the confirmation guard.
- **Discover, don't hard-code:** hardware, sensors and devices are discovered at runtime (see the `lucy_connections.py` collectors). Never hard-code device names or paths.
- **Operating book:** `config/lucy_runbook.md` records tool costs, keys per pane and recipes for operating LucyTop. Check it before working out how to drive the dashboard. Add a recipe whenever you learn something; Lucy Claude does the same through `runbook_save`.
- **Style:** keep the existing dense code style. Make surgical fixes rather than rewriting large functions such as `overview()`.
- **Target architecture and agent rules:** `development_docs/10_Architecture.md` describes the collection plane and its LLM-agnostic roles. `development_docs/11_Agent_Development_Framework.md` gives the hard rules every agent follows. Read both before building anything from design 08.
- **Docs:** planning and assessment docs are in `development_docs/`. The Lazy optimization and operator notes are in `LucyTop-Plan.md`.
