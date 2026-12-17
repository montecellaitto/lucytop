# 56 · Plan: Beta 3 implementation (milestones and user test points)

**Status:** PLAN, Dec 16 (updated Dec 17 with the interface rulings, 52 §10), written for the owner. Each milestone is meant to be run by Claude Code, one session per milestone, and stops at a user test point for the owner's go or no-go.
**Follows:** 52 (architecture and communication), 53 (the next-phase roadmap), 54 (the interface), 55 (the theory of the mind). Where this plan and those docs differ on a design point, they win; this plan only orders and scopes the work.
**Laws:** 48 comes first. Law 6 stays as it is until the owner adopts or rewords the proposal in 52 §8 (needed by M5).

Beta 3 turns LucyTop into a mind service with Mike in front, a Tauri desktop app, a tools folder and complete computer control, built in 11 milestones. Each milestone ends at a user test point where Ish tries it and gives a go or no-go before the next one starts.

The plan follows the [roadmap](https://claude.ai/artifact/KzdikogSEteZpurxrsEGWT), the [architecture doc](https://claude.ai/artifact/H5iuxodzD3VU5DerNt5B3E), the [mind theory](https://claude.ai/artifact/6LhKkaog5YjdLyXxdSf5SG) and the [design canvas](https://claude.ai/artifact/R7kxCYoDdKzThuzwVejsay) as of Dec 16 (53, 52, 55 and 54 in the repo). Beta 2 already shipped on Dec 14, so this release is called Beta 3.

**How to use it with Claude Code:** this plan is `docs/design/56_Plan_Beta_3.md` (the kickoff prompt is `docs/design/56a_Claude_Code_Kickoff_Prompt.md`); start one Claude Code session per milestone with “Implement milestone M*n* of the Beta 3 plan”. Each milestone lists what to build, where, and the tests that prove it. Claude Code stops at each test point and waits for Ish.

## Ground rules for Claude Code

These hold for every milestone, on top of the repo’s `CLAUDE.md`.

1. **One branch per milestone** (`feature/b3-m<n>-<slug>`), merged to `main` only after the full suite passes (`LUCYTOP_FULL_TESTS=1 python3 -m pytest -q`) and Ish says go at the test point.
2. **Never touch the live session.** Drive a real layout or daemon only with `LUCYTOP_SOCKET`, a scratch `HOME` and `PATH`, and `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test`, as `CLAUDE.md` says.
3. **Tests first for every rule.** Each acceptance test below is a pytest test (or a contract test on recorded traffic) before it is a claim. New integration tests get `@pytest.mark.slow`; timing asserts also get `@pytest.mark.serial`.
4. **Security lives in code, pinned by `tests/structure/`.** Any new door, tool grade or never-touch rule gets a structure test.
5. **Upgrade in place.** Every schema or store change ships with a migration that `lucytop --upgrade` runs, and Beta 2 data survives it. `--uninstall` still undoes everything.
6. **Owner-only files stay owner-only.** Claude Code may draft changes to `config/prompts/laws.md` and `instructions/`, but Ish applies them.
7. **Engine:** voices run on Ish’s Claude Code subscription through headless `claude -p`; nothing calls the metered API. Local Ollama is for text-only background work.

**Decisions already made (Ish, Dec 16):** Mike is the Interface and the one approval queue; LucyTop owns the voice loop, powered by Claude Code; the main surface is a Tauri app; complete computer control, limited by policy and grants; the mind graph holds ideas only; the bus is long-term memory and the graph is its present; tools can be made at any time; the Pad is not a chat and holds no owner doors.

## Milestones at a glance

Eleven milestones in four phases. Each one ends at a user test point: Ish tries it and says go or no-go before the next milestone starts.

| Phase | Milestones |
|---|---|
| 0 Measure, tools | M0 Baseline and evaluation harness · M1 Tools folder and tool host |
| 1 Mind and Mike | M2 Message contracts · M3 Idea model (graph = fold of bus, ideas form on their own) · M4 Recall walks the idea graph · M5 Session host, voices, Mike, the self and the Reply |
| 2 Off tmux, app | M6 Daemon API, owned terminals, models manager and live topology · M7 Tauri app, control deck, Behaviour panel, Reply and overlay · M8 The Pad and catalogs |
| 3 Hands, soak | M9 Complete computer control and Insight tied to tasks · M10 Soak and release |

Milestones run in order, top to bottom within each phase. M5 is the turning point: after it, Ish talks to Mike and the voices no longer need tmux panes. Anything after M5 can slip to a later beta without breaking what shipped.

## Milestones in detail

Paths are under `src/lucytop/` unless they start with `config/`, `tests/`, `docs/` or `app/`. “New” marks a file that doesn’t exist yet. Every milestone also ends with the full suite green and a short entry in `docs/whats-new-beta-3.md`.

### Phase 0: measure and tools

#### M0. Baseline and evaluation harness

**Goal:** a standing benchmark, so every later change to the mind can be judged.

- **Scope:** turn doc 51’s 16 moments and a recorded real day of the bus into a replay benchmark. Add an evaluation set of owner questions with expected items and answers. Report recall hit rate at 5, mean reciprocal rank, “don’t know” calibration, false wakes per day, surprises handled without a voice, and model turns per useful outcome.
- **Files:** `knowledge/evals.py` (new), `knowledge/replay.py` and `replay_machine.py` (moved from `tests/knowledge/replay/`), `knowledge/replay_real.py` (new), `config/data/evals/` (the simulated days and made-up example questions), `config/data/schemas/evals.yaml` (new), `cli.py` (`--evals run|report|rebaseline|record|status`).
- **Acceptance tests:** the replay is deterministic (two runs, same report); `--evals report` writes `<data>/evals/baseline.json`; the questions file validates against a schema.
- **As built:** the owner's questions, the recorded day and the frozen library are in `<data>/evals/`, never in the repo, and the owner's forget reaches them (23, Dec 16). Each part runs in its own process on a scratch HOME with a fixed clock and seeded ids. No model is called: an expected item is found by its ref or a phrase, and "don't know" means no hit is strong or fair. "Model turns per useful outcome" is read from the recording, not from this code, because a replay runs no model. M3's migration changes item ids, so questions should expect phrases, not refs. The simulated machine day already has no false wakes, so M10's target has to be judged on the recorded day.
- **User test point:** Ish writes or approves the first 30 questions and reads the baseline report. Go when the numbers look like a fair picture of today.

#### M1. Tools folder and tool host

**Goal:** Ish can make a reusable tool at any time, and every later capability is built as one.

- **Scope:** `tools/<name>/` with `tool.yaml` (inputs, outputs, grade, platform needs, roles), code, README and a test. A loader puts each tool into the existing catalog in `llm/tools.py`. A tool host runs each call as a subprocess with a timeout, a scratch folder, masked input and output, and results under `<data>/artifacts/`. A new or changed tool folder is inert until Ish approves its hash. Grade floors in code: screen, input or network access means `heavy`. Repo tools are built in; data-folder tools are Ish’s and the voices’.
- **Files:** `tools/` (new, repo root), `plane/toolhost.py` (new), `llm/tools.py`, `lucy/mcp.py`, `cli.py` (`--tool NAME ...`, `--tools list|approve`), `tests/structure/security.json`.
- **Acceptance tests:** an unapproved tool can’t run; changing one byte un-approves it; a tool declaring screen access is graded `heavy` whatever its YAML says; a run past its timeout is killed and journaled; Lucy’s allowed set still equals the catalog’s.
- **User test point:** Ish makes one tool of their own choosing, approves it, runs it from the CLI and through Lucy. Go when making a tool feels quick.

### Phase 1: the mind core and Mike

#### M2. Message contracts

**Goal:** every message in LucyTop has one envelope and obeys written rules, so the system map and the audit can trust the traffic.

- **Scope:** the envelope (`id`, `at`, `from` as `component:function`, `to`, `cause`, `kind`, `rev`/`prev`, `local_only`) as JSON Schema under `config/data/schemas/messages/` (52 §3.5); one schema per message kind, built from the registry in 60 §3.3 (five families, each kind durable or live; no free-text body for a mind kind; `cause` required except for `say` and `observe`); the 8 invariants as contract tests over recorded traffic. Tag the channels that lack `from`/`to` today: recall requests, MCP tool calls, gateway calls, handoffs. Add the kinds the interface needs (52 §10, the architecture's §J): response (one per ask, revised in place), act (a tile button press), system.topology, and the models events. Record the final contracts in 52 §3.
- **Files:** `config/data/schemas/messages/` (new), `plane/bus.py`, `plane/journal.py`, `llm/gateway.py`, `lucy/mcp.py`, `knowledge/recall.py`, `plane/handoff.py`, `tests/contracts/` (new), `docs/design/52_Architecture_and_Communication.md` (§3).
- **Acceptance tests:** every recorded message validates; following `cause` back from any message ends at an owner line, a machine event or an approved habit; only owner doors emit `decide`, `forget`, `pause`, `initiative` or `laws`; nothing marked `local_only` reaches a cloud engine; an oversized message is refused, never cut; every response names the ask it answers in cause; `state.changed` crosses processes on the live lane and never lands on the mind's log; a publish is acknowledged only once it is on disk (60 §3.6).
- **User test point:** Ish runs `lucytop --bus tail` with the new tags, says something, and follows one of their own lines through to what it caused. Go when the trail makes sense.

#### M3. The idea model

**Goal:** the mind graph holds ideas only, as a fold of the bus. A memory is an idea: any snippet (text, information, a prompt, context, a question, a reply, a relation) or a collection of them. Memory, by contrast, is the set of stores where memories live: different kinds of place, each used at different times.

- **Scope:** one idea model (text with revisions, kind, author, refs, typed links, accessibility, confidence, validity, lineage, commitment, related embeddings, source, `local_only`). A memory is an idea of this shape, so there is no separate memory record type; the stores (bus, graph, front of mind and working sets, Stacks, world record, know-how) are where memories live and when each is used. Every graph change is a bus event first, and replaying the bus rebuilds the graph. Machine entity nodes move out to the world record and become refs. The movements: form, revise, compose, commit, settle, go dormant, rehydrate (flagged when contradicted), consolidate, supersede and forget. Open loops get a commitment field and cues. Every idea is anchored (60 §3.1): one readable claim, with `about` (a ref or a link), `cause` and `source` required, the optional grammar-of-thought `form` kept, and `may_act` derived from provenance, never from confidence. A voice's turn returns its ideas as a block of deltas beside its reply (60 §3.2); a reply is never stored as an idea. Arithmetic notices signals, and a signal becomes an idea only when a narrative words it to that bar. Ideas form on their own (52 §10.7): arithmetic forms ideas all the time (surprises, bridges, links that keep co-occurring), and every voice turn leaves its ideas behind. Arithmetic ideas are marked as such, low-confidence, paced by a dial rather than capped, and fade unless used. Split `mind.py`, `monologue.py` and `attention.py` along perceive, attend, remember, recall and learn.
- **Files:** `knowledge/mind/` (new package: `state.py`, `loop.py`, `policy.py`, `api.py`), `knowledge/ideas.py`, `knowledge/memory.py`, `knowledge/attention.py`, `knowledge/monologue.py`, `config/data/narratives.yaml` (the `perceive` rules move to the world record), a migration in `core/install.py`, `cli.py` (`--loops`).
- **Acceptance tests:** a replay rebuilds the graph exactly; no node in the graph is a machine entity; Beta 2’s memories migrate as ideas, in the right store, with lineage intact; forget still erases everything derived; an unused arithmetic idea goes dormant and comes back by recall; a repeated surprise or bridge forms a marked arithmetic idea without any voice or button, and a voice turn leaves its ideas in the graph; no idea lacks `about`, `cause` or `source`, and none holds more than one claim; the replay test compares a canonical dump, and decisions that needed the clock, vectors or usage are replayed from their recorded results (60 §3.8); evals are no worse than M0.
- **User test point:** Ish makes an idea, revises it, turns it into an open loop with a cue, and watches the cue bring it back. The attention graph shows ideas only. Go when the graph reads like thoughts, not processes: of ten ideas picked at random, nine make sense without opening anything else (60 §7).

#### M4. Recall walks the idea graph

**Goal:** answers draw across linked ideas, from the cheapest memory store first, and say where they came from.

- **Scope:** seed with today’s hybrid search plus front of mind and the voice’s working set; spread over typed links with personalized PageRank, damped by hops and fan-out; return raw lines with the path. The recall ladder: exact record, full text, vectors, graph walk, source pointer, look at the machine, then a model, with a `recall.decided` event. Every hit carries its origin. Seen once, known: every look is filed with a fingerprint, and recall comes before looking. The librarian becomes a full bus member.
- **Files:** `knowledge/recall.py`, `knowledge/engine.py`, `knowledge/librarian.py`, `knowledge/ladder.py` (new), `knowledge/fingerprint.py` (new).
- **Acceptance tests:** multi-hop questions in the evaluation set beat the M0 baseline; every hit names its store, rung and provenance; a second look at an unchanged file costs no fetch; weak matches are labelled weak.
- **User test point:** Ish asks 10 real questions with `lucytop --recall`. Go when the answers and their “found by” paths are useful.

#### M5. Session host, headless voices and Mike

**Goal:** Lucy, Luke and Mike run as headless Claude Code sessions that LucyTop owns, and Ish talks to Mike and approves everything in one place.

- **Scope:** a new supervised process, the session host, runs each voice as `claude -p` with streamed JSON in and out and a saved session resumed, using Ish’s own login. Tools reach the voices through the MCP server and hooks. A usage meter treats the subscription’s allowance as the attention budget: Ish first, then Mike, then the voices by front of mind, with the ignition threshold rising as it falls, idle work in idle time. Mike: the router (from `plane/chat.py`), the task listing (open loops, plans, tasks, grants, Decisions), send and pull, and the single approval queue. Mike sorts every typed line into one of Ish’s input kinds before routing: a shell command (to the terminal); the essence of a command, the lazy command (to Lazy, which writes the command); a planning instruction (to Luke); an action instruction (to Lucy); a tasking (onto the task list, then sent out); a prompt (to the voice it names, or Mike picks); context (filed as an idea in front of mind, no reply needed); a meta prompt, a prompt that makes prompts from context or a metacognitive prompt (to Mike, results to the prompt catalog); an internal direction, a command to LucyTop itself (to Lucy, who carries it out on LucyTop; anything gated still goes through its owner door); a question about what is going on (Mike answers from the bus and task list); an answer about what is going on (filed against the open question or loop it answers); and discussion or other (Mike talks, nothing is sent). The kind goes in the message envelope, and Ish can override it. Ish’s words pass verbatim; Mike referees process, never substance; code routing is the fallback. Voices hear and murmur in arithmetic and speak only on ignition. The Reply (52 §10.1): a response assembler keys on the ask’s id and folds reply, result, tool results and recall hits into one response, published as revisions, with a responses table in state.sqlite3 for fast reload and undo through execution out. The tmux panes stay as an optional fallback for this beta. The self (doc 55, Theory of self): a self folder in the Stacks repo with a shared page, one page per voice and the dial settings. It holds self description, perceptions, conventions, habits, prompts and settings, and each entry is an idea with lineage. Every change is a self.changed event and a git commit that records who made it, why, and the gauges at the time. Ish can tag a known-good self and roll back to it in one step. Self-tuned changes are watched and roll back by themselves if their gauges get worse. Change rights follow doc 55’s table: the Laws and instructions are owner only, and Mike proposes, applies small changes, or nudges the dials doc 55 gives him, logged and watched. No hard caps on behaviour (Ish, Dec 17): every behaviour has gauges and a response dial (lessen, hold or strengthen, a little or a lot), and a turn is a nudge, not a limit. Today’s Initiative levels become named stops on the “acts on its own” dial. Numeric ranges stay only as internal sanity bounds on the arithmetic. Build no per-voice allowances such as actions per hour or tokens per day. Mike builds each wake in a fixed order: the Laws, the self core (how much of it each wake carries is a dial), the recalled self, hyper context and hyper prompts (Mike and the librarian only), then front of mind and the task. The prompt, meta prompt and hyper prompt lists from doc 55 ship as catalog entries owned by the self.
- **Files:** `plane/session.py` (new), `plane/usage.py` (new), `plane/chat.py`, `plane/actions.py`, `plane/handoff.py`, `lucy/panes.py`, `lucy/mcp.py`, `config/prompts/mike.md` (new), `plane/service.py` (supervise the new child), knowledge/self.py (new: the self pages, dials, change log, watch and rollback), knowledge/signals.py (the new gauges), the new prompts under config/prompts (mike, input\_kind, recall\_answer, stacks\_page; meta: prompt\_for\_voice, prompt\_repair, prompt\_variant, tool\_card, compose\_idea; hyper: know\_check, worth\_it, ask\_or\_act, who\_does\_this, stuck\_check, lesson, self\_review, calibration\_review, drift\_check, explain\_self), a Law 6 draft for Ish in `lucy/drafts`.
- **Acceptance tests:** contract tests from M2 pass on live traffic; Mike can’t approve anything; killing the session host routes lines by code and says so; F12 holds wake, deliver, handoff and tool calls while `say` and `decide` still flow; when usage runs low, Ish’s lines are still served first; a labelled set of Ish’s own lines, at least five per input kind (shell command, lazy command, planning instruction, action instruction, tasking, prompt, context, meta prompt, internal direction, question, answer, discussion), is sorted correctly at a set rate, and each kind reaches its route; an internal direction reaches LucyTop only through Lucy, and never skips an owner door; an override of the kind is kept and learned from; nothing in the self can loosen a Law; Mike can’t edit the Laws, instructions, guarded lines or Ish’s dials; a voice can’t edit another voice’s section; a self-tuned change that worsens its gauge rolls back by itself and says so; a rollback to a known-good tag restores the self exactly; no voice behaviour is limited by a numeric allowance; turning a dial moves its gauges the named way within the watch window, or the panel says it did not; every wake is built in the set order; every ask gets exactly one response that updates in place, shows where its answer came from, and undoes a change through its undo ref.
- **User test point:** Ish talks to Mike with `lucytop --say` for a day, sends work to Lucy through Mike, approves two requests from the one queue, and presses F12 once. Ish tries one line of every input kind and checks where each went. Ish reads and edits the self pages, asks Mike to explain a choice (explain\_self), and rolls one change back. Ish also decides the Law 6 wording. Go when Mike feels like the right front door.

### Phase 2: off tmux, into the app

#### M6. Daemon API and owned terminals

**Goal:** nothing needs tmux to run, and any client can connect.

- **Scope:** one typed protocol (the M2 envelope) over a Unix socket and a loopback WebSocket, with the same doors and grades as today. The daemon owns PTYs for Lazy Terminal and any shell, so a shell survives a closed window. A `system.map` event a few times a second carries per-edge and per-store counts. The curses views become a client of the API. One subscription stream for events plus requests for actions. The back end of 52 §10: the act request, which runs a tile’s catalog tool as Ish’s own act through execution out (a heavy one shows its Approvals item first); a models manager in plane/models.py (new), built on today’s models collector job and the llm adapters, with providers and profiles in config/ (load, unload, start and stop as tools, profiles read by the gateway, state.changed.models, provider up and down); and system.topology, published whenever what is running changes (processes and their functions, stores, apps in use, providers, Insight sessions), next to the system.map counts. Every step through execution out and application in carries its task id.
- **Files:** `plane/api.py` (new), `plane/pty.py` (new), `plane/sysmap.py` (new), `lazy/terminal.py`, `cli.py`, `ui/` (switch reads to the API).
- **Acceptance tests:** with tmux removed from `PATH`, the daemon, Lazy and the curses client all work; a PTY outlives its client; owner-door calls from a non-owner client are refused; an act is journaled with its before and after, and the tile’s next reading confirms it; system.topology matches what is actually running when a process starts or stops; loading and unloading a local model works through tools and local\_only profiles never reach a cloud engine; `system.map` stays within its rate cap.
- **User test point:** Ish closes the terminal mid-command, reopens it, and the shell and its output are still there. Ish also loads and unloads a local model with lucytop --models. Go when it feels as solid as tmux.

#### M7. The Tauri app and the control deck

**Goal:** the desktop app becomes the main surface, with Mike and the instruments always at hand.

- **Scope:** a Tauri app (Rust shell, web front end in the system webview) that connects to the daemon. The control deck instruments: the talk line with Mike, the task listing, the terminal (xterm.js on the daemon’s PTYs) and terminal control, Decisions, the mind stream, the attention graph (ideas only), the system map and the Machine deck (today’s Home grid, with each thumbnail opening a full view). The terminal, terminal control and task listing are always present. First window modes: Work, Focus, Watch and Glance. Tray, global F12, notifications. Only instrument windows may call owner-door commands, enforced through Tauri’s per-window capabilities. The app follows the design direction already chosen: a warm frame with cyan for live readouts. The Behaviour panel instrument (the AI personality controls): the gauges (usage, attention, memory, judgment, with Ish, health, self), the response dials (lessen, hold, strengthen; no caps) grouped by who may turn them (Ish, Mike nudges, Mike proposes), each shown with the gauges that say whether it moved, and per-voice character dials, the prompt, meta prompt and hyper prompt lists, and the self change log with watch status and rollback. The front end of 52 §10: the Reply slot directly above the Say line in every mode (a pill in the status strip in Glance), stacking open answers with status, answer first, source, changes with undo, what is needed from Ish and one link to the Pad; a Say and Reply overlay opened by a global hotkey or the menu bar over any app, which never takes focus; action buttons in each deck tile’s full view, showing working until the reading confirms; the Models view (providers, loaded models, GPU memory, load and unload, start and stop, profiles, the local\_only switch), with each provider also on the system map; and the system map drawn from system.topology with wires routed around boxes (a layered layout engine such as ELK), a timeline that groups each ask through to its response as one chain, and scroll and zoom on every diagram. The mind graph has no Generate button; new ideas appear as they form, marked with their author.
- **Files:** `app/src-tauri/` (new), `app/web/` (new), `install.sh` and `core/install.py` (build or fetch the app, Rust toolchain only after a yes), `docs/install-dependencies.md`.
- **Acceptance tests:** UI tests against a fake daemon for every instrument; closing the app stops nothing in the daemon; a Pad frame can’t call an owner command; the Machine deck thumbnail and its full view read the same reader and agree; an owner dial changes only through the Behaviour panel’s owner door; every dial shows its current direction, its gauges and who may turn it; the Reply survives an app restart from the responses table; the overlay opens over another app and gives focus back; no system map wire crosses a box; a chain opens from an ask to its response.
- **User test point:** Ish uses the app in Work mode for a full day instead of tmux. Ish also turns one character dial and one thinking dial on the Behaviour panel and sees the voice change, asks something from another app through the overlay and reads the answer in the Reply, turns Wi-Fi off and on from its deck tile, and follows one ask through the system map timeline. Go when it is smooth and Ish always knows what is going on.

#### M8. The Pad and the catalogs

**Goal:** one shared, dynamic input and output space, and one place to find every tool, skill and prompt.

- **Scope:** the Pad’s views (idea board, notes, file browser, prompt and skill editor with diff, tool output) driven by `pad.show`, `pad.edit` and `pad.input`, with back and forward history. Renderers generated on the fly run sandboxed (no network, files or tools) and can only emit `pad.input`. Owner notes go into the record with lineage. One catalog shape for tools, skills and prompts, versioned through `stackgit`, found by meaning, shown in the Catalog instrument. The remaining modes: Mind, Talk and Spread. The Catalog lists prompts by level (prompt, meta prompt, hyper prompt), and the Pad’s prompt editor also opens self pages, where an edit is a draft for its owner to approve.
- **Files:** `plane/pad.py` (new), `knowledge/catalog.py` (new), `app/web/pad/` (new), `skills/` and `prompts/` layout, `lucy/mcp.py` (`pad_show`).
- **Acceptance tests:** a generated renderer that tries the network, a file or an owner command is refused; `pad.input` raises attention on its target; editing a prompt on the Pad makes a draft, never a live change; a catalog fork keeps its lineage.
- **User test point:** Ish works one real idea on the Pad with Lucy and Luke, edits a prompt there, and finds a tool in the Catalog by describing it. Go when the Pad feels like a shared desk, not a chat.

### Phase 3: hands, and the soak

#### M9. Complete computer control

**Goal:** LucyTop can do anything Ish can do on the Mac, governed by Ish’s policy and grants.

- **Scope:** the route ladder as tool families: app interfaces, AppleScript, JXA and Shortcuts, the accessibility tree, browser control in LucyTop’s own browser profile, and screen and vision last. Peekaboo sits behind LucyTop’s own tool names; one signed helper holds the macOS permissions and refuses synthetic input into LucyTop’s door windows. App cards in the Catalog hold routes, tiers and learned recipes. Session grants through Mike (goal, apps, routes, step budget, time); send, delete, pay and settings changes asked every time. Nothing from the screen goes to Claude unless Ish grants vision. Insight shows any window LucyTop works in, with pause, take over and hand back as Ish’s keys. Insight is tied to tasks (52 §10.5): every running task with a window opens Insight from the task list, showing that task’s steps plus the window’s structure, with the picture only on request; it is also a node on the system map. The overlay’s where-you-were ref (front app and window, and the selected text only if Ish allows it) is taken through application in.
- **Files:** `tools/app.*`, `tools/ax.*`, `tools/browser.*`, `tools/screen.*` (new), `native/LucyHands.swift` (new, only where Peekaboo falls short), `plane/grants.py` (new), `app/web/insight/` (new), `tests/structure/security.json`.
- **Acceptance tests:** an act outside a grant is refused; synthetic input into a door window is refused by the helper; F12 ends a session mid-step; every step is journaled with before and after snapshots; no screen content reaches a cloud engine without the vision grant; Insight for a task shows only that task’s steps, and window frames are never stored; the overlay takes no selected text unless allowed.
- **User test point:** Ish grants three sessions (one script route, one accessibility route, one browser task) and watches one in Insight. Go when control is useful and Ish feels in charge.

#### M10. Beta 3 soak and release

**Goal:** a release Ish can live in for a week.

- **Scope:** upgrade from Beta 2 in place; `--audit` extended with the M2 invariants, usage spend and grant checks; release notes in `docs/whats-new-beta-3.md`; the evaluation report against the M0 baseline.
- **Files:** `cli.py` (`--audit`), `core/install.py`, `docs/whats-new-beta-3.md`.
- **Acceptance tests:** a scratch Beta 2 install upgrades cleanly and keeps its data; `--audit` is clean on a recorded week; evals beat the baseline on recall and false wakes.
- **User test point:** a one-week soak with `lucytop --audit` each morning. Go means Beta 3 ships.

## Risks and how each is caught

| Risk | Where it bites | How it is caught |
| --- | --- | --- |
| Subscription usage runs out with four voices on headless sessions | M5 onward | The usage meter and reserve in M5; the M0 benchmark tracks model turns per useful outcome; Mike says when it holds a voice back |
| Headless `claude -p` behaves differently from interactive sessions (hooks, MCP, computer use) | M5, M9 | M5 starts with a spike on a scratch HOME; Claude Code’s own computer use doesn’t run headless, so M9 uses its own effector |
| The idea-graph migration loses Beta 2 memories or lineage | M3 | Migration tests on a copy of real Beta 2 data; replay must rebuild the graph exactly; `--upgrade` keeps a backup |
| Recall gets worse while the mind is rebuilt | M3, M4 | Evals must not fall below the M0 baseline at either test point |
| The Tauri app adds Rust and signing to a no-sudo installer | M7, M9 | Rust only after a yes; prebuilt app as the default; signing needs an Apple developer certificate (open question) |
| A voice reaches an owner door through the screen or a generated renderer | M8, M9 | The signed helper refuses input into door windows; Pad frames have no owner commands; structure and contract tests pin both |
| Scope is large for one release | All | Each test point can say no-go; anything after M5 can slip to Beta 4 without breaking what shipped |

## Open questions for Ish

- [ ] Is “Beta 3” the right name for this release? Beta 2 shipped on Dec 14.
- [ ] Law 6: adopt “Mike, the consciousness, listens, discerns and referees; Luke plans; Lucy acts; the librarian remembers and reflects”? Needed by M5.
- [ ] Which tool do you want to make first at M1?
- [ ] Who writes the remaining 70 of the 100 evaluation questions, and from which weeks of use?
- [ ] Do you have an Apple developer certificate for signing the helper and the app, or should Beta 3 run unsigned on your Mac only?
- [ ] Should anything after M5 be allowed to slip to Beta 4 if the soak needs time? Also doc 55’s self questions, needed by M5: S1, are hyper prompts owner-only to change; S2, one self with a section per voice, or a full self per voice; S3, are today’s Initiative levels named stops on the “acts on its own” dial (my reading of no caps); S4, may Mike update how he sees you quietly with evidence, or must each change be confirmed?
