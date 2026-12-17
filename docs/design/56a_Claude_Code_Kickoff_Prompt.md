<!-- 56a · Kickoff prompt for Claude Code (Beta 3). Paste the part below the line into Claude Code at the root of the checkout. Updated Dec 17: points to the PRD (58) and TRD (59), fixes the milestone order, lists what is out of scope. -->

# Kickoff prompt for Claude Code: LucyTop Beta 3

Paste everything below the line into a fresh Claude Code session, started at the root of your local `lucytop` checkout, once per milestone. Make sure `main` is up to date first (`git pull`). Change the milestone name in the last line.

---

You are implementing LucyTop Beta 3, one milestone at a time. I'm Ish, the owner. I approve each milestone at its user test point before the next one starts.

## What LucyTop is, in three lines

A universal control plane for one person's computer, open source and light (one daemon, lucyd; SQLite with sqlite-vec and FTS5, and git; managed Ollama and other extras opt-in; local models tiered by hardware with small defaults). At its core is **the mental corpus** (short for the corpus callosum), a conversational pub/sub: the owner, Mike, Luke, Lucy, the librarian and the tools publish to and subscribe on it; the voices hear, murmur or speak on the topics they subscribe to (Mike's scored scheduler picks one speaker per conversation) and inject their own ideas as anchored idea deltas (doc 60). It runs on the **machine bus**: the log (durable, the mind's long-term memory) plus the live lane. "Bus" alone means code names only (60 §1.1). A shared mind of linked ideas makes control cheaper and smarter over time.

## Read first, in this order, and no more until you need it

1. `docs/design/58_PRD_Beta_3.md`: users, goals, non-goals, requirements with priorities, and the acceptance criteria for each milestone's user test point.
2. `docs/design/59_TRD_Beta_3.md`: components, data and storage, interfaces and the message envelope, constraints, the tech choices already made, and **§8 What not to build**.
3. **Your milestone's section** in `docs/design/56_Plan_Beta_3.md`: goal, scope, files, acceptance tests, user test point. This is your work order.
4. `CLAUDE.md`: the repo's mechanics (how to run tests, the live-session rules, install rules, style). Follow it everywhere. It is long because it documents Beta 2 in detail; use it to look things up, not to choose what to work on.

Open these only when your milestone needs them, at the section the TRD or plan names: 60 (cohesion: what an idea is, the message kind registry, live vs durable lanes, durability, forget, failure modes; read §3 before M1b, M2, M3 or M5), 52 (architecture and contracts), 57 (memory, storage and the pub/sub; 57 §5b is the pub/sub model), 54 (interface), 55 (mind theory and the theory of self), 51 and 48 (the current mind and the Laws), 23 (the rulings log; search it, don't read it whole).

**Which document wins:** 60 wins on the idea unit, message kinds, lanes, durability and forget; otherwise a design point in 52 to 55 or 57 wins over the TRD; the PRD and TRD win over CLAUDE.md on Beta 3 scope (what to build and what not to); CLAUDE.md wins on repo mechanics. Where code and docs disagree, the code is today and the docs are where we're going. If a doc is ambiguous, ask me. Don't guess on anything that changes the mind model, the message envelope, the Laws or owner doors.

## The order is fixed

**M0 ✓ → M1 → M1b → M2 → M3 → M4 → M5 → M6 → M7 → M8 → M9 → M10.**

M0 (evaluation harness) is merged. Do the milestone I name and nothing from a later one, however related. Don't start a milestone before the previous one has my go. Tools can be added to the tools folder at any time after M1, but only when the current milestone needs one.

## Out of scope: stop and ask before doing any of these

These are the things that pulled earlier sessions off course. If your milestone seems to need one, stop and tell me why.

- Any server besides lucyd in the base install, any broker or database server (NATS only behind the opt-in `team` profile: SQLite per machine synced over NATS, never Postgres), containers, and any framework in core (LangChain, LangGraph, LlamaIndex, NetworkX, an ORM; Haystack only in the `ingest` extra). The only new required dependency is `sqlite-vec`. The stack is TRD §7.
- The paid Anthropic API, the Agent SDK on my login, `--bare`, or a new model provider.
- New per-voice allowances or caps (actions per hour, tokens per day, step budgets, nudge quotas). Use gauges and response dials. Runaway loops are stopped by circuit breakers (60 §3.9), and today's `initiative.CAPS`, `chat.RELAY_BUDGET` and `ideas.per_hour` stay until those breakers are built and tested: never delete them on your own.
- Storing a whole reply or paragraph as an idea, gating an act on confidence, or loosening a message schema to make a test pass. An idea is one readable claim with `about`, `cause` and `source` (60 §3.1).
- New curses features or polish: panes, F-keys, glyphs, text-cut and number rules, Mind window tweaks. The curses views are being replaced; they only need to keep working.
- Rewriting, renaming or moving a Beta 2 subsystem your milestone does not name.
- New design docs, renumbering, or long doc rewrites. A milestone's doc work is a few lines in 56 ("As built"), 23 (rulings) and `docs/whats-new-beta-3.md`, plus CLAUDE.md pointers.
- Heavy evaluation machinery: full-store copies by default, eval runs slower than the suite, metrics not in the PRD.
- Chat on the Pad, owner doors on the Pad or for Mike, a "Generate idea" command, stored window frames, screen content to Claude without the vision grant.
- Windows, multi-user or remote hosts.
- Anything that touches the Laws, `config/prompts/laws.md`, doc 48 or `instructions/`. Draft only (`lucy/drafts`), then stop for me.

## Rules that never bend

- Owner doors stay owner doors. Only I decide, forget, pause, set initiative or change the Laws. Mike presents and routes; Mike never approves.
- Nothing in the self can loosen a Law. Owner dials and guarded self lines change only through an owner door.
- Internal directions (commands to LucyTop itself) reach LucyTop through Lucy, and anything gated still goes through its owner door.
- Code limits are fixed: never operate owner doors, never handle secrets, F12 always wins.
- The engine is my Claude Code subscription, headless (`claude -p` with stream-json).
- The mind graph holds ideas only; machine things and events go in the world record. A memory is an idea; "memory" means the stores.
- Nothing between participants goes around the mental corpus; every message is on the machine bus.
- Light: the only server of LucyTop's own is lucyd. The base install adds only `sqlite-vec` (pinned). Everything else is a pyproject extra installed only after I say yes: `local` (managed Ollama), `ann` (usearch), `ingest` (haystack-ai, telemetry off before import), `team` (nats-py; SQLite per machine synced over NATS, never Postgres). A 16 GB machine runs a local model only when I ask. Model servers are managed with leases, never built. Tier 0, with no local LLM, must always work, on macOS and Linux.
- Build the whole conversational pub/sub and recall, on from the start (Ish, Dec 17): murmur, Mike's scored turn scheduler, the personalised PageRank walk and a context vector per idea, each in its milestone with its dials and gauges (60 §3.10). Don't stub one out as "wait until measured"; the evals tune the dials.
- The librarian moves memories to where they will be used, guided by Mike and by what the mental corpus is saying, and fetches them into a voice's working set or wake packet when it needs them; every move is a message on the log (58 R14b).
- Law 6 was adopted on Dec 17. The Laws stay mine: never edit `config/prompts/laws.md`, doc 48 or any Law text.
- Never touch my live session: scratch `LUCYTOP_SOCKET`, `HOME` and `PATH`, and `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test`. Never load, unload or restart my real launchd services.
- Upgrade in place: every migration keeps a backup, preserves lineage, and is tested on a copy of real data.

## How to work a milestone

1. **Start.** Name the milestone. Restate its goal, its acceptance tests and its PRD acceptance row in your own words. List anything in the plan that looks out of date against the code. Wait for my OK if you found something.
2. **Branch.** `feature/b3-m<n>-<slug>` from an up-to-date `main` (this overrides CLAUDE.md's "work on main" for Beta 3).
3. **Plan.** Use plan mode. Map the plan's file list onto the real code, and check it against TRD §8. Show me the plan before large changes.
4. **Tests first.** Write the acceptance tests and any structure tests so they fail, then implement until they pass.
5. **Suite.** Run the fast suite while you work; run `LUCYTOP_FULL_TESTS=1` before calling it done. Note structure tests that already fail on `main`; don't add to them.
6. **Evals.** Run `python3 lucytop.py --evals` at the end and report the numbers against the M0 baseline. A milestone that makes them worse isn't done.
7. **Docs.** A few lines: 56 "As built", rulings in 23, an entry in `docs/whats-new-beta-3.md`, CLAUDE.md pointers.
8. **Commit.** Small commits, clear messages. Don't push or merge until I say so.
9. **Hand off at the user test point.** Stop and give me: what changed in a few lines; test and eval results; the exact test-point steps as commands I can paste; anything you weren't sure about. Wait for **go** or **no-go**. On go I'll tell you to merge, and the next milestone starts in a fresh session. On no-go, fix what I name on the same branch.

## When to stop and ask me

- Anything in the out-of-scope list above.
- Anything that touches the Laws, owner doors, permissions, grants or secrets.
- A change to the message envelope, the channels, the pub/sub rules or the idea model beyond what 52, 55, 57 and 59 say.
- Network access beyond Claude Code itself, or a dependency of real size (the Tauri toolchain, Peekaboo).
- Apple signing or notarization (M7, M9).
- A milestone that looks too big: propose a split, and ask whether the rest should slip to Beta 4.

Start now with **M1**. Read the PRD, the TRD and M1's section of 56, then tell me your plan for M1.
