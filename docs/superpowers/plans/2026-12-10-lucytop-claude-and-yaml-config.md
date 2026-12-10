# LucyTop Claude (F3) and YAML configuration — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move LucyTop's hardcoded settings, tables and prompts into YAML. Then replace the F3 zsh pane with a
LucyTop-aware Claude Code that has a LucyTop MCP server, and keep the Claude panes' conversations across
restarts.

**Architecture:** A new `lucy_config.py` loads `config/*.yaml` and `prompts/*.yaml` with `yaml.safe_load` and
owns the shared helpers: `claude_cli`, `data_dir` and `tmux_socket`. Existing modules read from it instead of
module constants. A new `lucy_mcp.py` (FastMCP, stdio) exposes LucyTop as typed tools. `lucytop.py` launches
Claude in F3 with that server attached and manages per-pane persistence in `restore_main()`.

**Tech Stack:** Python 3.13 (venv `python3`), PyYAML 6.0.3, `mcp` SDK (FastMCP), tmux, Claude Code CLI,
unittest/pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-lucytop-claude-and-yaml-config-design.md`

## Global Constraints

- Baseline: `python3 -m pytest -q tests` from the repo root → `94 passed`. Every task ends with the full suite
  green.
- YAML is loaded only with `yaml.safe_load`. Files are found relative to `lucy_config.py`, never the current
  folder.
- If PyYAML is missing, exit with exactly one line: `LucyTop needs PyYAML: pip install pyyaml`. If `mcp` is
  missing, only `lucy_mcp.py` fails, and F3 still opens Claude without the `lucytop` server.
- These stay in Python and must not be readable from YAML:
  - `CHECKS`, `claude_args` flags and `SENSITIVE`
  - absolute system binary paths, including the Docker candidates at `lazy_terminal.py:99-100`
  - the F3 `--allowedTools` list, the MCP server name `lucytop` and its command
- `claude.search_paths` default is `["~/.local/bin"]` only, then `PATH`.
  - `~` is expanded at call time, because tests patch `HOME`.
  - An entry that isn't absolute after expansion fails at load.
  - An entry that doesn't exist is skipped. This refines the spec's "exist" rule: tests use a fake `HOME`.
  - Keep `/opt/homebrew/bin` out of the default. `/opt/homebrew/bin/claude` exists on this machine and
    would shadow the test fakes put on `PATH`.
- The main-layout tmux socket name is `lucytop-main`. The F3 pane title is `LucyTop Claude     F3`.
- The existing dense code style stays. No new dependencies beyond `pyyaml` and `mcp`, listed in
  `requirements.txt`.

## Review Focus

1. **Literal braces in prompts.** `lazy_agent` contains `ASK {"question":...}`. Filling placeholders must not
   break on, or change, those braces (Task 3 test).
2. **Fake `HOME` with a real `claude` elsewhere.** The real binary must never shadow a test's fake on `PATH`
   (Task 1 test).
3. **Reattaching to a pre-change session.** F3 is a live zsh titled `Terminal     F3`: it's replaced exactly
   once. A live persistent Claude in F4 is never killed (Task 7 test).
4. **A saved session id whose conversation no longer exists.** `--resume` fails, so the pane must come back
   with a new conversation, not stay dead (Task 7 test).
5. **`dashboard_key` aimed at a shell pane, or given multi-character text** like `"ls\n"`. It must be refused,
   with no tmux call made (Task 6 test).

---

### Task 1: Config loader and shared helpers

**Files:**
- Create: `lucy_config.py`, `config/lucytop.yaml`, `requirements.txt`, `tests/test_lucy_config.py`
- Modify:
  - `lazy_terminal.py:264,557`, `lazy_optimize.py:128`, `lucy_log_summary.py:205` and
    `lucytop.py:249,552,633` (the Claude finder)
  - `lazy_baseline.py:16` (data folder)
  - `lucytop.py:142,390`, `lucy_apps.py:47` and `lucy_overview.py:817` (socket)
  - `lazy_terminal.py:938` and `lazy_terminal.zsh:78` (`LUCY_DATA_DIR`)

**Interfaces:**
- Produces:
  - `lucy_config.config() -> dict`: cached; parses `config/lucytop.yaml`
  - `lucy_config.get(path: str)`: dotted key such as `"limits.log_line"`. A missing key raises
    `KeyError("config/lucytop.yaml: limits.log_line")`.
  - `lucy_config.load(relpath: str) -> dict`: cached; any YAML file under the repo
  - `lucy_config.claude_cli() -> str | None`
  - `lucy_config.data_dir() -> Path`: `Path.home()/"Library/Application Support/LucyTop/Lazy"`, from
    `paths.data_dir`, with `~` expanded at call time
  - `lucy_config.tmux_socket() -> str`
- `config/lucytop.yaml` starts with `paths: {data_dir, tmux_socket}` and `claude: {search_paths}`. Later tasks
  add keys.

- [ ] **Step 1: Write failing tests** in `tests/test_lucy_config.py`:
  - `test_get_missing_key_names_file_and_key`: `assertRaisesRegex(KeyError,"lucytop.yaml: nope.x")`
  - `test_claude_cli_prefers_local_bin`: fake `HOME` with an executable `.local/bin/claude`, plus a second
    fake on `PATH` → returns the `.local/bin` one
  - `test_claude_cli_falls_back_to_path`: fake `HOME` without `.local/bin` → returns the `PATH` fake
  - `test_relative_search_path_rejected`: patched config `search_paths: ["bin"]` → `ValueError`
  - `test_data_dir_follows_home`: `HOME=tmp` → `tmp/Library/Application Support/LucyTop/Lazy`
  - `test_tmux_socket` → `"lucytop-main"`
- [ ] **Step 2:** `python3 -m pytest tests/test_lucy_config.py -v` → FAIL (`ModuleNotFoundError: lucy_config`)
- [ ] **Step 3: Implement `lucy_config.py` and the YAML.**
  - Wrap `import yaml` so a missing PyYAML gives the one-line exit from Global Constraints.
  - `claude_cli` is `shutil.which("claude", path=<expanded search dirs that exist>) or shutil.which("claude")`.
  - Replace all seven finder copies with `claude_cli()`.
    - Keep each call site's existing fallback: `lazy_terminal` and `lucy_log_summary` use
      `or str(Path.home()/".local/bin/claude")`.
    - The `lucytop.py:554` homebrew retry collapses into `claude_cli()`, with `PATH` as the fallback.
  - `lazy_baseline.database()` returns `data_dir()/"baseline.sqlite3"`.
  - `native()` adds `LUCY_DATA_DIR=str(data_dir())` to `env`, and `lazy_terminal.zsh:78` reads
    `$LUCY_DATA_DIR/Machine.md`.
  - Socket call sites use `tmux_socket()`. `MAIN` becomes
    `["tmux","-L",lucy_config.tmux_socket(),"-f","/dev/null"]`.
  - `requirements.txt`: `pyyaml>=6` and `mcp>=1`.
- [ ] **Step 4:** `python3 -m pytest -q tests` → all pass (94 + 6)
- [ ] **Step 5: Commit:** `git add -A && git commit -m "Add YAML config loader and shared Claude/data/socket helpers"`

### Task 2: Lookup tables to YAML

**Files:**
- Create: `config/data/services.yaml`, `config/data/network.yaml`, `config/data/system_logs.yaml`
- Modify:
  - `lucy_services.py:14-59` (`PURPOSES`, `PROGRAMS`)
  - `lucy_network.py:7-22` (`ROLES`)
  - `lucy_system_log.py:20-41` (excluded folders, `compliance_benchmark_` prefix, extensions)
- Test: `tests/test_lucy_config.py`

**Interfaces:**
- Consumes: `lucy_config.load(relpath)`.
- Produces:
  - `services.yaml`: `{purposes: {label: text}, programs: {name: text}}`
  - `network.yaml`: `{roles: {prefix: text}}`. Order matters (`en` vs `anpi`), and YAML mappings keep
    insertion order.
  - `system_logs.yaml`: `{excluded: [...], excluded_prefixes: [...], extensions: [...]}`
  - The module names stay: `PURPOSES = load("config/data/services.yaml")["purposes"]` and so on, so call
    sites and tests are untouched.

- [ ] **Step 1: Failing test:** `test_tables_match_previous_values`
  - Before editing the modules, snapshot the current dicts and lists into the test as literals:
    `len(PURPOSES)`, `PURPOSES["com.apple.finder"]`, `ROLES["utun"]`, `".ips" in extensions`.
  - Assert that the YAML loads to equal values.
- [ ] **Step 2:** Run → FAIL (file not found)
- [ ] **Step 3:** Write the three YAML files with the exact current values. Point the modules at them.
- [ ] **Step 4:** Full suite → pass
- [ ] **Step 5: Commit:** `"Move service, network and log lookup tables to YAML"`

### Task 3: Prompts to YAML with shared limits

**Files:**
- Create:
  - `prompts/lazy_agent.yaml` and `prompts/lazy_intent.yaml` (from `lazy_terminal.py:40-60,545-550`)
  - `prompts/log_summary.yaml` (from `lucy_log_summary.py:14-38`)
  - `prompts/optimize_recipe.yaml` and `prompts/optimize_sage.yaml` (from `lazy_optimize.py:15-27`)
- Modify:
  - `lucy_config.py`
  - `config/lucytop.yaml` (`limits`)
  - the modules above
  - `lazy_terminal.py:164,243,350,377,439,542,947`
  - `lazy_catalog.py:11`
  - `lucytop.py:330`

**Interfaces:**
- Produces:
  - `lucy_config.prompt(name: str, **values) -> str`: reads `prompts/<name>.yaml` key `text`. It substitutes
    `$name` placeholders with `string.Template(...).substitute`; `$$` is a literal `$`.
  - `limits`: `log_line: 2400`, `run_logs_kept: 21`, `sample: 1200`, `feed_tail: 30`, `lazy_context: 2000`,
    `checks_per_round: 4`, `rounds: 4`, `checks_total: 8`.
  - Module names `PROMPT`, `INTENT`, `RECIPE` and `SAGE` stay as module-level strings built at import, so
    `lazy_optimize`'s `from lazy_terminal import PROMPT, INTENT` still works.
- In `lazy_agent.yaml`, these become placeholders:
  - `$checks` (filled with `", ".join(CHECKS)`, still in Python)
  - `$checks_per_round`, `$rounds`, `$checks_total`, `$lazy_context`

- [ ] **Step 1: Failing tests**
  - `test_prompts_unchanged`: before editing, store the `sha256` of each of the five current prompt strings
    in the test. After the change, `PROMPT`, `INTENT`, `RECIPE`, `SAGE` and the summary `PROMPT` produce
    the same hashes.
  - `test_prompt_keeps_literal_braces`: `'ASK {"question":' in lazy.PROMPT`
  - `test_limits_drive_round_check`: patch `limits.rounds` to 1, then confirm the Session stops after one
    round. Reuse the fake-Claude pattern from `tests/test_lucy_lazy.py:31-42`.
- [ ] **Step 2:** Run → FAIL
- [ ] **Step 3: Move the text and replace the literals.**
  - Each literal at the listed lines becomes the matching `lucy_config.get("limits.…")`.
  - `lazy_terminal.py:377` becomes
    `self.rounds>=L["rounds"] or len(names)>L["checks_per_round"] or len(checks)+len(names)>L["checks_total"]`.
- [ ] **Step 4:** Full suite → pass
- [ ] **Step 5: Commit:** `"Move Claude prompts and Lazy limits to YAML"`

### Task 4: Intervals, timeouts and UI to YAML

**Files:**
- Modify:
  - `config/lucytop.yaml`
  - `lucy_metrics.py:260` (`JOBS`)
  - `lucytop.py:811` (the command-to-key map) and `lucytop.py:942` (`--interval` default)
  - `lucy_overview.py:16-33,301-303`
  - `lucy_system_log.py:122-126`
  - `lazy_terminal.py:564` and `lazy_optimize.py:132` (timeouts)
- Test: `tests/test_lucy_config.py`, `tests/test_lucy_overview.py`

**Interfaces:**
- Produces `config/lucytop.yaml` keys:
  - `intervals: {default_refresh: 2, jobs: {cpu: 2, memory: 2, …}}`, by function name
  - `claude.timeouts: {classify: 20, optimize: 180}`
  - `ui.panels`: an ordered mapping `name: {title, short, jobs: [names]}` for the 7 panels in today's
    order, plus `ui.order: [1,5,0,2,3,4,6]`, `ui.rail: [1,5,6]`, `ui.center: [0,2,3,4]`
  - `ui.groups`: the four `GROUPS` entries that differ from `panels`
  - `ui.action_colors: {START: GREEN, …}`
  - `ui.commands: {ports: "1", …}`
- `lucy_config.resolve(name: str)`:
  - looks the name up in `lucy_metrics`, then `lucy_storage`, and returns the function
  - an unknown name raises `ValueError("unknown job: <name>")`
  - nothing else is importable through it
- `PANELS`, `GROUPS`, `TITLES`, `SHORT`, `ORDER`, `RAIL`, `CENTER`, `JOBS` and `ACTION_COLORS` keep their
  current names and types.

- [ ] **Step 1: Failing tests**
  - `test_resolve_rejects_unknown`: `resolve("os.system")` → `ValueError`
  - `test_jobs_from_yaml`: `m.JOBS[m.cpu]==2 and m.JOBS[m.hardware]==600`
  - `test_action_colors`: `ACTION_COLORS["FAIL"]==curses.COLOR_RED`
  - `tests/test_lucy_overview.py:32,55` stay as they are and must still pass.
- [ ] **Step 2:** Run → FAIL
- [ ] **Step 3: Implement.**
  - Colors come from `getattr(curses,"COLOR_"+name)`.
  - The `lucytop.py:811` dict becomes `lucy_config.get("ui.commands")`.
- [ ] **Step 4:** Full suite → pass
- [ ] **Step 5: Commit:** `"Move refresh intervals, timeouts and dashboard layout to YAML"`

### Task 5: MCP server — read tools

**Files:**
- Create: `lucy_mcp.py`, `tests/test_lucy_mcp.py`
- Modify: `config/lucytop.yaml` (`claude.lucytop: {timeouts: {snapshot: 60, inspect: 20, report: 20, tmux: 3}, tail_lines: 200}`)

**Interfaces:**
- Consumes: `lucy_config.get`, `lucy_config.tmux_socket`, `lucytop.SECTIONS`.
- Produces:
  - Pure functions for the tests and the server: `snapshot(section) -> str`, `inspect(query) -> str`,
    `report(section) -> str`, `layout() -> str`, `read_pane(key, lines=200) -> str` and
    `lazy_feed(lines=50) -> str`.
  - `PANE_KEYS = ("Home","T","C","B","Rail","Logs","feed","header")`.
  - `tmux(*args) -> str` runs `["tmux","-L",tmux_socket(),*args]` and returns stdout.
  - A FastMCP app named `lucytop` registers those functions as tools. `if __name__=="__main__": app.run()`
    (stdio).
  - `import mcp` happens only inside the `__main__` path or at server construction, so tests can import the
    pure functions without the SDK.
- Behavior:
  - `snapshot` accepts `all|resources|info|docker|access|network|storage|apps` and runs
    `[sys.executable, lucytop.py, "--snapshot", section]`.
  - `inspect` requires `re.fullmatch(r"(port|pid):\d{1,7}", query)`.
  - `report` matches a `SECTIONS` title case-insensitively and runs `lucytop.section(item)`.
  - Pane keys resolve through `show-options -qv -t main @lucy_<key>`.
  - `lazy_feed` reads `@lucy_session_dir` on pane `B`, then tails `activity.log`.
  - Every failure is returned as text starting `Error:`. Nothing raises to the client.

- [ ] **Step 1: Failing tests** (patch `subprocess.run` / `lucy_mcp.tmux`)
  - `test_inspect_rejects_bad_query`: `"port:1; rm -rf /"` → starts with `Error:`, and `subprocess.run` is
    not called
  - `test_snapshot_rejects_unknown_section`
  - `test_snapshot_argv`: asserts the exact argv
  - `test_read_pane_unknown_key`
  - `test_lazy_feed_missing_session`: returns `Error: Lazy Terminal session not found`
- [ ] **Step 2:** Run → FAIL
- [ ] **Step 3:** Implement as above.
- [ ] **Step 4:** Full suite → pass. Then a smoke test:
  `python3 -c "import lucy_mcp; print(lucy_mcp.inspect('pid:1')[:80])"` prints a launchd record.
- [ ] **Step 5: Commit:** `"Add LucyTop MCP server read tools"`

### Task 6: MCP server — dashboard and test tools

**Files:**
- Modify: `lucy_mcp.py`, `tests/test_lucy_mcp.py`

**Interfaces:**
- Produces:
  - `focus(key) -> str` and `zoom(key) -> str`, for any key in `PANE_KEYS`
  - `dashboard_key(key, keys: list[str]) -> str`
  - `restart_pane(key) -> str`
  - `run_tests(pattern: str = "") -> str`
  - `DASHBOARD_PANES = ("Home","Rail","Logs")`
  - `DASHBOARD_KEYS`: a frozenset in code. Single characters `1`–`7`, `r`, `V`, `v`, `[`, `]`, `a`, `s`,
    `u`, `x`, `l`, `H`, `I`, `Z`, `b`, `q`, `Space`, plus the tmux names `Up`, `Down`, `Left`, `Right`,
    `Enter`, `Escape`, `PageUp`, `PageDown`, `Tab`, `C-v`.
    - The builder confirms each key against the key handling in `lucy_overview.py` and `lucytop.py`, and
      drops any that isn't handled.
  - `RESTART = {"Home": [...,"--overview","--main-pane"], "Rail": [...,"--overview","--main-pane","--rail"], "Logs": [...,"--system-log-pane"]}`,
    built with `sys.executable` and the absolute path to `lucytop.py`.
- Behavior:
  - `dashboard_key` checks every element first. A key outside `DASHBOARD_PANES`, or any element not in
    `DASHBOARD_KEYS`, gives an `Error:` and no tmux call.
  - Keys are sent one `send-keys -t <pane> <name>` per element, never with `-l` literal text.
  - `restart_pane` respawns only dead panes (`#{pane_dead}` is `1`) and only keys in `RESTART`.
  - `run_tests` runs `[sys.executable,"-m","pytest","-q","tests"]` (plus `-k pattern` if given) in the repo
    folder, with a timeout of 300 s. It returns the last 60 lines.

- [ ] **Step 1: Failing tests**
  - `test_dashboard_key_refuses_shell_pane`: `dashboard_key("T",["1"])` → `Error:`, no `tmux` call
  - `test_dashboard_key_refuses_text`: `dashboard_key("Home",["ls\n"])` and `["rm"]` → `Error:`
  - `test_dashboard_key_sends_each`: `["2","Down"]` → two `send-keys` calls
  - `test_restart_only_dead`
  - `test_run_tests_argv`
- [ ] **Step 2:** Run → FAIL
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Full suite → pass
- [ ] **Step 5: Commit:** `"Add LucyTop MCP dashboard control and test tools"`

### Task 7: F3 LucyTop Claude with pane persistence

**Files:**
- Create: `prompts/lucytop_claude.yaml`, `lucy_panes.py`, `tests/test_lucy_panes.py`
- Modify:
  - `config/lucytop.yaml` (`panes`)
  - `lucytop.py`: `claude_command` at 248-253, `restore_main` at 255-310, the initial layout at 424-431,
    the status labels at 217-218, `bottom_bar` matching at 469, and the full-screen launcher at 633-640
  - `tests/test_lucy_main.py:79-95`

**Interfaces:**
- Consumes: `lucy_config.claude_cli`, `data_dir`, `prompt`, `get`.
- Produces in `lucy_panes.py`:
  - `persistent(key: str) -> bool`, from `panes.<key>.persistent`. Defaults in YAML: `T: true`, `C: true`,
    and `Home`, `Rail`, `Logs`, `B`: `false`.
  - `session_id(key: str, new: bool = False) -> str`: reads or creates a uuid4 in `data_dir()/"claude_sessions.json"`
    (`{"T": "...", "C": "..."}`). The file is written atomically, the same way `lazy_baseline` writes
    `metrics.json`.
  - `claude_argv(key: str) -> list[str] | None`:
    - `None` if there's no CLI.
    - `C` gets the plain `claude`.
    - `T` adds `--mcp-config <json>`, `--append-system-prompt <prompt("lucytop_claude")>` and
      `--allowedTools <ALLOWED>`.
    - Both get session persistence through a wrapper: the pane runs
      `[sys.executable, <abs lucy_panes.py>, "--launch", key]`, and `claude_argv` returns that.
  - `launch(key: str) -> int`, the wrapper's `main`:
    - With no saved id, it runs `claude --session-id <session_id(key)> <args>`.
    - With a saved id, it runs `claude --resume <id> <args>`. If that exits non-zero within 5 s, it runs
      `claude --session-id <session_id(key, new=True)> <args>`.
    - It returns Claude's exit code.
  - `claude_args_for(key) -> list[str]`: the extra arguments for that pane, without the session flags.
  - `ALLOWED`: the `mcp__lucytop__` read and dashboard tools from Tasks 5–6. Not `run_tests`.
  - `MCP_JSON`: `{"mcpServers":{"lucytop":{"command":sys.executable,"args":[<abs lucy_mcp.py>]}}}`.
    - It's omitted, with the pane notice `LucyTop tools unavailable: install mcp`, when `import mcp` fails in
      the launching interpreter.
- `lucytop.py`:
  - `claude_command()` returns `(claude_argv("C") or zsh fallback, "Claude Code     F4")`.
  - New `lucy_claude_command()` returns `(claude_argv("T") or ["/bin/zsh","-l"], "LucyTop Claude     F3")`.
    Pane `T` is split with `-c <repo dir>`.
- `restore_main()` rules, in this order:
  1. Find `T` by `@lucy_T`, or by a title starting with `LucyTop Claude` or `Terminal `.
  2. If the found `T` pane's title starts with `Terminal ` (the old zsh), `respawn-pane -k` it with
     `lucy_claude_command()` and retitle it. This happens once.
  3. A live persistent pane is left alone.
  4. A dead persistent pane is respawned with its argv.
  5. Live or dead non-persistent panes (`Home`, `Rail`, `Logs`, `B`) are `respawn-pane -k`'d with their
     usual commands.
     - `B` uses the `/usr/bin/env LUCY_DASHBOARD=1 … --lazy` command from `lucytop.py:200`.
     - `feed` and `header` aren't configured. They belong to `B`, which closes and recreates them itself.
- Status labels: `("T","F3 LucyTop Claude","F3 Claude")`. `bottom_bar` matching stays key-based.
- Full-screen key `T` (line 633) runs `claude_argv("T")`.
- `prompts/lucytop_claude.yaml` covers what the spec's Instructions section lists, in about 40 lines.

- [ ] **Step 1: Failing tests** in `tests/test_lucy_panes.py` and an updated `tests/test_lucy_main.py`:
  - `test_session_id_persists_across_calls`: same id twice; `new=True` changes it and saves it
  - `test_claude_args_T_has_mcp_and_prompt`: `claude_args_for("T")` contains `--mcp-config`,
    `--append-system-prompt` and `--allowedTools`, and `"Bash"` isn't in the allowed list.
    `claude_args_for("C")==[]`.
  - `test_claude_args_without_mcp`: patch the import to fail → no `--mcp-config`
  - `test_resume_failure_starts_new` (Review Focus 4): a fake `claude` exits 1 on `--resume` → the wrapper
    runs `--session-id` with a new id, and the file is updated
  - `test_restore_replaces_old_terminal_once` (Review Focus 3): `list-panes` returns a live `%2 0 Terminal F3`
    and a live `%3 0 Claude Code F4`
    - a `respawn-pane -k` for `%2`, and none for `%3`
    - `@lucy_title` set to `LucyTop Claude     F3`
  - `test_restore_keeps_live_persistent`
  - `test_restore_respawns_nonpersistent_live`: `%1` (Home, live) gets `respawn-pane -k`
  - Update `test_repair_missing_and_dead` (`tests/test_lucy_main.py:79`) to match these rules. Its expected
    respawn list now includes the live non-persistent panes.
- [ ] **Step 2:** Run → FAIL
- [ ] **Step 3:** Implement as above.
- [ ] **Step 4:** Full suite → pass. Then a manual check: `./lucytop.py`, press F3, ask "what is listening on
  any TCP port?".
  - It answers through `mcp__lucytop__snapshot` or `report` with no permission prompt.
  - Detach and reattach: F3 and F4 keep their conversations.
  - `tmux -L lucytop-main kill-server`, then relaunch: both resume.
- [ ] **Step 5: Commit:** `"Run LucyTop Claude in F3 with MCP tools and persistent Claude panes"`
