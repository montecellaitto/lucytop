# 24 · Design: tasks, Decisions, tools and local models (Stage 3, part 2 = plan 20)

Status: **revision 2, approved by the owner Dec 13 2026** (with the §7 calls, the new MCP tools in §4.9, and a PostToolUse recording hook in Lucy's launch) · input to `20_Plan_Stage3_Tasks_Providers_Context.md`
Rests on `23_Direction_Decisions.md` (owner decisions, Dec 13) and `25_Consistency_Check.md` §C–D. Read with `10_Architecture.md`, `11_Agent_Development_Framework.md`, `12_Nomenclature.md` and plan 19 (with its "Updated Dec 13" box).

**Base and build order:** plan 20 starts after (1) Stage 2 was merged with the `src/lucytop/` restructure (e5afb63; docs in `docs/design/`), then (2) plan 19 is built. Everything plan 20 uses (gateway, bus, journal, summary, store budget, installer's provider registry) exists by then.

**Modules** (doc 21 layout): new subpackage `src/lucytop/llm/` (gateway, adapters, tool catalog, recipes). The gateway is `llm/gateway.py` (approved in 23) so the gateway, adapters and catalog sit together (owner to confirm, §7). Plan 19's journal and bus stay `plane/journal.py`, `plane/bus.py`.

## 1. Intent

LucyTop is the master control plane: one place to do everything, with any model plugged in and nothing an LLM writes applying itself. Plan 19 gives the bus, the journal and the gateway with `claude`. Plan 20 adds what makes background AI work **visible, controllable and safe**:

- **tasks**: unattended LLM jobs with triggers, budgets and validated output, run by their own process;
- **one action lifecycle** behind a **Decisions** list: everything that waits on the owner, in one place;
- the **F12 global pause**;
- one **tool catalog**, and **elevation** (a task that needs more asks the owner);
- **local models** over HTTP (`ollama`, `openai-compatible`) beside `claude`, and the **plugin contract** that codex, gemini and opencode will use later;
- **context recipes** with a **preview**.

## 2. Goals, non-goals, anti-goals

**Goals**
1. Every background profile (Lazy answer and classify, log summary, optimizer, tasks) can use claude, ollama or an openai-compatible server, chosen or as a fallback, with no code change and no loss of capability (a provider that can't do what the role needs is refused, with the reason).
2. Everything waiting on the owner is one action row, listed in Decisions, approved or rejected one way.
3. F12 stops all background AI work at once, from any pane, with no model involved.
4. A background model never holds a tool LucyTop didn't grant; a needed one becomes a Decision.
5. The log summary and the optimizer run as tasks; new tasks are config.
6. The owner can see exactly what a profile would send a model now (preview).

**Non-goals (later plans)**
- The Home and Lucy Control rebuild (sections, tile grid, leaf pane, live views, Luke). Plan 20 builds the data and functions those sections will render, and shows them in today's panes in the meantime (§4.9).
- codex, gemini, opencode adapters (plugins after a working Claude version); Lucy/Luke on other CLIs.
- Model servers & GPU control (pull, load, unload). Plan 20 only *calls* a running server; one that isn't running is unavailable.
- Memories, knowledge, tuners (stages 4–5). The multi-provider test bench (deferred).

**Anti-goals**
- A background model reads a file, runs a command or fetches a page LucyTop didn't hand it.
- A task changes a setting, prompt, spec or recipe by itself, or anything rolls back by itself.
- A pane, the Lazy relay or the collector waits on a task, a provider or a Decision.
- A second approval mechanism beside the action lifecycle.
- Stored credentials, or a silent switch to a metered/API-key provider.

## 3. Approaches (decided)

| Question | Chosen | Rejected |
|---|---|---|
| Where the task runner lives | Its own process, `lucytop.py --collector run --scope tasks`, on the collector's lifecycle machinery (owner) | A thread in the collector (breaks "the collector never calls an LLM"); a separately written service |
| What tools a background model gets | LucyTop catalog tools only; more is asked for as a Decision (owner) | The CLI's built-in tools |
| How approvals work | One action record and lifecycle; Decisions is its view (owner) | Design 24 rev 1's separate `approvals` table (a sixth mechanism) |
| Which providers in plan 20 | claude + ollama + openai-compatible; plugin contract for the rest (owner) | All five CLIs now (lockdown work for codex/gemini before anything works) |
| Commands a task needs | Handed to Lazy for the owner's Enter (owner) | The runner running a shell |

## 4. Design

### 4.1 Modules

| Module | Holds |
|---|---|
| `llm/gateway.py` | Plan 19's gateway, extended: grants, elevation, pause check, metered-fallback rule |
| `llm/adapters/claude.py`, `llm/adapters/http.py` | `ClaudeCLI` (plan 19), `Ollama`, `OpenAICompatible` |
| `llm/plugins.py` | The adapter plugin contract and loader (§4.3) |
| `llm/tools.py` | The tool catalog (security list) and dispatcher |
| `llm/recipes.py` | Context recipes, sources registry, cache, preview |
| `plane/actions.py` | The action lifecycle: create, list, approve, reject, expire, run, record |
| `plane/tasks.py` | Task definitions, queue, triggers, runner loop |
| `plane/pause.py` | The global pause flag |
| `ui/control.py`, `lucy/mcp.py`, `cli.py` | Interim views, MCP tools, the F12 binding |

Only `llm/` builds provider argv or opens provider connections (plan 19's guard test extends to the package). Every new module is added to `tests/structure/module_map.yaml` (the structure guard fails on an unmapped `.py`), with tests mirrored under `tests/llm/` and `tests/plane/`.

### 4.2 Providers in plan 20

| Adapter | Transport | Tools | Caps |
|---|---|---|---|
| `claude` | `claude -p` (plan 19 argv, sandbox flags in code); with a grant: `--mcp-config` pointing only at the task tool server, `--allowedTools` = the grant | none built-in (`--tools ""`) | notools, catalog, json, sessions, stream |
| `ollama` | HTTP `POST /api/chat` | none unless LucyTop sends tool definitions | notools, local, json, stream; catalog when the model supports tool calling (asked of the server) |
| `openai-compatible` | HTTP `POST {base}/chat/completions` | same | notools, json, stream; local when the base is loopback; catalog when the server accepts `tools` |

- **One registry:** `config/data/llm_providers.yaml` (Stage 2 Task 15; shape `providers: [{name, cli?, probe?, count?, now, later}]`) is the seed list of providers and model servers; endpoints are probed (`/api/tags`, `/models`), never assumed. Plan 20 adds a stable `id:` per entry (claude, codex, gemini, ollama, lmstudio, llamacpp, vllm) that profiles reference, and a static `billing:` default (§6a.5). The installer only reads this file (repo `config/` is never written at runtime); its detection results stay in `<data folder>/install.json`. The same list later serves Models·GPU.
- **No credentials stored.** A server that demands a key shows "needs auth — not supported".
- **Metered rule:** a fallback never moves to a metered or API-key provider unless the profile names it explicitly; the gateway refuses an implicit switch and says so.
- **Capability parity:** each background profile locks `needs: [notools]` (in `DENIED`); a profile with tools needs `catalog`; a provider without `catalog` gets the granted read tools' output as text in the payload instead (the recipe does it, §4.7), so the role loses nothing.

### 4.3 The plugin contract (for codex, gemini, opencode later)

A provider plugin is a module under `llm/adapters/` registered in `llm/plugins.py` and enabled in config. It declares `name`, `caps`, `available()`, and either `argv()` (CLI) or `request()` (HTTP), plus, for CLIs, its lockdown (deny-all policy, read-only sandbox, scratch cwd and config, a link to the CLI's own login file, never a copy). **Before any background profile may use a CLI plugin, it must pass the no-tools canary:** a planted file in its scratch folder must not be readable through it (canary text absent, no tool-call events). Plan 20 ships the contract, the loader and the canary harness, tested against fake CLIs (one that leaks, one that doesn't); no real codex/gemini/opencode adapter.

### 4.4 The tool catalog (security list, in code)

One table in `llm/tools.py`: name, purpose, **grade**, roles allowed, implementation. Changing it is a code change the owner approves.

| Grade | Meaning | Examples |
|---|---|---|
| `read` | reads the plane only; masked; bounded | `summary`, `brief`, `changes`, `journal_slice`, `events`, `task_result`, `decisions` |
| `light` | reversible runtime change | (Models·GPU plan) `model_load`, `model_unload` |
| `heavy` | spends, deletes or reaches outside the plane | `read_file(path)`; (later) `pull_model`, `server_start/stop` |
| `command` | a shell command a model wrote | `run_command(cmd)`: never run by LucyTop's background code |

- **Lazy:** none (its CHECK stage and Enter approval are unchanged).
- **Task:** the `read` tools its definition names.
- **Lucy:** `ALLOWED` is generated from the catalog (content unchanged except what 23 approved). Native shell/file tools ask per call (23).
- **Native assistant:** `brief`, `summary`, `changes`, `recall`.

A task's grant is served by a **task tool server**: `lucy/mcp.py --profile task --grant a,b --run <id>` (stdio, started by the gateway per call), exposing the grant plus `request_tool`.

### 4.5 Actions and Decisions (one lifecycle)

**The record** (`actions` table in the store):
`id, kind, title, risk, source (task run / lucy / luke / lazy / optimizer / tuner / owner), payload (masked JSON: tool+args, draft ref, command text…), args_hash, target_base (for drafts: the target's hash), created, expires, state, decided_at, decided_by (control / lucy-prompt / lazy), result_ref, journal_id`.

- **Kinds** (23's icons): `draft ✎`, `tool ⚙`, `model ⬇` (later), `command ▶`, `rollback ↺`, `shortcut ★` (later), `optimizer ◆`.
- **Risk:** `safe` (green), `spends` (yellow), `deletes` (red); set by the kind and the catalog grade, never by a model.
- **States:** `proposed → approved | rejected | expired → running → done | failed | unknown`; `stale` when the target or arguments changed since (can't be approved; says why).
- **Rules:** approval binds to `args_hash` and `target_base`; the action is re-checked just before it runs; nothing runs while paused (§4.6); every transition is journaled and published (`action.*` on the bus).

**Who writes action rows in plan 20:**
- task elevations (`tool ⚙`, `command ▶`);
- tasks whose destination is `draft` and Lucy's `propose()` (`draft ✎`): the draft stays a file in `<data>/drafts/`; the row references it, and applying it is the existing `lucy_settings` path;
- the optimizer (`optimizer ◆`): its proposals become action rows; approving one runs its existing apply (its own `pending` table becomes an internal detail);
- rollback drafts (`rollback ↺`) when a tuner exists (stage 5; the kind is defined now).
- Lucy's native tool calls and `dashboard_confirm` answers are **recorded** as actions already decided (`decided_by: lucy-prompt`), via plan 19's hooks, so the history is complete.

**Deciding** (one function per verb, used by every door):
- `actions.approve(id, by)`, `actions.reject(id, by)`, `actions.list(states, kinds)`.
- **Control:** until the rebuild, today's Meta Prompter pane becomes the interim **Decisions** list (it already lists drafts): every kind, icon, risk word and colour, state marker, Enter detail in leaf, `a` approve, `x` reject, `e` edit a draft. The F8 heal and pane keys stay.
- **Lucy:** `decisions()` (read, pre-allowed); `approve(id)` / `reject(id)` always-ask, so Claude Code shows the owner the exact action. `command ▶` rows refuse approval through Lucy ("approve commands in Lucy Control").
- **Lazy:** approving a `command ▶` row puts the command into Lazy's prompt (as `lazy_request` does today) with argv, cwd and host recorded; the owner's Enter runs it, and the row moves to `done`/`failed` from Lazy's exit status.
- **Home:** the tmux status line shows `⚖ n` (yellow when something expires soon, red when a `deletes` row waits); clicking it, or F8, opens Decisions.

### 4.6 The F12 global pause

- `plane/pause.py`: a flag in the store (`paused_at`, `by`), published as `pause.on` / `pause.off`.
- **Checked before every dispatch:** the task runner (no new runs), the gateway (`start()` refuses with outcome `paused`), action runs (approved ones wait), and later model loads.
- **On pause:** in-flight gateway calls are cancelled (process group, plan 19's sequence); running tasks end `cancelled: paused`.
- **Not paused:** the collector, viewers, Lazy's native shell, the owner's own keys.
- **F12** (free in LucyTop today; the key is a setting, `ui.pause_key`, in case a terminal reserves F12) is a tmux root key (`bind -n F12`) set by `main_page()`/`restore_main()` on both windows, calling `lucytop.py --pause toggle` (no curses, no model). Also `--pause on|off|status` on the CLI, a row in Services & Tasks, and MCP `pause()` (always-ask).
- **Shows:** `⏸ PAUSED` in the tmux status line of both windows.

### 4.7 Tasks and the runner

**Definitions:** `config/data/tasks.yaml` (base), overridable per key through `lucy_settings`; Lucy can only draft them.

```yaml
log_summary:
  prompt: log_summary
  profile: log_summary
  recipe: log_summary
  trigger: {event: logs.batch}   # or {every: s}, {demand: name}, {after: task}
  tools: []
  output: {schema: log_summary}
  destination: result            # result | draft (kind + target fixed here)
  budget: {calls_per_day: 200, in_bytes_per_day: 20000000}
  enabled: true
```

- **Triggers** coalesce; `demand` runs go first; one call at a time (`tasks.concurrency: 1`). Over budget: not started, recorded once per day.
- **Nothing spends on a timer by default:** shipped tasks use `event` or `demand` triggers only.
- **Validation before storing:** schema, size, masking again on output; `draft` destinations also pass `lucy_drafts` validation. Invalid output stays in the run record only.
- **Destinations:** `result` (table `task_results`) or `draft` (a `propose()` draft plus its action row). Nothing else.
- **Elevation:** `request_tool(name, args, why)` on the task tool server (or a `need` block in JSON output for providers without tool calling) creates a `tool ⚙` action; the run waits (`waiting`) without holding the run slot. Approved: LucyTop runs that one tool call itself through the catalog and resumes the run with the masked result. Rejected or expired (`tasks.approval_ttl`): the run resumes with "not approved" and must finish without it. A `command` request creates a `command ▶` action handed to Lazy; the run resumes with "handed to the owner". "Always allow this tool for this task" is a separate key that writes a `draft ✎` changing the task's grant; `command` can never be granted.
- **Runs** are journal episodes; `task.started/waiting/finished` events.
- **Process** (superseded in part by 23 "Next phase approved": a child the collector supervises, no second login service; see plan 20): `--collector run --scope tasks`, its own lock `collector-tasks.lock` and heartbeat scope `tasks` (`alive(db, host, max_age, scope)` already takes a scope). It runs whenever the collector runs, kept alive by the same `ensure_collector()` path (window or login service). The login service gets its **own label key** `collector.tasks_label`, protected by `plane/service.py` `refusal()` like `collector.label`, with a test-label variable `LUCYTOP_TASKS_LABEL` beside `LUCYTOP_COLLECTOR_LABEL`; `install.json` records a **list** of services (not one `service`/`service_previous`), and install, upgrade and uninstall handle both. `--collector off` stops both. The conftest live-collector guard (`pgrep -f "lucytop.py --collector run"`) already covers this process.

**First tasks:**
- **log_summary:** the Logs pane publishes `logs.batch` events (masked, capped lines with ids); its Live summary panel shows the latest `task_results` row with its age. With the runner off or paused it says so; the pane no longer runs its own model call.
- **optimize:** `lazy optimize` queues the task ("queued; see `lazy optimize list`"; `--wait` blocks the CLI only). Its proposals become `optimizer ◆` actions.

### 4.8 Context recipes and preview

A recipe lists a profile's payload sources in order, each with a byte cap, plus a total budget. Base recipes in `config/data/context_recipes.yaml`; overrides through `lucy_settings`; Lucy drafts only.

- **Sources** (registry in `llm/recipes.py`): `summary.core`, `summary.section:<name>`, `summary.matched`, `journal.slice`, `changes`, `events`, `runbook`, `terminal.recent`, `task_result:<task>`, `tool:<read tool>`. Unknown source = invalid recipe. Each source is masked and cut at a line boundary; an empty source says so in one line.
- **Cached** per source until a bus event that changes it (`summary.built`, `journal.*`, `changes.*`).
- **Lazy's default recipe reproduces today's payload** (a test compares them byte for byte), so nothing changes until a recipe is edited.
- **Preview:** the exact masked payload a profile would send now, bytes per source and total against the budget, in leaf; `preview(profile)` for Lucy (read).

### 4.9 Where it shows (interim, until the rebuild)

Each item is a **data function** the rebuilt sections will reuse; until then it renders in today's panes:

| Rebuild section | Data | Interim place |
|---|---|---|
| Decisions | `actions.list` | Meta Prompter pane → interim Decisions list (§4.5) |
| Running | task runner row, tasks (trigger, last/next run, budget), journal and bus rows (plan 19), pause | Services & Tasks |
| AI | role rows: provider/model, fallbacks, ready or why not, usage; recipe and preview | Services & Tasks (plan 19's profile rows), preview via Enter → leaf |
| Activity | journal timeline | Services & Tasks → journal row → leaf |

Keys follow the one grammar (23): Enter open, `e` edit, `=` set, `o` on/off, `g` run now, `s` stop, `a` approve, `x` reject, `?` ask Lucy, F12 pause. No new meanings for `p`, `t`, `f`, `c`.

**Lucy (MCP, both doors):** `tasks()`, `decisions()`, `providers()`, `preview(profile)` read; `task_run(name)` and `task_cancel(run)` pre-allowed (spend only within the owner's budget); `approve`, `reject`, `pause` always-ask. Edits to tasks, recipes and profiles are `propose()` drafts.

### 4.10 Settings and store

- `config/lucytop.yaml`: `tasks.concurrency`, `tasks.approval_ttl`, `tasks.daily_calls`, `tasks.result_days`, `log_summary.min_interval`, `actions.expire_default`, `actions.retention_days`, `llm.canary_seconds` (plugins), `ui.icons` (kind icons with ASCII fallbacks), profiles' locked `needs: [notools]`.
- `config/data/tasks.yaml`, `config/data/context_recipes.yaml`, `config/schema/tasks/*.json`.
- **Store budget (Stage 2's `store:` block: `max_mb`, `evict_order`, `table_max_mb`, tiered retention):** new tables `task_runs`, `task_results`, `actions` (closed rows only), and plan 19's `journal`, `episodes`, `llm_calls` get `evict_order` entries and retention keys. **Open actions (`proposed`, `approved`, `running`) are never evicted:** a code-level protection in `plane/store.py`, like active versions, not a config entry.
- All listed in `config/schema.yaml` and `config/README.md`.

## 5. Constraints

Never freeze (panes read the store; actions via Control's pool). Discover, don't hard-code (servers, models, CLI paths). Mask before every send, store, journal entry and event, and again on tool results and task output. Security lists in code: the catalog, grades, role holdings, adapter argv, `needs: notools`, the metered rule, the command rule, the pause check. Tests: fake CLI and fake HTTP server; never the live session or the real data folder. **Any test that starts a service or a second collector scope runs under the shbox-style sandbox** (failing `curl`/`launchctl`/`systemctl`/`sudo` first on PATH, scratch HOME, test labels for both scopes): on Dec 13 a test escaped and booted out the owner's real collector service.

## 6. Left to the builder

Table schemas and indexes; trigger coalescing details; recipe cache keys; leaf layouts for run, action and preview views; the second service label's name; how the interim Decisions list sorts and filters.

## 6a. Settled after the builder check (Claude's calls, owner may correct)

1. **Resuming after an elevation:** the waiting call **ends**; the run stores its messages so far (masked) in `task_runs`, and on approval, rejection or expiry the runner starts a **new call** that replays them plus the result. This works the same for every adapter (claude `-p` keeps `--no-session-persistence`) and never holds the slot or a process across `approval_ttl`. Each resume is a new gateway call and counts against the task's budget.
2. **What F12 pauses, by source:** background work only: the task runner, task gateway calls, Luke→Lucy handoffs (they queue), and execution of approved actions. **Not paused:** anything the owner starts interactively: Lazy requests (answer and classify), the owner's conversations with Lucy and Luke, the owner's own keys. The gateway checks the pause by `source` (`task`, `handoff`, `action` are paused; `lazy`, `lucy`, `luke`, `control` with the owner at the keys are not).
3. **Who carries out an approved action:** drafts apply at once, in the approving process, through `lucy_settings` (approving *is* the owner's act). `command ▶` goes to Lazy (§4.5). Every other kind is executed by the **task runner**, which picks up `approved` rows, re-checks them and runs them; while paused they stay `approved` (shown as "approved · waiting for resume"). An interrupted run is marked `unknown` by the runner on restart and never retried by itself.
4. **Recipes and Lazy's JSON:** Lazy's per-request fields (request, conversation, scratchpad, selection) stay a fixed frame outside the recipe; the recipe fills the **context fields** as keyed JSON (`machine_reference`, `journal`, `changes`…), each source capped as text *before* encoding, so the JSON is never cut. The byte-for-byte test compares the whole encoded payload.
5. **"Metered" is data, not a guess:** each entry in `llm_providers.yaml` carries a static default `billing: subscription | local | metered | unknown` (claude `subscription`; loopback servers `local`). At availability time the gateway may only make it **stricter**: an API-key variable in the environment (e.g. `ANTHROPIC_API_KEY`) or a non-loopback base makes it `metered`; `unknown` is treated as metered. The result shows on the provider's row. The gateway refuses a fallback whose billing is `metered`/`unknown` when the primary isn't, unless that fallback entry says `allow_metered: true`. Test: a profile with a metered fallback and no flag → refused with the reason.

## 7. Calls made by Claude (owner may correct)

1. The gateway is `src/lucytop/llm/gateway.py` (decided).
2. The Logs pane loses its own model child; with the runner off it says so.
3. `task_run`/`task_cancel` are pre-allowed for Lucy (within budget).
4. Today's Meta Prompter pane becomes the interim Decisions list until the rebuild.
5. Shipped tasks never trigger on a timer.
6. Lucy's native tool calls and `dashboard_confirm` answers are recorded as already-decided actions, so Decisions' history is complete.
7. The test bench is deferred; preview stays.
