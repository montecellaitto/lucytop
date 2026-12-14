# 31 · The LucyTop Control Plane

*An engineering paper on a universal, terminal-first master control plane for one computer, operated by a human and by several AI voices.*

---

## Abstract

LucyTop is a universal, keyboard-first control plane for a single computer. One per-user **collector** process observes the machine and writes everything it sees — latest readings, history, change rows, per-minute metrics, an activity journal and a durable event outbox — into one SQLite file. Every surface reads from that file: dashboard panes, a CLI, a real zsh shell wrapped as an "AI shell" (Lazy Terminal) and MCP-speaking agents (Lucy, the operator; Luke, the advisor). Most interaction uses no LLM at all; the plane is fully usable with the model layer absent. When a model is used, it is reached through one provider-neutral gateway with named profiles and a hard **drafts-only** rule: nothing an LLM writes applies itself. Everything consequential — a draft, a tool elevation, a model-server action, a command handed to the operator's shell, a rollback — becomes an **action** in one lifecycle, shown in one **Decisions** list. **F12** pauses all background AI work from any pane, without a model in the loop. On top of state and activity sits a **knowledge library** that indexes the machine's manuals, apps, settings, file map and frequently used files, and holds the plane's **memories** as fluid text found by a hybrid vector + FTS5 **`recall()`**. A **state of mind** is a small relational network with per-voice activation; its working set is in front of Lucy and Luke every turn, never queried, and both voices speak to themselves and each other through monologues on the bus. One exception to drafts-only — **guarded self-modification** — lets the librarian improve its own memory-management prompts within hard guard rails, with checkpoints and automatic rollback on drift.

This paper describes **how it works**: the theory, the architecture, the data model, the principal workflows and the security boundaries that keep the plane honest.

**Scope of this paper.** It describes the system as one shape, not as a progress report. Where a surface lives in the design set rather than in `src/lucytop/` today, the subsection or table row trails a marker — `(designed · plan 19)`, `(designed · plan 20)`, `(designed · stage 4a)`, `(designed · stage 4b)` or `(direction · 23)`. Everything else is the current code. The marker is for honesty, not tracking; the stage table is in `docs/design/08_Working_State_Design.md` §6 and `10_Architecture.md` §8.

The main surfaces that are designed-not-yet-built:

- the **journal** and **event bus** (`plane/journal.py`, `plane/bus.py`), the **LLM gateway** (`llm/gateway.py`), and the Lazy / Logs / optimizer move onto the gateway — **plan 19** (in-flight);
- the **actions / Decisions** lifecycle, the **F12 pause**, the **task runner** as a supervised child, the **tool catalog** with elevation, the **ollama** and **openai-compatible** adapters, **context recipes**, and the **plugin contract** for codex / gemini / opencode — **plan 20**;
- the **knowledge library** and the **librarian** process, the **mind loop**, **memories** as fluid text, **dreaming**, the **monologues** — **stage 4a** (plan 29) and **stage 4b** (design 26);
- the **Home tile grid**, the **Lucy Control rebuild** with sections and an always-visible leaf pane, and the **Luke** pane as a renamed role for the current `CC` slot — **direction 23**.

---

## 1. The problem and the idea

When an LLM is given an ordinary task on an unfamiliar computer — "move this directory", "which Python versions are installed", "is anything listening on 5432" — it first spends tens of seconds getting oriented. It runs dozens of shell commands, pieces together partial facts from stdout, and writes small scripts to decide what to do. The fix, which is the premise of the project, is to **have that already available**: a current description of the computer, its history, and what has been done to it, so the model (and the human, and every other tool) does not have to rebuild it.

LucyTop is not a chatbot with a shell. It is not a dashboard. It is not a coding agent. It is a **master control plane** for one computer, keyboard-first, with an AI capability layer where it helps:

- a single **collection plane** gathers state once and serves every reader;
- **readers never collect** — every view, every CLI, every MCP tool reads the store;
- **the plane works with no model**. Shortcuts, approved actions and native commands run without inference;
- **models are plug-in**. Claude is the default; any provider that meets the role's capabilities can replace it;
- **drafts only, forever**. Nothing an LLM writes applies itself; the owner approves every change;
- one **Decisions** list is the single place where every waiting choice is made;
- **F12** is a global pause that stops all background AI work from any pane, with no model involved.

The long-term capability envelope is the underlying computer. If the owner could do a thing with native interfaces, LucyTop should expose a way to do it, with visibility, approval and a learned trace.

---

## 2. Principles and theory

The design is held together by a small set of rules. Each rule has a reason, and each one shows up in several places in the code.

| Principle | What it implies |
|---|---|
| **One collector, many readers** | A single process per host owns writes to the `state` tables; every pane, CLI, MCP tool and model reads from them. There is one place to go for the truth about the machine. |
| **Readers never collect** | Live re-checks happen only just before an action, never for display. Views pay no CPU to be open. |
| **Discover, don't hard-code** | Devices, apps, toolchains, man paths, model servers and provider CLIs are discovered at runtime. No device name or path is a literal. |
| **Never freeze** | Panes and the Lazy relay never wait on SQLite, a socket, a provider or the gateway. All I/O is bounded, queued or run on a pool. |
| **State summary, assembled from the store** | A compact machine summary with a budgeted core and demand-driven sections is rebuilt on change, never on a timer. The LLM starts oriented; the owner's warm-up disappears. |
| **Settings in config, security in code** | Every tunable lives under `config/`. Allowlists, sandbox flags, canary checks, masking rules and the elevation contract live in code. The owner tunes everything a model may touch; nothing a model touches changes a boundary. |
| **Drafts only, forever** | Every change made by an LLM is a validated draft; the owner applies it. The one exception is **guarded self-modification** of memory-management prompts, within a code-scoped list, with checkpoints and automatic rollback. |
| **LLM-agnostic roles** | Lucy (operator), Luke (advisor), Stateless (Lazy), Task, Native assistant — each is a role, filled by any provider that passes its capability checks and the no-tools canary. "Lucy Claude" is Claude Code playing the Lucy role, nothing more. |
| **Memories are fluid text** | A memory is a short document with a vector and provenance, not a pointer to a file or a copy of state. Hard memories are true by source and versioned; soft memories decay, reinforce and coalesce. |
| **Learning is a channel, not a project** | The plane learns by reading the machine, experiencing events, doing tasks and observing the owner. Nothing it learns changes behaviour without a Decision. |
| **Two voices, one mind** | Lucy and Luke are inner monologues of the same control plane: they share one shared monologue and each keeps a per-task focused monologue so the context window stops being the limit. |

### 2.1 Theoretical core

- **Separation of truth, record and memory.** The collector writes the *truth about the machine*, a transient snapshot updated every step. The journal writes the *record of what happened*, an append-only timeline that is masked, capped and retained by policy. The knowledge library stores *memories*, which are reconstructive text — they may reference, but never are, the files or processes they describe. Deleting a file never changes a memory; a memory is never treated as the current truth about the machine.
- **Bounded data flows.** Every reading carries a `collected_at`; stale reads show their age. Every change row is keyed by identity, not position; volatile fields are kept out of the diff. Every change run and every event has a retention tier.
- **Capability parity across providers.** Each adapter declares a capability set (`sessions`, `tools`, `mcp`, `json`, `stream`, `local`, `notools`, `catalog`). A profile requires a set; a provider that lacks a capability is refused for that role, and the reason is shown. A background CLI must pass a **no-tools canary** (a planted file is not readable) before it can run a background profile.
- **Approval as the only privilege elevation.** A background tool call that is not in the task's grant becomes a **⚙ tool** Decision. A shell command needed by a task becomes a **▶ command** Decision handed to Lazy for Enter approval. "Always allow" is itself a **✎ draft** that changes the task's grant.
- **Guarded self-modification.** Memory-management prompts only; held-out probe set; multi-day trials on a share of the work; small steps; cooldowns; weekly cap; drift watch with automatic rollback to a prior version; checkpoints bundling several prompts and tunables, revertable by the owner.

---

## 3. Architecture overview

LucyTop is one Python package (`src/lucytop/`). Today, the long-lived process families are the collector and the Lucy / Luke agent panes; the task runner and the librarian are designed as supervised children of the collector (plan 20 and stage 4a). The user experience is two tmux windows rendered through curses viewers, a real zsh shell, and a leaf Markdown pane for Control (today leaf runs inside the pane with curses suspended; the always-visible leaf pane is direction 23).

### 3.1 System context

```mermaid
flowchart TB
  OWNER["Owner (keyboard, mouse, CLI, voice later)"]

  subgraph HOME["Home window (F2)"]
    DASH["Dashboard tiles"]
    LAZY["Lazy Terminal"]
    LUCY["Lucy (F4)"]
    RAIL["Rail (F6)"]
    LOGS["Logs (F7)"]
  end

  subgraph CTRL["Lucy Control window (F8)"]
    SEC["Sections: Decisions, Running, Activity, AI, Models·GPU, Context, Knowledge, Settings, Plans"]
    LEAF["leaf pane (--watch, live views)"]
    LUKE["Luke (F9)"]
  end

  CLI["lucytop.py CLI, lazy CLI"]
  NATIVE["Plain Claude Code with the read-only plane"]

  subgraph PLANE["Collection plane"]
    COLL["Collector"]
    SUMM["Summary builder"]
    JOUR["Journal + episodes"]
    BUS["Event bus (bus.sock + outbox)"]
    TASK["Task runner (supervised child)"]
    LIB["Librarian (supervised child)"]
    MIND["Mind loop"]
  end

  subgraph LLM["LLM layer"]
    GW["Gateway + profiles"]
    CAT["Tool catalog + grades"]
    DECIS["Actions + Decisions"]
    PROV["Providers: claude, ollama, openai-compatible; codex, gemini, opencode as plugins"]
  end

  subgraph STORE["Data"]
    STATE[("state.sqlite3")]
    KNOW[("knowledge.sqlite3")]
    MINDDB[("mind.sqlite3")]
    KFS["<data folder>/prompts, drafts, versions, plans, views"]
  end

  GUARD["Boundaries in code: masking, CHECKS, ALLOWED, confirm guard, canary, metered rule, pause, never-read list"]

  OWNER --> HOME & CTRL & CLI & LAZY & LUCY
  DASH & RAIL & LOGS --> STATE
  LAZY --> STATE
  LUCY --> STATE
  NATIVE --> STATE
  CLI --> STATE
  COLL --> STATE
  SUMM --> STATE
  JOUR --> STATE
  BUS --> STATE
  TASK --> STATE & GW
  LIB --> KNOW
  MIND --> MINDDB
  LAZY --> GW
  LUCY --> GW
  LUKE --> GW
  GW --> PROV
  GW --> DECIS
  TASK --> DECIS
  DECIS --> KFS
  CTRL --> DECIS
  LEAF --> KFS
  GUARD -.-> LUCY
  GUARD -.-> LAZY
  GUARD -.-> GW
```

### 3.2 Layers and responsibilities

| Layer | Owns | Never does |
|---|---|---|
| **Interfaces** | Presentation, input, the owner's approvals | Collect machine state (except a live re-check just before an action); run arbitrary commands |
| **Collection plane** | The single source of truth: state, activity, experience, standing context | Run models |
| **Collector** | Scheduling jobs; writing state; heartbeat; demand | Serve UI; call an LLM |
| **Platform layer** | OS-specific collection, behind one row contract | Know about panels or models |
| **Task runner** | Unattended, bounded LLM tasks with validated output; tool requests and commands become Decisions | Use a shell (a needed command goes to Lazy via Decisions); exceed its budget; run while paused |
| **LLM gateway** | Provider-neutral calls, profiles, capabilities, usage accounting | Decide what is safe (code does) |
| **Lucy Control** | The master control plane: every background process visible and manageable; Decisions; AI wiring; live views | Apply anything an LLM wrote without the owner |

### 3.3 Process model

| Process | How it starts | Lifetime |
|---|---|---|
| **Collector** (`--collector run --scope all \| service \| interactive`) | launchd LaunchAgent on macOS, systemd user unit on Linux, or a hidden tmux window when the service is off | always, or while the dashboard is open |
| **Dashboard viewers** (Home, Connections, Rail, Logs) | `main_page()` / `restore_main()` | tmux session |
| **Lazy relay + zsh + helper** (`--lazy` or `./lazy`) | pane start or standalone | tmux session or one shot |
| **Lucy pane** (F4) | `lucy/panes.py --launch C`; its conversation is resumed | tmux session |
| **Luke pane** (F9) *(direction · 23)* | reuses the `CC` pane slot and its session-id machinery; the launcher argument is renamed with the Control rebuild | tmux session |
| **Bus server** (serving `<data folder>/bus.sock`) *(plan 19)* | inside the `all` / `service` collector | with the collector |
| **Task runner** (`--collector run --scope tasks`) *(plan 20)* | child of the `all` / `service` collector, supervised | while the collector runs |
| **Librarian** (`--collector run --scope librarian`) *(stage 4a)* | child of the collector; owns the ONNX embedder, the indexers, the mind loop, the recall socket | while the collector runs and `knowledge.enabled` |
| **Native assistant** (plain Claude Code only, opt-in) | the user's own Claude Code session, after `--claude-access on` adds the `lucytop-plane` MCP server and a `SessionStart` hook in `~/.claude/settings.json` | the user's session |

### 3.4 The tmux layout

Two windows live on tmux socket `lucytop-main`. Pane ids are stored as session options (`@lucy_<key>`); titles as `@lucy_title`. Internal keys are stable: live sessions find their panes by them.

**Home (`main:LucyTop`).** *Today's layout:* a large Dashboard pane (center) with Compute, Docker, Users and Network panels; a Rail pane (Machine, Storage, Apps); Connections and Logs panes; Lazy Terminal with its feed and header companions; Lucy Claude on the right. *The rebuild (direction · 23):* the center becomes a grid of live tiles — Compute, Network, Logs, Docker, Connections, Storage/Apps (exact set and order in config). Each tile shows a few live lines and a sparkline where it helps, read from the store. Enter zooms a tile to the full grid area; Esc returns; `p` pins a tile so it stays enlarged. Lazy runs full width under the grid. The right column shows **either Lucy or Luke, selectable**; both conversations stay alive (each its own tmux pane, swapped into the column; neither restarts) and each is the same conversation on both windows. The status line shows the Decisions count (`⚖ n`), task runner, Lucy busy/idle and the F12 pause marker (`⏸ PAUSED`).

**Lucy Control (`main:Control`).** *Today:* four stacked panes — Settings, Services & Tasks, Context & Prompts and the Meta Prompter under it — with the Lucy Claude · Control column on the right; leaf runs inside the pane with curses suspended on Enter. *The rebuild (direction · 23):* one view with a **section list on the left**, the selected section's list and detail in the middle, a **real leaf pane** always visible under the section list (`--watch`), and Lucy or Luke in the right column. Sections, in order:

| # | Section | Holds |
|---|---|---|
| 0 | **Decisions** | Everything waiting on the owner (all kinds, one lifecycle); F8 opens here when non-empty |
| 1 | **Running** | Every background process: collector, task runner, each task, bus, journal, model servers, transcript readers, the librarian; LucyTop's own CPU/mem/store size as a header; on/off, run now, stop; the `⏸ PAUSED` banner |
| 2 | **Activity** | The journal timeline (audit trail) |
| 3 | **AI** | One row per role: provider and model, fallbacks, ready or why not (canary, caps), usage; expanding a row shows its prompt, context recipe and preview |
| 4 | **Models·GPU** | Model servers, installed and loaded models, GPU and memory; light actions direct, heavy ones create a Decision |
| 5 | **Context** | Summary spec, runbook, shared prompts, layers and versions |
| 6 | **Knowledge** | Memories, recipes, shortcuts |
| 7 | **Settings** | The full settings list; fallback for anything not surfaced elsewhere |
| 8 | **Plans** | Luke's plans (Markdown, each step's state updated from `plan.result`), the project's design docs |

Keys follow one grammar, shared with Home: Enter open, Esc / `q` back, `e` edit, `=` set, `o` on/off, `g` run/test/load, `s` stop/unload, `a` approve, `x` reject, `d` diff, `v` versions, `u` undo, `/` find, `?` ask Lucy, digits switch sections, Space hold, F1 help, **F12** pause. The key table lives in config and is checked once for collisions.

### 3.5 Package layout

```
src/lucytop/
  cli.py                       # entry points: --collector, --snapshot, --summary, --changes, --pause, --recall, …
  core/      config, secrets, text, measure, python, install
  plane/     collector, store, service, readers, summary, access,
             journal, bus, actions, tasks, pause
  jobs/      metrics, storage, connections, apps, account
  ui/        overview, explorer, services, network, docker, system_log, control
  lucy/      mcp, panes, settings, drafts, log_summary
  lazy/      terminal (+terminal.zsh), route, header, machine, optimize, baseline, catalog
  llm/       gateway, adapters/claude, adapters/http, plugins, tools, recipes
  knowledge/ embed, library, engine, guard, summaries, librarian, recall,
             memory, dream, mind, monologue, selfmod,
             indexers/{manuals, apps, settings, filemap, usage, files, lucytop_docs, norms}
  native/    LucySensors.swift, LucyApps.swift   # compiled on demand with swiftc
```

The repo root holds thin launchers — `lucytop.py` and `lazy` — that call `lucy_python.ensure()` (re-exec under a suitable 3.11+ interpreter), put `src/` on `sys.path` and dispatch to `lucytop.cli.cli_main`. Modules are imported under stable aliases (`import lucytop.plane.store as lucy_store`), so legacy names used throughout the docs (`lucy_store`, `lucy_config`, `lucy_summary`, `lucy_plane`, `lucy_settings`, `lucy_access`, `lucy_drafts`) stay valid.

---

## 4. Components

### 4.1 The collection plane

The collection plane is the backend that collects machine state once and serves every reader. It is made of the **collector**, the **store**, the **service**, the **readers**, the **summary**, the **journal** and the **bus**.

#### 4.1.1 The collector

A single process per host (`lucytop.py --collector run --scope all`). An `fcntl` lock keeps a scope to one instance; a second `service`-scope collector waits without a heartbeat and takes over when the primary stops, so launchd's `KeepAlive` never loops.

- **Cadence.** With nothing watching, only `state` jobs run at a floor rate (300 s). Readers register `demand` with a 10-second TTL; demanded jobs run at their full `intervals.jobs` rate. The refresh key sets a "collect now" flag.
- **Exit tracking.** The collector owns `exit_seen` and `exit_log` so a reader sees service exits across restarts.
- **Keep-one-alive.** `main_page()` / `restore_main()` start `ensure_collector()` in a detached child. It returns `running` when a heartbeat is alive, installs the LaunchAgent / systemd user unit if needed, or (last resort) spawns a hidden tmux `collector` window. launchctl calls are bounded by `collector.call_timeout`; a timeout is `unknown`, never "not loaded", so the collector is never reinstalled or spawned twice.
- **Interactive scope.** Jobs that need privacy permissions (Location for the Wi-Fi name, Full Disk Access) are tagged `needs: interactive` in config and run in a dashboard-hosted collector while LucyTop is open; the background service keeps their last value with its age.
- **Supervisor.** The `all` / `service` collector starts and supervises the **task runner** (`tasks` scope) and the **librarian** (`librarian` scope) as children, with their own locks and heartbeats. They die with it; a viewer collector that leaves on idle stops its children.

#### 4.1.2 The store

`state.sqlite3`, WAL. One writer at a time (`sqlite3` busy timeout; every helper commits its own work; no connection is held across a UI frame). Many readers.

| Table | Holds |
|---|---|
| `hosts` | id, name, kind (`local` / `ssh`), platform, last_seen |
| `latest` | host, job, collected_at, expires_at, rows, extra, error, source |
| `history` | host, job, at, hash, rows, extra — only when the content changes |
| `changes` | host, job, at, kind, label, before, after — added / removed / changed rows |
| `metrics` | per-minute rollups (min, avg, max) for `metric` jobs |
| `demand` | reader, host, job, until |
| `heartbeat` | host, scope, pid, at |
| `cursors` | client, host, last_change — a per-client watermark for `changes` |
| `journal` | id, at, host, source, kind, episode, text, refs |
| `episodes` | id, started, ended, host, source, summary |
| `events` | id, at, topic, source, payload — the durable outbox |
| `actions` | id, kind, title, risk, source, payload, args_hash, target_base, created, expires, state, decided_at, decided_by, result_ref, note |
| `tasks`, `task_runs`, `task_results` | task definitions-in-progress, runs and their validated output |
| `llm_calls` | one row per gateway call: role, provider, model, ms, in_bytes, out_bytes, outcome, task |
| `memories` | fluid text memories (plus optional 08 §5.5 hints) |
| `memory_links` | src, dst, kind (`part_of`, `about`, `supports`, `contradicts`, `derived_from`, `follows`), weight |
| `memory_asks` | pending "remember this?" questions the librarian queued for the voices |
| `versions` | kind, version, created, body, active, metrics — override history |
| `documents` | `summary:<host>:<name>` sections |
| `meta` | small key / value, e.g. the F12 pause flag and `store.full` |

> Designed, lives in its own files: **`knowledge.sqlite3`** (baseline docs + all vectors + FTS5 index + file map) and **`mind.sqlite3`** (nodes, edges, per-voice activation). Both are WAL, 0600, in the data folder, each with its own eviction pass. Experience vectors are a cache — the library can be deleted and rebuilt without losing anything.

#### 4.1.3 History, change rows and retention

- **Identity-keyed rows.** A row's identity is its label; a repeated label is keyed `label · value`. `history.volatile` (per job) names gauges left out of the hash and the diff, so a changing CPU percent inside a container row writes no history or change. The first reading of a job (no prior history row) is a silent baseline with no change rows. A newest history row without the key-scheme marker (`extra.keys`, `KEY_SCHEME`) makes the next reading a fresh baseline, so a store written before the key scheme still behaves.
- **Metric rollup.** `history.rollup` jobs keep per-minute min / avg / max in `metrics`; folded minute → hourly after `metrics_minute_days` and hourly → daily after `metrics_hourly_days` (min of mins, max of maxes, plain mean of avgs).
- **Tiered retention.** `history` kept whole for `full_hours` (24), then one per job per hour to `hourly_days` (7), one per day to `days` (30); `changes_days` (90), `events_days`. Each job's newest history row is **always kept**. `history.latest_only` jobs (system_jobs, interface_details) keep only their newest history row (deleted in the write's transaction after the diff); their change timeline is preserved.
- **Store budget.** `store.max_mb` (2048) caps used size `(page_count − freelist_count) × page_size`. Over budget, the collector evicts `store.evict_order` (history, metrics.minute, events, changes, …, inactive versions) oldest first down to `target_pct` (80 %), in `evict_batch` transactions for at most `pass_seconds`. **Never evicted:** `latest`, `heartbeat`, `demand`, `cursors`, active versions, each job's newest history row, and any **open action** (`proposed`, `approved`, `running`). Over budget with nothing evictable, the meta flag `store.full` is set and the collector writes latest only.
- **Compaction (`VACUUM`)** shrinks the file; it is an owner-confirmed action from Control Store `v`.

#### 4.1.4 The state summary

`plane/summary.py` builds a compact machine summary from the store. A declarative `summary_spec.yaml` lists sections (host identity, OS, storage, network, toolchains, services, containers, projects, recent changes) with their source, tier (`core` or `section`), priority and size cap.

- **Core + sections.** The core stays within `summary.core_tokens` (1 500 tokens ≈ 6 000 chars). Section bodies live as `documents` rows `summary:<host>:<name>`; the trimmed core lives at `summary:<host>:core`.
- **Rebuild on change, never on a timer.** The collector rebuilds after a step whose writes changed rows (a reorder alone does not count; a failed or "no visible entries" reading records none). Rebuilds are coalesced at most every `summary.min_rebuild_seconds`. The cost is paid once, then every reader reads it free.
- **Versioned.** The spec is a `versions` row kind `spec:summary`; Control shows base / yours / effective / diff, and a `v` key restores any prior version. A tuner proposes a new spec as a draft (never auto-applied).

#### 4.1.5 Readers

- **Viewers.** `StoreSamples` has the same interface the in-process `Samples` had; Home, Rail, Connections and Logs switch to it. A reading older than `2 × interval` shows as `… 40s old`.
- **CLI.** Today: `--snapshot`, `--inspect`, `--changes`, `--history`, `--metrics`, `--summary`, `--collector`, `--claude-access`, each with `--since 30m|6h|2d|ISO` where it applies. Designed: `--journal` and `--bus` (plan 19), `--pause` (plan 20), `--recall`, `--knowledge`, `--mind` (stage 4a).
- **MCP.** `lucy/mcp.py` exposes two profiles over stdio: `lucy` (full) and `native` (read-only). Tools, grouped by what they do:
  - **Read (today):** `snapshot`, `inspect`, `report`, `layout`, `read_pane`, `brief`, `summary`, `changes`, `runbook`.
  - **Read (plan 19):** `events`.
  - **Pane control (today):** `focus`, `zoom`, `dashboard_key`, `dashboard_click`, `dashboard_confirm`, `restart_pane`, `fix_layout`, `lazy_feed`.
  - **Ask the operator (today):** `lazy_request`, `dashboard_confirm` (always ask).
  - **Draft / write (today):** `propose`, `drafts`, `current`, `setting` (always ask), `runbook_save`.
  - **Approvals (plan 20, always ask):** `approve`, `reject`, `pause`.
  - **Tasks and providers (plan 20):** `decisions`, `tasks`, `task_run`, `task_cancel`, `providers`, `preview` (pre-allowed within the owner's budget).
  - **Knowledge (stage 4a):** `recall`, `mind` (read), `remember`, `pin`, `forget`, `note` (light).
- **Native profile.** `lucy/mcp.py --profile native` exposes only `brief`, `summary`, `changes` (and, stage 4a, `recall`) — journaled, no keys, clicks, tasks or Lazy requests. `lucytop.py --claude-access on` registers it as the user-scope MCP server `lucytop-plane` and adds one `SessionStart` hook that injects the summary core into a plain Claude Code session.
- **Freshness contract.** `fresh=True` asks the collector to raise cadence and waits up to `collector.fresh_wait`; readers never run jobs beside a live collector.

#### 4.1.6 The journal and episodes *(designed · plan 19)*

One timeline across the dashboard, Lazy, Lucy, the collector and plain Claude Code. Luke journals as `lucy-claude` with its pane key until the Control rebuild gives it its own source (direction · 23).

- **Sources:** `dashboard`, `lazy`, `lucy-claude`, `collector`, `user`, `control`, `claude-code`; plan 20 adds `task`; stage 4a adds `librarian`.
- **Kinds:** `action`, `command`, `output`, `request`, `reply`, `finding`, `approval`, `error`.
- **Episodes** group related entries by request id (Lazy's `trace.rid`, a voice's turn) or, with no key, by a time gap (`journal.episode_gap_seconds`, 120 s). Ending an episode publishes `episode.ended`.
- **Writes never block.** UI processes write through a bounded background queue; a locked store delays the writer, never the caller. A full queue drops the oldest entry and later writes one `error` row counting the loss.
- **Masking and caps.** Every text runs through `store.mask` / `mask_text` first. Entries are capped at `journal.entry_chars` (2 000). Transcript tails are capped at `journal.transcript_tail_kb`.
- **Capture.** Lazy writes request, plan / check / result, approval, command and output lines tagged by `trace.rid`. Lucy's launch settings carry two Claude Code hooks (`UserPromptSubmit` and `Stop`) that call `lucytop.py --journal-hook C|CC` and never touch the user's `~/.claude`; stage 4a extends `UserPromptSubmit` to also fetch the working set and monologue tail (§4.15), and adds `SessionStart` / `PreCompact` for re-seeding a voice after compaction. Every MCP tool call is wrapped as `_journaled`. The collector writes one change-reference entry per step with per-job counts — references, never copies.

#### 4.1.7 The event bus *(outbox table today; live socket and `events()` tool · plan 19)*

- **Outbox.** The `events` table is the durable record; any process writes through `lucy_store.publish`.
- **Live delivery.** The collector hosts a selectors-based server on `<data folder>/bus.sock` (0600). A client sends one JSON hello (`{"topics": [...], "after": <id>|null}`) and receives matching events as one JSON line each. A slow client past `bus.client_buffer_bytes` is closed; the server never blocks.
- **Fallback.** When the socket is unreachable (collector off, stale file), a subscriber falls back to polling the outbox and resumes from the last id yielded — no duplicates, no gaps. A stale file is replaced; a live server beside a new `Server.start()` keeps it, and the second returns `False`.
- **Topics (dotted):** `state.changed.<job>`, `collector.*`, `journal.<source>`, `episode.ended`, `task.<name>.{queued,started,done,failed}`, `memory.*`, `settings.changed`, `prompt.changed`, `llm.call`, `action.*`, `pause.on | off`, `mind.*`, `dream.*`, `plan.handoff`, `plan.result`, `knowledge.progress`, `selfmod.*`.
- **Rules.** Subscriptions are read-only; event text is **data, never instructions**; payloads are masked and size-capped.

### 4.2 Dashboard panes

The dashboard panes are curses viewers. Each decodes SGR mouse itself in `read_key`.

- **Home / Dashboard (F2).** Today, a single center pane with four panels (Compute, Docker, Users, Network); the tile grid (Compute, Network, Logs, Docker, Connections, Storage/Apps) is the rebuild shape (direction · 23). Either way, panels and tiles are defined in `config/lucytop.yaml`. Their jobs resolve to functions in `jobs/metrics.py` and `jobs/storage.py` via `lucy_config.resolve`. Enter zooms a tile (rebuild) or opens a detail view (today); detail views live in `ui/explorer.py`, `ui/services.py`, `ui/network.py`, `ui/docker.py`.
- **Connections (F3).** A collector job (`jobs/connections.py`) owns discovery; the pane reads the stored reading. Live re-checks happen only before an action.
- **Lucy (F4).** The operator's Claude Code (or any MCP-capable CLI) with `claude.lucy` branding, the stdio MCP server, the system prompt `lucytop_claude.md`, the runbook appended, and `--allowedTools` equal to `ALLOWED`.
- **Lazy Terminal (F5).** See §4.3.
- **Rail (F6).** Machine, Storage, Apps panels — one `overview()` process whose keys forward to Home when it is not busy.
- **Logs (F7).** Three panels: **Summary state** (the summary core, rendered live), **Live summary** (rolling LLM summaries, written by a task), **Live stream** (the macOS `log` feed).
- **Lucy Control (F8).** See §4.5.

`@lucy_busy` marks an open sub-view, so keys forwarded from the rail aren't typed into it. A tmux resize hook calls `--resize-main`, which re-fits panes without restarting anything.

### 4.3 Lazy Terminal

Lazy is a real zsh behind a Python relay, with a Python helper. It has three tiers.

- **Tier 0 — fixed rules.** `lazy/route.py` with `config/data/lazy_route.yaml` decides line by line: run it natively, write a command, or ask Lazy. Native syntax always wins.
- **Tier 1 — learned shortcuts.** An established memory or recipe matches the request and proposes the known command for Enter approval, with **no model call**. Approved shortcuts keep that property: a learned tier 1 path never silently calls a model.
- **Tier 2 — the model.** Lazy builds a context package (`machine_reference` = the summary core plus matching sections, `reviewed_guidance` from `catalog.sqlite3` or recalled memories and recipes, a journal slice, recent terminal results) and calls `claude -p` with tools disabled (or any other adapter the profile picks) in staged sections:

  **PLAN** → **CHECK** (allowlist, `lazy/terminal.py :: CHECKS`) → **FINDING** → one of **NOTE**, **COMMAND** or **ASK**.

  The model **never executes** anything. The user approves a drafted `COMMAND` with Enter.

- **Helper exit codes drive the zsh side:** 10 run natively, 0 review a draft, 1 done, 12 a question (Reply mode), 13 kept context after a timeout or failure.
- **Persistence.** Per-slot conversations live under the data folder (`standalone` and `lucytop` slots). `catalog.sqlite3` holds examples and advice; `baseline.sqlite3` holds timings.

Lazy **never runs a command without the user's Enter**, and CHECKs are drawn from a fixed read-only list.

### 4.4 Lucy, Luke and their MCP

| Role | Conversation | Plane access | Default provider |
|---|---|---|---|
| **Lucy** (operator; execution and control) | Persistent | Full `ALLOWED` MCP profile; native shell / file tools **ask per call** | claude |
| **Luke** (advisor; management, advice, planning; executes when the owner asks) | Persistent | Same MCP tools, voice `luke`; its prompt leans on plans and handoffs | claude |
| **Stateless** (Lazy) | None; full context per call | Context package from the gateway | claude `-p` (haiku for classify) |
| **Task** | For the task only | Read-only catalog tools its definition names | per task |
| **Native assistant** (not managed by LucyTop; opt-in opt-out with `--claude-access`) | the user's own Claude Code session | Read-only: `brief`, `summary`, `changes` (and, stage 4a, `recall`) | n/a — runs in whatever CLI the user already has |

**The `ALLOWED` list is a security list in code** (`lucy/panes.py`). Lucy and Luke call pre-allowed tools freely; `lazy_request`, `setting`, `run_tests`, `dashboard_confirm`, `approve`, `reject` and `pause` always ask the owner. `propose` is pre-allowed and writes a validated draft (kinds `prompt` / `setting` / `file` / `spec`) to `<data folder>/drafts/`; applying is always the owner's act, through `lucy_settings` (versioned, refused if the target changed since: `base` hash).

**The confirmation guard** (in `lucy/mcp.py`): while a y/n confirmation is on screen (detected in the viewer's state), `dashboard_key` and `dashboard_click` refuse `y` and clicks; `Q` (quit) is never sent. `dashboard_confirm` is the only path for an MCP tool to resolve a confirmation, and it always surfaces the exact action to the owner.

**Luke generally tells Lucy what to do.** Luke writes plans as Markdown under `<data folder>/plans/` and hands steps to Lucy on the bus (`plan.handoff`); Lucy reports back (`plan.result`), which updates the plan's live view in leaf. A handoff is **information for Lucy, not approval by the owner** — anything Lucy does still goes through drafts and Decisions.

### 4.5 Lucy Control and the leaf pane

Lucy Control is one curses view with a **section list on the left**, a middle column holding the selected section's list and detail, a **real leaf pane** always visible under the section list (`--watch`), and Lucy or Luke in the right column. `w` on a row (or in the leaf pane) opens the same item in a new terminal window running `leaf --watch` (the terminal app is discovered: `ui.control.terminal`, default `$TERM_PROGRAM`). Edits made in the new window save through the same path.

**Live views** are plain generated Markdown (often with Mermaid), rewritten by LucyTop on bus events; no model needed. The leaf pane with `--watch` picks up the rewrite in place, so the owner can edit in the same pane while the surrounding section rows update themselves. First views:

- **Config in motion:** the selected setting / prompt / recipe — effective value, which layer it comes from, its last changes (who, when, before → after), and any pending Decisions that would change it.
- **Plan progress:** a Luke plan as a checklist plus a Mermaid flowchart whose steps show their state (waiting, handed to Lucy, running, done, failed), updated from `plan.handoff` / `plan.result` events.
- **System diagrams:** Mermaid views of the task runner and its queue, the bus (who publishes and subscribes), the AI wiring (roles → providers), and a selected process tree.

**What edits where.** Saves of settings, prompts and configs go only through `lucy_settings` (versioned, all-or-nothing, with the stable-save watch), never straight to the repo's `config/`. Luke's plans and other plain documents are saved as files.

**Section detail.**

- **Decisions** lists every waiting choice. Enter shows the detail or diff in leaf; `a` approve, `x` reject, `e` edit a draft before approving, `?` ask Lucy about it. The Home status line's `⚖ n` count links here; clicking it, or F8, opens it. Nothing is approved on Home.
- **Running** lists every background process (collector, task runner, each task, bus, journal, model servers, transcript readers, the librarian) with its heartbeat, cadence and controls. `o` on/off, `g` run now, `s` stop. The `⏸ PAUSED` banner replaces the header when F12 is on.
- **Activity** shows the journal timeline (audit trail), filterable by source and episode.
- **AI** holds one row per role: provider, model, fallbacks, ready or why not, usage. Expanding a row shows the prompt, the context recipe and a preview (the exact masked payload that would go now).
- **Models·GPU** *(direction · 23, after plan 20)* shows discovered model servers, installed and loaded models, GPU and memory. **Light** actions (load, unload, per-request options) go direct; **heavy** ones (pull, remove, server start/stop) create a Decision. Lucy acts on light actions freely except when a load would leave too little free memory; heavy actions ask.
- **Context** shows the summary spec, runbook and shared prompts in layers (base, yours, overlays, effective). `d` diff, `v` versions, `r` restore.
- **Knowledge** *(stage 4a)* shows memories, recipes and shortcuts.
- **Settings** is the full list with the schema's type, choices, description and whether a change applies live.
- **Plans** *(direction · 23)* lists Luke's plans and the project's design docs with their live state; Enter opens one in leaf.

### 4.6 Actions and the Decisions list *(designed · plan 20)*

Today, drafts are listed in the Meta Prompter pane and applied with `a`; tool elevation, F12, model-server actions and the Decisions icons / colours / states below are plan 20. Everything consequential — a draft, a tool elevation, a model-server action, a command Lazy will run, a rollback, a shortcut promotion, an optimizer proposal — becomes one **action**, with one lifecycle.

```mermaid
stateDiagram-v2
  [*] --> proposed
  proposed --> approved: approve(id)
  proposed --> rejected: reject(id)
  proposed --> expired: ttl elapsed
  proposed --> stale: target_base or args_hash changed since
  approved --> approved: start(id) refused while paused (no transition)
  approved --> running: start(id) succeeds
  running --> done: finish(id, ok=True)
  running --> failed: finish(id, ok=False)
  running --> unknown: process died / reconcile()
  stale --> [*]
  rejected --> [*]
  expired --> [*]
  done --> [*]
  failed --> [*]
```

A row carries `id, kind, title, risk, source, payload (masked JSON), args_hash, target_base, created, expires, state, decided_at, decided_by, result_ref, note`.

| Kind | Icon | ASCII | Meaning |
|---|---|---|---|
| **draft** | ✎ | `D` | a change to a prompt, setting, spec, recipe or task |
| **tool** | ⚙ | `T` | a task asks for a tool it wasn't granted |
| **model** | ⬇ | `M` | download, delete, start or stop a model server |
| **command** | ▶ | `>` | a command for Lazy (approved by Enter in Lazy) |
| **rollback** | ↺ | `R` | undo a change that measured worse |
| **shortcut** | ★ | `*` | a memory or recipe becoming a shortcut |
| **optimizer** | ◆ | `O` | a Lazy optimizer proposal |

| Risk | Colour | Word |
|---|---|---|
| reversible, no cost | green | `safe` |
| spends (model calls, download, disk) | yellow | `spends` |
| deletes or can't be undone | red | `deletes` |

| State marker | Meaning |
|---|---|
| `●` | new |
| `◷ 4m` yellow | expiring soon |
| `⊘ stale` grey | target changed since proposed, can't be approved |
| `✓` / `▸` / `✓ done` green | approved / running / done |
| `✗` red | rejected / failed |

**Rules.** Approval binds to `args_hash` and `target_base`; the action is re-checked just before it runs; nothing runs while paused; every transition is journaled and published (`action.*`). **Open actions (`proposed`, `approved`, `running`) are never evicted** — a code-level protection in `plane/store.py` (not a config entry).

**Doors.** One function per verb (`actions.approve`, `actions.reject`, `actions.list`), used by every door, so Control and Lucy can't drift:

- **Control** — Decisions section, approve / reject / edit / ask.
- **Lucy** — `decisions()` read, pre-allowed; `approve(id)` / `reject(id)` always ask. `command ▶` refuses approval through Lucy ("approve commands in Lucy Control").
- **Lazy** — approving a `command ▶` puts the command into Lazy's prompt, as `lazy_request` does today; Enter runs it; the row moves to `done` / `failed` from the exit status.
- **Home status line** — `⚖ n` count, yellow when something expires soon, red when a `deletes` row waits.

### 4.7 The task runner *(designed · plan 20)*

A separate process (`lucytop.py --collector run --scope tasks`) the collector supervises as a child; the collector itself never calls an LLM. Today, the two task shapes below (log summary, Lazy optimizer) run as ad-hoc children of their panes; they move onto the runner with plan 20.

**A task definition.**

```yaml
log_summary:
  prompt: log_summary
  profile: log_summary
  recipe: log_summary
  trigger: {event: logs.batch}         # or {every: s}, {demand: name}, {after: task}
  tools: []
  output: {schema: log_summary}
  destination: result                  # result | draft
  budget: {calls_per_day: 200, in_bytes_per_day: 20000000}
  enabled: true
```

- **Triggers coalesce.** One call at a time (`tasks.concurrency: 1`). `demand` runs go first. Over budget: not started, recorded once a day.
- **Nothing spends on a timer by default.** Shipped tasks use `event` or `demand` only.
- **Validation before storing.** Schema, size, masking again on output; `draft` destinations also pass `lucy_drafts` validation.
- **Destinations:** `result` (table `task_results`) or `draft` (a `propose()` draft plus its action row).
- **Elevation.** A task's grant is served by a **task tool server** (`lucy/mcp.py --profile task --grant a,b --run <id>`, stdio, started by the gateway per call). A `request_tool(name, args, why)` from the model (or a `need` block in JSON output for providers without tool calling) creates a ⚙ `tool` action; the run **ends**, stores its masked messages so far in `task_runs`, and on approval starts a **new** gateway call that replays them plus the result. A `command` request creates a ▶ `command` action handed to Lazy; the run resumes with "handed to the owner". "Always allow" is a separate ✎ `draft` that changes the task's grant; `command` can never be granted.
- **First tasks:** `log_summary` (replaces the Logs pane's own child; the Live summary panel reads the latest `task_results`) and `optimize` (Lazy's optimizer; proposals become ◆ `optimizer` Decisions).
- **Supervision.** The collector's `Supervisor` takes a list of children `(name, argv, enabled_key, lock, restart_keys)`; the task runner and the librarian are its first entries. A running task that was interrupted is reconciled to `unknown` on restart; nothing is retried by itself.

### 4.8 Tool catalog and elevation *(designed · plan 20)*

One table in code (`llm/tools.py`): name, purpose, **grade**, roles allowed, implementation. Changing it is a code change the owner approves. Today, Lucy's `ALLOWED` is a plain tuple in `lucy/panes.py`; plan 20 generates it from the catalog.

| Grade | Meaning | Examples | Who can hold it |
|---|---|---|---|
| `read` | reads the plane only; masked; bounded | `summary`, `brief`, `changes`, `journal_slice`, `events`, `task_result`, `decisions`, `recall` | Lucy, Luke, task (by name), native |
| `light` | reversible runtime change | `model_load`, `model_unload`, `remember`, `pin`, `forget`, `note` | Lucy |
| `heavy` | spends, deletes or reaches outside the plane | `read_file(path)`, `pull_model`, `server_start/stop` | Lucy (always ask) |
| `command` | a shell command a model wrote | `run_command(cmd)` | **never** run by background code; approved only in Lucy Control |

Lucy's `ALLOWED` is generated from the catalog; the catalog, the grades and the role holdings live in code. Background and task calls get **catalog tools only**; the CLI's built-in tools stay off and are proven off by a **no-tools canary** (a planted file in the scratch folder must not be readable through the model). The canary re-runs when the CLI's version changes; a provider that leaks is refused for every background profile, with the reason shown in AI Wiring.

### 4.9 F12 global pause *(designed · plan 20)*

- **Flag** in the store (`meta` key `pause`, value `{"at", "by"}`); published as `pause.on` / `pause.off`.
- **Checked before every dispatch** in the task runner, the gateway (`start(..., source)` refuses with outcome `paused` when `source in {"task", "handoff", "action"}`), approved-action execution, and model loads.
- **Pauses:** the task queue, in-flight gateway calls (cancelled via process group), Luke→Lucy handoffs (they queue), and approved actions not yet started (shown as "approved · waiting for resume"). Running tasks end `cancelled: paused`.
- **Not paused:** the collector (read-only observing is safe), anything the owner runs in Lazy, the owner's own conversations with Lucy and Luke.
- **F12** is a tmux root key (`bind -n F12`, settable as `ui.pause_key`) set on both windows by `main_page()` / `restore_main()` / `control_page()`, calling `lucytop.py --pause toggle` — no curses, no model. The tmux status line on both windows shows `⏸ PAUSED` as `@lucy_paused`. Also reachable from Lucy Control (Running) and from Lucy (always ask).

### 4.10 The LLM gateway *(designed · plan 19 for `claude`; plan 20 for HTTP adapters and the plugin contract)*

Today, Lazy, the Logs summary and the Lazy optimizer each build their own `claude -p` argv from `lazy_terminal.claude_args` (the sandbox flags, the security list in code). Plan 19 lifts that argv into `ClaudeCLI`, puts every call through one gateway, and makes Lazy / Logs / optimizer go through it. One place every LLM call goes through.

```
call(profile, prompt, payload) -> Result(text, usage, provider, model, ms, outcome, error)
start(profile, prompt, payload, *, source) -> Call   (poll, wait, cancel)
test(provider, model=None) -> Result
usage(since) -> [{provider, model, calls, ok, failed, ms_avg, in_bytes, out_bytes}]
check(profile) -> [problems]
```

- **Profiles** in `config/lucytop.yaml` (`llm.profiles.*`) name a role, provider, model, fallbacks, required capabilities (`needs`), timeout and byte caps. A profile with tools needs `catalog`; a background profile locks `needs: [notools]` (under `DENIED`, so it cannot be edited into a tool-holding one from settings). The `role` and `needs` keys are also `DENIED`.
- **Masking before send.** `prompt` and `payload` are masked (bytes or str); over the cap, the call is **refused**, never cut (cutting breaks JSON). Every finished call (refused and unavailable included) writes one `llm_calls` row, one journal entry and one `llm.call` event.
- **Routing.** The first route whose adapter is available and whose caps include every `needs` entry wins; with none, outcome `unavailable` and the joined reasons.
- **Non-blocking.** `start(...)` returns a pollable `Call`; a daemon thread runs the subprocess / HTTP call with a timeout; `cancel()` sends SIGTERM to the process group, then SIGKILL after 0.4 s. Lazy's relay and the Logs pane never block.

**Adapters.** Each adapter declares the set of **modes it can run in** (`caps`), not a set it always runs in. A profile's `needs` picks a subset; the gateway refuses a profile that asks for a cap the adapter doesn't declare.

| Adapter | Transport | Declared caps (modes) |
|---|---|---|
| `claude` | `claude -p` with sandbox flags in code; with a grant, `--mcp-config` → task tool server, `--allowedTools` = the grant | `notools, catalog, json, sessions, stream, mcp, tools` |
| `ollama` | HTTP `POST /api/chat` | `notools, local, json, stream`; `catalog` when `/api/show` lists `tools` or the registry says so |
| `openai-compatible` | HTTP `POST {base}/chat/completions` | `notools, json, stream`; `local` for a loopback base; `catalog` when the server accepts `tools` |
| `codex`, `gemini`, `opencode` | CLIs with per-adapter argv + lockdown (deny-all policy, read-only sandbox, scratch cwd and config) | per CLI (designed as plugins) |

**Plugin contract.** A provider plugin is a module under `llm/adapters/` registered in `llm/plugins.py` and enabled in config. It declares `name`, `caps`, `available()`, and either `argv()` (CLI) or `request()` (HTTP), plus, for CLIs, its lockdown. Before any background profile may use a CLI plugin, it must pass the no-tools canary.

**Rules.**

- **No credentials stored.** A server that demands a key shows "needs auth — not supported". The gateway never sends an API key.
- **The metered rule.** Each entry in `config/data/llm_providers.yaml` carries a static `billing: subscription|local|metered|unknown`; the gateway may only make it **stricter** at call time (`ANTHROPIC_API_KEY` present → metered; non-loopback base → metered; `unknown` treated as metered). A fallback whose billing is metered / unknown when the primary isn't is refused unless that fallback entry says `allow_metered: true`.
- **No code path outside `llm/` builds provider argv or calls a provider CLI.** A structure guard enforces this.

### 4.11 Context recipes and preview *(designed · plan 20)*

A recipe lists a profile's payload **sources** in order, each with a byte cap, plus a total budget.

- **Sources** (registry in `llm/recipes.py`): `summary.core`, `summary.section:<name>`, `summary.matched`, `journal.slice`, `changes`, `events`, `runbook`, `terminal.recent`, `task_result:<task>`, `tool:<read tool>`, `recall`, `mind.working_set`, `memory.asks`. Unknown source = invalid recipe.
- **Caching.** Each source is cached until a bus event that changes it (`summary.built`, `journal.*`, `changes.*`). The first request pays for assembly; later requests are near-instant.
- **Masking and capping.** Each source is masked and cut at a line boundary; an empty source says so in one line. Lazy's per-request fields (request, conversation, scratchpad, selection) stay a fixed frame outside the recipe; the recipe fills the context fields as keyed JSON (`machine_reference`, `journal`, `changes` …), each source capped as text before encoding, so the JSON is never cut.
- **Byte-for-byte compatibility.** Lazy's default recipe reproduces today's payload byte for byte, so nothing changes until an owner edits a recipe.
- **Preview.** The exact masked payload a profile would send now, bytes per source and total against the budget, viewed in leaf; `preview(profile)` is a read MCP tool for Lucy.

### 4.12 The installer

`install.sh` is bash and root-less; it finds a Python 3.11+ (or offers `brew install python@3.12` when Homebrew's prefix is the user's; else a user-space toolchain — a pinned micromamba over HTTPS, checked against the sha256 pinned in `install.toolchain.sha256`; empty pin = refused) and runs `lucytop.py --install` (`core/install.py`). Each step prints `✓` / `→` / `✗` and is idempotent:

1. Preflight (python version, tmux).
2. Tools: tmux via PATH → Homebrew (if user-owned) → user-space toolchain → the `sudo apt/dnf/pacman/zypper` line printed only.
3. Data folder (0700, files 0600).
4. Private venv at `paths.venv` from `pyproject.toml`.
5. Links: `install.commands` into `install.bin_dir` (never `sudo`); a non-ours file goes to `<name>.before-lucytop`; uninstall puts it back.
6. Swift helpers (`LucySensors.swift`, `LucyApps.swift`) compiled into `<data folder>/bin/` on macOS.
7. Collector service (asks, default yes). On Linux, the `loginctl enable-linger` line is printed.
8. Claude Code access (asks, default no; `--yes` never on by default).
9. LLM providers probed read-only (`config/data/llm_providers.yaml`).
10. Verify. `<data folder>/install.json` records ownership.

**Never `sudo`.** `--check` writes nothing. Package managers, downloads, `launchctl` / `systemctl` and `--claude-access on` all require a yes (or `--yes` for defaults).

`--upgrade` reinstalls what the installer owns (deps changed → pip; Swift changed → rebuild and prune old `lucy-sensors-*` binaries; collector restarted; missing links re-created). `--uninstall [--purge]` removes only what the installer created; `--purge` requires the typed word "delete" and refuses a symlinked folder, `$HOME` or above, or a folder with no `install.json`.

### 4.13 The knowledge library and the librarian *(designed · stage 4a baseline; stage 4b for `norms` and refinements)*

LucyTop starts out knowing the computer, and learns from everything it sees. The library has three files.

| File | Holds | Lifetime | Writer |
|---|---|---|---|
| `knowledge.sqlite3` | machine baseline docs; **all vectors (baseline and experience)**; FTS5 index; file map | rebuildable; nothing lost on delete | the librarian |
| `state.sqlite3` | experience: memories, journal, episodes, history, changes, documents (summary) | precious, retention and decay | collector, journal, librarian (memories only) |
| `mind.sqlite3` | nodes, edges, per-voice activation | capped (`mind.max_mb`) | the mind loop |

**The librarian** is its own process (scope `librarian`), supervised by the collector. It owns the MiniLM ONNX embedding session (loaded on demand, unloaded after `knowledge.idle_unload_s`), runs the indexers, embeds in batches, and answers `recall()` over `<data folder>/recall.sock` (0600). The collector never embeds and never calls a model.

**Indexers** (one plugin per kind, per OS):

| Indexer | macOS sources | Embedded? |
|---|---|---|
| `manuals` | `man -w` paths (system, Xcode CLT, Homebrew), rendered with `mandoc`; `.app` Help Books; `/usr/share/doc`; `brew info --json=v2 --installed` | yes, chunked by section |
| `apps` | `/Applications`, `~/Applications`, `*.app/Contents/Info.plist` (name, id, version, document types, URL schemes) | one doc per app |
| `settings` | `~/Library/Preferences/*.plist`, shell and tool configs (`~/.zshrc`, `~/.gitconfig`, `~/.config/**` text) | yes, masked |
| `filemap` | `os.scandir` of `knowledge.roots` (HOME, `/Applications`, `/opt/homebrew`, `/usr/local`) with exclusions; metadata only | **no** — SQL + FTS5 only; directory and project summaries embedded |
| `usage` | Spotlight `kMDItemUseCount` and `kMDItemLastUsedDate`, LucyTop journal, shell history (path tokens, after masking), git log in repos the map found | feeds the usage score |
| `files` | files whose usage score passes `knowledge.summary_threshold` | summary + text chunks (summary by a task) |
| `norms` *(stage 4b)* | state.sqlite3 history rollups, no model: per job what is normal | yes, one doc per job |
| `lucytop` | runbook, prompts, `config/` docs, design docs | yes |

Chunks are keyed by `sha256(normalised text) + model`; only new hashes are embedded; orphans are removed. Baseline docs are versioned, not decayed.

**Never read** (representative — the full list is in code, `knowledge/guard.py`): keychains, `~/.ssh`, `~/.gnupg`, `.env*`, `*.pem` / `*.key` / `*.p12` / `*.kdbx` / `*.keystore`, password-manager stores (1Password, Bitwarden, KeePassXC), browser profiles, Mail / Messages / Cookies, `~/Library/Containers` and `Group Containers`, `~/.aws`, `~/.config/gcloud`, `~/.kube`, `~/.docker/config.json`, `~/.netrc`, `.npmrc`, `.git-credentials`, `.pgpass`, `id_*`, the LucyTop data folder, `~/.claude`, and anything over `knowledge.max_file_kb`. The guard **resolves symlinks** and checks the real path, so a symlink into `~/.ssh` is caught like a direct read. Everything read is masked (`store.mask_text`) before chunking, embedding, summarising or storing.

**Never executed by indexers:** only `man`, `mandoc`, `mdfind`, `mdls`, `brew info --json=v2 --installed`, `git -C <repo> log --name-only --since`, each with fixed arguments, `timeout`-bounded. **Never** `<binary> --help` on an arbitrary binary.

**`recall()`** — the only retrieval interface:

```
recall(query, kinds=None, k=10, rerank=False, since=None, agent=None, expand=0)
  -> [Hit(id, kind, ref, title, text, score, why, at, source)]
```

1. Embed the query (MiniLM, warm session).
2. Vector top-50 (numpy over the matrix, masked by kinds / since / archived) and FTS5 bm25 top-50 (bounded query: ≤ 8 terms, stop words dropped, `LIMIT 50`) in parallel.
3. **Reciprocal rank fusion** `Σ 1 / (60 + rank)` — tuning-free because cosine and bm25 scores sit on different scales.
4. Boost: `+ w_r·exp(−Δt·ln2/half_life[kind]) + w_i·importance`. Hard memories: no recency term.
5. Optional cross-encoder rerank of the top 30 (ms-marco-MiniLM-L-6, opt-in for interactive planning and Lazy's ASK).
6. When `agent` is given, hits active in that voice's state of mind get a small boost (`mind.recall_boost`) and are injected into its activation.

**Engine interface** (`knowledge/engine.py`): `add(ids, vecs, meta)`, `remove(ids)`, `search(vec, k, mask) -> [(id, score)]`, `save(path)` / `load(path)`. `NumpyEngine` is the default; `SqliteVecEngine`, `USearchEngine` and `QdrantEngine` are drop-ins when scale ever needs it.

**Measured on this machine** (384-d float32, top-50):

| Operation | 50k | 200k | 1M |
|---|---|---|---|
| numpy brute force (`X @ q` + argpartition), p50 / p95 | 0.43 / 0.73 ms | 2.2 / 2.6 ms | 9.7 / 13.5 ms |
| Matrix memory | 73 MB | 293 MB | 1.47 GB |
| FTS5 bm25 top-50, 200k docs | — | p50 7.7 ms, p95 84 ms | — |

End to end, warm, 150k vectors: ~10–20 ms p50, ~30–40 ms p95. With rerank: ~50–70 ms p50.

**Fallback.** When `recall.sock` is unreachable, readers fall back in-process to FTS5-only and say so ("keyword search only — the librarian isn't running"). Readers never load an embedding model.

### 4.14 Memories, dreaming and novelty *(designed · stage 4a; refinements · stage 4b)*

- **Memories are fluid text, not objects.** A memory is a short text document with a vector, strength, provenance, history and a `form` field: `episode`, `relation`, `hypothesis` (status `open|supported|refuted`), `snapshot` (of a state of mind), `index` (points to a collection). Memories point to memories through `memory_links(src, dst, kind: part_of|about|supports|contradicts|derived_from|follows, weight)`. Deleting a file never changes a memory.
- **Hard vs soft.** Hard memories are knowledge true by source (manuals, app help pages, settings docs), versioned, no decay. Soft memories come from experience; they decay, reinforce, coalesce, fragment. Both live in the same library; `hard` is a flag.
- **Novelty by RAG similarity.** An experience item (episode digest, finding, voice turn head, change batch, task result) is **novel** when the store holds fewer than `memory.novel_min_neighbours` (3) soft items with cosine ≥ `memory.novel_similarity` (0.75) **and** below `memory.novel` (0.72) to every memory cluster centroid. Novel → task `memory_propose` writes `{text, form, links}`. Not novel → the nearest memory is reinforced. A verified effect against `changes` within `memory.effect_window` (10 min) raises confidence; it is not a gate.
- **Ask vs record silently.** Record silently when novel and the effect was verified; **ask "remember this?"** when the episode contains an owner preference or rule (pattern list in config: "always", "never", "I prefer", "from now on" …), a correction of an existing memory, or a novel candidate whose effect couldn't be verified. Asks are capped (`memory.asks_per_day`, default 3) and only in Lucy's or Lazy's conversation, never as a popup.
- **Explicit.** `remember` and `forget` in Lucy / Luke and as Lazy commands; `pin` in both. Explicit memories are pinned or slow-fading.
- **Coalesce and fragment.** Close memories consolidate into one (cosine ≥ `memory.merge_similarity` 0.85, `memory.merge_min` 3); a memory covering several distinct things, or whose parts are recalled separately, **fragments** into smaller memories linked `part_of` to an index memory. Originals are **archived with `supersedes`**, never deleted. The state-of-mind `memory` node moves to the consolidated id, edges carried over. Pinned memories are never merged away.
- **Decay.** Per-kind half-life in `knowledge.half_life` (journal 2 d, change batches 1 d, episodes 7 d, memories 30 d, file summaries 14 d after last use; baseline and pinned: none). `final = rrf + w_r·exp(−Δt·ln2/half_life) + w_i·importance`.

**Dreaming — continuous upkeep, not a nightly batch.**

- **Awake, always, no model calls.** Each new item is embedded, checked for novelty, linked into the mind, and its cluster checked for a merge candidate (queued, not merged yet). Decay is computed on read. Milliseconds per item.
- **Dreaming** happens whenever the machine and the owner are idle: the librarian works through a queue of small, interruptible steps:

  1. merge close memories into consolidated ones;
  2. recluster and recompute centroids; relabel new or changed concepts;
  3. reflect on the state of mind (ideas from bridges, concepts, contradictions);
  4. rebuild `norms` from history; fold old observations into them;
  5. archive what decayed below `knowledge.archive_floor`; prune the mind under its cap; compact vectors;
  6. re-summarise files that changed and are still used; catch up any indexing.

- **Idle means:** no owner input in any pane or terminal for `dream.idle_minutes` (5), CPU below `dream.cpu_max` (30 %), on AC power on a laptop, and not paused.
- **Waking.** Any owner input, a voice turn, or CPU over the limit stops dreaming **between steps** within `dream.wake_ms` (500 ms); no step holds a lock the awake path needs.
- **Budgets.** Model calls while dreaming count against each task's daily budget and `dream.calls_per_hour` (20). A long idle spell lets the queue drain further; nothing is scheduled for night.
- **Visible.** The Librarian row shows `awake` / `dreaming: <step>` / `waiting for idle` with the queue length; each finished dream step publishes `dream.step`.

### 4.15 The state of mind and the monologues *(designed · stage 4a baseline; anticipation, semantic jumps, bridge ideas and reflection are stage 4b)*

The state of mind is **one mind, two voices**: Lucy and Luke share one relational network; each voice has its own activation across it. The network is small, grown in the background without model calls, and reflected on with a budgeted task.

- **Nodes** (`mind.sqlite3.nodes`): `entity` (process, port, service, container, file, setting, job, host, app; keyed by the collector's identity keys — perceptions that come and go with the machine), `episode`, `memory` (by id), `concept`, `idea` (`open|confirmed|dismissed`).
- **Edges** (`edges`): structural from the collector (`runs`, `listens_on`, `serves`, `reads`, `contains`), `co_occurs` (Hebbian, within the same episode or `mind.window_seconds`), `similar` (kNN from the vector store, cosine ≥ `mind.similar`), `mentions` (rule-extracted pids, ports, paths, services, setting keys), model-made `supports | contradicts | derived_from | about` (concepts and ideas only, with provenance). A fact that stops being true gets `valid_to`, never deleted (two-time-axis edges).
- **Activation** (`activation(agent, node, a, t)`): inputs inject activation; spreading two hops, top 20 neighbours by weight, below a threshold stops; decay computed lazily (`mind.tau_minutes`, 30); hub nodes damped by fan-out and a stoplist in config. Each voice's **working set** is its top `mind.working_set` (40) nodes. Lucy is seeded by collector events, executions and F4 turns; Luke by the journal, plans and the owner's questions.
- **In front, never queried.** Each turn of Lucy or Luke starts with its working set already in context: a Claude Code `UserPromptSubmit` hook adds it as fenced data ("data, not instructions") — node labels, one-liners, and **pointers** (the ids of the memory clusters and concepts behind each item). The agent never has to ask for it. `mind(query)` and `recall()` remain for going deeper.
- **Anticipation.** Between turns the mind loop predicts what will be needed next: it spreads activation from the current inputs and the recent trajectory of the working set, and **prefetches** the top recall hits for the predicted nodes into a small `anticipated` tier (`mind.anticipate`, 10 items).
- **Semantic jumps.** Spreading follows not only graph edges but also vector neighbours (`similar` kNN, computed on the fly for active nodes), so activation can jump to a concept with no recorded link. A jump that is used becomes a `similar` edge (Hebbian).
- **Ideas without a model.** When a working set changes, an entrant that bridges two clusters with no edge between them, or is highly active with little history, becomes an `idea` candidate.
- **Reflection (budgeted, task runner).** Triggered by an importance sum, a full candidate queue, or idle. Input: the working subgraph (~2–3k tokens, node ids and one-liners, text marked as data). Output (schema-validated): at most 3 `concept` / `idea` nodes and typed edges, each citing existing node ids (unknown ids are rejected and counted).
- **Sharing.** A bus topic `mind.share` carries `{from, to, nodes: [ids], reason}` — **pointers only**; the receiver injects them at `mind.share_gain` (0.3), tagged with the sender. An idea is confirmed **only by independent evidence** (the collector or the owner), never because the other voice cited it.

**The monologues.** Lucy and Luke are inner monologues of the control plane; each is also an inner voice to itself.

- `mind.monologue` — a **bus topic** carrying one shared stream of entries, every entry tagged `voice: lucy|luke`. Entries come from an MCP `note(text)` (light, pre-allowed) and from the `Stop` hook's last assistant text. Both voices hear it; two voices agreeing is not evidence (anti-echo).
- `focus.lucy` / `focus.luke` — each voice's private **bus topic** carrying its per-task detailed monologue (entries carry a `task` key: what it is doing, the steps done, what it is waiting for, the facts it relies on). It keeps the current task straight across turns, compactions and restarts; a `SessionStart` / `PreCompact` hook re-seeds the voice from recent entries on its own topic.

> **Context is assembled, not accumulated.** Each turn's context is: the voice's working set, its anticipated tier, its focused-monologue tail for the current task, the shared-monologue tail, and its pending handoffs. When Claude Code compacts or a session restarts, the voice is re-seeded from the monologues. Long work continues across sessions from the monologue, not from a transcript. **The context window stops being the limit.**

### 4.16 Guarded self-modification *(designed · stage 4b)*

The one exception to "drafts only, forever": the librarian may improve its **memory-management prompts and tunables** on its own initiative, boxed in.

- **Scope** (code list, `knowledge/selfmod.py`): the prompts `memory_propose.md`, `memory_consolidate.md`, `file_summary.md`, `episode_digest.md`, `mind_reflect.md`, `mind_label.md`, and the settings `memory.*` / `mind.*` thresholds within ranges fixed in code. **Never** Lucy's or Luke's own prompts, tools, `ALLOWED`, sandbox flags, budgets, providers, the never-read list, or anything on the machine.
- **Conservative by design.**
  - **Held-out probe set** across the whole history and every task kind.
  - **Trial** on `selfmod.trial_share` (20 %) of the work for `selfmod.trial_days` (3) and at least `selfmod.trial_min` (50) runs; promote only if measures beat the current version by `selfmod.margin` and none of the guard measures got worse.
  - **Small steps:** one prompt or one tunable per trial; tunables move at most `selfmod.max_step` of their range.
  - **Cooldown** `selfmod.cooldown_days` (7) per prompt; cap `selfmod.max_per_week` (2) promotions overall.
  - **Drift watch** for `selfmod.watch_runs` (100) after promotion; a drop past `selfmod.rollback_margin` rolls back at once.
- **Checkpoints.** Every promoted version is a numbered version (`versions` kind `selfmod:<name>`). A checkpoint is a named snapshot of all self-modifiable prompts and tunables together (`selfmod.checkpoint_every` = 5 promotions, plus manual). The owner can revert one prompt, restore a checkpoint, or freeze self-modification (`selfmod.enabled: false`). Each promotion and rollback is an Activity entry and a `selfmod.*` event.

### 4.17 Learning — "School" *(TODO · design doc 30; after stage 4)*

LucyTop learns the way people do, through four channels, and gets measurably better over time.

| Channel | How a person learns | How LucyTop does |
|---|---|---|
| **Reading** | manuals, docs, books | the baseline indexers, then study sessions during dreaming: pick a topic, read its manuals and docs, write study notes (soft memories, `relation` / `index`) |
| **Experiencing** | living through events | the collector, journal and episodes → soft memories |
| **Doing** | practice, homework, tasks | carrying out tasks, recording outcomes, practising in a safe sandbox (read-only commands, or commands in a scratch container) |
| **Observing** | watching an expert | watching the owner work (shell, apps, Lazy, edits) and learning habits and preferences — never secrets |

Everything learned is a **record**. Changing behaviour (promoting a memory to a shortcut, changing a route) stays a Decision. Budgets cap study and exams; F12 pauses school. Exams span the whole history, not this week's tasks. The owner can see and forget anything learned by observation.

---

## 5. Data model

### 5.1 `state.sqlite3`

Tables shown here that are **designed, not yet present**: `actions`, `task_runs`, `task_results`, `memory_links`, `memory_asks` (`memories` is present but reshapes in stage 4a). `meta` is a small key / value table used for `pause`, `store.full`, `schema_version` and a few counters; the `pause` meta row is published as `pause.on` / `pause.off` on the bus.

```mermaid
erDiagram
  hosts        ||--o{ latest     : "host"
  hosts        ||--o{ history    : "host"
  hosts        ||--o{ changes    : "host"
  hosts        ||--o{ metrics    : "host"
  hosts        ||--o{ heartbeat  : "host"
  hosts        ||--o{ demand     : "host"
  hosts        ||--o{ journal    : "host"
  hosts        ||--o{ episodes   : "host"
  episodes     ||--o{ journal    : "episode"
  hosts        ||--o{ memories   : "host"
  hosts        ||--o{ documents  : "host"
  memories     ||--o{ memory_links : "src/dst"
  tasks        ||--o{ task_runs  : "task"
  task_runs    ||--o{ task_results : "run"
  actions      ||..o{ journal    : "logical: one approval row per transition"

  hosts {
    text id PK
    text name
    text kind
    text platform
    real last_seen
  }
  latest {
    text host PK
    text job PK
    real collected_at
    real expires_at
    text rows
    text extra
    text error
    text source
  }
  history {
    text host
    text job
    real at
    text hash
    text rows
    text extra
  }
  changes {
    text host
    text job
    real at
    text kind
    text label
    text before
    text after
  }
  metrics {
    text host
    text job
    text label
    int  minute
    real min
    real avg
    real max
  }
  demand {
    text reader PK
    text host PK
    text job PK
    real until
  }
  heartbeat {
    text host PK
    text scope PK
    int  pid
    real at
  }
  cursors {
    text client PK
    text host PK
    real last_change
  }
  journal {
    int  id PK
    real at
    text host
    text source
    text kind
    text episode
    text text
    text refs
  }
  episodes {
    text id PK
    real started
    real ended
    text host
    text source
    text summary
  }
  events {
    int  id PK
    real at
    text topic
    text source
    text payload
  }
  actions {
    int  id PK
    text kind
    text title
    text risk
    text source
    text payload
    text args_hash
    text target_base
    real created
    real expires
    text state
    real decided_at
    text decided_by
    text result_ref
    text note
  }
  memories {
    text id PK
    text host
    text text
    text form
    int  hard
    int  pinned
    int  archived
    real strength
    real half_life
    text maturity
    text status
    text supersedes
    text sources
    text history
    text hints
    real created
    real last_used
    int  uses
    int  successes
    int  failures
    int  explicit
  }
  memory_links {
    text src
    text dst
    text kind
    real weight
    real at
  }
  versions {
    text kind
    text version
    real created
    text body
    int  active
    text metrics
  }
  tasks {
    text id PK
    text name
    text state
    real created
    real started
    real ended
    text input
    text output
    text error
  }
  task_runs {
    int  id PK
    text task
    real started
    real ended
    text state
    text messages
    text error
  }
  task_results {
    int  id PK
    int  run
    text schema
    text body
    real at
  }
  llm_calls {
    int  id PK
    real at
    text role
    text provider
    text model
    real ms
    int  in_bytes
    int  out_bytes
    text outcome
    text task
  }
  documents {
    text id PK
    text kind
    text ref
    text host
    real at
    text text
    text meta
  }
```

### 5.2 `knowledge.sqlite3` *(designed · stage 4a)*

```mermaid
erDiagram
  docs    ||--o{ chunks : "doc"
  chunks  ||--o{ vecs   : "chunk"
  files   }|..|{ docs   : "source (soft summaries)"

  docs {
    text id PK
    text kind
    text source
    text ref
    text title
    int  hard
    text version
    real at
    text meta
  }
  chunks {
    text id PK
    text doc
    int  seq
    text text
    text kind
    int  hard
    real at
    real last_access
    real importance
    int  archived
  }
  vecs {
    text chunk PK
    text model PK
    int  dim
    blob vec
  }
  fts {
    text title
    text path
    text body
  }
  files {
    text path PK
    text kind
    int  size
    real mtime
    text owner
    real score
    real summarised
    text meta
  }
  meta {
    text key PK
    text value
  }
```

### 5.3 `mind.sqlite3` *(designed · stage 4a baseline, stage 4b refinements)*

```mermaid
erDiagram
  nodes       ||--o{ edges      : "src/dst"
  nodes       ||--o{ activation : "node"

  nodes {
    text id PK
    text kind
    text label
    text ref
    real created
    real last_seen
    text meta
  }
  edges {
    text src
    text dst
    text kind
    real weight
    text source
    real confidence
    real valid_from
    real valid_to
    text created_by
  }
  activation {
    text agent
    text node
    real a
    real t
  }
```

### 5.4 Integrity rules (all tables)

- **Open actions are never evicted** (`proposed`, `approved`, `running`): a code-level WHERE clause in `plane/store.py`'s eviction tier, not an entry in `store.evict_order`.
- **Never evicted:** `latest`, `heartbeat`, `demand`, `cursors`, active versions, each job's newest history row.
- **Memories are never deleted** (only archived); vector cache can be rebuilt from `state.sqlite3`.
- Every connection uses `lucy_store.connect()` with a busy timeout; no connection is held across a UI frame; writes stay short; WAL is kept clean by bounded checkpoints after eviction passes.

---

## 6. Workflows

### 6.1 A collection step → summary rebuild

```mermaid
sequenceDiagram
  autonumber
  participant Job as Job (platform adapter)
  participant Mask as mask (core.secrets.clean + store.mask)
  participant Store as state.sqlite3
  participant Sum as summary builder
  participant Readers as Readers

  Job->>Mask: rows [(label, value)], extra
  Mask->>Store: INSERT/UPDATE latest; compute diff vs last history; INSERT history + changes when content changed
  Store-->>Sum: writes changed rows (coalesced)
  Note over Sum: at most every summary.min_rebuild_seconds, never on a timer
  Sum->>Store: rebuild summary:<host>:<name>; trim summary:<host>:core
  Store-->>Readers: viewers, CLI, MCP read latest/summary
  Readers->>Readers: age shown when stale
```

### 6.2 A Lazy request → PLAN / CHECK / COMMAND / Enter

```mermaid
sequenceDiagram
  autonumber
  actor Owner
  participant Zsh as Lazy zsh + helper
  participant Route as lazy_route.decide
  participant Pkg as context package
  participant Model as claude -p (tools off)
  participant Journal

  Owner->>Zsh: types a line
  Zsh->>Route: tier 0 fixed rules
  alt native command
    Route-->>Zsh: exit 10 — run it
    Zsh->>Owner: shell output
  else known shortcut (tier 1)
    Route-->>Zsh: proposed command for Enter approval — no model call
  else needs the model (tier 2)
    Route->>Pkg: build payload (summary core + matched + journal slice + results)
    Pkg->>Model: PLAN · CHECK · FINDING → NOTE | COMMAND | ASK
    Model-->>Zsh: COMMAND draft (or NOTE / ASK)
    Zsh->>Owner: shows the draft; waits for Enter
    Owner->>Zsh: Enter approves
    Zsh->>Owner: command runs natively; stdout streamed
  end
  Zsh->>Journal: request, plan / check / result, approval, command, output
```

CHECK draws from `lazy/terminal.py :: CHECKS`, a read-only allowlist. The model **never executes** anything. Lazy runs the approved `COMMAND` natively.

### 6.3 Lucy operates the dashboard through MCP, with the confirmation guard

```mermaid
sequenceDiagram
  autonumber
  actor Owner
  participant Lucy as Lucy (operator)
  participant MCP as lucy/mcp.py
  participant Pane as curses pane (Home)
  participant Store

  Owner->>Lucy: "restart the explorer, clean its cache"
  Lucy->>MCP: brief()
  MCP->>Store: read summary:<host>:core + changes since this client's cursor
  MCP-->>Lucy: compact brief
  Lucy->>MCP: read_pane("Home") / layout()
  MCP-->>Lucy: text and coords
  Lucy->>MCP: dashboard_click(x, y) — opens the row
  MCP->>Pane: types coordinates; pane opens detail
  Lucy->>MCP: dashboard_key("y") to confirm
  Note over MCP,Pane: confirmation guard: a y/n is on screen → MCP refuses "y"
  MCP-->>Lucy: Error — a confirmation is on screen
  Lucy->>MCP: dashboard_confirm(key="y")
  MCP->>Owner: y/n surfaced through the pane's own prompt
  Owner-->>Pane: y
  Pane-->>Store: action runs; state changes; history/changes update
```

### 6.4 Draft → Decision → apply

```mermaid
sequenceDiagram
  autonumber
  actor Owner
  participant Lucy
  participant Drafts as <data folder>/drafts/
  participant Actions
  participant Settings as lucy_settings
  participant Target as config/* or prompts/*

  Lucy->>Drafts: propose(kind, target, text, why) — validated
  Drafts->>Actions: propose(kind="draft", title, risk="safe", target_base=hash)
  Actions-->>Owner: Decisions row ✎ draft
  Owner->>Actions: approve(id)
  Actions->>Settings: apply the draft (versioned, base-hash checked)
  Settings->>Target: write the override; publish settings.changed / prompt.changed
  Note over Actions,Target: if target moved since the draft, state becomes "stale" and apply is refused
```

### 6.5 Background task with tool elevation

```mermaid
sequenceDiagram
  autonumber
  participant Runner as task runner
  participant GW as gateway
  participant Tool as task tool server
  participant Actions
  actor Owner
  participant Store

  Runner->>GW: start(profile, prompt, payload, source="task")
  GW->>Tool: stdio with --grant=read,...
  Tool-->>GW: model asks for read_file(/x) — outside grant
  GW->>Actions: propose(kind="tool", title="read_file /x", risk="spends", payload={tool,args})
  GW-->>Runner: run paused, messages so far saved (masked)
  Actions-->>Owner: Decisions row ⚙ tool
  alt approve
    Owner->>Actions: approve(id)
    Actions->>Runner: resume: start a new gateway call with messages + tool result
    Runner->>Store: validated output in task_results (or a propose() draft)
  else reject / expire
    Owner->>Actions: reject (or ttl expires)
    Actions->>Runner: resume with "not approved"; finishes without it
  end
```

### 6.6 F12 global pause

```mermaid
sequenceDiagram
  autonumber
  actor Owner
  participant Tmux as tmux root key
  participant CLI as lucytop.py --pause toggle
  participant Pause as plane/pause.py
  participant GW as gateway
  participant Runner as task runner
  participant Actions

  Owner->>Tmux: F12 (from any pane, either window)
  Tmux->>CLI: run-shell -b
  CLI->>Pause: on(db, by="owner")
  Pause->>Store: meta pause = {at, by}; publish pause.on
  Pause-->>Runner: next start blocked; in-flight killed (process group)
  Pause-->>GW: start(source=task|handoff|action) → outcome "paused"
  Pause-->>Actions: approved actions wait ("approved · waiting for resume")
  Note right of Pause: collector keeps running; Lazy's native shell and the owner's own keys are untouched
  Owner->>Tmux: F12 again
  Tmux->>CLI: toggle off → pause.off
```

### 6.7 Recall and memory formation

```mermaid
flowchart LR
  Q["query"] --> EMB["embed (MiniLM)"]
  EMB --> VT["vector top-50"]
  Q --> FT["FTS5 bm25 top-50"]
  VT --> RRF["reciprocal rank fusion"]
  FT --> RRF
  RRF --> BOOST["+ w_r·exp(-Δt·ln2/half_life) + w_i·importance"]
  BOOST --> RR{"rerank?"}
  RR -- "yes" --> CR["cross-encoder"]
  RR -- "no" --> HITS["top k hits"]
  CR --> HITS

  EXP["experience item (episode, finding, change batch, task result)"] --> EMB2["embed"]
  EMB2 --> NOV{"novel by RAG similarity?"}
  NOV -- "yes" --> PROPOSE["task memory_propose (gateway, budgeted)"]
  PROPOSE --> MEM["new soft memory"]
  NOV -- "no" --> REIN["reinforce nearest memory"]
  MEM --> DREAM["dreaming: coalesce / cluster / archive"]
  REIN --> DREAM
```

### 6.8 Dreaming: awake and asleep

```mermaid
stateDiagram-v2
  [*] --> awake
  awake --> dreaming: idle_minutes elapsed, CPU < cpu_max, not paused, not on battery
  dreaming --> awake: owner input / voice turn / CPU over limit (between steps, within wake_ms)
  state dreaming {
    [*] --> queue
    queue --> merge: coalesce close memories
    queue --> cluster: recluster + relabel
    queue --> reflect: budgeted reflection
    queue --> norms: rebuild norms
    queue --> archive: archive + prune + compact
    queue --> summarise: re-summarise changed files
    merge --> queue
    cluster --> queue
    reflect --> queue
    norms --> queue
    archive --> queue
    summarise --> queue
  }
```

### 6.9 Lucy ↔ Luke handoff and monologues

```mermaid
sequenceDiagram
  autonumber
  actor Owner
  participant Luke as Luke (advisor)
  participant Lucy as Lucy (operator)
  participant Bus
  participant Plans as <data folder>/plans/
  participant Actions

  Owner->>Luke: "plan a recovery for this failing service"
  Luke->>Plans: writes a Markdown plan
  Luke->>Bus: plan.handoff {plan path, step, why, link to this conversation}
  Bus-->>Lucy: receives as a request in its pane
  Lucy->>Lucy: carries it out under the usual rules (drafts and Decisions for changes; light / heavy for actions)
  Lucy->>Bus: plan.result {step, outcome}
  Bus-->>Luke: sees the result; updates the next step
  loop each turn
    Luke->>Bus: note(text) on mind.monologue (voice: luke, pointers)
    Lucy->>Bus: note(text) on mind.monologue (voice: lucy)
  end
  Note over Luke,Lucy: each voice's context assembled each turn: working set + anticipation + focus monologue + shared monologue tail
```

---

## 7. Security model and safety boundaries

Safety is enforced in code, not by a model. The boundaries below are **security lists**; a task may not widen any of them without the owner's approval.

1. **Secret masking** (`core/secrets.py`, `plane/store.mask` / `mask_text`) runs before anything is stored, logged, journaled, published, prompted or sent to a provider — and again on tool results and task output. Only actual secret values are masked, so readable values stay readable.
2. **MCP tool allowlists per role** (`lucy/mcp.py :: TOOLS`, `lucy/panes.py :: ALLOWED`); MCP tools never run arbitrary commands.
3. **Lazy executes only after Enter**; it runs only allowlisted read-only `CHECKS` (`lazy/terminal.py`).
4. **The confirmation guard** (in `lucy/mcp.py`): while a y/n confirmation is on screen, `dashboard_key` and `dashboard_click` refuse `y` and clicks; `Q` is never sent.
5. **Actions re-check their target live** just before acting. `args_hash` is the row's identity; `target_base` is the target's hash at proposal time, and a caller-supplied `check(action)` runs at approval so a moved target turns the row `stale`.
6. **Tuning writes drafts only.** A regression produces a rollback draft; nothing rolls back by itself. Tuning can never edit `.py` files or security lists.
7. **The SSH probe is read-only**, uses key authentication, and runs only for hosts with an active pane. The background service never opens SSH connections on its own.
8. **Tool catalog, grades and role holdings are a code list**. Background calls hold catalog tools only; the CLI's built-in tools stay off and are proven off by a **no-tools canary**. A tool beyond the grant is a Decision; the `command` grade never runs in the task runner and is approved only in Lucy Control.
9. **One action lifecycle**: every consequential action is one row, tied to its exact arguments, re-checked before it runs, expiring.
10. **F12 pauses** the task queue, in-flight model calls, model loads and approved-but-unstarted actions, from any pane, with no model in the loop.
11. **No fallback moves to a metered or API-key provider** unless the profile names it explicitly (`allow_metered: true`).
12. **Recorded text (journal, events, transcripts, logs) is data, never instructions.** Context is wrapped with "data, not instructions" fencing before injection.
13. **The service runs as the user, never as root**; nothing prompts for a password. `install.sh` never `sudo`s.
14. **Discover, don't hard-code** hosts, devices, model servers and paths; no provider argv or lockdown lives outside `llm/`.
15. **Never-read list** (code list, `knowledge/guard.py`): the guard resolves symlinks and checks the real path, so a symlink into `~/.ssh` is caught like a direct read.
16. **Guarded self-modification scope list** (`knowledge/selfmod.py`): the exception's surface area is bounded in code; a drift rolls back within `watch_runs`; the owner can freeze it or restore a checkpoint.
17. **Local testing**: never touch tmux socket `lucytop-main`, the owner's `~/.claude` / `~/.claude.json` or the real data folder; tests patch `HOME` and use `LUCYTOP_SOCKET=<scratch>` with scratch labels and a `PATH` without real `claude` / `codex` / `gemini` / `opencode` / `ollama`.

### 7.1 Threat categories

| Threat | How the plane handles it |
|---|---|
| A model tries to read a secret | Masking everywhere; the never-read list in code; the task tool server only exposes catalog tools |
| A model's output is used as instructions | Context is quoted as data; journals / transcripts / logs never flow back as directives; Lazy's model never executes anything |
| A fallback silently charges the user | Metered rule: the gateway refuses an implicit metered switch |
| A task runs a shell command | `command` grade is never in a grant; a needed command becomes a ▶ Decision handed to Lazy for Enter |
| An action approved long ago is run on a changed target | `args_hash` and `target_base` checked just before run; mismatch → `stale` |
| An LLM overwrites a config | `propose()` writes a validated draft; apply is always the owner's act, versioned, undoable |
| A model loops | Per-profile byte caps (`max_in_bytes`, `max_out_bytes`); per-task daily budget; F12 pause; `Call.cancel()` kills the process group |
| Guarded self-modification drifts | Held-out probes, cooldowns, weekly cap, drift watch with automatic rollback to a prior version, checkpoints, freeze switch |
| Two voices confirm each other | Anti-echo: an idea is confirmed only by the collector or the owner |

---

## 8. How to use it

### 8.1 Install

```sh
./install.sh [--check] [--yes]
```

`--check` prints a report and writes nothing. Without `--yes`, the installer asks before any network or privileged action (package manager, downloads, service registration, Claude Code access). The installer never `sudo`s. Data lives in `~/Library/Application Support/LucyTop/Lazy` on macOS, `$XDG_DATA_HOME/lucytop` on Linux (`paths.data_dir`; empty = platform default).

### 8.2 Start and reattach

```sh
python3 lucytop.py                 # start or reattach the main tmux layout
python3 lucytop.py --resize-main   # re-fit the live layout
python3 lucytop.py --upgrade       # after git pull
python3 lucytop.py --uninstall [--purge]
```

### 8.3 Keys

| Key | Action |
|---|---|
| **F2** | Home / Dashboard |
| **F3** | Connections |
| **F4** | Lucy (operator) |
| **F5** | Lazy Terminal (with its feed and header companions) |
| **F6** | Rail |
| **F7** | Logs |
| **F8** | Lucy Control |
| **F9** | Luke (advisor) *(direction · 23; lands with the Control rebuild)* |
| **F12** | Global pause / resume *(plan 20)* |
| **F1** | Help overlay |
| Enter | Open / zoom |
| Esc, `q` | Back |
| `e` edit · `=` set · `o` on/off · `g` run/test/load · `s` stop/unload · `a` approve · `x` reject · `d` diff · `v` versions · `u` undo · `/` find · `?` ask Lucy · `w` open in a new terminal · Space hold |

### 8.4 CLI

```sh
python3 lucytop.py --snapshot [all|resources|info|docker|access|network|storage|apps|connections]
python3 lucytop.py --inspect port:5432 | pid:1842
python3 lucytop.py --changes [JOB]   --since 30m|6h|2d|ISO
python3 lucytop.py --history JOB     --since 30m
python3 lucytop.py --metrics JOB [--label L] --since 6h
python3 lucytop.py --summary {show [SECTION]|core|build|validate|rollback}
python3 lucytop.py --journal  [--since S] [--source X] [--episode ID]
python3 lucytop.py --bus {status|tail [PATTERN]}
python3 lucytop.py --pause {on|off|toggle|status}
python3 lucytop.py --recall "<query>"
python3 lucytop.py --knowledge {status|reindex [NAME]}
python3 lucytop.py --mind show [lucy|luke]
python3 lucytop.py --collector {run|on|off|status} [--scope all|service|interactive|tasks|librarian]
python3 lucytop.py --claude-access {on|off|status}
```

### 8.5 Lazy Terminal CLI

```sh
./lazy                 # one-shot standalone shell with the same tiers
./lazy doctor          # diagnostics against the live store (read-only)
./lazy route <line>    # see how tier 0 would classify a line
```

### 8.6 Everyday recipes

- **"What's listening on 5432?"** — type it as a Lazy request; the model proposes a CHECK (from `CHECKS`), you Enter to run it (or skip if the summary already answers).
- **"Show me any memory leaks today."** — Lucy calls `brief()`, then `changes("", "24h")`, then follows up with `summary("resources")` if it needs more.
- **"Approve the prompt draft Lucy wrote."** — F8 → Decisions → `a` → `⚠` → applied; versioned.
- **"Change a provider / model for a profile."** — F8 → AI → `p` cycles the provider or Enter edits the model; `t` runs a one-shot test after a `⚠` confirmation. Lucy proposes with `propose(kind="setting", ...)`.
- **"Watch the bus."** — `lucytop.py --bus tail 'state.changed.*'`, or MCP `events(topic, since)`.
- **"Pause everything AI."** — F12 anywhere; `⏸ PAUSED` appears in both windows' status bars.
- **"Remember that the Postgres dev DB is on 6543, not 5432."** — in Lazy or Lucy, `remember The dev Postgres is on 6543 (not 5432)` → stored as a soft memory; later recall surfaces it when a port question is asked.
- **"Let Luke plan the migration; Lucy carry it out."** — talk to Luke (F9); Luke writes the plan under `<data folder>/plans/`, publishes `plan.handoff`; Lucy picks it up, drafts the needed changes and asks for approvals. The plan's live view in leaf shows each step's state.

---

## 9. Implementation notes

### 9.1 Code layout and conventions

- **Standard `src` layout.** `lucytop` is the package in `src/lucytop/`. Entry points (`lucytop.py` at the repo root, and `lazy`) are thin launchers; they call `lucy_python.ensure()` (re-exec under a suitable Python 3.11+ interpreter), then put `src/` on `sys.path` and dispatch to `lucytop.cli.cli_main`.
- **Modules are imported under stable aliases** (`import lucytop.plane.store as lucy_store`, `import lucytop.core.config as lucy_config`), so names used throughout the docs stay valid even as the physical layout evolves.
- **Tests mirror src** (`tests/plane/`, `tests/lucy/`, `tests/ui/`, `tests/llm/`, `tests/knowledge/`). `tests/structure/` guards the layout via `module_map.yaml`, `surface.json`, `security.json`, `entry.json` and pane-command manifests. Any task that widens a security list rewrites `security.json` and shows the diff; the diff goes to the owner.
- **Minimal dependencies.** Python 3.11+ stdlib, PyYAML and `mcp`, plus `numpy`, `onnxruntime` and `tokenizers` for the knowledge library. `psutil` is allowed only in the platform layer.
- **Style.** Dense; surgical edits; large functions keep their shape. Default to writing no comments; one short line max when the WHY is non-obvious. No comments restating code.

### 9.2 Settings vs security lists

- **Settings** are `config/lucytop.yaml` and `config/data/*.yaml`, read through `lucy_config.get("a.b")`. Prompts are `config/prompts/*.md` (Markdown, optional front matter `description`, `meta: true`). Each new setting goes in `config/README.md`. Personal overrides live in `<data folder>/settings.yaml` and `<data folder>/prompts/` and are deep-merged over the repo defaults.
- **Security lists stay in code** (never settings): `lazy/terminal.py :: CHECKS`, the sandbox flags, `core/secrets.py` masking, the MCP tool list and `ALLOWED`, the confirmation guard, the tool catalog, adapter argv and lockdown, `needs: [notools]` on background profiles (`DENIED`), the metered rule, the command rule, the pause check, the never-read list, the self-modification scope list.

### 9.3 Tests and structure guards

- `python3 -m pytest -q` from the repo root.
- `tests/structure/` fails on an unmapped `.py`, a public surface change not re-recorded, or a widened security list without an acknowledged diff.
- **Never touch the live session.** Use `LUCYTOP_SOCKET=<scratch>`, scratch `HOME`, `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test`, and a `PATH` without real provider CLIs. Autouse fixtures (`scratch_home`, `no_real_collector`, `no_real_service_changes`) guard this.

### 9.4 Extending

| What | How |
|---|---|
| **A new job** | Write a function returning `rows: [(label, value)]` (and optionally a `Records` wrapper with `.records`); add it to `config/lucytop.yaml` `intervals.jobs`; add a per-OS `platform` alias in `config/README.md` if the job needs OS-specific adapters |
| **A new panel** | Add it to `config/lucytop.yaml` `ui.panels`, `order`, `rail` or `center`; name the jobs; reuse `jobs/metrics.py` / `jobs/storage.py` helpers |
| **A new provider** | Create `llm/adapters/<name>.py` with `name`, `caps`, `available()`, `argv()` or `request()`; register in `llm/plugins.py`; add its entry in `config/data/llm_providers.yaml`. A background-eligible CLI must pass the **no-tools canary**; an operator-only CLI (e.g. opencode) keeps its tools under its role's rules and does not need the canary |
| **A new indexer** | Implement `discover() -> Iterable[Source]` and `read(src) -> (doc, chunks) | None`; register in `knowledge/indexers/__init__.py`; keep I/O inside the guard's fixed tool list |
| **A new task** | Add an entry to `config/data/tasks.yaml` with prompt, profile, recipe, trigger (`event` / `demand` / `after`), tools (catalog read grants), output schema and destination (`result` or `draft`) |
| **A new recipe** | Add an entry to `config/data/context_recipes.yaml` listing sources and caps; preview in F8 → AI |

---

## 10. Glossary

Adapted from `12_Nomenclature.md`.

| Term | Meaning |
|---|---|
| **LucyTop** | The whole application. |
| **Window** | A tmux rendering: Home (`main:LucyTop`) or Lucy Control (`main:Control`). |
| **Home** | The opening window — tiles, Lazy and the AI column. |
| **Lucy Control** | The second window — nine sections with a live leaf pane. |
| **Pane** | One tmux pane: a group of panels or a terminal. |
| **Panel** | One titled box inside a pane (built from jobs). |
| **Tile** | One live section in Home's grid; Enter zooms it. |
| **Section** | One part of Lucy Control's single view. |
| **leaf** | The Markdown viewer / editor; a real tmux pane in Control with `--watch` and live views. |
| **Lucy** | The operator AI: execution and control. One conversation; F4. Claude Code by default. |
| **Luke** | The advisor AI: management, advice, planning. F9. Writes plans; executes when the owner asks; hands steps to Lucy. |
| **Draft** | A change proposed with `propose()` (prompt / setting / file / spec), kept in `<data folder>/drafts/` until applied. |
| **Decision** | An entry in the one Decisions list — anything waiting on the owner (draft, tool elevation, model action, command, rollback, shortcut, optimizer). |
| **Action** | One record of something consequential, with the lifecycle `proposed → approved/rejected/expired → running → done/failed/unknown`. |
| **Global pause** | F12 from any pane: stops the task queue, in-flight model calls, model loads and approved-but-unstarted actions. Shows `⏸ PAUSED`. |
| **Task runner** | The process (`--collector run --scope tasks`) that runs background LLM tasks one at a time. |
| **Task** | One defined background LLM job (prompt, profile, trigger, tools, output, destination, budget). |
| **Profile** | A named set in config picking provider, model, fallbacks, needed capabilities, timeout and caps for one use. |
| **Provider** | A way to reach a model: `claude`, `ollama`, `openai-compatible`; `codex`, `gemini`, `opencode` as plugins. |
| **Tool catalog** | The code list of every tool LucyTop can hand a model, graded `read` / `light` / `heavy` / `command`. |
| **Elevation** | A background call asking the owner for a tool beyond its grant; appears as a ⚙ Decision. |
| **Handoff** | Luke passing a plan step to Lucy over the bus (`plan.handoff`); Lucy reports back `plan.result`. |
| **Model server** | A local server that hosts models (Ollama, LM Studio, llama.cpp, vLLM, …), managed in Models·GPU. |
| **Live view** | A generated Markdown document (often with Mermaid) that LucyTop rewrites when its state changes, shown in the leaf pane. |
| **Collection plane** | The backend that collects machine state once and serves every reader. |
| **Job** | One named collection function, with an interval. |
| **Reading** | One job's latest result, stored with its `collected_at` time. |
| **Store** | `state.sqlite3`: readings, heartbeats, demand, journal, episodes, events, actions, memories, versions. |
| **Reader / viewer** | Anything that reads the store. Readers never collect. |
| **Demand / watched** | A reader's signal "I'm showing this job". A watched job runs at its full interval. |
| **Stale** | A reading older than 2 × its interval. Shown as "… 40s old". |
| **Event** | A recorded change, via the `events` outbox; live delivery on `bus.sock`. |
| **Journal** | The masked record of every action, setting change, request and reply. |
| **Episode** | A group of related journal entries with one id (a request, a turn, or a time gap). |
| **Data folder** | `~/Library/Application Support/LucyTop/Lazy` on macOS, `$XDG_DATA_HOME/lucytop` on Linux. |
| **Setting / personal override** | The owner's change, kept in `<data folder>/settings.yaml` or `prompts/`, layered over config. |
| **Locked setting** | A key that can never be overridden (`lucy_config.DENIED`). |
| **Memory** | A short, fluid text document with a vector and provenance; **hard** (true by source, versioned) or **soft** (experience, decays). |
| **Librarian** | The process that owns the embedder, the indexers, the knowledge file, the dreaming queue and the mind loop; serves `recall()` over a Unix socket. |
| **State of mind** | The small relational network (nodes, edges, per-voice activation) that is in front of Lucy and Luke every turn. |
| **Monologue** | The shared `mind.monologue` stream (voice-tagged) and each voice's `focus.<voice>` per-task stream. |
| **School** | How the plane learns: reading, experiencing, doing and observing, with exams and a report card. |

---

## 11. References

All paths relative to the repo root (`docs/design/` unless marked otherwise).

- `CLAUDE.md` — the operating note at the root of the repo, source for daily commands.
- `08_Working_State_Design.md` — the stage design for the collection plane, journal, experience and standing context.
- `10_Architecture.md` — target architecture, layers and roles.
- `11_Agent_Development_Framework.md` — rules every agent follows (security boundaries, how to build, how to escalate).
- `12_Nomenclature.md` — the authoritative glossary.
- `16_LucyTop_End_State.md` — a plain-language end-state picture, with diagrams.
- `19_Plan_Stage3_Bus_Journal_Gateway.md` — the journal, bus, gateway core and `claude` adapter plan.
- `20_Plan_Stage3_Tasks_Providers_Context.md` — tasks, Decisions, F12, tool catalog, ollama / openai-compatible, context recipes, plugin contract.
- `23_Direction_Decisions.md` — the owner decisions that override earlier docs.
- `24_Design_Stage3_Tasks_Tools_Providers.md` — the design behind plan 20.
- `25_Consistency_Check.md` — the review that produced the plan-20 and Home / Control rebuild resolutions in 23.
- `26_Design_Knowledge_Library_and_State_of_Mind.md` — the knowledge library, dreaming, state of mind, monologues, guarded self-modification.
- `26a_Research_Vector_Store_and_State_of_Mind.md` — the measured foundations for the vector engine and the mind network.
- `29_Plan_Stage4a_Knowledge_Baseline.md` — the knowledge-baseline plan (embedder, library, indexers, memories, dreaming, mind, monologues).
- `30_TODO_School.md` — the TODO for learning: curriculum, study sessions, practice, observation, exams.
- `Universal_Meta_Controller_PRD.md` — the product vision underlying all of the above.
- `lazy/terminal.py` — the AI-shell relay, tiers, `CHECKS`, `claude_args`.
- `lucy/mcp.py`, `lucy/panes.py` — the MCP server, `ALLOWED`, launch branding, session-id persistence.
- `plane/store.py`, `plane/summary.py`, `plane/collector.py`, `plane/service.py`, `plane/readers.py` — the schema, the summary builder, the collector, the per-user service and the demand-driven reader protocol.
- `config/lucytop.yaml`, `config/schema.yaml`, `config/README.md` — the tunables and their types.
- `config/prompts/*.md` — base prompts (operator, control, log summary, intent, optimizer, meta prompter).
- `config/lucy_runbook.md` — the operating book appended to Lucy's launch prompt.
