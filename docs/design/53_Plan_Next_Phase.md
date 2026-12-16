# 53 · Plan: the next phase (after Beta 2)

**Status:** PLAN, Dec 16. From the owner's roadmap session of Dec 16 ("LucyTop roadmap: what's next and how to get there"). The owner's rulings are in 23 (Dec 16 section) and marked **(Ish, Dec 16)** here.
**Design it orders:** 52 (architecture and communication contracts) and 54 (interface). Section references like 52 §4 point there. The mind's theory is 51 and its successor, written separately; this plan only orders that work.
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

**Worth keeping:** the bus and journal, the store, the approval and Decisions model, the Laws, the graded tool catalog, and the test discipline.

## 3. Phases

| | 0 Measure | 1 Mind core | 2 Surfaces | 3 Harden |
|---|---|---|---|---|
| **Mind core** | Write the mind spec (the mind theory doc); a golden replay day | Ideas-only graph; message contracts (52 §3) | Voice runtime on Claude Code | Formal spec and reference simulator |
| **Mike** | Rules 1–7 agreed (52 §5.1); Law 6 decided | Routing, tasks, one approval queue | First voice on the new runtime | Distilled picture with lineage |
| **Recall, memory** | Evaluation set of 100–200 questions | Attention as the wake-packet budget | Recall walks the idea graph | Consolidation checked by evals |
| **Leaving tmux** | tmux stays as is | Session host, PTYs, typed socket API | Tauri: the Pad, the deck, terminal, tasks | Window modes, system map |
| **Computer control** | **Tools folder; then tools any time** | Hands helper; `observe` on two apps | Session grants, per-app tiers | Complete control: any app, shell, OS |
| **Gate to next** | Baseline recorded | Replay matches golden | Evals beat the baseline | Soak audit clean |

Phase 1 is the critical one: Mike, the Pad, the control deck, the Tauri app and computer control all call the mind's API and the session host, so those must exist before any of them grows past a first version. The tools folder is the exception: it starts in Phase 0, because reusable tools are what the owner found most useful, and Phase 1 turns its draft format into the real one.

## 4. Mind core
The mind becomes a small, specified core with one state, one update loop and one API, so it can be tested, explained and moved. 51's principles and mechanisms are the content; the mind theory doc gives them a shape code and models both follow.

**The mind graph is about ideas (Ish, Dec 16).** Its nodes are thoughts, ideas, composite ideas, memories, open loops, the owner's notes and hypotheses. Processes, ports, disks and other machine things move out to the world record the collector keeps. An idea refers to things; it doesn't contain them. Perception raises attention, but only thinking adds a node. Today's entity nodes in `mind.sqlite3` and the `perceive` rules move out in Phase 1.

The core, as a spec (owned by the mind theory doc; listed here so the plan can order it):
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
3. **Memory.** Layers with clear jobs (working, episodic, semantic, procedural, and the Stacks as the owner-curated library); consolidation scored on the evaluation set before it is kept; daily and durable notes as views over the store, so forget still means gone.
4. **Attention.** The wake packet's token budget is the attention resource the working set competes for; surprise thresholds and τ learnt per stream within owner-set bounds; why each item is in mind shown in every client.

The theory behind these (why walking the graph, what consolidation means) belongs to the mind theory doc.

## 8. Computer control
Computer control enters through the tools layer (52 §4) and is approved as bounded session grants (52 §6). Borrow patterns from OpenClaw and Open Interpreter, not their code. 39's ladder still applies: app CLI first, then Accessibility, then keys, then clicks, and every act is followed by an observe step.

**Scope: complete control (Ish, Dec 16).** The end state is that a voice can do anything the owner can do on the Mac. What limits it is the owner's policy, not a fixed list. Only a small floor stays in code: a voice never operates the owner's doors (it can't answer LucyTop's confirmations or the macOS authentication dialogs), never handles secrets, and F12 always wins.

| Source (Dec 2026) | Take | Leave |
|---|---|---|
| OpenClaw (MIT, Node gateway, device nodes, `SKILL.md` skills) | A long-running gateway that owns sessions and tools; the model reaches a device only through it; skills loaded by name, body on demand; accessibility-tree snapshots over screenshots | Self-written skills that run without review; the open skill registry (malicious skills and a WebSocket origin CVE were reported) |
| Open Interpreter (now a Rust agent forked from Codex; the Python `computer` API lives on in a community fork) | Native per-command sandboxing on macOS; the `computer` API's shape (display, mouse, keyboard, clipboard, os) | Running model-written code directly; screenshot-and-click as the default |

What to build:
1. **The tools folder, first** (52 §4). From then on any capability can be added as a tool whenever it is needed. Tool outputs open in the Pad with lineage to the run; anything captured from the screen is `local_only` by default.
2. **The hands helper**, `LucyHands.swift` (39 called it LucyControl.swift; renamed so it doesn't collide with the Lucy Control screen). A fixed verb set (`observe`, `ax-find`, `ax-act`, `key`, `click`, `capture`, `ocr`) holding no policy. Compiled on demand like the other Swift helpers.
3. **Each verb is a tool**, graded `heavy` by a floor in code, with per-app tiers the owner sets. They start cautious (browser read-only, Terminal through Lazy, finance apps asked every time) and the owner can raise any app to full control. Enforced in code; only the owner changes them.
4. **Bounded session grants.** The owner approves a session once: this app, this goal, at most N steps, these tiers. F12 ends it. Heavy steps inside it still ask.
5. **Perception in the mind.** The front app and idle time become low-cost surprise streams, kept `local_only`. Accessibility tree first, screenshots on demand.

First milestone once the tools folder works: `observe` on Finder and Safari, read-only, with before and after observations in the journal.

## 9. The tools folder and catalogs
A tool is more than a skill and less than a full program, and lives in `tools/<name>/` with a `tool.yaml` (52 §4).
- **Built once, early:** the folder format, the loader into `llm/tools.py`, the tools host (subprocess, timeout, scratch folder, outputs to `<data>/artifacts/`), approval by folder hash, and grade floors in code (screen, input or network means `heavy`). Starts in Phase 0, finished in Phase 1.
- **Made at any time after that:** the owner, Lucy or Luke make a tool whenever a need comes up. Small, changeable, chainable, throwaway; never waiting for a phase. A voice's tool is a draft until the owner approves its hash.
- **Examples, not a list:** screen recording, the hands verbs, a log digester or a one-off report are all just tools. None is scheduled here.
- **One catalog for tools, skills and prompts** (52 §4.1), versioned through `stackgit`, found by meaning, shown in the Catalog instrument. Built-ins in the repo; the owner's and the voices' in the data folder. Skills a voice may revise; prompts stay drafts the owner applies. Lands with the tools folder in Phase 1.

## 10. Open questions for the owner
- [ ] Law 6: adopt "Mike, the Interface, listens, discerns and referees; Luke plans; Lucy acts; the librarian reflects"? It gates Mike's Phase 2.
- [ ] Which tool to make first, to prove the folder works?
- [ ] Who writes the first 100 evaluation questions, and from which weeks of real use?
- [ ] One Mac, or should the session host allow other machines as nodes later?

Architecture questions with a lean already are in 52 §9; interface questions in 54 §11.

## 11. Sources
- The repository, `main` at `24e7563`, read Dec 16.
- OpenClaw overview: https://agentic-ai.readthedocs.io/en/latest/AgentPlatforms/openclaw/
- Lessons from OpenClaw's architecture: https://dev.to/ialijr/lessons-from-openclaws-architecture-for-agent-builders-1j93
- Open Interpreter README: https://raw.githubusercontent.com/openinterpreter/open-interpreter/main/README.md
