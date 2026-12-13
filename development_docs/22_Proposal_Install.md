# Proposal: install, upgrade and uninstall for LucyTop (for review)

Status: **built on `feature/stage2-summary` (unmerged) · Dec 13 note (25 §C4–C5):** install, upgrade and uninstall must handle every collector scope's service label (the task runner, design 24), and `config/data/llm_providers.yaml` is the one registry of model servers for the gateway and the Models·GPU section. Originally: proposal — Builds on Task 14's layout (`src/lucytop/`, `pyproject.toml`). Runs as Stage 2 Task 15, after Task 14's review, before the merge.

## Today

There is no installer. A user clones the repo, finds a Python 3.11+ with PyYAML and mcp (`lucy_python.ensure()` hunts for one and re-execs), installs tmux, links `lazy` into `~/.local/bin` by hand, and the collector service installs itself on first launch. Swift helpers compile on the first collection (minutes).

## Proposed: one command from a checkout

```
git clone <repo> ~/LucyTop && cd ~/LucyTop && ./install.sh
```

`install.sh` (small bash bootstrap, at the root) only finds a Python ≥ 3.11 (same candidates as `lucy_python`) and hands over to `python3 lucytop.py --install`, which does the rest in Python, step by step, each step **idempotent** (re-running changes nothing) and shown as `✓ / → / ✗` lines:

| # | Step | Notes |
|---|---|---|
| 1 | Preflight | macOS version, Python ≥ 3.11, tmux, swiftc (optional: sensors/apps degrade without), `claude` CLI (optional: Lazy's AI and Lucy Claude need it), terminal size |
| 2 | Missing tools | Offers `brew install tmux` / `python@3.12` one at a time (asks; never runs without a yes); without Homebrew prints the exact command |
| 3 | Data folder | `~/Library/Application Support/LucyTop/Lazy`, 0700, files 0600 |
| 4 | Private environment | venv at `<data folder>/venv` with PyYAML + mcp from `pyproject.toml` (no system-wide pip, no Homebrew "externally managed" errors); `lucy_python.ensure()` prefers it |
| 5 | Commands | links `~/.local/bin/lucytop` and `~/.local/bin/lazy` to the checkout's front doors; warns with the line to add if `~/.local/bin` is not on PATH |
| 6 | Swift helpers | compiled now into `<data folder>/bin/` so the first launch is quick |
| 7 | Collector service | `--collector on` (asks, default yes) |
| 8 | Claude Code access | offered, **default no**; only an explicit yes runs `--claude-access on` |
| 9 | Verify | `lazy doctor`, `lucytop.py --snapshot info`, collector heartbeat within 60 s; prints how to start (`lucytop`) |
| 10 | Record | `<data folder>/install.json`: version (git commit), paths, what was installed (so upgrade/uninstall know what to undo) |

Flags: `--check` (preflight only, changes nothing), `--yes` (accept defaults, still never turns on Claude access), `--upgrade` (after `git pull`: refresh venv deps, rebuild Swift if changed, restart the collector service, tell the owner to reattach), `--uninstall` (collector off + service removed, Claude access off if install turned it on, links removed, venv removed; **data folder kept**), `--uninstall --purge` (also deletes the data folder after a typed `delete` confirmation).

Same entry in F8 Services & Tasks: an `Install` row showing installed version vs checkout version, and `u` to run `--upgrade` (⚠ confirm).

## Decisions for you

1. **Private venv in the data folder** (recommended) — or user site-packages, or `pipx install .`.
2. **Missing tools: offer to `brew install` with a yes per tool** (recommended) — or only print instructions.
3. **Collector service on by default** (asks; recommended yes).
4. **Claude Code access: offered, default no** (recommended; it edits Claude Code's own config).
5. **Uninstall keeps your data** unless `--purge` + typed confirmation (recommended).

## Tests

- Whole install against a scratch HOME with fake `brew`, `tmux`, `swiftc`, `claude` on a scratch PATH: every step runs, `install.json` written, links point at the checkout, nothing outside scratch HOME touched.
- Idempotent: second run reports every step `✓` and changes no file (mtime/content check).
- `--check` changes nothing. `--yes` never turns on Claude access.
- Uninstall reverses exactly what `install.json` lists; `--purge` refuses without the typed word.
- Upgrade: changed deps re-install, unchanged Swift not rebuilt, collector restarted (fake launchctl).
- Missing Python 3.11 / no Homebrew / no tmux: clear message and exit code, nothing half-installed.
- Live check on a scratch HOME + test collector label: fresh install → launch → uninstall, then confirm only the owner's `io.lucytop.collector` remains.

## Approved (owner, 2026-12-13): recommended choices 1–5, plus Linux and other-LLM guidance

### Linux
- `install.sh` and `--install` run on Linux too (tested on a scratch HOME with `sys.platform` faked and fake tools; a real Linux run is outside this Mac's reach and is called out as untested).
- Package managers: Homebrew on macOS; on Linux `apt`, `dnf`, `pacman` or `zypper` (detected), printed only (the installer never runs sudo; see "No sudo").
- Data folder: macOS keeps `~/Library/Application Support/LucyTop/Lazy` exactly; Linux uses `$XDG_DATA_HOME/lucytop` (default `~/.local/share/lucytop`). `paths.data_dir` gets a platform default; an explicit personal setting still wins; macOS path unchanged (test).
- Collector service: the existing systemd user unit (`lucy_service`), `loginctl enable-linger` offered so it runs without a login session.
- Swift helpers skipped on Linux (sensors and app inventory degrade to what `/proc`, `/sys`, `lsblk`, `ss`/`ip` give — already the code's Linux paths where they exist); the preflight lists which panels will be reduced.
- tmux and Python from the distro; clipboard/`open` equivalents (`xdg-open`) noted.

### Other LLMs (Codex, Gemini, local models)
Today every model call goes through the `claude` CLI. The gateway that makes providers swappable is Stage 3 (plan 19: gateway core with the `claude` adapter; plan 20: codex, gemini, ollama and OpenAI-compatible adapters). So the installer:
- **Detects** what is present: `claude`, `codex`, `gemini` CLIs; Ollama (`ollama` CLI or `http://localhost:11434`); OpenAI-compatible local servers (LM Studio `:1234`, llama.cpp server `:8080`, vLLM `:8000`) by a bounded `GET /v1/models`. Read-only probes, 1 s timeout each; never sends a prompt.
- **Records** them in `install.json` and prints, per provider, what it enables **now** (only `claude`: Lazy, Lucy Claude, log summary) and **after Stage 3** (roles → profiles → provider/model in F8 AI Wiring).
- **Guide**: `docs/llm-providers.md` — how LucyTop uses models (roles: Lazy planner/checker, log summary, optimizer, Lucy Claude panes), what works today, how to install and point each provider (Codex CLI login, Gemini CLI, Ollama `ollama pull <model>`, LM Studio server), the planned `llm.profiles` config shape from plan 19 with examples for each provider, privacy notes (local models keep data on the machine; masked text only ever leaves), and that nothing switches until Stage 3 ships.

### No sudo (owner, 2026-12-13)
The installer must complete without sudo/root. It **never runs `sudo`** itself.
- Everything it writes lives in the user's home: data folder, venv, `~/.local/bin` links, LaunchAgent (`~/Library/LaunchAgents`) or systemd **user** unit (`~/.config/systemd/user`).
- Missing tools, in this order of preference:
  1. Already present (any Python ≥ 3.11 and tmux on PATH, Homebrew's or the distro's) → used.
  2. Homebrew on macOS when its prefix is writable by the user (normal for `/opt/homebrew`; brew itself refuses sudo) → offered per tool.
  3. **User-space toolchain, no root:** offered download of `micromamba` (single static binary into `<data folder>/tools/`), then `python>=3.11` and `tmux` from conda-forge into `<data folder>/tools/env/`; the venv is built on that Python and `~/.local/bin/lucytop`/`lazy` and LucyTop's tmux calls use that tmux. Download URL shown, checksum verified, asks first; `--yes` accepts it.
  4. Only if the owner prefers system packages: the exact `sudo apt/dnf/pacman/zypper …` line is **printed** for them to run, never run by the installer.
- `loginctl enable-linger` (Linux, keep the collector running when logged out) may need admin rights: offered only as a printed command; without it the collector runs while the user is logged in, and LucyTop starts it on launch as today.
- Tests: an install on a scratch HOME where `sudo` on PATH is a fake that fails the test if called; Python/tmux missing → user-space path chosen (fake micromamba); system-package path only prints.
