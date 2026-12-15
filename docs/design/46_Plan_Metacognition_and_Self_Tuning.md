# Plan 46: Metacognition and self-tuning (Beta 3)

> **For agentic workers:** use superpowers:subagent-driven-development. Steps use checkbox syntax.

> **Superseded in part by 51 / 23 (Dec 14):** (1) **pacing is evidence, not counts or calendar:** `selfmod.tune.per_day`, `max_per_week`, `cooldown_days` and `min_days` are 0; a tunable moves again once its last change has enough new samples to judge (`selfmod.tune.min_samples`, per signal). One change at a time, trials, the margin, `max_step`, code ranges, rollback and the freeze stay. (2) Strength, stability and maturity counts give way to 51's **accessibility and confidence** (mechanism 4, Beta 2 build step 5), which absorbs T6; the tuning targets become those two numbers and the surprise thresholds. (3) The anticipation-hit signal becomes **forecast hit** (mechanism 13). (4) T8's PMI co-occurrence is replaced by 51's associations learned from prediction (mechanism 2, build step 6), and the co-occurrence window is retired.

**Goal.** The librarian assesses how well the mind works and tunes it, slowly and with explanations. The mind model gains the research-backed changes.

**Spec:** design 45, the research in 45a (priors, ranges and signals in §2, the method draft in §5), and the owner rulings in 23 (Dec 14: self-tuning, "slowly and explain", "the librarian is meta cognition").

**Architecture.** No new process. Everything runs inside the librarian, which is already the only embedder and dreamer:
- signals are computed from existing tables plus one new need-curve log;
- tuning reuses selfmod (versions, revert, checkpoints) and trial.py;
- explanations reuse the `librarian` stream (Beta 2, plan 44 T1), the bus and Stacks (`journals/librarian.md` through plan 42's writer).

**Priority.** Beta 2 (plans 42, 44, fw2, fw3) wins every file. Phase A runs on files disjoint from them now. Phase B starts after `beta-2` is tagged.

## Global Constraints
- **Self-apply is a new exception** (owner, 23). Only names in `TUNABLES` (code) apply themselves, within code ranges, at most `selfmod.max_step` per change.
- **Never in scope:**
  - safety, budgets, providers and the guard;
  - `memory.auto.*`;
  - the `tasks.gate.*` thresholds;
  - `selfmod.*`;
  - `knowledge.*`: until the owner confirms 45 §7 #1, and then only ACT-R d within 0.3–0.7.

  The import-time scope check stays.
- **Pacing** (`selfmod.tune.*`, owner-only, outside SCOPE, floors in code):
  - one change at a time; a tunable moves again only when its last change has enough new samples to judge (`min_samples`, per signal);
  - no count or calendar limit (was: fast 3 days apart, thresholds 7, forgetting and gist 28, at most `per_day` 1 change; removed Dec 14, 23).
- **Owner doors:**
  - `selfmod.enabled` false freezes self-tuning;
  - revert, restore and unfreeze are the owner's doors (⚠).
- **Every outcome is explained.** Win, loss, rollback and skip each get a plain sentence in the librarian stream, a `selfmod.explained` bus act and a dated entry in `journals/librarian.md`.
- **Nothing acts on the machine.**
- **Test budget:** cap of 22 new test functions, parametrized, no wording tests. Invariants I8–I10 and I21 are re-proved in the existing invariant tests, not in new files.

## Review Focus
1. **Too little history:** a fresh install has under 7 days of signals, so the tuner proposes nothing, says why once, and never divides by zero.
2. **A trial on an empty or flat replay window:** no win means no change, and the outcome is explained.
3. **Freeze in the middle of a trial:** the trial is discarded and nothing applies.
4. **A signal regresses after a promotion:** the rollback applies exactly and is explained; it is never retried until the rollback has enough new samples to judge (was: within `min_days`).
5. **Clock skew or a long sleep:** pacing counts stored samples, not wall time, so a long sleep never makes a change look judged (was: a 28-day class never applies twice in a day).

## Tasks

### Phase A (now; files disjoint from Beta 2)

**T1 Signals and the need-curve log.**
- **Files:** `knowledge/signals.py` (new); a need-curve table in `mind.sqlite3`; tests in `tests/knowledge/test_signals.py`.
- **Signals:**
  - the existing ones: anticipation hit (forecast hit after 51), working-set hit, reuse, near-duplicate and singleton shares, owner corrections, recall and tick p95;
  - the new ones from 45 §4: recall usefulness, resurrection, gist adoption, hypothesis calibration, established contradictions, false skips (a weekly sample of 20 for the owner) and focus flicker;
  - each with its 7-day baseline and target from config (`signals.*`).
- **Need-curve log (#1):** one row per recalled top-3 item (age, uses, spacing, used?). The `recall.py` call site is one line, added after 42 T4a merges.
- **Fit:** exponential, power-law and ACT-R fits, `signals.fit()`, offline and bounded.
- **Tests (4):** each signal on a seeded store, parametrized; too little history; the fit on a synthetic curve recovers d; the log is bounded and pruned.

**T2 Trial replay for numbers.**
- **Files:** `knowledge/trial.py`.
- **Interface:** `replay(name, base, candidate, window) -> Result`. It replays the logged window with each value, scores both on the tunable's signal and compares them pairwise. There is no LLM, and nothing live changes.
- **Tests (3):** a known-better candidate wins; a flat window means no win; it is deterministic.

**T3 TUNABLES widened and self-apply.**
- **Files:** `knowledge/selfmod.py`.
- **TUNABLES:**
  - non-unit ranges (minutes, days, counts);
  - a `stacks` root;
  - the new names from 45 §3 (`mind.tau_minutes`, `working_set`, `focus_core`, `focus_enter`/`focus_exit`, `edge_half_life_days`, `window_seconds`, `memory.half_life_days`, `min_gap`, maturity counts (replaced by accessibility and confidence, 51), `stacks.gist.*`);
  - existing ranges corrected per 45a §2.1.
- **Self-apply:** a replay winner applies as a `selfmod:<name>` version with its evidence attached, paced by class. A drop past the rollback margin reverts and is explained.
- **Security:** `security.json` is re-recorded add-only (SCOPE widening); listed in the Beta 3 security summary.
- **Tests (5):**
  - out-of-range or over-step values are refused;
  - a non-TUNABLE name is refused, the never-in-scope roots included;
  - pacing by evidence (`min_samples`; was per class and per day);
  - freeze blocks it, and revert restores exactly (I21);
  - a rollback on regression.
- **Per-task review.**

**T4 The method and the explanations.**
- **Method:** `config/prompts/meta_prompter.md` gains the "Self-tuning method" section from 45a §5. The text is owner-authored: show the exact text to the design partner, and land it only on their OK. Protected from selfmod.
- **Explainer:** `knowledge/explain.py` (new). One sentence per outcome (old → new, why, what to watch). It writes the librarian stream, the `selfmod.explained` bus act (narratives) and `journals/librarian.md` (through `stacks.write`, author librarian, dated entries, append-only).
- **Tests (3):** every outcome kind explains, parametrized; the journal is append-only; masking.

### Phase B (after `beta-2`)

**T5 Control's Metacognition row.**
- **Files:** `ui/sections/knowledge.py`.
- **Row:** each signal against its target (a sparkline, ✓ or ✗), the last change and what's next. Enter opens the journal; `r` reverts and `o` freezes (⚠, owner-only). In click_map.
- **Tests (1):** the row and its keys, parametrized.

**T6 Memory stability (#2).**
- **Files:** `knowledge/memory.py`, `recall.py`.
- **Change:** S grows with spaced use, and R drives recall recency. Re-prove I8–I10 in the existing invariant tests.
- **Now (51, Dec 14):** absorbed by accessibility (use that helped, spread over time) in Beta 2 build step 5.
- **Tests (2).**

**T7 The focus core (#3).**
- **Files:** `knowledge/mind.py`, `attention.py`.
- **Change:** about 4 items in the core, entering at 0.6 and top-4, leaving below 0.4. One "focus → X" stream line per change. Plan 44's focus card reads it.
- **Tests (2).**

**T8 Homeostatic downscaling and PMI (#6).**
- **Files:** `knowledge/dream.py`, `mind.py`.
- **Change:** a proportional per-node downscale step in dreaming. Co-occurrence edges are weighted by PMI. The calendar half-life becomes a 30-day backstop.
- **Tests (1).**

**T9 Structure-mapping analogies (#8).**
- **Files:** `knowledge/grammar.py`, `facts.py`.
- **Change:** a `like` statement is accepted only with at least 2 aligned relations, and its `because` names them.
- **Tests (1).**

**T10 Surprise in the gate (#4). Built only after the owner confirms 45 §7 #2.**
- **Change:**
  - input outside the norm p10–p90, or with a changed identity field, passes;
  - at most 10 consecutive skips, and at least 1 real call a day;
  - injection gain scales with surprise.
- The thresholds stay the owner's.
- **Tests (1).**

**T11 Release checks.**
- Invariants re-proved, e2e step `metacognition` (a scratch replay → a self-apply → an explained journal entry → revert), a tester run, `--audit` with a self-tune check, docs and CLAUDE.md.
- Then a 2-week watch of the signals on the owner's machine.

## Order
- **Phase A:**
  - T1, T2 and T4's explainer are disjoint, so they run in parallel.
  - T3 comes after T2.
  - T4's journal writes wait for 42 T5's writer on main, and the method text waits for the design partner's OK.
- **Phase B:** T5 → {T6, T7, T8, T9} (T7 after plan 44 lands) → T10 (on the owner's yes) → T11.
- **Per-task review:** T3, T6 and T10. The rest are reviewed at phase merge.

## File overlap with Beta 2 (42/44 win)
- `recall.py`: the one-line need-curve hook waits for 42 T4a.
- `stacks.write`: used, not changed.
- `mind.py` and `attention.py`: Phase B only.
- `meta_prompter.md`: plan 42 does not edit it (T12 edits lucy.md and luke.md only).

## Amendment: Phase A and the two decisions join Beta 2 (Dec 14; owner: "yes to both and add them before the next release"; recorded in 23 line 671)

- **Phase A (T1–T4) is Beta 2.** It starts when plan 42 Set 1 lands. The method text still goes to the design partner before it lands.
- **T10 surprise in the gate moves to Beta 2 as T10a.** It runs after Phase A's T1, on gate files only.
  - Input outside the norm p10–p90, or with a changed identity field, passes the gate.
  - `tasks.gate.max_skips` is 10, with at least one real call per 24 h (floors in code).
  - Thresholds stay owner-only, and `tasks.*` stays protected.
  - **Tests:** one parametrized test: "same line, different port" passes; a pure repeat is skipped; the skip cap holds.
  - Per-task review.
- **Recall recency carve-out, in T3.**
  - `TUNABLES` gains `knowledge.half_life_days.<kind>`, with code ranges from 45a: default 7–90, memory 14–180, episode 2–30. A kind not listed falls under default.
  - The scope check allows exactly these keys under `knowledge` and nothing else. It is tested as a case in T3's refusal table.
  - The method skips a tunable whose signal has too few samples, so these keys don't tune until the need-curve fit has data.
- **Beta 2 checklist additions:**
  - the SCOPE widening and the carve-out go in the security summary;
  - a self-tuning dry run on a scratch copy shows one explained journal entry;
  - `--audit` lists self-applied tunables as an exception (a `selfmod_tune` entry in `EXCEPTIONS`, which needs the version, the evidence and the explanation row).
- **Test cap:** 22, with T10a's test counted.
