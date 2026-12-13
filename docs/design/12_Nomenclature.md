# LucyTop Nomenclature

**Status:** Approved by owner Dec 11 2026 (Screen, Logs); other sections draft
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
| Lucy Control (window) | tmux window `main:Control`, `--control`, `@lucy_ctl_<kind>`; MCP `read_pane` keys `settings`, `services`, `prompts`, `meta` (`@lucy_ctl_meta`) | `Settings     F8`, `Services & Tasks`, `Context & Prompts`, `Meta Prompter` (headings say "Lucy Control · …") | |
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
| **Lucy Claude** | The interactive Claude Code session in F4. It uses LucyTop's MCP tools. | "the agent", "Lucy" (Lucy alone is the separate Shiny app) |
| **Lucy Claude (Control)** | The second Claude Code session, in Lucy Control's right column: same MCP tools and `ALLOWED`, its own conversation (key `CC`) and standing orders (`lucy_control_claude.md`). It tunes settings, prompts and context by meta prompting (`meta_prompter.md`) and changes nothing itself: every change is a `propose()` draft. | "Lucy Claude" alone (that is F4), "Control Claude" |
| **Meta Prompter** | The pane under Context & Prompts. It lists Lucy's drafts, the prompts marked `meta: true` and the last decisions. `n` types a request into Lucy Claude (Control); `a` applies and `x` rejects a draft after a `⚠` confirmation; Enter shows its diff in leaf; `e` edits it. Nothing Lucy writes applies itself. | "prompt manager" |
| **Draft** | A change Lucy proposed with `propose()` (kind prompt, setting or file), kept in `<data folder>/drafts/` until the commander applies or rejects it. Refused at apply if its target changed since (base hash). | "patch", "suggestion" |
| **leaf (in Control)** | The Markdown viewer/editor `leaf`, run inside the Control pane itself (curses suspended, `q` returns): Enter views an item read-only (0400 copy), `e` or Ctrl-E edits it, each stable save goes through `lucy_settings`. It is not a split pane. | "leaf pane" |
| **Markdown prompt** | A prompt in `config/prompts/<name>.md` with optional front matter (`description`, `meta`); personal override in `<data folder>/prompts/<name>.md`. | "prompt YAML" |
| **Lazy Terminal / Lazy** | The AI shell in F5. Also runs standalone as the `lazy` CLI. | |
| **Stateless LLM call** | A sandboxed `claude -p` call with no tools and no session. Used by F7 summaries, Lazy, the classifier and `lazy_optimize`. | "Lucy Claude" for these |
| **LLM gateway** *(stage 3)* | The single router that every stateless LLM call will go through. | |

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
| **Pad** | A render surface for markdown and live Mermaid (notes, plans, decision trees, relationships). Shown in a tmux pane and in a browser. |
| **Recipe / memory** | A reusable procedure or learned fact, proposed by the optimizer and approved by you. |
| **Device job** | The planned job for USB, Thunderbolt, displays, Bluetooth and audio, plus instant refresh on plug-in. |

## Open questions for the owner
1. Is **thing** the right word, or do you prefer entity, item, resource or object?
2. ~~Should **Home** be called **Dashboard**?~~ Answered: Home is the window, Dashboard the center pane.
3. **Reading** versus **sample**: the code still says `Samples`/`StoreSamples`. Rename the code to match?
4. Any words you already use in your head that are missing here?
