# Research: neuroscience and psychology for the parameters and model of LucyTop's mind

**How this relates to the other papers:** 45a is the parameter evidence (priors, ranges, signals). 31 is the overview paper, 32 the grammar of thought, 33 the mathematics (its §14 writes the adopted items below as formulas with their config keys), 45b the theory mapping, and 47 the complete account of how the mind works. Doc 23 wins over all of them.

> **Superseded in part by 51 / 23 (Dec 14):** this research stands as evidence; the design it fed has moved. (1) Self-tuning is continuous: no count limits (`per_day`, `max_per_week`, `cooldown_days` 0) and no calendar waits (`min_days` 0); pacing is evidence (`selfmod.tune.min_samples`). (2) 51 replaces strength, stability and maturity with two numbers, **accessibility** and **confidence** (mechanism 4); the tuner's targets become those two numbers and the surprise thresholds. (3) Anticipation becomes **forecasts** (mechanism 13), so `anticipation_hit` below reads as forecast hit. (4) The 120 s co-occurrence window (`mind.window_seconds`) is retired for associations learned from prediction (mechanism 2). (5) The owner's forget **erases** the item and everything derived from it (23); "archive, never delete" holds for everything else. (6) Luke is "Luke · plans" and leads the work.

> **Adopted (owner, Dec 14; recorded in 23 and 43).** Branch commits read: feature/p42 `85eb1f1`, feature/p46 `861e915`.
> - **Self-tuning by the librarian, under the meta prompter (§5).** The librarian self-applies a trial winner within `TUNABLES` and its code ranges, slowly and with explanations (23: "those parameters are self tuning…", "the librarian can change the mind slowly and explain what it has done and why", "librarian can do self modification as stated"). Step 3 is ruled as written in §5: toward the prior until a trial loses, then along the signal. Whole-number tunables with a range of 10 or less move by exactly ±1, slow class only (23, plan 46 T3). **Beta 2**, plan 46 Phase A T1–T4 (built on feature/p46, not on `main`).
> - **Pacing (§5, suggested settings):** evidence pacing, `selfmod.tune.min_samples` per signal, one change at a time, no count or calendar limit (owner, Dec 14; was `selfmod.tune.per_day` 1 and `min_days` {fast 3, thresholds 7, slow 28}). **Beta 2**, plan 46 T3.
> - **The signals and targets (§2.3)** become `signals.*` in config. **Beta 2**, plan 46 T1.
> - **45 §7 #1, recall recency self-tunes:** the narrow `knowledge.*` carve-out (ACT-R d within 0.3–0.7). The tuner won't move it until the need-curve fit (§3 #1) has enough data. **Beta 2**, plan 46 Phase A.
> - **45 §7 #2, surprise in the novelty gate (§3 #4, the gate half):** input outside its `norm:<job>` p10–p90 or with a changed identity field passes; at most 10 consecutive skips; at least one real call a day. The gate's thresholds stay the owner's. **Beta 2**, plan 46 T10a. The injection-gain half (g = g_base·(0.3 + 0.7·σ)) stays **Beta 3** (T10).
> - **45 §7 #3, the reconsolidation guard (§3 #5) and the spaced gist rule (§3 #7)** fold into Beta 2 as plan 42 amendments: revise a page only when it entered attention and is contradicted or overlapped (cos ≥ 0.8); gist after 3 uses on ≥ 3 distinct days within 30 d (`stacks.gist.min_episodes` 3, `window_days` 30, `min_days` 3). Feature/p42's config still reads 3 in 14 d with no `min_days`; the amendment's task (T9) has not landed there yet.
> - **Measuring the need curve (§3 #1):** logging is **Beta 2** (46 T1); using the fit to set decay values follows through the tuner.
> - **Beta 3** (plan 46 Phase B): §3 #2 stability that grows with spaced use (now Beta 2 as 51's accessibility, Dec 14), #3 the per-voice focus core with ignition and hysteresis, #6 homeostatic downscaling, #8 structure-mapping for analogies, and the Control Metacognition row.
> - **Related, from 45b (Beta 2):** one shared "now" slot with hysteresis, the confidence calibration, and the agreement rate. 45b holds them; 33 §14 writes their maths.
> - ⚠ open: the margin a *tunable* must win by. §5 step 5 (and the method text on feature/p46) says `selfmod.margin` (0.04). The built replay on feature/p46 (`trial.replay`) wins on a mean paired gain of `trial.replay.min_margin` (0.01) over at least `min_pairs` (30) items, and `selfmod.margin` stays the prompt trials' margin. 23 does not say which.

Research note for the owner's request: "do research on neuroscience and psychology to build the system parameters and model". Read-only: nothing in the repo was changed. The note builds on design 33 (the current formal model) and design 26a (vector store and graph research, not repeated here), the Dec 14 entries of design 23, and `config/lucytop.yaml` (`memory:`, `mind:`, `dream:`, `thought:`, `knowledge.half_life_days`, `tasks.gate`, plan 42's `stacks.gist`).

Evidence grades used throughout:
- **strong**: replicated, textbook-level;
- **moderate**: well supported but contested in form or scope;
- **speculative**: a plausible transfer to an LLM agent with no direct evidence.

No paper gives a cosine threshold or a number of graph nodes, so every number below is a *form* backed by evidence plus a *starting value* that LucyTop has to calibrate on its own data.

---

## 1. Summary: what the science implies (one page)

**Where the model already fits the science well.**
- **Spreading activation with decay and thresholds** (Collins & Loftus 1975). Activation is bounded, two hops with strong attenuation, and hubs are damped. The fan effect (Anderson 1974) is the empirical basis for that damping. Mediated (two-step) priming is real but small, which supports `hops: 2` with `spread_factor: 0.5`.
- **Saturating Hebbian strengthening** (Hebb 1949) is fine as a bounded learning rule.
- **Complementary learning systems** (McClelland et al. 1995). The split into hard and soft stores plus an offline consolidation pass (dreaming) is the right architecture.
- **Archive, never delete** (except the owner's forget, which erases: 23, Dec 14). This matches the modern view of forgetting as loss of *access*, not of *storage*. Bjork's storage strength vs retrieval strength, and SuperMemo's stability vs retrievability, both express it.
- **Reconstructive, rewritten memories with history kept** (Bartlett 1932; reconsolidation) supports living pages, and the versioning avoids the human failure mode (distortion with no record of it).
- **A global workspace** (Baars; Dehaene & Changeux 2011) matches the owner's model: consciousness = attention + focus, and everything passes through the stream.

**Where the science says the model is wrong or missing something.**

1. **Forgetting has no memory of practice.** Today a memory used 100 times over a year and a memory used once both lose half their strength every 30 d once unused, because reinforcement only restarts the clock (design 33 §3.3, deviation 2). The spacing effect (Cepeda et al. 2006/2008) and the two-component model (SuperMemo, FSRS; Bjork's "new theory of disuse") are among the most robust findings in memory research: each *spaced* successful retrieval raises *stability*, so later forgetting is slower. Massed repetitions (several in one session) add little.
2. **The shape of forgetting is exponential.** Retention data are better fit by power-like curves, with a long tail: Wixted & Ebbesen 1991, Murre & Dros 2015, ACT-R's t^-0.5, FSRS-4+. That reading is contested in detail: a 2024 Psychonomic Bulletin & Review corpus analysis prefers exponential-power or log forms. It is consistent in direction: forgetting is fast early and slow late. The deeper result (Anderson & Schooler 1991) is that memory tracks the environment's odds that an item will be needed again. **LucyTop can measure those odds directly** from its own usage logs and fit the curve to its owner instead of borrowing a human constant.
3. **Working memory is one flat top-40 list.** The evidence shows a nested structure:
   - a focus of attention of about 1 item (Oberauer 2002);
   - a direct-access region of about 4 chunks (Cowan 2001: 3–5);
   - an activated periphery of long-term memory with no hard capacity.

   The owner's "focus" and "attention" map onto these layers exactly. An LLM context can hold far more than 4 items, so 4 is not a context cap. It is the size of the *focus core* the stream narrates and that drives recall.
4. **Entry into focus has no ignition.** GNW ignition is nonlinear and all-or-none, with suppression of competitors and some hysteresis. Without it the focus will flicker between near-equal nodes tick to tick. *(Beta 2 adds one shared "now" slot with hysteresis, 45b item 4; the per-voice focus core is Beta 3.)*
5. **Salience = novelty only, and novelty = cosine distance.** Attention is captured by *surprise*: deviation from expectation (Itti & Baldi; predictive coding). That is not distance in embedding space. "The same log line, a different port" is low in cosine distance and high in surprise. LucyTop already has the expectation model it needs: the `norm:<job>` documents.
6. **Unattended input is blocked or passed at fixed gain.** Treisman's attenuation fits better: unattended input is weakened, not dropped, and breaks through when salient enough.
7. **Calendar-time decay for edges and working activation.** Interference research (Underwood 1957; Wixted 2004) attributes most forgetting to intervening material, not elapsed time. A laptop closed for two weeks should not lose its associations. Synaptic homeostasis (Tononi & Cirelli 2014; contested) suggests renormalizing in proportion to how much was learned, during offline periods.
8. **Gist by count in a window.** The Stacks gist rule (3 episodes in 14 d) counts a burst of three uses in one afternoon the same as three uses on three days. Spaced use predicts future need far better than massed use (Anderson & Schooler; Cepeda).
9. **Analogy by similarity.** Gentner's structure-mapping says an analogy is good by its shared *relational system*, not surface similarity. People *retrieve* by surface similarity and *evaluate* by structure (MAC/FAC). LucyTop should do the same: cosine to find candidates, relation alignment in the grammar to accept them.

**Where the analogy breaks for LLM agents.**
- The voices have no persistent internal state between turns. The "mind" is an external data structure that is *re-read* each turn, so capacity limits apply to **what is rendered and narrated**, not to what is stored.
- Time scales differ by orders of magnitude. Human working memory decays in seconds, while a voice's turn cadence is minutes to hours. Use the agent's own event clock (turns, episodes), not human constants in ms.
- The LLM is a frozen semantic memory far larger than anything LucyTop stores. LucyTop's memory is an *episodic and personal* layer on top, so human semantic-memory parameters (fan effects in a lifetime lexicon) transfer only loosely.
- Retrieval in LucyTop is exact and costless to the trace. There is no retrieval-induced forgetting unless one is built, and one should not be (§4).
- "Consciousness", "dreaming" and "bicameral" are metaphors for **scheduling and visibility**, not claims about experience.

---

## 2. Parameters as priors, ranges and tuning signals

The owner's reframe: these parameters tune themselves through guarded self-modification (`knowledge/selfmod.py` `TUNABLES`, `knowledge/trial.py`). The research therefore gives four things for each parameter:
- a **prior**, the evidence-based starting value;
- a **range**, the bounds the tuner may move within;
- a **signal**, the self-assessment measure that drives it;
- whether it is **in scope** for self-tuning at all.

**Two gaps in the code against "self-tuning":**
1. `trial.py` never trials or applies a *tunable*. A tunable candidate becomes an owner draft ("a tunable cannot run live"). *(Updated Dec 14, see 23: the librarian now self-applies a replay winner; plan 46 T2–T3, built on feature/p46.)* Making them self-tune needs an **offline paired replay**: replay the last N days of frozen inputs (recall queries with the items each turn actually used, ticks with `mark_used`, candidate items) under the base value and under the candidate, and score both on the parameter's numeric signal. A blind LLM judge is not needed for numbers; it stays for prompts.
2. `TUNABLES` assumes values in [0,1] under the roots `memory`/`mind`. Durations (`tau_minutes`, half-lives) and `stacks.gist.*` need non-unit ranges and a `stacks` root. `max_step` as a share of the range works unchanged. *(Updated Dec 14: widened in plan 46 T3; whole-number ranges of 10 or less move by exactly 1, see 23.)*

Column values:
- **Range now**: the current `TUNABLES` range.
- **Prior**: the starting value. "=" means keep the current value.
- **Range (rec.)**: the recommended self-tune range.
- **Scope**: Y = self-tunable; O = owner-set only.
- **Conf**: S strong, M moderate, Sp speculative. It grades the *form or prior*; ranges are always engineering judgement.

Signals are defined with their targets in §2.3.

### 2.1 Already in TUNABLES

| Key | Now (range now) | Prior | Range (rec.) | Signal | Scope | Conf | Source |
|---|---|---|---|---|---|---|---|
| `memory.thresholds.fast.novel_similarity` | 0.75 (0.6–0.9) | = | 0.65–0.85 | near-dup share ↓, singleton share in band | Y | Sp | pattern separation (Yassa & Stark 2011): idea only, no numbers |
| `…fast.novel` | 0.72 (0.55–0.9) | = | 0.62–0.82; keep ≤ join − 0.05 (dead band) | as above | Y | Sp | ART vigilance |
| `…fast.join` | 0.80 (0.65–0.95) | = | 0.70–0.90; > novel | near-dup share; cluster cohesion | Y | Sp | — |
| `…fast.merge_similarity` | 0.85 (0.75–0.97) | = | 0.80–0.95; > join | owner rejects of coalesce Decisions ↓; near-dup share | Y | Sp | schema consolidation (Tse 2007) |
| `…fast.fragment_split` | 0.6 (0.4–0.8) | = | 0.45–0.70; ≤ merge − 0.2 (anti-thrash) | fragment rejects; recall usefulness of parts | Y | Sp | — |
| `memory.reinforce` | 0.2 (0.05–0.5) | 0.2. Under S/R (§3 #2) it becomes the stability gain g, prior 3, range 1–9 | 0.1–0.4 | reuse ↑, resurrection ≤ 2% | Y | M (form S) | Cepeda 2006/08; FSRS |
| `memory.archive_floor` | 0.05 (0.01–0.2) | 0.05 (exponential); 0.2 if R is power-law | 0.02–0.1 (exp); 0.1–0.3 (power) | resurrection rate vs active-memory growth | Y (archive is reversible) | M | Murre & Dros 2015 |
| `memory.link_discount` | 0.5 (0.2–0.8) | = | 0.3–0.7 | recall usefulness of link-reached hits | Y | Sp | ACT-R associative strength |
| `mind.thresholds.fast.similar` | 0.75 (0.6–0.9) | = | 0.65–0.85 | anticipation hit; edge count | Y | Sp | — |
| `mind.thresholds.fast.jump_similar` | 0.70 (0.55–0.9) | = | 0.60–0.85; ≤ similar | **jump use rate** (new: used ÷ made) | Y | Sp | — |
| `mind.eta` | 0.2 (0.02–0.5) | 0.2 (≈ 11 co-occurrences to 90%) | 0.05–0.3 | anticipation hit; degree Gini not rising | Y | M | Hebb; Rescorla–Wagner |
| `mind.gain` | 1.0 (0.2–1.0) | = | 0.6–1.0; owner inputs fixed at 1 | working-set hit | Y | M | Treisman attenuation |
| `mind.share_gain` | 0.3 (0.05–0.6) | = | 0.1–0.5; always < own gain (anti-echo) | used share of shared nodes | Y | Sp | 26a anti-echo |
| `mind.recall_gain` | 0.5 (0.1–0.8) | = | 0.3–0.7 | recall usefulness | Y | Sp | — |
| `mind.spread_factor` | 0.5 (0.2–0.8) | = | 0.3–0.6 (a 2-hop push stays below a direct input) | anticipation hit; tick p95 (guard) | Y | M | mediated priming small (Hutchison 2003) |
| `mind.spread_min` | 0.05 (0.01–0.2) | = | 0.02–0.10 | anticipation hit; tick p95 | Y | Sp | — |
| `mind.floor` | 0.01 (0.001–0.05) | = | 0.005–0.02 | tick p95 (rows) | Y (low value) | Sp | — |

### 2.2 Not in TUNABLES today but should be (or should be ruled out)

| Key | Now | Prior | Range (rec.) | Signal | Scope | Conf | Source |
|---|---|---|---|---|---|---|---|
| `mind.tau_minutes` | 30 | 30, plus ×0.7 per own new turn (interference) | 10–120 | working-set hit, anticipation hit | Y (needs a non-unit range) | M (interference > time) | Underwood 1957; Wixted 2004 |
| `mind.working_set` (periphery) | 40 | 40 | 20–60 | anticipation hit per token of context | Y | Sp | Oberauer: activated LTM is uncapped |
| `mind.focus_core` (new) | — | 4 | 3–5 | focus flicker ≤ 1/h; core hit rate > periphery | Y | S (range) | Cowan 2001/2010; Oberauer 2002 |
| `mind.focus_enter` / `focus_exit` (new) | — | 0.6 / 0.4 | enter 0.5–0.8; exit ≤ enter − 0.15 | focus flicker; core hit rate | Y | M | GNW ignition |
| `mind.edge_half_life_days` | 7 | 7 (30 as a backstop once homeostatic downscaling exists, §3 #6) | 3–60 | anticipation hit; edge count; degree Gini | Y | M | interference; SHY (contested) |
| `mind.window_seconds` | 120 | 120 | 60–600 | jump use rate; anticipation hit | Y | Sp | event segmentation |
| `mind.anticipate` / `trajectory` | 10 / 3 | = | 5–15 / 2–5 | anticipation hit per token | Y | Sp | Mattar & Daw 2018 |
| `memory.half_life_days` (or S₀ under S/R) | 30 | 30 (S₀ 2.3 d) | 14–120 (S₀ 1–10 d) | resurrection rate; reuse; fitted need curve (§3 #1) | Y, slow class | S (form), Sp (value) | Anderson & Schooler 1991; FSRS |
| `memory.min_gap` (new) | — | 1 h / 1 episode | 0.5–24 h | reuse of reinforced memories | Y | M | Cepeda 2006 |
| `memory.repeat_uses` / `established_successes` | 3 / 3 | = | 2–5 / 2–5 | **contradiction rate of established memories** (new) | Y | M | Karpicke & Roediger 2007 |
| `stacks.gist.min_episodes` | 3 | 3 | 2–5 | **gist adoption** (new) | Y (needs a `stacks` root) | M | Anderson & Schooler |
| `stacks.gist.window_days` | 14 (30 adopted for Beta 2, plan 42 amendment) | 30 | 14–60 | gist adoption | Y | M | Cepeda 2008 ridgeline |
| `stacks.gist.min_days` (new: distinct days) | — | 3 | 1–5 | gist adoption | Y | M | spacing |
| `knowledge.half_life_days.*`, `w_recency` | 30/7/60, 0.01 | ACT-R BLA d = 0.5 | d 0.3–0.7 | recall-probe MRR; recall usefulness | Y, slow class, once the fit has data (updated Dec 14: the owner allowed this narrow exception, 45 §7 #1, see 23) | S (d) | ACT-R |
| `memory.explicit_half_life_days` | 180 | = | — | — | **O**: how long the owner's own asks last is the owner's | — | — |
| `memory.auto.*` | — | — | — | — | **O, never** (owner ruling; already protected) | — | — |
| `tasks.gate.*` | 0.95 / 0.1 / 64 | = + surprise bypass (§3 #4; adopted for Beta 2, 46 T10a) | — | false-skip audit, reported to the owner | **O** (spend: `tasks.*` protected; 23 keeps the thresholds the owner's) | M | Itti & Baldi |
| `dream.*`, `mind.hops`, `neighbours`, `degree_cap`, `max_mb`, `thought.hypotheses.*` caps | — | — | — | — | **O** (budgets, machine load, bounds) | — | — |

### 2.3 Signals and targets

Targets are *directions first*: the tuner never makes a signal worse than its 7-day baseline by more than `rollback_margin`. The absolute targets are research-informed starting points and are speculative unless marked.

| Signal | Exists? | Target |
|---|---|---|
| `anticipation_hit` = \|A∩U\|/\|A\| | yes (trial.py) | rising; ≥ 0.3 |
| `working_set_hit` | yes | rising; ≥ 0.5 |
| recall usefulness: share of top-3 recalled items used in the turn | **new** (from `mark_used`) | ≥ 0.3 |
| `reuse`: share of memories used again within 30 d | yes | not falling |
| resurrection rate: archived items later needed (top-3 hit or re-created at cos ≥ 0.85) | **new** | ≤ 2% |
| `near_duplicate_share` / `singleton_share` | yes | ≤ 5% / 30–70%. Never push singletons to 0: need-odds are power-law, and many items are used once (Anderson & Schooler; M) |
| gist adoption: gist memories recalled-and-used within 30 d | **new** | ≥ 50% |
| hypothesis calibration: per confidence bin, \|mean conf − confirmed rate\| | **new** (hypotest outcomes) | ≤ 0.1 |
| contradiction rate of established memories | **new** | ≤ 5% / 30 d |
| novelty-gate false-skip (weekly audit of 20 skips) | **new**; the skip rate itself exists | ≤ 5% (the skip rate is informative only) |
| focus flicker: A→B→A within 2 ticks | **new** | ≤ 1 per hour |
| `owner_corrections` | yes | falling. Any rise is the first rollback reason |
| `recall_p95_ms`, tick p95 | yes | guards only: < 250 ms / < 100 ms |

**Slow by class** (how long an effect needs before it can show):
- **fast**: gains, spread, `tau`, `eta`, focus. Activation lives hours and needs about 100 turns, so ≥ 3 d between changes.
- **thresholds**: cosines, `link_discount`. They need about 50 new candidate items, so ≥ 7 d.
- **slow**: half-lives, stability, archive floor, gist. A change to forgetting shows only after a retention interval: Cepeda's ridgeline puts the useful gap at 10–20% of the interval, and LucyTop's horizon is 30–90 d. So ≥ 28 d.

---

## 3. The highest-value changes, ranked

### #1. Measure the owner's own "need curve" before fixing any decay constant
*Status (Dec 14): adopted; logging and fit in Beta 2 (plan 46 T1).*
*Cost: small code, logging and an offline fit. No behaviour change.*

**Why.** Anderson & Schooler (1991) showed that human forgetting mirrors the statistics of how often the environment asks for an item again. LucyTop can measure this for its owner directly, so it doesn't have to import a human constant.

**What to build.** For every memory, page and chunk, record `(age since last use, number of prior uses, spacing of uses)` at each recall, and whether the item was *used* in the turn (`mark_used`). Fit P(needed in the next day | age, uses) with an exponential, a power (FSRS) and an ACT-R BLA model, and compare them by log-likelihood.

**Effect.** Every decay setting below gets a defensible, owner-specific value. The fit also shows whether the 30 d, 60 d and 7 d half-lives are far off.

**Check.**
- the fitted curves and their likelihoods in a `--mind show` or Knowledge row;
- the **resurrection rate**: the share of archived items that later match a top-3 recall hit or are re-created as near-duplicates (cos ≥ 0.85). Target < 2%.

### #2. Stability that grows with spaced use (S/R memory model)
*Status (Dec 14): Beta 3 (plan 46 T6).*
*Cost: code. Adds `memory.stability`; changes `memory.py` decay and reinforce and the dream archive pass; invariants I8–I10 need a re-check.*

**Why.** This is the strongest evidence in the field: the spacing effect, the testing effect, and the two-component (storage vs retrieval) models behind SuperMemo and FSRS. Today the model forgets established and once-used memories equally fast.

**Form.**
- R(t) = (1 + (19/81)·t/S)^-0.5.
- A *use* updates S ← S·(1 + g·S^-β·(e^{γ(1−R)} − 1)).
- A re-exposure gets one third of that gain.
- Nothing is gained within `min_gap`.
- S₀ depends on encoding depth (levels of processing): explicit 14 d, reasoned 4 d, auto 1 d.
- Archive at R < 0.2 once unused for 2·S.
- Pinned and hard memories stay at R ≡ 1.
- Recall's score can use R directly as its recency term.

**Effect.** Memories the owner keeps coming back to become effectively permanent without pinning. One-off auto memories fade faster than today, so there is less clutter. Maturity (unverified → repeated → established) gets a continuous counterpart in S.

**Check.**
- recall-probe MRR (selfmod's probes) before and after;
- the resurrection rate (#1);
- the archived count per week;
- the median S of `established` memories, which should be well above that of `unverified` ones.

### #3. A focus core inside the working set, with ignition and hysteresis
*Status (Dec 14): Beta 3 (plan 46 T7). Beta 2 ships plan 44's simple focus card and 45b's one shared "now" slot (33 §14.1).*
*Cost: code in `mind.py` (core selection), the context renderer and the stream narrator.*

**Why.** Cowan's ~4 and Oberauer's 1-item focus give the structure the owner described: **focus** (1), **attention** (the core of ~4 plus the turn's context), and the activated periphery (the rest of the 40). GNW ignition gives the dynamics: a threshold entry, suppression of competitors, and a stable hold.

**Form.**
- `mind.focus_core` 4. The core's top item is "the focus".
- Enter at a ≥ 0.6 and a top-4 rank; leave below 0.4 or when displaced by a 0.1 margin.
- The stream writes one "focus → X" line per change.
- Recall and anticipation seed from the core with weight 1 and from the periphery at 0.3.
- The periphery stays at 30–40, since an LLM can use it.

**Effect.** The Mind window and the stream become readable (plan 44's "readable mind"), and the focus no longer flickers. Recall is better targeted.

**Check.**
- focus changes per hour: there should be no A→B→A within 2 ticks;
- the anticipation hit rate of core vs periphery items: the core should be clearly higher;
- an owner-rated "is that what Lucy is thinking about?" on 20 samples.

### #4. Surprise, not only novelty, gates attention and the LLM gate
*Status (Dec 14): the gate half is Beta 2 (45 §7 #2, plan 46 T10a); the injection gain is Beta 3 (T10). 45b item 5 also ties the librarian's ideas to the same surprise (Beta 2).*
*Cost: code in the `tasks.gate` check and `mind` injection gain. It uses the existing `norm:<job>` documents.*

**Why.** Bayesian surprise predicts where attention goes (72–84% of gaze shifts in Itti & Baldi) better than raw salience. Cosine similarity misses the "same line, different port" case that design 33 §4.3 itself names as the false-skip risk. Habituation (a response falls with repetition and returns on change) is a strongly established finding.

**Form.**
- An input passes the gate when any of these holds:
  - it is novel by cosine (as today);
  - a numeric field lies outside the norm's p10–p90;
  - a key identity field changed.
- `gate.max_skips` 10 consecutive skips and at least one real call per 24 h.
- In the mind, the injection gain is g = g_base·(0.3 + 0.7·σ), where σ is the input's surprise or salience. This is Treisman's attenuation with breakthrough.

**Effect.** Fewer false skips on real changes, and the same or more skips on repeats. Routine collector noise stops flooding working sets.

**Check.**
- a weekly audit sample of 20 skipped inputs, scored by hand for false skips (target 0–1);
- the skip rate from `llm_calls`;
- the share of working-set entries that are routine collector entities, which should fall.

### #5. Reconsolidation-gated revision of living pages and memories
*Status (Dec 14): Beta 2, folded into plan 42's cohere step (T9 amendment, `stacks.cohere.overlap` 0.8).*
*Cost: code, a condition on the existing dreaming tidy step. Config `stacks.revise.*`.*

**Why.** Reconsolidation research says retrieval makes a memory labile **only when there is a prediction error**. Strong and old memories resist, and a large mismatch produces a *new* memory instead of an update. This is the scientific basis of the owner's "pages are living documents". It also gives the guard against drift: no mismatch means no rewrite.

**Form.** A revision is considered only when the page entered attention recently *and* one of these holds:
- a trusted fact contradicts it;
- a newer memory or page overlaps it (cos ≥ 0.8) and adds content.

A small mismatch edits the page in place. A large one (most of the page) adds a new section or page and links to it. Lability falls with maturity: established content and gists need two independent mismatches, and fixed or owner content goes to a Decision (as ruled).

**Effect.** Pages stay current where they are actually used, and stable pages are left alone. Rewrite churn and the revert rate fall.

**Check.**
- revisions per 100 recalls;
- the owner's revert rate on revisions (target < 10%);
- contradictions open for more than 7 d (target falling).

### #6. Homeostatic, activity-clocked downscaling of soft edges, with contingency weighting
*Status (Dec 14): Beta 3 (plan 46 T8).*
*Cost: code in the mind upkeep and dreaming. It replaces calendar edge decay as the main mechanism.*

**Why.** Interference theory says forgetting tracks intervening experience, not time. Synaptic homeostasis (Tononi & Cirelli) gives a clean engineering rule: renormalize total strength after learning, offline, proportionally, so relative structure is kept and noise falls. Rescorla–Wagner says associations should track contingency, not mere co-occurrence.

**Form.**
- In each dream cycle, scale each node's soft out-weights so their sum is ≤ W_node (5), then prune below 0.1.
- The calendar half-life becomes a slow backstop (30 d).
- The co-occurrence increment is scaled by clipped PMI.

**Effect.** The graph stays bounded while learning continues, and a holiday doesn't erase associations. Hubs (the shell, localhost, the collector itself) stop dominating spread, which complements `degree_cap`.

**Check.**
- the edge count and degree distribution over 2 weeks (the Gini of degree should fall);
- the anticipation hit rate (it should not fall);
- tick p95 (unchanged).

### #7. A spaced gist rule for Stacks → memory
*Status (Dec 14): Beta 2, a plan 42 amendment (3 uses on ≥ 3 distinct days within 30 d).*
*Cost: config plus a small change in the gist check.*

**Why.** Spaced, repeated need is the signature of knowledge worth internalising (Anderson & Schooler; Cepeda's ridgeline).

**Form.** 3 episodes on ≥ 3 distinct days within 30 d, replacing 3 within 14 d. Or use page BLA ≥ θ with d = 0.5, which reuses #2's machinery.

**Effect.** Fewer gists from one burst of work, and more from pages the owner keeps returning to.

**Check.** The share of gist memories used again within 30 d of creation, comparing the old rule against the new one on historical logs (it can be replayed offline).

### #8. Structure-mapping check for analogies (MAC/FAC)
*Status (Dec 14): Beta 3 (plan 46 T9).*
*Cost: code in reflection and the grammar, a check on `like … because` statements.*

**Why.** Embedding similarity measures surface similarity. Analogies that share no relational structure mislead, and LLMs readily produce plausible-sounding ones.

**Form.**
- Retrieve candidate analogues by cosine.
- Accept a `like` statement only if the two items' grammar subgraphs share ≥ 2 aligned relations (the systematicity principle).
- The `because` must name them.
- Statements stay hypotheses, never `may_act` (as ruled).

**Check.** The owner's reject rate on analogy statements, and the share of analogies later cited in a used turn.

---

## 4. What NOT to copy from neuroscience

1. **Human capacity limits as context caps.** Four chunks limits what a *human* holds. A voice can use far more context. Use ~4 as the size of the *narrated focus core* and keep the periphery wide. Shrinking context to 4 items would throw away the LLM's main strength.
2. **Human time constants.** Working memory in seconds, attentional blink in ms and sleep cycles in hours do not transfer. Clock the mind on the agent's events (turns, episodes, dream cycles) and calibrate on its own data (§3 #1).
3. **Retrieval-induced forgetting and inhibition of competitors.** These are real in humans (Anderson, Bjork & Bjork 1994), but an operator's assistant that loses access to related facts *because* it recalled one is a bug. Suppression belongs only in the *focus* (ignition), never in storage or recall.
4. **Reconsolidation's distortions.** Humans overwrite the trace and lose the original. LucyTop keeps history and versions; never drop them for the sake of a more "biological" behaviour.
5. **Decay of trusted facts.** Machine facts are re-perceived by the collector, not remembered. They must never decay like memories, and the hard store and fixed truths must stay outside every forgetting curve (as I10 and the fixed-truth ruling already say).
6. **Emotion and valence as salience.** Amygdala-style emotional tagging has no honest analogue here. Use measurable salience instead: surprise against norms, an owner mention, open Decisions, errors. Do not invent "feelings".
7. **Sleep-only, night-only consolidation and SHY as settled biology.** SHY is contested (Durkin & Aton 2016 report sleep-dependent *strengthening*). Take only the engineering principle (proportional renormalization after learning), and keep dreaming as a preemptible idle-time scheduler.
8. **Exact cosine numbers from "pattern separation".** The hippocampus gives the idea of separating similar inputs or completing them; it gives no thresholds. The 0.72–0.95 values are engineering settings to calibrate on labelled pairs.
9. **The bicameral mind as theory.** Jaynes' historical and neurological claims are not accepted in mainstream scholarship (Cavanna et al. 2007 reappraisal). Use "Luke plans and leads, Lucy acts" (was "Luke advises") as a *role metaphor* only. Never let it suggest that handoffs are commands to be obeyed without evaluation; provenance and Decisions stay.
10. **"Free energy" or predictive coding as a master equation.** Use surprise as a concrete, computable gate (deviation from `norm:<job>`). Do not build a variational framework whose parameters cannot be checked.
11. **Consciousness claims.** "Consciousness = attention + focus" is the owner's *visibility contract*: nothing enters or leaves unseen. It must not be presented to the owner or in the books as the voices being conscious.
12. **Fixed, universal forgetting constants (d = 0.5, a 30 d half-life).** They are good *priors*. The owner's environment, a single machine with bursty projects, is not a lab word list, so fit them (§3 #1).

---

## 5. Draft: the self-tuning method (for `config/prompts/meta_prompter.md`; the librarian follows it)

> **Superseded in part (owner, Dec 14; see 23):** self-tuning is continuous. The count limits (`per_day`, `max_per_week`, `cooldown_days`) are removed (0 = no limit), and the calendar waits (`min_days` 3/7/28) are replaced by evidence pacing (`selfmod.tune.min_samples` per signal). The method text that applies is the one in `config/prompts/meta_prompter.md`.

*Status (Dec 14): adopted (23). Plan 46 T4 landed this text in `meta_prompter.md` on feature/p46, with step 3 worded as ruled ("toward its research prior until a trial toward the prior loses; then along the signal's gradient") and the whole-number ±1 rule added. 23 wins where the draft below differs. See the ⚠ open on the tunable margin in the status block at the top.*

```
Self-tuning method (one tunable at a time; slowly; every step is required)
  1. Read the signals. For each tunable in TUNABLES, read its signal over selfmod.review_window_days (7) against its
     baseline and target: anticipation_hit >= 0.3, working_set_hit >= 0.5, recall usefulness >= 0.3, resurrection
     <= 2%, near-duplicates <= 5%, singletons 30-70%, gist adoption >= 50%, hypothesis calibration error <= 0.1,
     focus flicker <= 1/h, owner corrections falling. Guards: recall p95 < 250 ms, tick p95 < 100 ms.
  2. Pick ONE. Take the tunable whose signal is worst relative to its target, skipping any changed within
     selfmod.tune.min_days (fast 3, thresholds 7, slow 28) and any trial still open. If today already has
     selfmod.tune.per_day (1) changes, stop.
  3. Propose one value. Move it toward the research prior in section 2 (or along the signal's gradient when it
     already sits at the prior), inside its code range, at most selfmod.max_step of that range from now.
  4. Run the paired trial. Base and candidate on the same frozen inputs: a prompt through the blind judge,
     a tunable by an offline replay of the window scored on its signal. Nothing else changes during it.
  5. Apply only on a win. Promote when the candidate beats the base by selfmod.margin (0.04) and no guard
     signal is worse by more than rollback_margin (0.02), as a version carrying its evidence. Otherwise record
     the loss, keep the base, and do not try that tunable again for 2 x min_days.
  6. Watch for drift. For watch_runs and min_days after applying, compare the signal with the trial's numbers;
     a drop past rollback_margin or any rise in owner corrections rolls back to the previous version.
  7. Explain, every time (applied, rejected or rolled back). Write: what changed (old -> new), why (the signal,
     its trend, the trial result in plain words) and what to watch (the sign it worked, the sign it did not, the
     way back). Write it to the librarian's stream, publish it as a bus act (selfmod.explained) and add it as a
     dated entry to Stacks journals/librarian.md.
  8. Stay inside the box. Never touch anything outside TUNABLES and PROMPTS (budgets, gates, auto memories,
     safety lists, the voices' prompts), never two changes at once, and stop when F12 pauses or selfmod is frozen.
```

Example entry (journals/librarian.md):

```
2026-12-21 · mind.tau_minutes 30 → 36 (applied). Lucy's working set kept losing things she reached for a few turns
later: anticipation hit 0.24 against a target of 0.30, falling for 5 days. In a replay of last week it rose to 0.29 with tick p95 unchanged.
Watch: the hit rate should hold at 0.28 or more for 3 days; if owner corrections rise, I go back to 30 (v12).
```

**Suggested settings** (superseded Dec 14: no count limits, `min_days` 0, evidence pacing by `selfmod.tune.min_samples`; kept here as drafted) (in the owner's `selfmod.*`, outside `SCOPE`, so never self-tuned; adopted, plan 46 T3, with floors in code: `selfmod.PER_DAY_MAX` 1 and `MIN_DAYS`):
- `selfmod.tune.per_day` 1;
- `selfmod.tune.min_days` {fast 3, thresholds 7, slow 28}.

The existing `cooldown_days` 2 and `max_per_week` 2 bound all tunables at the time (both 0 since Dec 14). The class times come from §2.3: forgetting parameters can only show an effect after a retention interval.

---

## Sources

**Working memory**
- Cowan 2001, BBS: https://pubmed.ncbi.nlm.nih.gov/11515286/ ; Cowan 2010 overview: https://pmc.ncbi.nlm.nih.gov/articles/PMC2864034
- 4 vs 7 debate (2024): https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11259112/
- Oberauer focus of attention (2013 review): https://www.frontiersin.org/journals/human-neuroscience/articles/10.3389/fnhum.2013.00673/full
- Baddeley 2000, episodic buffer: https://pubmed.ncbi.nlm.nih.gov/11058819/

**Forgetting and ACT-R**
- Wixted & Ebbesen 1991 and the averaging critique: https://link.springer.com/article/10.3758/BF03211316 ; 2024 corpus analysis: https://link.springer.com/content/pdf/10.3758/s13423-024-02514-3.pdf
- Murre & Dros 2015, Ebbinghaus replication: https://pmc.ncbi.nlm.nih.gov/articles/PMC4492928
- ACT-R base-level learning and approximations: https://rd.springer.com/content/pdf/10.1007%2Fs42113-018-0015-3.pdf ; https://arxiv.org/pdf/1306.0125 ; d = 0.5 convention: https://mailman.srv.cs.cmu.edu/pipermail/act-r-users/2012-July/002149.html

**Spacing, retrieval practice and stability models**
- Cepeda et al. 2008, temporal ridgeline: https://pubmed.ncbi.nlm.nih.gov/19076480/
- Roediger & Karpicke 2006: https://psychology.ecu.edu/wp-content/pv-uploads/sites/216/2019/03/Roediger-Karpicke-2006.pdf ; Karpicke & Roediger 2007: https://pubmed.ncbi.nlm.nih.gov/20951630/
- FSRS: https://expertium.github.io/Algorithm.html ; https://borretti.me/article/implementing-fsrs-in-100-lines ; benchmark: https://expertium.github.io/Benchmark.html
- SuperMemo two-component model: https://www-v1.supermemo.com/archives1990-2015/articles/stability ; https://supermemo.guru/wiki/Stability

**Sleep, consolidation, replay and reconsolidation**
- Tononi & Cirelli 2014, SHY: https://pubmed.ncbi.nlm.nih.gov/24411729/ ; critique (Durkin & Aton): https://pmc.ncbi.nlm.nih.gov/articles/PMC5605801
- Diekelmann & Born 2010: https://www.nature.com/articles/nrn2762.pdf ; Tse et al. 2007, schemas: https://pubmed.ncbi.nlm.nih.gov/17412951/
- Joo & Frank 2018, replay: https://www.doi.org/10.1038/S41583-018-0077-1 ; awake replay and tagging (2025): https://pubmed.ncbi.nlm.nih.gov/40121166/
- Reconsolidation (prediction error, boundary conditions, critique): https://pmc.ncbi.nlm.nih.gov/articles/PMC7614440 ; https://discovery.ucl.ac.uk/10164630/1/1-s2.0-S0361923023000138-main.pdf ; https://link.springer.com/content/pdf/10.3758/s13423-022-02173-2.pdf

**Spreading activation, interference and attention**
- Collins & Loftus 1975 (DOI 10.1037/0033-295X.82.6.407): https://typeset.io/papers/a-spreading-activation-theory-of-semantic-processing-4e28t5lvm7 ; Hutchison 2003, priming review: https://www.montana.edu/attmemlab/documents/HutchisonPBRreview2003.pdf
- Fan effect: https://en.wikipedia.org/wiki/Fan_effect ; https://www.cmu.edu/dietrich/psychology/memorylab/publications/RederPLMchapter.pdf
- Interference and retrieval-induced forgetting: https://bjorklab.psych.ucla.edu/wp-content/uploads/sites/13/2016/07/Anderson_RBjork_EBjork_1994.pdf ; https://uwaterloo.ca/memory-attention-cognition-lab/sites/default/files/uploads/files/interference_theory_4_final_revised.pdf
- Global workspace and ignition: https://www.unicog.org/publications/DehaeneChangeux_ReviewConsciousness_Neuron2011.pdf ; https://pubmed.ncbi.nlm.nih.gov/32135090/
- Surprise and attention: https://ilab.usc.edu/publications/Itti_Baldi09vr.html ; https://pmc.ncbi.nlm.nih.gov/articles/PMC2860069
- Filtering, attenuation and zoom lens: https://pmc.ncbi.nlm.nih.gov/articles/PMC7106067 ; https://link.springer.com/content/pdf/10.3758/s13423-019-01692-9.pdf

**Concepts, analogy and learning**
- Gentner 1983: https://groups.psych.northwestern.edu/gentner/papers/Gentner83.2b.pdf ; SME 2025: https://www.qrg.northwestern.edu/papers/Files/QRG_Dist_Files/QRG_2025/gentner-forbus-2025-SME.pdf
- Prototype vs exemplar: https://lirias.kuleuven.be/bitstream/123456789/152268/1/vanpaemelps2006.pdf ; https://cocosci.princeton.edu/papers/devraj2024reconciling.pdf
- Levels of processing: https://psych205.stanford.edu/papers/CraikLockhart72.pdf ; https://pubmed.ncbi.nlm.nih.gov/12396643/
- Worked examples and expertise reversal: https://en.wikipedia.org/wiki/Worked-example_effect

**Bicameral mind (critique)**
- Cavanna et al. 2007: https://proquest.com/scholarly-journals/bicameral-mind-30-years-on-critical-reappraisal/docview/233307134/se-2 ; Block's review: https://philarchive.org/archive/BLOROJ-2

**Cited from knowledge, not fetched this session (verify before quoting exact values)**
- Anderson & Schooler 1991 (Psychological Science 2:396–408);
- Mattar & Daw 2018 (Nature Neuroscience 21:1609);
- Forbus, Gentner & Law 1995 (MAC/FAC, Cognitive Science 19:141);
- Rescorla & Wagner 1972;
- Pavlik & Anderson 2005 (spacing in ACT-R, Cognitive Science 29:559);
- Petrov 2006 (BLA approximation, ICCM);
- Yassa & Stark 2011 (pattern separation, Trends in Neurosciences);
- Treisman 1964;
- Wixted 2004 (Annual Review of Psychology 55:235);
- Carr, Jadhav & Frank 2011 (Nature Neuroscience 14:147).
