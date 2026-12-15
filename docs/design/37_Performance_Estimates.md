# 37 · Performance estimates at the beta: tokens, speed, resources

*Dec 14 2026. A separate analysis for engineers. It covers LucyTop's **runtime** cost at the beta, as 23 "Beta scope widened" defines it: plans 19, 20 and 29, design 32 and 33's invariants, design 28 (plan 36), model servers and GPU (plan 34), and Stage 4b (plan 35). It changes no design. Recommendations are marked **Rec.** and are proposals only; nothing here is a decision.*

**Labels.** Every number is either **measured** (M) or **estimated** (E).
- **M** numbers were taken on this machine: Apple M4 Pro, 14 cores, 48 GB unified memory, Python 3.13.18, numpy 2.3.0, SQLite 3.55.0. They came from synthetic data in a scratch folder (`/private/tmp/lucytop-perf/`). They ran the beta code itself (a copy of `feature/p29-beta` at `04fc3c6`, with a scratch `HOME`) wherever it was a pure function or a module that could be pointed at a scratch database.
- **E** numbers come from the formulas and assumptions in the tables, or from measured stage-1 figures in design 08.

No live service, tmux session, data folder or Claude call was touched. The method is in §8.

> **Superseded in part by 51 / 23 (Dec 14):** the numbers here measure the beta as built. Doc 51 changes what they describe: the nine fixed context slots give way to the wake packet plus tools; anticipation becomes forecasts (51 mechanism 13); strength and maturity become accessibility and confidence; the self-tuning count limits (`max_per_week`, the per-day counts, `cooldown_days`) are 0, so self-tuning is continuous and paced by evidence. The measurements stay valid for the code they measured; re-measure as 51 lands (51 §6: it must cost no more model calls than before).

**Sources.** Where sources conflict, the newer one wins: 23 over the others, and a plan's "Execution corrections" over its task bodies.
- Config: `config/lucytop.yaml` and `config/data/*.yaml` on `main` (`37df6c3`) and on the beta branch `feature/p29-beta` (`04fc3c6`).
- Code: `src/lucytop/` on the same branch.
- Plans 34, 35 and 36 have no code yet, so their figures are E, and every key they name without a value is listed as **not set**.

---

## 1. Summary

| Area | Headline | Label |
|---|---|---|
| Tokens, normal day | ~4.0 M input (uncached + cache writes), ~33 M cache reads, ~0.41 M output. Lucy and Luke are 74% of input and 99.5% of cache reads. Background tasks are ~0.8 M in and ~0.19 M out. | E |
| Tokens, idle day | ~0.68 M in, ~0.15 M out, **all background**. 76% of it is `log_summary`, which hits its 200/day budget even with nobody at the machine. | E |
| Prompt caching | It cuts Lucy's input-equivalent cost about **5×** on a normal day (31 M → ~6 M input-units). Stateless calls gain little: their prompts are small and their payloads change. | E |
| Metered vs subscription | In the beta, every call goes to `claude` through the owner's login, so **the subscription pays for all of it**. A call is metered only when an API key is set in the CLI's environment (`billing()`). `memory_text` falls back to local ollama, which is never metered. | from code |
| Recall at 10k / 50k / 200k | Hybrid search p50 is **6 / 11 / 46 ms** for content-word queries. FTS5 queries containing common words take **24 / 102 / 444 ms**, and the vector leg takes **0.1 / 0.5 / 3.1 ms**. | M |
| Recall at 1M | Hybrid p50/p95 is **146/287 ms** for content queries and **2.2/3.2 s** with common words. The vector leg is 21 ms, the matrix 1.46 GB, and a 1M-chunk library (4.9 GB) is far over `knowledge.max_mb` 2048. | M |
| Mind tick | p50/p95 of **44/60 ms at 10k nodes** and **60/78 ms at 100k nodes** (two voices, 50 inputs each, 2 hops). This is under 26a's 100 ms target. | M |
| Turn context (working-memory part) | **42 ms at 10k nodes; 293 ms p50 / 347 ms p95 at 100k** with hub nodes. This is under `hook_wait` (1.0 s), but hubs dominate the cost. | M |
| Embedding | The real MiniLM ONNX on CPU, 2 threads: **119 chunks/s at 256 tokens**, 47 at 512, a 4 ms query; it can't take 1024 tokens. Ollama on the GPU is slower for MiniLM (49/s); nomic-embed-text does 64/s at 256 and 16/s at 1024; Qwen3-Embedding-0.6B does 18.6/s and 4.5/s, with a 47 ms query. Model choice per content kind: design 38 (accepted). | M |
| Chains | **0.28 ms per step**, including the journal writes. A 101-step run takes 28 ms, and evaluating one condition takes 27 µs. | M |
| CPU at rest | 7.2% of one core for the collector plus the dashboard at stage 1, measured. The beta adds a librarian estimated at ~1–3% at rest, and 200% while it is first indexing. | M + E |
| Disk caps | The configured caps add up to **4.9 GB**, but the display ceiling `store.data_max_mb` is **3 GB**, and the vector snapshot (`knowledge-vectors.npz`, N×1.5 KB) is under no cap at all. | from config |
| Top risks | (1) `log_summary` uses up its budget in ~100 min (design 38 moves it to haiku, which lowers its cost, not its call count). (2) The librarian's recall has no deadline, so a 200k library with common words returns nothing. (3) Every vector change rewrites the whole snapshot. (4) Rerank only just fits in `recall_wait`. (5) Hubs slow the context hook. (6) The mind tick rate has no bound. (7) Each turn's injected context accumulates in Lucy's transcript. | §6 |

---

## 2. Token usage

### 2.1 Conventions and formulas

- Tokens are estimated as $T = \lceil B/4 \rceil$ for $B$ bytes of English, masked text and JSON. This is the convention `summary.core_tokens` already uses ("characters / 4"). Dense JSON, paths and log lines tokenize worse, at about $B/3.5$, so read every input figure as ±15%.
- **Input** means uncached input plus cache writes. **Cache read** means prefix tokens served from the prompt cache. **Output** includes thinking.
- The Claude CLI's default model thinks adaptively. Assumption $\theta = 1$: thinking is as large as the visible output, so $\text{out} = 2\,o_\text{visible}$ (a multiplier of 2 in `tokens.py`).
- **Cache facts** (Anthropic prompt-caching documentation, as of Nov 2026):
  - the minimum cacheable prefix is 512 tokens on the current models;
  - the default TTL is 5 minutes, and a read refreshes it;
  - reads cost ≈0.1× base input (0.05× on Opus 5.5 and Sonnet 5.5);
  - writes cost 1.25× (5-minute TTL) or 2× (1-hour TTL).

  Claude Code decides where the breakpoints go. LucyTop never sets them.

**Stateless or task call** $c$, per day:

$$\text{in}_c = n_c\,(P_c + D_c),\qquad \text{cr}_c = n_c\,\rho_c\,P_c,\qquad \text{out}_c = 2\,n_c\,o_c$$

Here $n_c$ is the number of calls per day, $P_c$ the system prompt in tokens, $D_c$ the payload in tokens, $\rho_c$ the share of calls whose prompt is read from the cache, and $o_c$ the visible output. The gateway sends the prompt as `--system-prompt` (it replaces Claude Code's) and runs with `--tools ""`, so there is no tool-definition overhead (`llm/adapters/claude.py` `argv`).

**Interactive voice** $v$ (Lucy or Luke in Claude Code), per day, over $t_v$ turns of $k_v$ model requests each (one, plus one per tool call):

$$\text{cr}_v = t_v\Big[k_v\,(F_v + \bar H_v) + \tfrac{k_v-1}{2}\,g_v\Big],\qquad \text{in}_v = t_v\,\big[g_v + \kappa\,(F_v+\bar H_v)\big],\qquad \text{out}_v = t_v\,o_v$$

- $F_v$ is the fixed prefix: Claude Code's system prompt and tool definitions, the MCP tool schemas, and the LucyTop prompt plus runbook.
- $\bar H_v$ is the mean conversation history at the start of a turn.
- $g_v$ is the growth per turn: the prompt, the injected context, tool results and the assistant's output.
- $\kappa$ is the share of turns that start after a gap longer than the TTL, so the whole prefix is written again.

**Cache effect**, in input-equivalent units:

$$U = \text{in}_\text{uncached} + 1.25\,\text{in}_\text{write} + r\,\text{cr},\qquad r \in \{0.05, 0.1\}$$

Without caching, the same work costs $U_0 = \text{in} + \text{cr}$.

### 2.2 Parameters per role

| Role | Calls per day: idle / normal / heavy | $P+D$ in (tokens) | Cache read per call | Visible out | Source and basis |
|---|---|---|---|---|---|
| Lazy classify (`lazy_classify`, haiku) | 0 / 15 / 60 | 600 | 0: the 745 B prompt (`lazy_intent.md`) is under the 512-token minimum | 60 | Called only when `lazy_route.decide()` is unsure. Assumption: half of the requests. Cap `max_in_bytes` 262144, `max_out_bytes` 1024 (`llm.profiles.lazy_classify`). |
| Lazy answer (`lazy_answer`), per stage | 0 / 75 / 300 stages (0 / 30 / 120 requests × 2.5) | 3,500 | 660 (the 1,100-token `lazy_agent.md` prompt is read on ~1.5 of 2.5 stages; the stdin payload changes every stage) | 400 | Measured stage 1 (08 §baseline): input median 8,888 B, p90 16,029 B (≈2.2k / 4.0k tokens). Lazy checks per request: median 1, p90 2. The beta adds `summary.matched` (core ≤ 24,000 B plus ≤ 2 sections, `context_recipes.yaml` `lazy_answer.budget_bytes` 184000) and recall, so the assumption is 3.5k typical. Worst case per stage: `max_in_bytes` 589824 ≈ 147k tokens. Each stage is a new `claude -p` (`lazy/terminal.py` `generate()`), bounded by `limits.rounds` 4 and `checks_total` 8. |
| Log summary (`log_summary`) | **200 / 200 / 200** (budget-bound) | 2,600 (an 8 KB batch plus the 2.4 KB prompt) | 600 (the prompt; batches are ≥ 30 s apart, inside the TTL) | 250 | `log_summary.min_interval` 30 s; `batch_bytes` 16384; `tasks.yaml log_summary.budget.calls_per_day` 200. The Logs pane is part of the persistent layout, and macOS logs never stop, so it publishes around the clock: $86400/30 = 2880$ possible runs, capped at 200. |
| Optimizer (`optimize`) | 0 / 0 / 1 | ~50,000 (E) | 0 | 4,000 | On demand only. Budget 20/day (`tasks.yaml`). |
| Optimizer SAGE (`optimize_sage`) | 0 / 0 / 1 | **~540,000** (2.1 MB, from the `llm.profiles` comment) | 0 | 4,000 | Budget 20/day and `in_bytes_per_day` 100 MB, so up to ~25 M tokens/day are allowed. |
| File summaries (`file_summary`) | 5 / 10 / 50 (50 a day during the first-week backlog) | 9,000 (a batch of 8 files, ~33 KB per the `memory_text` recipe comment) | 0 (prompt 1,252 B < 512 tokens) | 1,500 | `knowledge.summary_threshold` 3.0, `summary_batch` 8; budget 50/day. |
| Memory propose (`memory_propose`) | 2 / 15 / 30 | 5,000 (novel items ≤ `memory.item_chars` 2,000 chars, plus `context_memories` 3) | 0 | 800 | Budget 30/day (`tasks.yaml`, p29). |
| Memory coalesce (`memory_coalesce`) | 10 / 5 / 2 (dreaming runs while idle) | 6,000 (≤ `dream.group_max` 50 members) | 0 | 600 | Budget 10/day; `dream.calls_per_hour` 20. |
| Memory fragment (`memory_fragment`) | 5 / 3 / 1 | 1,200 (≥ `fragment_min_chars` 400) | 0 | 700 | Budget 10/day. |
| Episode digests | — | — | — | — | **Not built.** Plan 35, open question 2: `episode_digest` does not exist. |
| Reflection (`mind_reflect`, 4b) | 10 / 20 / 20 | 2,500 (top-K subgraph; 26a: 2–3k) | 0 | 500 | `mind.reflections_per_day` 20 (plan 35 T7; not yet in config). |
| Concept labels (`mind_label`, 4b) | 5 / 10 / 10 | 1,500 | 0 | 60 | `mind.labels_per_day` 10 (plan 35 T7; not yet in config). |
| Selfmod propose (4b) | 1 / 2 / 2 | 5,000 | 0 | 1,500 | Budget 2/day (plan 35 T10). |
| Selfmod trials and probes (4b) | ~3 / 3 / 3 (amortised) | 2,000 | 0 | 300 | A trial routes `selfmod.trial_share` of existing runs to the candidate: no extra calls. The held-out summary probes do add calls. `trial_share`, `max_per_week` and `probe_refresh_days` are **not set**. |
| Chains | **0 model calls** | 0 | 0 | 0 | `llm/chains.py`: approved shortcuts run through `tools.dispatch` only. |
| **Lucy** (Claude Code, F4) | 0 / 40 / 150 turns | $F$ ≈ 38,000, $\bar H$ ≈ 60,000, $g$ ≈ 11,000, $k$ = 7 | Formula above | 3,000 per turn | See 2.3. |
| **Luke** (Claude Code, CC slot, plan 36) | 0 / 15 / 50 turns | $F$ ≈ 25,000 (no native tools), $\bar H$ ≈ 40,000, $g$ ≈ 6,000, $k$ = 4 | Formula above | 2,500 per turn | Plan 36 T5. Luke plans more and calls fewer tools. |

**Idle day:** the owner is away and nothing is typed. **Normal day:** a working day with Lucy and Lazy in use. **Heavy day:** long Lucy sessions, an optimizer run, and a re-index after install.

### 2.3 What one Lucy or Luke turn carries

| Part | Bytes | Tokens | Cached? | Basis |
|---|---|---|---|---|
| Claude Code's system prompt, native tools and settings | — | ~18,000 (E) | yes (prefix) | Not visible to LucyTop. Re-measure live (§7). |
| LucyTop MCP tool schemas (~50 catalog tools) | ~32 KB | ~8,000 (E) | yes | `llm/tools.py` has 50 `Tool(` entries; assume ~160 tokens per schema. |
| `lucytop_claude.md` plus the runbook | 10,667 + 36,178 B | ~11,700 (M bytes) | yes | `config/prompts/`, `config/lucy_runbook.md` (`claude.lucy.runbook_limits.book_kb` 64 allows up to ~16k tokens). |
| **Per-turn injected context** (working memory, focus, monologue, pending) | ≤ 6,144 | ≤ **1,536** | written once, then read on every later request | `mind.context_bytes` 6144; shares `context_pct_working` 40, `focus` 30, `monologue` 20, `pending` 10 (≈ 614 / 461 / 307 / 154 tokens); `focus_tail` 15, `monologue_tail` 12, `line_chars` 160. 4b adds "Anticipated" inside the same budget (plan 35 T11). |
| Tool results (median 6 calls per turn, 08 §baseline) | ~34 KB | ~8,400 (E) | written, then read | `claude.lucytop.result_lines` 300, `limits.read_pane_lines` 5000, `summary.changes_chars` 12000, `bus.mcp_chars` 12000, `knowledge.hit_chars` 600 × k 10. |
| The owner's prompt, plus the assistant's text and tool calls | — | ~1,100 | written | E |

**Hook context accumulates.** The context hook adds up to 1,536 tokens to the transcript on *every* turn. After 100 turns, 150k tokens of the transcript are old working-memory snapshots. They are read as cache on every later request until compaction. **Rec.** Inject only what changed since the previous turn. Alternatively, lower `mind.context_bytes` to 3072 for Lucy and measure what that does to answer quality (§6, R7).

### 2.4 Daily totals (E; tokens)

Computed with the parameters in 2.2 and 2.3 (`/private/tmp/lucytop-perf/tokens.py`, reproduced in §8).

| Scenario | Who | Input (uncached + writes) | Cache read | Output |
|---|---|---|---|---|
| **Idle** | log summary | 520,000 | 120,000 | 100,000 |
| | librarian and 4b tasks | 164,500 | 0 | 52,600 |
| | Lucy, Luke, Lazy | 0 | 0 | 0 |
| | **Total** | **684,500** | **120,000** | **152,600** |
| **Normal** | Lucy (40 turns) | 2,400,000 | 28,760,000 | 120,000 |
| | Luke (15 turns) | 577,500 | 4,035,000 | 37,500 |
| | Lazy (30 requests: 75 answer stages, 15 classify) | 271,500 | 49,500 | 60,900 |
| | log summary | 520,000 | 120,000 | 100,000 |
| | librarian and 4b tasks | 279,600 | 0 | 93,200 |
| | **Total** | **4,048,600** | **32,964,500** | **411,600** |
| **Heavy** | Lucy (150 turns) | 6,060,000 | 107,850,000 | 450,000 |
| | Luke (50 turns) | 1,275,000 | 13,450,000 | 125,000 |
| | Lazy (120 requests) | 1,086,000 | 198,000 | 243,600 |
| | optimizer and SAGE | 590,000 | 0 | 16,000 |
| | log summary | 520,000 | 120,000 | 100,000 |
| | librarian and 4b tasks (index backlog) | 694,200 | 0 | 230,800 |
| | **Total** | **10,225,200** | **121,618,000** | **1,165,400** |

**Background share.** "Background" here means everything the task runner calls: log summary, the optimizer, and the librarian and 4b tasks.

| | Idle | Normal | Heavy |
|---|---|---|---|
| Background input | 0.68 M | 0.80 M | 1.80 M |
| Background output | 0.15 M | 0.19 M | 0.35 M |
| Calls | 241 | 268 | 320 |

The calls stay under `tasks.daily_calls` 500. Per-task budgets add up to 372 a day with 4b, so the global cap never binds. `log_summary` makes up 62–83% of background calls.

### 2.5 Prompt caching effects

| Case | With cache ($r$ = 0.1; all of `in` counted as writes) | Without cache ($U_0$) | Factor |
|---|---|---|---|
| Lucy, normal day | $1.25 \times 2.40\text{M} + 0.1 \times 28.76\text{M} = 5.9\text{M}$ | 31.2 M | **5.3×** |
| Lucy, heavy day | $1.25 \times 6.06\text{M} + 0.1 \times 107.9\text{M} = 18.4\text{M}$ | 113.9 M | **6.2×** |
| Lazy answer, normal day | Reads 49.5k against 262.5k input | | ~1.15× |
| Log summary | 120k read against 520k | | ~1.2× |
| Librarian tasks | Prompts of 853–1,352 B (213–338 tokens) are under the 512-token minimum. Payloads vary. | | 1.0× (no gain) |

- **Interactive voices depend on caching.** The gap between turns decides whether a turn starts with a cheap read or a full rewrite ($\kappa$). With Claude Code's 5-minute TTL, every turn after more than 5 minutes of silence rewrites ~100k tokens.
- **Stateless calls barely benefit.** Their prompts are small, and the payload, which changes, comes after the prompt.
- **Rec.** Put a stable prefix of at least 512 tokens before the payload. This could be the task prompt plus a fixed schema description. A `log_summary` batch every 30 s, or a burst of librarian tasks, would then read it from the cache.

### 2.6 Subscription vs metered

- **Beta: Claude only.** Every gateway call runs `claude -p` (`ClaudeCLI`) under the owner's Claude Code login, and Lucy and Luke are Claude Code sessions. All of it counts against the owner's **subscription usage windows**, not a bill. So the real constraint is the usage window: background calls (~0.8 M input a day) compete with interactive Lucy turns.
- **Metered** only when an API key is in the CLI's environment, or the provider base is not loopback (`billing()` in `llm/gateway.py`, plan 20). A fallback to a metered provider needs `allow_metered: true` on its registry entry; without it the call ends `refused`.
- **Local fallbacks.** `memory_text` has `fallbacks: [ollama]` (p29 `llm.profiles.memory_text`), which is local and never metered.
- **If metered** (illustration only; prices from the API's list for Opus 5.5, Nov 2026: $4 input, $20 output, $0.20 cache read per MTok):
  - normal day, background tasks: ≈ 0.80 M × $4 + 0.19 M × $20 ≈ **$7/day**;
  - normal day, Lucy: ≈ 2.4 M × $5 (5-minute write) + 28.8 M × $0.20 + 0.12 M × $20 ≈ **$20/day**.

### 2.7 What is measured today and what is not

`llm_calls` records `in_bytes`, `out_bytes`, `ms` and `outcome` (`plane/store.py`), but **no token counts and no cache fields**. The adapter reads the CLI's plain-text output, so `usage` (input, cache_creation, cache_read, output) is thrown away. **Rec.** Run the gateway's Claude adapter with `--output-format json` and store `usage` in `llm_calls`, adding the columns `in_tok`, `cache_read_tok`, `cache_write_tok` and `out_tok`. Until then, every token figure here can only be checked through byte counts.

---

## 3. Speed

### 3.1 Recall: vectors, FTS5 and RRF (M)

**Setup.**
- The beta's `recall.search()` runs over a synthetic `knowledge.sqlite3` built with the beta's own `SCHEMA`.
- Each chunk is 200 words, roughly `knowledge.chunk_tokens` 256, drawn from a 40k-word vocabulary with a Zipf distribution ($s$ = 1.07).
- The vectors are random unit rows in `NumpyEngine`; search cost does not depend on content. Top-50 per leg (`recall_candidates` 50), `rrf_k` 60, and the recency and importance boost are as configured.
- Query embedding is left out here (see 3.6).
- Two query sets of 200 queries each, 3–8 terms (`query_terms` 8):
  - **content**: the 500 most common words are never asked, as a stand-in for stop words;
  - **zipf**: common words included, the worst case for FTS5's `OR`.

| Items | DB size | Vector top-50 p50 / p95 | FTS5 p50 / p95 (content) | FTS5 p50 / p95 (zipf) | **Hybrid p50 / p95 (content)** | Hybrid p50 / p95 / max (zipf) | Matrix | Snapshot save / load |
|---|---|---|---|---|---|---|---|---|
| 10k | 50 MB | 0.10 / 0.12 ms | 1.2 / 2.1 ms | 16.6 / 20.4 ms | **5.8 / 7.0 ms** | 23.9 / 27.4 / 29 ms | 14.6 MB | 0.01 / 0.02 s |
| 50k | 247 MB | 0.54 / 0.76 ms | 5.1 / 10.2 ms | 82.8 / 101.8 ms | **11.4 / 17.0 ms** | 102 / 118 / 133 ms | 73 MB | 0.02 / 0.10 s |
| 200k | 980 MB | 3.05 / 3.28 ms | 22.0 / 42.2 ms | 354.6 / 526.6 ms | **45.9 / 91.3 ms** | 444 / 697 / 972 ms | 293 MB | 0.16 / 0.39 s |
| 1M | 4.9 GB | 21.0 / 22.8 ms | 140.7 / 313.4 ms | 1,812 / 2,529 ms | **146 / 287 ms** | 2,202 / 3,174 / 4,014 ms | 1.46 GB | 0.64 / 11.5 s |

What the table shows:
- The vector leg is never the bottleneck. 26a measured 0.43 / 2.2 / 9.7 ms. The beta engine agrees up to 200k, and takes 21 ms at 1M (2× 26a's figure). The difference is the mask arrays and the float64 query normalisation in `unit_rows`, under memory pressure from the benchmark's 8 GB peak.
- **Snapshot load at 1M takes 11.5 s** (M). `load()` renormalises every row in float64, which briefly takes ~2.9 GB, so the librarian's cold start at 1M is slow and memory-heavy. **Rec.** Trust rows that are already unit length (check the norms in float32), or store the snapshot as float32 and normalise in chunks.
- **FTS5 bm25 with `OR` grows linearly with the number of matching documents.** Every document that matches any term is scored before `LIMIT`.
- **The full recall path** costs about the hybrid p50 plus query embedding (~4–8 ms, 3.6) plus the socket round trip (< 1 ms, E). That gives ~12–20 ms at 10k–50k and ~55–100 ms at 200k for content queries, which matches 26a's 10–40 ms estimate at 150k.
- **The deadline gap.** `recall.answer()` (the librarian side) calls `search()` **without a deadline**. Only the caller's fallback is bounded (`fallback_wait` 0.2). With a common-word query at ≥ 200k, the sequence is:
  1. the caller waits `recall_wait` 0.3 s and gives up;
  2. it runs the keyword-only fallback, which `_bounded()` interrupts at 0.2 s;
  3. that leaves an **empty keyword leg**, so recall returns nothing after ~0.5 s;
  4. meanwhile the librarian finishes the abandoned query and holds one of the `max_clients` 8 slots.

  See §6, R2.

### 3.2 Hook context assembly against `hook_wait` (M + E)

`monologue.build()` assembles four parts. The working-memory part (`_working`: working set, kinds, statements) was measured with the beta `Mind` over a synthetic `mind.sqlite3`:
- ~7.7 edges per node, half of them hub-biased (Zipf 1.6);
- kinds: 60% entity, 30% episode, 10% concept;
- the prompt "what is listening on port 5432".

| Nodes / edges | File | `working_set` p50 | `_working` p50 / p95 | `hook_wait` | Headroom |
|---|---|---|---|---|---|
| 10k / 77k | 16.6 MB | 28.6 ms | **42 / 59 ms** | 1.0 s | 17× |
| 100k / 767k | 169 MB | 280 ms | **293 / 347 ms** | 1.0 s | 2.9× |

- The cost at 100k comes from `_line()`. Its query (`(src=? OR dst=?) … ORDER BY valid_from DESC LIMIT 3`) reads every open edge of a hub. One hub with 148k edges took 160 ms; an ordinary node took 0.06 ms.
- Pending, focus and monologue are small indexed reads on `state.sqlite3` (E: < 10 ms).
- One round trip on the recall socket adds < 1 ms (E). If the librarian is busy embedding, the reply waits for the GIL and the lock; an embed batch of 32 holds it for ~270 ms (3.6, M). A context request that arrives during a run of batches waits behind them, so it can miss `hook_wait` while indexing. In that case the turn gets one NOTICE line, which is correct behaviour but loses the context.
- **Rec.** Add indexes on `edges(src, kind, valid_from)` and `edges(dst, kind, valid_from)`, and give each OR branch its own `LIMIT` with a `UNION`. Seed `mind.stoplist` from the top-degree nodes. Run embedding in short slices, or in a thread that releases the lock between batches of ≤ 8.

### 3.3 Mind tick and spreading activation (M)

Two voices, 50 injected nodes each, `hops` 2, `neighbours` 20, `spread_factor` 0.5, `spread_min` 0.05, 40 ticks at 15 s of simulated time each.

| Nodes | Inject 2×50 | Tick p50 / p95 | Idle tick (no inputs: floor sweep only) | Activation rows after 40 ticks |
|---|---|---|---|---|
| 10k | 5.5 ms | **44 / 60 ms** | 35 ms | 6,046 |
| 100k | 5.4 ms | **60 / 78 ms** | 43 ms | 7,314 |

- Both sizes meet 26a's target (tick p95 < 100 ms).
- Most of an idle tick is the floor sweep: `tick()` reads **every** activation row into Python to apply decay. That cost grows with the number of active nodes, not with graph size.
- **How often it ticks** (`MindLoop.run`): once every `tick_seconds` (15), plus once on **any** batch of events. The loop wakes every 0.5 s, so the bound is 2 ticks a second.
- **Duty cycle** (E), measured tick times the rate:

  | Tick rate | Share of one core |
  |---|---|
  | 1 per 15 s | 0.3–0.4% |
  | 1 per 5 s | 1.2% |
  | 2 per s (a bus storm) | 9–12% |

- 4b adds `jumps` to the tick (top `mind.jump_nodes`, an engine kNN with `jump_k` ≤ 5, each ~0.1–3 ms at 10k–200k vectors) and `anticipate()` (forecasts in 51, mechanism 13). Estimate: +5–20 ms per tick. `jump_nodes` is **not set**.
- **Rec.** Add `mind.min_tick_seconds` (e.g. 2), so that event batches coalesce. Keep a decay heap, or sweep only rows whose $a\,e^{-\Delta t/\tau}$ could have crossed the floor since the last sweep.

### 3.4 Narration throughput (M)

`grammar.narrate_rows()` with the shipped `collector.workloads` mapping, on a 40-row reading: **0.63 ms**, or **~64k statements/s**.

The collector produces ~172 job runs a minute when everything is watched (3.8). At ~20 rows a reading, that is ~57 rows/s, and narrating all of it would cost < 0.1% of a core. **Narration is not a bottleneck.**

### 3.5 Chain execution overhead (M)

The beta's `chains.run()` against a scratch store, with a 50-item `for_each` around `if`/`set` (101 steps). Every step writes a journal row.

| Measure | Value |
|---|---|
| Run, warm | **27.8 ms** (0.28 ms per step) |
| First run | 40.8 ms |
| `evaluate()` of a 4-clause condition (parsed on every call) | 27 µs |
| `parse_cond` alone | 16 µs |

- At the caps (`chains.max_steps` 50, `max_iterations` 100), the interpreter costs < 50 ms. That is 0.04% of `max_seconds` 120.
- In practice the tool steps dominate, because each `tools.dispatch` call runs a catalog read (store reads of 1–100 ms, E).
- **Zero model calls**, as 16 §9.5 requires.

### 3.6 Embedding throughput (M)

Measured with the **real models**:
- the pinned all-MiniLM-L6-v2 ONNX file (sha256 equal to `knowledge.models.minilm`) and the same revision's `model_qint8_arm64.onnx`;
- paraphrase-MiniLM-L3-v2 ONNX;
- onnxruntime 1.27 on the CPU (`CPUExecutionProvider`);
- an **isolated** ollama 0.21 (its own port and model folder in scratch, stopped afterwards) running `all-minilm` and `nomic-embed-text` on the Metal GPU.

The text is LucyTop's design docs, cut to exactly $s$ tokens. CPU runs used batch 32 (16 at $s \ge 512$) and ollama `/api/embed` batch 16, each the median of 3 runs. Chunks per second:

| $s$ (tokens) | L6 fp32, 2 thr | L6 fp32, 10 thr | L6 int8, 6 thr | L3 fp32, 2 thr | ollama all-minilm (GPU) | ollama nomic-embed-text (GPU, 768-d) |
|---|---|---|---|---|---|---|
| 32 | 1,217 | 1,445 | 1,447 | 2,286 | 354 | 168 |
| 64 | 597 | 721 | 750 | 1,122 | 291 | 138 |
| 128 | 267 | 348 | 363 | 516 | 179 | 109 |
| **256** (`knowledge.max_tokens`) | **119** | 139 | 140 | 223 | 49 | 64 |
| 512 | 47 | 53 | 66 | 90 | refused ("exceeds the context length") | 34 |
| 1024 | fails (512 position slots) | fails | fails | fails | refused | 16 |

| Query (single text, warm) | p50 |
|---|---|
| ONNX L6 fp32, 2 / 6 / 10 threads | **4.2 / 3.1 / 3.0 ms** |
| ONNX L6 int8 | 5.6 ms (2 thr) |
| ONNX L3 | 0.4 ms |
| ollama all-minilm | 36 ms (p95 60 ms) |
| ollama nomic-embed-text | 11 ms (p95 22 ms) |

What the measurements show:
- **The default (L6 fp32, 2 threads) does 119 chunks/s at 256 tokens: 2–4× the earlier estimate (30–60/s), and 6× the numpy proxy.** 26a's figure of 500–1,000/s holds for 32–64-token texts.
- **More threads barely help.** At 256 tokens, 2 → 10 threads gains only 17%, and 4 threads measured slower than 2 in one run (scheduling across the performance and efficiency cores). Keep `knowledge.threads` 2.
- **int8 buys 0–40%**, and only at 6+ threads. At 2 threads it is slower than fp32. Against fp32 its cosine is mean 0.993, min 0.988, so it would count as a different model (a re-embed).
- **MiniLM-L3 is 1.9× faster, with lower retrieval quality** (a 3-layer paraphrase model).
- **Ollama on the GPU is slower than the CPU for MiniLM-sized models**: per-request overhead, and a small model can't fill the GPU. `all-minilm` also refuses 512 tokens.
  - Its vectors match the ONNX model **closely but not exactly**: cosine mean 0.997, min 0.945 at 256 tokens. They can't be mixed with the ONNX vectors.
- **nomic-embed-text** (768-d, 8k context) is the only option measured past 512 tokens.
  - At 256 tokens it does 64/s, 0.54× the CPU MiniLM, but frees the CPU.
  - It is GPU-bound: it competes with a loaded LLM, and the vector matrix and search time double (4.2).
- **Qwen3-Embedding-0.6B** (ollama `qwen3-embedding:0.6b`: Q8_0, 596M parameters, 28 layers, 1024-d, 32k context), measured on the same isolated server:

  | Tokens | 32 | 64 | 128 | 256 | 512 | 1024 | 2048 |
  |---|---|---|---|---|---|---|---|
  | Chunks/s | 65 | 49 | 33 | **18.6** | 9.5 | **4.5** | 2.0 |

  - A query with its instruction prefix takes **47 ms** p50 (48 ms p95).
  - 100k chunks take ~1.5 h at 256 tokens and ~6 h at 1024 tokens. That fits an idle-only index, not anything inside a turn.
  - Its token counts match BERT wordpiece within 1–2% on these docs.
  - **Cutting dimensions (MRL) reorders results:** against full 1024-d, top-10 overlap is 0.83 at 512-d, 0.76 at 384-d and 0.71 at 256-d (8 queries over 256 passages). Overlap measures rank change, not retrieval quality, which was not measured; keep 1024-d unless a quality probe shows otherwise.

- **Throughput is roughly proportional to $1/s$ up to 256 tokens, then falls faster** (attention's $s^2$ term). Halving `knowledge.chunk_tokens`/`max_tokens` to 128 gives 2.2× the chunks per second, at about the same tokens per second.
- **What the first index costs** (M rate): 100k chunks of 256 tokens take **~14 min on 2 threads** (CPU 200%); with nomic on the GPU, ~26 min.
- **Peak memory in a batch** (E): per text and per layer, the attention scores take $12 \times 256^2 \times 4\,\text{B} = 3.1$ MB, and the FFN activations 1.5 MB. A batch of 32 therefore peaks at **~150 MB**. The `knowledge.embed_batch` comment ("about 400 KB per text") counts only the hidden states.
- A batch of 32 at 256 tokens holds the librarian's lock for ~270 ms (M). That matters for `hook_wait` and `recall_wait` (R12).

Reproduce with `bench_onnx.py`, `bench_seq.py` and `bench_ollama.py` (§8).

What these numbers mean for model choice (one index per model, chosen by content kind; LLM tiers per task) is proposed in `38_Design_Model_Routing.md`.

### 3.7 Rerank (4b, plan 35 T2) (M rate + E)

T2 re-embeds the query plus the title and text of `knowledge.rerank.top` 30 hits (≤ `hit_chars` 600, ~150 tokens) with MiniLM. At the measured rates:
- $s \approx 128$: 30 / 267 per s ≈ **0.11 s** on 2 threads;
- $s \approx 256$: ≈ 0.25 s.

Together with the search itself (3.1), that is **0.15–0.35 s against `recall_wait` 0.3 s**: it fits for short hits at ≤ 50k items, and is often skipped at 200k or with 256-token hits. **Rec.** Rerank by the cosine of the query against the hits' **stored** vectors (already in the engine, microseconds), or cap the rerank input at 128 tokens. `knowledge.rerank.weight` is **not set**.

### 3.8 Collector cycle (M stage 1 + E)

- **Configured rate** (`intervals.jobs`), when everything is watched: $\sum_j 60/\Delta_j \approx$ **172 job runs a minute**. cpu, memory and gpu at 2 s make up 90 of those, activity at 3 s 20, and applications at 4 s 15.
- Unwatched state jobs fall to `collector.floor_seconds` 300.
- The loop steps every 0.5 s (design 08 §8b).
- **Measured** (08, stage 1, A/B over 300 s): collector 3.1% of one core, Home and Rail 4.1%, together 7.2%. Task 8b brought the collector, profiled alone, down from 3.4% to 2.0%.
- **What the beta adds** (E):
  - the summary rebuild, coalesced to at most one per `summary.min_rebuild_seconds` 10;
  - one store-size check per `store.check_seconds` 60;
  - one retention pass per `history.prune_seconds` 3600, bounded by `store.pass_seconds` 10;
  - the bus server, polling every `bus.poll_seconds` 0.25 s: an `events` query 4×/s, ~0.1–0.3%;
  - plan 34's `model_servers` and `model_list` jobs. Their cadence is **not set**. Each HTTP probe is bounded by `models.probe_timeout`, which is also **not set**; plan 20 uses `llm.probe_seconds` 2 for provider probes.

### 3.9 Curses redraw budget for the grid (M + E)

Plan 36: a 2×3 grid of tiles, each ~60×12.

| Measure | Value |
|---|---|
| `text.fit()` per line | **4.4 µs** (M) |
| 72 tile lines | **0.26 ms** (M) |
| `wrap()` of 2 KB | 0.20 ms (M) |
| Full redraw including curses `addstr`, `noutrefresh` and terminal output | ~2–5 ms (E) |

- The redraw budget is 16 ms (one 60 Hz frame) for an interactive keypress, and `intervals.default_refresh` 2 s for the data refresh. Text work is < 3% of the frame budget; the store reads, which run on the pool, and the terminal emulator dominate.
- **Rec.** Keep the tiles' store reads on the pool, as Control already does, and redraw only the tiles whose `collected_at` changed (stage 1's Task 8b rule).

### 3.10 Model servers (plan 34) (E)

| Operation | Estimate | Basis |
|---|---|---|
| Probe (`/api/version`, `/api/tags`, `/api/ps`) | 1–5 ms each, loopback | HTTP on loopback; bound `models.probe_timeout` (**not set**) |
| `load`, 8B Q4 (≈ 4.9 GB) | 2–5 s cold, < 1 s from the page cache | SSD at ~5–7 GB/s plus Metal setup |
| `load`, 32B Q4 (≈ 19 GB) | 5–15 s | as above |
| `load`, 70B Q4 (≈ 40 GB) | 15–40 s, **if it fits** (see 4.4) | as above |
| `unload` (`keep_alive: 0`) | < 1 s | frees the wired memory |
| First token after a load | +0.2–1 s (prompt processing) | E |
| Pull (heavy, a Decision) | size / link speed: 5 GB at 100 Mbit/s ≈ 7 min | streamed on the task runner's thread |

- Ollama's own default `keep_alive` is 5 min, so a model unloads by itself; LucyTop's per-model default is **not set**.
- `models.action_timeout` is **not set**. A cold 70B load (up to 40 s) would need it at ≥ 60 s.

---

## 4. Resources

### 4.1 CPU per process

| Process | At rest | Busy | Label and basis |
|---|---|---|---|
| Collector (scope all/service) | **2.0–3.1%** of one core | Up to ~10% while cold jobs run (`bundle_sizes` took ~3.6 s CPU on its first run) | M (08 stage 1, Task 8b profile) |
| Home grid (plan 36) and Rail | 4.1% (Home and Rail as two processes at stage 1); the grid is one process: 2–4% | Keypress redraws | M / E |
| Control console (plan 36) | ~1% (pool reads every `ui.control.refresh_seconds` 2) | Leaf views on bus events | E |
| Task runner (`--scope tasks`) | ~0.1% (queue poll, heartbeat) | One `claude` child per call (`tasks.concurrency` 1): Node startup ~0.3–0.8 s CPU, then mostly waiting on the network | E |
| Librarian: mind loop | 0.3–1.2% (ticks every 5–15 s) | Up to 9–12% while the bus is storming (3.3) | M tick × E rate |
| Librarian: first index | — | **~200%** (2 ONNX threads) for ~14 min per 100k chunks; walks are bounded by `knowledge.walk_batch` 2000 | M rate (3.6) |
| Librarian: dreaming | 0% while the owner is active | Steps of ≤ `dream.step_seconds` 3 s, only when idle ≥ `idle_minutes` 5 and system CPU < `cpu_max` 30%, on AC (`on_battery` false). The duty cycle between steps is **not set**; assume ≤ 1 core while idle. | E |
| Lazy relay (zsh, Python relay and helper) | ~0% | A short burst per line; checks run as subprocesses | E |
| Lucy and Luke (Claude Code, Node) | ~0.5–1% each (TUI timers) | 10–30% of a core during a turn | E |
| MCP servers (`lucy/mcp.py`, one per Claude pane plus native sessions) | ~0% | Store reads per tool call | E |
| Bus server (in the collector) | 0.1–0.3% | Fan-out to ≤ `bus.max_clients` 32 | E |

### 4.2 RSS per process (E unless noted)

| Process | RSS | Breakdown |
|---|---|---|
| Collector | 60–120 MB | Python, the SQLite page cache, the jobs' parsed output |
| Task runner | 50–80 MB, plus a `claude` child of 150–300 MB while a call runs | |
| **Librarian** | $\approx 150\ \text{MB} + M_\text{onnx} + M_\text{vec} + M_\text{ids} + M_\text{batch}$ | Formulas below the table |
| Mind (inside the librarian) | + the page cache of `mind.sqlite3` (≤ `mind.max_mb` 256) | |
| Viewers (grid, Control, Logs, Connections) | 40–70 MB each | Python curses |
| Lazy (zsh, relay, helper) | 40–60 MB | |
| Lucy and Luke (Claude Code) | 300–600 MB each | Node; transcripts held in memory |
| MCP servers | 60–100 MB each | |

The librarian's terms:
- $M_\text{onnx}$ ≈ 100–150 MB (a 90 MB model plus arenas). It is unloaded after `knowledge.idle_unload_s` 600.
- $M_\text{vec} = N \times 384 \times 4$ B, measured: **14.6 MB at 10k, 73 MB at 50k, 293 MB at 200k, 1.46 GB at 1M**.
- $M_\text{ids}$ ≈ $N \times$ ~100 B of Python strings plus a dict: ~20 MB at 200k, ~100 MB at 1M.
- $M_\text{batch}$ ≈ 150 MB at `embed_batch` 32 (3.6).

**LucyTop's footprint** (E): ~1.5–2.5 GB without Lucy and Luke, and ~2.5–4 GB with both voices and a 200k library.

### 4.3 Disk: growth and steady state

| File | Cap (config) | What it holds, per day (E) | Steady state (E) | At the cap |
|---|---|---|---|---|
| `state.sqlite3` | `store.max_mb` 2048, `target_pct` 80; per-table `table_max_mb` all 0 (none) | history (`full_hours` 24 whole, then hourly for 7 days, then daily for 30): ~10–30 MB/day before thinning. Metrics minute rollups: 4 jobs × ~15 labels × 1440 × ~100 B ≈ 9 MB/day for 2 days. Changes ~1 MB/day for 90 days. Journal ~1–3 MB/day for 30 days. Events ≤ `events_keep` 10000 rows. `llm_calls` ~300 rows/day for 30 days. Memories ≤ `memory.max_rows` 100000 × ~3 KB. | **0.2–0.5 GB** | `evict_order`, lowest priority first. With nothing left to evict, `store.full` is set and the collector writes `latest` only. |
| `knowledge.sqlite3` | `knowledge.max_mb` 2048, `target_pct` 90 | Measured: **~4.9 KB per chunk** (text, chunks row and FTS5) plus 1.6 KB of vector BLOB ≈ **6.5 KB per chunk**. File map: ~0.3–0.5 KB per file (`files` row plus an FTS5 row for its path). | Baseline of 50k–150k chunks ≈ 0.33–1.0 GB, **plus the file map**: 0.5–2M files × 0.4 KB ≈ 0.2–0.8 GB | Only **archived soft chunks** (or chunks of gone docs) are evicted. Hard chunks and the file map never are, so `knowledge.full` can stay set at the cap (§6, R8). The cap holds ≈ 300k chunks with no file map. |
| `knowledge-vectors.npz` (engine snapshot) | **none** | $N \times 1.5$ KB plus ids, **rewritten whole** on every change (3.1: 0.16 s at 200k) | 300 MB at 200k | — (§6, R3) |
| `mind.sqlite3` | `mind.max_mb` 256 | Measured **~1.7 KB per node** at 7.7 edges/node | 16.6 MB at 10k, 169 MB at 100k; the cap holds ~150k nodes at this density | Closed edges, then weak links, then old episodes are pruned (`prune_batch` 500) |
| `baseline.sqlite3`, `catalog.sqlite3` (Lazy) | `store.lazy_max_mb` 256 each, `lazy_days` 180, `lazy_keep` 1000 | ~30–120 Lazy requests a day | ≤ 512 MB | Unreferenced rows are evicted first |
| `collector.log`, librarian and task logs | **not set** (no rotation found in `plane/`) | ~0.1–1 MB/day (E) | Unbounded | **Rec.** Rotate at a configured size |
| Models | — | MiniLM ONNX ~90 MB plus a 0.7 MB tokenizer, once | 91 MB | — |
| Ollama models (`~/.ollama`, outside the data folder) | Not LucyTop's | GBs per pull (a Decision) | | |

**The caps are inconsistent.** The file caps add up to 2048 + 2048 + 256 + 2 × 256 = **4.86 GB**, plus the uncapped snapshot. The display ceiling, `store.data_max_mb`, is **3072**. Control will warn long before any file reaches its cap.

**Rec.** Either raise `data_max_mb` to ~6 GB or lower `knowledge.max_mb` to ~1 GB. Count the `.npz` toward the knowledge cap.

### 4.4 Unified memory with a local model loaded (E)

- 48 GB total. macOS lets Metal wire about 75% of RAM on machines with more than 36 GB, so ≈ **36 GB** (`iogpu.wired_limit_mb` 0 means the default; plan 34 T3 shows it). LucyTop itself uses ~2.5–4 GB (4.2).

| Model (Q4_K_M) | Weights | KV cache at 8k ctx | Fits? | Pressure left for the owner's apps |
|---|---|---|---|---|
| nomic-embed-text (4b embedding switch) | 0.3 GB | — | yes | none |
| 8B | 4.9 GB | ~1 GB | yes | low |
| 14B | 9 GB | ~1.5 GB | yes | low |
| 32B | 19–20 GB | ~2–4 GB | yes | **medium**: ~20 GB left for macOS and everything else |
| 70B | 40–43 GB | ~3–5 GB | **no**: over the wired limit and close to total RAM | swap or a load failure |

- Plan 34 guards loads with `models.free_mb_min`: a load that would leave less free memory becomes a Decision. **Its value is not set.**
- **Rec.** Set `models.free_mb_min` to 8192 for this machine. Take the size estimate from `/api/show` plus the KV cache at the requested context ($2 \cdot L \cdot n_\text{kv} \cdot d_\text{head} \cdot \text{ctx} \cdot 2$ B).

### 4.5 Network

| Flow | Volume | Label |
|---|---|---|
| Provider calls (`claude` CLI, HTTPS). Claude Code sends the whole prompt every request; the cache is server-side. | Upstream ≈ (in + cache read) × 4 B: idle **3 MB**, normal **~150 MB**, heavy **~530 MB** a day. Downstream ≈ out × 4 B: 0.6 / 1.6 / 4.7 MB. | E |
| Model downloads (installer, once, after a yes) | MiniLM ONNX ~90 MB plus tokenizer; Python wheels (numpy, onnxruntime, tokenizers) ~40–60 MB; micromamba plus a toolchain only when there is no Python 3.11 or tmux | E |
| Ollama pulls (heavy Decision) | GBs per model | — |
| Local servers, probes, recall socket, bus | Loopback and Unix sockets only | from code (`llm/adapters/http.py`, plan 34 global constraints) |

---

## 5. Budgets and limits

| Limit | Where | Value | At the limit | Assessment |
|---|---|---|---|---|
| Global task calls | `tasks.daily_calls` | 500 | No task starts | OK. The per-task budgets add up to 372, so this never binds. |
| Log summary | `tasks.yaml log_summary.budget.calls_per_day`; `log_summary.min_interval` | 200; 30 s | Runs are `skipped` until the next day, and the Live summary goes stale | **Too high a rate for the budget.** Exhausted in ~100 min of continuous logs. **Rec.** Set `min_interval` to 300 s (≤ 288 a day), or publish only while the Logs tile is visible, or only on WARN/ERROR batches. |
| Optimizer | `tasks.yaml optimize*.budget` | 20/day each; `in_bytes_per_day` 100 MB | Refused | **Too high for SAGE.** One run is ~540k tokens. **Rec.** `optimize_sage.calls_per_day` 2. |
| File summaries | `tasks.yaml file_summary.budget` | 50/day, 20 MB/day | The backlog waits | OK. The first week stays at the cap. |
| Memory propose / coalesce / fragment | `tasks.yaml` (p29) | 30 / 10 / 10 a day | Proposals wait for the next day | OK. Each memory is also a Decision for the owner, and 30 a day is already a lot to review. |
| `memory.asks_per_day` | `config/lucytop.yaml` | 3 | No more "remember this?" asks | OK |
| Dreaming | `dream.calls_per_hour` | 20 | Waits | **Inconsistent.** 20 an hour against 10+10 a day per task: the hourly cap can never bind. **Rec.** 4 an hour. |
| Reflection / labels / selfmod | plan 35: `mind.reflections_per_day` 20, `labels_per_day` 10, selfmod 2/day (the selfmod count limit is removed, 23 Dec 14) | not yet in config | Refused | OK. Add them to `config/lucytop.yaml` and the schema as plan 35 asks. |
| Selfmod numbers | plan 35 Q1: `max_step`, `margin`, `rollback_margin`, `review_threshold`; also `trial_share`, `trial_min`, `watch_runs`, `max_per_week` (0 since Dec 14: no count limit), `probe_refresh_days` | **not set** (proposals: 10%, 4%, 2%, 10%) | — | They need values before T10. |
| Profile byte caps | `llm.profiles.*.max_in_bytes` | lazy_answer 576 KiB; classify 256 KiB; log_summary 64 KiB; memory_text 128 KiB; optimize 4 MiB | Refused, never cut | OK as guards. `lazy_answer` at its cap is ~147k tokens per stage. |
| Context recipes | `context_recipes.yaml *.budget_bytes` | lazy_answer 184000; others 8192–1 MiB | Each field cut at a line boundary | OK |
| Per-turn mind context | `mind.context_bytes` | 6144 (1.5k tokens) | Sections share it | Accumulates in the transcript (2.3). **Rec.** Send only what changed, or 3072 for Lucy. |
| Summary core | `summary.core_tokens` | 1500 | Cut | OK |
| `recall_wait` / `fallback_wait` | `knowledge.*` | 0.3 / 0.2 s | Keyword fallback / empty | **The librarian side has no deadline** (R2). **Rec.** Pass `deadline = now + recall_wait − 0.05` into `search()` in `answer()`, and drop FTS terms whose document frequency is > 5% (FTS5 `vocab` table). |
| `hook_wait` | `knowledge.hook_wait` | 1.0 s (≤ 1.5) | One NOTICE line | OK on average. At risk during embed batches (3.2). |
| Mind tick | `mind.tick_seconds` | 15 s, plus every event batch | — | **No lower bound** (R6). **Rec.** `mind.min_tick_seconds` 2. |
| `mind.max_mb` | | 256 | Prune | OK up to ~150k nodes |
| `knowledge.max_mb` | | 2048 | `knowledge.full` | **May be unreachable** because the file map and hard chunks are never evicted (R8). |
| `knowledge.embed_batch`, `threads` | | 32, 2 | — | The comment understates memory (3.6). **Rec.** Batch 16 (~75 MB peak, and shorter lock holds). |
| `store.max_mb` | | 2048 | Eviction, then `store.full` | OK. The beta's steady state is ~0.2–0.5 GB. |
| `store.data_max_mb` | | 3072 | Warning only | **Below the sum of the caps** (4.3). |
| `chains.*` | | 50 steps, 100 iterations, 120 s | Fails the run | OK. The interpreter's overhead is negligible. |
| `actions.ttl_seconds` | | 3600 | Expired | OK |
| Models | plan 34 `models.free_mb_min`, `probe_timeout`, `action_timeout`, cadences, `extra_ports` | **not set** | | **Rec.** 8192 MB, 2 s, 60 s, 15 s / 60 s. |
| Leaf debounce | plan 36 `ui.leaf.debounce_ms` | **not set** | | **Rec.** 250 ms |
| Log rotation | — | **not set** | Grows | **Rec.** Add `logs.max_mb` and `logs.keep`. |

---

## 6. Risks and hot spots

| # | Risk | Evidence | Effect | Mitigation |
|---|---|---|---|---|
| R1 | `log_summary` uses up its daily budget in ~100 min | 30 s interval, 200 a day, the pane always running (2.2) | The Live summary is stale for most of the day. ~62–83% of background calls go to it. | Rate tied to visibility or severity; `min_interval` 300 s; a stable prefix of at least 512 tokens for caching |
| R2 | Recall has no deadline on the librarian side | `recall.answer()` calls `search()` without a deadline; zipf queries take 444 ms p50 / 972 ms max at 200k (M) | Empty results after 0.5 s; abandoned queries hold client slots | A deadline in `answer()`; drop high-df terms; an `AND` first pass, then `OR` |
| R3 | The vector snapshot is rewritten whole on every change | `librarian.py` calls `engine.save()` after each index or memory batch; 300 MB at 200k, 1.46 GB at 1M | SSD writes of N×1.5 KB per change (GBs a day if memories arrive every few minutes), and an fsync stall | Save at most every `knowledge.snapshot_seconds` (new, e.g. 600) and at shutdown; or an append-only delta file compacted while idle |
| R4 | Rerank barely fits in `recall_wait` | 3.7: 0.11–0.25 s to re-embed 30 hits (M rate) | Skipped at 200k or with long hits | Rerank on the stored vectors (μs) |
| R5 | Hubs make the context hook and ticks slow | 3.2: 160 ms for one hub; `_working` 293 ms at 100k | Turn latency; a risk to `hook_wait` | Kind-aware indexes, `UNION` with a `LIMIT` per branch, a seeded `mind.stoplist`, a degree cap in `ingest` |
| R6 | The tick rate is bounded only by the 0.5 s loop | `MindLoop.run` ticks on any event batch | Up to 9–12% of a core during bus storms | `mind.min_tick_seconds`; decay without a full sweep |
| R7 | Per-turn context accumulates in Lucy's transcript | 2.3: 1.5k tokens a turn are kept | More cache reads and compaction; old states misread as current | Send only what changed; fence old copies (already fenced); a smaller budget for Lucy |
| R8 | The knowledge cap can't be met | Eviction leaves out hard chunks and the file map | `knowledge.full` stays set; nothing new is indexed | A separate cap for the file map, or skip FTS rows for files below a usage score; let the eviction thin `files` rows by score |
| R9 | The first index takes two cores for ~14 min per 100k chunks | 3.6 (M) | Fans and battery on first start; slower recall meanwhile | Index only on AC and while idle (reuse the `dream` idle gate); show progress (`knowledge.progress` events exist) |
| R10 | The subscription's usage windows are shared | 2.4, 2.6 | Background tasks eat into Lucy's interactive capacity | Show the day's background tokens in Control's AI section; F12 already pauses tasks |
| R11 | Tokens can't be observed | 2.7 | The estimates can't be checked | Store the CLI's `usage` JSON in `llm_calls` |
| R12 | Embedding holds the librarian's lock | 3.6: ~270 ms per batch of 32 at 256 tokens (M) | `hook_wait` and `recall_wait` timeouts during indexing | Smaller batches; release the lock between batches; answer context requests on a thread that never waits on the embedder |
| R13 | A 70B local model on 48 GB | 4.4 | Swap; the owner's apps stall | Set `models.free_mb_min`; the size estimate decides whether a load is a Decision |
| R14 | Inconsistent disk caps and an uncapped snapshot | 4.3 | Disk use surprises the owner | Bring the caps in line; count the `.npz` |

---

## 7. What to measure live at the beta

Measure in a scratch layout (`LUCYTOP_SOCKET`, scratch HOME, as CLAUDE.md requires) for the mechanics, then read the owner's own counters in Control, read-only, after a week of normal use.

| Metric | How | Target | Checks |
|---|---|---|---|
| Tokens per role per day (in, cache read, cache write, out) | `llm_calls` with usage columns (R11) and Claude Code's `/cost` or usage view for Lucy and Luke | Background ≤ 1 M input a day; Lucy within 2× of 2.4 | 2.4 |
| Lucy's cache hit share | $\text{cr}/(\text{cr}+\text{in})$ per turn | ≥ 85% | 2.5 |
| `log_summary` runs a day and when the budget runs out | `tasks` rows | Not exhausted before 18:00 (after R1) | R1 |
| Recall latency through the socket, p50 / p95, and the fallback rate | Timestamps in `recall()`, NOTICE counts | p95 ≤ 150 ms; fallback < 1% | 3.1, R2 |
| Hook context latency p95, and the NOTICE rate | Journal hook timings | p95 ≤ 300 ms; NOTICE < 1% of turns | 3.2 |
| Mind ticks a minute and tick p95 | Librarian status | ≤ 12 a minute; p95 < 100 ms | 3.3 |
| Embed throughput (chunks/s) and peak RSS during the first index | Librarian progress events, `ps` | ≥ 100/s; RSS < 1 GB at 200k | 3.6, 4.2 |
| CPU: collector, librarian, task runner, grid (300 s, after warm-up, as in 08) | `lucy_measure.py baseline` | Collector + grid ≤ 7.2% (stage 1); librarian at rest ≤ 2% | 4.1 |
| Bytes written to SSD by the librarian a day | `fs_usage` or `iotop` sample, or snapshot saves × size | < 1 GB a day | R3 |
| File sizes after 7 days: state, knowledge, mind, npz, logs | Control Store row | state < 0.5 GB; knowledge below its cap with `knowledge.full` clear | 4.3 |
| Number of chunks and file-map rows | `--knowledge status` | Chunks ≤ 200k; file map recorded | 3.1, R8 |
| Grid redraw time | A timing log in `Home.tick()` | p95 < 16 ms | 3.9 |
| Model load time and free memory after a load (plan 34) | `model_list`, the `memory` job | free ≥ `models.free_mb_min` | 3.10, 4.4 |

---

## 8. Method and reproduction

- **Machine:** Apple M4 Pro, 14 cores, 48 GB. Python 3.13.18, numpy 2.3.0 (Accelerate), SQLite 3.55.0, onnxruntime 1.27.0, tokenizers 0.22.2, ollama 0.21.0. The MiniLM files were downloaded into scratch from the pinned revision and checked against the sha256 pins (the data folder was not read).
- **Code under test:** a copy of `feature/p29-beta` (`04fc3c6`) `src/` and `config/` in `/private/tmp/lucytop-perf/repo/`, run with `HOME=/private/tmp/lucytop-perf/home` and `PYTHONDONTWRITEBYTECODE=1`. Every data path resolved into the scratch HOME. The repository was only read.
- **Scripts**, all in `/private/tmp/lucytop-perf/`, with results appended to `results.jsonl`:

  | Script | What it measures |
  |---|---|
  | `bench_recall.py N` | A synthetic library (Zipf words, 200 words a chunk), random unit vectors in `NumpyEngine`, `recall._keywords` and `recall.search` with a fake embedder, 200 queries a set, snapshot save and load |
  | `bench_mind.py N` | A synthetic `mind.sqlite3` (7.7 edges a node, hub-biased), the beta `Mind.inject`/`tick`/`working_set` and `monologue._working`, 40 ticks |
  | `bench_embed.py SEQ BATCH` | A MiniLM-shaped numpy forward pass (superseded by the real models below) |
  | `bench_onnx.py`, `bench_seq.py` | The pinned MiniLM-L6 ONNX (fp32 and qint8_arm64) and MiniLM-L3 on onnxruntime CPU, $s$ = 32–1024, threads 1–10 |
  | `bench_ollama.py` | An isolated `ollama serve` (port 11535, models in scratch, stopped afterwards): all-minilm and nomic-embed-text, $s$ = 32–1024, plus agreement with the ONNX vectors |
  | `bench_micro.py` | `grammar.narrate_rows` with the shipped mapping, `chains.evaluate`, `parse_cond`, `chains.run` on a scratch store, `text.fit`/`wrap` |
  | `tokens.py` | The token model in §2 |

- **Caveats:**
  - Synthetic text is not the owner's text. FTS5 cost depends on the document-frequency distribution, which is why both query sets are given.
  - Random vectors give realistic vector-search times but no relevance.
  - The mind graph's degree distribution is assumed.
  - Peak RSS in the recall benchmark includes the benchmark's own build arrays, so it is not a librarian figure.
