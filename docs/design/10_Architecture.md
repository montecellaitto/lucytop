# 10 · LucyTop Architecture

Status: target architecture, from the approved design `08_Working_State_Design.md` · Dec 11 2026
Companion: `11_Agent_Development_Framework.md` (rules for agents building it)

> **Superseded by `52_Architecture_and_Communication.md` (Dec 16)** as the one-page picture of the system and the target for the next phase (session host, tools host, Mike, communication contracts). This doc is kept as history.

> **Updated by `23_Direction_Decisions.md` (Dec 13); where they conflict, 23 wins.** Lines changed for 23 are marked **(23)**. The diagram in §1 predates: Lucy Control (F8) as the master control plane (one view with sections: Decisions, Running, Activity, AI, Models·GPU, Context, Knowledge, Settings, Plans; a live leaf pane), Home's tile grid, Lucy (acts) and Luke (advises) in the AI column, the F12 global pause, the Decisions list over one action lifecycle, and opencode as a provider.
>
> **Superseded in part by 51 / 23 (Dec 14):** the mind's design is doc 51 (purpose: cheap emergent intelligence that reacts in real time to machine events; the mind is the intelligence, language models its voices). Luke is "Luke · plans" and leads Lucy's work (was "advises"); two numbers, accessibility and confidence, replace memory strength and maturity; the owner's forget erases the item and everything derived from it (was archive); the Laws of LucyTop (48) come first.

LucyTop is a **universal control plane** that lays over whatever computer it is installed on. It collects machine state, activity and experience **once**, into a single **collection plane**. Every interface reads from that plane: the dashboard, the CLI, Lazy, and any LLM of any provider. Most interaction is not through an LLM, so the plane works fully without one.

## 1. System diagram

```
                                   ┌───────────────────────────── USER ─────────────────────────────┐
                                   │ keyboard · mouse · CLI · natural language (voice later)         │
                                   └───────┬───────────────┬───────────────┬────────────────┬────────┘
                                           │               │               │                │
┌──────────────────────────── INTERFACES (tmux, terminal-first) ──────────────────────────────────────┐
│  Dashboard panes            CLI                  Lazy Terminal            Lucy (operator AI, F4)     │
│  Home F2 · Conn F3 ·        lucytop.py --…       real zsh + router        any MCP-capable agent      │
│  Rail F6 · Logs F7 ·        lazy …               + stateless LLM          (Claude Code by default)   │
│  detail views                                                                                        │
└───────┬──────────────────────┬─────────────────────┬──────────────────────────┬──────────────────────┘
        │ read                  │ read                │ read + journal           │ MCP tools (allowed profile)
        ▼                       ▼                     ▼                          ▼
┌──────────────────────────────────── COLLECTION PLANE ───────────────────────────────────────────────┐
│                                                                                                      │
│  STATE            ACTIVITY              EXPERIENCE                       STANDING CONTEXT            │
│  latest           journal (one          memories (decay / reinforce)     permanent prompts           │
│  history          timeline: keys,       recipes · skills                 context docs (user)         │
│  changes          commands, requests,   situations · shortcuts           state summary               │
│  metrics rollup   replies, approvals)   intent map · user profile          core (always) +           │
│  demand · beat    episodes              FTS5 index (+ optional embeds)     sections (on demand)      │
│                                                                          context recipes · overlays  │
│        state.sqlite3 (WAL, many writers, one collector per host)  +  knowledge/ (editable files)     │
└───────▲──────────────────────────────────────────────▲───────────────────────────────▲──────────────┘
        │ write (only the collector writes state)       │ write results (validated)      │ read/write
┌───────┴───────────────┐                    ┌──────────┴──────────────┐      ┌─────────┴──────────────┐
│ COLLECTOR             │                    │ TASK RUNNER             │      │ LLM GATEWAY            │
│ login service (on/off)│                    │ queue · triggers ·      │─────▶│ profiles → providers   │
│ or dashboard window   │                    │ budgets · one at a time │      │ claude · codex ·       │
│ demand-driven cadence │                    │ memory proposer ·       │      │ gemini · ollama ·      │
│ fallback: collect once│                    │ summary tuner · log     │      │ openai-compatible      │
└───────▲───────────────┘                    │ summary · optimizer     │      │ capability checks ·    │
        │                                    └─────────────────────────┘      │ usage → journal        │
┌───────┴─────────────── PLATFORM LAYER ────────────────────────┐             └────────────────────────┘
│ job registry (config) → adapter per OS                        │
│ psutil (common) · darwin (launchctl, scutil, …) · linux ·     │
│ ssh probe (stdlib python over one ControlMaster connection)   │
└───────▲───────────────────────────────────────────────────────┘
        │
   THIS COMPUTER  ·  REMOTE HOST (active SSH pane)
```

## 2. Layers and responsibilities

| Layer | Owns | Never does |
|---|---|---|
| Interfaces | Presentation, input, the user's approvals | Collect machine state themselves (except live re-checks before an action) |
| Collection plane | The single source of truth: state, activity, experience, standing context | Run models; run arbitrary commands |
| Collector | Scheduling jobs; writing state; heartbeat; demand | Serve UI; call an LLM |
| Platform layer | OS-specific collection, behind one row contract | Know about panels or models |
| Task runner **(23: own process, `--collector run --scope tasks`)** | Unattended, bounded LLM tasks with validated output; tool requests and commands become Decisions | Use a shell (a needed command goes to Lazy via Decisions); exceed its budget; run while paused (F12) |
| Lucy Control (F8) **(23)** | The master control plane: every background process visible and manageable; Decisions; AI wiring; live views | Apply anything an LLM wrote without the owner |
| LLM gateway | Provider-neutral calls, profiles, capabilities, usage accounting | Decide what is safe (LucyTop's code does) |

## 3. Data flow

**Machine state:**

```
job (platform adapter) ─▶ rows [(label, value)] ─▶ mask secrets ─▶ latest (+history/changes if state job,
                                                                       metrics rollup if metric job)
reader registers demand ─▶ collector raises that job to full cadence ─▶ reader shows rows + age
```

**One request in Lazy (stateless, built for speed):**

```
line typed ─▶ tier 0 fixed rules (command? request? write-a-command?)
          ─▶ tier 1 learned shortcut (established memory/recipe) ─▶ proposed command ─▶ Enter approval
          ─▶ tier 2 gateway(profile=stateless): summary core + retrieved memories/recipes + journal slice
                                              ─▶ PLAN/CHECK/FINDING/NOTE|COMMAND|ASK ─▶ approval
everything ─▶ journal (episode) ─▶ task runner may propose a memory at episode end
```

**Lucy (operator) on a task that touches the machine:**

```
brief() ─▶ summary core + changes since its cursor + relevant memories
         ─▶ deeper: summary(section), snapshot(section), changes(), recall()
         ─▶ act: dashboard_key/click (confirm guard), lazy_request (user approves), tasks()
```

## 4. Process model

| Process | Started by | Lifetime |
|---|---|---|
| `lucytop.py --collector run` (scopes `all`/`service` also serve the event bus on `<data_dir>/bus.sock` and end quiet journal episodes) | launchd LaunchAgent / systemd user unit (on by default), or a hidden tmux window when the service is off | Always / while the dashboard is open |
| Dashboard viewers (Home, Rail, Connections, Logs) | `main_page()` / `restore_main()` | tmux session |
| Lazy relay + zsh + helper | `--lazy` | tmux session or standalone `lazy` |
| Lucy operator agent + `lucy_mcp` (stdio) | `lucy_panes.py --launch C` | tmux session; its conversation is resumed |
| Task runner **(23)** | `lucytop.py --collector run --scope tasks` (same lifecycle machinery as the collector, its own lock and heartbeat) | While the collector runs |
| Task sessions | The task runner | One task |
| Luke **(23)** (plans and leads Lucy's work; was "advises") | `lucy_panes` launcher, its own saved conversation | tmux session |
| Native assistants (opt-in) | The user's own Claude Code / Codex / Gemini, with the read-only plane server registered by `--claude-access on` | The user's session |

Modules added in stage 2: `lucy_summary.py` builds the state summary (spec, core and sections, rebuilt by the collector after state changes) and serves `--summary`; `lucy_access.py` implements `--claude-access on|off|status` (the read-only `lucy_mcp.py --profile native` server and a SessionStart hook for the user's Claude Code); `lucy_plane.py` gained the history readers behind `--changes`, `--history` and `--metrics`. The collector writes `history`, `changes` and `metrics`; Control (F8) manages the summary spec, the store and the access.

Modules added in stage 3, part 1 (plan 19; names per doc 21): `plane/journal.py` (`lucy_journal`) records masked, size-capped entries into `journal`, grouped into `episodes` by a request key (Lazy's request id, a Lucy pane's turn) or a time gap; UI processes write through a bounded background queue (`record`), hooks and the collector write in their own transaction (`record_now`); `--journal [--since --source --episode]` prints the timeline. Sources: dashboard (views, selections, confirmed actions), lazy (requests, native commands and output, replies, model calls), lucy-claude (per-launch `UserPromptSubmit`/`Stop` hooks via `--journal-hook`, every MCP tool call), collector (one change-reference finding per step that changed rows), control (settings). `plane/bus.py` (`lucy_bus`): the `events` table stays the record; the collector's `Server` tails it and pushes matching topics to subscribers over `bus.sock` (non-blocking `selectors`; a slow client is dropped and resumes by id); with no server a subscriber polls the table, with no loss or duplicates; `--bus status|tail`, Lucy's read-only `events()`. `llm/gateway.py` (`lucy_llm`) with `llm/adapters/claude.py`: profiles in `llm.profiles` (role, provider, model, fallbacks, needs, timeout, byte caps) pick the adapter; every prompt and payload is masked and refused over `max_in_bytes`; each call is accounted in `llm_calls` (task = the Lazy request id), journaled and published as `llm.call`; `start()` returns a pollable handle. Lazy's answer and classify calls, the Logs summary and the optimizer go through it; Lucy's interactive panes and `lucy_access` do not (not stateless calls). Control's Services & Tasks gains Journal (`o` toggles recording, Enter opens the timeline) and Event bus rows; the AI view (AI Wiring) is plan 20.

## 5. Interaction roles (LLM-agnostic)

| Role | Conversation | Plane access | Default provider |
|---|---|---|---|
| Lucy (operator) | Persistent | Full allowed MCP profile; native shell/file tools ask per call **(23)** | claude (Claude Code) |
| Luke (planner; leads Lucy's work, Dec 14; was "advisor/planner") **(23)** | Persistent | Read-only plane tools; no action tools; hands execution to Lucy over the bus (`plan.handoff`) | claude (Claude Code) |
| Stateless (Lazy) | None, with full context per call | Context package from the gateway | claude `-p` (haiku for classify) |
| Task | For the task only | Read-only tools, inputs named by the task | config per task |
| Native assistant | The assistant's own | Read-only: brief, summary, changes, recall (opt-in) | whatever the user runs |

## 6. Trust and safety boundaries (in code, never delegated to a model)

1. Secret masking before anything is stored or sent.
2. Allowed-tool profiles per role. MCP tools never run arbitrary commands.
3. Lazy executes only after the user's Enter; it runs only allowlisted read-only checks.
4. The confirmation guard: no `y`, clicks or `Q` while a confirmation is on screen.
5. Actions re-check their target live before acting.
6. Tuning (summary spec, prompt overlays, context recipes, intent map) edits data only, is validated and versioned, ~~and auto-rolled back~~ **(23) and is only ever a draft the owner applies; a measured regression produces a rollback draft;** it never edits code or these rules.
7. The SSH probe is read-only, uses key authentication only, and runs only for a host with an active pane.
8. **(23)** One tool catalog in code (grades read / light / heavy / command) is the source of every role's allowed tools; background calls hold catalog tools only, their CLI built-in tools proven off by a no-tools canary; a tool beyond the grant is requested from the owner as a Decision.
9. **(23)** Every consequential action is one action record (proposed → approved → running → done/failed/unknown), tied to its exact arguments, re-checked before it runs, expiring; the Decisions section is its view.
10. **(23)** The F12 global pause stops the task queue, in-flight model calls, model loads and approved-but-unstarted actions, from any pane, with no model involved.
11. **(23)** No fallback moves to a metered or API-key provider unless the profile names it explicitly.

## 7. Where things live

| Path | What |
|---|---|
| `config/lucytop.yaml`, `config/data/*.yaml` | Tunables: intervals, cadence, budgets, profiles, providers |
| `config/prompts/*.md` | Base prompts (provider-neutral) |
| `config/lucy_runbook.md` | Operating book for the operator role |
| `<data_dir>/state.sqlite3` | State, activity, memories, versions, usage |
| `<data_dir>/knowledge/` | `context/*.md`, `recipes/*.yaml`, `prompts/*.md` overlays, `summary_spec.yaml` |
| `docs/design/` | PRD-derived docs, design 08, this file, the agent framework, plans |

## 8. Build order

| Stage | Delivers |
|---|---|
| 0 | Baseline measurement |
| 1 | Collection plane |
| 2 | Summary and history, plus opt-in native access |
| 3 | Journal, bus and LLM gateway (plan 19); tasks, Decisions, F12 pause, tool catalog, claude + ollama + openai-compatible (plan 20) **(23)** |
| 3a **(23)** | Platform layer for local Linux |
| 3b **(23)** | Home and Lucy Control rebuilt |
| 3c **(23)** | Model servers & GPU |
| 4 | Knowledge library |
| 5 | Learning and tuning loops |
| 6 | Remote hosts **(23: local Linux moved to 3a)**; codex, gemini and opencode as plugins once a working Claude version exists |

Details are in `08_Working_State_Design.md` §6.
