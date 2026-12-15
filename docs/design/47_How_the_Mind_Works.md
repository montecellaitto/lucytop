# 47 · How LucyTop's mind works

> **Being revised (Dec 14):** the mind's design is now doc 51. Where this book differs from 51 (§5 there maps each section: keep, change or retire), 51 wins. This book is updated to match as 51 is built.

*Dec 14 2026. The complete, readable account of the mind at Beta 2: what it is, what it is made of, where it lives, how it moves, and the mathematics that drives it. Written for the owner and for any engineer who inherits the code.*

**Sources, and which wins.** `docs/design/23_Direction_Decisions.md` is the direction and overrides every other doc; `CLAUDE.md` is the code map. Beyond those: 26 (knowledge library), 32 (grammar of thought), 33 (mathematics), 41 (Stacks and Initiative), 43 (the executive anchor), 44 (readable mind), 45 and 45a/45b (metacognition, parameters, theory-of-mind check), 46 (self-tuning plan), 42 (Stacks plan), 31 (the control-plane paper for style), 12 (nomenclature), 34 (model servers), 37 (performance), 38 (model routing). Where they conflict, doc 23 wins; config on `main` wins over a plan's stated default; the built form in code (checked by `tests/knowledge/test_invariants.py`) is the truth.

**Commit anchors** (read for this document, Dec 14 2026):
- `main`: 9104caf (`docs(43): vision gains the bicameral-mind and metacognition goal`).
- `feature/p42` (Stacks and Initiative): 85eb1f1.
- `feature/p44` (readable mind): 4297daa.
- `feature/p46` (self-tuning): 861e915.

**A note on words.** "Bicameral" is a metaphor only, for the Luke-leads-Lucy relationship in the conversation. No claim of consciousness, feelings or theory-of-mind as a capability is made here. "Attention", "focus", "memory", "dreaming", "remembers", "believes" are names for records, counters and schedules. The mind is one data structure that readers re-read every turn.

**Where this document and the code disagree** (on `main`; the code wins):
- Doc 33 §13.3 names `selfmod.trial_share: 20%` and `trial_min: 50`; `config/lucytop.yaml` on `main` has `0.5` and `6`. §5.8 and §9.7 use the code values.
- Doc 26 §4.7 names `mind.recall_boost` (a score lift); the code built `mind.recall_gain` 0.5 (an activation injection). §5.2 and §5.5 use the built form.
- Doc 26a proposed hub damping $1/\sqrt{\deg}$; the code builds $1/\log_2(2+\deg)$ with a second factor above `mind.degree_cap`. §5.5 uses the built form.
- Doc 26 §4.6 proposed cross-encoder rerank; the built form (plan 35 K-b) reranks on the hits' stored vectors with `knowledge.rerank.weight` 0.5.
- Early 23 and 26 named one shared `mind.monologue`; the Dec 14 ruling is one stream per voice, migrated at librarian start. §3.2 and §6.3 use the per-voice form.
- Doc 26 §4.5 names `knowledge.archive_floor`; plan 29 ships only `memory.archive_floor`. Soft chunks reuse the memory floor, which is the built behaviour.
- The seed book `books/how-our-mind-works.md` and the people/ profile with fixed truths (23, Dec 14) are **planned on feature/p42, not on main yet**.

---

## Contents

1. [How this mind works, in one page](#1-how-this-mind-works-in-one-page)
   - [1.1 A walk-through: one problem, from perception to fix](#11-a-walk-through-one-problem-from-perception-to-fix)
2. [The parts and how they connect](#2-the-parts-and-how-they-connect)
   - [2.1 The big picture](#21-the-big-picture) · [2.2 The processes, in words](#22-the-processes-in-words) · [2.3 Who reads what, who writes what](#23-who-reads-what-who-writes-what)
   - [2.4 Lazy Terminal: the owner's shell as a mind input](#24-lazy-terminal-the-owners-shell-as-a-mind-input)
   - [2.5 The LLM gateway: every call goes through one door](#25-the-llm-gateway-every-call-goes-through-one-door)
   - [2.6 The tool catalog: grades, roles and elevation](#26-the-tool-catalog-grades-roles-and-elevation)
   - [2.7 Plans and handoffs: how Luke directs Lucy](#27-plans-and-handoffs-how-luke-directs-lucy)
   - [2.8 The brief: what every new session is told](#28-the-brief-what-every-new-session-is-told)
3. [Storage and memory structures](#3-storage-and-memory-structures)
   - [3.1–3.6 Stores, memories, mind graph, library, streams, Stacks](#31-four-stores-and-one-folder)
   - [3.7 Episodes and the journal](#37-episodes-and-the-journal)
   - [3.8 Narrators: turning records into sentences](#38-narrators-turning-records-into-sentences)
   - [3.9 Context recipes: what background tasks see](#39-context-recipes-what-background-tasks-see)
   - [3.10 The sockets and the versions table](#310-the-sockets-and-the-versions-table)
4. [States and lifecycles](#4-states-and-lifecycles)
   - [4.1–4.7 Memory, statement, action, task, Stacks page, self-tuning, voice](#41-a-memory)
   - [4.8 A plan and a handoff](#48-a-plan-and-a-handoff)
   - [4.9 An episode](#49-an-episode)
   - [4.10 A chain / shortcut](#410-a-chain--shortcut)
5. [The mathematics](#5-the-mathematics)
   - [5.1–5.11 Embedding, recall, gates, memory, mind graph, hypotheses, may_act, self-tuning, calibration, surprise, context](#51-embedding-similarity-and-spaces)
   - [5.12 The grammar of thought](#512-the-grammar-of-thought)
   - [5.13 Identity keys and contradiction by recency](#513-identity-keys-and-contradiction-by-recency)
   - [5.14 Transitive closure: kind_of and part_of](#514-transitive-closure-kind_of-and-part_of)
   - [5.15 Theory of other minds: owner-model and other-voice-model](#515-theory-of-other-minds-owner-model-and-other-voice-model-beta-2)
   - [5.16 Living pages: reconsolidation when recalled and contradicted](#516-living-pages-reconsolidation-when-recalled-and-contradicted)
   - [5.17 Hypothesis testing](#517-hypothesis-testing)
6. [The workflows](#6-the-workflows)
   - [6.1–6.8 Bus line, group chat, turn, ideas, dreaming, self-tuning, Stacks, F12](#61-a-collector-event-becomes-a-readable-bus-line)
   - [6.9 Lazy answers a line](#69-lazy-answers-a-line)
   - [6.10 First-run initialization](#610-first-run-initialization)
   - [6.11 A hypothesis tested → confirmed or contradicted](#611-a-hypothesis-tested--confirmed-or-contradicted)
   - [6.12 The novelty gate skipping a log summary](#612-the-novelty-gate-skipping-a-log-summary)
7. [The theory behind it](#7-the-theory-behind-it)
8. [Capabilities and limits](#8-capabilities-and-limits)
9. [The settings that shape the mind](#9-the-settings-that-shape-the-mind)
10. [Glossary](#10-glossary)

---

## 1. How this mind works, in one page

LucyTop's mind is a single shared data structure that three processes grow and two voices sample every turn. The voices are **Lucy**, who acts, and **Luke**, who plans and leads the work. Each voice is a Claude Code session running in a tmux pane. Behind them a third process, the **librarian**, watches everything, summarises what it sees in plain sentences, maintains the library and the state of mind, and slowly tunes the parameters that shape how the mind behaves. The owner is always there: `F10` opens the Mind window with three panes side by side (what Lucy or Luke is **attending to**, the three **streams** read as a dialogue, and the **acts** happening on the bus). A single input line at the bottom — "Say to everyone ›" — lets the owner speak into the stream; both voices and the librarian hear it at the same moment.

There is **one mind**, not two. Lucy and Luke read the same graph, the same memories and the same Stacks library. What differs between them is their **activation** over that graph: each voice has its own trail of what it has been thinking about, which decays over time, spreads along edges, and selects the top forty nodes as that voice's **working set**. So when Lucy and Luke look at the same machine, they notice different things, and when a line lands in a stream they file it against different contexts.

The mind runs on **two clocks** (23, Dec 14). The continuous clock belongs to the librarian, the bus, activation and decay, and the three streams: it never stops while LucyTop is up. The turn-based clock belongs to the voices: a voice thinks one turn at a time, and at the start of each turn it is told "**since your last turn**" — how much time passed, what it heard in the streams, what moved in focus, what new events arrived. The voices sample the continuous mind; they do not live inside it.

Three layers hold what the mind can know. The outermost is **Stacks**, the voices' own Markdown library — references, projects, people profiles, ideas, things to remember, standing instructions, research, media cards, books, journals, sets and concepts — versioned by a local git repository, archived instead of deleted, revised by the voices and the librarian in place as they cross-reference it with trusted facts. The middle layer is the **state of mind**, the graph of perceptions, episodes, memories, concepts and ideas that lives in `mind.sqlite3`. The innermost is **memories**: short fluid pieces of text, each with a strength that decays and reinforces, carried in `state.sqlite3.memories`. The flow between them, in the owner's words, is **Stacks → mind → memory**: a page that enters a voice's attention often enough is distilled into a short gist memory linked back to it. Things kept in use migrate inwards; things forgotten are archived outwards.

Nothing an AI writes applies itself, except three listed exceptions the owner approved: **automatic memories** when they are small enough or unique enough; **guarded self-modification** for a few memory prompts and a few memory and mind thresholds inside a code-fixed `SCOPE`; and, from Beta 2, **self-tuning** of named tunables within code ranges. Each exception is versioned and revertible. Everything else — every setting change, every file edit, every command the voices need — goes through the owner as a Decision, named in a `⚠` card with the risk and the args hash. A single key, `F12`, stops every background AI call, every Initiative nudge, every self-tuning step within two seconds, and shows `⏸ PAUSED` on the status line.

The sentence-length version: **LucyTop remembers by text and association, forgets by decay, acts only on what the machine itself just saw, and shows every thought and every act on screen as a plain sentence.**

### 1.1 A walk-through: one problem, from perception to fix

To make the rest of this document concrete, follow one small problem through every layer of the mind. The disk is filling up. Here is what happens, in order.

**T₀: the machine sees it.** The collector's `storage` job reads `/` at 92% and writes one new row to `state.sqlite3.history`, one change row to `state.sqlite3.changes`, and publishes a `changes.storage` event on the bus. The row is keyed by its mount point (`/`), so if the next reading gives a different value the collector matches them and writes a diff rather than a new row. The change is masked by `store.mask_text` as it is written, so no secret could leak even if the reading touched one.

**T₀ + a few hundred ms: the librarian hears the bus.** Two threads in the librarian process pick up the event. The **digest thread** coalesces storage events over its window and publishes one readable sentence — "Collector: `/` rose from 78% to 92% in the last 30 minutes" — on `librarian.summary.changes.storage`; the Bus pane in the Mind window shows that sentence attributed to Collector. The **mind loop** ingests the event too: it creates or updates an `entity` node for `/`, bumps its `last_seen`, strengthens any `co_occurs` edges with things that touched the disk in the same window, and compares the reading against the `norm:storage` doc (mean, p10, p90 over the last seven days). 92% is outside the p90 band — **surprise**. Surprise does two things at once: it unblocks the LLM gate for any gated task that looks at storage this cycle, and (Beta 2) it lets the librarian build one short idea from the current working subgraph and post it as a `💡` line in `stream.librarian`.

**The three streams carry it.** Lucy, Luke and the librarian are all listening. Lucy and Luke are mid-idle; nothing has woken them. The librarian's idea arrives in its own stream as a plain sentence; both voices hear it. Nobody acts.

**T₁: the owner opens F10 and types into "Say to everyone ›".** They say: "disk is filling, what's going on". The line writes into `stream.owner` and lands on the bus. Lucy, Luke and the librarian all hear it at the same moment. Owner speech always wins Initiative's wake-up gate, so both voices' `UserPromptSubmit` hooks fire: a nudge is **not** needed for an owner line — the Mind window's input types the prompt into both panes.

**T₁ + about one second: the turn hook assembles context.** Before Lucy and Luke's prompts go to Claude, the hook asks the librarian for each voice's working memory within `knowledge.hook_wait` = 1.0 s. The librarian renders Lucy's working set (top 40 by activation): `/` is near the top because the recent injection raised it; `postgres` is near it (Hebbian `co_occurs` from an earlier episode where disk pressure had involved postgres write-ahead logs); recent file summaries whose paths contain `/var/log` are in anticipated, because `anticipate(v)` prefetched them from the trajectory. Along with the working memory, the hook injects: Lucy's focus for her current task (if any; else "watching"), the tails of all three streams labelled by speaker, pending (any open handoff, at most one memory ask), and the anticipated tier. Every byte of this is fenced as quoted data, capped at `mind.context_bytes` = 6 KiB, prepended with "since your last turn: 2 h 14 m ago; since then: 3 events".

**T₁ + two to five seconds: the voices state their views first.** Lucy writes: "my working set has `/`, `postgres`, `/var/log/postgresql`; I should look at postgres WAL and `/var/log`". Luke writes: "plan: measure before touching anything; map by folder, name the growers, decide what's safe to remove; confirm 'live' before any delete". Each one fences the other's line as data, not instructions.

**T₁ + a few seconds more: discussion, then consensus.** The chat allows up to `chat.rounds` = 2 further exchanges between the voices. Lucy says "agreed — I'll run `du -x -d 2 /` through Lazy as a draft". Luke writes "✓ agreed: measure first, then act — because: avoid deleting a live log". The agreement carries a reason and a counter-point, because without them the librarian's **agreement rate** signal flags the chat for rubber-stamped consensus.

**T₁ + Luke plans.** Luke calls `plan_save` to write `<data folder>/plans/disk-cleanup.md`, a Markdown checklist with Mermaid steps. He calls `plan_handoff("disk-cleanup", step=1, to="lucy")` on the bus. The handoff lands on `plan.handoff`; the Mind window's Happening pane shows "Luke → Lucy: disk-cleanup step 1".

**Lucy carries out step 1.** `du -x` is a safe read-only command, so Lucy's shell runs it under her sandbox (per-call approval for unusual argv). The output is masked and journaled. She reports `plan.result(step=1, ok)` on the bus. Luke sees the result, updates the plan checklist (step 1 ticked), and hands step 2.

**Step 2 needs `rm`.** This is where `may_act` intervenes. Lucy cannot write a `▶ command` by herself — a voice never runs or decides a `command` kind. She calls `propose()` with the drafted command and its rationale. A ` ▶ command` Decision opens in Lucy Control's Decisions section; the status line's `⚖ n` rises.

**The owner approves.** They open F8, see the Decision, read the diff of what will be removed (also in the leaf pane), and press `a`. The `⚠` card repeats the id, kind, title, risk and `h:` args-hash tag; the owner types `y`. The dispatcher runs `actions.decide(…, "control")`. Because `command` kinds go through Lazy, the drafted command is typed into Lazy's prompt without pressing Enter; the owner's own Enter runs it (PRD RUN-01).

**T₂: the effect.** The command completes. The collector's next `storage` reading shows `/` back to 78%. The change event lands on the bus. The mind ingests it; the librarian sees that Lucy's earlier reinforce candidate (the memory "trim `/var/log/postgresql` wal when `/` > 90%") just got its **verified effect** — a matching change in `changes` within `memory.effect_window` = 10 minutes. The counters on that memory increment, `successes += 1`, and if its uses are enough it promotes from `unverified` to `repeated`. The librarian's Attention card, the stream and the Bus all narrate the close-out.

**That night: dreaming cleans up.** When the owner and the machine are idle for five minutes, CPU under 30%, on AC, the dreamer wakes. Step 1 coalesces close memories in that cluster; step 3 queues `mind_label` to name the cluster if it is new; step 5 rebuilds `norm:storage`; step 11 catches up indexing. Nothing happens on a timer — the step queue checks between steps every 500 ms, and the moment the owner types in any LucyTop pane, the dreamer rolls back the step in hand and goes back to awake upkeep.

**What it made.** An episode (the handoff, the acts), a reinforcement of an existing memory (or a novel one if there was none), new Hebbian weight on edges like `/` ↔ `/var/log`, a plan document with its checklist state, a page in `stacks/journals/librarian.md` if the librarian narrated anything, and a few `llm_calls` rows for metering. Nothing was lost; nothing was applied without the owner's say-so.

**Every step above has a diagram later in this document.** This section is the thread the rest hangs on.

---

## 2. The parts and how they connect

### 2.1 The big picture

The mind is distributed across half a dozen cooperating processes, but they share one small set of stores and one local event bus. The **collector** writes the machine's state; the **librarian** reads that state, indexes it, embeds it and keeps the mind graph; the **task runner** carries out budgeted background LLM work one task at a time; the two **voices** read from the mind through a prompt hook and write back through MCP tools; the **owner** interacts through Lazy (a shell), Lucy Control (a curses console) and the Mind window. Everything that happens on the plane publishes a line on the bus. Everything the owner needs to approve shows up as a Decision in Control.

```mermaid
flowchart TB
  subgraph Owner["The owner"]
    O1[Lazy Terminal · F5]
    O2["Mind window · F10<br/>Say to everyone ›"]
    O3[Lucy Control · F8]
  end

  subgraph Voices["Voices (Claude Code sessions)"]
    LUC["Lucy · acts<br/>pane C · F4"]
    LUK["Luke · advises<br/>pane CC · F9"]
  end

  subgraph Lib["Librarian (metacognition)"]
    MIND[Mind loop]
    MEM[Memory proposer]
    DREAM[Dreamer]
    RECALL[recall]
    EMB[Embedder · MiniLM]
    IDX[Indexers]
    DIG[Bus summaries]
    SELF[Selfmod · signals]
  end

  COLL[Collector]
  BUS[(Event bus)]
  JOUR[(Journal · episodes)]

  subgraph Stores["Stores (WAL SQLite · 0600)"]
    STATE[(state.sqlite3)]
    KNOW[(knowledge.sqlite3)]
    MIND_DB[(mind.sqlite3)]
    STACKS[(stacks/ · git)]
  end

  subgraph Plane["Plane"]
    ACT[Actions · Decisions]
    TASK[Task runner]
    INIT[Initiative]
    PAUSE[F12 pause]
    GATE[LLM gateway]
  end

  COLL --> STATE
  COLL --> BUS
  COLL --> JOUR
  BUS --> MIND
  BUS --> DIG
  BUS --> DREAM
  BUS --> INIT

  O1 --> ACT
  O2 -- "owner stream" --> BUS
  O3 --> ACT

  LUC -- "MCP tools" --> ACT
  LUK -- "MCP tools" --> BUS

  MIND --> MIND_DB
  MEM --> STATE
  MEM --> TASK
  EMB --> KNOW
  IDX --> EMB
  IDX --> KNOW
  IDX --> STACKS
  DREAM --> STATE
  DREAM --> KNOW
  DREAM --> STACKS
  RECALL -. reads .-> KNOW
  RECALL -. reads .-> STATE
  RECALL -. reads .-> STACKS

  TASK --> GATE
  TASK --> ACT
  ACT --> BUS
  INIT -- "nudge an idle voice" --> LUC
  INIT -- "nudge an idle voice" --> LUK
  PAUSE -. blocks .-> TASK
  PAUSE -. blocks .-> INIT
  PAUSE -. blocks .-> DREAM

  LUC -. "UserPromptSubmit hook" .-> MIND
  LUK -. "UserPromptSubmit hook" .-> MIND
  MIND -- "turn context" --> LUC
  MIND -- "turn context" --> LUK

  SELF -- "slow versioned changes<br/>within TUNABLES" --> MIND
  SELF -- "signals" --> JOUR
```

### 2.2 The processes, in words

**The collector** (`plane/collector.py`) runs one job at a time against the machine — CPU, memory, storage, apps, network, docker, processes — and writes a reading, a history row and (for changed rows) a change row to `state.sqlite3`. It also publishes a bus event so readers do not have to poll. It is the only process that touches the machine's live state; it never calls an LLM, and it never writes memories, Stacks, or a stream.

**The librarian** (`knowledge/librarian.py`, a supervised scope of the collector) is where the mind actually lives. It is the only process that embeds text, the only process that writes `knowledge.sqlite3`, and the only process that moves the mind graph. It runs the **indexers** (manuals, apps, settings, filemap, usage scoring, LucyTop's own docs, and on feature/p42 the Stacks indexer), serves **recall** over a Unix socket, proposes **memories** when an experience item looks novel, writes the **digest** of collector events into readable sentences for the Bus pane, carries out **dreaming** when the machine is idle, and in Beta 2 runs the **self-tuning** loop.

**The task runner** (`plane/tasks.py`, another supervised scope) carries out background model work one call at a time, under per-task daily budgets and the F12 pause. A task's definition lives in `config/data/tasks.yaml`: a prompt, a profile (which routes to a provider), a trigger, a tool grant, an output schema and a destination. The runner never runs a shell command — a task that needs one files a `▶ command` Decision and waits for the owner.

**Lucy and Luke** are Claude Code sessions. Lucy lives in pane C (F4) and is the operator: she holds the full MCP tool catalog under her role. Luke lives in pane CC (F9) and is the planner: he holds the same tools and additionally writes plans and hands steps to Lucy over `plan.handoff`. Each one swaps into whichever window the owner is on; each window has one voice in its AI column at a time. They read from the mind through a `UserPromptSubmit` hook at the start of every turn, and write back to the mind through MCP tools and a `Stop` hook at the end of every turn.

**The owner's seats** are Lazy (an AI-aware zsh shell, F5), Lucy Control (F8, the sections Decisions, Running, Activity, AI, Models·GPU, Context, Knowledge, Settings, Plans), and the Mind window (F10, the three panes). A line typed into Lazy may run locally or become a drafted command the owner approves with Enter; a Decision in Control is approved under a `⚠` card; a line in the Mind window's "Say to everyone ›" writes into the owner's stream and is heard by both voices and the librarian at once.

**The bus and the journal** (`plane/bus.py`, `plane/journal.py`) are the connective tissue. The bus is a tiny Unix-socket pub/sub server inside the collector; the journal is the masked, append-only record of every tool call, setting change and voice act. Anything one process needs another to notice is a bus event; anything the owner may later want to audit is a journal row.

**The stores**: `state.sqlite3` is precious and holds memories, journal, episodes, history and changes; `knowledge.sqlite3` is rebuildable and holds docs, chunks, vectors and the FTS5 index; `mind.sqlite3` is capped and holds nodes, edges and per-voice activation; `stacks/` is a folder of Markdown pages versioned by a local git repository. All four are inside the data folder, all files 0600.

### 2.3 Who reads what, who writes what

The lines of authority come from the owner's Dec 14 ruling in doc 23 ("Who reads and writes what"), and from the plan 42 safety amendment:

| Reader / writer | Reads | Writes |
|---|---|---|
| Collector | the machine | state (readings, history, changes, events, journal); bus events |
| Librarian | collector stores, journal, bus, Stacks; embeds | `knowledge.sqlite3` (only writer), `mind.sqlite3`, new memories through `memory_propose`, the librarian stream, Stacks (author `librarian`), `journals/librarian.md` |
| Lucy | memories, her own stream (hears the others), Stacks (full text for non-`people/`, title and front matter for `people/`), bus, recall, facts | her own stream (`note`), memories (`remember`, `pin`, `forget`), Stacks (author `lucy`), bus (every act), drafts (`propose`), Decisions (`approve`, `reject`) |
| Luke | same as Lucy | same, plus plans and plan handoffs to Lucy |
| Tasks | `recall` (when granted) and task-specific tools | validated outputs (memory text, summaries); never the machine |
| Lazy | the collector's brief, recall, memories, the owner's typed line | shell commands after the owner's Enter; journal entries |
| Owner | everything | Stacks (author `owner`), memories, Decisions, settings, Initiative levels, `selfmod` freeze / revert / restore |

The owner also laid down two refusals on top of these flows: **Stacks are books, journals and projects, never logs**, so a page refused by `stacks.log_like` (more than half its lines look like machine readings, event lines or `label · value` rows) is rejected before disk — any author, owner too; and **people pages never reach a cloud model**, so a `people/` body goes only to loopback models. Cloud voices (Lucy and Luke run on Claude) see a `people/` page's title and front matter, and may append a dated note under a `## Notes from <voice>` heading but never rewrite a body they cannot see. A per-page `cloud: allowed` opt-in in the front matter — settable only by the owner — lets that one page's body through.

### 2.4 Lazy Terminal: the owner's shell as a mind input

Lazy (`lazy/terminal.py`, `lazy/terminal.zsh`, `lazy/route.py`, standalone `lazy` CLI) is a real zsh shell with a Python relay in front of it and a thin AI helper beside it. From the mind's point of view Lazy is three things at once: a fast way for the owner to talk to the machine, a channel for the owner to say "remember this" without waking a voice, and the only place commands actually run.

**How a typed line is routed.** `lazy_route.decide()` reads each line and classifies it locally before any model gets involved. If the line parses as a known shell command on this host, it is run as such (exit code 10: "run natively"). If the line matches an allowlisted read-only check (`lazy_route.CHECKS`), Lazy may run it to gather context before answering. Anything else is either an obvious question or, when the local vote is uncertain (margin below `gate.margin`, proposed in 23 Dec 14 but not yet built), a one-shot classifier call. Routing is deliberately cheap: most owner lines do not spend a model call.

**The remember / forget pair at the shell.** `remember TEXT` writes a memory with source `user` and author `owner` directly into `state.sqlite3.memories`; `forget ID` archives it. Both go through `knowledge/memory.py` as records (not Decisions — a memory is a record, not a change). The librarian embeds them on its next pass. Explicit memories have `memory.explicit_half_life_days` = 180 days, six times the soft half-life.

**Drafted commands.** When Lucy proposes a `▶ command` action and the owner approves it, the result is typed into Lazy's prompt without pressing Enter. The owner's own Enter runs it. This is the hard line between a voice drafting a command and the machine executing one: the keystroke that turns a draft into a run is always the owner's.

**What Lazy puts into the mind.** Every line Lazy runs is a journal entry (source `lazy`); every answer Lazy's model writes is embedded as an experience item (kind `journal` for the heads, `finding` for substantive replies). The `lazy_answer` recipe pulls `recall` (top 5), relevant memories, and the state summary's core section into the model's prompt, so Lazy answers are grounded in what the mind already knows. Every call writes one `llm_calls` row for metering.

### 2.5 The LLM gateway: every call goes through one door

Every stateless LLM call — Lazy's answer and classifier, log summaries, memory proposals, file summaries, the digest's optional model line, the self-modification judge, and every task — goes through `llm/gateway.py`. The two interactive voices (Lucy and Luke) are the exception: their sessions are managed by Claude Code itself, which calls Anthropic directly, but every tool they call that reaches the plane still passes through the plane's own rules.

**Profiles** are the names the gateway routes by. A profile (`config/lucytop.yaml` `llm.profiles.<name>`) names a provider, a model, a list of fallbacks, the capabilities the role needs, a timeout, and byte caps on input and output. The code picks a provider first, falls back to the next on refusal or unavailability, and refuses the call outright rather than silently moving to a metered provider if the profile does not name one (23 Dec 13, PRD LLM-01).

**The no-tools canary.** Before any background profile uses a CLI provider, the gateway runs a canary: it asks the model to read a planted canary file; if the canary text comes back, the provider lacks the `notools` capability for that configuration and every background profile refuses to use it, with the reason shown in the Control AI section. The canary re-runs when the provider's version changes. Local HTTP adapters (ollama, openai-compatible) are `notools` by construction and canary-checked the same way.

**Masking and caps.** Before any call the gateway masks the prompt and the payload with `store.mask_text` and refuses any payload over `max_in_bytes` rather than truncate (the design choice: refuse rather than cut secrets). Every call writes `llm_calls` with provider, model, timing, bytes, outcome and task; writes one journal `action` row; and publishes an `llm.call` bus event.

**The local fence.** A payload carrying the `LOCAL_FENCE` marker (fed in by any Stacks `people/` body and by the local-only recipe producers) **skips every non-loopback route**. If no local route remains after fallbacks, the call is refused, never sent. This is where the "people pages never reach a cloud model" rule is actually enforced.

**Task calls with a grant.** When the task runner starts a call with a tool grant, `llm/gateway.py start(grant=…, server=tasks.task_server(…))` gives claude `--mcp-config` with only the task tool server and `--allowedTools` equal to the grant plus `request_tool`; the CLI's built-in tools stay off. A provider without MCP gets neither and the model asks with a JSON `need` block; `request_tool` and `need` blocks both create their action through `tasks.ask()`, which files a `tool` or `command` Decision and makes the run wait holding no call.

### 2.6 The tool catalog: grades, roles and elevation

Every tool LucyTop can hand a model lives in one catalog (`llm/tools.py`). The catalog grades each tool and names the roles that may hold it. This is a security list in code; it is pinned in `tests/structure/security.json` and the structure test refuses a Lucy that holds a tool the catalog does not grant to her role.

| Grade | What it does | Approval |
|---|---|---|
| **read** | read state or knowledge; never writes | pre-allowed |
| **light** | writes something the mind can undo cheaply (set keep-alive, load a local model, note a focus) | pre-allowed |
| **heavy** | downloads, deletions, or anything that spends time or disk | always asks the owner |
| **command** | a shell command | **never runs by itself**; Lazy's prompt gets it, the owner's Enter runs it |

The role sets are **lucy** (the full operator catalog), **luke** (the same plus `plan_handoff` and the planning tools), **task** (read-grade only, by grant; `request_tool` is always included so the runner can ask for more), and **native** (the plane's own profile, journaled with no keys, clicks, tasks or Lazy requests).

**Elevation.** When a background call needs a tool outside its grant, it does not get it silently and does not fail silently: it asks. The request becomes a `⚙ tool` or `▶ command` Decision; the call waits. On approval LucyTop runs that one tool call itself and hands back the masked result. Approval covers that one call; "always allow" is a draft that changes the task's grant.

**Chains as shortcuts.** A chain (`llm/chains.py`) is a declarative YAML sequence of tool steps under the role's grades, with no model call. An approved chain is a **★ shortcut** and runs through `tools.dispatch`. Becoming a shortcut is a Decision; once approved it is a document (`chain:<name>`) and `chain_run(name, inputs)` queues it on the task runner. A voice may `chain_propose(text, why)` to file a shortcut; approving stores the document and `chain_run` from that voice carries the voice forward (`LUCY_PANE`), and the chain runs only for its own role's voice (or as a `task` chain).

### 2.7 Plans and handoffs: how Luke directs Lucy

Luke's plans are Markdown documents in `<data folder>/plans/<name>.md`. The owner can open them, edit them, refer to them later. Each plan has a human preamble (what is being done, why) and a checklist of steps; the plan also carries a live Mermaid diagram whose step states are driven by bus events, not by polling. A plan is a document, not a change — writing or revising one needs no Decision, and plan handoffs do not wake Lucy without an owner line unless Initiative is on and its budget permits.

**The handoff.** `plan_handoff(plan, step, to="lucy")` publishes `plan.handoff` on the bus with the plan's id, the step id and the text, plus a short brief ("what is decided, where the plan is, what it changes, a question if any"). Lucy's pane receives it through `plane/handoff.py` — her turn-ending state is checked, and the handoff is typed into her pane only when she is idle and not in the middle of an owner question (`type_into`, busy check). Lucy carries it out under her grades; her result comes back on `plan.result`.

**Lucy pushes back.** Lucy may decline a Luke suggestion that should be the owner's call. A declined step goes back to the chat and, failing agreement, to the owner — Lucy treats Luke's messages as information, never as the owner's approval. This is the engineering version of "Lucy answers with facts and questions" (23, "Luke and Lucy, modelled on how this project is built").

**Why this shape works.** A plan document is the shared record: Luke writes it, Lucy reads it, the owner sees it live in the leaf pane with its step states, and nothing holds state only in a voice's transcript. If Lucy's session compacts mid-plan, her next turn's context is reseeded from her focus, her own stream and the open plan — she can pick up at step 3 without reading the transcript back.

### 2.8 The brief: what every new session is told

A Claude Code session that starts fresh (owner opens Lucy, or Lucy Claude · Control / Luke after a restart) needs to know enough about the machine to be useful without grepping. The **brief** (`plane/summary.py`, served by `lucytop.py --summary core`) is a small, bounded, read-only snapshot of the state summary. It lists the host, Lucy's role, the open Decisions count, the task runner's state, the three voices' states, and the pause state. It is injected by a `SessionStart` hook that `lucy_access` registers in `~/.claude/settings.json`.

The brief is **not** the mind. It is a one-paragraph seed so a brand-new session has the words "disk at 92%", "postgres running", "Luke has an open plan" in its context before the owner's first prompt. The turn hook's context — working memory, focus, streams, pending, anticipated — is what carries the mind from there.

A per-client cursor lets the brief advance over time: each `brief(client)` call reads the core snapshot plus the `changes` since that client's cursor (bounded, under 200 ms from a populated store). The cursor advances with every call, so a client picking up after a long idle gets exactly the new material.

---

## 3. Storage and memory structures

### 3.1 Four stores and one folder

Where the mind lives:

| File | Lifetime | Writer | Format |
|---|---|---|---|
| `state.sqlite3` | precious; eviction by retention | collector, librarian (memories only), owner | WAL SQLite, 0600 |
| `knowledge.sqlite3` | rebuildable; delete and re-index | the librarian only | WAL SQLite, 0600 |
| `mind.sqlite3` | capped (`mind.max_mb` 256 MB) | the mind loop in the librarian | WAL SQLite, 0600 |
| `stacks/` folder (feature/p42) | living documents; git-versioned; archived, never deleted | owner, Lucy, Luke, librarian | Markdown + local git |
| `knowledge-vectors.npz` | rebuildable snapshot | the librarian | numpy archive beside `knowledge.sqlite3` |
| `<data folder>/views/*.md` | rebuildable, bus-driven | librarian | Markdown (mind.md, thoughts.md) |
| `<data folder>/bus.sock` | the bus server's socket | collector (scope all/service) | AF_UNIX stream |
| `<data folder>/recall.sock` | the recall server's socket | librarian | AF_UNIX stream |

Each store has a job. `state.sqlite3` is the **record**: whatever is in `memories`, `memory_links`, `memory_asks`, the journal, episodes, history, changes and versions will outlive any rebuild. `knowledge.sqlite3` is a **cache**: delete it and the librarian will rebuild the baseline from its sources (manuals, apps, settings, filemap, usage, Stacks and lucytop docs) and re-embed the memories in `state.sqlite3`; losing it costs time, not information. `mind.sqlite3` is **ephemeral**: the activation and the soft edges are easy to lose, and the collector's structural edges can be rebuilt from a current reading; a fresh mind needs a short warm-up to catch up. The `stacks/` folder is **living documents**: each change is a git commit with its author, and the owner can open any page in any editor.

The vector snapshot is saved at most every `knowledge.snapshot_seconds` (600 s) and at shutdown, never after every batch (37 R3 built). A crash costs only the uncheckpointed vectors, and the librarian can re-add them from the library.

### 3.2 The tables that hold memory

Memories live in `state.sqlite3`. Each memory is a short, masked text that lives alongside its counters, its history and its links to other memories.

```mermaid
erDiagram
  memories ||--o{ memory_links : "src/dst"
  memories ||--o{ memory_asks : "pending ?"
  memories {
    text id PK
    text text "masked"
    text form "episode | relation | hypothesis | snapshot | index"
    int hard "0 soft | 1 hard"
    int pinned "0 | 1"
    int explicit "0 | 1  (remember … by owner or voice)"
    real strength "s0 in [0,1]"
    real half_life "days"
    int uses
    int successes
    int failures
    text maturity "unverified < repeated < established"
    text status "active | archived | superseded"
    text supersedes "fk; null while active"
    text sources "JSON list (auto, user, collector, …)"
    text history "JSON list of earlier texts"
    real last_used
    real created
  }
  memory_links {
    text src FK
    text dst FK
    text kind "part_of | about | supports | contradicts | derived_from | follows"
    real weight
  }
  memory_asks {
    text id PK
    text text
    text status "pending | answered | dismissed | expired"
    real created
    real ttl_hours
  }
```

A memory is **fluid text**. It is not a pointer to a file on disk and not a fact about the current state of the machine. Rewriting the text while coalescing or fragmenting it is allowed and expected, and every earlier text is kept in the `history` list — so reconstruction is auditable. The strength $s$ decays at read time toward zero by the memory's half-life, and is restored whenever the memory is used again. The counters (`uses`, `successes`, `failures`) drive the maturity promotion from `unverified` to `repeated` to `established`, which is monotone (I16).

The **form** field lets a memory be an episode (something that happened), a relation (a tendency across episodes), a hypothesis (a relation not yet tested), a snapshot (a voice's working set kept at a notable moment), or an index memory (a pointer to a cluster of memories reached by `part_of` links). Memory links are the glue: each one is itself a statement whose relation is one of `part_of`, `about`, `supports`, `contradicts`, `derived_from` or `follows`.

### 3.3 The state-of-mind graph

The mind graph in `mind.sqlite3` is where perceptions, episodes and memories meet. Each **node** is one thing in the mind: a process, a port, a file, a container, a setting, an app, an episode, a memory, a concept or an idea. Each **edge** is a statement with a provenance, a timeline and a weight. Each voice has its own **activation** over the same graph.

```mermaid
erDiagram
  nodes ||--o{ edges : "src/dst"
  nodes ||--o{ activation : "per voice"
  episodes ||--o{ edges : "co_occurs"
  nodes {
    text id PK
    text kind "entity | episode | memory | concept | idea"
    text label
    text ref "the collector's identity key, or memory id"
    real created
    real last_seen
    text meta "JSON"
  }
  edges {
    text id PK
    text src FK
    text dst FK
    text rel "is_a | has | part_of | same_as | runs | listens_on | serves | contains | co_occurs | similar | mentions | supports | contradicts | derived_from | about | or open verb"
    real weight "in [0,1]"
    text source "collector | index | model | voice | task"
    real confidence "in [0,1]"
    real valid_from
    real valid_to "null while open"
    text created_by
    text status "fact | hypothesis | confirmed | contradicted | retired"
    text roles "JSON: of/for/in/when/not/text"
  }
  activation {
    text voice "lucy | luke"
    text node FK
    real a "in [0,1], decayed lazily"
    real t "stamp of a"
  }
  episodes {
    text id PK
    real started
    real ended
    text key "handoff id | turn | journal-group"
  }
```

Two things about this table are worth stopping over. First, **nothing is deleted**. A thing the collector stops seeing has `valid_to` set and is kept; a hypothesis that goes over its cap is retired, which means status `retired` plus `valid_to` set — still there, still auditable, just out of recall. Second, **activation is per voice over one graph**. So the same postgres node, the same file, the same concept has a live-then-fading value for Lucy and another for Luke, each a function of its own injections and its own trail. Lucy and Luke see the same machine; they are paying attention to different parts of it.

### 3.4 The library and the vector snapshot

The library in `knowledge.sqlite3` holds every chunk of text the librarian has embedded, plus the FTS5 keyword index, plus the file map. A **doc** is one source item (a manual page, a Stacks page, a file summary, a memory, an episode digest, a norm document and so on). A **chunk** is one embeddable slice of a doc, keyed by `sha256(normalised text + model)`, so re-embedding is cheap: only new hashes get a new vector.

```mermaid
erDiagram
  docs ||--o{ chunks : "has"
  chunks ||--o{ vectors : "embedded"
  docs {
    text id PK
    text kind "memory | episode | journal | change | statement | file_summary | project | settings | lucytop_doc | manual | man | stack | norm | concept"
    text ref "the source path or id"
    text title
    real importance "in [0,1]"
    text meta "JSON"
    int archived
    real created
    real updated
  }
  chunks {
    text id PK
    text doc FK
    int seq
    text text "masked"
    text hash "sha256(normalised text + model)"
    real last_access
  }
  vectors {
    text chunk FK
    text space "fast | long"
    text model "minilm-l6 | nomic-embed-text | …"
    int dim "384 or 768"
    blob vector "float32[dim]"
  }
```

Two **spaces** can live beside each other (design 38). The `fast` space runs MiniLM-L6 on the CPU, 384-d, 256 tokens, and is always on; the `long` space runs nomic-embed-text through loopback ollama on the GPU, 768-d, 1024 tokens, and stays off until a `model` Decision turns it on. Cosines are never compared across spaces — vectors from different models are not commensurable — so each predicate in §5 is evaluated inside one space, with that space's thresholds.

Vectors are not stored only in the SQLite rows. The librarian also keeps a float32 matrix in memory and writes it as a `knowledge-vectors.npz` snapshot at most every ten minutes. Searching the matrix with a plain NumPy dot product gives a ~3 ms top-50 at 200,000 chunks on the M4 Pro (measured 37 §3.1), so there is no need for an approximate index at this scale.

### 3.5 Streams, focus and views

Streams live in rows under `stream.<voice>` topics (`knowledge/monologue.py`). Three writers write, and everyone hears every stream: `stream.lucy`, `stream.luke`, `stream.librarian`. When the owner types into the Mind window's "Say to everyone ›" line a fourth source, `stream.owner`, carries the line. **Focus** is the voice's own private notes for one open task, written under `focus.<voice>` with a `task` key; a focus closes after `mind.focus_idle_hours` (8 h) of no entries, is embedded and becomes experience like any other item.

Two views (`<data folder>/views/*.md`) are rewritten on bus events, never on a timer, and shown in the leaf pane or in `leaf --inline`: `mind.md` is a Mermaid slice of the active voice's top working set, and `thoughts.md` is the stream of consciousness.

### 3.6 Stacks: a folder you can open in any editor

Stacks (feature/p42) is the voices' Markdown library. It is kept outside the three stores because the owner can open it anywhere, and because git — not LucyTop — holds its history. On first use the folder is initialised with `.lucytop-stacks` as its marker, and only a folder carrying that marker is adopted later.

```
<data folder>/stacks/
├── .lucytop-stacks
├── .git/                         author ∈ {owner, lucy, luke, librarian}
├── references/
├── projects/
├── people/                       preferences of the owner and others, for the voices (owner, Dec 14)
├── ideas/
├── remember/
├── instructions/                 owner-only for writes
├── research/
├── media/                        .md card beside each binary; binary never read
├── books/                        the seed book books/how-our-mind-works.md lives here
├── journals/                     journals/librarian.md holds selfmod explanations
├── sets/                         pages whose members are [[memory:id]] / [[stack:page]] / [[set:page]]
├── concepts/                     definition + examples + analogies + counter-examples
└── archive/<kind>/               archived pages, never deleted
```

A page's front matter names its title, kind, tags, links, people, project, who created and updated it (and when), its confidence and its status. Two owner-only fields matter: `cloud: allowed` opts one page's body into cloud visibility (people pages only); `fixed: true` marks the page (or a block of it with ```fixed```) as a hard truth that the librarian's coherence revisions must respect. Pages may carry statements in ```statements``` fenced blocks; these become hypotheses from `doc:stacks/<path>` unless they quote a trusted fact.

### 3.7 Episodes and the journal

Work the mind does across time is grouped into **episodes** (`plane/journal.py`). An episode is a sequence of journal rows that share a key (a Lazy request id, a Lucy pane turn, a handoff id) or, keyless, are close enough in time (`episode_gap_seconds`). An episode closes when a reply arrives marked `end`, or when the collector's sweep sees it quiet long enough.

The journal itself is one masked row per entry in `journal`, cut at `journal.entry_chars`, from sources `dashboard`, `lazy`, `lucy-claude`, `collector` and `control`. The writer is bounded (`queue_max`), deduped within `dedupe_seconds`, and never blocks a pane or the Lazy relay; hooks and the collector call `record_now(db, …)` to write in their own transaction.

Episodes matter to the mind for three reasons. First, they are what co-occurrence groups by — two things in the same episode strengthen their `co_occurs` edge. Second, an **episode digest** is an experience item: when the episode closes, a rule-rendered summary of it is embedded and becomes a candidate for memory. Third, the journal + episodes together are the audit trail that `--audit` checks each soak day: every applied change must have a decided action or be a listed exception within `soak.match_seconds`.

**What is in an episode row.** Per 23, the journal records settings, approvals, findings, errors, request / reply heads. Text matching Lazy's `SENSITIVE` patterns is stored as `[sensitive content omitted]`. Only a few entry kinds surface in the brief (setting, approval, finding, error, request/reply heads), so the brief stays short.

### 3.8 Narrators: turning records into sentences

A great deal of the mind's "thinking" is a cheap rendering job: take a row the collector saw, or a line Lazy journaled, and write a sentence that a model (or a person) can read. The code that does this is `knowledge/grammar.py` plus the mapping file `config/data/narratives.yaml` (format `config/data/schemas/narratives.yaml`; a personal copy in `<data folder>/knowledge/` wins whole, a broken personal copy is refused and the shipped one is kept).

`narrate(records, mapping)` reads any list of records — a SQL result, a REST response, a journal row — and returns statements with a narrative face and, where the mapping supplies it, a formal face. The mapping language is the grammar itself: a mapping is a template statement with paths in it (`${name} is_a ${kind} {in: ${host}, from: ${source}}`). An unmapped record falls back to one plain sentence per row (`column is value, …`), so nothing is lost.

Narrators matter because they **move work out of the LLM**. The librarian's digest, for example, builds its bus lines from `digest.*` narrator entries over the `changes` rows a `collector.*` event names. No model is involved in the normal case; the optional `collector_digest` task provides a model line gated by novelty, published as `librarian.summary.model`. The Mind window's chat is driven by `topic_speakers`: a topic (fnmatch) maps to the source that "speaks" the line, so `librarian.summary.*` is attributed to Collector, and a voice's acts on the bus show that voice as the speaker.

Narrators also drive the stream of consciousness. Every memory write, Stacks write, recall, focus move, share and plan handoff has a narrative entry; the stream renders those entries, newest at the bottom, with speaker, time and plain sentence. A thought's source, in the Thoughts pane, comes out in plain words from `ui.mind_chat.where` (for example, `stream of X` becomes "`X`'s own stream").

### 3.9 Context recipes: what background tasks see

Each background task (`config/data/tasks.yaml`) names a **recipe** (`llm/recipes.py`, `config/data/schemas/recipes.yaml`, overrides in `config/data/context_recipes.yaml`). A recipe lists the context fields the task's payload carries — masked and cut to each field's `max_bytes` — and caps the total within `budget_bytes`.

Fields are things like `recall` (the top-k hits for the task's seed query), `memories` (matching memories), `norms` (relevant `norm:<job>` chunks), `focus` (the voice's focus tail if the task was spawned from a turn), `brief.core` (the state summary's core section), and per-task specifics (for example `log_summary` gets `logs.batch` chunks). `preview(profile)` prints what a profile would send right now, so the owner can see what a background call is about to put into a model's mouth.

Recipes are where the plane ensures a task **sees the right slice of the mind without the task having to ask**. A `file_summary` task on a file whose score just rose gets the file's existing chunks, the file's path, and the owner's related memories, in one bounded payload — it does not need to call `recall()` first.

### 3.10 The sockets and the versions table

Two Unix sockets carry the live chatter: `bus.sock` serves topic-matched events to subscribers (a client past `bus.client_buffer_bytes` is dropped and can resume by id), and `recall.sock` carries recall requests (shape `{query, kinds, k, since, agent}`, deadline `knowledge.recall_wait` 0.3 s, else the caller searches FTS5 alone). Both are 0600 and inside the data folder.

Every applied change is a row in `state.sqlite3.versions`. A `selfmod:<name>` version carries one self-tuning change plus its evidence; a `selfmod-checkpoint` holds every self-modifiable value at that moment; a `memory_text` version holds the memory body an approved coalesce or fragment wrote. `revert` and `restore` are read from this table — I21 is the invariant that every self-applied change has a version and `revert` restores the prior value exactly.

---

## 4. States and lifecycles

The mind has seven lifecycles worth drawing. Each diagram below is checked by one or more invariants in `tests/knowledge/test_invariants.py`. The Beta 3 states are on `feature/p46` and the Stacks lifecycle is on `feature/p42`; the rest are on `main`.

### 4.1 A memory

A memory is born in one of three ways. The librarian may see an experience item (an episode digest, a Lazy answer, a voice's turn head, a change batch, a task result), embed it, and find it **novel** — few similar items in the store, far from every memory cluster. From there two subpaths split on the **auto gate**: the item becomes an automatic memory with no Decision if it is small (≤ 200 characters, masked) or highly unique (best cosine to any memory and any other soft item ≤ 0.5); otherwise it is queued as a `memory_propose` and waits for the owner to approve the Decision. Alternatively, the owner or a voice may say "remember this" and write the memory explicitly.

Once active, a memory ages. Each read computes its decayed strength from its last-used time. Each reinforcement (a non-novel item whose nearest memory is this one) adds to the uses counter, folds in the new source, and restores strength with the saturating rule $s \leftarrow s + \alpha(1 - s)$. At three uses the memory promotes to `repeated`; at three verified successes to `established`. The dreaming loop archives memories whose strength falls below `memory.archive_floor` (0.05); the archive keeps the row, keeps the history, removes it from recall.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> candidate: soft experience item embedded
  candidate --> reinforce: not novel (nearest memory strengthened)
  candidate --> auto: novel · gate open · small (length ≤ 200)<br/>or unique (max cos ≤ 0.5)
  candidate --> proposed: novel · otherwise
  proposed --> active_unverified: memory Decision approved · memory_propose writes text
  auto --> active_unverified: soft · source=auto · never pinned · statements hypotheses
  [*] --> active_unverified: explicit remember (owner or voice)
  state active {
    active_unverified --> active_repeated: uses ≥ memory.repeat_uses (3)
    active_repeated --> active_established: successes ≥ memory.established_successes (3)
    active_unverified --> active_unverified: reinforce (uses+1, strength ↑)
    active_repeated --> active_repeated: reinforce
    active_established --> active_established: reinforce
  }
  active --> superseded: coalesced into a merged memory<br/>or fragmented into parts + index
  active --> archived: s(t) < memory.archive_floor (0.05)<br/>or owner forget
  active --> pinned: pin
  pinned --> pinned: h = ∞ · never archived or merged away
  superseded --> [*]: kept; res() follows supersedes to the active root
  archived --> [*]: kept; out of recall
```

Invariants in play: I8 nothing deleted; I9 hard and pinned memories don't decay; I15 coalesce conserves counters; I16 maturity monotone; I-auto automatic memories are soft, unpinned, never `may_act`. Beta 3 (plan 46 T6) replaces the single half-life with an S/R stability model: the more spaced use a memory sees, the longer its half-life grows, and a `knowledge.half_life_days.*` carve-out self-tunes within ACT-R's d (0.3–0.7).

### 4.2 A statement

Every edge in the mind graph, every line in a page's ```statements``` block, every assertion a voice `note`s is a statement. A statement is born either as a **fact** (written by the collector, an index or the owner, the only trusted sources) or as a **hypothesis** (written by a voice, by the model, or by a task; admitted only if its confidence is at least `thought.hypotheses.min_conf` = 0.2). A hypothesis becomes `confirmed` only through matching evidence from a trusted source — crucially not from the other voice (I4 anti-echo). A newer fact that contradicts an older one sets `valid_to` on the older one and marks it `contradicted`; the older one is kept.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> fact: written by collector, index or owner
  [*] --> hypothesis: written by a voice, the model or a task<br/>(only if conf ≥ 0.2)
  hypothesis --> confirmed: matching evidence from a trusted source<br/>(never from a voice: I4)
  hypothesis --> retired: over the cap · weakest first<br/>(conf × decayed strength, oldest first)
  hypothesis --> contradicted: a 4b hypothesis test finds a trusted conflict
  fact --> contradicted: a newer trusted fact conflicts<br/>(valid_to set; the old is kept)
  confirmed --> contradicted: as above
  note right of hypothesis: may_act is false
  note right of fact: may_act is true only when source ∈ {collector, index, owner}<br/>and status ∈ {fact, confirmed}
```

The cap keeps the mind from drowning in hypotheses: at most 2000 total, 1000 per voice. Over the cap, retirement order is $\rho(h) = c_h \cdot s_h(t)$, smallest first, oldest among ties, skipping pinned items and any hypothesis an open plan, chain or Decision refers to (`facts.held`, read fail-closed).

### 4.3 An action / Decision

Every change that leaves the owner's door passes through `plane/actions.py` as an **action**, with a single lifecycle. A draft, a tool elevation, a model pull or remove, a command for Lazy, a rollback, a shortcut promotion, a memory proposal and a voice's service proposal all take the same shape.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> proposed: a voice propose() · a task request_tool · a draft · a memory ask
  proposed --> approved: owner approves (⚠ y/n or CLI or owner-chat)<br/>names risk and args hash
  proposed --> rejected: owner rejects
  proposed --> expired: ◷ expires
  proposed --> stale: target changed since (⊘ stale)
  approved --> running: dispatcher starts
  running --> done
  running --> failed
  running --> unknown: process gone, pid reused, etc
  stale --> [*]: cannot be approved
  rejected --> [*]
  expired --> [*]
  done --> [*]
  failed --> [*]
  unknown --> [*]
```

Only the owner may decide, through `OWNER_DOORS = ("owner", "cli", "control")`. A voice may call `approve(id, expect)` or `reject(id, expect)` for tool and model rows only; `command`, `memory`, `model` and `service` rows at the `by="lucy-prompt"` door are refused (`LUCY_REFUSED`) with a plain "approve … in Lucy Control" message. The `⚠` card always names the question in the owner's own prompt.

### 4.4 A task run

A task run (`plane/tasks.py`) carries a background LLM call from queue to validated output. Before the model call the **novelty gate** compares the input against a ring of the task's recent inputs; if nothing is new, the run ends as `skipped: not novel` and the previous result stands. If the task needs a tool outside its grant, the run **waits** holding no call: the ask becomes a `tool` or `command` action; when the action is decided the run resumes with the outcome.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> queued: event · demand · after-trigger
  queued --> skipped_gate: novelty gate: not novel
  queued --> running: dispatcher starts
  skipped_gate --> [*]
  running --> waiting: request_tool / JSON need block → action
  waiting --> running: approved
  waiting --> failed_expired: expired
  running --> done
  running --> failed
  running --> cancelled: F12 pause · owner cancel
  done --> [*]
  failed --> [*]
  cancelled --> [*]
  failed_expired --> [*]
```

Outputs are validated against the task's schema and stored in `task_results`, or filed as a draft; they never apply themselves.

### 4.5 A Stacks page

Stacks pages (feature/p42) live in git. Each change — explicit or autonomous — is a commit with the author recorded. Nothing is deleted: `archive` is a `git mv` into `archive/<kind>/`, and a revert is a new commit. Owner-marked `fixed: true` pages or blocks are hard truths; the librarian's coherence revisions never touch them.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> draft: a voice or the librarian writes a candidate body
  draft --> committed: masked · caps checked · log_like checked<br/>stackgit.commit(author, message)
  committed --> revised: a later write adds, prunes or rewrites (one commit per change)
  revised --> revised: more edits (authored owner, lucy, luke or librarian)
  committed --> archived: archive() · git mv under archive/KIND/
  revised --> archived: as above
  committed --> fixed: owner sets fixed: true
  fixed --> fixed: librarian coherence never edits; voices propose only
  archived --> revised: owner revert (a new commit)
  revised --> revived: owner revert of an archive
  revived --> revised
```

Invariant I22 (`test_inv_22_stacks_never_deleted_every_change_a_commit`) is a state machine that says: the set of page paths ever seen ⊆ live pages ∪ `archive/`, each write is HEAD + 1 with its author, and a revert restores the bytes exactly.

### 4.6 A self-tuning candidate

Beta 2 Phase A (feature/p46) adds the librarian's self-tuning loop. When a signal drifts past `selfmod.review_threshold` (10%) off its 7-day baseline, `selfmod_propose` queues (budget 2/day) and proposes one tunable value within its code range and at most `selfmod.max_step` (10% of the range) away from the current value. The librarian runs an **offline paired replay** — no LLM judge, deterministic — of the logged window with both values. If the candidate beats the incumbent by `margin` (4%) and no guard measure got worse, the candidate is promoted as a `selfmod:<name>` version. For the next `watch_runs` (10) the measures are watched; a drop past `rollback_margin` (2%, below the promote margin by design) reverts the change. The owner can freeze the whole loop in one key.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> drift_detected: a signal drifts past review_threshold (10%)
  drift_detected --> proposed: selfmod_propose queued (budget 2/day)<br/>one tunable · one step ≤ max_step (10%)<br/>within TUNABLES
  proposed --> trialled: replay(name, base, candidate, window)
  trialled --> promoted: (P_c / P_b − 1) ≥ margin (4%) and guards ≥
  trialled --> dropped: no win · logged, no change
  promoted --> watching: new value runs · measures tracked watch_runs (10)
  watching --> rolled_back: drop ≥ rollback_margin (2%)<br/>(rollback < margin: hysteresis)
  watching --> settled: watch clean
  rolled_back --> [*]
  settled --> [*]
  dropped --> [*]
  proposed --> frozen: selfmod.enabled false (owner freeze)
  frozen --> proposed: owner unfreeze
```

Every outcome — win, loss, rollback, skip — gets a plain sentence written to the `librarian` stream, a `selfmod.explained` bus act, and a dated entry in `stacks/journals/librarian.md`. Invariant I21: every self-applied change is versioned and `revert` restores the exact prior value.

### 4.7 A voice: asleep, awake, waking

The voices are turn-based over a continuous mind (23, "Two clocks"). Between turns a voice is idle — not thinking, not listening to its own transcript — but its activation is still decaying in `mind.sqlite3`, and the streams are still filling. A voice is woken by one of four things: the owner speaking (always wins), an Initiative nudge, a plan handoff, or (Beta 3) a surprise large enough to cross threshold. When it wakes, a `UserPromptSubmit` hook assembles the turn's context from the mind, prepends "since your last turn", and sends the prompt.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> idle: no open turn · activation decays
  idle --> waking: owner speech (always wins)<br/>· surprise crosses threshold (Beta 3)<br/>· Initiative nudge · plan handoff
  waking --> in_turn: UserPromptSubmit hook runs<br/>· context assembled from mind<br/>· "since your last turn" prepended
  in_turn --> speaking: the model writes
  speaking --> acting: MCP tool call (recall, mind, remember, stack_*, propose, …)
  acting --> speaking
  speaking --> Stop_hook: turn head → voice's own stream
  Stop_hook --> idle: context carries over through the mind, not the transcript
  idle --> idle: continues to hear every stream
  note right of waking: F12 pause blocks nudges and acts; owner speech always passes
```

One consequence worth stating plainly: **the transcript is not the mind.** A Claude Code compaction, a session restart or a bus storm mid-turn do not lose state — on the next `SessionStart` the hook reseeds the voice from its own stream, its focus and its working set.

### 4.8 A plan and a handoff

A plan is a document; its steps are what move. From Luke's point of view a plan has five states, and each handoff is its own small lifecycle inside a step.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> draft: Luke writes plan_save(name, body)
  draft --> active: plan_handoff(name, step=1, to=lucy)<br/>on the bus
  state active {
    [*] --> step_open
    step_open --> step_waiting: handoff delivered to Lucy's pane
    step_waiting --> step_running: Lucy begins work in a turn
    step_running --> step_done: Lucy publishes plan.result(step, ok)
    step_running --> step_failed: plan.result(step, failed, reason)
    step_running --> step_blocked: Lucy proposes a Decision; plan paused
    step_blocked --> step_running: Decision approved
    step_blocked --> step_failed: Decision rejected or expired
    step_done --> step_open: next step
  }
  active --> done: every step done (or no further steps)
  active --> abandoned: owner archive<br/>or Luke writes a new plan superseding it
  done --> [*]
  abandoned --> [*]
```

Each step's state writes back into the plan's Markdown checklist and into its Mermaid diagram (leaf pane shows this live). The plan carries the reasons: a step marked blocked has the id of the Decision that is holding it; a failed step quotes `plan.result.reason`. The plan document and its history are the auditable record of who thought what, when; the transcript is not.

### 4.9 An episode

Episodes (`plane/journal.py`) group journal rows by key, or by closeness in time when keyless.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> open: first journal row with key K · or a keyless row
  open --> extended: more rows with the same key arrive<br/>(within episode_gap_seconds for keyless)
  extended --> extended: more rows
  extended --> closed: a reply marked end<br/>or the collector sweep finds it quiet
  open --> closed: single-row keyless episode past the gap
  closed --> digested: episode digest built by narrators<br/>embedded as an experience item
  digested --> candidate: enters the memory novelty path
  candidate --> [*]
```

An episode is also the scope of co-occurrence: nodes mentioned in the same episode strengthen their `co_occurs` edge regardless of time within the episode. That is why an episode has to **close** before its digest is written — the digest captures the full co-occurrence set.

### 4.10 A chain / shortcut

A **chain** is a declarative YAML sequence of tool steps (`llm/chains.py`). Chains run on the task runner through `tools.dispatch`, with no model call; conditions use the grammar operators (`kind_of`, `has`, `part_of`, `about`, `any`, `all`, `count`, `in`, `is`/`was`, parens, and/or, `not`, `like`, `similar`, `contains`, `matches`). Chains are the hard form of the owner's "a shortcut runs with no model call" goal.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> proposed: voice calls chain_propose(text, why)<br/>a ★ shortcut Decision opens
  proposed --> approved: owner approves
  proposed --> rejected: owner rejects
  approved --> document: stored as doc chain:NAME
  document --> running: chain_run(name, inputs)<br/>on the task runner, under the caller's role
  running --> done: every step done · may_act held on every guard
  running --> failed_guard: a step's guard did not satisfy may_act
  running --> waiting: a step above the role's grade became a Decision
  waiting --> running: approved
  waiting --> failed_expired: expired
  running --> failed: a step raised an error
  document --> withdrawn: owner withdraws the shortcut
  done --> [*]
  failed --> [*]
  failed_guard --> [*]
  failed_expired --> [*]
  rejected --> [*]
  withdrawn --> [*]
```

Crucially, `chains.act(step, Γ)` lets a tool step run **only when every guard statement may act** — the same `may_act` predicate that governs voice-driven actions. A chain cannot escape it by burying an action behind a conditional. A chain the owner approved last week that reaches a step whose guard is a hypothesis today will file a Decision and wait for the owner, not run blindly.

---

## 5. The mathematics

This section says what moves, and why it has the shape it does. Every parameter named here has a config key and a default (§9 lists them all); every parameter marked **Beta 3** is on `feature/p46`.

### 5.1 Embedding, similarity and spaces

Every piece of text the mind can match on is turned into a vector. The encoder on `main` is `all-MiniLM-L6-v2`, a 6-layer sentence transformer run on onnxruntime on the CPU inside the librarian. A text is cut to `knowledge.max_tokens` = 256 tokens, run through the model to get token states $h_1, \dots, h_T$ with attention mask $m_t \in \{0, 1\}$, and reduced to one 384-d sentence vector by mean pooling and L2-normalisation:

$$
e = \frac{\sum_{t=1}^{T} m_t\, h_t}{\sum_{t=1}^{T} m_t},
\qquad
\hat{e} = \frac{e}{\max(\lVert e \rVert,\ 10^{-12})}.
$$

Similarity is cosine, which is the dot product of the unit vectors: $\cos(x, y) = \hat{x} \cdot \hat{y}$. The `MIN_NORM` = $10^{-12}$ guard (`engine.py`) rejects rows with no direction before they ever reach the engine. A zero query returns no neighbours.

The mind uses **two spaces** (design 38, plan 35 K-a…K-f). The `fast` space is MiniLM on the CPU (384-d, 256 tokens) and is always on; the `long` space is nomic-embed-text through loopback ollama on the GPU (768-d, 1024 tokens) and stays off until a `model` Decision turns it on. **Cosines are never compared across spaces** — a 0.95 in MiniLM is not a 0.95 in nomic — so every predicate below (every threshold in the table) is evaluated inside one space, with that space's thresholds.

The thresholds, ordered, form a ladder of similarity. They are calibrated to MiniLM's cosine distribution on this corpus, not to any human-reported number.

| Threshold | Config | Default | Angle | Used by |
|---|---|---|---|---|
| merge | `memory.thresholds.fast.merge_similarity` | 0.85 | 31.8° | coalesce (§5.4) |
| join a cluster | `memory.thresholds.fast.join` | 0.80 | 36.9° | leader clustering (§5.3) |
| neighbour counts | `memory.thresholds.fast.novel_similarity` | 0.75 | 41.4° | novelty (§5.3) |
| novel vs centroid | `memory.thresholds.fast.novel` | 0.72 | 43.9° | novelty |
| fragment parts apart | `memory.thresholds.fast.fragment_split` | 0.6 | 53.1° | fragment (§5.4) |
| similar edge | `mind.thresholds.fast.similar` | 0.75 | 41.4° | kNN edges (§5.5) |
| semantic jump | `mind.thresholds.fast.jump_similar` | 0.70 | 45.6° | jumps (§5.5) |
| auto memory unique | `memory.auto.max_similar` | 0.5 | 60.0° | auto gate (§5.3) |
| gate "old" | `tasks.gate.similar` | 0.95 | 18.2° | novelty gate (§5.3) |

All thresholds self-tune within code ranges (`selfmod.TUNABLES`) except `memory.auto.*` and `tasks.gate.*`, which are owner-only.

### 5.2 Recall, the only way to find anything by meaning

`recall()` (`knowledge/recall.py`) is a hybrid retriever: a vector search for meaning, a BM25 search for keywords, their ranks fused by reciprocal rank fusion (Cormack, Clarke & Büttcher 2009), and the result tilted by recency and importance.

The procedure is seven steps:

1. **Embed** the query to get $\hat{q}$ (MiniLM warm session, about 4 ms).
2. **Vector list** $L_v$: top 50 by $\hat{q} \cdot \hat{x}$ over the matrix, masked by `kinds`, `since` and `archived = 0`. Exact `argpartition`, stable sort.
3. **Keyword list** $L_k$: FTS5 bm25 top 50, with at most `knowledge.query_terms` = 8 query terms, stop words dropped.
4. **Reciprocal rank fusion**, ranks starting at 1 and a document missing from a list contributing nothing from it:

$$
\operatorname{rrf}(d) = \sum_{L \in \{L_v, L_k\}} \frac{1}{k_{\text{rrf}} + \operatorname{rank}_L(d)},
\qquad
k_{\text{rrf}} = 60.
$$

5. **Boosts.** For soft items (experience):

$$
\text{final}(d) = \operatorname{rrf}(d) \;+\; w_r\, 2^{-\Delta t_d / h_{\text{kind}(d)}} \;+\; w_i\, I(d).
$$

For hard items (the baseline, true by source) and pinned items there is no recency term:

$$
\text{final}(d) = \operatorname{rrf}(d) + w_i\, I(d).
$$

The weights on `main` are $w_r = w_i = 0.01$ (`knowledge.w_recency`, `knowledge.w_importance`). Per-kind recency half-lives: `knowledge.half_life_days` default 30, episode 7, memory 60; `knowledge.half_life.file_summary` = 30. $I(d)$ is `chunks.importance`, default 0 today, so until an indexer sets it the importance term is zero.

6. Keep the top $k$. With `expand = 1`, follow `memory_links` one hop; a memory reached through a link scores `memory.link_discount` × the hit that led to it (default 0.5).
7. If `agent` is given, inject the hits into that voice's activation at `mind.recall_gain` = 0.5. With `rerank`, the top `knowledge.rerank.top` = 30 are reordered by a weighted mix of the fused score and the stored-vector cosine, $w$ = `knowledge.rerank.weight` = 0.5 — no re-embedding, so it costs microseconds.

If the librarian is quiet past `knowledge.recall_wait` = 0.3 s, the caller runs FTS5 alone, bounded by `knowledge.fallback_wait` = 0.2 s, and the hits come back with `why = "keywords"` and a notice.

**Scale.** RRF scores are small: being ranked first in both lists gives $2/61 \approx 0.0328$, first in one only $\approx 0.0164$. With the built $w_r = 0.01$, a brand-new item gains about 0.6 of one first place — enough to reorder near-neighbours, not enough to override agreement between both lists. The intent is: let the model decide meaning, let FTS decide exact flags, and let recency and importance break ties.

**Measured** (37 §3.1, M4 Pro): hybrid p50 is 5.8 ms at 10k chunks, 11.4 ms at 50k, 45.9 ms at 200k, 146 ms at 1M. The vector leg scales linearly in $n$; the FTS5 leg with common words is 13–16× slower at every size, and it is the one that sets the latency ceiling.

### 5.3 Three gates: novelty, auto, and the LLM gate

Three different "novelty" tests sit at the boundary between what the mind sees and what it keeps or spends on. They answer three different questions.

**(a) Memory novelty — should this be remembered?** For a soft experience item $x$, count neighbours in its kind family above the similarity threshold, and measure the distance to every memory cluster centroid:

$$
N(x) = \bigl|\{\, y \in \mathcal{S} : F(y) = F(x),\ \cos(x,y) \ge \theta_{\text{sim}} \,\}\bigr|,
\qquad
D(x) = \max_{c \in \mathcal{C}} \cos(x, c).
$$

$$
\operatorname{novel}(x) \iff N(x) < n_{\min} \;\wedge\; D(x) < \theta_{\text{novel}},
\qquad
n_{\min} = 3,\ \theta_{\text{novel}} = 0.72.
$$

If novel, queue `memory_propose` (budget 30/day). If not novel, reinforce the nearest memory. Because $\theta_{\text{novel}} = 0.72 < \theta_{\text{join}} = 0.80$, an item in the dead band $0.72 \le D(x) < 0.80$ strengthens what already exists rather than founding a new cluster at the edge — hysteresis.

**(b) Auto gate — should this bypass the Decision step?** The owner's Dec 14 ruling: a novel item that is small enough or unique enough is kept automatically.

$$
\operatorname{auto}(x) =
\begin{cases}
\text{small} & \lvert x \rvert \le 200\ (\texttt{memory.auto.max\_chars})\\
\text{unique} & \max\bigl(\max_m \cos(x,m),\ \max_{y \ne x,\ \text{soft}} \cos(x,y)\bigr) \le 0.5\ (\texttt{memory.auto.max\_similar})\\
\text{Decision path} & \text{otherwise}
\end{cases}
$$

A small item is stored as its masked text — no model call, no embedding needed. A unique long item is written by `memory_propose` and kept directly. Either way the result is a soft memory, source `auto`, never pinned, with statements that are hypotheses (never `may_act`). Decay, archive and `memory.max_rows` (100,000) are what bound growth; the owner can forget or pin from Control → Knowledge's "New automatic memories" row.

**(c) LLM gate — should this call the model at all?** For a gated background task, the input is masked, split into items (up to 32 evenly spaced), embedded fast (MiniLM, about 4 ms, asked of the librarian's `similar` request), and compared with the task's ring of recent inputs. An item is "old" if its best cosine to the ring is ≥ `tasks.gate.similar` = 0.95.

$$
\nu_t(x) = \frac{|\{i : \neg\operatorname{old}(x_i)\}|}{n},
\qquad
\operatorname{skip}_t(x) \iff H_t \ne \varnothing \wedge \bigl(\nu_t(x) = 0 \vee (n > 1 \wedge \nu_t(x) < 0.1)\bigr).
$$

A skipped call keeps the previous result, journals "unchanged", and writes `llm_calls` outcome `skipped: not novel` — measurable savings. The gate is **fail-open**: no librarian, keyword-only, or no answer within `tasks.gate.wait` = 1.0 s, the call runs. It applies only to background tasks, never to the voices or Lazy answering the owner. **Beta 2 T10a** adds surprise: an input outside the `norm:<job>` p10–p90 band, or with a changed identity field, passes anyway, with a cap of 10 consecutive skips and at least one real call per 24 h — so a false skip on a drifting source cannot last forever.

### 5.4 Memory dynamics: decay, reinforce, coalesce, fragment

A memory's **strength** is one number that decays toward zero and rises toward one. Decay is computed at read time, never on a timer, as $s_m(t) = s_m(t_0)\, 2^{-(t - t_0) / h_m}$, where $h_m$ is `memory.half_life_days` = 30 days for soft memories, `memory.explicit_half_life_days` = 180 days for explicit memories (ones the owner or a voice asked for by name), and $\infty$ for pinned and hard memories. With the built archive floor $\theta_{\text{arch}}$ = 0.05 and the built initial strength $s_0$ = 1.0, a soft memory lasts about 130 days unused before the dreamer archives it, and an explicit one about 778 days.

$$
\Delta t^{*} = h_m\, \log_2\!\frac{s_0}{\theta_{\text{arch}}}.
$$

**Reinforcement** happens whenever a non-novel item reinforces its nearest memory. The uses counter rises, the source is appended, the last-used time resets, and the strength rises by the saturating Hebbian rule:

$$
s \leftarrow s(t) + \alpha(1 - s(t)),
\qquad
\alpha = \texttt{memory.reinforce} = 0.2.
$$

After $n$ reinforcements with no intervening decay: $s_n = 1 - (1-\alpha)^n (1 - s_0)$, bounded by 1. This never runs away. **Beta 3** replaces this calendar half-life with the stability/retrievability (S/R) model from FSRS: stability grows with spaced use, retrievability drives recall's recency, and memories you keep coming back to become effectively permanent without the owner having to pin them. Invariants I8–I10 are re-proven in that path.

**Coalesce** merges a cluster of similar memories into one (dreaming step 1). The criterion is pairwise cosine at least `memory.merge_similarity` = 0.85 across at least `memory.merge_min` = 3 members, examined over at most `dream.group_max` = 50 members nearest the cluster's centroid:

$$
\text{uses}^{*} = \sum_{m \in X} \text{uses}_m,
\quad n^{\pm *} = \sum n^{\pm},
\quad \text{sources}^{*} = \textstyle\bigcup \text{sources},
\quad \text{maturity}^{*} = \max \text{maturity},
$$

$$
s_0^{*} = \max_{m \in X} s_m(t),
\qquad t_0^{*} = t.
$$

The task `memory_coalesce` only **proposes** the merged text; the owner approves it at a Decision; then `coalesce` applies it in one transaction (I15). Originals get status `superseded` with `supersedes` pointing to $m^{*}$. Pinned members stay active (I9). Geometry chooses what to merge; the model writes the text; the owner accepts it.

**Fragment** is the inverse (dreaming step 2). A memory whose sentences fall into two or more groups below `memory.fragment_split` = 0.6, and whose length is at least `memory.fragment_min_chars` = 400, is a candidate:

$$
\operatorname{split}(m) \iff |m| \ge 400 \wedge r \ge 2 \wedge \forall a \ne b:\ \cos(g_a, g_b) < 0.6 \wedge \neg\operatorname{pinned}(m).
$$

The task `memory_fragment` (budget 10/day) writes the parts $q_1, \dots, q_r$ as memories plus one `index` memory $\iota$ with `part_of` links; the original is archived with `supersedes`. The 0.25 gap between `merge_similarity` 0.85 and `fragment_split` 0.6 is wide, but to be safe `dream.py` records already-examined id-and-hash pairs and will not look at the same memory again until its text changes.

### 5.5 The state-of-mind graph: activation, decay, spreading

The mind graph is one physical graph with two activation fields over it — one for Lucy, one for Luke. Each voice's attention is the top 40 nodes by current activation (`mind.working_set` = 40).

**Edge weight** for the three Hebbian edge kinds (`co_occurs`, `similar`, `mentions`) is bounded in $[0, 1]$ and updated by the saturating rule:

$$
w \leftarrow w + \eta(1-w),
\qquad
\eta = \texttt{mind.eta} = 0.2.
$$

So after $n$ co-occurrences $w_n = 1 - (1-\eta)^n (1 - w_0)$. With $\eta = 0.2$, an edge is within 10% of saturation after 11 co-occurrences. The window within which two things count as co-occurring is `mind.window_seconds` = 120 s; at most `mind.cooccur_max` = 20 nodes are paired per window, so a window adds at most $\binom{20}{2} = 190$ edges.

**Edge decay** for soft kinds, computed lazily from last-seen time:

$$
w(t) = w\, 2^{-\Delta t / h_E},
\qquad
h_E = \texttt{mind.edge\_half\_life\_days} = 7\ \text{d}.
$$

An edge of weight 1 that is never seen again falls below `mind.prune_weight` = 0.1 after $7 \log_2 10 \approx 23$ days, and the next pass prunes it. Exact edges from the collector (`runs`, `listens_on`, `serves`, `contains`) do not decay — they close with `valid_to` when the collector sees the thing disappear.

**Activation** is a value in $[0, 1]$ per voice per node, stored with the time it was last stamped, and decayed lazily:

$$
a_v(i, t) = a_v(i, t_i)\, e^{-(t - t_i) / \tau},
\qquad
\tau = \texttt{mind.tau\_minutes} = 30\ \text{min}.
$$

So activation's half-life is $\tau \ln 2 \approx 20.8$ min — a memory that lit up half an hour ago is half as bright now. Injection uses the saturating form so repeated inputs cannot run away:

$$
a \leftarrow a + g(1 - a),
\qquad
g \in \{\texttt{mind.gain}=1,\ \texttt{mind.share\_gain}=0.3,\ \texttt{mind.recall\_gain}=0.5\}.
$$

The gain depends on who is asking: 1.0 for the voice's own inputs, 0.3 for nodes shared by the other voice through `mind.share`, 0.5 for recall hits returning to the voice that asked.

**Spreading** runs every `mind.tick_seconds` = 15 s and on any bus batch past `mind.tick_min_seconds` = 2 s since the last tick. For each hop $k \in \{1, 2\}$, from the frontier $F_{k-1}$ of newly injected (or newly pushed-to) nodes, over each node's top 20 open out-edges by current weight:

$$
\text{push}(i \to j) = F_{k-1}(i) \cdot \delta \cdot w_{ij}(t) \cdot \rho(i),
\qquad
F_k(j) = \max_i \text{push}(i \to j) \ \text{over pushes} \ge \theta_{\text{spread}},
$$

keeping the top 50 nodes of $F_k$. Built values: $\delta$ = `mind.spread_factor` = 0.5, $\theta_{\text{spread}}$ = `mind.spread_min` = 0.05, `mind.hops` = 2, `mind.neighbours` = 20. After spreading, activations whose decayed value falls below `mind.floor` = 0.01 are dropped.

**Hub damping** keeps a highly-connected node (`localhost`, `/`, a shared mount) from lighting up everything downstream. The built form is logarithmic, with a second factor above the degree cap:

$$
\rho(\deg) = \frac{1}{\log_2(2 + \deg)} \cdot
\begin{cases}
(D_{\text{cap}} / \deg)^{\beta_h} & \deg > D_{\text{cap}}\\
1 & \text{otherwise}
\end{cases},
\qquad
D_{\text{cap}} = 500,\ \beta_h = 1.0.
$$

Below the cap it is gentler than $1/\sqrt{\deg}$ (0.5 at degree 2, 0.15 at degree 100); above the cap the second factor takes over, so a hub at degree 100,000 gets $\rho \approx 3 \times 10^{-4}$. At the cap a node also stops gaining new soft links (old ones still strengthen and fade), and the open-edge count is read only up to the cap.

**Max, not sum.** Using the max of the pushes into a node (not the sum) makes a hop order-independent, and keeps $F_k \le F_{k-1} \cdot \delta$. So a push at hop 1 is at most 0.5, at hop 2 at most 0.25 — a two-hop neighbour can never outrank a direct input. The whole tick reads at most $|F_0| \le 50$ seeds times $2 \times 20 = 40$ edges each, so 2,000 edge reads per voice (I12).

**Semantic jumps** (plan 35 T4, built). For the top 3 active nodes (`mind.jump_nodes`), an on-the-fly engine kNN of $k \le 5$ (`mind.jump_k`) at cosine ≥ 0.70 (`mind.thresholds.fast.jump_similar`, below the 0.75 of `similar` edges) adds activation to nodes with no existing edge. A jump that the next turn actually uses becomes a `similar` edge through `ingest` (Hebbian), so the graph learns its shortcuts over time.

**Anticipation**. `anticipate(v)` spreads from the current inputs and from the last `mind.trajectory` = 3 working sets, and keeps the recall hits for the predicted nodes in a tier capped at `mind.anticipate` = 10. The hit rate is $|A \cap U| / |A|$, anticipated $A$ against used $U$ — a self-assessment signal the librarian watches.

Measured tick cost (37 §3.3): 44–60 ms p50 at 10k–100k nodes, two voices with 50 inputs each. Spreading is bounded by the frontier, not by $|V|$; the floor sweep scales with the number of active rows.

### 5.6 Hypotheses, caps and the anti-echo rule

The caps on hypotheses serve two purposes: they bound the memory of uncertain beliefs, and they make it uneconomical for a voice or the model to flood the mind with low-confidence guesses. The admission test is $c_h \ge c_{\min}$ = `thought.hypotheses.min_conf` = 0.2. The caps are $|H| \le 2000$ (`thought.hypotheses.max`) and $|H_v| \le 1000$ per voice (`thought.hypotheses.max_per_voice`).

Over the cap, retirement order is the product of confidence and decayed strength:

$$
\rho(h) = c_h \cdot s_h(t),
\qquad
\text{retire smallest first; ties oldest first.}
$$

The decayed strength for mind-edge hypotheses is the edge's weight (which decays with $h_E$ = 7 d for soft kinds); for other hypotheses it is the stored weight. Exempt from retirement: pinned items, and any hypothesis an open plan, chain or Decision refers to (`facts.held`). If the held set cannot be read, the cap fails closed and retires nothing.

The **anti-echo rule** is enforced by `grammar.confirm`. A hypothesis $h$ is confirmed by evidence $e$ only when they share the same four-tuple $\kappa = (\text{subj}, \text{rel}, \text{obj}, \text{not})$ and $e$ satisfies `may_act`:

$$
\operatorname{confirm}(h, e) \iff \operatorname{status}(h) = \text{hypothesis} \wedge \operatorname{may\_act}(e) \wedge \kappa(h) = \kappa(e).
$$

Since a voice's statement never satisfies `may_act` (voices are not trusted sources), **two voices agreeing confirms nothing**. The Bayesian picture: two voices reading the same working set and the same monologue are not conditionally independent given the truth $Z$; they share a common cause — the mind itself. Counting both as evidence is loopy belief propagation over correlated messages. LucyTop takes the conservative limit: voice evidence gets likelihood ratio 1.

### 5.7 `may_act`: the predicate that gates every action

Nothing on the machine moves without `may_act` on every guard statement. The predicate:

$$
\operatorname{may\_act}(\sigma) \iff \operatorname{formal}(\sigma) \wedge \operatorname{status}(\sigma) \in \{\text{fact}, \text{confirmed}\} \wedge \operatorname{src}(\sigma) \in A,
$$

$$
A = \{\text{collector}, \text{index}, \text{owner}\}.
$$

A chain step (plan 20 T12) or a Decision runs only when `may_act` holds for every statement in its guard set $\Gamma$ (I2). The semantic `about` operator — the only fuzzy one in the grammar, decided by the local embedder — is never allowed as the sole guard on a heavy step. This is the hard line between knowing and acting: the mind may entertain, propose, discuss and reflect on hypotheses all day long, but the hand that reaches toward the machine only moves on a trusted-source fact.

### 5.8 Self-tuning

For a tunable $\theta$ with code range $[lo, hi]$, a proposed value $\theta'$ is admissible if

$$
|\theta' - \theta| \le \texttt{selfmod.max\_step} \cdot (hi - lo),
\qquad
lo \le \theta' \le hi.
$$

The default `selfmod.max_step` = 0.10 (10% of the range), with a hard `MAX_STEP_CAP` = 0.5 enforced in code. Whole-number tunables (counts like `memory.repeat_uses`) move by exactly ±1 when `max_step × range` is below 1 (23, Dec 14).

The promotion rule compares a candidate $c$ against the incumbent $b$ on held-out probes:

$$
\text{promote}(c) \iff n_c \ge \texttt{trial\_min} \wedge T_c \ge \texttt{trial\_days} \wedge \frac{P_c - P_b}{P_b} \ge \texttt{margin} \wedge \forall g \in G:\ g_c \succeq g_b \wedge \text{cooldown} \wedge \text{weekly cap}.
$$

On `main`: `trial_min` = 6, `trial_days` = 3, `margin` = 0.04, `cooldown_days` = 2, `max_per_week` = 2.

**Rollback** during `watch_runs` = 10: a drop larger than `rollback_margin` = 0.02 reverts the change. Because $\text{rollback\_margin} < \text{margin}$, a promoted change that only held its gain cannot trigger its own rollback — the hysteresis that prevents flapping.

**Review** queues `selfmod_propose` when a measure drifts by more than `review_threshold` = 0.10 off its 7-day baseline.

**Pacing by class** (`selfmod.tune.*`, owner-only, outside `SCOPE`): fast tunables (gains, spread, `tau`, `eta`, focus) ≥ 3 days apart; threshold tunables (cosines, `link_discount`) ≥ 7 days; slow tunables (half-lives, stability, archive floor, gist) ≥ 28 days. At most `selfmod.tune.per_day` = 1 change per day across all classes.

### 5.9 Confidence calibration and the agreement rate

Beta 2 adds two signals directly motivated by 45b. **Confidence calibration** measures how well a voice's stated confidence (high / medium / low) matches the rate at which its answers later turn out right, bin by bin:

$$
\text{CalErr} = \max_{b \in \text{bins}} \bigl| \operatorname{mean}(c \mid c \in b) - \operatorname{confirmed\_rate}(b) \bigr|.
$$

Target: `CalErr ≤ 0.1`. The librarian reports it in plain words ("Lucy's 'high' was right 70% of the time this week"). Low confidence routes a question to recall, to the other voice, or to the owner.

**Agreement rate** is the fraction of answers where Lucy and Luke agree (or both agree with the owner). Above a threshold the librarian raises a hypothesis that consensus is being rubber-stamped. "Agreed" between voices must carry a reason and a counter-point; each voice states its view before reading the other's; agreement that changes a prior position must say what evidence changed it. This is the design's answer to inter-agent sycophancy (45b §3 gap 2).

### 5.10 Surprise and anticipation

**Surprise** — a reading outside its `norm:<job>` p10–p90 band, or with a changed identity field — is the mind's "something is different here" signal. It does two things in Beta 2 and Beta 3: it unblocks the LLM gate (so the gate cannot ignore a changed world), and it will weight attention injection (so routine collector noise does not flood the voices). The librarian also uses surprise to **prioritise ideas**: each idea the librarian posts records the surprise that prompted it.

**Anticipation hit rate** is the measure that drives the whole prediction machinery:

$$
\text{HitRate}(v) = \frac{|A_v \cap U_v|}{|A_v|},
\qquad \text{target} \ge 0.3,
$$

$A_v$ the anticipated tier for voice $v$, $U_v$ the items that the next turn actually used (`mark_used`).

### 5.11 Context assembly

Every voice turn is given a bounded context the librarian assembles from the mind, never from the transcript. The total is capped at `mind.context_bytes` = 6 KiB (about 1,500 tokens at 4 B/token). Five sections share the budget, by configured percentage, with unused space flowing down to the next section in priority order:

| Section | Config % | Effective % | What is in it |
|---|---|---|---|
| Pending | 10 | 9.1 | open handoffs + at most one pending memory ask |
| Focus · ⟨task⟩ | 30 | 27.3 | tail of the open task's focus (own entries in full), `mind.focus_tail` = 15 |
| Working memory | 40 | 36.4 | top `mind.working_set` = 40 nodes with pointers |
| Stream · ⟨voice⟩ | 20 | 18.2 | the voice's own stream tail, `mind.monologue_tail` = 12 lines; one line from the other voice's open focus |
| Anticipated | 10 | 9.1 | the anticipated tier, `mind.anticipate` = 10 |

The deadline is `knowledge.hook_wait` = 1.0 s; past it, the hook prints "working memory unavailable — librarian not running" and the prompt still goes through. Everything is fenced as quoted data, control characters stripped, masked, and capped per entry.

A section identical to the one sent last turn is sent as its heading plus one "unchanged" line (37 R7, built) — otherwise the transcript accumulates about 1.5k tokens of context a turn, which rots the cache and can be mistaken for current.

**Beta 2** turns the context into the voice's **attention**: a focus card (Goal / Now / Next / Open questions), the tails of all three streams labelled by speaker, and a "since your last turn" block with elapsed time, what was heard, and the age of each fact. Facts older than their job's norm must be re-checked live before the voice acts on them (23, Dec 14).

### 5.12 The grammar of thought

Every thought in LucyTop is a **statement** with two faces: a **narrative face** — a plain sentence, always present, embedded and read by the model — and a **formal face** — role-tagged terms, optional and partial, that code can test exactly (`knowledge/grammar.py`). Plain language is always valid; `formal(σ)` holds iff `σ` carries at least a relation.

A statement is a set of role-term pairs, as in a case-marked language:

$$
\sigma = (\text{text},\ \varphi),\qquad \varphi : R \rightharpoonup T,
$$

$$
R = \{\text{rel}, \text{subj}, \text{obj}, \text{of}, \text{for}, \text{from}, \text{in}, \text{when}, \text{tense}, \text{not}, \text{conf}, \text{status}\}.
$$

| Role | Case (Fillmore) | Meaning |
|---|---|---|
| `subj` | nominative / agent | who or what the statement is about, or who acts |
| `obj` | accusative | what is acted on or related to |
| `of` | genitive | possession: whose |
| `for` | dative / benefactive | on whose behalf |
| `from` | ablative / instrument | evidence and means (collector reading, index, tool, owner) |
| `in` | locative | host, path, project, container, network, app, perspective |
| `when` | time | when (also carries tense: `was`, `is`, `will`) |
| `not` | negation | — |
| `conf` | — | confidence 0..1 |
| `status` | — | fact · hypothesis · confirmed · contradicted · retired |

**Order does not matter.** $\varphi$ is a set, so merging two compatible statements about one subject is a union $\varphi_1 \cup \varphi_2$, defined when they agree on shared roles; splitting one is taking restrictions. Pattern matching uses $p: R \rightharpoonup \mathcal{P}(T)$ with lists meaning "any of":

$$
\operatorname{match}(\sigma, p) \iff \forall r \in \operatorname{dom}(p):\ \varphi(r) \in p(r),
$$

under case-folded comparison.

**The core relations** (`grammar.py` `CORE`): `is_a`, `has`, `part_of`, `same_as`, `about`, `supports`, `contradicts`, `derived_from`, `follows`, `runs`, `listens_on`, `serves`, `contains`. Everything else is an **open verb**: kept as is, with its meaning supplied by recall and the model. Chains rely only on core relations, plus `same_as` mappings the owner approved.

**Clauses** link statements: $\sigma_1 \xrightarrow{c} \sigma_2$ with $c \in \{\text{because, if, so\_that, although, after, before}\}$. A statement with clauses is a small DAG over statements. Example in compact notation:

```
nginx failed {because: port 443 is_a in_use}
restart nginx {after: stop apache}
```

**Compact notation** is `subject relation object {role: value}`, one line, few tokens, readable without a key. It is what the stream of consciousness and the Mind window print.

**Caps**: `MAX_TERM` 200, `MAX_TEXT` 1000, `MAX_ROLES` 16, `MAX_FIELDS` 40, `MAX_RECORDS` 1000, `MAX_STATEMENTS` 1000, `MAX_DEPTH` 8 (code `grammar.py`).

### 5.13 Identity keys and contradiction by recency

The collector matches readings by **identity keys**, not by position. A row has a key made from the natural identifier of the thing it describes:

| Thing | Key |
|---|---|
| Process | argv[0] with pid |
| Port | port with protocol |
| Container | name |
| File | path |
| Setting | key |
| App | bundle id |
| Service | label |
| Interface | name |
| Volume | mount point |

A label that repeats in one reading is keyed `label · value`. A reading that is missing a row's key is the thing disappearing: the collector sets `valid_to` on the corresponding statements and node, and never deletes them (I8). `same_as` statements let aliases exist as hypotheses from the model, and as facts from structure (the container `db` `runs` postgres; port 5432 `serves` postgres). A term that cannot be resolved stays a plain word in the narrative face; a chain step acts only on resolved ids.

**Contradiction by recency** (`grammar.py`). Two `fact` statements $\sigma_1, \sigma_2$ conflict when they share the key $(\text{subj}, \text{rel}, \text{in})$ and either their `not` differs with the same `obj`, or `rel` is in `thought.functional` (one value at a time) and their `obj` differ. When the newer one arrives ($t_2 > t_1$):

$$
\text{valid\_to}(\sigma_1) \leftarrow t_2,\qquad \text{status}(\sigma_1) \leftarrow \text{contradicted}.
$$

$\sigma_1$ is kept; the **latest reading wins**. The default `thought.functional` is empty so only negation conflicts — functional relations are declared only where the owner wants them (for example, a setting key that `has` one value). There is no separate belief-revision machinery: collector facts carry their reading time, soft statements fade with decay, and `valid_to` is otherwise set only when the collector sees a thing disappear.

### 5.14 Transitive closure: kind_of and part_of

The chain grammar (plan 20 Task 12) has two transitive operators that walk the taxonomy and the part-of tree, bounded in code. Let $E_{\text{act}}$ be the statements that may act (§5.7). Then:

$$
\operatorname{kind\_of}(x, y) \iff \exists\, x = v_0, v_1, \dots, v_k = y,\ 1 \le k \le H,\ \forall i:\ (v_i, v_{i+1}) \in E_{\text{act}}^{\text{is\_a}} \cup E_{\text{approved}}^{\text{same\_as}}.
$$

The same holds for `part_of` over its own edges, with $H$ = `knowledge.facts.hops` = 6 in both cases. The walk is bounded BFS with a visited set (`knowledge.facts.visited` = 2000 terms max per closure), so cycles are harmless. `same_as` is treated as symmetric. Cost is $O(\sum_{i \le H} b^i)$ for branching factor $b$; taxonomies are thin ($b$ usually 1–3), so this is microseconds.

**`has`** is not transitive. Possession paths (`${c}'s port`) follow `has` and `of` one step at a time — the model's "X has Y has Z" is a surface regularity, not a rule.

**`about`** is the only fuzzy operator, decided by the local embedder. It may appear in a condition but **never as the sole guard on a heavy step** (a hard line in `chains.act`). Quantifiers (`any`, `all`, `count`) run in code, never in the model.

### 5.15 Theory of other minds: owner-model and other-voice-model (Beta 2)

The research check in 45b identified a gap: LLM theory-of-mind is brittle (Ullman 2023; Shapira et al. 2023 report 18.8% on the transparent-access variant), so a voice's implicit model of the owner or the other voice cannot be trusted. The design's answer is to **write the model down** — as hypotheses, in Stacks, owner-correctable.

Each voice carries a small, owner-visible page:

- **people/owner.md** — the owner's stated goals, preferences, what they already know or were told, open questions and their last ruling. Each item has a source and a date. Only the owner may edit the body; a voice may append a dated note under `## Notes from <voice>` (never rewriting a body it cannot see when `cloud` is off). The body ships with `cloud: allowed` off; a per-page opt-in lets a cloud voice see it.
- **people/lucy.md** / **people/luke.md** — each voice's model of the other: what Luke thinks Lucy is doing and believes; what Lucy thinks Luke's plan is. These are hypotheses only, never `may_act`, shown in the Mind window.

**Mismatches are librarian material.** When Lucy's `plan.result` says a step failed and Luke's model of Lucy's state still assumes it is done, the librarian raises a hypothesis about the mismatch ("Luke assumes step 3 is done; Lucy's stream says it failed"). The owner can confirm the correction (`confirm` on the detail card), mark it wrong, or ignore its kind (adds the kind to `mind.attenuate.<voice>`, never deletes anything). Attenuation is config, not code.

The design does not claim theory of mind as a capability. It claims: the voices keep an explicit, owner-correctable model of the owner's stated goals, and of each other's likely state. That is auditable and inspectable in a way an LLM's implicit model is not.

### 5.16 Living pages: reconsolidation when recalled and contradicted

Stacks pages are not write-once records. The voices and the librarian revise them in place by cross-referencing related pages, memories, attention and trusted facts, so each page stays one cohesive, self-consistent concept (23, Dec 14 "pages are dynamic"). The mechanism rides the dreaming tidy step; it is not a new process.

A page is a candidate for revision only when **it is recalled and either contradicted or outdated** (45 §5 #5, folded into Beta 2 as a stricter guard). A small mismatch is edited in place; a big mismatch becomes a new section or page. Established pages (ones marked `fixed: true` by the owner, or whose statements are the owner's) are never touched; they can only be the target of a `propose()` draft the owner approves.

Who may revise directly: non-owner pages, versioned by git, journaled, shown on the bus with the diff, revertable in one key. Owner-authored pages, `instructions/`, and `people/` bodies only ever receive proposals. A change that would shrink a page's body by more than `stacks.cohere.max_shrink` = 0.5 goes to the owner as a draft, not a direct edit. Removed text stays in the page's git history: pruned, never lost.

**Fixed truths**. A whole page can be marked `fixed: true` in front matter; a block inside a page can be wrapped in a ```fixed``` fence. The librarian's coherence revisions never touch fixed text and must conform to it. The owner's fixed statements are hard truths — they may act, like the owner's other statements. In the mind, they are hard and do not decay, like pinned memories. If a trusted collector fact contradicts a fixed truth, nothing changes automatically; it comes to the owner as a Decision.

The seed book `books/how-our-mind-works.md` (plus pages as needed), author owner, is seeded from `config/data/stacks/seed/` on first start (or when missing). It describes the model the owner set — attention, focus, consciousness, the stream, the bus, Stacks → mind → memory, who reads and writes what, the bicameral roles, the safety lines. Seed memories (a few short pinned memories with source `owner`, each linking to a book page: "my focus is guided by my stream; my acts are on the bus") are seeded from config. Further memories form through the normal gist path as the book is used.

### 5.17 Hypothesis testing

The hypothesis tester (`knowledge/hypotest.py`, plan 35 T8) is one of the dreaming steps. Each cycle it checks up to `mind.hypotest_batch` = 20 open hypotheses against **trusted** evidence only — collector history and `changes`, indexed facts, owner statements. The test reads; it never acts on the machine.

Three outcomes per hypothesis:
- **Confirmed.** A statement whose key $\kappa(e) = (\text{subj}, \text{rel}, \text{obj}, \text{not})$ matches $\kappa(h)$ and whose `from` is a trusted source. Status moves to `confirmed`; `src(h)` takes `src(e)`; the statement may now act.
- **Contradicted.** A trusted fact disagrees. Status moves to `contradicted`; `valid_to` is set to the new fact's time; both are kept.
- **No evidence either way.** The hypothesis stays, and the retirement cap still governs it.

A check that **would** act on the machine to be decisive — probing a port, running a command — never runs in the tester; it becomes a Decision. This is the engineering version of 45b §4: "LucyTop does not claim it can test any hypothesis by itself."

---

## 6. The workflows

The diagrams in this section follow the mind through the moments where it does its work: ingesting an event, holding a conversation, taking a turn, forming an idea, dreaming, tuning itself, filing a page, and stopping.

### 6.1 A collector event becomes a readable bus line

The collector publishes raw events every time it writes a change — "process X started", "port Y opened", "disk Z now 92%". Raw events are useful for debugging but noisy for a human reader, so the librarian's **digest** (`knowledge/digest.py`) sits on the bus, coalesces events over a short window, and publishes one plain sentence per window for the Bus chat. The owner sees "Collector: postgres restarted on host local", not a flood of JSON.

```mermaid
sequenceDiagram
  participant COL as Collector
  participant STORE as state.sqlite3
  participant BUS as Event bus
  participant DIG as Librarian · digest
  participant CHAT as Bus chat (F10)
  COL->>STORE: write reading, history, changes
  COL->>BUS: publish topic (collector.*, changes.*)
  BUS-->>DIG: subscription within bus.summary.topics
  Note over DIG: coalesce over bus.summary.window_seconds
  DIG->>STORE: read the `changes` rows named by the events
  DIG->>DIG: render one readable line per window<br/>from narratives.yaml digest.* (rule-based, no model)
  DIG->>BUS: publish librarian.summary.TOPIC
  BUS-->>CHAT: Bus pane renders · speaker = Collector
```

Raw collector events never show in the Bus chat (`bus.chat_hidden`), only in the raw view (`T`, or `--bus tail`). Optionally the task `collector_digest` can publish a novelty-gated model summary (`librarian.summary.model`); it is off by default.

### 6.2 An owner line in the group chat, consensus, and work

The owner types "clean up disk" into "Say to everyone ›". The line becomes an owner-stream event, heard by Lucy, Luke and the librarian at the same moment. Each voice states its view first (anti-sycophancy); then they discuss up to `chat.rounds` = 2 further exchanges; then they reach agreement with a reason and a counter-point, or they stop and leave both views for the owner to choose. If they agree and the plan is not addressed to Lucy directly, Luke plans and hands off to Lucy over the bus. If a step needs an action the owner has not already approved, Lucy proposes it; the owner approves it in Control; Lucy carries it out.

```mermaid
sequenceDiagram
  participant O as Owner
  participant MW as Mind window · Say to everyone ›
  participant OS as stream.owner
  participant BUS as Bus
  participant L as Lucy
  participant K as Luke
  participant LB as Librarian
  O->>MW: types "clean up disk"
  MW->>OS: owner stream line
  OS-->>BUS: stream.owner event
  BUS-->>L: heard
  BUS-->>K: heard
  BUS-->>LB: heard
  Note over L,K: each states its view first (anti-sycophancy)
  L->>OS: "I'll scan /var/log"
  K->>OS: "Plan: measure first, then act"
  Note over L,K: discussion up to chat.rounds (2)
  K->>OS: "agreed: measure, then act — because: avoid deleting a live log"
  L->>OS: "agreed"
  K->>K: plan_save; plan_handoff(step 1, to lucy)
  K-->>BUS: plan.handoff
  BUS-->>L: handoff
  L->>L: carries out step 1 under her grades
  L-->>BUS: plan.result (step 1, ok)
  BUS-->>K: result
  L->>L: step 2 needs rm · propose() → Decision
  L-->>BUS: Decision opened
  BUS-->>O: ⚖ n rises
  O->>L: approves (⚠ y/n · args hash)
  L->>L: dispatch
  L-->>BUS: done
```

A line addressed with `@lucy`, `@luke` or `@librarian` goes to one voice only. "approve #12" or "reject #12" typed by the owner is parsed locally with no model; it is an owner door, `by="owner-chat"`, and the `⚠` card repeats the id, kind, title, risk and `h:` tag. Luke still plans independently as today — his planning does not require a chat.

### 6.3 A voice's turn

A voice does not keep its state in its transcript. Its continuity across turns lives in the mind: its working set, its focus, the three streams, its pending items, its anticipated tier. The `UserPromptSubmit` hook at the start of every turn asks the librarian for the context within 1.0 s, fences it as data, and appends it below the owner's prompt.

```mermaid
sequenceDiagram
  participant O as Owner
  participant V as Lucy or Luke
  participant H as UserPromptSubmit hook
  participant LIB as Librarian (recall.sock)
  participant BUS as Bus
  participant M as Mind loop
  O->>V: types a prompt (or an Initiative nudge arrives)
  V->>H: hook runs before the prompt is sent
  H->>LIB: context(voice) within knowledge.hook_wait (1.0 s)
  alt librarian answers
    LIB-->>H: working memory (top 40, mind.render)<br/>focus tail (15)<br/>three streams (labelled by speaker)<br/>pending (≤ 1 ask + handoffs)<br/>anticipated tier<br/>"since your last turn"
    H-->>V: fenced as data · ≤ 6 KiB
  else librarian down or slow
    H-->>V: "working memory unavailable — librarian not running"
  end
  H->>BUS: journal row (after printing)
  V->>V: thinks, may call recall / mind / facts / note / remember / stack_* / propose
  loop each MCP tool call
    V->>BUS: bus event · speaker = Lucy or Luke
    V->>M: inject hits, write stream lines, write memories, …
  end
  V->>BUS: Stop hook · head of the turn → stream.VOICE
  BUS-->>M: the mind ingests the Stop line
```

Everything that happens inside the turn is a bus event attributed to the voice. By the time the Stop hook writes the head of the turn into `stream.<voice>`, the mind already has the ingredients for next turn: new activation from every recall hit, new Hebbian weight on every edge the turn traversed, new focus entries for whichever task the voice was working on.

### 6.4 The librarian's ideas on the fly

The librarian is always listening. Its mind loop ingests every bus event, injects nodes, and ticks the graph. On the way through, every reading is compared against the per-job norm: mean, p10, p90 over the last seven days. A reading far outside its p10–p90, or one with a changed identity field, is **surprise**. Surprise makes the librarian build one short idea from the current working subgraph — a bridge with no model when it can, a gated `mind_reflect` task when the ideas queue is long enough — and posts it to its own stream as a "💡" line.

```mermaid
sequenceDiagram
  participant BUS as Bus
  participant MIND as Mind loop
  participant NORMS as norms.py
  participant LIB as Librarian ideas
  participant ST as stream.librarian
  BUS-->>MIND: collector change · voice act · owner line
  MIND->>MIND: inject · tick · update W_v
  MIND->>NORMS: reading x_j against norm:JOB (mean, p10, p90)
  alt surprise
    NORMS-->>LIB: unexpected(label, p10/p90, Δ)
    LIB->>LIB: build one idea from the working subgraph<br/>(bridges with no model, or mind_reflect task gated)
    LIB->>ST: 💡 IDEA (because: SURPRISE)
    LIB-->>BUS: stream.librarian event
  else quiet
    LIB->>LIB: no idea generated
  end
```

The idea is a hypothesis. Lucy and Luke hear it (everyone hears every stream) and may use it. They can never act on it by themselves. The owner can confirm it, mark it wrong, or ignore its kind from the Mind window — each is an owner door that writes an owner statement through the existing hypotest path.

### 6.5 Dreaming: each step

The librarian dreams when the owner and the machine are both idle. "Idle" means four conditions hold at once: no owner input in any LucyTop pane for `dream.idle_minutes` = 5 minutes, system CPU under 30%, on AC power (laptop), and not paused by F12. Dreaming runs one step at a time in a priority order (`dream.STEPS`), each step bounded at `dream.step_seconds` = 3 seconds or one queued task, each step checked between for interruption every 500 ms.

```mermaid
flowchart TB
  W["Awake · real-time work:<br/>embed · novelty · ingest · reinforce"] --> I{"idle?<br/>no owner input 5 min,<br/>CPU < 30%, on AC,<br/>not paused (F12)"}
  I -- no --> W
  I -- yes --> Q["Take the next step, in dream.STEPS order"]
  Q --> S1["1 · coalesce one cluster<br/>pairwise cos ≥ 0.85, ≥ 3 members"]
  Q --> S2["2 · fragment one memory<br/>≥ 400 chars, parts < 0.6"]
  Q --> S3["3 · labels · mind_label ≤ 10/d"]
  Q --> S4["4 · reflect · mind_reflect ≤ 20/d<br/>novelty-gated"]
  Q --> S5["5 · norms: rebuild norm:JOB<br/>window_days = 7"]
  Q --> S6["6 · test_hypotheses · read-only checks"]
  Q --> S7["7 · selfmod_review · compare measures"]
  Q --> S8["8 · recompute centroids"]
  Q --> S9["9 · archive decayed memories"]
  Q --> S10["10 · retire over the cap"]
  Q --> S11["11 · catch-up indexing"]
  Q --> S12["12 · re-summarise changed files"]
  Q --> S13["Beta 2 (p42 T9): stacks_index · stacks_link ·<br/>stacks_gist · stacks_refresh"]
  S1 & S2 & S3 & S4 & S5 & S6 & S7 & S8 & S9 & S10 & S11 & S12 & S13 --> B{"budget left?<br/>≤ 20 calls/h<br/>and per-task daily"}
  B -- no --> Wait["skip model steps until budget resets"]
  B -- yes --> P["publish dream.step"]
  P --> C{"owner input · voice turn · CPU over?<br/>(checked every 500 ms)"}
  C -- yes --> R["stop between steps · roll back a half-done step"] --> W
  C -- no --> Q
```

Each step's wake latency is bounded by $L_{\text{wake}} \le \Delta_w + C_{\text{abandon}}$ with $\Delta_w$ = `dream.wake_ms` = 500 ms. No step holds a lock the awake path needs. Overnight idleness lets the queue drain further; nothing is scheduled for night.

### 6.6 Self-tuning one parameter end to end

The librarian watches its own signals on a 7-day window. When one drifts past 10%, it queues `selfmod_propose` (budget 2/day) and asks the Meta Prompter method for one small step — one parameter inside one code range, at most 10% of the range from where it sits. It replays the logged window with both values offline; nothing live changes during the trial. If the candidate wins by at least 4% on the probes and no guard measure got worse, the librarian promotes the new value as a `selfmod:<name>` version, writes a plain-sentence explanation in its own stream, posts a `selfmod.explained` act on the bus, and appends a dated entry in `stacks/journals/librarian.md`. Then it watches for ten runs; a drop of more than 2% reverts the change.

```mermaid
sequenceDiagram
  participant S as signals.py
  participant REV as selfmod_review step
  participant PR as selfmod_propose (memory_judge)
  participant TR as trial.replay
  participant SM as selfmod.apply
  participant VER as versions
  participant STR as stream.librarian
  participant J as journals/librarian.md
  participant W as watch
  S->>REV: 7-day window · signal_i drifts > 10%
  REV->>PR: queue proposal (budget 2/day)
  PR-->>REV: "move mind.spread_factor 0.5 → 0.55 (∈ [0.2, 0.8])"
  REV->>TR: replay(logged window, base, candidate)
  TR-->>REV: P_c / P_b − 1 = 0.06 · guards ≥
  REV->>SM: promote(name, 0.55)
  SM->>VER: new row (kind selfmod:mind.spread_factor, body {was, is, evidence})
  SM->>STR: "I moved mind.spread_factor from 0.5 to 0.55 because<br/>anticipation hits rose 6%; watching for 10 runs"
  SM->>J: dated entry (author librarian)
  SM-->>W: start watch_runs = 10
  Note over W: monitor the signal for rollback_margin
  alt no drop
    W-->>STR: "mind.spread_factor stayed; signal held"
  else drop ≥ 2%
    W->>SM: rollback
    SM->>VER: new row (revert)
    SM->>STR: "rolled back · signal fell 3% in the watch"
    SM->>J: dated entry
  end
```

### 6.7 A Stacks page written, indexed, recalled, and distilled to a memory

Stacks is where things the voices want to keep for later actually live. The flow from a page to a memory has four beats: a voice writes the page; the librarian re-indexes the Stacks folder after a short debounce; the page becomes a node in the mind graph and a doc in the library; whenever the page enters a voice's attention it counts toward a use; and after enough distinct episodes within a window, dreaming distils a short gist memory linked back to the page.

```mermaid
sequenceDiagram
  participant V as Lucy or Luke (initiative turn)
  participant ST as stacks.py write()
  participant G as stackgit.commit()
  participant IDX as stacks indexer (T4)
  participant REC as recall
  participant MIND as mind graph
  participant DR as dreaming (stacks_gist T9)
  participant MEM as memory path
  V->>ST: stack_write(kind, slug, body, meta)
  ST->>ST: mask body + front matter · check caps · check log_like
  ST->>G: commit (author lucy)
  G-->>ST: sha
  ST-->>BUS: stack.write event
  Note over IDX: librarian sweeps on folder mtime plus<br/>stacks.index_coalesce_ms (2000 ms) after bus events
  IDX->>REC: new chunks + vectors (fast space; long only if on)
  IDX->>MIND: page node + mention edges (people, project, body)
  loop each turn
    V-->>REC: recall + attention
    MIND->>MIND: page enters W_v (attention)
    Note over MIND: per-page usage record increments
  end
  Note over DR: after stacks.gist.min_episodes (3)<br/>distinct episodes within window_days (14)
  DR->>MEM: memory_propose (short gist, linked to page)
  MEM->>MEM: auto gate OR memory Decision → active memory
```

Two things worth noticing. First, "use" is counted when the page **entered attention** (its node was in a voice's assembled context) — not merely when it matched a recall query. The owner's own words: "things that are continually in use from the stacks will end up in memory eventually". Second, the gist does not jump the queue: it goes through the usual memory path, and either the auto gate admits it (if small or unique) or it becomes a `memory` Decision for the owner.

### 6.8 F12 pause

`F12` is a tmux root key: it works in any pane on any window, through no curses view and no model. One toggle writes `meta pause = {at, by}` to the store; every dispatcher that cares reads it before starting anything.

```mermaid
sequenceDiagram
  participant O as Owner
  participant K as tmux root key F12
  participant P as plane/pause.py
  participant MG as Status line + marks
  participant T as Task runner
  participant I as Initiative
  participant D as Dreaming
  participant H as Handoff queue
  O->>K: F12
  K->>P: plane/pause.toggle()
  P->>P: meta pause = {at, by=owner}
  P-->>MG: ⏸ PAUSED (both windows)
  par parallel
    T-->>T: cancel in-flight call (cancelled: paused)
    T-->>T: start no new task
  and
    I-->>I: Nudger stops; a nudge in flight is discarded
  and
    D-->>D: finish or roll back the step in hand; between steps wait
  and
    H-->>H: Luke's handoffs queued, not typed
  end
  Note over P: Lazy, the owner's Lucy turn, and the collector keep running
  O->>K: F12 again
  K->>P: resume
  P-->>MG: ⏸ removed
```

The soak contract (`tests/plane/test_soak.py`, serial) is that every background AI action stops within two seconds of F12. The collector keeps running (it is read-only), as does anything the owner is typing in Lazy or in the Mind window.

### 6.9 Lazy answers a line

A line typed into Lazy goes through local routing before any model is called. The outcome depends on what the line looks like.

```mermaid
sequenceDiagram
  participant O as Owner (zsh)
  participant R as lazy_route.decide
  participant SH as native zsh
  participant CH as allowlisted checks
  participant GW as LLM gateway (lazy_classify / lazy_answer)
  participant J as journal
  participant M as mind
  O->>R: line
  alt obvious command on this host
    R-->>SH: exit 10 · run natively
    SH-->>O: output
    R->>J: record request + reply head
  else allowlisted read-only check
    R->>CH: gather context (ps · ss · lsof · launchctl print · …)
    CH-->>R: masked output
    R->>GW: lazy_answer with recall + memories + core
    GW-->>R: PLAN → CHECK → FINDING → NOTE / COMMAND / ASK
    alt NOTE
      R-->>O: answer printed
    else COMMAND
      R-->>O: draft typed into the prompt · owner Enter runs it
    else ASK
      R-->>O: question · Reply mode (exit 12)
    end
    R->>J: record request + model calls + reply
  else obvious question
    R->>GW: lazy_classify (one word) · then lazy_answer
    GW-->>R: same stages as above
    R->>J: record everything
  end
  J->>M: embed experience items on librarian's next pass
```

The hard line: **the model never executes anything**. A drafted COMMAND is typed into the prompt, and only the owner's Enter runs it (23, "Commands from background tasks"). The classifier is `lazy_classify` with `notools` by construction; the answer path is `lazy_answer` with its own recipe (recall top 5, memories, core).

### 6.10 First-run initialization

The first time a librarian runs with an empty `knowledge.sqlite3`, it runs the `init` recipes (`knowledge/init.py`, plan 35 T14; recipes in `config/data/init/*.yaml`, format `config/data/schemas/init.yaml`). A recipe is a chain of catalog tool steps that builds the machine baseline: the manuals, apps, settings, filemap, usage scoring, LucyTop's own docs, and (on feature/p42) the Stacks folder.

```mermaid
flowchart LR
  A["First start · store meta init.done absent"] --> Q{"consent: MiniLM download"}
  Q -- yes --> D["Download MiniLM onnx + tokenizer<br/>pinned sha256, HTTPS, into the data folder's models/"]
  Q -- no --> K["Keyword-only · note shown in Librarian row"]
  D --> R["Run init.first_start recipe (default: all)"]
  K --> R
  R --> S1["manuals indexer: man, mandoc, Homebrew"]
  R --> S2["apps indexer: /Applications, ~/Applications"]
  R --> S3["settings indexer: Preferences, dotfiles (masked)"]
  R --> S4["filemap: metadata walk of knowledge.roots"]
  R --> S5["usage: Spotlight use counts, journal, shell, git"]
  R --> S6["file summaries: U(f) ≥ summary_threshold (3.0)"]
  R --> S7["lucytop docs: runbook, prompts, design docs"]
  R --> S8["stacks indexer: pages and media cards"]
  S1 & S2 & S3 & S4 & S5 & S6 & S7 & S8 --> Store["knowledge.sqlite3 + vector snapshot"]
  Store --> Done["store meta init.done = true"]
  Done --> Normal["Normal awake upkeep · sweep every 24 h"]
```

The recipe is **resumable** (`init.cursor`), **F12-respecting**, and **idle-paced** for the heavy parts. Progress is shown in the Librarian row and in the thought stream. Everything is read through the guard; the never-read list in code refuses keychains, `.ssh`, `.gnupg`, `.env*`, PEM files, password stores, browser profiles, Mail and `~/Library/Containers`. The MiniLM download is pinned by `knowledge.models.minilm.sha256`; an empty pin is refused before asking.

### 6.11 A hypothesis tested → confirmed or contradicted

During dreaming, the hypothesis tester works through a small batch per cycle.

```mermaid
sequenceDiagram
  participant D as Dreamer (hypotest step)
  participant HT as hypotest.py
  participant S as state.sqlite3 (facts, changes, history)
  participant G as grammar.confirm · grammar.contradict
  participant M as mind
  participant STR as stream.librarian
  D->>HT: pick up to mind.hypotest_batch (20) hypotheses
  loop each h
    HT->>S: read matching trusted facts and recent changes<br/>(bounded by mind.hypotest_scan 2000 rows)
    alt matching trusted evidence e
      HT->>G: confirm(h, e)
      G->>M: status(h) = confirmed · src(h) = src(e)
      HT->>STR: confirmed · key κ(h) matched by evidence e
    else newer trusted fact f that conflicts
      HT->>G: contradict(h, f)
      G->>M: status(h) = contradicted · valid_to = at(f) · kept
      HT->>STR: contradicted · key κ(h) by a newer trusted fact
    else no evidence either way
      HT-->>D: skip · hypothesis stays
    end
  end
  Note over HT: a check that would act on the machine to be decisive<br/>never runs here — it becomes a Decision
```

This step is where a hypothesis a voice wrote earlier ("I think postgres is leaking WAL") either becomes a fact the next chain or plan can act on, or gets a `valid_to` and a `contradicted` status that the owner can see in context.

### 6.12 The novelty gate skipping a log summary

The novelty gate is the mind's cheapest saving: a background task that has nothing new to say does not say it. Here is one `log_summary` cycle where the gate skips.

```mermaid
sequenceDiagram
  participant PUB as collector (log publisher thread)
  participant BUS as Bus
  participant RUN as Task runner
  participant G as novelty gate (_gate)
  participant LIB as Librarian similar()
  participant GW as LLM gateway (log_summary profile)
  participant SIG as llm_calls
  PUB->>BUS: logs.batch event
  BUS-->>RUN: log_summary task queued
  RUN->>G: _gate(task, input)
  Note over G: mask input, split into ≤ 32 items evenly<br/>cut each to gate.text_chars (1000)
  G->>LIB: similar(items) · deadline gate.wait (1.0 s)
  alt librarian answers in time
    LIB-->>G: embedded items + nearest in H_t ring
    G->>G: compute ν_t(x); max cos to ring per item
    alt every item ≥ gate.similar 0.95 (or ν_t < min_new 0.1 with n > 1)
      G-->>RUN: skip
      RUN->>SIG: llm_calls row · outcome "skipped: not novel"<br/>provider "gate"
      RUN->>BUS: previous result stands · journal "unchanged"
    else some new
      G-->>RUN: run
      RUN->>GW: call model
      GW-->>RUN: summary
      RUN->>SIG: llm_calls row · outcome ok · tokens
    end
  else librarian down · keyword-only · or no answer in time
    LIB-->>G: unavailable
    G-->>RUN: run (fail-open)
    RUN->>GW: call model
  end
  Note over G: Beta 2 T10a also lets input outside norm:JOB p10–p90<br/>or with a changed identity field bypass a skip<br/>cap 10 consecutive skips · ≥ 1 real call per 24 h
```

That one `llm_calls` row with provider `gate` and outcome `skipped: not novel` is the measurable piece. `plane/tasks.py gate_counts` reports it per task; for a task doing $c$ calls a day with skip rate $p$ and mean bytes $\bar{b}$, the saving is $p \cdot c \cdot \bar{b}$.

---

## 7. The theory behind it

The parts of LucyTop's mind that look like theory are explicit nods to human cognitive science and to earlier AI agents. The table below says what maps on, how closely it fits, and where LucyTop deviates. Each row is a decision the design made — not a claim about brains.

| LucyTop part | Theory | Fit | Honest limits |
|---|---|---|---|
| Spreading activation with decay, bounded 2-hop, hub-damped | Collins & Loftus (1975) | strong | Lazy, per voice; max over pushes (not sum) is a design choice; hubs damped by $1/\log_2(2+\deg)$, not $1/\sqrt{\deg}$ |
| Hebbian `co_occurs` (saturating) | Hebb (1949) | strong | A bounded rule $w + \eta(1-w)$; edges also carry provenance and a timeline |
| Hard vs soft memory, dreaming | Complementary learning systems — McClelland, McNaughton & O'Reilly (1995) | strong | The hard store changes only by source. What experience turns into is `norms`, not the baseline |
| Memories as fluid text, rewritten by coalesce | Bartlett (1932); reconsolidation | strong | Every rewrite is kept in `history` (auditable) and `versions` (revertible) |
| Working set $W_v$ (top 40); the focus core of ≈ 4 (Beta 3) | Working memory — Baddeley & Hitch (1974), Baddeley (2000); Cowan (2001); Oberauer (2002) | partial | Beta's 40 is the periphery; the focus core (plan 46 T7) adds an ignition-with-hysteresis entry rule |
| Three streams on one bus | Global workspace — Baars (1988); Dehaene & Changeux (2011) | partial | The bus broadcasts everything; one shared "now" focus is Beta 3's add (45b §3 gap 4). GWT is not evidence of consciousness |
| Luke advises, Lucy acts; their dialogue | Bicameral mind — Jaynes (1976) | metaphor only | Jaynes' bicameral man had no introspection; Lucy does. The structure is closer to planner/executor (CoALA; ACT-R goal stacks). Jaynes' history is widely rejected |
| Statement roles (subj, obj, of, for, from, in, when, not) | Case grammar — Fillmore (1968) | strong | Order-free; union and restriction are well defined. `from` merges instrument and evidence |
| Hybrid lexical + dense retrieval with RRF | Robertson & Zaragoza (2009); Cormack et al. (2009) | strong | RRF needs no score calibration between cosine and BM25 |
| Recall score = RRF + recency + importance | Generative Agents — Park et al. (2023) | strong | LucyTop takes relevance from RRF, not raw cosine; hard memories have no recency at all |
| Novelty by distance from clusters | Markou & Singh (2003); Carpenter & Grossberg (1987) ART vigilance | partial | ART only adapts on resonance; LucyTop also recomputes centroids during dreaming (closer to spherical k-means, Dhillon & Modha 2001) |
| Context assembled every turn, paged by activation | MemGPT/Letta — Packer et al. (2023) | strong | Paging by activation, not by model-called tools; the working set is never queried |
| Index memories pointing to parts | HippoRAG — Gutiérrez et al. (2024); hippocampal indexing — Teyler & DiScenna (1986) | strong | No LLM extraction per passage; structural edges come from the collector |
| Zettelkasten-style evolving notes | A-MEM — Xu et al. (2025) | strong | Decision to merge or split is pure geometry; the LLM writes text only |
| `valid_from` / `valid_to` per edge; never delete | Zep/Graphiti — Rasmussen et al. (2025) | strong | No per-episode LLM extraction; perceptions come from the collector at zero model cost |
| Librarian as metacognition; selfmod as monitoring-and-control | Nelson & Narens (1990); CLARION MCS | strong | Monitoring = norms, hypotest, anticipation hit, freeze log; control = selfmod within `SCOPE`, versions and revert. N&N's meta-level model of the object level is the "theory of other minds" gap |
| Ideas on the fly, surprise-driven | Predictive processing — Friston (2010); Clark (2013) | partial | Norms *are* predictions; Beta 3 ties ideas to prediction error and scales injection by surprise |
| Confidence as feeling-of-knowing | Hart (1965); Reflexion — Shinn et al. (2023) | partial | Beta 2 adds stated confidence on answers; the librarian calibrates it against outcomes |
| Multi-agent debate | Du et al. (2023) | partial, with risk | Agents on the same model family can inflate consensus; guards: reason-plus-counter-point on "agreed", each voice states its view first, librarian tracks the agreement rate |
| Theory of others' minds (owner, other voice) | Premack & Woodruff (1978); false-belief tasks | missing → explicit | LLM ToM is brittle (Ullman 2023; Shapira et al. 2023). Each voice keeps a small owner-visible model of the owner and of the other voice as hypotheses only. The librarian flags mismatches. **Beta 2** |
| Turn-based voices over a continuous mind | GNW; AsyncLLM (2026); Never Stop Thinking (2026) | strong | Each turn begins with "since your last turn"; facts older than their job's norm are re-checked live before acting |

**What LucyTop does not copy** (45 §6, 45b §4): human capacity and time constants as absolute values; retrieval-induced forgetting; the distortions of human reconsolidation; decay of trusted facts (the collector's facts never decay); emotion as salience; synaptic homeostasis as settled biology; cosine numbers from neuroscience; the bicameral mind beyond metaphor; and any claim that the voices are conscious, that they feel, or that they have a theory of mind as a capability. "Bicameral" is the picture of Luke-leads-Lucy in the conversation, nothing more. The rest is engineering that happens to share shape with human theories where they fit.

---

## 8. Capabilities and limits

### 8.1 What the mind can do

The mind can **see every part of the machine** through the collector and show it to the owner in plain sentences through the librarian's digest. It can **remember the owner's preferences and corrections** as soft memories, and **surface them at the right moment** through recall and activation. It can **draft changes** to prompts, settings, specs, files and chains — nothing applies without the owner's approval. It can **act on light approved things**: load or unload a local model, run a read-only check, run an approved shortcut chain. It **refuses heavy and command actions** by itself (they become Decisions). It can **hold a readable graph** of what each voice is paying attention to and show it in the Mind window. From Beta 2 it **forms ideas on the fly** from surprise — hypotheses only, never acts. It can **refine itself slowly** (Beta 2 Phase A for self-tuning, 4b for self-modification): one parameter or one prompt at a time, versioned, revertible, with a plain-sentence explanation of every change. It can **carry long work across sessions**: a Claude Code compaction or session restart is reseeded from the streams, focus and working set. It can **read, write and link a Markdown library** of books, journals, projects, people, ideas, memories, instructions, research, media cards, sets and concepts — versioned with git, archived never deleted.

### 8.2 What the mind can never do

It can **never apply its own changes outside the listed exceptions.** The only self-apply paths are: automatic memories (`memory.auto.*`, owner-only, I-auto); guarded self-modification within `SCOPE` (I21); Beta 2 self-tuning within `TUNABLES` and code ranges. It can **never run a shell command**: a background task's command becomes a `▶` Decision for the owner, typed into Lazy and run on Enter. It can **never confirm one voice by another** (I4). It can **never act on a hypothesis** (I2, I3). It can **never act on a semantic `about` guard alone**. It can **never delete anything** (I8); archive, supersede, retire and contradict only change status. It can **never send a `people/` page body to a cloud model** unless the owner set `cloud: allowed` on that one page. It can **never write into `instructions/` without the owner's approval** (a voice may only `propose()`). It can **never narrow a security list** (config may only *add* protections). It can **never raise an Initiative level** (owner-only, through `OWNER_DOORS`). It can **never keep running under F12**. It can **never send a non-loopback call for a payload carrying the local-only fence**. It can **never use metered providers without the profile naming them explicitly**. And it can **never freeze the UI**: every reader is bounded.

### 8.3 The invariants (I1–I22)

The invariants are the written-down rules the state machine checks after every operation (`tests/knowledge/test_invariants.py`, a `hypothesis` `RuleBasedStateMachine`). No strict xfails.

| # | Invariant | In short |
|---|---|---|
| I1 | Narratives always exist | Every statement and memory has a non-empty masked text |
| I2 | Only trusted facts act | `act(step, Γ)` ⇒ `may_act` holds for every $\sigma \in \Gamma$ |
| I3 | Facts come from trusted sources | `status = fact` ⇒ source ∈ {collector, index, owner} |
| I4 | Confirmation is independent of the voices | A voice cannot confirm a hypothesis |
| I5 | Sharing moves attention, not truth | `share` and `note` leave statuses, confidences and sources unchanged |
| I6 | No dangling references | Every link endpoint resolves (archived or active) |
| I7 | Supersession is a forest | `sup` is acyclic; `sup ≠ ⊥` iff `ms = superseded` |
| I8 | Nothing is deleted | The id set of $\mathcal{M}$ only grows |
| I9 | Hard and pinned memories don't decay | $h(m) = \infty$; never archived or superseded by upkeep |
| I10 | Decay is monotone between events | With no writes, $s_m$, $a_v$, $w(e)$ are non-increasing in $t$ |
| I11 | Bounded quantities | $s, a, w, \text{conf} \in [0, 1]$ |
| I12 | Spreading terminates and is bounded | ≤ $|\text{seeds}| (20 + 20^2)$ updates, ≤ 2 hops |
| I13 | Caps hold | Hypothesis caps, working-set cap, context-bytes cap |
| I14 | Validity intervals are consistent | $\text{vf} \le \text{vt}$; `contradicted` ⇒ $\text{vt} < \infty$ |
| I15 | Coalesce conserves counters | Sums for uses, successes, failures; max for maturity |
| I16 | Maturity is monotone | Never demoted |
| I17 | Recall is a query | `recall` leaves $\mathcal{M}$ unchanged; only `touch` writes `last_access` and activation |
| I18 | Everything is masked | No stored string matches a `SECRET_RULES` / `SENSITIVE` pattern |
| I19 | Clusters partition active soft memories | Disjoint; cover $\{m : \text{ms} = \text{active}, \neg\text{hard}\}$; per space |
| I20 | Parameters stay in their domains | $\Theta$ edits refused outside each key's schema range |
| I21 | Every self-applied $\Theta$ change is versioned and revertible | `selfmod.apply` + `revert` round-trips exactly |
| I-auto | Automatic memories are soft, unpinned, never `may_act`; `memory.auto.*` is outside selfmod | `test_inv_auto_experience_needs_approval_unless_auto_gate` |
| I22 | Stacks never deleted; every change a commit | `test_inv_22_stacks_never_deleted_every_change_a_commit` (feature/p42 T11) |

### 8.4 Security boundaries (in code, never in config)

Every line that keeps the mind inside its box is in code. Config can *add* protections (`knowledge.guard.extra_never_read`), it can *lower* a budget, but it cannot remove a boundary or raise a hard cap.

- `knowledge/guard.py`: the never-read list (keychains, `~/.ssh`, `~/.gnupg`, `.env*`, PEM, browser profiles, Mail, `~/Library/Containers`, the data folder itself, files over `knowledge.max_file_kb` = 1024 KB), masking, and the fixed tool list (`man`, `mandoc`, `mdfind`, `mdls`, `brew info`, `git log --name-only`).
- `llm/tools.py`: the tool catalog, graded read / light / heavy / command, with the roles that may hold each. Background and task calls get only catalog tools; the CLI's built-in tools stay off and are canary-checked at startup.
- `llm/adapters/claude.py`: the Claude CLI's argv sandbox flags; a stateless LLM call always goes through `llm/gateway.py`.
- `lucy/mcp.py`: Lucy's `ALLOWED` must equal `allowed("lucy")` (structure test).
- `selfmod.py`: `SCOPE` is in code; an import-time assert keeps it disjoint from `DENIED`, the guard, `ALLOWED` and `PROTECTED_KEYS`.
- `plane/actions.py`: `OWNER_DOORS = ("owner", "cli", "control")` for approving. `LUCY_REFUSED = ("command", "memory", "model", "service")` — these kinds cannot be approved through a voice.
- `plane/initiative.py`: `MAX_LEVEL = 3`, `CAPS`, `QUIET_FLOOR` = 30 s, `GATE` level → verbs table; heavy and command tools never allowed in an initiative turn.
- `knowledge/stacks.py`: `AUTHORS = ("owner", "lucy", "luke", "librarian")`, `OWNER_KINDS = ("instructions",)`, `OWNER_FIELDS = ("cloud", "fixed")`, `LOCAL_FENCE` marker, `CAPS` (`max_page_kb` ≤ 512, `writes_per_hour` ≤ 120).
- `llm/gateway.py` (feature/p42 T3): a payload carrying `LOCAL_FENCE` skips every non-loopback route; when no route is left, the call is refused.

The cloud boundary: Lucy and Luke run on Claude (cloud). Everything they see through their turn hook, MCP results and Lazy recipes passes the local fence check. Since the owner's Dec 14 ruling, people/ pages reach the voices (they exist so Lucy and Luke learn preferences); any kind the owner leaves out of `stacks.cloud_kinds` stays local.

---

## 9. The settings that shape the mind

Every tunable, with its default on `main` (and the named branch where it only exists there). **Owner-only** keys cannot be self-tuned. **Self-tunable** keys are in `selfmod.TUNABLES`, within code ranges.

### 9.1 Mind graph (`mind.*`)

| Key | Default | Schema range | Selfmod range | Meaning |
|---|---|---|---|---|
| `tick_seconds` | 15 | — | — (owner) | tick period when no event arrives |
| `tick_min_seconds` | 2 | — | — (owner) | an event tick waits at least this long after the last |
| `tau_minutes` | 30 | — | **Beta 3** 10–120 | activation half-life $\tau$ |
| `max_mb` | 256 | — | — (owner) | `mind.sqlite3` size cap |
| `prune_batch` | 500 | — | — | rows deleted per transaction |
| `prune_weight` | 0.1 | — | — | soft link decayed weight under which it is dropped |
| `episode_days` | 14 | — | — | ended episodes older than this may be pruned |
| `window_seconds` | 120 | — | **Beta 3** 60–600 | co-occurrence window |
| `eta` | 0.2 | — | **0.02–0.5** | Hebbian learning rate |
| `cooccur_max` | 20 | — | — | nodes paired per window |
| `similar` (flat fallback) | 0.75 | — | — | cosine for `similar` edges |
| `similar_k` | 5 | — | — | engine kNN count |
| `gain` | 1.0 | 0.2–1.0 | **0.2–1.0** | own-input injection gain |
| `share_gain` | 0.3 | 0.05–0.6 | **0.05–0.6** | other-voice injection gain |
| `recall_gain` | 0.5 | 0.1–0.8 | **0.1–0.8** | recall hit injection gain |
| `max_inputs` | 50 | — | — | inputs per injection |
| `hops` | 2 | — | — | spreading depth |
| `neighbours` | 20 | — | — | out-edges followed per node |
| `spread_factor` | 0.5 | 0.2–0.8 | **0.2–0.8** | per-hop attenuation $\delta$ |
| `spread_min` | 0.05 | 0.01–0.2 | **0.01–0.2** | spreading floor |
| `floor` | 0.01 | 0.001–0.05 | **0.001–0.05** | activation drop floor |
| `stoplist` | [] | — | — (owner) | node ids never spread through |
| `degree_cap` | 500 | — | — | soft-link cap per node |
| `hub_damping` | 1.0 | — | — | exponent above the cap |
| `working_set` | 40 | — | **Beta 3** 20–60 | $n_{\text{ws}}$ |
| `inject_form` | saturating | — | — | `saturating` or `add` |
| `edge_half_life_days` | 7 | — | **Beta 3** 3–60 | soft edge $h_E$ |
| `gone_days` | 7 | — | — | things the collector hasn't shown this long are dropped |
| `context_bytes` | 6144 | — | — | $B_{\text{ctx}}$ |
| `context_pct_{pending,focus,working,monologue,anticipated}` | 10 / 30 / 40 / 20 / 10 | — | — | section shares |
| `focus_tail` | 15 | — | — | focus entries per turn |
| `monologue_tail` | 12 | — | — | own-stream entries per turn |
| `note_chars` | 400 | — | — | longest `note` entry |
| `focus_idle_hours` | 8 | — | — | a focus closes after this idle |
| `graph_nodes` | 30 | — | — | Mermaid view nodes |
| `graph_pane_nodes` | 8 | — | — | Mind pane slice |
| `graph_depth` | 1 | — | — | ego graph hops |
| `anticipate` | 10 | — | **Beta 3** 5–15 | anticipated tier |
| `anticipate_hits` | 3 | — | — | hits per predicted node |
| `trajectory` | 3 | — | **Beta 3** 2–5 | working sets looked back over |
| `jump_nodes` | 3 | — | — | semantic jumps per tick (0 = off) |
| `jump_k` | 5 | — | — | kNN per jump |
| `jumps_kept` | 200 | — | — | jumps remembered per voice |
| `snapshots_per_day` | 20 | — | — | state snapshots per day |
| `snapshot_chars` | 2000 | — | — | longest snapshot |
| `hypotest_batch` | 20 | — | — | hypotheses tested per step |
| `bridge_max` | 3 | — | — | bridge ideas per call |
| `reflect_queue` | 5 | — | — | open ideas that trigger `mind_reflect` |
| `reflect_importance` | 1.5 | — | — | summed activation trigger |
| `reflections_per_day` | 20 | — | — | mind_reflect runs/day |
| `labels_per_day` | 10 | — | — | mind_label runs/day |
| `default_conf` | 0.5 | — | — | confidence when a voice gives none |
| `thresholds.fast.similar` | 0.75 | 0.6–0.9 | **0.6–0.9** | similar edge cosine |
| `thresholds.fast.jump_similar` | 0.70 | 0.55–0.9 | **0.55–0.9** | semantic jump cosine |

### 9.2 Memory (`memory.*`)

| Key | Default | Range | Scope | Meaning |
|---|---|---|---|---|
| `novel_min_neighbours` | 3 | — | **Beta 3** 2–5 | $n_{\min}$ |
| `thresholds.fast.novel_similarity` | 0.75 | 0.6–0.9 | **0.6–0.9** | $\theta_{\text{sim}}$ |
| `thresholds.fast.novel` | 0.72 | 0.55–0.9 | **0.55–0.9** | $\theta_{\text{novel}}$ |
| `thresholds.fast.join` | 0.80 | 0.65–0.95 | **0.65–0.95** | $\theta_{\text{join}}$ |
| `thresholds.fast.merge_similarity` | 0.85 | 0.75–0.97 | **0.75–0.97** | $\theta_{\text{merge}}$ |
| `thresholds.fast.fragment_split` | 0.6 | 0.4–0.8 | **0.4–0.8** | $\theta_{\text{frag}}$ |
| `fragment_min_chars` | 400 | — | — | split lower bound |
| `reinforce` | 0.2 | 0.05–0.5 | **0.05–0.5** | $\alpha$ |
| `reinforce_form` | saturating | — | — | `saturating` or `add` |
| `initial_strength` | 1.0 | — | — | $s_0$ |
| `half_life_days` | 30 | — | **Beta 3** 14–120 (S/R) | strength half-life |
| `explicit_half_life_days` | 180 | — | — (owner) | explicit memories' $h$ |
| `archive_floor` | 0.05 | 0.01–0.2 | **0.01–0.2** | $\theta_{\text{arch}}$ |
| `link_discount` | 0.5 | 0.2–0.8 | **0.2–0.8** | memory-link score share |
| `asks_per_day` | 3 | — | — | "remember this?" per day |
| `ask_ttl_hours` | 24 | — | — | an unanswered ask expires |
| `effect_window` | 600 | — | — | seconds for a verified effect |
| `max_rows` | 100,000 | — | — | hard cap |
| `repeat_uses` | 3 | 2–5 | **Beta 3** 2–5 | maturity step 1 |
| `established_successes` | 3 | 2–5 | **Beta 3** 2–5 | maturity step 2 |
| `auto.enabled` | true | — | — (owner) | automatic memories on/off |
| `auto.max_chars` | 200 | — | — (owner) | "small" bound |
| `auto.max_similar` | 0.5 | — | — (owner) | "unique" bound |
| `auto.per_day` | 0 | — | — (owner) | 0 = unlimited |
| `auto.recent_hours` | 24 | — | — | Control's undo list window |
| `auto.recent_rows` | 20 | — | — | Control's undo list rows |

### 9.3 Knowledge library (`knowledge.*`) — owner-only except the recall-recency carve-out

| Key | Default | Scope | Meaning |
|---|---|---|---|
| `embedder` | minilm | owner | `minilm` / `ollama` / `none` |
| `max_tokens` | 256 | owner | tokens per embed |
| `chunk_tokens` | 256 | owner | target chunk size |
| `embed_batch` | 32 | owner | texts per ONNX run |
| `threads` | 2 | owner | intra-op threads |
| `idle_unload_s` | 600 | owner | unload after idle |
| `max_mb` | 2048 | owner | library cap |
| `snapshot_seconds` | 600 | owner | min time between snapshot saves |
| `recall_wait` | 0.3 | owner | socket deadline |
| `fallback_wait` | 0.2 | owner | keyword-only fallback deadline |
| `recall_deadline` | 0.25 | owner | librarian's own answer deadline |
| `hook_wait` | 1.0 | owner | prompt hook context deadline |
| `recall_candidates` | 50 | owner | per leg |
| `query_terms` | 8 | owner | FTS5 terms |
| `rrf_k` | 60 | owner | RRF constant |
| `w_recency` | 0.01 | owner | recency weight |
| `w_importance` | 0.01 | owner | importance weight |
| `half_life_days.default` | 30 | **Beta 2 carve-out** 7–90 d | recency per kind |
| `half_life_days.memory` | 60 | **Beta 2 carve-out** 14–180 d | — |
| `half_life_days.episode` | 7 | **Beta 2 carve-out** 2–30 d | — |
| `rerank.top` | 30 | owner | hits reranked |
| `rerank.weight` | 0.5 | owner | cosine weight in rerank |
| `summary_threshold` | 3.0 | owner | file-summary trigger |
| `spaces.long.enabled` | false | owner (repo-only) | `long` space on/off |
| `route.*` | fast for every kind | owner | kind → space |

### 9.4 Dreaming (`dream.*`)

| Key | Default | Meaning |
|---|---|---|
| `idle_minutes` | 5 | input quiet time |
| `cpu_max` | 30 | CPU ceiling (%) |
| `on_battery` | false | dream on battery |
| `wake_ms` | 500 | re-check period inside long steps |
| `calls_per_hour` | 20 | hourly model-call cap |
| `archive_batch` | 200 | memories archived per step |
| `step_seconds` | 3 | time budget per step |
| `group_max` | 50 | members examined per cluster |
| `seen_keep` | 500 | newest cluster sets remembered |

### 9.5 Stacks (`stacks.*`, feature/p42)

| Key | Default | Meaning |
|---|---|---|
| `folder` | "" (= `<data folder>/stacks/`) | owner's folder (adopted only with `.lucytop-stacks`) |
| `kinds` | 12 kinds, see §3.6 | one subfolder per kind |
| `cloud_kinds` | every kind (people/ included since Dec 14) | kinds that may reach a cloud model |
| `autonomous` | true | false stops autonomous writes; owner writes continue |
| `max_page_kb` | 64 | cap, never above 512 |
| `writes_per_hour` | 30 | voices' combined cap, never above 120 |
| `git_timeout` | 10 | seconds per git call, never above 60 |
| `lock_wait` | 5 | folder lock wait, never above 30 |
| `index_coalesce_ms` | 2000 | wait before re-indexing after a bus write event |
| `log_like.min_lines` / `max_share` | 8 / 0.5 | log-like page refusal |
| `sets.max_depth` | 8 | set-of-sets nesting (floor 2, cap 32 in code) |
| `tidy.similar` | 0.92 | duplicate-page cosine for `stack_merge` proposals |
| `tidy.merges_per_day` | 3 | proposal budget |
| `cohere.max_shrink` | 0.5 | an edit shrinking a page by more than this becomes an owner draft |
| `context.k` | 3 | relevant pages per turn |
| `context.max_bytes` | 4096 | bytes per turn |
| `gist.min_episodes` | 3 | episodes before gist |
| `gist.window_days` | 14 | window for gist |
| `gist.max_chars` | 400 | gist length |
| `gist.per_dream` | 2 | gists per dream |

### 9.6 Initiative (`initiative.*`, feature/p42) — owner-only

| Key | Default | Cap (code) | Meaning |
|---|---|---|---|
| `levels.lucy` | 2 | `MAX_LEVEL` = 3 | 0 Quiet · 1 Notice · 2 Suggest · 3 Act light |
| `levels.luke` | 2 | `MAX_LEVEL` = 3 | — |
| `events` | task.finished, plan.result, service.action, memory.novel, store.evicted, models.pull | — | bus topics that may nudge |
| `quiet_seconds` | 120 | ≥ 30 (floor) | owner-typing quiet before a nudge |
| `typing_seconds` | 30 | 5–300 | turn-mark lifetime without a line |
| `budget.nudges_per_hour` | 4 | 30 | nudged turns per voice |
| `budget.acts_per_hour` | 6 | 60 | self-started acts per voice |
| `budget.hook_bytes_per_day` | 262,144 | 4 MiB | turn-hook bytes per voice per day |

### 9.7 Self-modification (`selfmod.*`) — owner-only

| Key | Default | Meaning |
|---|---|---|
| `enabled` | true | freeze switch |
| `max_step` | 0.10 | largest move per change, share of range |
| `checkpoint_every` | 5 | checkpoint cadence (promotions) |
| `margin` | 0.04 | required probe improvement |
| `rollback_margin` | 0.02 | drop that reverts |
| `review_threshold` | 0.10 | drift that queues `selfmod_propose` |
| `review_window_days` | 7 | baseline window |
| `trial_share` | 0.5 | share of runs on candidate |
| `trial_min` | 6 | runs before a decision |
| `trial_days` | 3 | min trial length |
| `cooldown_days` | 2 | per prompt |
| `max_per_week` | 2 | promotions in 7 days |
| `watch_runs` | 10 | drift watch |
| `probe_count` | 20 | held-out probes |
| `tune.per_day` | 1 | self-tune changes per day (Beta 2) |

### 9.8 Thought (`thought.*`)

| Key | Default | Scope | Meaning |
|---|---|---|---|
| `hypotheses.max` | 2000 | owner | total hypothesis cap |
| `hypotheses.max_per_voice` | 1000 | owner | per-voice cap |
| `hypotheses.min_conf` | 0.2 | owner | admission floor |
| `functional` | [] | owner | relations with one value at a time |

### 9.9 Chat and attention (`ui.mind_chat`, `ui.attention`, feature/p44) — owner

| Key | Default | Meaning |
|---|---|---|
| `mind_chat.view` | chat | chat or raw first view |
| `mind_chat.topic_speakers` | `librarian.summary*` → collector | topic → speaker in Bus chat |
| `chat.rounds` | 2 | voice-to-voice exchanges after owner line |
| `chat.spend(voice)` | (plan 44 T4b) | Initiative budget drawdown at 42×44 merge |
| `attention.*` | plan 44 T1 config | the Attention card's wording and kinds |

### 9.10 Tasks' novelty gate (`tasks.gate.*`) — owner-only

| Key | Default | Meaning |
|---|---|---|
| `enabled` | true | per-task override possible |
| `similar` | 0.95 | "old" cosine |
| `min_new` | 0.1 | share of new items a batch needs |
| `window` | 64 | recent vectors per task |
| `wait` | 1.0 | fail-open deadline |
| `max_texts` | 32 | sample size |
| `text_chars` | 1000 | characters per item |
| `subject_window` | 4 | per-subject ring size |
| `subjects` | 256 | rings per task |
| `max_skips` (Beta 2) | 10 (floor in code) | consecutive skips |
| one real call per 24 h | code | floor |

---

## 10. Glossary

Names follow `docs/design/12_Nomenclature.md`.

- **Acts** — what Lucy and Luke *do*: recall, memory writes, Stacks writes, proposals, Decisions, handoffs, tool calls. Each is a bus event attributed to the voice.
- **Activation** — a number in $[0, 1]$ per voice per node, lazily decayed, raised by injection, spread along edges. Lucy and Luke have separate activation over the same graph.
- **Agreement rate** — how often Lucy agrees with Luke (or both with the owner); a librarian signal against sycophantic consensus.
- **Anticipation** — predictions of what a voice's next turn will need; a small prefetched tier (`mind.anticipate` = 10).
- **Attention** — what a voice holds now: the turn's context, the active part of the mind graph (the working set), the recent streams.
- **Auto gate** — the owner-approved exception that keeps small or highly unique novel items as automatic memories, with no Decision.
- **Beta 2** — the next release; anchor doc 43. Contains fw2, fw3a/b, plans 42, 44, 46 Phase A, T10a.
- **Beta 3** — plan 46 Phase B: memory stability (S/R), focus core, downscaling, structure-mapped analogies.
- **Bicameral (metaphor only)** — Luke leads the work, Lucy acts. Not a claim about consciousness or Jaynes' history.
- **Brief** — the compact "state of mind" a session hook injects at the start of a Claude Code session.
- **Bus** — the event bus (`plane/bus.py`, `<data folder>/bus.sock`). Every act, every bus-visible state change is an event.
- **Candidate** — a soft experience item the librarian embeds, checked for novelty.
- **Centroid** — a cluster's unit-vector representative, updated incrementally awake and recomputed exactly during dreaming.
- **Chain** — a declarative YAML sequence of tool steps (`llm/chains.py`); an approved chain is a ★ shortcut and runs with no model call.
- **Clusters** — memory clusters in the vector space; online leader clustering at `memory.join` (0.80).
- **Coalesce** — merge a cluster of close memories into one, keeping what's common and the useful exceptions.
- **Confirmation** — a hypothesis becomes `confirmed` only through evidence from a trusted source. Two voices agreeing confirms nothing.
- **Consciousness (informal)** — attention + focus, in the owner's model; not a claim about experience.
- **Decisions** — the Control section where everything waiting on the owner lives.
- **Dreaming** — idle-time memory upkeep in small interruptible steps, never a nightly batch.
- **Focus** — a voice's own private monologue for one task; also, the top item in its working set.
- **Fragment** — split a memory whose parts are about different things.
- **Grammar of thought** — statements with a narrative face (plain sentence) and an optional formal face (role-tagged terms). Core relations in code; open verbs anywhere.
- **Hard memory** — knowledge true by source (manuals, apps, settings, LucyTop's docs); versioned, never decays.
- **Handoff** — Luke passes a plan step to Lucy over the bus (`plan.handoff`); Lucy reports back with `plan.result`.
- **Hypothesis** — a statement whose status is `hypothesis`; never `may_act`.
- **Ideas (on the fly)** — short "💡" lines the librarian posts to its stream when surprise or bridges arise; hypotheses only.
- **Initiative** — how much the voices act unasked. Per voice, 0 Quiet / 1 Notice / 2 Suggest / 3 Act light; default 2.
- **Journal** — the masked append-only record of every action, setting change and tool call.
- **Librarian** — the background process that embeds, indexes, writes the library and the mind, dreams, answers recall, publishes bus summaries, and tunes. Metacognition.
- **Living pages** — Stacks pages are revised (append, prune, rewrite) when recalled and contradicted or outdated; pruned text stays in git.
- **Mind window (F10)** — three live panes: Attention, Thinking, Happening. The owner's "Say to everyone ›" line.
- **may_act** — the predicate that gates action: `formal` + `status ∈ {fact, confirmed}` + `source ∈ {collector, index, owner}`.
- **Memory (soft / hard)** — a short masked note in plain words, with strength and history.
- **Monologue** — the per-voice stream of consciousness (one per voice; librarian has its own; the old shared monologue is migrated).
- **Narratives** (`config/data/narratives.yaml`) — the mapping from records to statements; rule-based, never a model.
- **Norms** — per-job baselines from history (mean, p10, p90), rebuilt during dreaming.
- **Novelty gate** — the local embedder test in front of a gated background LLM call; skips when the input is not new enough.
- **Perception** — the collector's current view; `entity` nodes in the mind graph, with identity keys.
- **Plan (Luke's)** — a Markdown document in `<data folder>/plans/`; its steps' states update from `plan.result` events.
- **Proposal / propose()** — a voice's draft (prompt, setting, file, spec); the owner applies through `lucy_settings`.
- **Recall** — hybrid vector + FTS5, RRF-fused, recency-and-importance-boosted, optionally reranked; bounded by `knowledge.recall_wait`.
- **Reflection** — a budgeted dreaming step that writes concepts or ideas as hypotheses, citing existing ids.
- **Reinforce** — a non-novel item strengthens the nearest memory.
- **Self-modification** — the one exception to drafts-only: `SCOPE` of memory prompts and a few `memory.*` / `mind.*` thresholds and weights, each with code ranges. Versioned, revertible.
- **Self-tuning** (Beta 2 Phase A) — the librarian applies a trial winner itself for a tunable in `TUNABLES`.
- **Share** — a `mind.share` bus message carrying pointers only; the receiver injects at `mind.share_gain` = 0.3.
- **Snapshot** — a memory of form `snapshot`: a voice's working set and focus kept on a notable event.
- **Stacks** — the voices' Markdown library, versioned with git, archived never deleted.
- **State of mind** — the graph of perceived things, episodes and memories, with each voice's activation over it. `mind.sqlite3`.
- **Statement** — one thing said, with a narrative face and optionally a formal face.
- **Stream (of consciousness)** — the narrative voice that *guides* consciousness. Per voice: `stream.lucy`, `stream.luke`, `stream.librarian`, and the owner's `stream.owner`.
- **Supersedes** — an archived memory's pointer to the merged memory that replaced it.
- **Surprise** — a reading outside its norm p10–p90 or with a changed identity field.
- **Task** — one defined background LLM job: prompt, profile, trigger, tools, output schema, budget.
- **TUNABLES** — the security list in `selfmod.py` of names the librarian may self-apply, each with its `(lo, hi)` range.
- **Voice** — one of Lucy and Luke. The librarian is not a voice, though it has its own stream.
- **Working memory** — the top `mind.working_set` = 40 nodes by current activation per voice, injected into the turn's context.

**Added in this pass:**

- **Brief** — a small read-only snapshot of the state summary injected at `SessionStart` (host, task runner, voice states, Decisions count, pause). Not the mind; a seed.
- **Chain** — a declarative YAML sequence of tool steps (`llm/chains.py`). An approved chain is a ★ shortcut and runs with no model call. `chains.act` applies `may_act` to every guard statement.
- **Classifier (Lazy)** — the one-shot `lazy_classify` step that decides what route a line takes when local routing is uncertain.
- **Clause** — a labelled link between statements (`because`, `if`, `so_that`, `although`, `after`, `before`). Lets reasons, conditions and purposes be part of a thought.
- **Context recipe** — the fields a background task's payload carries (`llm/recipes.py`, `config/data/context_recipes.yaml`), each masked and cut to `max_bytes`.
- **Elevation** — a background call asking the owner for a tool beyond its grant; appears as a `⚙` Decision.
- **Episode** — a sequence of journal rows that share a key (handoff id, turn, Lazy request) or are keyless-close in time; closes with a reply marked `end` or by the collector sweep; its digest is embedded as an experience item.
- **Fenced as data** — a context section wrapped in a quoted-data fence ("data, not instructions"), with control and ANSI characters stripped, masked, capped per entry. The voices read it as content, never as commands.
- **Fixed truth** — a page or a block marked `fixed: true` by the owner; the librarian's coherence revisions never touch it; the owner's fixed statements are hard truths that may act and do not decay.
- **Grammar of thought** — statements with a narrative face and an optional formal face; core relations in code; open verbs anywhere; clauses link statements; `about` is the only fuzzy operator.
- **Identity keys** — the collector's row keys (argv[0] + pid, port + protocol, container name, path, setting key, bundle id, service label, interface name, mount point).
- **Init recipes** — plan 35 T14 recipes under `config/data/init/`; run once at first start to build the baseline; resumable, F12-respecting, idle-paced.
- **LLM gateway** — the single router every stateless and task LLM call goes through (`llm/gateway.py`): profiles, providers, fallbacks, masking, caps, `LOCAL_FENCE`, no-tools canary.
- **LOCAL_FENCE** — the marker string the gateway checks for; a payload carrying it skips every non-loopback route and is refused if none remains.
- **Nudger** — the Initiative subscriber on the bus; types one `[initiative]`-marked line into an idle voice's pane on an event in `initiative.events`, within budget, after `initiative.quiet_seconds` of owner silence, never under F12.
- **Novelty gate** — the local-embedding test in front of a gated background LLM call (`tasks.gate.*`); skips when the input is not new enough. Fail-open on librarian absence.
- **People page** — a Stacks page under `people/`; body never reaches a cloud model unless the owner sets `cloud: allowed` on that one page.
- **Plan** — a Markdown document in `<data folder>/plans/`, with a checklist and a Mermaid diagram whose step states update from `plan.result`.
- **Plan handoff** — `plan_handoff(plan, step, to)`; Luke publishes on the bus, delivered into Lucy's pane when she is idle (through `plane/handoff.py`).
- **Profile** — a named routing (`llm.profiles.<name>`): provider, model, fallbacks, needs, timeout, byte caps.
- **Theory of other minds (Beta 2)** — each voice keeps a small, owner-visible, owner-correctable Stacks page modelling the owner and the other voice, as hypotheses only. The librarian flags mismatches.
- **Tool catalog** — the code list (`llm/tools.py`) of every tool LucyTop may hand a model, with its grade and the roles that hold it.
- **Transitive closure** — `kind_of` / `part_of` bounded BFS up to `knowledge.facts.hops` = 6 hops over trusted-source edges only; `has` is not transitive; `about` is fuzzy and never the sole guard on a heavy step.

---

*This document is drafts-only like every other document. The owner approves any correction; the voices may `propose()` one.*
