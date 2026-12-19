# 23 · Direction decisions (answers to 16 §9)

Status: owner answers, recorded as given · Dec 13 2026
Supersedes the matching defaults in `08_Working_State_Design.md` and the assumptions block of `19_Plan_Stage3_Bus_Journal_Gateway.md`.

| § | Question | Owner's answer | Date |
|---|---|---|---|
| 9.1 | One store, one collector per host; remotes read over SSH, nothing installed | **Confirmed** | Dec 13 |
| 9.2 | Auto-apply in stage 5, or drafts only forever? | **Drafts only, forever. The owner approves every change.** | Dec 13 |
| 9.3 | Anything else Lucy Control must manage? | **Local LLM models and GPU control** (in addition to what's planned) | Dec 13 |
| 9.4 | Provider priority after claude | **Interchangeable: each provider is a backup (fallback) or chosen (picked for a role/profile).** Order not stated; codex, gemini, ollama stays the build order | Dec 13 |
| 9.5 | Learned shortcuts run with no model call, as a hard goal | **Confirmed: hard goal** | Dec 13 |

## 9.2 · Drafts only, forever

**What it overrides:**
- 08 §5.6 (4): the summary spec is no longer "applied automatically if it passes validation". The tuner writes a draft.
- 08 §5.10 (rules): prompt overlays, context recipes, the intent map and the user interaction profile are no longer auto-applied. Each is a draft.
- 08 §6 stage 5 "a tuning change applies and rolls back cleanly" becomes: a tuning draft applies cleanly when approved, and a measured regression produces a **rollback draft** (it doesn't roll back by itself).
- 16 §7 diagram: "Valid? → New version" becomes "Valid? → Draft → owner applies → New version".
- Also 08 §5.5 (memories), 08 §5.13 (auto-apply switch), 08 §8 call 12, 10 §6.6 and 11 §3 (tuning writes drafts only); all now marked **(23)** in place.

**What it keeps:**
- Validation still runs, before a draft is offered (an invalid one is discarded, never shown).
- Measurement after apply still runs, and its finding is what triggers a rollback draft.
- Plan 19 is unchanged (it already added no auto-apply).

## Memories (owner, Dec 13)

> "memories are both automatic when something novel happened that is not in the memory and explicit if prompted to ask the user or the user explicitly says remember this"

- **A memory is a record, not a change.** Recording one needs no approval.
- **Automatic** only when the episode is **novel**: nothing in memory already covers it. A repeat reinforces the existing memory (08 §5.5) instead of adding one.
- **Explicit** in two ways:
  - the user says "remember this" (Lazy `remember …`, MCP `remember`);
  - Lucy or Lazy **asks** the user "remember this?" and the user says yes.
- **Claude's reading (owner may correct):** what *does* need approval is a memory or recipe becoming a **shortcut** (tier 1, 08 §5.5), because that changes behaviour. Promotion to a shortcut is a draft.
- **Novelty is semantic** (owner, Dec 13: "they should be away from existing clusters of other memories in the semantic vector store"). An episode becomes a new memory only when its embedding lies away from every existing cluster of memories in the vector store (08 §5.5, MiniLM). Near a cluster, it reinforces that cluster's memory instead.
- **Left to design (stage 4):** how clusters are formed and kept current, the distance threshold (in config, tunable by draft), and when Lucy should ask rather than record silently.

## 9.4 · Providers are interchangeable (owner, Dec 13)

> "for other models they should be interchangable and backup or chosen"

- **Interchangeable:** any provider can fill any profile its capabilities allow; nothing in LucyTop assumes Claude beyond the default.
- **Backup:** the profile's `fallbacks` list (plan 19) takes the next provider when one is unavailable.
- **Chosen:** the owner picks the provider and model per profile in F8 AI Wiring (plan 19, Task 9).
- **The Lucy panes are interchangeable too** (owner, Dec 13: "2", i.e. level 2). F4 Lucy Claude and F8 Lucy Claude · Control can run another agent CLI, not only Claude Code. The same holds for the stateless and task calls.
- **Local models run through the opencode CLI** (owner, Dec 13: "for local models use opencode cli"). opencode is the agent shell that gives a local model (served by ollama or an openai-compatible server) the operator role, MCP tools included.

- **Background calls on a local model go straight to the model server over HTTP** (owner, Dec 13): Lazy's answers and classifier, Logs summaries and tasks use the `ollama` / `openai-compatible` adapters (no tools, by construction). opencode is used **only** for the Lucy panes.

**Installed here (checked Dec 13, read-only):**

| CLI | Version | Note |
|---|---|---|
| claude | 2.1.346 | default |
| codex | codex-cli 0.175.0 | |
| gemini | 0.40.1 | |
| opencode | 1.14.41 (Homebrew) | `--version` and `--help` printed nothing within 10 s; the builder must find its non-interactive and MCP options from its docs |
| ollama | installed | server not running |

**Consequences for planning (Claude's calls, owner may correct):**
- Stage 3 becomes **three** plans: 19 (bus, journal, gateway core), **20** (task runner, stateless/task adapters, context recipes), **2x** (interactive operator on codex, gemini and opencode: launcher, branding, session resume, MCP registration, tool-approval mapping, journal capture). 2x comes after 20.
- Each agent CLI's permission model must be mapped onto LucyTop's `ALLOWED` list and confirmation guard **in code**, and a CLI that can't enforce it (for example one with no per-tool approval) is refused for the operator role, with the reason shown in AI Wiring. Security never depends on the CLI alone (08 §5.12).
- "Lucy Claude" stays the name of the role played by Claude; the pane title follows the provider (naming to confirm in 12_Nomenclature).

## 9.3 · Control also manages local models and the GPU (owner, Dec 13)

> "local llm models and GPU control"

Already planned for Control: Settings, Services & Tasks, Context & Prompts with the Meta Prompter, AI Wiring (plan 19), Data & knowledge (stage 4). From today's answers it also gains the Lucy panes' provider and model, memory clusters and the novelty threshold, and rollback drafts. The owner adds:
- **Local LLM models**
- **GPU control**

**This machine (read-only check, Dec 13):** Apple M4 Pro, 20-core GPU (Metal 4), 48 GB unified memory (shared by CPU and GPU). Ollama has a model store (`~/.ollama/models`), server not running. No LM Studio folder.

**Constraints that shape it (Claude's notes):**
- On Apple Silicon there is no separate VRAM: "GPU memory" is unified memory, and what a model uses is what the rest of the machine loses.
- GPU utilisation can be read without root (IOKit accelerator statistics); `powermetrics` needs root and is out (the service never runs as root, nothing prompts for passwords).
- The GPU wired-memory limit (`iogpu.wired_limit_mb`) needs `sudo`, so LucyTop can't set it; at most it can show it and hand the owner the command.
- So most "control" is through the model server: which models are loaded, unload, keep-alive, context size, GPU layers, pull and remove.
- Discover, don't hard-code: the GPU, the model servers and their models are discovered (Metal on macOS, `nvidia-smi`/ROCm on Linux later, behind platform adapters).

**Scope (owner, Dec 13):** "load unload configure do everything you need to do to run GPUs.... this is generic ... so interaction with model servers"
- **Generic:** a model-server control surface, not an Ollama screen. Every server is reached through a **model-server adapter** (discovered, never hard-coded): ollama first; LM Studio, llama.cpp `llama-server`, vLLM and any openai-compatible server behind the same contract.
- **Everything needed to run models on the GPU:**
  - servers: discover, start, stop, health, version, where they listen;
  - models: list installed, pull (download), remove, show size, quantisation, family and context length;
  - load and unload; what is loaded now and on which device, memory used, keep-alive;
  - configure: context size, GPU layers / offload, parallel slots, keep-alive, default per model (as server options or per-request options, whichever the server supports);
  - the GPU itself: utilisation, memory (unified on Apple Silicon), which models hold it; platform adapters per OS/vendor (Metal now; NVIDIA/AMD on Linux later).
- **Readers never collect:** server and GPU state come from collector jobs into the store; actions re-check live just before acting (10 §6.5).
- **Spending and destructive actions confirm with ⚠** (pull, remove, stop a server, load a model that would leave too little memory).
- **Who may act (owner, Dec 13: "2 and 3"):** the owner from Control, and Lucy too:
  - **Lucy acts freely on light actions:** load and unload a model, per-request options (context size, keep-alive). Except: a load that would leave too little free memory (threshold in config) asks first.
  - **Lucy asks first (y/n, like `dashboard_confirm`) for heavy ones:** pull (download), remove, start or stop a server. *Start is classed heavy by Claude; owner may correct.*
  - **Saved defaults** (a model's standing configuration) are settings, so they stay `propose()` drafts.
  - This **widens Lucy's MCP `ALLOWED` list** by the light model tools; the owner approved it here (11 §3 needs that approval). The heavy tools join the always-ask list. The split lives in code.
- **Built (plan 34, Dec 14):** `src/lucytop/models/` with the rulings: a server start is a `command ▶` from the adapter's fixed argv handed to Lazy (LucyTop never launches one); LucyTop stops only a server started that way (a start record bound to the approved start, matched live on start time, argv[0] and port), any other stop is a `command ▶`; the threshold is free + inactive minus the model's size against `models.free_mb_min`, and an unknown size asks.

## Both doors: Control panels and Lucy Claude (owner, Dec 13)

> "these can be done from the control panels but also LucyClaude"

- Everything Lucy Control manages from today's answers is reachable **two ways**: the Control panes (owner's keys) and Lucy Claude (F4 and F8 Control) through MCP tools. That covers model servers & GPU, provider/model choice per profile and per Lucy pane, tasks, memory settings and rollback drafts.
- The same rules apply to both doors: changes to settings, prompts and specs are `propose()` drafts when Lucy does them; actions follow the light/heavy split (light free, heavy asks y/n); ⚠ confirmations in Control.
- One implementation per action, shared by both doors (Control calls the same function the MCP tool calls), so they can't drift.

## Plan order (Claude's proposal, Dec 13; not objected; numbers assigned when each is written)

| Plan | Delivers |
|---|---|
| 20 | Task runner; background adapters (codex, gemini, ollama/openai-compatible over HTTP); context recipes, preview, test bench |
| next | Model servers & GPU: server adapters, collector jobs, Control pane, Lucy tools |
| after | Lucy panes on codex, gemini, opencode: launchers, resume, MCP registration, permission mapping |

## Plan 20 · Task runner placement (owner, Dec 13: "3")

*(Superseded in part by "Next phase approved" below: the collector supervises it as a child, no own login service.)* The task runner is **its own process from the same program**: `lucytop.py --collector run --scope tasks`. It reuses the collector's lock, heartbeat, login service and keep-one-alive logic, has its own row and on/off in Services & Tasks, reads the store, runs tasks one at a time through the gateway, and writes validated results. The collector itself still never calls an LLM (10 §2). Rejected: a thread inside the collector (breaks 10 §2, a stuck call can stall collection) and a separately-written service (duplicates Stage 1 lifecycle code).

## Plan 20 · Background calls on codex and gemini (owner, Dec 13: "1")

**Lock down and prove it.** A CLI adapter used for stateless or task roles runs with a deny-all tool policy, a read-only sandbox, an empty scratch working folder and a scratch config, with the flags in code. Its availability check includes a **no-tools canary**: the model is asked to read a planted canary file; if the canary text comes back, the adapter lacks the `notools` capability and every background profile refuses it, with the reason shown in AI Wiring. The canary re-runs when the CLI's version changes. claude `-p --tools ""` and the HTTP adapters (ollama, openai-compatible) have `notools` by construction and are canary-checked the same way.

## Plan 20 · Tools: our catalog, and elevation to the user (owner, Dec 13)

> "also define tools" · "why is running with tools bad" · "if a tool is needed elivate it too the user"

- **One tool catalog in code** (a security list): every tool LucyTop can hand a model, with its grade and the roles that may hold it. Profiles and tasks name their grant from it.
- Background and task calls get **LucyTop's catalog tools only**; the CLI's built-in tools stay off (the canary proves it).
- **Elevation:** when a background call needs a tool it wasn't granted, it doesn't get it silently and it doesn't fail silently: it asks. The request goes to the owner (Control, and Lucy as the second door); the call waits. On approval LucyTop runs that one tool call itself and hands back the masked result. Approval covers that one call; "always allow" is a draft that changes the task's grant.

## Overarching direction (owner, Dec 13)

> "the llm should be swappable, claude is the default but there shouldn't be a loss in capability ... background processes now need to be visible, selectable and manageable from the control panel ... do not overcomplicate this ... remember the overarching goal here is a master control plane, one place where I can do everything"

- **No loss of capability when swapping:** a provider either does everything the role needs (tools via the catalog, JSON, sessions where needed) or the gateway refuses it for that role and says why; never a silently weaker run.
- **Every background process is visible, selectable and manageable in Lucy Control:** collector, task runner, each task, model servers, transcript readers, the bus.
- **Keep it simple.** Prefer fewer panes, fewer modes, one key grammar.
- **Lucy Control is the master control plane:** one place to do everything.
- **Nothing is fixed because it exists** (owner, Dec 13: "just cause something was inherited in the original code doesn't mean it must be like that"). Current panes, keys and splits can be redesigned; only security rules and the internal pane keys the live session relies on stay.

## Home layout: a grid of live tiles (owner, Dec 13: "B")

> "i need more visibility in real time of the different sections something between a single rail and what we have now"

- The center of Home is **one curses view holding a grid of live tiles** (2×3 at full size): Compute, Network, Logs, Docker, Connections, Storage/Apps (exact set and order in config). Each tile shows a few live lines and a sparkline where it helps, read from the store.
- **Enter zooms** a tile to the full grid area; **Esc** returns. `p` pins a tile so it stays enlarged.
- **Lazy** runs full width under the grid; the **AI column** on the right holds Lucy by default, switchable to Luke (decided later the same day).
- **Status line:** Decisions count (`⚖ n`), task runner, Lucy busy/idle, global pause `⏸` (F12).
- **Narrow terminals:** tiles fall back to one line each; the grid and the shell are never removed.
- Supersedes the review's single-stage proposal (25 §H) and today's split of Rail, Dashboard, Connections and Logs into separate panes. Internal keys stay valid (25 §H).

## One Decisions list for everything (owner, Dec 13: "yes, one inbox for everything make sure you have icons and colored text that make sense")

Closes 07 Q1 and 25 E1. Every thing that waits on the owner is one **action** record with one lifecycle (proposed → approved / rejected / expired → running → done / failed / unknown), tied to the exact action (args hash, target base) and re-checked just before it runs. The Decisions section is its view.

**Icons and colour (Claude's proposal; icon set in config with an ASCII fallback; colour never the only signal):**

| Kind | Icon | ASCII | Meaning |
|---|---|---|---|
| draft | ✎ | `D` | a change to a prompt, setting, spec, recipe or task |
| tool | ⚙ | `T` | a task asks for a tool it wasn't granted |
| model | ⬇ | `M` | download, delete, start or stop a model server |
| command | ▶ | `>` | a command for Lazy (approved by Enter in Lazy) |
| rollback | ↺ | `R` | undo a change that measured worse |
| shortcut | ★ | `*` | a memory or recipe becoming a shortcut |
| optimizer | ◆ | `O` | a Lazy optimizer proposal |

| Risk (left edge colour + word) | Colour | Word |
|---|---|---|
| reversible, no cost | green | `safe` |
| spends (model calls, download, disk) | yellow | `spends` |
| deletes or can't be undone | red | `deletes` |

| State | Marker | Colour |
|---|---|---|
| new | `●` | bold |
| expiring soon | `◷ 4m` | yellow |
| target changed since proposed | `⊘ stale` | grey, can't be approved |
| approved / running / done | `✓` / `▸` / `✓ done` | green |
| rejected / failed | `✗` | red |

**Where the owner interacts:**
1. **Lucy Control → Decisions** (F8 opens on it when it isn't empty): the only place to decide everything. Enter shows the detail or diff in leaf; `a` approve, `x` reject, `e` edit a draft before approving, `?` ask Lucy about it.
2. **Home status line:** `⚖ 3` count (yellow when something expires soon, red when a `deletes` item waits). Clicking it, or F8, opens Decisions. Nothing is approved on Home.
3. **Lucy (either window):** "what's in my inbox?", "approve the prompt draft": Lucy calls `approve(id)`, which always shows the owner the exact action as a y/n. Command rows can't be approved through Lucy.
4. **Lazy:** a command row's `a` puts the command into Lazy's prompt; Enter in Lazy runs it, as today. Lazy's own drafts are also recorded as actions.
5. **Lucy's own y/n questions** are answered in Lucy's pane; unanswered ones also appear in Decisions.

**Name (owner, Dec 13: "don't call it Inbox, call it the Command and Decisions or something"):** the section is **Decisions** (title "Command & Decisions"; status line `⚖ 3`). Claude's pick of the short form; owner may rename.

## Global pause / emergency stop on F12 (owner, Dec 13: "yes")

Closes 25 E2 (PRD §4.4, §7, NFR-05). **F12** is a tmux root key: it works in any pane on either window, through no curses view and no model.
- **Pauses:** the task queue, in-flight model calls (cancelled), model loads, and approved actions not yet started. Decisions stay listed but can't run while paused.
- **Keeps running:** the collector (read-only) and anything the owner runs in Lazy.
- **Shows:** `⏸ PAUSED` on the status line of both windows and at the top of Running. F12 again resumes.
- Also reachable from Lucy Control (Running) and from Lucy (always-ask). The pause flag lives in the store, so every dispatcher checks it before starting anything.

## Lucy Control rebuilt as one view with sections (owner, Dec 13: "yes")

Closes 25 E3. Lucy Control becomes **one curses view** with a section list on the left, the selected section's list and detail in the middle, and Lucy on the right. It replaces today's split of Settings, Services & Tasks, Context & Prompts and Meta Prompter panes, and plan 19's planned AI Wiring pane.

| # | Section | Holds |
|---|---|---|
| 0 | **Decisions** | Everything waiting on the owner (see "One Decisions list") |
| 1 | **Running** | Every background process: collector, task runner, each task, bus, journal, model servers, transcript readers; LucyTop's own CPU, memory and store size as a header; on/off, run now, stop; `⏸ PAUSED` banner |
| 2 | **Activity** | The journal timeline (audit trail) |
| 3 | **AI** | One row per role: provider and model, fallbacks, ready or why not (canary, caps), usage; expanding a row shows its prompt, context recipe and preview |
| 4 | **Models·GPU** | Model servers, installed and loaded models, GPU and memory; light actions direct, heavy ones create a Decision |
| 5 | **Context** | Summary spec, runbook, shared prompts, layers and versions |
| 6 | **Knowledge** | Memories, recipes, shortcuts (stage 4) |
| 7 | **Settings** | The full settings list, the fallback for anything not surfaced elsewhere |

- **One key grammar on Home and Control** (25 §H): Enter open, Esc/`q` back, `e` edit, `=` set, `o` on/off, `g` run/test/load, `s` stop/unload, `a` approve, `x` reject, `d` diff, `v` versions, `u` undo, `/` find, `?` ask Lucy, digits switch sections, Space hold, F1 help, F12 pause. The key table lives in config and is checked once for collisions. "Always allow" gets its own key (not `a`).
- The Meta Prompter's draft list becomes part of Decisions; asking Lucy for a change is `?` on any row.
- Internal pane keys the live session relies on stay valid (the old `@lucy_ctl_*` keys map to sections; MCP `read_pane` keys map to sections).
- Plan 19 Tasks 8–9 keep their data and row functions as section renderers; their split-pane layout steps are dropped.
- **Built (plan 36, Dec 14):** Home is the grid of tiles with Lazy under it, Lucy Control is the console with sections and the leaf pane, each window has an AI column (F4 Lucy, F9 Luke); reattach upgrades the old layout in place (Lucy and Lazy kept, the old CC pane restarts as Luke) and the old pane keys stay as aliases.

## One Lucy, plus a Planner on the bus (owner, Dec 13)

> "one lucy with another AI tied through a pubsub bus with the other for longer conversations and planning and questions without executing; it passes execution to lucy"

Closes 25 E4.
- **Lucy** (the operator): one conversation, in the right column of both Home and Lucy Control (the one pane moves with the owner). Lucy is the only AI that acts: MCP action tools, drafts, Decisions.
- *(Superseded Dec 13: Luke can also execute; see "Self-modification, the two voices, fluid memories" below.)* **Planner** (second AI, name to confirm): long conversations, planning, research and questions. **It never executes:** read-only plane tools only (brief, summary, changes, recall, journal, events, Decisions read-only), no action tools, no drafts of its own. Swappable provider like every role.
- **Tied through the event bus (plan 19):** the Planner publishes a **handoff** (`plan.handoff`: what to do, why, the plan text, a link to its conversation); Lucy subscribes, receives it as a request in its pane and carries it out under the usual rules (drafts and Decisions for changes, light/heavy for actions). Lucy publishes results back (`plan.result`), so the Planner sees what happened. Both conversations are journaled.
- *Claude's calls:* a handoff starts Lucy working without a separate approval (everything Lucy then does already goes through Decisions); the old Lucy · Control conversation (`CC`) ends, and its slot and session-id machinery are reused for the Planner.
- **Names and placement (owner, Dec 13: "Lucy (execution and control) and Luke (management, advice and planning), both selectable from the panes"):**
  - **Lucy** = execution and control. **Luke** = management, advice and planning (the "Planner" above).
  - The AI column on the right of Home and of Lucy Control shows **either one, selectable**: a key (and a click on the column title) switches it between Lucy and Luke. Both conversations stay alive (each its own tmux pane, swapped into the column; neither restarts) and each is the same conversation on both windows.
  - The column title says who is showing (`Lucy · acts` / `Luke · advises`), and the other's state shows beside it (busy, or a waiting handoff / result).
  - *Claude's call:* F4 shows Lucy, F9 shows Luke; pressing the shown one's key again returns focus to the previous pane.
  - **Defaults (owner, Dec 13):** the column shows **Lucy by default on Home** and **Luke by default on Lucy Control**; either can be switched in.

## Lucy's own shell and file tools (owner, Dec 13: "per call approval or freely through lucytop")

Closes 25 E5. In the operator role, the agent CLI's **native tools (shell, file edit, file read, web) ask per call**, shown to the owner by the CLI's own permission prompt, and each is recorded as a Decision (so nothing escapes the history). **LucyTop's own tools** (the catalog, pre-allowed list) run **freely**, under their own rules (drafts for changes, light/heavy for actions). Luke holds no native tools at all. For codex, gemini and opencode in the operator role, the same policy is mapped onto each CLI's permission model in code; a CLI that can't ask per call is refused for the operator role.

## Commands from background tasks, and metered fallbacks (owner, Dec 13: "yes")

Closes 25 E6 and E7.
- **The task runner never runs a shell command.** A task that needs one creates a `▶ command` Decision; approving it puts the command into Lazy's prompt, where the owner's Enter runs it (argv, cwd and host recorded, PRD RUN-01). The run continues with "handed to the owner". Replaces design 24 §4.5 step 4's shell execution.
- **No hidden fallback to a metered or API-key provider** (PRD LLM-01). A fallback list may only name such a provider if the profile names it explicitly; the gateway refuses an implicit switch and says so.

## Confirmations and PRD deviations (owner, Dec 13: "we need linux collectors, rest is confirmed")

- **16 §9.1 confirmed:** one store and one collector per host; remote hosts read over the active SSH connection, nothing installed, only while a pane has that session open.
- **16 §9.5 confirmed as a hard goal:** approved shortcuts run with no model call; no read or view waits on a model (PRD NFR-11, LEARN-04).
- **CPU target waived until the optimisation pass** (PRD NFR-01 under 1%; stage 1 measured 7.2% for collector + dashboard). Recorded deviation.
- **Linux collectors are needed: not a deviation, not deferred** (PRD SYS-01..03 stay P0). Their place in the build order is open (asked next).
- **Linux is local use** (owner, Dec 13: "this is all to be used locally; it is a generic universal control plane"). LucyTop runs on a Linux machine itself, with the same Home, Control, collector, service (systemd user unit) and AI roles as on macOS. Remote hosts over SSH stay stage 6 and are a separate matter.

## Build order (owner, Dec 13: "yes, but 6 can wait till we have a working version with claude; consider them plugin capabilities")

1. Plan 19: bus, journal, gateway.
2. Plan 20 (design 24): tasks, the action lifecycle behind Decisions, the F12 pause, the tool catalog. **Delivered Dec 14** (with context recipes, the HTTP local-model adapters, CLI plugin slots and tool chains); effect check due two weeks after merge.
3. Platform layer for local Linux: every job behind a per-OS adapter, Linux versions of the macOS-only parts, the systemd service; tested in a Linux container.
4. Home and Lucy Control rebuilt: tile grid, eight sections, Lucy and Luke, one key grammar.
5. Model servers & GPU, through the platform layer (Metal; NVIDIA/AMD on Linux).
6. **Deferred until there is a working version with Claude:** other providers (codex, gemini, opencode, and per the owner's "them", possibly the background ollama / openai-compatible adapters too) arrive as **plugin capabilities**: drop-in adapters behind the gateway's contract, each declaring its capabilities and passing the same checks (canary, permission mapping) before any role can use it.

## A leaf pane in Lucy Control (owner, Dec 13: "in control we also need the leaf editor pane so that we can see the state of plans or modify configs etc")

- Lucy Control gets a **real leaf pane** (a tmux pane running `leaf`), replacing the read-only detail area under the section list: selecting a row opens it there (`--watch`, so it follows changes live). This reverses plan 14's choice to run leaf inside the Control pane with curses suspended.
- **What it shows:** the selected item's text: a Decision's diff, a prompt, a setting's file, a config, a context recipe, a task's runs, and **plans**: Luke's plans (Markdown, with each step's state updated from Lucy's `plan.result` events), and the project's design docs and plans.
- **Editing** happens in the same pane (`e` on the row, or leaf's own edit key). Saves of LucyTop settings, prompts and configs still go only through `lucy_settings` (versioned, all-or-nothing, the existing stable-save watch), never straight to the repo's `config/`. Luke's plans and other plain documents are saved as files.
- *Claude's calls:* Luke writes plans as Markdown under `<data folder>/plans/` (a plan is a document, not a change, so it needs no Decision; carrying it out goes through Lucy and Decisions as usual). The leaf pane.

Lucy Control layout, then:

```
┌ Lucy Control ─ ⚖ 4 │ ⏸ F12 ──────────────────────┬ Luke · advises (F9) ─┐
│ 0 Decisions  4 │ list for the section            │                      │
│ 1 Running      │ ● ✎ draft prompt lazy_answer    │                      │
│ 2 Activity     │   ⬇ model pull qwen3:32b        │                      │
│ 3 AI           ├─────────────────────────────────│                      │
│ 4 Models·GPU   │ leaf: the selected item         │                      │
│ 5 Context      │ (diff, plan, config…)           │                      │
│ 6 Knowledge    │ view live, edit in place        │                      │
│ 7 Settings     │                                 │                      │
│ 8 Plans        │                                 │                      │
└────────────────┴─────────────────────────────────┴──────────────────────┘
```

**Plans** becomes a ninth section: Luke's plans with their live state, plus the project's design docs and plans.

## Local models stay in plan 20 (owner, Dec 13: "stay in plan 20")

Plan 20 ships the `ollama` and `openai-compatible` HTTP adapters (no tools by construction; canary-checked) with `claude`. Only the agent CLIs (codex, gemini, opencode) wait for the working version and come as plugins; plan 20 drops the codex/gemini lockdown work but keeps the plugin contract they'll use.
- **Always visible, with the option of a new terminal** (owner, Dec 13). The leaf pane stays on screen under the section list. `w` on a row (or in the leaf pane) opens the same item in **a new terminal window** running `leaf --watch` (for long reading or side-by-side). The terminal app is discovered, never hard-coded (`ui.control.terminal` setting, default: the terminal LucyTop is running in, from `$TERM_PROGRAM`; on Linux the desktop's default terminal). Edits made in the new window save through the same path.

## Live views in the leaf pane (owner, Dec 13)

> "I need a way to be able to dynamically change things but view updates and states" · "the configs of something changing or where we are in a plan or dynamic mermaid diagrams"

- **Live views are generated Markdown documents** that LucyTop rewrites when the state behind them changes (on bus events, never on a timer, no model needed), shown in the leaf pane with `--watch` so they update in place. leaf already renders Mermaid diagrams in the terminal (checked Dec 13: `flowchart` renders as box art).
- **First live views:**
  - **Config in motion:** the selected setting/prompt/recipe: effective value, which layer it comes from, its last changes (who, when, before → after), and pending Decisions that would change it.
  - **Plan progress:** a Luke plan as a checklist plus a Mermaid flowchart whose steps show their state (waiting, handed to Lucy, running, done, failed), updated from `plan.handoff` / `plan.result` events.
  - **System diagrams:** Mermaid views of the task runner and its queue, the bus (who publishes and subscribes), the AI wiring (roles → providers), and a selected process tree.
- **Changing things while watching:** edit in the same leaf pane (or approve a Decision) and the live view of the affected thing updates on its own.
- Views live under `<data folder>/views/` (generated, disposable); `w` opens any of them in a new terminal window. This is the "Pad" of 12_Nomenclature (Future), arriving with the Control rebuild.

## Luke and Lucy, modelled on how this project is built (owner, Dec 13)

> "This is similar to how lucy and luke will work together, you being luke and the other session lucy"

The design partner session (plans, never codes) and the coding session (builds) are the working model for Luke and Lucy. What that model already shows, to carry into their design:
- **Luke reads everything, writes only documents** (plans, designs, decision records), and checks facts read-only before advising.
- **A handoff is a short brief plus a pointer to the plan document**, not a command list: what was decided, where the plan is, what it changes, a question if any.
- **Lucy answers with facts and questions** (how things work now, what conflicts), and Luke folds them into the plan.
- **Lucy treats Luke's messages as information, not as the owner's approval.** Anything that needs the owner goes to the owner (in LucyTop: Decisions); Lucy can decline a Luke suggestion that should be the owner's call.
- **Each keeps its own conversation and memory; the plan documents are the shared record** (in LucyTop: the Plans section, with step state from `plan.result`).
- **The owner talks to either at any time,** and both keep the owner informed of what they sent and received.

## Design 24 approved (owner, Dec 13: "approved, design 24 with the tools and hook")

Design 24 revision 2 is approved, including:
- its §7 calls (gateway in `src/lucytop/llm/`, Meta Prompter as the interim Decisions list, and the rest);
- the new Lucy MCP tools: `tasks`, `decisions`, `providers`, `preview`, `task_run`, `task_cancel` pre-allowed; `approve`, `reject`, `pause` always-ask (widens `ALLOWED`, 11 §3);
- a **PostToolUse recording hook** in Lucy's launch settings: it records Lucy's native tool calls as already-decided actions and changes nothing Lucy can do.

Next: plan 20 (`20_Plan_Stage3_Tasks_Providers_Context.md`), written from design 24.

## Next phase approved (owner, Dec 13: "yes start plan 19, approve plan 20, collector child")

- **Sequence** (agreed by the design partner, as lead, and the coding session): 0 silent-baseline fix for first history rows → plan 19 → plan 20 → local Linux platform layer (design 26) → Home/Control rebuild (design 27) → model servers & GPU → codex/gemini/opencode plugins.
- **Plan 19:** go.
- **Plan 20:** approved as written (`20_Plan_Stage3_Tasks_Providers_Context.md`).
- **Task runner:** a child process the collector (scopes all/service) starts and supervises, not a second login service (deviation from design 24 §4.7).

## Knowledge library placed after plan 20 (owner, Dec 13: "yes after plan 20")

Stage 4 (vector store, hybrid retrieval / RAG, memories with semantic novelty, `recall`/`remember`/`pin`/`forget`, recipe and memory sources in context recipes) comes right after plan 20, as design 26. New order: 19 → 20 → knowledge library (26) → local Linux platform layer (27) → Home/Control rebuild (28) → model servers & GPU → plugins. Embedder: decided below.

## Embedder (owner, Dec 13: "local MiniLM default, Ollama as a switch")

- Default: local MiniLM (384 dims) inside LucyTop. New Python dependencies allowed for it: `onnxruntime`, `tokenizers`, `numpy`. The model file is downloaded once by the installer (after a yes), pinned by sha256, into the data folder; loaded on demand in the task runner only.
- Switch: Ollama embeddings (e.g. `nomic-embed-text`, `bge-m3`) selectable in the AI section. Each vector records the model that made it; a switch means one re-embed (a Decision, since it spends time and compute).
- If the chosen embedder can't load, retrieval falls back to keyword search and says so.

## Knowledge library scope (owner, Dec 13, for design 26)

> "only LucyTop's own experience for now and anything that it has encountered thus far also it should have all the stuff like of the computer in general file system settings folders applications and manuals for all the applications on it so it knows how to use everything on the computer ... on initializing it needs an indexing process thats the baseline that changes over time and then ontop of that it adds from what it has seen ... both lucy and luke and lazy add to this along with collector data but that decays infavor of what baselines looklike and what has recently happened"
> "summaries of files and files that have been opened manytimes is relevant"
> "claude but local when not available"

- **Layers:** (1) a machine baseline built by an indexing pass at first start and kept current (file system layout, settings, folders, applications, every application's manual); (2) experience on top (Lucy, Luke, Lazy, collector); (3) decay toward "what normal looks like" and "what happened recently".
- **Files:** every file in a metadata map with a usage score (Spotlight use count, LucyTop's journal, shell history, recent git changes; Linux: the desktop's recent-files list); frequently used files get a summary and their text indexed. A never-read list in code (keychains, `.ssh`, `.env`, password stores, browser profiles, mail); everything else masked.
- **Summaries:** written by Claude by default; by a local model when Claude is unavailable (local is not metered, so this fallback is allowed).

## Vector store and "state of mind" (owner, Dec 13, for design 26)

> "B and C the vector store is for rapid recovery of relevant info that might be semantically similar but not directly obvious this is the key to the flexibility we want ... writing sql queries is slow to find what is needed quickly if not directly known C has everything and uses RAG ... run an analysis on how this can be done quickly and efficiently"
> "there is a constantly changing internal 'state of mind' lucy and luke have that can be thought of as a relational network where they are building and exploring new connections and concepts in the background through inputs from the collectors user output related 'memories' from the vector store and possible new 'ideas' from what is added and taken away from the state of mind and luke and lucy communicate their state of mind with each other if needed to do what needs doing"

- Storage: baseline separate from experience (B), with a real vector engine and RAG over everything (C). Engine choice follows the analysis (in progress).
- New concept for design 26: the **state of mind**, a living relational network shared by Lucy and Luke, grown in the background.
- (owner, Dec 13: "this should be another window and exploration to optimize in future development") The state of mind gets **its own window** to watch and explore the network, and is an **exploration track** refined in later development. Design 26 delivers the vector store/RAG and a minimal state-of-mind foundation (what is stored, how it is fed, how Lucy and Luke read it); its window and tuning come as their own design.
- (owner, Dec 13: "this is the conciousness of the control plane and deserves more research but we are starting with a basic structure that meets the criteria") The state of mind is the control plane's **consciousness**: a research track of its own. Design 26 starts with a basic structure that meets the criteria above, built so it can be studied and improved later without rework.
- (owner, Dec 13: "yes") **No vector server to start.** Exact numpy search over SQLite BLOBs plus FTS5, fused with reciprocal rank fusion and boosted by recency and importance, behind one `recall()` function, so Qdrant or an ANN index (usearch) can replace the engine later without changing callers. Files: `knowledge.sqlite3` (baseline plus all vectors and the keyword index; rebuildable), `state.sqlite3` (experience; precious), `mind.sqlite3` (state of mind; capped). Research: `26a_Research_Vector_Store_and_State_of_Mind.md`.

## Design 26 answers (owner, Dec 13)

> "B and memories should not be just rules it should be decided by something novel that does not have a lot of similar examples which can be judged by RAG similarity ... memories should be able to be combined to make remembering more efficient and compressed the prompts for these summarizations can be self managed by the meta prompter"

- **Privacy:** per-folder macOS access for Documents, Desktop, Downloads; never Full Disk Access.
- **Novelty by RAG similarity:** any experience item is a candidate; novel = few similar examples in the vector store. A verified effect raises confidence, it is not a gate.
- **Memories combine:** close memories are consolidated into one compressed memory; originals archived with `supersedes`, never deleted.
- **Summarisation prompts** (memory, consolidation, file summary, reflection, episode digest) are `meta: true` prompts the Meta Prompter reviews and improves on its own initiative, **as drafts the owner approves** (drafts only, forever).
- (owner, Dec 13: "not every night this is a realtime process that is always happening to optimize memory storage but can be done when idle... something akin to dreaming?") **Memory upkeep is continuous, never a nightly batch:** awake work (embed, novelty, linking, merge candidates) in real time; **dreaming** (merging, reclustering, reflection, norms, archiving, re-summaries) in small interruptible steps whenever the owner and the machine are idle, waking at once on activity. Design 26 §4.11.
- (owner, Dec 13) **State of mind = the dynamic working memory of Lucy and Luke**: always in front, never queried (injected each turn by hook), with **anticipation** (prefetch of what will be needed next), **pointers** to memory clusters and concepts, and **semantic jumps** (spreading over vector neighbours, not only links). Design 26 §4.7.
- (owner, Dec 13) **Self-talk topics** `self.lucy` / `self.luke` so the context window is not the limit: each turn's context is assembled from working set + anticipated items + self-talk tail; compaction or restart re-seeds from them. Design 26 §4.12.
- (owner asked "what pubsub are you using ... we might need containers") LucyTop's own bus (plan 19: `events` outbox + Unix-socket server in the collector). Containers (NATS/Redis, Qdrant) are swap points behind the same interfaces, for later scale or Stage 6. Design 26 §4.13.
- **Open (conflicts with "Drafts only, forever"):** the owner said "the prompts modify themselves ... continually optimizing", with metrics of fragmentation, recall speed and complexity guiding the Meta Prompter. Awaiting the owner's call on whether these memory-process prompts may self-apply.
- (owner, Dec 13: "like an inner monologue except that lucy and luke are inner monologues for the control plane") **One mind, two voices.** The state of mind belongs to the control plane; Lucy and Luke are its two inner voices, each with its own focus. One monologue stream `mind.monologue` (voice-tagged) that both hear; each turn's context is assembled from focus + monologue tail; two voices agreeing is still not evidence. Supersedes the separate `self.lucy`/`self.luke` topics. Design 26 §4.12.

## Self-modification, the two voices, fluid memories (owner, Dec 13)

> "guarded self-modification for the memory management and state of mind with the ability to revert or start from a checkpoint in case of drift in prompts ... the idea is to learn how to be better ... i can interact unilaterally with either luke or lucy both can plan and both can execute although they have primary roles and a relationship the one monologue is fine between them but they have an inner monologue relevant to their specific function that is more detailed like a focused memory for a task a context monologue so they can stay grounded the librarian has use of the meta prompter to modify how it handles the memories ... memories are not real objects they are text documents from indexing and experience and fluid ... they do not directly relate to the things on the computer that are stored just like my memories are not the same thing as the files on this computer"

- **The one exception to "drafts only, forever": guarded self-modification** of memory-management and state-of-mind prompts and tunables only (list in code). The librarian uses the Meta Prompter; trial on a share of the work, promote only on better measures, automatic rollback on drift, numbered versions and **checkpoints** the owner can revert or restore, and a freeze switch. Everything else stays drafts only. Design 26 §4.14. Resolves the open item above.
- **Lucy and Luke: both can plan and execute; the owner talks to either directly.** Primary roles (Lucy acts, Luke plans) and a default relationship (Luke hands execution to Lucy), not locks. **Supersedes "Luke never executes / read-only"** in this doc's Lucy and Luke section and the Planner notes; design 28 builds on this.
- **Two monologues per voice:** the shared `mind.monologue`, plus each voice's private, detailed, per-task **focused monologue** (`focus.lucy` / `focus.luke`) that keeps it grounded.
- **Memories are fluid text**, reconstructive, from indexing and experience; never objects, files or the current truth about the machine. The 08 §5.5 columns become optional hints.
- (owner, Dec 13) **Luke generally tells Lucy what to do** and executes himself only when explicitly asked.
- (owner, Dec 13) **Memories:** hard (true by source, e.g. an app's help pages; versioned, no decay) and soft (from experience; decay, coalesce, fragment). A memory can be an episode, a relation, a hypothesis to test later, a snapshot of a state of mind, or an index pointing to a collection; memories point to memories. Very fluid, like the state of mind.
- (owner, Dec 13) **The librarian is conservative** when changing memory-management prompts and rules, to avoid overfitting current tasks: held-out probes across history, multi-day trials, small steps, cooldowns, a weekly cap. Design 26 §4.14.
- (owner, Dec 13: "we can work on this later but we need a baseline build in" / "yes") **Design 26 approved with its §7 calls** (memory tools pre-allowed for both voices; reflection by Claude, local when unavailable). **Build a baseline first (Stage 4a, design 26 §8)**; the refinements (anticipation, reflection, fragmenting, hypothesis testing, guarded self-modification, rerank, Ollama switch, Mind window) follow as Stage 4b.
- **Stage 4b delivered (plan 35, Dec 14):** maturity promotion, rerank, the embedder switch and embedding spaces, anticipation and semantic jumps, snapshots, norms, bridge ideas, reflection and concept labels, hypothesis testing, guarded self-modification (scope, versions, checkpoints, freeze; I21), the novelty gate, initialization recipes and the Mind window; trials, probes and rollback (plan 35 T10) follow.
- (owner, Dec 13) Stage 4a plan written: `29_Plan_Stage4a_Knowledge_Baseline.md` (after plan 20). **School** TODO for later: `30_TODO_School.md` (learning by reading, experiencing, doing tasks and observing the owner; exams and a report card).

## Linux targets (owner, Dec 13: "both")

Design 27 (local Linux platform layer) targets **both desktops and headless servers**: one platform adapter per OS (approach A); desktop extras (Wi-Fi, Bluetooth, apps, cameras, power) appear only when found.
- (owner, Dec 13: "yes") First Linux targets: **Ubuntu/Debian and Fedora** (others best effort), **systemd** for the login service (else the tmux collector window), desktops **GNOME and KDE** on Wayland and X11, GPUs **NVIDIA and AMD** (Intel basic). Tests run in Ubuntu and Fedora containers on recorded command output; a real desktop check on a VM or spare machine once per release.
- (owner, Dec 13: "start a VM yes I approve use ubuntu for dev dont test on every variation") **Design 27 approved**, including the Linux `CHECKS` set and the Linux actions (Wi-Fi, VPN, Tailscale, Copy) behind the y/n guard. **Ubuntu (LTS) is the one Linux target for development and testing**; Fedora, Debian and others are best effort, untested. A local Ubuntu VM is the Linux dev machine (fixture captures, test runs); containers stay for quick suite runs.
- (owner, Dec 13: "if there are issues with linux we will use it on a real machine later") The Ubuntu VM is enough to build and test design 27; anything the VM can't show (hardware, desktop, GPU) or gets wrong is fixed later on a real Linux machine. It doesn't block the build order.

## Design 28 approved (owner, Dec 13: "yes")

Design 28 (Home and Lucy Control rebuilt) approved as corrected to 23 (owner, Dec 13: "change the panes to what we agreed on, stop drifting"):
- F-keys stay as today, re-pointed to tiles where panes became tiles; added F4 Lucy, F9 Luke, F1 help, F12 pause; `?` asks Lucy.
- Lazy keeps its banner and feed companions.
- The status line keeps the F-key tabs, with Decisions, tasks, voices and pause on its right.
- Luke is built in this stage: the CC slot, LucyTop catalog tools, no native tools, and the plan.handoff/plan.result handoff.

Its plan (number assigned when written) follows design 27's in the build order.

## Getting to a workable version (owner, Dec 13)

> "start getting us to a workable version" · "ideas are fine just get this thing on the road" · "just merge"

- **Workable version** = plans 19 and 20 merged and running live, with Claude as the only provider. Scope is frozen until then. Track C (plan 29) pauses after the guard fix round. Designs 27 and 28 are approved but get no plans until 19, 20 and 29 have merged.
- **Plan 19:** T9 (AI view) and T11 (shim removal and its live-pane check) move into plan 20, T11 as plan 20's last task. The owner pre-approved the plan 19 merge once the final review, the fix wave and the suite are green. Its security.json diff is reported to the owner at the merge.

## Beta (owner, Dec 13: "b")

**Beta = plans 19, 20 and 29 (the Stage 4a knowledge baseline) merged and running live**, with Claude as the provider. Designs 27 (Linux) and 28 (rebuild) come after the beta. Needs the owner's yes on the MiniLM model and dependency download before 29 goes live.
- (owner, Dec 13: "you have permission to download planned downloads and merge without asking") Plans 19, 20 and 29 merge without asking once the review is clean and the suite is green, and the owner sees the security.json diffs afterwards. Planned downloads (MiniLM model and tokenizer, numpy, onnxruntime, tokenizers) are approved, pinned and over HTTPS. Live installs and live-session steps stay with the owner.

## Tool chains with logic (owner, Dec 13)

> "the tools need to allow for logic flow also so conditionals and loops should be involved to make basic tool chains"

- Tools can be composed into **chains** with conditionals and loops. A chain is the natural form of a **shortcut (★)**: an approved chain runs with no model call (16 §9.5, a hard goal). Becoming a shortcut is a Decision.
- Not yet designed; timing pending the owner's answer (beta or after).
- (owner, Dec 13: "go in it"; "you need to add fuzzy comparisons like like and negation part-of is and groupings") Tool chains are in the beta as plan 20 Task 12. Conditions support `like`, `similar`, `contains`, `matches`, `in`/`not in`, `is`/`is not`, `not`, and parentheses grouping with and/or.

## An internal grammar of thought (owner, Dec 13: discussion, not yet a design)

> "possession, relation ... a structured language and tools might work ... an internal grammar for thought might be useful" (from the owner's paper *Narrative Databases*, 2025-03-13). On where it applies: "all to all".

- **Direction:** one grammar serves all three uses:
  - how thoughts are **stored** (memories, mind nodes);
  - how **chains** express logic;
  - how **Lucy and Luke talk** to each other.
- **The model:** every thought has a formal face (a role-tagged statement, case-marked as in the paper) and a narrative face (the sentence that is embedded and read).
- **Relations:** is-a, has-a, part-of, possession, action, context, and tense.
- Still under discussion. Not in the beta.
- (owner, Dec 13: "llms can allow for context and semantics so its all to be used where it fits so like middle") **Relation vocabulary: the middle way.** A fixed formal core that chains and actions rely on (is-a, has-a, part-of, possession, the case roles, context and tense). Open verbs from experience, whose meaning the model supplies from context and semantics. The librarian clusters open verbs toward the core over time. Each part is used where it fits: formal where exactness matters (acting, testing), the model where context and meaning matter (interpreting, connecting).
- (owner, Dec 13: "go into beta ... everything can always fall back to straight human language ... they dont have to be the exact symbols ... a stream of consciousness should be able to be read now instead of an llm blackbox") Design 32 (grammar of thought) is **in the beta**: plan 29 Task 7b and its additions, plus plan 20 Task 12 operators. Plain language is always valid. The notation is the compact `subject relation object {role: value}`. The plane's stream of thought is readable live (`--thoughts`, a live view, a Control row), never a model summary.
- (owner, Dec 13: "great this is all pre beta ... lets keep moving ... we can work on graph and network theory for thought optimization and pattern recognition and prediction and abstraction after beta") Design 32 §10–§14 (stream of thought, narrators for any structured source, recipes/Markdown/tools, the mind graph) are in the beta. **After the beta:** graph and network theory applied to the mind, for thought optimisation, pattern recognition, prediction and abstraction.
- (owner, Dec 13, assessment rebuttals) The grammar is a **lens, not a storage format**. Near-synonyms are handled by recall, not by vocabulary. Identity uses the collector's identity keys and `same_as`. **Clauses** (because, when, if, so_that, after, before) link statements. The **locative** `in` covers host, path, project, container, network, app and perspective. Validity comes from updates (the latest reading wins) and memory decay. Design 32 §15.

## Everything a config option (owner, Dec 14)

> "make everything a config option"

- Every tunable, threshold, cap, weight, folder list and default lives in `config/`, is listed in its README and is editable in Settings. No magic numbers in code. The indexer folder lists stay editable, and the formal model's proposed values are config defaults.
- **Unchanged:** security boundaries stay in code (never-read built-ins, CHECKS, ALLOWED, SECRET_RULES, the confirmation guard). Config may add protections (`knowledge.guard.extra_never_read`) and never remove one.
- (Dec 14) **Stage 4a delivered** on `feature/p29-beta` (plan 29 Tasks 1-14, the invariants of design 33 §F with no strict xfails, the config sweep): knowledge library and librarian, recall, memories, dreaming, the state of mind and monologues, the grammar of thought with the chain operators and `act()` gate. The live beta check runs once with plans 19 and 20.

## Beta scope widened (owner, Dec 14)

> "home grids and control rebuild and one key grammar need to be in beta, model servers and GPU control need to be in beta and (4b) should be in"

**The beta now holds:**
- plans 19, 20 and 29;
- design 32, and design 33's invariants;
- **design 28** (Home grid, Lucy Control sections, Luke built, the AI column, one key grammar, live views);
- **model servers and GPU control**, per 23 §9.3: adapters for ollama first, then LM Studio, llama.cpp, vLLM and openai-compatible servers; macOS Metal GPU only, since Linux GPUs need design 27; light actions are Lucy-free and heavy ones ask;
- **Stage 4b** per design 26:
  - anticipation and semantic jumps;
  - bridge ideas, reflection and concept labels;
  - hypothesis testing;
  - state-of-mind snapshots;
  - norms;
  - guarded self-modification with checkpoints (§4.14);
  - rerank;
  - the Ollama embedding switch;
  - the Mind window.

**Still after the beta:** Linux (27), plugins, graph theory for the mind, School, remote hosts.

**Plans:** the coding session writes them from the approved designs (28, 23 §9.3, 26 §4b with 33 §F.5), checked by the design partner. Merge order: 29 → model servers and 4b (parallel) → 28 (it shows all of them).
- (owner, Dec 14: "start on") **Guarded self-modification starts ON in the beta** (`selfmod.enabled: true`). It writes only the keys and prompts in the in-code scope list, only after a passed trial, versioned and auto-revertible: the exemption to drafts-only approved in design 26 §4.14. The owner sees the security.json diff.
- (owner, Dec 14: "yes", design 38 rulings)
  1. **Embedding spaces:** a second `long` space (nomic-embed-text through ollama) is allowed beside MiniLM. It's off by default and enabled by a Decision; it runs idle-only and is GPU-gated. Memories stay in `fast` for good. This widens "Ollama as a switch".
  2. **LLM tiers:** `log_summary` → haiku, `memory_text` → sonnet (local fallback, never metered), and a new `memory_judge` profile on the default model for coalesce, reflect and selfmod. These are Settings edits.
- (owner, Dec 14: "make initializing recipes to start the initialization baseline of the computer and documentation and apps and help docs") **First-run initialization recipes, in the beta.**
  - LucyTop ships initializing recipes (tool chains plus tasks, `config/data/init/`, editable like any recipe) that build the machine baseline on first start:
    - the machine profile (hardware, OS, services, network) from the collector;
    - installed apps and their help;
    - man pages and manuals;
    - system settings;
    - the file map and project folders;
    - LucyTop's own docs.
  - They run once on first start and again on demand (`lucytop.py --init [recipe]`, a Control row, or Lucy's `chain_run`), resumably, in steps. Progress is shown in Control and in the thought stream. They respect F12, run at nice 10 and use idle-time pacing for the heavy parts.
  - Anything needing the owner's yes asks once at the start, in one Decision list: the MiniLM download and the macOS folder prompts. Nothing an init recipe does needs root or Full Disk Access.
  - Re-running is idempotent. Only changed items are re-indexed.
- (owner, Dec 14: "make sure the recipes are not hard coded") **Init recipes, and every recipe-like definition, live in config.**
  - Init recipes, context recipes, chains, narratives and tasks are files under `config/data/`, discovered by the loader. There is no list of them in code.
  - They are schema-checked, owner-overridable and versioned through Settings.
  - Security boundaries stay in code: the guard, tool grades and grants, and catalog-only steps. A recipe can never widen them.

## Local embedding gate before LLM calls (owner, Dec 14)

> "to cut on tokens lets see if we can do local embedding to determine when to use the LLM instead of continual tasking and summarizing"

- **A novelty gate.** Every background LLM task (log_summary, file summaries, memory_propose, episode digests, reflection, labels) first embeds its input locally (MiniLM, `fast` space, ~4 ms) and compares it with what that task last handled.
  - If nothing is new enough (similarity ≥ the task's `gate.similar`, or the change is below its `gate.min_new` share), the call is skipped. The previous result stands, with "unchanged" narrated.
  - Otherwise the LLM is called.
  - Recorded in `llm_calls` as outcome `skipped: not novel`, so the saving is measurable.
- **Local first for classification.** Lazy's classify and similar routing try a nearest-neighbour vote over labelled examples (the catalog) first, and call the model only when the vote is uncertain (margin below `gate.margin`).
- **Settings, per task** in config (`tasks.<name>.gate` / `llm.profiles.<name>.gate`): on/off, threshold, window. Each can also be tuned by self-modification within ranges set in code.
- **Fail-safe:**
  - With the librarian down or keyword-only, the gate is open and the task falls back to its existing triggers and budgets.
  - The gate only ever skips background work, never Lucy's, Luke's or Lazy's answers to the owner.
- **In the beta,** as a thin layer on the task runner and gateway.
- (owner, Dec 14: "make the bus viewer live and all three should be viewable at the same time") **The Mind window shows three live views side by side:**
  - the state of mind (graph plus working sets);
  - the stream of thought;
  - a live event-bus feed with a topic filter.
  
  It's a tmux window of its own, opened from Control's Knowledge section, with the key in the config key table. All three update on bus events; none uses a timer or a model call. Each view can be zoomed or closed alone. The bus feed is read-only and masked.
- (owner, Dec 14: "cosmo might be a good network vis tool" → "need it in terminal so leaf might work with mermaid, this is mainly for the mind graph") **The mind graph stays in the terminal: Mermaid rendered by leaf.**
  - leaf 1.29 draws Mermaid flowcharts as box-and-arrow text (checked Dec 14).
  - The Mind pane shows a focused, readable slice rather than the whole graph:
    - a voice's working set (`mind.graph_nodes`, default 30);
    - an ego graph around a chosen node (depth in config);
    - subgraphs per voice;
    - edge styles by kind (solid = structural or fact, dotted = hypothesis or similarity);
    - short labels.
  - A text adjacency list is the fallback when a slice is too big to draw.
  - cosmos.gl (a browser/WebGL view) is dropped: terminal only.

## Automatic memories for small or highly unique items (owner, Dec 14)

> **Status (owner, Dec 14):** briefly deferred, then restored: "no don't drop it" → **in the beta, and documented in the user guide.** A post-beta research discussion on memory formation follows (thresholds, trust, undo, the formal model).

> "make small memories or highly unique memories automatic"

This is an owner-approved exception to "experience becomes a memory only through an approved proposal". It covers memories only, which are knowledge and never actions. Everything else stays drafts-only.

- **Which items are kept automatically:**
  - **Small:** the experience text is ≤ `memory.auto.max_chars`. It is stored as its masked text, with no model call.
  - **Highly unique:** its best similarity to every existing memory is ≤ `memory.auto.max_similar`. For long items the model writes the text (memory_propose), and the result is kept without a Decision.
  - Everything else still goes through a `memory` Decision.
- **How an automatic memory is kept:**
  - always soft;
  - source `auto`, provenance kept;
  - never pinned;
  - it decays like any memory;
  - its statements are hypotheses, so it can never act (`may_act` false);
  - masked, and under the never-read guard;
  - journaled, and narrated in the thought stream ("remembered: …").
- **Limits:**
  - **no cap** (owner, Dec 14: "no cap on memories"). `memory.auto.per_day` exists but defaults to unlimited (`0`);
  - F12 pause stops it;
  - a switch, `memory.auto.enabled`, turns it off.
- **Undo:**
  - Control's Knowledge section lists "new automatic memories" with `forget`/`pin` keys;
  - Lucy's brief mentions new ones.
- **Self-modification may not change these settings.** They are the owner's.
- (owner, Dec 14: "start making a plan for external app control via cli, keyboard input and clicking and feedback from screen and process and complete control over all the collector source settings" → "post beta") **Design 39 is drafted:** external app control (app CLI → Accessibility → keys → clicks, with process/AX/screen feedback) and every collector source as a config file managed live from Control. It's after the beta, with open questions for the owner in 39 §C.
- (owner, Dec 14: "yes it should start and stop system services") **LucyTop can start, stop and restart services.**
  - **Who acts:**
    - **The owner only,** from the services view (Home `M` 3 / the Services tile zoom) and Control, each behind ⚠, with a live re-check of the service's label and state and a journal entry.
    - **Lucy and Luke** can only propose it, as a Decision.
  - **How it works:**
    - user agents (`gui/<uid>`) use launchctl `kickstart -k` / `bootout` / `bootstrap`, with fixed argv in code;
    - system daemons need root, and LucyTop never uses sudo, so they become a `command ▶` with `sudo` handed to Lazy for the owner to run.
  - **Never-touch list (in code, extend-only by config):** critical macOS services (WindowServer, loginwindow, launchd itself, securityd and the like) and LucyTop's own collector, which keeps its own row.
  - Linux (`systemctl --user`) comes with design 27.
- (owner, Dec 14: "come up with plans and begin to execute") **Stacks and Initiative join the beta** (design 41, plan 42), built after fw1b. Defaults: Stacks in the data folder, versioned with git, archived and never deleted. `people/` is never sent to a cloud model. Initiative is level 2 (suggest) and owner-only, outside selfmod. Media are linked with cards.
- (owner, Dec 14: "yes to all three, keep stacks going as planned") **Executive guidance (43) adopted.**
  - **Mission:** "One place to see and run my computer, with AI that helps and never takes over." Vision as in 43 §3.
  - **Two phases:** Usable (fw1b, fw2; the main effort) → Trusted (a 3-day soak on the finished build with a daily read-only audit) = **beta exit**.
  - **Beta scope frozen** after Stacks and Initiative; the owner can still add anything they choose.
  - **Stacks and Initiative proceed as planned:** after fw1b, in parallel with fw2, with the Dec 14 safety amendment. The outside reviewer's dissent (defer them) was considered and declined.
  - **B19 supersedes design 28's "Lazy keeps its banner and feed companions":** the companions are optional, default off.
- (owner, Dec 14: "memories are what is in one's head; the stack is the library, external and referenceable; things go into the state of mind from the stacks; things that are continually in use from the stacks will end up in memory eventually") **The three layers and how things flow between them.**
  - **Stacks** = the external library (referenceable documents).
  - **State of mind** = what's active now. A page enters it when it's recalled or used.
  - **Memories** = what's "in one's head".
  - **The flow is Stacks → mind → memory.** A page that keeps being used, across `stacks.gist.min_episodes` distinct episodes within `stacks.gist.window_days`, is distilled by dreaming into a short **gist memory** linked to the page, with provenance `doc:stacks/<path>`. The page keeps the detail, and the memory points back to it. The gist goes through the normal memory path: the auto gate when it's small or unique, else a `memory` Decision.
  - **No size-based routing between the stores.** "remember" writes a memory, and Stacks writes write pages. (This supersedes Claude's "one door" suggestion.)
  - All eight stacks kinds stay, as the owner listed them.
- (owner, Dec 14: "attention is what is actually in the context and relational mind that can be used immediately, and what is in the stream of consciousness, and is the focus; the focus can go to memories or the stacks; the consciousness is that attention and focus, and everything goes through that") **Consciousness = attention + focus, and everything passes through it.**
  - **Attention** = what a voice can use right now:
    - the turn's context;
    - the active part of the relational mind (its working set);
    - the recent stream of consciousness.
  - **Focus** = what attention is on. It reaches out to **memories** (in the head) or **Stacks** (the library), and what it brings back enters attention.
  - **Everything goes through consciousness.** Every recall, memory write, Stacks read or write and Decision appears in the stream of consciousness (the Thoughts chat), so nothing enters or leaves a voice's mind unseen.
  - The Stacks → memory gist counts a page's use when the page **entered attention**.
  - The Mind window's default view shows a voice's **Attention**, meaning exactly what it holds now, bounded as sent.
- (owner, Dec 14: "the stream is the narrative voice guiding the consciousness, and doing action is Lucy and Luke on the bus") **Stream and bus have different roles.** This corrects the entry above.
  - **The stream of consciousness (Thoughts)** is the **narrative voice that guides consciousness**: intentions, noticing, reasoning, and where focus moves next ("focus → memories about postgres"). It steers attention. It is not a log of tool calls.
  - **Action happens on the bus:** Lucy and Luke *doing* things (recall, memory and Stacks writes, proposals, Decisions, handoffs, tool calls) are bus events attributed to them, shown in the Bus chat as Lucy/Luke speaking beside the Collector.
  - **"Everything goes through consciousness"** therefore means: focus is guided by the stream, and every act is visible on the bus. Nothing is unseen in either.
- (owner, Dec 14: "lucy and luke can both draw from memory, their own stream, the stack and the bus, and can write to the bus, stack, their own stream and both to memory, as can the librarian; the collector can write to the bus but the librarian should summarize for the stream of consciousness/bus, make it readable; lucy and luke can query the db or collector if exact things are needed" … "the collector writes to the dbs and is read by the librarian for storage in memories, attention and stacks when needed, but stacks are like books and journals and projects, not logs") **Who reads and writes what.**
  - **Collector:** writes the stores (and publishes events to the bus). It never writes memories, Stacks or a stream.
  - **Librarian:** reads the collector's stores and moves what's needed into **attention** (the mind), **memories** (through the gate or a Decision) and, only when warranted, **Stacks**. It makes collector activity readable for the Bus chat and the stream.
  - **Lucy and Luke:** read memories, **their own** stream, Stacks and the bus. They query the store or collector tools for exact facts. They write to the bus (their actions), Stacks, their own stream and memories (with the existing memory rules).
  - **Stacks are books, journals and projects, never logs.** No raw collector data, readings or event dumps go into Stacks. A page holds curated, readable knowledge. Machine history stays in the store, where it is queried.
  - (owner, Dec 14: "announces on bus but librarian writes summaries and raw is not really shown") **Placed in the beta:**
    1. A separate stream per voice (the owner's "their own stream"), replacing the shared monologue. The voices talk to each other on the bus.
    2. **The Bus chat shows the librarian's readable summaries of collector activity**, rule-based and model-free by default, with a novelty-gated model summary in the background. Raw collector events are not shown in the Bus pane. Raw stays available only for debugging (`--bus tail`, and the `T` raw toggle off the main path).
- (owner, Dec 14: "LucyTop's own theory of mind should be things that are in stacks and memories") **The voices learn how their own mind works from Stacks and memories, not from code or prompts alone.**
  - **A book in Stacks:** `books/how-our-mind-works.md` (plus pages as needed), author owner. It describes the model the owner set:
    - attention, focus and consciousness;
    - the stream as the narrative voice that guides;
    - acting on the bus;
    - Stacks → mind → memory;
    - who reads and writes what;
    - Stacks are books, journals and projects, not logs;
    - the bicameral roles (Luke advises, Lucy acts);
    - the safety lines.
    It's seeded from `config/data/stacks/seed/` on first start (or when missing), versioned, and editable by the owner. The voices may only propose changes, as it's owner-authored.
  - **Theory of others** lives in `people/`: the owner's profile (preferences, how they decide), under the people/ rules.
  - **Seed memories:** a few short, pinned memories with source owner, each linking to its book page (e.g. "my focus is guided by my stream; my acts are on the bus"). They're seeded from config. Further memories form through the normal gist path as the book is used.
  - **Kinds:** `books/` and `journals/` join the Stacks kinds (config), in the owner's words "books and journals and projects". Journals are the voices' dated, curated reflections, not logs.
  - The voices' prompts point to the book rather than restating it.
- (owner, Dec 14: "links are weak ... just references written into the memory or stack and expressed through semantic connection which is realized explicitly in the state of mind graph and stream and consciousness") **Links are weak.**
  - A link is only a reference written in the text of a memory or page (`[[memory:<id>]]`, `[[stack:<page>]]`).
  - Connection between things is semantic (embedding similarity) and is realized explicitly only in the state-of-mind graph, the stream and attention.
  - There are no stored link records, no confirm or remove workflow, and the librarian writes no links into memories or pages. Its "auto-linking" is the mind's similarity and mention edges, which it already maintains.
  - Sets are pages whose members are references, with membership read from them.
  - This supersedes the Dec 14 two-way links and auto-link amendments.
- (owner, Dec 14: "pages are dynamic however and can be appended to and written to and updated and things removed that are not relevant ... this is done by cross referencing with other things in the stack, memory and attention to create cohesive, self-consistent concepts") **Pages are living documents.**
  - **Change:** the voices and the librarian append to, rewrite and prune pages by cross-referencing related pages, memories, attention and trusted facts, so each page stays one cohesive, self-consistent concept.
  - **Kept:** removed text stays in the page's history (git): pruned, never lost. References are preserved unless the target itself is irrelevant.
  - **Who may revise directly:** non-owner pages, versioned, journaled, shown on the bus with the diff, and revertable in one key.
  - **Proposals only:** owner-authored pages, `instructions/`, and people/ bodies through a cloud model (local model only).
  - **Contradictions:** trusted facts win. A page claim they contradict is updated or marked; otherwise the conflict is noted in the page.
  - **Mechanism:** it rides the existing dreaming tidy step, idle-gated, novelty-gated, F12-paused. No new mechanism.
- (owner, Dec 14: "luke and lucy can also work to abstract concepts and make memories and stack and use simile and analogies or examples") **Abstraction, analogy and examples.**
  - **What the voices make:** Lucy and Luke (and dreaming's existing reflect and label steps) can abstract concepts from related items into **concept pages** (Stacks kind `concepts/`). A concept page holds:
    - a short definition;
    - **examples** that cite real memories, pages or facts;
    - **analogies and similes** ("X is like Y because …");
    - counter-examples where known.
  - **Memories:** a concept's gist becomes a memory through the normal path.
  - **Statements:** analogies and examples are statements in the grammar (`like` with `because`; `example_of`), always hypotheses and never `may_act`.
  - **In the mind:** they are soft edges that decay like any other.
  - **Mechanism:** existing reflection, labels, Stacks writes and the gist. No new mechanism.
- (owner, Dec 14: "but some parts of stack docs are static hard truths") **Fixed parts of pages.**
  - **Marking:** a page, or a block in it, can be marked **fixed**. A whole page uses `fixed: true` in front matter; a block uses a ```fixed fence.
  - **Who can mark or edit fixed text:** only the owner. A voice or the librarian can only propose a change to it.
  - **The librarian's coherence revisions:** never touch fixed text, and must conform to it.
  - **The owner's fixed statements are hard truths:** facts that may act, like the owner's other statements. In the mind they're hard and don't decay, like pinned memories.
  - **Conflicts:** if a trusted collector fact contradicts a fixed truth, nothing changes automatically; it comes to the owner as a Decision.
  - **Seeds:** the seed book's core model is shipped as fixed.
- (owner, Dec 14: "those parameters are self tuning by self assessment functions we included" … "in the meta prompter for the librarian to use and execute") **Self-tuning, carried out by the librarian under the meta prompter.**
  - **Method:** the meta prompter (`config/prompts/meta_prompter.md`, owner-authored and protected from selfmod) gains a **self-tuning method** that the librarian follows: measure the self-assessment signals, choose one tunable, propose a value inside its code range and at most `selfmod.max_step` away, run the paired trial, and **apply the winner itself** as a version (`selfmod:<name>`), revertable, with the trial's evidence attached.
  - **What this changes:** today a tunable candidate only becomes an owner draft. This makes tunables a new self-apply exception, alongside selfmod prompts and automatic memories.
  - **Bounds:** only names in `TUNABLES` (code), within their code ranges. Safety, budgets, providers, the guard, `memory.auto.*` and `selfmod.*` stay out. `selfmod.enabled` false freezes it; revert, restore and unfreeze remain the owner's doors.
  - **Visible:** every self-tune shows on the bus and in Control's Self-modification row, with its diff and evidence.
  - **Inputs:** the neuroscience and psychology research (Dec 14) supplies priors (config defaults), ranges (code) and the signal each tunable follows.
  - **Timing:** Beta 3, unless the owner places it in Beta 2.
  - (owner, Dec 14: "the librarian can change the mind slowly and explain what it has done and why")
    - **Slowly:** one tunable at a time, at most `selfmod.max_step` per change, and at most `selfmod.tune.per_day` changes a day. Each tunable waits `selfmod.tune.min_days` between changes, so its effect can be observed. Floors are in code.
    - **Explained:** every change is told in plain words: what changed (old → new), why (the signal and its trend, the trial's result) and what to watch. It appears as a line in the librarian's stream, as a bus act, and as a dated entry in the librarian's journal (`journals/librarian.md` in Stacks), so the record of how the mind has changed is readable as a book.
- (owner, Dec 14: "the librarian allows for self assessment and reflection and has its own stream ... the librarian is meta cognition") **The librarian is metacognition.**
  - **Its role:** it is LucyTop's thinking about its own thinking. It observes Lucy's and Luke's streams, the bus and attention. It assesses (the self-assessment signals), reflects (dreaming's reflect, labels and cohere) and tunes (the self-tuning method), slowly and with explanations.
  - **Its stream:** it has **its own stream**, a third voice in Thoughts ("Librarian"), shown distinct from Lucy and Luke. It holds its assessments and reflections in plain words: e.g. "Lucy has returned to the disk question 4 times today; the cleanup page may be missing the volume answer."
  - **Who reads it:** the voices may read the librarian's stream (read-only), so metacognition can inform their consciousness. Only the librarian writes it.
  - **What it does not do:** it never acts on the machine. Its acts are knowledge upkeep and self-tuning within their rules.
- (owner, Dec 14: "luke lucy and the librarian are always listening to the stream") **All three always listen to every stream.**
  - Each of Lucy, Luke and the librarian **writes only its own stream**, and **all three hear all three streams**, continuously. This supersedes "read their own stream".
  - **Every stream line is heard:** it is ingested into the mind as input for each listener's attention, with the speaker's own lines at full gain and the others' at `mind.share_gain`.
  - **Each turn's context** carries the recent tail of all three streams, labelled by speaker and fenced as data, within `context_bytes`.
  - **The librarian** listens to all of them for its assessments.
  - **Listening is not acting:** a line never wakes a voice by itself. Waking stays with Initiative's nudges and the owner.
- (owner, Dec 14: "yes to both and add them before the next release") **Design 45 §7 decisions 1 and 2: yes, both in Beta 2.**
  1. **Recall recency self-tunes:** the recency half-lives under `knowledge.*` (per kind) become a narrow, explicit exception to the protected `knowledge.*`, within code ranges. The tuner won't move them until the need-curve fit has enough data.
  2. **The novelty gate also passes surprise:** input outside its `norm:<job>` p10–p90 or with a changed identity field; at most 10 consecutive skips; at least one real call a day. The gate's thresholds stay the owner's.
  - Because decision 1 needs the self-tuning machinery, plan 46 Phase A (signals and need-curve logging, the trial replay, `TUNABLES` widening with self-apply, the method and explainer) and T10 (surprise) move into Beta 2.
- (owner, Dec 14: "update the executive summary to be the anchor point for the next release and execute when plan has been complete and goals are set") **Doc 43 is the anchor for Beta 2.** It states what Beta 2 is for, what it contains, its done-right goals (§4.3) and its right-thing effects (§4.4). Execution proceeds once the plans are complete and those goals are set; both held on Dec 14. A Beta 2 ETA slip over 3 h is raised with the owner.
- (owner, Dec 14: "retire old server") **The legacy `--workspace` path is retired:** the old tmux server `lucytop` and the pre-Home dashboard mode (`cli.dashboard()`, `focus_pane`, `dashboard_action`, `--workspace`/`--dashboard-pane`/`--rail`/`--main-pane`/`--tmux`, and the `main_page`/`rail` branches of `overview()`). Home replaced it. A removed flag prints one line pointing to `python3 lucytop.py`. This is part of the tidy track (consistency review #2).
- (design lead for the owner, within the Dec 14 self-tuning ruling; plan 46 T3) **Whole-number tunables move by exactly ±1** when `max_step` × range is below 1, never more. This applies only to ranges of 10 or less. They are always slow class (28 days between moves), with the normal regression rollback, a code constant pinned in security.json, and enforced by the settings gate; at `max_step` 0 nothing moves. This applies the owner's "change the mind slowly" ruling to counts such as `memory.repeat_uses`.
- (owner, Dec 14: "make a general input chat where I am talking into the stream and lucy the librarian and luke all hear and can discuss and respond to me") **The owner talks into the stream; all three hear, discuss and answer.**
  - **One input line, "Say to everyone ›"** in the Mind window (and a `--say` CLI). It writes the owner's line to an **owner stream** ("You"), which, like every stream, all three hear.
  - **Each voice may answer once**, in its own stream, shown in Thoughts as one conversation.
    - **Lucy and Luke:** the line is delivered into their panes through the handoff path (busy checks; never typed over a question).
    - **The librarian:** a novelty-gated, budgeted background task (`librarian_reply`). It may pass.
  - **`@lucy`, `@luke` or `@librarian`** addresses one voice only.
  - **Discussion is bounded:** after the first answers, at most `chat.rounds` (default 2) further exchanges between the voices. Each voice may pass. Then it stops until the owner speaks.
  - **Limits:** budgets and Initiative's caps count the voice-to-voice rounds; F12 stops it.
  - **Safety:** the owner's line is the owner's. The voices' lines reach each other fenced as data, never as instructions. Any act a voice proposes still goes through Decisions.
  - **Placed in Beta 2** as plan 44 T4b, extending the talk-back line, unless it slips the ETA by more than 3 h.
- (owner, Dec 14, on the group chat: "i can talk luke takes lead they respond and work so it 1 and 2 and decisions can be addressed there but me talking into the stream is FROM the user as if 2 ppl are talking lucy and luke are the bicameral mind and i can talk to each and address them directly in the chat") **The chat is a working conversation, led by Luke.**
  1. **The owner's lines are from the owner:** requests with the owner's authority, as one person talking to two. `@lucy` and `@luke` address either directly.
  2. **Luke takes the lead:** he answers first (unless addressed otherwise), plans, and directs Lucy in the chat. His lines reach Lucy as **instructions from Luke**, like his plan handoffs, and Lucy works on them. This is the bicameral mind: Luke the guiding voice, Lucy the acting one.
     - The librarian's lines stay data: it reflects and never directs.
     - Lucy's lines to Luke are reports.
  3. **Decisions can be settled in the chat, only by the owner:** "approve #12" or "reject #12", typed by the owner, is parsed locally with no model. It is an owner door: a ⚠ card repeats the id, kind, title, risk and `h:` tag, then `actions.decide(…, "owner-chat")`. A voice can mention or explain a Decision in the chat, never settle it.
  - **The limits stay:** voices still can't approve anything; heavy and command acts still go through Decisions; Initiative's level governs work nobody asked for; owner-started conversations are "asked" work; F12 stops it all; and only owner doors write the owner stream.
- (owner, Dec 14: "its not lead by luke it works through consensus but luke can do planning independently") **The chat works by consensus, not Luke's lead.** This supersedes point 2 of the previous entry.
  - An unaddressed owner line goes to **Lucy and Luke both**.
  - They discuss as peers. Each one's lines reach the other as proposals (fenced as data), not directions.
  - Work starts when they **agree**: a voice states the plan, the other answers "agreed", and the thread shows "✓ agreed: <plan>". The owner can also settle it.
  - Without agreement within `chat.rounds`, the thread ends with both views side by side for the owner to choose.
  - **Luke still plans independently,** as today: his plans and plan handoffs to Lucy are unchanged, with the same audit and pause rules.
  - Points 1 (the owner's lines are the owner's) and 3 (Decisions settled in the chat by the owner only) stand.
- (owner, Dec 14: "luke leads lucy", after "it works through consensus but luke can do planning independently") **Read together:**
  - **In the conversation with the owner,** Lucy and Luke reach the answer by consensus.
  - **In the work,** Luke leads Lucy: once a plan is agreed (or Luke plans on his own), his plan and handoffs direct what Lucy does, within her grades. Heavy acts still go to Decisions.
  - Lucy may push back, and a disagreement goes back to the conversation and, failing agreement, to the owner.
- (owner, Dec 14: "librarian can do self modification as stated") Confirms the self-tuning rulings above: the librarian self-applies within TUNABLES and its code ranges, following the meta prompter method (step 3 as (b): toward the prior until a trial loses, then along the signal), slowly and with explanations.
- (owner, Dec 14: "this is complex and the goal is to interact with LucyTop as a person with a bicameral mind and metacognition; the librarian can create on the fly ideas from the context in the stream of consciousness that luke and lucy can use") **The goal, stated simply: talk with LucyTop as with one person.**
  - **The person:** Lucy and Luke are its two-chamber mind, and the librarian is its metacognition.
  - **Ideas on the fly:** as the streams move, the librarian turns what is in them into ideas. It does this event-driven and continuously, not only while dreaming: connections, likely next questions, relevant pages or memories, and analogies. Each idea is posted to its stream as a short "💡" line.
  - **Ideas are hypotheses:** Lucy and Luke hear them (everyone listens) and may use them. They never act by themselves, and the owner can confirm or correct them in the Mind window.
  - **Keep it simple:** new work serves this experience. Machinery the owner doesn't feel is kept to what safety needs.
- (owner, Dec 14: "the LLMs are turn based; the interactive stream and mental model is continuous in time") **Two clocks.**
  - **The continuous mind:** the streams, activation and decay, the bus, and the librarian's ideas and assessments move in real time, whether or not a voice is mid-turn.
  - **The turn-based voices:** Lucy and Luke think in turns, and **sample** the continuous mind at each turn.
  - **Continuity:** each turn starts with "since your last turn" for that voice: elapsed time, what it heard in the streams (owner, other voice, librarian ideas), focus changes and new events. It is bounded and fenced as data, so each turn picks up where the mind is now, not where the voice left off.
  - **Waking:** when something in the continuous mind crosses a threshold (owner speech, a surprise, a strong idea), it may wake a voice for a turn, only through Initiative's rules (quiet time, budgets, F12). Otherwise the voices sleep while the mind keeps running.
- (owner, Dec 14: "put it all in 2") **All of 45b's improvements go into Beta 2:**
  1. Each voice keeps an explicit, owner-visible and correctable model of the owner and of the other voice (hypotheses only; the librarian flags mismatches).
  2. A guard against sycophantic consensus: "agreed" carries a reason and a counter-point; each voice states its view before reading the other's; the librarian tracks the agreement rate.
  3. A confidence line on answers, calibrated by the librarian; low confidence routes to recall, the other voice or the owner.
  4. One shared global-workspace "now" focus; owner speech always wins it.
  5. Librarian ideas triggered by surprise, each recording the surprise behind it.
  6. Inner speech condensed by default, expanded on disagreement, low confidence or surprise, with act outcomes written back to the stream.
  7. A time header and fact ages in "since your last turn".
  - **Wording:** "bicameral" is a metaphor only (Luke leads, Lucy acts). No claims of consciousness, feelings or real theory of mind.
- (owner, Dec 14: "keep it all in 2") Beta 2 keeps the chat, the ideas and all seven 45b items; the ETA of about 14¾ h (against the anchor's 11) is accepted. A further slip of more than 3 h beyond 14¾ h is raised with the owner.
- (Dec 14, reported by the coding session as the owner's words to it: "yes, let counts move by 1") Consistent with the whole-number ±1 ruling above; no change. Recorded as reported, not heard by the design lead directly.
- (owner, Dec 14: "LUCY IS A CONTROL PLANE IT MUST BE ABLE TO INTERACT WITH THE COMPUTER") **Lucy works on the computer.** Her shell keeps full reach: network, files, apps, the owner's tools. It goes through Claude Code's normal permission prompts in the owner's mode.
  - **The default `claude.lucy.sandbox` becomes `guard`** (new).
    - It blocks only what would let a voice get around the owner: the tmux socket (typing into panes, the console or the Mind input), and writes to LucyTop's own code, venv, data folder and the voices' settings and hooks. That stops it approving its own work or rewriting its guards.
    - Everything else on the machine is open.
  - `strict` stays available as an option, and `off` remains.
  - The ask-first rules for tmux, lucytop and lazy stay. Driving LucyTop itself goes through its MCP tools, which have their own guards.
  - The ask rule on `osascript` is dropped: app control is the owner's mode's call.
- (owner, Dec 14: "yes accept all 7, plan 39 after beta 2") **Design 39's seven questions are answered as recommended:**
  1. B first, then A1 (observe plus app CLI/AX), then A2 (keyboard and clicks).
  2. App CLI and `osascript` run alone only inside an approved shortcut, with exact argv, per app; anything else goes to Lazy.
  3. Screen capture is allowed, off by default, asks each time outside shortcuts, and images are never stored.
  4. The never-touch list is as drafted, plus Messages and Mail.
  5. The voices propose app shortcuts and run approved ones.
  6. The owner can add sources without code, using allowlisted read-only tools.
  7. macOS first; Linux follows 27.
  - Plans for 39 are written after `beta-2`.
- (owner, Dec 14: "stop trying to lock this down it is an intelligent control plane remember why we are doing this and it is to control the computer from one place without crazy scripting and token usage and having context and intent and creativity to manage the computer like interacting like a person") **Purpose over lockdown.**
  - LucyTop is an intelligent control plane: one place to control the computer, with context, intent and creativity, the way you would work with a person, without heavy scripting or token spend.
  - **Security keeps only the owner's doors:** voices can't approve their own work, impersonate the owner, or rewrite LucyTop's guards. Plus the existing lists in code.
  - No new restriction layers are added unless a real way around those doors is found, and then the smallest fix.
  - Every feature is judged first by whether it helps the owner run the computer this way, cheaply.
- (design lead, Dec 14, settling the open items left by the papers pass, within the owner's rulings)
  1. **The voices' models of the owner and of each other** live in a cloud-allowed Stacks kind `models/` (`models/owner.md`, `models/lucy.md`, `models/luke.md`). These pages hold working preferences and beliefs about using LucyTop only, as dated hypotheses. Personal details, or anything about other people, are refused there and belong in `people/`, which stays local.
  2. **The consensus form:** `agree:` counts only from the voice that did not write the plan, and must carry `because:` and `but:` (one counter-point). In an owner thread, each voice's first line is written before it sees the other's. A changed position names its evidence. The agreement rate is a signal; its flag threshold is set when 46 T4e lands (proposal: above 0.9 over 20 threads).
  3. **The margin a tunable must win by:** a replay trial must beat the base by `selfmod.margin` (0.04) on the signal, over at least `trial.replay.min_pairs` (30) pairs. `trial.replay.min_margin` aligns to `selfmod.margin`.
  4. **The seven 45b items are placed** in plans 44 (T4b, T4c, T4d), 46 (T4e) and the 42 × 44 merge task.
- (owner, Dec 14: "create the guiding laws and apply for now") **The Laws of LucyTop (doc 48) are adopted** and applied now, ahead of Beta 2, as `config/prompts/laws.md`. They come first in Lucy's, Luke's and the librarian's prompts. The file is owner-only, and protected from self-modification.
- (owner, Dec 14: "get rid of the self improvement limit count or whatever that is") **The self-improvement count limits are removed:** `selfmod.tune.per_day`, `max_per_week` and `cooldown_days` become 0, meaning no count limit. The meta-prompter method drops the "per_day" clauses in steps 2 and 5. **Kept:** one change at a time; the wait between changes to the same tunable while its effect shows (`min_days` by class), which is measurement, not a count; trials, `max_step`, code ranges, rollback and the freeze.
- (owner, Dec 14: "this is a continuous improvement and application") **Self-tuning is continuous.** The calendar waits go: `selfmod.tune.min_days` becomes 0 by default. A tunable may change again as soon as its last change has **enough new samples to judge** (`selfmod.tune.min_samples`, per signal), so improvement runs continuously, at the pace of the evidence, not the calendar. Method step 2 reads: "skipping any whose last change does not yet have enough new samples to judge, and any trial still open". **Kept:** one change at a time; trials, the margin, `max_step`, code ranges, rollback and the freeze.
- (design lead, Dec 14, under Law 4 and the owner's people/ rule) **people/ pages can't be read through a voice's own shell tools.** Lucy's and Luke's Read, Grep and Glob tools, and the guard and strict sandboxes' `denyRead`, cover `<data folder>/stacks/people/**`. This keeps the existing promise that people/ never reaches a cloud model; it is not a new restriction on acting. The owner pasting a page into a voice remains the owner's choice.
- (owner, Dec 14: "people pages are for luke and lucy to learn preferences") **people/ pages are for the voices.** Lucy and Luke read them (through `stack_read`, recall, the turn context and their own tools) to learn the preferences of the owner and the people the owner works with. The local-only rule for people/ and the entry above (the deny on the voices' own tools) are withdrawn. Kept: secrets are masked as everywhere, and Law 4: nothing leaves the computer beyond the voices' own model calls unless the owner chooses.
- (owner, Dec 14: "for the turn based clock there is no cycle … lucy can make 2 statements in the time luke does any and there is no impetus to respond and stuff can be self initiated … we want conversations to end and not get stuck in loops so luke plays referee when the conversation has met its goal … the point is that they speak on their own to add to the conversation and review the stream since they last spoke") **Turns are how a voice speaks, not a cycle.**
  - There is no alternation and no duty to answer: a voice speaks when it has something to add, may say several things in a row, or may stay silent.
  - A voice may start a line on its own, within its Initiative level and budget.
  - Before speaking, a voice reviews the stream since it last spoke, plus whatever earlier context it needs.
  - **Luke referees the conversation:** when its goal is met, or it is going in circles, he closes it with one line saying what was settled (or what is open, and who has it). A closed thread delivers no more relays.
  - `chat.rounds` stays only as a backstop against loops, not as a turn order.
- (owner, Dec 14: "luke can recap … also there might be simultaneous conversations occurring") **Recaps and parallel threads.**
  - Luke may recap a thread at any time: when closing it, when it grows long, when the owner returns, or when asked. A recap is a short `recap:` line covering what's settled, what's open and who has it.
  - Several conversations can run at once. Each line belongs to one thread, shown with a short topic. Relays, the loop backstop, `done:`/`open:` and recaps all work per thread, so closing one leaves the others running.
  - A voice reviewing "since I last spoke" reads every thread it is in.
- (owner, Dec 14: "the librarian can put my comments into the relevant conversation") **The librarian files the owner's unaddressed lines into the right conversation.** It matches each line by meaning against the open threads (fast space), and only below a threshold does the line start a new thread. It changes only the thread tag, never the words, so the line stays the owner's. When the librarian is down or slow, a new thread starts (fail open). An explicit reply or `@thread` from the owner always wins, and the owner can move a line.
- (owner, Dec 14: "in this sense the bus can have threads of conversation going simultaneously") **Threads run on the bus too.** A bus event that belongs to a conversation (its lines, routing, handoffs, recaps, and the acts done for it) carries the thread id and topic. The Bus pane can follow one thread or all of them. This is one optional field and a filter, not a new channel (Law 11).
- (owner, Dec 14: "lucy and luke can grab anything they need from the stack and any portion or size and notify the librarian") **Lucy and Luke read the Stacks freely: any page, any part, any size.** `stack_read` takes a whole page, a section, a line range or several pages, with no size cap on what a voice asks for. Law 5 is the voice's own judgement. Every read is announced on the bus as `stack.read` (who, what, which part, thread). The librarian hears it and counts it as a use: attention, the gist rule, and recall ranking. Masking still applies.
- (owner, Dec 14, settling the theory of mind; review in progress) **Two rulings:**
  - **(1) Waking:** a voice wakes with the Laws, what woke it, what waits on the owner, and whether F12 is on, plus the few things nearest in meaning to what woke it, handed over by the librarian. It grabs anything more itself. There are no fixed context slots.
  - **(2) "Forget" means erase:** when the owner says forget, the item is removed everywhere (its text, its history and its vectors), and so are summaries made only from it. Everything else is still never deleted. This replaces "forget archives" for owner forgets.
- (owner) "voices can also query": the voices retrieve by meaning and also query exactly, whichever fits.
- (owner, Dec 14: "cloud in a conversation is fine because the account is locked but ultimately this should become super light and run all locally") **Cloud voices are fine for now. The direction is all-local and very light.**
  - Every part of the mind must be designed so it can run on the laptop with small local models:
    - memory movement, grouping, waking, and noticing loops by embedding arithmetic and plain rules of thumb, not by large-model judgement;
    - any model call kept small and optional.
  - The voices' providers stay interchangeable (see the providers entry), so they can move to local models.
- (owner, Dec 14: "the goal is to make cheap emergent intelligence instead of relying on deep expensive frontier LLMs and this mind learns and reacts in real time to real situations not chat prompts") **The purpose of the mind: cheap, emergent intelligence that learns and reacts in real time to what actually happens on the machine.**
  - **The mind itself (perception, memory, attention, surprise, learning)** is the intelligence. It runs continuously on cheap local arithmetic.
  - **Language models are its voices,** called when language, planning or the owner is involved, and needed less over time.
  - Chat is one input among many. Most of the mind's life is the machine's own events.
  - Every design choice is judged by this purpose first.
- (owner, Dec 14) **Doc 51 (the mind: purpose, principles and architecture) is adopted,** and replaces drafts 49 and 50.
  - Conversations group by meaning, nearness in time and who is in them; they split easily and merge only when the owner or Luke says so.
  - **"Everything in this release":** all five build steps of 51 go into Beta 2, before the tag.
  - The mind book (47) is revised to match as 51 is built.
- (design lead, Dec 14, applying the owner's "forget = erase everywhere" ruling) **How forget works:**
  - The owner's forget erases the item's text, vectors and library rows, and every derived item that cites it. The vector snapshot is rebuilt at once.
  - Journal, bus and stream entries keep a tombstone with no content.
  - Stacks text is removed from the tree and from git history (fixed argv, behind ⚠, owner only).
  - I8 becomes "nothing is deleted except by the owner's forget", plus a new invariant: after a forget, nothing of it remains.
  - The selfmod pins that doc 51 retires are recorded as superseded, and the new tunables are pinned.
- (owner, Dec 14) **The learning loop goes into doc 51 and Beta 2:**
  - outcomes: before and after readings per act, with Decisions and corrections as labels;
  - habits: a repeated, well-answered surprise becomes a chain the owner approves once, which then runs without a voice;
  - forecasts: rhythms and trends, acted on before the event;
  - a getting-smarter score.

  The build order is surprise and learning first, then memory and the wake packet, then conversations.
- (design lead, Dec 14, from 39 Q2 and Law 1) **A habit may run its own approved steps without a voice:** the exact argv the owner approved, args-hashed. Steps that can be undone run alone; a step that cannot be undone asks the owner every time. Every run is journaled; a bad outcome withdraws the habit; F12 stops it.
- (design lead, Dec 14, settling the mind book's open points within the owner's rulings and 51)
  - forget takes every derived item that cites the forgotten item;
  - `chat.rounds` is retired, and loops are caught by meaning;
  - inner speech never wakes a voice, but a spoken line from the other voice does, within Initiative;
  - "since your last turn" is part of the wake packet;
  - coalesce keeps its originals recallable;
  - anticipation becomes forecasts.
- (design lead, Dec 14) people/ revisions follow the normal Stacks rules: the local-model limit is withdrawn along with the local-only rule.
- (design lead, Dec 14, applying the owner's "acted on before the event") **Which forecasts wake:** one about a real limit (a volume full within 7 days at its trend) wakes a voice once, or triggers a habit. One about a stream merely leaving its normal range gets attention only.
- (design lead, Dec 14, applying "the owner's words stay") **The owner's standing rules are in every wake packet,** like the Laws, because their wording rarely matches the moment they apply to. Only the owner's own statements count as rules.
- (design lead, Dec 14) **What a loop is:** over a run of turns the same items keep being found and nothing new enters the conversation. It is flagged to Luke; it never ends the conversation.
- (owner, Dec 15: "yea thats fine") **Beta 2 ships without recording which app is in front or whether the owner is at the Mac.** So a long game or other heavy app may wake a voice once, as a runaway job would. Recording either is new data about the owner, and is designed with them first.
- (design lead, Dec 15) **One event, one wake:** a voice is woken again only if the event gets clearly worse or a different kind of problem appears. An approved habit may restart the owner's own background agents by itself; stopping one, or touching a system service, asks every time.
- (owner, Dec 15: "yes") **Lucy and Luke may mark the owner's rules and corrections without asking each time.** A mark points at the owner's own confirmed line, keeps their exact words, gives a voice no new permission, and can mark only the voice's own earlier line as wrong, never the owner's. The owner sees each mark and can undo it. This is a named exception to "nothing an LLM writes applies itself". It ships only if its one blind test passes. Phrase matching stays as a narrow fallback for clear wording.
- (owner, Dec 16: "yes") **Replies fit the question:** to a greeting, a status question or something they raise unasked, Lucy and Luke answer in at most three short sentences with no table, then offer the rest. Detail comes when the owner asks for it or a decision needs it.

## Next phase: architecture, roadmap and interface (owner, Dec 16)

The owner's rulings from the Dec 16 working session. The designs are 52 (architecture and communication contracts), 53 (the next-phase plan), 54 (the interface), 55 (the theory of the mind) and 56 (the Beta 3 implementation plan). Where those docs conflict with 10, 28 or 36, they win for the next phase; Beta 2 as built is unchanged.

- (owner, Dec 16) **LucyTop owns its voice loop, powered by Claude Code on the owner's subscription. No paid Anthropic API: it is too expensive.** Each voice runs as a headless `claude -p` session with streamed JSON in and out, using the unmodified binary and the owner's own login, never `--bare`. Usage limits are the budget (52 §2.1).
- (owner, Dec 16) **Complete computer control.** LucyTop is a complete control plane, not an AI helper: anything the owner can do at the Mac should be possible. It is governed by the Laws and bounded session grants. The only limits in code are never operating the owner's doors, never handling secrets, and F12 always wins. Per-app tiers are the owner's settings (52 §6).
- (owner, Dec 16) **The main surface is a Tauri desktop app.** The daemon stays the brain and keeps running as the login service. The terminal stays as a thin client. Rendering must be smooth, not choppy (54 §2).
- (owner, Dec 16) **A fourth role, Mike, the conscious interface.** The owner talks with Mike. Mike discerns what is happening and who should do what, referees between Lucy and Luke instead of Luke, sends and pulls tasks, and is the one place where permission requests are gathered. Only the owner approves. The librarian is Mike's automatic functions: one metacognition, two modes (52 §5).
- (owner, Dec 16) **Notes and logs carry no on-screen timestamps.** Mike distills them into usable information, and the record underneath stays exact.
- (owner, Dec 16) **The Pad, the everything panel,** is a dynamic input and output space, not a chat and not a control panel. It must render anything, including things nobody has thought of yet. Charts, readouts and controls live on a fixed control deck. Changes on the Pad are typed events on the bus (54 §3).
- (owner, Dec 16) **Multiple window modes,** meaning whole layouts and several windows, not only changing a pane. **A terminal, a terminal control pane and a task list are always present** in every mode (54 §4, §5).
- (owner, Dec 16) **The mind graph is a graph of ideas,** the owner's and the voices'. It never holds machine events or things happening, which stay on the control deck and in the collector's record. Each stream line is tagged with the idea it is about. It is drawn in the style of the Dec 14 attention map (54 §3.2).
- (owner, Dec 16) **Model the design on a mind.** Some things sit front of mind, some are only tracked (light multitasking), and the owner always knows what is going on. Thoughts are malleable. Each voice has its own perspective, and listens, reacts and injects into the bus. Stored ideas get updated, and a group of ideas can be written up as its own idea. Framing: a bicameral mind combined with a human model of memory, and recall should draw across linked ideas as a graph. The theory itself is 55, written separately from 52–54.
- (owner, Dec 16) **Tools are personal, malleable, chainable and disposable.** A reusable tools folder comes first: a tool is more than a skill but less than a full program. After that, tools are made at any time, never scheduled by phase. Screen recording was only an example. There are catalogs of tools, skills and prompts (52 §4).
- (owner, Dec 16) **The system map** is a live view of which part talks to which, drawn like the real architecture: the databases, and which function writes to the bus. **Every Machine deck tile opens into a fuller view of the same data** (54 §3.2).
- (owner, Dec 16) **Palette: warm frame, cyan status.** The warm ground and voice colours stay. Hermes cyan is used only for live readouts and Pad states. Sci-fi references (The Martian, LCARS, mission control) contribute workflows and patterns, not exact looks (54 §8).
- (owner, Dec 16) **The roadmap orders foundations only,** in this order: the tools folder and measurement, the mind core, then the surfaces. Everything built on top of them stays flexible (53).
- (owner, Dec 16) **The purpose sentence replaces 51's:** "A mind of linked ideas that you and your voices share. It notices what matters on the machine cheaply and all the time, thinks in words only when it is worth the usage, and gets better at both." (55)
- (owner, Dec 16) **The bus is long-term memory and the graph is its present** (the graph is a fold of the bus). Three levels: the bus, the graph, the Stacks; recall always reaches the lowest level and returns raw bus lines; important things are saved to the Stacks. **"Memory" is the system; "a memory" is an idea** (a snippet, information, a prompt, context, a question, a reply, a relation, or a collection); the stores are different kinds of place used at different times. Arithmetic may form ideas; live episodes and conversations are graph nodes; outside perspectives stay external; Mike is the primary interface but the owner can address any voice. All twelve theory questions are answered in 55.
- (owner, Dec 16) **Role map:** Mike is consciousness, Luke executive function, Lucy action, the librarian the limbic system and memory management, the bus the corpus callosum. Mike is also a general AI (research, life admin) and knows the computer "like the back of his hand": seen once, never looked up again (52 §6.3). Every memory keeps its gist, its associations and its provenance, a pointer to the source rather than a copy.
- (owner, Dec 16) **How LucyTop reaches every app:** the route ladder (the app's own interface, scripting, the accessibility tree, browser control, then screen and vision); borrow Peekaboo behind LucyTop's own tool names and build only where it falls short; a LucyTop browser with its own profile; **Claude gets vision only when the owner explicitly allows it**; background windows first (52 §6.1).
- (owner, Dec 16) **Insight:** a live view of any window LucyTop works in, showing structure and steps by default; the window's picture is captured only when the owner asks (52 §6.2, 54 §3.2).
- (owner, Dec 16) **The system map shows the named blocks:** Execution out, Application in, the librarian on the bus, the retrieval decision and the memory-state blocks, so the owner can see where an answer came from (52 §3.4). A behaviour panel for the AIs is a deck instrument (54 §3.2).
- (owner, Dec 16) **Input kinds:** everything the owner types reaches Mike first and is sorted into one of thirteen kinds (shell, lazy, plan, act, task, prompt, context, meta, internal, question, answer, discussion, other), carried in the envelope's `intent` field; the kind decides the route (52 §5.2, 55, M5 in 56). The routing itself is a proposal, except that **internal directions (commands to LucyTop itself) go through Lucy**, who carries them out with LucyTop's own commands; anything at an owner door still waits for the owner's key (Law 0).
- (owner, Dec 16) **A theory of self:** a written, versioned self (description, perceptions, conventions, habits, prompts, dial settings) in the Stacks; the owner edits anything, Mike proposes and applies only small watched changes inside the owner's limits, and the Laws stay above it. Prompts, meta prompts and hyper prompts are three levels (55, Theory of self; M5 and M7 in 56). Open: S1–S4.
- (owner, Dec 17) **No hard caps on behaviour.** No allowances such as "6 out of 10" or "so many actions an hour": every behaviour has metrics (gauges) and a response dial (lessen, hold or strengthen). Initiative levels become named stops along a dial and usage is a dial too (55, Theory of self, Dials).
- (owner, Dec 17) **The Reply: one standard place to receive a response.** Every ask gets exactly one `response`, revised in place, shown in one slot above the Say line in every mode (52 §3.2 and §10.1, 54 §12.1).
- (owner, Dec 17) **One chat, from anywhere:** Say and the Reply are reachable from any app through an overlay (hotkey or menu bar) (52 §10.2, 54 §12.2).
- (owner, Dec 17) **Diagrams scroll and their buttons act,** like an app's: bring an app to the front, change the network state; a press is the owner's own act through execution out (52 §10.3, 54 §12.3).
- (owner, Dec 17) **Local model controls and connections are visible** (a Models view and providers on the system map), **Insight is wired to tasks** and on the map and mock-up, and **the system map comes from the real app and computer:** apps and executions always wired in, wires around boxes never through or behind them, the timeline grouped into chains (52 §10.4–10.6, 54 §12.4–12.6).
- (owner, Dec 17) **Clicking a box on the system map opens that part of the app** (Apps tile, Insight, Deck: Models, Mind mode, Talk, the dock), with Back to the map (54 §12.6).
- (owner, Dec 17) **The timeline and every section of a deck card keep a fixed height and scroll;** they never grow (sticky headers, newest on top) (54 §12.3).
- (owner, Dec 17) **The Pad renders anything, beyond the ready-made views; Markdown and plain text are its default** when it works as a scratch pad or shared workspace (54 §3.1, §12.8).
- (owner, Dec 17) **Ideas form on their own from the stream, never on command;** there is no "generate an idea" (55 Form, 52 §10.7, 54 §12.7).
- (owner, Dec 17) **LucyTop is a universal control plane;** the mind serves control (52 §1, the PRD).
- (owner, Dec 17) **Storage and memory get a real data architecture, light by default:** SQLite done properly (one storage layer, tuned, one writer thread per rebuildable file, bus appends from any process under SQLite's lock with an outbox for acts), split by lifetime, a durable bus (`synchronous=FULL`) in yearly or size-based segments, the graph as a fold of the bus, vectors as rows, nightly backups with a restore drill; no required servers or new required dependencies, tier 0 (no local LLM) the default and bigger local models opt-in by detected hardware; macOS and Linux (52 §11, M1b in 56). Pipelines in-house on `llm/chains.py`, borrowing libraries, not a framework.
- (owner, Dec 17) **The bus is the mind's conversational pub/sub,** not just a log: voices and the librarian subscribe to topics (conversations, ideas, tasks) and hear, murmur or speak; Mike schedules who speaks. **No containers:** no broker, vector database or search cluster by default; plugins behind the same interfaces only if one machine stops being enough. The implementation spec is 57 (52 §11.14–11.15).
- (owner, Dec 17) **Session grants have a time and a spend gauge,** not a step budget (no hard caps, 52 §6.1).
- (owner, Dec 16) **Plan the move to the next beta for Claude Code to implement, with milestones and user test points:** 56 (M0–M10, released as Beta 3; the name is still the owner's to confirm).
- (owner, Dec 16, M0) **The evaluation set is the owner's and stays private.** Their real questions live in the data folder (`<data>/evals/questions.yaml`); the repo holds only the format and made-up examples.
- (owner, Dec 16, M0) **The owner's forget also erases from the evaluation copies** (the recorded day, the frozen library and mind, the questions and the reports). A copy that can't be cleaned is deleted (`erase.evals`, `evals.forget`).
- (owner, Dec 16, M0) **The library and the mind are frozen with the recorded day** (about 1.4 GB), so a score changes only when the code does. The baseline is written once and replaced only by `--evals rebaseline`.
- (owner, Dec 16, M1; suggested by Claude Code, accepted with "figure out the rest") **A voice may draft a tool, and only the owner enables it.** The draft waits in Decisions (`newtool`), where the owner reads its code; it is never approved through a voice.
- (owner, Dec 16, M1; same) **LucyTop's own tools need no approval.** They ship with the repo, each pinned by its hash, so changing one is a reviewed code change.
- (owner, Dec 16, M1; same) **No sandbox blocks what a tool didn't declare.** The owner sees the code and its declared needs before approving; screen, input and network are always `heavy`.
- (owner, Dec 16, M1 go: "there was some issue with the approval pane") **Lucy Control restarts itself on newer code** (`core/fresh.py`), so a screen left open across an update never refuses a Decision it doesn't know; a refused approval shows red.
- (owner, Dec 17) **A PRD and a TRD guide the coder:** 58 (users, goals, non-goals, requirements with priorities, acceptance per test point) and 59 (components, the conversational pub/sub, data, interfaces, constraints, choices made, what not to build). The milestone order is fixed (M0 → M1 → M1b → M2 … M10), and 56a points the coder at 58, 59 and its milestone first.
- (owner, Dec 17) **The stack is open again:** servers, containers, Haystack and LangChain are allowed to be considered; a research thread is choosing. Settled by the stack study (Dec 17, https://claude.ai/artifact/GrWTnDCEPQRdsjqrwiD1uS), recorded in 59 §7: lucyd as the one gateway; a SQLite bus behind a `Bus` interface, NATS opt-in; sqlite-vec; FTS5; Haystack's component contract, Haystack itself an `ingest` extra; managed Ollama with leases and tiers; a server registry and `--doctor`; Mike presents, Luke plans, Lucy does the light acts. Decided (owner, Dec 17): a 16 GB machine runs a local model only when the owner asks; the team store is SQLite per machine synced over NATS, never Postgres.
- (owner, Dec 17) **Circuit breakers, not caps:** a breaker pauses a loop of voice turns, relays or acts that adds no new idea, link or outcome, tells the owner and offers a resume; its sensitivity is a dial with gauges; message size bounds stay; today's `initiative.CAPS`, `chat.RELAY_BUDGET` and `ideas.per_hour` stay until the breakers are built and tested, then become their starting dials (59 §6.2). Front-of-mind capacity is a dial with gauges, no fixed number.
- (owner, Dec 17: "law 6 wording is fine") **Law 6 adopted:** "Think together. Mike, the consciousness, listens, discerns and referees; Luke plans; Lucy acts; the librarian remembers and reflects, and never directs. With the owner you reach answers by honest agreement: give a reason, name a doubt, never agree just to agree." Now in 48 and `config/prompts/laws.md` (52 §8). M5 is no longer waiting on it.
- (owner, Dec 17: "if we need servers we need servers, dont reinvent the wheel"; stack study https://claude.ai/artifact/GrWTnDCEPQRdsjqrwiD1uS) **One server of LucyTop's own, `lucyd`,** on OpenClaw's Gateway pattern; it owns the rebuildable files' writers, the bus fan-out and outbox relay, the scheduler, model leases and approvals, while any process may append to the bus, even with `lucyd` down (52 §11.16, 57 §1 rule 8). LucyTop **manages model servers** (registry, leases, idle stop, hardware tier, `--doctor`) rather than building inference. Vectors in sqlite-vec (the one new required dependency); everything else is an opt-in profile (`local`, `ann`, `ingest`, `team`). No containers in the base install.
- (owner, Dec 17) **On 16 GB (T1) machines the local model runs only when Ish asks.** **The `team` profile is NATS, not Postgres:** SQLite stays on each machine, synced over NATS (57 §16–17).
- (owner, Dec 16, M1b: "do it as directed and figure it out") **M1b is one milestone.** The log keeps only the durable lane (`config/data/bus_lanes.yaml`); system log lines, readings and the journal stay off it. `tool.call` and `tool.result` join it in M2 with the envelope.
- (owner, Dec 17, M1b go: "35 Gbs is fine but should be adjustable") **Backups keep 7 daily, 4 weekly and 12 monthly copies,** about 35 GB in a year; the counts, `backup.latest_only` and `backup.min_free_gb` are the owner's to change in F8 Settings (owner-only).
- (owner, Dec 17, M1b go: "gone from the machine is fine") **Forget promises "gone from this machine".** Backups here are rewritten; a copy on another disk, in Time Machine or a cloud is out of reach, and LucyTop says so (60 §8 question 3).
- (owner, Dec 17, M2 plan approved) **An act at one of the owner's doors may start a chain of causes** when nothing led to it; a `decide` on a request still points at the request.
- (owner, Dec 17, same) **The registry names every kind LucyTop sends,** today's topics included, beyond 60 §3.3's table.
- (owner, Dec 17, same) **A missing cause never blocks an act.** The message is kept, says "cause not recorded", and is counted; tests fail on any.
- (owner, Dec 17, same) **One response per voice until Mike** (M5) puts them together.
- (owner, Dec 17: "create the exact protocol documentation and uses") **The protocol has its own exact page,** `docs/message-protocol.md`, kept equal to the code by a test.
- (owner, Dec 17, M3 plan approved) **M3 has two parts, with a go between:** ideas and memory first, then the graph of thoughts.
- (owner, Dec 17, same) **The journal has its own file,** `journal.sqlite3`, rather than going on the log; a power cut at the wrong instant can lose a journal line, never the act. **Machine things get `world.sqlite3`,** rebuildable (part B).
- (owner, Dec 17, same) **Every memory is carried over; automatic links that don't read as a claim are not ideas.** They stay in the old file, only read, for this beta.
- (owner, Dec 17, same) **Until M5, a voice hands in ideas through a tool, and a cue brings a loop back to mind without starting a voice.**
- (owner, Dec 17, 58 R14b) **The librarian moves memories where they will be useful.** It follows Mike’s topics and what the participants are saying. A voice can find the relevant ideas already in mind before it asks.

### M5 self decisions (owner, Dec 18)

One shared self has a section for each voice. Hyper prompts are owner-only. Dials have named presets and fine adjustments. Mike may update a perception of the owner independently when there is evidence. Keep the evidence and cause in the change log and provide owner rollback. This discretion grants no other permission.

### M6 connection authority and optional transport (owner, Dec 18)

Ish approved a rotating private-file capability for owner connections. Voices cannot read its directory through their sandbox or native Read tool; tools inherit no credential. Authority is established once in the versioned handshake, and the existing authorization, Decision, confirmation and pause checks still apply to dispatch. Unsandboxed programs running as the owner remain trusted. Ish also approved `mcp[ws]>=1,<2` as the optional `desktop` extra; the base install stays unchanged.
