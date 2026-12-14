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

The task runner is **its own process from the same program**: `lucytop.py --collector run --scope tasks`. It reuses the collector's lock, heartbeat, login service and keep-one-alive logic, has its own row and on/off in Services & Tasks, reads the store, runs tasks one at a time through the gateway, and writes validated results. The collector itself still never calls an LLM (10 §2). Rejected: a thread inside the collector (breaks 10 §2, a stuck call can stall collection) and a separately-written service (duplicates Stage 1 lifecycle code).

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
- **Lazy** runs full width under the grid; **Lucy** in the right column (one conversation, pending E4).
- **Status line:** Inbox count, task runner, Lucy busy/idle, global pause (pending E2).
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

## One Lucy, plus a Planner on the bus (owner, Dec 13)

> "one lucy with another AI tied through a pubsub bus with the other for longer conversations and planning and questions without executing; it passes execution to lucy"

Closes 25 E4.
- **Lucy** (the operator): one conversation, in the right column of both Home and Lucy Control (the one pane moves with the owner). Lucy is the only AI that acts: MCP action tools, drafts, Decisions.
- **Planner** (second AI, name to confirm): long conversations, planning, research and questions. **It never executes:** read-only plane tools only (brief, summary, changes, recall, journal, events, Decisions read-only), no action tools, no drafts of its own. Swappable provider like every role.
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
- *Claude's calls:* Luke writes plans as Markdown under `<data folder>/plans/` (a plan is a document, not a change, so it needs no Decision; carrying it out goes through Lucy and Decisions as usual). The leaf pane keeps the `@lucy_ctl_leaf` key name if the code still knows it.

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
