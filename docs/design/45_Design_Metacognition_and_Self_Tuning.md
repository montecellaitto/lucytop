# 45 · Metacognition and self-tuning (Beta 2 Phase A, Beta 3 Phase B)

**Status:** design, Dec 14. It follows the owner's rulings in 23 (Dec 14): the librarian is metacognition with its own stream; parameters self-tune through self-assessment; the method lives in the meta prompter and the librarian executes it; changes are slow and explained. Research: **45a** (neuroscience and psychology, with sources and evidence grades).
**Builds on:** 33 (the mathematics of the mind), 35 (selfmod, trials), 41/42 (Stacks), 44 (the readable mind).

> **Superseded in part by 51 / 23 (Dec 14):** (1) self-tuning is **continuous**, with no count limits: `selfmod.tune.per_day`, `max_per_week` and `cooldown_days` are 0, `min_days` is 0, and a tunable moves again once its last change has enough new samples to judge (`selfmod.tune.min_samples`); one change at a time, trials, `max_step`, code ranges, rollback and the freeze stay. (2) Strength and maturity counters are replaced by **two numbers per item, accessibility and confidence** (51 mechanism 4); the tuner's targets become those two numbers and the surprise thresholds (51 §5). (3) Anticipation becomes **forecasts** (51 mechanism 13), and surprise-gated perception moves to the centre (mechanism 1). (4) The Laws (48) come first, above this design.

## 1. What the owner gets
A mind that **gets better at its own job, slowly, in plain sight:**
- **The librarian, LucyTop's metacognition,** watches how well Lucy's and Luke's minds work. It says what it notices in its own stream, and adjusts the mind's settings one small step at a time.
- **Every change** is explained in its journal (`journals/librarian.md`), can be reverted in one key, and stays inside limits fixed in code.
- **The settings start from evidence,** not guesses. Wherever LucyTop can, it measures *this owner's* patterns instead of borrowing human constants.

## 2. The librarian as metacognition
- **Its own stream:** the third voice in Thoughts. In Beta 2 if it fits mind2; otherwise here.
- **What it writes there, in plain words:**
  - **assessments**, from the signals in §4: "Lucy recalled 6 things this hour and used 1; recall is too broad";
  - **reflections**, from dreaming's reflect, concept and coherence steps: "the disk-cleanup page now agrees with Tuesday's memory";
  - **its own changes**, from §3.
- **Readers:** Lucy and Luke read it (fenced as data). Only the librarian writes it.
- **No action on the machine.** Its acts are knowledge upkeep and self-tuning.
- **In Control:** a new **Metacognition** row in Knowledge shows each signal against its target (a sparkline, ✓ or ✗), the last change and what's coming up next. Enter opens the journal, `r` reverts and `o` freezes (owner doors, ⚠).

## 3. Self-tuning (executed by the librarian)
- **The method** is the "Self-tuning method" section of `config/prompts/meta_prompter.md`. It's owner-authored and protected from selfmod; the draft text is 45a §5. The librarian follows it:
  1. read the signals;
  2. pick **one** tunable;
  3. propose one value within its code range, at most `selfmod.max_step` away;
  4. run the paired trial;
  5. apply only on a win, as a version with its evidence;
  6. watch, and roll back on a drop;
  7. **explain every outcome**;
  8. stay inside the box.
- **Slow, by class:** fast parameters (gains, spread, attention fade, focus) move again only once the last change has enough new samples to judge (`selfmod.tune.min_samples`, per signal), so forgetting and gist changes, whose effect shows only after a retention interval, wait longest. There is no count or calendar limit (was: 3 / 7 / 28 days apart by class, and at most `selfmod.tune.per_day` (1) a day; removed Dec 14). These settings are `selfmod.*`, owner-only and never self-tuned.
- **Self-apply:** the new exception, recorded in 23. Previously a tunable candidate only became an owner draft. Now the librarian applies a trial winner itself, within the code range, as a `selfmod:<name>` version.
  - Freeze (`selfmod.enabled`), revert, restore and unfreeze stay the owner's doors.
  - Safety, budgets, providers, the guard, `memory.auto.*`, `tasks.gate.*` thresholds and `selfmod.*` are never in scope.
- **Trials for numbers:** `trial.py` gains an **offline paired replay**. The same logged window is replayed with the base and the candidate value, then scored on the tunable's signal. No LLM judge is involved, and nothing live changes during the trial.
- **Scope widening (code):**
  - `TUNABLES` takes non-unit ranges (minutes, days, counts) and a `stacks` root;
  - new tunables per 45a §2.2: `mind.tau_minutes`, `mind.working_set`, `mind.focus_core`, `mind.focus_enter`/`focus_exit`, `mind.edge_half_life_days`, `mind.window_seconds`, `memory.half_life_days` (or S₀), `memory.min_gap`, the maturity counts (replaced by accessibility and confidence, 51), `stacks.gist.*`;
  - the existing ranges are corrected per 45a §2.1.
  - The import-time scope check stays: a widened scope never loads unless the code says so.

## 4. Self-assessment signals
They already exist: anticipation hit (forecast hit after 51), working-set hit, reuse, near-duplicate and singleton shares, owner corrections, and recall and tick p95 (guards).

**New:**

| Signal | How it's measured | Target |
|---|---|---|
| Recall usefulness | share of top-3 recalled items used in the turn (`mark_used`) | ≥ 0.3 |
| Resurrection rate | archived items later needed (top-3 hit, or re-created at cos ≥ 0.85) | ≤ 2% |
| Gist adoption | gist memories recalled and used within 30 d | ≥ 50% |
| Hypothesis calibration | per confidence bin, \|confidence − confirmed rate\| | ≤ 0.1 |
| Established contradictions | established (after 51: high-confidence) memories contradicted within 30 d | ≤ 5% |
| False skips | weekly audit of 20 gate skips, shown to the owner | ≤ 5% |
| Focus flicker | A→B→A within 2 ticks | ≤ 1 an hour |

The targets are starting points. The tuner never lets a signal fall below its 7-day baseline by more than the rollback margin.

## 5. Model changes from the research (ranked; 45a §3)
| # | Change | Cost | Beta |
|---|---|---|---|
| 1 | **Measure the owner's need curve.** Log (age, uses, spacing, used?) at each recall, and fit exponential, power-law and ACT-R models. Every decay setting gets an owner-specific value. | small | 3 |
| 2 | **Memory stability grows with spaced use** (the S/R model behind FSRS and SuperMemo; in 51 this is accessibility: use that helped, spread over time). Memories you keep coming back to become permanent without pinning; one-offs fade sooner. Recall's recency uses R. Re-check invariants I8–I10. | code | 3 (now Beta 2, as 51's accessibility: build step 5) |
| 3 | **A focus core of about 4 inside the 40-item working set,** with ignition (enter at 0.6, top-4) and hysteresis (leave below 0.4), so focus doesn't flicker. The stream writes one "focus → X" line per change. It makes plan 44's focus card exact. | code | 3 (44 ships the simple focus first) |
| 4 | **Surprise as well as novelty.** The gate also passes input outside the `norm:<job>` p10–p90 or with a changed identity field. At most 10 consecutive skips, and at least one real call a day. Injection gain scales with surprise (Treisman's attenuation), so routine collector noise stops flooding attention. | code | **Beta 2** (owner, Dec 14, decision 2 below; was 3), and in 51 the centre of perception (mechanism 1). The gate's logic changes; its thresholds stay the owner's. |
| 5 | **Revise a page only when it's recalled *and* contradicted or outdated** (reconsolidation). A small mismatch is edited in place; a big one becomes a new section or page. Established content needs two mismatches. | tiny | **folded into Beta 2's coherence step** (it's a stricter guard, not new scope) |
| 6 | **Homeostatic downscaling of soft edges during dreaming** (proportional, per node), plus contingency weighting (PMI) for co-occurrence. The calendar half-life becomes a 30 d backstop. Hubs stop dominating. | code | 3 |
| 7 | **A spaced gist rule:** 3 uses on ≥ 3 distinct days within 30 d. | config | **Beta 2** (a default value) |
| 8 | **Analogies must share structure:** a `like` statement is accepted only with ≥ 2 aligned relations, which the `because` names. | code | 3 |

## 6. What we do not copy (45a §4)
- human capacity and time constants;
- retrieval-induced forgetting;
- the distortions of human reconsolidation;
- decay of trusted facts;
- emotion as salience;
- synaptic homeostasis as settled biology;
- cosine numbers from neuroscience;
- the bicameral mind beyond metaphor;
- any claim that the voices are conscious.

## 7. Decisions for the owner
| # | Decision | Recommendation |
|---|---|---|
| 1 | The recall recency half-lives (`knowledge.*`, protected) may self-tune as ACT-R's decay d, within 0.3–0.7: a narrow exception | Yes, after change #1's fit is in |
| 2 | Change #4 alters the novelty gate's logic (adds surprise). The gate's thresholds stay yours. | Yes |
| 3 | Fold #5 and #7 into Beta 2 now (a stricter guard and a default value) | Yes |

## 8. Build order (Beta 3; starts now on separate files, never slowing Beta 2)
1. **Signals and logging:** the new signals, plus the need-curve logging (#1).
2. **Self-tuning:** the meta prompter method, trial replay for numbers, `TUNABLES` widened, self-apply with explanations, the journal, and the Control Metacognition row.
3. **Model changes:** #2 stability, #3 focus core, #6 downscaling, #4 surprise, #8 structure-mapping.
4. **Release checks:** invariants re-proved, e2e, a tester run, and a 2-week watch of the signals on the owner's machine.
