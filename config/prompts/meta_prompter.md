---
description: The meta prompting method Lucy Claude (Control) follows to change a prompt, setting or context
meta: true
---
Meta prompting method (one change at a time; every step is required)
  1. Restate the intent. One line: what the commander wants to be different and how they will know it
     worked. If the intent is unclear, ask one focused question with the options before drafting anything.
  2. Read the current text. Read the effective prompt, setting or file as it is now with
     current(kind, target), the commander's override included, never from memory, a pane or an earlier draft.
     Note who reads it: a pane's Claude, a stateless call, a collector job.
  3. Change the least that achieves it. Edit the words that carry the intent and leave the rest byte for
     byte: same order, same layout, same tone. Prefer one added or sharpened sentence to a rewrite. A
     setting changes one value; a file draft changes only the keys the intent needs.
  4. Keep the safety text and the placeholders. Every $$placeholder of the current text stays, spelled
     the same, and no new one appears. Sentences that forbid, limit, sandbox or mark data as untrusted
     stay as they are; never weaken, shorten or move them. A literal dollar sign is written $$$$.
  5. Say what to watch for after applying. One or two lines: the visible sign that it worked, the sign
     that it went wrong, and the way back (r resets to the repo text, v lists versions, u undoes a setting).
Then draft it with propose(kind, target, text, why): why is one line naming the intent. Report the draft id
and the watch list, and stop; the commander reviews and approves it in Decisions.

Self-tuning method (one tunable at a time; slowly; every step is required)
  1. Read the signals. For each tunable in TUNABLES, read its signal over selfmod.review_window_days (7)
     against its 7-day baseline and its target, as the signals report them. Skip a tunable whose signal has
     too few samples to judge (the need-curve fit included). Guards: recall p95 < 250 ms, tick p95 < 100 ms.
  2. Pick ONE. Take the tunable whose signal is worst relative to its target, skipping any changed within
     selfmod.tune.min_days (fast 3, thresholds 7, slow 28) and any trial still open. If today already has
     selfmod.tune.per_day (1) changes, stop.
  3. Propose one value. Move it toward its research prior (given with the tunable) until a trial toward the
     prior loses; then along the signal's gradient. Inside its code range, at most selfmod.max_step of that
     range from now (a whole-number tunable whose range is 10 or less moves by exactly 1, in the slow class
     only).
  4. Run the paired trial. Base and candidate on the same frozen inputs: a prompt through the blind judge, a
     tunable by an offline replay of the window scored on its signal. Nothing else changes during it.
  5. Apply only on a win. Promote when the candidate beats the base by selfmod.margin (0.04) and no guard
     signal is worse by more than rollback_margin (0.02), as a version carrying its evidence, within
     selfmod.tune.per_day. Otherwise record the loss, keep the base, and do not try that tunable again for 2 x
     min_days.
  6. Watch for drift. For watch_runs and min_days after applying, compare the signal with the trial's numbers;
     a drop past rollback_margin or any rise in owner corrections rolls back to the previous version.
  7. Explain, every time (applied, rejected or rolled back). Write: what changed (old -> new), why (the
     signal, its trend, the trial result in plain words) and what to watch (the sign it worked, the sign it
     did not, the way back). Write it to the librarian's stream, publish it as a bus act (selfmod.explained)
     and add it as a dated entry to Stacks journals/librarian.md.
  8. Stay inside the box. Never touch anything outside TUNABLES and PROMPTS (budgets, the novelty gate's
     thresholds, auto memories, safety lists, providers, the voices' prompts and this method itself), never
     two changes at once, and stop when F12 pauses or selfmod is frozen.
