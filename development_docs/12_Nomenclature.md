# LucyTop Nomenclature (DRAFT, needs owner correction)

**Status:** draft, written by Claude on Dec 11 2026 from the words already used in the code, docs and conversations.
**Rule once approved:** code, docs, UI text and agent prompts use these words with these meanings. A word marked *avoid* is not used for that meaning.
**Owner:** correct anything. Your word wins, and the code and docs get renamed to match.

## Screen

| Term | Meaning | Today in code / UI | Avoid |
|---|---|---|---|
| **LucyTop** | The whole application: the tmux layout, its panes and the plane behind them. | `lucytop.py` | "the app", "the dashboard" (when meaning the whole thing) |
| **Window** | A tmux window. There are two: **Main** (`main:LucyTop`) and **Control** (`main:Control`). | | "page", "screen" |
| **Pane** | One tmux pane in a window, reached by its F-key. Main has Home (F2), Connections (F3), Lucy Claude (F4), Lazy Terminal (F5), Rail (F6) and Logs (F7). Control (F8) holds three panes. | `@lucy_<key>` | "view", "tab" |
| **Home** | The center dashboard pane (F2). Shows the resources, docker, access and network panels. | `ui.center` | "overview", "main pane" |
| **Rail** | The narrow side dashboard pane (F6). Shows the machine, storage and apps panels. | `ui.rail` | "sidebar" |
| **Panel** | A titled box inside Home or Rail, for example "Compute & processes". It is built from one or more jobs. | `ui.panels` | "widget", "card", "section" |
| **Control** | The F8 window, LucyTop's master control pane. It has three panes: Settings, Services & Tasks, and Context & Prompts. | `lucy_control.py` | "settings window" |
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
