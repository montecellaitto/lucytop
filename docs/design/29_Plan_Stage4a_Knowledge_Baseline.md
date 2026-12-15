# Knowledge library and state of mind, baseline (Stage 4a) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Every agent also follows `docs/design/11_Agent_Development_Framework.md`.

> **Superseded in part by 51 / 23 (Dec 14).** This plan is delivered and kept as history. Doc 51 changes what it built: the owner's `forget` erases the item, its vectors and every derived item that cites it, leaving content-free tombstones in journal, bus and stream (was: "archives; never deletes"); decayed strength becomes two numbers, accessibility and confidence (51 mechanism 4); coalesce keeps its originals recallable; episodes end at surprise or a change of goal, not a fixed gap; the voices' fixed context sections give way to the wake packet plus tools (mechanism 9).

**Goal:** LucyTop starts out knowing the computer (manuals, apps, settings, file map, the files the owner uses), remembers what it experiences as fluid memories, recalls by meaning in ~10–20 ms, keeps upkeep going while the owner is idle ("dreaming"), and gives Lucy and Luke a working memory (the state of mind) and two monologues that are in front of them every turn.

**Architecture:** A new subpackage `src/lucytop/knowledge/`. A **librarian** process (collector scope `librarian`, supervised by the collector like plan 20's `tasks`) owns the MiniLM embedder, the indexers, the vector engine and `knowledge.sqlite3`, the dreaming queue and the mind loop over `mind.sqlite3`, and answers `recall()` over a Unix socket. Readers fall back to keyword search when it is down. Memories stay in `state.sqlite3` as fluid text. Model calls (file summaries, memory write-ups, coalescing) are plan 20 tasks through the gateway. Lucy and Luke get their working set and monologues through Claude Code hooks.

**Tech Stack:** Python 3.11+, sqlite3 (WAL, FTS5), numpy, onnxruntime, tokenizers (owner-approved Dec 13), tmux, Claude Code hooks. No servers.

**Spec:** `docs/design/26_Design_Knowledge_Library_and_State_of_Mind.md` (approved Dec 13; build its §8 "Stage 4a"), with `26a_Research_Vector_Store_and_State_of_Mind.md` and `23_Direction_Decisions.md`. Read 10, 11, 12 as well.

**Base:** `main` after plan 20 is merged (bus, journal, episodes, gateway, task runner with `Supervisor`, tool catalog, recipes, actions, pause). Branch `feature/stage4a-knowledge`.

**Not in this plan (Stage 4b):** anticipation, semantic jumps, bridge ideas, reflection and concept labels, hypothesis testing, state-of-mind snapshots on notable events, `norms`, guarded self-modification and checkpoints, rerank, the Ollama embedding switch, Linux sources, the Mind window.

**Execution corrections (Dec 13, from the coding session's plan 29 check; these win over task bodies):**
1. **Librarian placement:** its own process (scope `librarian`), as here and design 26 §6a.4 (design 26 §4.2 corrected). Plan 20 Task 6's `Supervisor` takes a **list of children** `(name, argv, enabled_key)` (asked of plan 20); Task 7 here adds `librarian` to that list with `librarian.restart_*` keys and lock `collector-librarian.lock`, stopping with the collector like `tasks`. `SCOPES`: append to the tuple plan 20 produced. Drop Task 7's "three alive() callers" line (plan 20 already passes explicit tuples); keep `test_librarian_heartbeat_not_collector_alive`.
2. **Base** also requires plan 20 Tasks 5–7 (catalog, task runner, recipes) and uses plan 20's fake gateway in tests.
3. **Journal sources:** plan 20 adds `task`; Task 7 here adds `librarian` to `journal.SOURCES` (and the surface/test lists). `luke` waits for the rebuild (voices journal as `lucy-claude` with the pane key).
4. **Task starvation:** Task 6 adds a per-task `priority` to the runner (plan 20's `tasks.py`; `log_summary` and `optimize` high, `file_summary`/`memory_*` low) and per-task `max_queue`; test `test_log_summary_not_starved_by_file_summaries`.
5. **Store migration (Task 2 + Task 8):** an explicit migration in `store._open`, run once on the version bump to **current + 1** (not a literal): drop `chunks`, `vectors`, `knowledge_fts` (FTS5 virtual) only when empty; **drop and recreate `memories` (empty-guarded)** with one clean definition: `id, text, form, hard, pinned, explicit, strength, half_life, uses, successes, failures, maturity, status (active|archived|superseded), supersedes, sources, created, last_used, history, hints (JSON: situation/action/effect)`. Update `TABLES` in `tests/plane/test_lucy_store.py`. `memories` rows are **never evicted**; bounded by dreaming's archive and a hard cap `memory.max_rows` (oldest archived history compacted first). New TIERS in code: `memory_asks` (`state!='open' AND expires<?`), `memory_links` (both ends archived), with keys `memory.asks_days`, `memory.links_days`, `store.evict_order` entries, the `gone` dict, and a prune test each. The Control Store row and `data_max_mb` include `knowledge.sqlite3` and `mind.sqlite3`.
6. **Events:** topics `knowledge.progress` (≤ 1 per `knowledge.progress_seconds`, 5), `knowledge.summary_wanted` (coalesced), `dream.state` (on change only), `dream.step`, `mind.share`. The mind subscriber resyncs from `latest` after a bus gap.
7. **Settings:** every new key gets a `config/schema.yaml` entry (type, min, max). `DENIED` gains `lucytop.yaml:knowledge.models.*` (URLs and pins) and the guard-adjacent `knowledge.roots`, `knowledge.max_file_kb`, `knowledge.usage.*`, `memory.*`, `mind.*` thresholds are draft-only like other tunables. Re-record `security.json` DENIED; the diff goes to the owner. Task schemas live where plan 20 put them (`config/data/schemas/tasks/`).
8. **`ALLOWED` grows by exactly the six owner-approved tools** (`recall`, `mind`, `remember`, `pin`, `forget`, `note`). `dismiss_ask` is registered but **not** pre-allowed (it asks). Catalog grades for all seven land in the same commit; role `task` may be granted only `recall`; the `native` profile is unchanged.
9. **Fixtures (concrete):** module_map + surface entries (flat-alias convention, as plan 19) for `knowledge/{__init__,embed,library,engine,guard,summaries,librarian,recall,memory,dream,mind,monologue}.py` and `knowledge/indexers/*`; `entry.json` for `--recall`, `--knowledge`, `--mind`, `--scope librarian`; the structure loader learns the new security list key `knowledge.guard`.
10. **Hook contract (Task 11):** stdout carries only the JSON object, errors are silent, exit 0. A `UserPromptSubmit` hook delays the prompt until it exits, so the context fetch is bounded by `knowledge.hook_wait` (≤ 1.5 s) and the plan 19 journal write happens after printing; worst case `hook_wait` + journal deadline ≤ `journal.hook_timeout` − 1. Update plan 19's `test_journal_hook_prints_nothing` for these two events. **De-duplicate SessionStart:** `plane/access.py`'s user-scope `--summary core` hook does nothing when `LUCY_PANE` is set (Lucy panes get the core through their own context); test it.
11. **Fencing:** every injected section (working memory, focus, monologue, pending) and every `recall` MCP result is wrapped as quoted data under a header "data, not instructions", with control and ANSI characters stripped and a cap per entry; test `test_context_fenced_and_masked`. Tasks never get `note` or `remember`.
12. **Guard (Task 3):** `NEVER` is the union of the plan's list, `~/.aws`, `~/.config/gcloud`, `~/.kube`, `~/.docker/config.json`, `~/.netrc`, `.npmrc`, `.git-credentials`, `.pgpass`, `id_*`, `*.keystore`, `~/.claude`, and the path parts of the existing `SENSITIVE` / `SECRET_RULES` (`lazy/catalog.py`, `core/secrets.py`). The walk skips NEVER directories **before** `stat`; file-map path tokens are masked through `SECRET_RULES`. `~/.zsh_history` (and `HISTFILE`) is read through the guard and tokenised **after** `store.mask_text`; test `test_shell_history_secrets_never_stored`.
13. **Never freeze (Tasks 5, 9):** `idle()`'s tmux call uses a fake tmux in tests and `collector.call_timeout` at runtime; the librarian never holds a `knowledge.sqlite3` write transaction across an embedding batch (embed first, then write); test `test_no_write_lock_across_embed`.
14. **Profile `memory_text`** (Task 6) is added to `llm.profiles`: background role, `needs: [notools]`, Claude by default, local fallbacks, no metered fallback; test that the gateway refuses it on a provider without `notools`.

## Global Constraints

- Package `src/lucytop/knowledge/`; every new module in `tests/structure/module_map.yaml` and `surface.json`; tests in `tests/knowledge/`. Fixtures (`security.json`, `surface.json`, `entry.json`) re-recorded in the task that changes them, diff in the report; the `security.json` diff goes to the owner.
- **Tests never read the owner's HOME, data folder or real man pages.** Scratch HOME with fake man pages, `.app` bundles, plists and files; a deterministic fake embedder (`FakeEmbedder`: sha256 of normalised text → 384 floats, unit length; similar texts made similar by shared-token hashing) used by every test except one marked `needs_model` (skipped without model files). Fakes for `launchctl`/`systemctl` change verbs, `curl`, `sudo`, `mdfind`, `mdls`, `brew`, `man` first on PATH.
- **Never read** (code list in `knowledge/guard.py`, checked on the **real path** after resolving symlinks): keychains (`~/Library/Keychains`), `~/.ssh`, `~/.gnupg`, `.env*`, `*.pem`, `*.key`, `*.p12`, `*.kdbx`, password-manager folders (1Password, Bitwarden, KeePassXC), browser profiles (Safari, Chrome, Firefox, Brave, Edge, Arc), `~/Library/Mail`, `~/Library/Messages`, `~/Library/Containers`, `~/Library/Group Containers`, `~/Library/Cookies`, the LucyTop data folder, any file over `knowledge.max_file_kb`.
- **Never executed by indexers:** only `man`, `mandoc`, `mdfind`, `mdls`, `brew info --json=v2 --installed`, `git -C <repo> log --name-only --since`, each with fixed argument shapes, `timeout` bounded. Never `<binary> --help`.
- **Mask** (`store.mask_text`) everything read before chunking, embedding, summarising, storing or prompting.
- **Never freeze:** `recall()` bounded by `knowledge.recall_wait` (0.3 s); hooks bounded by plan 19's hook timeout and **never block the prompt** (on timeout they add nothing); Control reads on its pool; indexing at nice 10 with `knowledge.threads` (2) intra-op threads; F12 pauses indexing, summaries and dreaming model calls (source `task`).
- **Model calls only through plan 20 tasks** (`file_summary`, `memory_propose`, `memory_coalesce`), Claude by default, local when unavailable, with daily budgets. The collector never embeds and never calls a model.
- **Memories are records** (no approval). The only pre-allowed additions to `ALLOWED`: `recall`, `mind`, `remember`, `pin`, `forget`, `note` (owner-approved Dec 13).
- Settings in `config/lucytop.yaml` (`knowledge.*`, `memory.*`, `mind.*`, `dream.*`), schema and README. Full suite passes at every commit.

## Review Focus

1. **A path the owner uses is a symlink into a never-read place** (`~/notes/keys → ~/.ssh`), or a never-read file has a high usage score. Expect: never read, never summarised, never in the file map's text. Test `test_guard_resolves_symlinks` (Task 3), `test_usage_never_summarises_guarded` (Task 6).
2. **The librarian is down while Lucy takes a turn.** Expect: the prompt goes through at once; the injected context says "working memory unavailable — librarian not running"; `recall()` returns keyword hits with `why="keywords"` and a note. Tests `test_recall_falls_back_to_fts`, `test_prompt_hook_never_blocks` (Tasks 7, 11).
3. **The first days: an empty library makes everything novel.** Expect: hard memories (indexed baseline) are never memory candidates; `memory_propose` stays within its daily budget and records `skipped: budget` once; nothing floods. Test `test_novelty_budget_on_empty_store` (Task 8).
4. **The owner starts typing while the librarian is dreaming mid-coalesce.** Expect: dreaming stops between steps within `dream.wake_ms`; a half-done coalesce leaves the originals untouched (one transaction); no lock the awake path needs is held. Test `test_wake_interrupts_between_steps` (Task 9).
5. **Model files missing or a hash mismatch, or macOS refuses a folder (EPERM).** Expect: keyword-only mode with a clear Librarian row; no vectors from an unknown model; the refused folder is listed as "needs access to <folder>" and skipped, the rest indexed. Tests `test_bad_model_hash_keyword_only` (Task 1), `test_eperm_folder_skipped_and_reported` (Task 5).

---

### Task 1: Dependencies, model files and the embedder

**Files:**
- Create: `src/lucytop/knowledge/__init__.py`, `src/lucytop/knowledge/embed.py`, `tests/knowledge/test_embed.py`, `tests/knowledge/conftest.py` (`FakeEmbedder`, scratch library fixtures)
- Modify: `pyproject.toml` (`numpy`, `onnxruntime`, `tokenizers`), `src/lucytop/core/install.py` (step "Knowledge model": download after a yes, pinned URL + sha256, into `<data_dir>/models/minilm/`; `--check` reports only; `--upgrade` keeps files whose hash matches), `config/lucytop.yaml` (`knowledge.models.minilm: {url_model, url_tokenizer, sha256_model, sha256_tokenizer}`, empty pin = refused), schema, README, module map

**Interfaces:**
- Produces:
  - `class Embedder(Protocol)`: `model: str`, `dim: int`, `embed(texts: list[str]) -> np.ndarray` (float32, unit rows).
  - `load(kind: str = "minilm") -> Embedder | None`: `None` (with `reason()` set) when the files are missing, a hash differs, or onnxruntime fails; one ONNX session, `knowledge.threads` intra-op threads, max 256 tokens, mean pooling.
  - `reason() -> str`; `unload() -> None` (after `knowledge.idle_unload_s`, 600).
- [ ] **Step 1: Write the failing tests:** `test_fake_embedder_deterministic_unit`, `test_load_missing_files_none_with_reason`, `test_bad_model_hash_keyword_only` (load → None, reason names the hash), `test_install_model_step_asks_and_pins` (fake downloader; no download without yes; empty pin refused), `test_real_minilm_similarity` (`needs_model`: "restart the docker daemon" closer to "docker service won't start" than to "edit my zshrc").
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Full suite passes.**
- [ ] **Step 5: Commit** `feat(knowledge): MiniLM embedder with pinned model files`

### Task 2: The library file and the vector engine

**Files:**
- Create: `src/lucytop/knowledge/library.py`, `src/lucytop/knowledge/engine.py`, `tests/knowledge/test_library.py`, `tests/knowledge/test_engine.py`
- Modify: `src/lucytop/plane/store.py` (drop the empty `chunks`, `vectors`, `knowledge_fts` from SCHEMA, with a one-time `DROP TABLE IF EXISTS` only when they are empty; bump `SCHEMA_VERSION`), config, schema, README

**Interfaces:**
- Produces:
  - `library.connect(path=None) -> sqlite3.Connection` (`<data_dir>/knowledge.sqlite3`, WAL, 0600). Tables: `docs(id TEXT PK, kind, source, ref, title, hard INTEGER, version, at REAL, meta)`, `chunks(id TEXT PK /* sha256(norm text)+model */, doc, seq, text, kind, hard, at, last_access, importance REAL, archived INTEGER)`, `vecs(chunk TEXT, model TEXT, dim INTEGER, vec BLOB, PRIMARY KEY(chunk, model))`, `fts USING fts5(title, path, body, tokenize='porter unicode61')`, `files(path TEXT PK, kind, size, mtime, owner, score REAL, summarised REAL, meta)`, `meta(key PK, value)`.
  - `library.upsert_doc(db, doc: dict, chunks: list[str]) -> list[str]` (returns chunk ids needing vectors; unchanged hashes kept), `library.remove_doc(db, id)`, `library.orphans(db, seen_ids) -> int`.
  - `engine.NumpyEngine(model, dim)`: `add(ids, vecs, meta)`, `remove(ids)`, `search(vec, k, mask: Callable[[dict], bool] | None) -> list[tuple[str, float]]`, `save(path)` / `load(path)` (atomic `.npy` + ids sidecar), `size`.
  - Budget: `library.prune(db, now)` evicts archived soft chunks oldest first over `knowledge.max_mb`, never hard chunks of present docs.
- [ ] **Step 1: Failing tests:** `test_upsert_only_new_hashes_need_vectors`, `test_remove_doc_removes_chunks_vecs_fts`, `test_engine_topk_matches_bruteforce`, `test_engine_mask_filters`, `test_engine_save_load_atomic`, `test_prune_keeps_hard_chunks`, `test_store_drops_empty_legacy_tables_only`.
- [ ] **Step 2–4:** fail, implement, full suite.
- [ ] **Step 5: Commit** `feat(knowledge): knowledge.sqlite3 and the numpy engine`

### Task 3: The guard

**Files:** Create `src/lucytop/knowledge/guard.py`, `tests/knowledge/test_guard.py`; modify `tests/structure/security.json` (new security list `knowledge.guard`)

**Interfaces:**
- Produces: `NEVER: tuple[str, ...]` (the Global Constraints list as glob patterns relative to HOME, plus absolute ones), `TOOLS: dict[str, Callable[..., list[str]]]` (argv builders for the fixed tool list), `allowed(path: Path) -> tuple[bool, str]` (resolves the real path; refuses NEVER matches, the data folder, size over cap, non-regular files), `run(tool: str, *args, timeout: float) -> str` (only `TOOLS`; `timeout` bounded; output capped), `clean(text: str) -> str` (masking).
- [ ] **Step 1: Failing tests:** `test_guard_refuses_each_never_pattern`, `test_guard_resolves_symlinks`, `test_guard_refuses_data_folder_and_big_files`, `test_run_refuses_unknown_tool`, `test_run_bounded_timeout`, `test_clean_masks_tokens`.
- [ ] **Step 2–4.** - [ ] **Step 5: Commit** `feat(knowledge): never-read list, fixed indexer tools, masking`

### Task 4: Indexers: manuals, apps, settings, LucyTop docs

**Files:** Create `src/lucytop/knowledge/indexers/__init__.py` (registry), `manuals.py`, `apps.py`, `settings.py`, `lucytop_docs.py`, `tests/knowledge/test_indexers.py` (scratch man tree, fake `.app` bundles with Info.plist and a `.help` folder, plist files)

**Interfaces:**
- Consumes: `guard.*`, `library.upsert_doc`.
- Produces:
  - `class Indexer(Protocol)`: `name: str`, `discover() -> Iterable[Source]` (`Source = {id, ref, version, path?}`), `read(src) -> tuple[dict, list[str]] | None` (doc + chunk texts; manuals chunked by section, others ~256 tokens).
  - `REGISTRY: dict[str, Indexer]`; `run(name, db, embedder, stop) -> dict` (`{seen, changed, removed, errors}`), versioned by source version (man page path + mtime, app bundle version, plist mtime), hard docs (`hard=1`) for manuals, apps and LucyTop docs; settings are hard too (true by source) and masked.
  - Man pages discovered via `man -w` paths (and `MANPATH`), rendered with `mandoc -T utf8` or `man` with `MANPAGER=cat`, `col -b` equivalent in Python; Help Books: HTML text extracted with `html.parser`.
- [ ] **Step 1: Failing tests:** `test_manuals_sections_chunked_and_versioned`, `test_manuals_unchanged_not_reembedded`, `test_apps_info_plist_doc`, `test_help_book_text_indexed`, `test_settings_masked`, `test_settings_respects_guard`, `test_lucytop_docs_indexed`, `test_indexer_removed_source_removed`.
- [ ] **Step 2–4.** - [ ] **Step 5: Commit** `feat(knowledge): baseline indexers for manuals, apps, settings and LucyTop docs`

### Task 5: File map, usage and folder access

**Files:** Create `src/lucytop/knowledge/indexers/filemap.py`, `usage.py`, `tests/knowledge/test_filemap_usage.py`

**Interfaces:**
- Produces:
  - `filemap` indexer: `os.scandir` walk of `knowledge.roots` (default `["~", "/Applications", "/opt/homebrew", "/usr/local"]`) honouring the guard and `knowledge.exclude` (globs: `node_modules`, `.git/objects`, caches, `~/Library` except `Preferences`), writing `files` rows and FTS `path` tokens; directories with a project marker (`.git`, `pyproject.toml`, `package.json`, …) get a small hard doc (name, path, languages by extension counts, README head) that is embedded. Incremental by directory mtime. Bounded per step (`knowledge.walk_batch`, 2000 entries).
  - **Folder access:** an `EPERM`/`EACCES` on a root's protected child (Documents, Desktop, Downloads, iCloud Drive) marks `meta["access.<folder>"] = "needed"`, skips it, and continues; cleared when a later walk succeeds.
  - `usage` scores (`files.score`): `w_spot·log1p(kMDItemUseCount)` (`mdfind`/`mdls` via `guard.run`) + `w_journal·reads` (journal refs naming the path) + `w_shell·mentions` (path tokens in `~/.zsh_history`, never whole lines) + `w_git·changes` (recent `git log --name-only` in repos the map found), each decayed by age; weights in `knowledge.usage`.
- [ ] **Step 1: Failing tests:** `test_filemap_metadata_only_no_content`, `test_filemap_incremental_by_dir_mtime`, `test_project_doc_for_marker_dirs`, `test_eperm_folder_skipped_and_reported`, `test_usage_score_combines_signals`, `test_shell_history_tokens_only`.
- [ ] **Step 2–4.** - [ ] **Step 5: Commit** `feat(knowledge): file map, usage scores and per-folder access`

### Task 6: File summaries

**Files:** Create `src/lucytop/knowledge/summaries.py`, `config/prompts/file_summary.md` (`meta: true`), `config/data/schemas/tasks/file_summary.json`, `tests/knowledge/test_summaries.py`; modify `config/data/tasks.yaml` (task `file_summary`: trigger `event: knowledge.summary_wanted`, profile `memory_text` (Claude by default, local fallback, not metered), budget 50/day)

**Interfaces:**
- Produces: `wanted(db) -> list[str]` (score ≥ `knowledge.summary_threshold`, guard allows, text-like or Spotlight text available, changed since `summarised`); the librarian publishes `knowledge.summary_wanted` per file (coalesced); on the task result it stores a soft doc (`kind=file_summary`, `{what, purpose, key_points, related_paths}`) plus the file's text chunks, and sets `summarised`. Summaries of files whose score falls under half the threshold decay (`knowledge.half_life.file_summary`).
- [ ] **Step 1: Failing tests:** `test_wanted_threshold_and_guard`, `test_usage_never_summarises_guarded`, `test_summary_result_stored_with_text_chunks`, `test_resummarise_on_change_only`.
- [ ] **Step 2–4.** - [ ] **Step 5: Commit** `feat(knowledge): summaries of frequently used files`

### Task 7: The librarian process and `recall()`

**Files:** Create `src/lucytop/knowledge/librarian.py`, `src/lucytop/knowledge/recall.py`, `tests/knowledge/test_recall.py`, `tests/knowledge/test_librarian_process.py`; modify `src/lucytop/plane/collector.py` (`SCOPES += ("librarian",)`; the plan 20 `Supervisor` starts `librarian` beside `tasks` when `knowledge.enabled`), `src/lucytop/cli.py` (`--scope` choices; `--recall "<q>" [--kinds …] [-k N]`; `--knowledge status|reindex [NAME]`), the three `alive()` explicit-scope callers (exclude `librarian`), `entry.json`

**Interfaces:**
- Produces:
  - `Librarian(host).run(stop)`: lock `collector-librarian.lock`, heartbeat scope `librarian`; loads the embedder (or keyword-only); loads/saves the engine snapshot; first-start pass in order manuals → apps → settings → lucytop → filemap → usage → summaries, then event-driven re-checks and a sweep every `knowledge.sweep_hours`; embeds new chunk ids in batches; publishes `knowledge.progress {indexer, done, total}`; serves `<data_dir>/recall.sock` (0600; one JSON request line → one JSON response line; `knowledge.max_clients`).
  - `recall(query, kinds=None, k=10, since=None, agent=None, expand=0) -> list[dict]` (`Hit = {id, kind, ref, title, text, score, why, at, hard}`): asks the socket within `knowledge.recall_wait`; in the librarian: embed → vector top-50 (mask kinds/since/archived) ∥ FTS5 top-50 (bounded query: ≤ 8 terms, stop words dropped, `LIMIT 50`) → RRF (`k=60`) → `+ w_r·exp(-Δt·ln2/half_life[kind]) + w_i·importance` (hard: no recency term) → top k; `expand=1` follows `memory_links` one hop; bumps `last_access` (batched). **Fallback** in the caller's process when the socket fails: FTS5 only, every hit `why="keywords"`, plus `notice()` = "keyword search only — the librarian isn't running".
- [ ] **Step 1: Failing tests:** `test_recall_hybrid_rrf_order` (fake embedder: a hit only by meaning and a hit only by keyword both appear), `test_recall_recency_boost_soft_only`, `test_recall_kinds_and_since_filters`, `test_recall_falls_back_to_fts`, `test_recall_bounded_wait`, process tests: `test_librarian_own_lock_and_heartbeat`, `test_supervisor_starts_librarian_when_enabled`, `test_first_start_order_and_progress_events`, `test_alive_callers_ignore_librarian`.
- [ ] **Step 2–4.** - [ ] **Step 5: Commit** `feat(knowledge): librarian process and recall() with keyword fallback`

### Task 7b: The grammar of thought (`knowledge/grammar.py`)

*Added Dec 13 (owner: beta). Spec: `32_Design_Grammar_of_Thought.md` (§2, §3, §6, §10).*

**Files:** Create `src/lucytop/knowledge/grammar.py`, `tests/knowledge/test_grammar.py`

**Interfaces:**
- Produces:
  - `Statement` (dataclass): `text, rel, subj, obj, of, for_, from_, in_, when, tense, not_, conf, status`. Every field except `text` is optional.
  - `CORE = ("is_a","has","part_of","same_as","about","supports","contradicts","derived_from","follows","runs","listens_on","serves","contains")`, `STATUS = ("fact","hypothesis","confirmed","contradicted","retired")`.
  - `parse(line) -> Statement`: never fails. When the line isn't in compact form, it returns a text-only statement.
  - `render(st) -> str`: the compact form `subj rel obj {role: value}`.
  - `narrate(st) -> str`: a plain sentence.
  - `match(st, pattern: dict) -> bool`.
  - `may_act(st) -> bool`: true only for `fact` or `confirmed`, with `from_` being the collector, an index or the owner.
  - **The uncertain-belief cap** (design 32 §16):
    - settings `thought.hypotheses.max` (2000), `.max_per_voice` (1000) and `.min_conf` (0.2), in `config/lucytop.yaml` and its README, editable in Settings;
    - over the cap, the weakest are retired (confidence × decayed strength, oldest first);
    - exempt: pinned items, and hypotheses an open plan, chain or Decision refers to.
    
    Test: `test_hypothesis_cap_retires_weakest_and_respects_config`.
  - `narrate(records, mapping) -> list[Statement]` (design 32 §13): source-agnostic over nested JSON records. A mapping is a template statement with paths (`${items[].port}`); arrays yield several statements; a graph result (nodes and relationships) maps labels → `is_a` and relationship types → `rel`. Test: `test_narrate_json_paths_and_arrays`, `test_narrate_graph_result`.
  - `narrate_rows(rows, mapping) -> list[Statement]` (design 32 §11): column roles from `config/data/narratives.yaml` (one entry per collector job, the journal and Lazy's catalog), keeping field context and yielding several statements per joined row. An unmapped result falls back to one plain sentence per row. Used by Task 10's perceptions and Task 8's candidates, and by chains through a read tool's rows.
- [ ] **Step 1: Failing tests:**
  - `test_parse_render_roundtrip`
  - `test_plain_text_is_valid_statement`
  - `test_narrate_reads_as_sentence`
  - `test_match_by_roles`
  - `test_hypothesis_from_voice_may_not_act`
  - `test_two_voices_agreeing_does_not_confirm`
  - `test_unknown_verb_kept_open`
  - `test_narrate_rows_mapping_roles` / `test_narrate_join_yields_several_statements` / `test_unmapped_rows_fall_back_to_sentences` / `test_narrated_values_keep_field_context`
- [ ] **Step 2–4.**
- [ ] **Step 5: Commit** `feat(knowledge): the grammar of thought: statements with a narrative and a formal face`

**Changes to later tasks** (design 32 §4–§7, §10):
- **Task 8:** a memory may carry statements, and `memory_links` are stored as statements.
- **Task 10:** edges carry the statement roles (`of, for, in, not, status, text`); perceptions are written as `fact` statements `from: collector`.
- **Task 9:** one dreaming step clusters open verbs and proposes mappings (soft statements). Mappings that chains use go to Decisions.
- **The formal model, approach B** (owner, Dec 14: "this needs to capture the current state formally and give room to grow"; "lets go with B for now"):
  - `33_Mathematics_of_the_Mind.md` defines the mind's state, its operations and invariants I1…In.
  - Plan 29 adopts each invariant as a property-based test, in `tests/knowledge/test_invariants.py`, named `test_inv_<n>_<slug>`, using Hypothesis random operation sequences against the real modules. They go in the default fast run, with bounded examples.
  - New relations, cases, forms or voices must keep every invariant (the paper's conservative-extension rule).
  - Hypothesis is a dev dependency.
  - A model checker (TLA+/Alloy, approach C) is later, if needed.
- **Task 9, fragmenting** (moved into the beta from 4b; owner, Dec 14: "memories can consolidate and also fragment and reference each other"):
  - **Which memories split:** a memory is split when its parts don't belong together: its sentences, or its statements, embed into two or more clusters with cosine below `memory.fragment_split` (0.6), and it has at least `memory.fragment_min_chars` (400) characters.
  - **How:** task `memory_fragment` (budget 10/day) writes the parts. Each part becomes a memory, and an `index` memory groups them with `part_of` links. The original is archived with `supersedes`, in one transaction. Pinned memories are never split.
  - **Its counterpart:** consolidation (coalesce) is the reverse; both keep every reference.
  - **Moving links:** links to a split or merged memory are re-pointed to the index or merged memory, so references never dangle.
  - **Tests:** `test_fragment_splits_mixed_memory_into_parts_and_index`, `test_fragment_never_splits_pinned`, `test_links_repointed_after_fragment_and_coalesce`.
- **Tasks 11–12:**
  - `note` and `remember` accept optional statements;
  - the context shows compact lines;
  - a read tool `facts(pattern)`, catalog grade `read`, pre-allowed for lucy and luke;
  - the **mind graph** (design 32 §14): `views/mind.md` (Mermaid, event-driven), `--mind graph [--voice] [--around] [--hops] [--text]`, `--mind export --format mermaid|cypher|graphml|json` (read-only, masked); tests `test_mind_graph_mermaid_valid`, `test_mind_export_formats`;
  - the stream of consciousness: `--thoughts [--voice] [--since] [--follow]`, the live view `views/thoughts.md`, and a Lucy Control row. It never calls a model.
- **Tasks 4–5 follow-up:** the indexers emit the certain statements of design 32 §4 (apps `is_a`, settings `part_of`, files `part_of` projects, manuals `about`).
- **Design 32 §12, recipes, Markdown and tools** (folded into Tasks 7b, 12 and the Tasks 4–5 follow-up):
  - `grammar.tool_statements(CATALOG)` (generated, never hand-written);
  - recipe steps rendered as statements (context recipes, runbook recipes, chains);
  - the docs indexer reads ```statements fenced blocks and compact lines in `.md` files as `fact` `from:` that file;
  - `facts` and `recall` cover tools, recipes and docs.
  
  Tests: `test_tool_statements_from_catalog`, `test_md_statements_block_indexed_as_fact`, `test_md_without_statements_unchanged`, `test_recipe_steps_as_statements`.
- **Plan 20 Task 12:** the operators of design 32 §5. Those needing the knowledge store are refused at validation until it exists.

### Task 8: Memories

**Files:** Create `src/lucytop/knowledge/memory.py`, `config/prompts/memory_propose.md` (`meta: true`), `config/data/schemas/tasks/memory_propose.json`, `tests/knowledge/test_memory.py`; modify `src/lucytop/plane/store.py` (`memories` gains `text TEXT, hard INTEGER, form TEXT, archived INTEGER, history TEXT`; new `memory_links(src, dst, kind, weight, at)`, `memory_asks(id, at, text, voice, state, expires)`; TIERS/retention for archived memories' history only, never the memory row), `config/data/tasks.yaml` (`memory_propose`, budget 30/day)

**Interfaces:**
- Produces:
  - `FORMS = ("episode","relation","hypothesis","snapshot","index")`, `LINKS = ("part_of","about","supports","contradicts","derived_from","follows")`.
  - `remember(text, form="episode", pinned=False, source="owner", links=()) -> str` (direct write to `state.sqlite3`, journaled kind `finding`; the librarian embeds it on its next pass), `pin(id)`, `forget(id)` (archives; never deletes), `link(src, dst, kind)`.
  - `candidate(item) -> None` (librarian, for each soft experience item it embeds: episode digests, Lazy answers and findings, voice turn heads, change batches, task results; **never hard items**): **novel** when fewer than `memory.novel_min_neighbours` (3) soft items with cosine ≥ `memory.novel_similarity` (0.75) **and** cosine < `memory.novel` (0.72) to every memory centroid → queue task `memory_propose` (writes `{text, form, links}`); else reinforce the nearest memory (`uses+1`, strength up, source appended, merge candidate noted).
  - Clusters: online leader clustering (`memory.join` 0.80), centroids in `meta`.
  - Asks: when the item holds an owner preference pattern (`memory.ask_patterns`), corrects a memory, or is novel without a verified effect (`changes` on a mentioned thing within `memory.effect_window`), `memory_asks` gets one row (≤ `memory.asks_per_day`, expiry `memory.ask_ttl_hours`); answered via `remember` or `dismiss_ask(id)`.
  - Decay and strength: read-time `strength·exp(-Δt·ln2/half_life)`; pinned and hard none; archive below `memory.archive_floor` during dreaming.
- [ ] **Step 1: Failing tests:** `test_remember_direct_write_embedded_later`, `test_forget_archives_never_deletes`, `test_novel_item_queues_propose`, `test_similar_item_reinforces`, `test_hard_items_never_candidates`, `test_novelty_budget_on_empty_store`, `test_ask_on_preference_pattern`, `test_links_followed_by_recall_expand`.
- [ ] **Step 2–4.** - [ ] **Step 5: Commit** `feat(knowledge): fluid memories with novelty by similarity, links and asks`

### Task 9: Dreaming

**Files:** Create `src/lucytop/knowledge/dream.py`, `config/prompts/memory_coalesce.md` (`meta: true`), `config/data/schemas/tasks/memory_coalesce.json`, `tests/knowledge/test_dream.py`; modify `config/data/tasks.yaml` (`memory_coalesce`, budget 10/day)

**Interfaces:**
- Produces:
  - `idle(now) -> tuple[bool, str]`: no owner input for `dream.idle_minutes` (5) (tmux `client_activity` on the LucyTop socket, bounded call, and the newest journal entry of source `user`/`lazy`/`lucy-claude`), system CPU < `dream.cpu_max` (30%), on AC or `dream.on_battery`, not paused.
  - `Dreamer.step() -> str | None`: one step from the queue, in priority order: coalesce one cluster (≥ `memory.merge_min` members with cosine ≥ `memory.merge_similarity` → task `memory_coalesce` → one new memory (sum of counters, union of sources and links, highest maturity, `history` keeps the originals' texts), originals archived with `supersedes` **in one transaction**, pinned never archived) → recompute centroids → archive decayed memories and soft chunks → catch-up indexing batch → re-summaries. Each step ≤ a few seconds or one task queued.
  - Wake: the librarian checks `idle()` between steps and at most every `dream.wake_ms` (500) inside long steps; publishes `dream.state {awake|dreaming|waiting}` and `dream.step {name, result}`.
- [ ] **Step 1: Failing tests:** `test_idle_requires_all_conditions`, `test_coalesce_creates_one_archives_originals`, `test_coalesce_never_archives_pinned`, `test_wake_interrupts_between_steps`, `test_half_done_coalesce_rolls_back`, `test_paused_no_dream_model_calls`.
- [ ] **Step 2–4.** - [ ] **Step 5: Commit** `feat(knowledge): dreaming: idle upkeep that wakes on activity`

### Task 10: The state of mind

**Files:** Create `src/lucytop/knowledge/mind.py`, `tests/knowledge/test_mind.py`

**Interfaces:**
- Consumes: `bus.subscribe`, collector `latest`/`changes` identity keys, `recall`.
- Produces:
  - `mind.connect()` → `<data_dir>/mind.sqlite3` (WAL, 0600): `nodes(id, kind, label, ref, created, last_seen, meta)`, `edges(src, dst, kind, weight, source, confidence, valid_from, valid_to, created_by)`, `activation(voice, node, a, t)`; cap `mind.max_mb` with pruning of weak old edges and closed episodes.
  - `ingest(event) -> list[str]`: perceptions (`entity` nodes from collector rows; structural edges `runs`, `listens_on`, `serves`, `contains`; `valid_to` set when a thing disappears), `episode` nodes from journal/episodes, `memory` nodes by id; `mentions` by rules (pids, ports, paths, service names, setting keys, known entity labels); `co_occurs` (same episode or `mind.window_seconds`, Hebbian `w += η(1-w)`); `similar` from the engine's top 5 ≥ `mind.similar` for new memory/episode nodes.
  - `inject(voice, nodes, gain)`, `tick(now)`: spread 2 hops, top 20 neighbours, threshold `mind.spread_min`, fan-out damping and `mind.stoplist`; lazy decay `a·exp(-Δt/τ)` (`mind.tau_minutes` 30).
  - `working_set(voice, n=None) -> list[dict]` (`{id, kind, label, line, pointers: [memory/cluster ids]}`, top `mind.working_set` 40), `render(voice, budget_bytes) -> str`.
  - Voices: `lucy` seeded by collector events, executions, pane C turns; `luke` by journal, plans, pane CC turns and the owner's questions. `share(from_voice, to_voice, nodes, reason)` publishes `mind.share`; receiver injects at `mind.share_gain` (0.3) tagged.
- [ ] **Step 1: Failing tests:** `test_perceptions_from_collector_rows`, `test_entity_gone_sets_valid_to`, `test_mentions_rules`, `test_cooccurs_hebbian`, `test_spread_bounded_and_damped`, `test_working_set_per_voice_differs`, `test_share_injects_reduced_gain`, `test_tick_under_50ms_at_10k_nodes`.
- [ ] **Step 2–4.** - [ ] **Step 5: Commit** `feat(knowledge): the state of mind: perceptions, links, activation, working sets`

### Task 11: Monologues and the working memory in every turn

**Files:** Create `src/lucytop/knowledge/monologue.py`, `tests/knowledge/test_monologue.py`; modify `src/lucytop/cli.py` (`--journal-hook`: `UserPromptSubmit` also prints `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": <context>}}`; `SessionStart` (sources `startup|resume|compact`) prints the same shape to re-seed), `src/lucytop/lucy/panes.py` (`branding()` adds `SessionStart` into the same `hooks` dict), `tests/lucy/test_panes.py`

**Interfaces:**
- Produces:
  - `note(voice, text, task=None) -> None`: with `task` → the voice's focus monologue (`focus.<voice>`), else the shared `mind.monologue`; masked, capped `mind.note_chars`, journaled (source `lucy-claude`, kind `finding`), fed to `mind.ingest`. The `Stop` hook adds the head of the turn's last assistant text to the shared monologue.
  - `context(voice, prompt=None) -> str` (≤ `mind.context_bytes`, default 6 KiB): sections "Working memory" (`mind.render`), "Focus: <task>" (the open task's focus tail, `mind.focus_tail` 15, full), "Monologue" (shared tail `mind.monologue_tail` 12: own entries full, the other voice's one line with pointers), "Pending" (open handoffs, one pending memory ask). Built from the librarian over the socket within the hook deadline; on failure: one line "working memory unavailable — librarian not running".
  - Focus closes on `note(voice, "done", task=…)` or after `mind.focus_idle_hours`; a closed focus becomes a soft experience item.
  - Voice of a pane: `C` → `lucy`, `CC` → `luke` (plan 19's slot mapping).
- [ ] **Step 1: Failing tests:** `test_prompt_hook_adds_context_json`, `test_prompt_hook_never_blocks` (librarian absent → one-line notice within the deadline), `test_session_start_compact_reseeds`, `test_focus_per_task_and_close`, `test_other_voice_one_liners_only`, `test_context_budget_respected`, `test_branding_merges_hooks_dict`.
- [ ] **Step 2–4.** - [ ] **Step 5: Commit** `feat(knowledge): monologues and working memory injected every turn`

### Task 12: Tools, recipes, Lazy

**Files:** Modify `src/lucytop/lucy/mcp.py` (tools `recall`, `mind`, `remember`, `pin`, `forget`, `note`, `dismiss_ask`), `src/lucytop/llm/tools.py` (catalog: `recall`, `mind` read; the rest light; `recall` grantable to tasks), `src/lucytop/lucy/panes.py` (`ALLOWED` literal tuple += `recall`, `mind`, `remember`, `pin`, `forget`, `note`; `dismiss_ask` too as light), `src/lucytop/llm/recipes.py` (sources `recall`, `memories`, `mind.working_set`, `memory.asks`), `config/data/context_recipes.yaml` (`lazy_answer` gains `recall` top 5 and `memories`), `src/lucytop/lazy/route.py` + `lazy/terminal.zsh` (`remember …`, `forget …` handled locally), `tests/structure/security.json`

**Interfaces:**
- Produces: MCP `recall(query: str, kinds: str = "", k: int = 8) -> str` (one block per hit: `[why] title — ref` + text, plus the fallback notice when present), `mind(voice: str = "") -> str` (that voice's working set; default the caller's pane voice), `remember(text: str, form: str = "episode", pin: bool = False) -> str`, `pin(id)`, `forget(id)`, `note(text: str, task: str = "") -> str`, `dismiss_ask(id)`.
- [ ] **Step 1: Failing tests:** `test_mcp_memory_tools_registered_and_allowed`, `test_allowed_exact_tuple_updated`, `test_recipe_sources_recall_and_memories`, `test_lazy_answer_recipe_includes_recall`, `test_lazy_remember_and_forget_local`.
- [ ] **Step 2–4.** - [ ] **Step 5: Commit** `feat(knowledge): memory tools for Lucy and Luke, recall in Lazy's context`

### Task 13: Lucy Control rows and CLI views

**Files:** Modify `src/lucytop/ui/control.py` (Services & Tasks rows `Librarian` (alive, embedder or "keyword only: <reason>", vectors, `awake|dreaming: <step>|waiting for idle`, queue, indexing progress, "needs access to <folder>" lines, `g` re-index, `o` = `knowledge.enabled`), one row per indexer (count, last run, errors, `g` run), `Mind` (nodes, edges, per-voice working-set size, monologue entries today)), `src/lucytop/cli.py` (`--mind show [lucy|luke]`, `--knowledge status`), `config/lucytop.yaml` hints, `tests/ui/test_control.py`

- [ ] **Step 1: Failing tests:** `test_librarian_row_states`, `test_librarian_row_keyword_only_reason`, `test_access_needed_shown`, `test_indexer_rows_run_now`, `test_mind_row_counts`, `test_cli_mind_show_and_status`.
- [ ] **Step 2–4.** - [ ] **Step 5: Commit** `feat(control): Librarian, indexer and Mind rows`

### Task 14: Verify and record

**Files:** `CLAUDE.md` (Architecture: knowledge library, librarian, recall, memories, dreaming, state of mind, monologues), `config/README.md`, `config/lucy_runbook.md` (recipes: "Find anything: recall()", "Remember / forget", "What am I holding: mind()", "Write to your focus: note(task=…)"), `docs/design/12_Nomenclature.md` (librarian, recall, hard/soft memory, dreaming, state of mind, working memory, voice, monologue, focus), `docs/design/23_Direction_Decisions.md` (one line: Stage 4a delivered)

- [ ] **Step 1: Full suite** passes; quote the summary line.
- [ ] **Step 2: Live check in a scratch layout** (scratch socket, HOME with a fake tree, man pages and apps; real model files only if present in a scratch data folder; fake `claude` that echoes the injected context; test label; fakes first on PATH). Record: first-start progress to completion; `--recall "how do I list listening ports"` returns the `lsof`/`netstat` manual sections first; a `remember` is found by a paraphrase; idling 5 minutes shows `dreaming: coalesce` and typing wakes it within 0.5 s; a Lucy turn's injected context shows working memory, focus and monologue; killing the librarian gives the keyword-only notice and the prompt still goes through.
- [ ] **Step 3: Cleanup** (`--collector off`, `launchctl bootout gui/$(id -u)/io.lucytop.collector.test`, kill the scratch tmux server); the owner's `io.lucytop.collector` pid unchanged.
- [ ] **Step 4: Update the docs listed above.**
- [ ] **Step 5: Commit** `docs: Stage 4a delivered: knowledge baseline, memories, dreaming, state of mind`

## Effect check (two weeks after merge; recorded in 23)

- Recall p95 ≤ 40 ms warm (librarian metrics); keyword-only time under 1% of the day.
- Lucy and Luke use `recall`/`mind` less than once per turn on average (the working memory is doing its job), and the owner reports fewer "where is…/how do I…" discovery steps.
- Memories: growth per day, share reinforced vs new, coalesced count; model calls within budgets.
