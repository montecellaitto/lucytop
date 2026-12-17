# 53 · Plan: the next phase (after Beta 2)

**Status:** PLAN, Dec 16 (synced late Dec 16 with the roadmap's memory and computer-control updates). From the owner's roadmap session of Dec 16 ("LucyTop roadmap: what's next and how to get there"). The owner's rulings are in 23 (Dec 16 section) and marked **(Ish, Dec 16)** here.
**Design it orders:** 52 (architecture and communication contracts) and 54 (interface). Section references like 52 §4 point there. The mind's theory is 51 and 55; this plan only orders that work. **56 turns it into milestones** (M0–M10, each ending at a user test point) for Claude Code to implement (§12).
**No dates.** They depend on how much time the owner puts in each week. Each phase ends at a measurable gate.

## 1. Summary
The next phase turns LucyTop from a tmux app with a mind inside it into a **headless mind service with clients, hands and a memory you can trust**. Four workstreams, plus two new parts:

1. **Mind core.** The mind as a small, typed core with one loop and one API, and a LucyTop-owned voice loop powered by Claude Code (52 §2).
2. **Recall, memory and attention.** Rebuilt on that core, with an evaluation set so "better" is measured.
3. **Leaving tmux.** A daemon that owns sessions, streams and the panel, with clients on top (52 §2.2).
4. **Computer control.** Complete control of the machine, as a control plane rather than an AI helper, through the tools layer, approved as bounded session grants (52 §6).
5. **Mike, the Interface** (52 §5): a fourth role the owner talks to. Routes work, referees, runs the task list, and is the one place permissions are approved.
6. **The Pad** (54): one shared input and output space the owner and the voices both drive, beside a fixed control deck of instruments.

**The tools folder comes first; after that tools are made at any time, as needs come up (Ish, Dec 16).** Screen recording is one example, not a priority. The phases order the foundations only; everything built on them stays flexible.

## 2. Where it stands (end of Beta 2)
Beta 2 (Dec 14–16) has a working mind, spread across ~23k lines in `knowledge/` and tied to tmux panes and Claude Code sessions. The pieces are good; the seams are the problem.

| Area | Built | Holds it back |
|---|---|---|
| Mind state | `mind.sqlite3`: nodes, typed edges with validity, per-voice activation decaying as a·exp(−Δt/τ) | `mind.py` (~2.5k lines) mixes perception, association, activation and storage; no written spec of the state and its update rules |
| Attention | `attention.py`: working set, owner steering, ▲▼ trends | A view read off the turn hook's assembly, not its own process with a budget |
| Memory | `memory.py`: accessibility and confidence, lineage, forget means gone | Rules in code and docstrings; no consolidation benchmark |
| Recall | `recall.py`: MiniLM vectors plus FTS5, fused and reranked, one-hop links, calibrated "don't know" | One embedder, chunk-level only, no evaluation set, no query rewriting or graph-aware retrieval |
| Thinking | `monologue.py`, `reflect.py`, `dream.py`, `surprise.py`, `outcomes.py` | 51's 14 mechanisms are built in part; none has a measured target |
| Voices | Claude Code CLI sessions in tmux, fed by hooks and `lucy/mcp.py` | The mind reaches the model only through Claude Code's turn hook |
| Surfaces | curses panes in tmux: Home, Lucy Control, the Mind window | tmux is referenced in 36 source files; graphs, rich text and mouse are hand-built |
| Computer control | The collector reads; Lazy runs with the owner's Enter; 39 drafts app control | 39 was "after the beta"; nothing built |

**Worth keeping:** the machine bus and journal, the store, the approval and Decisions model, the Laws, the graded tool catalog, and the test discipline.

## 3. Phases

| | 0 Measure | 1 Mind core | 2 Surfaces | 3 Harden |
|---|---|---|---|---|
| **Mind core** | Write the mind spec (55, the mind theory); a golden replay day | Ideas-only graph; message contracts (52 §3) | Voice runtime on Claude Code | Formal spec and reference simulator |
| **Mike** | Rules 1–7 agreed (52 §5.1); Law 6 decided | Routing, tasks, one approval queue | First voice on the new runtime | Distilled picture with lineage |
| **Recall, memory** | Evaluation set of 100–200 questions | Attention as the wake-packet budget | Recall walks the idea graph | Consolidation checked by evals |
| **Leaving tmux** | tmux stays as is | Session host, PTYs, typed socket API | Tauri: the Pad, the deck, terminal, tasks | Window modes, system map |
| **Computer control** | **Tools folder; then tools any time** | Route ladder and app cards; Peekaboo behind our names | Session grants, per-app tiers | Complete control: any app, shell, OS |
| **Gate to next** | Baseline recorded | Replay matches golden | Evals beat the baseline | Soak audit clean |

Phase 1 is the critical one: Mike, the Pad, the control deck, the Tauri app and computer control all call the mind's API and the session host, so those must exist before any of them grows past a first version. The tools folder is the exception: it starts in Phase 0, because reusable tools are what the owner found most useful, and Phase 1 turns its draft format into the real one.

## 4. Mind core
The mind becomes a small, specified core with one state, one update loop and one API, so it can be tested, explained and moved. 51's principles and mechanisms are the content; 55, the mind theory gives them a shape code and models both follow.

**The mind graph is about ideas (Ish, Dec 16).** Its nodes are thoughts, ideas, composite ideas, memories, open loops, the owner's notes and hypotheses. Processes, ports, disks and other machine things move out to the world record the collector keeps. An idea refers to things; it doesn't contain them. Perception raises attention, but only thinking adds a node. Today's entity nodes in `mind.sqlite3` and the `perceive` rules move out in Phase 1.

The core, as a spec (owned by 55, the mind theory; listed here so the plan can order it):
- **State:** one item model across the stores (id, kind, text, vectors, accessibility, confidence, validity, lineage, `local_only`). Unify the interfaces first; migrate the stores only if they fight each other.
- **Five interfaces:** Perceive, Attend, Remember, Recall, Learn, each with its state and update rules written once (33 has much of the math) and tested by replay.
- **Outputs:** the wake packet for a voice, the attention view for the owner, outcome records for learning.
- **Parameters:** τ, budgets, thresholds and Initiative levels in one config section with stated meaning and ranges (45a).

Engineering moves:
1. Split `mind.py`, `monologue.py` and `attention.py` along the five interfaces, behind the existing tests.
2. Make the replay harness the spec's test: 51's 16 moments plus a recorded real day in; working set, wakes and recalls out, compared against a golden run.
3. **A LucyTop-owned voice runtime** (52 §2.1): the session host runs each voice as a headless Claude Code session on the owner's subscription (decided Dec 16), streamed JSON in and out, saved session resumed. LucyTop owns the sessions, the wake packet, the conversation record and the tools. Local models through the Ollama adapter stay for cheap text-only work. Usage limits are a budget the runtime respects.
4. **The communication contracts** (52 §3): one envelope with `from`, `to` and `cause`, 11 channels and 8 invariants, as JSON Schema plus contract tests on recorded traffic. The system map and the audit read the same tags.

## 5. Mike
- **Phase 1:** move routing in `plane/chat.py` under Mike's name; adopt the seven rules (52 §5.1); Mike runs the task list and the one Approvals queue; give Mike its own stream in the Mind window.
- **Phase 2:** Mike becomes the first voice on the new runtime: code routes, and a fast, cheap Claude Code session (or a local model) speaks and judges when code isn't sure. `@lucy` and `@luke` still reach a voice directly.
- **Law 6 needs the owner's decision** before Phase 2. Proposed: "Mike, the Interface, listens, discerns and referees; Luke plans; Lucy acts; the librarian reflects." (52 §8)

## 6. Leaving tmux
The daemon comes first and the UI second. The session host takes over process hosting, input, output and persistence (52 §2.2) and serves a typed protocol over a Unix socket and WebSocket. The views become clients.

| Option | Gains | Costs | Verdict |
|---|---|---|---|
| Stay on tmux and curses, add a local web page for graphs | Least work | The mind stays tied to panes; 36 files keep talking to tmux | Stopgap only |
| Textual (Python TUI that can serve to a browser) | Same language; richer widgets | Still terminal-first; the Pad and graphs stay awkward | Good for the terminal client |
| Web UI served by the daemon on 127.0.0.1 | Real graphs, rich text, media | No menu bar or global hotkeys without more work | The UI inside the Tauri app |
| **Tauri desktop app around the same web UI** | Native windows, menu bar, hotkeys, notifications | Adds Rust and a build step | **Chosen main surface (Ish, Dec 16)** |

The bare terminal client stays for SSH and quick checks. The interface itself is 54.

## 7. Recall, memory and attention
Start by measuring: today nobody can say whether a change to recall or attention made Lucy smarter. 51's mechanism 14 ("getting smarter, measured") becomes the first deliverable, not the last.

1. **An evaluation set.** 100–200 questions from the owner's real use, each with the items that should come back and the right answer. Recall metrics (hit rate at 5, MRR), answer accuracy, "don't know" calibration, tokens per answer. Attention metrics from replay: false wakes per day, surprises handled without a voice, how often the owner's steering corrected the working set. Run on every change, like the tests.
2. **Recall.** A current small local embedder through the existing `knowledge.embedder` switch; vectors in SQLite with `sqlite-vec` beside FTS5; query rewriting for short owner lines; parent-and-child chunks; **recall that walks the idea graph** (from the nearest ideas, follow `part_of`, `predicts`, `supports`, `similar` for a bounded number of hops, each result returned with its path); a small local cross-encoder rerank over the top 20.
3. **The log is long-term memory; the graph is its present (55).** The log is the machine bus's durable lane; the mental corpus (the corpus callosum) is the mind's pub/sub that runs on it (60 §1.1). Every graph change is a durable message on the log first and replaying the log rebuilds the graph. Three levels: the log (everything), the graph (current), the Stacks (saved for later); recall always returns the raw log lines, never a summary in their place. A memory is an idea; memory is the set of stores.
4. **Seen once, known (52 §6.3).** Every look is filed with a fingerprint; recall comes before looking; change arrives by events, not polling; the cheapest rung first (52 §3.4 retrieval decision). Each memory keeps its gist, its associations (`related`) and its provenance (`source`), a pointer rather than a copy.
5. **Open loops.** Tracked work is an idea with a `commitment` and a cue that brings it back (55: front of mind, tracked, planned); a plan quiets a loop until its cue fires.
6. **Memory.** Layers with clear jobs (working, episodic, semantic, procedural, and the Stacks as the owner-curated library); consolidation scored on the evaluation set before it is kept; daily and durable notes as views over the store, so forget still means gone.
7. **Attention.** The wake packet's token budget is the attention resource the working set competes for; surprise thresholds and τ learnt per stream within owner-set bounds; why each item is in mind shown in every client.

The theory behind these (why walking the graph, what consolidation means) belongs to 55, the mind theory.

## 8. Computer control
Computer control enters through the tools layer (52 §4) and is approved as bounded session grants through Mike (52 §6). It reaches apps by the route ladder (52 §6.1, decided Dec 16): the app's own interface, then scripting, then the accessibility tree, then browser control, then screen and vision; every act leaves through Execution out and is followed by an observe step.

**Scope: complete control (Ish, Dec 16).** The end state is that a voice can do anything the owner can do on the Mac. What limits it is the owner's policy, not a fixed list. Only a small floor stays in code: a voice never operates the owner's doors (it can't answer LucyTop's confirmations or the macOS authentication dialogs), never handles secrets, and F12 always wins.

| Source (Dec 2026) | Take | Leave |
|---|---|---|
| OpenClaw (MIT, Node gateway, device nodes, `SKILL.md` skills) | A long-running gateway that owns sessions and tools; the model reaches a device only through it; skills loaded by name, body on demand; accessibility-tree snapshots over screenshots | Self-written skills that run without review; the open skill registry (malicious skills and a WebSocket origin CVE were reported) |
| Open Interpreter (now a Rust agent forked from Codex; the Python `computer` API lives on in a community fork) | Native per-command sandboxing on macOS; the `computer` API's shape (display, mouse, keyboard, clipboard, os) | Running model-written code directly; screenshot-and-click as the default |

What to build:
1. **The tools folder, first** (52 §4). From then on any capability can be added as a tool whenever it is needed. Tool outputs open in the Pad with lineage to the run. The route tool families (`app.cli`, `app.script`, `ax.see`/`ax.act`, `browser.*`, `screen.see`/`input.*`) are tools like any other.
2. **The route ladder with app cards** (52 §6.1). Each app's card in the catalog holds the routes that work for it, the owner's tier and learned recipes; a recipe that works becomes a skill and replays without a model.
3. **Borrow, build if needed (Ish, Dec 16).** Peekaboo (MIT, the Mac tool OpenClaw uses) behind LucyTop's own tool names. One signed helper holds the macOS permissions and refuses synthetic input into LucyTop's door windows. Our own helper (`LucyHands.swift`) only where Peekaboo falls short; the earlier fixed verb set is dropped.
4. **Bounded session grants through Mike.** The owner approves a session once in Mike's queue: goal, apps, allowed routes, step budget, time. Send, delete, pay and settings changes are asked every time. F12 ends it.
5. **Private by default (Ish, Dec 16).** A LucyTop browser with its own profile; nothing from the screen goes to Claude unless the owner grants vision; background windows first, asking before taking the foreground. The front app and idle time become low-cost surprise streams in the world record, kept `local_only`.
6. **Insight** (52 §6.2, 54 §3.2): a live view of any window LucyTop works in, structure and steps by default, the picture only on request; pause, take over and hand back are owner keys.

First milestone once the tools folder works: the structured routes (CLI and scripting) on two apps, read-only, with before and after observations in the journal.

## 9. The tools folder and catalogs
A tool is more than a skill and less than a full program, and lives in `tools/<name>/` with a `tool.yaml` (52 §4).
- **Built once, early:** the folder format, the loader into `llm/tools.py`, the tools host (subprocess, timeout, scratch folder, outputs to `<data>/artifacts/`), approval by folder hash, and grade floors in code (screen, input or network means `heavy`). Starts in Phase 0, finished in Phase 1.
- **Made at any time after that:** the owner, Lucy or Luke make a tool whenever a need comes up. Small, changeable, chainable, throwaway; never waiting for a phase. A voice's tool is a draft until the owner approves its hash.
- **Examples, not a list:** screen recording, an app route, a log digester or a one-off report are all just tools. None is scheduled here.
- **One catalog for tools, skills and prompts** (52 §4.1), versioned through `stackgit`, found by meaning, shown in the Catalog instrument. Built-ins in the repo; the owner's and the voices' in the data folder. Skills a voice may revise; prompts stay drafts the owner applies. Lands with the tools folder in Phase 1.

## 10. Open questions for the owner
- [ ] Law 6: adopt "Mike, the consciousness, listens, discerns and referees; Luke plans; Lucy acts; the librarian remembers and reflects" (52 §8)? It gates Mike's Phase 2 and milestone M5.
- [ ] Is "Beta 3" the right name for the release in 56?
- [ ] An Apple developer certificate for signing the helper and the app, or unsigned on the owner's Mac only?
- [ ] Which tool to make first, to prove the folder works?
- [ ] Who writes the first 100 evaluation questions, and from which weeks of real use?
- [ ] One Mac, or should the session host allow other machines as nodes later?

Architecture questions with a lean already are in 52 §9; interface questions in 54 §11.

## 11. Sources
- The repository, `main` at `24e7563`, read Dec 16.
- OpenClaw overview: https://agentic-ai.readthedocs.io/en/latest/AgentPlatforms/openclaw/
- Lessons from OpenClaw's architecture: https://dev.to/ialijr/lessons-from-openclaws-architecture-for-agent-builders-1j93
- Open Interpreter README: https://raw.githubusercontent.com/openinterpreter/open-interpreter/main/README.md

## 12. From roadmap to milestones (56)
56 is the implementation plan for this roadmap, released as **Beta 3** (Beta 2 shipped Dec 14). Its eleven milestones follow the phases above, and each ends at a user test point where the owner says go or no-go:

| Phase | Milestones (56) |
|---|---|
| 0 Measure, tools | M0 Baseline and evaluation harness · M1 Tools folder and tool host |
| 1 Mind and Mike | M2 Message contracts · M3 Idea model (graph = fold of the log) · M4 Recall walks the idea graph · M5 Session host, voices and Mike |
| 2 Off tmux, app | M6 Daemon API and owned terminals · M7 Tauri app and control deck · M8 The Pad and catalogs |
| 3 Hands, soak | M9 Complete computer control · M10 Soak and release |

M5 is the turning point: after it the owner talks to Mike and the voices no longer need tmux panes. Anything after M5 can slip to a later beta without breaking what shipped.
