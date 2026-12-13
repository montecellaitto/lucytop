# State Summary and History (Stage 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Every agent also follows `development_docs/11_Agent_Development_Framework.md`.

**Goal:** Lazy and Lucy Claude start every request already oriented: the store keeps history, a compact summary of the machine is built from it, and every reader (Connections, the explorer, `--inspect`) reads the store instead of collecting on its own.

**Architecture:**
- The collector now also writes `history`, `changes` (state jobs) and per-minute `metrics` rollups (metric jobs) in `lucy_store`, and prunes them by retention.
- A new `lucy_summary.py` renders a declarative spec (`config/summary_spec.yaml`, personal copy in `<data_dir>/knowledge/summary_spec.yaml`) from the store into a **core** (always loaded, token budget) and named **sections**, saved in `documents`. It rebuilds on state changes, never on a timer.
- Readers: MCP `brief()`/`summary()`/`changes()`, an opt-in read-only server for plain Claude Code (`--claude-access`), Lazy's `machine_reference`, and the Control window (summary spec in Context & Prompts; store and access rows in Services & Tasks).
- Part B turns Connections and the explorer index into collector jobs, so their panes and `--inspect` read the store. Actions re-check their target live.

**Tech Stack:** Python 3.11+ stdlib (sqlite3, json, re, shutil, subprocess, concurrent.futures), PyYAML, tmux. No new dependencies.

**Spec:** `development_docs/08_Working_State_Design.md` §5.3, §5.6–5.7, §5.9 (plain Claude Code access), §5.13 (Control), §6 stage 2, §8.11. Read with `10_Architecture.md`, `11_Agent_Development_Framework.md` and `12_Nomenclature.md`.

**Base:** start from `main` after `feature/rename-pass` is merged (it holds stage 1 review fixes and the owner's names for panes) and after plan 14 (`14_Plan_Control_Leaf_Meta_Prompter.md`: leaf in-pane, Markdown prompts, drafts, Meta Prompter). Branch `feature/stage2-summary`.

## Global Constraints
- **Python 3.11+.** Entry points call `lucy_python.ensure()` first. **No new third-party dependencies.**
- **Never touch tmux socket `lucytop-main`, the user's real data folder, or the user's real `~/.claude` / `~/.claude.json`.** Tests patch `HOME`; `--claude-access` tests use a fake `claude` on a scratch `PATH`.
- **Only the collector writes `latest`, `history`, `changes`, `metrics`.** The reader fallback `collect_once` counts as a collector.
- **Readers never collect** except through `lucy_plane.fetch`'s fallback, and a live re-check just before an action.
- **No schema change:** every table already exists (`SCHEMA_VERSION = 1`). Rendered summaries live in `documents`; spec versions in `versions` (kind `spec:summary`); cursors in `cursors`.
- **Mask before storing** (`lucy_store.mask` / `mask_text`), including summaries, changes, journal rows and event payloads.
- **Settings go in `config/lucytop.yaml`** (new keys under `history:` and `summary:`), each listed in `config/README.md` and `config/schema.yaml`. No literals for intervals, budgets or retention in code.
- **Discover, don't hard-code:** no device, host, path or project names in code or the default spec. Tool names for version probes live in `config/data/toolchains.yaml`.
- **Never freeze:** curses panes, MCP tools and CLI paths never wait unbounded on SQLite, subprocesses or a rebuild. MCP reads use `lucy_mcp._bounded` with `READ_WAIT`.
- **MCP `brief()` and `summary()` return in under 200 ms** from a populated store.
- **Every new capability is manageable from Control (F8)**, in Control's existing look: no new pane in this stage (Data & knowledge arrives with stage 4 memories).
- **Full suite** (`timeout 100 python3 -m pytest -q`) passes at every commit.
- Confirmations use the `⚠ …?` form so Lucy's confirmation guard covers them.

## Review Focus
1. **A job fails or returns its "No visible entries" placeholder after good readings.** No "removed" changes are recorded for every row; the error is stored on `latest` only. Test: `test_error_reading_records_no_changes` (Task 1).
2. **A row flaps every run** (a value that toggles each sample). `changes` stays bounded: at most `history.max_changes_per_write` per write, plus retention. Test: `test_changes_capped_per_write` (Task 1).
3. **A fresh install, or the collector off, with no summary built yet.** `brief()` builds once from whatever the store holds, within its bounded wait, or says "No summary yet". Lazy falls back to `Machine.md`. Tests: `test_brief_builds_when_missing` (Task 5), `test_lazy_falls_back_to_machine_md` (Task 7).
4. **A secret inside a stored row** (a token in a command line) reaches the summary. The render masks it, and spec validation rejects a test render that still contains one. Test: `test_render_masks_secrets` (Task 4).
5. **`--claude-access off` after the user edited their Claude Code settings.** It removes only the entries it added and keeps the user's other hooks and servers. Without the `claude` CLI it says so and changes nothing. Tests: `test_access_off_keeps_other_hooks`, `test_access_without_cli` (Task 6).

## Coverage (stage 2 row of design 08 §6, plus owner rules)

| Asked for | Task |
|---|---|
| `history` / `changes` / `metrics` | 1, 2 |
| Summary spec, core and sections | 3, 4 |
| `brief()`, `summary()`, `changes()` | 5 |
| Opt-in read-only access for plain Claude Code (`--claude-access`) | 6 |
| Lazy switched to the summary | 7 |
| Control manages it all (spec, versions, store, access) | 8 |
| Connections, detail views and `--inspect` read the store; actions re-check live | 9, 10, 11 |
| Done right: core within budget; no discovery commands for workbench questions | 4, 12 |
| Summary versions and `--summary rollback` (self-tuning itself is stage 5) | 4, 8 |
| Spec editable in leaf in-pane and draftable by Lucy (plan 14) | 8 |

Not in this stage: memories and `recall` (stage 4), journal capture beyond what exists (stage 3), self-tuning (stage 5). Docker, services and network detail views already render stored rows; only `docker top` stays a live read on selection.

---

## Part A: history and the state summary

### Task 1: History, changes and metric rollups in the store

**Files:**
- Modify: `lucy_store.py`, `lucy_collector.py`, `config/lucytop.yaml`, `config/README.md`, `config/schema.yaml`
- Test: `tests/test_lucy_store.py`, `tests/test_lucy_collector.py`

**Interfaces:**
- Produces:
  - `lucy_store.row_key(row) -> str`: `row[0]` for rows of length ≤ 2, else `" · ".join(row[:2])`.
  - `lucy_store.row_keys(rows) -> list[str]`: `row_key` per row; a repeated key within one reading gets `#2`, `#3`, … appended in order.
  - `lucy_store.write(db, host, job, rows, interval, error=None, source="collector", kind=None) -> int`: `kind` is `"state"`, `"metric"` or `None`. For `"state"` with `error is None` it compares the masked rows' hash with the last `history` row for (host, job). On a difference it inserts a `history` row and the row-level diff into `changes` (`kind` = `added`/`removed`/`changed`, `before`/`after` the value text), capped at `history.max_changes_per_write` (one extra `changed` row with label `…` and `after` = "N more"). It then publishes `state.changed.<job>` with `{"count": n}`. Returns the number of change rows written.
  - `lucy_store.prune(db, now) -> dict[str, int]`: deletes `history`/`changes` older than `history.days` and `metrics` older than `history.metrics_days`, and keeps only the newest `history.events_keep` events. Returns the deleted counts per table.
  - `lucy_collector.Rollup`: `add(job, rows, at)` parses the first number from each row's value (`re.search(r"-?\d+(?:\.\d+)?")`, rows without a number skipped); `flush(db, host, now)` writes min/avg/max for every minute before `now`'s minute into `metrics` and forgets them.
- Settings (new `history:` block): `days: 30`, `metrics_days: 7`, `max_changes_per_write: 50`, `events_keep: 10000`, `prune_seconds: 3600`.

- [ ] **Step 1: Write the failing tests**

```python
def test_state_write_records_history_once(db):
    rows = [("Port 5432", "postgres"), ("Port 8080", "python")]
    assert store.write(db, "h", "network", rows, 15, kind="state") == 2   # first reading: all added
    assert store.write(db, "h", "network", rows, 15, kind="state") == 0
    assert db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 1

def test_changes_diff_add_remove_change(db):
    store.write(db, "h", "j", [("a", "1"), ("b", "2")], 15, kind="state")
    store.write(db, "h", "j", [("a", "9"), ("c", "3")], 15, kind="state")
    got = {(r["kind"], r["label"], r["before"], r["after"]) for r in db.execute("SELECT * FROM changes WHERE at>(SELECT MIN(at) FROM changes)")}
    assert got == {("changed", "a", "1", "9"), ("removed", "b", "2", None), ("added", "c", None, "3")}

def test_row_key_repeats_and_wide_rows():
    assert store.row_keys([("x", "1"), ("x", "2")]) == ["x", "x#2"]
    assert store.row_key(("Wi-Fi", "en0", "On", "detail")) == "Wi-Fi · en0"

def test_error_reading_records_no_changes(db):
    store.write(db, "h", "j", [("a", "1")], 15, kind="state")
    assert store.write(db, "h", "j", [("j", "boom")], 15, error="boom", kind="state") == 0
    assert store.write(db, "h", "j", [("j", "No visible entries")], 15, kind="state") == 0

def test_changes_capped_per_write(db, settings):   # settings fixture sets history.max_changes_per_write = 3
    store.write(db, "h", "j", [], 15, kind="state")
    store.write(db, "h", "j", [(f"r{i}", "v") for i in range(10)], 15, kind="state")
    labels = [r[0] for r in db.execute("SELECT label FROM changes")]
    assert len(labels) == 4 and labels[-1] == "…"

def test_metric_write_keeps_no_history(db):
    store.write(db, "h", "cpu", [("CPU", "12%")], 2, kind="metric")
    assert db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 0

def test_rollup_flushes_closed_minutes(db):
    r = Rollup(); r.add("cpu", [("CPU", "10%")], 60.0); r.add("cpu", [("CPU", "30%")], 90.0); r.add("cpu", [("CPU", "50%")], 125.0)
    r.flush(db, "h", 130.0)
    assert [tuple(x) for x in db.execute("SELECT label, minute, min, avg, max FROM metrics")] == [("CPU", 1, 10.0, 20.0, 30.0)]

def test_prune_retention(db, settings):   # history.days = 1
    db.execute("INSERT INTO changes VALUES('h','j',?, 'added','a',NULL,'1')", (time.time()-2*86400,)); db.commit()
    assert store.prune(db, time.time())["changes"] == 1
```

`test_collector_writes_kinds` (in `tests/test_lucy_collector.py`): a `Collector` with one metric job and one state job passes `kind="metric"` / `kind="state"` to `store.write` and feeds the metric rows to its `Rollup`.

- [ ] **Step 2: Run them and see them fail**

Run: `python3 -m pytest -q tests/test_lucy_store.py tests/test_lucy_collector.py -k "history or changes or row_key or error_reading or rollup or prune or kinds"`
Expected: FAIL (`write()` got an unexpected keyword `kind`; `Rollup`, `prune`, `row_key` missing).

- [ ] **Step 3: Implement**

`write()` keeps one transaction for `latest`, `history`, `changes` and the event (`publish` gains a `commit=True` parameter so it can join the caller's transaction). The placeholder `[(job, "No visible entries")]` counts as no reading for history. In `Collector._step` the kind comes from `collector.metric`. `Collector` owns a `Rollup`, flushes it each step, and calls `prune` every `history.prune_seconds`. `collect_once` passes kinds the same way.

- [ ] **Step 4: Run the tests and the full suite**

Run: `timeout 100 python3 -m pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit** `feat(store): history, changes and metric rollups with retention`

---

### Task 2: Read history from the CLI

**Files:**
- Modify: `lucy_plane.py`, `lucytop.py`
- Test: `tests/test_lucy_plane.py`

**Interfaces:**
- Consumes: the Task 1 tables.
- Produces:
  - `lucy_plane.parse_since(text: str, now: float) -> float`: accepts `""` (last 24 h), `30m`, `6h`, `2d`, or an ISO time. Raises `ValueError` with a usage message.
  - `lucy_plane.changes(job: str | None, since: float, host=None, limit=200) -> list[dict]`: dicts `{at, job, kind, label, before, after}`, newest first.
  - `lucy_plane.history(job: str, since: float, host=None, limit=20) -> list[dict]`: `{at, rows}`.
  - `lucy_plane.metrics(job: str, since: float, label: str | None = None, host=None) -> list[dict]`: `{minute, label, min, avg, max}`.
  - `lucy_plane.format_changes(items, now) -> list[str]`: one line each, `"-12m  network  added  Port 5432  postgres"`.
  - CLI: `lucytop.py --changes [JOB] [--since S]`, `--history JOB [--since S]`, `--metrics JOB [--since S] [--label L]`. All are read-only and never collect.

- [ ] **Step 1: Write failing tests:** `test_parse_since_forms` (`"30m"` → `now-1800`, `""` → `now-86400`, `"x"` raises `ValueError`), `test_changes_newest_first_and_filtered`, `test_metrics_filter_label`, `test_cli_changes_prints_lines` (runs `lucytop.main(["--changes", "--since", "1h"])` against a seeded scratch store; output contains `added`).
- [ ] **Step 2: Run them and see them fail:** `python3 -m pytest -q tests/test_lucy_plane.py -k "since or changes or metrics or cli_changes"`.
- [ ] **Step 3: Implement** in `lucy_plane.py`, with the argparse flags in `lucytop.py`. `--since` is shared by the three flags.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(plane): changes, history and metrics readers and CLI`

---

### Task 3: Discovered jobs the summary needs (toolchains, projects)

**Files:**
- Create: `config/data/toolchains.yaml`
- Modify: `lucy_metrics.py` (two jobs added to `JOBS`), `config/lucytop.yaml` (`intervals.jobs.toolchains: 3600`, `intervals.jobs.projects: 300`)
- Test: `tests/test_lucy_metrics.py`

**Interfaces:**
- Produces:
  - `lucy_metrics.toolchains() -> list[tuple[str, str]]`: for each tool named in `config/data/toolchains.yaml` (`tools: [{name, version_args}]`) that `shutil.which` finds, `(name, "<first version line> · <path>")`. Each probe is bounded by `toolchains.timeout` from the same file. It also adds one row `("PATH", "<n> directories · <m> executables")`.
  - `lucy_metrics.projects() -> list[tuple[str, str]]`: the git work trees containing the working directory of any of the user's processes (`lsof -a -u <uid> -d cwd -Fn`, the same source the explorer uses), deduplicated by `git rev-parse --show-toplevel`. Rows are `(path with ~ for home, "<branch> · <n> changed · last commit <age>")`, newest commit first, capped at `projects.max` from `config/data/toolchains.yaml`.
- The default `tools` list covers common runtimes and managers (python3, node, go, rustc, java, ruby, swift, docker, git, brew, uv, pyenv, nvm, conda). It is data and the owner can edit it from Control; code names no tool.

- [ ] **Step 1: Write failing tests:** `test_toolchains_reports_found_tools_only` (patch `shutil.which` and `command`: a missing tool gives no row, a found one gives `("python3", "Python 3.12.1 · /usr/bin/python3")`); `test_toolchains_bounded` (a probe that times out gives `"(no version)"`, not an exception); `test_projects_dedupes_worktrees` (two cwds inside one repo give one row; a non-repo cwd gives none).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement** both jobs with the existing `command()` / `optional()` helpers, and register them in `JOBS` with their intervals. Both are state jobs.
- [ ] **Step 4: Run the full suite**, then `python3 lucytop.py --snapshot info | head` on a scratch HOME. Expected: tests pass; the snapshot lists nothing new (the jobs feed the summary, not the panels).
- [ ] **Step 5: Commit** `feat(metrics): discovered toolchains and active projects jobs`

---

### Task 4: Summary spec, renderer and versions (`lucy_summary.py`)

**Files:**
- Create: `lucy_summary.py`, `config/summary_spec.yaml`, `tests/test_lucy_summary.py`
- Modify: `lucytop.py` (`--summary`), `lucy_collector.py` (rebuild trigger), `config/lucytop.yaml` (`summary:` block), `config/README.md`, `config/schema.yaml`

**Interfaces:**
- Consumes: `lucy_store.read`, `lucy_plane.changes` (Task 2).
- Produces:
  - Spec format (`config/summary_spec.yaml`; the personal copy at `<data_dir>/knowledge/summary_spec.yaml` wins when present):
    ```yaml
    version: 1
    sections:
      - {name: identity,  tier: core,    priority: 1, jobs: [hardware],                  max_rows: 8,  max_chars: 500}
      - {name: storage,   tier: core,    priority: 2, jobs: [storage, volumes],          max_rows: 8,  max_chars: 500}
      - {name: network,   tier: core,    priority: 3, jobs: [network],                   max_rows: 6,  max_chars: 400}
      - {name: toolchains,tier: core,    priority: 4, jobs: [toolchains],                max_rows: 14, max_chars: 700}
      - {name: projects,  tier: core,    priority: 5, jobs: [projects],                  max_rows: 8,  max_chars: 600}
      - {name: changes,   tier: core,    priority: 6, from: changes, since: 24h,         max_rows: 10, max_chars: 800}
      - {name: services,  tier: section, priority: 7, jobs: [system_jobs, exit_log],     max_rows: 40, max_chars: 4000}
      - {name: docker,    tier: section, priority: 8, jobs: [docker, docker_usage],      max_rows: 40, max_chars: 4000}
      - {name: apps,      tier: section, priority: 9, jobs: [applications, inventory],   max_rows: 60, max_chars: 5000}
      - {name: interfaces,tier: section, priority: 10, jobs: [interface_details, firewall], max_rows: 40, max_chars: 4000}
      - {name: power,     tier: section, priority: 11, jobs: [power, health],            max_rows: 20, max_chars: 2000}
      - {name: connections, tier: section, priority: 12, jobs: [connections],            max_rows: 60, max_chars: 5000}
      - {name: activity,  tier: section, priority: 13, from: journal, since: 24h,        max_rows: 20, max_chars: 2000}
    ```
    A section may add `labels: [...]` (keep rows whose label contains one of them). Check the real row labels with `--snapshot` before adding any; the default spec ships without label filters unless a section is over its limit on a test machine.
  - `lucy_summary.Section(name, tier, text, as_of, chars)` (NamedTuple). `as_of` is the oldest `collected_at` among its jobs, or `None`.
  - `lucy_summary.load_spec() -> dict`; `validate_spec(spec: dict, render=None) -> list[str]` (empty means valid). It checks the schema, unique names, that every job exists in `lucy_metrics.JOBS` (or is `connections` / a `from:` source), the core estimate (`chars/4`) ≤ `summary.core_tokens`, and that a test render, once masked, changes nothing.
  - `lucy_summary.render(db, host, spec, now) -> dict[str, Section]`. Each section's text starts with `## <name> (as of <age>)` and lists `label: value` lines; a stale section (age > `collector.stale_factor` × its slowest interval) is marked `stale`, and a section with no data says `no data`. Core sections are trimmed in reverse priority order (rows first, then `max_chars`) until the core fits `summary.core_tokens`.
  - `lucy_summary.build(host=None, db=None) -> dict[str, Section]`: renders and saves each section as `documents(id="summary:<host>:<name>", kind="summary", ref=<name>, host, at, text, meta=json {tier, as_of, chars})`, plus `summary:<host>:core` (the core sections joined, in priority order). It publishes `summary.built`.
  - `lucy_summary.core(host=None) -> Section | None`; `section(name, host=None) -> Section | None`; `index(host=None) -> list[Section]` (every section, text left empty). All are store reads.
  - `lucy_summary.save_spec(text: str) -> str` validates, writes the personal copy (0600) and records `versions(kind="spec:summary")`. `rollback() -> str` reactivates the previous version.
  - Rebuild trigger: after a step that wrote changes, the collector submits `build` to its pool when the last build is older than `summary.min_rebuild_seconds`, coalescing any step that arrives meanwhile. It never rebuilds on a timer alone.
  - CLI: `lucytop.py --summary show [SECTION]|core|build|validate|rollback`.
- Settings (new `summary:` block): `core_tokens: 1500`, `min_rebuild_seconds: 10`.

- [ ] **Step 1: Write failing tests**

```python
def test_core_within_budget(seeded_db, settings):          # every job populated with long rows; core_tokens = 300
    secs = lucy_summary.render(seeded_db, "h", lucy_summary.load_spec(), time.time())
    assert sum(s.chars for s in secs.values() if s.tier == "core") // 4 <= 300

def test_section_shows_age_and_stale(seeded_db): ...      # a hardware reading 3x its interval old renders "stale"
def test_missing_job_says_no_data(empty_db): ...           # "## docker (as of —)\nno data"
def test_validate_rejects_unknown_job_and_dupes(): ...     # messages name the job and the section
def test_render_masks_secrets(seeded_db):                  # a row value "token=ghp_abcdefghijklmnopqrstuvwx…"
    assert "ghp_" not in lucy_summary.render(seeded_db, "h", spec, now)["services"].text
def test_build_saves_documents_and_core(seeded_db): ...    # rows with ids summary:h:core and summary:h:identity
def test_save_spec_versions_and_rollback(tmp_home): ...    # save A, save B, rollback -> A active and file text == A
def test_collector_rebuilds_on_change_not_timer(): ...     # a fake clock: no change -> no build; change -> one build; two changes within min_rebuild_seconds -> one
```

- [ ] **Step 2: Run them and see them fail:** `python3 -m pytest -q tests/test_lucy_summary.py`.
- [ ] **Step 3: Implement** `lucy_summary.py`, the default spec, the `--summary` flags and the collector trigger.
- [ ] **Step 4: Run the full suite.** Then, on a scratch HOME with the scratch collector running for a minute, run `python3 lucytop.py --summary core | wc -c`. Expected: tests pass; core ≤ 4 × `core_tokens` characters. Paste the core size into design 08 §6 under "Stage 2".
- [ ] **Step 5: Commit** `feat(summary): spec-driven state summary with core budget and versions`

---

### Task 5: MCP `brief()`, `summary()`, `changes()` and Lucy's standing orders

**Files:**
- Modify: `lucy_mcp.py`, `lucy_panes.py` (`ALLOWED`), `config/prompts/lucytop_claude.md`, `config/lucy_runbook.md`
- Test: `tests/test_lucy_mcp.py`, `tests/test_lucy_panes.py`

**Interfaces:**
- Consumes: `lucy_summary.core/section/index/build`, `lucy_plane.changes/parse_since/format_changes`.
- Produces (MCP tools, all read-only and pre-allowed):
  - `brief(client: str = "lucy") -> str`: the core text, then "Changes since your last brief" from the `cursors` row (client, host); the first call shows the last 24 h. It then advances the cursor, and ends with one line listing the section names with their sizes. With no core stored it calls `lucy_summary.build()` once, within `READ_WAIT`; if that fails it returns `No summary yet — the collector has not stored readings.`
  - `summary(section: str = "") -> str`: an empty name lists the sections (name, tier, chars, age); otherwise the section's text; an unknown name returns the list with an `Error:` line first.
  - `changes(job: str = "", since: str = "") -> str`: `format_changes`, capped by `limits.read_pane_lines`.
- Every tool runs through `_bounded(…, READ_WAIT)`.
- The launch prompt gets a `{machine_card}` placeholder, filled by `lucy_panes.system_prompt()` with the `identity` section (or `(machine card unavailable)`), and standing orders: *call `brief()` first on any task that touches the machine; don't run a discovery command for anything the summary answers; use `summary(name)` before reaching for a shell.*

- [ ] **Step 1: Write failing tests:** `test_brief_advances_cursor` (two calls; the second lists only changes made between them), `test_brief_builds_when_missing` (empty documents, seeded `latest` → the core appears), `test_brief_without_store_says_so`, `test_brief_under_200ms` (populated store, `time.perf_counter`), `test_summary_lists_and_unknown`, `test_changes_tool_since`, `test_new_tools_allowed` (`brief`, `summary`, `changes` in `lucy_panes.ALLOWED`), `test_system_prompt_has_machine_card`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement**, add the tools to `TOOLS` and `ALLOWED`, and add a runbook entry ("Orient: brief() first; summary(name) for depth; changes(job, since) for what moved").
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(mcp): brief, summary and changes tools; Lucy starts oriented`

---

### Task 6: Opt-in read-only access for plain Claude Code (`--claude-access`)

**Files:**
- Create: `lucy_access.py`, `tests/test_lucy_access.py`
- Modify: `lucy_mcp.py` (`--profile native`), `lucytop.py` (flag)

**Interfaces:**
- Produces:
  - `python3 lucy_mcp.py --profile native` serves only `brief`, `summary` and `changes` (no `lazy_request`, no keys, clicks or tasks). Each call adds a `journal` row: source `claude-code`, kind `request`, text = tool name and arguments (masked, capped at 500 chars).
  - `lucy_access.status() -> dict` → `{"cli": bool, "server": bool, "hook": bool}`.
  - `lucy_access.on() -> str` runs `claude mcp add --scope user lucytop-plane -- <sys.executable> <repo>/lucy_mcp.py --profile native` (bounded by `collector.call_timeout`). It then adds to `~/.claude/settings.json` one `SessionStart` hook whose command is `<sys.executable> <repo>/lucytop.py --summary core`, tagged `"lucytop": "claude-access"`. The JSON is written atomically, keeping every other key, and the file is backed up once to `settings.json.lucytop-bak`.
  - `lucy_access.off() -> str` runs `claude mcp remove --scope user lucytop-plane` and deletes only hook entries tagged `"lucytop": "claude-access"` (removing the `SessionStart` list only if it ends up empty).
  - CLI: `lucytop.py --claude-access on|off|status`.
  - Without `claude` on PATH: `on`/`off` return `Claude Code CLI not found; nothing changed`, and `status` reports `cli: False`.

- [ ] **Step 1: Write failing tests:** `test_native_profile_tools_only` (the server built with `profile="native"` lists exactly `brief`, `summary`, `changes`), `test_native_calls_journaled`, `test_access_on_registers_and_hooks` (a fake `claude` script on a scratch PATH records its argv; the scratch `settings.json` gains the tagged hook), `test_access_on_twice_is_idempotent`, `test_access_off_keeps_other_hooks` (a pre-existing user `SessionStart` hook and a `Stop` hook survive), `test_access_without_cli`, `test_access_bad_settings_json_untouched` (invalid JSON → an error message, file unchanged).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(access): opt-in read-only plane access for plain Claude Code`

---

### Task 7: Lazy reads the summary

**Files:**
- Modify: `lazy_optimize.py` (the `machine` stage, around lines 214–244), `lazy_machine.py` (`schedule`), `config/prompts/lazy_agent.md`
- Test: `tests/test_lazy_optimize.py` (or the existing Lazy context test file)

**Interfaces:**
- Consumes: `lucy_summary.core`, `lucy_summary.index`, `lucy_summary.section`.
- Produces: `facts["machine_reference"] = {"source": "summary", "as_of": <epoch>, "core": <text>, "sections": {name: text}}`. `sections` holds up to `summary.lazy_sections` (setting, default 2) sections whose name, or whose text's labels, share a term with the request keys (the existing `terms()`). With no stored core, the old `Machine.md` excerpt path runs unchanged (`"source": "machine_md"`).
- The read is bounded: a store error or locked database means fallback, never a hang (`collector.busy_timeout_ms`).
- `lazy_machine.schedule()` does nothing when a core newer than `summary.machine_md_after` seconds (default 86400) exists, so `Machine.md` is rebuilt only while the summary is missing or old.
- `lazy_agent.md`: one sentence saying `machine_reference.core` is a dated summary to trust for orientation and to re-check live before acting.

- [ ] **Step 1: Write failing tests:** `test_lazy_uses_summary_core` (seeded documents → `source == "summary"`, `core` present), `test_lazy_picks_matching_sections` ("is docker running" → a `docker` section), `test_lazy_falls_back_to_machine_md` (no documents and a `Machine.md` present → `source == "machine_md"`), `test_lazy_store_locked_falls_back`, `test_schedule_skips_with_fresh_summary`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite**, including the Lazy shell tests (rerun once if the known timing test flakes). Expected: all pass.
- [ ] **Step 5: Commit** `feat(lazy): machine reference from the state summary, Machine.md as fallback`

---

### Task 8: Control manages the summary, the store and access

**Files:**
- Modify: `lucy_control.py`, `lucy_settings.py`
- Test: `tests/test_lucy_control.py`, `tests/test_lucy_settings.py`

**Interfaces:**
- Consumes: `lucy_summary.save_spec/rollback/validate_spec/build`, `lucy_access.status/on/off`, `lucy_store.prune`.
- Produces, in Control's existing panes and look:
  - **Context & Prompts** lists `summary_spec` after the prompts. Its layers are base (`config/summary_spec.yaml`) and personal (`<data_dir>/knowledge/summary_spec.yaml`). Enter renders it in leaf inside the pane and `e` edits it there (plan 14's `run_leaf`); a save goes through `lucy_summary.save_spec`, which shows the validation messages on failure and saves nothing. Its versions list and restore use the `spec:summary` versions. Reset removes the personal copy. Generalise only what this needs: `lucy_settings` gets `doc_kind(name) -> "prompt" | "spec"`, and the Context & Prompts save/reset/versions calls dispatch on it. `lucy_drafts` gains kind `spec` (target `summary`), so Lucy Claude · Control can `propose()` spec changes and the Meta Prompter applies them through `save_spec`.
  - **Services & Tasks** gains three rows below the collector:
    - `Summary` (core size against budget, age of the last build; `b` rebuilds now on the pool);
    - `Store` (file size; row counts for `history`, `changes`, `metrics`; `p` prunes now, `⚠ Prune history older than retention?`);
    - `Claude Code access` (on/off from `lucy_access.status`; `o` toggles with `⚠ Turn on read-only LucyTop access for Claude Code?` / `⚠ … off?`).
  - Every status read and action runs on Control's pool (the never-freeze rule); results swap in on the next tick.
  - The `history:` and `summary:` settings appear in Settings through `config/schema.yaml` (Task 1 and Task 4 entries).

- [ ] **Step 1: Write failing tests:** `test_context_lists_summary_spec`, `test_spec_save_invalid_keeps_file` (an unknown job → the message shown, personal copy unchanged), `test_spec_restore_version`, `test_services_rows_summary_store_access` (the lines contain `Summary`, `Store`, `Claude Code access`), `test_access_toggle_confirms` (pressing `o` on the access row shows a `⚠ …?` line before anything runs), `test_prune_confirms`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Then drive a scratch layout (`LUCYTOP_SOCKET=lucy2`, scratch HOME, `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test`): F8 → Context & Prompts shows `summary_spec`, and Services & Tasks shows the three rows. Expected: tests pass; the panes look like stage 1's apart from the new rows.
- [ ] **Step 5: Commit** `feat(control): manage the summary spec, store and Claude Code access`

---

## Part B: readers onto the store

### Task 9: On-demand jobs and record rows

**Files:**
- Modify: `lucy_store.py` (`Records` class in `encode`/`decode`/`_classes`), `lucy_collector.py` (`_interval`), `config/lucytop.yaml` (`collector.on_demand: []`), `config/README.md`, `config/schema.yaml`
- Test: `tests/test_lucy_store.py`, `tests/test_lucy_collector.py`

**Interfaces:**
- Produces:
  - `lucy_store.Records(list)`: `(label, value)` rows plus a `.records` attribute (JSON: a list of lists or a dict of strings) that round-trips through `encode`/`decode`. Masked like the rows.
  - A job listed in `collector.on_demand` runs only while some reader's demand names it (`_interval` returns `None` when it is unwatched), even under the login service. Heavy jobs are never scheduled.

- [ ] **Step 1: Write failing tests:** `test_records_round_trip_masked` (a records entry holding a token comes back masked, the rest intact), `test_on_demand_job_runs_only_when_watched`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.**
- [ ] **Step 5: Commit** `feat(collector): on-demand jobs and record rows`

---

### Task 10: Connections is a job; the pane and `snapshot connections` read the store

**Files:**
- Modify: `lucy_connections.py` (job wrapper, `view` loop, `snapshot`), `lucy_metrics.py` (register `connections`), `lucy_mcp.py` (`snapshot("connections")` through `_stored_snapshot`), `lucy_overview.py` (`snapshot_text` gains the `connections` section)
- Test: `tests/test_lucy_connections.py`, `tests/test_lucy_mcp.py`

**Interfaces:**
- Consumes: `Records` (Task 9), `lucy_plane.StoreSamples`, `lucy_plane.fetch`.
- Produces:
  - `lucy_connections.connections() -> Records`: calls `collect(_STATE)` with a module-level state dict, so outbound rates and the slow `system_profiler` cadence persist inside the collector. Rows are `(f"{group} · {name}", state)`; `.records` holds the full 4-tuples. Its interval is `connections.yaml` `refresh.interval`; it is a state job.
  - `lucy_connections.view` reads the records through a `StoreSamples(["connections"], reader="connections")` and keeps `track()` over consecutive readings. `f` (refresh) calls `samples.due.clear()`. The age note shows when the reading is stale.
  - Actions (`actions(row)`, e.g. a Wi-Fi toggle) re-read the device's live state with the existing probe functions just before acting. If the row no longer matches, they show `Changed since last reading — refreshed` and do nothing.
  - MCP `snapshot("connections")` no longer starts a subprocess. It reads the store with the "As of" line like the other sections.

- [ ] **Step 1: Write failing tests:** `test_connections_job_rows_and_records`, `test_connections_job_keeps_rate_state` (two calls; the second computes rates), `test_view_reads_store_not_collect` (`collect` patched to raise; the view still draws from a seeded reading), `test_action_rechecks_live` (a stored row says On, the live probe says Off → no toggle, message shown), `test_mcp_snapshot_connections_from_store` (no subprocess started).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Then, in the scratch layout, F3 shows the same groups as before, and the collector log has no new errors. Run `python3 lucy_measure.py baseline --seconds 120 --socket lucy2` and note the collector CPU against stage 1's figure in design 08 §6.
- [ ] **Step 5: Commit** `feat(connections): collected once by the collector; pane and snapshot read the store`

---

### Task 11: The explorer index and `--inspect` read the store

**Files:**
- Modify: `lucy_explorer.py` (`build`, `explore`, `print_search`, actions), `lucy_metrics.py` (register `explorer_index`), `config/lucytop.yaml` (`collector.on_demand: [explorer_index]`, `intervals.jobs.explorer_index: 5`)
- Test: `tests/test_lucy_explorer.py`

**Interfaces:**
- Consumes: `Records`, on-demand jobs (Task 9), `lucy_plane.fetch`, `lucy_store.want`.
- Produces:
  - `lucy_explorer.explorer_index() -> Records`: runs the five commands `build()` runs today, plus `m.app_inventory()`. Rows are `(source, "<n> lines")` or `(source, "Error: …")`; `.records` = `{source: raw text}` (apps as JSON text). It is an on-demand job.
  - `lucy_explorer.build_from(raw: dict) -> Index`: today's parsing, fed from the stored raw text (gaps from `Error:` rows).
  - `lucy_explorer.build(fresh=False) -> Index`: registers demand for `explorer_index`, reads it through `lucy_plane.fetch([explorer_index], fresh)` (asking a live collector, or collecting once with none), then `build_from`. `explore()` shows the reading's age in its header and `r` refreshes (fresh). `--inspect` uses `build(fresh=True)`, so its answer is current, bounded by `collector.fresh_wait`.
  - `lucy_explorer.still_same(pid: str, comm: str) -> bool`: a live `ps -p <pid> -o comm=` check. Every kill, quit or restart action calls it just before acting; on a mismatch it shows `Process changed since last reading — refreshed` and does nothing.

- [ ] **Step 1: Write failing tests:** `test_index_job_records_raw`, `test_build_from_matches_build` (the same fixture text gives the same nodes as today's parser), `test_explore_reads_store` (commands patched to raise; a seeded reading is used), `test_inspect_fetches_fresh`, `test_action_rechecks_pid` (`still_same` False → no `kill` call).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Then `python3 lucytop.py --inspect port:<a listening port>` on a scratch HOME. Expected: tests pass; the same output as before, now with an age line.
- [ ] **Step 5: Commit** `feat(explorer): index collected on demand; explorer and --inspect read the store; actions re-check live`

---

### Task 12: Verify stage 2 and record it

**Files:**
- Modify: `development_docs/08_Working_State_Design.md` §6, `config/lucy_runbook.md`, `CLAUDE.md` (Architecture: history, summary, access, on-demand jobs), `development_docs/10_Architecture.md` if a module was added

- [ ] **Step 1:** Run `timeout 100 python3 -m pytest -q`. Expected: all pass.
- [ ] **Step 2:** Start a scratch layout (CLAUDE.md "Never touch the live session"). Let it run 10 minutes, then check:
  - `--summary core` is within budget;
  - `--changes --since 10m` lists real changes;
  - MCP `brief()` responds in under 200 ms (time it through `lucy_mcp` directly);
  - Home, Rail, F3 and F8 look as before apart from the new rows.
- [ ] **Step 3: Done-right check from 08 §6.** In the scratch layout, ask Lazy three workbench questions: "which python versions do I have", "what repos am I working in", "is anything listening on 5432". Check `baseline.sqlite3` with `lucy_measure.py`: 0 CHECKs each. Record the counts in 08 §6 under "Stage 2". (Lucy Claude's figure needs the owner's real session, so it goes into the two-week effect check, recorded with the stage 1 one.)
- [ ] **Step 4:** Remove the scratch layout (`--collector off`, `launchctl bootout gui/$(id -u)/io.lucytop.collector.test`).
- [ ] **Step 5:** Add runbook recipes for `--summary`, `--changes`, `brief()` and `--claude-access`. Update CLAUDE.md's Architecture section.
- [ ] **Step 6: Commit** `docs: stage 2 verification and operating notes`

## Effect check (two weeks after stage 2; recorded in design 08 §6)
- Re-run `python3 lucy_measure.py baseline`. Expected: Lucy Claude's discovery commands per request (7-day median) well below the stage 0 figure, and Lazy's CHECKs per request lower. Collector CPU at or below the stage 1 figure.
