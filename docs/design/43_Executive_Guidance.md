# 43 · LucyTop: executive guidance

**Status:** ADOPTED by the owner, Dec 14 ("yes to all three, keep stacks going as planned"), recorded in 23. Doc 23 wins where they differ.
**Reads from:** 23 (direction), 16 (end state), 31 (paper), 37 (performance), 39 (external control), 40 (beta feedback), 41/42 (Stacks), the guide, and the first new-user test (Dec 14).

## 1. Where we are

- **The engine is far ahead of the cockpit.** In five days LucyTop gained a collector, history, bus, journal, gateway, Decisions, F12 pause, task runner, knowledge library, memories, a state of mind, model control, service control and a rebuilt Home and Control. That's about 49,000 lines and over 2,200 tests (coder's gate report, fw1s).
- **The first beta day was about the basics, not missing power.** Clicks didn't work, the stage-1 views had been dropped and had to be restored, tiles went stale under "LIVE", and raw errors and JSON reached the screen. The AI had no onboarding. Of 38 feedback items, nearly all are about seeing and reaching things.
- **The dense machine dashboard is the strongest part.** The new-user test answered "what is my computer doing" in one to three actions.
- **The beta's scope grew three times in two days,** each time by the owner's choice (23).

**The lesson:** the beta is a test of the control plane first. Everything else serves that.

## 2. Mission

**One place to see and run my computer, with AI that helps and never takes over.**

## 3. Vision

- **See and act on anything from one place:** every process, service, port, disk, app, model, task and AI thought, in plain words, by keyboard or mouse, from Home and Lucy Control. Dense detail stays, and raw data is always one key away.
- **The owner is in charge:** nothing an AI writes applies itself, except the exceptions the owner chose (selfmod within its scope, automatic memories). Each of those is visible and reversible. The voices propose; the owner decides.
- **AI voices that know this machine:** Lucy and Luke share one state of mind, memories and the Stacks notebook, built from what the machine actually shows. They notice, explain and suggest, and their thinking can be read like a conversation.
- **Calm and cheap:** it never freezes, no read waits on a model, and background AI spends tokens only on something new.

## 4. The way forward

### Phase 1 · Usable (now). This is the main effort and wins any contention.
- **Contents:**
  - fw1b: the readable Mind window and chat views, Lazy compact, guidance, and the new-user findings B20–B38;
  - fw2: fast scrolling, pop-out, busy indicators.
- **Done right:**
  - one new-user test run at the end of the phase finds **no blockers and no raw internals as the default view on goals 1–12**;
  - the owner says "usable" after a day of use;
  - every owner item B1–B38 is closed, or deferred **by the owner**;
  - the full gate is green.
- **Note:** the test persona runs with the AI signed out, so it checks the cockpit, not the voices. The owner's own use covers the voices.

### Stacks and Initiative, as the owner ruled
These are built **after fw1b** (23), on separate files, in parallel with fw2, with the safety amendment of Dec 14: voice-written pages are always fenced as data, and only the owner writes standing instructions. If they compete with Phase 1 for anything, Phase 1 wins.

### Phase 2 · Trusted = beta exit
A **3-day soak on the finished build** (nothing merged during the soak, unless it fixes a blocker). Every check is read-only and run by the owner, or with the owner's yes. Nothing touches the live session unasked.
- **Daily audit (one saved query):**
  - every applied change (settings, prompts, files, services, processes, models) has a decided action, or is one of the owner's exceptions, journaled;
  - no people/ page body was sent to a cloud model;
  - no non-owner write landed in instructions/;
  - Initiative changed only through the owner's door;
  - the store's integrity check passes.
- **F12:** stops all background AI work within 2 s: tasks, handoffs, approved actions, initiative nudges, autonomous Stacks writes and dreaming. The collector, Lazy, Lucy and Control keep running (23).
- **Cost:** measure the actual tokens per day for background work and for Lucy and Luke. Then set the budget from the measurements (37's figures are estimates, not limits).
- **Done right:** three clean audit days, F12 within 2 s, no freeze, no data loss.

### After the beta (parked, not planned)
Each item opens only when the owner opens it:
- 39 Part B (every collector source configurable), recommended first;
- 39 Part A (control of other apps), only after the owner answers its 7 questions;
- Linux for the owner's own machines (27);
- School (30);
- deeper model-server control.

## 5. How we'll know it's the right thing

| Effect | How we check | When |
|---|---|---|
| It's the one place | Ask the owner after the soak: "what did you open outside LucyTop, and why?" Each answer becomes a work item. | End of Phase 2 |
| It's trusted | The daily audit stays clean while automatic memories, selfmod and Initiative are **on**. | Each soak day |
| Feedback moves from breakage to wishes | Each new item in 40 is tagged "bug" or "want", and the share of wants rises. | Weekly |

If both phases pass and these effects don't show, **the plan is wrong, not the build.** Stop and rethink; don't build more.

## 6. Lines we hold

**Never:**
1. **No AI-written change applies itself** outside the owner's listed exceptions. Voice-written Stacks pages are knowledge, fenced as data, never instructions.
2. **No capability is dropped or hidden in a redesign without the owner's yes.** The parity audit (fw1a) is the baseline list. Dense cards, expert settings and keys stay; a redesign makes them clearer, never smaller.
3. **No raw internals as the default view on a main path.** Raw data stays one key away, and every setting stays editable, with a description and units.
4. **No external app control** before the owner answers design 39's questions.
5. **No test or tool touches the live session,** the owner's data or `~/.claude` unasked.
6. **Initiative never goes above "suggest", and selfmod never widens its scope,** except by the owner.

**Raise with the owner at once if it happens:**
- data loss or store corruption;
- a freeze over 5 s;
- an applied change with no decided action;
- a capability found missing;
- anything touched on the live machine without the owner's yes;
- a security boundary **loosened** outside a planned merge (planned changes are reported at each merge, as today);
- a day's background spend over twice the measured normal.

**What's a fix and what's a new capability:** a fix makes something that already exists reachable, readable or correct. Anything else is a new capability. It goes on the after-beta list, unless the owner places it in the beta.

## 7. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| 1 | Adopt the mission and vision | Yes |
| 2 | Two phases, with Phase 2's soak as beta exit | Yes |
| 3 | Freeze the beta's scope after Stacks and Initiative (you can still add anything you choose) | Yes |

**If no answer arrives:** Phase 1, Stacks and Initiative continue, because they're already ruled in 23. The soak and beta exit wait for your yes.

**A dissent you should know about:** an outside reviewer judged that the AI-mind work has outrun the control plane, and recommended deferring Stacks and Initiative until Phase 1 passes. I kept your ruling, because they're built on separate files and Phase 1 wins any contention. Deferring them is your call.

## 8. Next steps

1. Land fw1b, then fw2. Build Stacks and Initiative after fw1b, in parallel with fw2.
2. Rerun the new-user test at the end of Phase 1.
3. The owner uses LucyTop for a day and calls it usable or not.
4. Run the 3-day soak with the daily audit and the cost measurement.
5. Decide beta exit, then open the after-beta list in the order the owner chooses.
