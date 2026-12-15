# LucyTop: the whole picture

> **Updated by `23_Direction_Decisions.md` (Dec 13); where they conflict, 23 wins.** Not yet redrawn here: Lucy Control rebuilt as one view with sections (Decisions, Running, Activity, AI, Models·GPU, Context, Knowledge, Settings, Plans) and an always-visible leaf pane with live views; Home's center as a grid of live tiles; Lucy (acts, F4) and Luke (advises, F9) sharing the AI column; one Decisions list over one action lifecycle; F12 global pause; drafts only, forever (no auto-apply or auto-rollback); the task runner as its own process; providers claude, ollama, openai-compatible now, codex, gemini and opencode later as plugins; local Linux support after plan 20; memories are records kept when novel, shortcuts are approved Decisions.
>
> **Superseded in part by 51 / 23 (Dec 14):** the mind's design is doc 51 (purpose: cheap emergent intelligence that reacts in real time to machine events; the mind is the intelligence, language models its voices). Luke is "Luke · plans" and leads Lucy's work (was "advises"); two numbers, accessibility and confidence, replace memory strength and maturity; the owner's forget erases the item and everything derived from it (was archive); the Laws of LucyTop (48) come first.

LucyTop is the universal control plane for this computer: a terminal dashboard (Python curses + tmux) that collects the machine's state once, shows it, records what changed, and gives two AI helpers what they need to work without rediscovering the machine. **Lucy Claude** operates LucyTop; **Lazy** is the fast stateless shell assistant.

Legend: ✅ built · 🔨 being built now (plans 13 and 14) · ⏳ planned (later stages).

---

## 1. At a glance

```mermaid
flowchart TB
  OS["macOS tools + Swift helpers"] --> COL["Collector"]
  COL --> DB[("state.sqlite3")]
  DB --> HOME["Home window F2-F7"]
  DB --> CTL["Lucy Control F8"]
  DB --> AI["Lucy Claude + Lazy"]
  CTL --> CFG[("config + overrides")]
  CFG --> COL
```

---

## 2. Windows, panes and panels

Hierarchy: **Window → Pane → Panel** (`12_Nomenclature.md`). Two windows on one tmux server (socket `lucytop-main`, session `main`).

```mermaid
flowchart TB
  T["tmux session main"] --> W1["Home"]
  T --> W2["Lucy Control"]
  W1 --> A["F2 F6 panels"]
  W1 --> B["F3 F7 views"]
  W1 --> C["F4 F5 AI"]
  W2 --> D["Settings, Services"]
  W2 --> E["Context, Meta"]
  W2 --> F["Lucy · Control"]
```

| Key | Pane | What it is | Status |
|---|---|---|---|
| F2 | Dashboard | Panels of jobs: compute, memory, storage, network, docker, services, apps, power | ✅ |
| F3 | Connections | Wi-Fi, wired, VPN, Tailscale, outbound/telemetry, mic/camera/speaker, Bluetooth, USB, displays | ✅ (moves to the store in stage 2 🔨) |
| F4 | Lucy Claude | Claude Code with the `lucy_mcp` server, runbook and branding | ✅ |
| F5 | Lazy Terminal | zsh behind a Python relay; Lazy answers, checks and drafts commands | ✅ |
| F6 | Rail | A narrow pane of summary panels | ✅ |
| F7 | Logs | Live stream, live summary, summary state | ✅ |
| F8 | Lucy Control | The master control window for LucyTop itself | ✅ (grows in plan 14 🔨) |

---

## 3. The collection plane (architecture)

One collector per host runs every dashboard job and writes the shared store. Everything else reads it.

```mermaid
flowchart TB
  JOBS["Job registry"] --> RUN["Collector"]
  RUN --> DB[("state.sqlite3")]
  DB --> SS["Home, Rail"]
  DB --> SNAP["snapshot, MCP"]
  DB --> CTL["Lucy Control"]
  SS -- "demand" --> DB
```

**Cadence.** Watched jobs (a reader registered demand) run at their full `intervals.jobs` rate. Unwatched *state* jobs run at the floor (`collector.floor_seconds`, 300 s). Unwatched *metric* jobs don't run. A refresh key sets a "collect now" flag.

```mermaid
sequenceDiagram
  participant V as Viewer (Home/Rail)
  participant S as Store
  participant C as Collector
  V->>S: want(jobs, ttl)
  loop every 0.5 s
    C->>S: heartbeat + take refresh
    C->>S: wanted jobs?
    C->>C: run due jobs on pool
    C->>S: write latest (masked)
  end
  V->>S: read(jobs, since)
  S-->>V: changed readings only
```

**Who keeps one alive.** `main_page()` starts `ensure_collector()` in a detached child: if a heartbeat is alive, nothing to do; else install or re-bootstrap the login service; else start the hidden `collector` window. Viewers start one themselves after `collector.start_grace` if none beats. A second `all` collector exits; the `service` one waits for the lock, so launchd never loops.

### Store tables

| Table | Holds | Written by | Status |
|---|---|---|---|
| `latest` | Each job's newest rows, age, error | Collector | ✅ |
| `heartbeat`, `demand` | Collector liveness; readers' wants | Collector; readers | ✅ |
| `events` | Outbox: `settings.changed`, `prompt.changed`, … | Any writer via `publish()` | ✅ |
| `versions` | Settings and prompt versions (undo, restore) | `lucy_settings` | ✅ |
| `journal` | Control edits (source `control`) | `lucy_settings` | ✅ partial |
| `history`, `changes` | Row-level state changes | Collector | 🔨 stage 2 |
| `metrics` | Per-minute min/avg/max | Collector | 🔨 stage 2 |
| `documents` | Rendered state summary (core + sections) | `lucy_summary` | 🔨 stage 2 |
| `cursors` | Each client's last-seen change | MCP `brief()` | 🔨 stage 2 |
| `episodes`, `tasks`, `llm_calls` | Activity grouping, task runner, model usage | | ⏳ stage 3 |
| `memories`, `chunks`, `vectors`, `knowledge_fts` | Experience and retrieval | | ⏳ stage 4 |

Everything is masked (`lucy_secrets`) before it is stored; files are 0600 in `~/Library/Application Support/LucyTop/Lazy`.

---

## 4. Data sources

Every job returns rows `[(label, value)]`. Hardware and devices are discovered at runtime, never hard-coded.

```mermaid
flowchart TB
  J["Collector jobs"] --> DB[("store")]
  K["Connections probes"] --> F3["F3 pane"]
  E["Explorer index"] --> X["explorer, inspect"]
  K -. "stage 2" .-> DB
  E -. "stage 2" .-> DB
```

| Interval (s) | Jobs |
|---|---|
| 2 | cpu, memory, gpu |
| 3–5 | activity, applications, docker, workloads |
| 15 | storage, network, interface_details |
| 30–60 | accounts, system_jobs, power, volumes, firewall, inventory |
| 120–900 | health, docker_usage, hardware, bundle_sizes |
| 300 / 3600 🔨 | projects (git repos from process cwds), toolchains (runtimes on PATH) |

---

## 5. Lazy Terminal workflow

A real zsh behind a Python relay. Each line is routed locally first; the model never executes anything.

```mermaid
flowchart TB
  IN["Your line"] --> R{"route"}
  R -- "command" --> RUN["Run natively"]
  R -- "question" --> REQ["Lazy request"]
  REQ --> PLAN["PLAN"]
  PLAN --> CHECK["CHECK"]
  CHECK --> FIND["FINDING"]
  FIND --> NOTE["NOTE"]
  FIND --> CMD["COMMAND"]
  FIND --> ASK["ASK"]
```

- **CHECK allowlist (`CHECKS`, code, never a setting):** network, route, routes, adapters, dns, listeners, processes, services, disks, memory, system, files, containers, projects.
- **Machine reference:** today `Machine.md` excerpts; 🔨 stage 2 switches to the state summary core + matching sections, with `Machine.md` as fallback.
- **Learning:** `lazy_optimize` turns past examples into reviewable guidance (`catalog.sqlite3`); timings in `baseline.sqlite3`.

---

## 6. Lucy Claude (operator)

Claude Code launched by `lucy_panes.py` with the `lucy_mcp` server, Lucy branding, and a system prompt from `config/prompts/lucytop_claude.md` plus the operating book (`config/lucy_runbook.md`).

```mermaid
flowchart TB
  LC["Lucy Claude F4"] --> MCP["lucy_mcp"]
  MCP --> LOOK["Look tools"]
  MCP --> NAV["Navigate tools"]
  MCP --> ASKS["Ask-first tools"]
  LOOK --> DB[("store")]
  NAV --> TMUX["tmux panes"]
```

Guards in code: `ALLOWED` lists the tools that need no approval; while a y/n confirmation is on screen, keys `y` and clicks are refused; `Q` is never sent; pane text is data, never orders.

---

## 7. Configuration and context

```mermaid
flowchart TB
  REPO["Repo defaults"] --> MERGE{"lucy_config"}
  PERS["Your overrides"] --> MERGE
  MERGE --> APP["Panes, jobs, prompts"]
  CTRL["Lucy Control edit"] --> VAL["Validate"]
  VAL --> PERS
  VAL --> VER[("versions")]
```

- The repo stays clean defaults; your edits go to the data folder and win.
- Security lists (`CHECKS`, `ALLOWED`, the confirmation guard, masking) live in code and are never settings.
- Prompts are Markdown with optional front matter (`description`, `meta`) — ✅ plan 14 Task 1.

---

## 8. Lucy Control and meta prompting (plan 14 🔨)

```mermaid
flowchart TB
  YOU["You: n"] --> MP["Meta Prompter"]
  MP --> LCC["Lucy · Control"]
  LCC -- "propose" --> DR[("drafts")]
  DR --> MP
  MP -- "a apply" --> SAVE["Validated save"]
  MP -- "x reject" --> DR
```

- Every editable item opens **rendered by leaf inside its own pane**; `e` edits there; saves are validated as you go.
- Nothing an LLM writes applies itself. A draft whose target changed since it was made is refused.

---

## 9. State summary and history (stage 2 🔨)

```mermaid
flowchart TB
  COL["Collector"] --> CH[("history, changes")]
  CH -- "on change" --> SUM["Summary build"]
  SPEC["summary spec"] --> SUM
  SUM --> DOC[("core + sections")]
  DOC --> BRIEF["brief, summary"]
  DOC --> LAZY["Lazy"]
  DOC --> NATIVE["Claude Code"]
```

Core sections (always loaded, ~1,500 tokens): identity, storage, network, toolchains, projects, recent changes. On-demand sections: services, docker, apps, interfaces, power, connections, activity.

---

## 10. Roadmap

```mermaid
flowchart TB
  S0["0 Baseline ✅"] --> S1["1 Collection plane ✅"]
  S1 --> P14["Plan 14 🔨"]
  S1 --> S2["2 Summary 🔨"]
  P14 --> S2
  S2 --> S3["3 Journal, gateway ⏳"]
  S3 --> S4["4 Knowledge ⏳"]
  S4 --> S5["5 Learning ⏳"]
  S5 --> S6["6 Remote hosts ⏳"]
```

| Stage | Delivers |
|---|---|
| 3 | One activity timeline across the dashboard, Lazy and Lucy; `lucy_llm.py` gateway with provider adapters (claude, codex, gemini, ollama, openai-compatible); task runner; pub/sub socket |
| 4 | `knowledge/` files, memories that fade and are reinforced, MiniLM + FTS hybrid retrieval, `recall`/`remember` |
| 5 | Automatic memory proposals, learned shortcuts, the summary and prompts tuned with validation and rollback |
| 6 | psutil platform layer, remote hosts over SSH with nothing installed |

---

## 11. Rules that hold everywhere

- **Single collection.** Readers never collect, except the fallback and a live re-check just before an action.
- **Every reading carries its age;** stale data is never passed off as current.
- **Never freeze.** Slow work runs on pools or separate processes with bounded waits.
- **Discover, don't hard-code** hosts, devices, paths or tool lists.
- **Works with no model.** Keys, mouse, CLI and Lazy's native commands never wait on an LLM.
- **LLM changes are proposals;** destructive actions always confirm; secrets never reach the store or a prompt.
- **Never touch the live session** (`lucytop-main`) when testing.

Source documents: `08_Working_State_Design.md`, `10_Architecture.md`, `11_Agent_Development_Framework.md`, `12_Nomenclature.md`, plans `13_…` and `14_…`, `CLAUDE.md`.
