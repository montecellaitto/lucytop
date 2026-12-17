# 52 · Architecture and communication contracts (next phase)

**Status:** DESIGN, Dec 16 (synced late Dec 16 with the architecture doc's purpose sentence, named blocks, app ladder, Insight and §I, and with 55; Dec 17: one response per ask (§3.2), the interface, front and back (§10, the architecture doc's §J), and storage and memory (§11, its §K; implementation spec in 57)). Written from the owner's working session of Dec 16 (the "LucyTop architecture (v1)" review of `main` at `24e7563`, end of Beta 2). The owner's rulings are recorded in 23 (Dec 16 section) and marked **(Ish, Dec 16)** here. Everything else is a proposal.
**Replaces:** 10 as the one-page picture of the system. 10 stays as history. Its diagram predates Lucy Control, the Mind window and the whole knowledge stack.
**Companions:** 53 (the next-phase plan, which orders this work), 54 (the interface: the Tauri app, the Pad, the control deck). The mind's theory (perception, attention, memory, recall, learning) is 51 and 55 (the theory of the mind); this doc covers the mind only where it touches the architecture. 56 is the Beta 3 implementation plan (milestones M0–M10 with user test points).
**Cohesion (Dec 17, proposal):** 60 is the tie-breaker for the idea unit, the message kinds, the durable and live lanes, durability and forget. Where this doc and 60 differ on those, 60 wins until the owner rules, and this doc gets fixed. The kind list in §3.2 is kept for history; the registry is 60 §3.3.
**Laws:** 48 comes first. The owner adopted the new Law 6 on Dec 17 (§8).

## 1. The system today, in one page

**The frame (Ish, Dec 17): a universal control plane.** LucyTop exists to operate, observe and understand the whole machine and every app on it, as the PRD (`Universal_Meta_Controller_PRD.md`) says. The mind serves that: it makes control more reliable, cheaper and smarter over time, and every choice in this doc is judged by it. The record is exact so every act can be audited and undone; the log (the machine bus's durable lane) is durable so every act traces back to its cause; recall comes before looking so familiar control gets faster and needs fewer model turns; the Laws and the owner's doors govern reach, not hard-coded limits; and ordinary work never requires talking to a model (the terminal, Lazy and the deck work without one).

**Purpose (Ish, Dec 16, replaces 51's).** "A mind of linked ideas that you and your voices share. It notices what matters on the machine cheaply and all the time, thinks in words only when it is worth the usage, and gets better at both." 51's version (cheap, emergent intelligence; local arithmetic all the time, language models as voices called only when needed) still describes the silent chamber. Two words are kept apart throughout (60 §1.1): the **machine bus** is the transport and the durable log; the **mental corpus** (the corpus callosum) is the mind's pub/sub that runs on it. 55 holds the theory behind it: the log is long-term memory, the graph is its present (a fold of the log), and the Stacks keep what is saved for later.

**Shape.** A collection plane is written once and read by everything. One collector per host writes machine state. Two supervised children do the expensive work: the task runner (all background model calls) and the librarian (all embedding, recall and the mind loop). The owner's views, the CLI and the two Claude Code voices only read the stores, talk over the event bus (today's machine bus), and change things through owner doors and Decisions.

**Size.** About 69k lines of Python under `src/lucytop/`: `knowledge/` ~25k (the mind), `ui/` ~15k, `plane/` ~9k, `lucy/` ~5.5k (mostly the MCP server), `llm/` ~3.4k, and `core/`, `jobs/`, `lazy/`, `models/` at 1–3k each.

### 1.1 Components and their boundaries

| Package | Owns | Process | Never does |
|---|---|---|---|
| `plane/` store, collector, service, readers, summary | Machine state, history, the state summary, the login service | Collector | Call a model; serve a UI |
| `plane/` machine bus, journal | The events outbox, live delivery over `bus.sock`, the timeline grouped into episodes | Collector (server); everyone (clients) | Lose or repeat an event within retention |
| `plane/` actions, pause, initiative, handoff, chat | One action lifecycle, F12, Initiative, Luke-to-Lucy handoffs, the owner's group chat | Library code in many processes | Decide at a door that is not the owner's |
| `plane/tasks.py` | Background model runs with budgets and grants | Task runner | Use a shell; run while paused |
| `llm/` gateway, adapters, tools, chains, canary | Stateless provider-neutral calls, masking and caps, the graded tool catalog, chains, the no-tools canary | Task runner, Lazy | Decide what is safe (the catalog does) |
| `knowledge/` librarian, embed, engine, library, recall | Indexing, embeddings, exact vector search, hybrid recall | Librarian | Read outside the guard; let callers load a model |
| `knowledge/` mind, surprise, attention, monologue, memory, outcomes, ideas, dream, selfmod | The state of mind | Librarian (writer); readers anywhere | Treat a remembered item as an order |
| `knowledge/` stacks, stackgit, erase, lineage | The Stacks in git, forget-erase with lineage | Librarian and owner doors | Let a voice write `instructions/` or erase |
| `lucy/` panes, mcp, drafts, settings | The two Claude Code voices, their MCP server, drafts | Voice panes | Run caller-supplied commands |
| `lazy/` | Lazy Terminal: real zsh with a tiered router | Lazy pane | Run anything without the owner's Enter |
| `ui/` | Every curses view, the key grammar, click maps | tmux panes | Collect on its own |
| `jobs/`, `models/`, `native/` | What the collector reads; local model servers and GPU; Swift sensors | Collector | Know about panels or meaning |
| `core/` | Config, interpreter, install, masking, text | Everywhere | — |

Two boundaries matter most for the next phase:
- **The tool catalog** (`llm/tools.py`) is the one list of what any AI may call, each tool graded. Every new capability, computer control included, enters here.
- **The owner's doors.** Only an owner door (a key in a view, the CLI, a prompt typed in a voice's pane) can approve, erase, set Initiative or change the Laws. A voice proposes, never decides.

### 1.2 Stores

| Store | Holds | Writer | Kind |
|---|---|---|---|
| `state.sqlite3` | Latest readings, history, changes, rollups, journal and episodes, the events outbox, actions, tasks, LLM call accounting, memories, lineage | Collector for state; each subsystem for its own tables | The record: exact, never decided by meaning |
| `knowledge.sqlite3` + `knowledge-vectors.npz` | Documents, chunks, FTS5, the file map, vectors | Librarian only | Rebuildable |
| `mind.sqlite3` | Nodes, edges with validity and confidence, per-voice activation, signal logs | The librarian's mind loop | Working memory |
| Stacks folder | Markdown pages, one git repo | Owner, Lucy, Luke, librarian (each commit authored) | Versioned; revert is a commit |
| `config/` and data-folder overlays | Settings, prompts, the Laws, narratives, recipes, tasks | Owner through `lucy_settings`; selfmod within scope | Versioned; voices only draft |

The machine bus is not a separate store: the `events` table is the record and `bus.sock` is its live delivery.

### 1.3 Three flows carry most of the system
1. **The machine changes.** A collector job reads, masks, writes `latest`/`history`/`changes`/metrics and publishes `state.changed.<job>` on the live lane (delivered across processes, not kept on the mind's log; 60 §3.4). The mind loop updates that stream's prediction and scores surprise. Surprise above the learned bound raises attention and, within Initiative and budget and not while paused, may wake a voice.
2. **The owner says something.** A line goes into the owner's stream; `plane/chat.py` files it into a conversation and delivers it verbatim to that conversation's voices. Today delivery is `tmux send-keys`, gated on busy, typing and F12.
3. **A voice acts.** On wake the `UserPromptSubmit` hook prepends the wake packet. The voice reads through MCP tools and acts through catalog tools; anything consequential becomes an action row. `knowledge/outcomes.py` pairs the act with readings before and after it, and learning follows.

### 1.4 The constraint that drives this doc
LucyTop owns everything around the model (context, memory, tools, approvals, accounting), but the only tool-using agent loop it runs is Claude Code's, inside a tmux pane. The local-model path is text in, text out. Local voices, computer control and leaving tmux all need a loop LucyTop owns. §2 is the answer.

## 2. The target process model

**Decided (Ish, Dec 16): LucyTop owns its voice loop, and Claude Code powers it on the owner's subscription. No paid API: it is too expensive.**

| Process | Today | Target |
|---|---|---|
| Collector | Yes | Unchanged. Never touches a model |
| Task runner | Yes | Unchanged |
| Librarian | Yes | Also Mike's automatic mode (§5) |
| **Session host** | — | New. Runs each voice (Mike, Lucy, Luke) as a headless Claude Code process; owns their input, output, interrupts and session ids; holds Mike's router and the Approvals queue; owns the PTYs for the terminal |
| **Tools host** | — | New. Runs folder tools and chains in subprocesses (§4) |
| Clients | curses views in tmux | The Tauri app (main surface) and a thin terminal client, both on one typed protocol (54) |

The daemon is these processes together, running as the login service it is today. Closing a client stops nothing.

### 2.1 The voice runtime (§C of the Dec 16 review)
Each voice becomes a long-running headless `claude -p` process started by the session host, streaming JSON in and out, with its saved session resumed by id.

| Concern | Today (tmux pane) | Headless engine |
|---|---|---|
| Input | `tmux send-keys`, guessing whether it is idle | JSON messages on stdin: owner lines, handoffs, wake packets |
| Output | Stop hook plus `read_pane` | Typed events on stdout (text, tool calls, results, usage) straight to the machine bus (into the mental corpus), streams, journal and Pad |
| Native tool approval | A prompt in the terminal | `--permission-prompt-tool` turns each request into a LucyTop Decision |
| Interrupt | Keys into the pane | SIGINT or the stream's interrupt, then resume |
| Conversation | Claude Code's saved session | The same, by session id |
| Tools | LucyTop MCP server | Unchanged: the catalog stays the one list |

What stays true:
- **Terms.** Run the unmodified `claude` binary as published, with the owner's own login, for the owner alone. Never `--bare` (it ignores the subscription login and needs an API key). The Agent SDK with a subscription login is a grey area; the CLI is the safe route.
- **Usage limits are the budget.** Session and weekly limits replace dollars. The mind stays local arithmetic, Mike runs small by default, and the stream's usage-limit retry events feed the existing "AI offline" backoff so LucyTop waits quietly.
- **Local models stay an option.** The same runtime interface can later get a second engine LucyTop drives itself (for example Ollama with tool calls) for cheap or private work.

### 2.2 Leaving tmux (§D)
tmux does five jobs today: layout and drawing, process host, input into the voices, output from them, and persistence. Only the first is drawing. The session host takes over jobs 2 to 5 and serves one typed protocol over a Unix socket and WebSocket. The views become clients, and the main surface becomes a choice: **decided (Ish, Dec 16), a Tauri desktop app** (54). The daemon sends state plus deltas, never redrawn frames, so clients can animate smoothly between them.

## 3. Communication architecture

> **The contracts as built (M2, Dec 17): [`docs/message-protocol.md`](../message-protocol.md).** It has every kind, its exact shape, who may send it and how it is used, and a test keeps it equal to the code. Where this section's tables differ, that page wins.

Two kinds of channel. Most messages are **published on the machine bus**, so anyone who cares can listen (in the mental corpus, a participant subscribes) and the mind perceives them like anything else. A few are **direct requests** that need an answer (recall, a tool call, showing something on the Pad). These go point to point but are still journaled with `from` and `to`, so the system map and the audit see them too.

### 3.1 The channels

| # | Between | Carried by | Messages | When |
|---|---|---|---|---|
| 1 | Owner ↔ Mike | Direct: the talk line, `--say` | `say` (the owner's words), `reply`, `ask` (asked once) | Whenever the owner speaks |
| 2 | Mike → Lucy, Luke | Session host (the voice's stdin), copied to the mental corpus | `deliver` (the owner's words verbatim plus a routing note), `assign` | After routing |
| 3 | Lucy ↔ Luke | Mental corpus | `handoff`, `result`, `propose`, `agree` | Luke plans, Lucy reports back |
| 4 | Librarian ↔ Mike | Mental corpus up, librarian socket down | Up: `escalate`. Down: `request` (re-index, recap, test a hypothesis, attend to X) | When the automatic mode can't decide; when the deliberate mode wants something |
| 5 | Voices → tools host | Direct: MCP | `tool.call` → `tool.result`; a heavy act becomes `action.proposed` | During a turn, inside a grant |
| 6 | Anyone ↔ Pad | Direct | Out: `pad.show`, `pad.edit`. In: `pad.input`, published on the machine bus | On request |
| 7 | Owner → owner doors | UI keys, CLI | `decide`, `forget`, `pause`, `initiative`, `laws` | Only the owner |
| 8 | Owner doors → tools host | Store and machine bus | `action.decided` releases or cancels; `pause` stops everything | When the owner decides |
| 9 | Every component ↔ machine bus | `bus.sock` over `events` | `idea.*` (form, revise, link, commit…), `utterance`, `observe` (durable); `state.changed` (live lane, not on the log); tool and action events. Kinds and lanes: 60 §3.3, §3.4 | All the time |
| 10 | Machine bus ↔ perception and attention | The librarian subscribes | In: everything. Out: `wake` (voice, why, surprise) and attention changes | Within Initiative and the usage budget; never while paused |
| 11 | Voices ↔ memory and recall | Direct: `recall.sock` | `recall.query` → hits, each with its path, strength and `local_only` | During a turn, bounded |

### 3.2 The message envelope
Every message, on the machine bus or direct, has the same envelope:

```
{ id, at,
  from:   component[:function]   # mike, lucy, luke, librarian, owner, collector, tools, pad
  to:     component | topic      # a direct recipient, or a topic
  kind:   say | reply | response | ask | deliver | assign | handoff | result | propose | agree |
          escalate | request | tool.call | tool.result | action.proposed | action.decided |
          pad.show | pad.edit | pad.input | thought | idea | observe | loop.changed |
          state.changed | wake | recall.query | recall.decided | recall.hits | memory.state |
          exec.out | app.in | decide | forget | pause |
          act | system.topology | system.map | state.changed.models | # §10
          sub | unsub | schedule                                         # §11.14, 57 §5b
  cause:  id                     # the message that led to this one
  intent?, conversation?, loop?, item?, refs[]   # intent: the input kind of an owner line (§5.2); item: the idea, page or tool it is about
  rev?, prev?                    # for malleable items: revision and the one it replaces
  confidence?, local_only,
  body }
```

`from` names the function, not only the process (`collector:storage`, `librarian:mind_loop`, `session:mike`). Machine bus events already carry a topic and journal entries a source; the gaps are recall requests, MCP tool calls, gateway calls and handoffs, which get the same tag where they are already journaled or accounted.

**The registry (60 §3.3).** The kinds above are being folded into one registry of five families (speech, mind, world, control, plumbing), each kind marked durable or live: `idea`/`thought` become `idea.form`, `idea.revise`, `idea.link` and the other movements of 55; `reply`, `result` and `recall.hits` fold into `response`; `state.changed` is live. Every mind message carries ideas as deltas, not free text (60 §3.2). M2 builds its schemas from the registry.

**Input kinds.** Every line the owner types carries its kind in the envelope's `intent` field: `shell`, `lazy`, `plan`, `act`, `task`, `prompt`, `context`, `meta`, `internal`, `question`, `answer`, `discussion` or `other`. The kind decides the route (§5.2), and the system map shows each line's hop from Mike to where it went.

**One response per ask (Ish, Dec 17: one standard place to receive a response).** Every ask (`say`, `deliver`, `assign`, `handoff`, `recall.query`, `tool.call`) gets exactly one `response` back to the asker. Its `cause` is the ask's id, so no new field is needed. Its body is {status: working | answered | needs_you | failed, answer (gist first), origin (memory, rung, voice, source), changes (acts, each with its undo ref), next (what is needed, linking the Approvals item), more (a Pad target)}. Later updates to the same ask are revisions of that one response (`rev`, `prev`), never new messages. Today's `reply`, `result`, `tool.result` and `recall.hits` stay as the steps underneath, and the asker's response is assembled from them. When the asker is the owner, Mike assembles the response from what the voices return, and it lands in the Reply, the one place the interface gives answers (§10.1, 54 §12).

### 3.3 Invariants (any implementation must pass them)
1. **The owner's words travel verbatim.** Only an owner door emits `say`, and every `deliver` carries the owner's text unchanged.
2. **Only an owner door emits `decide`, `forget`, `pause`, `initiative` or `laws`.** Nothing else can, including computer control and Mike. Mike gathers and presents every request in one queue; presenting is not deciding.
3. **Thoughts and ideas never wake anyone.** Only `wake` (from attention, gated) or `deliver` starts a voice's turn.
4. **Every message has `from`, `to` and `cause`.** Following causes back always ends at an owner line (`say`) or the world (`observe`), never at nothing; a habit's run points at the `observe` it answered (60 §3.5). The schema makes `cause` required for every other kind, and every idea and link carries `author`, `cause` and `source`.
5. **`local_only` never crosses to a cloud engine.** The session host checks this before writing to a voice's stdin.
6. **F12 holds `wake`, voice `deliver`, `handoff`, `tool.call` and the running of actions.** The owner's `say` and `decide` still flow.
7. **Revisions, not overwrites.** A changed thought or idea is a new message with `rev` and `prev`; the history stays.
8. **Bounded.** Every channel has a size bound. Over it a message is refused, never cut, as the gateway does today. Runaway loops are stopped by circuit breakers, not caps (Ish, Dec 17; 60 §3.9): a loop that adds nothing new is paused and the owner told; no per-voice allowances.

**As settled in M2.** 4: an owner-door act may also start a chain, when nothing led to it; a message whose cause nobody recorded is kept, hung from an `observe` that says so, and counted. One response per ask: until Mike (M5), each voice's reply is the response to its own `deliver`. 6: F12 does what it did in Beta 2; the full rule comes with Mike (M5). `assign`, `escalate` and `request` wait for him too.

### 3.4 Named blocks: the way out, the way in, and memory (Ish, Dec 16)
The system map has to show where work leaves LucyTop, where results come back, and which memory an answer came from. These are named parts of the architecture, each with its own messages. The system map (54 §3.2) uses these names.

| Block | What it is | Messages |
|---|---|---|
| **Execution out** | The one way acts leave LucyTop for the machine and the world: the shell, app routes (§6.1), synthetic input, the browser, anything sent. Every act passes its grade or grant check here and is journaled with a before-and-after snapshot. Nothing changes the world another way. | `exec.out` |
| **Application in** | The one way results and observations come back from apps and tools: tool output, accessibility snapshots, app events, fetched pages, Insight's structure. Each is fingerprinted and filed by the librarian (seen once, known, §6.3) before a voice uses it. Collector readings keep their own path. | `app.in` |
| **Librarian in the mental corpus** | The librarian is a full mental corpus member, not only a socket behind recall. It hears everything and publishes `idea.*`, `observe`, `recall.decided` and the asker's `response` (60 §3.3). `recall.sock` stays the fast path, but every query and answer is also put on the machine bus, so the map sees it. | (all) |
| **Retrieval decision** | Inside the librarian: the function that decides which rung of the recall ladder answers (exact record → full text → vectors → graph walk → source pointer → look at the machine → a model) and why. | `recall.decided` {query, rung, why, cost, hit} |
| **Memory state** | One block per store of memories (a memory is an idea; these are where memories live), showing what it holds now: the log (long-term: everything heard and done), the graph (the present: live ideas, episodes, conversations, open loops), front of mind and each voice's working set, the Stacks (saved for later), the world record and index, and know-how (tools, skills, prompts). These follow 55's levels and 60 §1.1's map. Every recall answer carries its `origin` (the store, the rung, the memory and its provenance), so the UI can say where it came from. | `memory.state` (a live view), `origin` on the recall `response` |

### 3.5 Formalizing it (done in M2)
- The envelope and each `kind` become JSON Schema files under `config/data/schemas/messages/`.
- The invariants become contract tests that run on recorded traffic (a real day plus 51's simulated day), beside the structure tests.
- The system map (54) and `--audit` read the same tags, so "what talked to what" is also how a voice is shown never to have reached a door.

## 4. The tools layer (§A)

Today there are four rungs and a gap in the middle:

| Rung | What it is | Where it lives today |
|---|---|---|
| Skill / recipe | Words: how and when to do something | Runbook recipes, Stacks pages, context recipes |
| **Tool** | A small program with a contract: inputs, outputs, grade, platform needs | **Missing.** Catalog tools are Python functions in `lucy/mcp.py` |
| Chain / habit | A declarative composition of tools, no model | `llm/chains.py`, approved as ★ shortcuts |
| Subsystem | A part of LucyTop | `src/lucytop/…` |

The owner found reusable tools the most convenient thing to build: more than a skill, less than a full program **(Ish, Dec 16)**. Sketch:

```
tools/<name>/
  tool.yaml     # name, purpose, inputs, outputs, grade, needs (screen, input, network, files), platforms
  run           # the program (any language), run by the tools host
  README.md
  test/         # at least one recorded run
```

- **One catalog still.** Each `tool.yaml` loads into `llm/tools.py` with its grade and roles, so MCP, task grants, chains, Lazy and the CLI see the same tools. The catalog stays the security list.
- **Approval by hash.** A new or changed tool folder is inert until the owner approves it; approval pins a hash of the folder. A voice may write a tool as a draft, never enable it.
- **The tools host runs it.** A subprocess with a timeout, a scratch folder, masked I/O and outputs under `<data>/artifacts/`. Journaled; a heavy act becomes an action row, so outcomes learn from tools like any act.
- **Grade floors in code.** A tool that declares screen, input or network access cannot be graded below `heavy`, whatever its YAML says.

**Personal, malleable, chainable, disposable (Ish, Dec 16).**
- Personal: the owner's and the voices' tools live in the data folder beside the repo's built-ins, found by meaning, so a voice reuses before it writes.
- Malleable: versioned like a Stacks page; starting from a similar tool is a fork with lineage, never a blank page.
- Chainable: chains compose folder tools exactly as they compose catalog tools, so a working chain can become a habit.
- Disposable: a **scratch** tool is made for the task at hand, runs only inside the current session grant and sandbox, and expires with it. A **kept** tool is a scratch tool the owner chose to keep; that is when hash approval applies.

Tools are made at any time, as needs come up, never scheduled by phase **(Ish, Dec 16)**. Screen recording was one example, not a priority.

### 4.1 One catalog for tools, skills and prompts
The owner asked for catalogs of all three **(Ish, Dec 16)**. One shape, three kinds:

| | Tools | Skills | Prompts |
|---|---|---|---|
| What | Code with a contract | Words: how and when, which tools to use | The text a voice or task starts from |
| Stored | `tools/<name>/` | `skills/<name>/SKILL.md` | `prompts/<name>.md` |
| Built-in vs personal | Repo vs data folder | Same | The repo's base prompts plus overlays, as today |
| Who changes it | Scratch: within a grant. Kept: the owner's hash approval | A voice may write or revise, versioned with its author | Drafts only; the owner applies. `laws.md` and `instructions/` stay owner-only |

Shared by all three: versioned in git through `stackgit` (authored commits, revert, forks keep lineage); one entry card (name, purpose, kind, version, author, status scratch/kept/approved/retired, use and accessibility); links in the item graph (a skill uses tools, a prompt includes skills, a chain composes tools); indexed by the librarian and found by meaning; loaded progressively (the wake packet lists the few most relevant by name and purpose, and a voice opens the body when it needs it). It is shown in the Catalog instrument (54).

## 5. Roles: Mike and the metacognition (§H)

**Decided (Ish, Dec 16): a fourth role, named Mike, the conscious interface.** Mike is the one the owner talks with. It discerns what is happening and who should do what, and referees between Lucy and Luke instead of Luke.

| Role | Does | Never does |
|---|---|---|
| **Mike** | Talks with the owner. Reads the whole mind and says what is happening. Decides who takes what: Lucy, Luke, the librarian, a habit or tool, or the owner. Referees process: closes, merges, recaps, breaks loops. Runs the task list. Points the Pad. Distills | Acts on the machine or plans the work. Holds read and route tools only. Never approves |
| Luke | Plans and leads Lucy's work | Referee (moves to Mike) |
| Lucy | Acts | — |
| Librarian | Mike's automatic functions: filing, indexing, dreaming, ideas, signals, self-tuning. Guided by Mike and by what is in the mental corpus, it moves memories to where they need to be to be used, and fetches them when a voice needs them (Ish, Dec 17; 60 §1.1) | Direct anyone |

**The parts as a brain (Ish, Dec 16; 55).** Mike is consciousness: he talks with the owner, knows what is going on, schedules which voice speaks next and spends the usage budget (the subscription's allowance is the attention budget: a reserve for the owner, the ignition threshold rising as it falls, idle work in idle time). Luke is executive function, Lucy is action, the librarian is the limbic system and memory management, and the mental corpus is the corpus callosum. **The librarian moves memories (Ish, Dec 17).** Guided by Mike and by what is in the mental corpus, it moves memories to where they need to be to be used: from the log into the graph (rehydrate), up into front of mind and a voice's working set, down to dormant, and into the Stacks (consolidate). When a voice needs a memory, the librarian fetches it (recall, the wake packet's nearest items). It decides where a memory sits, never what the world does. Mike is also a general AI (§6.3), but he still acts through Lucy and the tools host, never directly.

**Sends and pulls tasks; one approval queue (Ish, Dec 16).** Mike hands work out (an open loop to Lucy, a plan to Luke, a request to the librarian, a run to the task runner, a tool session to the tools host) and pulls status, results and blockers back into the task list. Every request that needs the owner's yes (a heavy tool call, a computer-control grant, a forget, a draft prompt, a kept tool, a habit) arrives at Mike, who groups and explains it, then presents it at one owner door, the Decisions instrument. Mike never approves, never on the owner's behalf, and cannot set anything to "always yes". Invariant 2 stands.

**One metacognition, two modes (Ish, Dec 16).** The librarian is Mike's automatic side; Mike is the deliberate side.

| | Librarian: automatic | Mike: deliberate |
|---|---|---|
| Runs | All the time, mostly local arithmetic | When the owner speaks, when the automatic mode can't decide, or when the owner looks |
| Watches | What is found and missing, surprise, repetition, loops, its signals | What is going on overall, who has what, whether its own routing and distilling are right |
| Does | Files lines, indexes, dreams, offers ideas, tests hypotheses, self-tunes within `selfmod.SCOPE` | Talks, routes, referees, distills, points the Pad |
| Model use | Rare (background tasks) | A small model by default, a stronger one for hard calls |

Mike can ask its automatic side for a re-index, a recap, a hypothesis test or attention to something. When the automatic mode isn't sure it escalates to Mike instead of guessing, and only Mike brings it to the owner. In code they stay separate processes sharing one contract (channel 4). The Mind window shows the librarian's stream as the automatic register and Mike's as the deliberate one.

**It distills.** Notes and logs need no on-screen timestamps **(Ish, Dec 16)**: Mike turns streams, log lines and notes into a short current picture (what is going on, what was decided, what is open, who has it). The record underneath stays exact. Each distilled line carries lineage and the lowest confidence of its sources, and replaces Luke's `recap:`.

### 5.1 Rules Mike is built to (review of Dec 16)
| # | Risk | Rule |
|---|---|---|
| 1 | Telephone game | The owner's words always pass verbatim; Mike adds a routing note beside them |
| 2 | Referee becomes decider | Mike referees process, never substance; a real disagreement still reaches the owner with both views |
| 3 | Single point of failure | Routing stays in code (`chat.py`); if Mike is down, lines route as today and the surfaces say so |
| 4 | Cost | Idle by default: it speaks when the owner speaks, when code routing is unsure, or when the owner looks. Machine surprises keep waking voices through Initiative, not Mike |
| 5 | Drift in the picture | Every distilled line carries lineage and confidence; no voice acts on the picture alone |
| 6 | Overlap with the librarian | Resolved: one metacognition, two modes |
| 7 | Overlap with Luke | Mike decides which role takes something; Luke decides how, and still hands steps to Lucy |

Also: Lucy's and Luke's own streams stay visible so Mike never becomes a curtain; Mike reads the Stacks' `models/owner` pages as guesses, never orders; `@lucy` and `@luke` still reach a voice directly; 51's simulated day is re-run with Mike in front and scored on right role, verbatim words, cost and owner corrections.

### 5.2 What the owner types, and where it goes (Ish, Dec 16)
Everything the owner types arrives at Mike first, and the first thing Mike does is decide what kind of input it is. The owner named the kinds; the routing is a proposal.

| Kind | Example | Goes to | Model used? |
|---|---|---|---|
| Shell command | `du -sh ~/Library` | The owner's terminal in the dock, run as typed. Mike only hears it in the mental corpus | No |
| The essence of a shell command (a Lazy command) | “what’s eating my disk” | Lazy’s router (rules → learned shortcut → model) proposes the command; the owner's Enter runs it | Only if no rule or shortcut fits |
| Instructions that need planning (Luke-like) | “work out how to move my photos to the NAS” | Luke makes a plan (a planned loop); Lucy carries out the steps | Yes |
| Instructions to act (Lucy-like) | “empty Downloads” | Lucy, inside a grant; anything irreversible goes to Approvals | Yes |
| Taskings | “research Tauri plugins by Friday”, “every Monday tidy Desktop” | Mike opens a task (a tracked loop with an owner and a cue) and it shows on the task list | Only to assign it if unclear |
| Prompts | a prompt to run as written | The voice or task the owner names, verbatim; kept in the prompt catalog if the owner saves it | Yes |
| Context | “the NAS is offline this week” | No voice turn. Filed as the owner's memory at full confidence; it raises what it touches in the graph | No |
| Meta prompts | “write a prompt that summarizes my week”; “how are you deciding what to look at?” | Prompt-making: Mike drafts the prompt on the Pad, saving it is a Decision. Metacognitive: Mike answers from its own record and the librarian’s signals | Yes |
| Internal directions (to LucyTop itself) | “pause Lucy”, “open the system map”, “Initiative low” | Lucy, who carries them out on LucyTop through its own commands (Ish, Dec 16). Mike shows the exact command; anything at an owner door (approve, forget, the Laws, Initiative, F12) still waits for the owner's key, because Lucy can never operate a door (Law 0) | Only if no rule fits |
| Questions about what’s going on | “what’s Lucy doing?” | Mike answers from its picture, the task list and the system map | Usually not |
| Answers about what’s going on | the owner's reply to a voice’s question | The voice that asked, by the question’s id | No |
| Discussion | “I’m thinking we should…” | Mike; other voices join by ignition; ideas form on the graph | Yes |
| Other | anything unclear | Mike asks one short question, or treats it as discussion | Maybe |

**How Mike classifies (guess).** Cheapest first, like everything else: explicit prefixes win (`$` shell, `@lucy`, `@luke`, `/` internal), then rules (shell syntax, as Lazy detects today; known LucyTop commands), then a small classifier over embeddings, and a model only when unsure. The kind is shown on the Say line before it goes (“→ Luke · planning”), one key corrects it, and corrections teach the classifier.

The theory's view of the same kinds (what memory each becomes, what it costs) is in 55, "Kinds of input from you". The Beta 3 plan builds and tests this in M5 (56).

## 6. Computer control (§B)

**Decided (Ish, Dec 16): complete computer control.** LucyTop is a control plane, not an AI helper. Anything the owner can do at the Mac should be possible: any app, any input, the shell, files, system settings. The design no longer limits reach; it governs how LucyTop acts, through the Laws and the owner's doors.

- **Perception:** structured first (the app's own interface, scripting, the accessibility tree), the front app and idle time as cheap surprise streams in the world record (not the idea graph), the screen only last (§6.1). Everything seen on screen is `local_only` by default.
- **Effectors:** the shell, files, settings, app CLIs and URL schemes, AppleScript, JXA and Shortcuts, accessibility actions, browser control, and synthetic mouse and keys. Each is a tool (§4); acting is graded `heavy` by a floor in code unless a session grant covers it. Every act leaves through Execution out (§3.4).
- **Per-app tiers are the owner's settings**, not code limits ("Terminal: ask every time", "Mail: never send without me"). They start cautious and only the owner changes them.
- **Session grants, approved through Mike.** A multi-step task is approved once in Mike's queue as a bounded session: goal, apps, allowed routes, time, and a spend gauge the owner turns up or down (a dial, not a hard cap; Ish, Dec 17). Inside it reversible steps run; send, delete, pay and settings changes are asked every time (Law 1); F12 ends it at once. Every step is journaled with a before-and-after snapshot, which feeds outcomes. This replaces "one act, one Decision".
- **Borrowed patterns:** Open Interpreter's lesson (let a voice write one small script that does many steps, not one model turn per click); OpenClaw's gateway that owns sessions and tools, skills loaded by name, approval policy outside the model, and one signed helper holding the macOS permissions.

### 6.1 How it reaches every app: the route ladder (decided, Ish, Dec 16)
Each app offers some routes and not others. Use the most structured route the app offers and step down only when it fails. Higher routes are exact, cheap and know what a step means; lower ones work on anything but cost more and see only pixels.

| Route (best first) | What it is | Tool family | Cost per step |
|---|---|---|---|
| 1. The app's own interface | A CLI (`gh`, `git`, `brew`), a URL scheme, an app's MCP server or API, `open`, `defaults` | `app.cli` | One tool call |
| 2. Scripting | AppleScript, JXA and Shortcuts through the app's dictionary | `app.script` | One call per script |
| 3. Accessibility tree | Read a native app's UI as a tree and press, set or pick by element; works in background windows | `ax.see`, `ax.act` | A few thousand tokens of tree text (guess) |
| 4. Browser control | DevTools protocol in LucyTop's own browser profile | `browser.*` | Like 3 |
| 5. Screen and vision | Screenshot, find the target by sight, synthetic input | `screen.see`, `input.*` | An image per step |

- **App cards** in the catalog (§4.1) hold, per app, the routes that work, the owner's tier and learned recipes. A recipe that works becomes a skill and replays without a model.
- **Grades.** Looking is light. Acting is heavy unless a session grant covers it. Routes 1 and 2 know the verb, so send, delete, pay and settings changes are caught and asked every time. Route 5 can't tell what a click means, so it runs only inside a session grant.
- **The ladder is also the budget plan:** script many steps per turn, cache accessibility trees, use on-device OCR before an image, replay recipes. Mike shows a session's spend on its gauge and nudges the dial, never stops it on a fixed number.
- **Claude Code's own computer use** only runs in an interactive session, not with `claude -p`, so the headless voices (§2.1) need LucyTop's own effector.

**Decided (Ish, Dec 16):**
1. **The ladder.** Structured routes first, vision last.
2. **Borrow, build if needed.** Start with Peekaboo (MIT, the Mac tool OpenClaw uses) behind LucyTop's own tool names; write our own helper only where it falls short. This replaces the earlier fixed `LucyHands.swift` verb set.
3. **A LucyTop browser** with its own profile, none of the owner's logins unless the owner hands one over.
4. **Claude gets vision only when the owner explicitly allows it.** By default nothing from the screen goes to Claude: perception is the accessibility tree, scripts and on-device OCR or a local model. Vision is a grant given through Mike, for a session or an app, and it shows while it is on.
5. **Background first.** LucyTop works in background windows and asks before taking the foreground.

**macOS permissions.** Accessibility, Screen Recording, Automation (asked once per target app) and probably Full Disk Access are held by one signed helper (the Tauri app or a Swift helper beside `native/`), which the daemon talks to over a local socket. That helper also enforces Law 0: it knows LucyTop's door windows (and Insight) and refuses synthetic input into them.

### 6.2 Insight: see what's happening in a window (Ish, Dec 16)
Because work happens in background windows, the owner needs a way to look in. Insight is a live view of any window LucyTop works in: by default its structure (the accessibility tree, with the voice's target highlighted), the step it is on, the next step, the route in use and what the session has spent. **Decided (Ish, Dec 16): structure and steps by default; the window's picture is captured only when the owner asks**, by the signed helper with per-window ScreenCaptureKit capture, streamed to the desktop app only, kept on the Mac and never sent to a voice unless vision was granted. Pause, take over and hand back are owner keys (doors), never a voice's. Insight is an instrument on the control deck (54 §3.2) and reads the session's own journaled steps, so it is a live window onto the log, not a second record.

### 6.3 Knowing the computer, and Mike as a general AI (Ish, Dec 16)
**Seen once, known.** Mike should know the machine "like the back of his hand" and never look up again what he has already seen.
- **Every look is filed** (a file read, a listing, an accessibility map, a setting, a page, a command's output) in the world record with a fingerprint (path, size, mtime and hash; URL and version; app and version) and a short summary, embedded by the librarian. It comes in through Application in (§3.4).
- **Recall before looking.** An unchanged fingerprint (a cheap check, no model) means the stored answer is used. File-system events and the collector's jobs mark what changed, so nothing is polled.
- **The cheapest level first.** Recall always returns the raw lines from the lowest level (55), found cheapest first: exact lookup in the log and the record → full text → vectors → a walk of the idea graph → a source pointer → look at the machine → a model. The retrieval decision block (§3.4) picks the rung.
- **What matters goes to the Stacks**; dreaming walks the index and the idea graph together for new ideas; indexing follows folders the owner allows and never touches secrets; recall counts the looks it saved, so the status strip can show tokens and time saved.

**Mike as a general AI.** Mike uses the computer the way the owner would: research, documents, calendar, mail, tasks and notes. Web search and fetch, document tools and app routes are catalog tools; Mike sends the work to Lucy or a research task and pulls the result back. Results go into the Stacks (reference pages, people pages, project pages with their open loops). Sending, paying, booking and deleting go through Mike's approval queue to the owner; personal content is local only.

**A memory holds the gist, its links and the way back (Ish, Dec 16).** "Memory" is the system; "a memory" is one item, and a memory is an idea (a snippet, information, a prompt, context, a question, a reply, a relation, or a collection). Wherever it lives, it carries:
- **the gist**, a few lines in Mike's words with its embedding, which answers most recalls;
- **its associations** (the `related` field): embeddings of what it was related to when made, plus explicit links, so recalling one triggers its neighbours;
- **its provenance** (the `source` field): the source (URL, file, app, person, conversation), where in it, how it was found, when, and the source's fingerprint then. A pointer, not a copy: if Wikipedia was the source, Mike keeps what he learned and a link to the page. A changed fingerprint flags the memory for a refresh.

The gist, related ids and provenance live in the Stacks page's front matter (versioned, readable); the embeddings live beside it in the knowledge store, rebuildable (a reading). Provenance extends today's `lineage` table.

The only limits in code come from Law 0, not from caution about reach:
1. **It never operates LucyTop's own doors.** It cannot approve its own Decision, answer its own ⚠ card, lift F12, change the Laws or `instructions/`, or edit its guards. Door views refuse synthetic input while a voice-driven session runs.
2. **Secrets stay masked.** Password fields and keychain prompts are never read or typed by a voice; a step that needs a credential hands over to the owner.
3. **F12 always wins**, with no model involved.

## 7. Safety boundaries (unchanged, plus new rows)
These live in code; the Laws explain why but loosen nothing. Masking before anything is stored, sent, published or journaled. One graded tool catalog. One action lifecycle (exact arguments, re-checked live, expiring). Owner doors. F12. Lazy's Enter. The indexer guard. Provider lockdown with the canary and no silent metered fallback. Bounded self-modification. Isolation of the live session in tests.
**New rows:** computer control acts through session grants and the three code limits of §6; nothing from the screen reaches a cloud engine without the owner's vision grant (§6.1); the signed helper refuses synthetic input into door windows and Insight.

## 8. Law 6: adopted (owner, Dec 17)
Law 6 before: "Think together. Luke plans and leads the work, Lucy acts, honest agreement with the owner; the librarian reflects."
**Adopted (owner, Dec 17: "law 6 wording is fine"):** "Mike, the consciousness, listens, discerns and referees; Luke plans; Lucy acts; the librarian remembers and reflects." In `config/prompts/laws.md` and 48 it reads in full: "Think together. Mike, the consciousness, listens, discerns and referees; Luke plans; Lucy acts; the librarian remembers and reflects, and never directs. With the owner you reach answers by honest agreement: give a reason, name a doubt, never agree just to agree." It follows the role map in 55 (Mike consciousness, Luke executive function, Lucy action, the librarian limbic system and memory management, the mental corpus the corpus callosum).
Only the owner changes the Laws (Law 8). Mike's Phase 2 (53) and milestone M5 (56) no longer wait on it.

## 9. Open architecture questions
Each has a current lean.
1. **The daemon:** a separate session host beside collector, task runner and librarian? Lean: yes; the collector stays small and never touches a model.
2. **The protocol** between daemon and clients? Lean: one typed protocol over a Unix socket and WebSocket.
3. **Where tools live:** repo, data folder or both? Lean: both; data-folder tools need hash approval.
4. **Can a voice write a tool?** Lean: yes, as a draft or scratch tool; the owner keeps it.
5. **Session grant defaults:** settled (Ish, Dec 17): no hard caps; a grant has a time and a spend gauge the owner turns.
6. **One item model across the stores?** Settled by 55: a memory is an idea of one shape (text with revisions, kind, author, refs, links, accessibility, confidence, validity, lineage, commitment, related, source, `local_only`); the stores are where memories live. The Beta 3 plan builds it in M3.
7. **One Mac, or other machines as nodes later?** Open.
8. **Is Mike mostly code with a model on call?** Lean: code routes; a small fast model speaks and judges.
9. **How often is the picture distilled?** Lean: when the owner looks or returns, and at the end of a conversation.
10. **Can a voice point the Pad while the owner works in it?** Lean: it offers while the owner is typing or editing, and shows directly otherwise; it never switches the owner's window mode.
11. **Which perception comes first** for computer control? Lean: the structured routes and the front app; the screen only on demand, and to Claude only with the vision grant.
12. **Signing:** does the owner have an Apple developer certificate for the helper and the app, or does Beta 3 run unsigned on the owner's Mac only? Open (56).

## 10. The interface, front and back (§J; Ish, Dec 17)
The owner's interface rulings of Dec 17 from the design work (canvas board 8 and the system map board), and what each needs from the Tauri app (front) and from the daemon, its events and its stores (back). 54 §12 draws them. The client talks to the daemon over one local API: requests for actions, and one subscription stream for events (guess: a WebSocket on a local socket, §9 question 2). Anything marked (guess) is a proposal.

### 10.1 The Reply: one place every answer lands
- **Front.** One Reply slot directly above the Say line, in the same place in every mode, a pill in the status strip in Glance. Open answers stack there. Each shows the status, the ask, the answer first, where it came from, what changed with undo, what is needed from the owner (the same item as in Approvals), and one link to more on the Pad. It updates in place.
- **Back.** Kind `response` (§3.2). A response assembler in the session host keys on the ask's id (`cause`), folds the steps underneath (`tool.result`, `recall.decided`; `reply`, `result` and `recall.hits` are retired names, 60 §3.3) into it, and publishes each change as a revision. API: subscribe to open responses; `undo` on a change sends its undo ref through execution out.
- **Stores.** Every revision is a durable message on the log. A `responses` table in `state.sqlite3` holds the current state of each, for fast reload.

### 10.2 Say and Reply from any app
- **Front.** A small always-on-top overlay window with Say and the Reply, opened by a global hotkey or the menu-bar item, over whatever app the owner is in (guess: Tauri's global-shortcut and tray). It closes without taking focus from that app.
- **Back.** The same `say` as anywhere else, plus a `refs` entry for where the owner was: the front app and window, and, only if the owner allows it, the selected text, taken through application in. Nothing new in the daemon.
- **Stores.** None new. What the overlay captured is `local_only`.

### 10.3 Deck tiles that act
- **Front.** A tile's full view carries action buttons (bring an app to the front, quit or restart it, Wi-Fi or Bluetooth off, prune). A pressed button shows working until the reading confirms the change, and its answer lands in the Reply.
- **Back.** Each button is a catalog tool, declared by the tile with its grade. A press is the owner's own act, so it goes straight to execution out with the owner as the initiator; a risky one asks `y` first; a voice asking for the same act goes to Approvals. The result comes back through application in, and the collector's next `state.changed.<job>` updates the tile. API: `act {tool, args}`.
- **Stores.** The act is an action row in `state.sqlite3` with its before and after, like any act.

### 10.4 Local models: controls and connections
- **Front.** A Models view on the control deck: each provider (the Claude Code subscription, Ollama, OpenAI-compatible servers) with its state, loaded models, GPU memory, and buttons to load or unload a model and start or stop a server; profiles that say which model serves which kind of task, with fallbacks; the `local_only` switch; a "lean on local" response dial (no caps). Each provider is also a node on the system map, wired to the task runner and the session host.
- **Back.** A models manager in the daemon (`plane/models.py`, 56 M6), built on today's `models/` collector job (local servers and GPU) and the `llm/` adapters. Load, unload, start and stop are tools through execution out. Profiles are read by the gateway, which already enforces `local_only`. Events: `state.changed.models`, plus provider up or down on the machine bus.
- **Stores.** Providers and profiles in `config/`; model state in `state.sqlite3`; usage per provider in the existing call accounting.

### 10.5 Insight, wired to tasks
- **Front.** Every running task with a window opens Insight from the task list; Insight is also a node on the system map, fed by application in. Structure and steps by default, the picture only when the owner asks (§6.2).
- **Back.** Each step through execution out and application in carries its task id, so Insight is a filtered view of that task's steps plus the window's accessibility structure. API: subscribe to a task's Insight; pause, take over, hand back and capture are owner-door requests.
- **Stores.** The steps are in the journal with their task id. Window frames are never stored.

### 10.6 The system map, from live structure
- **Front.** Drawn like the architecture, with apps, execution paths, local models and Insight always wired in. Wires route around boxes, never through or behind them (orthogonal routing; guess: a layered layout engine such as ELK). The timeline groups events into chains: one ask through to its response is one line that opens. Every diagram scrolls and zooms, with less detail when zoomed out.
- **Back.** The daemon publishes `system.topology` (processes, their functions, stores, apps in use, providers, Insight sessions) whenever it changes, read from what is actually running, plus the `system.map` counts a few times a second. Chains come free from the envelope: every message names its `cause`, so a chain is a walk from an ask to its `response`.
- **Stores.** None new. Chains are derived from the log.

### 10.7 Ideas form on their own
- **Front.** No Generate button on the mind graph. New ideas appear as they form, marked with their author.
- **Back.** As 55 decides: ideas form naturally out of the stream, never on a command or a trigger. Arithmetic forms ideas all the time (surprises, bridges, links that keep co-occurring), and every voice turn leaves its ideas behind. Arithmetic ideas are marked, low-confidence, paced by a dial rather than capped (no hard caps, Ish), and fade unless used. Event: `idea`.
- **Stores.** The log, and the graph as its fold.

## 11. Storage and memory: a data architecture (§K; Ish, Dec 17)
The owner, plainly: everything runs on SQLite with nothing optimized, the bus (today's machine bus) is a temp file, and there is no robust memory and storage plan. Read against `main`, that is right. This section is the plan; **57 (Memory and storage) is its implementation spec** (schemas, pragmas, paths, jobs, recall rung by rung, migration, tests), and wins on detail. 56 places it in M1b, M2–M6 and M10.

### 11.1 Light by default (Ish, Dec 17)
LucyTop is open source and meant to be universal, like OpenClaw and Open Interpreter, so everything here must run on an ordinary laptop that isn't the owner's:
- **No servers.** Storage is SQLite files and git; nothing else to install or keep running.
- **One new required dependency.** The base install uses what LucyTop already needs (Python's `sqlite3`, numpy, onnxruntime for the small embedder) plus `sqlite-vec` (about 13 MB, pinned; stack study, Dec 17). Everything bigger is an opt-in profile, off by default: `local` (managed Ollama and the tier's models), `ann` (usearch), `ingest` (Haystack converters, telemetry off), `team` (nats-py) (57 §1 rule 5, §16).
- **Tiered by detected hardware.** At first run the models manager reads memory, GPU and disk and suggests a tier; the default is the smallest (tier 0), and bigger models are opt-in from the Models view.
- **Any machine.** Paths, sockets and the backup folder come from the platform layer, so the same layout works on macOS and Linux (Windows later). macOS-only parts (the accessibility helper, ScreenCaptureKit) sit behind it with a Linux equivalent or a clean "not available".
- **Checked in code.** A structure test fails if the base install gains a required dependency beyond `sqlite-vec`, or a required server other than `lucyd` itself (§11.16).

### 11.2 What the code does today
- **Six SQLite files**, each opened fresh for every short operation (31 `connect` sites). WAL and a busy timeout are set; nothing else is tuned, and each open re-runs the schema check.
- **The machine bus is not durable.** It is the `events` table in `state.sqlite3`, kept for 2 days or 10,000 rows (`history.events_days`, `events_keep`), and third in the store budget's eviction order. `bus.sock` can fall back to `$TMPDIR`. The mind's long-term memory is a rolling two-day buffer.
- **Memory shares a file with machine state.** `memories`, `memory_links`, `lineage`, `journal` and `episodes` live in `state.sqlite3` beside `history` and `metrics`, under one eviction order, so a busy collector can evict the mind's record.
- **Payloads are untyped JSON text** with few indexes (none on `events.topic`, none on `journal` beyond time).
- **Vectors** are one numpy matrix in RAM (384-dim MiniLM, exact), saved by rewriting the whole `.npz`; that snapshot is their only durable home.
- **No backups.** `audit.py` runs `integrity_check`; nothing copies the data anywhere.

### 11.3 Options weighed
| Option | Verdict |
|---|---|
| **SQLite, done properly** (WAL, tuned, one writer thread per rebuildable file and appends to the log under SQLite's lock, typed tables, split by lifetime) | **Recommended** for every store: standard library, multi-process readers, FTS5, one file per store to back up |
| NATS JetStream | Not by default: a separate server for one user on one machine. The opt-in `team` profile bridges the machine bus to it behind the `Bus` interface, same envelope (§11.16) |
| DuckDB | Optional later, read-only, for dashboards over closed log segments |
| LMDB | No: no SQL or FTS |
| **sqlite-vec** (`vec0` tables, exact KNN in SQL) | **Recommended** (stack study, Dec 17): pinned 0.1.9, exact KNN only (its ANN is not used yet), queried from a read-only worker; numpy is the fallback |
| SQLite's own vec1 | Watch |
| LanceDB (embedded) | Only if image or screen embeddings arrive in bulk |
| Numpy in RAM over the same rows | The fallback when the extension can't load; an HNSW cache (usearch, the `ann` profile) past ~250k vectors in a space |

### 11.4 One engine, split by lifetime
Every store stays SQLite, but each memory level gets its own file and its own retention and backup rule. The rebuildable files (`mind`, `knowledge`, `state`) each have one writer thread in the process that owns them; the log is the exception: any process appends under SQLite's own write lock, and acts that change `state.sqlite3` commit with their event through an outbox there (§11.5, 57 §1 rule 2). Today's problems come from mixing lifetimes in one file, not from SQLite.

| Memory level | File | Writer | Kept | Rebuildable from |
|---|---|---|---|---|
| The log (long-term) | `bus/bus-YYYY.sqlite3`, rolled by year or a size dial; closed segments read-only | Any process (`bus.append`, under SQLite's lock), plus the daemon's outbox relay | Forever, until the owner's forget | Nothing: **irreplaceable** |
| The graph (the present) | `mind.sqlite3` | The librarian | While accessible | The log (replay) |
| Front of mind, working sets | RAM in the daemon, snapshot in `mind.sqlite3` | The librarian | Live | The log |
| The Stacks | `stacks/` git repo | Owner, voices, librarian (authored commits) | Forever (git) | Nothing: **irreplaceable** |
| World record | `state.sqlite3` (latest, history, changes, metrics, actions, tasks, `responses`) | The collector | Today's retention rules | Partly (history is not; `actions` and `tasks` are **irreplaceable**) |
| World index and library | `knowledge.sqlite3` (documents, chunks, FTS5, fingerprints, vectors) | The librarian | While the source exists | Files, the log and the Stacks |
| Know-how | `catalog/` git repo, indexed in `knowledge.sqlite3` | Owner, voices (drafts) | Forever (git) | Nothing: **irreplaceable** |
| Settings, Laws, prompts | `config/` (versioned) | Owner | Forever | Nothing: **irreplaceable** |

**One storage layer.** A single `lucytop/storage/` module opens every file the same way and keeps connections open: WAL; `synchronous=FULL` for the log (plus `fullfsync` and `checkpoint_fullfsync` on macOS: nothing acknowledged is lost) and `synchronous=NORMAL` for the rebuildable files (safe with WAL: a power cut can lose only the last commits, never corrupt); `mmap_size` 256 MB, `cache_size` 64 MB, `temp_store=MEMORY`, `foreign_keys=ON`, a busy timeout and `STRICT` tables. Each rebuildable file has one writer thread that batches inserts into one transaction every ~50 ms; everyone else opens it read-only (`query_only=ON`). The log takes appends from any process (`BEGIN IMMEDIATE`). The schema check runs once at start, and the installer checks the SQLite version (JSONB needs 3.45, `STRICT` 3.37) and falls back to JSON text and plain tables on an older library.

### 11.5 The log (the machine bus's durable lane)
- **One interface, two backends.** The machine bus sits behind a `Bus` interface (`append`, `subscribe`, `replay`, `query`, `forget`), the shape Open Interpreter's message board uses. `sqlite` is the default and is what this section describes; `nats` is the opt-in `team` profile, a NATS JetStream bridge carrying the same envelope between machines, with each machine's SQLite log kept as its durable local copy.
- **Schema** (57 §5). `events(id INTEGER PRIMARY KEY, at, kind, src, dst, cause, conversation, loop, intent, item, rev, prev, confidence, local_only, body BLOB) STRICT`: the envelope's routing fields as typed columns, the body as SQLite JSONB. Partial indexes on `(kind, id)`, `(cause)`, `(conversation, id)`, `(src, id)`, `(item, id)`, `(loop, id)`, `(dst, id)`; contentless FTS5 over body text; `refs(event, target, role)` and `tombstones(id, at, by, reason)` beside it. `bus-index.sqlite3` holds the segment directory, the forget `generation`, subscriptions and cursors.
- **Ids** are the log's own `INTEGER PRIMARY KEY`, taken in the insert; at a roll the new segment is seeded to continue from the last id, so one order holds across segments, a subscriber resumes by id as `bus.sock` does today, and a chain (§10.6) is a walk over `cause`. `cause` is required except at roots (an owner line, a surprise, a timer).
- **Write path.** Any process calls `bus.append` (`store.publish` becomes a shim) under SQLite's write lock. An act that changes `state.sqlite3` writes the act and its event in one transaction to `state.sqlite3`'s `events` table, kept as a transactional outbox; a relay in the daemon copies outbox rows to the log in order, and the log ignores a duplicate outbox key. So an act is never on disk without its event, and no single process can stall the machine bus.
- **Delivery.** After commit the event fans out to subscribers and to the Tauri app over `bus.sock`; a client that falls behind reads from the segments. Queries search one segment at a time, newest first (closed ones opened read-only and immutable), with no `ATTACH` of many files. `bus.sock` lives in the data folder (the `$TMPDIR` fallback only for path length, pointing at the same log).
- **What goes on it.** The mind's traffic: the owner's lines, voice lines, ideas and revisions, links, loops, surprises, acts and outcomes, responses. Routine `state.changed` readings stay in the world record (55); they still reach the deck over a **live lane** on `bus.sock` (delivered, never kept, no id).
- **Forget** deletes the ideas and everything derived from them, leaves a tombstone, and rewrites the segment (`VACUUM`; a closed one is copied, rewritten, verified and swapped) so the words are really gone, **including in every backup snapshot** (57 §5, §13). **Acts are kept and erased in place:** an `exec.out`, `app.in`, action or response keeps its row, id, kind, src, cause and time so the record of what was done stays whole, but its body, refs and text are blanked. Forget then bumps `generation` so open readers reopen their files.
- **Size (guess, to measure).** About 10k events a day at ~1 KB: ~10 MB a day, ~3.6 GB a year before compression.

### 11.6 The graph as a fold of the log
`mind.sqlite3` holds `ideas` (kind, current text, rev, author, accessibility, confidence, valid_from, valid_to, commitment, pinned, local_only), `idea_revisions`, `links` (src, dst, type, weight, confidence, validity), `refs` (into the world record), `related` (context embeddings by id) and `folded_to` (the last log id applied). Every change comes from a durable message on the log, so a crash replays from `folded_to` and a full rebuild replays the log. The fold is **pure**: it reads only events, never the clock, a model or a random number; anything decided outside it (a merge, a composite's wording, a model's answer) is recorded as an event with its inputs. Ideas carry `about` (what they concern) and `may_act` (1 only when the idea may lead to an act; acts check it). The walk runs on an adjacency held in RAM (guess: a sparse matrix); SQLite is where it is kept, not where it is walked. Today's `memories` and `memory_links` move here as ideas, with their lineage.

### 11.7 Embeddings and the index
- **Vectors become rows:** library chunks keep today's `vecs` (by content hash); ideas, page gists, fingerprint summaries and `related` context vectors go in `item_vecs(item, space, model, digest, dim, dtype, vec, at, PRIMARY KEY(item, space))` in `knowledge.sqlite3` (57 §9–10); each embed is one insert.
- **The engine is sqlite-vec:** each active space has a `vec0` table in `knowledge.sqlite3`, written in the same transaction as its row, so a vector is never only in a snapshot. KNN is exact, in SQL, and runs in a **read-only worker process** (as OpenClaw does) so a slow scan never blocks `lucyd`. If the extension can't load (`--doctor` checks), `NumpyEngine` loads from the same rows, with `cache/*.npz` as a fast start. Past about 250k vectors in a space, and only with the `ann` profile, a usearch HNSW file in `cache/ann/` is used, rebuilt from rows; past about 5M, or for image and screen embeddings, a LanceDB plugin.
- **Seen once.** `fingerprints(key, kind, fp, seen_at, summary, source)` holds every look (§6.3), so "do I already know this?" is one indexed lookup.
- **Hybrid stays:** FTS5 and vectors fused by rank, then the graph walk.

### 11.8 Backup and recovery
- **Nightly snapshot** of every SQLite file with `VACUUM INTO` into `backups/YYYY-MM-DD/`; keep 7 daily, 4 weekly, 12 monthly. Closed log segments are copied once and kept forever. The git repos are already history; a private remote is the owner's choice.
- **Off the machine** (the owner's choice): the backup folder can sit where Time Machine or another drive picks it up. Continuous replication of the log (guess: Litestream) is possible later.
- **Restore order:** config, then the Stacks and catalog (git bundles), then log segments and index, then `state` (actions and tasks), then replay the graph, then rebuild the index and vectors (57 §13). Only the irreplaceable stores need a backup to survive; everything else is rebuilt.
- **A drill.** The audit restores last night's snapshot to a temp folder each week, runs `integrity_check` and a replay, and reports on the deck.

### 11.9 Performance targets (measured on the replay and evaluation harnesses)
| Path | Target |
|---|---|
| Log append, batched | p99 under 5 ms from append to commit; 50 events a second sustained (about 500 times today's traffic) |
| Machine bus to the screen | under 50 ms (one frame batch) |
| Exact lookup or fingerprint check | under 2 ms |
| Recall end to end (100k ideas, 500k chunks) | p50 under 50 ms, p95 under 150 ms |
| Graph walk, 2 to 3 hops | under 30 ms |
| Daemon cold start | under 2 s |
| Rebuild the graph from a year of the log | under 5 minutes |
| Nightly snapshot | under 30 s |
| Disk, everything | under 5 GB a year (guess) |

### 11.10 Migration from today's files
Each step is reversible and ships alone; the replay harness proves nothing changed in behaviour.
1. **Storage layer:** one module, tuned pragmas, kept connections; the 31 `connect` sites move to it. No schema change.
2. **Backups first:** nightly `VACUUM INTO` and the weekly drill, before any data moves.
3. **The log:** create `bus/`; dual-write every event to the old `events` table and the new log; move `bus.sock` and its subscribers to the log; then stop writing the old table, seeding the log with what it still holds.
4. **Split lifetimes:** move `memories`, `memory_links`, `journal`, `episodes`, `lineage` and conversations out of `state.sqlite3` (memories into the graph, the record parts onto the log); the store budget then only ever evicts machine state.
5. **Vectors as rows:** write rows and their sqlite-vec `vec0` index on every embed; the numpy fallback loads from rows; the `.npz` only a cache.
6. **The graph as a fold:** new `ideas`, `links` and `folded_to` tables; machine entities leave the graph as refs; memories migrate as ideas; verified by replay.
7. **Later, when measured:** segment compression, the HNSW cache (`ann`), read-only DuckDB over closed segments.

### 11.11 Pipelines: in-house, Haystack-shaped (Ish asked, Dec 17)
The work is real pipelines (parse, chunk, embed, fingerprint, file; seed, walk, rerank, gist; cluster, compose, word). LangChain/LangGraph is a heavy, fast-changing dependency centred on model APIs; LlamaIndex brings its own stores and index model, competing with the log, the graph and the ladder; Haystack 2 fits best but is still a second framework around a mind whose rules (Laws, `local_only`, provenance, one writer) must hold at every step. **Recommendation:** extend `llm/chains.py` into a typed pipeline runner: each process a declared graph of steps, each step a component with typed inputs and outputs, each run journaled on the machine bus so the system map and the replay harness see it. Borrow libraries, not a framework (document parsing as an optional extra, chunkers, the rerankers and embedders below); Haystack can run inside one step if it proves useful.

### 11.12 Local models for background work (Ish, Dec 17)
Claude Code on the owner's subscription stays the voices' engine. Background work runs on local models only as far as the machine allows: tier 0 is the default and needs nothing extra; bigger tiers are opt-in from the Models view and come through Ollama. Model tags are from listings of Nov–Dec 2026 and need checking (guess).

| Job | Tier 0, default (any laptop, 8 GB) | Tier 1, opt-in (~16 GB) | Tier 2, opt-in (32 GB and up) |
|---|---|---|---|
| Embeddings | MiniLM, 384 dims (built in, onnxruntime) | Qwen3-Embedding 0.6B | Qwen3-Embedding 4B |
| Reranking | none (fusion by rank only) | Qwen3-Reranker 0.6B | Qwen3-Reranker 4B |
| Gists, idea wording, consolidation | arithmetic templates; voices reword when they speak | a small Qwen (~4B or less) | Qwen3.5 9B, or the Qwen3 30B mixture-of-experts |
| Classifying input kinds (§5.2) | rules plus an embedding classifier | same | same |
| Local vision (§6) | the OS's own OCR where there is one | Qwen3.5 9B if it fits | same, larger |

No local LLM is needed for LucyTop to work: tier 0 does the silent chamber in arithmetic and leaves words to the voices. **Changing the embedder is a new space,** not an overwrite (`knowledge/spaces.py`): it fills in the background when idle, and recall switches when it is complete and the evals say it is better. **RAM is the budget** the way usage is for Claude: an opted-in model stays loaded only while used, unloads on idle, and heavy jobs (re-embedding, consolidation) run when the owner is away or the Mac is on power (guess).

**Installing and managing local models (§10.4).** *Find:* the `models/` collector job already detects Ollama and other servers and reads GPU and memory; if Ollama isn't installed, the Models view offers to install it, an act through execution out that needs the owner's yes. *Pull:* a heavy tool (gigabytes), approved once, progress in the Reply, the model's digest recorded. *Profiles:* `config/` names a model per job (embed, rerank, gist, classify, vision) with fallbacks (MiniLM stays the embedder fallback), pinned by digest, because a silently updated embedder would corrupt a vector space; changing it opens a new space. *Run:* load on demand, unload on idle, health and memory on the Models view and the system map.

### 11.13 How it plugs into the code
Nothing here is a rewrite. Each piece replaces the inside of a module that exists and keeps its interface.

| Module today | What changes inside | What stays the same for callers |
|---|---|---|
| `plane/store.py` `_open` / `connect` | Delegates to `lucytop/storage/`: kept connections, tuned pragmas, schema checked once, one writer thread per rebuildable file, log appends under SQLite's lock | `with store.connect() as db:` |
| `plane/store.py` `publish(db, topic, source, payload)` | A shim: builds an envelope (topic → kind, source → src, the caller's cause if given) and appends to the log; during migration it writes both | The signature; every publisher works unchanged |
| `plane/bus.py` Server | Tails the log instead of `events`; same JSON-lines protocol and resume by id; `bus.gap` only marks a forgotten range; the socket in the data folder | Every subscriber, `--bus tail` |
| `plane/journal.py` | Entries become machine bus events (kind `journal.*`); the `journal` table becomes a derived view | Journal readers |
| `plane/collector.py`, the store budget | Writes only the world record; `state.changed.<job>` goes in process to live views and the librarian; only surprises reach the log; eviction can't touch memories | Jobs, readers, the summary |
| `knowledge/mind.py` | Storage-layer connections; `ideas`, `idea_revisions`, `links`, `refs`, `related`, `folded_to`; a fold loop applies the log's durable messages; machine entities become refs; activation in RAM, snapshotted | `Mind` methods used by attention, monologue, the wake packet |
| `knowledge/librarian.py` | A full mental corpus member hosting the pipeline runner (filing, indexing, fingerprinting, consolidation, re-embedding) | `recall.sock` and its API |
| `knowledge/engine.py`, `spaces.py` | Vectors as rows with a sqlite-vec `vec0` table per space, queried from a read-only worker; `NumpyEngine` the fallback from the same rows; `.npz` only a cache; a new space for the Qwen embedder | `engine.search` |
| `knowledge/recall.py` | The ladder and `recall.decided`; every hit carries `origin`; fingerprint check before any look | `recall(query, …)`, plus origin |
| `llm/chains.py` | Grows into the typed pipeline runner | Existing declarative chains |
| `llm/gateway.py`, `models/` | Model profiles from `config/` (the `llm.profiles` router: local-first or Claude-first per task); the server registry and leases (§11.16) add install, pull, start, idle stop, load and unload as tools | Profiles by role |

**The daemon and the voice loop.** The daemon is `lucyd` (§11.16). Its supervised children stay: the collector, the task runner, the librarian, and the session host (56 M5); `lucyd` owns the writers of the rebuildable files, while any process may append to the log. The session host writes every voice turn's streamed JSON (said, thought, called, returned) onto the log as typed events with `cause`, so the log, not Claude Code's session files, is the record of what the voices did; Claude Code's files are kept only to resume a session. Hooks and the wake packet keep calling `recall.sock`. Execution out and application in (§3.4) are the tools host's two doors onto the machine bus.

### 11.14 The conversational pub/sub (Ish, Dec 17; 57 §5b)
Storage is light, but the mental corpus is not "a log": it is the mind's conversational pub/sub, the corpus callosum (60 §1.1). The machine bus carries it. Every voice and the librarian listen to it, react to it and inject into it; conversations, ideas and tasks are topics they subscribe to and post into. The log is only how that is stored and replayed.
- **Topics are names, not stores:** `conv/<id>`, `idea/<id>`, `task/<id>`, `voice/<name>`, `owner`, `kind/<kind>`, `src/<component>`, `app/<bundle>`, each an indexed query on the log; `world/<job>` (live readings) is in-process only and never durable.
- **Subscriptions** (subscriber, pattern, mode, filter) live in `bus-index.sqlite3`; subscribing and unsubscribing are durable messages (`sub`, `unsub`), so the system map shows who listens to what and a replay rebuilds them.
- **Three ways to listen (55):** *hear* raises activation (arithmetic), *murmur* lets arithmetic act in the subscriber's name (tag, propose a link, set a cue), *speak* makes the subscriber a candidate for a model turn. Only speak costs usage.
- **Mike schedules who speaks:** code first, a model only when unsure. A score per candidate (lens relevance × activation, addressed, cue fired, minus just spoke) against an ignition threshold that rises as the allowance falls; the owner's asks first; one turn token per conversation; a back-and-forth that adds no new idea or link goes back to the owner. Every decision is a `schedule` event, so "why did Luke speak?" has an answer.
- **Guarantees:** total order (ids come from the log's primary key under SQLite's write lock), exactly-once in effect (cursors and idempotent handlers), publish after commit, and a slow reader drops to catch-up from the segments; an appender never blocks on a reader.

### 11.15 Why no containers (Ish asked, Dec 17; 57 §16)
Ish's rule (Dec 17): if we need servers, we need servers; don't reinvent the wheel. The stack study (https://claude.ai/artifact/GrWTnDCEPQRdsjqrwiD1uS, OpenClaw and Open Interpreter read, libraries measured) found LucyTop needs one server of its own, `lucyd`, and should manage model servers rather than build inference (§11.16). Beyond that: no pub/sub server, vector database or search cluster, by default or required, and no containers in the base install. The SQLite log with in-process fan-out and `bus.sock` replaces NATS, Redis or Kafka on one machine; vectors as rows with exact numpy search (and an optional HNSW cache) replace Qdrant, Milvus or Chroma up to about 250k vectors per space; FTS5 fused with vectors replaces Elasticsearch. What would change this: several machines sharing one mind, a space past ~5M vectors or bulk image embeddings, or a very large shared corpus. Each would be an opt-in profile or plugin behind the same interfaces (`Bus`, `engine.search`, `fts.query`): `team` (NATS JetStream, each machine's SQLite synced over it; Ish, Dec 17: NATS, not Postgres), a LanceDB plugin, a search plugin. The default install never needs one.

### 11.16 `lucyd` and managed model servers (stack study, Dec 17; 57 §1 rule 8, §16)
**`lucyd` is LucyTop's single server and the owner of the protocol.** It follows OpenClaw's Gateway pattern: a launchd/systemd user service, a Unix socket for the CLI and voices, a loopback WebSocket for the Tauri app, typed frames (`req`, `res`, `event`, the envelope of §3), and a protocol version the app pins. It owns the machine bus fan-out and the outbox relay, Mike's scheduler, model-server leases, the Approvals queue and **only the writers of the rebuildable files** (`mind`, `knowledge`) and of the world record (`state`, whose actions and tasks are kept and backed up). Any process (hooks, the CLI, MCP tools, Lazy, the voices) may append to the durable log under SQLite's lock or through the `state.sqlite3` outbox, **even while `lucyd` is down**; when it is back, `lucyd` relays the outbox and fans out what it missed by id. So a daemon restart never loses an act or its event (doc 60 §3.11). Remote access, if wanted, goes over Tailscale or an SSH tunnel with device pairing (opt-in).

**Managed model servers.**
- **Registry:** `config/data/servers.yaml` plus discovery (`models/jobs.py`): id, kind, how to install (pinned URL + sha256, Homebrew, or found), start argv, health URL, owned or adopted, and dials for idle stop and keep-alive.
- **Lease lifecycle:** absent → installed → stopped → starting → ready → busy → idle → stopping (+ unhealthy). A request takes a lease, the server starts if needed and stops after the idle dial once the last lease ends. LucyTop stops only what it started and can prove (`actions.proof`). Ollama is spoken to on its native `/api/chat`, never `/v1`.
- **Hardware probe → tier:** memory (unified on Apple silicon), GPU memory and free disk suggest a tier, T0 (no local LLM, the default) to T4; on T1 (16 GB) the local model runs only when Ish asks (Ish, Dec 17); shown with download size before anything is fetched. A tier is a starting point; gauges and dials decide, never a cap. This refines §11.12's tiers.
- **`lucytop.py --doctor`** explains what is missing (extension loading, servers, models) and offers each fix as a Decision.
- **Router:** the existing `llm.profiles` (role → provider → model → fallbacks), local-first or Claude-first per task, local-only routes for the Stacks.
- **Switching:** a new model becomes a default only after `--evals` does not get worse and a real tool call works.
- **Grades:** installing a server or profile and pulling or removing a model are heavy, approved by Ish through Mike (size, disk and memory shown); starting, idle-stopping or restarting an owned server and loading a model that fits are light (Lucy or `lucyd`, journaled); stopping a server LucyTop didn't start is a command typed into the terminal for Ish; turning on `team` is heavy.
- **Machine bus events:** `server.health`, `model.ready`, `model.pull` (progress in the Reply); leases light the server's box on the system map.
