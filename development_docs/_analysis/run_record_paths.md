# Run record: paths analysis (method layer)

Deliverable: `../02_Paths_to_End_State.md`. Inputs: `paths_options_brief.md`, `lens_black.json`, `lens_green.json`, `lens_yellow.json`.

## Sizing
- **Rung chosen:** Green + Yellow + Black + referee.
- **Why:** it's a choice between genuine alternatives (four paths and five axes), and the outcome is reversible: documents feeding a TRD, no code committed. A full six-lens panel wasn't warranted, and the user asked not to "go crazy". There's no adversary, so no wargame.
- **White lens skipped:** the current-state document already serves as the facts inventory, with confirmed/unverified labels in its §6.
- **Red lens skipped:** low expected yield. The frame review covers framing concerns.

## Interrogation
The user was not available ("we will discuss later"), so everything below ran on flagged defaults:
- **Decision owner:** the user. The analysis recommends only.
- **Binding resource:** one developer's attention plus coding agents. This is an assumption.
- **Target horizon:** PRD M1–M3.
- **Blocked slots:** none. Nothing in this run is irreversible: the output is documents only. The two PRD deviations (Linux P0, Codex-first) were **not** defaulted into decisions. They are surfaced for sign-off (02 §2 Phase 0, 03 A2/A3).

## Lens isolation
The three lenses ran as separate agents with the same inputs. None saw another's output before the referee step.

## Referee: findings scored severity × likelihood at or above 12, with dispositions

| Finding | Score | Disposition | Where in the deliverable |
|---|---|---|---|
| B-1 the raw shell counted as managed | 20 | Resolved by Guardrail 1, Phase 2 labels, and M1 exit as the PRD gate | §3.1, risk 1 |
| B-2 the MCP server or Claude Bash treated as a broker | 20 | Resolved by `propose_action`-only writes (G-8), plus an explicit decision on dashboard tools | §2 Phase 2, risk 3 |
| B-8 (path D) provider hooks treated as a broker | 20 | Resolved: D rejected as the runtime | §1 |
| B-3 a library-only core observes rather than owns | 16 | Resolved by Guardrail 2 and G-3 (tmux windows owned by the spine) | §2 Phase 1, risk 2 |
| B-7 (path B) frozen library or two repos | 16 | Resolved: B not now | §1 |
| B-15 (path B) speculative contracts | 16 | Resolved: B not now; Guardrail 7 keeps the PRD shape inside A | §3.7 |
| B-16 (path C) port inflation | 16 | Resolved: C not now, revisit gated | §1 |
| B-14 (path A) the MCP branch merges first and shapes the broker | 15 | Accepted with mitigation. The user approved that branch's design; Phase 0 decision on pre-allowed dashboard tools; the future system-changing rule. | risk 3 |
| B-17 (path D) vendor state | 15 | Resolved: D rejected | §1 |
| B-4 M2 "done" claimed for macOS only | 12 | Resolved: wording kept as "macOS"; Linux deviation recorded | 01 milestone table, risk 6 |
| B-5 Linux P0 deferred without a waiver | 12 | Elevated: needs the user's sign-off | Phase 0, 03 A3 |
| B-6 provider terms unchecked; the adapter is Claude-shaped | 12 | Elevated: terms check in Phase 0, plus a decision point | §5, risk 7 |
| B-9 (path C) perf justifies a rewrite | 12 | Resolved: measure first | Phase 0 |
| B-10 daemon vs per-pane | 12 | Resolved by G-6 (library plus single dispatch writer), revisited at the Phase 0 decision point | §5, risk 8 |
| B-11 a fifth store | 12 | Resolved by Guardrail 4 | §3.4 |
| B-12 (path A) refactor regressions | 12 | Resolved by Guardrail 6 | §3.6, risk 5 |
| B-13 (path A) approval/run context mismatch | 12 | Resolved by Guardrail 3 and dispatch in its own window | §3.3, risk 4 |
| B-19 a mixed UI toolkit | 9 | Resolved by G-11: defer the toolkit | gated experiments |
| B-20 secrets in the new tables | 12 | Resolved by Guardrail 5 | §3.5, risk 9 |
| B-21 the success measure is undefined | 12 | Resolved: "done right" and "the right thing" checks per phase, with the PRD gates as exit | §2 |

**Pareto check:** no accepted change regressed a protected asset from Y-1..12. The native shell stays, propose-never-execute is kept as the default, the M2 slice is untouched and the tests are kept.

**Most likely misreading (Black):** counting the brokered Lazy command as "managed" while bypasses remain. This is addressed by Guardrail 1.

**Most dangerous misreading (Black):** treating the MCP server or provider hooks as a broker, so agent mutation ships labeled "governed". This is addressed by risk 3 and the `propose_action`-only rule.

**Decision:** go, as a recommendation. **Residual ambiguity:** medium. Three items are open with the user (the Linux waiver, provider terms, pre-allowed MCP dashboard tools), and the effort estimates are unverified.

## What this run surfaced that an ordinary review likely would have missed
- **In-flight work interacts with the long-term risk.** The F3 MCP dashboard tools being built today (and pre-allowed in the approved design) are the seed of the most dangerous misreading. This was flagged to the user, not silently changed: the design was user-approved.
- **The PRD deviations were made visible.** Linux P0 and Codex-first would otherwise have drifted into "deferred" without anyone signing off.
- **Effect-level checks per phase.** "You actually use it and it isn't slower" is separate from "the tests pass."

## Frame review
Not performed. It needs a reviewer outside this analysis. The question to put to them is recorded in 02 §4: is a governed executor the right first move, or would knowledge and recipes (M4) deliver more sooner?

## Deliverable leak check
Grep 02 for method vocabulary before handing over.

## Rejected along the way
- **Averaging the path verdicts.** The lenses split on A ("revise" from Black, "ship" from Yellow). The referee took A with Black's guardrails instead of averaging.
- **Recommending Codex-first to match the PRD literally.** Rejected because no evidence was gathered on Codex capability. It is left as the Phase 0 decision point.
