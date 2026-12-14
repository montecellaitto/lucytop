# Model servers and GPU control (Track M) Implementation Plan: checklist

> **For agentic workers:** use superpowers:subagent-driven-development or superpowers:executing-plans, task by task. Follow `docs/design/11_Agent_Development_Framework.md`. This is a one-page checklist (owner: "find efficiencies"). Each task lists its files, interfaces and failing tests; every task ends with: write the tests and watch them fail, implement, run the full suite, commit.

**Goal:** LucyTop discovers local model servers, their models and the Metal GPU, stores their state through collector jobs, and acts on them. Light actions (load, unload, per-request options) are free for Lucy. Heavy actions (pull, remove, start or stop a server) always become a `model ⬇` Decision.
**Architecture:** new `src/lucytop/models/`. `servers.py` holds the adapter contract with **one full `Ollama` adapter** and **one generic `OpenAICompat` adapter** for LM Studio, llama.cpp and vLLM, selected by capability flags. `jobs.py` holds the collector jobs. `actions.py` holds the light/heavy dispatch. The GPU **extends the existing `jobs/metrics.gpu`** job (ioreg `IOAccelerator`) and adds no new reader. HTTP goes through `llm/adapters/http.py` `fetch`/`connection`, so only `llm/` and `models/` open server connections.
**Tech Stack:** Python 3.11+, `http.client`, sqlite3 store, `ioreg`/`sysctl` (no root). **Spec:** 23 §9.3 and "Beta scope widened"; 28 §2.2 #4; 24 §4.4–4.6. **Base:** `main` after plan 29 merges. Branch `feature/model-servers-gpu`.
**Not in this plan:** the Models·GPU section UI (Track R; this plan gives its data API and one interim Control row), Linux/NVIDIA/AMD GPUs (design 27), setting `iogpu.wired_limit_mb` (needs sudo: shown only, with the command handed to the owner), opencode, the Ollama embedding switch (4b), credentials for servers that need auth.

**Execution corrections:** *(empty; the coding session fills this in at preflight, and these corrections win over the task bodies)*

## Global Constraints
- Every tunable value goes in `config/lucytop.yaml` (`models.*`) with `config/schema.yaml` and `config/README.md` entries, and is editable in Settings. That covers ports, probe timeouts, cadences, the free-memory threshold, the defaults and the caps.
- Security lists stay in code: the catalog grades in `llm/tools.py`, `ALLOWED` (= `allowed("lucy")`), `DENIED` (`models.light_free_mb_min` floor, and the adapters' fixed start argv), and the server start argv. Re-record `tests/structure/security.json`; the diff goes to the owner.
- Mask (`store.mask_text`) every server reply, model name, error and payload before it is stored, journaled, published or sent.
- Never freeze. Every probe and action is a bounded HTTP call (`models.probe_timeout`, `models.action_timeout`). Pulls stream on the task runner's thread with progress events and never run on a UI or MCP thread. Control reads on its pool.
- Discover, don't hard-code. Servers are found by probing `llm_providers.yaml` bases plus `models.extra_ports`, and by listening-process matches from the stored `connections` reading. Nothing is assumed running, and the GPU is found by ioreg class.
- Tests use fakes only: `tests/llm/fake_server.py` extended with ollama and openai routes, a fake `ioreg`/`sysctl` on PATH (`conftest.fake_tool`), and no real ollama, network or IOKit.
- Nothing an LLM writes applies itself. A saved default goes in a `propose()` draft (kind `setting`, target `models.defaults.<server>.<model>`).
- F12 pause blocks loads, approved model actions and pulls (source `action`). Lucy's light tools refuse while paused.

## Review Focus
1. A load would leave less than `models.free_mb_min` free. Expected: Lucy's `model_load` files a `model ⬇ spends` Decision and does not load. Test `test_load_below_threshold_becomes_decision`.
2. The server dies between the Decision and its run. Expected: the live re-check fails, the action ends `failed: server not running`, and nothing is retried. Test `test_heavy_rechecks_live_before_run`.
3. A server that is not ollama answers on the ollama port, or an openai server lacks `/props`/load endpoints. Expected: flags are discovered from replies, an unsupported action reads "not supported by <server>", and nothing crashes. Test `test_caps_from_replies_not_ports`.

---

### Task 1: Adapter contract, ollama and openai-compatible
- **Files:** create `src/lucytop/models/__init__.py`, `models/servers.py`, `tests/models/test_servers.py`. Modify `tests/llm/fake_server.py` (routes `/api/tags`, `/api/ps`, `/api/show`, `/api/version`, `/api/generate` (load/unload via `keep_alive`), `/api/pull` (streamed), `/api/delete`, `/v1/models`, llama.cpp `/props` and `/slots`, and LM Studio `/api/v0/models`), `module_map.yaml`, `surface.json`.
- **Interfaces:**
  - `Server = {id, kind, base, version, up, caps:set, pid?}`
  - `Model = {name, size, quant, family, ctx, loaded:bool, mem_bytes?, device?, keep_alive?}`
  - `class ModelServer(Protocol)`: `probe() -> Server`, `models() -> list[Model]`, `loaded() -> list[Model]`, `load(name, opts:dict) -> str`, `unload(name) -> str`, `pull(name, progress:Callable[[float],None], stop) -> str`, `remove(name) -> str`
  - `CAPS = ("list","loaded","load","unload","opts","pull","remove")`
  - `Ollama(base)` has every cap.
  - `OpenAICompat(base, flags)`: the flags come from replies (`/props` → llama.cpp, `/api/v0/models` → LM Studio `loaded` state, otherwise plain list). An unsupported verb raises `Unsupported("not supported by <id>")`.
  - `adapter(entry) -> ModelServer` maps from the `llm_providers.yaml` `api`.
- **Failing tests:** `test_ollama_lists_and_loaded`, `test_ollama_load_unload_keep_alive`, `test_ollama_pull_streams_progress_and_stops`, `test_openai_compat_lists_only`, `test_llamacpp_props_sets_ctx_and_slots`, `test_lmstudio_loaded_state`, `test_caps_from_replies_not_ports`, `test_auth_reply_needs_auth`, `test_replies_masked`.
- **Commit:** `feat(models): model-server adapter contract, ollama and openai-compatible`

### Task 2: Collector jobs and discovery
- **Files:** create `models/jobs.py`, `tests/models/test_jobs.py`. Modify `config/lucytop.yaml` (`jobs` entries `model_servers`, `model_list` (state jobs, keyed by identity `server · model`), and `models.*` keys), schema, README, `history.volatile` (loaded memory and keep-alive).
- **Interfaces:**
  - `discover() -> list[Server]`: registry bases plus `models.extra_ports` on loopback, plus listening ports of processes matching `models.process_names` from the stored `connections` reading. Probes run in parallel, each bounded.
  - `model_servers() -> rows`: `Server · <id>` rows with records.
  - `model_list() -> rows`: `<server> · <model>` rows (size, quant, ctx, loaded, mem).
  - `state(db) -> dict` is the **data API for Track R**: `{servers, models, gpu, memory:{total, free, threshold}}`, read from `latest`.
- **Failing tests:** `test_discover_registry_and_extra_ports`, `test_discover_from_listening_process`, `test_job_rows_keyed_by_identity`, `test_down_server_row_not_error`, `test_state_api_shape`, `test_probe_bounded`.
- **Commit:** `feat(models): server and model collector jobs`

### Task 3: Metal GPU in the existing `gpu` job
- **Files:** modify `src/lucytop/jobs/metrics.py` `gpu()` and `tests/jobs/test_metrics.py`.
- **Interfaces:** `gpu()` keeps its `GPU`/`Renderer`/`Tiler` rows. It adds `GPU memory in use` (`"In use system memory"` from `PerformanceStatistics`), `GPU memory allocated` (`"Alloc system memory"`) and `Wired limit` (`sysctl -n iogpu.wired_limit_mb`, where 0 shows "default"). Each value is "Unavailable" when absent. Models holding the GPU come from `model_list` (`mem`, `device`) in `state()`, not from here.
- **Failing tests:** `test_gpu_reads_memory_from_fake_ioreg`, `test_gpu_missing_keys_unavailable`, `test_wired_limit_from_fake_sysctl`, `test_gpu_rows_unchanged_for_overview`.
- **Commit:** `feat(gpu): Metal GPU memory and wired limit without root`

### Task 4: Light and heavy actions, catalog, Decisions
- **Files:** create `models/actions.py`, `tests/models/test_actions.py`. Modify `llm/tools.py` (catalog: `models` read for lucy/luke/task; `model_load` and `model_unload` light for lucy; `model_pull`, `model_remove`, `server_start` and `server_stop` heavy for lucy), `lucy/mcp.py` (the tools), `lucy/panes.py` `ALLOWED`, `plane/tasks.py` (the runner carries out approved standalone `model` actions), and `plane/actions.py` (`_checks()["model"]` live re-check), plus `security.json` and `surface.json`.
- **Interfaces:**
  - `light(verb, server, model, opts, by) -> str`: re-checks live. A load whose `est_bytes > free - models.free_mb_min` returns `propose("model", …, risk="spends")` instead. Refused while paused. Journaled.
  - `heavy(verb, server, model=None, by) -> int`: always `actions.propose(kind="model", risk="deletes" for remove/stop, otherwise "spends")`, with `args_hash` over `{verb, server, model}`.
  - `carry(db, action) -> (ok, note)` is the runner's executor: live re-check, then the adapter call. `pull` is streamed with `models.pull` progress events.
  - `server_start(id)` runs only the code-fixed argv per adapter (`ollama serve` detached, log to `<data>/models/<id>.log`). `server_stop` sends SIGTERM to the discovered pid only if its command matches the adapter.
  - `defaults(server, model, opts)` → `propose()` draft.
- **Failing tests:** `test_light_load_free_for_lucy`, `test_load_below_threshold_becomes_decision`, `test_heavy_always_decision_with_risk`, `test_heavy_rechecks_live_before_run`, `test_paused_blocks_loads_and_carry`, `test_server_start_fixed_argv_only`, `test_stop_refuses_foreign_pid`, `test_defaults_are_drafts`, `test_allowed_gains_exactly_models_load_unload`.
- **Commit:** `feat(models): light and heavy model actions through Decisions`

### Task 5: Interim Control row, CLI, docs
- **Files:** modify `ui/control.py` (Running row `Models·GPU` read on the pool: servers up/down, loaded models and memory, GPU %, free against the threshold; `g` load and `s` unload the selected model in leaf, `o` start/stop as a Decision), `cli.py` (`--models status|list`, read-only), `entry.json`, `tests/ui/test_control.py`, `CLAUDE.md`, `config/README.md`, `config/lucy_runbook.md` (recipe "Load or unload a local model"), `12_Nomenclature.md`, and one line in 23.
- **Failing tests:** `test_models_row_states`, `test_models_row_no_servers_yet`, `test_row_heavy_key_creates_decision`, `test_cli_models_status`.
- **Final step:** run the full suite (`LUCYTOP_FULL_TESTS=1`) and quote its line. Then run a live check on a scratch socket and HOME with a fake server. Clean up, and confirm the owner's collector pid is unchanged.
- **Commit:** `feat(control): Models·GPU row; docs`

## Open questions for the owner/design
1. **Starting a server:** does LucyTop launch a fixed argv itself (as above, after the Decision), or hand the start command to Lazy as a `command ▶`, which is the 23 rule for background commands? A start that LucyTop launches outlives LucyTop. Should stop be limited to servers LucyTop started?
2. **The free-memory measure** for the threshold on unified memory: free plus inactive from the `memory` job, minus the model's estimated size. A model's size is only known after `/api/show`. Is that acceptable as the estimate?
