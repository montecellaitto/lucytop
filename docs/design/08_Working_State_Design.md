# 08 · LucyTop Context: the collection plane and what it holds

Status: approved design, revision 2 · Dec 11 2026 · Background in `07_Brainstorm_Log.md` §2a

> **Superseded in part by `23_Direction_Decisions.md` (Dec 13).** Where they conflict, 23 wins. Changed lines below are marked **(23)**. Main changes: drafts only, forever (no auto-apply or auto-rollback); the task runner is its own process; every provider is swappable (claude default; ollama/openai-compatible in plan 20; codex, gemini, opencode later as plugins); one Decisions list and action lifecycle; F12 global pause; Lucy Control and Home rebuilt (§5.13 below is the earlier version); Lucy (acts) and Luke (advises); local Linux support before stage 6.
>
> **Superseded in part by 51 / 23 (Dec 14):** the mind's design is doc 51 (purpose: cheap emergent intelligence that reacts in real time to machine events; the mind is the intelligence, language models its voices). Luke is "Luke · plans" and leads Lucy's work (was "advises"); two numbers, accessibility and confidence, replace memory strength and maturity; the owner's forget erases the item and everything derived from it (was archive); the Laws of LucyTop (48) come first.

## 1. Why

When Claude is given an ordinary task, such as moving a directory, it first spends about 20 seconds getting oriented. It runs dozens of commands, writes small scripts and pieces the results together, because it doesn't know the computer it's on. The owner's fix: "have that avaiable already and the current state of the computer details the hisotry giving context so you dont have to build it."

**What LucyTop and Lucy Claude are:**
- LucyTop is the universal control plane, and it must lay over whatever computer it's installed on.
- Lucy Claude is the AI interface to it, and it is the base. Its work isn't always about the machine: often it's coding a project with the machine as the workbench, and sometimes it's over a remote connection.

**The core idea:** the knowledge lives in LucyTop, not in any Claude or Lazy conversation. It covers four things:

1. **Machine state:** the data streams.
2. **Activity:** what the user did by hand in LucyTop and Lazy, and what Lucy Claude and Lazy answered.
3. **Experience:**
   - recipes and skills;
   - ways to recognise situations;
   - shortcuts;
   - cause-and-effect memories that are learned automatically, fade over time and are reinforced when they prove right.
4. **Standing context**, which exists outside any conversation:
   - permanent prompts;
   - permanent context documents;
   - a comprehensive summary of the computer's state.

The owner calls the layer that collects all this once, for every view and panel to draw from, the **collection plane**.

## 2. Where we are

| Part | Today |
|---|---|
| Home (F2) and Rail (F6) | Each runs `overview()` with its own `lucy_metrics.Samples`: two schedulers running the same jobs |
| Connections (F3) | `lucy_connections.collect()` in its own loop |
| Lucy Claude `snapshot`/`report` | Starts `lucytop.py --snapshot`, which runs every job again from scratch |
| Lazy's context | Built for each request from separate sources: `activity_log`, `reviewed_guidance` (`catalog.sqlite3`), `machine_reference` (`Machine.md`), `terminal_results`, `conversation` (a per-slot JSON file) |
| State summary | `Machine.md`, rebuilt after most Lazy commands. It is **910 KB (about 225K tokens)**: comprehensive, but with no priorities and far too large to load |
| Situation recognition | `lazy_route.py` with `config/data/lazy_route.yaml`: fixed rules that decide command, request or "write me a command". Lazy only |
| Learning | `lazy_optimize.py` with `optimize_recipe.yaml` turns past examples into reviewable guidance |
| Lucy Claude's knowledge | The runbook (Markdown) and the system prompt. Its replies exist only in Claude Code's transcript `.jsonl` files |
| Dashboard actions | Not recorded |

**What helps:**
- Every dashboard job returns the same shape, a list of `(label, value)` rows.
- Job intervals live in `config/lucytop.yaml` under `intervals.jobs`.
- SQLite 3.55 with FTS5 is available.

**What's missing:**
- Only `sensors_probe` checks the OS; about 14 files call macOS tools directly.
- There's no remote support, no change history and no shared timeline.

## 3. Goals, non-goals, anti-goals

**Goals**
1. **Single collection.** Each piece of machine state is collected once. Every view, panel and AI client reads it.
2. **Ready orientation.** Lazy and Lucy Claude start every request with a compact, current summary. They fetch deeper sections only when the task needs them.
3. **Every reading shows its age.** Stale data is never passed off as current, and gaps are stated.
4. **History.** The store records what changed and when.
5. **One activity timeline** across the dashboard, Lazy and Lucy Claude.
6. **Experience that grows on its own.**
   - Memories are recorded automatically, and the user can also add them explicitly.
   - They fade unless reinforced, and are found by search (RAG).
   - Established ones become shortcuts that need no model call.
7. **A standing context that tunes itself.** The summary's format is standard and machine-readable. A prompt keeps improving what it contains, balancing what's needed right away against length and speed.
8. **Any computer, and remote machines.** A platform layer sits underneath; remotes are read over SSH with nothing installed.

**Non-goals (for now)**
- A separate vector database server. Vectors live in SQLite.
- Full Linux or Windows parity for the macOS-only detail views.
- Learning to drive unfamiliar applications (later PRD phases).

**Anti-goals: these count as failure even if the code works**
- The collector uses more CPU than Home and Rail together do today.
- The summary, journal or memory store grows without bound, or the summary core exceeds its budget.
- Claude trusts old data without knowing its age.
- Lazy or Lucy Claude stops working when the dashboard or collector isn't running.
- Learning spends noticeable model usage. It has a daily budget in config.
- The tuning loop silently makes the summary worse. Every change is validated, versioned and reversible, and the effect is measured.
- Any host, device or path gets hard-coded.
- Secrets reach the store, the journal, memories or a prompt.
- An LLM edits code or security rules.

## 4. Approaches considered

| | Approach | Trade-off | Outcome |
|---|---|---|---|
| A | **One collector writes a shared SQLite store that everything reads; the activity journal, experience and standing context live in the same plane** | The most work, and every reader has to move over. It is the only option that unifies collection and context and carries remote machines and other OSes | **Chosen by the owner** |
| B | Each pane keeps collecting and also writes to the store | Collection stays duplicated, no one owns freshness, no remote machines | Rejected |
| C | Briefing file only | Quick, but unifies nothing | Rejected (the briefing lives on in A) |

## 5. Design

### 5.1 Overview

```
 platform adapters ─┐                       ┌─ state ────── latest · history · changes · metrics rollup
 (psutil, darwin,   ├─▶ collector ─────────▶│
  ssh probe)        │   (login service)     ├─ activity ─── journal · episodes
 job registry ──────┘                       │      ▲ dashboard actions, Lazy, Lucy Claude hooks, MCP calls
                                            ├─ experience ─ memories (decay/reinforce) · recipes/skills ·
                                            │               situations/shortcuts · FTS (+ optional embeddings)
                                            └─ standing ─── prompts · context docs · state summary (core + sections)
                                                   │
          readers: Home · Rail · Connections · Lazy · Lucy Claude (MCP) · CLI
```

Data lives in `paths.data_dir`. `state.sqlite3` holds the state, activity and memories. A `knowledge/` folder holds human-editable files. Everything is kept 0600 or 0700 via `lazy_baseline.private`.

### 5.2 Collector (machine state)
- **What it is:** the `Samples` scheduler, lifted into its own process, `lucytop.py --collector`. An `fcntl` lock keeps it to one instance.
- **Always on, but it can be turned off** (owner decision).
  - It runs as a per-user login service: a launchd LaunchAgent on macOS, a systemd user unit on Linux. It never runs as root.
  - `lucytop.py --collector on|off|status`, and `collector.background` in `config/lucytop.yaml`.
  - With the service off, LucyTop runs it in a hidden tmux window while the dashboard is open.
  - With neither running, any reader collects what it needs once and writes it to the store.
  - Gaps are recorded, so readers can say "no data from … to …".
- **Cadence:**
  - When no one is watching, only `state` jobs run, at a floor rate set in config (minutes).
  - Readers register `demand` with a short time-to-live, and the collector runs those jobs at their full `intervals.jobs` rate.
  - The refresh key sets a "collect now" demand flag.
- **Exit tracking:** the collector owns `exit_seen` and `exit_log`, so Claude sees service exits too.

### 5.3 Store: machine state
- **File:** WAL mode, single writer.
- **Tables (indicative):**

  | Table | Holds |
  |---|---|
  | `hosts` | id, name, kind (`local`, `ssh`), platform, last_seen |
  | `latest` | host, job, collected_at, expires_at, rows, extra (e.g. `WorkloadRows.usage`), error, source |
  | `history` | host, job, at, rows; written only when the content changes |
  | `changes` | host, job, at, kind, label, before, after |
  | `metrics` | per-minute rollups (min, average, max) for `metric` jobs |
  | `demand` | reader, host, job, until |
  | `heartbeat` | collector, at |
  | `cursors` | client, host, last change seen |

- **`state` vs. `metric`:** each job is tagged one or the other in config.
  - `state` jobs record row-level changes: ports opened, containers started, apps installed, disks mounted.
  - `metric` jobs (CPU, memory, GPU, activity, top-N rows) only feed rollups.
- **Retention:** set in config.
- **Masking:** before anything is stored, only actual secret values are masked, using the targeted redactor in `lazy_terminal`. The rest of the value stays readable.

### 5.4 Activity journal
- **One timeline of entries.**
  - Columns: `journal(id, at, host, source, kind, episode, text, refs)`.
  - `source` is `dashboard`, `lazy`, `lucy-claude`, `collector` or `user`.
  - `kind` is one of: action, command, output, request, reply, finding, approval, error.
- **Where entries come from:**
  - **Dashboard viewers:** views opened, items selected, and confirmed actions such as quit, kill or restart, with their target.
  - **Lazy:** each request, the plan, the checks run, the findings, drafted and executed commands with exit codes and output excerpts, and the answers. This mirrors what Lazy already traces into `catalog.sqlite3`.
  - **Lucy Claude:**
    - Claude Code hooks added to its existing launch `--settings` (`UserPromptSubmit`, `Stop`) record each prompt and the final reply.
    - `lucy_mcp` records every tool call it serves.
    - If hooks aren't available, an incremental reader of the transcript `.jsonl` file takes over.
  - **Collector:** notable state changes, added as references, not copies.
- **Episodes:** related entries are grouped by request id, or by a time gap when there is no request id. An episode is the unit that memories learn from.
- **Rules:**
  - Masked like the store, and size-capped per entry.
  - Retention is set in config.
  - `journal.enabled` and per-source switches turn recording off.
  - Recorded text is data, never instructions.

### 5.5 Experience: the knowledge library
- **Human-editable files** in `knowledge/`:
  - `recipes/*.yaml`: recipes and skills.
    - Fields: id, intent patterns, situation signals, steps (checks, MCP tools, or commands to be approved), verification, read-only flag, maturity.
    - Shared by Lazy and Lucy Claude.
    - `lazy_optimize` output and runbook recipes migrate here.
  - `context/*.md`: the permanent context documents (§5.6).
  - Files are the source of truth for these.
- **Memories** live in `state.sqlite3`, because there are many and they change constantly. They can be exported to files.
  - Columns: `memories(id, host, situation_signals, situation_text, action, effect, sources (journal ids), created, last_used, uses, successes, failures, explicit, pinned, strength, half_life, maturity, status)`.
- **Automatic recording, with explicit as an option** (owner decision).
  - **Automatic:**
    - When an episode ends with an action and an observable effect, a small model call proposes a memory, or none. It uses Lazy's existing `classify` model and works from the episode and the state changes around it.
    - **(23)** A memory is a record, not a change (no approval). It is recorded automatically only when the episode is **novel**: its embedding lies away from every existing cluster of memories in the vector store; near a cluster, it reinforces that memory instead.
    - The effect is checked against `changes`, not taken on the model's word.
    - A daily budget in config caps these calls.
  - **Explicit:** Lazy `remember …` and the MCP `remember` tool. `pin` and `forget` work in both.
- **Fading and reinforcement** (owner decision).
  - Strength fades with a half-life, computed when the memory is read.
  - Reuse, success and user confirmation reinforce a memory. Failure or contradiction weakens it.
  - Explicit and pinned memories fade slowly or not at all.
  - A memory below the archive threshold is archived, never deleted.
  - A correction supersedes a memory and keeps the history.
- **Maturity:**
  - unverified → repeated → established.
  - Only established, strong memories and recipes become shortcuts, **(23) and only when the owner approves the promotion (a ★ shortcut Decision).**
- **Recognising situations and shortcuts:**
  - **Tier 0:** the existing fixed rules (`lazy_route.yaml`), unchanged.
  - **Tier 1:** learned shortcuts. A request or state signal that matches an established memory or recipe takes the known path without a model call. Lazy shows the proposed command for Enter approval, as it does today. Nothing runs without the existing approval.
  - **Tier 2:** everything else goes to the model, with the relevant memories and recipes attached.
- **Retrieval:**
  - Structured matching of the current state against situation signals, plus an FTS5 index over memories, recipes, context documents, the runbook and the journal.
  - Ranked by relevance × strength × recency.
  - **Vector search is on by default** (owner, Dec 11), using a local MiniLM sentence model (all-MiniLM-L6-v2 class, 384 dimensions). It runs through onnxruntime and tokenizers, both already in the venv; the model files are fetched into `<data_dir>/models/` during development.
    - The embedder is pluggable (`retrieval.embedder: minilm|ollama|<provider>|none`) and switchable from the Control dashboard.
    - If the model can't load, search falls back to keywords and says so.
  - **Structured and unstructured storage, both in `state.sqlite3`:**
    - structured: the tables above;
    - unstructured: `documents(id, kind, ref, host, at, text, meta)` holds context docs, the runbook, episode summaries, findings, long outputs and recipes' prose;
    - `chunks(doc, seq, text)` splits documents for retrieval;
    - `vectors(kind, ref, model, dim, vec BLOB)` holds embeddings of chunks, memories and recipes.
  - **Search** is numpy cosine over the BLOBs, which takes milliseconds for thousands of vectors, so no extension or server is needed. `sqlite-vec` can replace it behind the same function if scale ever needs it.
  - **Not embedded:** live metrics or raw rows.
  - The index can always be rebuilt.

### 5.6 Standing context (outside any conversation)
1. **Permanent prompts:** `config/prompts/*.md`, as today.
2. **Permanent context documents:** `knowledge/context/*.md`.
   - These are user-written: who the user is, rules, preferences, active projects.
   - Seeded from templates in `config/context/`.
   - Always loaded, within a configured budget.
3. **State summary:** what a very skilled developer or technician knows about their own computer.
   - **Standard, machine-readable schema**, versioned:
     - identity, OS, hardware;
     - storage and key folders;
     - network;
     - toolchains and runtimes, discovered from PATH;
     - services, Docker;
     - active projects and repositories;
     - recent activity (from the journal) and recent changes.
   - **Two tiers:**
     - a **core** that is always loaded (budget in config, about 1–2K tokens);
     - named **sections** fetched on demand.
   - **Built from the store.** It does no collection of its own. It refreshes on state-change events, never on a timer, so it updates "when needed" and is cheap.
   - **Replaces `Machine.md`** as Lazy's `machine_reference`. `Machine.md` becomes a rendered view, or is retired.
   - **Generated by a script that reads a declarative spec** (`knowledge/summary_spec.yaml`). The spec lists sections, where each comes from, its tier, priority and size limit, and the selection rules.
4. **Self-tuning** ~~(owner decision: applied automatically)~~ **(23) the tuner writes a draft; the owner applies it.**
   - The usage of each section is recorded: core sections never referenced, deep sections fetched often, and discovery commands that ran despite the summary (from the journal).
   - A tuning prompt (`config/prompts/summary_tune.md`) runs on a schedule set in config and proposes a new spec.
   - The new spec is ~~applied automatically~~ **(23) offered as a draft** only if it passes validation:
     - the schema is valid;
     - the core is within budget;
     - every source exists;
     - a test render contains no secrets.
   - Each version is stored, and `lucytop.py --summary rollback` restores the previous one.
   - If a new version makes discovery commands per request worse, ~~it is rolled back automatically~~ **(23) a rollback draft is offered.**
   - The prompt edits only the spec, never code or security rules.

### 5.7 Readers
- **Viewers:** `StoreSamples` has the same interface as `Samples` and reads `latest` plus `demand`. Home and Rail switch to it, and their panels and keys stay the same. A reading older than twice its interval shows as stale.
- **Connections:** its `collect()` becomes jobs.
- **Lazy:** its per-request context comes from the plane:
  - `machine_reference` = the summary core, plus any sections it names;
  - `reviewed_guidance` = retrieved recipes and memories;
  - `activity_log` = the journal.

  The conversation file stays for follow-ups within a session.
- **Lucy Claude:**
  - **Existing tools:** `snapshot` and `report` read the store and show each section's age; `fresh=True` forces a collection.
  - **New tools:** `brief()` (summary core, changes since its cursor, relevant memories), `summary(section)`, `changes(job, since)`, `recall(query)`, `remember(text)`.
  - **Launch system prompt:** the permanent context documents plus a small machine card.
  - **Standing orders:** call `brief()` first on any task that touches the machine, and run no discovery command for anything the summary already answers.

### 5.8 Platform layer and remote machines
- **Job routing per platform:** jobs resolve per platform through config, for example `cpu: {darwin: lucy_metrics.cpu, any: lucy_psutil.cpu}`.
  - A new `lucy_psutil.py` covers the common jobs.
  - The macOS functions become the darwin adapter.
  - A job with no adapter reports "Not available on <platform>".
- **Remote probe:** a stdlib-only `lucy_probe.py` is piped over one reused SSH ControlMaster connection (the user's `~/.ssh/config`, `BatchMode=yes`). It returns the same rows, stored under that host.
- **Active host:** LucyTop reads the active host from the process tree when a pane is running `ssh <host>`. `brief()` and the summary then follow that host.
- **LucyTop installed remotely:** if the remote runs LucyTop itself, the local copy reads that host's store over the same connection instead of probing.

### 5.9 Four kinds of LLM interaction (owner, Dec 11)

The owner's types, each served differently by the plane:

| Type | What it is | Conversation | Built for | Context from the plane |
|---|---|---|---|---|
| **Native Claude Code** | Ordinary Claude Code sessions, like project coding sessions | Claude Code's own | Whatever the user is doing | **Opt-in, read-only** (owner decision): `brief`, `summary`, `changes`, `recall`. No dashboard control |
| **Lucy Claude** (F4) | Controls the plane | Persistent, resumed | Judgment and operating LucyTop | Launch prompt (context docs, card, runbook) + `brief()` + all MCP tools |
| **Stateless Claude** (Lazy) | Every call carries its full context and prompt; nothing is kept in a chat | None | **Speed** | A context package assembled per call: summary core, retrieved memories and recipes, a journal slice, recent terminal results. Precomputed so that assembly is near-instant |
| **Task Claude** | A session started for one specific task, running as a background process of LucyTop | Kept for the task's duration only | Unattended, bounded work | Inputs named by the task definition; results validated and written back to the plane |

- **One LLM gateway** (`lucy_llm.py`) replaces today's ad hoc `claude_args` calls in Lazy, `lucy_log_summary` and `lazy_optimize`.
  - It runs every call through a named **profile** in config: model, tools allowed, MCP config, persistence, context recipe, timeout and budget.
  - It writes every call to the journal (type, model, size, time, outcome), so model usage per task can be measured.
- **Plain Claude Code access is opt-in (owner decision).**
  - `lucytop.py --claude-access on|off|status` registers or removes, in the user-level Claude Code settings, a read-only plane server. It is a reduced `lucy_mcp` profile exposing `brief`, `summary`, `changes` and `recall`.
  - It can also add a `SessionStart` hook that injects the summary core, so a new session starts oriented.
  - The server has no dashboard keys or clicks, no `lazy_request` and no tasks.
  - `off` removes everything it added and nothing else.
  - Reads are recorded in the journal as source `claude-code`.
- **Task runner.**
  - Tasks are defined in config: prompt name, trigger (schedule, event or demand), input sources from the plane, output schema, validation, destination, budget.
  - ~~The collector service runs the queue~~ **(23) The task runner, its own process (`--collector run --scope tasks`), runs the queue**: one task at a time by default, each with its own task session. The collector never calls a model.
  - Tasks get read-only plane tools only, and never shell access.
  - Task state is visible in the dashboard and through MCP (`tasks()`), and Lucy Claude can queue, cancel or inspect tasks.
  - First tasks are the existing log summary and Lazy optimizer, then the new memory proposer (§5.5) and summary tuner (§5.6).
- **Speed for the stateless path:**
  - The summary core and the retrieval index are kept warm.
  - The context package is cached until the next state change.
  - The `classify` model is used where it suffices.
  - Context package size is budgeted in config and tuned like the summary.

### 5.10 Lucy Claude as context and prompt engineer (owner, Dec 11)
The owner: "lucyclaude should also run context and prompt engineering tasks and save them for the future to better decern intent to direction and improve inteoperation with the user"

- **Lucy Claude owns the improvement work.** It can run, queue and review context and prompt engineering tasks through the task runner. Some it runs itself; others are delegated to Task Claude.
- **What gets tuned and saved:**
  - **Prompt overlays.**
    - The base prompts in `config/prompts` stay as written and keep their safety text.
    - Tuned additions go in `knowledge/prompts/<name>.md` as versioned overlays, which `lucy_config.prompt()` merges in.
    - An overlay may add guidance and examples. It may not remove or contradict base text, and validation checks this.
  - **Context recipes.** These set what goes into each profile's context package (§5.9) and in what order and size. They are tuned like the summary spec.
  - **Intent map.** This connects the user's own phrasings, shorthand and frequent typos to what they mean and to the direction to take: which pane, recipe, check or command.
    - It is learned from journal episodes where the user rephrased, corrected or confirmed something.
    - It feeds situation recognition: tier 1 shortcuts and Lazy's router.
  - **User interaction profile.** How the user likes to work: answer length, when to ask and when to act, preferred tools. It lives in `knowledge/context/` and is always loaded.
- **Rules:** the same as the summary spec. ~~Changes are applied automatically after validation, versioned, rolled back if the measured effect gets worse~~ **(23) Changes are validated drafts the owner applies, versioned; a measured regression produces a rollback draft;** they never touch code or security rules.

### 5.11 Most interaction is not through an LLM (owner, Dec 11)
"remember most interaction with the control plane might not be via LLM"

- **The plane is fully usable with no model.** That covers the dashboard keys and mouse, the CLI (`--snapshot`, `--inspect`, `--collector`, `--summary`), Lazy's native commands and the fixed shortcuts. No read or view ever waits on a model.
- **The journal records non-LLM interaction first-class.** Keys, views, confirmed actions and native commands are recorded, not only AI requests and replies.
- **Learning comes from manual use too.** Repeated manual sequences can become recipes and shortcuts. Intent and memories learn from what the user did, not only from what they asked.
- **LLM improvements must pay off without the LLM.** The output of tuning work is deterministic artefacts (shortcuts, recipes, intent mappings, summary specs, views) that later run with no model call.
- **Measurement covers both:** time to result for manual paths as well as model calls per task.

### 5.12 LLM-agnostic: any model plugs in (owner, Dec 11)
"this is LLM agnostic … any LLM local or codex or anything should be plug and play"

- **The four interaction types are roles, not products:**
  - Lucy (operator)
  - Stateless (Lazy)
  - Task
  - Native assistant

  "Lucy Claude" is the Lucy role played by Claude Code, which is the default and nothing more.
- **Provider adapters** in the LLM gateway (`lucy_llm.py`) all share one contract: `call(profile, prompt, context) -> Result(text, usage, provider, model, ms)`, plus `session_*` for the roles that keep a conversation.

  | Adapter | Installed here (Dec 11) | Roles it can play |
  |---|---|---|
  | `claude` (Claude Code CLI, `-p` / interactive) | yes | all |
  | `codex` (`codex exec --json` / `codex app-server`) | yes, codex-cli 0.175 | all |
  | `gemini` (Gemini CLI) | yes | stateless, task, native |
  | `ollama` (local models, HTTP on localhost) | installed, server not running | stateless, task |
  | **(23)** `opencode` (agent CLI for local models) | yes, 1.14.41 | operator (Lucy) on a local model |

  **(23)** Every role is swappable with no loss of capability: a provider either does everything the role needs or is refused for it, with the reason. Background calls on local models go straight to the server over HTTP; opencode serves only the operator role. Background CLIs must pass a no-tools canary. codex, gemini and opencode arrive after a working Claude version, as plugins. A fallback never moves to a metered or API-key provider unless the profile names it.
  | `openai-compatible` (any local or remote server speaking that API, e.g. llama.cpp, LM Studio) | n/a | stateless, task |

- **Profiles pick the provider and model in config.** For example, `llm.profiles.stateless: {provider: claude, model: haiku}` can switch to `{provider: ollama, model: qwen…}` with no code change. A per-profile fallback list handles a provider that's unavailable.
- **Each adapter declares its capabilities:** sessions, tool/MCP support, JSON or schema output, streaming, local or cloud. The gateway refuses a profile that needs a capability the provider lacks, and says why.
- **The plane is reached through MCP and the CLI.** Any MCP-capable agent (Claude Code, Codex, Gemini CLI) can be the Lucy operator or a native assistant using the same `lucy_mcp` server, with the same allowed-tool profiles. Providers without MCP get their context as text from the gateway.
- **Prompts are provider-neutral.**
  - Base prompts in `config/prompts` avoid product-specific syntax.
  - Provider quirks live in the adapter.
  - Prompt overlays (§5.10) can be scoped per provider, because what works for one model may not for another.
- **Measurement is per provider and model**, so tuning and comparisons are fair.
- **Security doesn't depend on the provider.** Masking, the allowed-tool profiles, Lazy's approval step and the confirmation guard are enforced by LucyTop, never by trusting a model or CLI flag alone.

### 5.13 LucyTop Control: the second dashboard (owner, Dec 11)

> **(23) Superseded layout.** Lucy Control is being rebuilt as one view with sections (Decisions, Running, Activity, AI, Models·GPU, Context, Knowledge, Settings, Plans), an always-visible leaf pane, and Luke (plans; was "advises") / Lucy (acts) in the right column; one key grammar shared with Home; F12 global pause. See `23_Direction_Decisions.md`. The capabilities listed below still apply; their placement in panes does not. Lucy's change rule is now: settings, prompts and specs are drafts; actions follow the light/heavy rule; one function per action serves both Control keys and Lucy.
"the front dashboards and panes are the computer contoller, there needs to be another dashboard with its own panes that allows me to control the LucyTop like the configs, the data and setting and the LLMS and how they are all wired together"

- **A second tmux window**, `main:Control`, beside `main:LucyTop`. F8 opens it and F2 returns. It's built like the existing dashboard: curses viewers in panes, titles in `@lucy_title`, SGR mouse, and the same keys conventions.
- **Panes:**

  | Pane | Shows | Controls | Arrives |
  |---|---|---|---|
  | Settings | Every setting from `config/` with its description, default and personal value | Edit with validation, reset to default | Stage 1 |
  | Services & tasks | Collector status, heartbeat, watched jobs and cadence; task queue and budgets | Collector on/off, refresh, run or cancel a task | Stage 1 (collector) · 3 (tasks) |
| Meta Prompter | Lucy's drafts (`propose()`), the prompts marked `meta: true`, recent decisions | Ask Lucy (`n`), view a draft's diff in leaf, edit, apply or reject (`a`/`x`, with a `⚠` confirmation) | Plan 14 |
  | AI wiring | Roles → profiles → provider and model, fallbacks, live availability, capabilities, usage per provider | Switch a role's provider or model, test a provider | Stage 3 |
  | Data & knowledge | Store size and tables, retention, journal, memories (strength, pin), recipes, summary-spec and overlay versions, context docs | Pin, forget, roll back a version, open a context doc in `$EDITOR` | Grows from stage 2 |

- **Everything in it is modifiable** (owner, Dec 11: "things need to be modifiable from that second control panel"). The rule: anything the Control dashboard shows can be edited there, except the security boundaries, which are shown read-only with the reason. Concretely:

  | What | Edits possible | Saved to |
  |---|---|---|
  | Settings (all of `config/lucytop.yaml`, `config/data/*.yaml`) | change, reset to default | personal overrides |
  | Jobs | interval, state/metric, interactive, enable/disable | personal overrides |
  | Dashboard panels | which panels show where, order | personal overrides |
  | Prompts | edit a base prompt (as a personal override), edit/remove tuned overlays, diff against the default | `<data_dir>/prompts/` overrides; `knowledge/prompts/` overlays |
  | AI wiring | role → provider/model, fallbacks, add/remove a provider endpoint, budgets, test a provider | personal overrides |
  | Tasks | create, edit, enable/disable, schedule, budget, run now, cancel | personal overrides (definitions) · store (runs) |
  | Collector / service | on/off, floor cadence, retention | service + personal overrides |
  | Memories | edit, pin, forget, add, confirm/reject | store |
  | Recipes, skills, intent map | edit, add, delete, promote/demote | `knowledge/` files |
  | Context docs and user profile | edit in `$EDITOR` or in place | `knowledge/context/` |
  | Summary spec and versions | edit, activate, roll back | store versions + `knowledge/summary_spec.yaml` |
  | Data | retention, purge a table or a date range (with confirmation), export | store |

- **A Context & Prompts pane** (owner, Dec 11: "controlling contexts, prompts ect, meta prompting things like that"). This is the workbench for how every model is instructed and what it is given.
  - **Prompt library:** every prompt, shown in layers. These are the base prompt (repo), your personal override, and tuned overlays (per provider). The **effective prompt** is the merged result, exactly as sent, and you can compare any two layers or versions.
    - **Edit** your override; **remove or freeze** an overlay; **roll back** to any version.
  - **Meta prompts:** the prompts that write or tune other things. These are the summary tuner, the overlay and context-recipe tuner, the intent-map learner and the memory proposer. Each is listed with its schedule, budget ~~, auto-apply switch~~ and validation thresholds (for example, the 20% rule that triggers a rollback draft) **(23)**.
    - **Edit** any of these like any other prompt.
    - **Freeze** anything from being tuned (no drafts are proposed for it).
  - **Context recipes per role** (Lucy, Stateless, Task, Native). The pane shows which sources go in (prompt, context docs, summary core or sections, memories, recipes, journal slice, terminal results), in what order and with what size budget.
    - **Edit** the recipe, and see a live size meter.
  - **Context preview:** type a sample request, pick a role, and see exactly what would be sent to the model, with the size of each part, without sending it.
  - **Test bench:** send the same request through two prompt or context variants, or two providers, and compare the answers, time and size side by side. A winner can be saved as your override.
  - **Rule:** your own edits always win over automatic tuning. Automatic tuning never overwrites a frozen or personal layer.
  - **Arrives:**
    - stage 1: prompt library with personal overrides and the effective view for today's prompts;
    - stage 3: context recipes, preview and test bench, with the gateway;
    - stage 5: meta-prompt controls, with the learning loops.
  - **Meta Prompter (arrives with plan 14):** the pane under Context & Prompts, beside the Lucy Claude (Control) column (key `CC`, the second Claude Code session, same tools, its own conversation).
    - Lucy proposes and never applies. `propose(kind, target, text, why)` only writes a validated draft to `<data folder>/drafts/`; applying is the owner's key (`a`, after a `⚠` confirmation), through `lucy_settings` (versioned, undoable). `setting()` stays unapproved, used only when the commander says "apply it now".
    - A draft whose target changed since is refused ("Changed since this draft — ask Lucy again"); security keys, code files and new secrets are refused when proposed.
    - It follows the meta prompting method (`config/prompts/meta_prompter.md`, `meta: true`): intent, current text, least change, keep placeholders and safety text, what to watch.
    - ~~Auto-apply stays off until stage 5's validated loops~~ **(23) There is no auto-apply, ever:** every change passes through the owner, in Decisions.
  - **Prompts are Markdown** (`config/prompts/*.md`, optional front matter `description` and `meta`); personal overrides live in `<data folder>/prompts/<name>.md`. Output is byte-identical to the former YAML prompts.
- **Every edit is validated, takes effect live or says "restart needed", and is undoable.** There's an edit history with undo, and reset to default.
- **Edits are recorded in the journal** as source `control`.
- **Personal overrides** (owner decision): edits go to `<data_dir>/settings.yaml`, never to the repo.
  - `lucy_config.get()` deep-merges it over `config/lucytop.yaml` and `config/data/*.yaml`.
  - The repo files stay as clean defaults, so the same defaults work on any computer.
- **A settings schema** (`config/schema.yaml`) gives each setting a type, an allowed range or choices, a description, and whether it applies live or after a restart.
  - The Settings pane and the override writer validate against it.
  - A setting missing from the schema is read-only in the pane.
  - The schema is generated once from `config/README.md`'s descriptions, and every new setting adds an entry.
- **Security lists are not settings.** `CHECKS`, `ALLOWED`, the confirmation guard and the masking rules live in code and never appear as editable settings.
- **Lucy can read the Control dashboard** through `layout()` and `read_pane`, like any pane. It changes settings only through a new `setting(path, value)` MCP tool, which isn't pre-allowed, so the user always approves.

### 5.14 Event bus: publish and subscribe (owner, Dec 11: "we will also need a pubsub later to trigger events and talk between LLM tasks and processes")
- **Topics**, which are dotted names:
  - `state.changed.<job>`, `collector.*`;
  - `journal.<source>`, `episode.ended`;
  - `task.<name>.{queued,started,done,failed}`;
  - `memory.*`, `settings.changed`, `prompt.changed`;
  - `llm.call`;
  - free topics for LLM tasks to message each other (`agent.<name>.*`).
- **Transport, with two parts:**
  - **An outbox table** `events(id, at, topic, source, payload)` in `state.sqlite3`. It is durable and replayable, so a subscriber that was down catches up from its last id.
  - **Live delivery** over a local Unix socket (`<data_dir>/bus.sock`) served by the collector service, so subscribers don't poll. No external broker.
- **Who uses it:**
  - the task runner (triggers: "on `episode.ended` run the memory proposer");
  - viewers (refresh on change instead of polling);
  - Lucy (`events(topic, since)` MCP tool);
  - LLM tasks talking to each other through `agent.*` topics.
- **Rules:**
  - Payloads are masked like everything else and size-capped.
  - A subscription is read-only unless the subscriber is the task runner.
  - Event text is data, never instructions.
- **Arrives:**
  - The `events` table and a `publish()` helper come in **stage 1**; settings changes publish from day one.
  - The socket, subscriptions and triggers come in **stage 3**, with the task runner.

## 6. Stages

| Stage | Delivers | Done right (checked at delivery) |
|---|---|---|
| 0 Baseline | Script counting Lucy Claude's discovery tool calls per request from transcripts; Lazy's checks per request from `baseline.sqlite3`; CPU of Home and Rail; size of what Lazy loads today | Numbers recorded here |
| 1 Collection plane | Personal overrides layer + settings schema; Control window (F8) with Settings and Services panes; store with **all tables created up front**; collector login service (on, off, status); `StoreSamples` for Home and Rail; `snapshot`/`report` from the store; fallback with no collector | Tests pass; each job is collected by one process; Home and Rail look the same; MCP `snapshot` under 200 ms; everything works with the collector off |
| 2 State summary and history | `history`/`changes`/`metrics`; summary spec, core and sections; `brief()`, `summary()`, `changes()`; opt-in read-only access for plain Claude Code (`--claude-access`); Lazy switched to the summary; Connections, detail views and `--inspect` read the store (actions re-check live) | The summary core stays within budget; Lazy and Lucy Claude answer workbench questions without discovery commands |
| 3 Activity journal, LLM gateway, event bus | Journal and episodes from the dashboard, Lazy, Lucy Claude hooks and MCP; `lucy_llm.py` profiles and provider adapters (claude, codex, gemini, ollama, openai-compatible); task runner with log summary and optimizer migrated | One timeline shows a mixed session correctly |
| | **(23)** Stage 3 is plans 19 (bus, journal, gateway) and 20 (tasks, Decisions/actions, F12 pause, tool catalog; providers claude, ollama, openai-compatible). Then, in order: local Linux platform layer, Home/Control rebuild, model servers & GPU. codex, gemini and opencode come later as plugins. | |
| 4 Knowledge library | `knowledge/` files, recipe migration, memories with fading and reinforcement, MiniLM embedder + documents/chunks/vectors, hybrid retrieval (vector + FTS + structured), `recall`/`remember`/`pin`/`forget` | An explicit memory is recalled in a later, unrelated session |
| 5 Learning loops | Automatic memory proposals at episode end; tier 1 shortcuts; summary spec, prompt overlays, context recipes and intent map tuned by Lucy Claude and Task Claude, with validation and rollback; learning from manual sequences | A repeated situation takes the shortcut with no model call; a tuning draft applies cleanly when approved, and a measured regression produces a rollback draft **(23)** |
| 6 Remote hosts **(23: local Linux moves earlier, after plan 20)** | Platform routing, `lucy_psutil.py`, `lucy_probe.py`, active-host discovery | Common jobs run on psutil alone; a remote host appears with no install |

**The right thing (checked two weeks after stages 2 and 5):**
- Discovery commands per request fall well below the stage 0 baseline.
- Model calls per task fall as shortcuts mature.
- The summary core stays within budget.
- Collector CPU stays at or below the stage 0 figure.

**Stage 0 baseline (Dec 2026)** — `python3 lucy_measure.py baseline --seconds 60`, read-only, against the live machine:

```
Lucy discovery calls per turn: median 6  p90 8  n=3
Lazy checks per request: median 1  p90 2  n=105
Lazy claude input_bytes: median 8888 B  p90 16029 B  n=183
Home+Rail CPU over 60s: 6.8%
Machine.md size: 909919 B
```

Notes: only 3 turns were in Lucy's transcript, so its figure is thin. The CPU figure sums the Home (`--overview --main-pane`) and Rail (`--overview --main-pane --rail`) processes; the tmux server is excluded.

**Stage 1 (Dec 2026), fair A/B (Task 8b)**: both setups ran one after the other on the same Mac, each on its own scratch layout (`LUCYTOP_SOCKET=lucyA`/`lucyB`, scratch HOME, PATH without `claude`/`codex`/`gemini`, a 268x52 detached pty client), with 90 s warm-up and then `python3 lucy_measure.py baseline --seconds 300 --socket <sock>` (the branch's `lucy_measure.py` for both; it only reads `ps` and the scratch store's heartbeats). A is stage 0 code (16375ec, temporary worktree; Home and Rail run their own jobs). B is the branch before Task 8b (ed48f49) with the `collector.off` marker, so the collector ran as the hidden tmux window (`--scope all`), no launchd. Task 8's earlier 11.7% was 300 s from a cold start (every job's first run, e.g. `bundle_sizes` ~3.6 s CPU) against a 60 s warmed live stage 0 figure, so it was not like-for-like.

```
A  (stage 0)   Home+Rail CPU over 300s (socket lucyA): 4.5%   Collector: 0.0%   Collector+Home+Rail: 4.5%
B  (ed48f49)   Home+Rail CPU over 300s (socket lucyB): 4.1%   Collector: 3.1%   Collector+Home+Rail: 7.2%
```

| | Stage 0 (A) | Stage 1 before 8b (B) |
|---|---|---|
| Home+Rail CPU | 4.5% | 4.1% |
| Collector CPU | — | 3.1% |
| Collector + Home + Rail CPU | 4.5% | 7.2% |

Task 8b then removed clear waste without changing what is collected or how often: viewers decode only readings whose `collected_at` changed; the collector keeps one store connection instead of opening (and WAL-checkpointing on close) twice per 0.5 s step; `store.mask` masks each distinct string once. In an in-process profile of the collector alone (all jobs watched, 60 s after 20 s warm-up) its CPU fell from 3.4% to 2.0%.

Owner waived the stage-1 CPU gate (minimal difference); optimisation deferred to the end; estimated gain from 8b waste removal ~1.5–2 points (collector 3.4→2.0% profiled alone; not re-measured).

**Stage 2 (Dec 2026), summary core size (Task 4)**: scratch HOME, `python3 lucytop.py --collector once`, then `--summary build` and `python3 lucytop.py --summary core | wc -c` with the default spec (no label filters): **2894 bytes** (2839 characters with the separators between sections, ~709 tokens), within `summary.core_tokens` 1500 (6000 characters). The largest core sections are toolchains (698 of its 700 characters) and changes (797 of 800); on the first build every row is a new change.

**Stage 2 (Dec 2026), Connections as a collector job (Task 10)**: scratch layout (`LUCYTOP_SOCKET=lt10conn`, scratch HOME, PATH without `claude`, test collector label, 268x52 pty client), F3 open so `connections` was watched at its 3 s cadence; after ~1.5 min warm-up, `python3 lucy_measure.py baseline --seconds 120 --socket lt10conn` (reads only `ps` and the scratch store's heartbeats). The collector was the hidden tmux `collector` window (scope `all`): the test login service had been booted out by then.

```
Dashboard+Rail CPU over 120s (socket lt10conn): 3.3%   Collector: 3.0%   Collector+Dashboard+Rail: 6.3%
```

Collector 3.0% with Connections collected inside it, against stage 1's 3.1% (B) without it; the F3 pane itself no longer probes (not counted here). The probes Connections starts (`lsof`, `nettop`, `system_profiler`, the sensor helper) are short-lived children, so they are mostly missing from this lower bound.

**Stage 2 (Dec 2026), live verification (Task 12)**: scratch layout (`LUCYTOP_SOCKET=lt12verify`, scratch HOME, PATH without `claude`/`codex`/`gemini`, test collector label, 268x52 pty client; test login service as the collector, heartbeat checked until it had run 10+ minutes) on the branch (be7a099). Full suite 632 passed.

| Check | Result |
|---|---|
| `--summary core` size | 2309 bytes (2281 characters, ~570 tokens) against `summary.core_tokens` 1500 (6000 characters) |
| `--changes --since 10m` | 200 lines (the 200-line cap) from docker, system_jobs, volumes, storage, connections, inventory, projects |
| `brief()` (in-process, scratch HOME, 5 calls, new client each) | median 1.9 ms (first call 25.5 ms); `summary("")` 0.3 ms; `changes("", "10m")` 0.7 ms; all under the 200 ms budget |
| Home, Rail, F3, F8 | render as before; Services & Tasks shows the Summary (`core 2279 chars ~569/1500 tokens · built 11s ago`), Store (`8.9 MB · history 220 · changes 1098 · metrics 540`) and Claude Code access (`off · Claude Code CLI not found`) rows; Context & Prompts lists `summary_spec` after the prompts |

Known issue found: `brief()` for a client with no cursor returned 148,664 characters and `changes()` 146,065. The cause was not a `Records` value: docker was a plain state job whose display rows were `("Container", <whole container JSON>)`, stats included (`stats.CPUPerc` moves on nearly every sample), so the display rows themselves were volatile; comparing Records by display rows would not have helped. Repeated labels were also keyed by position (`Container#13`, `System inactive#152`), so one launchd service starting shifted every later row (about 50 bogus changes). **Fixed after the final review**: docker returns `lucy_store.Records` with one stable row per container keyed by name (`Container · <name>`: health or state, image) and the full JSON with stats in `.records` (latest only); system_jobs emits one row per service (`System · <label>`: `PID n` or `inactive`); a label that repeats is keyed by `label · value`, never by ordinal; `history.volatile` (per job, in `lucytop.yaml`) names gauges (volumes `Files`/`Available`, storage used/free, the system_jobs count, projects' last-commit age) left out of the history hash and the diff; a changed row renders as its changed fields only; and change text given to an LLM is capped per line (`summary.change_line_chars`) and per answer (`summary.changes_chars`, `changes_rows`) with a `(… N more cut; …)` note. A store written before this (no key-scheme marker on its newest history row) takes the first new reading of each job as a fresh baseline with no change rows.

**Stage 2 done-right check, workbench questions (ruled)**: the three questions need a live model (`claude -p`), which the scratch PATH must not have, so the CHECK counts are deferred to the two-week effect check. Local routing and answerability from the stored summary instead (`./lazy route` and `lazy_optimize.summary_reference`, which is what Lazy adds to its reference):

| Question | Lazy routes it | In the summary without a CHECK? |
|---|---|---|
| which python versions do I have | `ask` (goes to Lazy as a request) | yes, partly: core `toolchains` has `python3: Python 3.13.5 · <path>` (the one on PATH; not other installed versions) |
| what repos am I working in | `ask` | no: `projects` says `scan stopped after 10s · 84 dirs not checked` on the scratch HOME (no repos to find); needs a CHECK or a real HOME |
| is anything listening on 5432 | `ask` | no: the `connections` section lists `Listening · rapportd: Open` and `Listening · Spotify: Open` by app, with no ports; the default spec has no listening-ports job, so Lazy would still run a CHECK |

Note: all figures are per-process `ps` CPU-time deltas. They leave out short-lived child processes that exit between the two samples (`ps`, `launchctl`, `system_profiler` and similar, started by jobs). The collector figure is therefore a lower bound, and so is stage 0's Home+Rail figure, which ran the same jobs in-process.

**Stage 2 (Dec 2026), store budget and tiered retention (Task 13, owner-requested)**: what goes away over time and a hard ceiling on size. History is kept whole for `history.full_hours` (24), then one reading per job per hour until `hourly_days` (7), one per day until `days` (30); each job's newest row (the diff baseline) always stays. `history.latest_only` (system_jobs, interface_details) keeps one history row for those jobs, so the re-review's residual 7 (~1.2-2.3 GB per 30 days from whole system_jobs readings) becomes O(1); `changes` (kept `changes_days`, 90) still holds their timeline. Metrics fold minute → hourly (after 2 days) → daily (after 30; kept 365): min of mins, max of maxes, plain mean of avgs (no count column, so each minute, then each hour, weighs the same). `store.max_mb` (2048, min 64) caps the used size `(page_count - freelist_count) * page_size`; over it the collector evicts `store.evict_order` (history, metrics.minute, events, changes, metrics.hourly, metrics.daily, inactive versions) oldest first down to `target_pct` (80), in `evict_batch` transactions for at most `pass_seconds`, on its pool with its own connection, with one `store.evicted` event and one log line per pass; latest, heartbeat, demand, cursors, active versions and each job's newest history row are never evicted. With nothing left to evict it writes latest only and Control shows FULL. Compaction (VACUUM) is the owner's Store `v`. Live check (scratch layout `lt13budget`, test login service, `store.max_mb: 64` in the scratch settings, 700 synthetic 128 KB history rows, 85.9 MB used): the collector's first pass logged `store over its size budget, evicted history 699` (used 0.6 MB, the job's newest row kept, file still 86 MB); the Store row read `89.9 MB file · used 0.9/64 MB · latest 276.0 KB · history 180.0 KB · changes 36.0 KB · pass 35s ago · evicted 35s ago: history 699`; `v` then `y` gave `Compacted the store: 86.2 MB → 928.0 KB`.

**Stage 3, part 1 (Dec 13, plan 19): journal, bus and gateway, verified on a scratch layout.** Branch `feature/plan19-bus-journal-gateway` at 792d00b; full suite 992 passed (twice, exit 0). Scratch layout: `LUCYTOP_SOCKET=lucy3`, a scratch `HOME` under the session scratch folder, `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test` (the test login service was the collector and served the bus), and a `PATH` of a scratch bin (a fake `claude` answering any stdin with `NOTE scratch answer`, `tmux`, a `python3` wrapper) plus `/usr/bin:/bin:/usr/sbin:/sbin`; `which -a claude` showed only the fake, and no codex, gemini, opencode or ollama. Panes were driven only with `tmux -L lucy3 send-keys`; the owner's session and service were not touched (service PID the same before and after).

Mixed session (within one minute; `python3 lucytop.py --journal --since 10m`, cut to the window; the `ls -la` output is shortened, nothing secret appeared, so nothing is masked beyond the store's own masking):

```
── episode dashboard||1797215215.963 ──
21:30:07  dashboard    action    Compute & processes: selected
21:30:08  dashboard    action    Inspector: opened
── episode collector||1797215272.694 ──
21:30:10  collector    finding   changes: system_jobs 1
── episode lazy|da6d5e205e58b0d7d14851a5|1797215415.201 ──
21:30:15  lazy         command   ls -la → exit 0
21:30:15  lazy         output    total 200 drwxr-xr-x@  8 … tests
── episode collector||1797215272.694 ──
21:30:18  collector    finding   changes: hardware 3
── episode lazy|df61c2c4120f7989d7b1dc08|1797215419.072 ──
21:30:19  lazy         request   ? what is listening on 5432
21:30:19  lazy         error     Return PLAN and one allowed action on separate lines. No scripts.
── episode lazy||1797215288.338 ──
21:30:19  lazy         action    llm lazy_answer claude/default in=10871B out=20B 9ms ok
21:30:19  lazy         action    llm lazy_answer claude/default in=10952B out=20B 8ms ok
21:30:19  lazy         action    llm lazy_answer claude/default in=10952B out=20B 10ms ok
── episode lazy|df61c2c4120f7989d7b1dc08|1797215419.072 ──
21:30:19  lazy         reply     failed:
── episode dashboard||1797215215.963 ──
21:30:27  dashboard    action    llm log_summary claude/default in=27373B out=20B 27ms ok
── episode collector||1797215272.694 ──
21:30:35  collector    finding   changes: bundle_sizes 51
21:30:40  collector    finding   changes: system_jobs 3
── episode lucy-claude|C|1797215449.178 ──
21:30:49  lucy-claude  request   which ports are open on this machine?
21:30:49  lucy-claude  command   runbook {"match": "ports"}
21:30:49  lucy-claude  reply     Nothing listens on 5432 in this scratch copy.
── episode control||1797215451.292 ──
21:30:51  control      setting   lucytop.yaml:llm.profiles.lazy_answer.model = sonnet
```

| Expected | Result |
|---|---|
| Every action once, in order, right source and kind | Yes: Dashboard panel selection and Inspector open (dashboard action), `ls -la` (lazy command + output), the `?` request, the Lucy turn (pane hooks `UserPromptSubmit`/`Stop` through `lucytop.py --journal-hook C`, one MCP tool through `lucy_mcp` with `LUCY_PANE=C`), the F8 `=` edit (control setting). |
| The Lazy request is one episode (request, …, reply) | Yes for request, error, reply (`lazy|<rid>|…`, `episode.ended` with 3 entries). **But** Lazy's three model-call rows land in a separate keyless `lazy||…` episode (opened at the first model call and still open), not in the request's episode; `llm_calls.task` does carry the request id, so the join works there. The fake model's answer fails the PLAN format, so the reply is `failed:` with an empty reason. |
| The Lucy turn is one episode (request, command, reply) | Yes (`lucy-claude|C|…`, ended by `Stop`, `episode.ended` with 3 entries). |
| Collector change references between them | Yes (`changes: system_jobs 1`, `hardware 3`, `bundle_sizes 51`, `system_jobs 3`). |
| `llm_calls` one row per Lazy model call | Yes: 3 rows (`role stateless`, `provider claude`, `task` = the request id) for the 3 calls; after the setting change the next request's rows say `model sonnet` (applies on the next call, no restart). The Logs summary's calls are `role task`, `task` null, and are journaled under source dashboard. |
| `--bus tail '*'` showed the events live | Yes: 120 events over the whole run, ids contiguous (#20–#139, no gap, no duplicate): `journal.*`, `llm.call`, `episode.ended`, `state.changed.*`, `summary.built`, `settings.changed`. `--bus status`: `bus up: pid <collector>, 4 subscriber(s)`. |

Never freeze: the scratch store held with `BEGIN EXCLUSIVE` from a Python shell for 10 s while the Dashboard got `4` and `i` and Lazy ran two `echo` lines. The Inspector drew in 0.55 s, the Lazy lines' output appeared in 0.40 s and 0.82 s; no pane stalled. After the release, the five entries (Docker & containers: selected, Inspector: opened, two Lazy command/output episodes, Users & services: selected) were written with their original times (21:31:26–27) and published at 21:31:35. The collector logged one `collector step failed: database is locked` and carried on.

Found during the check (not fixed here; scope frozen):
1. **Bus socket path length.** The first scratch HOME made `<data_dir>/bus.sock` 109 bytes; macOS allows about 104, so the collector logged `collector bus not started: OSError: AF_UNIX path too long` and subscribers polled (they still received everything). The owner's real path is far shorter; a long `paths.data_dir` or HOME would hit it. The check was re-run with a shorter scratch HOME (103 bytes).
2. **Lazy's model-call rows are not in the request's episode** (above). A fix keys the gateway's journal row by the call's `task` (the request id) when the source is lazy.
3. **One-word commands route to Lazy** (pre-existing since Dec 10): `terminal.zsh` computes the first word as `${${(z)BUFFER}[1]}`, which for a one-word line is its first character, so `ls` became `whence -w l` → "'ls' is not a command". Owners with an alias for that letter (`l`) never see it. `${${(Az)BUFFER}[1]}` fixes it. The check used `ls -la`.
4. The Lazy reply for a failed request is `failed:` with an empty reason.

The AI view (AI Wiring) and the removal of the root shims moved from plan 19 to plan 20 (ruling, Dec 13); switching a profile's model is today the Settings `=` edit of `llm.profiles.<name>.model`.

## 7. Constraints
- **Settings in `config/`** (each listed in `config/README.md`):
  - intervals, the floor cadence, staleness, retention;
  - the summary budget and tuning schedule;
  - half-lives and thresholds;
  - the daily learning budget;
  - the embedder;
  - journal switches.
- **Security boundaries stay in code:**
  - masking;
  - the MCP tools never run arbitrary commands;
  - shortcuts still go through Lazy's Enter approval;
  - the SSH probe is read-only and runs only on hosts the user has already SSH'd into;
  - the tuning prompt can't touch code or rules.
- **Testing:** never touch `lucytop-main`. Use `LUCYTOP_SOCKET` with a scratch HOME. The login service is tested with a scratch label and scratch paths.
- **Style:** dense; surgical changes; `overview()` keeps its structure.

## 8. Calls made by Claude (the owner may override)
1. Only actual secret values are masked, so readable values stay readable. "Home and Rail look the same" means "the same except masked secrets".
2. `state` jobs produce change events; `metric` jobs only produce rollups.
3. `report` stays live, with a timestamp. Heavy sections may become on-demand jobs later, never scheduled ones.
4. All tables are created in stage 1. Stage 1 is planned in detail now; later stages are planned when they are reached.
5. Lucy Claude's activity is captured through Claude Code hooks in its launch settings, with transcript reading as the fallback.
6. Memories go in SQLite (there are many and they change constantly). Recipes and context documents are files.
7. Automatic memory proposals use the cheap `classify` model, capped by a daily budget.
8. ~~Embeddings off by default~~ → superseded by the owner: MiniLM vector search is on by default, with keyword and structured matching beside it (hybrid).
9. Order of stages: summary and history (2) before the journal (3), because the summary removes most of the 20-second warm-up on its own.

10. **macOS permissions.**
    - The background login service doesn't inherit Terminal's privacy permissions (Location for the Wi-Fi name, Full Disk Access, and so on).
    - Jobs that need them are tagged `needs: interactive` in config. They run in the dashboard-hosted collector while LucyTop is open. In the background, the store keeps their last value with its age.
    - The user is never asked to grant permissions to a new identity. A signed helper is a later packaging question.
    - "Home and Rail look the same" therefore holds while the dashboard is open.
11. **Detail views and actions.**
    - The detail views (explorer, services, network, docker) and `--inspect` move to the store in stage 2.
    - Any action (kill, restart, Wi-Fi toggle, confirm) re-checks its target live, just before acting. An action never relies on a stored reading.
12. **What "discovery command" means:**
    - For Lucy Claude: a shell, file-read or search call, or an MCP look tool, that reads machine state rather than the user's project files, made before its first change or answer in that request.
    - For Lazy: the CHECKs run per request.
    - Measured as the 7-day median per request.
    - ~~Automatic rollback~~ **(23) A rollback draft** for a summary spec needs at least 30 requests under the new spec and a median at least 20% worse than under the previous one (both thresholds in config).
13. **Remote probing (conservative).**
    - LucyTop probes only the host of a pane currently running `ssh <host>`, and only while that session is open.
    - It uses key or agent authentication with `BatchMode=yes`, so it never prompts and never stores passwords.
    - The background service never opens SSH connections on its own.
14. **Writers.**
    - The store uses WAL with a busy timeout, and several processes write to it: the collector, the fallback collectors, the Lazy relay, Claude Code hooks, `lucy_mcp` and the summary builder.
    - "Single collection" means one collector per host writes the state tables. It is not a single process for every table.
15. **Journal vs. the catalog.**
    - From stage 3, the journal is the record. Lazy's `catalog.sqlite3` trace keeps running alongside it until stage 4.
    - In stage 4, `lazy_optimize` reads episodes from the journal and the catalog trace is retired. `baseline.sqlite3` timings stay as they are.
16. **The runbook stays in Lucy Claude's launch prompt**, appended after the permanent context documents and the machine card. It is also indexed for `recall`. `runbook_save` is unchanged.

## 9. Left to the builder
- Exact schemas, indexes and JSON encodings.
- Tuning demand time-to-live values.
- Naming and restarting the hidden collector window.
- The diff algorithm for `changes` (row label as the key, to start).
- Rules for grouping journal entries into episodes.
- The summary renderer's format within the schema.
- How toolchains are discovered (from PATH, with no fixed list, and without running arbitrary `--version`).
