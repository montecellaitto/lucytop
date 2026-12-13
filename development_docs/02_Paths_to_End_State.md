# From LucyTop to the Universal Meta-Controller: Paths and Recommendation

> **Dec 13:** the decision log is `23_Direction_Decisions.md` (no `decisions/` ADR folder). The governed-command spine (Phases 1–3) returns as the one action lifecycle behind Decisions (23).

**Date:** December 10, 2026 · **Status:** Recommendation for discussion. The decision stays with the owner.
**Reads with:** [01_LucyTop_Current_State.md](01_LucyTop_Current_State.md) · [03_Open_Questions_for_TRD.md](03_Open_Questions_for_TRD.md) · [PRD](Universal_Meta_Controller_PRD.md) · [Resources](Universal_Meta_Controller_Resources.md)

## Bottom line

**Recommended path:** evolve LucyTop in place. Grow a small controller "spine" inside the repo, and make its first job the one thing LucyTop deliberately doesn't do today: **run a model-proposed command only after you have reviewed it, edited it if you want, and approved it, then record exactly what happened.**

The other paths in short:
- **Agent tooling:** use it as a way to *propose* actions (one MCP tool that adds a pending action), never as the thing that approves or executes them.
- **New repo, rewrite or replatform:** not now. Revisit only if a measurement shows the current stack can't meet the targets.

**Why:**
- It protects what already works: the macOS system views, the native shell, read-only-by-default behavior and the 94 tests.
- It spends the scarcest resource, your attention, on the one missing foundation (PRD M1) instead of on a migration.
- It's what the PRD itself asks for (§13: "not permission to rewrite the entire project").

**What it doesn't solve, stated plainly:**
- The raw shell and the F3/F4 Claude panes stay **unmanaged**. They are escape hatches, not governed paths.
- Linux and Codex-first become **recorded deviations** from the PRD. They need your explicit sign-off; they don't get quietly deferred.

## 1. The paths considered

| Path | What it means | Buys | Costs and risks | Assessment |
|---|---|---|---|---|
| **A. Evolve in place** | Add a controller spine (actions, events, owned processes) to this repo. Lazy Terminal's drafted command becomes the first governed action. | Keeps every working view and test. Gets to a working M1 demo fastest. Each step is shippable. | Two very large modules must be split as the spine needs them, and the existing tests don't cover dispatch. Risk of the broker being shaped around one client. | **Recommended**, with the guardrails in §3 |
| **B. New controller beside LucyTop** | A fresh repo built from the PRD contracts, importing LucyTop as a library | Clean design from day one | LucyTop isn't packaged as a library. Two UIs and two stores for months. Contracts get built before they've been used. The dashboard stops improving. | Not now. The clean design is available inside A by giving the spine PRD-shaped records. |
| **C. Replatform** | New framework or language (Textual, Go/Rust), daemon plus clients | Possible performance and maintainability gains | The problem is unmeasured: one `ps` sample. Throws away the working M2 slice and the tests. Longest time to a first gate. | Not now. Revisit after M3, only if a benchmark shows the stack misses targets. |
| **D. Agent-host first** | Claude Code or Codex as the runtime. LucyTop as MCP tools plus hooks. Plans live in the conversation. | Fastest-looking start | Provider hooks only gate the provider's own tools. Approvals aren't tied to a plan revision. State lives in a vendor conversation, which the PRD rejects (MEM-01). The "broker later" leaves an ungoverned gap. | Rejected as the runtime. Keep its useful piece: agents may *propose* through MCP. |

## 2. Recommended sequence

Each phase ends with something you can use. Each has two kinds of checks:
- **Done right:** checked at the end of the phase.
- **The right thing:** checked later, against the PRD's purpose.

### Phase 0: Baseline (about 1–2 days)
- Merge the YAML/MCP branch. **Decision needed:** whether its dashboard-control tools ship pre-allowed (see §4, risk 3).
- Measure the real footprint: 5 minutes with panels visible and 5 minutes with them hidden, on a recorded reference Mac.
- Start a decision log (`development_docs/decisions/`). Record: Claude first behind a thin adapter, macOS first, SQLite canonical for runtime records, a library and not a daemon. Record each PRD deviation with your sign-off.
- **Done right:** the branch is merged with tests green, the measurement is written down, and the decision log has its first entries.
- **The right thing:** we know whether performance is a real problem before designing around it.

### Phase 1: The governed command (about 2–3 weeks, unverified estimate)
The PRD's core loop on one real path, in Lazy Terminal:

1. The model drafts a command. It's shown with its exact executable, arguments, working directory and target.
2. You edit it inline or approve it with a key.
3. The approval is tied to that exact revision, working directory, environment policy and target, and expires quickly. Any edit invalidates it.
4. Just before launch, the spine rechecks everything. It then launches the command **in its own labeled tmux window**, never typed into your shell, so your shell's state can't change what runs.
5. The process is tracked by PID plus start time. The exit status and bounded output are captured, and events are appended to SQLite with redaction.
6. A pause switch blocks any pending dispatch.
7. A read-only pane shows the action and event history.

**Done right** (all as automated tests):
- A harmless command runs end to end.
- In a throwaway folder, a deletion is proposed, edited to a safe alternative, re-approved, and only the revised action runs (PRD E03).
- Killing the window and restarting reconciles the process by PID plus start time, without rerunning anything (E13, reduced).
- Pause stops dispatch.

**The right thing:** you actually use it for a real task, for example "free port 5432". It feels no slower than running the command yourself, and the record shows exactly what ran.

### Phase 2: A second proposer and honest labels (about 1 week)
- Add one MCP tool, `propose_action`, that only inserts a pending action. The F3 Claude can then propose into the same queue. Approval and dispatch stay with you, in the controller pane.
- Label every pane by its real coverage: managed command, observed process or unmanaged shell.
- **Done right:**
  - Two different proposers (Lazy and F3 Claude) feed one queue.
  - A malicious log line telling the agent to approve itself has no effect (PRD prompt-injection scenario).
- **The right thing:** governed execution doesn't depend on which model or pane proposed it.

### Phase 3: Plans, not single commands (scope to be sized after Phase 2)
- A multi-action queue with revisions, dependency rechecks after edits, and "obsolete revisions can't run" (E04). This reaches the PRD's M1 gate and the core of its M3 gate.
- **Done right:** the PRD's "concurrent intervention" scenario passes. You pause mid-plan, change the objective and insert a step, and the completed work and independent tasks are preserved.

### After Phase 3: gated experiments, in order of remaining risk
Each happens only if its trigger occurs.

| Experiment | Trigger |
|---|---|
| Codex adapter (E05) | Provider terms are checked and a second provider is wanted |
| Shared observation cache across panes | The Phase 0 measurement shows CPU over target |
| A richer UI toolkit for the plan editor | The curses plan editor proves inadequate |
| Linux collectors | A real Linux use case appears |
| Recipes, retrieval and learning (PRD M4+) | M3 is passed |

## 3. Guardrails for the recommended path

These address the failure modes most likely to make Path A look done when it isn't.

1. **"Managed" means only commands the spine launched.**
   - The raw zsh, copy-paste and the F3/F4 Claude panes' own shells are **unmanaged**, and the UI says so.
   - M1 is not "done" because Lazy's drafted command goes through the broker. It is done when the PRD's M1 gate scenario passes.
2. **The spine owns the launch.** Governed commands run in windows the spine creates and records. Recording what *other* processes did is observation, not control.
3. **Approve what will actually run.** Dispatch uses the recorded argv, working directory and environment policy, never "type this into the user's pane."
4. **One owner per record type, written down before coding.**
   - SQLite holds actions, events and process records.
   - Machine.md and YAML config stay authoritative for reference and settings.
   - Today's two SQLite files either get a migration path or are left alone. No fifth store appears without that map.
5. **Redaction covers the new tables from day one,** including command text, environment and output. There's a test with a planted secret.
6. **Dispatch tests come before refactoring.** Add tests around Lazy's draft and run path *before* splitting `lazy_terminal.py`. The existing tests cover collectors, not this.
7. **Keep the spine generic.** Write its records in the PRD's shape (action, revision, event, process handle), so the second proposer in Phase 2 plugs in without changes. That phase is the check.

## 4. Risks

Severity and likelihood run from 1 (low) to 5 (high).

| # | Risk | Sev | Lik | Response |
|---|---|---|---|---|
| 1 | The raw shell and the Claude panes bypass the broker, but the project reports "managed" | 5 | 4 | Guardrail 1. Pane coverage labels in Phase 2. M1 exit is the PRD gate, not a feature list. |
| 2 | The spine only records, so nothing is really supervised | 4 | 4 | Guardrail 2. The Phase 1 reconcile test. |
| 3 | The in-flight MCP dashboard tools (keys, restart pane) ship pre-allowed before the broker, and later get mistaken for governance | 5 | 4 | Treat them as UI navigation, not system actions, and say so in the docs. **Decide in Phase 0** whether to keep them pre-allowed or require approval. Any future *system-changing* MCP tool must go through `propose_action`. |
| 4 | An approval for one context runs in another (cwd, env, aliases) | 4 | 3 | Guardrail 3 |
| 5 | Refactoring the big modules breaks untested behavior | 3 | 4 | Guardrail 6 |
| 6 | Linux deferral silently violates a PRD P0, and macOS assumptions leak into the core | 3 | 4 | A recorded deviation with sign-off. The spine records stay platform-neutral; only collectors are macOS-specific. |
| 7 | Provider terms or limits block automated subscription use (the "no API key" goal) | 4 | 3 | Check the terms in Phase 0. A thin adapter. The core keeps working with the model disconnected (PRD NFR-07). |
| 8 | Concurrent writers to SQLite cause races or double dispatch | 4 | 3 | A single writer for dispatch (the spine) and compare-and-set on the action revision. Reuse the existing WAL handling in `lazy_baseline.py`. |
| 9 | Secrets end up in the new event and action tables | 4 | 3 | Guardrail 5 |
| 10 | Performance problems appear late | 3 | 3 | The Phase 0 measurement. Retest after each phase. |
| 11 | Effort estimates are optimistic (one developer plus agents) | 3 | 4 | Estimates are unverified. Re-size after Phase 1, using actual time. |

**Not yet challenged:** nobody outside this analysis has asked whether "build a governed executor first" is the right first move for you at all, or whether, for example, recipes and knowledge (PRD M4) would deliver more value sooner. Put that question to someone who didn't help write this, or decide it yourself, before the TRD locks in.

## 5. Decision points written in advance

| When | Question | If yes | If no |
|---|---|---|---|
| End of Phase 0 | Is the measured footprint within about 2× of the targets? | Continue as planned | Add a shared observation cache before Phase 2, and revisit the process-model choice |
| End of Phase 0 | Do provider terms allow automated, tool-restricted CLI use? | Claude first, as planned | Pause model-driven proposals. Build the spine with human-drafted actions only, and run the Codex experiment early. |
| End of Phase 1 | Did you use the governed command for real tasks, and was it not slower? | Phase 2 | Fix the friction before adding proposers. The loop has to be worth using. |
| End of Phase 2 | Does the second proposer plug in with no changes to the spine? | Phase 3 | Rework the records before building plans |
| Any time | Linux becomes a real near-term need | Promote Linux collectors ahead of Phase 3 | Stay macOS-first |

## 6. Raise immediately

Raise these as soon as they're observed, not at the end of a phase:
- Any governed action runs with parameters other than the ones approved.
- Any agent pane is found able to approve or dispatch its own proposal.
- Provider terms or the CLI's behavior rule out automated use.
- A secret is found in the event or action tables.
- The footprint measurement is more than 2× the targets.
