# 58 · PRD: LucyTop Beta 3 (product requirements)

**Status:** PROPOSED, Dec 17, written at the owner's request to guide the coder; it governs Beta 3 work once the owner merges it. **Owner:** Ish.
**Read with:** 59 (the TRD: how it is built and what not to build), 56 (the milestone plan), 56a (the kickoff prompt). 52 to 55 and 57 (memory, storage and the pub/sub) hold the full design and win on any design detail; this PRD says what the product must do and how each milestone is judged.
**Supersedes:** `Universal_Meta_Controller_PRD.md` (Dec 10) as the requirements for Beta 3. That document stays as the product vision behind it.

## 1. The product in one paragraph

LucyTop is a **universal control plane** for one person's computer. It operates, observes and understands the whole machine and every app on it, and a shared mind (the owner, Mike, Luke, Lucy and the librarian) makes that control more reliable, cheaper and smarter over time. It is **open source and light**: it runs on an ordinary laptop with SQLite files and git, no servers, and local models chosen by the hardware it finds, with small defaults and big models opt-in. Ordinary work never needs a model: the terminal, Lazy and the control deck work without one.

**The heart of it is the mental corpus, a conversational pub/sub** (Ish, Dec 17: "it can be light but we need a conceptual pub sub, the conversational pub sub"; "just call it the mental corpus", short for the corpus callosum). Every participant (the owner, Mike, Luke, Lucy, the librarian, tools, the collector) publishes typed messages to topics in the mental corpus and subscribes to the topics it cares about. The voices are not called like functions and not fed only by point-to-point delivery: each one **listens** to the conversations and topics it follows, **reacts** from its own perspective (decided in arithmetic first, a model turn only when it is worth it), and **injects** its own thoughts, ideas, observations and proposals back into the mental corpus for the others to hear. A conversation is a topic thread in the mental corpus (57 §5b has the full model). The mental corpus runs on the **machine bus**, the computer side: **the log** (durable messages, kept until forget, the mind's long-term memory) and **the live lane** (delivered, not kept). Glossary: 60 §1.1. "Bus" alone appears only in code names (`plane/bus.py`, `Bus`, `bus.sock`, `--bus`). "Light" decides how it is built (the log in SQLite and a local socket, no broker server), never whether it exists. Purpose sentence (Ish, Dec 16): *"A mind of linked ideas that you and your voices share. It notices what matters on the machine cheaply and all the time, thinks in words only when it is worth the usage, and gets better at both."*

## 2. Users

| User | Who | What they have | What they need from Beta 3 |
|---|---|---|---|
| **The owner** (primary) | Ish: a technical operator on their own Mac, terminal-native, a Claude Code subscription | Apple silicon Mac, Claude Code logged in, LucyTop Beta 2 installed with months of data | One front door (Mike), one approval queue, a desktop app they can live in, an honest record of what every voice did, and computer control they feel in charge of |
| **Open-source adopter** (secondary) | A developer or power user who clones the repo | An ordinary laptop (8 to 16 GB, maybe no GPU, maybe Linux), maybe no Ollama, a Claude Code login or none | A clean install with no servers and no surprise downloads, a working terminal, Lazy and deck with no model at all, and a mind that runs on tier 0 |
| **The voices** (internal users of the APIs) | Mike, Luke, Lucy, the librarian | The catalog tools, recall, the mental corpus | Typed messages, bounded recall that says where it came from, tools with grades, and nothing they can use to reach an owner door |

**Not users in Beta 3:** teams or several people on one install, enterprise admins, remote fleets over SSH, Windows users, people who want a chatbot.

## 3. Goals

Each goal has a measure, so a milestone can be judged against it.

| # | Goal | Measured by |
|---|---|---|
| G0 | **The mental corpus at the core.** Every participant publishes to and subscribes on the mental corpus; voices listen, react and inject on conversation and topic threads; nothing between participants goes around it | Contract test: every inter-participant message is a message on the machine bus with topic, conversation and cause; a voice's subscription set decides what it hears; replaying the log reproduces who heard what (M2, M5) |
| G1 | **One front door.** The owner talks to Mike, and every line reaches the right place with the owner's words unchanged | Input-kind routing accuracy on the owner's labelled lines (M5); verbatim contract test (M2) |
| G2 | **One approval queue.** Everything that needs the owner's yes arrives in one place and is decided only at an owner door | Contract test: only owner doors emit `decide`, `forget`, `pause`, `initiative`, `laws` (M2, M5) |
| G3 | **A durable, honest record.** Nothing committed is lost, every act traces back to its cause, and the owner's forget leaves nothing | Pull-the-plug test and restore drill (M1b); cause-chain contract test (M2); forget tests (M1b, M3) |
| G4 | **A mind of ideas.** The graph holds ideas only, rebuilt exactly from the log, and ideas form on their own | Replay rebuilds the graph exactly; no machine entity in the graph (M3) |
| G5 | **Better recall, cheaper.** Answers draw across linked ideas from the cheapest store first and say where they came from | Evals beat the M0 baseline on multi-hop recall and false wakes; recall latency budgets (M4, M10) |
| G6 | **Off tmux, into an app.** A desktop app the owner can live in for a day, with the terminal, terminal control and task list always present | Day-long use test (M7); a PTY outlives its client (M6) |
| G7 | **Complete computer control, governed.** LucyTop can do what the owner can do on the Mac, inside grants, with F12 always winning | Grant, door-window and F12 tests; three supervised sessions (M9) |
| G8 | **Light and universal.** The base install has no servers and no new required dependencies, and runs on an 8 GB laptop at tier 0 | The stays-light structure test (M1b); an 8 GB install stays at tier 0 and never offers a pull unasked (M6) |
| G9 | **Usage is spent where it matters.** The subscription allowance is the attention budget, the owner is served first, and the mind gets cheaper per useful outcome | Usage gauges; model turns per useful outcome against M0 (M5, M10) |

## 4. Non-goals for Beta 3

These are out of scope. Work on them is drift, even when it looks useful.

1. **One LucyTop server, borrowed engines, no containers by default** (the stack study (Dec 17, https://claude.ai/artifact/GrWTnDCEPQRdsjqrwiD1uS)). The only LucyTop-owned server is **lucyd**, the daemon and gateway. Model servers (Ollama first, llama.cpp second) are managed, never built. No LangChain or LlamaIndex; Haystack only as the opt-in `ingest` extra. NATS (the `team` profile: SQLite per machine synced over NATS, never Postgres), ANN indexes and LanceDB are opt-in profiles, never the base install. A 16 GB machine runs a local model only when Ish asks (Ish, Dec 17). (59 §7 lists the choices and §8 the full don't-build list.)
2. **No paid Anthropic API, no `--bare`, no Agent SDK on a subscription login.** The engine is the owner's Claude Code subscription through headless `claude -p`.
3. **No hard caps on behaviour.** No actions per hour, tokens per day or similar allowances for any voice. Every behaviour gets gauges and a response dial (lessen, hold, strengthen). Numeric ranges exist only as sanity bounds inside the arithmetic and as transport limits on message size. Runaway voice loops are stopped by **circuit breakers** (Ish, Dec 17; 59 §6.2), not allowances. Until the breakers ship (M5), today's safety budgets (`initiative.CAPS`, `chat.RELAY_BUDGET`, `ideas.per_hour`) stay in place; once the breakers are built and tested they become their starting dials. A tripped breaker pauses only that loop, tells Ish and offers a resume.
4. **No new curses features.** The curses views are being replaced by the app. They get only what keeps them working as a client (M6). No new panes, F-keys, glyph rules or text-cutting polish.
5. **No chat on the Pad, no owner doors on the Pad, no "Generate idea" button.**
6. **No change to the Laws.** Law 6 was adopted by the owner on Dec 17; the Laws stay owner-only. The coder never edits them.
7. **No Windows, no multi-user, no remote hosts.** Linux works through the platform layer and fakes; it is not a release target.
8. **No vision to Claude by default, no stored window frames.**
9. **No rewrite of a Beta 2 subsystem a milestone does not name.** Surgical changes only, as CLAUDE.md says.
10. **No new design docs or renumbering** unless the owner asks. Rulings go in 23; milestone notes go in 56 ("As built") and `whats-new-beta-3.md`.

## 5. Requirements

Priority: **P0** must ship in Beta 3. **P1** should ship; it can slip to Beta 4 only with the owner's go. **P2** can slip without asking. Anything after M5 can slip without breaking what shipped (56).

### 5.0 The mental corpus: the conversational pub/sub (core, every milestone)

| ID | Requirement | Pri | Milestone |
|---|---|---|---|
| P1 | **One mental corpus, many participants.** The owner, Mike, Luke, Lucy, the librarian, the tools host, the collector and the clients each publish typed messages to topics and subscribe by topic pattern. There is no second, hidden channel between participants: a direct request (recall, a tool call, a Pad show) is also put on the machine bus with its `from`, `to` and `cause` | P0 | M1b (transport), M2 (envelope) |
| P2 | **Conversations are topics.** Every owner line, voice line, handoff and reply belongs to a conversation thread (`conversation` in the envelope). A participant can follow a conversation, a topic or an idea, and leave it | P0 | M2, M5 |
| P3 | **Voices listen.** Each voice holds a subscription set (its conversations, its roles' topics, the ideas in its working set). What it hears raises its attention; hearing never costs a model turn | P0 | M3, M5 |
| P4 | **Voices react from their own perspective.** Each subscription listens in one of three modes, all built now with their dials on (Ish, Dec 17): hear (raises attention), murmur (arithmetic acting in the voice's name, such as tagging or proposing a link, authored `librarian:* for: <voice>`) or speak (a candidate for a model turn). Mike's scored scheduler decides who speaks (lens relevance, activation, being addressed, loop cues; a threshold that rises as usage runs low): the code rules (the owner's asks first, then whoever was addressed, one speaker per conversation at a time) are a hard ordering above the score and the fallback when the scheduler is down. All three modes exist from M5. Every choice is recorded as a `schedule` message. The evals measure these pieces; they don't gate building them | P0 | M5 |
| P5 | **Voices inject.** A voice's turn returns its reply text plus a block of idea deltas (new, revise, link, commit; 60 §3.2), and the session host publishes each as its own message with author, cause and source filled in, so the others hear them by subscription. Thoughts and ideas never wake anyone by themselves (52 §3.3 invariant 3); they raise attention | P0 | M5 |
| P6 | **Durable and replayable.** Every message is kept until the owner's forget; a subscriber resumes by id across restarts; replaying the log reproduces what each participant heard and when | P0 | M1b |
| P7 | **Visible.** The owner can watch any conversation or topic live (`--bus tail`, the mind stream, the system map) and see who listened, who reacted and who stayed quiet | P1 | M2 (CLI), M7 (app) |
| P8 | **Light.** The mental corpus runs on the machine bus, which sits behind one `Bus` interface: the default backend is the durable SQLite log plus socket fan-out inside lucyd (no broker); a NATS JetStream backend carrying the same envelope is opt-in for the `team` profile | P0 | M1b |

**Where each kind of memory lives** (Ish, Dec 17; full table in 60 §1.1). Log lines live in the log (55's lowest level, "available"). The graph of ideas, links, open loops and conversations lives in `mind.sqlite3`, folded from the log ("accessible"). Front of mind and working sets are live activation in lucyd, shown on the live lane, never on the log. The Stacks are git pages, the top level ("kept"), whose sources are log lines. The world record (`state.sqlite3`) and index (`knowledge.sqlite3`) sit outside the mind; only a surprising reading or an act's outcome enters the mental corpus, as `observe`. Know-how (tools, chains, skills, prompts) lives in the catalog, pointed at by `know_how` ideas.

### 5.0b Ideas and messages (cohesion contracts, doc 60)

Doc 60 is the tie-breaker for the idea unit, the message kinds, the two lanes, durability and forget; this PRD cites it rather than restate it. They hold whatever stack is chosen.

| # | Requirement | Pri | Milestone |
|---|---|---|---|
| C1 | **An idea is anchored.** One readable claim with `about` (a ref or a typed link), `cause`, `source` and the full `component:function` author; optional grammar-of-thought `form`. An idea with no anchor is refused. Arithmetic signals become ideas only when a narrative can word them to that bar (60 §3.1) | P0 | M3 |
| C2 | **Acting comes from provenance, never confidence.** `may_act` is derived: only a confirmed claim from the collector, a machine-state index or the owner (60 §3.1) | P0 | M3 |
| C3 | **Messages carry ideas.** A voice turn returns reply text plus an ideas block of deltas; the wake packet is a ranked list of idea lines with handles and why each is there (60 §3.2) | P0 | M3, M5 |
| C4 | **One kind registry** in five families (speech, mind, world, control, plumbing), each kind durable or live; `response` replaces reply, result and recall hits (60 §3.3) | P0 | M2 |
| C5 | **Two lanes.** Routine `state.changed` is live (crosses processes, not stored on the log); `observe` is durable (60 §3.4) | P0 | M1b, M2 |
| C6 | **Durable means acknowledged on disk**, any process may append, transactional outbox, ids from the log (60 §3.6) | P0 | M1b |
| C7 | **Forget erases content and tombstones acts in place**, so audit and cause chains still resolve (60 §3.7) | P0 | M3 |
| C8 | **Failures degrade, they don't break**, as in 60 §5's table: the terminal, owner doors, F12 and publishing to the log survive any single component going down | P0 | every |

### 5.1 Foundation: measure, tools, storage

| ID | Requirement | Pri | Milestone |
|---|---|---|---|
| R1 | A standing replay benchmark (doc 51's day, the machine day, the owner's recorded day, the owner's questions) compared with a write-once baseline. Done | P0 | M0 ✓ |
| R2 | The eval copies stay light: a recorded day is sampled to what the questions need, not a full copy of every store. Runs finish in minutes on a laptop | P1 | M1b |
| R3 | A tools folder: `tools/<name>/tool.yaml` plus code, README and test, loaded into the one catalog, run by a tool host in a subprocess with a timeout, a scratch folder and masked I/O | P0 | M1 |
| R4 | A tool is inert until the owner approves its hash; changing one byte un-approves it; screen, input or network access grades it `heavy` whatever its YAML says | P0 | M1 |
| R5 | One storage layer opens every SQLite file the same tuned way and checks the schema once. Any process may append to the log under the file's own write lock (no single writer process); batching writer threads only for high-rate files such as the world record (60 §3.6) | P0 | M1b |
| R6 | The log (the machine bus's durable lane) is the mind's long-term memory: acknowledged means on disk (`synchronous=FULL`, `fullfsync` on macOS), ids come from the log itself, one log file rolled by year or size, an act and its event commit together through the outbox, typed routing columns, kept until the owner's forget (60 §3.6) | P0 | M1b |
| R7 | Nightly snapshots of every store with a weekly restore drill reported on the deck | P0 | M1b |
| R8 | The base install (`base` profile: SQLite, sqlite-vec, FTS5, MiniLM, Claude Code voices) adds only `sqlite-vec` and runs no server but lucyd, checked by a structure test on macOS and Linux. Profiles `local` (managed Ollama), `ann` (usearch), `ingest` (Haystack converters, telemetry off) and `team` (nats-py: SQLite per machine synced over NATS, never Postgres) are extras installed only after the owner's yes | P0 | M1b |
| R8b | **Managed model servers:** a server registry (`config/data/servers.yaml` plus discovery), a lease lifecycle (start on demand, idle stop as a dial, stop only what LucyTop started and can prove), a hardware probe that suggests a tier, and `--doctor` that explains what is missing and offers the fix as a Decision. Mike presents installs and pulls with their size; Luke plans upgrades with an eval step; Lucy does the light acts (start, load, unload, restart an owned server) | P0 | M6 |

### 5.2 The mind

| ID | Requirement | Pri | Milestone |
|---|---|---|---|
| R9 | Every message has one envelope (52 §3.2) and obeys the eight invariants (52 §3.3), as JSON Schema plus contract tests on recorded traffic | P0 | M2 |
| R10 | One idea model; a memory is an idea; the graph is a fold of the log and rebuilds exactly by replay | P0 | M3 |
| R11 | The graph holds ideas only; machine things move to the world record and become refs | P0 | M3 |
| R12 | Memories, links, journal, episodes, lineage and conversations leave `state.sqlite3`, so collector load can never evict the mind's record | P0 | M3 |
| R13 | Ideas form on their own from arithmetic and from voice turns, marked, low-confidence, paced by a dial and fading unless used | P1 | M3 |
| R14 | Recall walks the idea graph (seeded hybrid search, personalized PageRank, built now with its dials on; a one or two hop spread kept as the eval baseline; per-idea `related` vectors used from the start, Ish, Dec 17), climbs the cheapest-first ladder and names every hit's store, rung and provenance | P0 | M4 |
| R14b | **The librarian moves memories to where they will be used** (Ish, Dec 17: "the librarian is guided by mike and what is in the mental corpus and moves around the memories to where they need to be to be used and grab them if needed by the voices"). Guided by Mike (his front of mind, dials and asks) and by what the mental corpus is saying, it promotes, rehydrates, consolidates, files and lets fade memories across the levels (log, graph, front of mind and working sets, the Stacks), stages what a conversation is heading toward in the working sets, and fetches a memory into a voice's working set or wake packet when that voice needs it. It moves only by messages on the log (`idea.*`, `attend`, `recall.decided`), never by quiet writes, and the owner's pins and forget win | P0 | M3 (moves), M4 (fetch), M5 (Mike's guidance) |
| R15 | Seen once, known: every look is fingerprinted, and recall comes before looking | P1 | M4 |
| R16 | Vectors are durable rows; tier 0 (MiniLM) is the default; larger embedders and rerankers are opt-in per machine as a new space, never an overwrite | P0 | M4 |

### 5.3 Mike, the voices and the self

| ID | Requirement | Pri | Milestone |
|---|---|---|---|
| R17 | A session host runs Mike, Luke and Lucy as headless `claude -p` sessions with streamed JSON, resumed by id, on the owner's login | P0 | M5 |
| R18 | Mike sorts each owner line into one of the thirteen input kinds and routes it (52 §5.2); the owner can override and the override is learned | P0 | M5 |
| R19 | One approval queue through Mike; Mike presents and never decides | P0 | M5 |
| R20 | The Reply: exactly one response per ask, revised in place, with its origin and undo refs | P0 | M5 |
| R21 | Every voice turn's stream goes into the mental corpus (on the machine bus) as typed messages with cause; Claude Code's session files are kept only to resume | P0 | M5 |
| R22 | A usage meter treats the subscription allowance as the attention budget: the owner first, then Mike, then voices by front of mind | P0 | M5 |
| R23 | The self: versioned pages in the Stacks, gauges, response dials, change rights per doc 55, watched self-tuning that rolls back by itself | P1 | M5 |
| R24 | Code routing is the fallback: with the session host down, lines still route and the owner is told | P0 | M5 |

### 5.4 The interface

| ID | Requirement | Pri | Milestone |
|---|---|---|---|
| R25 | A daemon API: one typed protocol over a Unix socket and a loopback WebSocket, with the same doors and grades as today | P0 | M6 |
| R26 | Daemon-owned PTYs: a shell survives a closed window, with no tmux on PATH | P0 | M6 |
| R27 | A models manager that detects the hardware tier (tier 0, no local LLM, is the default) and offers bigger tiers only on request | P1 | M6 |
| R28 | `system.topology` and `system.map` from what is actually running | P1 | M6 |
| R29 | A Tauri desktop app: the control deck instruments, the always-present terminal, terminal control and task list, window modes Work, Focus, Watch and Glance | P1 | M7 |
| R30 | The Behaviour panel: gauges and response dials grouped by who may turn them | P1 | M7 |
| R31 | The Reply slot above the Say line, the any-app overlay, deck tiles that act, the Models view, the system map with routed wires | P1 | M7 |
| R32 | The Pad (views, history, sandboxed generated renderers) and one catalog for tools, skills and prompts | P2 | M8 |

### 5.5 Hands, and the release

| ID | Requirement | Pri | Milestone |
|---|---|---|---|
| R33 | The route ladder as tool families (app interface, scripting, accessibility, LucyTop's own browser profile, vision last) behind LucyTop's own tool names, Peekaboo first | P2 | M9 |
| R34 | Session grants through Mike (goal, apps, routes, time, a spend gauge and dial); send, delete, pay and settings changes asked every time | P2 | M9 |
| R35 | One signed helper holds the macOS permissions and refuses synthetic input into LucyTop's door windows | P2 | M9 |
| R36 | Insight tied to tasks: structure and steps by default, the picture only on request, frames never stored | P2 | M9 |
| R37 | Upgrade from Beta 2 in place with a backup, `--uninstall` still undoes everything, `--audit` extended with the M2 invariants and grant checks | P0 | M10 |

### 5.6 Always true (every milestone)

| ID | Requirement |
|---|---|
| A1 | Only an owner door approves, erases, pauses, sets initiative or changes the Laws. No voice, Mike, tool, renderer or computer-control session can operate one |
| A2 | F12 stops background AI work at once, with no model involved; the owner's `say` and `decide` still flow |
| A3 | Secrets are masked before anything is stored, sent, published or journaled; `local_only` never reaches a cloud engine |
| A4 | The owner's words travel verbatim |
| A5 | Tests never touch the live session (scratch socket, HOME, PATH and service label) |
| A6 | The full suite passes and evals are no worse than the M0 baseline at every merge |

## 6. Acceptance criteria by milestone

Each milestone is done when its tests pass (59 §9 lists the technical ones) **and** the owner gives a go at its user test point. The table is the owner's side: what Ish does and what has to be true.

| Milestone | Ish does | Go when | Must be true (measurable) |
|---|---|---|---|
| **M0** Baseline ✓ | Writes or approves 30 questions, reads the baseline | The numbers are a fair picture of today | Two runs give the same report; `baseline.json` written once |
| **M1** Tools | Makes one tool, approves it, runs it from the CLI and through Lucy | Making a tool feels quick | Unapproved tool refused; one changed byte un-approves; timeout kills and journals; Lucy's allowed set equals the catalog's |
| **M1b** Storage | Kills the daemon mid-write and restarts; restores last night's snapshot to a scratch folder | Ish trusts the log to hold the mind's memory | Nothing acknowledged lost on kill and power cut; publishing works with the socket owner down; restore drill passes; 50 durable messages a second with p99 commit under the batch window plus 10 ms (60 §3.10); base install passes on macOS and on a Linux whose SQLite is older than 3.45 |
| **M2** Contracts | Runs `lucytop --bus tail`, says something, follows the line to what it caused, and watches one conversation thread with `--bus tail --conversation` | The trail makes sense and the conversation reads as one thread | Every recorded message validates against the kind registry (60 §3.3) and no mind kind allows a free-text body; every cause chain ends at the owner (`say`) or the world (`observe`); every inter-participant message is on the machine bus with its conversation; machine readings cross processes on the live lane and are not on the log |
| **M3** Ideas | Makes an idea, revises it, turns it into an open loop with a cue, watches the cue bring it back | The graph reads like thoughts, not processes | Replay gives the same canonical dump (60 §3.8); no machine node in the graph; no idea lacks `about`, `cause` or `source`, and none is longer than one claim; Ish reads ten ideas at random and nine make sense alone; Beta 2 memories migrate with lineage; collector flood evicts no memory |
| **M4** Recall | Asks 10 real questions with `lucytop --recall` at tier 0 | The answers and their "found by" paths are useful | Multi-hop questions beat M0; recall p50 under 50 ms and p95 under 150 ms at 100k ideas; works with no Ollama |
| **M5** Mike | Starts a discussion that reaches two voices and watches each listen, react and inject on the thread; talks to Mike for a day, sends work to Lucy, approves two requests from the one queue, presses F12, tries every input kind, edits the self, rolls one change back | Mike feels like the right front door | Routing accuracy on the labelled set; Mike can't approve; F12 contract; one response per ask; a voice hears only its subscriptions, and a heard line costs no model turn unless it ignites; wake packets are ranked idea lines with handles, fewer bytes than Beta 2's for the same day with recall@5 no worse |
| **M6** Daemon | Closes the terminal mid-command and reopens it; reads the suggested tier; loads and unloads a model | It feels as solid as tmux | Works with tmux off PATH; an 8 GB install stays at tier 0 |
| **M7** App | Uses the app in Work mode for a day; turns two dials; uses the overlay; turns Wi-Fi off and on from a tile; follows one ask on the system map | It is smooth and Ish always knows what is going on | Closing the app stops nothing; no Pad frame calls an owner command; no map wire crosses a box |
| **M8** Pad | Works one idea on the Pad with Lucy and Luke, edits a prompt, finds a tool by describing it | The Pad feels like a shared desk, not a chat | Generated renderer refused network, files and owner commands; a prompt edit is a draft |
| **M9** Hands | Grants three sessions (script, accessibility, browser) and watches one in Insight | Control is useful and Ish feels in charge | Act outside a grant refused; door windows refuse synthetic input; F12 ends a session mid-step |
| **M10** Soak | Lives in Beta 3 for a week with `--audit` each morning | Beta 3 ships | Clean upgrade from Beta 2; `--audit` clean on the week; evals beat M0 on recall and false wakes (judged on the recorded day) |

## 7. Release success metrics

Reported by `--evals` and `--audit` at M10, against the M0 baseline:

- Recall hit rate at 5 and mean reciprocal rank up, most on multi-hop questions.
- False wakes per day down on the owner's recorded day.
- Surprises handled without a voice up.
- Model turns per useful outcome down (read from the recording).
- Zero lost acknowledged messages in the kill and power-cut tests, zero audit failures across the soak week.
- Forget leaves no words in the log, the graph, the index or local backups, and every cause chain still resolves.
- Voices re-read less: on the replayed days, the share of turns that re-read something already known goes down.
- A fresh install on an 8 GB laptop with no Ollama: the terminal, Lazy, the deck and tier-0 recall all work, and nothing is downloaded without a yes.

## 8. Open decisions (the owner's)

Decided Dec 17 (Ish): Law 6 wording adopted (laws.md and doc 48). A 16 GB machine (tier 1) runs a local model **only when Ish asks**; the `team` profile's shared store is **SQLite per machine synced over NATS**, never Postgres.

| Decision | Needed by |
|---|---|
| Self questions S1 to S4 (55, Theory of self) | M5 |
| The Beta 3 name | M10 |
