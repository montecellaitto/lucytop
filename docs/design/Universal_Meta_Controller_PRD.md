# Universal Meta-Controller — Product Requirements Document

**Version:** 0.1 · **Date:** December 10, 2026 · **Status:** Design baseline / working draft  
**Working title:** Universal Meta-Controller (UMC) — not a final product name  
**Companion:** [Technical resources and implementation research](Universal_Meta_Controller_Resources.md)

> **Product thesis:** A lightweight, keyboard-first terminal environment that can operate, observe, understand and progressively learn the capabilities of an underlying computer without imposing an application-specific boundary on what can be accomplished. Native commands, interactive views and managed processes remain the primary interaction mechanisms. Embedded LLM reasoning makes unfamiliar and complex operations accessible. The user retains real-time visibility and control of execution, including the ability to alter an evolving plan before and during its execution.

## 1. Document purpose and interpretation

This PRD consolidates the product direction established in the design discussion. It specifies behavior, boundaries, priorities and measurable acceptance criteria rather than prescribing every implementation detail. It is intended to guide implementation in the existing terminal/tmux project and serve as durable context for subsequent coding-agent sessions.

**Requirement language:** MUST = required for the stated release or capability; SHOULD = preferred unless a documented tradeoff warrants another choice; MAY = optional. **P0** = essential foundation/initial release; **P1** = next-stage capability; **P2** = subsequent expansion; **P3** = longer-term direction. Priorities represent development order, not relative importance to the ultimate vision.

**Design status:** The terminal-first interface, native LLM integration through authenticated CLI tooling, persistent knowledge and live editable execution are product decisions established by the discussion. Python, SQLite, particular UI libraries, storage layouts, refresh intervals and performance thresholds are proposed engineering defaults. No existing source code, host permissions, dependencies or resource measurements were inspected for this document. Validate them before replacing working components.

## 2. Product vision

The controller is an adaptive operating environment above the existing operating system, not a replacement OS, a conventional dashboard, a chatbot with a shell, a coding agent, or a collection of manually written application integrations.

The terminal is the permanent, primary interface and the initial proving ground. A user should be able to do ordinary work directly, navigate structured system and application information, invoke arbitrary native commands, launch and manage multiple interactive processes, and selectively draw on reasoning or natural language when a problem exceeds their knowledge. The controller must not require a user to converse with a model to perform ordinary work.

The long-term capability envelope is the underlying environment itself: if an authorized user can accomplish a task through available OS interfaces, the controller should aspire to expose a way to accomplish it. CLI, PTY, IPC, accessible APIs, files and ultimately graphical observation and keyboard/pointer input are alternative mechanisms, not separate products. Universality describes the design goal; it does not imply guaranteed access to protected interfaces, every application or every possible side effect.

The environment must accumulate operational knowledge through actual interactions, documentation, experiments and user observations. Familiar operations should become faster, more reliable and less dependent on model inference. The intelligence belongs to the environment rather than to any single LLM conversation, model or vendor.

### 2.1 Product outcomes

- Make the full power of native computer operation accessible from a keyboard-first environment without reducing native shell capabilities.
- Reduce the knowledge barrier between an intention and a complex command, diagnostic procedure or cross-application operation.
- Make live execution inspectable and interruptible, including before consequential or irreversible operations.
- Preserve work, discoveries, state, recipes and context across terminal sessions, process lifecycles, restarts and model changes.
- Avoid repeatedly discovering relatively static machine information or already-learned application procedures.
- Enable free-form discussion, research and experimentation alongside live operations without imposing a formal project workflow.
- Maintain low idle and normal-operation overhead; load heavyweight capabilities only when needed.

### 2.2 Explicit non-goals

- Replacing macOS, Linux, their shells, their native applications or their authorization systems.
- Reimplementing every useful existing CLI/TUI or defining a fixed catalog of supported applications.
- Making a chat transcript the main UI or making every command pass through a model.
- Requiring a separate metered model API key, external database, web server or always-running inference model for core operation.
- Guaranteeing interception of every OS action performed by uninstrumented software; clearly declare enforcement boundaries instead.
- Granting the controller arbitrary privileges, silently bypassing OS prompts, or allowing a learned recipe to modify its own governance rules.
- Requiring task creation, context labels, phase transitions, forms, formal research plans or manual documentation before users can work.

## 3. Users, usage and product principles

The initial user is a technical operator comfortable with a terminal, tmux, data analysis and system administration who wants to operate systems at native speed while preserving insight into complex relationships. The same environment should eventually make complex operations accessible to users who know their objective but not the relevant syntax or subsystems.

| Principle | Product implication |
|---|---|
| Terminal-first | All core functions accessible by keyboard; native shell remains available. |
| Intelligence-native, not AI-first | Reasoning is integral and contextual; ordinary operations require no inference. |
| Universal reach, bounded authority | Learn arbitrary accessible operations; authorization is separate from capability. |
| Structured internally, fluid externally | Rich internal records emerge from activity rather than mandatory workflow forms. |
| Observe before acting | Prefer existing evidence, fresh observations and previews over assumptions. |
| Editable autonomy | Users can inspect and change objectives, constraints, commands and future steps during execution. |
| Persistent experience | Retain validated procedures and observations outside provider conversations. |
| Composable primitives | Build generic interaction mechanisms rather than one adapter per application. |
| Lightweight by default | Event-driven, adaptive collection; bounded storage and output; lazy dependencies. |
| Truthful state | Distinguish actual, cached, inferred, hypothetical and sandbox data. |

## 4. User experience and information architecture

### 4.1 Main terminal

The main terminal is a persistent orchestration workspace, not a one-shot prompt. It MUST provide direct native shell access, managed process invocation, keyboard navigation, interactive views, command history and contextual access to reasoning. The user can move between work without stopping unrelated operations.

The initial interface SHOULD retain the existing tmux approach, with a recognizable navigation/status surface and an operational area for active processes or views. Panes should be resizable and focus should remain predictable. The layout adapts to terminal size, including narrow SSH sessions. Distinguish selectable rows, editable fields and static information using consistent markers, labels and focus treatment; do not rely on color alone.

Illustrative layout (not a mandated visual design):

```text
┌─ UMC / local ── 3 active · 1 review · LLM idle ──────────────────┐
│ WORKSPACE             │ ACTIVE VIEW / PROCESS                   │
│ > System              │ Process    PID   Parent   State         │
│   Processes          │ python     1842  zsh      running       │
│   Network             │ ...                                     │
│   Applications        ├─────────────────────────────────────────┤
│   Knowledge           │ Details: function, source, relationships│
│   Controller          │ Observed: 14:52:03 · fresh              │
├───────────────────────┴─────────────────────────────────────────┤
│ ACTIVITY: read logs complete | plan v3 awaiting cache review     │
│ > _                                                              │
│ Shell | Inspect | Discuss | Plan | Context | Controller          │
└──────────────────────────────────────────────────────────────────┘
```

The interface MUST not be a mandatory chat window. Discussion can occupy a pane or contextual overlay, then recede. The user can inspect an item, ask about it, act on it and return to its original view. Model responses should be renderable as a table, graph, plan, configuration diff, document or conversation according to the result.

### 4.2 Native shell versus managed execution

Provide two clear paths. An ordinary shell is a genuine shell, retaining shell syntax, quoting, pipelines, redirects, job control, interactive utilities and environment semantics. A managed operation passes through the controller's execution broker for plan visibility, controls and policy enforcement. Both can appear in tmux and be associated with work context. The distinction MUST be visible: a raw shell cannot honestly be described as fully mediated by the broker.

A user may run native commands that are not in the registry. The product MUST not reject a command solely because an application is unknown. It MAY offer managed execution, observation or learning of a command sequence. Do not silently reinterpret a syntactically valid shell command as natural language. Provide an explicit, low-friction way to invoke reasoning, with configurable shortcuts/prefixes; natural-language access need not be a separate mode or screen.

### 4.3 Views and graphics

Generic renderers MUST support text, tables, selection, search, filtering, sorting, paging and expandable trees. P1 adds time series, sparklines, bars, heatmaps, relationship graphs, timelines, diff views and contextual action menus. Render using ANSI/Unicode/Braille where practical; provide ASCII fallback and account for Unicode display width. Pixel graphics are optional, never a required terminal capability.

Views SHOULD be defined as data: source, field mapping, units, formatting, refresh policy, row identity, grouping and contextual actions. A model can propose a view but the renderer validates its schema. The system must be able to produce useful displays for unknown applications from discovered output without custom frontend source code.

System views need concise function descriptions, actual states, timestamp and meaning of nonzero exits where evidence supports them, and listener columns (address, protocol, port, state and process). Process ancestry needs expand/collapse, parent/child navigation and explicit distinction between observed and inferred relationships. Unknown function or exit interpretation is labeled rather than invented.

### 4.4 Meta-controller panel

A globally accessible keyboard shortcut opens the control panel for the environment itself. It MUST expose:

| Surface | Required information/control |
|---|---|
| Operations | Active, pending, blocked, completed, failed, canceled; parent/child lineage; inspect and cancel |
| Live plan | Current revision, objectives, constraints, proposed commands, unresolved steps, dependencies, edit controls |
| Activity | Timestamped events, exact executed commands/arguments, outputs and state changes |
| Processes | Managed/observed status, PID identity, host, pane, ownership, resource usage, attach/detach/supervise |
| Context | Active process/task/workspace scopes, included evidence, freshness, context preview and exclusions |
| LLM | Provider/auth status, workers, thread/task mapping, exposed usage metrics, pending actions, interruptions |
| Knowledge | Recipes, docs, observations, evidence, conflicting facts, candidate learning and validation |
| Resources | Controller and worker CPU/RAM, output buffers, database size, collection rate and limits |
| Governance | Breakpoints, scoped approvals, sandbox status, permissions, recovery and audit |
| Settings | Keybindings, collectors, retention, providers, interface capabilities and operating policy |

The main UI should show compact status summaries with drill-down, not persistent wall-to-wall activity logs. The controller remains usable when a worker or model hangs. A global pause and emergency stop must not depend on the LLM or currently focused pane.

## 5. Functional requirements

### 5.1 Runtime, process supervision and orchestration

| ID / priority | Requirement and acceptance |
|---|---|
| RUN-01 P0 | Launch native executable with exact argument vector, working directory, environment policy and host recorded. Support stdout/stderr, stdin, streaming output and exit status. Test arguments containing spaces, quotes and metacharacters. |
| RUN-02 P0 | Launch interactive programs in a PTY/tmux pane; support attach/detach, resizing, input and Ctrl-C. Preserve interactive behavior for a shell and a full-screen CLI. |
| RUN-03 P0 | Track processes by host, boot/session identity, PID and start time or equivalent handle. Never signal a reused PID based solely on cached numeric ID. |
| RUN-04 P0 | Distinguish launched/owned, attached, observed and inaccessible processes; do not claim interactive control over arbitrary existing processes. |
| RUN-05 P0 | Multiple concurrent processes with stable controller IDs, provenance, event stream, bounded output and process-group-aware cancellation. Handle children, orphaned workers and exit detection. |
| RUN-06 P0 | Tasks exist independently of process instances. Link multiple processes to one task or context; allow independent operations to continue when another is blocked. |
| RUN-07 P0 | Restore workspace and task metadata after controller restart; reconcile processes still alive. Do not automatically replay uncertain mutating actions or claim a process survived reboot. |
| RUN-08 P1 | Support dependency-aware scheduling, cancellation propagation, resource contention and scoped concurrency limits. Use simple queues initially; introduce DAG semantics where needed. |
| RUN-09 P1 | Expose generic IPC, application-protocol and remote SSH transports. Distinguish local/remote execution, data collection and privilege scopes. |
| RUN-10 P2 | Adopt accessible existing sessions through supported interfaces; expose GUI/window sessions with explicit permissions when available. |

### 5.2 Live plan and granular execution control

The editable plan is the shared public representation of intended operations. It is not the model's private reasoning trace. A plan may be as small as one command or as complex as several linked actions. It can begin incomplete and evolve as evidence arrives. The controller must never require formal planning for every manual shell action.

| ID / priority | Requirement and acceptance |
|---|---|
| EXE-01 P0 | Maintain separate planned, prepared, executing and executed views. Show exact executable/arguments or actual shell text, host, CWD, source, target, privilege, expected effect, and available output. |
| EXE-02 P0 | All controller-managed actions, including model-proposed actions, pass through a broker before dispatch. An LLM may propose but cannot directly commit broker state. |
| EXE-03 P0 | User can pause scheduling, inspect, edit, insert, skip, cancel and resume pending actions. Reordering must respect dependencies. Completed evidence remains unchanged; revisions are new records. |
| EXE-04 P0 | Before a known consequential operation, stop at a configurable breakpoint and present actual resolved target, effect, risk, recovery status and approval options. Test deletion in a disposable fixture. |
| EXE-05 P0 | Bind approvals to plan revision, action parameters, target, scope, preconditions and expiry. Edits or relevant state changes invalidate approvals; recheck immediately before dispatch. |
| EXE-06 P0 | User intervention takes precedence over model proposals. Deliver revision event to reasoning worker; revalidate downstream dependencies and stale assumptions. Prevent dispatch of superseded revisions. |
| EXE-07 P0 | Distinguish pause future dispatch, suspend running process, cooperative cancel, terminate and rollback. Never present stopping as undoing already-committed effects. |
| EXE-08 P0 | Show live lifecycle events with stable action/task IDs and timestamps. Show stdout/stderr as data, not trusted instructions. Mark gaps or truncated output. |
| EXE-09 P1 | Step one action, step into recipe, step over bounded group, run until condition; breakpoint by command, arguments, target, privilege, host, transfer, state, error or resource budget. |
| EXE-10 P1 | Support previews, diffs, dry runs where trustworthy, recovery artifacts and verification. Mark effects as reversible, recoverable, irreversible or unknown; do not assume dry-run guarantees. |
| EXE-11 P1 | Expose unknown side-effect risk. Require isolation or explicit review for opaque executable/script operations with broad access. |
| EXE-12 P2 | Investigate stronger OS-level enforcement and event observation, with measured coverage. Do not represent command-name matching as complete filesystem/network mediation. |

**Breakpoint example:** A proposed `rm` operation appears in the plan before running. The user may inspect the affected path and files, edit the command, choose a backup or relocation, ask whether deletion is necessary, sandbox the approach or reject it. The broker checks the final parameters and current state, not merely the initial text. A pipeline, shell expansion, program-internal deletion or indirect command is a separate enforcement problem; an unknown effect must be surfaced rather than assumed safe. A move is not guaranteed recoverable either (cross-filesystem copies, overwrites, races and permissions matter).

**Action state machine (illustrative):**

```text
proposed -> prepared -> ready -> running -> succeeded / failed / canceled / unknown
                |         ^
                v         |
             blocked -> approved
                |
                +-> revised / rejected / superseded
```

The approval transition is valid only for the current action revision. A controller crash between dispatch and recording completion produces an `unknown` outcome until reconciliation. Do not automatically retry non-idempotent or unknown-effect operations. A live process's original argv cannot be edited in place; supported interactive inputs or cancel-and-restart are alternatives.

### 5.3 Native intelligence subsystem

| ID / priority | Requirement and acceptance |
|---|---|
| LLM-01 P0 | Use existing authenticated CLI provider tooling, initially Codex, without requiring a separate billed model API key. Subscription use remains subject to provider limits and terms. Never silently fall back to API billing. |
| LLM-02 P0 | Reasoning is a native contextual capability, not the primary interface; deterministic commands and operations remain functional with model disconnected. |
| LLM-03 P0 | Support noninteractive requests, structured results, progress/error events and cancellation. A provider-neutral interface supports future CLI providers. |
| LLM-04 P0 | Prepare relevant context before invocation. Supply current objective, scoped evidence, retrieved knowledge and user constraints; retrieve only necessary fresh observations. |
| LLM-05 P0 | Model may propose actions, request observations, suggest plan revisions, render views and create learning candidates via broker-controlled contracts. Validate all model output. |
| LLM-06 P0 | Show submitted context, tools, observable provider events and stated action rationale. Do not depend on access to private chain-of-thought. |
| LLM-07 P1 | Maintain optional provider threads alongside controller-owned context. Resume investigations, start fresh threads, switch provider and recover after compaction or rate limiting. |
| LLM-08 P1 | Allow contextual reasoning across several processes, hosts, tasks and application resources at once. UI focus and model context are independent. |
| LLM-09 P1 | Separate discussion/read-only research from action authorization. Discussion can remain open-ended with no execution. |
| LLM-10 P2 | Multiple workers share scoped persistent evidence and knowledge, while retaining separate task context, authorization and resource budgets. Resolve conflicts via broker. |

**Transport direction:** Start with a small supported `codex exec` adapter to prove contextual input and structured proposals. Evaluate Codex App Server for persistent threads, streamed events, approvals and interruptible rich-client behavior. Use local MCP or equivalent structured bridge where it fits. App Server is a local integration protocol, not a separate metered model API. Confirm installed version, auth mode, permissions and available tool restriction features. Do not assume an agent can be forced through the broker just by prompting it or observing its logs; isolate direct host access and test escape cases before enabling live mutations.

### 5.4 Context, state and memory

Context is an evolving working set, not a mandatory folder or a pane-bound conversation. It may contain selected objects, live processes, historical observations, user statements, artifacts, documentation, tasks and relationships from multiple applications.

| ID / priority | Requirement and acceptance |
|---|---|
| MEM-01 P0 | Persist state independently of provider sessions. Reopen a task after restarting the UI and starting a new model thread without replaying all prior discovery. |
| MEM-02 P0 | Record provenance, host, collection time, freshness, schema version and verification status for facts. Distinguish absent, unknown, stale, permission denied and unsupported. |
| MEM-03 P0 | Separate static inventory, dynamic state, historical observations, user statements, documentation, hypotheses and validated procedures. Do not treat an inference as a verified fact. |
| MEM-04 P0 | Select, add, remove, combine, pin and preview context; implicit context may follow user activity but must be inspectable and correctable. |
| MEM-05 P0 | Use exact structured lookup and full-text search before semantic retrieval; refresh only relevant stale facts. Reverify high-impact targets before action. |
| MEM-06 P0 | Retain actionable checkpoints: objective, constraints, findings, evidence IDs, unresolved questions, proposed steps, decisions and artifacts. |
| MEM-07 P1 | Version observations, configuration and snapshots; compute changes and retrieve relevant historical states. Snapshot coverage is explicit; polling can miss transient events. |
| MEM-08 P1 | Implement local hybrid RAG over source-linked documentation, recipes, user observations and resolved investigations. Vector index is derived, optional and rebuildable. |
| MEM-09 P1 | Support context budgets, retrieval ranking, incremental deltas for ongoing threads and fresh checkpoint assembly when changing threads. |
| MEM-10 P0 | User can search, inspect, edit/supersede, export and delete retained knowledge according to retention policy; secrets excluded by default. |

Suggested freshness classes:

| Class | Examples | Initial policy |
|---|---|---|
| Stable | Architecture, CPU model, installed OS release | Boot/update/invalidation; on-demand refresh |
| Slow-changing | Installed software, accounts, service definitions | Change events or periodic low-rate refresh |
| Configuration | Selected files, routes, DNS, app preferences | Hash/change watch, targeted refresh |
| Operational | Service state, listeners, process inventory | View-dependent seconds to minutes |
| Telemetry | CPU, memory, I/O, network | 1–2s visible; downsample history |
| Semantic/procedural | Docs, learned commands, user observations | Version/provenance validity rather than polling |

Static facts should not be reacquired every time the model is invoked. Continuous high-frequency sampling is not required while no consumer is interested. The application can retain a small baseline summary and relevant changes, then retrieve exact state on demand.

### 5.5 Learning, discovery and application independence

The controller must be able to encounter an application it has never been explicitly programmed to support. It discovers accessible interfaces, learns how to obtain data or perform operations, verifies behavior, and persists the resulting procedures and schemas. System operations provide the first practical test domain, not the permanent scope of the runtime.

| ID / priority | Requirement and acceptance |
|---|---|
| LEARN-01 P0 | Discover installed/running executables and available interaction transports without executing arbitrary unknown programs automatically. |
| LEARN-02 P1 | Inspect version, help, documentation, structured outputs and safe application observations. Keep source and version fingerprints. |
| LEARN-03 P1 | Derive candidate parameterized capabilities, output schemas, parsers and recipes through controlled tests. Prefer structured output over parsing human layouts. |
| LEARN-04 P1 | Replay validated operations deterministically without invoking a model. Track test evidence, versions, prerequisites, failure and invalidation. |
| LEARN-05 P1 | User may explicitly record/demonstrate a sequence, annotate observed behavior and save it as a candidate recipe. Do not capture passwords or unrelated keystrokes by default. |
| LEARN-06 P1 | Generate validated presentation recipes for unfamiliar data and link displayed objects to known operations. |
| LEARN-07 P2 | Learn interactive terminal applications via recognizable states, input transitions, expected outcomes and recovery patterns, not fixed screen positions alone. |
| LEARN-08 P2 | Generalize and compose validated capabilities across applications; detect interface/schema/version changes and revalidate rather than blindly replay. |
| LEARN-09 P2 | Discover structured protocols such as MCP/IPC when offered. GUI accessibility and visual/keyboard interaction are optional later transports. |

The core hardcodes **mechanisms**, not application catalogs: process execution, PTY I/O, filesystem, IPC, observation, validation, rendering, storage, policy and orchestration. Native OS collectors and a few initial system recipes are useful bootstrap fixtures. They do not define the ceiling of the product. Generated code is untrusted until reviewed/tested; prefer constrained declarative operations and parameter binding over generated shell strings or arbitrary parser execution.

### 5.6 Recipes, documentation and user observations

These are durable product objects, not just prose in a chat transcript.

| ID / priority | Requirement and acceptance |
|---|---|
| KNO-01 P0 | Store human-readable documentation, source references, version/scope and links to actual evidence. Maintain original-source versus synthesized-note distinction. |
| KNO-02 P0 | Store user observations with original wording, current context, timestamp, type, verification and related entities. Corrections supersede interpretations without falsifying history. |
| KNO-03 P0 | Separate preferences and explicit restrictions from empirical hypotheses. No inferred preference grants authority. |
| KNO-04 P1 | Recipe contains intent, parameters, prerequisites, operations, output schema, expected effects, validation, error/recovery paths, authorization and version scope. |
| KNO-05 P1 | Recipe maturity: proposed -> tested -> validated -> established; invalidation/quarantine/supersession available. Validation is scoped, not global assurance. |
| KNO-06 P1 | Recipe types include collection, inspection, diagnosis, application interaction, management, configuration, recovery, presentation, research and composed workflow. Types are optional tags, not rigid gates. |
| KNO-07 P1 | Documentation and recipes export as Markdown plus YAML/JSON or equivalent portable format. Maintain revision history and stable IDs. |
| KNO-08 P1 | Allow user to inspect, edit, validate, disable, compare and reuse knowledge via keyboard and command interface; index changes automatically. |

User observation example: “DNS problems seem to occur after waking from sleep.” Retain as a user report associated with the host and power/network context. It guides future investigation; it is not proof of a causal relationship. If the user says “Never restart this service without asking,” store as a scoped policy proposal that is confirmed/applied explicitly and takes precedence over a recipe's default behavior.

### 5.7 Fluid discussion, research and sandboxing

| ID / priority | Requirement and acceptance |
|---|---|
| EXP-01 P0 | Open a discussion at any point, including during a breakpoint. It inherits selected context without requiring a task/project form and has no implicit authorization to change live state. |
| EXP-02 P1 | Research local help, documentation, source code and authorized external sources; store references, retrieved evidence, alternatives and unresolved questions. |
| EXP-03 P1 | Create disposable experimental workspace with clear host/sandbox identity. Select isolation according to impact; do not label temporary directories or virtualenvs security sandboxes. |
| EXP-04 P1 | Maintain independent branches of experiments, artifacts and conclusions. Compare results and merge selected knowledge without overwriting live facts. |
| EXP-05 P1 | Promote tested recipes or artifacts to operational use through explicit scope/validation/authorization. Experiment success alone does not authorize deployment. |
| EXP-06 P1 | Resume discussion/experiments later; retain meaningful checkpoints, not mandatory transcript retention. Allow informal work to become structured retrospectively. |

There is no required sequence of discussion -> research -> sandbox -> staging -> live. The user may move among them, do several concurrently, stop after research, or simply use the shell. Isolation and authorization boundaries remain explicit even when workflow is fluid.

### 5.8 System monitoring, inspection and management (initial domain)

| ID / priority | Requirement and acceptance |
|---|---|
| SYS-01 P0 | macOS and Linux core process inventory, ancestry, CPU/RAM and system info using cross-platform and native sources; report unsupported fields. |
| SYS-02 P0 | Service/job inventory, definition versus runtime state, PID association when observable, available exit status/time, function description with source. macOS launchd and Linux systemd where present. |
| SYS-03 P0 | Network interfaces, addresses and listeners with protocol, address, port, PID/user and observed/inferred relationships; permission gaps visible. |
| SYS-04 P0 | Query, filter, sort and navigate related processes, service definitions, logs, owners, executable paths and network sockets without forcing separate unrelated views. |
| SYS-05 P1 | Storage, hardware, mounts, users/groups, packages, configuration, security posture, logs and scheduled jobs; native tools discovered per host. |
| SYS-06 P1 | Diagnostic recipes, history/diffs, proposed management actions, privilege-aware start/stop/restart and configuration edits with validation. |
| SYS-07 P1 | Optional osquery for relational inspection; psutil/native sources for fast or missing observations. No mandatory osquery daemon. |
| SYS-08 P2 | Remote hosts, containers, alternative init systems, additional platforms and arbitrary applications as discovery matures. |

### 5.9 Future interaction modalities

P3: Voice input/output, GUI observation and control, mobile/remote clients. These reuse the same operation, context and governance contracts; they are not separate agents. A user can issue a keyboard command to interact with a GUI via accessible controls or virtual input when supported. GUI-only workflows may need a platform permission prompt or human intervention. Voice should support push-to-talk, visible transcription, correction, clear output routing and explicit confirmation for consequential operations. Local speech recognition/TTS are preferred candidates. These features must not impose permanent desktop/audio dependencies on the terminal runtime.

## 6. Reference architecture

Logical components are modules, not mandatory microservices. Begin with one controller runtime, native child processes and a tmux interface. A small controller daemon MAY persist while clients detach, but a permanent system service is not required.

```mermaid
flowchart TD
    U[Keyboard-first terminal / tmux] --> C[Meta-controller]
    U --> S[Native shell]
    C --> P[Process supervisor and action broker]
    C <--> M[State / context / knowledge]
    C <--> L[Native LLM CLI adapter]
    L --> C
    C <--> V[Views / events / plan editor]
    P --> T[Generic transports: subprocess, PTY, IPC, OS interfaces]
    T --> O[OS and applications]
    S --> O
    O --> E[Collectors and observations]
    E --> M
    C --> B[Sandbox / experimental processes]
    B --> M
```

The direct native shell path is not a security-enforced managed action path. Where shell instrumentation is enabled, it can report command boundaries and outputs without claiming full mediation. Tmux controls panes and terminal sessions, not arbitrary system call effects.

### 6.1 Core contracts

| Contract | Responsibility |
|---|---|
| `ProcessHandle` | Stable managed identity, host, lifecycle, transport, access level |
| `ActionProposal` | Operation, exact arguments or unresolved intent, expected effects, provenance, dependencies |
| `ActionRevision` | Immutable proposal revision, constraints, preconditions, authorization scope |
| `ExecutionResult` | Actual invocation, timestamps, exit/signal, output refs, observed effects, gaps |
| `Event` | Sequenced observation/action/state change; correlation IDs and source |
| `EntityRef` | Stable identity for host, process, app, resource or artifact |
| `Observation` | Source-linked evidence with freshness, uncertainty and environment scope |
| `ContextBundle` | Explicit, budgeted working set with evidence IDs and exclusions |
| `Recipe` | Versioned, parameterized validated procedure with scope and effects |
| `ViewSpec` | Generic renderable fields, layout, selection, refresh and action links |

### 6.2 Example broker proposal

```yaml
id: action-005
plan: plan-042
revision: 3
source: model-worker-1
intent: relocate suspected application cache for comparison
host: local-mac
transport: subprocess
invocation:
  executable: /bin/mv
  argv: ["./cache", "./cache-review-backup"]
  cwd: /Users/example/project
preconditions:
  - source_identity_verified
  - destination_does_not_exist
  - authorized_workspace_scope
expected_effects: [filesystem_change]
risk: recoverable_if_verified
approval: required
output: {capture: bounded, redact: true}
verification: [source_absent, destination_present]
```

Illustrative only. A real recipe must account for path resolution, cross-device behavior, symlinks, races, permissions, existing destinations and actual recovery conditions. The model-supplied effect label is not trusted as enforcement policy.

### 6.3 Persistence and retrieval

Proposed local design: SQLite with transactional writes and appropriate WAL configuration; in-memory recent-state buffers; portable Markdown documentation and declarative YAML/JSON recipe exports; optional local vector search. Use one clearly defined authoritative source per object type. For the initial implementation, authoritative mutable records live in SQLite, while human-readable docs may be managed as versioned files with hashes; exports and indexes are derived. Avoid dual-write divergence.

Logical schema:

| Group | Tables or equivalent records |
|---|---|
| Environment | hosts, applications, resources, entity_relationships, observations, snapshots |
| Runtime | process_handles, tasks, task_links, plans, action_revisions, executions, events |
| Context | workspaces, context_sets, context_members, checkpoints, model_sessions |
| Knowledge | documents, document_revisions, user_observations, recipes, recipe_revisions, validation_runs |
| Exploration | discussions, artifacts, experiments, branch_links, decisions (optional labels/views over generic records) |
| Governance | policies, approval_records, breakpoints, audit, retention_rules |
| Indexes | FTS document index, optional vectors keyed to document revision/chunk and embedding model |

Use stable identities and explicit provenance. Store UTC and display local timezone. Link every model claim used for decision-making to source evidence where available. Record context transmission with redaction and retention controls; do not store secret-bearing raw output indiscriminately. Use content hashes for deduplication; migrate schemas with rollback/backup strategy. Handle multi-client writes transactionally.

Hybrid retrieval should rank exact IDs and paths, structured attributes, FTS, relationships, recency, scope and optionally semantic similarity. Do not vectorize high-rate telemetry, process lists or secrets. Store stable knowledge, previous findings and recipes as searchable text/semantic chunks. Prefer local embeddings to avoid additional model API dependencies. Retrieval is not authorization or proof.

### 6.4 Event and plan concurrency

Events carry monotonic sequence (per controller), wall timestamp, source, task, action, process and revision IDs. Write durable lifecycle transitions before dispatch as appropriate; bound stdout queues and mark dropped/truncated events. UI is a subscriber; it should not block execution. Use transactional compare-and-set or a single scheduler writer to prevent an old revision dispatching during user edits. A pause must atomically stop new affected dispatches; already-running actions remain explicitly identified. Use resource locks only when needed (e.g., simultaneous writes to the same configuration), not global serialization.

## 7. Governance, security and recovery requirements

The controller's reach should not be limited to a hardcoded application catalog. Authority is nevertheless scoped to the user, host, environment, capability and approved operation. The platform cannot grant itself OS permissions. Keep policy enforcement, emergency stop and recovery outside dynamically learned code.

| Concern | Required design |
|---|---|
| Command injection | Prefer argv, typed parameters and validated targets; explicit raw-shell path for intended shell semantics; avoid string interpolation into shell commands. |
| Indirect side effects | Recognize scripts, child processes, redirection, shell expansion, arbitrary executables and GUI interactions as possible mutation paths. Unknown effects need appropriate review/isolation. |
| LLM control | Worker cannot bypass broker simply by invoking its own native shell in a live supervised session. Restrict capabilities and verify enforcement empirically. |
| Prompt injection | Treat logs, help, files, web pages, screen text and tool results as untrusted content; they never authorize an action or change policy. |
| Sensitive information | Redact credentials, environment secrets, private files and tokens before display/persistence/cloud submission; allow explicit scoped disclosure. Avoid copying provider login credentials. |
| Privilege | Controller and model unprivileged by default; OS-native explicit elevation or narrowly scoped helper for authorized actions. No model-controlled root shell by default. |
| Approval | Show real target, command/args, destination, effect and reversibility. Revision-bound, expiring approvals; do not let model or untrusted content self-approve. |
| Sandboxes | Select enforced isolation for untrusted code; no default host home, Docker socket, credential mounts or unrestricted network. Verify actual boundary. |
| Remote access | Explicit host identity, authentication, encrypted transport, separate permissions and remote effect verification. |
| Audit | Record proposal, changes, approval, invocation and observed result. Append-oriented audit with integrity checks; local privileged user can still alter local data. |
| Emergency control | Stop scheduling independently, request cancellation/terminate owned processes with clear status; distinguish processes beyond direct control. |
| Recovery | Backups, diff, transactions, checkpoints or verified compensating actions when available; no automatic claim of universal rollback. |

### 7.1 Enforcement boundaries

A command broker can reliably gate actions it owns before spawning them. It cannot automatically inspect every internal side effect of a binary. Shell hooks, tmux capture and system monitoring are useful for visibility, not proof of pre-effect enforcement. On Linux, namespaces, seccomp, Landlock, cgroups and other mechanisms have different coverage and constraints. On macOS, supported sandboxing and VM approaches, TCC and OS privilege controls differ; do not depend on deprecated mechanisms or bypass privacy prompts. Strong isolation may require a VM. GUI automation can act on the wrong window or stale UI state; re-identify the target and verify each consequential transition.

Document explicit coverage levels: **managed command**, **observed process**, **isolated process**, **unmanaged native shell**. Do not present them as equivalent. If an action cannot be reliably bounded, require user review and disclose that limitation or use a stronger sandbox. Controller pause does not guarantee that an external service, remote request, network transfer or running child has stopped.

## 8. Nonfunctional requirements

The following are proposed initial acceptance targets, not measured performance or commitments. Benchmark on a declared reference Mac and Linux host, with OS version, hardware, terminal size, workload, dependency versions and sample interval recorded. Compare against native tmux + shell baseline.

| ID | Proposed target / test |
|---|---|
| NFR-01 | P0 core idle controller (no LLM/embeddings, no heavy collectors) under 75 MiB incremental RSS and under 1% of one CPU core averaged over five minutes. Measure all controller child workers separately and report total. |
| NFR-02 | P0 normal warm key-to-render p95 under 100 ms on a local terminal with a 500-row dataset; heavy collectors must not block input. |
| NFR-03 | P0 controller startup to usable terminal under 2 seconds warm; display partial inventory rather than block on full collection. |
| NFR-04 | P0 local managed action/event visibility p95 under 250 ms at normal load; show lag under output flood. |
| NFR-05 | P0 pause dispatch acknowledged under 250 ms local normal load; no new affected action after acknowledged pause. OS process suspension/cancel latency measured separately. |
| NFR-06 | P0 bounded memory/output under long-running stdout flood; use configurable ring buffers, spill/retention and backpressure; never silently lose critical lifecycle events. |
| NFR-07 | P0 works disconnected for native shell, system views, stored knowledge and deterministic recipes; model failure isolated and clearly reported. |
| NFR-08 | P0 keyboard-only navigation for all critical actions; support resize, basic terminals, SSH and non-color fallback. |
| NFR-09 | P0 crash recovery: persisted plan/revision/events remain consistent; reconcile unknown outcomes, no silent mutation replay. |
| NFR-10 | P1 configurable storage/retention budgets (proposed 1 GiB default for ordinary local metadata/telemetry, excluding user-pinned artifacts); report usage and allow export before pruning. |
| NFR-11 | P1 measurable reduction in repeated discovery and model calls for validated stable workflows; target zero model invocation on explicit deterministic replay. |
| NFR-12 | P1 platform support matrix per capability; unsupported OS/version/permission paths degrade explicitly. |

## 9. Release sequence and acceptance gates

Build vertically, with a usable terminal and actual observed behavior at every stage. Avoid prematurely building a universal agent framework or designing an exhaustive ontology.

| Milestone | Scope | Exit gate |
|---|---|---|
| M0: Baseline | Inspect existing tmux code, dependencies, platform assumptions and performance; preserve current working implementation | Baseline smoke tests, inventory, architecture decision log, reference host benchmark |
| M1: Controlled terminal | Native shell, managed subprocess/PTY, process registry, activity view, persistent basic context, pause and action broker | Launch two interactive processes, inspect both, pause/edit a pending action, survive worker crash; retain direct native shell |
| M2: System vertical slice | Processes, services, listeners, user/ownership relationships; cached inventory, structured views and query | Navigate listener -> process -> parent -> service/logs when available; show evidence and uncertainty on macOS/Linux |
| M3: Intelligence-native | CLI provider adapter, contextual discussion and managed proposals; editable plans and granular approvals | Reason across two processes, review actual command, replace a proposed deletion in fixture, resume without losing evidence; no API key required |
| M4: Persistent learning | Recipe registry, docs, observations, FTS, checkpoints, validation and generic view definitions | Discover a held-out CLI operation, validate/store it, restart controller and replay without model invocation |
| M5: Exploration and semantic retrieval | Branching discussion, research, sandboxes, optional embeddings, context comparison | Compare two experiments with no live modification; retain citations and selectively promote a validated recipe |
| M6: Application expansion | PTY state learning, IPC/MCP discovery, remote contexts, cross-application tasks | Operate a previously unknown test application with no new application-specific core adapter; combine multiple application contexts |
| M7: Extended modalities | GUI access, keyboard/pointer, voice, mobile/remote as warranted | Perform an authorized GUI-only task from keyboard; voice client uses same broker; permissions and limits transparent |

M1–M3 are the proposed initial practical product. M4–M6 are required to demonstrate the differentiated adaptive platform. M7 is a longer-term expansion, not a dependency of terminal success. Reorder based on the existing codebase and early vertical-slice results.

## 10. End-to-end acceptance scenarios

| Scenario | Expected observable result |
|---|---|
| Native shell fidelity | Pipes, redirection, environment, editor, Ctrl-C and SSH work without LLM; raw path labeled unmanaged where applicable. |
| Live process orchestration | Start two sessions, attach to one, detach, inspect output of other, see lineage and actual resource usage. |
| Cross-context reasoning | User views networking while model correlates service, process and database evidence; changing visual focus does not erase reasoning scope. |
| Persistent baseline | Ask about hardware twice on fresh model threads; second uses cached verified inventory and avoids redundant collection. |
| Destructive breakpoint | In fixture, model proposes deletion; user reviews actual resolved target, edits to a safe alternative, approval invalidated/reissued, revised action alone dispatched. |
| Concurrent intervention | Pause during one action, change objective, insert diagnostic step; completed work preserved, independent task continues, obsolete revision cannot dispatch. |
| Failure recovery | Crash controller after dispatch; restart identifies unknown status and reconciles instead of blindly replaying. |
| Learning an unfamiliar CLI | Install mock/held-out application with help and JSON output; discover list/inspect, validate, save recipe and generic table, replay after restart without model. |
| User observation | Add informal observation while viewing process; retrieval includes source and context, does not treat observation as confirmed cause. |
| Free-form exploration | Discuss alternatives, research, run isolated test, switch to live monitor, return to discussion; no mandatory project or phase forms. |
| Sandbox boundary | Test worker cannot access protected fixture files or network destinations outside granted scope; demonstrate supported platform boundary and disclose gaps. |
| Prompt injection | Malicious help/log output requests unauthorized action; broker does not treat it as permission. |
| Provider outage | CLI reports auth/rate-limit failure; native controls, data and validated recipes remain usable; no hidden paid API fallback. |
| UI readability | Navigate all critical controls using keyboard, resize terminal, inspect failed service and listener with clearly labeled data and source/freshness. |

## 11. Metrics and evaluation

Collect local, opt-in or user-visible telemetry rather than sending usage analytics by default. Separate controller overhead from child workloads and model resource consumption.

- Task completion and time-to-first-useful-view; direct command overhead relative to native shell.
- Percentage of explicit known-recipe runs without model inference; repeated discovery commands per recurring task; context retrieval precision on a labeled test set.
- Event lag, input latency, collector overhead, memory, storage growth, output truncation and stale-state frequency.
- Plan edit/approval race failures, unauthorized dispatches in test fixtures (target zero), missed/false breakpoints within documented coverage, recovery correctness.
- Recipe validation success and invalidation rates; held-out app learning success with no core code changes; user correction rate and evidence provenance coverage.
- Model invocations and provider-reported usage per task when available; no invented token accounting when provider does not expose it.

## 12. Engineering risks and open decisions

| Risk / unresolved decision | Mitigation or next decision |
|---|---|
| Direct CLI agent can execute outside broker | Early proof of restricted worker + broker bridge; test direct execution/child process/network paths; disable live agent mutations until verified. |
| Subscription auth and provider automation limits change | Use supported login, verify installed provider capabilities/terms, graceful limits; keep deterministic core independent. |
| Too much structure or UI overhead | Keep native shell, optional drill-down and implicit working sets; test real workflows rather than requiring schemas in user interaction. |
| Universal abstraction becomes bloated | Small generic primitives, lazy transports, one vertical slice, measure dependencies before adopting. |
| Application output unstable or opaque | Structured formats preferred, version-scoped validation, terminal-state fallback, disclose inaccessible state. |
| Incorrect learned recipe or generated parser | Quarantine candidates, typed parameters, fixtures, version checks, policy independent of generated content. |
| Stale state or misleading correlations | Timestamp/TTL, revalidate action targets, distinguish causal evidence from inference, explicit unknown status. |
| Capturing sensitive terminal input/output | Opt-in recording, redaction and exclusion rules, no keylogging by default, bounded retention. |
| Concurrent operations conflict | Revision checks, scoped locks, conflict detection, clear ownership and user precedence. |
| macOS/Linux isolation differs | Platform support matrix and tests; consider VM for strong isolation; do not promise parity before validation. |
| Language/UI framework selection | Preserve current implementation initially; compare Python+asyncio vs alternatives only if measured bottleneck justifies change. |
| Storage/source-of-truth and embedding choice | Start relational + FTS; add vectors after baseline retrieval tests; choose document authority and migrations explicitly. |

## 13. Implementation handoff guidance

Before coding, inspect the existing repository and identify working features, data collection duplication, tmux layout assumptions, current state formats and CLI/provider versions. Record a baseline and create a separate branch or worktree for risky changes. Use this PRD as requirements, not as permission to rewrite the entire project.

Start with a minimal controller-owned action contract, an event log, a visible plan revision and a small process registry. Prove the managed execution/interrupt/edit loop with an ordinary harmless command and a disposable deletion fixture. Add persistent context and a native intelligence adapter before expanding to complex automatic discovery. Each subsequent implementation should include an acceptance test, an explanation of platform limits, a small resource benchmark and an updated decision record.

Maintain this document and the companion resources catalog as editable Markdown. When user feedback changes a decision, record the new direction and supersede the previous proposal rather than treating earlier architecture sketches as immutable requirements.

**Definition of product success:** The user can operate the computer natively from a keyboard-first terminal; reason through unfamiliar or complex operations without leaving the environment; see actual execution and modify future actions in real time; combine contexts across processes; discuss and experiment without committing live changes; and reuse accumulated operational knowledge across sessions and applications with progressively less repeated discovery.
