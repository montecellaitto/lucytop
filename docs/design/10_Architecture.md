# 10 · LucyTop Architecture

Status: target architecture, from the approved design `08_Working_State_Design.md` · Dec 11 2026
Companion: `11_Agent_Development_Framework.md` (rules for agents building it)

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
| Task runner | Unattended, bounded LLM tasks with validated output | Use a shell; exceed its budget |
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
| `lucytop.py --collector run` | launchd LaunchAgent / systemd user unit (on by default), or a hidden tmux window when the service is off | Always / while the dashboard is open |
| Dashboard viewers (Home, Rail, Connections, Logs) | `main_page()` / `restore_main()` | tmux session |
| Lazy relay + zsh + helper | `--lazy` | tmux session or standalone `lazy` |
| Lucy operator agent + `lucy_mcp` (stdio) | `lucy_panes.py --launch C` | tmux session; its conversation is resumed |
| Task sessions | Task runner inside the collector | One task |
| Native assistants (opt-in) | The user's own Claude Code / Codex / Gemini, with the read-only plane server registered by `--claude-access on` | The user's session |

Modules added in stage 2: `lucy_summary.py` builds the state summary (spec, core and sections, rebuilt by the collector after state changes) and serves `--summary`; `lucy_access.py` implements `--claude-access on|off|status` (the read-only `lucy_mcp.py --profile native` server and a SessionStart hook for the user's Claude Code); `lucy_plane.py` gained the history readers behind `--changes`, `--history` and `--metrics`. The collector writes `history`, `changes` and `metrics`; Control (F8) manages the summary spec, the store and the access.

## 5. Interaction roles (LLM-agnostic)

| Role | Conversation | Plane access | Default provider |
|---|---|---|---|
| Lucy (operator) | Persistent | Full allowed MCP profile | claude (Claude Code) |
| Stateless (Lazy) | None, with full context per call | Context package from the gateway | claude `-p` (haiku for classify) |
| Task | For the task only | Read-only tools, inputs named by the task | config per task |
| Native assistant | The assistant's own | Read-only: brief, summary, changes, recall (opt-in) | whatever the user runs |

## 6. Trust and safety boundaries (in code, never delegated to a model)

1. Secret masking before anything is stored or sent.
2. Allowed-tool profiles per role. MCP tools never run arbitrary commands.
3. Lazy executes only after the user's Enter; it runs only allowlisted read-only checks.
4. The confirmation guard: no `y`, clicks or `Q` while a confirmation is on screen.
5. Actions re-check their target live before acting.
6. Tuning (summary spec, prompt overlays, context recipes, intent map) edits data only, is validated, versioned and auto-rolled back; it never edits code or these rules.
7. The SSH probe is read-only, uses key authentication only, and runs only for a host with an active pane.

## 7. Where things live

| Path | What |
|---|---|
| `config/lucytop.yaml`, `config/data/*.yaml` | Tunables: intervals, cadence, budgets, profiles, providers |
| `config/prompts/*.md` | Base prompts (provider-neutral) |
| `config/lucy_runbook.md` | Operating book for the operator role |
| `<data_dir>/state.sqlite3` | State, activity, memories, versions, usage |
| `<data_dir>/knowledge/` | `context/*.md`, `recipes/*.yaml`, `prompts/*.md` overlays, `summary_spec.yaml` |
| `development_docs/` | PRD-derived docs, design 08, this file, the agent framework, plans |

## 8. Build order

| Stage | Delivers |
|---|---|
| 0 | Baseline measurement |
| 1 | Collection plane |
| 2 | Summary and history, plus opt-in native access |
| 3 | Journal and LLM gateway (all providers) |
| 4 | Knowledge library |
| 5 | Learning and tuning loops |
| 6 | Platform layer and remote hosts |

Details are in `08_Working_State_Design.md` §6.
