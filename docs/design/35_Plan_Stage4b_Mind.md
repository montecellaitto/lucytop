# Stage 4b: the mind, finished (Track K) Implementation Checklist

> **For agentic workers:** use superpowers:subagent-driven-development or superpowers:executing-plans, task by task; follow `docs/design/11_Agent_Development_Framework.md`. One page on purpose (owner: "find efficiencies"). Every item is a thin first version: complete, minimal.

> **Superseded in part by 51 / 23 (Dec 14).** This plan is delivered and kept as history. Doc 51 changes what it built: anticipation becomes forecasts (51 mechanism 13); maturity promotion and decayed strength become two numbers, accessibility and confidence (mechanism 4); snapshots and other derived items record lineage, so the owner's forget erases them with what they cite (was: archive, never delete); selfmod's `max_per_week` and cooldown count limits are 0, so self-tuning is continuous and paced by enough new samples to judge; the novelty gate folds into surprise-gated perception (mechanism 1).

**Goal:** the 4b half of design 26: anticipation, semantic jumps, bridge ideas, reflection and concept labels, hypothesis testing, snapshots on notable events, `norms`, rerank, the Ollama embedding switch, maturity promotion, the Mind window, and guarded self-modification with checkpoints.
**Architecture:** additions to `src/lucytop/knowledge/` on the librarian, as plan 29 built it. New modules: `norms.py`, `reflect.py`, `hypotest.py`, `snapshot.py`, `selfmod.py`, `trial.py`. Each new operation is a conservative extension (33 §F.5), so it writes the core only through core operations. Model calls go through plan 20 tasks. Wiring into the librarian, dreaming and the hooks is done once, in Task 11.
**Tech Stack:** Python 3.11+, sqlite3, numpy, the existing MiniLM ONNX, Hypothesis (dev). No new dependency and no new model download.
**Spec:** design 26 §4.7, §4.10, §4.11–4.14 and §8 "Stage 4b"; design 33 §F (I1–I20), §F.5 (the 4b table, I21) and §13.3; design 32 §5, §6 and §16; plan 29 for names and conventions.
**Base:** `main` after plan 29 merges, including `feature/p29-inv` (`tests/knowledge/test_invariants.py`). Branch `feature/stage4b-mind`.
**Not in this plan:** Linux sources (27); the research track and the post-beta graph operators (33 §13.2); a cross-encoder rerank model; Tier 1 shortcuts (Stage 5); a new Mind UI beyond leaf views; self-modification of anything outside `selfmod.SCOPE`.

**Execution corrections** (these win over task bodies):
1. **Rulings (Dec 14):**
   - Open question 1: `max_step` 10%, `margin` 4%, `rollback_margin` 2%, `review_threshold` 10% (config).
   - Q2: the built prompt names, with 26 §4.14's wording updated in T13.
   - Q3: the `by="selfmod"` exemption covers exactly the in-code `SCOPE` (owner: "On, as designed").
   - Q4: the re-embed is a `model` Decision.
   - Q5: a refuted hypothesis becomes `contradicted` with `valid_to`.
2. **K-a (design 38 §3.4, §5).**
   - `embed.py` and `librarian.py`: sort each batch by length (`knowledge.sort_by_length`), truncate per kind (`knowledge.truncate.{statement,change}` 64 tokens), and use `knowledge.spaces.fast.batch_awake` ≤ 8 while the owner works and `batch_idle` 32 under the dreaming gate.
   - Tests: `test_batches_sorted_by_length`, `test_awake_batch_bounds_lock`.
   - Goes in Set 1, with T3's files done by the same implementer after T3.
3. **K-b (replaces T2's re-embed).**
   - Rerank uses the hits' **stored** vectors (cosine against the query vector already computed), with no re-embed of hits.
   - Keep `knowledge.rerank.top`/`weight`, the deadline skip and `+rerank skipped`.
   - Test: `test_rerank_uses_stored_vectors_within_wait`, plus T2's tests.
4. **K-c.**
   - `memory.novel_similarity`, `novel`, `join`, `merge_similarity`, `fragment_split` and `mind.similar` (and the 4b `mind.jump_similar`) are read from `memory.thresholds.fast.*` / `mind.thresholds.fast.*`, values unchanged. The old flat keys are still read as fallback, so a personal override keeps working.
   - Test: `test_thresholds_read_per_space`; invariants unchanged.
   - Goes in T1 (`memory.py`) and T4 (`mind.py`).
5. **K-d/K-e (a second `long` space) and K-f (LLM tiers) are NOT built.** They wait for the owner's rulings.
6. **T3 runs after Track M is on main.** M changed `llm/adapters/http.py`'s Ollama adapter, so T3 reuses M's `Ollama` class.
7. **T13's live check folds into the one combined beta check.**

## Global Constraints

- **Tunables:** every new key goes in `config/lucytop.yaml` (`mind.*`, `memory.*`, `knowledge.rerank.*`, `knowledge.embedder`, `norms.*`, `selfmod.*`), with a `config/schema.yaml` entry (type, min, max) and a line in `config/README.md`. New modules go in `module_map.yaml` and `surface.json`. Tests go in `tests/knowledge/`.
- **Security lists stay in code, and the owner sees their diffs** (`security.json` re-recorded in the task). `selfmod.SCOPE` is a security list: it lives in code, never in config. It can never include a security list, the guard, masking, `ALLOWED`, the approval rules, budgets, providers or Lucy's and Luke's own prompts, and a test enforces that.
- **Mask everything** (`store.mask_text`) before it is stored, embedded or prompted. **Never freeze:** every new step is interruptible between steps (`dream.wake_ms`); recall with rerank stays within `knowledge.recall_wait`; Control reads on its pool.
- **Model calls only as plan 20 tasks**, with daily budgets and profile `memory_text`, and paused by F12.
- **Nothing an LLM writes applies itself.** The one exception: a self-modification inside `selfmod.SCOPE`, after a passed trial, exactly as 33 §F.5 and 26 §4.14 describe. A model's output enters as a `hypothesis`, a concept or idea, or a candidate (rule 3). It becomes a `fact` or `confirmed` only through trusted sources (I3, I4).
- **Invariants:** each task adds its operation to the state machine in `tests/knowledge/test_invariants.py` (an `OPS` entry, a `World` method, an `apply` branch, an `@rule`), and I1–I20 keep passing unchanged. These additions go in a per-task marked block, and a merge keeps the union. Tests use fakes: `FakeEmbedder`, the fake gateway, a fake clock, a fake Ollama server (`tests/llm/fake_server.py`). The full suite passes at every commit.

## Review Focus

1. **A trial candidate that helps this week's work but hurts older work.** It must be rejected on the held-out probes, and nothing is promoted before `trial_days` (3). Test: `test_trial_rejects_probe_regression`.
2. **The scope list is widened to a security list.** Expect: an import-time assert and a structure test fail. Test: `test_scope_excludes_security_lists`.
3. **Two voices "test" a hypothesis by agreeing.** Expect: it is never confirmed (I4). Test: `test_inv_4` with the new `test_hypothesis` rule.
4. **Reflection cites unknown ids.** Expect: the output is rejected and counted, and nothing is written (I6). Test: `test_reflect_rejects_unknown_citations`.
5. **Switching the embedder midway.** Expect: the old vectors keep serving until the new set is complete; the clusters are recomputed (I19). Test: `test_embedder_switch_swaps_when_complete`.

## Parallel sets (files each task touches; shared config, README, schema, module map, surface and the invariants file are append-only)

| Set | Tasks | Own files |
|---|---|---|
| **1** (parallel) | T1 `memory.py` · T2 `recall.py` · T3 `embed.py`, `llm/adapters/http.py`, `core/install.py` · T4 `mind.py` · T6 `norms.py` · T9 `selfmod.py`, `lucy/settings.py`, `security.json` | disjoint |
| **2** (parallel, after 1) | T5 `snapshot.py` · T7 `reflect.py`, prompts and schemas `mind_reflect`/`mind_label` · T8 `hypotest.py` · T10 `trial.py`, `plane/tasks.py`, prompt `selfmod_propose` | disjoint. `config/data/tasks.yaml` is append-only. |
| **3** (parallel, after 2) | T11 `librarian.py`, `dream.py`, `monologue.py` · T12 `ui/control.py`, `cli.py`, `entry.json` | disjoint |
| **4** | T13 docs | — |

## Tasks

**T1 Maturity promotion.**
- **Files:** `memory.py`.
- **Interfaces:**
  - `succeed(id, ok: bool, db=None)` increments `successes` or `failures`, and is called on a verified effect (`_effect`).
  - `promote(row) -> str`: `unverified → repeated` at `memory.repeat_uses`, and `→ established` at `memory.established_successes`. It runs inside `reinforce` and `succeed`, and never demotes (I16).
- **Invariants:** rule `succeed`.
- **Tests:** `test_promote_repeated_then_established`, `test_promote_never_demotes`, `test_inv_16_maturity_monotone` (with the `succeed` rule).
- **Commit:** `feat(knowledge): memory maturity promotion`

**T2 Rerank.**
- **Files:** `recall.py`.
- **Interfaces:**
  - `search(..., rerank=False)`: when true, re-embeds the query and each top-`knowledge.rerank.top` (30) hit's title and text with the loaded MiniLM, and sets `final = (1-w)·rrf_norm + w·cos` (`knowledge.rerank.weight`).
  - Past the deadline, the order is kept and `why` gains `+rerank skipped`.
  - `request()` and MCP `recall` gain `rerank`; tasks and routing never set it.
- **Invariants:** rule `recall` gains a `rerank` flag.
- **Tests:** `test_rerank_reorders_by_meaning`, `test_rerank_bounded_keeps_order`, `test_inv_17_recall_is_a_query` (with rerank).
- **Commit:** `feat(knowledge): rerank by MiniLM similarity`

**T3 The Ollama embedding switch.**
- **Files:** `embed.py`, `llm/adapters/http.py`, `core/install.py` (`--check` reports the switch).
- **Interfaces:**
  - `Ollama.embed(texts, model) -> list[list[float]]` uses `POST /api/embed`, on loopback only, bounded.
  - `embed.load(kind)` reads `knowledge.embedder: minilm|ollama|none` and `knowledge.ollama_model`; `OllamaEmbedder` takes its `dim` from the first answer.
  - `embed.switching(db) -> dict` tracks the switch: vectors are keyed `(chunk, model)`, the new set is built beside the old, and the swap happens when it is complete. The re-embed opens a `model` action (design 26 §4.10).
- **Invariants:** rule `switch_embedder` (a second `FakeEmbedder` model).
- **Tests:** `test_ollama_embed_adapter_loopback_only`, `test_embedder_switch_swaps_when_complete`, `test_switch_needs_model_decision`, `test_inv_19_clusters_partition_active_soft` (with the switch).
- **Commit:** `feat(knowledge): embedder switch: minilm, ollama, none`

**T4 Anticipation and semantic jumps.**
- **Files:** `mind.py`.
- **Interfaces:**
  - `Mind.anticipate(voice, now) -> list[str]` spreads activation from the current inputs and the last `mind.trajectory` working sets, and keeps the recall hits for the top nodes in a table `anticipated(voice, ref, score, at, used)` capped at `mind.anticipate` (10).
  - `Mind.mark_used(voice, refs)` records what a turn actually used; `anticipation_rate()` is the measure.
  - `tick(jumps=True)`: for the top `mind.jump_nodes` active nodes, an on-the-fly engine kNN (`mind.jump_k` ≤ 5, cosine ≥ `mind.jump_similar`) adds activation hops. A used jump becomes a `similar` edge through `ingest` (Hebbian).
- **Invariants:** rules `anticipate` and `tick` (with jumps).
- **Tests:** `test_anticipated_tier_capped_and_used_rate`, `test_jump_reaches_unlinked_similar_node`, `test_used_jump_becomes_similar_edge`, `test_inv_12_spread_terminates_and_is_bounded` (jumps counted in the bound), `test_inv_11`, `test_inv_13`.
- **Commit:** `feat(knowledge): anticipation and semantic jumps`

**T5 Snapshots on notable events.**
- **Files:** `snapshot.py`.
- **Interfaces:**
  - `NOTABLE` (in code): focus closed, an approved Decision, an episode that ended in an error, the owner's `pin`.
  - `snapshot(voice, reason, *, mind_db, state)`: the voice's working set and focus become `memory.remember(text, form="snapshot", source=voice)` with `about` links to the cited memories (rule 2). Capped at `mind.snapshots_per_day`.
- **Invariants:** rule `snapshot`.
- **Tests:** `test_snapshot_on_focus_close`, `test_snapshot_capped_per_day`, `test_inv_8_archive_never_deletes` (with snapshots).
- **Commit:** `feat(knowledge): state-of-mind snapshots on notable events`

**T6 `norms`.**
- **Files:** `norms.py`.
- **Interfaces:**
  - `build(state_db, kdb, now)` computes per-job rolling baselines from the existing `metrics` (hourly) and the `history`/`changes` counts over `norms.window_days`: mean, p10, p90 and the typical change rate per job and label.
  - Each baseline is one hard-by-source doc (`kind=norm`, `source=collector`, versioned by its window), plus `fact` statements from the collector (I3).
  - `fold(kdb, now)` archives change-batch chunks older than the window once a norm covers their job.
- **Invariants:** rule `norms`.
- **Tests:** `test_norms_from_metrics_and_changes`, `test_norm_versioned_by_window`, `test_fold_archives_covered_old_changes`, `test_inv_3_facts_only_from_trusted_sources` (with norms).
- **Commit:** `feat(knowledge): norms from history`

**T7 Bridge ideas, reflection and concept labels.**
- **Files:**
  - `reflect.py`;
  - `config/prompts/mind_reflect.md` and `mind_label.md` (`meta: true`);
  - their schemas in `config/data/schemas/tasks/`;
  - `config/data/tasks.yaml` (`mind_reflect`, budget `mind.reflections_per_day` 20; `mind_label`, budget `mind.labels_per_day` 10; profile `memory_text`).
- **Interfaces:**
  - `bridges(mind, voice) -> list[str]`, with no model: a working-set entrant that links two clusters with no edge between them, or is highly active with little history, becomes an `idea` node (`open`).
  - `want_reflection(mind) -> bool` fires on an importance sum, a full queue, or idle.
  - `accept_reflection(body)`: at most 3 concept or idea nodes plus edges (`supports`, `contradicts`, `derived_from`, `about`) as `hypothesis`, `created_by=model`. Each must cite existing ids; an unknown id rejects the whole result, which is counted (`mind.rejected_citations`).
  - `labels(state_db)`: label propagation over memory clusters (no model), then one `mind_label` task per new or changed cluster, written as a `concept` node.
- **Invariants:** rules `bridge`, `reflect`, `label` (fake outputs, including unknown ids).
- **Tests:** `test_bridge_idea_without_model`, `test_reflect_rejects_unknown_citations`, `test_reflect_writes_hypotheses_only`, `test_labels_one_call_per_changed_cluster`, `test_reflection_budget_and_pause`, `test_inv_6_no_dangling_references` (with reflect).
- **Commit:** `feat(knowledge): bridge ideas, reflection and concept labels`

**T8 Hypothesis testing.**
- **Files:** `hypotest.py`.
- **Interfaces:**
  - `plan(h) -> dict`: a read-only check, either a `facts(pattern)` query on the hypothesis's key or collector `changes` within `memory.effect_window`. A check that would act on the machine is filed as a Decision (an action), never run.
  - `test(h, mind)`: a trusted match calls `grammar.confirm`; a trusted conflict marks the hypothesis `contradicted` with `valid_to = now` (I14); no evidence leaves it unchanged.
- **Invariants:** rule `test_hypothesis` (evidence drawn from every source).
- **Tests:** `test_hypothesis_confirmed_by_collector_only`, `test_acting_check_becomes_decision`, `test_inv_4_confirmation_needs_independent_evidence` (with the rule), `test_inv_14`.
- **Commit:** `feat(knowledge): hypothesis testing against trusted evidence`

**T9 Self-modification: scope, versions, checkpoints, freeze (I21).**
- **Files:** `selfmod.py`; `lucy/settings.py`, where `set_prompt` and `set_value` gain `by="selfmod"`, accepted only for `selfmod.SCOPE`; `security.json` (new list `knowledge.selfmod`).
- **Interfaces:**
  - `SCOPE = {"prompts": ("memory_propose", "memory_coalesce", "memory_fragment", "file_summary", "mind_reflect", "mind_label"), "tunables": {key: (lo, hi)}}`. The tunables are only `memory.*` and `mind.*` thresholds and weights. An import-time assert makes `SCOPE` disjoint from `DENIED`, the guard, `ALLOWED` and the `selfmod.*` keys themselves.
  - `apply(name, value, evidence) -> int`: one change, moving at most `selfmod.max_step` of the range; written as a version of kind `selfmod:<name>`, a `selfmod.promoted` event, and a decided action marked ✓.
  - `revert(name, version)`; `checkpoint(label=None)` (automatic every `selfmod.checkpoint_every` promotions); `restore(checkpoint)` (all of them, in one transaction); `freeze()` (`selfmod.enabled` false). `selfmod.enabled` defaults to on.
- **Invariants:** rule `selfmod` (random in- and out-of-range steps, then revert or restore).
- **Tests:** `test_scope_excludes_security_lists`, `test_selfmod_refuses_out_of_scope_and_out_of_range`, `test_checkpoint_restore_all`, `test_freeze_stops_promotion`, `test_inv_20_parameters_within_schema` (with selfmod), **`test_inv_21_selfmod_versioned_and_revertible`**. I21 states that every self-applied Θ change has a version, and `revert` restores the exact prior value.
- **Commit:** `feat(knowledge): guarded self-modification: scope, versions, checkpoints (I21)`

**T10 Self-modification: measures, probes, trial, rollback.**
- **Files:**
  - `trial.py`;
  - `plane/tasks.py` (a run picks the candidate variant on `selfmod.trial_share` of runs, by a stable hash, and records which variant ran);
  - `config/prompts/selfmod_propose.md` (`meta: true`) and its schema;
  - `tasks.yaml` (`selfmod_propose`, budget 2/day).
- **Interfaces:**
  - `measures(since) -> dict`: recall p50 and p95, working-set and anticipation hit rates, near-duplicate and singleton share, tokens per memory, schema-valid rate, rejected-citation rate, reuse, owner corrections.
  - `probes()`: a small held-out set, about 20 recall and summary probes sampled across kinds and all of history, refreshed at most every `selfmod.probe_refresh_days`.
  - `review()`: when drift passes `selfmod.review_threshold`, queues `selfmod_propose`, one prompt or one tunable at a time.
  - `decide(trial)` promotes, through `selfmod.apply`, only when all of these hold: ≥ `trial_min` runs, ≥ `trial_days` (3), several task kinds, probes better by `selfmod.margin`, no guard measure worse, the cooldown and `max_per_week` respected. Otherwise the candidate is discarded with its numbers.
  - `watch()`: during `watch_runs`, a drop past `rollback_margin` (smaller than `margin`) calls `revert` (↺, with the evidence).
- **Invariants:** rules `trial` and `watch`.
- **Tests:** `test_trial_rejects_probe_regression`, `test_nothing_promoted_before_trial_days`, `test_cooldown_and_weekly_cap`, `test_auto_rollback_on_drift`, `test_trial_share_routes_variant`, `test_inv_21` (with rollback).
- **Commit:** `feat(knowledge): self-modification trials with probes and rollback`

**T11 Wiring.**
- **Files:** `librarian.py`, `dream.py`, `monologue.py`.
- **Interfaces:**
  - `dream.STEPS` gains `labels`, `reflect`, `norms`, `test_hypotheses` and `selfmod_review`, after `coalesce` and `fragment`, each one step or one task.
  - The mind loop calls `anticipate` between turns, `bridges` on working-set change, and `snapshot` on `NOTABLE`.
  - `context()` gains an "Anticipated" section, inside the budget and fenced.
  - The prompt hook calls `mark_used`.
- **Tests:** `test_dream_order_with_4b_steps`, `test_new_steps_wake_between`, `test_context_includes_anticipated_within_budget`, `test_paused_no_4b_model_calls`.
- **Commit:** `feat(knowledge): wire the 4b steps into dreaming, the mind loop and context`

**T12 The Mind window and the Control surfaces.**
- **Files:** `ui/control.py`, `cli.py`, `entry.json`, `tests/ui/test_control.py`.
- **Interfaces:**
  - **The Mind window** is leaf `--watch` on the existing `views/mind.md` and `views/thoughts.md`, opened from the Mind row (Enter) and by `--mind window`. Nothing new is drawn.
  - The Mind row adds: ideas open, reflections and labels today against their caps, the anticipation hit rate, and the count of norms.
  - A new **Self-modification** row shows: enabled or frozen, the trial in progress with its numbers, and the last promotion or rollback. Its keys: `o` freeze, Enter versions with their diffs, `r` revert, `c` restore a checkpoint. Each asks for a `⚠` confirmation.
  - CLI: `--selfmod status|versions [NAME]|revert NAME V|checkpoint [LABEL]|restore LABEL|freeze|unfreeze`.
- **Tests:** `test_mind_window_opens_leaf_views`, `test_selfmod_row_and_keys_confirm`, `test_cli_selfmod_commands`.
- **Commit:** `feat(control): the Mind window and the self-modification row`

**T13 Verify and record.**
- Run the full suite and quote its summary line.
- Do a live check in a scratch layout: anticipation and jumps visible in `--thoughts`; a reflection shown; a forced trial rejected on the probes; a revert and a restore.
- Update `CLAUDE.md`, `config/README.md`, the runbook recipes ("Self-modification: see, revert, freeze"), `12_Nomenclature.md` and `23_Direction_Decisions.md` (one line: Stage 4b delivered).
- **Commit:** `docs: Stage 4b delivered`

## Open questions for a ruling

1. **Self-modification numbers 33 §13.3 leaves "not yet set":** `max_step` (proposal: 10% of the range), `margin` (4%), `rollback_margin` (2%), `review_threshold` (10% drift).
2. **Scope prompt names:** design 26 §4.14 names `memory_consolidate` and `episode_digest`. The built prompts are `memory_coalesce` and `memory_fragment`, and `episode_digest` doesn't exist. The plan uses the built names, plus `mind_reflect` and `mind_label`.
3. **The self-modification write path:** the scoped `memory.*` and `mind.*` keys are draft-only today. T9 adds a code exemption, `by="selfmod"`, for exactly `SCOPE`. This is a security change for the owner.
4. **The Ollama switch:** design 26 §4.10 makes the re-embed a `model` Decision, while the brief calls it a "config switch". The plan keeps the Decision.
5. **A refuted hypothesis** becomes `contradicted` with `valid_to` (proposal), not `retired`.
