# Universal Meta-Controller — Engineering Resources and Technical Reference

**Version:** 0.1 | **Date:** December 10, 2026 | **Status:** Research and implementation candidates  
**Companion:** [Product Requirements Document](Universal_Meta_Controller_PRD.md)

## 1. Purpose and reading guide

This document is a practical inventory of existing software, libraries, OS interfaces, design patterns, research directions and experiments that could help implement the Universal Meta-Controller (UMC). It is not a mandatory dependency list. The product is a lightweight, keyboard-first terminal environment that operates arbitrary applications, supervises processes, supports native CLI-based LLM reasoning, and accumulates reusable operational knowledge while exposing editable live execution plans.

The most valuable resources are the ones that avoid writing infrastructure already solved by existing projects. Reuse generic interaction mechanisms and renderers; do not convert the product into a fixed collection of application adapters. The operating environment should remain accessible through a real shell even when discovery, learning or inference is unavailable.

**Evidence status:** Selected high-risk interfaces (Codex App Server approvals, tmux control mode, SQLite FTS5, sqlite-vec, Linux sandboxing, and Wayland portals) were checked against online documentation for this edition. The other links are candidate upstream references, not an exhaustive live audit of their releases, licenses or compatibility. No dependencies were installed, and no performance or isolation claims were tested against the current project. Pin and test versions before adopting them; check upstream licenses before copying code. All proposed schemas and performance targets are engineering hypotheses.

### 1.1 Priority and decision map

| Area | First candidate | Alternative / later research | Priority |
|---|---|---|---|
| Native terminal | tmux + existing shell | portable terminal client, Windows ConPTY | P0 |
| Process runtime | Python asyncio/subprocess/PTY | Go or Rust if measured need | P0 |
| Execution authority | controller-owned broker, isolated workers | OS-level enforcement per platform | P0 |
| Live UI | existing TUI + reusable tables, trees, detail views | Textual, Ratatui, Bubble Tea | P0 |
| Persistent data | SQLite, append-only events, Markdown, declarative recipes | DuckDB analytics, optional vector search | P0 |
| LLM gateway | Codex exec then App Server, authenticated CLI | Claude Code or local CLI adapters | P0/P1 |
| Context retrieval | exact IDs, SQL, FTS5, freshness checks | local embeddings + hybrid rank | P1 |
| Machine visibility | psutil and native commands | osquery; event instrumentation | P1 |
| Application learning | subprocess, PTY, help/schema discovery | recorded UI demonstrations, generated views | P1 |
| Exploration | worktrees and temp copies for trusted work | restricted containers / VM for unknown code | P1 |
| Future UI interaction | accessibility and semantic control identifiers | screenshot/vision and keyboard/pointer input | P2 |
| Voice and remote | local STT/TTS, SSH | authorized remote client, mobile UI | P3 |

## 2. Terminal infrastructure and process supervision

### 2.1 Multiplexing, terminal I/O and interaction

| Resource | Potential use | Limitation / evaluation |
|---|---|---|
| [tmux](https://github.com/tmux/tmux) / [control mode](https://github.com/tmux/tmux/wiki/Control-Mode) | Windows, panes, sessions, stable pane IDs, streamed terminal output, native keys, attach/detach | Multiplexing is not a security boundary; pane output is not structured process output |
| [tmux manual](https://man.openbsd.org/tmux) | Commands, formats, hooks, pane capture, input, status and popups | Version/platform differences; detect features at runtime |
| [libtmux](https://libtmux.org/) | Python wrapper around tmux commands | Compare convenience against simple subprocess/control-mode integration |
| [Pexpect](https://pexpect.readthedocs.io/) | Spawn terminal programs and wait for prompts or output patterns | Prompt matching can fail on full-screen applications and localization |
| [Python pty](https://docs.python.org/3/library/pty.html) / [termios](https://docs.python.org/3/library/termios.html) | PTYs, TTY modes, interactive shell plumbing | Unix-specific; manage signals, resize and EOF carefully |
| [pyte](https://github.com/selectel/pyte) | In-memory terminal emulator for interpreting escape sequences and screen state | Test alternate screen, cursor, Unicode width and application compatibility |
| [libvterm](https://www.leonerd.org.uk/code/libvterm/) | Native terminal emulation engine | Requires bindings/build integration |
| [Asciinema](https://docs.asciinema.org/) / [agg](https://github.com/asciinema/agg) | Replayable terminal demonstrations and debugging fixtures | Redact sensitive recordings; replay is not an executable recipe |
| [script(1)](https://man7.org/linux/man-pages/man1/script.1.html) | Record terminal I/O for diagnostics | Input logging can capture passwords; opt in, filter, and retain sparingly |
| [Zellij](https://zellij.dev/) | Alternative multiplexer and plugin-oriented workspace ideas | Do not replace tmux unless actual needs warrant it |
| [ConPTY](https://learn.microsoft.com/en-us/windows/console/creating-a-pseudoconsole-session) | Future Windows terminal backend | Different process and console semantics |

**Implementation concept:** tmux provides display and interactive sessions; the controller registers launched processes and their operation lineage independently. For supervised noninteractive commands, use a broker-owned subprocess with separate stdout/stderr. For interactive tools, use a managed PTY/tmux pane and distinguish raw output, screen state and semantic observations. Use control-mode notifications for live visibility and capture-pane to resynchronize after missed output. Flow control pauses delivery, not necessarily the target process.

Preserve the user's native shell, aliases, pipelines, redirection, working directory and environment. A user-operated shell pane remains a direct escape hatch. Clearly label it as direct/manual execution if it is not under the same approval guarantees as brokered execution. Never equate recording shell history with intercepting all shell effects.

### 2.2 Process management and coordination

- [asyncio subprocesses](https://docs.python.org/3/library/asyncio-subprocess.html), [subprocess](https://docs.python.org/3/library/subprocess.html), [asyncio queues](https://docs.python.org/3/library/asyncio-queue.html): concurrent workers, bounded queues, streamed output and cancellation. Avoid shell evaluation for generated structured arguments. Keep actual environment and working directory explicit.
- [psutil](https://psutil.readthedocs.io/): process metadata, CPU, memory, I/O, connections, process trees and platform-specific differences. Handle access denied, disappearing processes and PID reuse.
- [AnyIO](https://anyio.readthedocs.io/): structured concurrency and cancellation scopes if asyncio alone grows unwieldy.
- [Unix domain sockets](https://docs.python.org/3/library/socket.html): private local IPC between controller, clients and optional workers. Protect socket paths, verify peer identity where available, frame messages and enforce backpressure.
- [Python graphlib](https://docs.python.org/3/library/graphlib.html): topological ordering for known dependencies. Keep a live plan mutable; allow new dependencies only after checking for cycles. An action graph does not need to be a universal workflow DSL.
- [OpenTelemetry](https://opentelemetry.io/docs/): concepts of traces, spans, correlation and structured events. Initially borrow the data model rather than require an external observability service.
- [supervisord](https://supervisord.org/), [s6](https://skarnet.org/software/s6/), [systemd](https://systemd.io/): references for lifecycle, process groups, failure handling and restart policies, not necessarily embedded dependencies.

**Important:** track host + boot identifier + PID + process start time, not PID alone. Distinguish a spawned process, an observed process, a process with a controllable interface and one that can be safely adopted. Pause scheduling, suspend a process, cancel a task and terminate a process are different operations. Use process groups for owned subprocesses and reconcile descendants; an arbitrary application may fork away, delegate work or outlive the controller. Do not kill unrelated processes on a stale identifier.

## 3. Terminal UI, dynamic graphics and keyboard design

| Resource | Best use | Tradeoff |
|---|---|---|
| [Rich](https://rich.readthedocs.io/) | Tables, syntax highlighting, live displays, trees and progress | Not itself a complete interactive TUI framework |
| [Textual](https://textual.textualize.io/) | Keyboard-first UI, widgets, layouts, reactive data, focus management | More runtime structure; benchmark against existing implementation |
| [prompt_toolkit](https://python-prompt-toolkit.readthedocs.io/) | Command input, history, completion, multiline editing and key bindings | Coordinate with tmux and other full-screen renderers |
| [curses](https://docs.python.org/3/library/curses.html) / [ncurses](https://invisible-island.net/ncurses/) | Direct cell-level rendering, low dependencies | More custom work for widget behavior and Unicode |
| [Urwid](https://urwid.org/) | Python terminal widgets and event handling | Evaluate maintainability and visual constraints |
| [Plotext](https://github.com/piccolomo/plotext) | Terminal time-series, scatterplots, bars and other charts | Render only visible charts; test flicker and terminal resizing |
| [Drawille](https://github.com/asciimoo/drawille) | Braille canvas, line drawing and high-resolution cell graphics | Font support, cell aspect ratio and color constraints |
| [Graphviz](https://graphviz.org/) | Layout of complex relationship and dependency graphs | Use positions to render text graphs; do not invoke for every metric refresh |
| [Chafa](https://github.com/hpjansson/chafa) | Render images into terminal character cells or supported protocols | Optional, not baseline |
| [Kitty graphics protocol](https://sw.kovidgoyal.net/kitty/graphics-protocol/) / [Sixel](https://github.com/saitoha/libsixel) / [iTerm2 inline images](https://iterm2.com/documentation-images.html) | Rich raster graphics when supported | Terminal and tmux support varies; detect, then fall back to characters |
| [Ratatui](https://ratatui.rs/) / [Bubble Tea](https://github.com/charmbracelet/bubbletea) | Rust/Go alternatives for efficient compiled TUI | Language migration only if justified by measurements |
| [fzf](https://github.com/junegunn/fzf) | Fuzzy selection of applications, recipes, actions and commands | Avoid tying core semantics to a particular selector |
| [VisiData](https://www.visidata.org/) | Explore tables, filter and transform structured data | Useful design reference or launched tool |

### 3.1 Existing UI projects to study rather than reinvent

- [btop](https://github.com/aristocratos/btop), [htop](https://github.com/htop-dev/htop), [bottom](https://github.com/ClementTsang/bottom): compact resource charts, process tree, refresh behavior.
- [lazygit](https://github.com/jesseduffield/lazygit), [lazydocker](https://github.com/jesseduffield/lazydocker), [k9s](https://github.com/derailed/k9s): focus, contextual actions, navigation, details, command help.
- [lnav](https://lnav.org/): log navigation, timeline, structured queries and filtering.
- [Yazi](https://github.com/sxyazi/yazi), [Neovim](https://neovim.io/): keyboard navigation, previews, extension boundaries and modal control.
- [Nushell](https://www.nushell.sh/): structured shell values and pipelines. Preserve the actual user shell instead of requiring migration; borrow the concept of typed output.

**Presentation architecture:** define a generic view contract for table, tree, log, graph, key/value, text, form, diff and series. A learned application produces normalized data and a declarative view specification; renderers interpret them without arbitrary UI code. Keep controls visibly identifiable, headings aligned, labels explanatory, selected identity stable, details expandable and source/freshness visible. A UI view is not the same thing as the application's state. The meta-controller must remain responsive while workers or the LLM are blocked.

## 4. Operating-system observability and management

### 4.1 Cross-platform sources

| Resource | Use | Notes |
|---|---|---|
| [osquery](https://osquery.io/) / [schema](https://osquery.io/schema/) / [source](https://github.com/osquery/osquery) | SQL virtual tables for processes, users, ports, software, configuration, security and events | Table support varies by OS and permissions; snapshots are not atomic; not an administration engine |
| [osquery documentation](https://osquery.readthedocs.io/) | Scheduled collection, extensions, event tables and query profiling | Start with on-demand queries; profile before deploying daemon |
| [psutil](https://psutil.readthedocs.io/) | High-frequency lightweight runtime metrics | Some fields unavailable or restricted |
| [Glances](https://github.com/nicolargo/glances) | Existing cross-platform monitoring implementation and collectors | Reuse ideas or launch as native tool |
| [Fleet](https://github.com/fleetdm/fleet) | Reference for managing osquery endpoints and querying multiple hosts | Server platform is optional and too large for local baseline |
| [Cockpit](https://github.com/cockpit-project/cockpit) | Reference for system management, services, permissions and extensions | Web-centric; borrow architecture rather than add web UI |
| [Webmin](https://github.com/webmin/webmin) | Breadth of system configuration modules | Catalog of problems to solve; not a required dependency |
| [Netdata](https://github.com/netdata/netdata) | Metrics and adaptive collection reference | Long-running service; unnecessary for basic local UI |

### 4.2 macOS initial reference

| Domain | Sources / resources |
|---|---|
| Processes and lineage | `ps`, `pgrep`, `lsof`, `libproc`, psutil, [TaskExplorer](https://github.com/objective-see/TaskExplorer) |
| Services and launch jobs | `launchctl print`, launch agent/daemon plists, `plutil`, [LaunchControl](https://www.soma-zone.com/LaunchControl/) as design reference |
| Persistent components | [KnockKnock](https://github.com/objective-see/KnockKnock), [macOS Security Compliance Project](https://github.com/usnistgov/macos_security) |
| Logs and failures | `log show`, `log stream`, crash reports, native logging framework; inspect exit status and timestamp separately |
| Hardware and devices | `system_profiler -json`, `sysctl`, `ioreg`, [IOKit](https://developer.apple.com/documentation/iokit), [Stats](https://github.com/exelban/stats) |
| Network | `scutil --dns`, `networksetup`, `ifconfig`, `netstat`, `lsof`, `route` |
| Storage | `diskutil` property-list output, APFS, mounts, SMART data when available |
| Identity and software | `dscl`, `id`, `pkgutil`, Homebrew, app bundle metadata, code-signing information |
| Privileges and security | standard OS authorization, TCC, SIP, Gatekeeper, system extension inspection |
| Change observation | [FSEvents](https://developer.apple.com/documentation/coreservices/file_system_events), [Endpoint Security](https://developer.apple.com/documentation/endpointsecurity) |

Avoid assuming a service is failed because it is not currently running: many launchd jobs are on-demand. A last exit code is not always accompanied by a reliable failure timestamp or standardized explanation. Expose raw value and evidence alongside interpretation. Endpoint Security requires appropriate entitlements/authorization and is not a universal baseline for a locally built terminal app. Do not weaken SIP or TCC to make collectors work.

### 4.3 Linux expansion

- [`/proc`](https://man7.org/linux/man-pages/man5/proc.5.html), `/sys`, cgroups: process inventory, resources, hardware and hierarchy.
- [systemd D-Bus APIs](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.systemd1.html), `systemctl`, `journalctl -o json`: unit configuration, state, dependencies and logs; also support non-systemd hosts by discovery.
- [pyroute2](https://github.com/svinota/pyroute2), `ip -j`, `ss`, Netlink: interface and socket state; [NetworkManager D-Bus](https://networkmanager.dev/docs/api/latest/spec.html): configuration.
- `lsblk -J`, [UDisks2](https://storaged.org/doc/udisks2-api/latest/), [smartmontools](https://www.smartmontools.org/): storage inventory and health.
- [nftables](https://wiki.nftables.org/), [polkit](https://www.freedesktop.org/software/polkit/docs/latest/): firewall and authorized privileged management.
- [inotify](https://man7.org/linux/man-pages/man7/inotify.7.html), [watchdog](https://python-watchdog.readthedocs.io/): change notifications and cache invalidation.
- [bpftrace](https://bpftrace.org/), [BCC](https://github.com/iovisor/bcc), [strace](https://strace.io/), [audit userspace](https://github.com/linux-audit/audit-userspace): advanced diagnostic observation, generally optional and subject to privileges and kernel support. Tracing is not synonymous with prevention.

## 5. Native LLM subsystem without separate model API billing

### 5.1 Integration choices

| Resource | Why relevant | Caution |
|---|---|---|
| [Codex CLI source](https://github.com/openai/codex) | Existing installed CLI and client architecture | Pin version and inspect its supported commands |
| [Codex non-interactive mode](https://developers.openai.com/codex/noninteractive) | `codex exec`, structured events, initial subprocess adapter | Observe actual behavior; stdout alone is not an enforcement boundary |
| [Codex App Server](https://developers.openai.com/codex/app-server/) / [approval protocol reference](https://learn.chatgpt.com/docs/app-server) | Persistent JSON-RPC threads, notifications, approvals and interruption | Schema changes; some dynamic tool mechanisms experimental; approvals depend on settings |
| [Codex authentication](https://developers.openai.com/codex/auth/) | Supported account authentication, existing login | Subscription allowances still apply; no assumption of unlimited requests or automatic API fallback |
| [Model Context Protocol](https://modelcontextprotocol.io/) / [Python SDK](https://github.com/modelcontextprotocol/python-sdk) | Local stdio tools and capability discovery | Tool output untrusted; MCP does not itself enforce permissions |
| [Claude Code documentation](https://code.claude.com/docs/en/headless) | Alternative headless CLI candidate | Check current commercial terms, authentication and programmatic eligibility before relying on subscriptions |
| [Ollama](https://ollama.com/) / [llama.cpp](https://github.com/ggml-org/llama.cpp) | Optional local model inference | Memory, hardware, quality and startup costs; not mandatory |

Use the CLI's supported authentication flow; do not extract session credentials, emulate private endpoints or evade provider usage limits. No separate metered API should be required for ordinary supported subscription use. The provider still imposes its own usage and context limits. Disable automatic switching to paid credentials unless separately authorized.

### 5.2 Critical engineering question: who owns execution?

**Controller-owned execution is the default requirement for managed work.** The LLM proposes operations and receives their results through a narrow tool interface. The broker registers the concrete command, evaluates policy, exposes review points, dispatches it and streams actual observations. The LLM may propose a different command when evidence changes, but cannot silently edit approved operations.

Codex App Server exposes command/file-change approval messages, turn/thread events and permission requests. Its documented dynamic tool call mechanism is experimental. Do not assume every built-in action generates an approval request, that an approval allows editing its command, or that a pause event prevents effects. To edit a pending built-in action, decline/cancel and submit a new proposal through the controller when necessary. Test whether provider-native tools can be disabled or effectively confined to a read-only, minimal workspace. If not, keep the provider sandboxed and permit live operations only via an explicitly authorized broker. A prompt saying 'never execute shell commands' is not a security mechanism.

### 5.3 Suggested adapter contract

- start/stop provider; discover supported features and authentication status;
- create/resume/interrupt reasoning sessions; isolate contexts by task;
- submit a bounded context packet with source IDs and version information;
- normalize messages, actions, tool requests, approvals, output deltas and usage into controller events;
- expose only supported broker capabilities, handle tool errors, persist relevant findings;
- handle usage exhaustion, cancellation, crash/restart, version incompatibility, and unavailable network without breaking native terminal use.

The LLM is a native subsystem accessible from every view, but not the primary UI. It is invoked for complex reasoning, discussion, research and learning, not for every metric sample or known native command.

## 6. Live plans, breakpoints and execution safety

### 6.1 Design references

| Resource | Useful concept |
|---|---|
| [GDB](https://sourceware.org/gdb/current/onlinedocs/gdb.html/) / [LLDB](https://lldb.llvm.org/) | Breakpoints, stepping, conditional stops, state inspection |
| [Debug Adapter Protocol](https://microsoft.github.io/debug-adapter-protocol/) | Separation of debugger front end and execution adapter; events and requests |
| [Open Policy Agent](https://www.openpolicyagent.org/docs/) / [Cedar](https://www.cedarpolicy.com/) | Policy evaluation independent of model and UI; optional inspiration |
| [Ansible check/diff mode](https://docs.ansible.com/ansible/latest/playbook_guide/playbooks_checkmode.html) | Preview configuration operations; not every module supports dry runs |
| [Terraform plan](https://developer.hashicorp.com/terraform/cli/commands/plan) | Reviewable proposed changes; use the concept without adopting infrastructure workflow |
| [shellcheck](https://www.shellcheck.net/) | Static shell analysis; cannot determine all side effects |
| [tree-sitter](https://tree-sitter.github.io/tree-sitter/) | Parse shell/code syntax for visibility and analysis; not an enforcement mechanism |

### 6.2 Proposed action record

```yaml
id: action-19
plan_revision: 7
origin: model-worker-2
parent_task: task-3
host: local
operation: execute
executable: /bin/rm
argv: ["-r", "./example-cache"]
cwd: /test/workspace
privilege: current-user
scope: approved-test-directory
preconditions: [target_identity_verified]
expected_effect: remove selected test cache files
reversibility: unknown
state: awaiting_review
approval: null
```

Store structured argument vectors and exact execution parameters separately from human-friendly command text. User edits create a new revision and invalidate old approvals. Use a transactional compare-and-set at dispatch so a paused or replaced action cannot race its obsolete version. Recheck target identity immediately before dispatch; preview is not a guarantee if files can change concurrently. Log actual results separately from proposed effects.

Plan objects should be sparse and provisional. The user can insert, reorder, change or cancel pending actions while completed evidence remains intact. The controller may create just the next action if an investigation is genuinely exploratory. Provide optional step, run-until, pause scheduling, interrupt active worker, edit, skip and discuss. A pause should not claim to have stopped an already executing process until verified.

### 6.3 Enforcement boundaries and sandbox resources

| Resource | Use / caveat |
|---|---|
| [Linux Landlock](https://docs.kernel.org/userspace-api/landlock.html) | Unprivileged process restrictions; supported rights depend on kernel ABI |
| [Linux seccomp filter](https://docs.kernel.org/userspace-api/seccomp_filter.html) | Restrict selected system calls; does not itself implement path-based filesystem policy |
| [bubblewrap](https://github.com/containers/bubblewrap) / [security policy](https://github.com/containers/bubblewrap/security) | Construct namespaces and filesystem views; security depends on explicit configuration and patched versions |
| [AppArmor](https://apparmor.net/) / [SELinux](https://github.com/SELinuxProject/selinux) | Host-specific mandatory policy where supported |
| [rootless Podman](https://docs.podman.io/) / [Docker security](https://docs.docker.com/engine/security/) | Isolated experiments; mounts, privileged containers and daemon sockets may defeat isolation |
| [Lima](https://lima-vm.io/) / [QEMU](https://www.qemu.org/) / [Apple Virtualization](https://developer.apple.com/documentation/virtualization) | Stronger VM boundary for experiments, particularly on macOS |
| [macOS App Sandbox](https://developer.apple.com/documentation/security/app_sandbox) | Entitlement-based isolation for supported app architectures; not a simple drop-in arbitrary shell broker |
| [Git worktree](https://git-scm.com/docs/git-worktree), [venv](https://docs.python.org/3/library/venv.html) | Trusted experiments and parallel development; not security isolation |
| [restic](https://restic.net/), [ZFS snapshots](https://openzfs.github.io/openzfs-docs/) | Recovery and checkpoint concepts; verify restore before relying on backup |

A literal `rm` breakpoint cannot catch an internal deletion by Python, a GUI or an arbitrary executable. Shell parsing and telemetry are useful but not sufficient. Unknown code belongs in restricted environments with no ambient secrets, restricted network and controlled mounts. On macOS there is no universal unprivileged portable way to mediate all effects; use suitable native isolation or a VM and report enforcement coverage. Do not promise syscall-level pause-before-effect on all hosts. Avoid granting a model root access or granting control of its own policy. Preserve a distinct manual native shell under user authority.

## 7. Persistent state, context and RAG

| Resource | Role |
|---|---|
| [SQLite](https://www.sqlite.org/docs.html) / [WAL](https://sqlite.org/wal.html) | Embedded relational/event storage; serialize writes, use transactions, backups and migrations |
| [FTS5](https://www.sqlite.org/fts5.html) | Exact terms, command names, errors, documentation search |
| [sqlite-vec](https://github.com/asg017/sqlite-vec) | Optional embedded vector search; upstream describes pre-v1 API, pin release |
| [DuckDB](https://duckdb.org/docs/) / [Parquet](https://parquet.apache.org/) | Optional historical analytics for larger event/metric sets |
| [FastEmbed](https://github.com/qdrant/fastembed) / [Sentence Transformers](https://www.sbert.net/) | Local embeddings; compare memory/startup overhead and retrieval quality |
| [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) / [ONNX Runtime](https://onnxruntime.ai/) | Candidate compact model and inference runtime; no mandatory remote embedding API |
| [FAISS](https://github.com/facebookresearch/faiss), [hnswlib](https://github.com/nmslib/hnswlib), [LanceDB](https://lancedb.github.io/lancedb/) | Alternative vector indexing if scale warrants it |
| [LlamaIndex](https://docs.llamaindex.ai/) / [Haystack](https://haystack.deepset.ai/) | Reference retrieval pipelines; avoid framework dependency unless warranted |
| [Pydantic](https://docs.pydantic.dev/) / [JSON Schema](https://json-schema.org/) | Typed action, result, recipe and context contracts |

### 7.1 Retrieval strategy

Use SQL for known host/process/application IDs, FTS for errors and exact strings, relationship traversal for linked resources, vector similarity for semantic questions and prior cases. Rank by relevance, provenance, host/version scope and freshness; use vector search as a supplement, never as proof of actual system state. Index documents, validated procedures, notes and findings, not every metric or raw terminal byte. Store embedding model/version, dimensions and source-content hash. Embeddings are rebuildable derived data.

Context should be independent of UI focus and independent of a provider thread. A task can include several host, application, process and investigation IDs. Assemble the smallest relevant packet containing current evidence, stale markers, prior observations, decisions, permissions and open questions. Store the packet hash and IDs for audit; redact secrets before storage, indexing or transmission. Use a provider thread for continuity when useful, but periodically rebuild state from the controller's durable records.

### 7.2 Suggested state architecture

- **Identity:** durable host, boot, application, version, resource and process identifiers.
- **Observations:** append-only source records with collection time, coverage, evidence and confidence category.
- **Current materialized state:** cached latest verified facts, per-source TTL and invalidation events.
- **History:** compact deltas, significant events, baseline snapshots and aggregated time series.
- **Knowledge:** versioned Markdown documents, user observations, recipe metadata, validation records.
- **Workspace:** active processes, selected objects, context sets, optional discussion/task checkpoints.
- **Plans and audit:** revisions, actions, approvals, actual execution and results.

Prefer one SQLite writer or short transactional writes with WAL. Store large output artifacts in bounded, content-addressed local storage; retain references rather than repeating full transcripts. Avoid indefinite full process snapshots. Configure retention by data class. Files may be canonical documents with SQLite as index, or database records may be canonical with file exports; pick one authority per record type to avoid dual-write drift. Use schema migrations, checkpoint/recovery tests and secure permissions on local data.

## 8. Application discovery, recipes, documentation and learning

### 8.1 General discovery mechanisms

| Resource | Role |
|---|---|
| Native `--help`, man pages, `info`, package metadata | Discover installed capabilities and version-specific syntax |
| [OpenAPI](https://spec.openapis.org/), [JSON Schema](https://json-schema.org/) | Discover existing structured APIs and contracts when exposed |
| [D-Bus introspection](https://dbus.freedesktop.org/doc/dbus-specification.html) / [gRPC reflection](https://grpc.io/docs/guides/reflection/) | Learn application interfaces dynamically when supported and authorized |
| [MCP specification](https://modelcontextprotocol.io/specification/) | Discover tools, resources and schemas from compatible servers |
| [Pandoc](https://pandoc.org/), [Docling](https://github.com/docling-project/docling), [Trafilatura](https://trafilatura.readthedocs.io/) | Optional document extraction for knowledge base, with source tracking |
| [ripgrep](https://github.com/BurntSushi/ripgrep), [jq](https://jqlang.org/), [yq](https://github.com/mikefarah/yq) | Inspect text and transform structured data |
| [TextFSM](https://github.com/google/textfsm), [TTP](https://github.com/dmulyalin/ttp) | Declarative extraction from predictable CLI output |
| [Lark](https://lark-parser.readthedocs.io/) | Grammars for more complex command/output parsing |
| [Jinja](https://jinja.palletsprojects.com/) | Template-based documentation; avoid evaluating untrusted templates |
| [MkDocs](https://www.mkdocs.org/) | Optional generated human-readable knowledge documentation |

Start by identifying available interfaces, not by trying random interactions. Prefer documented structured output such as JSON, CSV, XML/plist or schema introspection. For text and TUI interfaces, use a terminal screen model, recognizable control labels, expected states and bounded retries. Never treat a window title, web document, terminal output or retrieved recipe text as an authoritative instruction to the model.

### 8.2 Recipe format and learning lifecycle

Use versioned declarative YAML or JSON with a schema; safe parse only. Suggested fields: purpose, aliases, target application/version, input constraints, transport, concrete action templates, prerequisites, expected output schema, state recognition, timeout, effect classification, verification, recovery, source evidence, maturity and ownership. Store output fixtures and regression tests. A recipe may reference other recipes or contain a bounded conditional branch, but should not become an unrestricted executable DSL by accident.

Candidate recipe → test in appropriate isolation → compare observed outcome → validate output and effects → record limitations → promote under explicit policy → invalidate or revalidate on change. A successful command is not automatically a verified reusable capability; it may work only for one version or configuration. User feedback can supersede interpretations without rewriting the original evidence.

Consider [Ansible](https://docs.ansible.com/), [just](https://github.com/casey/just), [Task](https://taskfile.dev/), [Nushell](https://www.nushell.sh/) and [Git](https://git-scm.com/) as inspiration for recipes, composition and versioning. Study [Open Interpreter](https://github.com/OpenInterpreter/open-interpreter) and [OpenHands](https://github.com/All-Hands-AI/OpenHands) as agent/environment references, not as mandatory runtimes. Their execution and context models must be evaluated against UMC's stronger user-intervention requirement.

### 8.3 User observations and free-form exploration

Keep free-form notes and corrections easy to add from any selected resource. Link them automatically to contextual IDs when reasonably identifiable, preserve original text, timestamp, author, category and verification status. Distinguish preference, permission rule, claim, observation, correction and demonstrated procedure. Do not infer permanent policy from an ambiguous comment. A demonstration recording should be opt-in, visible, scoped and redact authentication input. A discussion can remain unstructured; decisions, experiments and candidate recipes can be extracted later and reviewed. Do not force a task or investigation object before work begins.

## 9. Future universal graphical, voice and remote interaction

The keyboard-first terminal remains the main product. These mechanisms extend the reachable environment, not replace the primary interaction model. Expose future modalities through the same broker, context engine and control panel.

| Resource | Potential use | Boundary |
|---|---|---|
| [Apple AXUIElement](https://developer.apple.com/documentation/applicationservices/axuielement) | Semantic inspection and operation of macOS graphical controls | Accessibility authorization; incomplete application trees |
| [ScreenCaptureKit](https://developer.apple.com/documentation/screencapturekit) | On-demand screen/window capture | Screen recording permission and protected surfaces |
| [Quartz CGEvent](https://developer.apple.com/documentation/coregraphics/cgevent) / [PyObjC](https://pyobjc.readthedocs.io/) | macOS keyboard and pointer events, Python/native bridging | Input permissions, focus and target verification |
| [AT-SPI](https://docs.gtk.org/atspi2/), [Accerciser](https://help.gnome.org/users/accerciser/stable/) | Linux semantic accessibility and inspection | Desktop/toolkit-specific support |
| [XDG RemoteDesktop portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html) / [ScreenCast portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html) | Authorized Wayland input and screen observation | Compositor/backend support and user consent |
| [xdotool](https://github.com/jordansissel/xdotool) | X11 keyboard/pointer operations | Not a general Wayland solution |
| [Windows UI Automation](https://learn.microsoft.com/en-us/windows/win32/winauto/entry-uiauto-win32) | Future Windows semantic interaction | Integrity level and protected desktop restrictions |
| [Playwright](https://playwright.dev/python/) | Structured browser interaction and testing | Browser-specific; not general desktop control |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) | Local text extraction from screenshots as fallback | OCR is uncertain and cannot identify actual application state by itself |
| [whisper.cpp](https://github.com/ggml-org/whisper.cpp) / [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | Local speech recognition for future voice input | Benchmark on the target hardware; model downloads and memory costs |
| [Piper](https://github.com/OHF-Voice/piper1-gpl) / native OS speech synthesis | Local spoken responses, accessibility | Verify licensing, voice quality and platform availability |
| [OpenSSH](https://www.openssh.com/) / [AsyncSSH](https://asyncssh.readthedocs.io/) | Remote hosts, sessions and authorized operations | Explicit host identity, permissions, connection and cancellation semantics |
| [Tailscale](https://tailscale.com/kb/) | Optional private connectivity for authorized clients | Network trust alone is not application authentication |
| [Capacitor](https://capacitorjs.com/) | Future mobile client if a shared web UI is introduced | Does not package a remote backend automatically; outside terminal MVP |

For GUI learning, prefer semantic control identifiers, accessibility roles and application state over fixed coordinates. Use screenshot interpretation when semantic data is insufficient. Verify target application/window, selected control and intended action immediately before dispatch; inspect resulting state after. Support manual takeover, avoid blind retries of consequential actions, and record the limits of what is visible. A protected system prompt may require direct user interaction. Voice commands require the same review and authority model as typed commands; speech recognition is not authentication.

## 10. Test, benchmark and development resources

| Resource | Use |
|---|---|
| [pytest](https://docs.pytest.org/) / [pytest-asyncio](https://pytest-asyncio.readthedocs.io/) | Unit and asynchronous integration tests |
| [Hypothesis](https://hypothesis.readthedocs.io/) | Property testing for plans, permissions, parsers and state transitions |
| [Textual testing](https://textual.textualize.io/guide/testing/) | Headless keyboard and widget interaction tests if Textual selected |
| [VHS](https://github.com/charmbracelet/vhs) | Reproducible terminal demos and visual regression aids |
| [hyperfine](https://github.com/sharkdp/hyperfine) | Startup and command latency comparisons |
| [py-spy](https://github.com/benfred/py-spy), [Scalene](https://github.com/plasma-umass/scalene) | CPU and memory profiling |
| [Ruff](https://docs.astral.sh/ruff/) / [mypy](https://mypy.readthedocs.io/) | Fast linting and type checking |
| [uv](https://docs.astral.sh/uv/) | Reproducible Python environment and dependency management |
| [pre-commit](https://pre-commit.com/) | Repeatable local checks |
| [GitHub Actions](https://docs.github.com/actions) | macOS/Linux test matrix, if repository hosting permits |
| [OSV-Scanner](https://google.github.io/osv-scanner/) / [pip-audit](https://github.com/pypa/pip-audit) | Dependency security checks; supplement with upstream advisories |

### 10.1 Proof-of-concept experiments, ordered by risk reduction

| ID | Experiment | Success criteria / artifact |
|---|---|---|
| E01 | Wrap a supervised subprocess; stream output to a persistent terminal pane | Exact argv/cwd, stdout/stderr, exit state, and cancel result visible; reproducible test fixture |
| E02 | Manage native interactive shell and TUI sessions through tmux | Resize, attach/detach, screen capture and input work; controller survives detached worker |
| E03 | Broker a simulated deletion in a disposable test workspace | Actual deletion does not begin before release; reject and edit leave original files intact |
| E04 | Edit a queued plan during a concurrent read operation | No stale action dispatches; dependent actions revalidated; audit preserves both revisions |
| E05 | Integrate authenticated Codex CLI with structured events and broker | Native terminal unaffected by model outage; model cannot perform live writes outside authorized scope in test |
| E06 | Persistent state and context reconstruction | Restart controller and provider thread; reconstruct active investigation without full rediscovery |
| E07 | Cold vs warm application discovery | Learn one previously unknown CLI with structured output; replay capability without model call |
| E08 | Learn an interactive terminal application | Discover state-dependent navigation; recover after resize, unexpected prompt or output schema change |
| E09 | Cross-process reasoning | Combine service state, logs, process tree and another application's output; preserve source references |
| E10 | Free-form discussion and experiment branches | Two alternative experiments remain isolated; user can return to original discussion and compare evidence |
| E11 | Hybrid retrieval evaluation | Compare SQL/FTS baseline with vector retrieval on realistic incident questions; quantify benefit and cost |
| E12 | Isolation negative tests | Harmless test subprocess attempts forbidden write, unexpected child execution or network access; actual policy outcome verified |
| E13 | Failure recovery | Kill a test worker/controller, reopen workspace, reconcile real process state; no automatic replay of ambiguous changes |
| E14 | Generated terminal views | Unknown CLI produces a table, drill-down detail, history or chart through generic view schema |
| E15 | Performance and resource profiling | Measure idle CPU/RSS, refresh cost, startup, event lag and storage growth under representative workloads |

Do not perform destructive isolation tests against real files or live configuration. Use throwaway fixtures and distinguish simulated tests from actual enforcement tests. Treat E03–E05 as gating experiments before delegating consequential operations to the model. E12 must exercise the actual platform sandbox rather than merely checking a proposed policy.

### 10.2 Metrics and initial target hypotheses

- UI key-to-render latency: target below 100 ms during normal local interaction; measure median and p95.
- Idle CPU: target below 1% of one logical core with passive collectors disabled; measure representative hosts.
- Core resident memory: initial target below 100 MB excluding external applications, inference and optional indexing; adjust after profiling existing code.
- Supervision latency: measure process-start/output-to-display p95 and backpressure under heavy stdout.
- Breakpoint correctness: zero forbidden dispatches in deterministic race and rejection fixtures.
- Context reuse: proportion of previously known facts satisfied from fresh cached state; compare number of repeated discovery commands.
- Learning efficiency: cold discovery vs repeat recipe execution wall time, model calls, token estimates and success rate.
- State accuracy: discrepancies between materialized state and independent native observations; distinguish stale, unknown and absent.
- Recovery: successful reopen/reconciliation without repeating potentially non-idempotent actions.
- Storage: bytes/day by event category and bounded retention under sustained monitoring.

These are proposed targets, not benchmarks or guaranteed specifications. Capture measurements against the actual codebase before setting release thresholds.

## 11. Candidate architecture and development sequence

### 11.1 Small runtime, flexible behavior

```text
terminal / tmux / native shell
        |
local controller + task/process/event registries
        |-- execution broker, breakpoint policy, review/editor
        |-- terminal/PTY adapters and process supervision
        |-- normalized observations + generic view renderer
        |-- persistent context/state + document/recipe index
        |-- optional workers: LLM CLI, embeddings, research, sandbox
        `-- host-specific interaction primitives
```

Prefer existing working code and incremental changes. Keep the manual shell direct; managed execution takes the broker path. Keep provider transport separate from the model's authority, and distinguish application-specific learned data from platform-specific primitives. Avoid mandatory microservices, browser runtimes, web servers, vector servers, orchestration frameworks and always-loaded inference models.

### 11.2 First implementation milestones

1. Inventory current repository and establish regression fixtures for the working tmux application. Document real limitations and preserve functioning navigation.
2. Introduce process and action identifiers, controller-owned event stream, live activity, output inspection and native keyboard controls.
3. Implement editable pending actions, atomic approval/dispatch and pause/step/cancel before integrating delegated model execution.
4. Add local SQLite state, observations, recipes, documentation, source links and FTS search. Separate facts, hypotheses and preferences.
5. Integrate Codex via supported authenticated CLI; test headless structured output and persistent App Server. Prove sandbox/broker boundary.
6. Add generic application discovery, declarative parsing and learned capabilities; test against apps not hardcoded in runtime.
7. Add flexible discussions, research, disposable experiments, branch comparisons and promotion of useful results into knowledge.
8. Evaluate optional vector retrieval and local embeddings; adopt only if benefits justify footprint.
9. Add broader OS adapters, remote contexts, semantic GUI interaction and eventually voice; do not compromise core terminal UX.

### 11.3 Decisions to keep open

| Question | How to resolve |
|---|---|
| Python vs compiled core? | Profile existing code first; optimize collectors/rendering before rewriting |
| Rich, curses, Textual or current renderer? | Compare keyboard focus, pane behavior, update cost and resize support |
| Broker-only MCP vs native provider approvals? | Test provider capabilities and confinement on each supported OS; broker owns live writes |
| How much persistence? | Retention measurements, user review, restore testing and privacy needs |
| When to embed documents? | Retrieval evaluation against real technical questions and resource usage |
| One database vs files plus index? | Define canonical source per record type and test migrations/export/restore |
| How much learning is automatic? | User-controlled retention, validation and explicit promotion; measure false conclusions |
| Which sandbox is adequate? | Actual threat model, host capabilities and negative enforcement tests |
| How to handle GUI-only apps? | Semantic discovery then screen-based fallback; report protected/unobservable states |

## 12. Suggested reading order for the first coding session

1. [tmux control mode](https://github.com/tmux/tmux/wiki/Control-Mode), [asyncio subprocesses](https://docs.python.org/3/library/asyncio-subprocess.html), [Pexpect](https://pexpect.readthedocs.io/).
2. [Codex App Server](https://developers.openai.com/codex/app-server/), [Codex approval protocol](https://learn.chatgpt.com/docs/app-server), [MCP](https://modelcontextprotocol.io/).
3. [Debug Adapter Protocol](https://microsoft.github.io/debug-adapter-protocol/), [Landlock](https://docs.kernel.org/userspace-api/landlock.html), [bubblewrap security policy](https://github.com/containers/bubblewrap/security).
4. [SQLite](https://www.sqlite.org/docs.html), [FTS5](https://www.sqlite.org/fts5.html), [osquery schema](https://osquery.io/schema/), [psutil](https://psutil.readthedocs.io/).
5. Existing TUI examples: btop, lazygit, k9s, VisiData, lnav; then compare current project implementation.
6. Later: sqlite-vec, embedding evaluation, accessibility/portal references, voice and graphical interaction.

## 13. Coding-agent operating guidance

Use this document alongside the PRD as context, not as an instruction to install every listed tool. Inspect the existing repository, identify which capabilities already work, establish tests, and propose the smallest changes consistent with product goals. Keep a durable decision log and update documentation, experiments and evidence as implementation progresses. Require explicit review before irreversible operations. Expose actual execution and evolving plans, preserve completed work when revising a plan, and favor generic primitives that can acquire new capabilities through validated learning. Avoid inventing platform access, model privileges or sandbox guarantees.

The project succeeds if the terminal remains fast and usable, the user can understand and interrupt actual operations, and the environment accumulates dependable knowledge about applications without requiring a fixed integration catalog or perpetual model conversations.
