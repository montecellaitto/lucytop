# LucyTop Nomenclature (DRAFT, needs owner correction)

**Status:** draft, written by Claude on Dec 11 2026 from the words already used in the code, docs and conversations.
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
| **Lucy Control** | The other window. It replaces Home's view and is for controlling LucyTop, with its own panes: Settings, Services & Tasks, and Context & Prompts. Reached with F8. | `main:Control`, `lucy_control.py` | "Control window", "settings window" |
| **Pane** | One tmux pane: a group of panels, or a terminal (Lucy Claude, Lazy). The Rail is a pane. | `@lucy_<key>` | "view", "tab", "panel" |
| **Panel** | One titled box inside a pane, for example "Compute & processes", built from jobs. | `ui.panels` | "widget", "card", "section" |
| **Rail** | The pane on Home holding a specific group of panels: Machine, Storage, Apps. | `ui.rail` | "sidebar" |
| **Dashboard** *(owner confirmed)* | Home's large center pane with the Compute, Docker, Users and Network panels. It was called "Home" before; F2 focuses it. | `ui.center`, `@lucy_Home` | "Home" for this pane |
| **Logs** | The pane (F7) holding three panels (owner, Dec 11): **Live stream** (the live macOS log feed, today titled "Live feed"), **Live summary** (rolling LLM summaries, today "Claude summaries"), **Summary state** (the current-state summary, today "Current state"). | `lucy_system_log.py`, `lucy_log_summary.py` | "System Logs" as the pane name |
| **Status bar** | The bottom line with key hints, including `Ctl`. | | |

## Assistants

| Term | Meaning | Avoid |
|---|---|---|
| **Lucy Claude** | The interactive Claude Code session in F4. It uses LucyTop's MCP tools. | "the agent", "Lucy" (Lucy alone is the separate Shiny app) |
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
2. Should **Home** be called **Dashboard**? CLAUDE.md uses both.
3. **Reading** versus **sample**: the code still says `Samples`/`StoreSamples`. Rename the code to match?
4. Any words you already use in your head that are missing here?
