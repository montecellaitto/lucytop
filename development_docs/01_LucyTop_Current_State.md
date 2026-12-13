# LucyTop — Where We Are Now

> **Historical (Dec 13):** a snapshot of an earlier state. Current state: `15_LucyTop_Overview.md`; decisions: `23_Direction_Decisions.md`.

**Date:** December 10, 2026 · **Status:** Working draft for TRD preparation
**Reads with:** [Universal_Meta_Controller_PRD.md](Universal_Meta_Controller_PRD.md) · [Universal_Meta_Controller_Resources.md](Universal_Meta_Controller_Resources.md) · [02_Paths_to_End_State.md](02_Paths_to_End_State.md) · [03_Open_Questions_for_TRD.md](03_Open_Questions_for_TRD.md) · [04_Brainstorm_Discussion_Guide.md](04_Brainstorm_Discussion_Guide.md)

## Bottom line

LucyTop is a working, keyboard- and mouse-driven **read-only macOS observability environment** built on tmux, curses and Python, with an **LLM-assisted terminal (Lazy Terminal)** that proposes but does not execute changes. Against the PRD it already covers most of **M2 (system vertical slice)** and contains real seeds of **M3 (intelligence)** and **M4 (persistent learning)**.

What it does not have is the PRD's foundation, **M1 (controlled terminal)**:
- a controller that owns processes and actions
- an event log
- an action broker
- editable plan revisions with pause and approval

Everything the PRD builds later sits on that missing layer.

## 1. What exists today

| Area | Component | What it does | Evidence |
|---|---|---|---|
| Layout | `lucytop.py` (~1,000 lines) | Builds a private tmux server (`lucytop-main`) with panes F2–F7, function-key focus, a mouse status bar, resize reflow and recovery of dead panes | Live session: 8 panes |
| Dashboard F2/F6 | `lucy_overview.py`, `lucy_metrics.py` | 7 panels (Compute, Machine, Docker, Users & Services, Network, Storage, Apps) with drill-down, zoom and verbose modes; collectors on per-job intervals (2 s to 10 min) | `--snapshot`, `--panel` |
| Relationships | `lucy_explorer.py` | Point-in-time index linking ports, PIDs, parents, services, owners and libraries. `--inspect port:N` / `pid:N` | "Program" links across panels 3, 5 and 6; shared pin selection |
| Domain detail | `lucy_services.py`, `lucy_network.py`, `lucy_docker.py`, `lucy_storage.py`, `lucy_apps.py`, `LucyApps.swift` | Conservative launchd status interpretation with function descriptions, interfaces and firewall, Docker engine and containers, storage and SMART, app attribution | Read-only by design |
| Logs F7 | `lucy_system_log.py`, `lucy_log_summary.py` | Live unified-log stream; Claude summarizes batches into typed events and anomalies (START/STOP/FAIL/RECOVER…), each citing evidence IDs | Summaries go through Claude `-p` with tools disabled |
| Lazy Terminal F5 | `lazy_terminal.py` + `.zsh` (~1,240 lines) | A real zsh with a Claude classifier: shell input runs natively, natural language goes to a staged agent. The agent works in steps: PLAN → CHECK (allowlisted read-only checks only) → FINDING → NOTE, COMMAND draft or ASK. **The model never executes; the user runs drafted commands.** | `CHECKS` allowlist, round limits, sandboxed `claude -p` (`--tools ""`) |
| Persistence | `lazy_baseline.py`, `lazy_catalog.py`, `lazy_machine.py`, `lazy_optimize.py` | SQLite (`baseline.sqlite3`: requests, stages, matches, comments; `catalog.sqlite3`: examples, advice, optimization), `Machine.md` reference rebuilt on launch, reviewable recipe clustering, `optimize sage` review | `~/Library/Application Support/LucyTop/Lazy/` |
| Shared feed | Activity log + feed pane | Timestamped session log (`activity.log`) tailed into a feed pane; redaction (`SENSITIVE`) before persistence | Ctrl-L history |
| Claude F4 | plain `claude` pane | General Claude Code beside the dashboard | Unmanaged |
| Tests | `tests/` | 94 tests passing on `main` (unittest/pytest) | Baseline run today |

### In flight (branch `feature/lucytop-claude-yaml`, not merged)

- Hardcoded settings, tables and prompts move to YAML (`config/`, `prompts/`), with a shared Claude CLI finder.
- **LucyTop MCP server** (`lucy_mcp.py`): typed read tools (snapshot, inspect, report, layout, read_pane, lazy_feed). Dashboard tools (focus, zoom, allowlisted keys, restart pane, run tests) are being built.
- **F3 becomes a LucyTop-aware Claude Code** with that MCP server attached. F3 and F4 keep their Claude conversations across restarts.

## 2. Mapping to the PRD

Status key: **Have** = works today · **Partial** = a real but incomplete version exists · **Missing** = nothing comparable.

| PRD area | Status | Notes |
|---|---|---|
| 4.1 Main terminal, tmux, keyboard-first | Partial | Strong tmux layout and keys. Mouse is used heavily. No non-color fallback has been verified. |
| 4.2 Native shell vs managed execution | Partial | Lazy Terminal keeps a genuine zsh and never reinterprets valid shell. There is **no managed path**: drafted commands run as ordinary shell, unlabeled. |
| 4.3 Views as data | Missing | Views are hand-coded curses per panel. YAML panel definitions (in flight) are a first step. |
| 4.4 Meta-controller panel | Missing | Pieces exist: the activity feed, Lazy metrics and the layout tool. There is no operations, plan, governance or resources surface. |
| 5.1 RUN-01..07 (process supervision) | Missing | No process registry, owned/observed distinction, PID+start-time identity or reconciliation. tmux panes are the only "managed" processes. |
| 5.2 EXE-01..08 (plan, broker, breakpoints) | Missing | Closest analogue: Lazy's PLAN/CHECK stages and the human running the drafted COMMAND. No plan revisions, approvals or pause. |
| 5.3 LLM-01..06 | Partial | CLI-authenticated with no API key (meets LLM-01's intent), structured staged output, cancellation, context assembly. **Provider is Claude, not Codex.** No provider-neutral adapter. |
| 5.4 MEM-01..06, 10 | Partial | Persistent machine reference, conversation and recent-turn files, SQLite baselines, redaction. No provenance/freshness model per fact, no context bundle UI, no edit/supersede. |
| 5.5 LEARN | Partial (seed) | `optimize` clusters examples into reviewable recipes, and `optimize sage` reviews them. No parameterized, replayable recipe execution. |
| 5.6 KNO | Partial (seed) | Advice and comment capture, Machine.md. No recipe maturity lifecycle or export format. |
| 5.7 EXP (discussion, sandbox) | Partial | Discussion via Claude panes. No sandbox or experiment branches (worktrees are used manually). |
| 5.8 SYS-01..04 (macOS) | **Have** (macOS) | Processes, ancestry, services, listeners, relationships, Docker, storage, logs. **Linux: Missing.** |
| 7 Governance | Partial | Strong read-only posture, allowlisted checks, sandboxed model calls, redaction, and an MCP anti-shell design in flight. No approval records, audit or emergency stop. |
| 8 NFRs | Unmeasured | See below. |

### Milestone view

| Milestone | Status |
|---|---|
| M0 Baseline | Mostly achievable now. This document, the tests and the in-flight YAML work cover inventory. A reference-host benchmark and a decision log are still missing. |
| M1 Controlled terminal | **Not started** (the critical gap) |
| M2 System vertical slice | **Largely done on macOS.** Listener → process → parent → service/logs navigation exists. Evidence and uncertainty labeling is partial. |
| M3 Intelligence-native | Partial: discussion and proposals exist, but there is no broker or editable plan |
| M4 Persistent learning | Early seeds only |
| M5–M7 | Not started |

## 3. Resource footprint (single sample, not a benchmark)

One `ps` sample of the running session today showed 4 dashboard Python processes at about 18–26 MB RSS each (about 80 MB total), with CPU between 0.1% and 7.7% at that instant. The PRD's proposed NFR-01 target is under 75 MiB incremental and under 1% CPU averaged over five minutes. **Status: unknown, probably over on CPU while panels refresh.** This needs a proper five-minute measurement with panels hidden versus visible before anyone treats it as a finding.

## 4. Strengths worth protecting

- **Read-only by default, with model output treated as untrusted.** Allowlisted checks, `--tools ""` sandboxed calls and redaction already reflect PRD §7 thinking.
- **The native shell is preserved.** Lazy Terminal classifies input but never reinterprets valid shell, as PRD 4.2 asks.
- **Evidence-first answers.** The F7 summaries cite evidence IDs, and Lazy distinguishes FINDING from NOTE. This is PRD "truthful state" in practice.
- **Relationship navigation already works** (listener → PID → parent → service), which is the M2 exit gate on macOS.
- **No API key, no daemon, no web server.** This matches the PRD non-goals.

## 5. Constraints and debt that shape the next step

- **Two very large modules** (`lucytop.py`, `lazy_terminal.py`, each about 1,000 lines, dense style) mix layout, process control, UI and agent logic. A controller core will need clean seams.
- **macOS-only collectors.** Many rely on absolute macOS binaries by design, for safety.
- **Each pane is its own process with its own collectors.** There is no shared state service, so collection is duplicated across panes (the PRD flags "data collection duplication" in M0).
- **State is spread** across SQLite files, temporary session folders, tmux options and Markdown. There is no single source of truth per record type.
- **Claude-specific integration everywhere:** CLI flags, prompt formats and the classifier.
- **The F3/F4 Claude panes are unmanaged agents with their own shell.** That is acceptable for discussion and development, but it is exactly the PRD's top risk if those panes are ever used for live changes.

## 6. Facts vs assumptions in this document

- **Confirmed** from the code, a live session or a test run today: module responsibilities, the tmux layout, the allowlisted checks, the SQLite tables, the 94-test baseline, the installed CLIs (Claude Code 2.1.341, codex-cli 0.175.0).
- **Single observation, not verified:** the memory and CPU figures.
- **Not inspected:** Linux behavior (none exists), the provider terms for automated subscription use, Codex App Server capabilities on this version.
