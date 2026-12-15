# 31 · The LucyTop Control Plane

*An engineering paper on a universal, terminal-first master control plane for one computer, operated by a human and by several AI voices.*

> **Superseded in part by 51 / 23 (Dec 14).** Doc 51 (the mind: purpose, principles and architecture) is adopted for Beta 2 and wins over this paper on the mind. What changed: the purpose is cheap emergent intelligence that reacts in real time to machine events (the mind is the intelligence, LLMs are its voices; cloud voices fine for now, all-local and light the direction); the Laws (48) come first, with purpose over lockdown and the `guard` sandbox; the wake packet (with "since your last turn") replaces the fixed per-turn context, and voices grab or query the rest; two numbers (accessibility, confidence) replace strength and maturity; the owner's forget erases (with every derived item that cites it; tombstones without content); validity in time and a calibrated "don't know"; conversations from meaning, time and people, with `chat.rounds` retired and loops caught by meaning; forecasts replace anticipation; outcomes, habits and the getting-smarter score are added; self-tuning is continuous, with no count limits, paced by evidence; `people/` is readable by the voices; Luke is "Luke · plans". Sections below that describe what is built on `main` stay as written, marked where 51 changes them.

**How this relates to the other papers:** 31 is the overview paper. 32 is the grammar of thought, 33 the mathematics of the mind, 45a the parameter evidence, 45b the theory mapping, and 47 the complete account of how the mind works (see 47 for the complete account). Doc 23 wins over all of them, and 43 anchors Beta 2.

---

## Abstract

LucyTop is a universal, keyboard-first control plane for a single computer. One per-user **collector** process observes the machine and writes everything it sees — latest readings, history, change rows, per-minute metrics, an activity journal and a durable event outbox — into one SQLite file. Every surface reads from that file: dashboard panes, a CLI, a real zsh shell wrapped as an "AI shell" (Lazy Terminal) and MCP-speaking agents (Lucy, the operator; Luke, the planner, who leads Lucy's work). Most interaction uses no LLM at all; the plane is fully usable with the model layer absent. When a model is used, it is reached through one provider-neutral gateway with named profiles and a hard **drafts-only** rule: nothing an LLM writes applies itself. Everything consequential — a draft, a tool elevation, a model-server action, a command handed to the operator's shell, a rollback — becomes an **action** in one lifecycle, shown in one **Decisions** list. **F12** pauses all background AI work from any pane, without a model in the loop. On top of state and activity sits a **knowledge library** that indexes the machine's manuals, apps, settings, file map and frequently used files, and holds the plane's **memories** as fluid text found by a hybrid vector + FTS5 **`recall()`**. A **state of mind** is a small relational network with per-voice activation; its working set is in front of Lucy and Luke every turn (from Beta 2 a wake packet replaces it, and the voices grab or query the rest; doc 51), and each voice writes its own stream and acts on the bus (from Beta 2 the librarian joins as a third voice, metacognition, and all three hear all three; §4.20). Drafts-only has a short list of owner-chosen exceptions, each versioned, explained and reversible: **guarded self-modification** lets the librarian improve its own memory-management prompts within hard guard rails, with checkpoints and automatic rollback on drift; **automatic memories** keep small or highly unique items; and from Beta 2 the librarian **self-tunes** one parameter at a time within code ranges.

This paper describes **how it works**: the theory, the architecture, the data model, the principal workflows and the security boundaries that keep the plane honest.

**Scope of this paper.** It describes the system as one shape, not as a progress report. Plans 19, 20 and stage 4a (the knowledge baseline) have all landed, so the collection plane, the bus, the journal, the gateway, the tool catalog, the task runner, the action lifecycle, the F12 pause, the knowledge library, the state of mind and the monologues are **in code today**. Where a surface still lives in the design set rather than `src/lucytop/`, a subsection or table row carries a short trailing marker — `(designed · direction 23)` for the Home / Control rebuild, `(stage 4b)` for the memory refinements (merged since: see Update 2), `(Beta 2)` / `(Beta 3)` for what 43 anchors next, `(later)` for Linux and School. The marker is for honesty, not tracking.

**Update (Dec 14).** Stage 4a is merged to `main` (plan 29 Tasks 1–14, with design 33 §F's invariants I1–I20 as property tests; I21 came with stage 4b), and fragmenting shipped with it. 23 "Beta scope widened" put three more things **in the beta**: design 28 (Home grid, Control sections, Luke, one key grammar), model servers and GPU control (plan 34), and Stage 4b (plan 35). Design 38 (model routing) was accepted the same day with its three rulings: a second embedding space, nomic-embed-text as its model, and per-task LLM tiers. Measured costs are in 37, and the mathematics in 33.

**Update 2 (Dec 14, later).** Stage 4b (plan 35, with design 38 K-a…K-f), plan 34 (model servers and GPU), the novelty gate, the init recipes, the Mind window, automatic memories, per-voice streams with the librarian's readable Bus summaries, and the soak tools are **on `main`**. The invariants are now **I1–I21**: I21 says every self-applied change is versioned and revertible. Doc 43 anchors the next release, **Beta 2**, and its scope is closed. The math for everything below is in 33 (§4.3–§4.4 for the gate and automatic memories, §13.3 for self-modification, §14 for Beta 2 and Beta 3).

- **On `main` (built):**
  - **stage 4b**: maturity promotion (3 uses, then 3 verified successes), rerank on stored vectors (top 30, weight 0.5), the embedder switch, anticipation (10) and semantic jumps (3 nodes, cosine ≥ 0.70), snapshots, `norms`, bridge ideas, reflection and concept labels, hypothesis testing, and **guarded self-modification with checkpoints (on)**;
  - **design 38**: the `fast` space, an optional `long` space on nomic-embed-text (off until a Decision), and the LLM tiers applied in config (`log_summary` haiku, `memory_text` sonnet, `memory_judge` default);
  - the **novelty gate** on background tasks (§4.10b), **automatic memories** for small or highly unique items (§4.14), the **init recipes** (§4.18) and the **Mind window** (§4.19);
  - **Models·GPU** control (plan 34), and the Home grid and Control sections (`ui/home.py`, `ui/sections/`), which Beta 2's usability tracks finish.
- **Beta 2** (43; plans fw2, fw3a/b, 42, 44, 46 Phase A + T10a; designed, not built):
  - **Stacks**: a git-versioned library of pages, sets and fixed truths. The flow is Stacks → mind → memory, through a spaced gist rule.
  - **Initiative** at level 2, "suggest".
  - **The readable mind**: a focus card, attention, three streams (Lucy, Luke, the librarian) that all three hear, and a group chat that works by consensus.
  - **The librarian as metacognition**: self-assessment signals, the owner's need curve, replay trials, continuous self-applied tuning paced by evidence with plain explanations, and **surprise in the gate**.
  - **The mind of doc 51** (owner: "everything in this release"): surprise-gated perception with forecasts, outcomes and the getting-smarter score, habits, everything findable by meaning with the wake packet and a calibrated "don't know", the two numbers with validity, lineage and forget-erase, learned associations, and conversations from meaning, time and people.
- **Beta 3** (plan 46 Phase B): stability that grows with spaced use, a focus core with ignition and hysteresis, homeostatic downscaling of soft edges, structure-mapped analogies, and the Metacognition row.
- **After the beta:** the **local Linux platform layer** (per-OS adapters, systemd user unit, container-tested; design 27), plugins, graph theory for the mind, and **"School"**: learning by reading, doing, experiencing and observing, with exams and a report card (TODO 30).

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
| **Drafts only, forever** | Every change made by an LLM is a validated draft; the owner applies it. The listed exceptions, each versioned, explained and reversible: **guarded self-modification** of memory-management prompts within a code-set scope (§4.16), and **automatic memories** for small or highly unique items, which are knowledge and never actions (§4.14). Beta 2 adds self-applied tunables (§4.16). |
| **LLM-agnostic roles** | Lucy (operator), Luke (planner, leads Lucy's work), Stateless (Lazy), Task, Native assistant — each is a role, filled by any provider that passes its capability checks and the no-tools canary. "Lucy Claude" is Claude Code playing the Lucy role, nothing more. |
| **Memories are fluid text** | A memory is a short document with a vector and provenance, not a pointer to a file or a copy of state. Hard memories are true by source and versioned; soft memories decay, reinforce and coalesce. |
| **Learning is a channel, not a project** | The plane learns by reading the machine, experiencing events, doing tasks and observing the owner. Nothing it learns changes behaviour without a Decision. |
| **Three voices, one mind** | Lucy acts, Luke plans and leads her in the work, and the librarian is metacognition. Each writes its own stream and all three hear all three; acts go on the bus; each voice keeps a per-task focus so the context window stops being the limit. *(Updated Dec 14: was "two voices, one shared monologue", see 23 and §4.20.)* |

### 2.1 Theoretical core

- **Separation of truth, record and memory.** The collector writes the *truth about the machine*, a transient snapshot updated every step. The journal writes the *record of what happened*, an append-only timeline that is masked, capped and retained by policy. The knowledge library stores *memories*, which are reconstructive text — they may reference, but never are, the files or processes they describe. Deleting a file never changes a memory; a memory is never treated as the current truth about the machine.
- **Bounded data flows.** Every reading carries a `collected_at`; stale reads show their age. Every change row is keyed by identity, not position; volatile fields are kept out of the diff. Every change run and every event has a retention tier.
- **Capability parity across providers.** Each adapter declares a capability set (`sessions`, `tools`, `mcp`, `json`, `stream`, `local`, `notools`, `catalog`). A profile requires a set; a provider that lacks a capability is refused for that role, and the reason is shown. A background CLI must pass a **no-tools canary** (a planted file is not readable) before it can run a background profile.
- **Approval as the only privilege elevation.** A background tool call that is not in the task's grant becomes a **⚙ tool** Decision. A shell command needed by a task becomes a **▶ command** Decision handed to Lazy for Enter approval. "Always allow" is itself a **✎ draft** that changes the task's grant.
- **Guarded self-modification.** Memory-management prompts only; held-out probe set; multi-day trials on a share of the work; small steps; drift watch with automatic rollback to a prior version; checkpoints bundling several prompts and tunables, revertable by the owner. *(Updated Dec 14, see 23: from Beta 2 the librarian also self-applies tunables, one at a time, paced by evidence and explained; the cooldowns and weekly cap are removed (23, Dec 14: no count limits); §4.16, §4.20.)*

---

## 3. Architecture overview

LucyTop is one Python package (`src/lucytop/`) and four long-lived process families: the **collector** (with its bus server), the **task runner** and the **librarian** as supervised children of the collector, and the **agent panes** (Lucy, and Lucy Claude · Control which is renamed to Luke with the Control rebuild). The user experience is two tmux windows rendered through curses viewers, a real zsh shell (Lazy Terminal), and a leaf Markdown pane for Control. Today leaf runs inside the Control pane with curses suspended; the always-visible leaf pane is direction 23.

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
| **Lucy Claude · Control** pane (`CC`; renamed to **Luke** on F9 with the Control rebuild, direction 23) | `lucy/panes.py --launch CC`; its own saved session id | tmux session |
| **Bus server** (serving `<data folder>/bus.sock`) | inside the `all` / `service` collector | with the collector |
| **Task runner** (`--collector run --scope tasks`) | child of the `all` / `service` collector, supervised; `Supervisor` restarts it after `tasks.restart_seconds` (doubling to `restart_max_seconds`) | while the collector runs |
| **Librarian** (`--collector run --scope librarian`) | child of the collector; owns the MiniLM ONNX embedder, the indexers, the mind loop, the dreaming queue and `<data folder>/recall.sock` | while the collector runs and `knowledge.enabled` |
| **Native assistant** (plain Claude Code only, opt-in) | the user's own Claude Code session, after `--claude-access on` adds the `lucytop-plane` MCP server and a `SessionStart` hook in `~/.claude/settings.json` | the user's session |

### 3.4 The tmux layout

Two windows live on tmux socket `lucytop-main`. Pane ids are stored as session options (`@lucy_<key>`); titles as `@lucy_title`. Internal keys are stable: live sessions find their panes by them.

**Home (`main:LucyTop`).** *Today's layout:* a large Dashboard pane (center) with Compute, Docker, Users and Network panels; a Rail pane (Machine, Storage, Apps); Connections and Logs panes; Lazy Terminal with its feed and header companions; Lucy Claude on the right. *The rebuild (direction · 23):* the center becomes a grid of live tiles — Compute, Network, Logs, Docker, Connections, Storage/Apps (exact set and order in config). Each tile shows a few live lines and a sparkline where it helps, read from the store. Enter zooms a tile to the full grid area; Esc returns; `p` pins a tile so it stays enlarged. Lazy runs full width under the grid. The right column shows **either Lucy or Luke, selectable**; both conversations stay alive (each its own tmux pane, swapped into the column; neither restarts) and each is the same conversation on both windows. The status line shows the Decisions count (`⚖ n`), task runner, Lucy busy/idle and the F12 pause marker (`⏸ PAUSED`).

**Lucy Control (`main:Control`).** *Today:* four stacked panes — Settings, Services & Tasks (now holds Summary, Store, Claude Code access, Journal, Event bus, Install, Task runner, Pause, AI, Librarian + indexers, Mind and Thoughts rows), Context & Prompts and **Command & Decisions** under it (renamed from Meta Prompter) — with Lucy Claude · Control on the right; leaf runs inside the pane with curses suspended on Enter. *The rebuild (direction · 23):* one view with a **section list on the left**, the selected section's list and detail in the middle, a **real leaf pane** always visible under the section list (`--watch`), and Lucy or Luke in the right column. Sections, in order:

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

Keys follow one grammar, shared with Home: Enter open, Esc / `q` back, `e` edit, `=` set, `o` on/off, `g` run/test/load, `s` stop/unload, `a` approve, `x` reject, `d` diff, `v` versions, `u` undo, `/` find, `?` ask Lucy, digits switch sections, Space hold, F1 help, **F12** pause. The table lives in config and is checked once for collisions. It is **scoped** (`common`, `home`, `control`, `fkeys`) so a key with no meaning in the current scope passes through. A capital letter never equals its lower-case (`A ≠ a`) and **capital letters are reserved for always-allow actions** (e.g. `A` approves without the `⚠` confirm, once). Design 28 §3 holds the full table.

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
  llm/       gateway, adapters/claude, adapters/http, plugins, canary, tools, recipes, chains
  models/    servers, jobs, actions              # local model-server adapters (ollama, openai-compatible), discovery jobs, light/heavy actions (plan 34)
  knowledge/ embed, library, engine, guard, summaries, librarian, recall,
             memory, dream, mind, monologue, grammar, facts,
             indexers/{manuals, apps, settings, filemap, usage, lucytop_docs, base}   # file-summary indexer is beta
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
| `tasks`, `task_results` | every task run lives in `tasks` (its `input` body carries the masked message trail, `calls`, `waiting_action`); validated outputs go in `task_results` keyed by `(task, run)` |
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
- **CLI.** `--snapshot`, `--inspect`, `--changes`, `--history`, `--metrics`, `--summary`, `--journal`, `--bus`, `--pause`, `--collector`, `--claude-access`, `--recall`, `--knowledge`, `--mind`, `--thoughts`, each with `--since 30m|6h|2d|ISO` where it applies.
- **MCP.** `lucy/mcp.py` exposes three profiles over stdio: `lucy` (full), `native` (read-only, for plain Claude Code) and `task` (a task's grant plus `request_tool`). Tools, grouped by what they do:
  - **Read the plane:** `snapshot`, `inspect`, `report`, `layout`, `read_pane`, `brief`, `summary`, `changes`, `events`, `runbook`, `decisions`, `tasks`, `providers`, `preview`.
  - **Pane control:** `focus`, `zoom`, `dashboard_key`, `dashboard_click`, `dashboard_confirm` *(always ask)*, `restart_pane`, `fix_layout`, `lazy_feed`.
  - **Ask the operator:** `lazy_request`.
  - **Draft and write-through-owner:** `propose`, `drafts`, `current`, `setting` *(always ask)*, `runbook_save`.
  - **Approvals *(always ask)*:** `approve(id, expect)`, `reject(id, expect)`, `pause(on)`, `dismiss_ask`. `expect` is the row's title or its `h:` args-hash tag from `decisions()` so the owner's approval prompt shows what is being decided.
  - **Tasks and chains:** `task_run(name)`, `task_cancel(run)`, `task_result`, `chains`, `chain_propose(text, why)` (files a ★ shortcut Decision), `chain_run(name, inputs)`.
  - **Knowledge and voices:** `recall(query, kinds, k, rerank, since, agent, expand)`, `mind`, `facts(pattern)`, `remember`, `pin`, `forget`, `note(voice, text, task)` *(all light)*.
- **Native profile.** `lucy/mcp.py --profile native` exposes only `brief`, `summary`, `changes` and `recall` — journaled, no keys, clicks, tasks or Lazy requests. `lucytop.py --claude-access on` registers it as the user-scope MCP server `lucytop-plane` and adds one `SessionStart` hook that injects the summary core into a plain Claude Code session.
- **Freshness contract.** `fresh=True` asks the collector to raise cadence and waits up to `collector.fresh_wait`; readers never run jobs beside a live collector.

#### 4.1.6 The journal and episodes

One timeline across the dashboard, Lazy, Lucy, Lucy Claude · Control, the collector, tasks, the librarian and plain Claude Code.

- **Sources:** `dashboard`, `lazy`, `lucy-claude` (both voice panes until the rebuild gives Luke its own source), `collector`, `user`, `control`, `claude-code`, `task`, `librarian`. **Kinds:** `action`, `command`, `output`, `request`, `reply`, `finding`, `approval`, `error`.
- **Episodes** group related entries by request id (Lazy's `trace.rid`, a voice's turn) or, with no key, by a time gap (`journal.episode_gap_seconds`, 120 s). A reply with `end` closes the episode and publishes `episode.ended`; the collector's sweep closes quiet ones.
- **Writes never block.** UI processes write through a bounded background queue; a locked store delays the writer, never the caller. A full queue drops the oldest entry and later writes one `error` row counting the loss. Entries are deduped within `dedupe_seconds`. `record_now(db, …)` writes in the caller's transaction for hooks and the collector.
- **Masking and caps.** Every text runs through `store.mask` / `mask_text` first. Entries are capped at `journal.entry_chars`. Transcript tails are capped at `journal.transcript_tail_kb`. Text matching Lazy's `SENSITIVE` is stored as `[sensitive content omitted]`.
- **Capture.** Lazy writes request, plan / check / result, approval, command and output lines tagged by `trace.rid`. Each voice pane's launch settings carry Claude Code hooks (`UserPromptSubmit`, `Stop` and `PostToolUse`) that call `lucytop.py --journal-hook C|CC` and never touch the user's `~/.claude`. `UserPromptSubmit` also fetches the working memory, focus, monologue tail and pending handoffs from the librarian within `knowledge.hook_wait`; `SessionStart` / `PreCompact` re-seed a voice after compaction. `PostToolUse` records native tool calls as actions already decided (§4.6). Every MCP tool call is wrapped as `_journaled`, kind `command` for `ALLOWED` tools else `approval`, keyed by the server's `LUCY_PANE`. The collector writes one `changes: job n` finding per step that changed rows — references, never copies.

#### 4.1.7 The event bus

- **Outbox.** The `events` table is the durable record; any process writes through `lucy_store.publish`.
- **Live delivery.** The `all` / `service` collector hosts a selectors-based server on `<data folder>/bus.sock` (0600; the folder is checked private with `lucy_store.private_dir`). A client sends one JSON hello (`{"topics": [...], "after": <id>|null}`) and receives matching events as one JSON line each. A slow client past `bus.client_buffer_bytes` is closed; the server never blocks.
- **Fallback.** When the socket is unreachable (collector off, stale file), a subscriber falls back to polling the outbox and resumes from the last id yielded — no duplicates, no gaps within retention; a resume older than retention gets one `bus.gap` entry. A stale socket is replaced; a live one is kept (a second `Server.start()` returns False); a non-socket file at that path is refused.
- **AF_UNIX path limit.** When `<data folder>/bus.sock` would overflow the AF_UNIX path limit (104 bytes macOS, 108 Linux), the server binds in a private 0700 folder under the per-user `$TMPDIR` / `$XDG_RUNTIME_DIR` instead (never a shared `/tmp`), writes the chosen path to `<data folder>/bus.sock.path` (0600) for clients, and logs the choice once in `collector.log`.
- **Topics (dotted):** `state.changed.<job>`, `collector.*`, `journal.<source>`, `episode.ended`, `task.<name>.{queued,started,done,failed}`, `memory.*`, `settings.changed`, `prompt.changed`, `llm.call`, `action.*`, `pause.on | off`, `mind.*`, `dream.*`, `plan.handoff`, `plan.result`, `knowledge.progress`, `thought.*`, `selfmod.*` *(stage 4b)*.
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
- **Tier 2 — the model.** Lazy builds a context package through the `lazy_answer` recipe (`machine_reference` = the summary core plus matching sections, `reviewed_guidance` from `catalog.sqlite3` or recalled memories and recipes, a journal slice, recent terminal results, plus `recall` and `memories` fenced as data) and calls the gateway (`lucy_llm.start("lazy_answer")`; the classifier uses `lazy_classify`). The gateway dispatches to `claude -p` with tools disabled by default — or any other adapter the profile picks. In staged sections:

  **PLAN** → **CHECK** (allowlist, `lazy/terminal.py :: CHECKS`) → **FINDING** → one of **NOTE**, **COMMAND** or **ASK**.

  The model **never executes** anything. The user approves a drafted `COMMAND` with Enter.

- **Helper exit codes drive the zsh side:** 10 run natively, 0 review a draft, 1 done, 12 a question (Reply mode), 13 kept context after a timeout or failure.
- **Persistence.** Per-slot conversations live under the data folder (`standalone` and `lucytop` slots). `catalog.sqlite3` holds examples and advice; `baseline.sqlite3` holds timings.

Lazy **never runs a command without the user's Enter**, and CHECKs are drawn from a fixed read-only list.

### 4.4 Lucy, Luke and their MCP

| Role | Conversation | Plane access | Default provider |
|---|---|---|---|
| **Lucy** (operator; execution and control) | Persistent | Full `ALLOWED` MCP profile; native shell / file tools **ask per call** | claude |
| **Luke** (planner; plans and leads Lucy's work; consensus with the owner) *(built · plan 36; pane `CC`, title `Luke · plans` (was `Luke · advises`))* | Persistent | Voice `luke` in `llm/tools.py` is a **strict subset** of Lucy's grant (shared read tools and `note` / `remember` / `pin` / `forget`; many of Lucy's pane-control and action tools are `lucy`-only) | claude |
| **Stateless** (Lazy) | None; full context per call | Context package from the gateway | claude `-p` (haiku for classify) |
| **Task** | For the task only | Read-only catalog tools its definition names | per task |
| **Native assistant** (not managed by LucyTop; opt-in opt-out with `--claude-access`) | the user's own Claude Code session | Read-only: `brief`, `summary`, `changes`, `recall` | n/a — runs in whatever CLI the user already has |

**The `ALLOWED` list is a security list in code.** Lucy's `ALLOWED` is a plain tuple in `lucy/panes.py` that must equal `tools.allowed("lucy")` — a structure-guard test enforces it, so `ALLOWED` is generated from the catalog in practice. Luke's grant is `tools.allowed("luke")`; it is a **strict subset** of Lucy's (plan 36 open question Q2). `lazy_request`, `setting`, `run_tests`, `dashboard_confirm`, `approve`, `reject`, `pause` and `dismiss_ask` always ask the owner. `propose` is pre-allowed and writes a validated draft (kinds `prompt` / `setting` / `file` / `spec`) to `<data folder>/drafts/`; applying is always the owner's act, through `lucy_settings` (versioned, refused if the target changed since: `base` hash).

**The confirmation guard** (in `lucy/mcp.py`): while a y/n confirmation is on screen (detected in the viewer's state), `dashboard_key` and `dashboard_click` refuse `y` and clicks; `Q` (quit) is never sent. `dashboard_confirm` is the only path for an MCP tool to resolve a confirmation, and it always surfaces the exact action to the owner.

**Luke generally tells Lucy what to do.** Luke writes plans as Markdown under `<data folder>/plans/` and hands steps to Lucy on the bus (`plan.handoff`); Lucy reports back (`plan.result`), which updates the plan's live view in leaf. A handoff is **information for Lucy, not approval by the owner** — anything Lucy does still goes through drafts and Decisions. *(Updated Dec 14, see 23: in the conversation with the owner Lucy and Luke work by consensus; Luke leads the work once a plan is agreed or he plans alone, and Lucy may push back. §4.20.)*

### 4.5 Lucy Control and the leaf pane

*Today:* four stacked panes with leaf opened inside the pane (curses suspended, `q` returns), as §3.4 described. *The rebuild (direction 23, plan 36 track R):* Lucy Control becomes one curses view with a **section list on the left**, a middle column holding the selected section's list and detail, a **real leaf pane** always visible under the section list (`--watch`), and Lucy or Luke in the right column. `w` on a row (or in the leaf pane) opens the same item in a new terminal window running `leaf --watch` (the terminal app is discovered: `ui.control.terminal`, default `$TERM_PROGRAM`). Edits made in the new window save through the same path.

**Live views** are plain generated Markdown (often with Mermaid), written by `plane/views.py` under `<data folder>/views/` and rewritten by LucyTop **on bus events, never on a timer** — no model needed. The leaf pane with `--watch` picks up the rewrite in place, so the owner can edit in the same pane while the surrounding section rows update themselves. Direction 23 (Dec 14) rules **Mermaid is rendered in the terminal as box-and-arrow text**, so a live Mermaid flowchart is useful in leaf without any outside viewer. First views:

- **Config in motion:** the selected setting / prompt / recipe — effective value, which layer it comes from, its last changes (who, when, before → after), and any pending Decisions that would change it.
- **Plan progress:** a Luke plan as a checklist plus a Mermaid flowchart whose steps show their state (waiting, handed to Lucy, running, done, failed), updated from `plan.handoff` / `plan.result` events.
- **System diagrams:** Mermaid views of the task runner and its queue, the bus (who publishes and subscribes), the AI wiring (roles → providers), and a selected process tree.

**What edits where.** Saves of settings, prompts and configs go only through `lucy_settings` (versioned, all-or-nothing, with the stable-save watch), never straight to the repo's `config/`. Luke's plans and other plain documents are saved as files.

**Section detail.**

- **Decisions** lists every waiting choice. Enter shows the detail or diff in leaf; `a` approve, `x` reject, `e` edit a draft before approving, `?` ask Lucy about it. The Home status line's `⚖ n` count links here; clicking it, or F8, opens it. Nothing is approved on Home.
- **Running** lists every background process (collector, task runner, each task, bus, journal, model servers, transcript readers, the librarian) with its heartbeat, cadence and controls. `o` on/off, `g` run now, `s` stop. The `⏸ PAUSED` banner replaces the header when F12 is on.
- **Activity** shows the journal timeline (audit trail), filterable by source and episode.
- **AI** holds one row per role: provider, model, fallbacks, ready or why not, usage. Expanding a row shows the prompt, the context recipe and a preview (the exact masked payload that would go now).
- **Models·GPU** *(built · plan 34)* shows discovered model servers, installed and loaded models, GPU and memory. **Light** actions (load, unload, per-request options) go direct; **heavy** ones (pull, remove, server start/stop) create a Decision. Lucy acts on light actions freely except when a load would leave too little free memory; heavy actions ask.
- **Context** shows the summary spec, runbook and shared prompts in layers (base, yours, overlays, effective). `d` diff, `v` versions, `r` restore.
- **Knowledge** *(stage 4a)* shows memories, recipes and shortcuts.
- **Settings** is the full list with the schema's type, choices, description and whether a change applies live.
- **Plans** *(direction · 23)* lists Luke's plans and the project's design docs with their live state; Enter opens one in leaf.

### 4.6 Actions and the Decisions list

Everything consequential — a draft, a tool elevation, a model-server action *(built · plan 34)*, a command Lazy will run, a rollback *(later)*, a shortcut (chain) promotion, an optimizer proposal — is one **action**, with one lifecycle. The pane under Context & Prompts is **Command & Decisions** (the interim renamed Meta Prompter). The section-based rebuild moves it to the top of Lucy Control's sections, direction 23.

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

**Rules.** Approval binds to `args_hash` and `target_base`; the action is re-checked just before it runs; **drafts, optimizer proposals and commands** (source `OWNER`, the owner's own act) are never paused; an **approved tool or model action waits for resume** when F12 is on; every transition is journaled and published (`action.*`). **Open actions (`proposed`, `approved`, `running`) are never evicted** — a code-level protection in `plane/store.py`.

**One function, every door.** `actions.decide(db, id, verb, by)` is the one call: a draft is applied through `lucy_drafts`, `stale` when its target changed; an optimizer proposal applied or withdrawn; a `command` is typed into Lazy without Enter by `lucy_mcp.lazy_put` — never approved through Lucy (`by="lucy-prompt"` is refused); `tool` / `model` can only be approved, and only for the task runner.

**Doors:**

- **Control** — Command & Decisions pane (today) or Decisions section (rebuild). Open rows newest first then recent closed ones: `<state marker> <icon> <kind>  <title>  <risk word>  <age / ◷ expiry>`. Enter shows detail in leaf (a draft's diff; a task request's payload and run output); `a` / `x` run `actions.decide(…, "control")` after a `⚠` confirmation repeating id, kind, title, risk and `h:` tag; `e` edits a draft (`lucy_drafts.revise`); `?` asks Lucy about the row.
- **Lucy** — `decisions()` read, pre-allowed; `approve(id, expect)` / `reject(id, expect)` always ask with `expect` set to the title or `h:` tag. `command ▶` refuses approval through Lucy ("approve commands in Lucy Control").
- **Lazy** — approving a `command ▶` puts the command into Lazy's prompt; Enter runs it; the row moves to `done` / `failed` from the exit status.
- **Home status line** — `⚖ n` count from `core/marks.py` (yellow when something expires soon, red when a `deletes` row waits); one tmux call bounded by `ui.marks_timeout`.
- **Already-decided.** `dashboard_confirm` answers and Lucy's native tool calls (the `PostToolUse` hook) are recorded already decided (`decided_by="lucy-prompt"`), so Decisions' history is complete.

### 4.7 The task runner

A separate process (`lucytop.py --collector run --scope tasks`) the collector supervises as a child; the collector itself never calls an LLM. `alive()` callers that mean "the collector" exclude the `tasks` scope.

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
- **Elevation.** A task's grant is served by a **task tool server** (`lucy/mcp.py --profile task --grant a,b --run <id>`, stdio, started by the gateway per call). A `request_tool(name, args, why)` from the model (or a `need` block in JSON output for providers without tool calling) creates a ⚙ `tool` action; the run **ends**, its masked message trail stays in the `tasks.input` body (`{trigger, messages, waiting_action, calls}`), and on approval the runner queues a **new** gateway call that replays them plus the result. A `command` request creates a ▶ `command` action handed to Lazy; the run resumes with "handed to the owner". "Always allow" is a separate ✎ `draft` that changes the task's grant; `command` can never be granted.
- **First tasks:** `log_summary` (replaces the Logs pane's own child; the Live summary panel reads the latest `task_results`) and `optimize` (Lazy's optimizer; proposals become ◆ `optimizer` Decisions).
- **Supervision.** The collector's `Supervisor` takes a list of children `(name, argv, enabled_key, lock, restart_keys)`; the task runner and the librarian are its first entries. A running task that was interrupted is reconciled to `unknown` on restart; nothing is retried by itself.

### 4.8 Tool catalog and elevation

One table in code (`llm/tools.py`): name, purpose, **grade**, roles allowed, implementation. Changing it is a code change the owner approves. Lucy's `ALLOWED` must equal `tools.allowed("lucy")` — a structure-guard test enforces it.

| Grade | Meaning | Examples | Who can hold it |
|---|---|---|---|
| `read` | reads the plane only; masked; bounded | `summary`, `brief`, `changes`, `journal_slice`, `events`, `task_result`, `decisions`, `recall` | Lucy, Luke, task (by name), native |
| `light` | reversible runtime change | `model_load`, `model_unload`, `remember`, `pin`, `forget`, `note` | Lucy |
| `heavy` | spends, deletes or reaches outside the plane | `read_file(path)`, `pull_model`, `server_start/stop` | Lucy (always ask) |
| `command` | a shell command a model wrote | `run_command(cmd)` | **never** run by background code; approved only in Lucy Control |

Lucy's `ALLOWED` is generated from the catalog; the catalog, the grades and the role holdings live in code. Background and task calls get **catalog tools only**; the CLI's built-in tools stay off and are proven off by a **no-tools canary** (a planted file in the scratch folder must not be readable through the model). The canary re-runs when the CLI's version changes; a provider that leaks is refused for every background profile, with the reason shown in AI Wiring.

### 4.9 F12 global pause

- **Flag** in the store (`meta` key `pause`, value `{"at", "by"}`); published as `pause.on` / `pause.off`.
- **Checked before every dispatch** in the task runner, the gateway (`start(..., source)` refuses with outcome `paused` when `source in {"task", "handoff", "action"}`), approved-action execution, and model loads.
- **Pauses:** the task queue, in-flight gateway calls (cancelled via process group), Luke→Lucy handoffs (they queue), and approved actions not yet started (shown as "approved · waiting for resume"). Running tasks end `cancelled: paused`.
- **Not paused:** the collector (read-only observing is safe), anything the owner runs in Lazy, the owner's own conversations with Lucy and Luke.
- **F12** is a tmux root key (`bind -n F12`, settable as `ui.pause_key`) set on both windows by `main_page()` / `restore_main()` / `control_page()`, calling `lucytop.py --pause toggle` — no curses, no model. The tmux status line on both windows shows `⏸ PAUSED` as `@lucy_paused`. Also reachable from Lucy Control (Running) and from Lucy (always ask).

### 4.10 The LLM gateway

One place every stateless LLM call goes through (`llm/gateway.py`, `lucy_llm`). Lazy's answer and classify, the Logs summary, the optimizer and every task call it through named profiles; the interactive Lucy / Luke panes and `lucy_access` are not stateless calls and stay outside it.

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
| `claude` (`llm/adapters/claude.py`) | `claude -p` with sandbox flags in code (`ClaudeCLI.argv`); with a grant, `--mcp-config` → task tool server, `--allowedTools` = the grant plus `request_tool` | `notools, catalog, json, sessions, stream, mcp, tools` |
| `ollama` (`llm/adapters/http.py`) | HTTP `POST /api/chat` via `http.client`, no credentials; 401/403 → unavailable "needs auth — not supported"; `cancel()` closes the socket | `notools, local, json, stream`; `catalog` when `/api/show` lists `tools` or the registry says so |
| `openai-compatible` | HTTP `POST {base}/chat/completions` | `notools, json, stream`; `local` for a loopback base; `catalog` when the server accepts `tools` |
| `codex`, `gemini`, `opencode` plugins (`llm/plugins.py`) | `CLIPlugin` registered and listed in `llm.plugins`; private scratch; `notools` only after its no-tools canary (`llm/canary.py`, store meta `canary.<id>`) has passed | per plugin |

**Plugin contract.** A CLI plugin (`CLIPlugin` in `llm/plugins.py`) declares `name`, `caps`, `available()` and `argv()`, plus its lockdown (deny-all policy, read-only sandbox, scratch cwd and config). Before any background profile may use it, `llm/canary.py` plants a file in the scratch folder; the model must not be able to read it. The canary result is cached in store meta (`canary.<id>`) and re-run when the CLI's version changes; a provider that leaks is refused for every background profile and the reason is shown in Control's AI view.

**Rules.**

- **No credentials stored.** A server that demands a key shows "needs auth — not supported". The gateway never sends an API key.
- **The metered rule.** Each entry in `config/data/llm_providers.yaml` carries a static `billing: subscription|local|metered|unknown`; the gateway may only make it **stricter** at call time (`ANTHROPIC_API_KEY` present → metered; non-loopback base → metered; `unknown` treated as metered). A fallback whose billing is metered / unknown when the primary isn't is refused unless that fallback entry says `allow_metered: true`.
- **No code path outside `llm/` builds provider argv or calls a provider CLI.** A structure guard enforces this.

### 4.11 Context recipes and preview

A recipe lists a profile's payload **sources** in order, each with a byte cap, plus a total budget.

- **Sources** (registry in `llm/recipes.py`): `summary.core`, `summary.section:<name>`, `summary.matched`, `journal.slice`, `changes`, `events`, `runbook`, `terminal.recent`, `task_result:<task>`, `tool:<read tool>`, `recall`, `mind.working_set`, `memory.asks`. Unknown source = invalid recipe.
- **Caching.** Each source is cached until a bus event that changes it (`summary.built`, `journal.*`, `changes.*`). The first request pays for assembly; later requests are near-instant.
- **Masking and capping.** Each source is masked and cut at a line boundary; an empty source says so in one line. Lazy's per-request fields (request, conversation, scratchpad, selection) stay a fixed frame outside the recipe; the recipe fills the context fields as keyed JSON (`machine_reference`, `journal`, `changes` …), each source capped as text before encoding, so the JSON is never cut.
- **Byte-for-byte compatibility.** Lazy's default recipe reproduces today's payload byte for byte, so nothing changes until an owner edits a recipe.
- **Preview.** The exact masked payload a profile would send now, bytes per source and total against the budget, viewed in leaf; `preview(profile)` is a read MCP tool for Lucy.

### 4.10a Model routing *(design 38 · built)*

Measurements in design 37 § 3.6 show that no single model fits every task, so the plane routes calls by what the task needs.

- **Embedding spaces.** Each kind of chunk lives in **one index with one fixed model**, and cosines are never compared across spaces. The `fast` space (MiniLM ONNX on the CPU, 384-d, ~119 chunks/s at 256 tokens, ~4 ms a query) holds everything today and holds memories for good. An optional `long` space (nomic-embed-text through ollama on the GPU, 768-d, up to 1024 tokens) takes manuals and long docs once a `model ⬇` Decision enables it, and runs idle-only and GPU-gated. Thresholds move under `memory.thresholds.<space>` and `mind.thresholds.<space>`. Recall fuses the spaces by rank (RRF), so no score calibration is needed.
- **LLM tiers per task.** Profiles pick the model that matches the task's difficulty and cost, and the ruled tiers are applied in config: `log_summary` on haiku, `memory_text` (file summaries, memory text, fragments, labels) on sonnet with a local ollama fallback that is never metered, and `memory_judge` (coalesce, reflection, self-modification proposals) on the default model with the same fallback. Interactive turns (Lucy / Luke) keep the default model. The gateway's metered rule (§4.10) is unchanged — routing picks tiers, not billing classes.
- **How the choice shows.** The AI section of Lucy Control shows the profile → provider / model → fallbacks → ready / why not; `preview(profile)` shows what would go now. Tuning a tier is a `=` edit in Settings (Lucy's door is `propose(kind="setting", ...)`); the role and the needs stay locked.

### 4.10b The local embedding gate *(built · plan 35 correction 10; 23 Dec 14)*

The cheapest LLM call is the one that never happens. A background task whose entry in `config/data/tasks.yaml` has a `gate` mapping embeds its input **locally** in the `fast` space before its model call, and compares it with the inputs it last handled. If nothing is new enough, the call is skipped, the previous result stands, the journal says "unchanged", and `llm_calls` gets outcome `skipped: not novel`, which costs no budget.

- **The test** (33 §4.3). An item is old when its cosine to one of the task's recent inputs reaches `tasks.gate.similar` (0.95). One item is skipped when it is old; a batch is skipped when under `tasks.gate.min_new` (0.1) of its items are new. Each task keeps a ring of its last `tasks.gate.window` (64) input vectors, added only when a run ends done. A task whose gate names a subject (a file path, an item or cluster id) keeps a small ring per subject instead, so a file is compared only with its own earlier versions.
- **Fail-open.** With the librarian absent, slower than `tasks.gate.wait` (1 s), or keyword-only, the call runs as before. The gate never applies to Lucy's, Luke's or Lazy's answers to the owner, and its thresholds are the owner's (`tasks.*` is outside self-modification).
- **Not built.** The local-first nearest-neighbour vote for Lazy's classify, named in 23, has no code yet.
- **Beta 2** (46 T10a). Surprise also passes the gate: a value outside its `norm:<job>` p10–p90, or a changed identity field, so "the same line, a different port" is not skipped. There will be a cap of 10 consecutive skips and at least one real call a day.

### 4.10c Performance and budgets *(design 37)*

Design 37 pins what the plane costs on this M4 Pro with the shipped pinned models, and the beta is measured against it.

- **Recall** (§4.13): p50 ~10–20 ms warm at 150k vectors; p95 ~30–40 ms; with cross-encoder rerank (later; the built rerank uses stored vectors and costs microseconds) ~50–70 ms p50.
- **Embedder throughput:** MiniLM ONNX CPU at 2 threads reaches ~597 chunks/s at 64 tokens, ~119 at 256, ~47 at 512 (its position cap). ollama nomic-embed-text (GPU, 768-d) reaches ~138 at 64, ~64 at 256, ~34 at 512, ~16 at 1024. A query embeds in ~3–4 ms warm (MiniLM) or ~11 ms (nomic).
- **Caches win 5×.** Context recipes are cached per source until a bus event invalidates them; a warm Lucy turn pays for one recipe assembly and reuses it across sibling calls. The log summary and the optimizer batch per `logs.batch`.
- **Known risks** that design 37 records explicitly: `log_summary` can exhaust its daily budget inside ~100 min when `logs.batch` fires hot; the vector snapshot is rewritten whole on save (cheap at 150k, worth watching at 1M); the knowledge file cap (`knowledge.max_mb`) and the display cap aren't the same value.
- **How to read a profile's cost.** Lucy Control's AI section shows `llm_calls.usage(since)` per provider and model: calls, ok / failed, average ms, bytes in / out. A run's own cost is on its row in Running.

### 4.11a Tool chains

Declarative YAML programs that run on the task runner with **no model call**. A chain is a sequence of steps (`tool`, `if`, `for_each`, `while`, `set`, `stop`) with `${var}` templates and a hand-written condition parser (never `eval`). Each step calls a tool through `tools.dispatch`, masked and capped; a step above the role's direct grades becomes a Decision and the run waits.

- **Where they live.** Format in `config/data/schemas/chains.yaml`, caps `chains.*`, module `llm/chains.py`.
- **Proposing one.** Lucy's `chain_propose(text, why)` files a ★ `shortcut` Decision; approving it stores the chain as document `chain:<name>` (versioned).
- **Running one.** `chain_run(name, inputs)` queues it as a run `chain:<name>` through the task runner; `chains()` lists them with their last runs.
- **Grammar-guarded steps.** `chains.act(step, Γ)` lets a tool step under a grammar guard run only when every guard statement `may_act` (see §4.15a). This is how an approved shortcut stays safe: the plane re-asserts the facts it was approved against just before running the step.

Tool chains are how the plane fulfils the "**approved shortcuts run with no model call**" hard goal (direction 23 §9.5).

### 4.11b Model servers and GPU *(baseline built · plan 34 track M; section UI is track R)*

Local model servers (Ollama, LM Studio, llama.cpp, vLLM, any `/v1`-speaking server) are a controllable surface, discovered and acted on through `src/lucytop/models/`.

- **Adapters** (`models/servers.py`): one full `Ollama` adapter and one generic `OpenAICompat` adapter. A server's **capabilities come from its own replies** (its `/api/tags`, `/api/show`, `/v1/models`), never from its port or name — `CAPS` ∈ {`list`, `loaded`, `load`, `unload`, `opts`, `pull`, `remove`}. Every reply, name and error is masked; every request goes through `llm/adapters/http.py` (`models.probe_timeout` for reads, `models.action_timeout` for acts; pulls are bounded in total by `models.pull_seconds`).
- **Discovery** (`models/jobs.py`): the collector state jobs `model_servers` and `model_list` probe the HTTP bases of `config/data/llm_providers.yaml`, `models.extra_ports` on loopback, and the listening ports of processes whose name matches `models.process_names` in the stored connections reading. Each candidate is identified from its replies on its own thread, bounded by `models.probe_timeout` and all together by `models.discover_seconds`. A server that does not answer is a "down" row, never a job error.
- **GPU**: the existing `jobs/metrics.gpu` (ioreg `IOAccelerator`, no root) is extended. `powermetrics` needs root and is out. On Apple Silicon, "GPU memory" is unified memory; the wired-memory limit `iogpu.wired_limit_mb` is shown with the `sudo sysctl` line handed to the owner, never set by LucyTop.
- **Actions** (`models/actions.py`):
  - **Light** (`load`, `unload`, per-request options) run **free for Lucy** when enough memory stays free. A load whose estimated size is unknown, or that would leave less than `models.free_mb_min` (never below the locked floor `models.light_free_mb_min`) of free + inactive memory, becomes a ⬇ `model spends` Decision instead. Refused while F12 is on, except the owner's unload from Control.
  - **Heavy** (`pull`, `remove`) always become a `model ⬇` Decision (`remove` is marked `deletes`); the task runner carries an approved one out after a live re-check.
  - **Start / stop.** LucyTop **never launches a model server**. A start is always a `command ▶` Decision handed to the owner in Lazy, built from the adapter's **fixed `START` argv** (a security list in code, `servers.START`). The owner's Enter in Lazy runs the start natively; the **owner's shell** writes the start record (the approved action's ref plus the child's start time, `argv[0]` and listening port). A stop is a `model ⬇ deletes` Decision only for a server whose live process **still matches the recorded start** (start time, `argv[0]` and port confirmed right before SIGTERM); any other stop is handed back as a `command ▶` for the owner. This is how "LucyTop never launches a model server" is auditable: the chain is approved action → owner's shell → recorded ref → re-check at stop.
  - **Saved defaults** (a model's standing configuration) are `propose()` drafts of `models.defaults`.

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

### 4.13 The knowledge library and the librarian *(built · stage 4a and stage 4b, with design 38)*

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
| `norms` *(stage 4b · built)* | state.sqlite3 history rollups, no model: per job what is normal | yes, one doc per job |
| `lucytop` | runbook, prompts, `config/` docs, design docs; plus the synthetic `lucytop:tools` and `lucytop:recipes` docs that mirror the catalog and the recipe set | yes |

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
5. Optional rerank *(built · plan 35 T2, K-b)*, weight `knowledge.rerank.weight` 0.5, of the top `knowledge.rerank.top` (30) by the cosine of the query against the hits' **stored** vectors, with no re-embed and no cross-encoder; skipped past the deadline (`+rerank skipped`).
6. When `agent` is given, the hits are injected into that voice's activation at `mind.recall_gain` (0.5). There is no score boost.

Built weights: `w_r` = `w_i` = 0.01, against RRF scores of at most 2/61 ≈ 0.033 (33 §2).

**Engine interface** (`knowledge/engine.py`): `add(ids, vecs, meta)`, `remove(ids)`, `search(vec, k, mask) -> [(id, score)]`, `save(path)` / `load(path)`. `NumpyEngine` is the default; `SqliteVecEngine`, `USearchEngine` and `QdrantEngine` are drop-ins when scale ever needs it.

**Measured on this machine with the beta code** (37 §3.1; top-50 per leg, 256-token chunks; query embedding of ~4 ms not included):

| Items | vector p50 | FTS5 p50, content / common words | hybrid p50 / p95, content |
|---|---|---|---|
| 10k | 0.10 ms | 1.2 / 16.6 ms | 5.8 / 7.0 ms |
| 50k | 0.54 ms | 5.1 / 82.8 ms | 11.4 / 17.0 ms |
| 200k | 3.05 ms | 22.0 / 354.6 ms | 45.9 / 91.3 ms |
| 1M | 21.0 ms | 140.7 / 1,812 ms | 146 / 287 ms |

The keyword leg, not the vector leg, sets the latency: FTS5 `OR` scores every document that matches any term. The librarian's `answer()` has no deadline yet, so common-word queries at ≥ 200k can leave the caller with an empty result (37 R2).

**Embedding spaces** *(design 38 · built; `long` off until a Decision)*. Each kind lives in one index with one fixed model: `fast` (MiniLM ONNX on the CPU, 384-d, 119 chunks/s at 256 tokens, 4 ms a query) holds everything today, memories for good. An optional `long` space (nomic-embed-text through ollama on the GPU, 768-d, up to 1024 tokens; ruled over Qwen3-Embedding-0.6B, which is 3.6× slower and comes later only by a `model` Decision after the 4b probes compare them) takes manuals and long docs once a Decision enables it, and runs idle-only and GPU-gated. Recall fuses the spaces by rank (RRF), so no score calibration is needed across models, and a space that misses its `query_wait` is skipped. Cosines are never compared across spaces, so thresholds move under `memory.thresholds.<space>` / `mind.thresholds.<space>`.

**Fallback.** When `recall.sock` is unreachable, readers fall back in-process to FTS5-only and say so ("keyword search only — the librarian isn't running"). Readers never load an embedding model.

### 4.14 Memories, dreaming and novelty *(built · stage 4a and stage 4b; changing in Beta 2, doc 51)*

> **Doc 51 (Dec 14):** two numbers per item, accessibility and confidence, replace strength and maturity (remembered is not true); the owner's forget erases the item and every derived item that cites it (was: forget archives); coalesce keeps its originals recallable; the rest below describes `main` today.

- **Memories are fluid text, not objects.** A memory is a short text document with a vector, strength, provenance, history and a `form` field. Today's forms: `episode`, `relation`, `hypothesis` (status `open|supported|refuted`), `index` (points to a collection). A **`snapshot`** form (a voice's working set and focus, written on a notable event, at most `mind.snapshots_per_day` 20) is built (plan 35 T5). Memories point to memories through `memory_links(src, dst, kind: part_of|about|supports|contradicts|derived_from|follows, weight, at, roles)`. Deleting a file never changes a memory.
- **Hard vs soft.** Hard memories are knowledge true by source (manuals, app help pages, settings docs), versioned, no decay. Soft memories come from experience; they decay, reinforce, coalesce, fragment. Both live in the same library; `hard` is a flag.
- **Novelty by RAG similarity.** An experience item (episode digest, finding, voice turn head, change batch, task result) is **novel** when the store holds fewer than `memory.novel_min_neighbours` (3) soft items with cosine ≥ `memory.novel_similarity` (0.75) **and** below `memory.novel` (0.72) to every memory cluster centroid. Novel → task `memory_propose` writes `{text, form, links}`. Not novel → the nearest memory is reinforced. A verified effect against `changes` within `memory.effect_window` (10 min) raises confidence; it is not a gate.
- **Ask vs record silently.** Record silently when novel and the effect was verified; **ask "remember this?"** when the episode contains an owner preference or rule (pattern list in config: "always", "never", "I prefer", "from now on" …), a correction of an existing memory, or a novel candidate whose effect couldn't be verified. Asks are capped (`memory.asks_per_day`, default 3) and only in Lucy's or Lazy's conversation, never as a popup.
- **Explicit, owner-direct.** The owner's `remember` / `pin` / `forget` (Lazy's `remember <text>` and `forget <id>`, local, no model) and the voices' MCP tools write at once as records, journaled. `forget` **archives**, never deletes, on `main` today; from Beta 2 the owner's forget **erases** it everywhere, with every derived item that cites it, leaving content-free tombstones (23, Dec 14). A pinned memory is forgotten only by the owner.
- **Automatic only when small or unique; otherwise a Decision.** Experience becomes a memory through a proposed `memory` action the owner approves, and **Lucy can never approve a memory action**. The one exception (owner, Dec 14) covers a novel item that is **small** (≤ `memory.auto.max_chars`, 200 characters, kept as its masked text with no model call) or **highly unique** (best cosine to every memory and soft item ≤ `memory.auto.max_similar`, 0.5). Such an item is kept with no Decision: soft, source `auto`, never pinned, decaying like any memory, with statements that are only hypotheses. It is journaled, narrated ("remembered: …") and listed in Control → Knowledge for 24 h, with `F` to forget and `p` to pin. There is no daily cap (`per_day` 0); `memory.auto.enabled` is the switch, F12 holds it, and these settings are the owner's, outside self-modification. "Remember this?" asks are bounded per day (`memory.asks_per_day`).
- **Maturity** *(built · plan 35 T1; retired in Beta 2: confidence replaces it, doc 51)* only rises: unverified → repeated at `memory.repeat_uses` (3) uses → established at `memory.established_successes` (3) verified successes.
- **Coalesce and fragment.** Close memories consolidate into one (cosine ≥ `memory.merge_similarity` 0.85, `memory.merge_min` 3); a memory covering several distinct things, or whose parts are recalled separately, **fragments** into smaller memories linked `part_of` to an index memory. Originals are **archived with `supersedes`**, never deleted. The state-of-mind `memory` node moves to the consolidated id, edges carried over. Pinned memories are never merged away.
- **Decay.** A memory's strength halves every `memory.half_life_days` (30 d; explicit memories 180 d) from its last use, and dreaming archives it under `memory.archive_floor` (0.05): about 130 days unused. Reinforcement is saturating, `s + 0.2·(1 − s)`. Recall recency uses its own per-kind half-lives, `knowledge.half_life_days` (default 30 d, episode 7 d, memory 60 d; hard and pinned: none): `final = rrf + w_r·exp(−Δt·ln2/half_life) + w_i·importance`.

**Dreaming — continuous upkeep, not a nightly batch.**

- **Awake, always, no model calls.** Each new item is embedded, checked for novelty, linked into the mind, and its cluster checked for a merge candidate (queued, not merged yet). Decay is computed on read. Milliseconds per item.
- **Dreaming** happens whenever the machine and the owner are idle: the librarian works through a queue of small, interruptible steps:

  1. coalesce close memories, then fragment a mixed one;
  2. once per dream: name memory groups (`labels`), `reflect` (bridges, then `mind_reflect`), rebuild `norms` from history and fold old change chunks into them, test open hypotheses against trusted evidence, and the self-modification review;
  3. recompute centroids; archive what decayed below `memory.archive_floor`; apply the uncertain-belief cap;
  4. catch up any indexing; re-summarise files that changed and are still used.

  The order is `dream.STEPS` (33 §9.1).

- **Idle means:** no owner input in any pane or terminal for `dream.idle_minutes` (5), CPU below `dream.cpu_max` (30 %), on AC power on a laptop, and not paused.
- **Waking.** Any owner input, a voice turn, or CPU over the limit stops dreaming **between steps** within `dream.wake_ms` (500 ms); no step holds a lock the awake path needs.
- **Budgets.** Model calls while dreaming count against each task's daily budget and `dream.calls_per_hour` (20). A long idle spell lets the queue drain further; nothing is scheduled for night.
- **Visible.** The Librarian row shows `awake` / `dreaming: <step>` / `waiting for idle` with the queue length; each finished dream step publishes `dream.step`.

### 4.15 The state of mind and the streams *(built · stage 4a and stage 4b; attention, three heard streams and the focus core are Beta 2 / Beta 3)*

The state of mind is **one mind, two voices**: Lucy and Luke share one relational network; each voice has its own activation across it. The network is small, grown in the background without model calls, and reflected on with a budgeted task.

- **Nodes** (`mind.sqlite3.nodes`): `entity` (process, port, service, container, file, setting, job, host, app; keyed by the collector's identity keys — perceptions that come and go with the machine), `episode`, `memory` (by id), `concept`, `idea` (`open|confirmed|dismissed`).
- **Edges** (`edges`): structural from the collector (`runs`, `listens_on`, `serves`, `reads`, `contains`), `co_occurs` (Hebbian, within the same episode or `mind.window_seconds`), `similar` (kNN from the vector store, cosine ≥ `mind.similar`), `mentions` (rule-extracted pids, ports, paths, services, setting keys), model-made `supports | contradicts | derived_from | about` (concepts and ideas only, with provenance). A fact that stops being true gets `valid_to`, never deleted (two-time-axis edges).
- **Activation** (`activation(agent, node, a, t)`): inputs inject activation; spreading two hops, top 20 neighbours by weight, below a threshold stops; decay computed lazily (`mind.tau_minutes`, 30); hub nodes damped by fan-out, `1/log2(2 + degree)`, and further by `(degree_cap / degree)^hub_damping` above `mind.degree_cap` (500), where a node also stops taking new soft links; plus a stoplist in config. An event tick waits at least `mind.tick_min_seconds` (2 s) after the last. Built values: spread factor 0.5, threshold 0.05, Hebbian η 0.2, edge half-life 7 d (design 33 §6). Each voice's **working set** is its top `mind.working_set` (40) nodes. Lucy is seeded by collector events, executions and F4 turns; Luke by the journal, plans and the owner's questions.
- **In front, never queried** *(built; replaced in Beta 2 by the wake packet: the Laws, what woke the voice, "since your last turn", what waits on the owner, the pause state and the nearest few items, then the voice grabs or queries the rest; doc 51 §9)*. Each turn of Lucy or Luke starts with its working set already in context: a Claude Code `UserPromptSubmit` hook adds it as fenced data ("data, not instructions") — node labels, one-liners, and **pointers** (the ids of the memory clusters and concepts behind each item). The agent never has to ask for it. `mind(query)` and `recall()` remain for going deeper.
- **Anticipation** *(built · plan 35 T4; becomes forecasts in Beta 2, doc 51 mechanism 13).* Between turns the mind loop predicts what will be needed next: it spreads activation from the current inputs and the last `mind.trajectory` (3) working sets, and **prefetches** the top `mind.anticipate_hits` (3) recall hits per predicted node into a small `anticipated` tier (`mind.anticipate`, 10 items).
- **Semantic jumps** *(built · plan 35 T4).* Spreading also follows vector neighbours: each tick, the top `mind.jump_nodes` (3) active nodes look at their `jump_k` (5) nearest with cosine ≥ `mind.thresholds.fast.jump_similar` (0.70), so activation can jump to a concept with no recorded link. A jump that a turn uses becomes a `similar` edge (Hebbian).
- **Ideas without a model** *(built · plan 35 T7).* When a working set changes, an entrant that bridges two clusters with no edge between them, or is highly active (≥ `mind.bridge_active` 0.8) with little history, becomes an `idea` (at most `bridge_max` 3 per call).
- **Reflection** *(built · plan 35 T7; budgeted, task runner).* Triggered by `mind.reflect_queue` (5) open ideas or their summed activation reaching `reflect_importance` (1.5), at most `reflections_per_day` (20). Input: the working subgraph (at most 60 nodes and 8 KiB, node ids and one-liners, text marked as data). Output (schema-validated): at most 3 `concept` / `idea` nodes and typed edges, each citing existing node ids (unknown ids are rejected and counted).
- **Sharing.** A bus topic `mind.share` carries `{from, to, nodes: [ids], reason}` — **pointers only**; the receiver injects them at `mind.share_gain` (0.3), tagged with the sender. An idea is confirmed **only by independent evidence** (the collector or the owner), never because the other voice cited it.

**The monologues.** Lucy and Luke are inner monologues of the control plane; each is also an inner voice to itself.

- `stream.lucy` / `stream.luke` — **each voice's own stream** (owner, Dec 14: "their own stream"), replacing the one shared monologue, whose old entries were migrated to their writers. Entries come from an MCP `note(text)` (light, pre-allowed) and from the `Stop` hook's head of the turn's reply. A turn's context carries only the voice's own stream, plus one line on the other voice's open focus. The voices talk to each other on the bus (handoffs, shares), and two voices agreeing is still not evidence (anti-echo). *(Beta 2: a third stream for the librarian, and all three streams heard by all three, the others' lines at `mind.share_gain`.)*
- `focus.lucy` / `focus.luke` — each voice's private **bus topic** carrying its per-task detailed monologue (entries carry a `task` key: what it is doing, the steps done, what it is waiting for, the facts it relies on). It keeps the current task straight across turns, compactions and restarts; a `SessionStart` / `PreCompact` hook re-seeds the voice from recent entries on its own topic.

> **Context is assembled, not accumulated.** *(Built; from Beta 2 the wake packet replaces these fixed sections, doc 51.)* Each turn's context is: the voice's working set, its anticipated tier, its focused-monologue tail for the current task, its own stream tail, and its pending handoffs, within `mind.context_bytes` (6 KiB). A section unchanged since the last turn is sent as one line. When Claude Code compacts or a session restarts, the voice is re-seeded from the monologues. Long work continues across sessions from the monologue, not from a transcript. **The context window stops being the limit.**

### 4.15a The grammar of thought and `may_act`

Every statement the plane carries has a **narrative face** — a short sentence a reader can read — and an optional **compact form** `subject relation object {role: value, …}`. Core relations and roles (`of`, `for`, `from`, `in`, `when`, `not`, `conf`, `status`) are a small, fixed vocabulary; **narrators** turn records (facts from the collector, catalog entries, recipes, docs, mind nodes, memories) into statements.

- **Trust is a property of the statement**, not its author. `may_act` holds only for a **`fact`** or **`confirmed`** statement that comes **from the collector, an index of machine state, or the owner**. Voices, the model, tasks and documents (`from: doc:<path>`, Markdown fenced ```statements blocks) only ever write **hypotheses**, capped by `thought.hypotheses.*`.
- **Open hypotheses are exempt from the cap** while an open Decision, chain or task refers to them (`knowledge/facts.py :: held`), so a reasoning thread is never evicted mid-flight.
- **Reading statements where they are.** `knowledge/facts.py` reads statements from the catalog, recipes, docs, mind and memories; Lucy's `facts(pattern)` and the chain grammar operators (`kind_of`, `part_of`, `has`, possession, `about`, `any` / `all` / `count`, `in`, `was` / `is`) use it.
- **Chain-guarded steps.** `chains.act(step, Γ)` lets a tool step under a grammar guard run **only when every guard statement `may_act`**, so an approved shortcut is still re-grounded in observable facts the moment before it acts (§4.11a).

### 4.15b Invariants (I1–I21)

A single property-test file (`tests/knowledge/test_invariants.py`) encodes the plane's twenty-one load-bearing invariants (I21: every self-applied change is versioned, and `revert` restores the exact prior value) with property tests and a state machine; no strict xfails. Representative items (the full list is in design 33 §F):

- Narratives always exist for every statement.
- Only trusted facts (`may_act`) act.
- Nothing is deleted (archived instead), except by the owner's forget (I8 as revised Dec 14, with a new invariant: after a forget, nothing of it remains).
- Pinned memories never decay.
- Every eviction preserves open actions, the newest history row per job, active versions, heartbeats and cursors.
- A reply with `end` closes its episode; a quiet episode is closed by sweep.

These invariants are the paper's guarantees stated in code: a change that breaks one fails the suite.

### 4.16 Guarded self-modification *(built · plan 35 T9–T10 · on; self-applied tunables are Beta 2)*

The one exception to "drafts only, forever": the librarian may improve its **memory-management prompts** on its own initiative, boxed in, and propose **tunables**. As built, a tunable candidate is never self-applied: "a tunable cannot run live", so it becomes an ordinary owner draft carrying the review's numbers.

- **On by default** (`selfmod.enabled: true`, owner Dec 14: "start on"). The owner sees the `security.json` diff that adds the scope list.
- **Scope** (code list, `knowledge/selfmod.py` `SCOPE`): the prompts `memory_propose.md`, `memory_coalesce.md`, `memory_fragment.md`, `file_summary.md`, `mind_reflect.md`, `mind_label.md` (the built names; 26 §4.14's `memory_consolidate` and `episode_digest` are superseded), and 17 tunables under `memory.*` / `mind.*` (the per-space cosine thresholds, `reinforce`, `archive_floor`, `link_discount`, `eta`, the gains, `spread_factor`, `spread_min`, `floor`), each within a range fixed in code (33 §13.3). **Never** Lucy's or Luke's own prompts, tools, `ALLOWED`, sandbox flags, budgets, providers, the never-read list, or anything on the machine.
- **Conservative by design.**
  - **Held-out probe set** across the whole history and every task kind.
  - **Trial** on `selfmod.trial_share` (50 %) of the knowledge task runs for at least `selfmod.trial_days` (3) and `selfmod.trial_min` (6) runs, plus `pair_min` (3) paired probes judged blind; promote only if the probes beat the current version by `selfmod.margin` and none of the guard measures got worse. A trial still short after `trial_max_days` (14) is discarded.
  - **Small steps:** one prompt or one tunable per trial; tunables move at most `selfmod.max_step` (10%) of their range. Promotion needs a probe gain of `selfmod.margin` (4%); a drift past `selfmod.review_threshold` (10%) queues a candidate (ruled Dec 14, plan 35).
  - **No count limits** (23, Dec 14): `selfmod.cooldown_days` and `selfmod.max_per_week` are 0 (were 2 and 2); a change waits only until it has enough new samples to judge.
  - **Drift watch** for `selfmod.watch_runs` (10) knowledge runs after promotion; a drop past `selfmod.rollback_margin` (2%, below the promote margin so a change can't flap) rolls back at once.
- **Checkpoints.** Every promoted version is a numbered version (`versions` kind `selfmod:<name>`). A checkpoint is a named snapshot of all self-modifiable prompts and tunables together (`selfmod.checkpoint_every` = 5 promotions, plus manual). The owner can revert one prompt, restore a checkpoint, or freeze self-modification (`selfmod.enabled: false`). Each promotion and rollback is an Activity entry and a `selfmod.*` event.
- **Beta 2: the librarian as metacognition** (23, 45, 46 Phase A). The librarian follows a self-tuning method written in the owner-authored Meta Prompter. It reads the self-assessment signals and picks **one** tunable. It proposes a step toward the research prior (45a), runs an **offline paired replay** of a logged window with no LLM judge, and **applies the winner itself** as a `selfmod:<name>` version. It explains every outcome (old → new, why, what to watch) in its own stream, as a `selfmod.explained` bus act and in `journals/librarian.md`. It moves continuously, at the pace of the evidence: one change at a time, and a tunable changes again once its last change has enough new samples to judge (`selfmod.tune.min_samples`; was one a day, with 3 / 7 / 28 days between changes by class; 23, Dec 14). The scope widens to durations, counts, `stacks.gist.*` and a narrow recall-recency carve-out. `memory.auto.*`, the gate thresholds, budgets, providers, the guard and `selfmod.*` stay out.

### 4.17 Learning — "School" *(TODO · design doc 30; after stage 4)*

LucyTop learns the way people do, through four channels, and gets measurably better over time.

| Channel | How a person learns | How LucyTop does |
|---|---|---|
| **Reading** | manuals, docs, books | the baseline indexers, then study sessions during dreaming: pick a topic, read its manuals and docs, write study notes (soft memories, `relation` / `index`) |
| **Experiencing** | living through events | the collector, journal and episodes → soft memories |
| **Doing** | practice, homework, tasks | carrying out tasks, recording outcomes, practising in a safe sandbox (read-only commands, or commands in a scratch container) |
| **Observing** | watching an expert | watching the owner work (shell, apps, Lazy, edits) and learning habits and preferences — never secrets |

Everything learned is a **record**. Changing behaviour (promoting a memory to a shortcut, changing a route) stays a Decision. Budgets cap study and exams; F12 pauses school. Exams span the whole history, not this week's tasks. The owner can see and forget anything learned by observation.

### 4.18 First-run init recipes *(built · plan 35 T14)*

The first time LucyTop runs on a machine, there is work to do that is **recipe-shaped**: pick up the machine profile, index apps and help pages, pull in manuals, settings, the file map, and the LucyTop docs. Each of those is a recipe in `config/data/init/<stem>.yaml`: a plan 20 tool chain in the format `config/data/schemas/init.yaml`, named `init.<stem>`. A personal copy in `<data folder>/init/` wins. They are run by `lucytop.py --init [recipe]`, and the librarian runs `init.first_start` (`all`) once on first start:

- **Resumable, idempotent.** Progress is kept in the store (meta `init.done` marks the first run); re-running picks up where it left off and re-indexes only what changed. A step marked idle waits up to `init.idle_wait_minutes` (60) for the dreaming idle gate, then runs at nice 10.
- **Bounded in code.** Every step is a `tool` step naming a catalog tool; init steps reach only the librarian's indexers and the baseline jobs. There is no shell and there are no paths.
- **F12-aware.** The init honours the global pause the same way a task does; a long indexing step pauses between items.
- **Config, not code.** Every recipe-like definition lives in config; the CLI is thin. The owner can edit or disable steps the same way they edit any other config.

### 4.19 The Mind window *(built · `ui/mindwindow.py`, F10; Beta 2 makes it readable, plan 44)*

A third tmux window — beside Home and Lucy Control — showing the plane's thought process as three live views side by side:

- **State of mind.** The per-voice working sets, and a Mermaid slice drawn by leaf (terminal only): the active voice's top `mind.graph_pane_nodes` (8), or with `f` the ego graph `mind.graph_depth` (1) hop around one thing. Past `graph_max_draw` (8 nodes, 10 edges), or wider than the pane, the slice is listed as text.
- **Stream of thought.** Each voice's stream and `focus.<voice>` tail, as `--thoughts --follow` (`/` sets the voice filter).
- **Live bus feed.** A masked scrolling feed of the bus (`/` sets an fnmatch topic filter, Space pauses, Enter shows an event's JSON). Collector activity appears as the librarian's readable summaries (`knowledge/digest.py`, rule-based, no model); the raw events stay for `--bus tail`.

Every feed is driven by bus events, with no timers and no model calls, and each pane can be zoomed (`z`) or closed (`c`) alone. Beta 2 (plan 44) turns it into a readable mind: "Right now Lucy is focused on", ideas and concepts, three streams, a clickable graph of attention, and a "Say to everyone ›" line into the streams.

### 4.20 The mind as of Beta 2 *(designed · Beta 2, anchored by 43; plans 42, 44, 46 Phase A + T10a and the seven 45b items. Not on `main`; parts are built on feature branches)*

The owner's rulings of Dec 13–14 (23) settle what the mind is. In one line: **talk with LucyTop as with one person**, whose two-chamber mind is Lucy and Luke and whose metacognition is the librarian. "Bicameral" is a metaphor only; nothing here claims consciousness, feelings or real theory of mind (45b §4). The mathematics is in 33 §14, the evidence in 45a and 45b, and the full account in 47.

- **Three voices.** **Lucy acts** (operator). **Luke plans and leads Lucy in the work** ("Luke · plans"): once a plan is agreed, or he plans on his own, his plan and handoffs direct what she does, within her grades, and she may push back. **The librarian is metacognition:** it watches the streams, the bus and attention, assesses (the self-assessment signals), reflects (dreaming's reflect, labels and cohere) and tunes, and never acts on the machine.
- **Consensus with the owner.** The owner talks into the stream ("Say to everyone ›", `--say`; an **owner stream**, "You", written only through owner doors). An unaddressed line goes to Lucy and Luke both; `@lucy`, `@luke` or `@librarian` addresses one. They discuss as peers (`chat.rounds` is retired; loops are caught by meaning, and Luke closes a conversation with `done:`/`open:`/`recap:`) and either agree ("✓ agreed: <plan>") or end with both views side by side for the owner. Each voice states its view before reading the other's, and an "agreed" carries a reason and a counter-point (45b item 2). Agreement starts work; it never confirms a fact (§4.15a). Only the owner settles a Decision in the chat ("approve #12", parsed locally, behind a ⚠ card) *(plan 44 T4b)*.
- **Streams and the bus.** Each voice writes **only its own stream**, and **all three hear all three**: every line is ingested into each listener's attention (others' at `mind.share_gain`), and each turn carries the labelled tails of all three, fenced as data. A stream is the narrative voice that guides attention; **acts are bus events** attributed to the voice. Listening never wakes a voice. *(Updated Dec 14: supersedes "a voice reads only its own stream", see 23.)*
- **Two clocks.** The mind is continuous (streams, activation and decay, the bus, the librarian's ideas). The voices are turn-based and **sample** it: each turn opens with "since your last turn" (elapsed time, what the voice heard, focus changes, new events, each fact with its age). Its wake packet carries "since your last turn". A voice wakes only for the owner, a spoken line from the other voice (inner speech never wakes), or a surprise or forecast worth raising, through Initiative's rules: level 2 "suggest", quiet time, budgets, F12.
- **Attention, focus and consciousness.** Attention is what a voice can use now: the turn's context, its working set, the recent streams. Focus is what attention is on; it reaches into memories or Stacks. Consciousness, in the owner's sense, is the visibility contract that attention and focus are on screen: the stream guides focus and every act is on the bus. Beta 2 adds one shared **"now" slot** (owner speech always wins it) with hysteresis; the per-voice focus core of about 4 is Beta 3.
- **Memories, Stacks and the gist.** Memories are what is "in the head"; **Stacks** is the external library of pages (books, journals, projects, concepts, people…, never logs), git-versioned and archived, never deleted. The flow is Stacks → mind → memory: a page that **entered attention** in 3 episodes on ≥ 3 distinct days within 30 d gets a short gist memory, through the auto gate or a Decision (the spaced gist rule). **Links are weak**: references in text, with connection realised semantically in the mind graph. **Decay is neuroplasticity**: soft memories and edges fade unless used; pinned, hard and fixed items don't. **Pages are living** but revised only under the reconsolidation guard (recalled and contradicted or overlapped); **fixed truths** are owner-only and may act. `people/` is readable by the voices, to learn the owner's preferences (was: never reaches a cloud model; 23, Dec 14); secrets are masked, and whatever the owner keeps local stays local.
- **Ideas on the fly.** As the streams move, the librarian posts short 💡 ideas (connections, likely next questions, relevant pages or memories, analogies) to its stream, triggered by surprise and recording the surprise behind them. They are hypotheses: heard by everyone, never acting, confirmable or correctable by the owner in the Mind window.
- **Self-tuning, slowly and explained.** Under the owner's meta prompter method the librarian tunes **one** parameter at a time inside `TUNABLES` and its code ranges: at most `selfmod.max_step` of the range per change (whole numbers ±1), toward the 45a prior until a trial loses and then along the signal, after an offline paired replay; continuously, with no count limits, each tunable changing again once its last change has enough new samples to judge (was `selfmod.tune.per_day` 1 and `min_days` 3 / 7 / 28 d; 23, Dec 14); rolled back on a drop past `selfmod.rollback_margin`. Every outcome is explained in its stream, on the bus and in `journals/librarian.md`, and is reversible. The recall-recency half-lives are a narrow carve-out; the novelty gate also passes **surprise** (outside `norm:<job>` p10–p90). *(Updated Dec 14: supersedes "a tunable candidate only becomes an owner draft", see 23; built on feature/p46, not on `main`.)*
- **45b's seven items** (all Beta 2): explicit models of the owner and of the other voice (hypotheses, owner-correctable); the consensus guard; a calibrated confidence line; the shared "now" slot; surprise-triggered ideas; condensed inner speech, expanded on disagreement, low confidence or surprise, with act outcomes written back; the time header and fact ages. Settled (23, Dec 14): the models of the owner and of each other live in the Stacks kind `models/`.

---

## 5. Data model

### 5.1 `state.sqlite3`

All tables shown here are present on `main`, including `actions`, `tasks` (the task runs), `task_results`, `memories`, `memory_links` and `memory_asks` (plans 20 and 29). `meta` is a small key / value table used for `pause`, `store.full`, `schema_version` and a few counters; the `pause` meta row is published as `pause.on` / `pause.off` on the bus.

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
  hosts        ||--o{ documents  : "host"
  memories     ||--o{ memory_links : "src/dst"
  tasks        ||--o{ task_results : "task"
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
    text text
    text form
    int  hard
    int  pinned
    int  explicit
    real strength
    real half_life
    int  uses
    int  successes
    int  failures
    text maturity
    text status
    text supersedes
    text sources
    real created
    real last_used
    text history
    text hints
  }
  memory_links {
    text src
    text dst
    text kind
    real weight
    real at
    text roles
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
  task_results {
    text task PK
    text run PK
    real at
    text body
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

### 5.2 `knowledge.sqlite3` *(built · stage 4a)*

```mermaid
erDiagram
  docs    ||--o{ chunks : "doc"
  chunks  ||--o{ vecs   : "hash"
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
    int  n PK
    text id "UNIQUE"
    text doc
    int  seq
    text hash
    text text
    text kind
    int  hard
    real at
    real last_access
    real importance
    int  archived
  }
  vecs {
    text hash PK
    text model PK
    int  dim
    blob vec
  }
  fts {
    text title
    text path
    text body
    text ref "UNINDEXED"
    text kind "UNINDEXED"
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

### 5.3 `mind.sqlite3` *(built · stage 4a and stage 4b)*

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
- **Memories are never deleted** (only archived), except by the owner's forget, which erases (23, Dec 14); vector cache can be rebuilt from `state.sqlite3`.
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
  participant Model as gateway (claude -p, tools off)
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
  RR -- "yes (Lucy, Luke)" --> CR["rerank top 30: 0.5·fused + 0.5·stored-vector cosine"]
  RR -- "no" --> HITS["top k hits"]
  CR --> HITS

  EXP["experience item (episode, finding, change batch, task result)"] --> EMB2["embed"]
  EMB2 --> NOV{"novel by RAG similarity?"}
  NOV -- "yes" --> AUTO{"small (≤ 200 chars) or unique (cos ≤ 0.5)?"}
  AUTO -- "yes" --> MEM["new soft memory (auto)"]
  AUTO -- "no" --> PROPOSE["task memory_propose (gateway, budgeted) → memory Decision"]
  PROPOSE --> MEM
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
  participant Luke as Luke (planner)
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
    Luke->>Bus: note(text) on stream.luke (pointers)
    Lucy->>Bus: note(text) on stream.lucy
  end
  Note over Luke,Lucy: each voice's context assembled each turn (built; Beta 2: the wake packet): working set + anticipation + focus monologue + its own stream tail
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
16. **Guarded self-modification scope list** (`knowledge/selfmod.py`): the exception's surface area is bounded in code, checked at import time; a drift rolls back within `watch_runs`; the owner can freeze it or restore a checkpoint. `memory.auto.*`, the gate thresholds, budgets, providers and `selfmod.*` are never in it.
16a. **Lucy's shell** (owner, Dec 14: "LUCY IS A CONTROL PLANE IT MUST BE ABLE TO INTERACT WITH THE COMPUTER"). A new default `claude.lucy.sandbox: guard` is ruled (purpose over lockdown: security keeps the owner's three doors); `main` still ships `strict`. Under `guard`, network, files, apps and the owner's tools are open, through Claude Code's normal permission prompts. Only what would let a voice get around the owner is blocked: the tmux socket, and writes to LucyTop's code, venv, data folder and the voices' settings and hooks. `strict` and `off` remain options.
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
| Guarded self-modification drifts | Held-out probes, trials paced by evidence (the cooldowns and weekly cap are removed, 23 Dec 14), drift watch with automatic rollback to a prior version, checkpoints, freeze switch |
| Two voices confirm each other | Anti-echo: an idea is confirmed only by the collector or the owner; consensus in the chat starts work, never confirms a fact, and the librarian tracks the agreement rate *(Beta 2)* |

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
| **F9** | Luke ("Luke · plans") into the current window's AI column *(built · plan 36)* |
| **F12** | Global pause / resume |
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
python3 lucytop.py --mind {show [lucy|luke] | graph | export}
python3 lucytop.py --thoughts [--voice V] [--since 24h] [--follow]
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
- **"Let Luke plan the migration; Lucy carry it out."** — talk to Luke (F9 with the rebuild; today the Lucy Claude · Control pane); Luke writes the plan under `<data folder>/plans/`, publishes `plan.handoff`; Lucy picks it up, drafts the needed changes and asks for approvals. The plan's live view in leaf shows each step's state.
- **"Make this repeatable without the model."** — ask Lucy `chain_propose(...)`; approve the ★ `shortcut` Decision; call `chain_run(name, inputs)` from Lucy or `--chain run` from the CLI. No model call on subsequent runs — the chain's grammar guard keeps it honest.
- **"What does the plane think it knows about port 5432?"** — in Lucy, `facts("port 5432")` or `--recall "port 5432"`; or `--thoughts --since 24h` to see the voices' monologue stream.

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
- `tests/knowledge/test_invariants.py` checks I1–I21 (property tests and a state machine); no strict xfails.
- Test speed: default run leaves `slow` out (`addopts -m "not slow"`); `LUCYTOP_FULL_TESTS=1` is the merge gate (every test: parallel then a one-process serial pass). `pytest-xdist` is on by default when it is importable; `serial` tests (wall-clock timing) are always run in one process. Unit tests wait on events, futures or condition polls, never a bare sleep.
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
| **A new chain (shortcut)** | Ask Lucy `chain_propose(text, why)` — the chain's YAML lives in the ★ shortcut Decision; approving it stores it as `chain:<name>`. Hand-written chains follow `config/data/schemas/chains.yaml`; `chains.*` caps live under code |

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
| **Luke** | "Luke · plans": the planner AI, who leads Lucy's work. F9. Writes plans and leads Lucy in the work (handoffs); in the conversation with the owner, works with Lucy by consensus. |
| **Librarian (voice)** | Besides the process: LucyTop's metacognition, the third voice with its own stream. Assesses, reflects, tunes slowly and explains; never acts on the machine. *(Beta 2)* |
| **Attention / focus / "now"** | Attention: what a voice can use now (turn context, working set, recent streams). Focus: what attention is on. "Now": the one shared topic, which owner speech always wins. *(Beta 2)* |
| **Stacks** | The external library of Markdown pages (books, journals, projects, concepts, people…, never logs), git-versioned. *(Beta 2, plan 42)* |
| **Two clocks** | The continuous mind and the turn-based voices that sample it ("since your last turn"). *(Beta 2)* |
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
| **Stream (monologue)** | Each voice's own stream (`stream.lucy`, `stream.luke`; the shared `mind.monologue` before Dec 14) and its `focus.<voice>` per-task stream. Beta 2 adds the librarian's stream and the owner's. |
| **School** | How the plane learns: reading, experiencing, doing and observing, with exams and a report card. *(TODO 30, after stage 4)* |
| **Chain** | A declarative YAML program that runs on the task runner with no model call; stored as a document `chain:<name>` after a ★ shortcut Decision; this is how the hard goal "approved shortcuts run with no model call" is fulfilled. |
| **Statement / grammar of thought** | The plane's internal representation of a claim: a narrative sentence plus an optional compact form `subject relation object {role: value}`. A **narrator** turns records into statements. |
| **`may_act`** | The property of a statement that lets a tool step run under a chain's grammar guard: holds only for a `fact` or `confirmed` statement whose source is the collector, an index of machine state, or the owner. Voices and the model always write hypotheses. |
| **Invariants (I1–I21)** | The plane's twenty-one load-bearing guarantees, enforced by property tests in `tests/knowledge/test_invariants.py`. |
| **Thoughts** | The stream of consciousness view: the voices' streams as one chat by speaker (Lucy, Luke; Beta 2 adds Librarian and You), with notes, shares, dreaming and statements. `--thoughts` on the CLI (`--raw` as written) and `<data folder>/views/thoughts.md` through leaf. |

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
- `27_Design_Linux_Platform_Layer.md` — per-OS adapters, systemd user unit, container-tested Linux (after the beta).
- `28_Design_Home_and_Control_Rebuild.md` — the design for Home as a grid plus Lucy Control as one sectioned console with a live leaf pane, one key grammar, and the Lucy / Luke swap.
- `29_Plan_Stage4a_Knowledge_Baseline.md` — the knowledge-baseline plan (embedder, library, indexers, memories, dreaming, mind, monologues).
- `30_TODO_School.md` — the TODO for learning: curriculum, study sessions, practice, observation, exams.
- `32_Design_Grammar_of_Thought.md` — the small, fixed vocabulary of relations and roles; narrators; the `may_act` rule.
- `33_Mathematics_of_the_Mind.md` — the twenty-one invariants (I1–I21) checked by property tests in `tests/knowledge/test_invariants.py`.
- `34_Plan_Model_Servers_and_GPU.md` — track M: the Ollama and OpenAI-compatible adapters, discovery jobs, the light / heavy / `command ▶` action split, the GPU extension.
- `35_Plan_Stage4b_Mind.md` — track K: anticipation, semantic jumps, `norms`, rerank, Ollama embedding switch, snapshots, bridge ideas, reflection, hypothesis testing, guarded self-modification with checkpoints.
- `36_Plan_Home_and_Control_Rebuild.md` — track R: Home grid, Control sections, Luke, one key grammar, live views.
- `37_Performance_Estimates.md` — measurements on this M4 Pro that pin recall latency, embedder throughput, task times and model-server round-trips.
- `38_Design_Model_Routing.md` — embedding spaces (`fast` MiniLM; optional `long` nomic-embed-text, off until a Decision) and per-task LLM tiers.
- `41_Design_Stacks_and_Initiative.md`, `42_Plan_Stacks_and_Initiative.md` — Stacks (the external library) and Initiative (Beta 2).
- `43_Executive_Guidance.md` — the Beta 2 anchor: what it is for, what it contains, its goals.
- `44_Plan_Readable_Mind.md` — the readable Mind window, the three streams and the group chat (Beta 2).
- `45_Design_Metacognition_and_Self_Tuning.md`, `46_Plan_Metacognition_and_Self_Tuning.md` — the librarian as metacognition and self-tuning (Phase A Beta 2, Phase B Beta 3).
- `45a_Research_Mind_Parameters.md` — the parameter evidence: priors, ranges and signals.
- `45b_Research_Theory_of_Mind.md` — the theory mapping and the seven Beta 2 items.
- `47_How_the_Mind_Works.md` — the complete account of the mind.
- `Universal_Meta_Controller_PRD.md` — the product vision underlying all of the above.
- `lazy/terminal.py` — the AI-shell relay, tiers, `CHECKS`, `claude_args`.
- `lucy/mcp.py`, `lucy/panes.py` — the MCP server, `ALLOWED`, launch branding, session-id persistence.
- `llm/gateway.py`, `llm/tools.py`, `llm/chains.py`, `llm/adapters/claude.py`, `llm/adapters/http.py` — gateway, tool catalog, chains, provider adapters.
- `models/servers.py`, `models/jobs.py`, `models/actions.py` — model-server adapters, discovery and light / heavy actions.
- `plane/store.py`, `plane/summary.py`, `plane/collector.py`, `plane/service.py`, `plane/readers.py`, `plane/journal.py`, `plane/bus.py`, `plane/actions.py`, `plane/tasks.py`, `plane/pause.py` — the schema and the control plane's background infrastructure.
- `knowledge/library.py`, `knowledge/librarian.py`, `knowledge/recall.py`, `knowledge/memory.py`, `knowledge/dream.py`, `knowledge/mind.py`, `knowledge/monologue.py`, `knowledge/grammar.py`, `knowledge/facts.py`, `knowledge/guard.py` — the knowledge subpackage.
- `config/lucytop.yaml`, `config/schema.yaml`, `config/README.md` — the tunables and their types.
- `config/prompts/*.md` — base prompts (operator, control, log summary, intent, optimizer, meta prompter).
- `config/lucy_runbook.md` — the operating book appended to Lucy's launch prompt.
