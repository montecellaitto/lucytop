# LucyTop user guide (beta)

This guide is for people who use LucyTop: the owner of the machine and future users. It explains what LucyTop
does, how to install it, how to find your way around, and how to do everyday things with it. It does not explain
how LucyTop is built; for that, see `docs/design/` and `CLAUDE.md`.

The guide describes the LucyTop beta as merged into `main`.

## Contents

The whole guide is one file, [LucyTop_Guide.md](LucyTop_Guide.md):

- [1. Introduction](LucyTop_Guide.md#1-introduction)
- [2. Install and first start](LucyTop_Guide.md#2-install-and-first-start)
- [3. Tour](LucyTop_Guide.md#3-tour)
- [4. Keys](LucyTop_Guide.md#4-keys)
- [5. Lazy Terminal](LucyTop_Guide.md#5-lazy-terminal)
- [6. Everyday tasks](LucyTop_Guide.md#6-everyday-tasks)
- [7. AI and models](LucyTop_Guide.md#7-ai-and-models)
- [8. Knowledge, memory and mind](LucyTop_Guide.md#8-knowledge-memory-and-mind)
- [9. Safety and privacy](LucyTop_Guide.md#9-safety-and-privacy)
- [10. Settings reference](LucyTop_Guide.md#10-settings-reference)
- [11. CLI reference](LucyTop_Guide.md#11-cli-reference)
- [12. Troubleshooting and FAQ](LucyTop_Guide.md#12-troubleshooting-and-faq)
- [13. MCP and connections](LucyTop_Guide.md#13-mcp-and-connections)
- [14. Keyboard, mouse and other apps](LucyTop_Guide.md#14-keyboard-mouse-and-other-apps)
- [15. Examples](LucyTop_Guide.md#15-examples)
- [Glossary](LucyTop_Guide.md#glossary)

## Where to start

- New to LucyTop: read the [Introduction](LucyTop_Guide.md#1-introduction), then [Install and first start](LucyTop_Guide.md#2-install-and-first-start),
  then take the [Tour](LucyTop_Guide.md#3-tour).
- Using Lazy as your shell: read [Lazy Terminal](LucyTop_Guide.md#5-lazy-terminal).
- Already running it: keep [Keys](LucyTop_Guide.md#4-keys) and [Everyday tasks](LucyTop_Guide.md#6-everyday-tasks) close.
- Worried about what it can see or do: read [Safety and privacy](LucyTop_Guide.md#9-safety-and-privacy).

## Conventions in this guide

- `F8 → 0` means: press F8 (Lucy Control), then the digit 0 (the Decisions section).
- `<data folder>` is where LucyTop keeps its data. On macOS that is `~/Library/Application Support/LucyTop/Lazy`.
- Commands are shown as `python3 lucytop.py …`. After installing, the `lucytop` command in `~/.local/bin` does the
  same thing (`lucytop --pause status`, for example).
- ⚠ marks a question LucyTop asks before it does something you can't easily undo. Only `y` answers yes; any other
  key cancels.

## Capability index

Each capability → where its worked example is.

| Area | Capability | Example in |
|---|---|---|
| Dashboard | Home grid, tiles, move, zoom, pin, hold | 3. Tour: [The grid and its tiles](LucyTop_Guide.md#the-grid-and-its-tiles); Examples [§1](LucyTop_Guide.md#1-whats-eating-my-cpu) |
| Dashboard | Compute tile and process tables | 6. Everyday tasks: [Check what's using the CPU](LucyTop_Guide.md#check-whats-using-the-cpu); Examples [§1](LucyTop_Guide.md#1-whats-eating-my-cpu) |
| Dashboard | Network, Docker, Storage · Apps tiles and their detail views | 3. Tour: [The grid and its tiles](LucyTop_Guide.md#the-grid-and-its-tiles) |
| Dashboard | Logs tile and Logs view (F7), log summaries | 3. Tour: [The Logs view (F7)](LucyTop_Guide.md#the-logs-view-f7) |
| Dashboard | Connections view (F3), sensors, actions | 13. MCP and connections: [The Connections view](LucyTop_Guide.md#the-connections-view-f3-1); Examples [§2](LucyTop_Guide.md#2-whos-using-my-camera), [§3](LucyTop_Guide.md#3-find-and-free-port-5432) |
| Dashboard | Inspector (`/`, `--inspect`) | 3. Tour: [The Inspector](LucyTop_Guide.md#the-inspector-); 6. Everyday tasks: [Check what's using a port](LucyTop_Guide.md#check-whats-using-a-port) |
| Dashboard | Status line marks (⚖, tasks, voices, ⏸) | 3. Tour: [The status line](LucyTop_Guide.md#the-status-line) |
| Dashboard | F1 help | 3. Tour: [F1 help](LucyTop_Guide.md#f1-help) |
| Lazy | shell, questions, `??` drafts, Review, Reply mode, checks | 5. Lazy Terminal: [Three ways to use it](LucyTop_Guide.md#three-ways-to-use-it), [How Lazy works on a request](LucyTop_Guide.md#how-lazy-works-on-a-request); Examples [§4](LucyTop_Guide.md#4-write-me-a-command-to-find-big-files-lazy) |
| Lazy | the router's rules, `lazy route`, the classifier, overrides | 5. Lazy Terminal: [How Lazy decides what a line is](LucyTop_Guide.md#how-lazy-decides-what-a-line-is) |
| Lazy | standalone `lazy`, `lazy doctor` | 5. Lazy Terminal: [Lazy on its own](LucyTop_Guide.md#lazy-on-its-own-lazy) |
| Lazy | sysadmin work with `sudo` (yours to use; Lazy drafts, you elevate) | Lazy Terminal: [Sysadmin work and sudo](LucyTop_Guide.md#sysadmin-work-and-sudo) |
| Lazy | what Lazy sees, dashboard selection | 5. Lazy Terminal: [What Lazy sees](LucyTop_Guide.md#what-lazy-sees), [Using your dashboard selection](LucyTop_Guide.md#using-your-dashboard-selection) |
| Lazy | keys, in-shell commands, catalog, timings, comment | 5. Lazy Terminal: [Keys](LucyTop_Guide.md#keys), [Commands inside Lazy](LucyTop_Guide.md#commands-inside-lazy) |
| Lazy | activity feed, conversations, Lucy's `lazy_request` | 5. Lazy Terminal: [The activity feed](LucyTop_Guide.md#the-activity-feed), [Conversations](LucyTop_Guide.md#conversations), [Lucy can hand Lazy a request](LucyTop_Guide.md#lucy-can-hand-lazy-a-request) |
| Lazy | a whole session, start to finish | 5. Lazy Terminal: [A worked session](LucyTop_Guide.md#a-worked-session) |
| Lazy | `remember`, `forget` | 5. Lazy Terminal: [Memories](LucyTop_Guide.md#memories); 8. Knowledge, memory and mind: [Memories](LucyTop_Guide.md#memories-1); Examples [§5](LucyTop_Guide.md#5-remember-that-the-staging-db-is-on-port-6543-then-recall-it) |
| Lazy | optimizer (`lazy optimize`) | 5. Lazy Terminal: [The optimizer](LucyTop_Guide.md#the-optimizer) |
| Lucy & Luke | every MCP tool | 13. MCP and connections: [Every tool](LucyTop_Guide.md#every-tool) |
| Lucy & Luke | AI column swap (F4, F9, title click) | 3. Tour: [The AI column](LucyTop_Guide.md#the-ai-column-lucy-f4-and-luke-f9) |
| Keyboard & mouse | your mouse in LucyTop (click, double-click, wheel, title swap) | 14. Keyboard, mouse and other apps: [Your keyboard and mouse in LucyTop](LucyTop_Guide.md#your-keyboard-and-mouse-in-lucytop) |
| Keyboard & mouse | Lucy pressing keys and clicking in LucyTop, and what's refused | 14. Keyboard, mouse and other apps: [Lucy's keyboard and mouse](LucyTop_Guide.md#lucys-keyboard-and-mouse-driving-lucytop-for-you) |
| Other apps | what LucyTop does and never does with other apps; permissions never asked | 14. Keyboard, mouse and other apps: [What LucyTop does with other apps](LucyTop_Guide.md#what-lucytop-does-with-other-apps), [What LucyTop never does](LucyTop_Guide.md#what-lucytop-never-does-in-the-beta) |
| Other apps | opening and scripting apps from Lazy, and Lucy through Claude Code's shell | 14. Keyboard, mouse and other apps: [From Lazy](LucyTop_Guide.md#from-lazy), [Lucy through Claude Code's shell](LucyTop_Guide.md#lucy-through-claude-codes-shell) |
| Lucy & Luke | ask Lucy about the machine | 6. Everyday tasks: [Ask Lucy about the machine](LucyTop_Guide.md#ask-lucy-about-the-machine) |
| Lucy & Luke | plans and handoff | 6. Everyday tasks: [Hand a plan from Luke to Lucy](LucyTop_Guide.md#hand-a-plan-from-luke-to-lucy); Examples [§6](LucyTop_Guide.md#6-luke-plans-clean-up-docker-images-lucy-carries-it-out) |
| Control | 0 Decisions: approve, reject, edit, ask | 3. Tour: [0 Decisions](LucyTop_Guide.md#0--decisions); 6. Everyday tasks: [Approve or reject](LucyTop_Guide.md#approve-or-reject-decisions) |
| Control | 1 Running: tasks, task runner, pause, store prune/compact, install, Claude Code access | 3. Tour: [1 Running](LucyTop_Guide.md#1--running) |
| Control | 2 Activity (journal) | 3. Tour: [2 Activity](LucyTop_Guide.md#2--activity); 9. Safety and privacy: [The journal](LucyTop_Guide.md#the-journal-your-audit-trail) |
| Control | 3 AI: profiles, providers, preview, model change | 7. AI and models: [Profiles and tiers](LucyTop_Guide.md#profiles-and-tiers), [Context recipes](LucyTop_Guide.md#context-recipes-and-preview) |
| Control | 4 Models·GPU | 7. AI and models: [Local models](LucyTop_Guide.md#local-models); Examples [§8](LucyTop_Guide.md#8-loading-a-local-model-then-pulling-a-new-one) |
| Control | 5 Context: diff, versions, restore | 6. Everyday tasks: [Change a setting or prompt](LucyTop_Guide.md#change-a-setting-or-prompt-and-restore-a-version); Examples [§11](LucyTop_Guide.md#11-changing-a-setting-seeing-the-diff-restoring-the-previous-version) |
| Control | 6 Knowledge: librarian, indexers, Initialize, Mind, Thoughts, Norms, Memories, spaces | 3. Tour: [6 Knowledge](LucyTop_Guide.md#6--knowledge); [8. Knowledge, memory and mind](LucyTop_Guide.md#8-knowledge-memory-and-mind) |
| Mind window | F10: voices' now, Attention, Thinking, Happening; the graph (m), steering (f + - C W S), the group chat (>), confidence; `--mind-window` | Tour: [The Mind window (F10)](LucyTop_Guide.md#the-mind-window-f10); Examples [§9](LucyTop_Guide.md#9-reading-the-stream-of-thought-and-the-mind-graph) |
| Control | 6 Knowledge: New automatic memories (`p` pin, `F` forget) and Self-modification rows (`o`, `r`, `c`) | 3. Tour: [6 Knowledge](LucyTop_Guide.md#6--knowledge); 8. Knowledge, memory and mind: [Automatic memories](LucyTop_Guide.md#automatic-memories), [Guarded self-modification](LucyTop_Guide.md#guarded-self-modification) |
| Control | 7 Settings (`=`, `e`, `u`) | 10. Settings reference: [How to edit](LucyTop_Guide.md#how-to-edit); Examples [§11](LucyTop_Guide.md#11-changing-a-setting-seeing-the-diff-restoring-the-previous-version) |
| Control | 8 Plans | 3. Tour: [8 Plans](LucyTop_Guide.md#8--plans); Examples [§6](LucyTop_Guide.md#6-luke-plans-clean-up-docker-images-lucy-carries-it-out) |
| Control | remapping keys | 4. Keys: [Example: remap a key](LucyTop_Guide.md#example-remap-a-key) |
| Plane | collector service on/off/status | 11. CLI reference: [Collector and service](LucyTop_Guide.md#collector-and-service) |
| Plane | snapshot, inspect, changes, history, metrics | 11. CLI reference: [Reading the machine](LucyTop_Guide.md#reading-the-machine) |
| Plane | summary show/build/validate/rollback | 11. CLI reference: [The state summary](LucyTop_Guide.md#the-state-summary) |
| Plane | journal and bus CLI | [11. CLI reference](LucyTop_Guide.md#11-cli-reference); 13. MCP and connections: [The event bus and journal](LucyTop_Guide.md#the-event-bus-and-journal-for-integrators) |
| Plane | the beta soak: `--audit`, `--tokens`, the freeze log (`ui.freeze_ms`) | 1. Introduction: [The beta soak](LucyTop_Guide.md#the-beta-soak-a-daily-audit-and-the-cost-per-day); [11. CLI reference](LucyTop_Guide.md#11-cli-reference) |
| Plane | pause (F12, `--pause`) | 6. Everyday tasks: [Pause everything](LucyTop_Guide.md#pause-everything); Examples [§10](LucyTop_Guide.md#10-pausing-everything-during-a-meeting) |
| AI | every task in tasks.yaml | 7. AI and models: [Background tasks](LucyTop_Guide.md#background-tasks) |
| AI | novelty gate | 7. AI and models: [The novelty gate](LucyTop_Guide.md#the-novelty-gate-and-token-use) |
| AI | providers, fallbacks, billing | 7. AI and models: [Providers](LucyTop_Guide.md#providers), [Billing safety](LucyTop_Guide.md#billing-safety-never-silently-metered) |
| AI | context recipes and preview | 7. AI and models: [Context recipes and preview](LucyTop_Guide.md#context-recipes-and-preview) |
| Knowledge | recall | 6. Everyday tasks: [Search knowledge](LucyTop_Guide.md#search-knowledge); 8. Knowledge, memory and mind: [Recall](LucyTop_Guide.md#recall) |
| Knowledge | indexers, `--knowledge status/reindex` | 8. Knowledge, memory and mind: [The library and the librarian](LucyTop_Guide.md#the-library-and-the-librarian) |
| Knowledge | memories: remember, pin, forget, asks, consolidate, fragment | 8. Knowledge, memory and mind: [Memories](LucyTop_Guide.md#memories-1) |
| Knowledge | automatic memories (small or highly unique, no daily cap by default, F12 holds them, `memory.auto.enabled`) | 8. Knowledge, memory and mind: [Automatic memories](LucyTop_Guide.md#automatic-memories) |
| Knowledge | dreaming | 8. Knowledge, memory and mind: [Dreaming](LucyTop_Guide.md#dreaming) |
| Knowledge | mind show/graph/export | 8. Knowledge, memory and mind: [The state of mind](LucyTop_Guide.md#the-state-of-mind-and-working-memory); Examples [§9](LucyTop_Guide.md#9-reading-the-stream-of-thought-and-the-mind-graph) |
| Knowledge | thoughts, monologues, notes | 8. Knowledge, memory and mind: [Monologues](LucyTop_Guide.md#monologues), [The stream of consciousness](LucyTop_Guide.md#the-stream-of-consciousness) |
| Knowledge | grammar, facts and hypotheses, narrators | 8. Knowledge, memory and mind: [The grammar of thought](LucyTop_Guide.md#the-grammar-of-thought) |
| Knowledge | norms, anticipation, reflection, hypothesis testing, snapshots | 8. Knowledge, memory and mind: [Norms](LucyTop_Guide.md#norms); Anticipation, jumps, ideas and reflection |
| Knowledge | embedding spaces and routes | 7. AI and models: [Embedding spaces](LucyTop_Guide.md#embedding-spaces-fast-and-long) |
| Knowledge | initialization recipes and consent | 2. Install and first start: [First start](LucyTop_Guide.md#first-start); Examples [§13](LucyTop_Guide.md#13-first-start-the-init-recipes-and-the-consent-decision) |
| Knowledge | guarded self-modification: trials, paired probes, automatic rollback, `--selfmod` status/versions/revert/checkpoint/restore/freeze/unfreeze | 8. Knowledge, memory and mind: [Guarded self-modification](LucyTop_Guide.md#guarded-self-modification); 11. CLI reference: [Knowledge and mind](LucyTop_Guide.md#knowledge-and-mind) |
| Models | discover, list, load/unload, options, pull/remove, start/stop, GPU and memory | 7. AI and models: [Local models](LucyTop_Guide.md#local-models); Examples [§8](LucyTop_Guide.md#8-loading-a-local-model-then-pulling-a-new-one) |
| Chains | every step type and condition operator | 7. AI and models: [Tool chains and shortcuts](LucyTop_Guide.md#tool-chains-and-shortcuts); Examples [§7](LucyTop_Guide.md#7-a-shortcut-if-disk-free-is-low-list-the-biggest-folders), [§14](LucyTop_Guide.md#14-a-tool-chain-with-like-in-not-and-a-grammar-operator) |
| Install | install, `--check`, upgrade, uninstall/purge, older layout | [2. Install and first start](LucyTop_Guide.md#2-install-and-first-start) |
| Connections | Claude Code access (`lucytop-plane`) | 13. MCP and connections: [Connecting Claude Code](LucyTop_Guide.md#connecting-claude-code-to-lucytop); Examples [§12](LucyTop_Guide.md#12-using-lucytop-plane-from-another-claude-code-session) |
