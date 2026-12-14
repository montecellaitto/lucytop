# LucyTop Nomenclature

**Status:** Approved by owner Dec 11 2026 (Screen, Logs); other sections draft · **Updated Dec 13 for `23_Direction_Decisions.md`** (rows marked **(23)**; the section "Added Dec 13" holds the new words). Screen rows describe today's layout; Home and Lucy Control are being rebuilt (23).
**Rule once approved:** code, docs, UI text and agent prompts use these words with these meanings. A word marked *avoid* is not used for that meaning.
**Owner:** correct anything. Your word wins, and the code and docs get renamed to match.

## Screen (owner-defined, Dec 11 2026)

> **Owner:** "home is opening view showing everything current lucytop has, a window is a rendering of the terminal window with all the tmux panels in it, the rail is a specific group of panels on the home screen, the lucy control panel is another window view that replaces the home dashboard for controlling lucytop with all its tmux panels … a pane is a group of panels so the rail is a pane"

Hierarchy: **Window → Pane → Panel**.

| Term | Meaning | Today in code / UI | Avoid |
|---|---|---|---|
| **LucyTop** | The whole application. | `lucytop.py` | |
| **Window** | One rendering of the terminal window: all its tmux panes together. LucyTop has two: **Home** and **Lucy Control**. | tmux windows `main:LucyTop`, `main:Control` | "page", "screen" |
| **Home** | The opening window. It shows everything current LucyTop has: Dashboard, Connections, Lucy Claude, Lazy Terminal, Rail and Logs. | `main:LucyTop` | Home as the name of the center pane only (the old usage) |
| **Lucy Control** | The other window. It replaces Home's view and is for controlling LucyTop, with its own panes: Settings, Services & Tasks, Context & Prompts, the Meta Prompter under it, and the Lucy Claude (Control) column on the right (38% wide). Reached with F8. | `main:Control`, `lucy_control.py` | "Control window", "settings window" |
| **Pane** | One tmux pane: a group of panels, or a terminal (Lucy Claude, Lazy). The Rail is a pane. | `@lucy_<key>` | "view", "tab", "panel" |
| **Panel** | One titled box inside a pane, for example "Compute & processes", built from jobs. | `ui.panels` | "widget", "card", "section" |
| **Rail** | The pane on Home holding a specific group of panels: Machine, Storage, Apps. | `ui.rail` | "sidebar" |
| **Dashboard** *(owner confirmed)* | Home's large center pane with the Compute, Docker, Users and Network panels. It was called "Home" before; F2 focuses it. Title "Dashboard     F2"; status bar "F2 Dashboard" / "F2 Dash". | `ui.center`, `@lucy_Home` | "Home" for this pane |
| **Logs** | The pane (F7) holding three panels (owner, Dec 11): **Summary state** (the current-state summary; was "Current state"), **Live summary** (rolling LLM summaries; was "Claude summaries"), **Live stream** (the live macOS log feed; was "Live feed"). Title "Logs     F7"; status bar "F7 Logs". | `lucy_system_log.py`, `lucy_log_summary.py` | "System Logs" as the pane name |
| **Status bar** | The bottom line with key hints, including `Ctl`. | | |

### Internal keys (never renamed)

The owner's live session finds its panes through these identifiers, so code keeps them while UI text uses the names above.

| Name | Internal key / identifier | Pane title (`@lucy_title`) | Old titles upgraded on reattach |
|---|---|---|---|
| Home (window) | tmux window `main:LucyTop` | | |
| Lucy Control (window) | tmux window `main:Control`, `--control`, `@lucy_ctl_<kind>`; MCP `read_pane` keys `settings`, `services`, `prompts`, `meta` (`@lucy_ctl_meta`) | `Settings     F8`, `Services & Tasks`, `Context & Prompts`, `Command & Decisions` (was `Meta Prompter`, retitled in place) (headings say "Lucy Control · …") | |
| Lucy Claude (Control) | key `CC` (`lucy_panes.py --launch CC`, its own saved session id), `@lucy_ctl_claude` | `Lucy Claude · Control` | |
| Dashboard | key `Home` (`@lucy_Home`, MCP `read_pane("Home")`) | `Dashboard     F2` | `LucyTop     F2` |
| Connections | key `T` | `Connections     F3` | `Terminal     F3`, `LucyTop Claude     F3` (restarted once) |
| Lucy Claude | key `C` | `claude.lucy.title` | `Claude Code     F4` (restarted once) |
| Lazy Terminal | key `B`, companions `feed`, `header` | `Lazy Terminal     F5` | |
| Rail | key `Rail` | `Rail     F6`; status bar "F6 Rail" | `System   F6` |
| Logs | key `Logs`, `--system-log-pane`, `lucy_system_log.py` | `Logs     F7` | `System Logs     F7` |
| Logs panels | focus names `State`, `Summary`, `Raw` (`lucy_system_log.PANEL_TITLES`) | Summary state, Live summary, Live stream (drawn by the pane, not stored) | |
| Status bar | button keys `Home`, `T`, `Logs`, `C`, `B`, `Rail`, `Ctl` | | |

`restore_main()` retitles a pane whose title is in `lucytop.RENAMED` without restarting it; restarts happen only where restore already did them (non-persistent panes, and panes whose program changed).

## Assistants

| Term | Meaning | Avoid |
|---|---|---|
| **Lucy** **(23)** | The operator AI: **execution and control.** One conversation, shown in the AI column of both Home (default there) and Lucy Control; F4 shows it. Uses LucyTop's MCP tools freely; its native shell/file tools ask per call. Played by Claude Code by default ("Lucy Claude" is that pairing). | "the agent". *(Before Dec 13: avoid "Lucy" alone, the Shiny app; the owner now names the operator Lucy.)* |
| **Luke** **(23)** | The advisor AI: **management, advice and planning.** Long conversations, research, questions; never executes. Read-only plane tools; hands execution to Lucy over the bus (`plan.handoff`). Default in the AI column of Lucy Control; F9 shows it. Replaces Lucy Claude (Control) (`CC`), whose slot and session machinery it reuses. | "Control Claude", "Lucy Claude (Control)" |
| **Meta Prompter** | *(Folded into **Command & Decisions** and `?` in plan 20; the old name is gone.)* The pane under Context & Prompts. It lists Lucy's drafts, the prompts marked `meta: true` and the last decisions. `n` types a request into Lucy Claude (Control); `a` applies and `x` rejects a draft after a `⚠` confirmation; Enter shows its diff in leaf; `e` edits it. Nothing Lucy writes applies itself. | "prompt manager" |
| **Draft** | A change Lucy proposed with `propose()` (kind prompt, setting or file), kept in `<data folder>/drafts/` until the commander applies or rejects it. Refused at apply if its target changed since (base hash). | "patch", "suggestion" |
| **leaf (in Control)** | The Markdown viewer/editor `leaf`. **(23)** In the rebuilt Lucy Control it is an **always-visible pane** under the section list showing the selected item live (`--watch`), editable in place; `w` opens the item in a new terminal window. Saves of settings, prompts and configs go through `lucy_settings`. *(Today, until the rebuild: run inside the Control pane with curses suspended.)* | |
| **Markdown prompt** | A prompt in `config/prompts/<name>.md` with optional front matter (`description`, `meta`); personal override in `<data folder>/prompts/<name>.md`. | "prompt YAML" |
| **Lazy Terminal / Lazy** | The AI shell in F5. Also runs standalone as the `lazy` CLI. | |
| **Stateless LLM call** | A call with **no tools and no session, on any provider (23)** (claude `-p` by default; ollama or an openai-compatible server over HTTP). Used by Lazy, the classifier and tasks. | "Lucy" for these |
| **LLM gateway** *(stage 3)* | The single router every stateless and task LLM call goes through: profiles, providers, fallbacks, usage. | |

## Data (the backend: "the plane")

| Term | Meaning | Avoid |
|---|---|---|
| **Collection plane / the plane** | The backend that collects machine state once and serves it to every reader. It is made of the store, the collector, the service and the readers. | "the backend" (when meaning this specifically) |
| **Job** | One named collection function, for example `cpu` or `storage`. Each job has an interval. | "metric", "probe", "sensor" (when meaning a job) |
| **Metric job / state job** | A metric job is a fast-changing number (cpu, memory…) and is not collected when unwatched. A state job is everything else and is collected every 5 min at most when unwatched. | |
| **Reading** | One job's latest result, stored with its `collected_at` time. | "sample" (older code says `Samples`) |
| **Store** | `state.sqlite3`: the readings plus heartbeat, demand, events, versions and journal. | "database" (ambiguous with catalog/baseline) |
| **Collector** | The process that runs jobs and writes readings. There is one per host. | "daemon", "agent" |
| **Service** | The collector installed as a login service (LaunchAgent/systemd). Turned on and off with `--collector on/off`. | "daemon" |
| **Window collector** | A collector started by LucyTop when the service is off. It lives only while something is watching. | "spawned collector" |
| **Reader / viewer** | Anything that reads the store: panels (viewers), snapshot, report, MCP. Readers never collect. | |
| **Demand / watched** | A reader's signal "I'm showing this job". A job is watched while its demand is live (10 s). | |
| **Interval / floor** | A watched job runs every *interval*. An unwatched state job runs every *floor* (300 s). | "rate", "cadence" (in UI text) |
| **Stale** | A reading older than 2 × its interval. Shown as "· 40s old". | |
| **Event** | A recorded change (connected, stopped, error…), shown in Logs. | |
| **Journal** | The masked record of every action and setting change. | "audit log" |
| **Data folder** | `~/Library/Application Support/LucyTop/Lazy`. Holds the store, catalog, baseline, settings and prompts. | "app data", "config" |

## Settings

| Term | Meaning | Avoid |
|---|---|---|
| **Config** | The repo's `config/` files. They are never written at runtime. | "settings" (when meaning these) |
| **Personal override / setting** | Your change, kept in `<data folder>/settings.yaml` or `prompts/`, and layered over config. | |
| **Locked setting** | A key that can never be overridden (`lucy_config.DENIED`). | "protected", "read-only setting" |
| **Prompt** | A system-prompt template in `config/prompts/`. It can be overridden and is versioned. | |

## Future (designed, not built)

| Term | Meaning |
|---|---|
| **Thing** | Anything discovery finds and Control can show: process, app, service, container, device, sensor, host, volume, job, capture, pad, setting, prompt, recipe, memory. *Owner to confirm the word.* |
| **Kind** | The type of a thing (process, device…), discovered rather than hard-coded. |
| **Adapter** | A way to control a kind of thing: tty, signals, GUI, service manager, docker, bluetooth… A thing's actions come from its adapters. |
| **Attach** | Connect to a running app or process so it can be captured and controlled. |
| **Capture** | A live record of a process's output plus its behaviour. Can be typed into (gated). |
| **Pad** | A render surface for markdown and live Mermaid (notes, plans, decision trees, relationships). Shown in a tmux pane and in a browser. **(23)** Arrives as the **live views** in Lucy Control's leaf pane. |
| **Recipe / memory** | A reusable procedure or learned fact. **(23)** A memory is a *record*: kept automatically when semantically novel, or explicitly ("remember this"). A recipe or memory becoming a **shortcut** is a Decision you approve. |
| **Device job** | The planned job for USB, Thunderbolt, displays, Bluetooth and audio, plus instant refresh on plug-in. |

## Added Dec 13 (23)

| Term | Meaning | Avoid |
|---|---|---|
| **Decisions** (title **Command & Decisions**) | Lucy Control's first section: everything waiting on the owner (drafts, tool requests, model actions, commands for Lazy, rollbacks, shortcut promotions, optimizer proposals), each with a kind icon, a risk word and colour, and a state marker. Home's status line shows its count `⚖ n`. **Built (plan 20)** as the Command & Decisions pane; the sectioned view comes with the Control rebuild. | "Inbox", "approvals queue" |
| **Action** | One record of something consequential: proposed → approved / rejected / expired → running → done / failed / unknown, tied to its exact arguments and re-checked before it runs. Decisions is its view. **Built (plan 20):** `plane/actions.py`. | "job" (a job is a collector function) |
| **Global pause** | F12, from any pane: stops the task queue, in-flight model calls, model loads and approved-but-unstarted actions. Shows `⏸ PAUSED`. **Built (plan 20):** F12, `--pause`, Lucy's `pause()`; model loads joined with Models·GPU (plan 34). | "kill switch" |
| **Task runner** | The process (`--collector run --scope tasks`) that runs background LLM **tasks** one at a time, with triggers, budgets and validated output. **Built (plan 20):** `plane/tasks.py`, supervised by the collector. | "agent", "daemon" |
| **Task** | One defined background LLM job (prompt, profile, trigger, tools, output, destination, budget), e.g. the log summary. | "job" |
| **Profile** | A named set in config picking provider, model, fallbacks, needed capabilities, timeout and caps for one use (e.g. `lazy_answer`). Shown in the AI section as a role row. | |
| **Provider** | A way to reach a model: `claude`, `ollama`, `openai-compatible` now; `codex`, `gemini`, `opencode` later as **plugins**. | "backend" |
| **Tool catalog** | The list in code of every tool LucyTop can hand a model, graded read / light / heavy / command, with the roles that may hold each. | |
| **Elevation** | A background call asking the owner for a tool beyond its grant; it appears as a ⚙ Decision. | "escalation" |
| **Handoff** | Luke passing a plan step to Lucy over the bus (`plan.handoff`); Lucy reports back with `plan.result`. | |
| **Model server** | A local server that hosts models (Ollama, LM Studio, llama.cpp, vLLM…), managed in the Models·GPU section. **Built (plan 34):** `models/` (one Ollama adapter, one OpenAI-compatible adapter whose abilities come from the server's replies), jobs `model_servers` and `model_list`, the interim Models·GPU row in Services & Tasks, `--models status|list`. | |
| **Live view** | A generated Markdown document (often with Mermaid) that LucyTop rewrites when its state changes, shown in the leaf pane. | |
| **Tile** | One live section in Home's grid (Compute, Network, Logs, Docker, Connections, Storage/Apps); Enter zooms it. | "widget", "card" |
| **Section** | One part of Lucy Control's single view (Decisions, Running, Activity, AI, Models·GPU, Context, Knowledge, Settings, Plans). | "tab", "pane" |

## Added Dec 14 (Stage 4a delivered, plan 29)

| Term | Meaning | Today in code / UI | Avoid |
|---|---|---|---|
| **Librarian** | The background process that keeps the knowledge library: indexes, embeds, answers recall, dreams and runs the mind loop. The only process that loads the embedding model. | `knowledge/librarian.py`, collector scope `librarian`, Control row Librarian | "indexer daemon", "RAG server" |
| **Library** | What the librarian knows about this machine: docs, chunks, vectors and the file map. Rebuildable. | `<data folder>/knowledge.sqlite3` | "vector DB", "knowledge base" |
| **Recall** | Finding what the library and the memories hold, by meaning and keywords. | `recall()`, `--recall`, Lucy's `recall` tool | "search", "RAG" |
| **Hard memory** | Knowledge true by its source (manuals, apps, settings, LucyTop's docs, the machine baseline); never decays. | `hard = 1` | |
| **Soft memory** | Experience (file summaries, focuses, memories); decays with time unless used or pinned. | `hard = 0` | |
| **Memory** | A short masked note in plain words, with strength and history; the owner's or a voice's record, or an approved proposal. | `memories` (state.sqlite3), `remember`/`pin`/`forget` | "fact" (a memory is not the machine's current truth) |
| **Dreaming** | Memory upkeep in small steps while the owner and the machine are idle: coalesce, fragment, archive, cap. | `knowledge/dream.py`, `dream.state` | "background job" |
| **State of mind** | The graph of perceived things, episodes and memories, with each voice's activation over it. | `mind.sqlite3`, `--mind` | "knowledge graph" |
| **Working memory** | A voice's top active part of the state of mind, given in every turn. | `mind.working_set`, `mind()` | "context window" |
| **Voice** | One of the control plane's two inner speakers: **Lucy** (pane C) and **Luke** (pane CC). | `lucy`, `luke` | "agent" for this meaning |
| **Monologue** | The line-by-line notes the voices write: the shared monologue, and one **focus** per task per voice. | `note()`, `mind.monologue`, `focus.<voice>` | "log" |
| **Focus** | A voice's own monologue for one task, open until "done" or idle. | `note(text, task=…)` | |
| **Statement** | One thing said, with a narrative face and optionally the compact form `subject relation object {role: value}`. | `knowledge/grammar.py` | |
| **Fact / hypothesis** | A statement that may act (fact or confirmed, from the collector, an index of the machine or the owner) / one that may not (anything a voice, the model, a task or a document says). | `may_act`, `thought.hypotheses.*` | |
| **Stream of consciousness** | The readable timeline of notes, shares, dreaming and statements. Never a model summary. | `--thoughts`, `views/thoughts.md`, Control row Thoughts | |

## Open questions for the owner
1. Is **thing** the right word, or do you prefer entity, item, resource or object?
2. ~~Should **Home** be called **Dashboard**?~~ Answered: Home is the window, Dashboard the center pane.
3. **Reading** versus **sample**: the code still says `Samples`/`StoreSamples`. Rename the code to match?
4. Any words you already use in your head that are missing here?
5. **(23)** "Lucy" was avoided alone because of the separate Shiny app named Lucy. The operator is now Lucy (and the advisor Luke). Is the Shiny app clash a concern, or is it fine?
