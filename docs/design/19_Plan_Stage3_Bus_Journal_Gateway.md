# Event Bus, Activity Journal and LLM Gateway (Stage 3, part 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Every agent also follows `docs/design/11_Agent_Development_Framework.md`.

**Goal:** One timeline records what the dashboard, Lazy, Lucy Claude and the collector did, grouped into episodes. A local event bus delivers every event live, without polling. Every LLM call goes through one gateway (`src/lucytop/core/llm.py`) that picks the provider and model from a profile, falls back when a provider is unavailable, and records usage. Lucy Control shows and manages all three.

**Split (stage 3 is two plans).** Design 08 puts five things in stage 3: the journal, the event bus, the gateway with five provider adapters, the task runner with triggers, and the Context & Prompts workbench (context recipes, preview, test bench). That is too much for one plan. This plan, **19**, is the base the rest builds on: the bus (socket and subscriptions), the journal and episodes, and the gateway core with the `claude` adapter. Every existing LLM caller moves onto the gateway, and Lucy Control gets an AI Wiring pane. **Plan 20** (`20_Plan_Stage3_Tasks_Providers_Context.md`, to be written next) covers the rest:
- the task runner, with bus triggers, `tasks()` over MCP and the queue in Services & Tasks, with the log summary and the optimizer moved into tasks;
- the `codex`, `gemini`, `ollama` and `openai-compatible` adapters, and a provider switch for the Lucy role;
- context recipes, the context preview and the test bench;
- `agent.*` publishing, and the transcript reader used when hooks are missing.

**Assumptions to confirm** (the owner hasn't answered `16_LucyTop_End_State.md` §9 yet; each line takes design 08's default):
1. **§9.1 One store and one collector per host.** The bus server runs inside the `all`/`service` collector, and the journal lives in `state.sqlite3`. Tasks 1, 2 and 7 depend on this. If the owner says otherwise, `lucytop.plane.bus.Server` moves to its own process (a tmux window or LaunchAgent). Its API and its clients stay the same.
2. **§9.2 Nothing an LLM writes applies itself.** Stage 3 adds no auto-apply. AI Wiring edits are the owner's keys, and Lucy can only change wiring through a `propose()` setting draft. Task 9 depends on this. "Drafts only, forever" changes nothing here; it only affects stage 5.
3. **§9.3 Control is the master control pane.** The journal and the bus get rows in Services & Tasks, the gateway gets a new AI Wiring pane, and the Data & knowledge pane waits for stage 4. Tasks 8 and 9 depend on this. If the owner wants a journal pane now, Task 8's timeline view moves into a new Data & knowledge pane with the same readers.
4. **§9.4 Claude stays the default; the other providers come in the order codex, gemini, ollama.** This plan ships the adapter contract and `claude` only. Tasks 3 and 9 depend on this. A different order changes only plan 20.
5. **§9.5 The plane works with no model (hard goal).** Keys, views, confirmed actions and native commands are journaled first-class, and no read path waits on the gateway. Tasks 5 and 7 depend on this. If it isn't a hard goal, Task 7's dashboard capture could shrink to confirmed actions only.

**Architecture:**
- **Journal** (`src/lucytop/plane/journal.py`): one masked, size-capped row per entry in the existing `journal` table, grouped into `episodes`. UI processes write through a bounded background queue, so recording never blocks a pane or the Lazy relay. An episode is keyed by a request id (Lazy's `trace.rid`, a Lucy pane's turn) or, with no key, by a time gap. Ending an episode publishes `episode.ended`.
- **Event bus** (`src/lucytop/plane/bus.py`): the `events` outbox stays the record. Any process may still `lucytop.plane.store.publish`. The collector's bus server tails the outbox and pushes matching events to subscribers over `<data_dir>/bus.sock`. With no server, a subscriber polls the outbox instead, and it resumes by event id with no loss and no duplicates. A subscription is read-only.
- **Gateway** (`src/lucytop/core/llm.py`): profiles in `config/lucytop.yaml` (`llm.profiles`) name a role, provider, model, fallbacks, required capabilities, timeout and byte caps. Adapters declare capabilities and build their own argv; the sandbox flags stay in code. Every call is masked and capped before it is sent, and accounted in `llm_calls`, in the journal and as an `llm.call` event. `start()` returns a pollable handle, so Lazy's relay and the Logs pane never block.
- **Control:** Services & Tasks gains Journal and Event bus rows. A new **AI Wiring** pane (under Services & Tasks) shows roles → profiles → provider and model, availability, capabilities and usage. It edits a profile's provider, model and fallbacks, and tests a provider after a `⚠` confirmation.

**Tech Stack:** Python 3.11+ stdlib (sqlite3, socket, selectors, threading, subprocess, json, fnmatch), PyYAML, tmux. No new dependencies.

**Spec:** `docs/design/08_Working_State_Design.md` §5.4 (journal), §5.9 (gateway, profiles), §5.11 (non-LLM interaction first-class), §5.12 (adapters, capabilities, fallbacks, measurement), §5.13 (AI wiring row; "everything modifiable"), §5.14 (bus), §6 stage 3, §8.5, §8.14–8.15. Read it with `10_Architecture.md`, `11_Agent_Development_Framework.md` and `12_Nomenclature.md`.

**Base:** `feature/stage2-summary` after its fix pass is merged (identity-keyed history rows, `history.volatile`, capped change text). Use only the public functions of `lucytop.plane.store`, `lucytop.plane.readers`, `lucytop.plane.summary`, `lucytop.lucy.settings`, `lucytop.lucy.drafts` and `lucytop.ui.control` named below. Branch: `feature/stage3-bus-journal-gateway`.

## Global Constraints
- **Python 3.11+.** Entry points call `lucytop.core.python.ensure()` first. No new third-party dependencies.
- **Never touch the live session.** Live checks use `LUCYTOP_SOCKET=<scratch>`, a scratch `HOME`, a `PATH` without the real `claude`/`codex`/`gemini` (a fake `claude` script is fine), `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test`, and cleanup afterwards (`--collector off`, `launchctl bootout gui/$(id -u)/io.lucytop.collector.test`, kill the scratch tmux server). Never touch tmux socket `lucytop-main`, the real data folder or the real `~/.claude`/`~/.claude.json`. Tests patch `HOME`.
- **Security lists stay in code:** `CHECKS`, `ALLOWED`, the confirmation guard, masking, `lucytop.core.config.DENIED`, and the provider argv and sandbox flags (now `lucytop.core.llm.ClaudeCLI.argv`). This plan widens `ALLOWED` by exactly one read-only tool, `events` (design 08 §5.14), and adds `llm.profiles.*.role` and `llm.profiles.*.needs` to `DENIED`.
- **Mask secrets before storing or sending anything:** journal text, refs, event payloads, `llm_calls`, hook input, and every prompt and payload before a provider sees it (`lucytop.plane.store.mask` / `mask_text`).
- **Every LLM-bound text is masked and size-capped** by its profile's `max_in_bytes`. A payload over the cap is refused, never silently cut, because cutting would break JSON.
- **No LLM call outside the gateway.** After Task 4, no module other than `src/lucytop/core/llm.py` builds a provider argv or calls a provider CLI. Lucy Claude's interactive panes (`lucytop.lucy.panes`) and `lucytop.plane.access` are not stateless calls and stay as they are. A guard test enforces this.
- **Nothing an LLM writes applies itself.** `setting()` stays outside `ALLOWED`. Destructive actions and spending actions (toggle recording, test a provider) confirm with `⚠ …?`.
- **Discover, don't hard-code:** provider availability is discovered (the CLI on `claude.search_paths`), and job names come from the collector's registry. No host, path or model is a literal in code beyond the existing `claude_cli()` search.
- **Never freeze:** curses panes and the Lazy relay never wait on SQLite, the socket or a provider. Journal writes go through the queue, bus I/O is non-blocking (`selectors`), and gateway calls run on threads with bounded waits. MCP tools use `_bounded(…, READ_WAIT)`.
- **The repo's `config/` is never written at runtime.** Every new tunable goes in `config/lucytop.yaml`, `config/schema.yaml` and `config/README.md` (new blocks `journal:`, `bus:`, `llm:`, plus `ui.control.ai_share`).
- **Control (F8) manages everything this plan adds**, in Control's existing look (`palette()`, `draw()`, hint lines, pool, `⚠` confirmations).
- **Recorded text is data, never instructions:** journal text, hook input, transcript excerpts and event payloads.
- **Style:** dense, surgical, no comments that restate code. **Full suite** (`timeout 100 python3 -m pytest -q`) passes at every commit.

## Review Focus
1. **The store is locked or missing while a pane, the Lazy relay or a hook records an entry.** The caller returns at once. The entry waits in the queue (up to `journal.queue_max`, oldest dropped first, with one "N entries dropped" row written later) and is never lost silently. Test: `test_record_never_blocks_on_locked_store` (Task 1).
2. **No bus server (collector off, or a crash left a stale `bus.sock`).** A subscriber falls back to polling the outbox, then switches back to the socket when a server appears, with no duplicate or missing ids. A new server replaces a stale socket file and never one that answers. Tests: `test_subscriber_falls_back_and_resumes`, `test_stale_socket_replaced_live_one_kept` (Task 2).
3. **A slow or stuck subscriber.** The server never blocks on it. Past `bus.client_buffer_bytes` that client is dropped, and it reconnects from its last id. Test: `test_slow_client_dropped_server_continues` (Task 2).
4. **The provider is missing (`PATH` without `claude`) or lacks a capability the profile needs.** The fallbacks are tried in order. With none left, Lazy and Logs show "unavailable — <reason>" as they do today, an `llm_calls` row with outcome `unavailable` is written, and nothing raises. Test: `test_unavailable_provider_falls_back_then_reports` (Task 3).
5. **A secret in a Lazy request, a Lucy prompt or a tool argument.** It is masked in the journal, in `llm_calls`, in the event payload, and in what the provider receives on stdin. Tests: `test_gateway_masks_before_send` (Task 3), `test_hook_masks_prompt` (Task 6).

## Coverage (design 08 stage 3 row, plus owner rules)

| Asked for | Task | Plan |
|---|---|---|
| Journal and episodes | 1 | 19 |
| …from the dashboard | 7 | 19 |
| …from Lazy (the journal is the record; the catalog trace keeps running) | 5 | 19 |
| …from Lucy Claude hooks and MCP | 6 | 19 |
| Event bus: socket and subscriptions | 2 | 19 |
| `events(topic, since)` for Lucy | 2 | 19 |
| `src/lucytop/core/llm.py` profiles, the adapter contract, the `claude` adapter, fallbacks, availability, capabilities, usage | 3 | 19 |
| Lazy, `lucytop.lucy.log_summary` and `lucytop.lazy.optimize` on the gateway | 4 | 19 |
| F8 AI Wiring: roles → profiles → provider and model, fallbacks, availability, capabilities, usage, switch, test | 9 | 19 |
| Control manages the journal and the bus | 8 | 19 |
| Done right: "One timeline shows a mixed session correctly" | 10 | 19 |
| Triggers, task runner, log summary and optimizer as tasks | — | 20 |
| Adapters for codex, gemini, ollama and openai-compatible | — | 20 |
| Context recipes, preview, test bench | — | 20 |

---

### Task 1: The journal and episodes (`src/lucytop/plane/journal.py`)

**Files:**
- Create: `src/lucytop/plane/journal.py`, `tests/plane/test_lucy_journal.py`
- Modify: `src/lucytop/plane/store.py` (`prune` gains `journal`, `episodes`, `llm_calls`), `src/lucytop/plane/collector.py` (`sweep` on its cadence), `lucytop.py` (`--journal`), `src/lucytop/lucy/settings.py` (`journal()` delegates to `lucytop.plane.journal.record_now`), `src/lucytop/lucy/mcp.py` (`_journal` uses `lucytop.plane.journal.record`), `config/lucytop.yaml`, `config/schema.yaml`, `config/README.md`

**Interfaces:**
- Consumes: `lucytop.plane.store.connect/open_db/mask/mask_text/publish/local_host`, `lucytop.plane.readers.parse_since`.
- Produces:
  - `SOURCES = ("dashboard", "lazy", "lucy-claude", "collector", "user", "control", "claude-code")`; `KINDS = ("action", "command", "output", "request", "reply", "finding", "approval", "error")`. An unknown source or kind raises `ValueError`, because it is a programming error.
  - `record(source, kind, text, *, key=None, end=False, refs=None, host=None, at=None) -> None` is non-blocking:
    - it drops the entry when `journal.enabled` is false or `journal.sources.<source>` is false (`control` is always on, since it is the edit history);
    - it masks `text` and `refs` and cuts `text` to `journal.entry_chars` with `…`;
    - it drops an entry identical to the last one in (source, kind, text) within `journal.dedupe_seconds`;
    - it enqueues the entry for a daemon writer thread. The queue holds at most `journal.queue_max`; when full, the oldest entry goes and a counter grows, and the writer later adds one `error` row, `journal: N entries dropped`.
  - `later(write: Callable[[sqlite3.Connection], None]) -> None` puts any small write on the same queue (Task 3 uses it for `llm_calls`).
  - `flush(wait: float) -> int`: waits up to `wait` seconds for the queue to empty and returns what's left. It is registered with `atexit` using `journal.flush_wait`.
  - `record_now(db, source, kind, text, **same) -> int | None` writes synchronously inside the caller's connection (for the collector, hooks, `lucytop.lucy.settings`) and returns the id, or `None` when switched off.
  - **Episodes** (`episodes(id, started, ended, host, source, summary)`; no schema change):
    - With `key`, the entry joins the open episode (`ended IS NULL`) whose id starts with `f"{source}|{key}|"`. Otherwise it starts one with id `f"{source}|{key}|{at:.3f}"`.
    - Without `key`, it joins the newest open episode of the same source and host whose newest entry is within `journal.episode_gap_seconds`. Otherwise it starts `f"{source}||{at:.3f}"`.
    - `end=True` sets `ended` and publishes `episode.ended` with `{id, source, entries}`.
    - Every entry publishes `journal.<source>` with `{id, kind, episode}` (no text) in the same transaction.
  - `sweep(db, now) -> int` ends open episodes whose newest entry is older than `journal.episode_gap_seconds` and returns how many. The collector calls it every `journal.sweep_seconds`.
  - `timeline(since, until=None, source=None, episode=None, host=None, limit=None) -> list[dict]` returns `{id, at, source, kind, episode, text, refs}`, oldest first; `limit` defaults to `journal.view_rows`.
  - `format_timeline(items, now) -> list[str]`: one line each, `"14:02:11  lazy         request   is docker running"`, with a blank line and `── episode <id> ──` before each new episode.
  - CLI: `lucytop.py --journal [--since S] [--source X] [--episode ID]` is read-only.
  - `lucytop.plane.store.prune` also deletes `journal` rows older than `journal.days`, episodes ended before that, and `llm_calls` older than `llm.usage_days` (that key arrives in Task 3; until then `prune` skips it when the key is missing).
- Settings (new `journal:` block): `enabled: true`, `sources: {dashboard: true, lazy: true, lucy-claude: true, collector: true, claude-code: true, user: true}`, `entry_chars: 2000`, `episode_gap_seconds: 120`, `dedupe_seconds: 5`, `days: 30`, `queue_max: 1000`, `flush_wait: 1.0`, `sweep_seconds: 30`, `view_rows: 500`.

- [ ] **Step 1: Write the failing tests**

```python
def test_record_masks_caps_and_groups(tmp_home, settings):            # entry_chars = 40
    lucytop.plane.journal.record("lazy", "request", "token=ghp_" + "a"*36 + " " + "x"*80, key="r1"); lucytop.plane.journal.flush(2)
    row = one("SELECT text, episode FROM journal")
    assert "ghp_" not in row["text"] and len(row["text"]) <= 40 and row["episode"].startswith("lazy|r1|")

def test_key_episode_ends_and_publishes(tmp_home):
    lucytop.plane.journal.record("lazy", "request", "a", key="r1"); lucytop.plane.journal.record("lazy", "reply", "b", key="r1", end=True)
    lucytop.plane.journal.record("lazy", "request", "c", key="r1"); lucytop.plane.journal.flush(2)
    assert len(set(col("SELECT episode FROM journal"))) == 2
    assert col("SELECT topic FROM events WHERE topic='episode.ended'") == ["episode.ended"]

def test_gap_groups_unkeyed_and_sweep_ends(tmp_home, settings):      # episode_gap_seconds = 60
    for at in (0, 30, 200): lucytop.plane.journal.record("dashboard", "action", f"x{at}", at=1000+at)
    lucytop.plane.journal.flush(2)
    assert len(set(col("SELECT episode FROM journal"))) == 2
    with lucytop.plane.store.connect() as db: assert lucytop.plane.journal.sweep(db, 1000+400) == 2
    assert one("SELECT COUNT(*) AS n FROM episodes WHERE ended IS NULL")["n"] == 0
def test_switches_off_drop(tmp_home, settings): ...                   # journal.sources.lazy = false -> no row; control always kept
def test_dedupe_within_window(tmp_home): ...                          # same (source, kind, text) twice within 5 s -> one row
def test_record_never_blocks_on_locked_store(tmp_home, settings):     # queue_max = 3
    hold = lucytop.plane.store.open_db(); hold.execute("BEGIN EXCLUSIVE")
    t = time.perf_counter(); [lucytop.plane.journal.record("dashboard", "action", f"a{i}") for i in range(5)]
    assert time.perf_counter() - t < 0.05
    hold.rollback(); hold.close(); lucytop.plane.journal.flush(5)
    assert "2 entries dropped" in " ".join(col("SELECT text FROM journal"))
def test_prune_journal_and_usage(tmp_home, settings): ...             # journal.days = 1: older rows and ended episodes go
def test_cli_journal_prints_timeline(tmp_home, capsys): ...           # lucytop.main(["--journal", "--since", "1h"]) shows the episode separator
```

A new unkeyed episode starts without ending the previous one; `sweep` ends both, since their newest entries (+30, +200) are more than 60 s before +400. `one`/`col` are small query helpers in the test file; `fake_cli`/`slow_cli`/`no_cli` (Task 3) put a scratch `claude` script, or none, on a scratch `PATH`.

- [ ] **Step 2: Run them and see them fail.** Run: `python3 -m pytest -q tests/plane/test_lucy_journal.py`. Expected: FAIL (`No module named 'lucytop.plane.journal'`).
- [ ] **Step 3: Implement.** The writer thread opens its own connection per batch (`lucytop.plane.store.connect()`) and writes each batch in one transaction. On `sqlite3.OperationalError` it keeps the batch and retries after `collector.busy_timeout_ms`. `lucytop.lucy.settings.journal(db, text, kind, at)` keeps its signature and calls `record_now(db, "control", …)`. `lucytop.lucy.mcp._journal` calls `record("claude-code", "request", …)`, still capped by `summary.journal_chars`.
- [ ] **Step 4: Run the full suite.** Expected: all pass; the existing control-journal and native-journal tests still pass unchanged.
- [ ] **Step 5: Commit** `feat(journal): masked, capped journal with episodes, queue writer and retention`

---

### Task 2: The event bus (`src/lucytop/plane/bus.py`) and `events()` for Lucy

**Files:**
- Create: `src/lucytop/plane/bus.py`, `tests/plane/test_lucy_bus.py`
- Modify: `src/lucytop/plane/collector.py` (`run` starts and stops the server for scopes `all`/`service`), `src/lucytop/lucy/mcp.py` (`events` tool), `src/lucytop/lucy/panes.py` (`ALLOWED` + `events`), `src/lucytop/ui/control.py` (the pollers behind `_events`, `_prompt_events` and `_settings_events` read a `Follower`), `lucytop.py` (`--bus status|tail`), `config/lucytop.yaml`, `config/schema.yaml`, `config/README.md`, `config/lucy_runbook.md`

**Interfaces:**
- Consumes: the `events` outbox and `lucytop.plane.store.publish` (unchanged).
- Produces:
  - `socket_path() -> Path`: `<data_dir>/bus.sock`.
  - `matches(topic, patterns) -> bool`: `fnmatch` on dotted names (`"task.*"`, `"state.changed.*"`, `"*"`).
  - `events_since(db, after: int, patterns, limit) -> list[dict]` returns `{id, at, topic, source, payload}`, payload decoded, ascending by id.
  - `Server(path=None)`:
    - `start() -> bool`: if a server already answers on the path it returns `False`; if the path is stale (connecting fails) it unlinks it. It binds, chmods 0600 and runs a daemon thread with `selectors`.
    - **Protocol:** each client sends one JSON line within `bus.hello_seconds`. `{"topics": [...], "after": <id>|null}` subscribes (`null` means from the newest id); `{"status": true}` gets one line `{pid, clients, last_id, started}` and is closed. Anything the client sends after the hello is ignored: subscriptions are read-only.
    - The server tails `events` every `bus.poll_seconds` and writes each matching event as one JSON line. A client whose pending output passes `bus.client_buffer_bytes` is closed. At most `bus.max_clients` clients.
    - `stop()` closes every client and unlinks the socket.
  - `status(wait=None) -> dict`: `{"up": True, …}` from the status hello, or `{"up": False, "reason": …}`. It is bounded by `bus.hello_seconds`.
  - `subscribe(patterns, after=None, stop=None) -> Iterator[dict]`:
    - It yields events from the socket. While no server answers, it polls `events_since` every `bus.poll_seconds` and retries the socket every `bus.reconnect_seconds`.
    - It always resumes from the last id it yielded, so nothing repeats and nothing is skipped.
    - `stop` (a `threading.Event`) ends it.
  - `Follower(patterns, after=None)`: a daemon thread running `subscribe` into a deque of at most `bus.follower_max`. `drain() -> list[dict]` never blocks; `close()`.
  - MCP `events(topic: str = "*", since: str = "") -> str`: reads the outbox, not the socket, under `_bounded(…, READ_WAIT)`. Lines look like `"#1234 14:02:11 settings.changed control {payload}"`, capped by `limits.read_pane_lines` and `bus.mcp_chars`. It is pre-allowed.
  - CLI: `lucytop.py --bus status` prints `status()`; `--bus tail [PATTERN]` prints events live until Ctrl-C.
- Settings (new `bus:` block): `poll_seconds: 0.25`, `hello_seconds: 1.0`, `reconnect_seconds: 5`, `client_buffer_bytes: 262144`, `max_clients: 32`, `follower_max: 1000`, `mcp_chars: 12000`.

- [ ] **Step 1: Write failing tests:**
  - `test_server_delivers_matching_live` (subscribe to `settings.*`; publish `settings.changed` and `draft.created` → only the first arrives, in under 1 s);
  - `test_replay_after_id`;
  - `test_subscriber_falls_back_and_resumes`: publish 1, 2 with no server → yields both; start the server, publish 3 → 3 arrives once; stop the server, publish 4 → 4 arrives through polling. The ids yielded are exactly `[1, 2, 3, 4]`;
  - `test_stale_socket_replaced_live_one_kept`: a leftover file is replaced; a second `Server.start()` beside a live one returns `False`, and the first keeps serving;
  - `test_slow_client_dropped_server_continues`: a client that never reads, with `client_buffer_bytes = 4096` and 200 events → that client is closed, and a second client still gets every event;
  - `test_client_messages_ignored` (a client sending `{"publish": …}` adds no event);
  - `test_socket_mode_0600`;
  - `test_mcp_events_tool_bounded`;
  - `test_events_allowed_setting_not` (`events` is in `ALLOWED`, `setting` is not);
  - `test_collector_runs_bus_only_for_all_and_service`;
  - `test_control_meta_refreshes_on_follower` (a published `draft.created` reloads the Meta Prompter list on the next tick, with no `events` table poll).
- [ ] **Step 2: Run them and see them fail.** Run: `python3 -m pytest -q tests/plane/test_lucy_bus.py`. Expected: FAIL (`No module named 'lucytop.plane.bus'`).
- [ ] **Step 3: Implement.** The collector starts `Server` in `run()` before its loop and stops it in the `finally` path (also when a viewer collector leaves for idleness, so clients fall back to polling). Every socket call is non-blocking; the tail query runs on the server thread's own connection. Add a runbook recipe: "Watch events: `events(topic, since)`; `lucytop.py --bus tail 'state.changed.*'`."
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(bus): live event delivery over bus.sock with outbox fallback; events() for Lucy`

---

### Task 3: The LLM gateway (`src/lucytop/core/llm.py`) with the `claude` adapter

**Files:**
- Create: `src/lucytop/core/llm.py`, `tests/core/test_lucy_llm.py`
- Modify: `src/lucytop/core/config.py` (`DENIED` + `lucytop.yaml:llm.profiles.*.role`, `lucytop.yaml:llm.profiles.*.needs`), `src/lucytop/lucy/settings.py` (`move_key`), `config/lucytop.yaml` (new `llm:` block; `lazy.models` and `claude.timeouts.{classify,optimize}` removed), `config/schema.yaml`, `config/README.md`

**Interfaces:**
- Consumes: `lucytop.plane.journal.record/later` (Task 1), `lucytop.plane.store.mask_text/publish`, `lucytop.core.config.claude_cli`.
- Produces:
  - `Result(text, usage, provider, model, ms, outcome, error)` (NamedTuple). `outcome` is one of `ok`, `failed`, `timeout`, `cancelled`, `refused`, `unavailable`; `usage = {"in_bytes", "out_bytes", "truncated"}`; the property `ok` means `outcome == "ok"`.
  - `class Adapter`: `name: str`, `caps: frozenset[str]` (vocabulary: `sessions`, `tools`, `mcp`, `json`, `stream`, `local`), `available() -> tuple[bool, str]`, `argv(prompt: str, model: str | None) -> list[str]`.
  - `ClaudeCLI(Adapter)`: name `claude`, caps `{sessions, tools, mcp, json, stream}`. `available()` is `lucytop.core.config.claude_cli()` found, else `(False, "claude CLI not found")`. `argv` returns exactly today's `lucytop.lazy.terminal.claude_args(cli, prompt, model)` list (this is the security list, kept in code).
  - `ADAPTERS = {"claude": ClaudeCLI()}`.
  - `profile(name) -> dict` reads `llm.profiles.<name>`; an unknown name raises `ValueError`. On first use in a process, it calls `migrate()` once.
  - `migrate() -> list[str]` runs `lucytop.lucy.settings.move_key("lucytop.yaml:lazy.models.answer", "lucytop.yaml:llm.profiles.lazy_answer.model")` and the same for `classify` → `lazy_classify`. It returns what moved.
  - `lucytop.lucy.settings.move_key(old, new) -> bool` moves a personal override as one version (journaled, undoable). It returns `False` when there is nothing to move.
  - `route(name, model=None) -> list[tuple[str, str | None]]`: the primary (provider, model), then each `fallbacks` entry (`"provider"` or `"provider:model"`). A `model` argument overrides the primary's model only.
  - `check(name) -> list[str]`: problems per route, e.g. `"claude: claude CLI not found"`, `"claude lacks json (needed by <name>)"`, `"unknown provider x"`. Empty means ready.
  - `start(name, prompt, payload, *, model=None, cwd=None, source, task=None) -> Call`:
    - masks `prompt` and `payload` (`mask_text`; `payload` may be bytes or str);
    - when masked `len(prompt)+len(payload)` (bytes) is over `max_in_bytes`, it returns a finished `Call` with outcome `refused` and error `"input N bytes over the <name> cap M"`;
    - it takes the first route whose adapter is available and has every cap in `needs`; with none, a finished `Call` with outcome `unavailable` and the reasons joined;
    - it starts `subprocess.Popen(argv, stdin=PIPE, stdout=PIPE, stderr=PIPE, cwd=cwd, start_new_session=True)`. A daemon thread does `communicate(input, timeout=profile["timeout"])`, kills the process group on timeout, cuts stdout to `max_out_bytes` (`truncated=True`) and stores the `Result`. A nonzero exit is `failed`, with error = masked stderr (or stdout) cut to 400 characters.
    - Every finished call (refused and unavailable included) is accounted through `lucytop.plane.journal.later` as one `llm_calls` row (`role` = the profile's role, `task`) and one journal entry (`source`, kind `action`, text `"llm <name> <provider>/<model or default> in=<n>B out=<n>B <ms>ms <outcome>"`). An `llm.call` event is published with the same fields.
  - `Call.poll() -> Result | None` never blocks; `Call.wait(timeout) -> Result | None`; `Call.cancel()` sends SIGTERM to the process group, then SIGKILL after 0.4 s (Lazy's sequence), and the outcome becomes `cancelled`.
  - `call(name, prompt, payload, **same) -> Result`: `start(...).wait(profile timeout + 1)`. Use it only off the UI thread.
  - `test(provider, model=None) -> Result` runs profile `llm.test` (prompt `"Reply with the single word OK."`, payload `""`) through `provider`, source `control`.
  - `usage(since, host=None) -> list[dict]` returns `{provider, model, calls, ok, failed, ms_avg, in_bytes, out_bytes}`, grouped by provider and model, busiest first.
  - `available(provider) -> tuple[bool, str]` is cached for `llm.availability_seconds`.
- Settings (new `llm:` block, replacing `lazy.models.*` and `claude.timeouts.classify`/`optimize`):
  ```yaml
  llm:
    profiles:   # role and needs are fixed in code's DENIED list; provider, model, fallbacks, timeout and caps are editable
      lazy_answer:   {role: stateless, provider: claude, model: null,  fallbacks: [], needs: [], timeout: 120, max_in_bytes: 262144,  max_out_bytes: 65536}
      lazy_classify: {role: stateless, provider: claude, model: haiku, fallbacks: [], needs: [], timeout: 20,  max_in_bytes: 16384,   max_out_bytes: 1024}
      log_summary:   {role: task,      provider: claude, model: null,  fallbacks: [], needs: [], timeout: 120, max_in_bytes: 65536,   max_out_bytes: 65536}
      optimize:      {role: task,      provider: claude, model: null,  fallbacks: [], needs: [], timeout: 180, max_in_bytes: 1048576, max_out_bytes: 262144}
      test:          {role: task,      provider: claude, model: null,  fallbacks: [], needs: [], timeout: 30,  max_in_bytes: 1024,    max_out_bytes: 1024}
    availability_seconds: 60
    usage_days: 30
  ```
  Schema entries: `lucytop.yaml:llm.profiles.*.provider` (choice: the `ADAPTERS` names), `.model` (str or null, regex `^[A-Za-z0-9._:/-]{1,80}$`), `.fallbacks` (strlist, each `provider` or `provider:model`), `.timeout` (int 1–3600), `.max_in_bytes` and `.max_out_bytes` (int 256–16777216), `llm.availability_seconds`, `llm.usage_days`. All apply live.

- [ ] **Step 1: Write the failing tests**

```python
def test_claude_argv_matches_legacy():
    assert lucytop.core.llm.ClaudeCLI().argv("P", "haiku")[1:] == ["-p","--tools","","--strict-mcp-config","--disable-slash-commands",
        "--no-session-persistence","--setting-sources","","--system-prompt","P","--model","haiku"]

def test_gateway_masks_before_send(fake_cli):                 # fake claude echoes stdin to a file and prints "OK"
    r = lucytop.core.llm.call("lazy_classify", "sys", "key ghp_" + "a"*36, source="lazy")
    assert r.ok and "ghp_" not in fake_cli.stdin_seen() and "ghp_" not in dump_tables("journal", "llm_calls", "events")

def test_oversize_refused_not_cut(settings):                  # lazy_classify.max_in_bytes = 256
    r = lucytop.core.llm.call("lazy_classify", "sys", "x"*1000, source="lazy")
    assert r.outcome == "refused" and "over the lazy_classify cap" in r.error

def test_unavailable_provider_falls_back_then_reports(settings, no_cli):
    settings.set("llm.profiles.lazy_answer.fallbacks", ["claude:haiku"])
    r = lucytop.core.llm.call("lazy_answer", "p", "{}", source="lazy")
    assert r.outcome == "unavailable" and "claude CLI not found" in r.error
    assert col("SELECT outcome FROM llm_calls") == ["unavailable"]

def test_capability_refusal_names_it(settings): ...           # needs: [local] -> check() == ["claude lacks local (needed by lazy_answer)"]
def test_start_poll_never_blocks(slow_cli): ...                # poll() returns None in < 10 ms while the fake sleeps; then a Result
def test_timeout_kills_group(slow_cli, settings): ...          # timeout = 1 -> outcome timeout; the child pid is gone
def test_cancel(slow_cli): ...                                 # cancel() -> cancelled, the process group is gone
def test_output_capped(fake_cli, settings): ...                # max_out_bytes = 10 -> 10 bytes, usage["truncated"] is True
def test_usage_groups_by_provider_model(): ...
def test_migrate_moves_legacy_model_override(tmp_home): ...    # personal lazy.models.answer: sonnet -> profile model sonnet; old key gone; one version row
def test_role_and_needs_locked(): ...                          # lucytop.lucy.settings.set_value on .role / .needs -> refused as locked
```

- [ ] **Step 2: Run them and see them fail.** Run: `python3 -m pytest -q tests/core/test_lucy_llm.py`. Expected: FAIL (`No module named 'lucytop.core.llm'`).
- [ ] **Step 3: Implement.** `lucytop.core.llm` imports nothing from Lazy. `lucytop.lazy.terminal.claude_args` stays until Task 4 removes it.
- [ ] **Step 4: Run the full suite.** Expected: all pass, except tests that read `lazy.models` or `claude.timeouts.*` directly; update those to the profile keys in this commit.
- [ ] **Step 5: Commit** `feat(llm): gateway with profiles, claude adapter, fallbacks, capability checks and usage`

---

### Task 4: Every LLM caller goes through the gateway

**Files:**
- Modify: `src/lucytop/lazy/terminal.py` (`Session.generate`/`review`/`cancel`, `classify`; `claude_args` removed), `src/lucytop/lucy/log_summary.py` (child start, poll and stop), `src/lucytop/lazy/optimize.py` (`generate`), `src/lucytop/lazy/terminal.py` helper (`--optimize` error handling)
- Test: `tests/lazy/test_lucy_lazy.py`, `tests/lucy/test_lucy_log_summary.py`, `tests/lazy/test_lucy_optimize.py`, `tests/test_guards.py`

**Interfaces:**
- Consumes: `lucytop.core.llm.start/call/Result/Call` (Task 3).
- Produces:
  - **Lazy answers:** `Session.generate` runs `self.child = lucytop.core.llm.start("lazy_answer", PROMPT, self.payload, model=os.getenv("LAZY_MODEL") or None, cwd=self.folder, source="lazy", task=self.trace.rid)`. `review()` keeps its retry and timeout logic (`CALL_LIMIT`, `TOTAL_LIMIT`) but polls `self.child.poll()`. A non-ok `Result` logs `("Claude", result.error or result.outcome)` and returns `""`, as today's nonzero exit does. `cancel()` calls `self.child.cancel()`. `trace.begin/end` and the catalog stay as they are.
  - **Classify:** `classify()` uses `lucytop.core.llm.call("lazy_classify", INTENT, encoded, model=os.getenv("LAZY_CLASSIFY_MODEL") or None, cwd=folder, source="lazy")`. A non-ok result raises `subprocess.CalledProcessError` (outcome `failed`) or `subprocess.TimeoutExpired` (outcome `timeout`), or `OSError` (`unavailable`/`refused`), so the router's existing handling is unchanged.
  - **Logs pane:** `lucytop.lucy.log_summary` starts `lucytop.core.llm.start("log_summary", PROMPT, json.dumps(records), source="dashboard")`. Its loop polls the `Call` and keeps its retry message on a non-ok result (`"Claude unavailable"` becomes `f"Summary unavailable — {result.error or result.outcome}"`). `stop_child` calls `cancel()`.
  - **Optimizer:** `lucytop.lazy.optimize.generate` uses `lucytop.core.llm.call("optimize", prompt, encoded, cwd=folder, source="lazy")`. A non-ok result raises `ValueError(f"Optimization unavailable: {result.error or result.outcome}")`, which `helper --optimize` already prints.
  - **Guard:** `test_no_provider_calls_outside_gateway` scans every `*.py` in the repo except `src/lucytop/core/llm.py`, `src/lucytop/lucy/panes.py`, `src/lucytop/plane/access.py` and `lucytop.py` for `claude_cli(`, `"--system-prompt"` and `claude_args`, and fails with the file and line.

- [ ] **Step 1: Write failing tests:**
  - `test_lazy_answer_via_gateway` (patch `lucytop.core.llm.start` to return a fake `Call` → the PLAN line is parsed as before);
  - `test_lazy_unavailable_message` (outcome `unavailable` → the log line `Claude  claude CLI not found`, mode back to `Ask`);
  - `test_lazy_env_model_override` (`LAZY_MODEL=opus` → `start(..., model="opus")`);
  - `test_classify_errors_map` (each outcome raises the mapped exception);
  - `test_log_summary_via_gateway_and_retry`;
  - `test_optimize_via_gateway_error`;
  - `test_no_provider_calls_outside_gateway`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Remove `lucytop.lazy.terminal.claude_args` and update its importers; existing tests that built the argv now assert on `lucytop.core.llm.ClaudeCLI().argv`.
- [ ] **Step 4: Run the full suite**, including the Lazy shell tests (rerun once if the known timing test flakes). Expected: all pass.
- [ ] **Step 5: Commit** `refactor(llm): Lazy, Logs summaries and the optimizer call models only through lucytop.core.llm`

---

### Task 5: Lazy writes the journal (the record), beside the catalog trace

**Files:**
- Modify: `src/lucytop/lazy/terminal.py` (`helper`/`process`: request, reply and flush; `Session.log`: kind map), `src/lucytop/lazy/baseline.py` (`Recorder.mark`: approval, command, output, end), `src/lucytop/lazy/catalog.py` (unchanged; it keeps running alongside until stage 4)
- Test: `tests/lazy/test_lucy_lazy.py`, `tests/lazy/test_lucy_baseline.py`

**Interfaces:**
- Consumes: `lucytop.plane.journal.record/flush` (Task 1).
- Produces (source `lazy`; key = `trace.rid` for every entry of a request, so one request is one episode across the helper and relay processes):
  - At `catalog.start`: kind `request`, text = the request.
  - `Session.log(kind, text)` also journals the kinds in `LOG_KINDS = {"Plan": "finding", "Check": "command", "Result": "output", "Finding": "finding", "Local draft": "reply", "Claude": "error", "Timeout": "error", "Retry": "error", "Cancelled": "action"}`. Others (`Context`, `Target`, `Ask`, …) are not journaled.
  - At `catalog.complete`: kind `reply`, text `"<outcome>: <reply>"`. With an outcome outside `command`/`draft`, `end=True` (nothing will run).
  - `Recorder.mark("B")` with a `draft` outcome: kind `approval`, text `"approved: <command>"`.
  - `Recorder.mark("E")`: kind `command`, text `"<command> → exit <code>"`, then kind `output` with the excerpt (already capped by Lazy), `end=True`. Lines Lazy runs natively (route outcome `command`) take the same path, so manual commands are first-class.
  - The helper process calls `lucytop.plane.journal.flush(journal.flush_wait)` in its `finally`; the relay never calls `flush` (its queue drains in the background).

- [ ] **Step 1: Write failing tests:**
  - `test_lazy_request_is_one_episode` (helper `--draft` with a fake gateway reply, then `Recorder` B and E with the same rid → the journal holds request, finding, reply, approval, command, output with one episode id, and that episode is ended);
  - `test_native_command_journaled_with_exit`;
  - `test_catalog_still_written` (the `examples` row exists, as before);
  - `test_relay_mark_never_blocks` (store locked → `mark("E")` returns in < 50 ms);
  - `test_lazy_switch_off` (`journal.sources.lazy: false` → no rows, the catalog is still written).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(lazy): requests, checks, approvals and commands recorded in the journal by request episode`

---

### Task 6: Lucy Claude's prompts, replies and tool calls in the journal

**Files:**
- Modify: `src/lucytop/lucy/panes.py` (`branding` adds hooks; `MCP_JSON` becomes `mcp_json(key)` with `"env": {"LUCY_PANE": key}`), `lucytop.py` (`--journal-hook`), `src/lucytop/lucy/mcp.py` (the `lucy` profile's tools are journaled)
- Test: `tests/lucy/test_lucy_panes.py`, `tests/lucy/test_lucy_mcp.py`, `tests/plane/test_lucy_journal.py`

**Interfaces:**
- Consumes: `lucytop.plane.journal.record_now/record` (Task 1).
- Produces:
  - `branding(key)`'s `--settings` JSON gains `"hooks"` for `UserPromptSubmit` and `Stop`, each `[{"hooks": [{"type": "command", "command": shlex.join([sys.executable, <repo>/lucytop.py, "--journal-hook", key]), "timeout": journal.hook_timeout}]}]`. They are scoped to that launch only, never written to the user's `~/.claude`.
  - `lucytop.py --journal-hook C|CC`:
    - reads at most `journal.hook_stdin_kb` of the stdin JSON;
    - **`UserPromptSubmit`:** writes source `lucy-claude`, kind `request`, text `prompt`, key = the pane key, refs `{"pane": key, "session": session_id}`;
    - **`Stop`:** reads the last assistant text block from `transcript_path` (a regular file owned by the user; at most the last `journal.transcript_tail_kb` read) and writes kind `reply`, `end=True`. It does nothing when `stop_hook_active` is true;
    - prints nothing, always exits 0, and finishes within `journal.hook_timeout - 1` seconds (it writes with `record_now` on a store connection with that deadline; on timeout it drops the entry).
  - MCP: every tool of the `lucy` profile is wrapped like `_journaled`: source `lucy-claude`, key = `os.environ.get("LUCY_PANE")`, text `"<tool> <json args>"` (masked, capped by `journal.entry_chars`). The kind is `approval` for tools outside `ALLOWED` (they ran only because the user approved), else `command`. An error result (`Error:` prefix or an exception) adds kind `error`. Recording goes through the queue and never delays the tool.
- Settings (in `journal:`): `hook_timeout: 5`, `hook_stdin_kb: 256`, `transcript_tail_kb: 512`.

- [ ] **Step 1: Write failing tests:**
  - `test_branding_has_journal_hooks` (both events, our command, the timeout);
  - `test_hook_prompt_then_stop_one_episode` (feed two JSON payloads with a scratch transcript `.jsonl` → request then reply, the same episode, ended);
  - `test_hook_masks_prompt` (a token in the prompt is masked in `journal` and `events`);
  - `test_hook_bad_input_silent_exit0` (garbage stdin or a missing transcript → exit 0, empty stdout);
  - `test_hook_transcript_not_owned_ignored`;
  - `test_mcp_tool_calls_journaled_with_pane` (`LUCY_PANE=CC` → refs/episode key `CC`; `setting` journaled as `approval`);
  - `test_mcp_json_env_per_pane`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(journal): Lucy Claude prompts, replies and MCP calls recorded through launch hooks`

---

### Task 7: Dashboard actions and collector changes in the journal

**Files:**
- Modify: `src/lucytop/plane/journal.py` (`action`), `src/lucytop/lazy/terminal.py` (`publish`: selection), `src/lucytop/ui/overview.py` (sub-view opened, where `@lucy_busy` is set), every viewer that runs a y-confirmed action (`src/lucytop/ui/overview.py`, `src/lucytop/ui/explorer.py`, `src/lucytop/jobs/connections.py`, `src/lucytop/ui/docker.py`, `src/lucytop/ui/services.py`, `src/lucytop/ui/network.py`; find them with `grep -n "⚠\|confirm" <file>`), `src/lucytop/plane/collector.py` (`_step`: one change reference per step)
- Test: `tests/plane/test_lucy_journal.py`, `tests/ui/test_lucy_overview.py`, `tests/jobs/test_lucy_connections.py`, `tests/ui/test_lucy_explorer.py`, `tests/plane/test_lucy_collector.py`

**Interfaces:**
- Consumes: `lucytop.plane.journal.record/record_now` (Task 1); the counts `lucytop.plane.store.write` returns.
- Produces:
  - `lucytop.plane.journal.action(view: str, text: str, target: dict | None = None, ok: bool = True) -> None` calls `record("dashboard", "action" if ok else "error", f"{view}: {text}", refs={"target": target} if target else None)`.
  - **Selection:** `lucytop.lazy.terminal.publish(panel, **fields)` also calls `action(panel, "selected " + identity or name)`. Dedupe (Task 1) keeps a held key from flooding the journal.
  - **Views:** opening a detail view (the code path that sets `@lucy_busy`) calls `action(<view title>, "opened")`.
  - **Confirmed actions:** after each y-confirmed action runs, `action(view, f"{label} → {result message}", target, ok)`. A cancelled confirmation is `action(view, f"{label} cancelled")`.
  - **Collector:** after a step whose writes recorded change rows, one `record_now(db, "collector", "finding", "changes: network 2 · docker 1", refs={"since": <previous step time>, "until": now, "jobs": {job: count}})`. These are references, never copies of the rows. Jobs with zero changes are left out, and a step with none writes nothing.

- [ ] **Step 1: Write failing tests:**
  - `test_action_helper_kinds`;
  - `test_selection_deduped` (publish the same selection five times quickly → one row);
  - `test_view_open_journaled`;
  - `test_connections_confirmed_action_journaled` (a stored row, the live re-check passes, `y` → one action row with the result; `n` → `cancelled`);
  - `test_explorer_kill_journaled_or_error`;
  - `test_collector_change_reference` (a state job writes 2 changes → one `collector`/`finding` row with refs jobs `{job: 2}`; a quiet step writes none);
  - `test_viewer_never_blocks_on_journal` (store locked → the action key handler returns in < 50 ms).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Add one call per site; no viewer logic changes.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(journal): dashboard views, selections, confirmed actions and collector change references`

---

### Task 8: Control manages the journal and the bus (Services & Tasks)

**Files:**
- Modify: `src/lucytop/ui/control.py` (`load_rows`, `manage_lines`, `on_services`, hints)
- Test: `tests/ui/test_lucy_control.py`

**Interfaces:**
- Consumes: `lucytop.plane.journal.timeline/format_timeline` (Task 1), `lucytop.plane.bus.status/events_since` (Task 2), `lucytop.lucy.settings.set_value`.
- Produces, in Services & Tasks' existing look, below the Claude Code access row:
  - **`Journal`:** `on`/`off`, entries in the last 24 h by source (`lazy 41 · dashboard 12 · lucy-claude 9 …`), open episodes, age of the last entry.
    - Enter opens the timeline (last `journal.view_rows`, `format_timeline`) in leaf inside the pane, view-only (plan 14's `_leaf`).
    - `o` toggles `journal.enabled` after `⚠ Stop recording the journal?` / `⚠ Start recording the journal?`, through `lucytop.lucy.settings.set_value` (versioned, undoable).
  - **`Event bus`:** `up · pid <n> · <clients> subscribers · last #<id> <age>` or `down — <reason> (subscribers poll the store)`. Enter opens the last 200 events (`#id time topic source payload`) in leaf, view-only.
  - `load_rows` adds `("journal", journal_row)` and `("bus", bus_row)`. Each fails alone (`unavailable: …`). The journal counts read on the `check` cadence only; `lucytop.plane.bus.status` is bounded by `bus.hello_seconds`.
  - `journal_row() -> dict`: `{"enabled", "counts": {source: n}, "open": n, "last": at | None}`. `bus_row() -> dict` is `lucytop.plane.bus.status()`.
  - The `journal:`, `bus:` and `llm:` settings appear in Settings through the schema entries from Tasks 1–3.

- [ ] **Step 1: Write failing tests:**
  - `test_services_rows_journal_and_bus` (the lines contain `Journal` and `Event bus`);
  - `test_journal_toggle_confirms` (`o` on the Journal row → a `⚠ …?` line first; `y` → `set_value("lucytop.yaml:journal.enabled", False)`);
  - `test_journal_enter_opens_timeline_view_only` (a fake leaf records a 0400 copy that holds the `── episode` separators);
  - `test_bus_down_row_says_polling`;
  - `test_rows_fail_alone` (`journal_row` raises → only that row says `unavailable`).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat(control): Journal and Event bus rows in Services & Tasks`

---

### Task 9: The AI Wiring pane in Lucy Control

**Files:**
- Modify: `src/lucytop/ui/control.py` (kind `ai`: `TITLES`, `HINTS`, lines, keys, pool jobs), `lucytop.py` (`--control-pane ai`; `_control_page` adds it under Services & Tasks, alone if missing, like the Meta Prompter), `src/lucytop/lucy/mcp.py` (`CONTROL_KEYS` + `"ai": "ai"`), `config/lucytop.yaml` (`ui.control.ai_share: 0.5`), `config/schema.yaml`, `config/README.md`, `docs/design/12_Nomenclature.md` (AI Wiring pane), `config/lucy_runbook.md`
- Test: `tests/ui/test_lucy_control.py`, `tests/layout/test_lucy_main.py` (or wherever the Control layout tests live)

**Interfaces:**
- Consumes: `lucytop.core.llm.profile/route/check/available/usage/test/ADAPTERS` (Task 3), `lucytop.plane.access.status`, `lucytop.lucy.settings.set_value`, `lucytop.plane.bus.Follower` (Task 2).
- Produces:
  - Pane title `AI Wiring`; heading `Lucy Control · AI Wiring`; session option `@lucy_ctl_ai`. It is split under Services & Tasks, `ui.control.ai_share` of that pane's height. A missing pane is added alone; it never rebuilds the window (`CONTROL_CORE` is unchanged).
  - **Groups:**
    - **Roles:** `lucy` (claude · pane C), `lucy-control` (claude · pane CC), `native` (Claude Code access on/off), `stateless` (profiles `lazy_answer`, `lazy_classify`), `task` (`log_summary`, `optimize`). The provider of the interactive roles is read-only, with the reason `provider switch arrives with plan 20`.
    - **Profiles:** name, role, `provider/model` (`default` when null), fallbacks, then `ready`, or the first `check()` problem shown in the warning colour.
    - **Providers:** name, `available`/`unavailable — reason`, caps, calls/ok/failed, average ms and bytes in/out over the usage window.
  - **Keys** (hint: `↑↓ item · Enter model · p provider · f fallbacks · t test · w window 24h/7d · q back`):
    - **Enter** on a profile edits its model in the inline one-value widget, saved by `set_value("lucytop.yaml:llm.profiles.<name>.model", text or None)`. A schema error is shown, and nothing is saved.
    - **`p`** cycles the provider among `ADAPTERS` and saves the same way.
    - **`f`** edits fallbacks as a comma list.
    - **`t`** on a profile or provider shows `⚠ Test <provider> with one short call (uses your quota)?`; `y` runs `lucytop.core.llm.test` on the pool and shows `ok 1.2s` or the error.
    - Edits are versioned and undoable through `lucytop.lucy.settings`. Lucy changes wiring only by `propose(kind="setting", …)`, through the existing Meta Prompter path.
  - The pane refreshes on `settings.changed` and `llm.call` through a `Follower`, and re-reads availability every `llm.availability_seconds`. All reads run on the pool.

- [ ] **Step 1: Write failing tests:**
  - `test_ai_lines_groups` (Roles, Profiles, Providers present; a missing CLI shows `unavailable — claude CLI not found`);
  - `test_ai_model_edit_validates` (a bad model string shows the schema message, and no `set_value` call is made);
  - `test_ai_provider_cycle_saves`;
  - `test_ai_test_confirms_first` (`t` → a `⚠ …?` line and no `lucytop.core.llm.test` call before `y`);
  - `test_ai_interactive_roles_read_only`;
  - `test_control_layout_adds_ai_alone` (a fake tmux: an older window without `AI Wiring` gains one `split-window -v` against the Services pane, and no `kill-window`);
  - `test_read_pane_ai_key`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Then, in a scratch layout (`LUCYTOP_SOCKET=lucy3`, scratch HOME, `PATH` with only a fake `claude` script that prints `OK`, `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test`), check:
  - F8 shows AI Wiring under Services & Tasks;
  - `t` then `y` gives `ok`;
  - Enter, `haiku`, Enter shows the new model, and Settings → `u` undoes it.
- [ ] **Step 5: Commit** `feat(control): AI Wiring pane — roles, profiles, providers, usage; switch model or provider; test a provider`

---

### Task 10: Verify stage 3 (part 1) and record it

**Files:**
- Modify: `docs/design/08_Working_State_Design.md` §6 (a "Stage 3, part 1" note), `docs/design/10_Architecture.md` (process model: the bus server in the collector; `lucytop.core.llm`, `lucytop.plane.journal`, `lucytop.plane.bus`), `CLAUDE.md` (Architecture: journal, bus, gateway, AI Wiring; Lazy's stateless calls now go through `lucytop.core.llm`), `config/lucy_runbook.md`, `docs/design/16_LucyTop_End_State.md` (journal, bus and gateway are built; the remaining stage 3 parts are planned in 20)

- [ ] **Step 1:** Run `timeout 100 python3 -m pytest -q`. Expected: all pass.
- [ ] **Step 2: Mixed-session check (the done-right test from 08 §6).** Start a scratch layout:
  - `LUCYTOP_SOCKET=lucy3` and a scratch `HOME`;
  - `PATH` holding only a fake `claude` that answers any stdin with `NOTE scratch answer`;
  - `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test`.

  Within five minutes:
  1. In the Dashboard, open a detail view and select a row.
  2. In Lazy, run `ls` natively, then ask `? what is listening on 5432`.
  3. Simulate one Lucy turn: pipe a `UserPromptSubmit` and then a `Stop` JSON (with a scratch transcript) into `lucytop.py --journal-hook C`, and call one MCP tool through `lucytop.lucy.mcp` directly with `LUCY_PANE=C`.
  4. Change one setting in F8.

  Then run `python3 lucytop.py --journal --since 10m`. Expected:
  - every action appears once, in order, with the right source and kind;
  - the Lazy request is one episode (request, …, reply);
  - the Lucy turn is one episode (request, command, reply);
  - collector change references appear between them;
  - `llm_calls` holds one row per Lazy model call;
  - `--bus tail '*'` showed the events live.

  Paste the timeline (secrets masked) into 08 §6 under "Stage 3, part 1".
- [ ] **Step 3: Never freeze.** With the scratch layout running, hold the store with `BEGIN EXCLUSIVE` from a Python shell for 10 s while pressing keys in the Dashboard and typing in Lazy. Expected: no pane stalls; afterwards the entries appear.
- [ ] **Step 4:** Remove the scratch layout (`--collector off`, `launchctl bootout gui/$(id -u)/io.lucytop.collector.test`, `tmux -L lucy3 kill-server`).
- [ ] **Step 5:** Add runbook recipes for "Read the timeline" (`--journal`, the Services Journal row), "Watch the bus" and "Switch a profile's model (AI Wiring)". Update CLAUDE.md and 10_Architecture.md.
- [ ] **Step 6: Commit** `docs: stage 3 part 1 verification — journal, bus and gateway`

## Effect check (two weeks after this plan; recorded in design 08 §6)
- `lucytop.core.llm.usage(since=14 days)` per provider and model, plus model calls per Lazy request (`llm_calls` joined to journal episodes). This is the baseline that stage 5's "model calls per task fall as shortcuts mature" is measured against.
- `python3 src/lucytop/core/measure.py baseline`: collector CPU stays at or below the stage 2 figure with the bus server running, and Lazy's input bytes per call are unchanged by the gateway (median within 5% of stage 2's).
- Journal size: rows per day and the `state.sqlite3` growth stay inside `journal.days` retention (anti-goal: nothing grows without bound).
