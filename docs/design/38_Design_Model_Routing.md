# 38 · Design: the right model for the right task (embedding spaces and LLM model routing)

*Dec 14 2026. Status: **accepted**; the three rulings are answered (§6, recorded in 23). Builds on 23 ("Embedder", "Beta scope widened"), design 26 §4.10, plan 29, plan 35 (T2 rerank, T3 Ollama switch) and the measurements in `37_Performance_Estimates.md` §3.6. Where this conflicts with 23, 23 wins.*

## 1. Problem

The measurements in 37 §3.6 were taken on this M4 Pro with the real pinned models. They show that no single embedder fits every task:

| Measure (chunks/s unless noted) | MiniLM-L6 ONNX CPU, 2 threads | ollama all-minilm (GPU) | ollama nomic-embed-text (GPU, 768-d) |
|---|---|---|---|
| 64 tokens | 597 | 291 | 138 |
| 256 tokens | 119 | 49 | 64 |
| 512 tokens | 47 | refused | 34 |
| 1024 tokens | impossible (512 positions) | refused | 16 |
| Query latency p50 | 3–4 ms | 36 ms | 11 ms |

- **MiniLM on the CPU** is the fastest at every length it supports, and its query latency fits `recall_wait` (0.3 s). It can't read past 512 tokens.
- **nomic-embed-text** reads up to 8k tokens and is the better retrieval model for long reference text. It is slower, needs the GPU, and doubles the vector memory.
- **Vectors from different models can't be mixed.** Even ollama's all-minilm, with the same weights as the ONNX model, gives cosine 0.997 on average but 0.945 at the minimum.

On the LLM side, the token model in 37 §2 shows `log_summary` making up 62–83% of background calls on the default model, where a smaller model would do.

## 2. Principle

- Each kind of content lives in **one space**: one index whose model is fixed.
- Recall searches the spaces the request's kinds need and fuses their result lists by **rank** (RRF, already in `recall.search`). Rank fusion needs no score calibration across models.
- "Never mix models" (26 §4.10) then holds per space.
- Each LLM task names the smallest model that does it well. Profiles already allow this.

## 3. Embedding spaces

| Space | Model and runtime | `max_tokens` | Default kinds | State |
|---|---|---|---|---|
| `fast` | MiniLM-L6 ONNX, CPU, `threads` 2, 384-d | 256 | memory, episode, journal, change, statement and mind node, file_summary, project, settings, lucytop_doc, manual, man | always on (today's engine) |
| `long` | nomic-embed-text through ollama, GPU, 768-d | 1024 | manual and man **once enabled**, and doc chunks over ~300 tokens | **off**; enabling it is a Decision |
| none | — | — | the file map (paths) | FTS5 only, as today |

### 3.1 Routing

- `route(kind) -> space` lives in code (`knowledge/spaces.py`). The kind→space map lives in config. The set of spaces and their runtimes are fixed in code, and a config entry can only pick among them.
- A text longer than its space's `max_tokens` is chunked at the space's `chunk_tokens`. Kinds with short texts get their own cut (`knowledge.truncate`: statement 64, change 64).
- **Memories stay in one space for good.** Clustering, novelty, merging and fragmenting compare memories with each other, so they need one model. Moving memories to another space means re-embedding every memory, which is a Decision.

### 3.2 Recall across spaces

1. The request's kinds pick the spaces. With no kinds, recall searches every enabled space.
2. The query is embedded once per space, **in parallel**: `fast` in the librarian (~4 ms), `long` over loopback (~11 ms warm).
3. Each space returns its top `recall_candidates` (50), with the same masks and filters.
4. RRF fuses every space's list with the FTS5 list, then applies the recency and importance boost as today.
5. **Bounded per space:** a space whose query embedding doesn't answer within `knowledge.spaces.<s>.query_wait` (for example because ollama's model isn't loaded) is skipped, and `why` gains `+<space> skipped`. `fast` and the keyword search still answer. The librarian-side deadline (37 R2) applies to the whole search.

### 3.3 Thresholds per space

`memory.novel_similarity` 0.75, `join` 0.80, `merge_similarity` 0.85, `fragment_split` 0.6, `mind.similar` 0.75 and the 4b `mind.jump_similar` are calibrated to MiniLM's cosine distribution.
- They move under `memory.thresholds.<space>` and `mind.thresholds.<space>`.
- Cosines are never compared across spaces.
- Enabling `long` needs its thresholds set first. The 4b probes can propose values, as drafts.

### 3.4 When and where embedding runs

| Moment | Work | Policy |
|---|---|---|
| A query | one text per space | `fast` on the CPU, always loaded. Never a GPU-only path inside `recall_wait`. |
| While the owner works | new memories, journal entries, changes, statements | `fast`, `batch_awake` ≤ 8, so the librarian's lock is held for ≤ ~70 ms (37 R12) |
| While idle (the dreaming gate: `dream.idle_minutes`, `cpu_max`, `on_battery`) | the first index, re-index, the whole `long` space | `batch_idle` 32. `long` runs only when the GPU is free (no LLM loaded, or free memory ≥ `models.free_mb_min`, plan 34). |
| Rerank (plan 35 T2) | — | Cosine of the query against the hits' **stored** vectors in their own space (microseconds). No re-embed. |

**Sort by length.** Texts are sorted by token count before batching, so a batch isn't padded to one long outlier. The expected gain on mixed memories is 1.5–2× (an estimate; to be measured in the plan).

### 3.5 Switching a kind's space

- A switch is a **re-embed of that kind only**. It opens a `model` Decision (26 §4.10, plan 35 T3), because it spends time and compute.
- The new vectors are built beside the old ones, keyed `(chunk, model)`, and the swap happens when the set is complete (plan 35 T3, generalised to one space).
- Clusters are recomputed for memories only (I19).
- Self-modification can never move a kind or change a space's model: models and providers stay outside `selfmod.SCOPE`.

### 3.6 Costs of the `long` space (37 §4)

| Cost | Amount |
|---|---|
| GPU memory, model pinned with `keep_alive: -1` | ~0.3 GB |
| Vector memory per chunk | 3 KB, against 1.5 KB at 384-d |
| A second snapshot file | 37 R3 applies to it as well |
| Competes with a loaded LLM | GPU time and unified memory |

### 3.7 Candidate model for `long`: Qwen3-Embedding-0.6B (measured, 37 §3.6)

| | nomic-embed-text | Qwen3-Embedding-0.6B |
|---|---|---|
| Parameters, dims, context | 137M, 768, 8k | 596M (Q8_0), 1024, 32k |
| Chunks/s at 256 / 1024 / 2048 tokens | 64 / 16 / — | 18.6 / 4.5 / 2.0 |
| Query p50 | 11 ms | 47 ms (with its instruction prefix) |
| 100k chunks of 1024 tokens | ~1.7 h | ~6 h, idle-only |
| GPU memory pinned | ~0.3 GB | ~0.7 GB |
| Vector memory per chunk | 3 KB | 4 KB |

- Qwen is the stronger retriever by its published benchmarks; retrieval quality on LucyTop's own content is **not measured** yet.
- It costs ~3.6× the GPU time of nomic, and its query latency (47 ms) still fits `query_wait` only if raised to ≥ 0.08 s.
- It needs a **query template** per model (`Instruct: …\nQuery: `; documents go in plain), so `knowledge.spaces.<s>.query_prefix` joins the config.
- Cutting it to 512-d changes 17% of the top-10 (37 §3.6), so it would be stored at 1024-d unless a quality probe shows otherwise.
- **Proposal:** ship `long` with nomic (cheaper, fast enough), and treat Qwen as a measured upgrade the owner can switch to with a `model` Decision (a re-embed of the `long` kinds only, 3.5). The 4b recall probes can compare the two on the owner's own questions before the switch.

## 4. LLM model per task (Claude only in the beta)

| Profile | Need | Proposed model | Today |
|---|---|---|---|
| `lazy_classify` | speed, one word | haiku | haiku |
| `log_summary` | cheap, ≤ 200/day, short JSON | **haiku** | default |
| `memory_text` (file_summary, memory_propose, memory_fragment, mind_label) | faithful short text | **sonnet**, local fallback kept (`fallbacks: [ollama]`, never metered) | default |
| `memory_coalesce`, `mind_reflect`, `selfmod_propose` | judgment; hard to undo once approved | default (strongest) | default |
| `optimize` (SAGE) | 540k-token input | default; budget 2/day (37 §5) | default |
| `lazy_answer`, Lucy, Luke | interactive quality | default | default |

- These are owner edits through Settings `=` (`llm.profiles.<name>.model`). They need no code.
- Today `memory_coalesce` and `memory_fragment` share the `memory_text` profile. The plan splits out a `memory_judge` profile (default model) for coalesce, reflect and selfmod, so each tier can be set on its own.
- Each change is verified with the usage columns proposed in 37 §2.7, and quality is checked by the 4b probes where they apply.

## 5. Config sketch

```yaml
knowledge:
  spaces:
    fast: {embedder: minilm, max_tokens: 256, chunk_tokens: 256, threads: 2, batch_awake: 8, batch_idle: 32, query_wait: 0.05}
    long: {embedder: ollama, model: nomic-embed-text, max_tokens: 1024, chunk_tokens: 1024, enabled: false, idle_only: true,
           keep_alive: -1, query_wait: 0.05}
  route: {memory: fast, episode: fast, journal: fast, change: fast, statement: fast, file_summary: fast, project: fast,
          settings: fast, lucytop_doc: fast, manual: fast, man: fast}
  truncate: {statement: 64, change: 64}
  sort_by_length: true
memory:
  thresholds: {fast: {novel_similarity: 0.75, novel: 0.72, join: 0.80, merge_similarity: 0.85, fragment_split: 0.6}}
mind:
  thresholds: {fast: {similar: 0.75}}
```

Every key also goes in `config/schema.yaml` and `config/README.md` (23 "Everything a config option"). The set of spaces, their runtimes and the never-mix rule stay in code.

## 6. Rulings (answered, owner, Dec 14 2026; recorded in 23, "design 38 rulings")

1. **A second space: yes.** `long` sits beside MiniLM's `fast`, off by default, enabled by a Decision, idle-only and GPU-gated; memories stay in `fast` for good. This widens 23's "Ollama as a switch".
2. **Model for `long`: nomic-embed-text.** Qwen3-Embedding-0.6B (§3.7) comes later only through a `model` Decision (a re-embed of the `long` kinds), once the 4b recall probes have compared the two on the owner's questions.
3. **LLM tiers: yes.** `log_summary` → haiku, `memory_text` → sonnet (local fallback, never metered), and a new `memory_judge` profile on the default model for coalesce, reflect and selfmod; all Settings edits.

## 7. Plan items (into plan 35, Track K; no new dependency or download beyond the 4b Ollama switch)

| # | Item | Files | Tests |
|---|---|---|---|
| K-a | Sort by length; per-kind truncation; `batch_awake` / `batch_idle` | `embed.py`, `librarian.py` | `test_batches_sorted_by_length`, `test_awake_batch_bounds_lock` |
| K-b | Rerank on stored vectors (replaces T2's re-embed) | `recall.py` | `test_rerank_uses_stored_vectors_within_wait` |
| K-c | Thresholds per space (`fast` only at first; values unchanged) | `memory.py`, `mind.py`, config | `test_thresholds_read_per_space`, invariants unchanged |
| K-d | Spaces and `route()`; multi-space recall with a skip per space; T3's switch per kind | `knowledge/spaces.py`, `recall.py`, `embed.py`, `engine.py` (one engine per space) | `test_route_by_kind`, `test_recall_fuses_spaces_by_rank`, `test_space_skipped_past_query_wait`, `test_switch_kind_reembeds_only_that_kind`, `test_inv_19` with two spaces |
| K-e | `long` space through ollama (idle only, GPU-free gate) | `embed.py`, `llm/adapters/http.py` | `test_long_space_idle_only`, `test_long_space_waits_for_gpu_free` (fake server) |
| K-f | `memory_judge` profile | `config/lucytop.yaml`, `tasks.yaml` | `test_profiles_split_by_task` |

K-a, K-b and K-c are safe in any case and should go first. With the rulings answered, K-d, K-e and K-f follow them in Track K.

**Measure afterwards** (37 §7 additions):
- embed chunks/s on mixed lengths before and after K-a (target ≥ 1.5×);
- recall p95 with two spaces (target ≤ 150 ms at 200k);
- the `long` space's share of recall hits used in turns (`mark_used`, 4b).
