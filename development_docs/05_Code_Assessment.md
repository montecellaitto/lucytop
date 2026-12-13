# LucyTop — Code Health and Risk Assessment

> **Historical (Dec 13):** findings from an earlier codebase; many are fixed. Decisions: `23_Direction_Decisions.md`.

**Date:** December 10, 2026 · **Status:** Review of `main` at 81ceedd
**Reads with:** [01_LucyTop_Current_State.md](01_LucyTop_Current_State.md) · [02_Paths_to_End_State.md](02_Paths_to_End_State.md)

## Bottom line

LucyTop is solid and safe by design, with privacy gaps and a few reliability bugs. The core promise holds: **no path executes model output without the user pressing Enter.** The main problems are:

- A Python version dependency that breaks Lazy Terminal outside the venv.
- Unredacted text reaching Claude and the permanent catalog.
- A blocking explorer.
- Tests that mock away the parsers they should be checking.

## How this was checked

| Check | Result |
|---|---|
| Test suite on `main` | 94 passed |
| Test suite on `feature/lucytop-claude-yaml` | 149 passed |
| `import lazy_terminal` with `/usr/bin/python3` (3.9.6) | Fails: `re.error: unknown extension ?>` |
| Lazy Terminal subsystem | Full read by a code reviewer (not executed) |
| Dashboard modules | `lucy_overview` and `lucy_metrics` read in full. The other modules were read in part. `lucy_apps`, `lucy_layout`, `lucy_log_summary` and `LucyApps.swift` were not fully reviewed. |
| Top findings | Spot-checked against source. The `.zshenv` finding was not independently confirmed. |

## Verified safe

- **Claude invocation.** `claude_args` (`lazy_terminal.py:552`) uses a list argv and passes `--tools ""`, `--strict-mcp-config`, `--disable-slash-commands`, `--no-session-persistence` and `--setting-sources ""`.
- **Checks allowlist.** `inspect_local` (`:86-109`) accepts only names in `CHECKS`, `port:N` or `pid:N`. It calls absolute binaries without a shell, and all of the checks are read-only.
- **Classifier fails closed.** Anything other than exactly YES or NO, a timeout, a missing CLI or a nonzero exit runs nothing (`:759-762`). A YES runs only the user's own line.
- **Approval guard.** `lazy_terminal.zsh:98-111` uses a 0.35s delay, `KEYS_QUEUED_COUNT` and `tcflush`. `proposal()` requires `isprintable()`, which rejects ESC, newlines and bidi controls.
- **Dashboard subprocess calls.** There is no `shell=True` and no sudo, and `LC_ALL=C` is forced.

## Fix first

1. **Lazy Terminal requires Python 3.11+, but nothing enforces it.**
   - `lazy_terminal.py:119` uses an atomic group, `(?>…)`.
   - `lucytop.py` starts with `#!/usr/bin/env python3` and starts its panes with `sys.executable`.
   - Launched with a PATH that resolves to macOS's `/usr/bin/python3` (3.9.6), Lazy Terminal fails at import. It works today only because the user's venv runs 3.13.
   - Fix: add a version check or pin the interpreter, or rewrite the regex without `(?>…)`.
2. **Raw input reaches Claude and the catalog without redaction.** The comment at `:115` claims redaction happens before text reaches Claude.
   - `classify()` (`:558-563`) sends `{"line": line}` unredacted on every Enter.
   - `facts["request"]` (`:269`) and `facts["cwd"]` are also raw.
   - `catalog.start` stores `sample(ask)` permanently. `sample()` (`lazy_catalog.py:11`) only omits text that matches keywords; it does not redact.
   - Example: `mysql -phunter2` or `curl -u user:pass` goes to Claude and into `catalog.sqlite3`.
   - Locally typed commands and their output also reach Claude. `--event` writes them to `running.json`, then `recent.json` (`:712-714`), and `process` loads that file as `terminal_results` (`:773`).
3. **Redaction gaps in `clean()` (`:117-132`).** These are not covered:
   - The token prefixes `sk_live_`, `AIza`, `ya29.`, `glpat-`, `xapp-` and `npm_`.
   - Names like `STRIPE_KEY=`, which have no keyword in the name.
   - Cookie headers.
   - Basic-auth flags such as `-u user:pass`.
   - PEM key bodies in check results or the log. Only `output_excerpt` (`:924`) omits them, and only within the last 32 KB.
4. **The explorer blocks the UI thread.**
   - `lucy_explorer.py:482` and `:653` call `build()` synchronously.
   - `build()` runs two system-wide `lsof` calls, `ps`, two `launchctl` calls and `app_inventory`. Each subprocess call has a 10s timeout, except `app_inventory` at `:250`, which has none.
   - Opening the explorer (I, /, H or a link click) or reloading it (R) freezes the screen.

## Medium

- **Drafted commands are only syntax-checked.**
  - `proposal()` runs `zsh -fnc` (`:212`).
  - The only blocklist is the regex at `:357` (`python -c`, `sh -c` and similar). `env python -c`, `node -e`, `eval`, `curl | sh`, `sudo` and `rm -rf` all pass.
  - "No sudo" exists only in the prompt (`:52`).
  - Prompt injection through file names or command output can therefore place any command in the buffer.
  - Fix: reject or highlight sudo, pipes into shells and interpreters with an eval flag.
- **`lazy optimize` creates a persistent prompt-injection channel.**
  - Catalog output samples (up to 1,200 characters) feed recipe generation (`lazy_optimize.py:61-66`).
  - Applied recipes are added to every prompt as `reviewed_guidance` (`:223`): up to 12 × 900 characters.
  - Human review before `apply` is the only barrier.
- **Data files are created with umask-default permissions (644).**
  - This covers the SQLite databases with their `-wal`/`-shm` files, `optimize.lock`, `machine.lock` and `activity.log`.
  - The 700 directory is the only protection. `Machine.md` and the stamp file are correctly 0600.
  - The parent `~/Library/Application Support/LucyTop` is not checked.
  - Fix: set `os.umask(0o077)` before creating these files.
- **A bad check name aborts the request.** `inspect_local` raises `ValueError` (`:97`), but the loop at `:392` only catches `OSError` and `SubprocessError`.
- **SQLite concurrency is adequate but fragile.**
  - There is a single 30ms retry for `PRAGMA journal_mode=WAL` (`lazy_baseline.py:29-35`).
  - Each write on the Enter path can stall up to 2s under contention.
  - `operate` takes `LOCK_NB` even for `list` and `show`, so those fail during a 180s generate.
- **`lsof` exit code 1 shows the socket panel as "Unavailable".** `command()` (`lucy_metrics.py:18`) treats any nonzero exit as a failure. `lsof` returns 1 on warnings even when its output is usable.
- **Socket data is partial without root.** Non-root `lsof` sees only the user's own sockets, and the panel does not say so.
- **The `exit_log` re-trigger is not rate-limited.** Each new nonzero exit forces a fresh 24-hour `log show` scan (`lucy_metrics.py:291-293`), so a flapping job causes repeated scans.
- **Unsanitized strings reach `print()`.**
  - `snapshot()` (`lucy_overview.py:129-142`) and `print_search` (`lucy_explorer.py:302-325`) emit process names, launchd labels, Docker names and paths raw.
  - Escape sequences in those names reach the terminal.
  - Fix: add one shared `clean()` helper in `lucy_layout.py` and use it at every print site.
- **The Lazy shell may skip `~/.zshenv`** (reviewer finding, not independently confirmed). `ZDOTDIR` chaining sources only the user's `.zshrc`, so PATH and environment set in `.zshenv` may be missing.
- **The distribution ZIP is stale.** In `LucyTop-Explorer.zip`, `lazy_terminal.py` and `lazy_baseline.py` differ from source.
- **There are no retention controls.** The `examples`, `requests`, `stages`, `advice` and `matches` tables grow without limit, which contradicts the plan's retention claim. The plan's "no permanent transcript" statement also conflicts with what the catalog stores.

## Performance

In steady state, LucyTop starts roughly 8–15 subprocesses every 5s.

| Job | Period | Cost |
|---|---|---|
| `workloads` | 5s | `ps`, `launchctl list`, system-wide `lsof -iTCP -iUDP` |
| `docker` | 5s | `ps -a`, `inspect`, `stats --no-stream` (8s timeout) |
| `lucy_storage.activity` | 3s | 2 × `ioreg -l -d2` plus a 0.5s sleep |
| `gpu` | 2s | `ioreg -r -c IOAccelerator -l` |
| `network` | 15s | `route`, `ifconfig`, `ioreg`, `networksetup`, `scutil --dns` |
| `firewall` | 60s | 5 × `socketfilterfw` and 2 × `pfctl` |
| `bundle_sizes` | 900s | `du -sk` over about 200 bundles, with a 25s timeout |

- **Pool contention.** Seven workers serve 17 or more jobs. Slow jobs (`du`, the first `swiftc` compile with a 90s timeout, Docker) starve fast ones.
- **No compile retry.** A failed `swiftc` compile is cached and never retried.
- **Duplicate work.** `storage` and `volumes` both run `df -k -l`.

## Maintainability and tests

- **Size.** `overview()` is about 490 lines (`lucy_overview.py:412-903`) and uses magic panel indexes. `process()` and `terminal_relay` are each about 100 lines.
- **Duplication.**
  - `lsof -F` parsing appears four times.
  - `launchctl` parsing appears twice, and the `launchctl print system` regex twice.
  - `df` parsing appears twice.
  - The sanitize idiom appears three times.
- **Coupling.** `lucy_metrics` and `lucy_storage` import each other (with a workaround at the bottom of the module). `JOBS` is mutated from five places.
- **Dead code.** `Session.execute`, `poll`, `local_command` and part of `Session.cancel` are unused by the real flow. Several tests (`test_proposal_edit_and_persistence`, `test_feed`, `test_session_alias`) exercise this legacy path, so the `test_feed` redaction assertion does not cover production.
- **Test gaps.**
  - Dashboard tests mock out the real parsers and use no captured real command output.
  - No tests cover timeouts, malformed output or `lsof` exit code 1.
  - No test asserts that `claude_args` disables tools.
  - No test covers concurrent writes to SQLite from two panes.
  - No test checks file permissions.
  - Redaction tests cover only the patterns already in `SECRETS`.
- **Merge timing.** The YAML/MCP branch (about 2,000 lines) is a good structural step. Merge it before starting the refactors above.

## Suggested order

1. Enforce Python 3.11+ (or drop the atomic group).
2. Apply `clean()` on every path to Claude and the catalog, and widen its patterns.
3. Set `umask 077` before creating Lazy data files.
4. Move the explorer `build()` off the UI thread.
5. Catch `ValueError` in the checks loop.
6. Add a command policy that rejects or highlights risky drafted commands.
7. Add fixture tests built from captured real command output.
