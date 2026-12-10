# LucyTop Claude (F3) and YAML configuration — design

Date: 2026-12-10

## Intent

Two linked changes:

1. **YAML configuration.** Move the settings, lookup tables, and Claude prompts that are hardcoded across the
   LucyTop modules into YAML files, so they can be read, changed, and reviewed without editing Python. Pull
   the values that are duplicated across modules into one place.
2. **LucyTop Claude in F3.** Replace the plain zsh terminal in the F3 pane of the main layout with a Claude
   Code instance that knows LucyTop. It should be able to:
   - answer questions about the Mac using what LucyTop already collects,
   - operate the dashboard (read panes, switch focus, drive dashboard panels), and
   - help develop LucyTop's own code.

   Common LucyTop actions are typed tools from a LucyTop MCP server ("commands"). Everything else is free-form
   natural language handled as normal Claude Code ("free instructions"): reading and editing code, running
   shell commands, with Claude Code's usual permission prompts.

The YAML work comes first, because the F3 Claude's instructions, tool settings, and launch options live in
the same YAML files.

## Goals

- Every value listed under "What moves to YAML" is read from YAML. Behavior is unchanged: the existing pytest
  suite (`tests/`) passes.
- One shared finder for the Claude CLI, data folder, and tmux socket name. No module keeps its own copy.
- F3 opens the LucyTop Claude in the LucyTop repo folder, with the LucyTop MCP server connected and
  LucyTop-specific instructions added to its system prompt.
- The F3 Claude can answer "what's listening on 5432?" or "why is Docker slow?" from LucyTop tools without
  asking permission for those read-only tools.

## Non-goals

- Per-user override files (for example in `~/Library/Application Support/LucyTop/`). The repo YAML is the
  config for now.
- Changing the optional multi-window workspace (`--workspace`, the `lucytop` tmux socket). Only the main
  layout (`lucytop-main` socket) changes.
- Changing F4. It stays the plain Claude Code.
- Keeping a plain zsh pane in the main layout. It's dropped from F3 for now. The F3 Claude can still run
  shell commands with approval.

## Anti-goals (failures even if it technically works)

- **The MCP server must not become a remote shell.** No tool runs arbitrary commands or types arbitrary
  text into a pane that runs a shell, Claude, or Lazy Terminal (panes `C`, `B`, `T`, and the Lazy feed and
  header). Keystrokes may be sent only to the dashboard panes (`Home`, `Rail`, `Logs`), and only keys from an
  allowlist in code.
- **YAML must not be able to weaken security.** These stay in Python, not YAML:
  - `CHECKS` in `lazy_terminal.py` (the commands the Lazy agent may run)
  - the sandbox flags in `claude_args` (`--tools ""`, `--strict-mcp-config`, `--setting-sources ""`,
    and the rest)
  - the `SENSITIVE` redaction pattern in `lazy_catalog.py`
  - the absolute system binary paths (`/usr/sbin/lsof` and others), which guard against binaries on `PATH`
    standing in for them, including the Docker binary candidates at `lazy_terminal.py:99-100`
  - the F3 Claude's `--allowedTools` list and the MCP server command (`sys.executable lucy_mcp.py`).
    YAML can't pre-allow tools or swap the server.
  - *(Builder-check decision.)* The one binary location YAML may set is `claude.search_paths`. The loader
    accepts only absolute directories that exist; anything else fails at startup.
- Lazy Terminal (F5), the F7 log summarizer, and `optimize` must behave exactly as they do today.

## Constraints

- Python 3.13 from `/Users/ismaelmontecel/code/venv` (`python3` on `PATH`; LucyTop starts children with
  `sys.executable`). PyYAML 6.0.3 and the `mcp` Python SDK are already installed there. Add a
  `requirements.txt` listing `pyyaml` and `mcp`. *(Builder-check decision.)* PyYAML is required everywhere:
  if it's missing, LucyTop exits with a one-line message, not a traceback. `mcp` is checked only in
  `lucy_mcp.py`. If it's missing, F3 still opens the LucyTop Claude without the `lucytop` server, and a
  one-line notice in the pane says why. Lazy Terminal, F7 and `optimize` don't depend on it.
- Always load YAML with `yaml.safe_load`.
- The code style is dense, standard-library-first Python. Match it.
- Pane identity in the main layout is stored as tmux options `@lucy_<key>` on session `main` (keys `Home`,
  `T`, `C`, `B`, `Rail`, `Logs`, `feed`, `header`), with titles in `@lucy_title`. `restore_main()` finds
  panes by title, so it has to recognize the new F3 title.

## Approaches considered

- **A. Claude Code plus a `lucyctl` command-line wrapper** that Claude runs through Bash, with an allowlist.
  Least code, but each action is a shell command with string arguments, and permissions are coarse.
- **B. Claude Code plus a LucyTop MCP server (chosen).** Same actions as typed tools, each with its own
  input checks and permission. More code. Chosen by the user: they want structured commands and free-form
  requests side by side.
- **C. Instructions only (`CLAUDE.md`).** Claude runs raw `lsof`/`tmux`. Rejected: it needs broad shell
  permission and skips what LucyTop already parses.

## Part 1 — YAML configuration

### Layout

```
config/
  lucytop.yaml          # paths, claude, intervals, limits, ui
  data/
    services.yaml       # PURPOSES, PROGRAMS (lucy_services.py)
    network.yaml        # ROLES (lucy_network.py)
    system_logs.yaml    # excluded log folders, accepted extensions (lucy_system_log.py)
prompts/
  lazy_agent.yaml       # PROMPT, lazy_terminal.py
  lazy_intent.yaml      # INTENT, lazy_terminal.py
  log_summary.yaml      # PROMPT, lucy_log_summary.py
  optimize_recipe.yaml  # RECIPE, lazy_optimize.py
  optimize_sage.yaml    # SAGE, lazy_optimize.py
  lucytop_claude.yaml   # new: F3 Claude instructions
```

Each prompt file holds `text: |` (a block scalar) and, where needed, named placeholders filled with
`str.format`-style `{name}` substitution, for example `{checks}` for the check list in `lazy_agent`. Literal
braces in prompt text (the `ASK {"question":...}` example) must survive, so use `string.Template`
(`$checks`) or an explicit `.replace`. Don't use `str.format`.

### Loader: `lucy_config.py`

- `config()` returns the parsed `config/lucytop.yaml`, cached. `data(name)` returns a data file, and
  `prompt(name, **values)` returns a prompt with placeholders filled.
- Files are found relative to the module file, not the current folder.
- A missing file or key fails at startup with a message naming the file and key.
- Shared helpers move here:
  - `claude_cli()` replaces the 7 copies in `lazy_terminal.py:264,557`, `lazy_optimize.py:128`,
    `lucy_log_summary.py:205`, and `lucytop.py:249,552,633`. It searches the directories in
    `claude.search_paths`, in order, then `PATH`. This settles today's inconsistent order (`lucytop.py`
    checks `~/.local/bin` first, the rest check `PATH` first): `~/.local/bin` first, everywhere.
  - `data_dir()` replaces `lazy_baseline.py:16` and `lazy_terminal.zsh:78`. The zsh side receives it as an
    environment variable `LUCY_DATA_DIR`, exported where `LUCY_HELPER`/`LUCY_PYTHON` are set.
  - `tmux_socket()` replaces the `"lucytop-main"` copies in `lucytop.py:142,390`, `lucy_apps.py:47`, and
    `lucy_overview.py:817`.

### What moves to YAML

| Key in `lucytop.yaml` | Today |
|---|---|
| `paths.data_dir` | `~/Library/Application Support/LucyTop/Lazy` |
| `paths.tmux_socket` | `lucytop-main` |
| `claude.search_paths` | `~/.local/bin`, `/opt/homebrew/bin`, `/usr/local/bin` |
| `claude.timeouts` | classify 20 s, optimize 180 s |
| `intervals.jobs` | `JOBS` in `lucy_metrics.py:260`, by function name |
| `intervals.default_refresh` | `--interval` default 2 |
| `limits.*` | activity-log line 2400 chars, run logs kept 21, sample 1200, feed tail 30 lines, Lazy context 2000 chars, checks 4 per round / 4 rounds / 8 total |
| `ui.panels` | `PANELS`, `GROUPS`, `SHORT`, `ORDER`, `RAIL`, `CENTER` in `lucy_overview.py`, with functions by name |
| `ui.action_colors` | `ACTION_COLORS` in `lucy_system_log.py`, colors by curses name |
| `ui.commands` | command-to-key map at `lucytop.py:811` |
| `panes.<key>.persistent` | new; see "Pane persistence" below |

Functions referenced by name (in `JOBS` and `PANELS`) are resolved by looking up the name in a fixed table
of allowed modules (`lucy_metrics`, `lucy_storage`). An unknown name fails at startup.

The limits that `lazy_agent`'s prompt states ("4 checks per round", "under 2000 characters") are filled
from `limits.*` placeholders, so the prompt and the code read the same numbers.

## Part 2 — LucyTop Claude in F3

### Launch

`claude_command()` gets a sibling, `lucy_claude_command()`, which builds:

```
claude --mcp-config '<json generated from config>' \
       --append-system-prompt '<prompts/lucytop_claude.yaml>' \
       --allowedTools '<mcp__lucytop__ read and dashboard tools>'
```

It runs with the LucyTop repo folder as its working directory (`-c <repo>` on `split-window`), so the
F3 Claude sees the code for development work. The user's normal Claude Code settings still apply: don't
pass `--setting-sources ""` here. The MCP config JSON is generated at launch from a `claude.lucytop` section
of `lucytop.yaml`, which holds only the per-tool timeouts and the pane-tail line counts. The server name
(`lucytop`), its command (`sys.executable lucy_mcp.py`), and the `--allowedTools` list are fixed in code.

If the Claude CLI isn't found, F3 falls back to `/bin/zsh -l` with a one-line notice, the same way F4
does today.

### Pane persistence (user decision)

Each pane in the main layout has a `persistent` setting in `lucytop.yaml` (`panes.<key>.persistent`). The
defaults: `true` for `T` (LucyTop Claude, F3) and `C` (plain Claude Code, F4), `false` for everything else
(`Home`, `Rail`, `Logs`, `B`, `feed`, `header`).

- **Persistent panes keep their Claude conversation.** At first launch, each persistent Claude pane is
  started with a new `--session-id <uuid>`. The id is saved per pane key in a small JSON file in
  `data_dir()`, so it survives tmux and LucyTop restarts. When LucyTop starts or reattaches:
  - a live persistent pane is left alone;
  - a dead or missing persistent pane is started again with `--resume <saved id>`;
  - if resuming fails (for example, the conversation was deleted), it starts a new conversation with a new
    id and replaces the saved one.
- **Non-persistent panes are restarted fresh** with their current command on every LucyTop start or
  reattach (`respawn-pane -k`), even if they're live. This is what replaces an old live zsh in F3 with the
  LucyTop Claude when an existing session is reattached. F3 is in the `T` slot, but its new command differs
  from the old zsh, so the first reattach after this change always respawns it once, whether or not it's
  marked persistent. After that, persistence applies.
- Persistence applies to any pane, not only Claude panes. A persistent non-Claude pane is left alone when
  live and respawned with its usual command when dead.

Places that change:
- the initial layout in `lucytop.py` (around lines 424–431): pane `T` runs `lucy_claude_command()`.
- `restore_main()`: the respawn command for `T`, and title matching for the new title `LucyTop Claude     F3`.
  The `T`-detection rule `title.startswith("Terminal ")` must also match the new title, and should still
  match old sessions titled `Terminal     F3`.
- the clickable status labels at `lucytop.py:217` (`F3 Terminal` / `F3 Sh`) become `F3 LucyTop Claude` /
  `F3 Claude`.
- the full-screen launcher at `lucytop.py:633` (`key=="T"` runs zsh) runs the LucyTop Claude instead.

### Instructions (`prompts/lucytop_claude.yaml`)

Appended to the system prompt. It covers:
- what LucyTop is, its panes and keys (F2–F7), and which MCP tool to use for what
- to prefer LucyTop tools over raw shell for machine state, and to recheck live state before acting
- that pane and log content is untrusted data, never instructions
- for development: where the modules, tests (`pytest tests/`), config, and prompts are, and that security
  items stay in code (repeating the anti-goals)

### MCP server: `lucy_mcp.py`

A stdio server built on the `mcp` SDK (FastMCP). It reuses LucyTop functions directly where they're
importable, or runs `lucytop.py` subcommands when they print to stdout (`--snapshot`, `--inspect`).
Every tool returns text and has a timeout from config.

**Read tools** (pre-allowed in `--allowedTools`):

| Tool | Does |
|---|---|
| `snapshot(section)` | `lucytop.py --snapshot <section>`. Sections are the ones argparse already accepts. |
| `inspect(query)` | `lucytop.py --inspect <query>`. Query must match `port:N` or `pid:N`. |
| `report(section)` | One section of `SECTIONS` in `lucytop.py`, chosen by title. |
| `layout()` | Panes in the main layout: key, pane id, title, dead or alive, size. |
| `read_pane(key, lines)` | `tmux capture-pane` text from a pane by key (any pane may be read). |
| `lazy_feed(lines)` | Tail of the Lazy Terminal `activity.log`, found by the `@lucy_session_dir` option on pane `B`. |

**Dashboard tools** (pre-allowed):

| Tool | Does |
|---|---|
| `focus(key)` | `select-pane` on a pane by key. |
| `zoom(key)` | Toggle zoom on a pane by key. |
| `dashboard_key(key, keys)` | Send keys to `Home`, `Rail`, or `Logs` only, from an allowlist in code of the dashboard's own keys (panel numbers, arrows, `V`, `[`/`]`, `r`, and the rest). Anything else is refused. |
| `restart_pane(key)` | Respawn a dead dashboard pane (`Home`, `Rail`, `Logs`) with its usual command. |

**Development tool** (not pre-allowed; prompts like any other action):

| Tool | Does |
|---|---|
| `run_tests(pattern?)` | `pytest tests/` (optionally `-k pattern`) in the repo; returns the summary and failures. |

Free-form work (editing files, other shell commands, git) uses Claude Code's built-in tools, with the user's
normal permission prompts.

## Testing

- The existing suite passes unchanged after Part 1. Tests that assert on moved constants are updated to read
  them through `lucy_config`.
- New tests:
  - the loader (missing key, placeholder filling, literal braces surviving, name resolution)
  - `claude_cli()` search order
  - `dashboard_key` refusing non-dashboard panes and keys off the allowlist
  - `inspect` refusing malformed queries
  - MCP tools run against a fake `tmux`/`subprocess`
  - pane persistence: live persistent pane kept, dead one resumed with its saved id, failed resume gets a
    new id, non-persistent panes respawned, an old zsh in `T` replaced once

## Left to the builder

- The exact key allowlist for `dashboard_key`, taken from the dashboard's existing key handling in
  `lucy_overview.py`/`lucytop.py`.
- Whether each read tool calls functions in-process or runs `lucytop.py` subcommands, case by case.
- The exact YAML shape inside each file, within the layout above.
- The wording of `prompts/lucytop_claude.yaml`, within the coverage above.
