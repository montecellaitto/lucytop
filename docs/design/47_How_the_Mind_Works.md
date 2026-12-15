# 47 · How LucyTop's mind works

> **For the owner's review (Dec 14, revised to doc 51).** Doc 51 is the adopted design of the mind; this book explains it. Each section carries a status tag under its heading:
> - **Built**: on `main` today, and staying.
> - **Changing in Beta 2 (doc 51)**: built today, and 51 changes it; the section says what changes and describes the target.
> - **Retired in Beta 2**: kept here in a few lines, with what replaces it.
>
> Where this book and 51 differ, 51 wins. All five of 51's build steps go into Beta 2, before the tag (owner, Dec 14: "everything in this release").

*The readable account of the mind: what it is for, what it is made of, where it lives, how it moves, and the mathematics behind it. Written for the owner and for any engineer who inherits the code.*

**Sources, and which wins.** `docs/design/23_Direction_Decisions.md` is the direction and overrides every other doc. `docs/design/51_Mind_Architecture.md` is the mind's design, with its research in `research/51a` (psychology and neuroscience), `51b` (mathematics and agent memory) and `51c` (the simulated day). `docs/design/48_Laws_of_LucyTop.md` holds the Laws, which come before everything here. `CLAUDE.md` is the code map. Older sources: 26 (knowledge library), 32 (grammar of thought), 33 (mathematics), 41 (Stacks and Initiative), 43 (executive anchor), 44 (readable mind), 45/45a/45b (metacognition and the theory-of-mind check), 46 (self-tuning), 12 (nomenclature), 37 (performance), 38 (model routing). For what is built, the code on `main` is the truth (checked by `tests/knowledge/test_invariants.py`); for what is changing, 51 is.

**Commit anchor:** `main` at 512b4c2. Stacks, Initiative, the readable mind (plan 44: group chat, ideas, "since your last turn") and self-tuning (plan 46 Phase A) are all on `main`. The conversation work on `feature/conversation` (parallel threads, Luke's `done:`/`open:`/`recap:`) is paused, and 51 replaces its thread table.

**A note on words.** "Bicameral" is a metaphor only: Luke leads the work, Lucy acts. Nothing here claims consciousness, feelings, or a theory of mind as a capability. "Attention", "focus", "memory", "dreaming", "surprise" and "believes" are names for records, numbers and schedules. The owner is "they".

**Settled after review (design lead, Dec 14; recorded in 23 and 51):**
1. **Forget:** erase is the design; the code still archives until build step 5 lands.
2. **What a forget takes with it:** every derived item that cites it (51 now says so).
3. **Loops:** caught by meaning; `chat.rounds` is retired.
4. **Waking:** inner speech never wakes a voice; a spoken line from the other voice does, within Initiative.
5. **"Since your last turn"** is part of the wake packet (51 now lists it).
6. **Coalesce** keeps its originals recallable: a summary never takes them out of recall (a code change in build step 5).
7. **Anticipation** becomes forecasts (mechanism 13).
8. **Luke's title** is "Luke · plans"; `CLAUDE.md` is being fixed.

---

## Contents

0. [The mind in one page](#0-the-mind-in-one-page)
1. [A longer tour, and one problem from perception to fix](#1-a-longer-tour-and-one-problem-from-perception-to-fix)
2. [The parts and how they connect](#2-the-parts-and-how-they-connect)
3. [Storage and memory structures](#3-storage-and-memory-structures)
4. [States and lifecycles](#4-states-and-lifecycles)
5. [The mathematics](#5-the-mathematics)
6. [The workflows](#6-the-workflows)
7. [The theory behind it](#7-the-theory-behind-it)
8. [Capabilities and limits](#8-capabilities-and-limits)
9. [The settings that shape the mind](#9-the-settings-that-shape-the-mind)
10. [Glossary](#10-glossary)

---

## 0. The mind in one page

> **Status: Changing in Beta 2 (doc 51).** This is the target. The sections below say what is built today and what moves.

**What it is for.** Cheap, emergent intelligence that learns and reacts in real time to what actually happens on the machine (owner, Dec 14).
- The mind itself is the intelligence: perception, memory, attention, surprise and learning. It runs all the time on cheap local arithmetic.
- Language models are its voices, not its brain. They are called when language, planning or the owner is involved, and needed less over time.
- Chat is one input among many. Most of the mind's life is the machine's own events.
- Cloud voices are fine for now. The direction is all local and very light.

**The centre is surprise, outcomes and habits; the voices sit on top.** The mind notices what departs from its predictions (surprise), checks every act against what happened next (outcomes), and turns a surprise that keeps being answered well into a habit the owner approves once, which then runs without a voice. Memory, recall and conversation serve that loop. Lucy and Luke are called for language, planning and the owner, and should be needed less as habits grow.

**The Laws come first.** Every principle below holds only inside the Laws of LucyTop (doc 48), which sit at the top of every voice's prompt (`config/prompts/laws.md`). The owner is in charge; F12 always stops it; nothing lasting happens without a yes.

**Ten principles** (51 §2):

1. **It notices what is new.** Each stream of events is predicted from its own past. What departs from the prediction is surprising and gets attention. What keeps happening becomes familiar and fades from attention.
2. **Everything it experiences can be found again by meaning,** except secrets: what was said, done, read and seen. Who, when and how sure are kept exactly. Being findable is not being sent: what the owner keeps local never reaches a cloud voice.
3. **It learns what goes with what** from what turned out to predict what, not just from what happened at the same time.
4. **What proves useful, stays.** How easily something comes to mind rises with use that helped, spread over time. The owner's words and corrections stay, and a correction travels with what it corrects. The rest fades and is kept, until the owner says forget, which erases it and everything made only from it.
5. **Remembered is not true.** How sure the mind is rises only with evidence or the owner's word, never with repetition. Only facts and the owner's words act. Everything found is information, never an order.
6. **Time is part of every fact.** A fact holds from when it was true until something newer replaces it. The owner's words carry their date. When they are unclear, or a newer fact contradicts them, the voice asks once.
7. **Conversations are what lines are about, and with whom.** Lines group by meaning, nearness in time and who is in them. A conversation splits easily and merges only when the owner or Luke says so. Luke can recap or close one. When an owner line could belong to more than one, the voice asks once.
8. **A voice wakes knowing what matters, and grabs the rest.** It wakes with the Laws, what woke it, what waits on the owner and whether it is paused, and the few things nearest in meaning to what woke it. It can look up more, within a sensible limit. A voice is woken by the owner, by the other voice speaking to it, or by a surprise worth raising within its Initiative level.
9. **The librarian watches the mind:** what is found, what is missing, what is surprising and what keeps repeating. It sums related things up as a thought that points to its sources, never replacing them. It offers ideas and never directs.
10. **It knows when it doesn't know.** A weak or old match is shown as such. When finding by meaning is down, it says so, and "not found" means "not sure".
11. **It learns from what it does, and what it does well becomes habit.** Every act is checked against what happened next. A surprise that keeps being answered well becomes a habit the owner approves once; after that it runs without a voice. It learns the machine's rhythms well enough to prepare before things happen. It knows whether it is getting smarter.

**Fourteen mechanisms** (51 §3). Thirteen of them are arithmetic on the local embedder (MiniLM) and numpy, costing microseconds to milliseconds per event; only mechanism 10 calls a model.

| # | Mechanism | In plain words | Where in this book |
|---|---|---|---|
| 1 | Surprise-gated perception | each stream has a running prediction; only what departs from it reaches attention or may wake a voice; repeats habituate | §5.10, §6.13 |
| 2 | Learned associations | a link strengthens when one thing predicts another, not when they merely happen together | §5.5 |
| 3 | One recall over raw items | meaning plus keywords, fused, diverse, a few results; returns the original text, with any summary as a pointer | §5.2 |
| 4 | Two numbers per item | accessibility (useful use, spread over time, fading) and confidence (evidence or the owner only) | §5.4 |
| 5 | Validity in time | facts are closed out when replaced, never overwritten; the owner's words carry a date and what they are about | §5.13 |
| 6 | Calibrated "don't know" | a match is judged against what unrelated items score on the owner's own data | §5.18 |
| 7 | Conversations from meaning, time and people | online grouping that splits easily; loops caught when new lines add nothing | §5.19 |
| 8 | Lineage | every summary or derived item records what it came from, so a forget can erase what came from it | §5.20 |
| 9 | The wake packet | the Laws, what woke the voice, what waits on the owner, the pause state, the nearest few items; then tools | §5.11 |
| 10 | A language model only for language and planning | called when surprise, novelty and someone to talk to come together, or in idle batches; small and local when possible | §2.5 |
| 11 | Outcomes | for every act, the readings before and after; the owner's Decisions and corrections are the labels; associations and accessibility learn from them | §5.21 |
| 12 | Habits | a surprise answered well by the same act, again and again, is proposed as a shortcut (an approved chain); once approved it runs without a voice when that surprise recurs, its outcome is checked, and it is withdrawn if outcomes turn bad | §5.22, §6.16 |
| 13 | Forecasts | per-stream rhythms (hour of week, trend) predict what comes next with lead time; a forecast surprise can wake a voice or trigger a habit before the event | §5.23 |
| 14 | Getting smarter, measured | prediction error falling, the share of surprises handled without a voice rising, false wakes falling, proposals accepted; shown in Control | §5.24 |

**What stays exact** (51 §4). Meaning never decides these: the machine's readings and history; who wrote what, and how sure; time and validity; versions and undo; Decisions and the owner's doors; the security lists; the Stacks' text and its history. The mind indexes all of them by meaning and replaces none.

**How it flows.** The loop at the bottom (act → outcome → habit) is the centre; the voices are one way an act can happen.

```mermaid
flowchart LR
  P["Perception<br/>collector streams · owner lines ·<br/>voice acts · Lazy"] --> S{"Surprise?<br/>departs from its prediction<br/>or its forecast"}
  F["Forecasts<br/>rhythms · trends"] -. "predicts ahead" .-> S
  S -- "familiar" --> H["Habituates<br/>kept · findable · quiet"]
  H -. "changes again" .-> S
  S -- "surprising" --> HB{"An approved habit<br/>for this surprise?"}
  HB -- "yes" --> X
  HB -- "no" --> A["Attention<br/>the librarian raises it"]
  A --> W{"Wake a voice?<br/>owner · other voice ·<br/>surprise within Initiative · not F12"}
  W -- "no" --> L
  W -- "yes" --> R["Recall<br/>nearest few, labelled<br/>weak or strong, with age"]
  R --> K["Wake packet<br/>Laws · what woke it ·<br/>what waits · pause · nearest few"]
  K --> V["Voices on top<br/>Luke plans · Lucy acts ·<br/>grab more with tools"]
  V --> X["Act<br/>on the bus · Decisions<br/>at the owner's doors"]
  X --> O["Outcome<br/>readings before and after ·<br/>Decisions and corrections as labels"]
  O --> L["Learning<br/>associations · accessibility ·<br/>confidence from evidence · score"]
  O -- "answered well, again and again" --> NH["Habit proposed<br/>owner approves once"]
  NH --> HB
  O -- "outcomes turn bad" --> WD["Habit withdrawn"]
  L --> C["Consolidation while idle<br/>dreaming · summaries with lineage ·<br/>self-tuning"]
  C --> F
  C --> P
```

**Build order** (51 §6; owner: surprise and learning first, everything in Beta 2): (1) surprise-gated perception, with forecasts; (2) outcomes, and the getting-smarter score; (3) habits; (4) everything findable by meaning plus the wake packet, with calibrated "don't know"; (5) two numbers, validity, lineage and forget-erase; (6) learned associations, from outcomes; (7) conversations from meaning, time and people.

**How we'll know it is right** (51 §6), checked after two weeks of use: the needed item is in the wake packet for most real moments (scored on 51c's sixteen moments and real logs); model calls per hour and tokens per turn go down; the owner rarely has to say which conversation they meant; every remembered item can say why it is there; voices react to real machine surprises, not only to chat; and it gets smarter on its own: prediction error falls and the share of surprises handled by habits without a voice rises (scored on a machine-only test day: events, no chat). Raised with the owner at once: a voice acts on something remembered but not true; local-only text reaches a cloud voice; a forget leaves anything behind; model calls rise; a step slips more than a day.

---

## 1. A longer tour, and one problem from perception to fix

> **Status: Changing in Beta 2 (doc 51).** The shape (one mind, two voices, a librarian, two clocks, three layers) is built. What changes: voices wake from surprise as well as speech, they wake with a small packet instead of fixed context slots, and every item carries accessibility and confidence instead of strength and maturity.

LucyTop's mind is one shared data structure that three processes grow and two voices sample. **Luke** plans and leads the work; **Lucy** acts. Each is a Claude Code session in a tmux pane ("Luke · plans", "Lucy · acts"). Behind them the **librarian** watches everything, makes collector activity readable, keeps the library and the state of mind, offers ideas, and tunes the mind's parameters slowly. It is LucyTop's metacognition. The owner opens the Mind window with `F10`: three panes side by side (Mind, Thoughts and Bus), and a line, "Say to everyone ›", that all three hear.

There is **one mind**, not two. Lucy and Luke read the same graph, memories and Stacks. What differs is their **activation** over it: each voice has its own fading trail of what it has been thinking about.

The mind runs on **two clocks** (23, Dec 14). The continuous clock belongs to the librarian, the bus, perception and the streams; it never stops while LucyTop is up. The voices think in turns and sample the continuous mind when they wake. Turns are how a voice speaks, not a cycle: there is no alternation and no duty to answer, and a voice may say several things in a row or stay silent.

Three layers hold what the mind knows (owner, Dec 14): **Stacks**, the external library of Markdown pages (books, journals, projects, people, and so on), versioned with git; the **state of mind**, what is active now (`mind.sqlite3`); and **memories**, what is "in one's head" (`state.sqlite3`). The flow is **Stacks → mind → memory**: a page that keeps entering attention is distilled into a short gist memory that points back to it.

Nothing an AI writes applies itself, except the exceptions the owner approved: automatic memories (small or highly unique items), guarded self-modification inside a code-fixed scope, and self-tuning of named tunables within code ranges. Each is versioned and revertible. Everything else goes to the owner as a Decision. `F12` stops every background AI call, nudge and self-tuning step within two seconds.

The centre of it all is a loop that needs no model: **surprise → act → outcome → habit**. Every act is checked against what happened next; a surprise that keeps being answered well by the same act becomes a habit the owner approves once, and then it runs without a voice. The voices sit on top of that loop.

In one sentence: **LucyTop notices what is new, learns from what its acts did, turns what works into habits, finds what it knows by meaning, keeps how sure it is apart from how often it saw something, acts only on facts and the owner's word, and shows every thought and act on screen as a plain sentence.**

### 1.1 One problem, from perception to fix

> **Status: Changing in Beta 2 (doc 51).** Written for the target design. Today the voice would not wake on the surprise, and its context would be the fixed slots.

The data volume is filling up.

**T₀: the machine sees it.** The collector's `storage` job reads the volume at 92% and writes a reading, a history row and a change row to `state.sqlite3`, keyed by mount point, masked as written. It publishes a `changes.storage` event.

**T₀ + milliseconds: perception decides whether it matters.** The librarian holds a running prediction for this stream (the `norm:storage` percentiles and a moving average). 92% is far outside it, so the **surprise** is high. This volume has not alerted recently, so its habituation gain is full. Surprise times gain clears the attention threshold, which is measured from the owner's own data, not fixed. The librarian's digest writes one readable line to the Bus pane ("Collector: data volume rose from 78% to 92% in 30 minutes"), and the surprise becomes a `💡` idea in its stream. Had the volume crossed 92% an hour ago and alerted then, the gain would be low and nothing would be raised (habituation).

**Who wakes.** Lucy's Initiative level is 2 (suggest), so a surprise this strong may wake her for one turn, within her budget, when the owner is not typing, and never under F12. Luke stays asleep; nobody spoke to him.

**The wake packet.** Lucy wakes with: the Laws; what woke her (the surprise, the reading and its norm, and "since your last turn": how long ago, what she heard); what waits on the owner (an open Decision #12) and whether F12 is on; and the few items nearest in meaning to the surprise, each labelled weak or strong and with its age. Here those are last Tuesday's conversation about a slow disk, a memory "trim old logs when the volume passes 90%" (accessibility high, confidence medium: a voice wrote it), and the owner's dated words "never delete in `~/Projects` without asking". If she needs more, she asks recall or queries the store herself, within a sensible limit.

**She suggests.** She writes one line to the owner: "The data volume is at 92%, well above its usual range. Last time it was logs. Want me to map what grew?" She marks her confidence medium, because the memory is a voice's guess, not a fact.

**The owner answers in the group chat:** "yes, find out what's growing". The line is grouped into a conversation by meaning, time and who is in it (the owner and Lucy). Luke hears it too. He wakes, because the owner spoke and the line was not addressed to one voice.

**Consensus, then work.** Each voice states its view before reading the other's. Luke writes "plan: measure first, then decide what's safe to remove". Lucy answers "agree: measure first because: it's read-only but: logs may be live". Luke saves the plan and hands step 1 to Lucy. Lucy works through her own shell: under the default `guard` sandbox she can use the whole computer, and Claude Code's permission prompts follow the owner's mode. She runs `du` and reports the result on the bus.

**A deletion needs a yes.** Step 2 removes files, which cannot be undone, so it is a Decision. A `▶ command` goes to Lucy Control; the owner approves under the `⚠` card; the command is typed into Lazy, and the owner's own Enter runs it.

**T₁: the effect, and learning.** The next reading shows 78%. The memory "trim old logs when the volume passes 90%" was used and the outcome helped, so its **accessibility** rises (one more useful use, in a new episode). Its **confidence** rises only because the collector's reading is evidence of the effect, not because it was used. The association "logs grow → data volume surprise" strengthens, because one predicted the other. The act's outcome (before 92%, after 78%, approved) is stored as a labelled example.

**A correction.** Later the owner says "it wasn't logs this time, it was Dropbox re-syncing". The correction is stored with the memory it corrects. That memory is marked wrong for this case, and from now on both come back together, so the correction never has to win a retrieval race.

**The outcome is recorded.** For the act (the removal), the readings before and after are kept, with the owner's approval as the label. If this surprise keeps being answered well by the same act, the librarian proposes it as a habit (§6.16).

**That night.** When the owner and the machine are idle, dreaming writes a short summary of the day's disk conversation that points to its lines, takes the lowest confidence among them, and never replaces them. Nothing was lost, and nothing applied without the owner's say-so.

---

## 2. The parts and how they connect

### 2.1 The big picture

> **Status: Built.** In Beta 2 the librarian's perception gains surprise gating and habituation (§5.10), and the turn hook hands the wake packet instead of the fixed slots (§5.11).

The mind is spread across a few cooperating processes that share one small set of stores and one local event bus. The **collector** writes the machine's state. The **librarian** reads it, indexes it, embeds it and keeps the mind. The **task runner** carries out budgeted background model work. The two **voices** read from the mind through a prompt hook and tools, and act through MCP tools and their own shells. The **owner** works through Lazy (a shell), Lucy Control (a console) and the Mind window. Everything that happens is a line on the bus; everything that waits on the owner is a Decision.

```mermaid
flowchart TB
  LAWS["The Laws (doc 48)<br/>first in every voice prompt"]

  subgraph Owner["The owner"]
    O1[Lazy Terminal · F5]
    O2["Mind window · F10<br/>Say to everyone ›"]
    O3[Lucy Control · F8]
  end

  subgraph Voices["Voices (Claude Code sessions)"]
    LUK["Luke · plans<br/>pane CC · F9"]
    LUC["Lucy · acts<br/>pane C · F4"]
  end

  subgraph Lib["Librarian (metacognition)"]
    PERC["Perception · surprise"]
    MIND[Mind loop]
    MEM[Memory path]
    DREAM[Dreamer]
    RECALL[recall]
    EMB[Embedder · MiniLM]
    IDX[Indexers]
    DIG[Bus summaries]
    SELF[Self-tuning]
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

  LAWS -.-> LUK
  LAWS -.-> LUC
  COLL --> STATE
  COLL --> BUS
  COLL --> JOUR
  BUS --> PERC
  PERC --> MIND
  PERC --> INIT
  BUS --> DIG
  BUS --> DREAM

  O1 --> ACT
  O2 -- "owner stream" --> BUS
  O3 --> ACT

  LUC -- "MCP tools" --> ACT
  LUK -- "plans · handoffs" --> BUS
  BUS --> LUC

  MIND --> MIND_DB
  MEM --> STATE
  EMB --> KNOW
  IDX --> EMB
  IDX --> KNOW
  DREAM --> STATE
  DREAM --> KNOW
  DREAM --> STACKS
  RECALL -. reads .-> KNOW
  RECALL -. reads .-> STATE

  TASK --> GATE
  TASK --> ACT
  ACT --> BUS
  INIT -- "wake an idle voice" --> LUC
  INIT -- "wake an idle voice" --> LUK
  PAUSE -. blocks .-> TASK
  PAUSE -. blocks .-> INIT
  PAUSE -. blocks .-> DREAM

  LUC -. "UserPromptSubmit hook" .-> RECALL
  LUK -. "UserPromptSubmit hook" .-> RECALL
  RECALL -- "wake packet" --> LUC
  RECALL -- "wake packet" --> LUK
  SELF -- "slow versioned changes<br/>within TUNABLES" --> MIND
```

### 2.2 The processes, in words

> **Status: Built.** The librarian gains surprise-gated perception in Beta 2.

**The collector** (`plane/collector.py`) runs one job at a time against the machine (CPU, memory, storage, apps, network, docker, processes) and writes a reading, a history row and, for changed rows, a change row to `state.sqlite3`. It publishes a bus event so readers need not poll. It never calls a model, and never writes memories, Stacks or a stream.

**The librarian** (`knowledge/librarian.py`, a supervised scope of the collector) is where the mind lives. It is the only process that embeds text, writes `knowledge.sqlite3` and moves the mind graph. It runs the indexers (manuals, apps, settings, file map, usage, LucyTop's docs, Stacks), serves recall over a socket, runs the memory path, writes readable summaries of collector activity, offers ideas, dreams when the machine is idle, and tunes itself. In Beta 2 it also holds each stream's prediction and decides what is surprising.

**The task runner** (`plane/tasks.py`) carries out background model work one call at a time, under per-task budgets and the F12 pause. A task is defined in `config/data/tasks.yaml`. The runner never runs a shell command; a task that needs one files a `▶ command` Decision and waits.

**Lucy and Luke** are Claude Code sessions. Lucy (pane C, F4) is the operator. Luke (pane CC, F9) plans, leads the work and hands steps to Lucy. Each can swap into whichever window the owner is on. Both have their own shell, which reaches the whole computer: the default `claude.lucy.sandbox` is `guard`, which blocks only what would let a voice get around the owner (typing into LucyTop's panes over the tmux socket; writing LucyTop's code, venv, data folder, or the voices' settings and hooks). `strict` and `off` remain options. Driving LucyTop itself goes through MCP tools, which have their own guards.

**The owner's seats** are Lazy (F5), Lucy Control (F8) and the Mind window (F10).

**The bus and the journal** (`plane/bus.py`, `plane/journal.py`) connect everything. The bus is a small Unix-socket pub/sub server inside the collector. The journal is the masked, append-only record of every tool call, setting change and voice act.

**The stores:** `state.sqlite3` (precious: memories, journal, episodes, history, changes, versions); `knowledge.sqlite3` (rebuildable: docs, chunks, vectors, FTS5); `mind.sqlite3` (capped: nodes, edges, activation); `stacks/` (Markdown pages in a local git repository). All are inside the data folder, files 0600.

### 2.3 Who reads what, who writes what

> **Status: Built,** with the Dec 14 rulings: people/ is readable by the voices, and all three listen to every stream.

From the owner's Dec 14 rulings in doc 23:

| Reader / writer | Reads | Writes |
|---|---|---|
| Collector | the machine | state (readings, history, changes, events, journal); bus events |
| Librarian | collector stores, journal, bus, all streams, Stacks | `knowledge.sqlite3` (only writer), `mind.sqlite3`, memories through the memory path, its own stream, Stacks (author `librarian`), `journals/librarian.md` |
| Lucy | memories, all three streams, Stacks (every kind, people/ included), bus, recall, facts; the store or collector tools for exact facts | her own stream, memories, Stacks (author `lucy`), bus (every act), drafts (`propose`) |
| Luke | the same as Lucy | the same, plus plans and plan handoffs to Lucy |
| Tasks | `recall` when granted, and their own tools | validated outputs; never the machine |
| Lazy | the brief, recall, memories, the owner's line | shell commands after the owner's Enter; journal entries |
| Owner | everything | Stacks (author `owner`), memories, Decisions, settings, Initiative levels, self-modification freeze, revert and restore, forget |

**people/ is for the voices** (owner, Dec 14: "people pages are for luke and lucy to learn preferences"). Lucy and Luke read people/ pages through `stack_read`, recall, their turn and their own tools. Secrets are masked as everywhere, and Law 4 holds: nothing leaves the computer beyond the voices' own model calls unless the owner chooses. The earlier local-only rule for people/, and the deny on the voices' own tools, are withdrawn. A kind the owner leaves out of `stacks.cloud_kinds` stays local (§2.5).

**Stacks are books, journals and projects, never logs.** A page that looks like machine readings is refused before it reaches disk (`stacks.log_like`), whoever writes it.

**The voices' models of the owner and of each other** live in the Stacks kind `models/` (`models/owner.md`, `models/lucy.md`, `models/luke.md`), as dated hypotheses about using LucyTop. Personal details belong in people/.

### 2.4 Lazy Terminal: the owner's shell as a mind input

> **Status: Built.** `forget` changes in Beta 2 (§5.20).

Lazy (`lazy/terminal.py`, `lazy/terminal.zsh`, `lazy/route.py`, the `lazy` CLI) is a real zsh behind a Python relay with an AI helper. For the mind it is three things: a fast way for the owner to talk to the machine, a way to say "remember this" without waking a voice, and the only place where commands a voice drafted are run.

**Routing.** `lazy_route.decide()` classifies each line locally: a known command runs natively (exit 10); an allowlisted read-only check (`CHECKS`) may run to gather context; anything else is a question, or, when the local vote is unsure, one classifier call. Most lines spend no model call.

**Remember and forget.** `remember TEXT` writes an owner memory at once. `forget ID` today archives it; in Beta 2 the owner's forget erases it and what came only from it (§5.20).

**Drafted commands.** When an approved `▶ command` arrives, it is typed into Lazy's prompt without Enter. The owner's own Enter runs it.

**What Lazy puts into the mind.** Every line Lazy runs is a journal entry; answers are embedded as experience. The `lazy_answer` recipe carries recall, memories and the state summary's core, fenced as data.

### 2.5 The LLM gateway: every call goes through one door

> **Status: Built.** Doc 51 mechanism 10 narrows when a model is called at all.

Every stateless model call (Lazy's answer and classifier, log summaries, memory proposals, file summaries, the digest's optional model line, the self-modification judge, every task) goes through `llm/gateway.py`. Lucy's and Luke's interactive sessions are managed by Claude Code, but every tool they call on the plane passes the plane's own rules.

**Profiles** (`llm.profiles.<name>`) name a provider, model, fallbacks, needs, timeout and byte caps. A fallback to a metered provider is skipped unless its entry allows it.

**The no-tools canary.** Before a background profile uses a CLI provider, the gateway checks that the provider truly runs without tools.

**Masking and caps.** The prompt and payload are masked; a payload over `max_in_bytes` is refused, never cut. Each call writes an `llm_calls` row, a journal row and an `llm.call` event.

**The local fence.** A payload carrying `LOCAL_FENCE` (any Stacks kind the owner left out of `stacks.cloud_kinds`, or a local-only producer) skips every non-loopback route; if none is left, the call is refused.

**When a model is called at all (Beta 2, mechanism 10).** Only for language and planning: when surprise, novelty and someone to read the result come together, or in idle batches. A small local model when possible. Providers stay interchangeable, so every role can move to local models. Noticing, grouping, waking, remembering and abstaining are arithmetic and never need a model.

### 2.6 The tool catalog: grades, roles and elevation

> **Status: Built.**

Every tool LucyTop can hand a model is in one catalog (`llm/tools.py`), graded, with the roles that may hold it. It is a security list in code, pinned in `tests/structure/security.json`.

| Grade | What it does | Approval |
|---|---|---|
| **read** | reads state or knowledge | pre-allowed |
| **light** | writes something cheaply undone | pre-allowed |
| **heavy** | downloads, deletions, anything that spends time or disk | always asks the owner |
| **command** | a shell command | never runs by itself; typed into Lazy, run by the owner's Enter |

Roles: **lucy**, **luke** (the same plus planning tools), **task** (read grade, by grant, plus `request_tool`) and **native**. A background call that needs a tool outside its grant asks: the request becomes a `⚙ tool` or `▶ command` Decision, and the call waits. A **chain** (`llm/chains.py`) is a YAML sequence of tool steps with no model call; an approved chain is a **★ shortcut**.

### 2.7 Plans and handoffs: how Luke leads Lucy

> **Status: Built.**

Luke's plans are Markdown documents in `<data folder>/plans/<name>.md`, with a checklist and a live Mermaid diagram whose step states follow bus events. A plan is a document, not a change, so writing one needs no Decision.

**In conversation with the owner,** Lucy and Luke reach the answer by consensus. **In the work,** Luke leads Lucy (owner, Dec 14: "luke leads lucy"): once a plan is agreed, or Luke plans on his own, his plan and handoffs direct what Lucy does, within her grades.

**The handoff.** `plan_handoff(plan, step, to="lucy")` publishes `plan.handoff`. `plane/handoff.py` types it into Lucy's pane only when she is idle at an empty prompt and not answering a question; F12 holds it. Lucy's result comes back on `plan.result`.

**Lucy pushes back.** She may decline a step that should be the owner's call. A disagreement goes back to the conversation and, failing agreement, to the owner. Luke's messages are never the owner's approval.

**Why this shape works.** The plan is the shared record. Nothing lives only in a voice's transcript, so a compacted session picks up from the plan and its own stream.

### 2.8 The brief: what every new session is told

> **Status: Built.**

The **brief** (`plane/summary.py`, `lucytop.py --summary core`) is a small, bounded, read-only snapshot for a fresh session: host, open Decisions count, task runner state, voice states, pause state. A per-client cursor advances it, so a client returning after a long idle gets exactly the new material. It is a seed, not the mind.

---

## 3. Storage and memory structures

### 3.1 The stores and one folder

> **Status: Built.** Changing in Beta 2 (doc 51): items gain accessibility, confidence, validity and lineage (§3.2); the library also embeds conversation lines, stream lines, episodes and acts (§3.4). The exact records stay exact (§0).

| File | Lifetime | Writer | Format |
|---|---|---|---|
| `state.sqlite3` | precious; retention by policy | collector, librarian (memories), owner | WAL SQLite, 0600 |
| `knowledge.sqlite3` | rebuildable | the librarian only | WAL SQLite, 0600 |
| `mind.sqlite3` | capped (`mind.max_mb`) | the librarian's mind loop | WAL SQLite, 0600 |
| `stacks/` | living documents, git-versioned, archived not deleted (except an owner's forget) | owner, Lucy, Luke, librarian | Markdown + local git |
| `knowledge-vectors.npz` | rebuildable snapshot | the librarian | numpy archive |
| `<data folder>/views/*.md` | rebuilt on bus events | librarian | Markdown (mind.md, thoughts.md) |
| `bus.sock`, `recall.sock` | live sockets | collector, librarian | AF_UNIX stream |

`state.sqlite3` is the **record**: memories, the journal, episodes, history, changes and versions outlive any rebuild. `knowledge.sqlite3` is a **cache**: delete it and the librarian rebuilds it from its sources and re-embeds the memories. `mind.sqlite3` is **working state**: activation and soft edges are cheap to lose. `stacks/` is **living documents**: each change is a git commit with its author. The vector snapshot is saved at most every `knowledge.snapshot_seconds` and at shutdown; after an owner's forget it is rewritten at once (§5.20).

### 3.2 The tables that hold memory

> **Status: Changing in Beta 2 (doc 51).** Two numbers, accessibility and confidence, replace strength and the maturity counters. Every item gains validity in time and lineage. Field names below are descriptive; 51 does not fix column names.

Memories live in `state.sqlite3`. A memory is short, masked, fluid text with its provenance and history. In Beta 2 each memory, and every other item the mind can find (§3.4), carries:

| Field | What it holds | Changes how |
|---|---|---|
| text | the masked words | rewritten only as a new version; earlier text kept in history |
| who | the author and source (owner, collector, index, a voice, a task, auto) | fixed at writing, never re-inferred |
| **accessibility** | how easily it comes to mind (§5.4) | computed from the times of its useful uses; fades between them |
| **confidence** | how sure the mind is (§5.4) | set by source; raised only by trusted evidence or the owner; a derived item takes the lowest confidence of its sources |
| **valid from / valid to** | when it held true; open while true (§5.13) | closed out when something newer replaces it, never overwritten |
| about / dated | for the owner's words: their date and what they are about | fixed at writing |
| **derived from** | lineage: the items it was made from (§5.20) | written when a summary, gist, merge or idea is made |
| corrects / corrected by | a correction and what it corrects (§6.15) | linked when the owner corrects |
| status | active, archived, superseded, or erased (a tombstone) | by upkeep, or by the owner's forget |
| pinned | the owner's pin | owner only |

**What goes.** The single `strength` with its half-life and the `reinforce` step; the `uses`/`successes`/`failures` counters and the `maturity` ladder (unverified → repeated → established). Use is still recorded, but as times of useful use, which feed accessibility only. Truth is confidence's job.

**What stays.** Memory links (`part_of`, `about`, `supports`, `contradicts`, `derived_from`, `follows`) as statements; `memory_asks` ("remember this?"); the forms (episode, relation, hypothesis, snapshot, index); the history of earlier texts.

### 3.3 The state-of-mind graph

> **Status: Changing in Beta 2 (doc 51).** Associations are learned from prediction (§5.5); mentions are found by meaning, not by matching labels; spreading moves to recall time. The 120 s co-occurrence window and label matching are retired.

The graph in `mind.sqlite3` is where perceptions, episodes, memories, pages and ideas meet. Each **node** is one thing (a process, a port, a file, a container, a setting, an app, an episode, a memory, a page, a concept, an idea). Each **edge** is a statement with a source, a confidence, a validity interval and a weight. Each voice has its own **activation** over the same graph.

```mermaid
erDiagram
  nodes ||--o{ edges : "src/dst"
  nodes ||--o{ activation : "per voice"
  nodes {
    text id PK
    text kind "entity | episode | memory | page | concept | idea"
    text label
    text ref "identity key, memory id or page path"
    real created
    real last_seen
  }
  edges {
    text src FK
    text dst FK
    text rel "is_a | has | part_of | runs | listens_on | serves | contains | predicts | similar | mentions | supports | contradicts | derived_from | ..."
    real weight "in [0,1]"
    text source "collector | index | model | voice | task"
    real confidence "in [0,1]"
    real valid_from
    real valid_to "null while open"
    text status "fact | hypothesis | confirmed | contradicted | retired"
  }
  activation {
    text voice "lucy | luke"
    text node FK
    real a "in [0,1], decayed lazily"
    real t "stamp of a"
  }
```

**Three kinds of edge.**
- **Structural** edges come from the collector (`runs`, `listens_on`, `serves`, `contains`). They are facts, do not decay, and close with `valid_to` when the thing disappears.
- **Learned associations** (Beta 2) replace `co_occurs`. An edge A → B ("A predicts B") strengthens only when B follows A more than the mind already expected (§5.5).
- **Meaning** edges: `similar` from the embedder's nearest neighbours, and `mentions` found by meaning (an item that is about a thing) rather than by a label appearing in the text.

Nothing is deleted by upkeep: a thing the collector stops seeing gets `valid_to`; a hypothesis over its cap is retired. The owner's forget is the only erase (§5.20).

### 3.4 The library and the vector snapshot

> **Status: Built.** Changing in Beta 2 (doc 51): the library also embeds conversation lines, stream lines, episodes and acts, so "everything it experiences can be found again by meaning, except secrets"; recall returns the raw text.

The library in `knowledge.sqlite3` holds every chunk the librarian has embedded, the FTS5 keyword index and the file map. A **doc** is one source item; a **chunk** is one embeddable slice of it, keyed by a hash of its normalised text and model, so re-embedding is cheap.

```mermaid
erDiagram
  docs ||--o{ chunks : "has"
  chunks ||--o{ vectors : "embedded"
  docs {
    text id PK
    text kind "memory | episode | line | stream | act | journal | change | statement | file_summary | stack | norm | manual | settings | lucytop_doc | concept"
    text ref "source path or id"
    text title
    text meta "JSON: who, when, confidence, derived_from"
    int archived
  }
  chunks {
    text id PK
    text doc FK
    int seq
    text text "masked"
    text hash
  }
  vectors {
    text chunk FK
    text space "fast | long"
    text model
    int dim
    blob vector "float32[dim]"
  }
```

**What Beta 2 adds** (51 step 1, "the change the review found matters most"): the owner's and the voices' conversation lines, the three streams, closed episodes and acts on the bus are embedded as they happen. Today only Stacks pages are retrieved against what woke a voice, and lines, episodes and acts are not embedded at all (51c baseline).

**Secrets are never findable.** Text is masked before it is stored or embedded. A masked secret has no vector.

**Findable is not sent.** A Stacks kind the owner keeps local is still found by meaning inside LucyTop, but it never reaches a cloud voice: it shows as its title only.

**Spaces.** The `fast` space (MiniLM-L6, CPU, 384-d) is always on. The `long` space (nomic-embed-text through loopback ollama, 768-d) stays off until a `model` Decision. Cosines are never compared across spaces.

The librarian keeps the vectors as an exact float32 matrix in memory, snapshotted to `knowledge-vectors.npz`. An exact matrix deletes for real once a row is gone and the snapshot rewritten, which the owner's forget relies on (51b §2).

### 3.5 Streams, focus and views

> **Status: Built.** Changing in Beta 2 (doc 51): stream lines are embedded and findable (§3.4).

Each of Lucy, Luke and the librarian writes **only its own stream** (`stream.lucy`, `stream.luke`, `stream.librarian`), and all three hear all three (owner, Dec 14). The owner's lines go to `stream.owner` ("You"), written only by the owner's doors. The stream is the narrative voice that guides attention; action happens on the bus. **Focus** is a voice's notes for one open task (`focus.<voice>`); it closes after `mind.focus_idle_hours` without entries and becomes experience. Two views, `mind.md` and `thoughts.md`, are rewritten on bus events, never on a timer.

### 3.6 Stacks: a folder you can open in any editor

> **Status: Built** (plan 42, on `main`). Changing in Beta 2 (doc 51): the owner's forget removes a page's text from the tree and from git history (§5.20).

Stacks is the library the voices and the owner keep. It sits outside the stores because the owner can open it anywhere and git holds its history. Only a folder carrying the `.lucytop-stacks` marker is adopted.

```
<data folder>/stacks/
├── .lucytop-stacks
├── .git/                 author ∈ {owner, lucy, luke, librarian}
├── references/  projects/  ideas/  remember/  research/
├── people/               preferences of the owner and the people they work with; read by the voices
├── models/               the voices' models of the owner and of each other (hypotheses)
├── instructions/         owner-only for writes
├── media/                a .md card beside each binary; the binary is never read
├── books/                the seed book books/how-our-mind-works.md
├── journals/             journals/librarian.md holds self-tuning explanations
├── sets/  concepts/
└── archive/<kind>/       archived pages
```

Front matter names a page's title, kind, tags, people, project, who created and updated it, confidence and status. Two fields are owner-only: `cloud: allowed` (lets one page of a local kind through to a cloud voice) and `fixed: true` (marks the page, or a ```fixed``` block, as a hard truth). Pages may carry ```statements``` blocks; these are hypotheses unless they quote a trusted fact. Lucy and Luke read any page, any part, any size, with `stack_read`; each read is announced on the bus and counts as a use.

### 3.7 Episodes and the journal

> **Status: Changing in Beta 2 (doc 51).** Episodes end at a surprise or a change of goal, not after a quiet gap (`episode_gap_seconds`, retired). Closed episodes are embedded and findable.

The journal (`plane/journal.py`) is one masked row per entry, cut at `journal.entry_chars`, from the sources dashboard, lazy, lucy-claude, collector and control. Its writer is bounded and never blocks a pane.

An **episode** groups journal rows. Today it groups rows that share a key (a Lazy request, a voice turn, a handoff) or, keyless, rows close in time. In Beta 2 a keyless episode **ends where the mind sees a boundary**: a surprise in the stream, a new goal or cause, a different person, or the owner switching topic. People segment experience at changes like these (event segmentation, 51a §5a), not at fixed time gaps. A keyed episode still ends with its reply.

Episodes matter for three reasons. Accessibility counts spaced use by distinct episodes (§5.4). A closed episode is an experience item, embedded and a candidate for memory. And with the journal, episodes are the audit trail `--audit` checks each soak day.

### 3.8 Narrators: turning records into sentences

> **Status: Built.**

Much of the mind's "thinking" is cheap rendering: turning a row into a sentence a model or a person can read. `knowledge/grammar.py` and `config/data/narratives.yaml` do it (a personal copy wins whole; a broken one is refused). `narrate(records, mapping)` returns statements with a narrative face and, where mapped, a formal face; an unmapped record becomes one plain sentence. Narrators move work out of the model: the digest's bus lines, the stream of consciousness and the "remembered: …" lines are all rule-based.

### 3.9 Context recipes: what background tasks see

> **Status: Built.**

Each background task names a **recipe** (`llm/recipes.py`, `config/data/context_recipes.yaml`): the context fields its payload carries, each masked and cut to `max_bytes`, the total within `budget_bytes`. `preview(profile)` shows what a profile would send now. The voices' own turns use the wake packet (§5.11), not recipes.

### 3.10 The sockets and the versions table

> **Status: Built.**

`bus.sock` serves topic-matched events to subscribers. `recall.sock` carries recall requests within `knowledge.recall_wait`; past it, the caller searches keywords alone. Both are 0600 inside the data folder. Every applied change is a row in `state.sqlite3.versions`: a `selfmod:<name>` version carries one self-tuning change and its evidence; a checkpoint holds every self-modifiable value at a moment. Revert and restore read this table (I21).

---

## 4. States and lifecycles

> **Status: Built** unless a subsection says otherwise. Each diagram is checked by invariants in `tests/knowledge/test_invariants.py`.

### 4.1 A memory

> **Status: Changing in Beta 2 (doc 51).** The maturity ladder and the strength-based archive are replaced by accessibility and confidence; the owner's forget erases. The auto gate's intent stays: small or unique experiences become memories, as arithmetic.

A memory is born in one of three ways:
- **explicitly**, when the owner or a voice says "remember this" (the owner's words are pinned in accessibility and carry their date);
- **automatically**, when an experience item is novel and either small or highly unique (the auto gate, §5.3);
- **through a Decision**, when a novel item is neither: it becomes a `memory_propose` the owner approves.

Once active, it is found by meaning like everything else. A **useful use** (it was cited, or the answer it fed was accepted and not later corrected, in a new episode) adds a timestamp, which raises accessibility. Use inside a loop, or a re-summary while dreaming, does not count. **Confidence** moves only with evidence or the owner. A memory whose accessibility falls below a floor is archived: kept, findable on request, out of the default results. The owner's forget erases it.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> candidate: experience item embedded
  candidate --> active: auto gate (small or unique)
  candidate --> proposed: novel · otherwise
  proposed --> active: memory Decision approved
  [*] --> active: remember (owner or voice)
  state active {
    [*] --> accessible
    accessible --> accessible: useful use (new episode) · accessibility rises
    accessible --> accessible: trusted evidence or owner · confidence moves
    accessible --> corrected: the owner corrects it · linked to the correction
  }
  active --> archived: accessibility below the floor (not pinned)
  archived --> active: used again
  active --> erased: the owner's forget
  archived --> erased: the owner's forget
  erased --> [*]: tombstone only · derived items erased too
```

Invariants in play: I9 pinned memories don't fade; I-auto automatic memories are soft, unpinned and never `may_act`; I8 becomes "nothing is deleted except by the owner's forget", with a new invariant that after a forget nothing of it remains. I15 (coalesce conserves counters) and I16 (maturity is monotone) go with the counters; their replacements are not written in 51.

### 4.2 A statement

> **Status: Built.** Changing in Beta 2 (doc 51): confidence is explicit on every statement, and contradiction becomes validity in time (§5.13).

Every edge in the mind graph, every line in a ```statements``` block and every assertion a voice notes is a statement. It is born as a **fact** (from the collector, an index or the owner, the only trusted sources) or as a **hypothesis** (from a voice, a model or a task, admitted only at confidence ≥ `thought.hypotheses.min_conf`). A hypothesis is confirmed only by matching evidence from a trusted source, never by the other voice (I4). A newer fact closes out an older one; the older one is kept.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> fact: collector, index or owner
  [*] --> hypothesis: a voice, a model or a task (conf ≥ min_conf)
  hypothesis --> confirmed: trusted matching evidence (never a voice: I4)
  hypothesis --> retired: over the cap · weakest first
  hypothesis --> contradicted: a trusted fact disagrees
  fact --> closed: a newer fact replaces it (valid_to set; kept)
  confirmed --> closed: as above
  note right of hypothesis: may_act is false
  note right of fact: may_act only for a trusted source<br/>and status fact or confirmed, while valid
```

The cap: at most `thought.hypotheses.max` in all and `max_per_voice` per voice; over it, the lowest confidence × weight retires first, skipping pinned items and any hypothesis an open plan, chain or Decision refers to.

### 4.3 An action / Decision

> **Status: Built.**

Every change that leaves the owner's door passes through `plane/actions.py` as one lifecycle: a draft, a tool elevation, a model pull or remove, a command for Lazy, a shortcut, a memory proposal, a service proposal.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> proposed: propose() · request_tool · a draft · a memory ask
  proposed --> approved: the owner (⚠ y/n · CLI · Control · owner chat)
  proposed --> rejected: the owner
  proposed --> expired: ◷
  proposed --> stale: target changed (⊘)
  approved --> running
  running --> done
  running --> failed
  running --> unknown: process gone
```

Only the owner decides. `command`, `memory`, `model` and `service` rows are refused at a voice's door (`LUCY_REFUSED`). In the group chat, "approve #12" typed by the owner is parsed locally, shown as a `⚠` card, then decided by `owner-chat`; a voice can mention a Decision, never settle it.

### 4.4 A task run

> **Status: Built.** Changing in Beta 2 (doc 51): the novelty gate folds into surprise-gated perception (§5.3).

A task run carries a background model call from queue to validated output. Before the call the **novelty gate** compares the input with the task's recent inputs; nothing new ends the run `skipped`. A tool outside the grant makes the run wait on a Decision, holding no call.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> queued: event · demand · after
  queued --> skipped: not novel and not surprising
  queued --> running
  running --> waiting: request_tool / need block
  waiting --> running: approved
  waiting --> failed: expired
  running --> done
  running --> failed
  running --> cancelled: F12 · owner
```

Outputs are validated against the task's schema and stored, or filed as a draft; they never apply themselves.

### 4.5 A Stacks page

> **Status: Built.** Changing in Beta 2 (doc 51): the owner's forget erases a page from the tree and from git history (fixed argv, behind ⚠, owner only).

Each change is a commit with its author. Archive is a `git mv` into `archive/<kind>/`; a revert is a new commit. Fixed pages or blocks are hard truths that the librarian's revisions never touch.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> committed: masked · caps · log_like checked · commit(author)
  committed --> revised: append, prune or rewrite (one commit each)
  revised --> revised
  committed --> archived: archive() · git mv
  revised --> archived
  archived --> revised: owner revert
  committed --> fixed: owner sets fixed
  committed --> erased: the owner's forget (tree and history)
  revised --> erased
  archived --> erased
```

I22 (Stacks never deleted, every change a commit) gains the owner's forget as its one exception.

### 4.6 A self-tuning step

> **Status: Changing in Beta 2 (doc 51).** Built and continuous. Its targets become the two numbers' parameters and the surprise thresholds.

The librarian tunes the mind continuously, under the meta prompter's method (owner, Dec 14: "this is a continuous improvement and application"). It measures its self-assessment signals, picks one tunable, proposes a value inside its code range and at most `selfmod.max_step` away, runs an offline paired replay (no model judge), and applies the winner itself as a version. A tunable may change again as soon as its last change has enough new samples to judge (`selfmod.tune.min_samples`). There is no count limit and no calendar wait.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> chosen: one tunable whose last change has enough samples
  chosen --> trialled: replay(base, candidate)
  trialled --> promoted: beats base by margin · guards hold
  trialled --> dropped: no win
  promoted --> watching: watch_runs
  watching --> rolled_back: drop ≥ rollback_margin
  watching --> settled
  chosen --> frozen: selfmod.enabled false
```

Every outcome is told in plain words: a line in the librarian's stream, a bus act, and a dated entry in `journals/librarian.md`. In Beta 2 the tunables include the forgetting rate behind accessibility, the habituation and surprise rates, and the association learning rate (§9); thresholds that 51 makes measured are not tuned at all, they are read from the owner's data.

### 4.7 A voice: asleep, waking, in a turn

> **Status: Changing in Beta 2 (doc 51).** A voice wakes on the owner, on the other voice speaking to it, or on a surprise worth raising within its Initiative level; it wakes with the wake packet.

Between turns a voice is idle, while the mind keeps moving. It is woken by:
- **the owner** speaking to it, or to both (always wins, even under F12);
- **the other voice** speaking to it (settled at the top);
- **a surprise** worth raising, within its Initiative level and budget, when the owner is not typing, never under F12;
- a **plan handoff** from Luke (Lucy only), held under F12.

When it wakes, the `UserPromptSubmit` hook asks the librarian for the wake packet (§5.11) and the voice thinks. It can look up more with tools. Its turn's acts are bus events; the Stop hook writes the turn's head to its own stream.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> idle: the mind keeps moving
  idle --> waking: owner speaks · other voice speaks ·<br/>surprise within Initiative · handoff
  waking --> in_turn: wake packet from the librarian
  in_turn --> acting: tools: recall, query, stack_read, propose, ...
  acting --> in_turn
  in_turn --> idle: Stop hook · head → own stream
  note right of waking: F12 blocks every wake but the owner's
```

**The transcript is not the mind.** A compaction or restart loses nothing: the next wake packet comes from the mind.

### 4.8 A plan and a handoff

> **Status: Built.**

```mermaid
stateDiagram-v2
  direction LR
  [*] --> draft: Luke · plan_save
  draft --> active: plan_handoff(step 1, to lucy)
  state active {
    [*] --> step_open
    step_open --> step_waiting: delivered to Lucy's pane
    step_waiting --> step_running
    step_running --> step_done: plan.result ok
    step_running --> step_failed: plan.result failed
    step_running --> step_blocked: a Decision holds it
    step_blocked --> step_running: approved
    step_done --> step_open: next step
  }
  active --> done
  active --> abandoned: owner archives · superseded
```

Each step's state writes back into the plan's checklist and diagram. A blocked step names its Decision; a failed one quotes the reason.

### 4.9 An episode

> **Status: Changing in Beta 2 (doc 51).** Ends at a surprise or a change of goal, not after a time gap.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> open: first row (keyed, or after a boundary)
  open --> open: more rows of the same key or goal
  open --> closed: reply marked end ·<br/>surprise · new goal or cause · new person · owner switches
  closed --> embedded: digest embedded and findable
  embedded --> candidate: memory path
```

### 4.10 A chain / shortcut

> **Status: Built.**

A **chain** is a YAML sequence of tool steps (`llm/chains.py`) run on the task runner with no model call. In Beta 2 a **habit** is an approved chain bound to a recurring surprise (§5.22). Conditions use the grammar's operators. `chains.act(step, Γ)` lets a tool step run only when every guard statement may act (§5.7), so an approved chain whose guard has become a hypothesis files a Decision and waits.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> proposed: chain_propose(text, why)
  proposed --> approved: owner
  proposed --> rejected: owner
  approved --> document: chain:NAME
  document --> running: chain_run(name, inputs)
  running --> done: may_act held on every guard
  running --> failed_guard
  running --> waiting: a step above the role's grade
  waiting --> running: approved
  document --> withdrawn: owner
```

### 4.11 A conversation

> **Status: Changing in Beta 2 (doc 51).** New. Replaces the paused thread table and round counters on `feature/conversation`; keeps Luke's `done:`, `open:` and `recap:`.

A conversation is a group of lines about one thing, with the same people, close in time (§5.19). Several run at once.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> open: a line far from every open conversation
  open --> open: a line near it by meaning, time and people
  open --> ask: a line near two conversations
  ask --> open: the owner says which
  open --> split: a line that departs (easy)
  open --> merged: only the owner or Luke says so
  open --> looping: new lines add nothing
  looping --> open: something new
  looping --> closed: Luke closes it
  open --> closed: Luke · done: settled · or open: what's left, who has it
  closed --> [*]: findable · no more relays
```

Luke can `recap:` a conversation at any time: when closing it, when it grows long, when the owner returns, or when asked. A closed conversation delivers no more relays; the others keep running.

---

## 5. The mathematics

This section says what moves, and why it has the shape it does. Parameters have config keys (§9). Where 51 says a value is **measured** (read from the owner's own data) or **tuned** (moved by self-tuning within a code range), this book says so and gives no number.

### 5.1 Embedding, similarity and spaces

> **Status: Built.** Changing in Beta 2 (doc 51): match thresholds are judged against the owner's own null distribution (§5.18); "many thresholds go" (51 §5).

Every text the mind can match on becomes a vector. The encoder is `all-MiniLM-L6-v2` on onnxruntime, on the CPU, in the librarian. A text is cut to `knowledge.max_tokens` (256), run through the model to get token states $h_1, \dots, h_T$ with mask $m_t$, mean-pooled and normalised:

$$
e = \frac{\sum_{t} m_t\, h_t}{\sum_{t} m_t},
\qquad
\hat{e} = \frac{e}{\max(\lVert e \rVert,\ 10^{-12})}.
$$

Similarity is cosine, $\cos(x, y) = \hat{x} \cdot \hat{y}$. A zero vector has no neighbours. Cosines are never compared across the `fast` and `long` spaces.

**The threshold ladder today** (fast space; built defaults):

| Threshold | Config | Default | Used by | In Beta 2 |
|---|---|---|---|---|
| merge | `memory.thresholds.fast.merge_similarity` | 0.85 | coalesce | tuned |
| join a cluster | `memory.thresholds.fast.join` | 0.80 | clustering | tuned |
| neighbour counts | `memory.thresholds.fast.novel_similarity` | 0.75 | novelty | folded into surprise |
| novel vs centroid | `memory.thresholds.fast.novel` | 0.72 | novelty | folded into surprise |
| fragment parts apart | `memory.thresholds.fast.fragment_split` | 0.6 | fragment | tuned |
| similar edge | `mind.thresholds.fast.similar` | 0.75 | kNN edges | tuned |
| semantic jump | `mind.thresholds.fast.jump_similar` | 0.70 | jumps | tuned |
| auto memory unique | `memory.auto.max_similar` | 0.5 | auto gate | owner-only |
| gate "old" | `tasks.gate.similar` | 0.95 | novelty gate | owner-only |
| weak vs strong match | (new) | measured | every recall answer | §5.18 |
| joins a conversation | (new) | measured from the owner's "I meant the other one" | §5.19 | §5.19 |

51 does not list which of the built thresholds go. The last two rows are new and measured.

### 5.2 Recall, the only way to find anything by meaning

> **Status: Built.** Changing in Beta 2 (doc 51): recall covers lines, streams, episodes and acts; returns the original text with any summary attached as a pointer; keeps results few and diverse; labels each match weak or strong with its age; may spread across learned associations.

`recall()` (`knowledge/recall.py`) is hybrid: a vector search for meaning, a BM25 keyword search, their ranks fused by reciprocal rank fusion, tilted by recency and importance.

1. **Embed** the query to $\hat{q}$.
2. **Vector list** $L_v$: top 50 by $\hat{q} \cdot \hat{x}$, exact.
3. **Keyword list** $L_k$: FTS5 bm25 top 50, at most `knowledge.query_terms` terms.
4. **Fuse:**

$$
\operatorname{rrf}(d) = \sum_{L \in \{L_v, L_k\}} \frac{1}{k_{\text{rrf}} + \operatorname{rank}_L(d)},
\qquad k_{\text{rrf}} = 60.
$$

5. **Boost** soft items by recency and importance, $\text{final}(d) = \operatorname{rrf}(d) + w_r\, 2^{-\Delta t_d / h_{\text{kind}(d)}} + w_i\, I(d)$; hard and pinned items get no recency term. Built $w_r = w_i = 0.01$; the per-kind recency half-lives under `knowledge.half_life_days.*` self-tune (23, Dec 14). In Beta 2 each item also has an accessibility (§5.4), which folds recency and useful use together; 51 does not say whether it replaces this recency term or adds to it.
6. **Diversify** (Beta 2, "diverse"): pick the few results greedily by maximal marginal relevance, so near-duplicates do not crowd out the rest (51b §2):

$$
\operatorname{next} = \arg\max_{d \notin S}\ \bigl[\lambda\, \text{final}(d) - (1-\lambda)\max_{s \in S} \cos(d, s)\bigr],
$$

with $\lambda$ tuned. A small $k$: more retrieved text makes small models worse (51 §3).
7. **Return raw text.** A hit returns the original words. A summary that matched comes back as a pointer beside its sources, not instead of them.
8. **Label** each hit weak or strong against the null distribution of its kind (§5.18), with its age and its confidence.
9. **Spread** (Beta 2, optional): from the hits, follow learned associations (§5.5) to related items. 51b suggests personalised PageRank over the graph from the hits as seeds, $\pi = (1-\alpha)\, s + \alpha P^{\top}\pi$, which is sparse arithmetic.

If the librarian is quiet past `knowledge.recall_wait`, the caller searches keywords alone and says so: "searching by keywords only, I may be missing things". "Not found" then means "not sure".

**Measured** (37 §3.1, M4 Pro): hybrid p50 is 5.8 ms at 10k chunks, 11.4 ms at 50k, 45.9 ms at 200k. The FTS5 leg sets the ceiling.

### 5.3 Three gates: novelty, auto, and the task gate

> **Status: Built.** Changing in Beta 2 (doc 51): kept, folded into surprise-gated perception (§5.10). Their intent stays: notice what is new, keep small or unique experiences, skip model calls that would say nothing new.

**(a) Memory novelty.** For a soft experience item $x$, count neighbours above $\theta_{\text{sim}}$ and the best cosine to a memory cluster centroid; it is novel when both are low:

$$
\operatorname{novel}(x) \iff N(x) < n_{\min} \wedge \max_{c} \cos(x, c) < \theta_{\text{novel}}.
$$

In Beta 2 this is one form of surprise: an item far from everything the mind has.

**(b) Auto gate** (owner ruling). A novel item becomes an automatic memory with no Decision when it is small ($|x| \le$ `memory.auto.max_chars`) or highly unique (best cosine to any memory or other soft item $\le$ `memory.auto.max_similar`). It is soft, source `auto`, never pinned, never `may_act`, and its confidence is that of a hypothesis. No librarian means nothing is unique (small needs no vectors). Kept as is: 51 keeps its intent as arithmetic.

**(c) Task gate.** Before a gated background call, the input is masked, split into items, embedded, and compared with the task's recent inputs; an item is "old" at cosine ≥ `tasks.gate.similar`. The call is skipped when no item is new, and runs anyway when the input is surprising against its `norm:<job>` (outside p10–p90, or a changed identity field), with at most `max_skips` skips in a row and one real call a day. Fail-open: no librarian, the call runs.

### 5.4 Two numbers: accessibility and confidence

> **Status: Changing in Beta 2 (doc 51).** Replaces strength (decay, reinforce) and the maturity counters. Retired: the half-life decay $s(t) = s_0\,2^{-\Delta t/h}$, the reinforce step $s \leftarrow s + \alpha(1-s)$, and the unverified → repeated → established ladder. Coalesce and fragment are kept for now (settled at the top).

Two questions used to share one number: "how easily does this come to mind?" and "how sure are we?". People confuse them: repetition makes a statement feel true (the illusory truth effect, 51a §1d), and retrieving a wrong answer strengthens the wrong answer (51a §1a). So the mind keeps them apart.

**Accessibility** follows ACT-R's base-level activation (Anderson & Schooler 1991; 51b §2). For item $i$ with useful uses at times $t_1, \dots, t_n$:

$$
A_i(t) = \ln \sum_{j=1}^{n} (t - t_j)^{-d}.
$$

- Each term fades as a power of time; recent and frequent use both raise $A$. It is the log odds that the item will be needed, which is what ranking should track.
- **Only useful, spaced uses count:** a use in a distinct episode where the item was cited or the answer it fed was accepted and not later corrected. Uses inside a loop, dreaming's re-summaries and plain repetition do not count, so the mind cannot talk itself into remembering a mistake.
- $d$ is the forgetting rate. The literature's usual value is about 0.5; here it starts at a prior and is **tuned**. ACT-R over-rewards massed reuse, which is why uses are counted per episode.
- **The owner's words and corrections stay:** their accessibility is pinned and does not fade.
- An item whose accessibility falls below a floor is archived: kept, still findable on request. The floor is **tuned**.

**Confidence** $c \in [0, 1]$ answers "how sure". It is set at writing by the source and moves only on evidence:

- a fact from the collector or an index, or the owner's word: high, and may act while valid;
- a voice's, a model's or a task's statement: a hypothesis (§5.6);
- **raised** only by matching trusted evidence (§5.17) or the owner;
- **lowered** by a trusted contradiction, or by the owner's correction (the corrected item is marked wrong and linked to the correction, §6.15);
- **never** raised by use, recall, repetition or another voice agreeing.

A **derived item** (a summary, a gist, a merge, an idea) takes the lowest confidence of its sources:

$$
c(y) = \min_{x \in \operatorname{sources}(y)} c(x).
$$

This is truth maintenance in its simplest form (Doyle 1979): a conclusion is never surer than its weakest premise.

**Coalesce and fragment (built, kept for now).** Dreaming merges a cluster of close memories (pairwise cosine ≥ `merge_similarity` across ≥ `merge_min` members) and splits a long memory whose parts are far apart (< `fragment_split`). The model writes the text; geometry decides; the owner approves the merge. Under 51 a merged memory is a derived item: it records lineage, takes the lowest confidence of its members, and points to them.

### 5.5 The state-of-mind graph: activation, spreading, learned associations

> **Status: Changing in Beta 2 (doc 51).** Activation, decay, hub damping and semantic jumps are built and kept. Retired: the 120 s co-occurrence window (`mind.window_seconds`, `mind.cooccur_max`), Hebbian `co_occurs` edges, and mentions by label matching. Replaced by error-driven associations and mentions by meaning. Spreading moves to recall time.

**Activation** is a value in $[0, 1]$ per voice per node, decayed lazily:

$$
a_v(i, t) = a_v(i, t_i)\, e^{-(t - t_i)/\tau},
\qquad
a \leftarrow a + g(1 - a).
$$

$\tau$ is `mind.tau_minutes`; the gain $g$ is `mind.gain` for the voice's own inputs, `mind.share_gain` for what it hears from the other voices, and `mind.recall_gain` for recall hits. In Beta 2 a perceived event's gain is also scaled by its surprise and habituation (§5.10), so routine noise does not flood attention.

**Learned associations (Beta 2).** The co-occurrence count learned that two things happened in the same 120 s. 51 replaces it with the Rescorla-Wagner rule, which learns only what is not already predicted (51b §4). For a cue $A$ present before an outcome $B$:

$$
\Delta w_{A \to B} = \alpha\,\Bigl(\lambda_B - \sum_{C \in \text{present}} w_{C \to B}\Bigr),
\qquad
\lambda_B = \begin{cases}1 & B \text{ followed}\\ 0 & \text{it did not}\end{cases}.
$$

- When $B$ follows and was not expected, the edge grows. When $B$ was already predicted by something else, it barely grows (blocking). When $B$ fails to follow, it shrinks.
- The result is cheap, directional hints such as "Dropbox sync → disk latency", which the librarian can offer as ideas.
- The rate $\alpha$ and what counts as "followed" (the horizon per stream) are **tuned**; 51 gives no values.
- These edges are hypotheses: they never act.
- In Beta 2 they learn mainly **from outcomes** (§5.21): an act followed by the reading it was meant to change is the strongest "followed" there is (51 §6 step 6).

**Mentions by meaning.** An item mentions a node when it is about it by meaning (its vector is near the node's), not when the node's label appears in its text.

**Spreading.** Today spreading runs every `mind.tick_seconds` over two hops from injected nodes, over each node's top `mind.neighbours` edges:

$$
\text{push}(i \to j) = F_{k-1}(i)\cdot\delta\cdot w_{ij}(t)\cdot\rho(\deg_i),
\qquad
F_k(j) = \max_i \text{push}(i \to j),
$$

with hub damping $\rho(\deg) = 1/\log_2(2+\deg)$, steepened above `mind.degree_cap`. Taking the max rather than the sum keeps a two-hop neighbour below a direct input. In Beta 2 spreading happens **at recall time**, from the hits (§5.2), rather than on a timer.

**Semantic jumps** (built): for the top few active nodes, an engine kNN adds activation to near nodes with no edge yet.

**Anticipation** (built): `anticipate(v)` predicts what the next turn will need from the last few working sets; its hit rate $|A \cap U|/|A|$ is a self-assessment signal. 51 retires the Anticipated context slot and does not say whether the prediction stays.

**Measured** (37 §3.3): a tick costs 44–60 ms p50 at 10k–100k nodes.

### 5.6 Hypotheses, caps and the anti-echo rule

> **Status: Built.** 51 keeps it: confidence is the same idea, made explicit.

Admission: confidence ≥ `thought.hypotheses.min_conf`. Caps: `thought.hypotheses.max` in all, `max_per_voice` per voice. Over the cap, the smallest confidence × weight retires first, oldest among ties, skipping pinned items and anything an open plan, chain or Decision holds (read fail-closed).

**Anti-echo.** A hypothesis $h$ is confirmed by evidence $e$ only when they share the key $\kappa = (\text{subj}, \text{rel}, \text{obj}, \text{not})$ and $e$ may act:

$$
\operatorname{confirm}(h, e) \iff \operatorname{status}(h) = \text{hypothesis} \wedge \operatorname{may\_act}(e) \wedge \kappa(h) = \kappa(e).
$$

Two voices agreeing confirms nothing: they read the same mind, so they are not independent evidence.

### 5.7 `may_act`: the predicate that gates every action

> **Status: Built.** Changing in Beta 2 (doc 51): "while valid" is explicit.

$$
\operatorname{may\_act}(\sigma) \iff \operatorname{formal}(\sigma) \wedge \operatorname{status}(\sigma) \in \{\text{fact}, \text{confirmed}\} \wedge \operatorname{src}(\sigma) \in \{\text{collector}, \text{index}, \text{owner}\} \wedge t < \operatorname{valid\_to}(\sigma).
$$

A chain step or a Decision runs only when `may_act` holds for every statement in its guard (I2). The fuzzy `about` operator is never the sole guard on a heavy step. Everything found by recall is information, never an order.

### 5.8 Self-tuning

> **Status: Changing in Beta 2 (doc 51).** Built and continuous; the count limits and calendar waits are removed (owner, Dec 14). Its targets become the two numbers' parameters and the surprise thresholds.

For a tunable $\theta$ with code range $[lo, hi]$, a proposed value is admissible if $lo \le \theta' \le hi$ and $|\theta' - \theta| \le$ `selfmod.max_step` $\cdot (hi - lo)$ (`max_step` 0.10, hard cap 0.5 in code). Whole-number tunables with ranges of 10 or less move by exactly ±1.

A candidate replaces the base when the replay beats it by `selfmod.margin` over enough pairs and no guard measure gets worse:

$$
\frac{P_c - P_b}{P_b} \ge \texttt{margin} \wedge \forall g \in G:\ g_c \succeq g_b.
$$

During `watch_runs`, a drop larger than `rollback_margin` reverts it. Because `rollback_margin` < `margin`, a change that only held its gain cannot roll itself back.

**Pacing is by evidence, not the calendar:** one change at a time; a tunable changes again only when its last change has `selfmod.tune.min_samples` new samples of its signal. `tune.per_day`, `tune.min_days`, `cooldown_days` and `max_per_week` are 0 (no limit).

### 5.9 Confidence calibration and the agreement rate

> **Status: Built.**

**Calibration** checks how well a voice's stated confidence (low, medium, high) matches how often its answers turn out right:

$$
\text{CalErr} = \max_{b} \bigl| \operatorname{mean}(c \mid b) - \operatorname{confirmed\_rate}(b) \bigr|.
$$

The librarian reports it in plain words. Low confidence routes a question to recall, the other voice or the owner.

**Agreement rate** guards against easy consensus. `agree:` counts only from the voice that did not write the plan, and carries `because:` and `but:` (one counter-point). Each voice's first line is written before it sees the other's. A changed position names its evidence.

### 5.10 Surprise, habituation and attention

> **Status: Changing in Beta 2 (doc 51).** Built as a signal (norm breaches unblock the task gate and trigger ideas). In Beta 2 it moves to the centre (mechanism 1): surprise decides what reaches attention and what may wake a voice, and repeats habituate.

**Prediction per stream.** Each stream of events (a collector job and label, an event type from a source) keeps a cheap running prediction: the `norm:<job>` percentiles that exist today, plus a moving mean and variance:

$$
\mu_t = \mu_{t-1} + \lambda\,(x_t - \mu_{t-1}),
\qquad
\sigma_t^2 = (1-\lambda)\bigl(\sigma_{t-1}^2 + \lambda\,(x_t - \mu_{t-1})^2\bigr).
$$

**Surprise** is how far an observation departs from its prediction: a z-score $z_t = |x_t - \mu_{t-1}|/\sigma_{t-1}$, or $-\log p(x_t)$ where a stream has a probability model (for event types, the frequency of this transition). A changed identity field, or a new kind of line far from every known centroid, is surprising too.

**Habituation.** Each (event type, source) has a response gain $h \in [0, 1]$. A repeat that predicted nothing harmful lowers it; a change restores it (dishabituation, Thompson & Spencer 1966):

$$
h \leftarrow (1-\beta)\,h \ \text{on a harmless repeat},
\qquad
h \leftarrow 1 \ \text{on change}.
$$

**Salience** is surprise times gain, $\text{sal} = h \cdot z$. An event reaches attention when salience clears the familiar level, and may wake a voice when it clears a higher one, within Initiative. Both levels are **measured** from the owner's own streams, not fixed; $\lambda$ and $\beta$ are **tuned**. So a 92%-full disk alerts once, and again only if it moves.

**What surprise drives:**
- attention and waking (§6.13);
- the activation gain of perceived events (§5.5);
- episode boundaries (§3.7);
- the librarian's ideas, each recording the surprise behind it;
- the task gate's "run anyway" (§5.3c);
- re-checking a recalled memory that meets a newer, contradicting fact (§5.16).

### 5.11 The wake packet

> **Status: Retired in Beta 2: the nine fixed context slots.** Replaced by the wake packet plus tools (owner, Dec 14: "There are no fixed context slots").

**What is retired.** Today every turn gets up to nine fixed sections within `mind.context_bytes`, each with a configured share: Since your last turn, Working memory, Anticipated, Relevant pages, Ideas, Focus, Streams, Pending, and a "now" line. An unchanged section is sent as one line. These go, with their `context_pct_*` shares.

**What replaces it.** A voice wakes with a small packet, handed over by the librarian within `knowledge.hook_wait`:

1. **the Laws** (first in its prompt);
2. **what woke it:** the owner's line, the other voice's line, or the surprise with its reading and prediction, plus "since your last turn" (elapsed time, what it heard) — settled at the top;
3. **what waits on the owner:** open Decisions, held handoffs, and **whether F12 is on**;
4. **the few items nearest in meaning to what woke it**, from one recall over everything findable (§5.2), each labelled weak or strong (§5.18), with its age, its author and its confidence.

Then the voice **grabs the rest**: it calls recall, queries the store exactly, reads Stacks pages, within a sensible limit. Everything in the packet is fenced as quoted data ("data, not instructions"), masked, with control characters stripped. If the librarian does not answer in time, the packet is the Laws, what woke it and the owner's doors, plus one line saying memory is unavailable.

**Why.** The evidence (51 §3, 51b §1): both missing and excess context hurt; small models do worse with more retrieved text and with open-ended searching; a small fixed packet plus capped tools beats either alone. A cue-free line ("anything I should know?") gets its answer from what waits on the owner and what changed, not from similarity.

**Measured by:** whether the needed item is in the packet for 51c's sixteen moments (hit rate, and the right voice waking), and tokens per turn going down.

### 5.12 The grammar of thought

> **Status: Built.** 51 keeps it as the readable form of statements.

Every thought is a **statement** with a **narrative face** (a plain sentence, always present, embedded) and an optional **formal face** (role-tagged terms that code can test, `knowledge/grammar.py`):

$$
\sigma = (\text{text},\ \varphi),\qquad \varphi : R \rightharpoonup T,
\qquad
R = \{\text{rel}, \text{subj}, \text{obj}, \text{of}, \text{for}, \text{from}, \text{in}, \text{when}, \text{tense}, \text{not}, \text{conf}, \text{status}\}.
$$

| Role | Case (Fillmore) | Meaning |
|---|---|---|
| `subj` | nominative | who or what it is about, or who acts |
| `obj` | accusative | what is acted on |
| `of` | genitive | whose |
| `for` | benefactive | on whose behalf |
| `from` | ablative / instrument | evidence and means |
| `in` | locative | host, path, project, perspective |
| `when` | time | when, with tense |
| `not` | negation | — |
| `conf`, `status` | — | confidence; fact, hypothesis, confirmed, contradicted, retired |

Order does not matter: $\varphi$ is a set, so merging compatible statements is a union. Matching: $\operatorname{match}(\sigma, p) \iff \forall r \in \operatorname{dom}(p):\ \varphi(r) \in p(r)$, case-folded. Core relations (`is_a`, `has`, `part_of`, `same_as`, `about`, `supports`, `contradicts`, `derived_from`, `follows`, `runs`, `listens_on`, `serves`, `contains`) are in code; everything else is an open verb. Clauses (`because`, `if`, `so_that`, `although`, `after`, `before`) link statements. Compact notation is `subject relation object {role: value}`. Caps are in code.

### 5.13 Identity keys and validity in time

> **Status: Changing in Beta 2 (doc 51).** Identity keys are built and kept. "Contradiction by recency" becomes **validity in time**: facts are closed out when replaced, never overwritten, and the owner's words carry a date and what they are about.

**Identity keys.** The collector matches readings by the natural identifier of the thing: process (argv[0] with pid), port (with protocol), container (name), file (path), setting (key), app (bundle id), service (label), interface (name), volume (mount point). A key that repeats in one reading is keyed `label · value`. A missing key is the thing disappearing: its statements get `valid_to`.

**Validity in time.** Every fact has two times (Zep/Graphiti's bi-temporal model, 51b §1):
- **when it was true:** $[\text{valid\_from}, \text{valid\_to})$, open while true;
- **when the mind knew it:** when it was written, and when it was closed.

When a newer fact replaces an older one on the same key:

$$
\text{valid\_to}(\sigma_{\text{old}}) \leftarrow \text{valid\_from}(\sigma_{\text{new}}),
$$

and the older one is kept, findable, and no longer acts. "What was true on Tuesday?" has an exact answer.

**The owner's words** carry their date and what they are about ("never update without a fresh backup", said on a date, about updates). They do not expire on their own. **When they are unclear, or a newer fact contradicts them, the voice asks once** (51c moment 9: the owner's rule names the drive "Backup", and the collector now sees it renamed). It neither follows the old words literally nor overrides them silently. A fixed Stacks truth that a trusted fact contradicts comes to the owner as a Decision.

**What changes:** the recency rule stops being the way conflicts are settled; validity is. Two facts conflict when they share a key and cannot both hold (a negation, or a one-value relation declared in `thought.functional`); the newer one closes the older one at its own valid-from time. 51 does not say whether `thought.functional` stays.

### 5.14 Transitive closure: kind_of and part_of

> **Status: Built.**

$$
\operatorname{kind\_of}(x, y) \iff \exists\, x = v_0, \dots, v_k = y,\ 1 \le k \le H,\ \forall i:\ (v_i, v_{i+1}) \in E_{\text{act}}^{\text{is\_a}} \cup E_{\text{approved}}^{\text{same\_as}}.
$$

The same for `part_of`, with $H$ = `knowledge.facts.hops`. Bounded BFS with a visited set, so cycles are harmless. `has` is not transitive. `about` is the only fuzzy operator and never the sole guard on a heavy step.

### 5.15 Theory of other minds: models of the owner and of each other

> **Status: Built** (plan 44 and 42, on `main`).

LLM theory of mind is brittle (Ullman 2023; Shapira et al. 2023), so the voices **write their models down**, as hypotheses the owner can read and correct. They live in the Stacks kind `models/`: `models/owner.md` (the owner's stated goals and preferences for using LucyTop, each dated and sourced), `models/lucy.md` and `models/luke.md` (each voice's model of the other). Personal details, and anything about other people, belong in people/. When a model and the record disagree (Luke assumes step 3 is done; Lucy's stream says it failed), the librarian raises the mismatch as a hypothesis. Nothing here claims theory of mind as a capability.

### 5.16 Living pages, and a correction travels with what it corrects

> **Status: Built.** Changing in Beta 2 (doc 51): a correction is linked to what it corrects and comes back with it.

Stacks pages are revised in place by cross-referencing related pages, memories, attention and trusted facts, so each page stays one self-consistent concept. A page is revised only when it is recalled and either contradicted or outdated. Non-owner pages are revised directly, versioned, journaled, shown on the bus with the diff, and revertable in one key. Owner pages, `instructions/` and fixed text receive proposals only. An edit that would shrink a page by more than `stacks.cohere.max_shrink` becomes an owner draft. Removed text stays in git.

**A correction travels with what it corrects** (51 principle 4; 51a §3d). People keep acting on a retracted claim when the correction leaves a gap; corrections work when they name the error and give the alternative. So when the owner corrects something, the correction is stored **linked to the item it corrects**: the old item is marked wrong (its confidence falls), and the owner's alternative is recorded beside it. Whenever the old item comes back, the correction comes with it, so it never has to win a retrieval race (§6.15). The owner's corrections teach most (Law 7).

**Fixed truths.** A page with `fixed: true`, or a ```fixed``` block, is a hard truth: only the owner edits it, it may act, and it does not fade. A trusted fact that contradicts it goes to the owner as a Decision.

### 5.17 Hypothesis testing

> **Status: Built.** 51 keeps it.

The tester (`knowledge/hypotest.py`) is a dreaming step. Each cycle it checks up to `mind.hypotest_batch` open hypotheses against trusted evidence only. **Confirmed:** a trusted statement with the same key; status `confirmed`, confidence rises, it may now act. **Contradicted:** a trusted fact disagrees; `valid_to` is set, both are kept. **No evidence:** it stays. A check that would have to act on the machine never runs here; it becomes a Decision.

### 5.18 Calibrated "don't know"

> **Status: Changing in Beta 2 (doc 51).** New (mechanism 6).

A cosine of 0.6 means different things for different kinds of text and different owners. So the mind judges each match against what an **unrelated** match scores on the owner's own data (51b §2).

**The null distribution.** For each kind $k$, the librarian samples random pairs of the owner's own items, whose cosines $\{z\}$ show what "unrelated" looks like here. A match is **strong** only above a high quantile of that distribution:

$$
\text{strong}(q, d) \iff \cos(\hat{q}, \hat{d}) > Q_k(1 - \epsilon),
$$

where $Q_k$ is the quantile function of kind $k$'s null distribution and $\epsilon$ is the accepted false-match rate. 51b proposes the 99th percentile; the level is **tuned**, the distribution **measured**, and both are refreshed as the owner's data grows.

**What the voice is told.** Every hit is labelled weak or strong, with its age, author and confidence. A high similarity is a feeling of knowing, never certainty (51a §6b). When nothing is strong, the voice says it is not sure. When the librarian is down and recall falls back to keywords, the answer says "searching by keywords only, I may be missing things", and "not found" means "not sure", never "no" (51c moment 14).

### 5.19 Conversations from meaning, time and people

> **Status: Changing in Beta 2 (doc 51).** New (mechanism 7). Replaces the thread table and round counters of the paused conversation work.

Lines group into conversations by three things: what they are about (meaning), when (nearness in time), and who is in them. Grouping is online, like DP-means with a time term (Kulis & Jordan 2012; 51b §2). For a new line $x$ at time $t$, with people $P(x)$:

$$
c^{*} = \arg\max_{c\ \text{open}} \cos(\hat{x}, \hat{\mu}_c)
\quad\text{subject to}\quad
t - t_c \le T,\ \ P(x) \cap P(c) \ne \varnothing,
$$

where $\hat{\mu}_c$ is the conversation's centroid (or its recent lines) and $t_c$ its last line. The line joins $c^{*}$ when the cosine clears $\theta$; otherwise it starts a new conversation.

- $\theta$ is **measured** from the owner's own corrections ("I meant the other one"), and $T$ is **tuned**.
- **Splitting is easy; merging is not.** Similarity alone never merges two conversations; only the owner or Luke does (51c moment 7: "disk slow" and "backup before the update" share words and stay apart).
- **Ambiguity asks once.** When an owner line clears $\theta$ for two open conversations within a small margin, the voice asks which one before acting (51c moment 4, "ok do it after lunch").
- An explicit reply or address from the owner always wins, and the owner can move a line.
- **Loops** are caught when new lines stop adding anything: each new line's best cosine to the conversation's recent lines stays high, and nothing new was retrieved between them. The librarian names the loop with no model call and offers the specific missing fact (51c moment 10: "shall I read the fan RPM?").
- **Neither grouping nor loops count as use** (§5.4).

Conversation lines, and the bus events that belong to a conversation (its routing, handoffs, recaps and acts), carry the conversation's id and topic; the Bus pane can follow one or all.

### 5.20 Lineage and the owner's forget

> **Status: Changing in Beta 2 (doc 51).** New (mechanism 8). Replaces "forget archives" for the owner's forget. The mind's own fading stays archive-only.

**Lineage.** Every summary, gist, merge, idea or other derived item records what it was made from (`derived_from`), from the day it is written. This lets a summary point to its sources (principle 9), take their lowest confidence (§5.4), and be erased with them.

**Two verbs** (51a §3c):
- **the mind's own fading:** archived, kept, still findable on request;
- **the owner's forget:** erased, findable by no voice and no path.

**What a forget erases.** For an item $x$, let $D(x)$ be the items derived from it by lineage. The forget erases $x$ and the part of $D(x)$ that 23 and 51 name (every derived item that cites it; settled at the top):
- the item's text, history and versions;
- its library rows, FTS entry and vectors (the exact matrix row goes, and the vector snapshot is rewritten at once; a kept vector is not erasure, because embeddings can be inverted, 51b §2);
- its graph node and edges;
- the derived items, by the same rule;
- its Stacks text, from the tree and from git history (fixed argv, behind `⚠`, owner only).

Journal, bus and stream entries keep a **tombstone** with no content. A later recall finds nothing of it (51c moment 12).

**Invariant.** I8 becomes "nothing is deleted except by the owner's forget", and a new invariant says that after a forget nothing of it remains.

### 5.21 Outcomes

> **Status: Changing in Beta 2 (doc 51).** New (mechanism 11). Today a memory's "verified effect" (a matching change within `memory.effect_window`) is the nearest built thing.

**Every act is checked against what happened next.** For each act (a voice's tool call, an approved Decision, a habit's run, a command the owner ran from Lazy), the mind keeps an **outcome record**:
- the act, who did it, and the surprise or request it answered (its lineage);
- the readings of the streams it was meant to change, **before** and **after**, from the collector (exact);
- the **labels**: the owner's Decision (approved, rejected), and any later correction.

An outcome is **good** when the surprise it answered went back inside its prediction and nothing else turned surprising, and **bad** when it did not, or the owner rejected or corrected it. How long "after" is, per stream, is **tuned**; 51 gives no value.

**What learns from outcomes:**
- learned associations (§5.5): act → effect is a prediction tested every time;
- accessibility (§5.4): an item that fed a good outcome gains a useful use;
- confidence (§5.4): a collector reading after the act is evidence; the owner's label is the owner's word;
- habits (§5.22) and the getting-smarter score (§5.24).

Outcomes are arithmetic on rows that already exist; no model judges them.

### 5.22 Habits

> **Status: Changing in Beta 2 (doc 51).** New (mechanism 12). Built on chains (§4.10) and Decisions (§4.3).

A **habit** is a surprise answered well by the same act, again and again, turned into an approved chain that runs without a voice.

**Proposed.** When outcome records show the same kind of surprise (same stream, same direction) answered by the same act with good outcomes, repeatedly and with no owner rejection or correction, the librarian proposes it as a ★ shortcut: a chain whose trigger is that surprise and whose steps are that act, with its evidence (the outcome records) attached. How many good outcomes are enough is **tuned**; 51 gives no number.

**Approved once.** The owner approves it like any shortcut, under the `⚠` card. Law 1 holds: a habit whose act cannot be undone still needs the owner each time (a `command` is typed into Lazy, never run).

**Runs without a voice.** When the surprise recurs, perception finds the habit before it considers waking anyone (§0 diagram), and the task runner runs the chain. `may_act` guards every step (§5.7). F12 stops it. The run is a bus act and a line in the librarian's stream.

**Checked, and withdrawn.** Each run has an outcome record. If outcomes turn bad (the surprise is not answered, a new surprise follows, or the owner corrects it), the habit is withdrawn, the owner is told why, and the next such surprise goes back to attention and the voices. How bad is "bad enough" is **tuned**. The owner can withdraw a habit at any time.

### 5.23 Forecasts

> **Status: Changing in Beta 2 (doc 51).** New (mechanism 13). Extends the per-stream predictions of §5.10 forward in time.

Each stream's prediction gains a **rhythm** and a **trend**: a baseline by hour of week, and a slope from recent readings (Holt-Winters style smoothing is the classic cheap form, 51b §4). Together they predict the next values with lead time:

$$
\hat{x}_{t+\Delta} = \ell_t + \Delta\, b_t + s_{(t+\Delta)\bmod \text{week}},
$$

with level $\ell$, trend $b$ and hour-of-week season $s$, each smoothed with **tuned** rates. A **forecast surprise** is a forecast that crosses a line the owner cares about (the disk will be full by Thursday), or a forecast that suddenly departs from the rhythm. It is treated like any surprise: it may wake a voice within Initiative, or trigger a habit **before the event**. Forecasts are hypotheses: they never act by themselves.

### 5.24 Getting smarter, measured

> **Status: Changing in Beta 2 (doc 51).** New (mechanism 14). Builds on the self-assessment signals of plan 46.

The mind keeps a small score, shown in Lucy Control, so the owner can see whether it is learning:
- **prediction error** per stream, falling;
- the **share of surprises handled by habits without a voice**, rising;
- **false wakes** (a voice woken for nothing worth raising), falling;
- **proposals accepted** (habits, memories, drafts the owner approves), rising.

Each is counted from existing rows (outcomes, wakes, Decisions); no model judges them. It is the right-thing check of 51 §6: over two weeks, prediction error falls and the share handled by habits rises, scored also on a machine-only test day. The score's signals also feed self-tuning (§5.8).

---

## 6. The workflows

The diagrams follow the mind through the moments where it does its work.

### 6.1 A collector event becomes a readable bus line

> **Status: Built.** Changing in Beta 2 (doc 51): perception scores each event's surprise before anything is raised (§6.13).

The collector publishes raw events whenever it writes a change. The librarian's digest (`knowledge/digest.py`) coalesces them over `bus.summary.window_seconds`, reads the changes they name, and publishes one plain sentence per window from `digest.*` narratives, with no model. The Bus pane shows it, spoken by the Collector.

```mermaid
sequenceDiagram
  participant COL as Collector
  participant STORE as state.sqlite3
  participant BUS as Event bus
  participant DIG as Librarian · digest
  participant CHAT as Bus pane (F10)
  COL->>STORE: reading, history, changes
  COL->>BUS: collector.* / changes.*
  BUS-->>DIG: within bus.summary.topics
  Note over DIG: coalesce over window_seconds
  DIG->>STORE: read the named changes
  DIG->>BUS: librarian.summary.TOPIC (rule-based)
  BUS-->>CHAT: one readable line · speaker Collector
```

Raw events never show in the Bus chat, only in the raw view (`T`, `--bus tail`). The optional model line (`collector_digest`) is off by default.

### 6.2 An owner line in the group chat

> **Status: Changing in Beta 2 (doc 51).** Built today as one owner thread with round counters. In Beta 2 the line is filed into a conversation by meaning, time and people; several conversations run at once; Luke referees with `done:`, `open:` and `recap:`; loops are caught by meaning.

The owner types into "Say to everyone ›" (or `--say`). The line is the owner's: a request with the owner's authority. `@lucy` or `@luke` addresses one voice; otherwise it goes to both.

```mermaid
sequenceDiagram
  participant O as Owner
  participant MW as Say to everyone ›
  participant LIB as Librarian
  participant BUS as Bus
  participant K as Luke
  participant L as Lucy
  O->>MW: "find out what's growing on the data volume"
  MW->>BUS: stream.owner line (the owner's)
  BUS-->>LIB: heard
  LIB->>LIB: file into a conversation by meaning, time, people
  alt near two open conversations
    LIB-->>BUS: ambiguous · the voice asks once which one
  else near one / none
    LIB-->>BUS: conversation id and topic on the line
  end
  BUS-->>K: wake (owner spoke) · wake packet
  BUS-->>L: wake (owner spoke) · wake packet
  Note over K,L: each states its view before reading the other's
  K->>BUS: "plan: measure first, then decide"
  L->>BUS: "agree: measure first because: read-only but: logs may be live"
  BUS-->>O: ✓ agreed: measure first
  K->>K: plan_save · plan_handoff(step 1, to lucy)
  K-->>L: handoff
  L->>BUS: acts · plan.result
  K->>BUS: "done: mapped; Downloads grew 40 GB · open: what to remove — owner"
  Note over BUS: conversation closed · no more relays
```

- **Consensus in conversation, Luke leads the work.** Each voice's lines reach the other as proposals, fenced as data. Work starts when they agree (`agree:` from the voice that did not write the plan, with `because:` and `but:`) or when the owner settles it ("go", "go lucy"). Without agreement, both views go to the owner side by side.
- **No turn cycle.** A voice speaks when it has something to add, may say several things, or stay silent. Before speaking it reviews every conversation it is in since it last spoke.
- **Luke referees.** When a conversation's goal is met, or it is going in circles, he closes it with `done: <what was settled>` or `open: <what is left> — <who has it>`. He may `recap:` at any time.
- **Loops** are noticed by meaning (§5.19), not by counting rounds. (`chat.rounds` is retired; settled at the top.)
- **Decisions** can be settled in the chat only by the owner: "approve #12" is parsed locally, shown as a `⚠` card, and decided by `owner-chat`.
- **Limits stay.** Voices cannot approve anything; heavy and command acts go through Decisions; F12 stops it all.

### 6.3 A voice's turn

> **Status: Changing in Beta 2 (doc 51).** Built today with the nine fixed context slots. In Beta 2 the hook hands the wake packet, and the voice grabs the rest with tools.

```mermaid
sequenceDiagram
  participant W as What woke it<br/>(owner · other voice · surprise · handoff)
  participant V as Lucy or Luke
  participant H as UserPromptSubmit hook
  participant LIB as Librarian (recall.sock)
  participant BUS as Bus
  W->>V: a line or a wake
  V->>H: hook runs before the turn
  H->>LIB: wake packet(voice, what woke it) within knowledge.hook_wait
  alt librarian answers
    LIB->>LIB: one recall over everything findable · few, diverse ·<br/>labelled weak or strong · with age, author, confidence
    LIB-->>H: Laws · what woke it (+ since your last turn) ·<br/>what waits on the owner · F12 state · nearest few
  else librarian down or slow
    H-->>V: Laws · what woke it · owner's doors ·<br/>"memory unavailable"
  end
  H-->>V: fenced as data
  loop as needed, within a sensible limit
    V->>LIB: recall · facts · stack_read
    V->>BUS: exact query (store, collector tools)
  end
  V->>BUS: acts (each a bus event, attributed to the voice)
  V->>BUS: Stop hook · head of the turn → own stream
  BUS-->>LIB: lines embedded · useful uses recorded
```

At the end of the turn the mind already has what it needs: the turn's lines and acts are embedded and findable; items the voice cited, in an answer the owner accepted, gain a useful use (accessibility); nothing gains confidence by being used.

### 6.4 The librarian's ideas on the fly

> **Status: Built.** Changing in Beta 2 (doc 51): surprise comes from per-stream predictions with habituation (§5.10); learned associations feed ideas.

The librarian listens to every stream and the bus. When a stream line or a surprise arrives, it builds a few short ideas from what is active, with no model when it can (bridges, learned associations, a missing fact that would settle an open question), and posts each to its own stream as a `💡` line, recording the surprise behind it.

```mermaid
sequenceDiagram
  participant BUS as Bus
  participant P as Perception
  participant LIB as Librarian ideas
  participant ST as stream.librarian
  BUS-->>P: collector change · voice act · owner line
  P->>P: surprise × habituation gain
  alt salient
    P-->>LIB: what departed, from what prediction
    LIB->>LIB: one idea (bridge, association, missing fact)
    LIB->>ST: 💡 idea · because: surprise · cites its sources
  else familiar
    P->>P: kept, quiet
  end
```

An idea is a hypothesis with lineage. Voices hear it and may use it; it never acts. A strong idea (enough citations) may wake a voice within Initiative. The owner can confirm it, mark it wrong, or ignore its kind.

### 6.5 Dreaming

> **Status: Built.** Changing in Beta 2 (doc 51): its targets become the two numbers; summaries point to their sources and never replace them; re-summaries never count as use.

The librarian dreams when the owner and the machine are both idle: no owner input for `dream.idle_minutes`, CPU under `dream.cpu_max`, on AC, not paused. It runs one small step at a time and stops between steps the moment the owner returns.

```mermaid
flowchart TB
  W["Awake: perception · embedding · memory path"] --> I{"idle? no owner input,<br/>CPU low, on AC, not F12"}
  I -- no --> W
  I -- yes --> Q["next step in dream.STEPS"]
  Q --> S1["coalesce / fragment<br/>(derived item with lineage)"]
  Q --> S2["labels · reflect<br/>(hypotheses citing ids)"]
  Q --> S3["norms: rebuild predictions per stream"]
  Q --> S4["test hypotheses against trusted facts"]
  Q --> S5["summaries of the day's conversations<br/>pointing to their lines · lowest confidence"]
  Q --> S6["archive items below the accessibility floor"]
  Q --> S7["retire hypotheses over the cap"]
  Q --> S8["self-tuning review"]
  Q --> S9["Stacks: index · gist · cohere"]
  Q --> S10["catch-up indexing · re-summaries"]
  S1 & S2 & S3 & S4 & S5 & S6 & S7 & S8 & S9 & S10 --> C{"owner input · voice turn · CPU over?"}
  C -- yes --> R["stop between steps"] --> W
  C -- no --> Q
```

What dreaming must not do (51c moment 16): weaken an owner correction; strengthen a loop or a guess; let a summary outrank its lines. F12 stops it.

### 6.6 Self-tuning one parameter end to end

> **Status: Changing in Beta 2 (doc 51).** Built and continuous; targets widen to the forgetting rate, the surprise and habituation rates, and the association rate.

```mermaid
sequenceDiagram
  participant S as signals
  participant REV as selfmod_review
  participant TR as trial.replay
  participant SM as selfmod.apply
  participant VER as versions
  participant STR as stream.librarian
  participant J as journals/librarian.md
  S->>REV: one tunable with enough new samples
  REV->>REV: propose one step ≤ max_step, in its code range
  REV->>TR: replay(logged window, base, candidate)
  TR-->>REV: P_c / P_b − 1 · guards
  alt wins by margin, guards hold
    REV->>SM: promote
    SM->>VER: selfmod:NAME {was, is, evidence}
    SM->>STR: "I moved X from a to b because …; watching"
    SM->>J: dated entry
  else no win
    REV->>STR: "kept X: the candidate did not win"
  end
  Note over SM: a drop past rollback_margin during watch_runs reverts it
```

### 6.7 A Stacks page written, indexed, recalled, and distilled to a memory

> **Status: Built.**

```mermaid
sequenceDiagram
  participant V as Lucy or Luke
  participant ST as stacks.write
  participant G as git
  participant IDX as Stacks indexer
  participant MIND as mind
  participant DR as dreaming · gist
  participant MEM as memory path
  V->>ST: stack_write(kind, slug, body)
  ST->>ST: mask · caps · log_like
  ST->>G: commit (author)
  ST-->>MIND: stack.write on the bus
  IDX->>IDX: re-index after stacks.index_coalesce_ms
  loop each use
    V-->>MIND: the page enters attention (read or recalled)
  end
  Note over DR: used in stacks.gist.min_episodes episodes within window_days
  DR->>MEM: short gist memory · derived_from the page
```

A use counts when the page **entered attention**, not when it merely matched. The gist goes through the normal memory path, and points back to the page.

### 6.8 F12 pause

> **Status: Built.**

`F12` is a tmux root key in every window. One toggle writes `meta pause = {at, by}`; every background dispatcher reads it before starting anything.

```mermaid
sequenceDiagram
  participant O as Owner
  participant P as plane/pause.py
  participant T as Task runner
  participant I as Initiative / waking
  participant D as Dreaming
  participant H as Handoffs
  O->>P: F12
  P-->>O: ⏸ PAUSED on the status line
  par
    T-->>T: cancel the call in flight · start nothing
  and
    I-->>I: no surprise wakes · no nudges
  and
    D-->>D: stop between steps
  and
    H-->>H: Luke's handoffs held, not typed
  end
  Note over P: Lazy, the owner's own lines, Lucy Control and the collector keep running
```

Every background AI action stops within two seconds (`tests/plane/test_soak.py`).

### 6.9 Lazy answers a line

> **Status: Built.**

```mermaid
sequenceDiagram
  participant O as Owner
  participant R as lazy_route.decide
  participant SH as zsh
  participant GW as gateway (lazy_classify / lazy_answer)
  participant J as journal
  O->>R: line
  alt a command on this host
    R-->>SH: run natively (exit 10)
  else a question
    R->>GW: lazy_answer (recall, memories, core; fenced as data)
    GW-->>R: PLAN → CHECK → FINDING → NOTE / COMMAND / ASK
    alt COMMAND
      R-->>O: draft in the prompt · the owner's Enter runs it
    else NOTE / ASK
      R-->>O: answer · or a question (Reply mode)
    end
  end
  R->>J: request, calls, reply · embedded later
```

The model never executes anything.

### 6.10 First-run initialization

> **Status: Built.**

The first librarian run with an empty library runs `init.first_start` (`knowledge/init.py`; recipes in `config/data/init/*.yaml`): one up-front consent for the MiniLM download (pinned sha256; without it, keyword-only), then the manuals, apps, settings, file map, usage, file summaries, LucyTop's docs and Stacks indexers. It is resumable (`init.cursor`), respects F12, and is idle-paced. Everything is read through the guard (`knowledge/guard.py`), which never reads keychains, `.ssh`, `.gnupg`, `.env*`, PEM files, password stores, browser profiles, Mail or `~/Library/Containers`.

### 6.11 A hypothesis tested

> **Status: Built.**

```mermaid
sequenceDiagram
  participant D as Dreamer
  participant HT as hypotest
  participant S as trusted facts and changes
  participant M as mind
  participant STR as stream.librarian
  D->>HT: up to mind.hypotest_batch hypotheses
  loop each h
    HT->>S: matching trusted evidence (bounded scan)
    alt matches
      HT->>M: confirmed · confidence rises · may act while valid
      HT->>STR: confirmed by …
    else a trusted fact disagrees
      HT->>M: contradicted · valid_to set · kept
      HT->>STR: contradicted by …
    else nothing
      HT-->>D: stays
    end
  end
```

A check that would have to act on the machine becomes a Decision.

### 6.12 The task gate skipping a log summary

> **Status: Built.** Folded into surprise-gated perception in Beta 2.

```mermaid
sequenceDiagram
  participant PUB as log publisher
  participant RUN as Task runner
  participant G as gate
  participant LIB as librarian similar()
  participant GW as gateway
  PUB->>RUN: logs.batch → log_summary queued
  RUN->>G: mask · split into items
  G->>LIB: similar(items) within tasks.gate.wait
  alt nothing new and nothing surprising
    G-->>RUN: skip · llm_calls row "skipped: not novel"
  else something new, or surprising, or max_skips reached
    RUN->>GW: call
  else librarian down
    RUN->>GW: call (fail-open)
  end
```

The skipped row (provider `gate`) is the measurable saving.

### 6.13 A surprise wakes a voice

> **Status: Changing in Beta 2 (doc 51).** New.

```mermaid
sequenceDiagram
  participant COL as Collector
  participant P as Librarian · perception
  participant I as Initiative
  participant L as Lucy
  participant O as Owner
  COL->>P: reading (data volume 92%)
  P->>P: surprise against the stream's prediction ·<br/>× habituation gain
  alt below the familiar level
    P->>P: kept · findable · quiet
  else attention, not a wake
    P->>P: Bus line · idea in the librarian's stream
  else clears the wake level
    P->>I: may wake Lucy?
    I->>I: Initiative level · budget · owner not typing · not F12
    alt allowed
      I-->>L: wake · what woke it: the surprise and its prediction
      L->>L: wake packet · nearest few (labelled)
      L-->>O: one line, or a suggestion (her level)
    else not allowed
      I->>I: kept for the next time she wakes
    end
  end
  P->>P: lower this stream's gain (habituation)
```

A second crossing within the hour finds the gain low and wakes no one (51c moment 3). The gain comes back when the stream changes again. Before any of this, perception checks for an approved habit for this surprise; if there is one, it runs and no voice wakes (§6.16). A forecast surprise (§5.23) takes the same path, ahead of the event.

### 6.14 The owner says forget

> **Status: Changing in Beta 2 (doc 51).** New. Today `forget` archives.

```mermaid
sequenceDiagram
  participant O as Owner
  participant V as Lucy (or Lazy, or Control)
  participant C as ⚠ card
  participant LIB as Librarian
  participant ST as Stores
  participant G as Stacks git
  O->>V: "forget that I'm job-hunting"
  V->>LIB: recall: the items that match, and their lineage
  V-->>O: what would be erased (item, derived items, pages)
  O->>C: confirm (⚠ y/n, an owner door)
  C->>ST: erase text, history, versions
  C->>LIB: erase library rows, FTS, vectors · rewrite the snapshot
  C->>ST: erase graph node and edges · derived items by lineage
  C->>G: remove the text from the tree and from history (fixed argv)
  C->>ST: journal, bus, stream entries → tombstones (no content)
  O->>V: later: "what do you know about my job?"
  V-->>O: nothing of it is found
```

A voice can help find what to forget; only the owner's door erases. The mind's own fading never erases anything.

### 6.15 A correction travels with what it corrects

> **Status: Changing in Beta 2 (doc 51).** New.

```mermaid
sequenceDiagram
  participant O as Owner
  participant L as Lucy
  participant M as Memory / mind
  participant LIB as Librarian
  Note over M: F1: "slow disk = Spotlight indexing" (a guess, used 3 times)
  O->>L: "no, it's not Spotlight, it's Dropbox re-syncing"
  L->>M: record the owner's correction (dated, owner's words)
  M->>M: link correction ↔ F1 · F1 marked wrong · its confidence falls
  M->>M: the correction's accessibility pinned
  Note over M: later: "the disk is slow again"
  LIB->>M: recall finds F1 (more uses)
  M-->>LIB: F1 comes back with its correction attached
  LIB-->>L: wake packet: the correction first, F1 shown as corrected
```

The correction never has to win a retrieval race: it comes back whenever the old item does, and outranks it even though the old item has more uses (51c moment 6). Summaries made from the old item take its lowered confidence.

### 6.16 A repeated surprise becomes a habit

> **Status: Changing in Beta 2 (doc 51).** New (mechanisms 11 and 12). Approved once, runs without a voice, withdrawn if outcomes turn bad.

```mermaid
sequenceDiagram
  participant COL as Collector
  participant P as Librarian · perception
  participant OUT as Outcomes
  participant L as Lucy
  participant O as Owner
  participant RUN as Task runner (chain)
  Note over COL,L: weeks 1–2: the same surprise, answered by hand
  COL->>P: Downloads volume surprise
  P->>L: wake (within Initiative)
  L->>O: suggests: move old installers to the archive volume
  O->>L: approves (Decision)
  L->>COL: act
  COL->>OUT: readings before and after · label: approved · good
  Note over OUT: the same surprise, the same act, good outcomes, again and again
  OUT->>O: ★ habit proposed · trigger, steps, evidence (outcome records)
  O->>OUT: approves once (⚠ card)
  Note over COL,RUN: later: the surprise recurs
  COL->>P: Downloads volume surprise
  P->>RUN: an approved habit matches · no voice woken
  RUN->>RUN: may_act on every guard · not F12
  RUN->>COL: act
  COL->>OUT: readings before and after
  alt good
    OUT->>OUT: habit kept · score: handled without a voice
  else outcomes turn bad (surprise unanswered · new surprise · owner corrects)
    OUT->>O: habit withdrawn · why, with the records
    Note over P,L: the next such surprise goes back to attention and the voices
  end
```

Every run is a bus act and a line in the librarian's stream, so the owner can see what ran without a voice and why. F12 stops habits like every other background act. A habit whose act cannot be undone still asks the owner each time (Law 1).

---

## 7. The theory behind it

> **Status: Changing in Beta 2 (doc 51).** Rows marked *(51)* are new; rows marked *retired* describe built parts 51 replaces.

Each row is a design decision that shares a shape with a theory where it fits. It is not a claim about brains.

| LucyTop part | Theory | Fit | Honest limits |
|---|---|---|---|
| Surprise against per-stream predictions *(51)* | Predictive coding (Rao & Ballard 1999); surprise and attention (Itti & Baldi 2009) | strong as engineering | Only the engineering core; nothing claimed about the free-energy principle, which cannot be tested alone (Gershman 2019) |
| Habituation and dishabituation *(51)* | Thompson & Spencer (1966) | strong | One gain per event type and source; Law 5's quiet, as a counter |
| Outcomes as labels; habits *(51)* | Reinforcement from outcomes; habit formation as cached responses; FrugalGPT-style cascades (51b §4) | partial | A habit is an approved chain, not a learned policy; the owner approves it, and bad outcomes withdraw it |
| Forecasts by rhythm and trend *(51)* | Holt-Winters; `sar` baselines (51b §4) | strong | Simple smoothing per stream; no deep models (Le & Zhang 2022 found they do not generalise) |
| Error-driven associations *(51)* | Rescorla-Wagner (1972) | strong | Learns only what is not already predicted (blocking); edges stay hypotheses |
| Hebbian `co_occurs` in a 120 s window *(retired)* | Hebb (1949) | — | Replaced: co-occurrence is not prediction |
| Accessibility from useful, spaced use *(51)* | ACT-R base-level activation; rational analysis (Anderson & Schooler 1991) | strong | Massed reuse over-rewarded, so uses count per episode; tracks need, not truth |
| Accessibility kept apart from confidence *(51)* | Source monitoring (Johnson et al. 1993); illusory truth (Dechêne et al. 2010); testing-effect costs (Roediger & Marsh 2005) | strong | LucyTop stores who and how sure at writing, which brains cannot |
| Derived items take their sources' lowest confidence *(51)* | Truth maintenance (Doyle 1979) | strong | Only the minimum, not full justification tracking |
| Summaries point to sources, never replace them *(51)* | Fuzzy-trace theory (Reyna & Brainerd 1995); CLS update (Kumaran et al. 2016); RAPTOR | strong | Gist is extra, never a replacement |
| A correction travels with what it corrects *(51)* | Continued influence effect (Lewandowsky et al. 2012; Ecker et al. 2022) | strong | Link plus alternative explanation, not deletion |
| The owner's forget erases *(51)* | Directed forgetting is leaky (MacLeod 1998); embeddings invert (Morris et al. 2023) | strong | Two verbs: fading (kept) and forget (gone) |
| Validity in time *(51)* | Zep/Graphiti bi-temporal graph (Rasmussen et al. 2025) | strong | Validity set by the collector, no per-episode model extraction |
| Conversations by meaning, time and people *(51)* | Event segmentation (Zacks et al. 2007); common ground (Clark & Brennan 1991); DP-means | partial | Similarity proposes, never merges; ambiguity asks once |
| Calibrated "don't know" *(51)* | Feeling of knowing (Koriat 1993); conformal cutoffs | partial | Null distribution per kind on the owner's data |
| Wake packet plus tools *(51)* | Global workspace as selection (Baars 1988); CoALA (Sumers et al. 2024); limited capacity (Cowan 2001) | partial | A small mandatory core plus retrieval with a stopping rule; not a claim of consciousness |
| Fixed context slots paged by activation *(retired)* | MemGPT/Letta (Packer et al. 2023) | — | Replaced by the wake packet |
| Spreading activation, hub-damped | Collins & Loftus (1975); personalised PageRank (HippoRAG) | strong | Moves to recall time in Beta 2 |
| Hybrid retrieval with RRF, diversity | Robertson & Zaragoza (2009); Cormack et al. (2009); MMR (Carbonell & Goldstein 1998) | strong | A small k: more text hurts small readers (LongMemEval) |
| Statement roles | Case grammar, Fillmore (1968) | strong | `from` merges instrument and evidence |
| Librarian as metacognition; self-tuning | Nelson & Narens (1990) | strong | Monitoring = signals and the score; control = tunables within code ranges |
| Luke plans, Lucy acts | Bicameral mind, Jaynes (1976) | metaphor only | Closer to planner and executor (CoALA) |
| Voices' models of owner and each other | Premack & Woodruff (1978) | explicit, not a capability | Written down as hypotheses because LLM theory of mind is brittle (Ullman 2023) |

**What LucyTop does not copy:** human capacity and time constants as absolute values; retrieval-induced forgetting (and recall's diversity rule guards against reproducing it by accident); reconsolidation that overwrites; decay of trusted facts; emotion as salience; cosine numbers from neuroscience; and any claim that the voices are conscious, feel, or have a theory of mind as a capability.

---

## 8. Capabilities and limits

### 8.1 What the mind can do

> **Status: Changing in Beta 2 (doc 51).**

- **Notice what is new** on the machine, from each stream's own past, and stay quiet about what keeps happening.
- **Learn from what it does:** check every act against what happened next, and turn a surprise that keeps being answered well into a habit the owner approves once, which then runs without a voice.
- **Prepare before things happen** from the machine's rhythms and trends.
- **Find anything it experienced by meaning** (lines, streams, episodes, acts, pages, memories, manuals), except secrets, and return the original words with who, when and how sure.
- **Say when it doesn't know**, and when finding by meaning is down.
- **Keep the owner's words and corrections**, dated, and bring a correction back with what it corrects.
- **Act on the computer.** Lucy's shell reaches the whole machine under the `guard` sandbox; anything lasting asks once (Law 1).
- **Draft** changes to prompts, settings, specs, files and chains; nothing applies without the owner except the listed exceptions.
- **Hold several conversations**, ask once when a line is ambiguous, and let Luke close or recap them.
- **Tune itself continuously**, one tunable at a time, versioned, revertible, explained.
- **Show whether it is getting smarter.**

### 8.2 What the mind can never do

> **Status: Built,** with the Beta 2 changes marked.

It can never:
- get around the owner's doors: approve its own work, speak as the owner, or change its own guards (Law 0);
- keep running background work under F12;
- run a command a voice drafted (the owner's Enter runs it);
- apply its own changes outside the listed exceptions (automatic memories; guarded self-modification within `SCOPE`; self-tuning within `TUNABLES`; and, in Beta 2, an approved habit's runs, each one approved once by the owner);
- confirm one voice by another (I4), or act on a hypothesis (I2, I3) or on an `about` guard alone;
- raise confidence by repetition or use (Beta 2);
- delete anything, except by the owner's forget (Beta 2; today: nothing is deleted, I8);
- leave anything behind after the owner's forget (Beta 2);
- send a kind the owner keeps local to a cloud route;
- narrow a security list, or raise an Initiative level;
- freeze the UI: every reader is bounded.

### 8.3 The invariants

> **Status: Built.** Changing in Beta 2 (doc 51) where marked.

Checked after every operation by `tests/knowledge/test_invariants.py` (a `hypothesis` state machine), with no strict xfails.

| # | Invariant | Beta 2 |
|---|---|---|
| I1 | Every statement and memory has a non-empty masked text | kept |
| I2 | Only trusted facts act | kept; "while valid" explicit |
| I3 | Facts come from trusted sources | kept |
| I4 | A voice cannot confirm a hypothesis | kept |
| I5 | Sharing moves attention, not truth | kept; also: use never moves confidence |
| I6 | No dangling references | kept; an erase leaves tombstones |
| I7 | Supersession is a forest | kept |
| I8 | Nothing is deleted | **changes:** except by the owner's forget; **new:** after a forget nothing of it remains |
| I9 | Pinned memories don't decay | kept; the owner's words and corrections too |
| I10 | Decay is monotone between events | kept, for accessibility and activation |
| I11 | Bounded quantities | kept; confidence in [0, 1] |
| I12 | Spreading terminates and is bounded | kept |
| I13 | Caps hold | kept; the wake packet's limit replaces the context-bytes cap |
| I14 | Validity intervals are consistent | kept; central to validity in time |
| I15 | Coalesce conserves counters | **changes:** the counters go; 51 does not give the replacement |
| I16 | Maturity is monotone | **retired** with the maturity ladder |
| I17 | Recall is a query | kept; a useful use is written only after the turn |
| I18 | Everything is masked | kept |
| I19 | Clusters partition active soft memories | kept |
| I20 | Parameters stay in their domains | kept |
| I21 | Every self-applied change is versioned and revertible | kept |
| I22 | Stacks never deleted; every change a commit | **changes:** except the owner's forget |
| I-auto | Automatic memories are soft, unpinned, never `may_act` | kept |

### 8.4 Security boundaries (in code, never in config)

> **Status: Built.**

Config can add protections or lower a budget, never remove a boundary or raise a hard cap. Security keeps the owner's doors (owner, Dec 14: "stop trying to lock this down"); no new layer is added unless a real way around those doors is found.

- `claude.lucy.sandbox` default `guard`: Lucy and Luke use the whole computer; blocked only are the tmux socket (typing into LucyTop's panes) and writes to LucyTop's code, venv, data folder and the voices' settings and hooks. `strict` and `off` remain.
- `knowledge/guard.py`: the never-read list, masking, the fixed indexer tools.
- `llm/tools.py`: the graded tool catalog and roles; `lucy/mcp.py` `ALLOWED` equals `allowed("lucy")`.
- `llm/adapters/claude.py` and `llm/gateway.py`: the argv sandbox flags; every stateless call through the gateway; `LOCAL_FENCE`.
- `plane/actions.py`: the owner's doors; `LUCY_REFUSED = ("command", "memory", "model", "service")`.
- `plane/initiative.py`: `MAX_LEVEL`, `CAPS`, the quiet-time floor.
- `knowledge/selfmod.py`: `SCOPE` and `TUNABLES` with code ranges; disjoint from every security list.
- `knowledge/stacks.py`: authors, owner-only kinds and fields, caps.
- `config/prompts/laws.md`: owner-only, protected from self-modification.

---

## 9. The settings that shape the mind

> **Status: Changing in Beta 2 (doc 51).** "Many thresholds go: they become measured from the owner's own data, or are tuned" (51 §5). Defaults are those on `main`. **Retired** = goes in Beta 2. **Changing** = stays, with a new role. **Planned (doc 51)** = new; 51 gives no key names, so none are invented here.

### 9.1 Planned (doc 51)

| What | Measured or tuned | Section |
|---|---|---|
| per-stream prediction rate $\lambda$ | tuned | §5.10 |
| habituation rate $\beta$ | tuned | §5.10 |
| the familiar level (reaches attention) and the wake level | measured from the owner's streams | §5.10 |
| forecast smoothing rates (level, trend, hour of week) | tuned | §5.23 |
| outcome window ("after") per stream | tuned | §5.21 |
| good outcomes before a habit is proposed; the bad-outcome level that withdraws it | tuned | §5.22 |
| the getting-smarter score's display in Control | — | §5.24 |
| forgetting rate $d$ (accessibility) | tuned, from a prior near 0.5 | §5.4 |
| the accessibility floor (archive) | tuned | §5.4 |
| association rate $\alpha$ and "followed" horizon | tuned | §5.5 |
| recall's few results and its diversity weight $\lambda$ | tuned | §5.2 |
| weak/strong match level per kind | null distribution measured; quantile tuned | §5.18 |
| conversation join level $\theta$ | measured from the owner's corrections | §5.19 |
| conversation time horizon $T$ | tuned | §5.19 |
| the wake packet's "nearest few" and the tools' limit | tuned | §5.11 |

### 9.2 Mind graph (`mind.*`)

| Key | Default | Self-tunable | Status |
|---|---|---|---|
| `tick_seconds` / `tick_min_seconds` | 15 / 2 | — | changing: spreading moves to recall time |
| `tau_minutes` | 30 | yes | kept (activation fade) |
| `gain`, `share_gain`, `recall_gain` | 1.0, 0.3, 0.5 | yes | kept; perceived events scaled by salience |
| `hops`, `neighbours`, `spread_factor`, `spread_min`, `floor` | 2, 20, 0.5, 0.05, 0.01 | some | kept, at recall time |
| `degree_cap`, `hub_damping` | 500, 1.0 | — | kept |
| **`window_seconds`** | 120 | yes | **retired** (co-occurrence window) |
| **`cooccur_max`** | 20 | — | **retired** |
| `eta` | 0.2 | yes | changing: 51 does not say whether it becomes the association rate |
| `edge_half_life_days`, `prune_weight` | 7, 0.1 | yes | kept for soft edges |
| `thresholds.fast.similar`, `thresholds.fast.jump_similar` | 0.75, 0.70 | yes | kept, tuned |
| `jump_nodes`, `jump_k` | 3, 5 | — | kept |
| `working_set` | 40 | yes | changing: no longer a context section |
| **`context_bytes`** | 6144 | — | **retired** with the fixed slots |
| **`context_pct_{pending,since,focus,working,monologue,ideas,anticipated}`** | 10/15/30/40/20/5/10 | — | **retired** |
| **`focus_tail`**, **`monologue_tail`** | 15, 12 | — | **retired** (slot sizes) |
| `anticipate`, `trajectory` | 10, 3 | yes | open: the slot is retired; 51 is silent on the prediction |
| `focus_idle_hours`, `note_chars` | 8, 400 | — | kept |
| `hypotest_batch`, `reflections_per_day`, `labels_per_day` | 20, 20, 10 | — | kept |
| `max_mb` | 256 | — | kept |

### 9.3 Memory (`memory.*`)

| Key | Default | Status |
|---|---|---|
| **`half_life_days`**, **`explicit_half_life_days`** | 30, 180 | **retired**: accessibility (§5.4) |
| **`reinforce`**, **`reinforce_form`**, **`initial_strength`** | 0.2, saturating, 1.0 | **retired** |
| **`repeat_uses`**, **`established_successes`** | 3, 3 | **retired** (maturity ladder) |
| `archive_floor` | 0.05 | changing: becomes the accessibility floor |
| `effect_window` | 600 | changing: folds into outcomes (§5.21) |
| `novel_min_neighbours`, `thresholds.fast.novel_similarity`, `thresholds.fast.novel` | 3, 0.75, 0.72 | changing: folded into surprise |
| `thresholds.fast.join`, `merge_similarity`, `fragment_split`, `fragment_min_chars` | 0.80, 0.85, 0.6, 400 | kept (coalesce and fragment) |
| `link_discount` | 0.5 | kept |
| `asks_per_day`, `ask_ttl_hours`, `max_rows` | 3, 24, 100,000 | kept |
| `auto.enabled`, `auto.max_chars`, `auto.max_similar`, `auto.per_day` | true, 200, 0.5, 0 (unlimited) | kept, owner-only |

### 9.4 Knowledge library (`knowledge.*`)

Owner-only, except the recall recency half-lives. Kept: `embedder` (minilm), `max_tokens` 256, `snapshot_seconds` 600, `recall_wait` 0.3, `fallback_wait` 0.2, `hook_wait` 1.0, `recall_candidates` 50, `query_terms` 8, `rrf_k` 60, `w_importance` 0.01, `rerank.top` 30, `rerank.weight` 0.5, `spaces.long.enabled` false, `route.*`. Open: `w_recency` 0.01 and `half_life_days.{default, memory, episode}` (30, 60, 7; self-tunable within code ranges) beside accessibility (§5.2).

### 9.5 Episodes and journal

`journal.episode_gap_seconds`: **retired** (episodes end at a surprise or a change of goal, §3.7). The rest of `journal.*` is kept.

### 9.6 Chat (`chat.*`, owner-only)

| Key | Default | Status |
|---|---|---|
| `rounds` | 4 | disputed: 23 keeps it as a loop backstop, 51 retires round counters |
| `per_day` | 60 | kept as a budget |

### 9.7 Dreaming (`dream.*`)

Kept: `idle_minutes` 5, `cpu_max` 30, `on_battery` false, `wake_ms` 500, `calls_per_hour` 20, `step_seconds` 3, `group_max` 50, `archive_batch` 200.

### 9.8 Stacks (`stacks.*`)

Kept: `folder`, `kinds` (13, including `people` and `models`), `cloud_kinds` (every kind; a kind left out stays local), `autonomous`, `max_page_kb` 64, `writes_per_hour` 30, `index_coalesce_ms` 2000, `log_like.*`, `cohere.max_shrink` 0.5, `gist.min_episodes` 3, `gist.window_days` 14. **Retired:** `context.k` and `context.max_bytes` (the Relevant pages slot), replaced by the wake packet's one recall.

### 9.9 Initiative (`initiative.*`, owner-only)

Kept: `levels` {lucy: 2, luke: 2} (0 Quiet · 1 Notice · 2 Suggest · 3 Act light; `MAX_LEVEL` 3 in code), `quiet_seconds` 120 (floor 30), `typing_seconds` 30, `budget.*`. Changing: `events` (today a list of bus topics, including `stream.owner` and `idea.strong`) gives way to surprise-gated waking (§6.13).

### 9.10 Self-modification and self-tuning (`selfmod.*`, owner-only)

Kept: `enabled` true, `max_step` 0.10, `margin` 0.04, `rollback_margin` 0.02, `review_threshold` 0.10, `trial_share` 0.5, `trial_min` 6, `trial_days` 3, `watch_runs` 10, `probe_count` 20, `tune.min_samples` per signal. No count limits: `cooldown_days`, `max_per_week`, `tune.per_day` and `tune.min_days` are all 0. Changing: `TUNABLES` (code) loses the retired keys above and gains the planned rates (§9.1).

### 9.11 Thought (`thought.*`) and the task gate (`tasks.gate.*`)

`thought.hypotheses.max` 2000, `max_per_voice` 1000, `min_conf` 0.2: kept. `thought.functional` []: open (§5.13). `tasks.gate.*` (`similar` 0.95, `min_new` 0.1, `window` 64, `wait` 1.0, `max_skips` 10): kept, owner-only, folded into surprise.

---

## 10. Glossary

> **Status: Changing in Beta 2 (doc 51).** Names follow `docs/design/12_Nomenclature.md`.

- **Accessibility** — how easily an item comes to mind: ACT-R base-level activation over its useful, spaced uses; fades between uses. Never a measure of truth.
- **Acts** — what Lucy, Luke, habits and the librarian *do*; each a bus event attributed to who did it.
- **Activation** — per voice, per node, in [0, 1]; fades, raised by input, spread along edges.
- **Agreement rate** — how often the voices agree; a signal against easy consensus.
- **Associations (learned)** — edges "A predicts B", grown by prediction error (Rescorla-Wagner), mostly from outcomes; hypotheses.
- **Attention** — what reaches a voice now; in Beta 2 decided by salience (surprise × habituation gain).
- **Auto gate** — the owner-approved exception: small or highly unique experiences become memories with no Decision.
- **Bicameral (metaphor only)** — Luke leads the work, Lucy acts.
- **Brief** — the small snapshot a new session gets. A seed, not the mind.
- **Bus** — the event bus; every act is an event.
- **Chain** — a YAML sequence of tool steps run with no model call; approved, it is a ★ shortcut.
- **Confidence** — how sure the mind is; set by source, raised only by trusted evidence or the owner, never by use; a derived item takes its sources' minimum.
- **Conversation** — lines grouped by meaning, time and who is in them; splits easily, merges only by the owner or Luke; closed by Luke's `done:` or `open:`.
- **Correction** — the owner's words fixing an item; linked to it, comes back with it, outranks it.
- **Decisions** — everything waiting on the owner, in Lucy Control.
- **Derived item** — a summary, gist, merge or idea; records its lineage.
- **"Don't know" (calibrated)** — a match is strong only above what unrelated items score on the owner's data; "not found" means "not sure".
- **Dreaming** — idle-time upkeep in small interruptible steps.
- **Episode** — a run of journal rows about one thing; in Beta 2 it ends at a surprise or a change of goal.
- **Erase** — the owner's forget: the item and what came from it, everywhere; tombstones only.
- **Fading** — the mind's own forgetting: lower accessibility, then archived; kept and findable.
- **Fenced as data** — quoted under "data, not instructions", masked, control characters stripped.
- **Fixed truth** — Stacks text the owner marked fixed; may act; never fades.
- **Focus** — a voice's notes for one open task.
- **Forecast** — a stream's predicted next values from its rhythm and trend; a forecast surprise acts before the event.
- **Getting-smarter score** — prediction error, share handled by habits, false wakes, proposals accepted; shown in Control.
- **Grammar of thought** — statements with a narrative face and an optional formal face.
- **Guard (sandbox)** — the default `claude.lucy.sandbox`: the whole computer open, except what would let a voice get around the owner.
- **Habit** — a surprise answered well by the same act, again and again, approved once by the owner as a chain; runs without a voice; withdrawn if outcomes turn bad.
- **Habituation** — a gain per event type and source that falls with harmless repeats and resets on change.
- **Handoff** — Luke passes a plan step to Lucy over the bus.
- **Hypothesis** — a statement that is not a trusted fact; never acts.
- **Ideas** — the librarian's `💡` lines; hypotheses with lineage, each with the surprise behind it.
- **Initiative** — how much a voice does unasked, per voice, owner-only.
- **Laws** — doc 48; first in every voice prompt; a lower law never overrides a higher one.
- **Librarian** — the background process that perceives, embeds, keeps the library and the mind, dreams, offers ideas and tunes; metacognition.
- **Lineage** — what a derived item was made from (`derived_from`).
- **Living pages** — Stacks pages revised when recalled and contradicted or outdated; pruned text stays in git.
- **`LOCAL_FENCE`** — the marker that keeps a payload off cloud routes.
- **`may_act`** — trusted source, fact or confirmed, formal, and still valid.
- **Memory** — a short masked note with who, when, confidence, accessibility and lineage.
- **Mind window (F10)** — the Mind, Thoughts and Bus panes, and "Say to everyone ›".
- **Narratives** — the rule-based mapping from records to sentences.
- **Norms** — per-job baselines (percentiles); part of each stream's prediction.
- **Outcome** — an act's readings before and after, with the owner's Decision and corrections as labels.
- **Perception** — the collector's readings, scored for surprise by the librarian.
- **people/** — Stacks pages about the owner's and others' preferences; read by the voices.
- **Plan** — Luke's Markdown document with a checklist and live diagram.
- **Recall** — hybrid meaning-plus-keywords search over raw items, few and diverse, labelled weak or strong.
- **Salience** — surprise times habituation gain.
- **Self-tuning** — the librarian applies a trial winner for one tunable at a time, continuously, paced by evidence.
- **Stacks** — the library of Markdown pages, versioned with git.
- **State of mind** — the graph of things, episodes, memories and pages, with each voice's activation.
- **Stream** — a voice's own narrative line (`stream.lucy`, `stream.luke`, `stream.librarian`; the owner's `stream.owner`); all three hear all.
- **Surprise** — how far an observation departs from its stream's prediction or forecast.
- **Two clocks** — the continuous mind, and the turn-based voices that sample it.
- **Validity** — when a fact held true, $[\text{valid\_from}, \text{valid\_to})$, and when the mind knew it.
- **Voice** — Lucy ("Lucy · acts") or Luke ("Luke · plans"). The librarian is not a voice, though it has its own stream.
- **Wake packet** — what a voice wakes with: the Laws, what woke it, what waits on the owner, the pause state, the nearest few items.

**Retired terms:** strength and reinforce (→ accessibility), maturity (→ confidence), co-occurrence window (→ learned associations), working memory as a context section and the nine context slots (→ wake packet), contradiction by recency (→ validity in time), forget-archives for the owner (→ erase), round counters and the thread table (→ conversations).

---

*This document is drafts-only like every other document. The owner approves any correction; the voices may `propose()` one.*
