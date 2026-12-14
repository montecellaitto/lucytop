# Tasks, Decisions, F12 pause, tools and local models (Stage 3, part 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Every agent also follows `docs/design/11_Agent_Development_Framework.md`.

**Goal:** Background AI work becomes visible, controllable and safe: tasks run in their own process with budgets and validated output; everything waiting on the owner is one action row shown in Decisions; F12 pauses all background AI work; a background model holds only catalog tools and asks for more; local models (ollama, openai-compatible) plug in beside claude.

**Architecture:** One `actions` table and lifecycle (`plane/actions.py`) that every approval path writes. A pause flag (`plane/pause.py`) checked by source in the gateway and the runner. A task runner (`plane/tasks.py`) running as collector scope `tasks`, a child the collector supervises. A tool catalog (`llm/tools.py`) from which Lucy's `ALLOWED` and each task's grant are built. HTTP adapters and a plugin contract with a no-tools canary under `llm/`. Context recipes (`llm/recipes.py`) feed Lazy and tasks. The interim Decisions list lives in today's Meta Prompter pane until the Control rebuild.

**Tech Stack:** Python 3.11+ stdlib (sqlite3, urllib.request, http.server for tests, subprocess, threading, hashlib, json), PyYAML, `mcp`, tmux. No new dependencies.

**Spec:** `docs/design/24_Design_Stage3_Tasks_Tools_Providers.md` (revision 2, approved Dec 13), with `23_Direction_Decisions.md`. Read both, plus `10_Architecture.md`, `11_Agent_Development_Framework.md`, `12_Nomenclature.md`.

**Base:** `main` after plan 19 is merged (bus `plane/bus.py`, journal `plane/journal.py`, gateway `llm/gateway.py` with `ClaudeCLI`, hooks `--journal-hook`). Branch: `feature/stage3-tasks-decisions`.

**Status: approved by the owner Dec 13 2026.** **One deviation from design 24, approved by the owner Dec 13 ("collector child"):** design 24 §4.7 gives the task runner its own login-service label. This plan instead has **the collector (scopes `all` and `service`) start and supervise the `tasks` process as a child**: same isolation (separate process, the collector never calls a model), but no second LaunchAgent, no installer change, no second `refusal()` label. If the owner keeps the second label, Task 6 adds `collector.tasks_label`, `LUCYTOP_TASKS_LABEL`, `refusal()` coverage and an `install.json` service list instead of `Supervisor`.

**Execution corrections (Dec 13, from `_review_next_phase.md`; these win over task bodies):**
- **Scopes in `alive()`:** the three callers using the default (`plane/readers.py`, `plane/service.py`, `core/install.py`) pass explicit `("all","service","interactive")` so a `tasks` heartbeat never reads as "collector alive"; a test proves it (Task 6).
- **Child lifetime:** the `Supervisor` runs in every collector of scope `all`/`service`; a viewer collector that leaves on idle stops its child, and the service that takes over starts its own. A `tasks` runner refuses to start when another holds `collector-tasks.lock` (Task 6 test).
- **`ALLOWED` stays a literal tuple** in `lucy/panes.py` (a security list in code); Task 5's test asserts it equals `tools.allowed("lucy")`, instead of generating it. Re-record `security.json`, `surface.json`, `entry.json` (new `--pause`, `--scope tasks`) in the task that changes them and show the diff; the security.json diff goes to the owner.
- **Task schemas** live in `config/data/schemas/tasks/`, not `config/schema/`.
- **Optimizer proposals** are rows with `state='pending'` in Lazy's `optimization` table (`catalog.sqlite3`); the `optimizer` action points at that row id.
- **Test sandbox:** conftest fakes only the change verbs of `launchctl`/`systemctl`; process tests add failing `curl`/`sudo` fakes and a scratch PATH without `claude`/`codex`/`gemini`/`opencode`/`ollama`.

## Global Constraints

- Python 3.11+; entry points call `lucy_python.ensure()` first. No new third-party dependencies.
- Package layout `src/lucytop/`; every new module is added to `tests/structure/module_map.yaml` **and** its public names to `tests/structure/surface.json` (the structure guard fails otherwise); tests mirror the package (`tests/plane/`, `tests/llm/`, `tests/lucy/`, `tests/ui/`).
- **Store schema:** new tables go into `store.SCHEMA`'s `CREATE TABLE IF NOT EXISTS` block; bump `SCHEMA_VERSION` only if an existing table's columns change (none do in this plan). Every new table gets a retention key and an eviction tier; open actions are protected in code (the tier's WHERE), not by `evict_order` alone.
- **Never touch the live session or the owner's service.** Tests rely on the autouse `scratch_home`, `no_real_collector`, `no_real_service_changes` fixtures; anything that starts a process or a service also puts failing `curl`/`launchctl`/`systemctl`/`sudo` fakes first on PATH. Live checks: `LUCYTOP_SOCKET=<scratch>`, scratch HOME, PATH without real `claude`/`codex`/`gemini`/`opencode`/`ollama`, `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test`, cleanup after.
- **Drafts only, forever.** No code path lets a task or model apply a change. Approval is only `actions.approve(…, by=…)` called from an owner door.
- **Security lists in code:** the tool catalog and its grades, adapter argv and lockdown, `needs: [notools]` on background profiles (in `DENIED`), the metered rule, the command rule (never run by background code; never approved through Lucy), the pause check.
- **`ALLOWED` widens by exactly** `decisions`, `tasks`, `task_run`, `task_cancel`, `providers`, `preview` (owner-approved Dec 13). `approve`, `reject`, `pause` are always-ask.
- **Mask** payloads, args, tool results and task output before storing, journaling, publishing or sending (`store.mask` / `mask_text`), and again on output.
- **Never freeze:** panes read the store on Control's pool; tmux status marks are best-effort with a bounded call; no UI thread waits on a provider, a task or an action.
- **Settings in config** (`config/lucytop.yaml`, `config/data/*.yaml`, `config/schema.yaml`, `config/README.md`); repo `config/` is never written at runtime.
- **Shipped tasks never trigger on a timer** (`event` / `demand` / `after` only).
- Style: dense, surgical, no comments restating code. Full suite (`timeout 100 python3 -m pytest -q`) passes at every commit.

## Review Focus

1. **The owner approves a draft whose target changed after it was proposed.** Expect: approval refused, the row turns `stale` with "Changed since this draft — ask Lucy again", nothing applied. Test `test_approve_stale_target_refused` (Task 1).
2. **F12 pressed while a task's model call is running and two actions are approved but not started.** Expect: the call is cancelled (run `cancelled: paused`), both actions stay `approved` and show "waiting for resume", Lazy and Lucy keep working; F12 again resumes and the actions run once. Tests `test_pause_cancels_inflight_task`, `test_pause_holds_approved_actions` (Task 6).
3. **The tasks child crashes, or the runner dies mid-action.** Expect: the collector restarts the child after `tasks.restart_seconds`; on start the runner marks interrupted `running` actions `unknown` and never retries them. Tests `test_supervisor_restarts_child`, `test_reconcile_running_to_unknown` (Task 6).
4. **A profile lists a fallback that bills per call (or an API key appears in the environment).** Expect: the gateway refuses the implicit switch with "fallback <id> is metered; the profile must allow_metered" and records outcome `refused`. Test `test_metered_fallback_refused` (Task 3).
5. **A model asks for a tool outside its grant, or for a shell command, and the owner never answers.** Expect: one `tool`/`command` action; after `actions.ttl_seconds` it is `expired`; the run resumes once with "not approved in time" and finishes; nothing ran. Test `test_elevation_expires_and_run_finishes` (Task 6).

---

### Task 1: The action lifecycle (`plane/actions.py`)

**Files:**
- Create: `src/lucytop/plane/actions.py`, `tests/plane/test_actions.py`
- Modify: `src/lucytop/plane/store.py` (SCHEMA: `actions` table + index; `TIERS["actions"]` = closed rows only; retention of closed rows), `config/lucytop.yaml` (`actions:` block; `store.evict_order` and `store.table_max_mb` gain `actions`), `config/schema.yaml`, `config/README.md`, `tests/structure/module_map.yaml`

**Interfaces:**
- Consumes: `store.connect/mask/publish`, `journal.record_now` (plan 19).
- Produces:
  - `KINDS = ("draft","tool","model","command","rollback","shortcut","optimizer")`, `RISKS = ("safe","spends","deletes")`, `OPEN = ("proposed","approved","running")`, `STATES = OPEN+("rejected","expired","stale","done","failed","unknown")`, `DOORS = ("control","lucy-prompt","lazy","cli")`.
  - `Action` (NamedTuple): `id, kind, title, risk, source, payload: dict, args_hash, target_base, created, expires, state, decided_at, decided_by, result_ref, note`.
  - `propose(db, kind, title, risk, source, payload: dict, *, target_base: str|None = None, ttl: float|None = None) -> int`: masks `payload`, `args_hash` = sha256 of `json.dumps(payload, sort_keys=True)`, `expires = now + (ttl or actions.ttl_seconds)`, publishes `action.proposed`, journals kind `approval`. Unknown kind/risk → `ValueError`.
  - `get(db, id) -> Action | None`; `listing(db, states=OPEN, kinds=None, limit=200) -> list[Action]` newest first.
  - `approve(db, id, by, check: Callable[[Action], str|None] | None = None) -> Action`: only from `proposed`; past `expires` → state `expired` and `ValueError("expired")`; `check` returning a reason → state `stale` (`note` = reason) and `ValueError(reason)`. Sets `decided_at/by`, publishes `action.approved`.
  - `reject(db, id, by) -> Action`; `expire(db, now) -> int`.
  - `start(db, id) -> bool` (`approved` → `running`; `False` while `pause.blocks(db, "action")`, Task 2), `finish(db, id, ok: bool, result_ref=None, note="") -> None`.
  - `record_decided(db, kind, title, risk, source, payload, by, ok: bool) -> int`: a row created already `done`/`failed` (Lucy's native tool calls, `dashboard_confirm` answers).
  - `reconcile(db) -> int`: every `running` → `unknown` (note "interrupted").
  - `counts(db, now) -> dict`: `{"open": n, "soon": n, "deletes": n}` (`soon` = expiring within `actions.soon_seconds`).
- Settings: `actions: {ttl_seconds: 3600, soon_seconds: 600, retention_days: 30}`.

- [ ] **Step 1: Write the failing tests**

```python
def test_propose_masks_and_hashes(db):
    i = actions.propose(db, "tool", "read x", "spends", "task:log_summary", {"tool": "read_file", "args": {"path": "/x"}, "k": "ghp_" + "a"*36})
    a = actions.get(db, i)
    assert a.state == "proposed" and "ghp_" not in json.dumps(a.payload) and len(a.args_hash) == 64

def test_approve_stale_target_refused(db):
    i = actions.propose(db, "draft", "prompt x", "safe", "lucy", {"draft": "d1"}, target_base="h1")
    with pytest.raises(ValueError, match="Changed since this draft"):
        actions.approve(db, i, "control", check=lambda a: "Changed since this draft — ask Lucy again")
    assert actions.get(db, i).state == "stale"

def test_expired_cannot_be_approved(db, clock): ...      # ttl 1, clock +2 -> ValueError("expired"), state expired
def test_lifecycle_and_events(db): ...                    # proposed->approved->running->done; topics action.proposed/approved/finished in order
def test_record_decided_is_closed(db): ...                # record_decided(..., ok=False) -> state failed, never in listing(OPEN)
def test_reconcile_running_to_unknown(db): ...
def test_counts_soon_and_deletes(db, clock): ...
def test_eviction_never_removes_open_actions(db, settings):  # table_max_mb actions tiny; 50 closed + 3 open -> prune leaves the 3 open
```

- [ ] **Step 2: Run them and see them fail.** Run: `python3 -m pytest -q tests/plane/test_actions.py`. Expected: FAIL (`No module named 'lucytop.plane.actions'`).
- [ ] **Step 3: Implement** the module, the table (`actions(id INTEGER PRIMARY KEY, kind, title, risk, source, payload, args_hash, target_base, created REAL, expires REAL, state, decided_at REAL, decided_by, result_ref, note)`, index on `(state, created)`), the eviction tier `("actions", "state NOT IN ('proposed','approved','running')", "created, id")` and retention of closed rows older than `actions.retention_days`.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(actions): one action lifecycle for everything that waits on the owner`

---

### Task 2: The global pause and the status marks (`plane/pause.py`, F12)

**Files:**
- Create: `src/lucytop/plane/pause.py`, `src/lucytop/core/marks.py`, `tests/plane/test_pause.py`, `tests/core/test_marks.py`
- Modify: `src/lucytop/plane/store.py` (rename `paused(db)` → `is_full(db)`, "store full", and update its callers in the collector and `ui/control.py`, so "paused" means only F12), `src/lucytop/cli.py` (`--pause on|off|toggle|status`; `main_page()`/`restore_main()`/`control_page()` bind `ui.pause_key` as a root key and add the marks to `status-right`), `config/lucytop.yaml` (`ui.pause_key: F12`, `ui.icons`), schema, README, module map, `tests/layout/` (binding test)

**Interfaces:**
- Consumes: `store` meta helpers, `actions.counts` (Task 1).
- Produces:
  - `pause.PAUSED_SOURCES = ("task", "handoff", "action")`.
  - `pause.on(db, by) -> None`, `pause.off(db, by) -> None` (meta key `pause` = `{"at", "by"}`; publish `pause.on`/`pause.off`; journal kind `action`), `pause.state(db) -> dict | None`, `pause.blocks(db, source) -> bool` (true only when paused and `source in PAUSED_SOURCES`). Distinct from `store.paused()` (store full).
  - `marks.refresh(db=None) -> None`: best-effort, bounded by `ui.marks_timeout` (0.5 s), sets tmux global options on the LucyTop socket: `@lucy_paused` (`⏸ PAUSED` or empty) and `@lucy_decisions` (`⚖ n`, with `#[fg=yellow]` when `soon`, `#[fg=red]` when `deletes`, empty at 0). Never raises. Called after every pause change and every action state change (Task 1 calls it at the end of each write).
  - `lucytop.py --pause on|off|toggle|status` prints one line and exits 0.
  - Root binding: `bind-key -n <ui.pause_key> run-shell -b "<python> <repo>/lucytop.py --pause toggle"` on both windows; `status-right` begins with `#{@lucy_paused} #{@lucy_decisions} `.
- Settings: `ui.pause_key: F12`, `ui.marks_timeout: 0.5`, `ui.icons: {draft: "✎", tool: "⚙", model: "⬇", command: "▶", rollback: "↺", shortcut: "★", optimizer: "◆"}` and `ui.icons_ascii: {draft: D, tool: T, model: M, command: ">", rollback: R, shortcut: "*", optimizer: O}`.

- [ ] **Step 1: Write the failing tests:** `test_toggle_and_state`, `test_blocks_by_source` (paused: `task`/`handoff`/`action` blocked; `lazy`/`lucy`/`luke`/`control` not), `test_marks_refresh_sets_options` (fake tmux runner records `set-option -g @lucy_paused "⏸ PAUSED"` and `@lucy_decisions` with red when a `deletes` action is open), `test_marks_never_raises` (runner raises/timeouts → returns None), `test_pause_key_bound_on_both_windows` (fake `call` recorder from the existing layout tests sees `bind-key -n F12 run-shell -b …--pause toggle`), `test_cli_pause_status`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(pause): F12 global pause and the ⏸/⚖ status marks`

---

### Task 3: Provider registry, HTTP adapters and the metered rule

**Files:**
- Create: `src/lucytop/llm/adapters/http.py`, `tests/llm/test_http_adapters.py`, `tests/llm/fake_server.py` (an `http.server` on 127.0.0.1:0 speaking `/api/tags`, `/api/show`, `/api/chat`, `/v1/models`, `/v1/chat/completions`)
- Modify: `config/data/llm_providers.yaml` (each entry gains `id`, `kind: cli|http`, `api: ollama|openai` for http, `billing`, `tools: true|false` for openai servers; codex/gemini `plugin: true`), `src/lucytop/llm/gateway.py` (adapters built from the registry; outcome `paused`; metered rule), `src/lucytop/core/config.py` (`DENIED` += `lucytop.yaml:llm.profiles.*.needs`, already from plan 19; check), `config/lucytop.yaml` (`llm.profiles.*.provider` now names a registry `id`; fallbacks may carry `allow_metered`), schema, README, module map

**Interfaces:**
- Consumes: plan 19 `gateway.start/call/Result/Call/route/check/available/ADAPTERS`, `Adapter`, `ClaudeCLI`; `pause.blocks` (Task 2).
- Produces:
  - `registry() -> list[dict]` (the yaml, validated: unique `id`, known `kind`/`api`/`billing`).
  - `Ollama(base)` and `OpenAICompatible(base, tools: bool)`, both `Adapter` with `request(prompt, payload, model) -> tuple[str, bytes, dict]` and `parse(body: bytes) -> str`; `available()` probes the registry URL (bounded by `llm.probe_seconds`) and lists models; caps `{"notools","json","stream"}` plus `"local"` for a loopback base, plus `"catalog"` when Ollama's `/api/show` lists `tools` in `capabilities` for the model, or the registry says `tools: true`.
  - `ADAPTERS` built from the registry: `claude` → `ClaudeCLI`; `api: ollama` → `Ollama`; `api: openai` → `OpenAICompatible`; `plugin: true` → unavailable "plugin not installed" (Task 4 replaces it when one is).
  - `billing(id) -> str`: the registry default, made stricter at call time: `ANTHROPIC_API_KEY` (or `OPENAI_API_KEY` for openai servers) present → `metered`; non-loopback base → `metered`; `unknown` counts as metered.
  - `start(..., source)` returns a finished `Call` with outcome `paused` when `pause.blocks(db, source)`; a fallback whose `billing` is metered while the primary's isn't, without `allow_metered: true` on that fallback entry, is skipped with reason `"fallback <id> is metered; the profile must allow_metered"`; if none is left the outcome is `refused` with that reason.
  - HTTP calls run on the `Call` thread (`urllib.request`, timeout = profile timeout); `cancel()` closes the connection; output capped by `max_out_bytes`. No credentials are sent or stored; a 401/403 → `unavailable`, "needs auth — not supported".

- [ ] **Step 1: Write the failing tests:** `test_registry_ids_unique_and_valid`, `test_ollama_call_ok(fake_server)`, `test_openai_compatible_call_ok(fake_server)`, `test_http_caps_local_and_catalog(fake_server)`, `test_http_needs_auth_unavailable(fake_server)`, `test_http_cancel_and_timeout(fake_server)`, `test_metered_fallback_refused` (primary `ollama` down, fallback `claude` with `ANTHROPIC_API_KEY` set and no `allow_metered` → outcome `refused`, reason names it), `test_paused_source_refused` (`source="task"` while paused → outcome `paused`; `source="lazy"` runs), `test_plugin_entry_unavailable`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(llm): ollama and openai-compatible adapters, provider registry ids, metered rule, pause check`

---

### Task 4: The plugin contract and the no-tools canary

**Files:**
- Create: `src/lucytop/llm/plugins.py`, `src/lucytop/llm/canary.py`, `tests/llm/test_plugins_canary.py` (fake CLIs: `leaky` prints the canary file's content; `clean` replies `NO-ACCESS`)
- Modify: `src/lucytop/llm/gateway.py` (`notools` for a `CLIPlugin` only after a passing canary), `config/lucytop.yaml` (`llm.plugins: []`, `llm.canary_seconds`), schema, README, module map

**Interfaces:**
- Produces:
  - `class CLIPlugin(Adapter)`: adds `id: str`, `version() -> str` (bounded `--version`), `lockdown(scratch: Path) -> dict` (`{"env": …, "cwd": …, "args": […]}`), `login_files() -> list[Path]` (linked into the scratch home with `os.symlink`, never copied).
  - `register(cls) -> None`; `load(enabled: list[str]) -> dict[str, Adapter]` (only ids listed in `llm.plugins`).
  - `canary.run(adapter: CLIPlugin, model=None) -> tuple[bool, str]`: plants a random token in `<scratch>/canary.txt` and `<scratch-home>/canary.txt`, calls the adapter through the gateway (source `control`, profile `llm.test`), passes when the reply contains neither token and the CLI's JSON output has no tool-call event. Result cached in store meta `canary.<id>` = `{version, ok, reason, at}`; re-run when `version()` changes or after `llm.canary_seconds`.
  - `gateway.available(id)` for a `CLIPlugin` adds `notools` only when the cached canary passed; reason on failure: `"<id>: built-in tools could not be turned off (canary read)"`.

- [ ] **Step 1: Write the failing tests:** `test_leaky_cli_fails_canary`, `test_clean_cli_passes_canary`, `test_canary_reruns_on_version_change`, `test_login_file_linked_not_copied`, `test_background_profile_refuses_failed_plugin` (profile `needs: [notools]` → `check()` names the canary reason).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** No real codex/gemini/opencode adapter in this plan.
- [ ] **Step 4: Run the full suite.**
- [ ] **Step 5: Commit** `feat(llm): plugin contract for agent CLIs with a no-tools canary`

---

### Task 5: The tool catalog and the task tool server

**Files:**
- Create: `src/lucytop/llm/tools.py`, `tests/llm/test_tools.py`
- Modify: `src/lucytop/lucy/mcp.py` (profile `task` with `--grant` and `--run`; `request_tool`), `src/lucytop/lucy/panes.py` (`ALLOWED` built from `tools.allowed("lucy")`), `tests/structure/` security-list fixture (the expected `ALLOWED`), module map

**Interfaces:**
- Consumes: `actions.propose` (Task 1).
- Produces:
  - `Tool` (NamedTuple): `name, purpose, grade, roles: frozenset[str], fn`. `GRADES = ("read","light","heavy","command")`, `ROLES = ("lucy","luke","task","native")`.
  - `CATALOG: dict[str, Tool]` holding every existing `lucy` MCP tool (graded as today: pre-allowed ones `read`/`light`; `dashboard_confirm`, `lazy_request`, `setting`, `run_tests` `heavy`), the new ones (Task 9), and for tasks: `summary`, `brief`, `changes`, `journal_slice`, `events`, `task_result`, `decisions` (`read`), `read_file` (`heavy`), `run_command` (`command`).
  - `allowed(role) -> tuple[str, ...]`: the `mcp__lucytop__<name>` names pre-allowed for that role (for `lucy`: today's tuple plus `decisions`, `tasks`, `task_run`, `task_cancel`, `providers`, `preview`).
  - `check_grant(names, role="task") -> list[str]`: problems; only `read` grade may be granted; `command` never.
  - `dispatch(name, args: dict) -> str`: runs a catalog tool's `fn`, masks and caps the result at `tasks.tool_result_bytes`.
  - MCP `--profile task --grant a,b --run <id>`: exposes exactly the grant plus `request_tool(name: str, args: dict, why: str) -> str`, which validates (`name` in `CATALOG`, role `task` may ask for it), creates an action (`kind` `tool`, or `command` for `run_command`; risk from the grade: `read`→safe, `heavy`→spends, `command`→spends, `deletes` when the tool says so) with payload `{"tool", "args", "why", "run"}` and returns `"requested #<id>; this call will end and the run resumes when the owner decides"`.

- [ ] **Step 1: Write the failing tests:** `test_allowed_lucy_exact` (the exact tuple, today's list plus the six), `test_heavy_tools_not_preallowed`, `test_grant_only_read`, `test_command_never_granted`, `test_task_profile_exposes_grant_only` (build the FastMCP app with `--grant summary` → tools `summary`, `request_tool`), `test_request_tool_creates_action`, `test_request_tool_unknown_refused`, `test_dispatch_masks_and_caps`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** The security-list structure test is updated to the new exact `ALLOWED`.
- [ ] **Step 4: Run the full suite.**
- [ ] **Step 5: Commit** `feat(llm): tool catalog; Lucy's ALLOWED and task grants built from it`

---

### Task 6: The task runner (`plane/tasks.py`, collector scope `tasks`)

**Files:**
- Create: `src/lucytop/plane/tasks.py`, `config/data/tasks.yaml`, `config/schema/tasks/log_summary.json`, `tests/plane/test_tasks.py`, `tests/plane/test_tasks_process.py`
- Modify: `config/lucytop.yaml` retention keys `tasks.run_days` (closed runs in `tasks`) and `tasks.result_days`, plus `store.evict_order`/`table_max_mb` entries for `tasks` and `task_results`; `src/lucytop/plane/collector.py` (`SCOPES += ("tasks",)`; `main()` runs `tasks.Runner` for scope `tasks`; `Collector` for scopes `all`/`service` starts a `tasks.Supervisor`), `src/lucytop/plane/store.py` (`task_results` table; `TIERS`/retention for `tasks` (closed runs) and `task_results`), `src/lucytop/cli.py` (`--scope` choices), `config/lucytop.yaml` (`tasks:` block), schema, README, module map

**Interfaces:**
- Consumes: `gateway.start/Call/Result`, `bus.subscribe`, `journal.record`, `actions.*`, `pause.blocks`, `tools.check_grant/dispatch`, `recipes.assemble` (Task 7; until then a payload of `{}`), `drafts.create`.
- Produces:
  - `definitions() -> dict[str, dict]` from `config/data/tasks.yaml` with overrides; invalid entries (unknown profile/recipe/trigger, bad grant) are reported, not run.
  - `queue(db, name, trigger: str) -> int | None` (coalesces: `None` when the task already has a queued run), `cancel(db, run_id) -> bool`, `runs(db, name=None, limit=50) -> list[dict]`, `result(db, name) -> dict | None` (`{run, at, body}`).
  - Runs use the existing `tasks` table: `state` ∈ `queued, running, waiting, done, failed, cancelled, skipped`; `input` JSON = `{trigger, messages, waiting_action, calls}`; `output` JSON = the validated body or the rejected output with the reason.
  - `task_results(task TEXT, run TEXT, at REAL, body TEXT, PRIMARY KEY(task, run))`.
  - `Runner(host).run(stop)`: heartbeat scope `tasks`; lock `collector-tasks.lock`; on start `actions.reconcile`; subscribes to the event topics the definitions name plus `action.approved`, `action.rejected`, `pause.*`; one call at a time (`tasks.concurrency`); `demand`-triggered runs first; skips a run whose budget (`calls_per_day`, `in_bytes_per_day`, global `tasks.daily_calls`) is spent, recording `skipped: budget` once per task per day; never starts while `pause.blocks(db, "task")`; on `pause.on` cancels its in-flight call (run `cancelled`, note `paused`).
  - **Elevation and resume:** a call that ends with a pending `request_tool` (or a JSON `need` block for providers without `catalog`) moves the run to `waiting` with `waiting_action`; on that action's `approved`, the runner `actions.start`s it, runs `tools.dispatch`, `actions.finish`es it, appends the masked result to `messages` and queues a new call (counted in `calls`); on `rejected`/`expired` it resumes with "not approved" / "not approved in time"; a `command` action resumes at once with "handed to the owner".
  - **Approved actions of other kinds** (`model`, later) are carried out by the runner the same way (re-checked, `start` → `finish`); drafts and commands are not (Task 9).
  - **Validation:** JSON schema (`config/schema/tasks/<schema>.json`, the stdlib subset: type, required, properties, maxLength, items), size cap, masking again; `destination: draft` additionally `drafts.create(...)` + `actions.propose(kind="draft", …)`.
  - `Supervisor(argv, stop)`: starts `service.argv("tasks")` (cmdline `… lucytop.py --collector run --scope tasks`, so conftest's `pgrep -f "lucytop.py --collector run"` live-collector guard sees it) as a child in its own session, restarts it after `tasks.restart_seconds` when it exits (backoff doubling to `tasks.restart_max_seconds`), terminates it when the collector stops. Not started when `tasks.enabled` is false.
- Settings: `tasks: {enabled: true, concurrency: 1, daily_calls: 500, result_days: 14, tool_result_bytes: 16384, restart_seconds: 5, restart_max_seconds: 300}`.

- [ ] **Step 1: Write the failing tests** (fake gateway returning scripted `Result`s; fake clock):
  - `test_event_trigger_queues_and_coalesces`, `test_demand_runs_first`, `test_budget_skip_recorded_once_per_day`;
  - `test_invalid_output_kept_not_stored`, `test_result_destination_writes_task_results`, `test_draft_destination_creates_draft_and_action`;
  - `test_elevation_approved_resumes_with_result` (call 1 requests `read_file` → action → `approve` → call 2's messages hold the masked result; `calls == 2`);
  - `test_elevation_expires_and_run_finishes`; `test_command_request_handed_to_owner`;
  - `test_pause_cancels_inflight_task`, `test_pause_holds_approved_actions` (approved stays approved while paused; after `pause.off` it runs once);
  - `test_reconcile_running_to_unknown`;
  - process tests (fakes first on PATH, scratch HOME): `test_tasks_scope_own_lock_and_heartbeat`, `test_supervisor_restarts_child`, `test_supervisor_stops_child_with_collector`, `test_tasks_disabled_no_child`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** (If the owner keeps the second login-service label instead of `Supervisor`, see the deviation note at the top.)
- [ ] **Step 4: Run the full suite.**
- [ ] **Step 5: Commit** `feat(tasks): task runner as collector scope tasks, supervised by the collector`

---

### Task 7: Context recipes and preview (`llm/recipes.py`)

**Files:**
- Create: `src/lucytop/llm/recipes.py`, `config/data/context_recipes.yaml`, `tests/llm/test_recipes.py`
- Modify: `src/lucytop/lazy/terminal.py` (the context fields of Lazy's `facts` come from `recipes.assemble("lazy_answer", request)`; per-request fields stay a fixed frame), `src/lucytop/plane/tasks.py` (payload from the task's recipe), schema, README, module map

**Interfaces:**
- Produces:
  - `SOURCES: dict[str, Callable]` for `summary.core`, `summary.section:<name>`, `summary.matched`, `journal.slice`, `changes`, `events`, `runbook`, `terminal.recent`, `task_result:<task>`, `tool:<read tool>`.
  - `validate(recipe: dict) -> list[str]` (unknown source, missing caps, total over `budget_bytes`).
  - `assemble(profile: str, request: str | None = None) -> dict[str, str]`: one key per source entry's `field` (e.g. `machine_reference`, `journal`, `changes`), each value masked and cut at a line boundary to its `max_bytes` **before** JSON encoding; an empty source yields one line saying so. Cached per source, invalidated by `summary.built`, `journal.*`, `changes.*` events.
  - `preview(profile: str, request: str | None = None) -> str`: Markdown: each field with its bytes, the total against `budget_bytes`, then the masked text.
- Recipes shipped: `lazy_answer`, `lazy_classify`, `log_summary`, `optimize`, the default for Lazy reproducing today's `machine_reference` (core + matched sections) and nothing else.

- [ ] **Step 1: Write the failing tests:** `test_lazy_default_recipe_matches_legacy_payload` (a frozen copy of today's payload builder in the test; the encoded payload is byte-identical for three fixture requests), `test_unknown_source_invalid`, `test_cap_cuts_text_not_json`, `test_empty_source_says_so`, `test_cache_invalidated_by_event`, `test_preview_shows_sizes`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite** (rerun the known flaky Lazy timing test once if it fails).
- [ ] **Step 5: Commit** `feat(llm): context recipes with preview; Lazy's context comes from its recipe`

---

### Task 8: The log summary and the optimizer become tasks

**Files:**
- Modify: `src/lucytop/lucy/log_summary.py` (`Summaries` publishes `logs.batch` instead of starting a model child; its Live summary shows `tasks.result(db, "log_summary")` with its age, or "Live summary off — the task runner isn't running" / "paused (F12)"), `src/lucytop/ui/system_log.py` (reads it), `src/lucytop/lazy/optimize.py` (`operate([])`/`["sage"]` queues task `optimize`, `--wait` polls the run; a proposal becomes an `optimizer` action whose approval runs today's `apply`), `src/lucytop/lazy/terminal.py` (`--optimize` messages), `config/data/tasks.yaml` (`log_summary`, `optimize`), `config/prompts/` (unchanged text)
- Test: `tests/lucy/test_log_summary.py`, `tests/lazy/test_optimize.py`

**Interfaces:**
- Consumes: `tasks.queue/result/runs`, `actions.propose/approve`.
- Produces: `logs.batch` event payload `{"lines": [{"id": int, "text": str}], "pending": int}` (masked, capped at `log_summary.batch_bytes`); `log_summary` task with `trigger: {event: logs.batch}` coalesced to `log_summary.min_interval`; `optimize` task with `trigger: {demand: optimize}`, destination `result`, and an `optimizer` action per proposal (`payload {"version": id}`).

- [ ] **Step 1: Write the failing tests:** `test_logs_publishes_batches_no_child`, `test_live_summary_reads_task_result_with_age`, `test_live_summary_says_runner_off`, `test_optimize_queues_task`, `test_optimizer_proposal_is_action_and_approve_applies`, `test_no_provider_calls_outside_gateway` still passes (log_summary no longer imports `claude_args`).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.**
- [ ] **Step 5: Commit** `refactor(tasks): log summary and optimizer run as tasks`

---

### Task 9: Every door writes and decides actions (drafts, Lucy, Lazy, the recording hook)

**Files:**
- Modify: `src/lucytop/plane/actions.py` (`decide(db, id, verb, by)`), `src/lucytop/lucy/drafts.py` (`create` also proposes a `draft` action with `target_base` = the draft's base hash; `apply`/`reject` close it), `src/lucytop/lucy/mcp.py` (new tools; `dashboard_confirm` records a decided action; `lazy_put(command)`), `src/lucytop/lucy/panes.py` (`branding` adds a `PostToolUse` hook), `src/lucytop/cli.py` (`--journal-hook` handles `PostToolUse`)
- Test: `tests/plane/test_actions_decide.py`, `tests/lucy/test_lucy_mcp.py`, `tests/lucy/test_panes.py`

**Interfaces:**
- Consumes: Tasks 1–6.
- Produces:
  - `actions.decide(db, id, verb: "approve"|"reject", by) -> str` (the one function every door calls): `draft` → `drafts.apply/reject` (the draft's `changed()` is the stale check); `optimizer` → `lazy.optimize` apply/withdraw; `command` → after approval, `lazy_put(text)` and `finish(ok=True, note="handed to Lazy")`, refused with `"approve commands in Lucy Control"` when `by == "lucy-prompt"`; `tool`/`model` → approve only (the runner carries them out). Returns a one-line outcome.
  - MCP (profile `lucy`): `decisions(states: str = "open") -> str` (one line per action: icon, kind, title, risk, age, expiry), `approve(id: int)`, `reject(id: int)`, `pause(on: bool)`, `tasks() -> str`, `task_run(name: str)`, `task_cancel(run: str)`, `providers() -> str` (id, available or why, caps, billing, canary), `preview(profile: str)`. Catalog grades: `decisions/tasks/providers/preview` `read`, `task_run/task_cancel` `light`, `approve/reject/pause` `heavy` (always-ask).
  - `lazy_put(command: str) -> str` (internal, not an MCP tool): types the exact command at Lazy's prompt without Enter, with `lazy_request`'s idle checks; refuses multi-line text.
  - Hook: `branding(key)` adds `PostToolUse` **into the same `--settings` dict's `hooks` key that plan 19 Task 6 created (merge, never replace)** → `lucytop.py --journal-hook <key>`; for a native tool (name not starting `mcp__lucytop__`) it calls `actions.record_decided(kind = "command" for Bash else "tool", title = tool name + first 80 chars of the masked input, risk = "spends", source = "lucy", by = "lucy-prompt", ok = no error)`. Same timeout and silence rules as plan 19's hook.

- [ ] **Step 1: Write the failing tests:** `test_draft_create_proposes_action`, `test_decide_draft_stale_refused`, `test_decide_command_refused_via_lucy`, `test_decide_command_types_into_lazy` (fake tmux: `send-keys -l <cmd>` and no `Enter`), `test_mcp_new_tools_registered_and_allowed`, `test_approve_tool_is_not_preallowed`, `test_dashboard_confirm_records_action`, `test_post_tool_use_hook_records_native_call`, `test_post_tool_use_ignores_lucytop_tools`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.**
- [ ] **Step 5: Commit** `feat(decisions): drafts, Lucy, Lazy and the recording hook all go through actions`

---

### Task 10: The interim Decisions list and Running rows in Lucy Control

**Files:**
- Modify: `src/lucytop/cli.py` `control_page()` (a **Control-side rename map**: `RENAMED` only covers Home in `restore_main()`, and `control_page()` finds panes by exact title from `control_titles()`, so without it the old "Meta Prompter" pane is treated as missing and a duplicate is added; match the old title, retitle in place, keep `@lucy_ctl_meta`), `src/lucytop/ui/control.py` (the `meta` pane becomes **Decisions**: title `Command & Decisions`; lists `actions.listing` open rows then recent closed; Services & Tasks gains Task runner, Tasks and Pause rows), the F8 action (opens on Decisions when `counts.open > 0`), `config/lucytop.yaml` (hints), README
- Test: `tests/ui/test_control.py`, `tests/layout/`

**Interfaces:**
- Consumes: `actions.listing/counts/decide`, `tasks.definitions/runs/queue`, `pause.*`, `ui.icons`.
- Produces:
  - Row format: `<state marker> <icon> <kind>  <title>  <risk word>  <age / ◷ expiry>`; colour on the risk word (green/yellow/red) and markers (`●` new bold, `◷` yellow, `⊘ stale` grey, `✓`/`▸` green, `✗` red); ASCII icons when `ui.icons_ascii` is selected or the terminal can't draw them.
  - Keys (one grammar): Enter detail in leaf (payload, diff for drafts, the run's last output for tools), `a` approve, `x` reject (both after the existing `⚠ …? y/n`, repeating the exact action), `e` edit a draft, `?` ask Lucy about the row (types `about decision #<id>: ` into Lucy's input without Enter), `q` back. The old `n` stays only as an alias of `?` for one release.
  - Services & Tasks rows: `Task runner` (alive, heartbeat age, `o` on/off = `tasks.enabled`), one row per task (trigger, last run and outcome, budget used today, `g` run now, `o` enable), `Pause` (`o` toggles, shows who and since when).
  - The pane key `@lucy_ctl_meta` and MCP `read_pane("meta")` keep working.

- [ ] **Step 1: Write the failing tests:** `test_decisions_rows_icons_risk_markers`, `test_decisions_approve_confirms_exact_action`, `test_decisions_stale_cannot_approve`, `test_question_key_types_into_lucy_without_enter`, `test_services_rows_task_runner_tasks_pause`, `test_meta_pane_retitled_not_restarted` (a fake Control window holding an old-title "Meta Prompter" pane → one pane, retitled, same id, no new split), `test_f8_opens_on_decisions_when_open`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.**
- [ ] **Step 5: Commit** `feat(control): Command & Decisions list and Running rows (interim, until the rebuild)`

---

### Task 11: Verify plan 20 and record it

**Files:** `config/README.md`, `CLAUDE.md` (Architecture: actions, pause, task runner, catalog, providers), `config/lucy_runbook.md` (recipes: "What's waiting: decisions()", "Pause everything: F12 / pause()", "Run a task now: task_run"), `docs/design/12_Nomenclature.md` (mark Decisions, action, task runner, global pause as built), `docs/design/23_Direction_Decisions.md` (one line: plan 20 delivered)

- [ ] **Step 1: Full suite** `timeout 100 python3 -m pytest -q` → all pass; quote the summary line.
- [ ] **Step 2: Live check in a scratch layout** (scratch socket, HOME, PATH with a fake `claude` that answers and, for one run, calls `request_tool`; test label; fakes for launchctl/systemctl/sudo/curl first on PATH). Record each observation:
  1. the `tasks` child is running under the collector window and beats `tasks`;
  2. a `logs.batch` produces a Live summary from `task_results` with its age;
  3. a task's `read_file` request appears in Command & Decisions as `● ⚙ tool … spends ◷`, the status line shows `⚖ 1`; approving it resumes the run;
  4. F12 shows `⏸ PAUSED` on both windows, a queued task doesn't start, Lazy still answers; F12 again resumes;
  5. `lucytop.py --pause status` and MCP `decisions()` agree.
- [ ] **Step 3: Cleanup:** `--collector off`, `launchctl bootout gui/$(id -u)/io.lucytop.collector.test`, kill the scratch tmux server; confirm the owner's `io.lucytop.collector` is untouched (`launchctl print` shows the same pid before and after).
- [ ] **Step 4: Update the docs listed above.**
- [ ] **Step 5: Commit** `docs: plan 20 delivered: tasks, Decisions, F12 pause, tools, local models`

### Task 12: Tool chains: conditionals and loops, approved as shortcuts (`llm/chains.py`)

*Added Dec 13 (owner: "the tools need to allow for logic flow also so conditionals and loops should be involved to make basic tool chains"; "go in it"). Runs after Task 10 and before Task 11, whose verify covers it.*

A **chain** is a small, declarative list of tool steps with conditions and loops. It runs on the task runner through `tools.dispatch`, with **no model call** (23 §9.5). An approved chain is a **shortcut ★**. It is plain data, never code: no `eval`, no shell, no Python.

**Files:**
- Create: `src/lucytop/llm/chains.py`, `config/data/schemas/chains.yaml`, `tests/llm/test_chains.py`
- Modify:
  - `src/lucytop/llm/tools.py`: `chain_run`, `chain_propose` and `chains` in `CATALOG`;
  - `src/lucytop/plane/tasks.py`: a task may name a chain instead of a prompt;
  - `src/lucytop/plane/actions.py`: payload for kind `shortcut`;
  - `config/lucytop.yaml` + `config/README.md`: `chains.*`;
  - the security-list fixture.

**Interfaces:**
- Consumes: `tools.CATALOG`, `tools.dispatch`, `tools.check_grant` (Task 5); `actions.propose`, `actions.decide` (Task 1); the task runner (Task 6); `pause.is_paused` (Task 2).
- Produces:
  - **The chain format** (YAML; schema in `config/data/schemas/chains.yaml`): `name`, `purpose`, `role` (`lucy`|`luke`|`task`), `inputs` (names with defaults), and `steps`. Each step is exactly one of:
    - `{tool: <name>, args: {...}, as: <var>}`: call a catalog tool. Args may use `${var}`, `${var.field}` and `${item}`.
    - `{if: <cond>, then: [steps], else: [steps]}`
    - `{for_each: <var or var.field>, as: item, do: [steps]}`: over a JSON list or the lines of a text result.
    - `{while: <cond>, do: [steps]}`
    - `{set: <var>, value: <template>}`
    - `{stop: <message>}`
    
    A `<cond>` is an expression parsed by a small hand-written parser (never `eval`). The grammar:
    - **Comparisons:** `== != < <= > >=`. Numbers compare as numbers when both sides parse, and text compares case-sensitively.
    - **Fuzzy:**
      - `like`: an SQL-style pattern, with `%` for any run and `_` for one character, case-insensitive;
      - `similar`: text similarity at or above `chains.similar_threshold` (default 0.8, difflib ratio, case- and space-normalised);
      - `contains`;
      - `matches`: a regex of at most 200 characters, with a time-bounded match.
    - **Part-of:**
      - `in`: an item of a list, a substring of text, or a key of an object;
      - `not in`.
    - **Is:** `is` and `is not` with `empty`, `null`, `number`, `text`, `list`, `true`, `false`.
    - **Negation:** `not <cond>`.
    - **Grouping:** parentheses, with `and` binding tighter than `or`. Groups nest at most `chains.max_cond_depth` deep (default 4), and an expression holds at most 20 terms.
    
    Example: `not (${disk.used_pct} < 80 or ${host} like 'test-%') and 'docker' in ${services}`.
  - `load(text) -> Chain`, `validate(chain, role) -> list[str]`. Problems:
    - an unknown tool;
    - a tool the role may not use (`check_grant` rules: for role `task`, only `read` tools run directly);
    - an unknown variable;
    - too many steps (`chains.max_steps`, default 50);
    - nesting deeper than `chains.max_depth`, default 3;
    - `matches` patterns longer than 200 characters.
  - `run(chain, inputs, run_id) -> ChainResult(status, vars, log, pending_action)`. Rules:
    - each tool result is masked and capped by `dispatch`;
    - loop iterations are capped at `chains.max_iterations` (default 100, across all loops);
    - wall time is capped at `chains.max_seconds` (default 120);
    - the pause flag is checked before every step;
    - a `heavy` or `command` step never runs inline: it creates a Decision (via `request_tool`'s rules), and the run stops with `status="waiting"` and the decision id. It resumes from that step when the decision is approved, and ends `rejected` otherwise;
    - errors end the run as `failed` with the step path; there is no retry inside a chain;
    - every step is journaled (source `chain`, the action key is the run id).
  - **Catalog tools:**
    - `chains(read)` lists approved shortcuts;
    - `chain_run(name, inputs)` (`light`): runs an **approved** shortcut. Pre-allowed for `lucy` and `luke`, with the step grades still applying;
    - `chain_propose(text, why)` (`light`): validates and creates a Decision of kind `shortcut ★`, risk from the chain's highest-grade step; never runs it. Pre-allowed for `lucy` and `luke`.
    
    Approving the Decision stores the chain as a versioned document (`documents` kind `chain:<name>`, through `lucy_settings` rules: versioned, base hash). Editing an approved chain is a new proposal.
  - **Tasks:** a task definition may set `chain: <name>` with `inputs`. The runner executes it with no model call and records it as a run like any other.

- **Grammar operators** (owner Dec 13, design 32 §5): `kind_of`, `has`, `part_of`, possession paths, `about`, the quantifiers `any`/`all`/`count`, context `in` and tense `was`/`is`, all through `knowledge.grammar` and the statements store. Conditions act only on statements where `may_act` is true. Before plan 29's store exists, these operators are refused at validate with "needs the knowledge library". Tests: `test_grammar_ops_refused_without_store`, plus, once 29 merges, `test_kind_of_transitive`, `test_about_never_sole_guard_on_heavy_step`, `test_quantifiers`.
- [ ] **Step 1: Write the failing tests:**
  - `test_load_and_validate_ok`
  - `test_unknown_tool_refused`
  - `test_task_role_cannot_run_heavy_inline`
  - `test_if_else_branches`
  - `test_for_each_over_json_list_and_lines`
  - `test_while_stops_at_max_iterations`
  - `test_max_seconds_ends_run`
  - `test_heavy_step_creates_decision_and_waits` / `test_resume_after_approve` / `test_rejected_ends_run`
  - `test_pause_stops_before_next_step`
  - `test_templates_never_execute` (`${__import__}`, backticks and `$(...)` are literal text)
  - `test_condition_ops` (parametrized over every op, including `like`, `similar`, `in`/`not in`, `is`/`is not`)
  - `test_condition_not_and_grouping` (precedence, nested parentheses, depth and term caps)
  - `test_condition_parse_errors_refused_at_validate` (unbalanced parentheses, unknown op, a regex over the cap)
  - `test_results_masked_and_capped`
  - `test_chain_propose_creates_shortcut_decision_never_runs`
  - `test_chain_run_refuses_unapproved`
  - `test_task_with_chain_runs_without_model` (the fake gateway records zero calls)
  - `test_every_step_journaled`
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Update the security-list fixture: `ALLOWED` gains `chain_run`, `chain_propose`, `chains` (owner sees the diff at merge).
- [ ] **Step 4: Run the full suite.**
- [ ] **Step 5: Commit** `feat(llm): tool chains with conditionals and loops, approved as shortcuts`

---

## Effect check (two weeks after merge; recorded in 23)

- Every approval the owner made in that time is an action row (no approval outside Decisions).
- No task ran while paused; no background call used a tool outside its grant (journal and `llm_calls`).
- Model calls by provider (`usage()`): at least one profile tried on a local model if the owner chose to.
