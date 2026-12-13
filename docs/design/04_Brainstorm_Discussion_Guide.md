# LucyTop → Meta-Controller: Brainstorming Discussion Guide

**Date:** December 10, 2026 · **Use:** a working document for one or more open discussion sessions. Write in it directly.
**Background (skim before the session):** [01 Current State](01_LucyTop_Current_State.md) · [02 Paths](02_Paths_to_End_State.md) · [03 Open Questions](03_Open_Questions_for_TRD.md) · [PRD](Universal_Meta_Controller_PRD.md)

This guide is for **generating and shaping ideas**, not deciding. Decisions get recorded in 03 and later in the TRD. Each theme has:
- a starter question
- prompts to push further
- seeds: ideas already floating around, which may be wrong
- a blank space to capture what comes up

## How to use it

- Pick 2–3 themes per session rather than all of them. Suggested first session: **themes 1, 2 and 4**.
- In a theme, go wide before going deep: list ideas without judging, then mark the promising ones with ★ and the ones to drop with ✗.
- If something turns into a decision, move it to the decision capture table at the end.

---

## Theme 1: What does a great day with this tool look like?

**Starter:** walk through a real workday. Where would the controller have saved time, prevented a mistake or answered a question you couldn't?

Prompts:
- What are the three tasks you do on this Mac most often that involve "I know what I want but not the exact command"?
- When did you last copy a command from somewhere, hesitate before pressing Enter, and wish you could see what it would touch?
- What do you look up repeatedly (ports, services, Docker state, logs) that the machine should just remember?
- Which LucyTop panel do you actually open daily, and which ones never?

Seeds:
- "Free port 5432 safely": find the owner, propose a stop, review it, run it, record it.
- "What changed since yesterday?": a diff of services, listeners and installed apps.
- "Why is the fan loud?": correlate CPU, processes, Docker and logs, then explain.

Capture:
| Idea | ★/✗ | Notes |
|---|---|---|
| | | |

---

## Theme 2: The governed command, and what it should feel like

**Starter:** the recommended first build is a command the model proposes, you review and edit, approve, and the controller runs and records. What should that feel like so you'd actually use it, not route around it?

Prompts:
- Where should review happen: inline in Lazy Terminal, in a separate plan pane, or a popup?
- What's the minimum you need to see before approving: argv, cwd, target files, "what could go wrong", an undo option?
- Which keys? Something like `a` approve, `e` edit, `x` reject, `p` pause. What's muscle-memory compatible with tmux and your shell?
- How should "this ran outside the controller" be shown for raw shell commands, without nagging?
- What should never need approval, such as read-only checks? Who decides that list?
- When a command is risky, what does a *useful* warning say, versus a noisy one?

Seeds:
- Approvals that expire in about 60 s, and are invalidated by any edit.
- A dry-run or preview where it's trustworthy (`rm` → list the files; `mv` → show the destination).
- "Approve once for this exact command in this folder today" as a scoped approval.

Capture:
| Idea | ★/✗ | Notes |
|---|---|---|
| | | |

---

## Theme 3: Agents in the room (F3 Claude, F4 Claude, Lazy, future Codex)

**Starter:** there are now several model-driven surfaces. What role should each one play, and how do they share what they know?

Prompts:
- Should F3 Claude ever *act*, or only investigate, explain and propose?
- How is F4 (plain Claude) different from F3 (LucyTop-aware)? Is one enough?
- Should Lazy Terminal and F3 share memory, so a finding in one is visible in the other?
- When two agents propose conflicting actions, what happens?
- What would make you trust an agent's proposal faster: citations to evidence, past success of the same recipe, a dry run?
- Where does Codex fit? A second opinion, a fallback when Claude is rate-limited, or a different job entirely?

Seeds:
- Every agent proposes into one queue (`propose_action`). Only you approve.
- A shared "evidence board" of facts with source and freshness that every agent reads.
- A "second opinion" button that sends the same proposal to another provider for critique.

Capture:
| Idea | ★/✗ | Notes |
|---|---|---|
| | | |

---

## Theme 4: Memory and learning: what should it remember?

**Starter:** the PRD wants the environment, not the chat, to get smarter. What would you want it to remember after a month of use?

Prompts:
- Which facts about this Mac are "stable" (hardware, OS) versus "check every time" (listeners, Docker)?
- What should a "recipe" be for you: a saved command with parameters, a checklist, a script?
- Should saving a recipe be explicit ("save this"), suggested ("this worked 3 times, save?"), or automatic?
- How should notes like "DNS breaks after sleep" be captured, quickly from any pane?
- What should it *forget*, or never store (client names, tokens, certain folders)?
- Should Machine.md and the YAML config stay human-edited documents, or become views of the database?

Seeds:
- Lazy's `optimize` already clusters past requests into reviewable recipes, so that could be the recipe seed.
- A "replay without the model" mode for recipes that have been validated.
- A personal glossary: your names for things ("the API box" = this container).

Capture:
| Idea | ★/✗ | Notes |
|---|---|---|
| | | |

---

## Theme 5: Views and the controller panel

**Starter:** the PRD describes a meta-controller panel (operations, plan, activity, processes, context, LLM, knowledge, resources, governance, settings). Which of these do you actually want to look at, and when?

Prompts:
- Which existing F2 panels would you swap out for controller views (pending actions, recent events)?
- Is a status line enough ("2 pending · 1 running · LLM idle"), or do you want a full panel?
- Mouse or keyboard: what has to stay clickable?
- Should views be configurable in YAML (panel order, columns), now that config is moving there?
- Would you use a timeline view of everything that happened today?

Seeds:
- F6 rail shows controller status, and a new key opens the full controller panel.
- Events pane = the current Activity Feed, upgraded with action IDs and status colors.
- "Explain this row" on any table, sending the selection to F3 Claude as context.

Capture:
| Idea | ★/✗ | Notes |
|---|---|---|
| | | |

---

## Theme 6: Boundaries, safety and trust

**Starter:** what would make you *stop* using this tool? Design against that first.

Prompts:
- What's the worst thing it could do on this Mac? On a work machine?
- Which folders, services or apps are off-limits, always?
- Are you comfortable with an agent pane having its own shell (today's F3/F4)? Under what conditions?
- What's an acceptable emergency stop: a key that pauses everything, kills owned processes, or both?
- Is a throwaway folder enough for experiments, or do you want containers or VMs for unknown code?

Seeds:
- A visible "managed / observed / unmanaged" badge on every pane.
- A protected-paths list in YAML that the broker refuses to touch without a double confirmation.
- A daily audit summary: what ran, who proposed it, what changed.

Capture:
| Idea | ★/✗ | Notes |
|---|---|---|
| | | |

---

## Theme 7: Beyond this Mac (later, but shape it now)

**Starter:** where should this be in a year?

Prompts:
- Remote hosts over SSH: which machines, and what would you do on them?
- Linux: a real need, or a PRD default? Which distros and hosts?
- Would colleagues use it? What would they need: install script, docs, a safe default config?
- GUI apps: which ones do you wish you could drive from the keyboard?
- Voice: useful, or a gimmick for you?

Capture:
| Idea | ★/✗ | Notes |
|---|---|---|
| | | |

---

## Provocations (to break assumptions)

Use these when the discussion gets stuck in the expected answer.
- What if there were **no dashboard** at all, only a shell and a controller that answers questions with views on demand?
- What if every command you type (not just agent proposals) went through the controller, with zero added latency for safe ones?
- What if the first release had **no LLM** in the loop, only recipes and governed commands, and the model came later?
- What if LucyTop's knowledge (recipes, machine facts) were the product, and the terminal UI just one client?
- What if F3 Claude were the *only* agent and Lazy Terminal became a plain governed shell?
- What would you build if you had to ship something useful in **one week**?

---

## Decision capture

Move anything decided here. Then update [03_Open_Questions_for_TRD.md](03_Open_Questions_for_TRD.md) or the decision log.

| # | Decision | Why | Owner | Date | Revisit when |
|---|---|---|---|---|---|
| | | | | | |

## Parking lot

Good ideas that are out of scope for now.

-
