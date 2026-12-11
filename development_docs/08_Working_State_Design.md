# 08 · Working State: the collection plane

Status: draft for owner approval · Dec 11 2026 · Background in `07_Brainstorm_Log.md` §2a

## 1. Why

When Claude is given an ordinary task, such as moving a directory, it first spends about 20 seconds getting oriented. It runs dozens of commands, writes small scripts and pieces the results together, because it doesn't know the computer it's on. In the owner's words, the fix is to "have that avaiable already and the current state of the computer details the hisotry giving context so you dont have to build it."

**What LucyTop and Lucy Claude are:**
- LucyTop is the universal control plane, and it must lay over whatever computer it's installed on.
- Lucy Claude is the AI interface to that control plane. It is the base, but its work isn't always about the machine. Often it's coding a project, and the machine is just the workbench. Sometimes the work is on a remote connection.

**The core idea:** the knowledge lives in LucyTop, not in Claude's conversation.

The owner calls this a **collection plane**: one layer that collects everything once, which every view and panel draws from.

## 2. Where we are

| Part | How it gets its data today |
|---|---|
| Home (F2) and Rail (F6) | Each runs `overview()` with its own `lucy_metrics.Samples`. That's two schedulers and two copies of the same jobs |
| Connections (F3) | `lucy_connections.collect()` in its own loop |
| Lucy Claude `snapshot` / `report` | Starts `lucytop.py --snapshot`, which runs every job again from scratch |
| Lazy | `Machine.md`, rebuilt in the background after each non-trivial command (`lazy_machine.schedule`) |
| Experience | Runbook (Markdown), `catalog.sqlite3` (examples and advice), Lazy conversations. Each is separate |

**What helps:**
- Every dashboard job already returns the same shape, a list of `(label, value)` rows.
- Job intervals already live in `config/lucytop.yaml` under `intervals.jobs`.

**What's missing:**
- Only `lucy_connections.sensors_probe` checks the OS. About 14 files call macOS tools directly.
- There's no remote support, and there's no history of changes.

## 3. Goals, non-goals, anti-goals

**Goals**
1. **Single collection.** Each piece of machine state is collected by one process. Everything else reads it.
2. **Ready orientation.** Lucy Claude starts a task with the machine's state and recent changes already available, and pulls more only when the task needs it.
3. **Every reading says how old it is.** Readers can tell fresh from stale. A stale reading is never silently passed off as current.
4. **History.** The store keeps what changed and when ("what changed since yesterday", "what was different before it broke").
5. **Any computer.** Collection sits on a platform layer. The common part (processes, CPU, memory, disks, network) uses psutil. OS-specific detail sits in adapters.
6. **Remote machines.** A computer reached over SSH can be read through the same store, without installing anything on it.
7. **Experience grows.** User observations and findings join the runbook as lasting knowledge.

**Non-goals (for now)**
- A vector database or embeddings. Plain SQL and full-text search come first.
- Full Linux or Windows parity for the macOS-only detail views.
- Giving other Claude Code sessions (outside LucyTop) the briefing. The design shouldn't prevent it later.
- Learning how to drive unfamiliar apps (later PRD phases).

**Anti-goals: these count as failure even if the code works**
- The collector uses more CPU than Home and Rail together do today.
- Claude trusts old data without knowing its age.
- Lazy or Lucy Claude stops working when the LucyTop dashboard isn't running.
- Any host, device or path gets hard-coded.
- Secrets end up in the store. Process command lines and environment variables can carry them.

## 4. Approaches considered

| | Approach | Trade-off | Outcome |
|---|---|---|---|
| A | **One collector process writes a shared SQLite store; everything else reads it** | Most work, and every reader has to move over. It's the only option that unifies collection, makes LucyTop the control plane, and carries remotes and other OSes | **Chosen by the owner** |
| B | Each pane keeps its collectors and writes what it gets into the store; Lucy Claude reads the store first | Least disruption, but collection stays duplicated, no one owns freshness, and it can't reach remote machines | Rejected |
| C | Only a periodic briefing file for Lucy Claude | Quickest win against the warm-up, but unifies nothing | Rejected (its briefing idea lives on inside A) |

## 5. Design

### 5.1 Parts

```
 platform adapters ─┐
  (psutil common,   │      ┌──────────────┐      readers
   darwin, ssh)     ├────▶ │  collector   │ ───▶ state.sqlite3 ───▶ Home / Rail / Connections
 job registry      ─┘      │ (one per     │                     ├─▶ lucy_mcp (snapshot, brief, changes)
  (config)                 │  machine)    │                     ├─▶ Lazy (Machine.md from store)
                           └──────────────┘                     └─▶ CLI (--snapshot)
```

### 5.2 Collector
- **What it is:** the existing `Samples` scheduler, lifted out of the viewers into its own process, `lucytop.py --collector`.
- **Single instance:** guaranteed with an `fcntl` lock in the data folder. The existing `machine.lock` shows the pattern.
- **Always running, but it can be turned off (owner decision, Dec 11).**
  - It runs as a light per-user login service: a launchd LaunchAgent on macOS, a systemd user unit on Linux. It is not a root daemon.
  - With no one watching, it runs only `state` jobs, at a floor cadence from config (minutes, not seconds). It speeds up to the full `intervals.jobs` rates while a view or client registers demand.
  - Control commands are `lucytop.py --collector on|off|status`. `on` installs and loads the service; `off` unloads and removes it. `status` is also shown in the dashboard. The setting is `collector.background: true` in `config/lucytop.yaml`.
  - When the service is off, LucyTop runs the collector as a hidden tmux window only while the dashboard is open. Without either, the one-shot fallback below applies.
  - In every case, gaps in history are recorded, so `brief()` and `changes()` say "no data from … to …" rather than implying nothing changed.
- **Startup:** `main_page()` and `restore_main()` make sure a collector is alive. They check the service first, and start the tmux-window collector if the service is off. They also restart it if it has died.
- **Liveness:** a heartbeat row lets readers tell whether a collector is running.
- **Cadence:** each job runs at its interval from `intervals.jobs`.
  - Jobs nobody is reading slow down by a configured factor, or stop.
  - Readers register what they show in a `demand` table, with a short time-to-live. This is how "CPU every 2 s while watched" is achieved.
- **Fallback:** if no collector is alive, a reader that needs data, such as `--snapshot`, the MCP server or standalone Lazy, collects the jobs it needs once, writes them to the store, and carries on.
  - Nothing breaks without the dashboard.
  - The lock keeps two writers from colliding.

### 5.3 Store: `state.sqlite3` in the data folder
- **File settings:** WAL mode, one writer, file kept 0600 (`lazy_baseline.private`).
- **Tables (indicative):**

  | Table | Holds |
  |---|---|
  | `hosts` | id, name, kind (`local` or `ssh`), platform, last_seen |
  | `latest` | host, job, collected_at, expires_at, rows (JSON), extra (JSON, e.g. `WorkloadRows.usage`), error, source |
  | `history` | host, job, at, rows hash, rows, written only when the content changes |
  | `changes` | host, job, at, kind (added, removed, changed), label, before, after: row-level differences between successive readings |
  | `demand` | reader, host, job, until |
  | `heartbeat` | collector pid, host, at |
  | `cursors` | client (e.g. `lucy-claude`), host, last change seen, so a briefing can say "since you last looked" |
  | `observations` | id, host, subject, text, source (user or claude), at, status (unverified, confirmed, superseded), supersedes |

- **Retention:** configured in `config/lucytop.yaml` (e.g. keep history 14 days, changes 30 days).
- **Secret redaction:** rows pass through the existing `SENSITIVE` redaction before storage.

### 5.4 Readers
- **Viewers:** a `StoreSamples` class with the same interface as `Samples` (`tick()`, `rows(*jobs)`, `values`). It reads `latest` and registers demand. Home and Rail switch to it, so panels, layouts and keys don't change.
- **Ageing:** a reading older than twice its interval is marked stale in the UI. Readings from a dead collector show their age.
- **Connections:** moves to the store in stage 2. Its `collect()` becomes a job.

### 5.5 Lucy Claude
- **`snapshot` and `report` read the store.** They return in milliseconds and each section shows its age. The `fresh=True` option forces a re-collection, for when the age matters.
- **New `brief()` tool, about 1–2K characters:**
  - which host;
  - the workbench: OS, toolchains and runtimes found on PATH, Docker state, free disk, busy ports, top processes;
  - changes since this client's cursor;
  - open observations about anything in the brief.

  The runbook and standing orders tell Lucy Claude to call `brief()` once at the start of a task that touches the machine, and not to run discovery commands for anything the brief already answers.
- **New `changes(job, since)` and `observe(text, subject)` tools.** `observe` writes only to the observations table.
- **The launch system prompt gets a small static machine card.** It's built at launch from the store, so a resumed conversation still opens oriented.

### 5.6 Platform layer
- **Job routing:** a job name resolves to a function per platform through config, e.g.

  ```yaml
  jobs: {cpu: {darwin: lucy_metrics.cpu, any: lucy_psutil.cpu}}
  ```

  `lucy_config.resolve` picks the most specific match.
- **psutil adapter:** a new `lucy_psutil.py` covers cpu, memory, storage, processes and sockets on every OS, producing the same rows.
- **macOS:** the existing functions stay as the darwin adapter.
- **Unsupported jobs:** a job with no adapter for the current OS reports "Not available on <platform>" rather than failing.

### 5.7 Remote machines (stage 3)
- **Probe:** a stdlib-only Python file, `lucy_probe.py`, is piped over SSH (`ssh <host> python3 -`). It returns the same JSON rows for the common jobs. Nothing is installed on the remote, and psutil isn't needed there.
- **Connection:** one SSH ControlMaster connection per host, reused for every probe. It uses the user's `~/.ssh/config`, with `BatchMode=yes`; no passwords are ever handled.
- **Discovering the host:** when a LucyTop pane's foreground process is `ssh <host>`, LucyTop learns the active host from the process tree. Lucy Claude's `brief()` then covers that host.
- **If LucyTop is installed on the remote:** the local side can read that host's own store over the same connection.

### 5.8 Experience (stage 4)
- **Observations** come from three places: Lazy (`observe ...`), Lucy Claude (`observe` tool) and the dashboard. They're stored with the current host and subject, start out unverified, and a correction supersedes rather than deletes.
- **One full-text index (FTS5)** covers observations, the runbook, `catalog.sqlite3` examples and past findings. The files stay the source of truth, and the index can be rebuilt.
- **`brief()`** includes matching observations.

## 6. Stages

| Stage | Delivers | Done right (checked at delivery) |
|---|---|---|
| 0 Baseline | Script that counts Lucy Claude's Bash/discovery tool calls per user turn from its transcripts; CPU of Home+Rail today; target CPU for the idle background service | Numbers recorded in this doc |
| 1 Single collection | Store, collector (login service with on/off/status), `StoreSamples` for Home and Rail, `snapshot`/`report` from store, `brief()`, launch card, fallback without collector | Tests pass; one process runs each job; Home and Rail identical to before; MCP `snapshot` < 200 ms; Lazy and `--snapshot` work with LucyTop closed; `--collector off` leaves no service behind |
| 2 History and the rest | `history`/`changes`/`cursors`, `changes()` tool, Connections as jobs, `Machine.md` generated from store | "What changed since …" answered from the store; Connections pane unchanged to the eye |
| 3 Any computer, remotes | Platform routing, `lucy_psutil.py`, `lucy_probe.py` over SSH, active-host discovery | Common jobs run with psutil only; a remote host appears in the store with no install |
| 4 Experience | `observations`, `observe` everywhere, FTS index, brief includes observations | An observation made today shows up in tomorrow's brief |

**The right thing (checked about two weeks after stage 1):**
- Discovery commands per Lucy Claude request fall well below the stage 0 baseline.
- Machine questions are answered from `brief`, `snapshot` or `changes` without new shell commands.
- The collector's CPU stays at or below the stage 0 figure.

## 7. Constraints
- **Settings in `config/`:**
  - intervals, idle factor, staleness multiplier, retention, brief size, probe timeouts;
  - each listed in `config/README.md`.
- **Security boundaries stay in code:**
  - redaction;
  - the probe is read-only and runs only on hosts the user has already SSH'd into;
  - MCP tools still never run arbitrary commands.
- **Testing:** never touch `lucytop-main`. Test with `LUCYTOP_SOCKET` and a scratch HOME.
- **Style:** dense code style; surgical changes; `overview()` keeps its structure.

## 7a. Calls made after builder review (marked as Claude's calls; owner may override)
- **Redaction.**
  - The store keeps what the dashboard shows. Only actual secret values are masked before storage, using the targeted redactor in `lazy_terminal` that keeps the surrounding value. The whole-value `lazy_catalog.SENSITIVE` is not used, because it would blank Docker IDs and long paths.
  - MCP output passes through the same masking.
  - Stage 1's "identical" criterion therefore means "identical except masked secrets".
- **What counts as a change.**
  - Each job is tagged `state` or `metric` in config.
    - `state` jobs record row-level changes: ports opened, containers started, apps installed, disks mounted, labels appearing or disappearing.
    - `metric` jobs (cpu, memory, gpu, activity, top-N rows) never create change events. They keep a coarse rollup (per minute: min, average, max) for a configured number of days.
  - `brief()` shows only state changes.
- **`report`** stays live in stage 1, with its output stamped with a time. Heavy sections (`lsof`, `launchctl print`, `netstat`) may later become on-demand jobs, never scheduled ones.
- **Planning depth.**
  - Stage 1 is planned in detail.
  - The `host` column and the `observations` table are created in stage 1, so later stages don't need a migration.
  - Stages 3 and 4 are planned when reached.
- **Brief in stage 1.** It reads existing jobs plus `Machine.md` for toolchains and apps. A slow `workbench` job (tools on PATH, discovered, without running arbitrary `--version`) replaces that in stage 2.
- **Viewer state.**
  - Exit tracking (`exit_seen`, `exit_log`) becomes collector-owned, so Claude sees exits too.
  - The refresh key sets a "now" demand flag that the collector honours.
  - Docker top stays an on-demand call inside the viewer.
  - `WorkloadRows.usage` and the app objects are stored in `extra` JSON and rebuilt on read.

## 8. Left to the builder
- Exact SQL schema and indexes, JSON encoding of rows and extras.
- How `demand` TTLs and the idle factor are tuned.
- How the hidden collector window is named and restarted.
- Diff algorithm for `changes` (row label as key is the expected starting point).
- Which toolchains the workbench card detects (discovered from PATH, not a fixed list).
- Brief formatting, within the configured size.
