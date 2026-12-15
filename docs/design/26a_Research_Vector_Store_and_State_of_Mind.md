# 26a · Research: vector store, RAG and the state of mind

*Dec 13 2026. Input to design 26 (knowledge library). Two research passes run for the design partner: the vector engine and the state-of-mind network. Figures marked [measured] were taken on this M4 Pro with numpy and sqlite3 on synthetic data in scratch files, deleted afterwards. Nothing was installed. Other figures come from the sources listed.*

> **Superseded in part by 51 (Dec 14).** This is research input, kept as written. The adopted mind design is doc 51 (with its research in `research/51a` and `51b`): one recall over raw items, two numbers (accessibility and confidence) in place of strength, associations learned from prediction in place of co-occurrence windows, a wake packet in place of an always-in-front working set, forecasts in place of anticipation, and the owner's forget erasing vectors too (a kept vector is not erasure).

## 1. Vector engine

### Measured on this machine (384-d float32, top-50)

| Operation | 50k | 200k | 1M |
|---|---|---|---|
| numpy brute force (`X@q` + argpartition), p50 / p95 | 0.43 / 0.73 ms | 2.2 / 2.6 ms | 9.7 / 13.5 ms |
| Matrix memory | 73 MB | 293 MB | 1.47 GB |
| Cold load of the vectors from SQLite BLOBs | — | 154 ms | ~0.8 s |
| FTS5 bm25 top-50, 200k docs | — | p50 7.7 ms, p95 84 ms (tail from ORs of common terms) | — |

At the projected 30k–150k chunks, exact brute-force search answers in under 3 ms. An approximate index (HNSW) would buy almost nothing and would add memory, build time, harder deletes and crash-consistency problems.

### Engines compared

| Engine | Weight | Query at 50k / 200k | Writes / deletes | Crash safety | One writer, several readers | Verdict |
|---|---|---|---|---|---|---|
| **numpy over SQLite BLOBs** | numpy only (already needed by onnxruntime) | 0.4 / 2.2 ms [measured] | SQLite rows | SQLite WAL | yes | **primary** |
| sqlite-vec 0.1.9 | 0.2 MB, no deps | ~40–70 ms f32 at 100k; ~2 ms with binary quantisation | real DELETE | SQLite WAL | yes | drop-in alternative; pre-1.0 |
| usearch 2.26 | 0.5–2.4 MB | sub-ms (HNSW) | add/remove | own file | mmap snapshot | for 1–2M+ vectors, as a rebuildable cache |
| FAISS | 6–20 MB | flat ≈ numpy | IVF/HNSW deletes awkward | own file | manual | not needed |
| hnswlib | source only, no wheels, last release 2023 | sub-ms | mark-only delete | not crash-safe | no | avoid |
| LanceDB | >200 MB of wheels, ~60 deps | p95 ~22 ms | versioned, needs compaction | versioned | yes | avoid: too heavy |
| Chroma | 22 MB + 31 deps | ms | ok | own segments | multi-process writes unsafe | avoid |
| DuckDB VSS | 18–25 MB | fast | mark-only | HNSW persistence experimental | single writer | avoid |
| Qdrant server | separate daemon | ms (HNSW) | excellent | own WAL | yes, over HTTP | worth it only at tens of millions of vectors, several writers or machines, or sparse+dense search |

### Retrieval (the RAG)

- **Hybrid:** vector top-50 plus FTS5 bm25 top-50 from the same SQLite file. Structured filters (kind, source, host, date, archived) are a SQL `WHERE`, which becomes a mask on the scores.
- **Fusion:** reciprocal rank fusion, `Σ 1/(60 + rank)` (Cormack et al. 2009). It needs no tuning, whereas cosine and bm25 scores sit on different scales.
- **FTS5:** `porter unicode61` tokenizer, with columns for title, path and body. It catches the exact flags, file names and error strings that MiniLM blurs. Cap OR terms, drop stop words, and apply a LIMIT, to bound the tail.
- **Rerank:** a small cross-encoder (ms-marco-MiniLM-L-6) costs ~45–80 ms for 30–50 pairs. Use it opt-in, for interactive planning and Lazy's ASK only.
- **Recency and decay:** `final = rrf + w_r·exp(-Δt·ln2/half_life) + w_i·importance`, computed over the ~100 fused candidates (microseconds). Half-life is set per kind. Retrieval bumps `last_access` (reinforcement). The machine baseline is exempt: it is versioned, not decayed.

### Embedding and indexing

- **MiniLM-L6 on onnxruntime CPU:** ~500–1,000 chunks/s on all cores, or ~150–350/s throttled at nice 10 (estimate). 100k chunks take ~2–4 min at full speed, ~5–12 min throttled. A query embeds in ~3–8 ms warm; keep one session resident in the worker.
- **CoreML:** no gain is expected with variable lengths. Benchmark once before enabling it; CPU is the default.
- **Ollama switch** (768/1024-d): still under 10 ms brute force at 200k. Store the model and dimension per row, and re-embed on a switch. Never mix models.
- **Incremental indexing:** chunks are keyed by `sha256(normalised text)` and model. Check mtime and size first, re-chunk only what changed, embed only new hashes, and delete orphans. Manuals are rebuilt per package version.
- **File map:** the 0.5–2M file records are **not embedded**. They stay in SQL and FTS5 (path tokens, type, size, mtime). Only directory and project summaries, and frequently used files, are embedded.

### Expected end-to-end latency, warm, 150k vectors

- **Default:** ~10–20 ms p50, ~30–40 ms p95. That covers embedding the query, vector search, FTS5, filters, fusion and decay.
- **With rerank:** ~50–70 ms p50, ~100 ms p95.

## 2. State of mind

### What was compared

| Approach | Update cost | What LucyTop takes from it |
|---|---|---|
| Zep / Graphiti (temporal knowledge graph) | ~6–10 LLM calls per episode; Neo4j/FalkorDB | the **two-time-axes edge model** (valid_from/valid_to, never delete) |
| Mem0 graph | ≥1 LLM call per message; ~2% gain | nothing |
| Letta / MemGPT, sleep-time compute | budgeted background LLM | a **small working set in context**, and an **idle consolidation pass** |
| GraphRAG | ~10k tokens per document, rebuilds communities | unsuitable for continuous updates |
| LightRAG | ~1 LLM call per chunk, incremental | only for rare, high-value text |
| HippoRAG 2 | LLM once per passage; query = PageRank | **retrieval by personalised PageRank / spreading activation** |
| A-MEM (Zettelkasten) | ≥1 LLM call per note | a model for ideas and insights only |
| Generative Agents | a few LLM calls per reflection | **the importance threshold that triggers reflection** |
| Spreading activation / Hebbian links | **no LLM** | **the continuous core** |

**Storage:** SQLite node and edge tables, with 1–3 hop queries taking milliseconds at 10k–500k nodes (~50–100 MB, estimate). NetworkX only for a nightly pass. Kuzu was archived in Oct 2025, and Neo4j/FalkorDB are servers, so neither is wanted.

**Shared-memory failure modes** between agents are contamination, drift, echo and poisoning. The fixes are provenance, a timeline and scoping.

### Recommended minimal structure

- **One graph, its own file (`mind.sqlite3`), with its own cap.** Each agent (Lucy, Luke) has its own **activation** over it. The top ~40 most active nodes are that agent's working memory: its state of mind at that moment.
- **Nodes:**
  - `entity`: process, port, service, container, file, setting, job, host; built from the collector's identity keys;
  - `episode`: a change batch, a journal entry, a request, an agent turn;
  - `memory`: linked by id from the vector store, not copied;
  - `concept`;
  - `idea`: open, confirmed or dismissed.
- **Edges:** `(src, dst, kind, weight, source, confidence, valid_from, valid_to, created_by)`.

  | Edge kinds | Where they come from |
  |---|---|
  | `runs`, `listens_on`, `serves`, `reads` | the collector; exact |
  | `co_occurs` | same episode or time window; Hebbian strengthening |
  | `similar` | vector kNN |
  | `mentions` | rule-extracted |
  | `supports`, `contradicts`, `derived_from`, `about` | LLM only, for concepts and ideas, with provenance |

- **Activation:**
  - inputs inject activation;
  - spreading is bounded (2 hops, top 20 neighbours, a threshold);
  - decay is computed lazily (~30 min for working memory, days for edges);
  - high-fan-out hub nodes are normalised away (stoplist in config).
- **New ideas without a model:** when the working set changes, an entrant that **bridges two previously unconnected clusters** becomes an `idea` candidate.
- **Without model calls, continuously, on a pool:**
  - ingest changes, the journal and turns;
  - rule links, kNN links, co-occurrence;
  - activation ticks (<50 ms);
  - bridge scoring;
  - pruning under the cap.
- **Budgeted reflection (gateway, task runner):**
  - **Triggers:** an importance sum, a full idea queue, or idle.
  - **Input:** the top-K subgraph, ~2–3k tokens.
  - **Output:** at most 3 concepts or ideas, and **every edge must cite existing node ids**; otherwise it is rejected.
  - **Nightly consolidation:** label propagation (no model), plus one model call per new or changed cluster to name it.
  - **Cap:** ~20–30 calls a day. These outputs are records; anything actionable becomes a Decision.
- **Lucy and Luke:**
  - **Seeding:** each agent's working set is seeded from its own inputs (Lucy: collector, execution, F4; Luke: journal, plans, the owner's questions).
  - **Reading:** each sees its working set in its prompt (~500–1,000 tokens). A `mind(query)` tool runs personalised PageRank from the query's seeds.
  - **Sharing:** a `mind.share` bus message carries **pointers, not prose**. It is injected at reduced gain (~0.3) and tagged with the sender.
  - **Anti-echo:** an idea is confirmed only by independent evidence (the collector or the owner), never because the other agent cited it.
- **Measures of success:**
  - **Working-set recall:** how often the entities relevant to the next request were already active.
  - **Quality and spend:** precision of the owner's sample of model-made links; the rejection rate for uncited ids; growth under the cap; calls per day; tick p95 < 100 ms; zero UI stalls.

### Sources

Zep https://arxiv.org/abs/2501.13956 · Mem0 https://arxiv.org/abs/2504.19413 · HippoRAG 2 https://arxiv.org/abs/2502.14802 · LightRAG https://arxiv.org/abs/2410.05779 · GraphRAG https://arxiv.org/abs/2404.16130 · A-MEM https://arxiv.org/abs/2502.12110 · Generative Agents https://arxiv.org/abs/2304.03442 · Sleep-time compute https://arxiv.org/abs/2504.13171 · SYNAPSE https://arxiv.org/abs/2601.02744 · Kuzu archived https://www.theregister.com/2025/10/14/kuzudb_abandoned/ · Terrarium https://arxiv.org/abs/2510.14312 · RRF https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf · sqlite-vec https://github.com/asg017/sqlite-vec/releases · usearch https://pypi.org/project/usearch/ · DuckDB VSS https://duckdb.org/docs/current/core_extensions/vss · Qdrant cross-encoders on M4 https://qdrant.tech/blog/oxidizing-cross-encoders/ · ONNX CoreML EP https://onnxruntime.ai/docs/execution-providers/CoreML-ExecutionProvider.html

**Caveats:**
- The Graphiti call counts and the GraphRAG costs come from third-party pages.
- The MiniLM throughput, the graph storage sizes and the NetworkX memory figures are estimates.
- A 5-minute benchmark with the real ONNX model would pin down the throughput.
