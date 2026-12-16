# 52 · Architecture and communication contracts (next phase)

**Status:** DESIGN, Dec 16. Written from the owner's working session of Dec 16 (the "LucyTop architecture (v1)" review of `main` at `24e7563`, end of Beta 2). The owner's rulings are recorded in 23 (Dec 16 section) and marked **(Ish, Dec 16)** here. Everything else is a proposal.
**Replaces:** 10 as the one-page picture of the system. 10 stays as history. Its diagram predates Lucy Control, the Mind window and the whole knowledge stack.
**Companions:** 53 (the next-phase plan, which orders this work), 54 (the interface: the Tauri app, the Pad, the control deck). The mind's theory (perception, attention, memory, recall, learning) is 51 and 55 (the mind theory, written separately); this doc covers the mind only where it touches the architecture.
**Laws:** 48 comes first. This doc proposes a new wording for Law 6 (§8), which only the owner can adopt.

## 1. The system today, in one page

**Purpose (51).** Cheap, emergent intelligence that learns and reacts in real time to what actually happens on the machine. The mind is local arithmetic (statistics, embeddings, graphs) running all the time; language models are its voices, called only when language, planning or the owner is involved.

**Shape.** A collection plane is written once and read by everything. One collector per host writes machine state. Two supervised children do the expensive work: the task runner (all background model calls) and the librarian (all embedding, recall and the mind loop). The owner's views, the CLI and the two Claude Code voices only read the stores, talk over the event bus, and change things through owner doors and Decisions.

**Size.** About 69k lines of Python under `src/lucytop/`: `knowledge/` ~25k (the mind), `ui/` ~15k, `plane/` ~9k, `lucy/` ~5.5k (mostly the MCP server), `llm/` ~3.4k, and `core/`, `jobs/`, `lazy/`, `models/` at 1–3k each.

### 1.1 Components and their boundaries

| Package | Owns | Process | Never does |
|---|---|---|---|
| `plane/` store, collector, service, readers, summary | Machine state, history, the state summary, the login service | Collector | Call a model; serve a UI |
| `plane/` bus, journal | The events outbox, live delivery over `bus.sock`, the timeline grouped into episodes | Collector (server); everyone (clients) | Lose or repeat an event within retention |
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

The bus is not a separate store: the `events` table is the record and `bus.sock` is its live delivery.

### 1.3 Three flows carry most of the system
1. **The machine changes.** A collector job reads, masks, writes `latest`/`history`/`changes`/metrics and publishes `state.changed.<job>`. The mind loop updates that stream's prediction and scores surprise. Surprise above the learned bound raises attention and, within Initiative and budget and not while paused, may wake a voice.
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
| Output | Stop hook plus `read_pane` | Typed events on stdout (text, tool calls, results, usage) straight to the bus, streams, journal and Pad |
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

Two kinds of channel. Most messages are **published on the bus**, so anyone who cares can listen and the mind perceives them like anything else. A few are **direct requests** that need an answer (recall, a tool call, showing something on the Pad). These go point to point but are still journaled with `from` and `to`, so the system map and the audit see them too.

### 3.1 The channels

| # | Between | Carried by | Messages | When |
|---|---|---|---|---|
| 1 | Owner ↔ Mike | Direct: the talk line, `--say` | `say` (the owner's words), `reply`, `ask` (asked once) | Whenever the owner speaks |
| 2 | Mike → Lucy, Luke | Session host (the voice's stdin), copied to the bus | `deliver` (the owner's words verbatim plus a routing note), `assign` | After routing |
| 3 | Lucy ↔ Luke | Bus | `handoff`, `result`, `propose`, `agree` | Luke plans, Lucy reports back |
| 4 | Librarian ↔ Mike | Bus up, librarian socket down | Up: `escalate`. Down: `request` (re-index, recap, test a hypothesis, attend to X) | When the automatic mode can't decide; when the deliberate mode wants something |
| 5 | Voices → tools host | Direct: MCP | `tool.call` → `tool.result`; a heavy act becomes `action.proposed` | During a turn, inside a grant |
| 6 | Anyone ↔ Pad | Direct | Out: `pad.show`, `pad.edit`. In: `pad.input`, published on the bus | On request |
| 7 | Owner → owner doors | UI keys, CLI | `decide`, `forget`, `pause`, `initiative`, `laws` | Only the owner |
| 8 | Owner doors → tools host | Store and bus | `action.decided` releases or cancels; `pause` stops everything | When the owner decides |
| 9 | Every component ↔ bus | `bus.sock` over `events` | `thought`, `idea` (with revision), `observe`, `loop.changed`, `state.changed`, tool and action events | All the time |
| 10 | Bus ↔ perception and attention | The librarian subscribes | In: everything. Out: `wake` (voice, why, surprise) and attention changes | Within Initiative and the usage budget; never while paused |
| 11 | Voices ↔ memory and recall | Direct: `recall.sock` | `recall.query` → hits, each with its path, strength and `local_only` | During a turn, bounded |

### 3.2 The message envelope
Every message, on the bus or direct, has the same envelope:

```
{ id, at,
  from:   component[:function]   # mike, lucy, luke, librarian, owner, collector, tools, pad
  to:     component | topic      # a direct recipient, or a bus topic
  kind:   say | reply | ask | deliver | assign | handoff | result | propose | agree |
          escalate | request | tool.call | tool.result | action.proposed | action.decided |
          pad.show | pad.edit | pad.input | thought | idea | observe | loop.changed |
          state.changed | wake | recall.query | recall.hits | decide | forget | pause
  cause:  id                     # the message that led to this one
  conversation?, loop?, refs[]   # what it belongs to and points at (lineage)
  rev?, prev?                    # for malleable items: revision and the one it replaces
  confidence?, local_only,
  body }
```

`from` names the function, not only the process (`collector:storage`, `librarian:mind_loop`, `session:mike`). Bus events already carry a topic and journal entries a source; the gaps are recall requests, MCP tool calls, gateway calls and handoffs, which get the same tag where they are already journaled or accounted.

### 3.3 Invariants (any implementation must pass them)
1. **The owner's words travel verbatim.** Only an owner door emits `say`, and every `deliver` carries the owner's text unchanged.
2. **Only an owner door emits `decide`, `forget`, `pause`, `initiative` or `laws`.** Nothing else can, including computer control and Mike. Mike gathers and presents every request in one queue; presenting is not deciding.
3. **Thoughts and ideas never wake anyone.** Only `wake` (from attention, gated) or `deliver` starts a voice's turn.
4. **Every message has `from`, `to` and `cause`.** Following causes back always ends at an owner line, a machine event or an approved habit, never at nothing.
5. **`local_only` never crosses to a cloud engine.** The session host checks this before writing to a voice's stdin.
6. **F12 holds `wake`, voice `deliver`, `handoff`, `tool.call` and the running of actions.** The owner's `say` and `decide` still flow.
7. **Revisions, not overwrites.** A changed thought or idea is a new message with `rev` and `prev`; the history stays.
8. **Bounded.** Every channel has a size and rate cap. Over the cap a message is refused, never cut, as the gateway does today.

### 3.4 Formalizing it (proposal)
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
| Librarian | Mike's automatic functions: filing, indexing, dreaming, ideas, signals, self-tuning | Direct anyone |

**Sends and pulls tasks; one approval queue (Ish, Dec 16).** Mike hands work out (an open loop to Lucy, a plan to Luke, a request to the librarian, a run to the task runner, a tool session to the tools host) and pulls status, results and blockers back into the task list. Every request that needs the owner's yes (a heavy tool call, a computer-control grant, a forget, a draft prompt, a kept tool, a habit) arrives at Mike, who groups and explains it, then presents it at one owner door, the Decisions instrument. Mike never approves, never on the owner's behalf, and cannot set anything to "always yes". Invariant 2 stands.

**One metacognition, two modes (Ish, Dec 16).** The librarian is Mike's automatic side; Mike is the deliberate side.

| | Librarian: automatic | Mike: deliberate |
|---|---|---|
| Runs | All the time, mostly local arithmetic | When the owner speaks, when the automatic mode can't decide, or when the owner looks |
| Watches | What is found and missing, surprise, repetition, loops, its signals | What is going on overall, who has what, whether its own routing and distilling are right |
| Does | Files lines, indexes, dreams, offers ideas, tests hypotheses, self-tunes within `selfmod.SCOPE` | Talks, routes, referees, distills, points the Pad |
| Model use | Rare (background tasks) | A small model by default, a stronger one for hard calls |

Mike can ask its automatic side for a re-index, a recap, a hypothesis test or attention to something. When the automatic mode isn't sure it escalates to Mike instead of guessing, and only Mike brings it to the owner. In code they stay separate processes sharing one contract (channel 4). The Mind window shows the librarian's stream as the automatic register and Mike's as the deliberate one.

**It distills.** Notes and logs need no on-screen timestamps **(Ish, Dec 16)**: Mike turns streams, bus events and notes into a short current picture (what is going on, what was decided, what is open, who has it). The record underneath stays exact. Each distilled line carries lineage and the lowest confidence of its sources, and replaces Luke's `recap:`.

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

## 6. Computer control (§B)

**Decided (Ish, Dec 16): complete computer control.** LucyTop is a control plane, not an AI helper. Anything the owner can do at the Mac should be possible: any app, any input, the shell, files, system settings. The design no longer limits reach; it governs how LucyTop acts, through the Laws and the owner's doors.

- **Perception:** the accessibility tree first (through a Swift helper), the front app and idle time as cheap surprise streams, screenshots and OCR on demand. Everything seen on screen is `local_only` by default.
- **Effectors:** click, type, keys, open and quit apps, AppleScript and Shortcuts, the shell, files, settings. Each is a tool (§4), graded `heavy` by a floor in code.
- **Per-app tiers are the owner's settings**, not code limits. They start cautious and the owner can raise any app to full control. Only the owner changes them.
- **Session grants.** A multi-step task is approved once as a bounded session: app, goal, step budget, tiers, time. Inside it reversible steps run; irreversible ones still ask (Law 1); F12 ends it at once. Every step is journaled with a before-and-after observation, which feeds outcomes. This replaces "one act, one Decision".
- **Borrowed patterns, not code:** Open Interpreter's small `computer` API shape; OpenClaw's gateway that owns sessions and tools, skills loaded by name, and approval policy outside the model.

The only limits in code come from Law 0, not from caution about reach:
1. **It never operates LucyTop's own doors.** It cannot approve its own Decision, answer its own ⚠ card, lift F12, change the Laws or `instructions/`, or edit its guards. Door views refuse synthetic input while a voice-driven session runs.
2. **Secrets stay masked.** Password fields and keychain prompts are never read or typed by a voice; a step that needs a credential hands over to the owner.
3. **F12 always wins**, with no model involved.

## 7. Safety boundaries (unchanged, plus one row)
These live in code; the Laws explain why but loosen nothing. Masking before anything is stored, sent, published or journaled. One graded tool catalog. One action lifecycle (exact arguments, re-checked live, expiring). Owner doors. F12. Lazy's Enter. The indexer guard. Provider lockdown with the canary and no silent metered fallback. Bounded self-modification. Isolation of the live session in tests.
**New row:** computer control acts through session grants and the three code limits of §6.

## 8. Law 6: proposed, waiting on the owner
Law 6 today: "Think together. Luke plans and leads the work, Lucy acts, honest agreement with the owner; the librarian reflects."
**Proposed:** "Mike, the Interface, listens, discerns and referees; Luke plans; Lucy acts; the librarian reflects."
Only the owner changes the Laws (Law 8). 48 and `config/prompts/laws.md` stay as they are until the owner adopts or rewords this. It gates Mike's Phase 2 (53).

## 9. Open architecture questions
Each has a current lean.
1. **The daemon:** a separate session host beside collector, task runner and librarian? Lean: yes; the collector stays small and never touches a model.
2. **The protocol** between daemon and clients? Lean: one typed protocol over a Unix socket and WebSocket.
3. **Where tools live:** repo, data folder or both? Lean: both; data-folder tools need hash approval.
4. **Can a voice write a tool?** Lean: yes, as a draft or scratch tool; the owner keeps it.
5. **Session grant defaults:** step budget and time limit? Open.
6. **One item model across the stores**, or unify the interfaces only? Lean: interfaces first; the open loops, malleable thoughts and composite ideas argue for the item model (55, the mind theory decides).
7. **One Mac, or other machines as nodes later?** Open.
8. **Is Mike mostly code with a model on call?** Lean: code routes; a small fast model speaks and judges.
9. **How often is the picture distilled?** Lean: when the owner looks or returns, and at the end of a conversation.
10. **Can a voice point the Pad while the owner works in it?** Lean: it offers while the owner is typing or editing, and shows directly otherwise; it never switches the owner's window mode.
