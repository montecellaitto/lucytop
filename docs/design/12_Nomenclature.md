# LucyTop Nomenclature

**Status:** Approved by owner Dec 11 2026 (Screen, Logs); other sections draft · **Updated Dec 13 for `23_Direction_Decisions.md`** (rows marked **(23)**; the section "Added Dec 13" holds the new words). **Updated Dec 14 for plan 36:** the Screen rows describe the rebuilt layout (Home grid, Lucy Control console); the replaced panes keep their keys as aliases.
**Rule once approved:** code, docs, UI text and agent prompts use these words with these meanings. A word marked *avoid* is not used for that meaning.
**Owner:** correct anything. Your word wins, and the code and docs get renamed to match.
**Updated Dec 14 for 51 / 23:** Luke is "Luke · plans" and leads Lucy's work (was "the advisor"); a memory carries accessibility and confidence (was strength and maturity); the wake packet replaces the fixed turn context; the owner's forget erases; conversations form from meaning, time and people. New words are in "Added Dec 14 (doc 51)" below.

## Screen (owner-defined, Dec 11 2026)

> **Owner:** "home is opening view showing everything current lucytop has, a window is a rendering of the terminal window with all the tmux panels in it, the rail is a specific group of panels on the home screen, the lucy control panel is another window view that replaces the home dashboard for controlling lucytop with all its tmux panels … a pane is a group of panels so the rail is a pane"

Hierarchy: **Window → Pane → Tile or Section** (a tile on Home, a section in Lucy Control; inside a zoomed tile the older views still show **panels**).

| Term | Meaning | Today in code / UI | Avoid |
|---|---|---|---|
| **LucyTop** | The whole application. | `lucytop.py` | |
| **Window** | One rendering of the terminal window: all its tmux panes together. LucyTop has three: **Home** and **Lucy Control**, each with an **AI column** on the right, and the **Mind window**. | tmux windows `main:LucyTop`, `main:Control`, `main:Mind` | "page", "screen" |
| **Home** | The opening window: the **grid** of live tiles, Lazy Terminal under it, and the AI column (Lucy by default). F2. | `main:LucyTop`, `ui/home.py` | |
| **Grid** | Home's main pane: tiles read from the store. Enter zooms a tile, Esc returns, `p` pins a zoom; F6 returns to it. | `--home`, `@lucy_Home` | "Dashboard" (the old centre pane) |
| **Tile** | One live part of the grid (Compute, Network, Logs, Docker, Connections, Storage · Apps). F3 zooms Connections, F7 Logs. | `ui.home.tiles` | "widget", "card", "panel" |
| **Lucy Control** | The other window, for controlling LucyTop: the **console**, the **leaf pane** under it, and the AI column (Luke by default). F8. | `main:Control`, `ui/console.py` | "Control window", "settings window" |
| **Console** | Lucy Control's main pane: the section list and the selected section's rows, one key grammar, `⚠` before anything destructive. | `--console`, `@lucy_ctl_console` | |
| **Section** | One part of the console, by digit: 0 Decisions, 1 Running, 2 Activity, 3 AI, 4 Models·GPU, 5 Context, 6 Knowledge, 7 Settings, 8 Plans. | `ui/sections/*.py` | "tab", "pane" |
| **AI column** | The right-hand column of each window, showing one voice: Lucy (F4) or Luke (F9). Pressing a voice's key brings it into the current window's column; the other voice moves to the other window; nothing restarts. A click on the column's title swaps the voice. | `ui/column.py`, `@lucy_voice_home`, `@lucy_voice_control` | |
| **Mind window** | The third window (Track K, Dec 14): three live panes side by side, **Mind** (the state of mind, a Mermaid slice of the graph drawn in the terminal), **Thoughts** (the stream of thought) and **Bus** (the live event feed). F10, Knowledge's Mind window row, `--mind-window`. No AI column. | `main:Mind`, `ui/mindwindow.py` | "mind page", "bus viewer" |
| **Mind pane**, **Thoughts pane**, **Bus pane** | The Mind window's three panes, left to right. **Mind**: the active voice's working set (or `f`'s ego graph around one thing) as a Mermaid slice drawn by `leaf --inline` (leaf 1.29+, else the Markdown; a text adjacency list past `mind.graph_max_draw`), subgraphs Lucy, Luke, Shared, plus both working sets. **Thoughts**: the live stream of thought (as `--thoughts --follow`), `/` voice filter. **Bus**: one masked line per event (as `--bus tail`), `/` topic filter, Space pauses, Enter the event's full JSON. Keys: `z` zooms a pane, `c` closes it alone, `f` focuses the graph. All driven by bus events, no timers, no model calls. | keys `mind`, `thoughts`, `bus`; `ui.mind_window.*` | "bus viewer" (for the Bus pane alone) |
| **Pane** | One tmux pane: the grid, the console, the leaf, or a terminal (Lucy, Luke, Lazy). | `@lucy_<key>` | "view", "tab", "panel" |
| **Panel** | One titled box in the older views a zoomed tile opens (Connections, Logs, the explorer). | `ui.panels` | "widget", "card" |
| **Logs** | The tile (F7) whose zoom shows three panels: **Summary state**, **Live summary**, **Live stream**. | `lucy_system_log.py`, `lucy_log_summary.py` | "System Logs" |
| **Status line** | The bottom line: F-key tabs on the left; host, `⚖ n` (Decisions), tasks, the voices' states and `⏸ PAUSED` on the right. A click on `⚖` opens Decisions. | `plane/statusline.py`, `@lucy_status` | "status bar" for the right-hand part |

### Internal keys (never renamed)

The owner's live session finds its panes through these identifiers. The keys of the replaced panes stay as aliases (session options naming the new pane), so MCP tools and scripts that use them keep working; `read_pane` renders an old key's tile or section off-screen.

| Name | Internal key / identifier | Pane title (`@lucy_title`) | Upgraded on reattach from |
|---|---|---|---|
| Home (window) | tmux window `main:LucyTop` | | |
| Grid | key `Home` (`@lucy_Home`); aliases `T` (the Connections tile), `Rail` (the grid), `Logs` (the Logs tile) | `Home     F2` | the Dashboard pane (`Dashboard     F2`, `LucyTop     F2`), respawned in place; the Connections, Rail and Logs panes close |
| Lucy | key `C` (`@lucy_C`) | `claude.lucy.title` | `Claude Code     F4` (restarted once); otherwise never restarted |
| Lazy Terminal | key `B`, companions `feed`, `header` | `Lazy Terminal     F5` | never restarted while alive |
| Lucy Control (window) | tmux window `main:Control`, `--control` | | |
| Console | `console` (`@lucy_ctl_console`); aliases `settings` (section 7), `services` (1), `prompts` (5), `meta` (0) | `Lucy Control     F8` | the Settings pane, respawned in place; Services & Tasks, Context & Prompts and Command & Decisions close |
| Leaf pane | `leaf` (`@lucy_ctl_leaf`) | `leaf` | new |
| Mind window | tmux window `main:Mind`, `--mind-window` | | new (Track K) |
| Mind, Thoughts, Bus panes | `mind`, `thoughts`, `bus` (`@lucy_mind_<kind>`; MCP read_pane renders them off-screen) | `Mind · state of mind`, `Thoughts · stream`, `Bus · live events` | new (Track K) |
| Luke | key `CC` (`@lucy_ctl_claude`) | `Luke · plans` (plan 44 T4d; `Luke · advises` before, retitled in place) | `Lucy Claude · Control` (restarted as Luke: a new conversation) |
| Status line buttons | `quit` (asks ⚠, then detaches; fw3b B40), `Home`, `T`, `C`, `B`, `Rail` (F6 Grid), `Logs`, `Ctl` (shown "F8 Control"), `CC`, `help`, `P` (pause), `zoom`, `detach`; range `decisions` (`⚖`) | | |

## Assistants

| Term | Meaning | Avoid |
|---|---|---|
| **Lucy** **(23)** | The operator AI: **execution and control.** One conversation, shown in the AI column of both Home (default there) and Lucy Control; F4 shows it. Uses LucyTop's MCP tools freely; its native shell/file tools ask per call. Played by Claude Code by default ("Lucy Claude" is that pairing). | "the agent". *(Before Dec 13: avoid "Lucy" alone, the Shiny app; the owner now names the operator Lucy.)* |
| **Luke** **(23)** | The planning AI, titled "Luke · plans" (was "the advisor", "Luke · advises"): **planning, and leading Lucy's work** (23, Dec 14: in conversation with the owner the voices reach consensus; in the work Luke leads Lucy). Long conversations, research, questions. Holds Lucy's tools (owner ruling, plan 36: heavy ones ask, never a command); hands execution to Lucy over the bus (`plan.handoff`). Default in the AI column of Lucy Control; F9 shows it. Replaces Lucy Claude (Control) (`CC`), whose slot and session machinery it reuses. | "Control Claude", "Lucy Claude (Control)" |
| **Meta Prompter** | *(Folded into **Command & Decisions** in plan 20, then into the console's **Decisions** section in plan 36; the old name is gone.)* | "prompt manager" |
| **Draft** | A change Lucy proposed with `propose()` (kind prompt, setting or file), kept in `<data folder>/drafts/` until the commander applies or rejects it. Refused at apply if its target changed since (base hash). | "patch", "suggestion" |
| **leaf (in Control)** | The Markdown viewer/editor `leaf`. **(23)** In the rebuilt Lucy Control it is an **always-visible pane** under the section list showing the selected item live (`--watch`), editable in place; `w` opens the item in a new terminal window. Saves of settings, prompts and configs go through `lucy_settings`. **Built (plan 36):** the leaf pane, key `leaf`, follows the selected row; `e` edits there, `w` opens a new terminal window. | |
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
| **Decisions** | Lucy Control's first section: everything waiting on the owner (drafts, tool requests, model actions, commands for Lazy, rollbacks, shortcut promotions, optimizer proposals), each with a kind icon, a risk word and colour, and a state marker. Home's status line shows its count `⚖ n`. **Built (plan 20)** as the Command & Decisions pane; **plan 36** made it the console's section 0 (F8 opens on it while decisions wait; a click on `⚖` too). | "Inbox", "approvals queue" |
| **Action** | One record of something consequential: proposed → approved / rejected / expired → running → done / failed / unknown, tied to its exact arguments and re-checked before it runs. Decisions is its view. **Built (plan 20):** `plane/actions.py`. | "job" (a job is a collector function) |
| **Global pause** | F12, from any pane: stops the task queue, in-flight model calls, model loads and approved-but-unstarted actions. Shows `⏸ PAUSED`. **Built (plan 20):** F12, `--pause`, Lucy's `pause()`; model loads joined with Models·GPU (plan 34). | "kill switch" |
| **Task runner** | The process (`--collector run --scope tasks`) that runs background LLM **tasks** one at a time, with triggers, budgets and validated output. **Built (plan 20):** `plane/tasks.py`, supervised by the collector. | "agent", "daemon" |
| **Task** | One defined background LLM job (prompt, profile, trigger, tools, output, destination, budget), e.g. the log summary. | "job" |
| **Profile** | A named set in config picking provider, model, fallbacks, needed capabilities, timeout and caps for one use (e.g. `lazy_answer`). Shown in the AI section as a role row. | |
| **Provider** | A way to reach a model: `claude`, `ollama`, `openai-compatible` now; `codex`, `gemini`, `opencode` later as **plugins**. | "backend" |
| **Tool catalog** | The list in code of every tool LucyTop can hand a model, graded read / light / heavy / command, with the roles that may hold each. | |
| **Elevation** | A background call asking the owner for a tool beyond its grant; it appears as a ⚙ Decision. | "escalation" |
| **Handoff** | Luke passing a plan step to Lucy over the bus (`plan.handoff`); Lucy reports back with `plan.result`. | |
| **Model server** | A local server that hosts models (Ollama, LM Studio, llama.cpp, vLLM…), managed in the Models·GPU section. **Built (plan 34):** `models/` (one Ollama adapter, one OpenAI-compatible adapter whose abilities come from the server's replies), jobs `model_servers` and `model_list`, `--models status|list`; the console's Models·GPU section (plan 36) lists servers and models with their keys. | |
| **Live view** | A generated Markdown document (often with Mermaid) that LucyTop rewrites when its state changes, shown in the leaf pane. | |
| **Tile**, **Section** | See Screen above (built in plan 36). | |

## Added Dec 14 (Stage 4a delivered, plan 29)

| Term | Meaning | Today in code / UI | Avoid |
|---|---|---|---|
| **Librarian** | The background process that keeps the knowledge library: indexes, embeds, answers recall, dreams and runs the mind loop. The only process that loads the embedding model. | `knowledge/librarian.py`, collector scope `librarian`, Control row Librarian | "indexer daemon", "RAG server" |
| **Library** | What the librarian knows about this machine: docs, chunks, vectors and the file map. Rebuildable. | `<data folder>/knowledge.sqlite3` | "vector DB", "knowledge base" |
| **Recall** | Finding what the library and the memories hold, by meaning and keywords. | `recall()`, `--recall`, Lucy's `recall` tool | "search", "RAG" |
| **Hard memory** | Knowledge true by its source (manuals, apps, settings, LucyTop's docs, the machine baseline); never decays. | `hard = 1` | |
| **Soft memory** | Experience (file summaries, focuses, memories); its accessibility fades with time unless use helps or it's pinned (51; was "decays" in strength). | `hard = 0` | |
| **Memory** | A short masked note in plain words, with two numbers, accessibility and confidence (51; was strength and maturity), validity in time, lineage and history; the owner's or a voice's record, or an approved proposal. Remembered is not true. | `memories` (state.sqlite3), `remember`/`pin`/`forget` | "fact" (a memory is not the machine's current truth) |
| **Dreaming** | Memory upkeep in small steps while the owner and the machine are idle: coalesce, fragment, archive, cap. | `knowledge/dream.py`, `dream.state` | "background job" |
| **State of mind** | The graph of perceived things, episodes and memories, with each voice's activation over it. | `mind.sqlite3`, `--mind` | "knowledge graph" |
| **Working memory** | A voice's top active part of the state of mind; since 51 a voice wakes with the wake packet and grabs working memory with tools (was given in every turn). | `mind.working_set`, `mind()` | "context window" |
| **Voice** | One of the control plane's two inner speakers: **Lucy** (pane C) and **Luke** (pane CC). | `lucy`, `luke` | "agent" for this meaning |
| **Stream** (was Monologue) | The line-by-line notes each voice writes: one stream per voice (Lucy, Luke, the librarian) plus the owner's, all heard by all three; and one **focus** per task per voice. The old shared monologue was split into the voices' streams (Dec 14). | `note()`, `stream.<voice>`, `stream.owner`, `focus.<voice>` | "log", "monologue" |
| **Focus** | A voice's own monologue for one task, open until "done" or idle. | `note(text, task=…)` | |
| **Statement** | One thing said, with a narrative face and optionally the compact form `subject relation object {role: value}`. | `knowledge/grammar.py` | |
| **Fact / hypothesis** | A statement that may act (fact or confirmed, from the collector, an index of the machine or the owner) / one that may not (anything a voice, the model, a task or a document says). | `may_act`, `thought.hypotheses.*` | |
| **Stream of consciousness** | The readable timeline of notes, shares, dreaming and statements. Never a model summary. | `--thoughts`, `views/thoughts.md`, Control row Thoughts | |

## Added Dec 14 (fw3b, owner beta B39–B46)

One name per thing (B46). Where an older word still shows on screen, the word on the left wins.

| Term | Meaning | Not |
|---|---|---|
| **Lucy Control** | The F8 window. The status bar's button reads `F8 Control` (short for Lucy Control, never "Ctl"); its frame reads `Lucy Control     F8`. | "Ctl", "Control window", "Lucy Control → Decisions" |
| **Decisions** | Section 0 *of* Lucy Control, never a place of its own: "Lucy Control › Decisions". F8 opens on it while decisions wait. | "Inbox", "approvals" |
| **Quit** | `Q` anywhere, `q` at the top of Home, the status bar's Quit button: asks `⚠`, then **detaches** your terminal. LucyTop, Lucy, Luke and the collector keep running; `lucytop` comes back. A voice never sends it. | "close", "exit" (nothing stops) |
| **Back** | `Esc` (and `q` below the top): one level up; at the top of a view Home opened, back to the grid. | |
| **Hold** | `Space` in a view: the readings stop moving so you can read; `Space` again resumes. Not the pause. | "pause" (that is F12) |
| **Pause** | F12: background AI work waits. | "hold" |
| **Ask Lucy** | `?` in a view: types a question about what is selected into Lucy's input, without Enter. Help is `F1`. | "help" |
| **Search model** | The small model (about 90 MB) that lets search find things by meaning; downloaded only after your yes. | "MiniLM" on screen |
| **First-time setup** | LucyTop reading this Mac once so search works (`init.all` inside). | "init", "init.all" on screen |

## Added Dec 14 (doc 51, the mind's architecture)

| Term | Meaning | Avoid |
|---|---|---|
| **The Laws** | The Laws of LucyTop (48): the rules every voice follows, first in every prompt; a lower law never overrides a higher one. | "rules" for a lesser list |
| **Wake packet** | What a voice wakes with: the Laws, what woke it, "since your last turn", what waits on the owner, the pause state, and the nearest few items by meaning. It grabs or queries the rest with tools. Replaces the nine fixed context slots. | "context slots" |
| **Accessibility** | How easily an item comes to mind: rises with use that helped, spread over time, and fades. | "strength" |
| **Confidence** | How sure the mind is of an item: rises only with evidence or the owner's word, never with repetition. A derived item takes the lowest confidence of its sources. | "maturity" |
| **Validity** | When a fact held: from when it was true until something newer replaced it. Closed out, never overwritten. | |
| **Lineage** | What a summary or derived item was made from. | |
| **Forget** | The owner's erase: the item, its vectors and every derived item that cites it; journal, bus and stream entries keep a tombstone with no content; Stacks text leaves the tree and its git history. | "archive" for this meaning |
| **Conversation** | Lines grouped by meaning, nearness in time and who is in them. Splits easily; merges only on the owner's or Luke's word. Luke closes with `done:`/`open:` and sums up with `recap:`. | "thread table", "rounds" |
| **Surprise** | A departure from a stream's own prediction; it decides what reaches attention and what may wake a voice. Repeated surprises habituate. | |
| **Forecast** | A per-stream prediction with lead time (rhythm, trend). Replaces "anticipation". | "anticipation" |
| **Outcome** | The readings before and after an act; the owner's Decisions and corrections are its labels. | |
| **Habit** | A surprise answered well by the same act, again and again, approved once by the owner as a shortcut; it then runs without a voice, with the exact argv approved, and a step that can't be undone asks every time. | |
| **Getting-smarter score** | Prediction error, surprises handled without a voice, false wakes and accepted proposals, shown in Control. | |

## Open questions for the owner
1. Is **thing** the right word, or do you prefer entity, item, resource or object?
2. ~~Should **Home** be called **Dashboard**?~~ Answered: Home is the window, Dashboard the center pane.
3. **Reading** versus **sample**: the code still says `Samples`/`StoreSamples`. Rename the code to match?
4. Any words you already use in your head that are missing here?
5. **(23)** "Lucy" was avoided alone because of the separate Shiny app named Lucy. The operator is now Lucy (and the planner Luke, "Luke · plans"). Is the Shiny app clash a concern, or is it fine?
