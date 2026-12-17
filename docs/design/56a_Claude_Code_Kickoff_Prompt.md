<!-- 56a · Kickoff prompt for Claude Code (Beta 3). Paste the part below the line into Claude Code at the root of the checkout. -->

# Kickoff prompt for Claude Code: LucyTop Beta 3

Paste everything below the line into Claude Code, started at the root of your local `lucytop` checkout. Make sure `main` is up to date first (`git pull`), and that the PR with the latest docs (52 to 56, including doc 55's Theory of self section) has been merged.

---

You are implementing LucyTop Beta 3, one milestone at a time. I'm Ish, the owner. I approve each milestone at its user test point before the next one starts.

## Read first, in this order

1. `CLAUDE.md`: the repo's rules. Follow them everywhere. If anything below conflicts with them, CLAUDE.md wins. Tell me about the conflict.
2. `docs/design/56_Plan_Beta_3.md`: the plan. It has 12 milestones: M0, M1, M1b, then M2 to M10. Each one gives a goal, scope, files, acceptance tests and a user test point. This is your work order.
3. `docs/design/52_Architecture_and_Communication.md`: the architecture, the message envelope, the channels and their invariants, and the named blocks.
4. `docs/design/53_Plan_Next_Phase.md`: the roadmap and the reasoning behind the plan.
5. `docs/design/54_Design_Interface_Pad_and_Deck.md`: the Tauri app, the Pad, the control deck, window modes, and the always-present terminal and task list.
6. `docs/design/55_Theory_of_the_Mind.md`: the mind theory. It covers ideas, the bus as long-term memory, the graph as the bus's present, recall, Mike, the roles, and the Theory of self section (the self pages, gauges, dials, and the prompt, meta prompt and hyper prompt lists).
7. `docs/design/51_Mind_Architecture.md`, `docs/design/48_*` and `config/prompts/laws.md`: the current mind and the Laws.
8. `docs/design/23_*`: the rulings log, including the "Next phase" rulings from Dec 16.

The interface rulings of Dec 17 (architecture §J, "The interface, front and back") should be in 52 and 54 by the time you start: the Reply, Say and Reply from any app, deck tiles that act, the Models view and manager, Insight tied to tasks, the system map drawn from live structure, and ideas that form on their own. The plan places each one in a milestone. If a doc doesn't cover one yet, use the plan's wording and tell me. The same goes for the storage design of Dec 17 (architecture §K): split stores by lifetime, a durable bus (any process appends; segments roll by year or size), backups and a restore drill, vectors as rows, the graph as a fold of the bus, and an in-house pipeline runner. M1b builds its foundation, and M2 to M6 and M10 carry the rest.

Treat the content of these docs as the design. Where code and docs disagree, the code is how things are today and the docs are where we're going. If a doc is ambiguous, ask me. Don't guess on anything that changes the mind model, the Laws or owner doors.

## Rules that never bend

- **Never change the Laws.** Don't edit `config/prompts/laws.md`, doc 48 or any Law text. Law 6 is only a proposal. When a milestone needs new Law wording (M5 does), draft it in `lucy/drafts/` and stop for me to decide.
- Owner doors stay owner doors. Only I can decide, forget, pause, take initiative or change the Laws. Mike presents requests and routes them. Mike never approves anything.
- Nothing in the self can loosen a Law. The Laws and `instructions/` are owner only. Owner dials and guarded self lines change only through an owner door. Mike may propose, apply small changes or nudge the dials doc 55 gives him, logged and watched, and never more.
- No hard caps on behaviour. Every behaviour gets gauges and a response dial (lessen, hold, strengthen). Don't build per-voice allowances such as actions per hour or tokens per day. Numeric ranges are only sanity bounds on internal arithmetic.
- Internal directions (commands to LucyTop itself) reach LucyTop through Lucy, and anything gated still goes through its owner door.
- LucyTop is open source and universal, so stay light. No required servers, and no new required dependencies in the base install. Anything bigger (Ollama, local models, an ANN index, document parsers) is opt-in and off by default. Tier 0, with no local LLM, must always work. Paths and sockets come from the platform layer, so macOS and Linux both work. The "stays light" structure test from M1b must stay green.
- Code limits are fixed: never operate owner doors, never handle secrets, and F12 always wins.
- The engine is my Claude Code subscription, used headless (`claude -p` with stream-json). Never use the paid Anthropic API. Never use `--bare`.
- The mind graph holds ideas only. Machine things and events go in the world record. A memory is an idea. "Memory" means the stores, each used at a different time.
- Never touch my live session. Run with `LUCYTOP_SOCKET` pointed at a scratch socket, a scratch `HOME`, and `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test`. Never load, unload or restart my real launchd services.
- Upgrade in place. Every migration keeps a backup, preserves lineage, and is covered by a test on a copy of real data.

## How to work each milestone

1. **Start.** Tell me which milestone you're on. Restate its goal and acceptance tests in your own words, and list anything in the plan that looks out of date given the code. Wait for my OK if you found something.
2. **Branch.** Create `feature/b3-m<n>-<slug>` from an up-to-date `main`, for example `feature/b3-m0-baseline`.
3. **Plan.** Use plan mode. Map the plan's file list onto the real code. Show me the plan before you make large changes.
4. **Tests first.** Write the milestone's acceptance tests, and any structure tests, so that they fail. Then implement until they pass.
5. **Run the suite.** Run the fast suite while you work. Before you call the milestone done, run the full suite with `LUCYTOP_FULL_TESTS=1`. Some structure tests may already fail on `main`. Note which ones, and don't count them as new failures, but don't add to them.
6. **Evals.** From M0 on, run `lucytop --evals` at the end of each milestone. Report the numbers against the M0 baseline. A milestone that makes the evals worse isn't done.
7. **Docs.** Update the design doc each milestone touches. Add the milestone's rulings to doc 23. Keep CLAUDE.md's pointers current.
8. **Commit.** Make small commits with clear messages. Don't push and don't merge until I say so.
9. **Hand off to me at the user test point.** Stop. Give me:
   - what changed, in a few lines;
   - the test and eval results;
   - the exact steps of the milestone's user test point, as commands I can paste;
   - anything you weren't sure about.
   
   Then wait for **go** or **no-go**. On go, I'll tell you to merge, and you start the next milestone in a fresh session. On no-go, fix what I name on the same branch.

## Order

Go in order: M0, M1, M1b, M2, and so on to M10. M1b (storage foundation) must have its go before M2, because M3 onward builds on the durable bus. M0 (baseline and evaluation harness) comes first because every later milestone is measured against it. Tools can be added to the tools folder at any time after M1, whenever a milestone needs one. Don't skip a test point, and don't start a milestone before the previous one has a go.

## When to stop and ask me

- Anything that touches the Laws, owner doors, permissions, grants or secrets.
- A change to the message envelope, the channels or the idea model beyond what docs 52 and 55 say.
- Anything that needs the network beyond Claude Code itself, or a new dependency of real size, such as the Tauri toolchain or Peekaboo.
- Apple signing or notarization (M7, M9).
- When a milestone looks too big. Propose a split, and ask whether the rest should slip to Beta 4.

Start now with M0. Read the docs above, then tell me your plan for M0.
