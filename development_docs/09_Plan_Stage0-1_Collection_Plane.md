# Collection Plane (Stages 0–1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Every agent also follows `development_docs/11_Agent_Development_Framework.md`.

**Goal:** Measure today's orientation cost, then:
- replace per-pane collection with one collector writing a shared SQLite store that Home, Rail, `--snapshot` and Lucy's MCP tools read;
- add the LucyTop Control dashboard (F8), with personal overrides for settings and prompts.

**Architecture:**
- One collector (`lucy_collector.py`) runs the existing `lucy_metrics` jobs at demand-driven cadence and writes `state.sqlite3` (`lucy_store.py`).
- It runs as a per-user login service (`lucy_service.py`), or in a hidden tmux window when the service is off.
- Readers use `lucy_plane.py`: `StoreSamples`, a drop-in for `Samples`, and `fetch()` for one-shot reads, with a collect-once fallback.

**Tech Stack:** Python 3.11+ stdlib (sqlite3, plistlib, fcntl, concurrent.futures), PyYAML, tmux, launchd / systemd user units. No new dependencies.

**Spec:** `development_docs/08_Working_State_Design.md` (approved). Read with `10_Architecture.md` and `11_Agent_Development_Framework.md`.

## Global Constraints
- **Python 3.11+.** Entry points call `lucy_python.ensure()` first.
- **No new third-party dependencies.**
- **Never touch tmux socket `lucytop-main` or the user's real data folder.** Tests patch `HOME`. Harness runs use `LUCYTOP_SOCKET` with a scratch `HOME` and `PATH`.
- **Settings go in `config/lucytop.yaml`** under `collector:` and are listed in `config/README.md`.
- **Mask secrets** with `lucy_secrets.clean` before every store write.
- **Ownership:** only the collector writes `latest`. Readers never run jobs, except through `lucy_plane.collect_once` when no collector is alive.
- **Data files:** the store file is `<data_dir>/state.sqlite3`, kept 0600 through `lazy_baseline.private`, in WAL mode, with `busy_timeout` from config.
- **Service:** it runs as the user, never as root. `--collector off` leaves nothing behind.
- **Home and Rail look the same as today**, except for masked secrets and a stale-age note when data is stale.
- **MCP `snapshot`** returns in under 200 ms from a populated store.
- **Full suite** (`timeout 100 python3 -m pytest -q`) passes at every commit.
- Personal overrides live only in `<data_dir>/settings.yaml` and `<data_dir>/prompts/`. Repo `config/` files are never written at runtime.
- Security boundaries (`CHECKS`, `ALLOWED`, the confirmation guard, `lucy_secrets`) are never editable settings.
- Confirmations in the Control panes use the `⚠ …?` form, so Lucy's confirmation guard covers them.

## Review Focus
1. **The collector dies mid-session.** Viewers keep showing the last rows with their age, and a new collector is started within `start_grace` + 30 s. Test: `test_store_samples_spawns_when_dead` (Task 6).
2. **Two collectors start at once** (the service and the tmux window, or two windows). The second exits quietly, and only one ever writes. Test: `test_second_collector_exits_on_lock` (Task 4).
3. **A corrupt or locked store.** A garbage `state.sqlite3` is moved aside and recreated, and a busy database never raises into a viewer. Tests: `test_connect_recovers_corrupt_file` (Task 3), `test_store_samples_survives_locked_db` (Task 6).
4. **A job that raises or hangs.** An exception becomes an error reading, and other jobs keep their cadence while one hangs. Test: `test_hung_job_does_not_block_others` (Task 4).
5. **Secrets in process command lines** are masked before storage, while long IDs and paths are kept. Test: `test_write_masks_secrets_keeps_ids` (Task 3).

---

### Task 1: Baseline measurement (stage 0)

**Files:**
- Create: `lucy_measure.py`
- Test: `tests/test_lucy_measure.py`
- Modify: `development_docs/08_Working_State_Design.md` §6 (record the numbers)

**Interfaces:**
- Produces:
  - `is_discovery(name: str, tool_input: dict, project: str) -> bool`
  - `turns(path: Path, project: str) -> list[dict]`. Each item is `{"at": str, "discovery": int, "tools": int}`.
  - `lazy_checks(db: Path) -> list[int]`
  - `cpu_percent(pattern: str, seconds: float, run=subprocess.run) -> float`
  - `baseline(seconds: float = 60) -> str`
  - CLI: `python3 lucy_measure.py baseline [--seconds N] [--transcript PATH]`

**Definitions (from the spec, §8 call 12):**
- `LOOK = {"snapshot","inspect","report","layout","read_pane","lazy_feed"}`. These match MCP tool names `mcp__lucytop__<name>`.
- `CHANGE = {"Edit","Write","MultiEdit","NotebookEdit"}`, plus the MCP operate tools `focus, zoom, dashboard_key, dashboard_click, dashboard_confirm, restart_pane, fix_layout, lazy_request, runbook_save`.
- `is_discovery` returns True for:
  - any LOOK tool;
  - `Bash`, unless its command matches `^(timeout \d+ )?(git|python3? -m pytest|pytest)\b`;
  - `Read`/`Glob`/`Grep` whose `file_path`/`path` is outside `project`.
- **A turn** starts at a `user` entry whose content is text, not a `tool_result`. Count discovery calls up to the first CHANGE tool or the next turn, whichever comes first.
- **Lucy's transcript:** `~/.claude/projects/<str(REPO).replace("/","-")>/<claude_sessions.json["C"]>.jsonl`.
- **Lazy:** a request's checks are the `stages` rows in `baseline.sqlite3` with `stage LIKE 'check.%'`. Requests with none count as 0.
- **`cpu_percent`:** sums the CPU-time change of processes whose `ps -A -o pid=,time=,command=` line contains `pattern`, across `seconds`, as a percentage of wall time. It is read-only and never signals a process.

- [ ] **Step 1: Write the failing tests**
  - `test_is_discovery_rules`:
    - `Bash {"command":"ls ~/x"}` → True; `Bash {"command":"git status"}` → False;
    - `Read {"file_path":"/repo/a.py"}` with project `/repo` → False; `Read {"file_path":"/etc/hosts"}` → True;
    - `mcp__lucytop__snapshot` → True; `mcp__lucytop__focus` → False.
  - `test_turns_counts_until_first_change`: a synthetic jsonl contains user text, then assistant `Bash`, `mcp__lucytop__snapshot`, `Edit`, `Bash`, then user text, then `Read /etc/hosts`. Expected discovery counts: `[2, 1]`.
  - `test_lazy_checks_includes_zero`: a temporary `baseline.sqlite3` has 3 requests. Two stages are `check.port` and `check.files` on r1, and one is `claude` on r2. Expected: sorted `[0, 0, 2]`.
  - `test_cpu_percent_uses_time_delta`: a fake `run` returns `0:01.00` then `0:04.00` for one matching pid over 10 s. Expected: `30.0`.
- [ ] **Step 2:** Run `python3 -m pytest -q tests/test_lucy_measure.py`. Expected: FAIL (module not found).
- [ ] **Step 3:** Implement the functions in `lucy_measure.py`.
  - `baseline` prints, for each line, the median, p90 and n:
    - Lucy discovery per turn;
    - Lazy checks per request;
    - Home+Rail CPU % (pattern `--overview --main-pane`);
    - Lazy median `input_bytes` of `claude` stages;
    - `Machine.md` size.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Run `python3 lucy_measure.py baseline --seconds 60` against the live machine. It only reads (`ps`, transcript, sqlite). Paste the output into design 08 §6 under "Stage 0 baseline (Dec 2026)".
- [ ] **Step 6:** Commit with `feat: stage 0 baseline measurement`.

### Task 2: Shared secret masking module

**Files:**
- Create: `lucy_secrets.py`
- Modify: `lazy_terminal.py:105-131`. Move `_VALUE`, `SECRET_RULES` and `clean` into the new module, and import them back so existing names keep working.
- Test: `tests/test_lucy_secrets.py`

**Interfaces:** Produces `lucy_secrets.clean(value) -> str` and `lucy_secrets.SECRET_RULES`. `lazy_terminal.clean` stays importable.

- [ ] **Step 1: Write the failing test** `test_clean_masks_and_keeps`:
  - `clean("postgres://u:pw@db:5432")` contains `"[redacted]@"`;
  - `clean("GITHUB_TOKEN=ghp_abcdefgh12345678")` contains no `ghp_`;
  - a 64-hex Docker ID is returned unchanged;
  - `from lazy_terminal import clean` still works.
- [ ] **Step 2:** Run it. Expected: FAIL (no module).
- [ ] **Step 3:** Move the code. `lazy_terminal` does `from lucy_secrets import SECRET_RULES, clean`.
- [ ] **Step 4:** Run the full suite. Expected: PASS.
- [ ] **Step 5:** Commit with `refactor: shared lucy_secrets masking`.

### Task 3: The store

**Files:**
- Create: `lucy_store.py`
- Modify: `config/lucytop.yaml` (add the `collector:` block below), `config/README.md`
- Test: `tests/test_lucy_store.py`

**Config, copied exactly:**
```yaml
collector:
  background: true            # always-on login service; `lucytop.py --collector off` turns it off
  label: io.lucytop.collector # service label; LUCYTOP_COLLECTOR_LABEL overrides (tests)
  floor_seconds: 300          # cadence for unwatched state jobs
  demand_ttl: 10              # seconds a reader's demand stays valid
  stale_factor: 2             # a reading older than stale_factor x interval is stale
  start_grace: 5              # seconds a reader waits for a collector before starting one
  busy_timeout_ms: 2000
  viewers: store              # store | local  (local = old per-pane Samples, rollback switch)
  metric: [cpu, memory, gpu, activity, workloads]   # all other jobs are state jobs
  interactive: []             # jobs needing Terminal's privacy permissions (filled in Task 8)
```

**Interfaces:**
- Produces:
  - `SCHEMA_VERSION = 1`
  - `path() -> Path`, which is `lucy_config.data_dir()/"state.sqlite3"`
  - `connect()`: a context manager yielding a `sqlite3.Connection` with `row_factory=sqlite3.Row`, WAL, `busy_timeout`, schema ensured, file made private
  - `local_host() -> str`, which is `socket.gethostname()`
  - `encode(rows) -> tuple[str, str | None]` and `decode(rows_json: str, extra_json: str | None) -> list`. `extra` keeps `WorkloadRows.usage`, `Inventory.apps/partial/procs` and the `exit_seen` dict, and `decode` returns the same class with the same attributes.
  - `Reading = NamedTuple("Reading", job=str, rows=list, collected_at=float, expires_at=float, error=str|None, source=str)`
  - `write(db, host: str, job: str, rows, interval: float, error: str | None = None, source: str = "collector") -> None`. It upserts into `latest` and masks every `str` label and value with `lucy_secrets.clean`.
  - `read(db, host: str, jobs) -> dict[str, Reading]`
  - `want(db, reader: str, host: str, jobs, ttl: float) -> None`
  - `wanted(db, host: str, now: float) -> set[str]`
  - `want_now(db, host: str) -> None`, which inserts `job="*"`
  - `take_refresh(db, host: str) -> bool`, which deletes the `*` row and reports whether one existed
  - `beat(db, host: str, pid: int, scope: str) -> None`
  - `alive(db, host: str, max_age: float, scope: str = "all") -> bool`
  - `publish(db, topic: str, source: str, payload: dict) -> int`: masks the payload, caps it at `collector.event_bytes` (default 4096; add to config), and returns the event id
- **Schema.** Every table is created now, so later stages need no migration:
  - `meta(key PRIMARY KEY, value)`
  - `hosts(id PRIMARY KEY, name, kind, platform, last_seen)`
  - `latest(host, job, collected_at, expires_at, rows, extra, error, source, PRIMARY KEY(host,job))`
  - `history(host, job, at, hash, rows, extra)`
  - `changes(host, job, at, kind, label, before, after)`
  - `metrics(host, job, label, minute, min, avg, max)`
  - `demand(reader, host, job, until, PRIMARY KEY(reader,host,job))`
  - `heartbeat(host, scope, pid, at, PRIMARY KEY(host,scope))`
  - `cursors(client, host, last_change, PRIMARY KEY(client,host))`
  - `journal(id INTEGER PRIMARY KEY, at, host, source, kind, episode, text, refs)`
  - `episodes(id PRIMARY KEY, started, ended, host, source, summary)`
  - `memories(id PRIMARY KEY, host, situation_signals, situation_text, action, effect, sources, created, last_used, uses, successes, failures, explicit, pinned, strength, half_life, maturity, status, supersedes)`
  - `versions(kind, version, created, body, active, metrics)`
  - `tasks(id PRIMARY KEY, name, state, created, started, ended, input, output, error)`
  - `llm_calls(id INTEGER PRIMARY KEY, at, role, provider, model, ms, in_bytes, out_bytes, outcome, task)`
  - `knowledge_fts`, an FTS5 virtual table over `(kind, ref, text)`
  - `documents(id PRIMARY KEY, kind, ref, host, at, text, meta)`
  - `chunks(doc, seq, text, PRIMARY KEY(doc,seq))`
  - `vectors(kind, ref, model, dim, vec BLOB, PRIMARY KEY(kind,ref,model))`
  - `events(id INTEGER PRIMARY KEY, at, topic, source, payload)`
  - Indexes on `history(host,job,at)`, `changes(host,at)`, `journal(at)`.

- [ ] **Step 1: Write the failing tests** (patch `HOME` to a temp dir):
  - `test_connect_creates_schema_private`: every table above exists, `meta.schema_version == "1"`, file mode `0o600`, `journal_mode == "wal"`.
  - `test_write_read_roundtrip_with_extra`: a `WorkloadRows` with `usage={"12":("me",1.5,2.0)}` is written, read back, and `isinstance(..., WorkloadRows)`, with `.usage` equal after decode (tuples may come back as lists, so compare with `list()`). Same for an `Inventory` with `apps=[{"name":"X"}]`, `partial=False`, `procs={}`.
  - `test_write_masks_secrets_keeps_ids`: `("Command","psql postgres://u:pw@h/db")` is stored with `[redacted]@`, and `("ID","<64 hex chars>")` is stored unchanged.
  - `test_demand_ttl_and_refresh`: `want(..., ttl=10)` at t0. `wanted(now=t0+5)` contains the job; `wanted(now=t0+11)` is empty. `want_now` then `take_refresh` → True, and a second `take_refresh` → False.
  - `test_alive_by_scope`: `beat(scope="service")`. `alive(max_age=5, scope="service")` is True and False after 6 s. `scope="all"` matches any scope.
  - `test_publish_masks_and_caps`: a payload containing `token=abc123secret` is stored masked, and a 10 KB payload is truncated to `event_bytes`.
  - `test_connect_recovers_corrupt_file`: write `b"garbage"` to `path()`. `connect()` succeeds, and a file matching `state.sqlite3.corrupt-*` exists.
- [ ] **Step 2:** Run `python3 -m pytest -q tests/test_lucy_store.py`. Expected: FAIL.
- [ ] **Step 3:** Implement `lucy_store.py`. On `sqlite3.DatabaseError` at open, rename the file to `state.sqlite3.corrupt-<epoch>` and recreate it. Use the data-folder checks from `lazy_baseline.connect`.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run the full suite.
- [ ] **Step 5:** Commit with `feat: state.sqlite3 store with full schema`.

### Task 4: The collector

**Files:**
- Create: `lucy_collector.py`
- Test: `tests/test_lucy_collector.py`

**Interfaces:**
- Consumes: `lucy_store.*` (Task 3); `lucy_metrics.JOBS`; `lucy_services.exit_events` and `track_exits`
- Produces:
  - `default_jobs(scope: str = "all") -> dict[str, tuple[Callable, float]]`, from `lucy_metrics.JOBS`, keyed by `fn.__name__`. `scope="service"` drops `collector.interactive`; `scope="interactive"` keeps only those.
  - `class Collector(host: str, jobs: dict[str, tuple[Callable, float]], scope: str = "all", clock=time.time)` with:
    - `step() -> list[str]`: the names of jobs whose results were written this step;
    - `run(stop: threading.Event | None = None) -> None`;
    - `exit_seen: dict`.
  - `lock(scope: str) -> object | None`: a held `fcntl` lock on `<data_dir>/collector-<scope>.lock`, or None when it's already held.
  - `collect_once(names: list[str], host: str | None = None) -> dict[str, lucy_store.Reading]`
  - `main(argv: list[str]) -> int`, handling `run [--scope all|service|interactive]` and `once`.
- **Cadence in `step()`:**
  - `watched = wanted(...)`.
  - A watched job uses its interval. An unwatched state job uses `max(interval, floor_seconds)`. An unwatched metric job doesn't run.
  - `take_refresh()` resets every due time to now.
  - Jobs run in a `ThreadPoolExecutor(max_workers=7)`, one pending future per job, the same pattern as `Samples.tick`.
  - An exception is written as `error=str(exc)` with rows `[(name, str(exc))]`.
- **Exit tracking:** the `exit_log` logic moves here from `Samples.tick`. It is stored as job `exit_log`, with `exit_seen` kept in the reading's `extra`.
- **Heartbeat:** `beat()` runs every step; `run()` sleeps 0.5 s between steps.

- [ ] **Step 1: Write the failing tests**, using fake jobs and a fake clock:
  - `test_watched_job_runs_at_interval`: job `cpu` (metric, 2 s) is watched. Stepping at t=0, 1, 2.1 writes it at 0 and 2.1.
  - `test_unwatched_metric_skipped_state_uses_floor`: unwatched `cpu` never runs. Unwatched `storage` (interval 15) runs at 0, then not again until `floor_seconds`.
  - `test_refresh_forces_all_due`.
  - `test_job_exception_becomes_error_reading`.
  - `test_hung_job_does_not_block_others`: job A blocks on an Event, and job B (1 s) is still written at least twice over 3 fake seconds.
  - `test_second_collector_exits_on_lock`: `lock("all")` is held; `main(["run"])` returns 0 without writing a heartbeat.
  - `test_collect_once_writes_and_returns`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement `lucy_collector.py`.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run the full suite.
- [ ] **Step 5:** Commit with `feat: single collector with demand-driven cadence`.

### Task 5: Login service and `--collector` CLI

**Files:**
- Create: `lucy_service.py`
- Modify: `lucytop.py`. Add `--collector {run,once,on,off,status}` and `--scope`, and handle them before any tmux work, next to `--snapshot connections` at about line 1105. Also update `config/README.md`.
- Test: `tests/test_lucy_service.py`

**Interfaces:**
- Produces:
  - `label() -> str`: `LUCYTOP_COLLECTOR_LABEL` or `collector.label`
  - `argv(scope: str = "service") -> list[str]`: `[sys.executable, <repo>/lucytop.py, "--collector", "run", "--scope", scope]`
  - `launch_agent(label: str, argv: list[str], log: Path) -> bytes`: a plist with `RunAtLoad`, `KeepAlive`, `ProcessType=Background`, `Nice=10`, log paths, and `EnvironmentVariables` that include `HOME`
  - `systemd_unit(argv: list[str], log: Path) -> str`
  - `install(run=subprocess.run, platform=sys.platform) -> str`
  - `remove(run=subprocess.run, platform=sys.platform) -> str`
  - `status(run=subprocess.run, platform=sys.platform) -> dict`, with keys `installed`, `loaded`, `alive`, `beat_age`, `disabled`
  - `disabled() -> bool` and `set_disabled(flag: bool) -> None`, using the marker `<data_dir>/collector.off`
- **Paths:**
  - macOS: `~/Library/LaunchAgents/<label>.plist`, `launchctl bootstrap gui/<uid> <plist>`, `launchctl bootout gui/<uid>/<label>`, `launchctl print gui/<uid>/<label>` (loaded = exit 0).
  - Linux: `~/.config/systemd/user/<label>.service`, `systemctl --user daemon-reload`, `enable --now`, `disable --now`, `is-active`.
- **CLI:**
  - `on` → `set_disabled(False)`, then `install()`.
  - `off` → `remove()`, then `set_disabled(True)`.
  - `status` prints one line per key.

- [ ] **Step 1: Write the failing tests** (temp `HOME`, fake `run` recording calls):
  - `test_launch_agent_plist_fields`: `plistlib.loads` gives `Label`, `ProgramArguments == argv("service")`, `KeepAlive is True`.
  - `test_install_remove_macos_calls`: `install` writes the plist and calls `launchctl bootstrap gui/<uid> <path>`. `remove` calls `bootout`, deletes the file, and a second `remove` is harmless.
  - `test_install_remove_linux_calls`.
  - `test_off_sets_marker_on_clears`: the `--collector off` path leaves `collector.off`, and `on` removes it.
  - `test_status_reports_alive_from_heartbeat`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement `lucy_service.py` and the CLI wiring.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run the full suite.
- [ ] **Step 5:** Commit with `feat: collector login service with on/off/status`.

### Task 6: Readers: `StoreSamples` and `fetch`

**Files:**
- Create: `lucy_plane.py`
- Modify: `lucy_overview.py:469`. Choose `lucy_plane.StoreSamples(jobs, reader="rail" if rail else "home")` when `collector.viewers == "store"`, otherwise `m.Samples(jobs)`. Add `stale_note`, and show it after the panel title where titles are drawn.
- Test: `tests/test_lucy_plane.py`

**Interfaces:**
- Consumes: `lucy_store` (Task 3); `lucy_collector.collect_once` (Task 4)
- Produces:
  - `class StoreSamples(jobs: Iterable[Callable], reader: str, host: str | None = None)`. It has the attributes `values: dict[Callable, list]`, `exit_seen: dict`, `due` (an object whose `.clear()` calls `want_now`) and `pool: ThreadPoolExecutor(max_workers=2)`, plus:
    - `tick() -> None`: reads at most every 0.5 s, renews demand every `demand_ttl/2`, and after `start_grace` with no live collector calls `spawn_collector()` at most once every 30 s;
    - `rows(*jobs) -> list`: the same contract as `Samples.rows`, with `"Sampling…"` for missing jobs;
    - `age(job) -> float | None`;
    - `stale(job) -> bool`: true when age > `stale_factor` × interval.
  - `spawn_collector(scope: str = "all") -> None`: a detached `Popen` of `lucy_service.argv(scope)` with `start_new_session=True` and DEVNULL streams.
  - `fetch(jobs: list[Callable], fresh: bool = False, host: str | None = None) -> dict[Callable, lucy_store.Reading]`. If a job is missing, `fresh` is set, or a reading is stale while no collector is alive, it calls `collect_once` for those jobs and reads again.
  - `lucy_overview.stale_note(samples, jobs, now: float | None = None) -> str`: `""` when nothing is stale, otherwise `" · 40s old"` (under 60 s) or `" · 3m old"`, using the oldest stale job.
- `values` is keyed by function objects (`m.workloads`, `m.applications`, `m.docker`, `m.exit_log`), because `overview()` uses those keys.

- [ ] **Step 1: Write the failing tests** (temp `HOME`, populated store):
  - `test_store_samples_rows_match_store`.
  - `test_store_samples_registers_demand`: after `tick()`, `wanted()` contains the jobs.
  - `test_refresh_clear_sets_flag`: `samples.due.clear()` → `take_refresh()` is True.
  - `test_store_samples_spawns_when_dead`: with no heartbeat, a fake clock past `start_grace` and `spawn_collector` patched, there is one call. A second tick within 30 s makes no new call.
  - `test_store_samples_survives_locked_db`: with `lucy_store.read` patched to raise `sqlite3.OperationalError("database is locked")`, `tick()` doesn't raise and `rows()` keeps the last values.
  - `test_fetch_collects_missing_once`.
  - `test_stale_note_format`: ages 40 and 200 with interval 2 give `" · 40s old"` and `" · 3m old"`; a fresh reading gives `""`.
  - `test_overview_uses_store_samples_by_config`: with `viewers: local`, `m.Samples` is used.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement `lucy_plane.py` and the two small `lucy_overview` edits.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run the full suite, including the existing overview tests.
- [ ] **Step 5:** Commit with `feat: viewers read the collection plane`.

### Task 7: `--snapshot`, `report` and MCP read the plane

**Files:**
- Modify:
  - `lucy_overview.py:104-132`: `snapshot(section, fresh=False)` uses `lucy_plane.fetch` instead of its own executor. It prints a first line `As of HH:MM:SS · oldest reading Ns old`. Add `snapshot_text(section, fresh=False) -> str`, which captures `snapshot` output with `contextlib.redirect_stdout`.
  - `lucytop.py`: add the `--fresh` flag and pass it to `snapshot`. `report()` output starts with `Live · collected HH:MM:SS`.
  - `lucy_mcp.py:60-88`: `snapshot(section, match="", max_lines=0, fresh=False)` calls `lucy_overview.snapshot_text` in-process for every section except `connections`, which keeps its subprocess. `report` gets the same timestamp header.
  - `config/lucy_runbook.md`: add the snapshot cost note "store-backed, ~instant; fresh=True re-collects".
- Test: `tests/test_lucy_overview.py`, `tests/test_lucy_mcp.py`

**Interfaces:** Consumes `lucy_plane.fetch` (Task 6). Produces `lucy_overview.snapshot_text(section: str, fresh: bool = False) -> str`, and MCP `snapshot(..., fresh: bool = False)`.

- [ ] **Step 1: Write the failing tests**:
  - `test_snapshot_reads_store_without_running_jobs`: with jobs patched to raise if called and a populated store, the output contains the stored values and starts with `As of`.
  - `test_snapshot_fresh_collects`.
  - `test_mcp_snapshot_fast_from_store`: from a populated store, `lucy_mcp.snapshot("resources")` takes under 0.2 s and makes no `subprocess` call.
  - `test_report_has_live_header`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement the changes.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run the full suite.
- [ ] **Step 5:** Commit with `feat: snapshot and MCP read the plane`.

### Task 8: Start the collector from LucyTop, then verify end to end

**Files:**
- Modify:
  - `lucytop.py`: add `ensure_collector(call=main_call) -> str`, and call it at the end of `main_page()` and `restore_main()`.
  - `config/lucytop.yaml`: set `collector.interactive` to what the verification below finds.
  - `config/README.md`, `CLAUDE.md` (Architecture: collector, store, `--collector`), `config/lucy_runbook.md`.
- Test: `tests/test_lucy_main.py`

**Interfaces:**
- Produces: `ensure_collector(call=main_call) -> str`. It returns:
  - `"running"`: a scope-`all` or scope-`service` heartbeat is alive.
  - `"service"`: `collector.background` is set and the collector isn't disabled, so it calls `lucy_service.install()` if it isn't installed. If `collector.interactive` is non-empty, it also ensures the hidden window with `--scope interactive`.
  - `"window"`: otherwise. It creates a detached window, if one doesn't already exist: `new-window -d -t main: -n collector <argv("all")>`.

- [ ] **Step 1: Write the failing tests**:
  - `test_ensure_collector_prefers_running`.
  - `test_ensure_collector_installs_service`.
  - `test_ensure_collector_window_when_disabled`: the marker is set, so a `new-window … -n collector` call is made, and it isn't repeated when the window exists.
  - `test_main_page_calls_ensure_collector`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement the changes.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run the full suite.
- [ ] **Step 5: Harness verification.** Use `LUCYTOP_SOCKET=lucytest`, a scratch `HOME` and `PATH`, and `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test`. Never `lucytop-main`. Quote the output of each:
  1. `python3 lucytop.py --collector on && python3 lucytop.py --collector status`. Expected: `installed True`, `loaded True`, and `alive True` within 10 s.
  2. Start the layout. `pgrep -fl "collector run"` lists exactly one `--scope service` process (plus one `--scope interactive` only if that list is non-empty). Home and Rail render the same panels as before.
  3. **Find the jobs that need Terminal's permissions.** Run `python3 lucytop.py --collector once` from Terminal and compare it with the service's stored rows, job by job. Any job whose rows differ by "hidden", "Unavailable" or a permission message goes into `collector.interactive`.
  4. Stop the layout. `python3 lucytop.py --snapshot resources` prints `As of …` and returns in under 1 s.
  5. `python3 lucytop.py --collector off`. Afterwards the plist is gone, `launchctl print gui/$(id -u)/io.lucytop.collector.test` fails, and `collector.off` exists.
  6. **CPU.** Run `python3 lucy_measure.py baseline --seconds 300` with the layout running, using the scratch socket. Record collector + Home + Rail CPU next to the stage 0 figure in design 08 §6. If it's higher, stop and report; don't continue.
- [ ] **Step 6:** Commit with `feat: LucyTop keeps one collector alive; docs`.

### Task 9: Personal overrides and the settings schema

**Files:**
- Modify:
  - `lucy_config.py`: overrides merge for `load()`, plus prompt overrides in `prompt()`.
  - `lucy_mcp.py`: add the `setting` tool. It is **not** added to `lucy_panes.ALLOWED`.
  - `config/README.md`.
- Create: `lucy_settings.py`, `config/schema.yaml`
- Test: `tests/test_lucy_settings.py`, `tests/test_lucy_config.py`

**Interfaces:**
- **Override file:** `<data_dir>/settings.yaml` is keyed by config relpath, for example:

  ```yaml
  {"lucytop.yaml": {collector: {floor_seconds: 120}}, "data/connections.yaml": {...}}
  ```

- **Base vs. effective config:**
  - `lucy_config.load(relpath)` returns the base YAML deep-merged with `overrides().get(relpath.removeprefix("config/"), {})`. Dicts merge; anything else is replaced.
  - `lucy_config.base(relpath)` returns the unmerged repo YAML.
  - `data_dir()` is resolved from the **base** `paths.data_dir`, which avoids recursion; `paths.*` isn't overridable.
- **Prompts:** `lucy_config.prompt(name, **values)` uses `<data_dir>/prompts/<name>.yaml` when it exists. `prompt_layers(name) -> dict` returns `{"base": str, "yours": str | None, "effective": str}`.
- **`lucy_settings` produces:**
  - `schema() -> dict`, loaded from `config/schema.yaml` and keyed `"<relpath>:<dotted.path>"`. Each entry is `{type: int|float|bool|str|choice|list, min?, max?, choices?, desc, apply: live|restart}`. A key in the form `"lucytop.yaml:intervals.jobs.*"` covers every child.
  - `entries() -> list[dict]`: every leaf of every config file, as `{key, file, path, default, yours, effective, editable, desc, apply}`. A leaf is `editable` only if the schema covers it.
  - `validate(key: str, value) -> object`: coerces the value or raises `ValueError` with a reason.
  - `set_value(key: str, value) -> dict`: validates, writes the override atomically (0600), records a `versions` row with `kind="settings"` and the full overrides as the body, and records a journal row with `source="control"`, and publishes `settings.changed` with `{key, value}`.
  - `reset(key: str) -> dict`: removes the override.
  - `undo() -> dict | None`: restores the previous `settings` version.
  - `set_prompt(name: str, text: str) -> None`: raises `ValueError` unless the set of `$placeholders` (`string.Template.get_identifiers`) equals the base set. Writes `<data_dir>/prompts/<name>.yaml` and records a `versions` row with `kind="prompt:<name>"`.
  - `reset_prompt(name: str) -> None`.
  - `prompt_versions(name: str) -> list[dict]`.
- **MCP:** `setting(key: str, value: str)` calls `lucy_settings.set_value`, and returns the new effective value or the validation error.
- **The schema** must cover at least `collector.*`, `intervals.jobs.*`, `intervals.default_refresh`, `ui.layout.*`, `ui.order`, `ui.rail`, `ui.center`, `lazy.timeouts.*`, `lazy.context.*`, `lazy.models.*`, `lazy.approve_delay` and `limits.*`. It takes its descriptions from `config/README.md`.

- [ ] **Step 1: Write the failing tests** (temp `HOME`):
  - `test_override_merges_over_base`: an override of `collector.floor_seconds: 120` makes `get("collector.floor_seconds") == 120`, and `base(...)` is still 300.
  - `test_malformed_overrides_fall_back`: when `settings.yaml` contains `"::bad"`, `get()` returns the defaults and a warning goes to stderr. No exception is raised.
  - `test_validate_rejects_out_of_range`: `floor_seconds` below its schema minimum → `ValueError`.
  - `test_unschema_key_not_editable`: `set_value` on an uncovered key → `ValueError("not editable")`.
  - `test_set_undo_reset_cycle`: after set A, then set B, `undo()` restores A and `reset()` restores the default. Two `versions` rows exist.
  - `test_prompt_override_requires_same_placeholders`: removing `$checks` from `lazy_agent` → `ValueError`. With placeholders kept, `prompt("lazy_agent", …)` uses the override.
  - `test_paths_not_overridable`.
  - `test_mcp_setting_not_preallowed`: `"mcp__lucytop__setting"` isn't in `lucy_panes.ALLOWED`.
  - `test_runtime_never_writes_repo_config`: after `set_value` and `set_prompt`, `git status --porcelain config/` is empty.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement the changes. Keep `load()` cached, but key the overrides cache on the file's mtime so edits apply without a restart.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run the full suite.
- [ ] **Step 5:** Commit with `feat: personal overrides, settings schema, prompt overrides`.

### Task 10: The Control window (F8)

**Files:**
- Modify: `lucytop.py`
  - Add `control_page() -> None` and `control_command(kind: str) -> list[str]`.
  - Add the F8 binding.
  - Add a status-bar button `F8 Control`.
  - `restore_main()` keeps an existing Control window.
  - Add the argument `--control-pane {settings,services,prompts}`.
- Create: `lucy_control.py` (Task 11 fills in the viewers; this task adds a stub view per kind that draws its title)
- Test: `tests/test_lucy_main.py`

**Interfaces:**
- `control_page()` creates window `main:Control` if it's missing, with three panes:
  - left top: Settings, about 60% of height;
  - left bottom: Services;
  - right: Context & Prompts, `ui.control.prompts_share` of the width (add to config and schema, default `0.45`).
- Pane ids are stored as `@lucy_ctl_settings`, `@lucy_ctl_services` and `@lucy_ctl_prompts`. The titles are `Settings     F8`, `Services & Tasks` and `Context & Prompts`.
- **F8** is bound to `control_page` (via `lucytop.py --control`, a hidden flag) and then `select-window -t main:Control`. **F2** still runs `select-window -t main:LucyTop`.
- `lucy_control.view(screen, kind: str, read_key, back) -> None` is the entry point used by `--control-pane`.

- [ ] **Step 1: Write the failing tests** (mock `main_call`):
  - `test_control_page_creates_window_and_three_panes`.
  - `test_control_page_idempotent`.
  - `test_f8_binding_and_status_button`.
  - `test_restore_main_keeps_control_window`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement the changes.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run the full suite.
- [ ] **Step 5:** Commit with `feat: LucyTop Control window on F8`.

### Task 11: Settings, Services and Context & Prompts panes (stage 1 scope)

**Files:**
- Modify: `lucy_control.py`, `config/lucy_runbook.md` (add Control's keys to the panes table, plus the recipe "change a setting"), `CLAUDE.md` (Control window in the layout table).
- Test: `tests/test_lucy_control.py`

**Interfaces:**
- Consumes:
  - `lucy_settings.*` (Task 9);
  - `lucy_service.status` and `install`/`remove`/`set_disabled` (Task 5);
  - `lucy_store.read`, `wanted` and `want_now` (Task 3);
  - `lucy_config.prompt_layers` (Task 9);
  - `lucy_layout.fit`/`wrap`.
- Produces pure render functions, which are tested without curses:
  - `settings_lines(entries: list[dict], width: int, filter: str = "", selected: int = 0) -> list[str]`. Each row is `path  yours→ / default  [restart]`. A non-editable row shows `🔒` and, when selected, its reason.
  - `services_lines(status: dict, readings: dict, watched: set[str], width: int) -> list[str]`. It shows collector state and the heartbeat age, and each job with its interval, last-collected age and "watched" mark.
  - `prompt_lines(name: str, layers: dict, mode: str, width: int) -> list[str]`, where `mode` is one of `effective`, `base`, `yours` or `diff`. `diff` is a `difflib.unified_diff` of base against yours.
- **Keys:**

  | Pane | Keys |
  |---|---|
  | Settings | `↑↓` move · `e`/Enter edit (inline input line; validation error shown in red, value kept) · `r` reset (asks `⚠ Reset <path>?`) · `u` undo · `/` filter · `Esc` clear |
  | Services | `o` collector on/off (asks `⚠ Turn collector off?`) · `f` refresh now (`want_now`) |
  | Context & Prompts | `↑↓` select prompt · `1` effective · `2` base · `3` yours · `4` diff · `e` edit yours in `$EDITOR` (curses suspended; on save `set_prompt`; a placeholder mismatch shows the error and keeps a temp copy) · `r` reset yours (asks) · `v` versions (Enter restores) |

- Every view refreshes after an edit. A setting marked `apply: restart` shows `restart <pane> to apply`.

- [ ] **Step 1: Write the failing tests**:
  - `test_settings_lines_show_default_and_yours`: `floor_seconds` overridden to 120 shows `120` and `default 300`.
  - `test_settings_lines_lock_uneditable`.
  - `test_services_lines_ages_and_watched`.
  - `test_prompt_lines_diff_mode`: the diff contains `-`/`+` lines for a changed sentence.
  - `test_edit_flow_rejects_invalid_keeps_value`: driven with a fake `read_key`, an invalid value leaves the override file unchanged.
  - `test_confirm_prompts_use_warning_form`: the off and reset confirmations match `lucy_mcp.CONFIRMING`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement the viewers in `lucy_control.py`, reusing `read_key`, the mouse decoding and the `lucy_layout` helpers the way `lucy_connections.view` does.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run the full suite.
- [ ] **Step 5: Harness check.** Use `LUCYTOP_SOCKET=lucytest` with a scratch `HOME`.
  1. F8 opens Control, showing three titled panes.
  2. Edit `collector.floor_seconds` to 120. Services shows the new cadence after the next step, and `<scratch HOME>/…/settings.yaml` has the override. `git status config/` is clean.
  3. Edit `lazy_agent` and save it without `$checks`. It's refused with the reason. Saving with the placeholders intact makes `4` diff show the change.
  4. F2 returns to the computer dashboard.

  Quote the pane captures.
- [ ] **Step 6:** Commit with `feat: Control panes for settings, services and prompts`.

---

## Effect check (two weeks after stage 1; recorded in design 08 §6)
- Re-run `python3 lucy_measure.py baseline`. Expected: CPU at or below stage 0. Lucy's discovery per turn may not move much until stage 2's summary and `brief()`, so record it but don't judge it yet.
