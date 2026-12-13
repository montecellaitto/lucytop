# LucyTop brainstorm and decision log

> **Dec 13:** later decisions are in `23_Direction_Decisions.md`. Q1 (governed spine vs collection plane) is closed there: one action lifecycle behind Decisions plus the F12 pause; Q4 (provider order) and Q5 (Linux) are answered; "look exactly like the old LucyTop" is superseded (nothing is fixed because it exists).

**Started:** December 11, 2026 · **Status:** living document, updated every session.
**Builds on:** [01 Current state](01_LucyTop_Current_State.md) · [02 Paths](02_Paths_to_End_State.md) · [03 Open questions](03_Open_Questions_for_TRD.md) · [04 Discussion guide](04_Brainstorm_Discussion_Guide.md) · [PRD](Universal_Meta_Controller_PRD.md)

How this file works:
- **Where we are:** what's true in the code now. Refresh it when that changes.
- **Decisions:** only what the owner has decided, each with its reason.
- **Open questions:** in priority order. Strike them through when they're decided.
- **Ideas:** go wide here. Mark the promising ones ★ and the ones to drop ✗.
- **Parking lot:** good ideas that are out of scope for now.

---

## 1. Where we are (main at `d115621`)

| Area | State |
|---|---|
| Layout | F2 dashboard · F3 Connections · F4 Lucy Claude · F5 Lazy Terminal (banner + feed) · F6 rail · F7 System Logs |
| Config | All settings and prompts live in `config/`: `lucytop.yaml`, `data/*.yaml`, `prompts/*.yaml`, `lucy_runbook.md`. Security boundaries stay in code. |
| Lucy Claude (F4) | Executive officer to the user as commander. Resumes its conversation across restarts. MCP tools let it look (snapshot, report, inspect, read panes) and operate the dashboard by keyboard and click. It can also delegate to Lazy and keep its operating book. |
| Approval today | Moving around the dashboard needs no approval. These ask the user every time: answering a y/n (stop or kill a process, Wi-Fi, VPN, Tailscale), handing work to Lazy, running tests. Quit is never allowed. |
| Lazy Terminal (F5) | A real zsh. Lines are routed locally: run, ask, write a command, or unsure. Lazy drafts commands and the user runs them with Enter. Context survives timeouts and restarts. Also available standalone as `lazy`. |
| Recipes | Two seeds. Lazy's `optimize` clusters past requests into reviewable guidance; Lucy Claude's operating book holds tool recipes it adds to as it learns. |
| Not built (PRD core) | A recorded action → approval → dispatch → event loop owned by LucyTop. Commands still run in the user's shell or in Claude's own Bash. Nothing is replayable or governed end to end. |

### Since the Dec 10 docs
- Doc 02's Phase 0 "merge the YAML branch" is done.
- Doc 03 A5 (whether dashboard tools are pre-allowed) is answered in practice. Navigation is pre-allowed, and any machine change goes through a confirmation the user approves. **Needs recording as a decision.**
- Doc 03 A4 is partly answered: one LucyTop-aware agent (Lucy Claude) replaces the two Claude panes.
- Doc 03 C4 has started: the operating book is a first recipe store.

---

## 2. The central tension

Doc 02 recommended **evolving in place around a "governed command" spine**: LucyTop records each proposed action, the user approves the exact argv, and LucyTop launches and logs it. It rejected **"agent-host first"** (the Claude conversation as the runtime).

Recent direction (Lucy Claude as the executive officer acting for LucyTop) leans toward agent-host. These can be combined: Lucy Claude proposes and a LucyTop-owned spine approves and runs. But the order and emphasis are an open decision. See Q1.

---

## 2a. Owner direction (session 1, in the owner's words)

> "it needs to be more unified in its architecture and have a working state. the Lucy claude needs to know about the state of the application and all the feeds going into it and need to have a growing source of experience so that claude doesnt automatically start everything by running every command possible to get the information it needs"

> "there is a python package that can query the OS in a standardized manner"

Reference: the owner's ChatGPT conversation that produced the PRD (`~/Downloads/Universal_Meta_Controller_Chat_Transcript.md`; share link https://chatgpt.com/share/6b1c646c-b1d4-83e8-b5bd-c7a2f1a21861). The owner's own words there (message 11): "the state must be kept and perhaps have a vector database for rag as well as having states of the computer that don't change often so that the llm doesn't have to execute a bunch of commands to gain the context of where it was at".

What that conversation proposed (assistant's ideas, not yet decisions):
- **Five kinds of memory, kept by the application, not the LLM:** system knowledge (static), system state (current), history (changes), semantic memory (what things are, past diagnoses), and conversation as a separate fifth. Losing a conversation loses none of the other four.
- **Refresh by how fast things change:** hardware on change, OS on boot, apps daily, listeners every 10–30 s, CPU every 1–2 s while watched. Policies are configurable. Invalidation is event-driven where possible.
- **Every observation carries provenance:** entity, source, `collected_at`, `expires_after`, state version, verified or not.
- **SQLite as the store:** SQL for exact state ("who owns port 8080"), FTS5 for names and errors, optional vector search for "similar past problems", and recursive CTEs for process lineage. No separate DB server. Never embed live metrics.
- **Stable identities:** a process is host + boot + PID + start time, not just a PID.
- **Investigations as objects:** observations, hypotheses, ruled out, pending and evidence, which survive restarts and model switches.
- **Context assembly:** the application prepares a context package (relevant state, changes since the LLM last looked, past findings) before the LLM starts, instead of the LLM discovering from scratch. Plus `context preview` and per-call context budgets.
- **State versions and diffs:** "what changed since yesterday" and "what was different before it broke".
- **Collectors:** psutil as the live collector (CPU, memory, processes, sockets); osquery as an optional SQL layer for inspection and relationships (listeners → processes → users, launchd, apps); native commands where they're richer (launchctl, unified log). osquery observes but doesn't manage.
- **Principles:** shared state (no pane collects the same thing twice), lazy loading, data provenance shown in the UI, privilege separation, and keeping the implementation light.
- **Suggested order:** system model → collection engine → persistent memory → query engine → UI → context engine → LLM → semantic memory → investigations. "The intelligence should accumulate within your application, not within the LLM's conversation."

On this Mac: `psutil` 7.2.2 is installed in the venv but LucyTop doesn't use it; osquery isn't installed.

Owner, Dec 11 (the why): "the way you work is you take a basic command to get all the context you need you run dozens of commands write scripts execute and complie results ect like to move a directory you take 20 secods to figure everything out which is fine because you dont know the computer you are on ... we can shorten this by have that avaiable already and the current state of the computer details the hisotry giving context so you dont have to build it"
- **Success test (proposed):** an ordinary request, such as moving a directory, starts with the orientation already done. The answer comes in seconds with few or no discovery commands. "Discovery commands per request" is the measure.

Owner, Dec 11 (scope): "i would have lucy claude be the base but not everything you do is going to be on this conputer or for this computer so its not always applicable lucyclaude is a universal control plane AI interface but LucyTop is the universal control plane so the architecture is critical and must lay over whatever computer it is installed on"
- **LucyTop** is the control plane. It must lay over whatever computer it's installed on.
- **Lucy Claude** is the base AI interface to that control plane.
- **Machine context is used only when it's relevant.** Some work isn't on or about this computer.
- **Code finding:** only `lucy_connections.sensors_probe` branches by platform. About 14 files call macOS tools directly (launchctl, scutil, networksetup, system_profiler, ioreg, vm_stat, pmset, Swift helpers). Laying over any host needs a platform layer underneath the store; psutil covers the common part on macOS, Linux and Windows.

Owner, Dec 11: "its could be coding a project or application and this machine just the machine its being done on"
- **One host is enough.** No multi-host state is needed now, but nothing should rule it out later.
- **During project work, the machine is the workbench.** Lucy Claude needs a short "where you're working" view: installed toolchains and runtimes, ports in use, Docker state, disk space, and what's running. It doesn't need the full machine state.

Approaches laid out Dec 11 (awaiting the owner's pick):
- **A. Shared state service** (recommended):
  - One LucyTop collector process, with platform adapters underneath (psutil for the common part, OS-specific adapters for the rest).
  - It writes a single SQLite store with ages and history.
  - The panes, Lazy and Lucy Claude only read it. Lucy Claude gets a briefing at startup and pulls more through MCP.
- **B. Write-through cache:**
  - Each pane keeps its own collectors but also writes what it collects into the shared store, and Lucy Claude reads the store first.
  - Least disruption, but collection is still duplicated, nobody owns freshness, and the platform layer is deferred.
- **C. Briefing only:**
  - A periodic machine brief (an expanded `Machine.md` plus recent changes) is injected into Lucy Claude.
  - Cheapest and fastest payoff, but it isn't unified and doesn't make LucyTop the control plane.

Owner, Dec 11: "its could be a remote connection"
- **Multiple hosts are in scope after all.** The store keys every reading by host from the start. "This machine" is just the default host.
- **Code finding:** LucyTop has no remote support today. SSH appears only in Lazy's secret redaction and in `lazy_machine`'s list of config files.
- **Proposed remote method (my call, pending the owner):** agentless first. The local LucyTop sends a small stdlib-only Python probe over the user's existing SSH (no install, no psutil required on the remote) and stores the result under that host. Because LucyTop is meant to lay over any computer, installing it on the remote later should also be possible, with the local one reading that host's store.
- **Effect on the approaches:** A absorbs remotes naturally. B can't, because panes only collect locally. C could brief per host but still isn't unified.

Owner, Dec 11 (picked option A, the "collection plane"; collector always on as a light background service that can be turned off; design 08 drafted but NOT approved): "we need a robust context that is just not the streams of data this includes inputs that were manually done in LucyTop or lazy terminal an the responses from LucyClaude and all the other contexts... additionally there needs to be a repo of skills and recipies and ways to identify situations and shortcuts like in lazy terminal figuringing out if its a command or looking for a command and we need contexts and prompts for lazy terminal that exisit outside a conversation since they are not in a specific session"
- **Activity context.** What the user did by hand (dashboard actions, Lazy commands and their output) and what Lucy Claude answered sit beside the machine data streams.
- **A repo of skills, recipes, situation recognisers and shortcuts.** Lazy's router (`lazy_route.yaml`: command, request or "write me a command") is the model.
- **Lazy's standing context and prompts live outside any conversation.**
- **What already exists:**
  - Lazy's prompt already takes `activity_log`, `reviewed_guidance`, `machine_reference`, `terminal_results` and `conversation`. These are built per call, from per-slot files and `catalog.sqlite3`.
  - The router vocabulary lives in `config/data/lazy_route.yaml`.
  - Lucy Claude's replies exist only in Claude Code's transcript `.jsonl` files.
  - Dashboard actions aren't recorded anywhere.

Owner, Dec 11: situations are "learned overtime... potentially cause and effect \"memories\" that can be grabbed by a RAG capablity"
- **Proposed memory record:**
  - situation (state signals plus what was asked or done);
  - action;
  - effect (what changed afterwards, verified from state changes);
  - host;
  - times seen and times it worked;
  - maturity (unverified → repeated → established);
  - links back to journal entries.
- **Sources:**
  - the activity journal and state `changes` (for example, "after wake, DNS failed → restarted X → resolved");
  - Lazy and Lucy Claude propose a memory when an episode ends;
  - the user can state one directly.
- **Retrieval:** hybrid. Structured matching on current state signals, plus SQLite FTS5 (available: sqlite 3.55), with embeddings as an optional plug-in.
  - Recon: numpy and onnxruntime are present; sqlite-vec and sentence-transformers are not; Ollama is installed but its server isn't running.
- **Promotion:** an established memory becomes a recipe or shortcut that runs on the known path without the LLM, the same way Lazy's router works.

Owner, Dec 11 (decision): memories are recorded "automatic with explict as an option and the memories decay over time while others are reinforced"
- **Proposed mechanics:**
  - Each memory has a strength that decays with a configured half-life.
  - Reuse, success and user confirmation reinforce it. Failure or contradiction weakens it.
  - Explicit (user-stated or pinned) memories decay much more slowly or not at all.
  - Memories that fall below a threshold are archived, not deleted, so history is kept.
  - Retrieval ranks by relevance × strength × recency.
  - Only established and strong memories become no-LLM shortcuts.
  - All rates and thresholds live in config.

Owner, Dec 11 (Lazy's standing context): "there are permanent prompts, permanent context mds and a comprehesive state summary that has all the basic information of the computer the file system and what it was recently doing this summary is dynamic but usually updates when needed but pretty comprehensive... its the information a user would know about their computer if they were a very skilled developer or technician ... this format and what is kept should be pretty standard and machine readable but executed by a script that is built and tweeked by a prompt over time. it should not be intensive but adapt to balance information imideately needed vs length and optimized for speed"
- **Three layers:**
  - permanent prompts (`config/prompts`, which exist);
  - permanent context Markdown files (partly exist: the runbook, CLAUDE.md);
  - a dynamic state summary.
- **Finding:** today's summary, `Machine.md`, is 910 KB (about 225K tokens). It's comprehensive but unprioritised, so it's far too long to load.
- **Precedent:** `lazy_optimize.py` with `optimize_recipe.yaml` already has a prompt turning examples into reviewable guidance.
- **Proposal:**
  - The summary has a standard schema with a small core that is always loaded (about 1–2K tokens) and deeper sections fetched on demand.
  - It's built from the store, with no re-collection, and refreshed on state-change events.
  - A tuning prompt reviews usage (sections asked for beyond the core, sections never used, discovery commands still run) and adjusts a declarative spec (sections, sources, limits, priority) that the script interprets.

Owner, Dec 11 (after plan 09 was written): "the front dashboards and panes are the computer contoller, there needs to be another dashboard with its own panes that allows me to control the LucyTop like the configs, the data and setting and the LLMS and how they are all wired together"
- **Two dashboards.** The existing window, `main:LucyTop`, is the computer controller. A new second window is the LucyTop controller: the PRD's "meta-controller".
- **Proposed panes for the new window:**
  - **Settings:** the config tree with descriptions, defaults vs. overrides, and validated edits.
  - **AI wiring:** roles → profiles → providers and models, plus availability, capabilities, usage and fallbacks.
  - **Data and knowledge:** store tables and sizes, retention, journal, memories (pin, forget), recipes, summary-spec versions (rollback), context docs.
  - **Services and tasks:** collector status, jobs and cadence, demand, the task queue, budgets.
- **Proposed keys:** F8 toggles the window, F2 returns. Both are free today; F2–F7 are taken.
- **Open:** where edits are written. The repo `config/` files directly, or a personal overrides layer in the data folder.

Further points from the full transcript (still the assistant's ideas there, not decisions):
- **Define each capability once.** A single registry would produce the CLI command, the TUI action, the LLM tool and the permission rule. LucyTop has three separate lists today: Lucy Claude's MCP tools, Lazy's `CHECKS`, and the dashboard keys.
- **Known path vs. unknown path.** A known operation runs directly with no LLM. An unknown one uses the LLM once, then is kept as a reusable, machine-readable recipe. Recipes mature in stages: discovered → tested → validated → established, and are invalidated when the app changes.
- **Kinds of knowledge:**

  | Kind | What it holds | Where it lives today |
  |---|---|---|
  | Declarative | Facts | `Machine.md` |
  | Procedural | Recipes | Runbook |
  | Episodic | Past incidents | Nowhere |
  | Observational | User notes such as "this python process is my dashboard" | Nowhere |
  | Preferential | User preferences | Nowhere |
  | Contextual | What I was doing | Nowhere |

- **Knowledge stays as files.** It is kept as editable Markdown and YAML, and SQLite only indexes it (the index can be rebuilt). This matches how `config/` and the runbook already work. Nothing should live only inside the LLM's conversation.
- **User observations are first-class.** The user records them with `observe "..."`. They attach to the current context, are treated as evidence rather than fact, and a correction supersedes earlier evidence without erasing it.
- **Every operation shows its cost and trace.** The trace lists native commands, cached queries and LLM calls. Suggested metrics are the deterministic-execution rate, the repeated-discovery rate and LLM calls per task. These directly measure "Claude ran everything again".
- **Context is separate from the pane.** Which pane has visual focus, what is executing, and what the LLM is thinking about are three independent things. Several LLM workers share one state and knowledge store, and an event bus spreads state changes.
- **Structured inside, fluid outside.** Investigations and recipes emerge from activity. The user never has to create one up front. Minimal primitives: Process, Context, Action, Observation, Artifact, Relationship, Event, Recipe.
- **Execution broker.** The LLM proposes, and the controller executes. Breakpoints fire before points of no return. Plans are live and editable, with three views: planned, executing, executed. LucyTop's Lazy (draft → Enter) and Lucy Claude's confirm guard are early forms of this.

Already in LucyTop that a unified store would absorb:
- `Machine.md` (static facts);
- `baseline.sqlite3` (timings);
- `catalog.sqlite3` (examples and advice);
- the runbook (recipes);
- Lazy conversations;
- each pane's own collectors (live state, never shared).

What this says, as understood so far:
- **Unified architecture:** one design, not a set of separate panes that each collect on their own.
- **A working state:** LucyTop holds a current picture of the machine and of itself, which every part reads.
- **Lucy Claude is state-aware:** it sees that state and every feed (dashboard samples, Connections, system log, Lazy activity) without re-collecting.
- **A growing experience base:** what was learned before is reused, so Lucy Claude doesn't start each task by running every command.
- **Standardized OS queries:** one consistent way to ask the OS, rather than many ad-hoc commands and parsers.

Facts from the code that bear on it (Claude's findings):
- Every pane collects its own data today. The dashboard samples on its own timers, Connections has its own collectors, and System Logs streams separately.
- Lucy Claude's `snapshot` tool starts a new `lucytop.py --snapshot` process, which re-collects from scratch. It never sees what the dashboard has already sampled.
- Nothing is shared between panes except tmux options, the Lazy activity log and the two Lazy SQLite files.

---

## 3. Decisions

| # | Decision | Why | Date | Revisit when |
|---|---|---|---|---|
| D1 | Evolve LucyTop in place; no rewrite or new repo | Protects working views and tests (doc 02) | 2026-12-10 | A benchmark shows the stack misses targets |
| D2 | All behaviour-affecting settings and prompts live in `config/`; security boundaries stay in code | Owner wants LucyTop's behaviour modifiable through files | 2026-12-11 | — |
| D3 | F3 = Connections, F4 = Lucy Claude (LucyTop-aware), no plain Claude pane | Owner decision | 2026-12-11 | — |
| D4 | Lucy Claude is the executive officer; the user is the commander. It operates existing panes and tools and does not redesign LucyTop unless ordered. | Owner decision | 2026-12-11 | — |
| D5 | Lucy Claude navigates and clicks without approval; machine changes, delegation to Lazy and tests need approval; quit is never available | Owner asked for keyboard/click control; the confirmation guard keeps machine changes with the user | 2026-12-11 | The governed spine exists (then machine changes route through it) |
| D6 | Operating book (`config/lucy_runbook.md`) is checked first and extended as Lucy Claude learns | Minimize work and tokens per action | 2026-12-11 | — |

---

## 4. Open questions (priority order)

1. **Q1. (Being answered; see §2a.) What is the core of the product: Lucy Claude acting for you, or a LucyTop-owned governed execution loop that any agent proposes into?** This decides the next build (doc 02 Phase 1 versus deepening Lucy Claude). *First, the owner describes a real moment from the past week they wish LucyTop had handled, and how far it should go alone.*
2. **Q2. The first end-to-end task.** Which concrete job must work completely first, for example "free port 5432" or "why is the fan loud"? (03 C1)
3. **Q3. Does Lazy Terminal stay a separate agent,** or become the commander's governed shell that Lucy Claude drives? (04 provocation)
4. **Q4. Provider:** Claude first behind a thin adapter, with Codex later? Check the subscription terms for automated use. (03 A2)
5. **Q5. Linux:** real need or PRD default? (03 A3)
6. **Q6. Storage authority:** SQLite canonical for runtime, files for human-authored docs and recipes? (03 B2)
7. **Q7. Should recipes merge?** Lazy `optimize` guidance and Lucy Claude's operating book are two stores today. (03 C4)
8. **Q8. Performance baseline:** the 5-minute footprint measurement (doc 02 Phase 0, PRD M0) is still not done. (03 B5)
9. **Q9. Personal tool or team tool?** This changes install, config and docs. (03 C7)

---

## 5. Ideas

| Idea | ★/✗ | Notes |
|---|---|---|
| Lucy Claude proposes into a queue; LucyTop's spine approves and runs | | Combines doc 02 Phase 2 with D4 |
| "What changed since yesterday?" diff of services, listeners and apps | | From doc 04 Theme 1 |
| Recipes Lucy Claude saved and that have been validated replay without the model | | PRD M4; the operating book is the seed |
| Status line: "2 pending · 1 running · Lucy idle" | | Doc 04 Theme 5 |
| | | |

---

## 6. Parking lot

- Remote hosts over SSH; GUI app control; voice (PRD P2/P3).
- Textual or prompt_toolkit for a plan editor (03 B3). Only if curses proves inadequate.
- Zoom alignment and the Network view's stray comma (C12 from doc 06).

---

## 7. Session notes

### 2026-12-11: session 1
- Reviewed docs 01–06 and the PRD against the code as it is now.
- Recorded what has changed since Dec 10, and decisions D2–D6 made in practice during the build.
- Raised the central tension (§2). Next: Q1, starting from a real moment in the owner's week.
- Owner direction recorded in §2a: unified architecture, a working state, state-aware Lucy Claude, growing experience, standardized OS queries. Waiting on the text of the referenced ChatGPT conversation.

### Pad pane: Markdown + live Mermaid (raised 2026-12-11, during the stage 1 build)

**Owner:** "we should consider integration of a leaf panel for dynamic mermaid graphs and markdowns for a note/scratch/communications pad outside of pure command line ... for example recipe review or complex problems or task planning and execution tracking"

**Found:** the user's terminal is Apple Terminal (Ghostty and iTerm are installed). tmux `allow-passthrough` is off. No mmdc, glow or chafa is installed.

**Proposal (open):**
- Pads are Markdown documents in the store (`documents`), so Lucy Claude, Task Claude, Lazy and the user all read and write the same pad. Writes go through an MCP tool and the event bus, which refreshes viewers.
- Pads are viewed two ways:
  - (a) a terminal pane that renders Markdown and draws simple Mermaid (flowchart, sequence, Gantt-style task lists) as text;
  - (b) the same pad in a local 127.0.0.1 page with mermaid.js, for full diagrams.
- Inline images (iTerm/Ghostty protocols through tmux passthrough) were rejected as fragile.

**Open question:** where the owner wants to look at it: inside the tmux layout, or in a browser or app window beside it.

**Owner (answer):** "both". Pads are viewed in a tmux pane (Markdown, with Mermaid drawn as text) and in a local 127.0.0.1 browser page (full mermaid.js, checkboxes, editing). A key in the pane opens the browser view. One source of truth: pads in the store. Placement: a design add-on to 08 (a new §5.x), built with stage 3 (tasks, events). Owner still to decide: pane F-key/location, and whether pads can be edited from the terminal pane or only viewed there.

**Owner:** "i want dynamic and colors and mermaids also for things like decision trees and relationship diagrams"
- The diagram set to support: flowcharts, decision trees (flowchart with branch labels), relationship diagrams (Mermaid `erDiagram`/`classDiagram` and graph links), sequence diagrams, and task/Gantt tracking.
- **Dynamic:** diagrams update live as the pad changes (event bus). Node state such as done, active, failed or chosen branch is shown with colour, using Mermaid `classDef`/`style` in the browser and curses colour pairs in the pane.
- **Colours:** one shared palette maps node states and classes to colours in both views (YAML in config/, overridable).
- **Implication:** the terminal pane needs a real layout engine for graphs (layered/Sugiyama layout for trees and flowcharts, plus box-and-line routing for relationships), not just a list rendering. The browser uses mermaid.js as-is. Pane fidelity is good for trees and flows; dense relationship graphs fall back to a grouped list with an "open in browser" hint.

**Owner:** "it should be versatile enough to function as anything that needs a place to render; if needed a new terminal can spawn; and also a requirement is process capturing"
- **Reframed: a render surface, not just a pad.** Any producer (a Lucy Claude answer, a task, a recipe review, a diff, a table, a chart, a log tail, a diagram) asks the plane for "a place to render" and gets a surface. Pads are one kind of content.
- **Placement:** an existing pane if one is free; otherwise LucyTop spawns one: a tmux pane or window, or a new terminal app window when asked; and/or the browser view. Surfaces close or persist by request.
- **Process capturing (proposed meaning, to confirm):** attach to a process or command and stream its output into a surface, live and recorded. Sources include a Lazy command, a task session, a build or test, a tmux pane (`pipe-pane`/`capture-pane`), or a log. The output is kept in the store, so a surface can replay it, and recipes/memories can cite what happened. Secrets are masked through `lucy_secrets` before storage.

**Owner (answer):** "both". Process capturing covers:
- **output:** stdout and stderr, or the pane text, streamed live into a surface and recorded with masking;
- **behaviour:** the process tree (children as they spawn and exit), CPU and RAM over time, open files and ports, network connections, and the exit code and duration, sampled while it runs and recorded as a timeline.

The collector supplies the behaviour side: while a capture is active it runs a per-pid capture job at metric cadence, a demand-driven job of the kind the plane already supports. That gives one capture record (output + timeline) that surfaces can show live or replay, and that the journal, episodes and memories can cite. Safety: output and arguments are masked by `lucy_secrets`. Capture only attaches to the user's own processes, never to root's or other users'. Captures are read-only observation and never inject input.

**Owner:** "it can type into". Capture surfaces are interactive: input can be sent to the captured process or pane. This supersedes "captures never inject input" above.

**Proposal (Claude's call; owner may correct):** input is a separate, gated capability, not part of observation.
- The user types directly into a surface; it goes to the process's terminal (tmux `send-keys`/pty).
- Lucy Claude or a task may type only through a confirmed action: the existing confirmation guard, the same as a drafted Lazy command. Each send shows the text and its target and needs the user's approval. A per-capture "allow this task to type" grant is possible, scoped to one process and one session.
- Input is only ever sent to processes LucyTop started or panes the user explicitly attached. It is never sent to root or other users' processes, and never to a password prompt. Prompts that look like secret entry are detected, and LLM input to them is refused.
- Every send is journaled (masked).

**Owner (core principle):** "one of the main things is that we should be able to manage applications from the universal control plane by jumping into their process and controlling where appropriate"
- **Principle:** the plane manages applications as well as observing them. Any application or process found by discovery can be attached to: a capture (output + behaviour) plus control through the right channel for that kind of app.
- **Proposed control adapters, chosen per app ("where appropriate"):**
  - terminal programs: a pty/tmux pane (typing, keys);
  - GUI apps: Accessibility/AppleScript, the keyboard/mouse tools Lucy Claude already has, and app activation;
  - services: launchctl / systemd;
  - containers: docker;
  - any process: signals (stop/continue/terminate) and priority.
- **Discovery:** each app record carries the adapters it supports, discovered at runtime and never hard-coded.
- **Gates (same as input):**
  - the user acts directly;
  - LLM actions go through the confirmation guard, or a scoped grant;
  - only the user's own processes;
  - destructive actions (terminate, uninstall, stop a service) always confirm;
  - everything is journaled.

**Owner:** "lazy_optimize will one day need to use the persistent data in vectors and the database; right now it is not the best; the optimizer has a lot of room to grow"
- **Today:** `lazy_optimize` makes one stateless `claude -p` call over recent Lazy examples (catalog.sqlite3) and produces recipes. It has no memory of what worked, and no retrieval.
- **Direction (stage 4–5):** the optimizer becomes a Task Claude job through the gateway, fed by the plane:
  - hybrid retrieval over the knowledge library: FTS5 + MiniLM vectors + structured matches over journal, episodes, memories and recipes;
  - outcome data: which recipes and shortcuts were used, succeeded or were reverted (reinforcement and decay);
  - baseline timings.
- Its outputs (recipes, intent-map entries, prompt overlays) are versioned with validation and rollback, the same as the summary-spec tuner (design 08 §5.10/§5.12).
- **Ties to the brief:** add this to design 08's stage 4/5 scope when those plans are written.

## Device and sensor awareness (logged Dec 11 2026; backlog, both required)
**Owner:** "if I plug something in does that update the interface rate or the hardware… log it to the backlog… those are both needed… what about BT state or GPS or accelerometer usage and connections"
- **Today:** nothing reacts to a plug-in; every job polls on its own timer.
  - Drives show in 15–30 s (storage/volumes).
  - Network adapters show in 15 s.
  - Chargers show in 30 s.
  - Monitors show only via the 10-min `hardware` job (SPDisplaysDataType).
  - USB, Thunderbolt and Bluetooth devices, location and motion are not collected at all.
- **Required (1), devices job:** a discovered device inventory job on about a 10–15 s interval.
  - Sources: USB (`ioreg -p IOUSB` / SPUSBDataType), Thunderbolt, displays, Bluetooth (controller power and state, paired and connected devices: SPBluetoothDataType / IOBluetooth), audio in/out devices.
  - Readings are diffed so the event outbox records "connected/disconnected X".
  - Generic: whatever the OS reports, nothing hard-coded.
- **Required (2), event-driven refresh:** the collector subscribes to OS attach and detach notifications (IOKit matching notifications, or polling `ioreg` as a fallback; udev on Linux). A plug-in triggers an immediate refresh of the affected jobs instead of waiting for the next interval. This fits the stage 2 event layer.
- **Sensors and privacy-sensitive usage (proposal, Claude's call):**
  - **Location (GPS):** Macs have no GPS. Report Location Services on/off and which apps are authorized or using location, plus a Wi-Fi positioning note. Sources are `locationd` state and TCC. Reading TCC needs Full Disk Access, so this runs in `collector.interactive` scope if required.
  - **Motion/accelerometer:** Apple Silicon has an undocumented SPU accelerometer (AppleSPUHIDDevice), and Intel's Sudden Motion Sensor is gone. Report it as present/absent and whether any process has it open. Live readings are optional, and only if obtainable without root.
  - **Camera and microphone in use, and by which process:** report this as well. It is the same "who is using a sensor" question.
  - **Gates:** observation only; no app holding a sensor is ever controlled without the manage-apps gates. Device names and serials pass through `lucy_secrets` masking. Anything needing root or entitlements LucyTop lacks shows "unavailable — needs X" rather than prompting.

## Control is the master control pane (Dec 11 2026)
**Owner:** "this is the master control pane, everything should be manageable here", referring to the F8 Control window.
- **Principle:** every capability LucyTop has gets a manage surface in Control. Today Control has three panes: Settings, Services & Tasks, and Context & Prompts.
- **Future capabilities that need one:**
  - per-job collection: on/off, interval, run now, last error;
  - the device and sensor jobs and their event triggers;
  - captures, pads and render surfaces;
  - attached apps and their control adapters (start, stop, signal, type, via the gates);
  - LLM gateway routing and budgets;
  - recipes, memories and the optimizer's proposals (approve or roll back);
  - the journal.
- **Boundaries stay:**
  - The `DENIED` keys, security rules and code are not editable from Control.
  - LLM-initiated actions go through the confirmation guard.
  - Destructive actions always confirm.
- **Design consequence (Claude's call):** Control grows as a navigator of manage surfaces (a list of areas, each opening its own pane) rather than more fixed panes. Every manage action keeps to the never-freeze rule: background work, bounded waits.

## Control: a generic model for everything (Dec 11 2026)
**Owner:** "i feel you are dropping things and this needs to work generically on everything"
- **One model:** Control shows **things**, each with **facts**, **links**, **actions** and **history**.
  - A thing is any discovered kind: process, app, service, container, device, sensor, host, volume, job, capture, pad, setting, prompt, recipe, memory or LLM route.
  - Facts are whatever the thing's collector reports.
  - Links are discovered relationships.
  - Actions are derived from the adapters the thing supports, discovered at runtime.
  - History comes from events and the journal.
- **Nothing hard-coded:** the list of kinds is built from what was discovered, with counts. An "Everything" search covers all kinds, and one detail template serves every thing. A new kind of thing appears without UI changes.
- **Same gates everywhere** (see the manage-apps and input entries above).
- **Mockup:** six terminal screens shown to the owner (scratchpad `mock/control_mock.py`). The last screen is a coverage list of every item raised so far.
- **Owner correction (same day):** "it should look exactly like the old LucyTop for now, all that has changed is the backend." The terminal mockup's new look is rejected. The generic things/adapters model is a backend and data idea. LucyTop's visible design stays as it is: the same panels, colours, keys and layout. Any future Control growth uses that existing style.
