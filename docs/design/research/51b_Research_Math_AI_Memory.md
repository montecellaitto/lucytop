# Research: agent memory, mathematics and cheap emergent intelligence, mapped to draft v3

Scope: what agent-memory systems, the relevant mathematics and event-stream learning offer the seven principles of draft_v3, read alongside lens_black (B-1…B-15) and lens_sim (breaks 1–4). It does not repeat 45a (neuroscience) or 33 §12 (lineage). The owner's constraints are "super light, all local" and "cheap emergent intelligence that reacts to real situations, not chat prompts".

Labels: **established** means replicated or textbook. **Debated** means published but contested, vendor-reported, or mixed. **Speculative** means a single preprint or my own inference. Mem0 and Zep numbers are self-reported and disputed between the two vendors, so they are at most debated.

---

## 1. Agent memory systems

**Generative Agents** (Park et al. 2023). Each memory is scored by recency, importance and relevance; reflections cite the memories they came from. In the ablation, believability fell with each component removed (TrueSkill μ 26.88 without reflection, down to 21.21 with no memory, planning or reflection). The authors also report retrieval misses. Importance and reflection each need an LLM call. **Established** design; the ablation measured believability, not accuracy. [arXiv 2304.03442]
*Implication:* keep the additive score. Reflections that cite their sources support B-10 ("a summary points to its lines").

**MemGPT/Letta** (Packer et al. 2023). The LLM pages its own memory through function calls. On Deep Memory Retrieval it scored about 92.5% with GPT-4 against 32.1% for the baseline, and about 38.7% with GPT-3.5, which was weak at function calling (figures from a secondary summary). Letta's *sleep-time compute* pre-thinks over context while idle: about 5× less test-time compute and +13–18% accuracy on stateful maths tasks, and the gain grows the more predictable the query is. **Debated.** [arXiv 2310.08560; 2504.13171]
*Implication:* self-managed retrieval (P2) works with a strong tool-caller and breaks with a weak one. Idle-time preparation (P6, dreaming) has support.

**A-MEM** (Xu et al. 2025). Zettelkasten notes: an LLM writes keywords and links, then rewrites older notes. It used about 2.5k tokens per query against about 17k for full context, but scored lowest in Mem0's LoCoMo table (J 48.4). **Debated.** [arXiv 2502.12110]
*Implication:* links are cheap and useful. Rewriting old notes is the drift B-10 warns about.

**Mem0** (Chhikara et al. 2025). For each new fact it compares the top 10 similar memories, and an LLM picks ADD, UPDATE, DELETE or NOOP. The graph variant marks conflicting edges invalid instead of deleting them. LoCoMo J: Mem0 66.9, Mem0g 68.4, Zep 66.0, best RAG 61.0, **full context 72.9**, at about 1.8k against 26k tokens and a p95 of 1.4 s against 17 s. An independent study found a Mem0-based system **33–35 points below** long-context GPT-5-mini, cheaper only after about 10 turns. **Debated.** [arXiv 2504.19413; 2603.04814]
*Implication:* memory systems win on cost and latency, not accuracy. An LLM deciding DELETE is lossy. The invalidate-instead-of-delete half fits P4.

**Zep/Graphiti** (Rasmussen et al. 2025). A bi-temporal graph: t_valid and t_invalid record when a fact was true, t_created and t_expired when the system knew it. On a contradiction an LLM closes out the old edge, which is kept. LongMemEval with GPT-4o: 71.2% against 60.2% for full context, at about 1.6k against 115k tokens. Temporal questions gained 17 points. **Single-session-assistant fell 94.6% → 80.4%**: extraction lost the assistant's own words. **Debated.** [arXiv 2501.13956]
*Implication:* two time axes answer B-8 and lens_sim moment 9 (old owner words against a newer fact). The drop warns P1: keep raw lines retrievable beside the extracted facts.

**HippoRAG 1–2** (Gutiérrez et al. 2024–25). LLM-extracted triples are searched by Personalized PageRank from seeds chosen by cosine. It reports about +7 points on associative multi-hop tasks with no loss elsewhere. **Debated.** [arXiv 2405.14831; 2502.14802]
*Implication:* PPR is cheap arithmetic, and LucyTop's mind graph already has edges from the collector, so it can do PPR without the LLM extraction.

**RAPTOR** (Sarthi et al. 2024). It builds a tree of recursive cluster summaries. The best mode is the **collapsed tree** (search every level by cosine under a 2k-token budget): +20 points on QuALITY with GPT-4. **Established.** [arXiv 2401.18059]
*Implication:* summaries are *extra* nodes beside the originals, never replacements (B-10).

**Benchmarks.**
- **LongMemEval** (Wu et al., ICLR 2025): [arXiv 2410.10813]
  - Long-context models lost 30–60%, and ChatGPT's memory "alters or loses" evidence when it compresses.
  - Indexing by round beat whole sessions. Replacing the raw text with summaries or facts usually hurt.
  - Fact-expanded keys (match on the fact, return the raw round) gave +9.4% recall and +5.4% accuracy.
  - Time-aware query expansion gave +7–11% recall but needs a strong LLM; Llama-8B invented time ranges.
  - A larger k raised recall but **lowered accuracy for weaker readers** (8B: 0.52 → 0.46).
  - 40–50% of errors were the reader's, on evidence that had been retrieved correctly.
- **LoCoMo** (Maharana et al., ACL 2024): short "observations" (F1 41.4 at k=5) beat raw dialog (31.7) and summaries (32.5). Every unit degraded as k grew. On unanswerable questions, observations fell from 44.7 at k=5 to 27.7 at k=25. [arXiv 2402.17753]
- **MemoryAgentBench** (ICLR 2026): every system tested was weak at selective forgetting and conflict updates. [arXiv 2507.05257]

**Established:** both missing and excess context hurt, and abstention is a measurable ability.

**Retrieval before the turn vs during it (agentic).**
- **Large models:** agentic retrieval costs 2.6–7.8× more tokens and 4–5 tool calls per query. It gains most on hard and multi-hop recall (recall@1 8% → 50% on BRIGHT), and neither agentic nor enhanced RAG wins everywhere (up to 3.6× the cost). [arXiv 2605.05538; 2601.07711] **Debated.**
- **Anthropic** recommends a hybrid, "retrieving some data up front for speed", and treats context as "a finite resource with diminishing marginal returns". **Established** practice.
- **Models of 8B and smaller** call tools less, guess instead of searching, and get worse with more chunks; a fixed always-search policy helps. [arXiv 2604.04651; 2409.00608] **Debated.**
- *Implication for P2:* use a **small fixed pre-turn packet** (the owner's doors, as B-5 asks, plus one cosine pass against the prompt) **plus capped tools**. Small local voices need the packet more, not less.

---

## 2. Mathematics

**ACT-R base-level activation.** B = ln Σ_j t_j^(−d), d ≈ 0.5. It is derived from Anderson & Schooler 1991: the odds that an item is needed follow power functions of its past frequency and recency, so B is log need-odds, i.e. usefulness. Known caveat: massed reuse is over-rewarded (the analysis excluded short time scales). **Established.** [Taatgen, Lebiere & Anderson; arXiv 1306.0125]
*Implication:* one number from use timestamps replaces the 30 d half-life plus reinforce 0.2. Count only spaced uses (distinct episodes) that were *useful* (the item was cited or the answer was accepted), which blocks lens_sim break 3.

**Strength and truth as two variables.**
- The illusory truth effect: repetition alone raises how true people judge a statement (51 studies, d ≈ 0.5, through processing fluency). **Established.** [Dechêne et al. 2010; PMC8116821]
- MINJA plants agent memories through queries alone (98% injection success, 77% attack success), because the agent stores its own outputs and later retrieves them. **Debated.** [arXiv 2503.03704]
- Truth maintenance (Doyle 1979) keeps each belief's justifications, so retracting a premise retracts what depends on it. **Established.**
- *Implication:* keep **accessibility** (B, raised by use) separate from **confidence** (raised only by trusted evidence or the owner; a derived item takes the minimum confidence of its sources). This answers B-2 and B-10. An owner correction sets confidence and pins accessibility (lens_sim break 1).

**Online clustering for conversations.** DP-means (Kulis & Jordan 2012): a point joins the nearest centre, or opens a new cluster when every centre is more than λ away. **Established.** λ has no principled value and must be fitted. Streaming k-means fixes k in advance. BERTopic's online mode reassigns and splits topics between batches. **Debated.**
*Implication for P3:* DP-means plus a time term (cosine to the centroid or recent lines ≥ θ *and* recent). θ is calibrated from the owner's "I meant the other one", and splitting beats merging (B-7). Cheap arithmetic.

**Loops and repetition.** MMR (Carbonell & Goldstein 1998) is **established** against redundancy. Agent-loop detectors use the maximum cosine against a window of recent turns (0.9), bigram Jaccard (0.85) or repeated-call hashes. **Debated** (tool defaults). [arXiv 2602.15391; 2511.10650]
*Implication:* the librarian names "circling" with no model call (lens_sim break 3), and uses inside a loop do not count toward strength.

**Calibrated "not found".**
- Raw top-1 cosine is a weak abstention signal; score gaps and variance did better, by up to 0.16 AUROC. **Speculative.** [arXiv 2609.22056]
- Conformal cutoffs come from the scores of non-relevant items or from a target error rate. **Debated.** [arXiv 2605.05244; 2404.04287]
- MiniLM: STS-B Spearman 0.82; pairs at 0.5–0.6 share some details and at 0.6–0.7 are roughly equivalent; unrelated pairs land near 0–0.2 (anecdotal). **Speculative** as a universal value.
- *Implication for B-6:* fit each kind's **null distribution** from random pairs of the owner's own items, call a match weak below its 99th percentile, and label every match weak or strong, with its age. Keyword-only recall answers "not sure", never "nothing".

**True deletion.**
- An exact numpy matrix deletes for real once the row is gone and the snapshot rewritten; HNSW only tombstones. **Established.**
- vec2text (Morris et al. 2023) inverts embeddings back into much of their text, so keeping the vector is not erasure. **Established** for the models tested.
- Deleting entries from a retrieval store can leave a membership signal. **Debated.** [arXiv 2410.15267; 2603.15033]
- No standard covers cascading into derived summaries; lineage in the manner of truth maintenance is the method. **Speculative.**
- *Implication for B-9:* the owner's forget runs a cascade: the row, its FTS entry and vectors; graph edges; every summary or centroid whose `derived_from` includes it; journal quotes. The record keeps only an id and a hash. Lineage must be written from day one. The mind's own forgetting stays archive-only.

---

## 3. CoALA and the global workspace

**CoALA** (Sumers, Yao, Narasimhan & Griffiths, TMLR 2024): working memory, plus episodic, semantic and procedural long-term memory. Internal actions are reasoning, *retrieval* and *learning* (writing memory); a decision cycle plans (propose, evaluate, select), then acts. **Established** as a taxonomy. [arXiv 2309.02427]
*Implication:* the turn packet is working memory; the journal and conversations are episodic; knowledge, memories and statements are semantic; prompts, chains, the runbook and Stacks are procedural. "A voice grabs what it needs" is retrieval as a chosen action, and CoALA also allows fixed retrieval in the cycle (the packet). Writing to memory is a separate gated action, which fits P5.

**Global workspace in LLM systems** (Goyal et al. 2021; Sibyl 2024; UMM 2025; GW-agents 2026): specialists post, one item is selected and broadcast. **Speculative** as a source of gains: no memory benchmark shows it winning, and a 2026 analysis notes that the "workspace" is just text passed between calls.
*Implication:* the bus plus one "now" slot already is the workspace. Keep its capacity small and select with hysteresis. A broadcast is never belief (B-13).

---

## 4. Cheap emergent intelligence from event streams

**Prediction and surprise.** Predictive coding (Rao & Ballard 1999) is a well-supported account of some cortical responses. The free-energy principle generalises it, but it is a mathematical framework that cannot be falsified on its own: it yields predictions only once a specific generative model is added (Gershman 2019). **Established** (predictive coding as an engineering idea); **debated** (FEP as a theory of mind). [arXiv 1901.07945]
*Implication:* take the engineering core only. For each collector stream, keep a cheap predictor (a running mean and variance per job and label, an EWMA, hour-of-week baselines, the `norm:<job>` percentiles that already exist). Surprise is −log p(observation) or a z-score. The surprise, not the raw event, is what reaches the bus and may wake a voice (lens_sim moment 3). This is arithmetic.

**Habituation.** A repeated stimulus that predicts nothing loses its response, and a novel one restores it (dishabituation); this is among the oldest results in learning (Thompson & Spencer 1966). **Established.**
*Implication:* each (event type, source) gets a response gain that decays with harmless repetition and resets on change. The 92%-full disk alerts once, then again only if it moves. This is Law 5's quiet as a counter.

**Hebbian and associative learning.** Co-occurrence counts with saturating updates are established, and Rescorla-Wagner's *prediction-error* rule (Δw = α(λ − Σw)) improves on plain Hebb: it learns only what is not already predicted, and it shows blocking. **Established.**
*Implication:* replace the 120 s co-occurrence count with an error-driven update. The edge A→B strengthens when B follows A *more than expected*. The result is cheap event-to-event causal hints ("Dropbox sync → disk latency") that the librarian can offer as ideas (P6).

**Sequences and anomalies.**
- HTM (Numenta) learns sequences online and ranked first on its own benchmark (NAB, Lavin & Ahmad 2015). Keogh et al. found NAB-type benchmarks flawed: many anomalies are solvable with one line of code. **Debated.** [arXiv 1510.03336; 2009.13807]
- Streaming detectors with constant memory and time (Half-Space Trees, Tan et al. 2011; Robust Random Cut Forest, 2016; Online Isolation Forest, ICML 2024) are standard baselines. **Established.**
- Deep log anomaly models (DeepLog and others) did not generalise across settings, and their claimed superiority over classical methods is not supported (Le & Zhang, ICSE 2022). **Established** as a critique.
- *Implication:* use simple detectors (z-score per norm, HS-Trees over the job's vector, n-gram transition surprise over event-type sequences, a cosine "new kind of line" check against MiniLM centroids). They match or beat deep models on real machine data and run in microseconds.

**How much intelligence is arithmetic.**
- *Arithmetic carries* (**debated** as a whole, **established** for each part):
  - noticing: surprise, habituation, anomaly;
  - associating: error-driven edges, PPR;
  - grouping: DP-means;
  - remembering: ACT-R B;
  - finding: hybrid recall;
  - abstaining: null distributions;
  - de-duplicating: novelty gates;
  - loop detection.

  That is most of what lens_sim's day needed.
- *An LLM is needed* for:
  - turning a finding into a sentence for the owner;
  - reading free-form owner intent;
  - planning multi-step actions;
  - judging *why*;
  - summaries.
- *How rarely:* cascades show that most queries never need the big model. FrugalGPT matched GPT-4 at up to 98% lower cost by trying cheap models first behind a learned accept scorer. **Debated** (best case). [arXiv 2305.05176] Sleep-time compute supports doing language work in idle batches. LucyTop's novelty gate already skips calls.
- *Recommended budget:* a local 3–8B model only when surprise crosses the threshold *and* the item is novel *and* someone (owner or voice) will read it, or in idle batches. Expect tens of calls a day, not thousands (**speculative**: needs the owner's measured traffic).

**Real systems with tiny compute.** Spam filters (naive Bayes) and fraud and intrusion detectors (streaming trees, Isolation Forest) ran for decades on arithmetic; Unix `sar`/Holt-Winters baselines and SuperMemo/FSRS scheduling likewise. Each shows useful, adaptive behaviour from event statistics with no language model. **Established.** "Emergent intelligence" from combining them is **speculative**: no study shows open-ended reasoning arising from such parts. What they do provide is attention: knowing *what* deserves the expensive thought.

---

## 5. What still works all-local and light

| Mechanism | Cost | MiniLM + 3–8B local? |
|---|---|---|
| Hybrid recall, MMR, ACT-R B, a separate confidence field | arithmetic | **Yes** |
| DP-means conversations; loop detection; null-distribution abstention | arithmetic | **Yes** |
| Surprise against norms, habituation gains, error-driven edges, streaming anomaly trees | arithmetic, µs per event | **Yes** |
| Bi-temporal validity set by the collector; PPR over the mind graph; lineage and cascade delete | rows, sparse matrices | **Yes** |
| Fixed pre-turn packet | arithmetic | **Yes**, more important for small voices |
| Summaries, recaps, reflections | LLM in idle batches | **Partly**: 8B can write them; keep them labelled thoughts with lineage |
| LLM-judged importance, UPDATE/DELETE, invalidation, note evolution (Generative Agents, Mem0, Zep, A-Mem) | an LLM per write | **Weak**: the results came from GPT-4o-class judges |
| Time-aware query expansion; free multi-step self-paging retrieval | LLM per query or tool loops | **No / unreliable** at ≤8B |

Rule: what came from arithmetic transfers whole to a laptop. What came from a large model's judgement belongs in idle batches, behind arithmetic gates, and its output stays a thought.

---

## 6. The smallest set of mechanisms the evidence supports

1. **Surprise-gated perception:** per-stream predictors (norms, EWMA), surprise plus habituation decide what reaches the bus and wakes a voice.
2. **Error-driven associations** (Rescorla-Wagner) over events and mind nodes; PPR for recall across them.
3. **Hybrid recall over raw items with fact keys:** cosine, FTS5, RRF, MMR and a small k; summaries are extra nodes with lineage.
4. **A fixed pre-turn packet plus capped tools.**
5. **Two variables:** accessibility (ACT-R B over spaced, useful uses) and confidence (evidence or the owner only; derived items take the minimum of their sources).
6. **Bi-temporal validity:** close out, don't delete; owner words carry a date and a scope.
7. **Calibrated abstention** from local null distributions; weak or old matches are labelled.
8. **DP-means conversations with time; loop detection;** neither counts as use.
9. **Lineage and a cascade delete** for the owner's forget.
10. **A local LLM only for language and planning**, called on surprise × novelty × a reader, or in idle batches.

Items 1–9 are arithmetic on MiniLM and numpy.
