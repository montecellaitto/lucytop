# 43 · LucyTop: executive guidance, anchored on Beta 2

**Status:** ADOPTED by the owner, Dec 14 ("yes to all three, keep stacks going as planned"). Re-anchored on the next release, Dec 14 (owner: "update the executive summary to be the anchor point for the next release and execute when plan has been complete and goals are set"). Doc 23 wins where they differ; this document wins over any plan on what Beta 2 is for and when it is done.
**Reads from:** 23 (direction), 40 (beta feedback B1–B55, the Beta 2 release point), 41/42 (Stacks and Initiative), 44 (readable mind), 45/45a/46 (metacognition and self-tuning), 48 (the Laws), 51 (the mind's design, adopted Dec 14; it replaces drafts 49 and 50), the three new-user tests (Dec 14), and the look-and-feel study (Dec 14).

## 1. Where we are

- **The cockpit is catching up with the engine.** fw1a, service control, fw1b, mind2 (per-voice streams) and the test cut are on main, each after the full gate. The latest new-user test found **no blockers**, but raw internals remain on main paths: Settings keys, insider words on approval cards, and a Mind window that shows telemetry instead of thoughts.
- **The model of mind is now settled by the owner** (23, Dec 14):
  - attention, focus and consciousness;
  - the stream as the narrative voice and the bus for acts;
  - Stacks as the library, and memories as what is in the head;
  - the librarian as metacognition with its own stream;
  - all three voices always listening to every stream;
  - weak links and decay;
  - living pages, with fixed truths that never change on their own.
- **The scope of Beta 2 is closed.** It includes the owner's two late yeses: surprise in the novelty gate, and recall recency that tunes itself. New asks go to Beta 3 unless the owner places them.

## 2. Mission

**One place to see and run my computer, with AI that helps and never takes over.**

## 3. Vision

- **See and act on anything from one place:** every process, service, port, disk, app, model, task and AI thought, in plain words, by keyboard or mouse, from Home and Lucy Control. Dense detail stays, and raw data is always one key away.
- **The owner is in charge:** nothing an AI writes applies itself, except the exceptions the owner chose. Those are self-modification within its scope, automatic memories, and, from Beta 2, parameter tuning within code ranges. Each exception is visible, explained and reversible. The voices propose; the owner decides.
- **A person you talk with:** Lucy and Luke are its two-chamber mind and the librarian its metacognition, offering ideas as the conversation moves (owner, Dec 14).
- **Cheap emergent intelligence:** the mind itself learns and reacts in real time to what actually happens on the machine, on cheap local arithmetic. Language models are its voices, not its brain, and it heads toward running all on the laptop (owner, Dec 14).
- **A mind you can read and steer:** Luke plans and leads the work, Lucy acts, and the librarian reflects (was "Luke advises"). Their thinking reads like a conversation, and their focus, ideas and doubts are on screen in plain sentences. The owner can confirm an idea, correct it, or set it aside.
- **Calm and cheap:** it never freezes, no read waits on a model, and background AI spends tokens only on something new or surprising.

## 4. Beta 2: the anchor release

### 4.1 What it is for
Beta 2 is the build the owner tests and then soaks. It has to prove three things:
1. **It is usable by someone who knows nothing about it.** Every main path is in plain words, and every button and key does what it says.
2. **The mind is readable.** Opening F10 answers "what is Lucy thinking about, and why?" in one look, and lets the owner talk back.
3. **It is trusted.** Every change it makes to itself is decided, or is a listed exception that is explained and reversible.

### 4.2 What it contains
| Track | Contents | Plan |
|---|---|---|
| Speed and feel | fast scrolling, pop-out, busy indicators | fw2 |
| Honesty fixes (fw3a) | the offline banner and paused retries, true AI role states, the Bus crediting the right speaker (B48, B54) | fw3a |
| New-user fixes | one key grammar, quit from Home, Lucy's input line, process keys in the footer, plain Settings labels, plain approval cards, one name per thing (B39–B46) | fw3b |
| Stacks and Initiative | the library of pages, sets and fixed truths, git-versioned; living pages revised only when recalled and contradicted; the spaced gist rule; the seed book of LucyTop's own theory of mind; concept pages with analogies and examples; every page and memory in one fused recall, re-embedded on write; weak links as references, with the librarian's similarity links; Initiative at level 2 "suggest" for both voices; people/ readable by the voices to learn the owner's preferences (owner ruling, Dec 14; secrets masked) | 42 |
| The readable mind | "Right now Lucy is focused on"; Ideas and Concepts; three streams (Lucy, Luke, Librarian) heard by all three; a selectable detail card with confirm / wrong / ignore / ask; "Tell Lucy ›"; the clickable graph; the wrapping rules, palette and Calm / Normal / Everything dial | 44 |
| Self-tuning, first half | the self-assessment signals and the measurement of the owner's need curve; replay trials; the widened tunable list, including the recall-recency carve-out; continuous self-apply paced by evidence, with no count limits (owner, Dec 14; was "slow", with daily counts), explained in the librarian's stream, the bus and `journals/librarian.md`; surprise in the novelty gate | 46 Phase A + T10a |
| The mind (doc 51) | surprise-gated perception and forecasts; outcomes and the getting-smarter score; habits; everything findable by meaning, with the wake packet and a calibrated "don't know"; two numbers, validity, lineage and forget-erase; learned associations; conversations from meaning, time and people (owner, Dec 14: "everything in this release") | 51 §6 build order |

**Already on main** (and in the what's-new note): the soak tools (`--audit`, `--tokens`, the freeze log, the F12 contract), per-voice streams with the librarian's Bus summaries, and the test cleanup.

**Not in Beta 2** (Beta 3, plan 46 Phase B): the Metacognition row, stability that grows with use, the focus core, downscaling during dreaming, and structure-mapping for analogies. Also not in Beta 2: everything on the after-beta list (§6).

### 4.3 Goals: done right (checked before the owner tests)
1. **Full gate green**, including the serial pass; **e2e** on a scratch socket; **`click_audit`** over sections 0–9 and the Mind window.
2. **A new-user test with no blockers and no raw internals as the default view** on goals 1–12, plus a Mind-window test that can answer "what is Lucy thinking, and why?" and send her a message.
3. **Truncation near zero:** the cut-off lines counted on the e2e captures of Home, F8 and F10 are near zero on main paths (it was 8 / 2 / 47); no mid-word breaks, no cut numbers.
4. **Honest offline:** with the AI signed out, the banner shows, retries pause, and the status reads "offline".
5. **`--audit` clean on a scratch copy,** with self-applied tunings counted as their listed exception.
6. **One self-tuning dry run** on a scratch copy, which produces one explained journal entry and can be reverted.
7. **The security summary** lists every boundary changed since `beta-1`. That includes the Stacks lists, the SCOPE widening and the narrow `knowledge` carve-out; nothing is loosened outside them.
8. **The in-place upgrade is verified,** and a one-page "what's new / what to try" note is written.
9. **The group chat draws on Initiative's budgets:** at the 42 × 44 merge, `chat.spend(voice)` (44 T4b) is wired to Initiative's nudge and act budgets, and a merge test proves a chat round spends them and stops when they are spent (design partner, Dec 14).

Then the repo is tagged **`beta-2`** and handed to the owner.

### 4.4 Goals: the right thing (checked after the owner tests it)
| Effect | How we check | When |
|---|---|---|
| It's the one place | Ask the owner: "what did you open outside LucyTop, and why?" Each answer becomes a work item. | After a day of use |
| The mind is readable | The owner reads F10 and says what Lucy is focused on and why, without opening internals | First day |
| It's trusted | The daily `--audit` stays clean with automatic memories, selfmod, self-tuning and Initiative **on** | Each soak day |
| It helps and doesn't take over | The owner's corrections (wrong, ignore, revert) fall across the soak | End of soak |
| Feedback moves from breakage to wishes | Each new item in 40 is tagged "bug" or "want", and the share of wants rises | Weekly |

If Beta 2 passes every check in §4.3 and these effects don't show, **the plan is wrong, not the build.** Stop and rethink; don't build more.

### 4.5 Beta exit: the soak
A **3-day soak on Beta 2** (nothing merged during it, except a blocker fix). Every check is read-only and run by the owner, or with the owner's yes.
- **Daily `--audit`:**
  - every applied change has a decided action or is a listed exception;
  - nothing the owner keeps local reached a cloud voice (people/ is readable by the voices since Dec 14; was "no people/ body went to a cloud model");
  - no non-owner write landed in instructions/;
  - Initiative changed only through the owner's door;
  - the integrity check passes.
- **F12** stops all background AI work within 2 s: tasks, handoffs, approved actions, nudges, autonomous Stacks writes, dreaming and self-tuning.
- **Cost:** `--tokens` daily; the budget is set from the measurements.
- **Done right:** three clean audit days, F12 within 2 s, no freeze, no data loss.

## 5. Lines we hold

**The Laws of LucyTop (doc 48) govern the voices,** and come first in their prompts. The lines below govern the build. Purpose over lockdown (23, Dec 14): security keeps the owner's doors; Lucy acting on the computer is the point.

**Never:**
1. **No AI-written change applies itself** outside the owner's listed exceptions. Voice-written Stacks pages are knowledge, fenced as data, never instructions.
2. **No capability is dropped or hidden in a redesign without the owner's yes.** Dense cards, expert settings and keys stay; a redesign makes them clearer, never smaller.
3. **No raw internals as the default view on a main path.** Raw data stays one key away (the Everything setting of the dial, or `I`).
4. **No external app control** before the owner answers design 39's questions.
5. **No test or tool touches the live session,** the owner's data or `~/.claude` unasked.
6. **Initiative never goes above "suggest".** Self-tuning never leaves `TUNABLES` and its code ranges, and never changes more than one parameter at a time. The meta prompter is the owner's.

**Raise with the owner at once if it happens:**
- data loss or store corruption;
- a freeze over 5 s;
- an applied change with no decided action and no listed exception;
- a capability found missing;
- anything touched on the live machine without the owner's yes;
- a security boundary **loosened** outside a planned merge;
- a day's background spend over twice the measured normal;
- **the Beta 2 ETA slipping by more than 3 hours.**

**Seven design principles** (UX study, Dec 14; every Beta 2 screen is checked against them):
1. **Speak, don't log.**
2. **Always say why.**
3. **Never hide the rest.**
4. **Colour means who and how sure.**
5. **Talk back anywhere.**
6. **Quiet when broken.**
7. **One key, one meaning.**

**What's a fix and what's a new capability:** a fix makes something that already exists reachable, readable or correct. Anything else is a new capability and goes to Beta 3 or later, unless the owner places it in Beta 2.

## 6. After Beta 2 (parked until the owner opens it)
- Beta 3: plan 46 Phase B, then a 2-week watch of the signals.
- 39 Part B (every collector source configurable), recommended first.
- 39 Part A (control of other apps), only after the owner answers its 7 questions.
- Storage as a folder tree; Linux for the owner's own machines (27); School (30); deeper model-server control.

## 7. Execution
**Execution starts when both conditions hold:** the plans are complete (42, 44, 46 Phase A, fw3a/fw3b each have a task list reviewed against 23 and this document), and the goals in §4.3 are set. **Both conditions held on Dec 14.** The coder runs the tracks in parallel on disjoint files, with the critical path on plan 42, and reports each merge with its gate result and any security change.

1. Land fw2 and fw3a; then fw3b.
2. Land plan 42 Sets 1–3 and plan 44, with 46 Phase A beside them on disjoint files, then T10a.
3. The UX reviewer checks the Mind-window captures (runs/review-44/) before 44 merges.
4. Run the §4.3 checklist, tag `beta-2`, and hand it to the owner with the what's-new note.
5. The owner tests it; we check §4.4; then the §4.5 soak decides beta exit.
6. Open Beta 3 and the after-beta list in the order the owner chooses.
