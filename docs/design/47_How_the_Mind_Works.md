# 47 · How LucyTop's mind works

*Dec 14 2026. The complete, readable account of the mind at Beta 2: what it is, what it is made of, where it lives, how it moves, and the mathematics that drives it. Written for the owner, and for any engineer who inherits the code.*

**Sources, and which wins.** `docs/design/23_Direction_Decisions.md` is the source of direction and overrides every other doc; `CLAUDE.md` is the code map. Beyond those: 26 (knowledge library), 32 (grammar of thought), 33 (mathematics), 41 (Stacks and Initiative), 43 (the executive anchor), 44 (readable mind), 45 and 45a/45b (metacognition, parameters, theory-of-mind check), 46 (self-tuning plan), 42 (Stacks plan), 31 (the control-plane paper for style), 12 (nomenclature), 34 (model servers), 37 (performance), 38 (model routing). Where they conflict, doc 23 wins; config on `main` wins over a plan's stated default; the built form in code (checked by `tests/knowledge/test_invariants.py`) is the truth. All config paths in this document are relative to the repo; all code paths are under `src/lucytop/`.

**Commit anchors** (read for this document, Dec 14 2026):
- `main`: 9104caf (`docs(43): vision gains the bicameral-mind and metacognition goal`).
- `feature/p42` (Stacks and Initiative): 85eb1f1.
- `feature/p44` (readable mind): 4297daa.
- `feature/p46` (self-tuning): 861e915.

**A note on words.** "Bicameral" is a metaphor only, for Luke-leads-Lucy in the conversation (45b §1 and §4; 43 §3). No claim of consciousness, feelings or theory-of-mind as a capability is made anywhere in this document. "Attention", "focus", "memory", "dreaming", "remembers", "believes" are names for records, counters and schedules. The mind is one data structure that readers re-read each turn.

---

## Contents

1. [How this mind works, in one page](#1-how-this-mind-works-in-one-page)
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

## 1. How this mind works, in one page

**What it is.** LucyTop's mind is a shared data structure that two voices sample each turn and that a background librarian keeps current. There is **one mind**, not two. The voices are Lucy (acts) and Luke (plans; leads the work), each a Claude Code session in a tmux pane. The librarian is a background process that watches, summarises, indexes and tunes. All three write their own stream, and all three hear every stream (23, Dec 14).

**What the owner sees.**
- **F10 opens the Mind window** with three panes: **Attention · <voice>** (the focus card, items in mind, brought-back), **Thinking** (the three streams as one dialogue), **Happening** (acts on the bus, summarised).
- **A line labelled "Say to everyone ›"** writes into the owner's stream. Lucy, Luke and the librarian all hear it. Addressed with `@lucy`, `@luke` or `@librarian` it goes to one voice only.
- **The stream guides focus** ("focus → stacks/projects/LucyTop"). **Acts show on the bus** ("Lucy: recalled 3 memories about postgres"). Nothing enters or leaves unseen (23, Dec 14).

**What never happens without the owner.**
- An AI-written change never applies itself (43 §5; 23 "Drafts only, forever"), except the listed exceptions: automatic memories (owner ruling, 23 Dec 14), guarded self-modification within `SCOPE` (`selfmod.py`), and Beta 2 self-tuning of named tunables within code ranges.
- No command runs by a voice: a background task's command becomes a `▶` Decision for the owner to approve, typed into Lazy and run on Enter (23, "Commands from background tasks").
- `people/` pages never reach a cloud model; `instructions/` is owner-only (42 safety amendment); no raw internals as the default view on a main path (43 §5).
- F12 pauses every background AI call, every nudge, every self-tuning step within 2 s (43 §4.5; `plane/pause.py`).

**Two clocks** (23, Dec 14).
- The **continuous mind** runs in real time: the bus, the three streams, activation and decay, the librarian's ideas and assessments. It never stops while LucyTop is up.
- The **turn-based voices** think one turn at a time. Each turn opens with "since your last turn": elapsed time, what was heard, focus changes, new events — all bounded and fenced as data, so each turn picks up where the mind is now, not where the voice last spoke.

**Three layers of knowledge** (23, Dec 14):
- **Stacks** = the external library of Markdown pages (references, projects, people, ideas, remember, instructions, research, media, books, journals, sets, concepts). It is versioned by a local git repo. **Beta 2, feature/p42.**
- **State of mind** = what a voice can use right now: the working set, the recent streams, the turn's context. Each voice reads the **same graph**, with its own activation over it.
- **Memories** = short fluid text with a strength that decays and reinforces. Soft (experience) and hard (versioned by source). Fluid, not pointers to files.

The flow is **Stacks → mind → memory**: a page that enters attention in at least `stacks.gist.min_episodes` distinct episodes within `stacks.gist.window_days` is distilled into a short "gist" memory linked to the page, through the usual memory path (`stacks_gist`, feature/p42).

**One sentence.** LucyTop remembers by text and association, forgets by decay, acts only on what the machine itself just saw, and shows every thought and every act on screen in plain sentences.

---

## 2. The parts and how they connect

Three Claude Code sessions, one background librarian, one collector, one store per host. The librarian owns every embedding and every write to the library.

### 2.1 The big picture

```mermaid
flowchart TB
  subgraph Owner["The owner"]
    O1[Lazy Terminal<br/>F5]
    O2[F10 Mind window<br/>Say to everyone ›]
    O3[F8 Lucy Control<br/>Decisions, Stacks, Knowledge]
  end

  subgraph Voices["Voices (Claude Code sessions)"]
    LUC[Lucy · acts<br/>pane C, F4]
    LUK[Luke · advises<br/>pane CC, F9]
  end

  subgraph Lib["Librarian process (metacognition)"]
    MIND[Mind loop<br/>ingest · inject · tick]
    MEM[Memory proposer<br/>novelty · auto gate · reinforce]
    DREAM[Dreamer<br/>idle-time steps]
    RECALL[recall()<br/>vector + FTS5 + RRF]
    EMB[Embedder<br/>MiniLM 384-d]
    IDX[Indexers<br/>manuals, apps, settings,<br/>filemap, usage, stacks, lucytop]
    DIG[Digest · bus summaries]
    SELF[Selfmod · trial · signals]
  end

  COLL[Collector<br/>plane/collector.py]
  BUS[(Event bus<br/>plane/bus.py<br/>bus.sock)]
  JOUR[(Journal · episodes<br/>plane/journal.py)]

  subgraph Stores["Stores (WAL SQLite, 0600)"]
    STATE[(state.sqlite3<br/>memories · asks · journal<br/>history · changes · versions)]
    KNOW[(knowledge.sqlite3<br/>docs · chunks · vectors · FTS5<br/>file map)]
    MIND_DB[(mind.sqlite3<br/>nodes · edges · activation)]
    STACKS[(stacks/ folder<br/>Markdown + git repo)]
  end

  subgraph Plane["Plane"]
    ACT[Actions · Decisions<br/>plane/actions.py]
    TASK[Task runner<br/>plane/tasks.py]
    INIT[Initiative<br/>plane/initiative.py]
    PAUSE[F12 pause<br/>plane/pause.py]
    GATE[LLM gateway<br/>llm/gateway.py]
  end

  COLL --> STATE
  COLL --> BUS
  COLL --> JOUR

  BUS --> MIND
  BUS --> DIG
  BUS --> DREAM
  BUS --> INIT

  O1 --> COLL
  O1 --> ACT
  O2 -- "owner stream" --> BUS
  O3 --> ACT

  LUC -- "MCP: recall, mind, facts,<br/>remember, pin, forget, note,<br/>stack_*, propose, approve" --> ACT
  LUK -- "same, plus plan_handoff" --> BUS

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
  MIND -- "working memory, focus,<br/>streams, pending, anticipated" --> LUC
  MIND -- "working memory, focus,<br/>streams, pending, anticipated" --> LUK

  SELF -- "slow versioned changes<br/>within TUNABLES and ranges" --> MIND
  SELF -- "signals" --> JOUR
```

**Who runs where.**

| Component | Where | What it owns |
|---|---|---|
| Collector | `--collector run --scope all/service` | the store, heartbeats, the bus server |
| Task runner | `--collector run --scope tasks` (child of the collector) | background LLM calls, one at a time |
| Librarian | `--collector run --scope librarian` (child of the collector) | the embedder, every write to `knowledge.sqlite3` and `mind.sqlite3`, recall, dreaming, bus summaries |
| Lucy | `main:LucyTop` pane C (F4) or Control's AI column | her conversation; MCP tools under role `lucy` |
| Luke | `main:Control` pane CC (F9) | his conversation; MCP tools under role `luke`, plus `plan_handoff` |
| Lazy | `main:LucyTop` pane B (F5) | the owner's shell, line-by-line route |

### 2.2 Who reads and who writes what

A reading of 23 Dec 14 "Who reads and writes what", and the plan 42 safety amendment.

| Reader / writer | reads | writes |
|---|---|---|
| Collector | the machine | state (readings, history, changes, events, journal), bus events |
| Librarian | collector stores, journal, bus, Stacks; embeds | `knowledge.sqlite3` (only writer), `mind.sqlite3` (through the mind loop), new memories through `memory_propose`, `librarian` stream, Stacks (author `librarian`), `journals/librarian.md` |
| Lucy | memories, her own stream (Luke's and the librarian's heard), Stacks (title + body for non-`people/`, title + front matter for `people/`), bus, recall, facts | her own stream (`note`), memories (`remember`, `pin`, `forget`), Stacks (author `lucy`), bus (every act), drafts (`propose`), Decisions (`approve`, `reject`) |
| Luke | the same as Lucy | the same, plus plans and plan handoffs to Lucy |
| Tasks | `recall` (grantable) and task-specific tools | only through validated outputs (memory text, summaries); never the machine |
| Lazy | the collector's brief, recall, memories; the owner's typed line | commands (after the owner's Enter), journal entries |
| Owner | everything | Stacks (author `owner`), memories (`remember`, `pin`, `forget`, `dismiss_ask`), Decisions (approve, reject), settings, Initiative levels, `selfmod` freeze / revert / restore |

**Stacks are books, journals and projects, never logs** (23, Dec 14): raw collector data and event dumps never go into Stacks. A Stacks page refused as "log-like" by `stacks.log_like` (`min_lines` 8, `max_share` 0.5) is rejected before disk (any author, owner too).

**People pages** (`people/`, `stacks.cloud_kinds` leaves it out): the page body never reaches a cloud model. Cloud voices (Lucy and Luke on Claude) see the title and front matter only; a voice may append a dated note in a `## Notes from <voice>` section but never rewrite a body it cannot see. A per-page `cloud: allowed` opt-in in the front matter, settable only by the owner, lets that one page's body through (42 rulings, Dec 14).

---

## 3. Storage and memory structures

Four stores plus one folder. Each has a lifetime, an eviction rule and a writer. **Nothing is deleted** (I8): archive, supersede, contradict and retire only change status.

### 3.1 The stores

| File | Lifetime | Writer | Lives in |
|---|---|---|---|
| `state.sqlite3` | **precious** · eviction by retention | collector, librarian (memories only), owner | the data folder, 0600, WAL |
| `knowledge.sqlite3` | **rebuildable** · delete and re-index | the librarian only | the data folder, 0600, WAL |
| `mind.sqlite3` | **capped** (`mind.max_mb` 256 MB) | the mind loop in the librarian | the data folder, 0600, WAL |
| `stacks/` folder (feature/p42) | **living documents** · git-versioned, archived, never deleted | owner, Lucy, Luke, librarian | `<data folder>/stacks/` by default (`stacks.folder` can override) |
| `knowledge-vectors.npz` | rebuildable snapshot | the librarian | beside `knowledge.sqlite3`; saved at most every `knowledge.snapshot_seconds` (600 s) and at shutdown |
| `<data folder>/views/*.md` | rebuildable, bus-driven | librarian | mind.md, thoughts.md |
| `<data folder>/bus.sock` | the bus server's socket | collector (scope all/service) | the data folder, 0600 |
| `<data folder>/recall.sock` | the recall server's socket | librarian | the data folder, 0600 |

**Rebuildable vs record.** `knowledge.sqlite3` is a cache: delete it and the librarian rebuilds it from the sources (manuals, apps, settings, filemap, usage, Stacks and lucytop docs) and from `state.sqlite3.memories`. `state.sqlite3` is the record: memories, asks, journal, episodes, history, changes and versions never go away by rebuild. `mind.sqlite3` is capped and rebuildable from the collector and the memories; losing it is cheap but costs the current activation.

### 3.2 Entities and relationships

**state.sqlite3 (memories and asks).**

```mermaid
erDiagram
  memories ||--o{ memory_links : "src/dst"
  memories ||--o{ memory_asks : "pending ?"
  memories {
    text id PK
    text text
    text form "episode | relation | hypothesis | snapshot | index"
    int hard "0 soft | 1 hard"
    int pinned "0 | 1"
    int explicit "0 | 1 (remember … by owner or voice)"
    real strength "s0 in [0,1]"
    real half_life "days"
    int uses
    int successes
    int failures
    text maturity "unverified < repeated < established"
    text status "active | archived | superseded"
    text supersedes "fk to memories.id (null when active)"
    text sources "JSON list: [auto, user, collector, …]"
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

**mind.sqlite3 (state of mind graph).**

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
    text rel "runs, listens_on, serves, contains, co_occurs, similar, mentions, supports, contradicts, derived_from, about, is_a, part_of, same_as, has, or an open verb"
    real weight "in [0,1]"
    text source "collector | index | model | voice | task"
    real confidence "in [0,1]"
    real valid_from
    real valid_to "null while open"
    text created_by
    text status "fact | hypothesis | confirmed | contradicted | retired"
    text roles "JSON of other roles: of/for/in/when/not/text"
  }
  activation {
    text voice "lucy | luke"
    text node FK
    real a "in [0,1], decayed lazily"
    real t "when a was stamped"
  }
  episodes {
    text id PK
    real started
    real ended
    text key "handoff id | turn | journal-group"
  }
```

**knowledge.sqlite3 (library).**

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
    text meta "JSON (stack_kind, local_only, status, …)"
    int archived
    real created
    real updated
  }
  chunks {
    text id PK
    text doc FK
    int seq
    text text "masked"
    text hash "sha256 of normalised text + model"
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

**knowledge_fts** is an FTS5 virtual table over `chunks(title, path, body)` with the `porter unicode61` tokenizer, bounded by `knowledge.query_terms` 8 and `LIMIT 50`.

**Streams** (23, Dec 14; `knowledge/monologue.py`): three append-only logs, one per writer. A stream is stored as rows under topic `stream.<voice>` (one of `lucy`, `luke`, `librarian`); the old shared `mind.monologue` entries from Stage 4a are migrated at librarian start to each writer's stream, with pre-stream entries labelled `before`. Everyone listens: a line is heard by every stream reader. The owner's line comes in through a fourth source (`stream.owner`) when it is the owner typing into "Say to everyone ›".

**Focus**: per voice per task, stored under `focus.<voice>` with a `task` key. A focus closes after `mind.focus_idle_hours` (8 h) of no entries, is embedded and becomes experience.

### 3.3 The Stacks folder (feature/p42)

```
<data folder>/stacks/
├── .lucytop-stacks             # adoption marker (refused if absent and the folder is non-empty)
├── .git/                       # local repo; author = owner | lucy | luke | librarian
├── references/
├── projects/
├── people/                     # body never sent to cloud models (cloud_kinds leaves it out)
├── ideas/
├── remember/
├── instructions/               # owner-only for writes
├── research/
├── media/                      # cards (.md) beside the binary; the binary is never read
├── books/
├── journals/                   # dated reflections; journals/librarian.md receives selfmod explanations
├── sets/                       # a page whose body lists `[[memory:id]]` / `[[stack:page]]` / `[[set:page]]` members (depth floor 2, cap 32)
├── concepts/                   # concept pages: definition + examples + analogies + counter-examples
└── archive/<kind>/             # archived pages (never deleted)
```

A page's front matter: `title`, `kind`, `tags`, `links`, `people`, `project`, `created {by, at}`, `updated {by, at}`, `confidence`, `status` (`active | done | archived`), `cloud` (owner-only), `fixed` (owner-only; hard truth), `members` (sets only).

Statements inside a page live in ```statements``` fenced blocks, parsed by `grammar.py` as hypotheses from `doc:stacks/<path>` with `may_act` false (unless they quote a trusted fact).

### 3.4 Sockets, views, versions

- `recall.sock` carries `{query, kinds, k, since, agent}` requests; the librarian answers within `knowledge.recall_wait` (0.3 s) or the caller runs FTS5 alone (`fallback_wait` 0.2 s).
- `bus.sock` carries topic-matched events; a client that falls behind `bus.client_buffer_bytes` is dropped and can resume by id.
- `views/mind.md` and `views/thoughts.md` are rewritten on bus events (never on a timer), rendered in the leaf pane; the mind graph is a Mermaid slice that `leaf --inline` draws.
- `versions` (in `state.sqlite3`) carries every applied change: a `selfmod:<name>` version per self-tuning promotion, a `selfmod-checkpoint` per `selfmod.checkpoint_every` (5) promotions, a `memory_text` version per approved coalesce or fragment, and so on. `revert` and `restore` are read from here.

---

## 4. States and lifecycles

Every state diagram below is checked by one or more invariants in `tests/knowledge/test_invariants.py` (I1–I22). "Beta 2" items are on the branches named in §0; "Beta 3" items are in plan 46 Phase B.

### 4.1 A memory

```mermaid
stateDiagram-v2
  direction LR
  [*] --> candidate: soft experience item embedded
  candidate --> reinforce: not novel (nearest memory strengthened)
  candidate --> auto: novel · gate open · small (|x| ≤ 200)<br/>or unique (max cos ≤ 0.5)
  candidate --> proposed: novel · otherwise
  proposed --> active_unverified: memory Decision approved · memory_propose writes text
  auto --> active_unverified: born soft, source=auto, never pinned,<br/>statements hypotheses (never may_act)
  [*] --> active_unverified: explicit remember (owner or voice)
  state active {
    active_unverified --> active_repeated: uses ≥ memory.repeat_uses (3)
    active_repeated --> active_established: successes ≥ memory.established_successes (3)
    active_unverified --> active_unverified: reinforce\n(uses+1, strength ↑)
    active_repeated --> active_repeated: reinforce
    active_established --> active_established: reinforce
  }
  active --> superseded: coalesced (into a merged memory)<br/>or fragmented (into parts + index)
  active --> archived: s(t) < memory.archive_floor (0.05)<br/>or owner forget
  active --> pinned: pin
  pinned --> pinned: h = ∞ · never archived or merged away
  superseded --> [*]: kept; res() follows supersedes to the active root
  archived --> [*]: kept; out of recall
```

**Invariants.** I8 nothing deleted; I9 hard and pinned memories don't decay; I15 coalesce conserves counters; I16 maturity monotone; I-auto automatic memories are soft, unpinned, never `may_act`. **Beta 3** (plan 46 T6): stability grows with spaced use (the S/R model). The recall-recency half-lives self-tune within 0.3–0.7 under ACT-R's d, as a narrow exception to protected `knowledge.*`.

### 4.2 A statement

```mermaid
stateDiagram-v2
  direction LR
  [*] --> fact: written by collector, index or owner
  [*] --> hypothesis: written by a voice, the model or a task<br/>(only if conf ≥ thought.hypotheses.min_conf = 0.2)
  hypothesis --> confirmed: matching evidence from collector, index or owner<br/>(not from another voice: anti-echo, I4)
  hypothesis --> retired: over the cap, weakest first<br/>(conf × decayed strength, oldest first)
  hypothesis --> contradicted: 4b hypothesis test finds a trusted conflict
  fact --> contradicted: a newer trusted fact conflicts<br/>(valid_to set, the old is kept)
  confirmed --> contradicted: as above
  note right of hypothesis: may_act is false
  note right of fact: may_act is true only when source ∈ {collector, index, owner}<br/>and status ∈ {fact, confirmed}
```

**Invariants.** I2 only trusted facts act; I3 facts only from trusted sources; I4 confirmation needs independent evidence; I13 caps hold (2000 total, 1000 per voice); I14 validity intervals consistent.

### 4.3 An action / Decision

```mermaid
stateDiagram-v2
  direction LR
  [*] --> proposed: a voice propose() · a task request_tool · a draft · a memory ask
  proposed --> approved: owner approves (⚠ y/n or CLI or owner-chat)<br/>names the risk and the args hash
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

**Who may decide.** The owner only, through `OWNER_DOORS = ("owner", "cli", "control")` (`plane/actions.py`, `selfmod.OWNER_DOORS`). A voice can `approve(id, expect)` or `reject(id, expect)` only for tool/model rows (not for `command`, `memory`, `model` or `service` rows at `by="lucy-prompt"` — those are `LUCY_REFUSED` with a clean "approve … in Lucy Control" error). `dashboard_confirm(key, expect)` names the question in the owner's prompt.

### 4.4 A task run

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

Output goes to `task_results` (validated) or files a draft; it never applies.

### 4.5 A Stacks page

```mermaid
stateDiagram-v2
  direction LR
  [*] --> draft: a voice or the librarian writes a candidate body
  draft --> committed: stacks.write() masks, checks caps,<br/>stackgit.commit(author, message)
  committed --> revised: a later write adds, prunes or rewrites (one commit per change)
  revised --> revised: more edits (authored owner, lucy, luke or librarian)
  committed --> archived: archive() · git mv under archive/<kind>/
  revised --> archived: as above
  committed --> fixed: owner adds front-matter fixed: true
  fixed --> fixed: librarian coherence never edits; voices propose only
  archived --> revised: owner revert (a new commit)
  revised --> revived: owner revert of an archive (a new commit)
  revived --> revised
  note right of fixed: the shipped seed book's core model is fixed
  note right of archived: kept in git history · never deleted
```

**Invariants.** I22 Stacks never deleted, every change a commit (`test_inv_22_stacks_never_deleted_every_change_a_commit`, feature/p42 T11). `instructions/` is owner-only for writes; a voice may only `propose()` an instruction page. `people/` bodies never reach a cloud model.

### 4.6 A self-tuning candidate (Beta 2 Phase A; plan 46)

```mermaid
stateDiagram-v2
  direction LR
  [*] --> drift_detected: a signal drifts past selfmod.review_threshold (10%)
  drift_detected --> proposed: selfmod_propose queued (budget 2/day)<br/>· one tunable, one step ≤ max_step (10% of range)<br/>· within TUNABLES and its code range
  proposed --> trialled: replay(name, base, candidate, window) on the logged window
  trialled --> promoted: P_c / P_b − 1 ≥ margin (4%) and guard measures not worse
  trialled --> dropped: no win · logged, no change
  promoted --> watching: the new value runs; measures tracked for watch_runs (10)
  watching --> rolled_back: a drop ≥ rollback_margin (2%) reverts<br/>(rollback < promote margin: hysteresis)
  watching --> settled: watch period elapsed cleanly
  rolled_back --> [*]
  settled --> [*]
  dropped --> [*]
  proposed --> frozen: selfmod.enabled false (owner freeze) blocks every promotion
  frozen --> proposed: owner unfreeze
```

Every outcome writes an explained sentence in the `librarian` stream, publishes `selfmod.explained` on the bus, and appends a dated entry in `stacks/journals/librarian.md` (46 T4). Invariant I21: every self-applied Θ change has a version, and `revert` restores the exact prior value (`test_inv_21_selfmod_versioned_and_revertible`).

### 4.7 A voice: asleep / awake / waking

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

The voices are turn-based. The mind runs continuously whether a voice is mid-turn or not (23, "Two clocks").

---

## 5. The mathematics

Every formula below is in the beta code unless marked **Beta 3** or **Proposal**. For each parameter the config key, default, range and self-tunable flag are given.

### 5.1 Embedding and similarity

The encoder is `all-MiniLM-L6-v2`, run on onnxruntime on the CPU in the librarian only, cut to `knowledge.max_tokens` = 256 tokens. For token states $h_1,\dots,h_T$ and attention mask $m_t \in \{0,1\}$:

$$
e = \frac{\sum_{t=1}^{T} m_t\, h_t}{\sum_{t=1}^{T} m_t},
\qquad
\hat{e} = \frac{e}{\max(\lVert e \rVert,\ 10^{-12})}.
$$

Similarity is cosine, which for unit vectors is the dot product: $\cos(x,y) = \hat{x}\cdot\hat{y}$. `MIN_NORM` = $10^{-12}$ (code `engine.py`): rows below this norm are rejected.

**Spaces** (`spaces.py`, design 38; plan 35 K-a…K-f). One index per space; a kind lives in one space; cosines are never compared across spaces. `fast` (MiniLM, 384-d, CPU, 256 tokens) is always on; `long` (nomic-embed-text, 768-d, GPU, 1024 tokens; through loopback ollama) is off until a `model` Decision turns it on. Recall across spaces is RRF over every list.

| Threshold | Config key | Default | Angle (arccos) | Used by |
|---|---|---|---|---|
| memory merge | `memory.thresholds.fast.merge_similarity` | 0.85 | 31.8° | `coalesce` (§5.4) |
| join a cluster | `memory.thresholds.fast.join` | 0.80 | 36.9° | leader clustering (§5.3) |
| neighbour counts | `memory.thresholds.fast.novel_similarity` | 0.75 | 41.4° | novelty (§5.3) |
| novel vs centroid | `memory.thresholds.fast.novel` | 0.72 | 43.9° | novelty |
| fragment parts apart | `memory.thresholds.fast.fragment_split` | 0.6 | 53.1° | `fragment` (§5.4) |
| mind `similar` edge | `mind.thresholds.fast.similar` | 0.75 | 41.4° | mind kNN (§5.5) |
| semantic jump | `mind.thresholds.fast.jump_similar` | 0.70 | 45.6° | jumps (§5.5) |
| auto memory unique | `memory.auto.max_similar` | 0.5 | 60.0° | auto gate (§5.3) |
| gate "old" | `tasks.gate.similar` | 0.95 | 18.2° | novelty gate (§5.3) |

All thresholds self-tune within code ranges (`selfmod.TUNABLES`), except `memory.auto.*` and `tasks.gate.*` which are owner-only.

### 5.2 Recall

`recall(query, kinds=None, k=10, since=None, rerank=False, agent=None, expand=0)` (`knowledge/recall.py`):

1. Embed $\hat{q}$ (MiniLM warm session, ~4 ms).
2. **Vector list** $L_v$: top `knowledge.recall_candidates` (50) by $\hat{q}\cdot\hat{x}$ over the matrix, masked by `kinds`, `since` and `archived = 0`. Exact `argpartition`, stable sort.
3. **Keyword list** $L_k$: FTS5 bm25 top 50. At most `knowledge.query_terms` = 8 terms, stop words dropped.
4. **Reciprocal rank fusion** (ranks start at 1):

$$
\operatorname{rrf}(d) = \sum_{L \in \{L_v, L_k\}} \frac{1}{k_{\text{rrf}} + \operatorname{rank}_L(d)}, \qquad k_{\text{rrf}} = 60.
$$

5. **Boosts.** For soft items:

$$
\text{final}(d) = \operatorname{rrf}(d) + w_r\, 2^{-\Delta t_d / h_{\text{kind}(d)}} + w_i\, I(d).
$$

For hard items (the baseline) and pinned items there is no recency term:

$$
\text{final}(d) = \operatorname{rrf}(d) + w_i\, I(d).
$$

Built defaults: $w_r = w_i = 0.01$ (`knowledge.w_recency`, `knowledge.w_importance`). Half-lives per kind: `knowledge.half_life_days` default 30, episode 7, memory 60; `knowledge.half_life.file_summary` 30 (for recall recency, separate from a memory's strength).

6. Keep top $k$. With `expand = 1`, follow `memory_links` one hop (a linked memory scores `memory.link_discount` × the hit that led to it, default 0.5).
7. If `agent` is given, hits are **injected** into that voice's activation at `mind.recall_gain` 0.5.
8. **Rerank** (plan 35 T2, K-b): if `rerank` is set (never by tasks or routing), the top `knowledge.rerank.top` 30 are reordered by

$$
\text{final}'(d) = (1-w)\,\frac{\text{final}(d)}{\max_{d'}\text{final}(d')} + w\,\hat{q}\cdot\hat{x}_d,
$$

using the hits' **stored** vectors (no re-embed), with $w$ = `knowledge.rerank.weight` 0.5. Past `knowledge.recall_wait` the order is kept.

**Fallback.** If `recall.sock` is quiet past `knowledge.recall_wait` (0.3 s), the caller runs FTS5 only, bounded by `knowledge.fallback_wait` (0.2 s): every hit gets `why = "keywords"`, with a notice.

**Measured** (37 §3.1, M4 Pro, 48 GB, 256-token chunks): hybrid p50 is 5.8 ms at 10k, 11.4 ms at 50k, 45.9 ms at 200k and 146 ms at 1M. The vector leg scales linearly; the FTS5 leg with common words is 13–16× slower and is the latency bottleneck above 200k.

### 5.3 Novelty, auto-gate, and the LLM novelty gate

**Memory novelty** (26 §6a.2, plan 29 Task 8). For soft experience item $x$:

$$
N(x) = \bigl|\{\, y \in \mathcal{S} : F(y) = F(x),\ \cos(x,y) \ge \theta_{\text{sim}} \,\}\bigr|,
\qquad D(x) = \max_{c \in \mathcal{C}} \cos(x, c).
$$

$$
\operatorname{novel}(x) \iff N(x) < n_{\min}\ (=3) \;\wedge\; D(x) < \theta_{\text{novel}}\ (= 0.72).
$$

Novel → queue `memory_propose` (budget `tasks.memory_propose.calls_per_day` = 30). Not novel → reinforce $\arg\max_m \cos(x, m)$.

**Auto gate** (23, Dec 14; `memory.py` `auto_verdict`). For a novel item $x$, with `memory.auto.enabled` true, F12 not paused, under `memory.auto.per_day` (0 = unlimited):

$$
\operatorname{auto}(x) =
\begin{cases}
\text{small} & \lvert x \rvert \le 200\ (\texttt{max\_chars})\\
\text{unique} & \max\bigl(\max_m \cos(x,m),\ \max_{y \ne x,\ \text{soft}} \cos(x,y)\bigr) \le 0.5\ (\texttt{max\_similar})\\
\text{Decision path} & \text{otherwise}
\end{cases}
$$

Small is kept as masked text with no model call; unique long is written by `memory_propose` and kept directly. Automatic memories are soft, source `auto`, never pinned, never `may_act` (I-auto). `memory.auto.*` is owner-only (`PROTECTED_KEYS`).

**LLM novelty gate** (plan 35 correction 10; `plane/tasks.py` `_gate`). For a gated background task's input split into items $x_1, \dots, x_n$:

$$
\operatorname{old}(x_i) \iff \max_{h \in H_t(x_i)} \hat{e}(x_i)\cdot \hat{h} \ge \theta_g = 0.95,\qquad
\nu_t(x) = \frac{|\{i : \neg\operatorname{old}(x_i)\}|}{n}
$$

$$
\operatorname{skip}_t(x) \iff H_t \ne \varnothing \wedge \bigl(\nu_t(x) = 0 \vee (n > 1 \wedge \nu_t(x) < 0.1)\bigr).
$$

Fail-open: no librarian, keyword-only, or no answer within `tasks.gate.wait` = 1.0 s, the call runs. `tasks.gate.max_texts` = 32, `text_chars` = 1000, `window` = 64, `subject_window` = 4, `subjects` = 256. **Beta 2 T10a**: input outside `norm:<job>` p10–p90, or with a changed identity field, also passes; at most 10 consecutive skips, at least 1 real call per 24 h.

### 5.4 Memory dynamics (decay, reinforce, coalesce, fragment)

**Decay** is computed at read time, never on a timer:

$$
s_m(t) = s_m(t_0)\; 2^{-(t-t_0)/h_m}, \qquad h_m = \texttt{memory.half\_life\_days} = 30\ \text{d}
$$

For explicit memories (owner- or voice-asked) $h_m$ = `memory.explicit_half_life_days` = 180 d. Pinned and hard: $h_m = \infty$.

**Archive floor.** A soft memory with $s_m(t) < 0.05$ (`memory.archive_floor`) is archived during dreaming. From initial strength $s_0$ = 1.0:

$$
\Delta t^{*} = h_m \log_2\!\frac{s_0}{\theta_{\text{arch}}} \approx 130\ \text{d (soft)},\qquad \approx 778\ \text{d (explicit)}.
$$

**Reinforcement** (saturating form, `memory.reinforce_form: saturating`):

$$
s \leftarrow s(t) + \alpha(1 - s(t)), \qquad \alpha = \texttt{memory.reinforce} = 0.2.
$$

After $n$ reinforcements with no decay: $s_n = 1 - (1-\alpha)^n (1 - s_0)$.

**Coalesce** (`coalesce(X)`, dreaming step 1). Pairwise $\cos \ge 0.85$ over a cluster of at least 3 members:

$$
\text{uses}^{*} = \sum_{m\in X}\text{uses}_m,\quad n^{\pm *} = \sum_{m\in X} n^{\pm}_m,\quad \text{sources}^{*} = \textstyle\bigcup \text{sources},\quad \text{maturity}^{*} = \max\text{maturity},
$$

$$
s_0^{*} = \max_{m \in X} s_m(t)\ \text{(built)},\qquad t_0^{*} = t.
$$

Originals get status `superseded` with `supersedes` pointing to $m^{*}$, in one transaction (I15; `test_half_done_coalesce_rolls_back`). Pinned members stay active.

**Fragment** (`fragment(m)`, dreaming step 2). For memory $m$ with parts $p_1,\dots,p_n$, cluster the parts at threshold $0.6$ into groups $G_1,\dots,G_r$:

$$
\operatorname{split}(m) \iff |m| \ge 400 \wedge r \ge 2 \wedge \forall a \ne b:\ \cos(g_a, g_b) < 0.6 \wedge \neg\operatorname{pinned}(m).
$$

Writes parts $q_1,\dots,q_r$ plus one index memory $\iota$ with `part_of` links; original is archived with `supersedes`. Budget 10/day (`tasks.memory_fragment.calls_per_day`).

### 5.5 The mind graph: activation and spreading

**Edge weight** for Hebbian edges (`co_occurs`, `similar`, `mentions`) is bounded in $[0,1]$:

$$
w \leftarrow w + \eta(1-w), \qquad \eta = \texttt{mind.eta} = 0.2.
$$

After $n = \lceil \ln(0.1)/\ln(1-\eta) \rceil = 11$ co-occurrences the edge is within 10% of saturation. The window is `mind.window_seconds` = 120 s; at most `mind.cooccur_max` = 20 nodes are paired per window.

**Edge decay** for soft kinds, lazily:

$$
w(t) = w\, 2^{-\Delta t / h_E}, \qquad h_E = \texttt{mind.edge\_half\_life\_days} = 7\ \text{d}.
$$

Pruned under `mind.prune_weight` = 0.1 (so an edge of weight 1 unseen for ~23 d goes). Exact collector edges don't decay; they close with `valid_to` when the thing disappears.

**Lazy activation decay**:

$$
a_v(i, t) = a_v(i, t_i)\; e^{-(t - t_i)/\tau}, \qquad \tau = \texttt{mind.tau\_minutes} = 30\ \text{min}.
$$

So the half-life of activation is $\tau \ln 2 \approx 20.8$ min.

**Injection.** An input with gain $g$:

$$
a \leftarrow a + g(1 - a).
$$

Built gains: `mind.gain` = 1.0 (own inputs), `mind.share_gain` = 0.3 (the other voice's shared nodes), `mind.recall_gain` = 0.5 (recall hits for the asking voice). At most `mind.max_inputs` = 50 nodes per injection.

**Spreading.** Each tick, from the frontier $F_0$ of newly injected nodes, for hop $k = 1, 2$:

$$
\text{push}(i \to j) = F_{k-1}(i) \cdot \delta \cdot w_{ij}(t) \cdot \rho(i),
$$

$$
F_k(j) = \max_i \text{push}(i \to j) \ \text{over pushes} \ge \theta_{\text{spread}} = 0.05,\ \text{keep top 50 of } F_k,
$$

$$
\rho(i) = \frac{1}{\log_2(2 + \deg(i))} \cdot \begin{cases}
(D_{\text{cap}}/\deg)^{\beta_h} & \deg > D_{\text{cap}}\\
1 & \text{otherwise}
\end{cases}
$$

Built: $\delta$ = `mind.spread_factor` = 0.5, `mind.hops` 2, `mind.neighbours` 20, $D_{\text{cap}}$ = `mind.degree_cap` = 500, $\beta_h$ = `mind.hub_damping` = 1.0. At most $2 \times 50 \times 20 = 2{,}000$ edge reads per voice per tick (I12). After spreading, activations below `mind.floor` = 0.01 are dropped.

**Working set.** $W_v = \operatorname{top}_{40}\{a_v(i,t)\}$ (`mind.working_set` = 40). Lucy and Luke each have their own activation over the same graph.

**Semantic jumps** (plan 35 T4, [built]). For the top `mind.jump_nodes` = 3 active nodes, an on-the-fly engine kNN of $k \le$ `mind.jump_k` = 5 at cosine $\ge$ `mind.thresholds.fast.jump_similar` = 0.70 adds hops to nodes with no existing edge. A jump a turn uses becomes a `similar` edge through `ingest` (Hebbian), so the graph learns its shortcuts.

**Anticipation.** `anticipate(v)` spreads from current inputs and the last `mind.trajectory` = 3 working sets, prefetching `mind.anticipate_hits` = 3 recall hits per predicted node into a tier capped at `mind.anticipate` = 10.

**Tick budget.** Every `mind.tick_seconds` = 15 s, and on any bus batch past `mind.tick_min_seconds` = 2 s since the last tick. Measured: 44–60 ms p50 at 10k–100k nodes (37 §3.3).

### 5.6 Hypotheses and the anti-echo rule

A hypothesis $h$ has confidence $c_h \in [0,1]$ and a decayed strength $s_h(t)$ (equal to the edge's weight for mind hypotheses).

Admission: $c_h \ge c_{\min} = \texttt{thought.hypotheses.min\_conf} = 0.2$ or it is not kept.

Caps: $|H| \le 2000$ (`thought.hypotheses.max`), $|H_v| \le 1000$ (`thought.hypotheses.max_per_voice`).

Retirement order, under a cap:

$$
\rho(h) = c_h \cdot s_h(t),\qquad \text{retire smallest first; ties oldest first},
$$

skipping exempt items: pinned, and any hypothesis an open plan, chain or Decision refers to (`facts.held`; fail-closed on read failure).

Confirmation (grammar rule):

$$
\operatorname{confirm}(h, e) \iff \operatorname{status}(h) = \text{hypothesis} \wedge \operatorname{may\_act}(e) \wedge \kappa(h) = \kappa(e),
$$

with $\kappa = (\text{subj}, \text{rel}, \text{obj}, \text{not})$ case-folded. A voice's statement never satisfies `may_act`, so voices can never confirm each other (I4).

### 5.7 `may_act` and acting

$$
\operatorname{may\_act}(\sigma) \iff \operatorname{formal}(\sigma) \wedge \operatorname{status}(\sigma) \in \{\text{fact}, \text{confirmed}\} \wedge \operatorname{src}(\sigma) \in A,
$$

$$
A = \{\text{collector}, \text{index}, \text{owner}\}.
$$

A chain step (plan 20 T12) or a Decision runs only when `may_act` holds for every guard statement (I2). An `about` guard (semantic closeness through the embedder) is never the only guard on a heavy step.

### 5.8 Self-tuning (Beta 2 Phase A; plan 46)

For a tunable $\theta$ with code range $[lo, hi]$, a proposed value $\theta'$ is admissible when

$$
|\theta' - \theta| \le \texttt{selfmod.max\_step} \cdot (hi - lo), \qquad lo \le \theta' \le hi.
$$

Default `selfmod.max_step` = 0.10 (10% of the range), cap `MAX_STEP_CAP` = 0.5.

**Promotion rule** (`trial.decide`). With $P$ the held-out probe score, $G$ the guard measures, the candidate $c$ against the incumbent $b$:

$$
\text{promote}(c) \iff n_c \ge \texttt{trial\_min} \wedge T_c \ge \texttt{trial\_days} \wedge \frac{P_c - P_b}{P_b} \ge \texttt{margin} \wedge \forall g \in G:\ g_c \succeq g_b \wedge \text{cooldown} \wedge \text{weekly cap}.
$$

Defaults: `trial_min` 6, `trial_days` 3, `margin` 0.04, `cooldown_days` 2, `max_per_week` 2.

**Rollback** during `watch_runs` = 10 after promotion: a drop of more than `rollback_margin` = 0.02 reverts the value. Because $\text{rollback\_margin} < \text{margin}$, a promoted change that only holds its gain can't trigger its own rollback — hysteresis.

**Review** queues `selfmod_propose` when a measure drifts by more than `review_threshold` = 0.10 from its 7-day baseline.

**Pacing by class** (`selfmod.tune.*`, owner-only, outside SCOPE):
- fast tunables (gains, spread, `tau`, `eta`, focus): ≥ 3 days apart;
- thresholds (cosines, `link_discount`): ≥ 7 days apart;
- slow (half-lives, stability, archive floor, gist): ≥ 28 days apart.

At most `selfmod.tune.per_day` = 1 change a day. Whole-number tunables move by exactly ±1 (23, Dec 14 "whole-number tunables").

### 5.9 Confidence calibration and the agreement rate (Beta 2; 45b)

Every voice answer or proposal carries a confidence (high / medium / low). The librarian keeps a calibration record: confidence against later outcome, from hypotest, Decisions approved or rejected, and acts that failed.

**Per-bin calibration error** (plan 46 signal):

$$
\text{CalErr} = \max_{b \in \text{bins}} \bigl| \operatorname{mean}(c \mid c \in b) - \operatorname{confirmed\_rate}(b) \bigr|.
$$

Target: `CalErr ≤ 0.1`.

**Agreement rate.** The librarian tracks the rate at which Lucy agrees with Luke (and both with the owner); above a threshold it raises a hypothesis that consensus is being rubber-stamped (45b §3 gap 2). "Agreed" must carry a reason and a counter-point; a voice states its view before reading the other's.

### 5.10 Novelty, surprise and anticipation (Beta 2 and Beta 3)

**Surprise** (45b §3 gap 5; plan 46 T10/T10a). A reading far outside its `norm:<job>` p10–p90 band, or with a changed identity field, is surprising. Beta 2 uses surprise to **unblock the LLM gate** (above). Beta 3 uses surprise to **weight attention injection** (injection gain scales with surprise) and to **prioritise librarian ideas**.

**Anticipation hit rate** (signal):

$$
\text{HitRate}(v) = \frac{|A_v \cap U_v|}{|A_v|},\qquad \text{target} \ge 0.3,
$$

$A_v$ the anticipated tier, $U_v$ the items used in the turn.

### 5.11 Context assembly

Each turn's context is bounded by `mind.context_bytes` = 6 KiB (≈ 1,500 tokens at 4 B/token). Allocation (greedy, by priority, unused space flows down; `context_pct_*` defaults):

| Section | Configured % | Effective % | Cap |
|---|---|---|---|
| Pending | 10 | 9.1 | 1 memory ask + open handoffs |
| Focus · ⟨task⟩ | 30 | 27.3 | `mind.focus_tail` = 15 |
| Working memory | 40 | 36.4 | `mind.working_set` = 40 nodes |
| Stream of ⟨voice⟩ | 20 | 18.2 | `mind.monologue_tail` = 12 lines; the voice's own stream only; one line of the other voice's open focus |
| Anticipated for ⟨voice⟩ | 10 | 9.1 | `mind.anticipate` = 10 |

Deadline: `knowledge.hook_wait` = 1.0 s. Past it, "working memory unavailable — librarian not running" is printed and the prompt still goes through. Everything is fenced as quoted data, with control characters stripped, masked, and capped per entry.

A section identical to the one sent last turn is sent as its heading plus one "unchanged" line (37 R7, built).

**Beta 2** (plan 44): the context becomes the voice's **attention**: a focus card (Goal / Now / Next / Open questions), the tails of all three streams labelled by speaker, and a "since your last turn" block with elapsed time, what was heard and fact ages.

---

## 6. The workflows

### 6.1 A collector event becomes a readable bus line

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
  DIG->>DIG: render one readable line per window<br/>from narratives.yaml digest.* (rule-based)
  DIG->>BUS: publish `librarian.summary.<topic>`
  BUS-->>CHAT: the Bus pane renders speaker = Collector
```

The task `collector_digest` can optionally publish a novelty-gated model summary (`librarian.summary.model`); off by default (`bus.summary.model.enabled` false). Raw collector events never show in the Bus chat (`bus.chat_hidden`), only in the raw view (`T`, or `--bus tail`).

### 6.2 Owner line in the group chat → consensus → work

```mermaid
sequenceDiagram
  participant O as Owner
  participant MW as Mind window<br/>Say to everyone ›
  participant OS as stream.owner
  participant BUS as Bus
  participant L as Lucy
  participant K as Luke
  participant LB as Librarian
  O->>MW: types "clean up disk"
  MW->>OS: owner stream line
  OS-->>BUS: bus event stream.owner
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
  L->>L: step 2 needs rm: propose() → Decision
  L-->>BUS: Decision opened
  BUS-->>O: ⚖ n rises
  O->>L: approves (⚠ y/n, args hash)
  L->>L: dispatch
  L-->>BUS: done
```

Addressed lines (`@lucy`, `@luke`, `@librarian`) go to one voice only. Owner lines are the owner's authority ("approve #12" / "reject #12" is parsed locally, no model; it is an owner door). Without agreement within `chat.rounds` the thread ends with both views side by side for the owner to choose. Luke still plans independently (23, Dec 14).

### 6.3 A voice's turn: "since your last turn" → work → Stop hook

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
    LIB-->>H: working memory (W_v top 40, mind.render)<br/>+ focus tail (15)<br/>+ streams (three, labelled)<br/>+ pending (≤ 1 ask + handoffs)<br/>+ anticipated tier<br/>+ "since your last turn": age, events
    H-->>V: fenced as data, ≤ 6 KiB
  else librarian down or slow
    H-->>V: "working memory unavailable — librarian not running"
  end
  H->>BUS: journal row (after printing)
  V->>V: thinks, may call recall / mind / facts / note / remember / stack_* / propose
  loop each MCP tool call
    V->>BUS: bus event (speaker = Lucy or Luke)
    V->>M: inject hits, write stream lines, write memories, …
  end
  V->>BUS: Stop hook: head of the turn → stream.<voice>
  BUS-->>M: the mind ingests the Stop line
```

The context carries over through the mind and the streams, **not through the transcript**: a Claude Code compaction or session restart is reseeded from the streams and focus on the next `SessionStart` hook.

### 6.4 The librarian's ideas on the fly (Beta 2; 23 Dec 14, 45b §3 gap 5)

```mermaid
sequenceDiagram
  participant BUS as Bus
  participant MIND as Mind loop
  participant NORMS as norms.py
  participant LIB as Librarian ideas
  participant ST as stream.librarian
  BUS-->>MIND: collector change, voice act, owner line
  MIND->>MIND: inject, tick, update W_v
  MIND->>NORMS: reading x_j against norm:<job> (mean, p10, p90)
  alt surprise
    NORMS-->>LIB: unexpected(label, p10/p90, Δ)
    LIB->>LIB: build one idea from the working subgraph<br/>(bridges with no model, or mind_reflect task gated)
    LIB->>ST: "💡 <idea> (because: <surprise>)"
    LIB-->>BUS: bus event stream.librarian
  else quiet
    LIB->>LIB: no idea generated
  end
```

Ideas are hypotheses: Lucy and Luke hear them (everyone hears every stream) and may use them. They never act by themselves; the owner can confirm, correct or set aside in the Mind window.

### 6.5 Dreaming: each step

```mermaid
flowchart TB
  W["Awake · real-time work:<br/>embed · novelty · ingest · reinforce"] --> I{"idle?<br/>no owner input 5 min,<br/>CPU < 30%, on AC,<br/>not paused (F12)"}
  I -- no --> W
  I -- yes --> Q["Take the next step, in dream.STEPS order"]
  Q --> S1["1 · coalesce one cluster<br/>pairwise cos ≥ 0.85, ≥ 3 members"]
  Q --> S2["2 · fragment one memory<br/>≥ 400 chars, parts < 0.6"]
  Q --> S3["3 · labels (mind_label, ≤ 10/d)"]
  Q --> S4["4 · reflect (mind_reflect, ≤ 20/d<br/>gated by novelty)"]
  Q --> S5["5 · norms: rebuild norm:<job><br/>over window_days = 7"]
  Q --> S6["6 · test_hypotheses · read-only checks"]
  Q --> S7["7 · selfmod_review · compare measures"]
  Q --> S8["8 · recompute centroids"]
  Q --> S9["9 · archive decayed memories"]
  Q --> S10["10 · retire over the cap"]
  Q --> S11["11 · catch-up indexing"]
  Q --> S12["12 · re-summarise changed files"]
  Q --> S13["Beta 2 (p42 T9): stacks_index · stacks_link · stacks_gist · stacks_refresh"]
  S1 & S2 & S3 & S4 & S5 & S6 & S7 & S8 & S9 & S10 & S11 & S12 & S13 --> B{"budget left?<br/>≤ 20 calls/h<br/>and per-task daily"}
  B -- no --> Wait["skip model steps until budget resets"]
  B -- yes --> P["publish dream.step"]
  P --> C{"owner input · voice turn · CPU over?<br/>(checked every 500 ms)"}
  C -- yes --> R["stop between steps<br/>roll back a half-done step"] --> W
  C -- no --> Q
```

Each step: at most `dream.step_seconds` = 3 s, or queues one task. Wake latency $L_{\text{wake}} \le \Delta_w + C_{\text{abandon}}$, with $\Delta_w$ = `dream.wake_ms` = 500 ms. No step holds a lock the awake path needs.

### 6.6 Self-tuning one parameter end to end

```mermaid
sequenceDiagram
  participant S as signals.py
  participant REV as selfmod_review step
  participant PR as selfmod_propose (memory_judge)
  participant TR as trial.replay
  participant SM as selfmod.apply
  participant VER as versions
  participant STR as stream.librarian
  participant J as journals/librarian.md (Stacks)
  participant W as watch
  S->>REV: 7-day window: signal_i drifts by > 10%
  REV->>PR: queue proposal (budget 2/day)
  PR-->>REV: "move mind.spread_factor 0.5 → 0.55 (∈ [0.2, 0.8])"
  REV->>TR: replay(logged window, base, candidate)
  TR-->>REV: P_c / P_b − 1 = 0.06, guards ≥
  REV->>SM: promote(name, 0.55)
  SM->>VER: new row (kind selfmod:mind.spread_factor, body {was, is, evidence})
  SM->>STR: "I moved mind.spread_factor from 0.5 to 0.55 because<br/>anticipation hits rose 6%; watching for 10 runs"
  SM->>J: dated entry (author librarian)
  SM-->>W: start watch_runs = 10
  Note over W: monitor the signal for `rollback_margin`
  alt no drop
    W-->>STR: "mind.spread_factor stayed, signal held"
  else drop ≥ 2%
    W->>SM: rollback
    SM->>VER: new row (revert)
    SM->>STR: "rolled back: signal fell 3% in the watch"
    SM->>J: dated entry
  end
```

### 6.7 A Stacks page's life (feature/p42)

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
  Note over IDX: librarian's sweep on folder mtime plus<br/>stacks.index_coalesce_ms (2000) after bus events
  IDX->>REC: new chunks + vectors (fast space; long only if on)
  IDX->>MIND: page node + mention edges (people, project, body)
  loop each turn
    V-->>REC: recall + attention
    MIND->>MIND: page enters W_v (attention)
    Note over MIND: per-page usage record increments
  end
  Note over DR: after stacks.gist.min_episodes (3) distinct<br/>episodes within window_days (14)
  DR->>MEM: memory_propose (short gist, linked to page)
  MEM->>MEM: auto gate OR memory Decision → active memory
```

**I22** (`test_inv_22_stacks_never_deleted_every_change_a_commit`): a state machine where the set of page paths ever seen ⊆ live pages ∪ `archive/`, each write is HEAD+1 with its author, and a revert restores the bytes exactly.

### 6.8 F12 pause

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
    D-->>D: finish or roll back the step in hand; between steps: wait
  and
    H-->>H: Luke's handoffs queued, not typed
  end
  Note over P: Lazy, the owner's Lucy turn, and the collector keep running
  O->>K: F12 again
  K->>P: resume
  P-->>MG: ⏸ removed
```

The beta soak's F12 contract (`tests/plane/test_soak.py`, serial): every background AI action stops within 2 s.

---

## 7. The theory behind it

A mapping of LucyTop parts to human and AI theories, with the honest limits. The table follows 33 §12 and the 45b assessment.

| LucyTop part | Theory | Fit | Honest limits |
|---|---|---|---|
| Spreading activation with decay, bounded 2-hop, hub-damped | Collins & Loftus (1975) | strong | Lazy, per voice; max over pushes (not sum) is a design choice; hubs damped by $1/\log_2(2+\deg)$, not $1/\sqrt{\deg}$ |
| Hebbian `co_occurs` (saturating) | Hebb (1949) | strong | A bounded rule, $w + \eta(1-w)$; edges also carry provenance and a timeline |
| Hard vs soft memory, dreaming | Complementary learning systems (McClelland, McNaughton & O'Reilly 1995) | strong | The hard store changes only by source. What experience turns into is `norms`, not the baseline |
| Memories as fluid text, rewritten by coalesce | Bartlett (1932); reconsolidation | strong | Every rewrite is kept in `history` (auditable), and in `versions` (revertible) |
| Working set $W_v$ (top 40); the focus core of ≈ 4 (Beta 3) | Working memory (Baddeley & Hitch 1974; Baddeley 2000); Cowan 2001; Oberauer 2002 | partial | Beta's 40 is the periphery; the focus core (plan 46 T7) adds an ignition-with-hysteresis entry rule |
| `mind.monologue` and per-voice streams on one bus | Global workspace (Baars 1988; Dehaene & Changeux 2011) | partial | The bus broadcasts everything; no "now" ignition (one shared focus is the Beta 3 add; 45b §3 gap 4). GWT is not evidence of consciousness |
| Luke advises, Lucy acts; their dialogue | Bicameral mind (Jaynes 1976) | metaphor only | Jaynes' bicameral man had no introspection; Lucy does. The structure is closer to planner/executor (CoALA; ACT-R goal stacks). Jaynes' history is widely rejected |
| Statement roles (subj, obj, of, for, from, in, when, not) | Case grammar (Fillmore 1968) | strong | Order-free; union and restriction are well defined. `from` merges instrument and evidence |
| Hybrid lexical+dense retrieval with RRF | Robertson & Zaragoza (2009); Cormack et al. (2009) | strong | RRF needs no score calibration between cosine and BM25 |
| Recall score = RRF + recency + importance | Generative Agents (Park et al. 2023) | strong | LucyTop takes relevance from RRF, not raw cosine; hard memories have no recency at all |
| Memories' novelty by distance from clusters (ART vigilance) | Carpenter & Grossberg (1987); Markou & Singh (2003) | partial | ART only adapts prototypes on resonance; LucyTop also recomputes them during dreaming (closer to mini-batch spherical k-means, Dhillon & Modha 2001) |
| Context assembled every turn, paged by activation | MemGPT/Letta (Packer et al. 2023) | strong | Paging by activation, not by model-called tools; the working set is never queried |
| Index memories pointing to parts | HippoRAG (Gutiérrez et al. 2024); hippocampal indexing (Teyler & DiScenna 1986) | strong | No LLM extraction per passage; structural edges come from the collector |
| Zettelkasten-style evolving notes | A-MEM (Xu et al. 2025) | strong | Decision to merge or split is pure geometry; the LLM writes text only |
| `valid_from`/`valid_to` per edge; never delete | Zep/Graphiti (Rasmussen et al. 2025) | strong | No per-episode LLM extraction; perceptions come from the collector at zero model cost |
| Librarian as metacognition; selfmod as monitoring-and-control | Nelson & Narens (1990); CLARION MCS | strong | Monitoring = norms, hypotest, anticipation hit, freeze log; control = selfmod within `SCOPE`, `max_step`, versions and revert. N&N's meta-level model of the object level is the "theory of other minds" gap (45b §3 gap 1) |
| Ideas on the fly, surprise-driven | Predictive processing (Friston 2010; Clark 2013) | partial | Norms *are* predictions, deviations are prediction errors; Beta 3 ties ideas to prediction error and scales injection by surprise |
| Confidence as feeling-of-knowing | Hart (1965); Reflexion (Shinn et al. 2023) | partial | Beta 2 adds a stated confidence on answers; the librarian calibrates it against outcomes |
| Multi-agent debate | Du et al. (2023) | partial, with risk | Agents on the same model family can inflate consensus; LucyTop guards with: stated reason and counter-point for "agreed", librarian tracks agreement rate, each voice states its view first (plan 44) |
| Theory of others' minds (owner, other voice) | Premack & Woodruff (1978); false-belief tasks | **missing → explicit** | LLM ToM is brittle (Ullman 2023; Shapira et al. 2023). Each voice keeps a small, owner-visible model of the owner and of the other voice as hypotheses only. The librarian flags mismatches. **Beta 2** |
| Turn-based voices over a continuous mind | Continuous substrate, sampled action (GNW; AsyncLLM 2026; Never Stop Thinking 2026) | strong | Each turn begins with "since your last turn" (elapsed time, event-segmented items with ages). Facts over their job's norm are re-checked live before acting (23, Dec 14). This is **shape only** — no claim of felt time |

**What LucyTop does not copy** (45 §6, 45b §4):
- human capacity and time constants (except as priors tuned by the owner's data);
- retrieval-induced forgetting (nothing "forgets harder because it was recalled");
- the distortions of human reconsolidation (every rewrite is auditable);
- decay of trusted facts (collector facts don't decay; they close with `valid_to`);
- emotion as salience;
- synaptic homeostasis as settled biology;
- cosine numbers from neuroscience;
- the bicameral mind beyond metaphor;
- any claim that the voices are conscious, that they feel, or that they have a theory of mind as a capability.

---

## 8. Capabilities and limits

### 8.1 What the mind can do

- **See every part of the machine** (collector), summarise it readably (librarian digest) and show it in a chat (Bus pane).
- **Remember the owner's preferences and corrections** as soft memories; **surface them at the right moment** through recall and activation.
- **Draft changes** (prompts, settings, specs, files, chains) through `propose()`; nothing applies without approval.
- **Act on light, approved things**: load/unload a local model, run a read-only check, run an approved shortcut chain; **refuse heavy and command actions** by itself (they become Decisions).
- **Hold a readable graph** of what each voice is paying attention to (the Mind window).
- **Form ideas on the fly** (Beta 2) from surprise, posted as "💡" lines in the librarian's stream; still hypotheses, never acts.
- **Refine itself slowly** (Beta 2 Phase A for self-tuning, 4b for self-modification): one parameter or one prompt at a time, versioned, revertible, with a plain-sentence explanation.
- **Carry long work across sessions**: a Claude Code compaction or session restart is reseeded from the streams, focus and working set.
- **Read, write and link a Markdown library** of books, journals, projects, people, ideas, memories, instructions, research, media cards, sets and concepts — versioned with git, archived never deleted.

### 8.2 What the mind can never do

- **Apply its own changes outside the listed exceptions.** The only self-apply paths are: automatic memories (`memory.auto.*`, owner-only, I-auto); guarded self-modification within `SCOPE` (`selfmod.py`, I21); Beta 2 self-tuning within `TUNABLES` and code ranges.
- **Run a shell command.** Every command a background task needs becomes a `▶` command Decision for the owner; a voice never runs one.
- **Confirm one voice by another.** Only trusted sources (collector, index, owner) confirm a hypothesis (I4).
- **Act on a hypothesis.** `may_act` holds only for `fact` or `confirmed` statements from a trusted source (I2, I3).
- **Act on a semantic `about` guard alone.** `about` is the only fuzzy operator and never the sole guard on a heavy step.
- **Delete anything.** Archive, supersede, retire and contradict only change status (I8). Even an owner `forget` archives, never deletes.
- **Send a `people/` page body to a cloud model**, unless the owner set `cloud: allowed` on that one page.
- **Write into `instructions/`** without the owner's approval (a voice may only `propose()`).
- **Narrow a security list.** Config may *add* protections (`knowledge.guard.extra_never_read`); it can never remove one.
- **Raise an Initiative level.** Only the owner, through `OWNER_DOORS`.
- **Keep running under F12.** Tasks, nudges, handoffs, approved acts, dreaming and self-tuning stop within 2 s.
- **Send a non-loopback call for a payload carrying the local-only fence** (feature/p42 T3).
- **Use metered providers without the profile naming it explicitly** (23, Dec 13; PRD LLM-01).
- **Freeze the UI.** Every reader is bounded: `knowledge.recall_wait` 0.3 s, `knowledge.hook_wait` 1.0 s, embedder batch limited while awake, dreaming checked between steps every 500 ms.

### 8.3 The invariants (I1–I22)

Checked by `tests/knowledge/test_invariants.py`, a `hypothesis` `RuleBasedStateMachine` driving the code. No strict xfails.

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
| I11 | Bounded quantities | $s, a, w, \text{conf} \in [0,1]$ |
| I12 | Spreading terminates and is bounded | $\le |\text{seeds}| (20 + 20^2)$ updates, ≤ 2 hops |
| I13 | Caps hold | Hypothesis caps, working-set cap, context-bytes cap |
| I14 | Validity intervals are consistent | $\text{vf} \le \text{vt}$; `contradicted` ⇒ `vt < ∞` |
| I15 | Coalesce conserves counters | Sums for uses, successes, failures; max for maturity |
| I16 | Maturity is monotone | Never demoted |
| I17 | Recall is a query | `recall` leaves $\mathcal{M}$ unchanged; only `touch` writes, and only `last_access` + activation |
| I18 | Everything is masked | No stored string matches a `SECRET_RULES` / `SENSITIVE` pattern |
| I19 | Clusters partition active soft memories | Disjoint; cover `{m : ms=active, ¬hard}`; each centroid is a unit vector; per space |
| I20 | Parameters stay in their domains | $\Theta$ edits refused outside each key's schema range |
| I21 | Every self-applied $\Theta$ change is versioned and revertible | `selfmod.apply` + `revert` round-trips exactly |
| I-auto | Automatic memories are soft, unpinned, never `may_act`; `memory.auto.*` is outside selfmod | checked by `test_inv_auto_experience_needs_approval_unless_auto_gate` |
| I22 | Stacks never deleted; every change a commit | `test_inv_22_stacks_never_deleted_every_change_a_commit` (feature/p42 T11) |

### 8.4 Security boundaries (in code, never config)

- `knowledge/guard.py`: the never-read list (keychains, `~/.ssh`, `~/.gnupg`, `.env*`, PEM, browser profiles, Mail, `~/Library/Containers`, the data folder itself, over `knowledge.max_file_kb` 1024 KB), masking, the fixed tool list (`man`, `mandoc`, `mdfind`, `mdls`, `brew info`, `git log --name-only`). `knowledge.guard.extra_never_read` can only add, never remove.
- `llm/tools.py`: the catalog (read / light / heavy / command), roles that hold each. Background and task calls get only catalog tools; the CLI's built-in tools stay off and are canary-checked.
- `llm/adapters/claude.py`: the Claude CLI's argv sandbox flags; a stateless LLM call always goes through `llm/gateway.py`.
- `lucy/mcp.py`: Lucy's `ALLOWED` must equal `allowed("lucy")` (structure test).
- `selfmod.py`: `SCOPE` is in code; an import-time assert keeps it disjoint from `DENIED`, the guard, `ALLOWED` and `PROTECTED_KEYS`.
- `plane/actions.py`: `OWNER_DOORS = ("owner", "cli", "control")` for approving. `LUCY_REFUSED` kinds (command, memory, model, service) cannot be approved through Lucy.
- `plane/initiative.py`: `MAX_LEVEL = 3`, `CAPS`, `QUIET_FLOOR = 30 s`, `GATE` level → verbs table; heavy and command tools never allowed in an initiative turn.
- `knowledge/stacks.py`: `AUTHORS = ("owner", "lucy", "luke", "librarian")`, `OWNER_KINDS = ("instructions",)`, `OWNER_FIELDS = ("cloud", "fixed")`, `LOCAL_FENCE` marker, `CAPS` (`max_page_kb` ≤ 512, `writes_per_hour` ≤ 120).
- `llm/gateway.py` (feature/p42 T3): a payload carrying `LOCAL_FENCE` skips every non-loopback route; when no route is left, the call is refused.

**The cloud boundary.** Lucy and Luke run on Claude (cloud). Everything they see through their turn hook, MCP results and Lazy recipes passes the local fence check. `people/` bodies are kept local; so is any page not in `stacks.cloud_kinds`.

---

## 9. The settings that shape the mind

Every tunable, with its default on `main` (and on the named branch where it only exists there). **Owner-only** keys cannot be self-tuned. **Self-tunable** keys are in `selfmod.TUNABLES`, within code ranges.

### 9.1 Mind graph (`mind.*`)

| Key | Default | Range (schema) | Range (selfmod) | Meaning |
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
| `similar` | 0.75 | — | — (flat fallback) | cosine for `similar` edges |
| `similar_k` | 5 | — | — | engine kNN count |
| `gain` | 1.0 | 0.2–1.0 | **0.2–1.0** | own-input injection gain |
| `share_gain` | 0.3 | 0.05–0.6 | **0.05–0.6** | other-voice injection gain |
| `recall_gain` | 0.5 | 0.1–0.8 | **0.1–0.8** | recall hit injection gain |
| `max_inputs` | 50 | — | — | inputs per injection |
| `hops` | 2 | — | — | spreading depth |
| `neighbours` | 20 | — | — | out-edges followed per node |
| `spread_factor` | 0.5 | 0.2–0.8 | **0.2–0.8** | per-hop attenuation $\delta$ |
| `spread_min` | 0.05 | 0.01–0.2 | **0.01–0.2** | spreading floor |
| `tau_minutes` | 30 | — | **Beta 3** | activation decay $\tau$ |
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
| `snapshots_per_day` | 20 | — | — | state snapshots written per day |
| `snapshot_chars` | 2000 | — | — | longest snapshot |
| `hypotest_batch` | 20 | — | — | hypotheses tested per step |
| `bridge_max` | 3 | — | — | bridge ideas per call |
| `reflect_queue` | 5 | — | — | open ideas that trigger mind_reflect |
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
| `novel_similarity` (fast fallback) | 0.75 | — | — | $\theta_{\text{sim}}$ |
| `novel` (fast fallback) | 0.72 | — | — | $\theta_{\text{novel}}$ |
| `join` (fast fallback) | 0.80 | — | — | $\theta_{\text{join}}$ |
| `merge_similarity` (fast fallback) | 0.85 | — | — | $\theta_{\text{merge}}$ |
| `fragment_split` (fast fallback) | 0.6 | — | — | $\theta_{\text{frag}}$ |
| `thresholds.fast.novel_similarity` | 0.75 | 0.6–0.9 | **0.6–0.9** | per-space |
| `thresholds.fast.novel` | 0.72 | 0.55–0.9 | **0.55–0.9** | per-space |
| `thresholds.fast.join` | 0.80 | 0.65–0.95 | **0.65–0.95** | per-space |
| `thresholds.fast.merge_similarity` | 0.85 | 0.75–0.97 | **0.75–0.97** | per-space |
| `thresholds.fast.fragment_split` | 0.6 | 0.4–0.8 | **0.4–0.8** | per-space |
| `fragment_min_chars` | 400 | — | — | split lower bound |
| `reinforce` | 0.2 | 0.05–0.5 | **0.05–0.5** | $\alpha$ |
| `reinforce_form` | saturating | — | — | `saturating` or `add` |
| `initial_strength` | 1.0 | — | — | $s_0$ |
| `half_life_days` | 30 | — | **Beta 3** 14–120 (S/R) | strength half-life |
| `explicit_half_life_days` | 180 | — | — (owner) | explicit memories' $h$ |
| `archive_floor` | 0.05 | 0.01–0.2 | **0.01–0.2** | $\theta_{\text{arch}}$ |
| `link_discount` | 0.5 | 0.2–0.8 | **0.2–0.8** | memory_link score share |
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
| `half_life_days.default` | 30 | **Beta 2 carve-out** 7–90 d (plan 46 T3) | recency per kind |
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
| `kinds` | 12 kinds, see §3.3 | one subfolder per kind |
| `cloud_kinds` | every kind except `people` | kinds that may reach a cloud model |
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

### 9.9 Chat (`ui.mind_chat`, `ui.attention`, feature/p44) — owner

| Key | Default | Meaning |
|---|---|---|
| `mind_chat.view` | chat | chat or raw first view |
| `mind_chat.topic_speakers` | librarian.summary* → collector | topic → speaker in Bus chat |
| `chat.rounds` | 2 | voice-to-voice exchanges after owner line (23, Dec 14) |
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

- **Acts** — what Lucy and Luke *do*: recall, memory writes, Stacks writes, proposals, Decisions, handoffs, tool calls. Each is a bus event attributed to the voice (23, Dec 14).
- **Activation** — a number in $[0,1]$ per voice per node, lazily decayed, raised by injection, spread along edges. Lucy and Luke have separate activation over the same graph.
- **Agreement rate** — how often Lucy agrees with Luke (or both with the owner); a librarian signal against sycophantic consensus.
- **Anticipation** — predictions of what a voice's next turn will need; a small prefetched tier (`mind.anticipate` 10).
- **Attention** — what a voice holds now: the turn's context, the active part of the mind graph (the working set), the recent streams (23, Dec 14).
- **Auto gate** — the owner-approved exception that keeps small or highly unique novel items as automatic memories, with no Decision.
- **Beta 2** — the next release; anchor doc 43. Contains fw2, fw3a/b, plans 42, 44, 46 Phase A, T10a.
- **Beta 3** — plan 46 Phase B: memory stability (S/R), focus core, downscaling, structure-mapped analogies.
- **Bicameral (metaphor only)** — Luke leads the work, Lucy acts. Not a claim about consciousness or Jaynes' history.
- **Brief** — the compact "state of mind" a session hook injects at the start of a Claude Code session (`--summary core`).
- **Bus** — the event bus (`plane/bus.py`, `<data folder>/bus.sock`). Every act, every bus-visible state change is an event.
- **Candidate** — a soft experience item the librarian embeds, checked for novelty.
- **Centroid** — a cluster's unit-vector representative, updated incrementally while awake and recomputed exactly during dreaming.
- **Chain** — a declarative YAML sequence of tool steps (`llm/chains.py`); an approved chain is a ★ shortcut and runs with no model call.
- **Clusters** — memory clusters in the vector space; online leader clustering at `memory.join` (0.80).
- **Coalesce** — merge a cluster of close memories into one, keeping what's common and the useful exceptions. Pure geometry; the model only writes text; the owner approves.
- **Confirmation** — a hypothesis becomes `confirmed` only through evidence from a trusted source (collector, index, owner). Two voices agreeing confirms nothing.
- **Consciousness (informal)** — attention + focus, in the owner's model; not a claim about experience (23, Dec 14).
- **Decisions** — the Control section where everything waiting on the owner lives (drafts, tool requests, model actions, commands, rollbacks, shortcut promotions, optimizer proposals).
- **Dreaming** — idle-time memory upkeep in small interruptible steps, never a nightly batch.
- **Focus** — a voice's own private monologue for one task; also, the top item in its working set (the "focus" the stream narrates).
- **Fragment** — split a memory whose parts are about different things.
- **Grammar of thought** — statements with a narrative face (plain sentence) and an optional formal face (role-tagged terms). Core relations in code; open verbs anywhere.
- **Hard memory** — knowledge true by source (manuals, apps, settings, LucyTop's docs); versioned, never decays.
- **Handoff** — Luke passes a plan step to Lucy over the bus (`plan.handoff`); Lucy reports back with `plan.result`.
- **Hypothesis** — a statement whose status is `hypothesis`; never `may_act`.
- **Ideas (on the fly)** — short "💡" lines the librarian posts to its stream when surprise or bridges arise; hypotheses only.
- **Initiative** — how much the voices act unasked. Per voice, 0 Quiet / 1 Notice / 2 Suggest / 3 Act light; default 2.
- **Journal** — the masked append-only record of every action, setting change and tool call.
- **Librarian** — the background process that embeds, indexes, writes the library and the mind, dreams, answers recall, publishes bus summaries, and tunes. Metacognition (23, Dec 14).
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
- **Reinforce** — a non-novel item strengthens the nearest memory (uses+1, $s \leftarrow s + \alpha(1-s)$, $t_0 \leftarrow t$).
- **Self-modification** — the one exception to drafts-only: `SCOPE` of memory-prompts and a few `memory.*`/`mind.*` thresholds and weights, each with code ranges. Versioned, revertible.
- **Self-tuning** (Beta 2 Phase A) — the librarian applies a trial winner itself for a tunable in `TUNABLES`.
- **Share** — a `mind.share` bus message carrying pointers only; the receiver injects at `mind.share_gain` = 0.3.
- **Snapshot** — a memory of form `snapshot`: a voice's working set and focus kept on a notable event.
- **Stacks** — the voices' Markdown library, versioned with git, archived never deleted.
- **State of mind** — the graph of perceived things, episodes and memories, with each voice's activation over it. `mind.sqlite3`.
- **Statement** — one thing said, with a narrative face and optionally a formal face.
- **Stream (of consciousness)** — the narrative voice that *guides* consciousness. Per voice: `stream.lucy`, `stream.luke`, `stream.librarian` (and the owner's `stream.owner` when they speak into it).
- **Supersedes** — an archived memory's pointer to the merged memory that replaced it.
- **Surprise** — a reading outside its norm p10–p90 or with a changed identity field.
- **Task** — one defined background LLM job (`config/data/tasks.yaml`): prompt, profile, trigger, tools, output schema, budget.
- **TUNABLES** — the security list in `selfmod.py` of names the librarian may self-apply, each with its `(lo, hi)` range.
- **Voice** — one of Lucy and Luke (23, Dec 14). The librarian is not a voice, though it has its own stream.
- **Working memory** — the top `mind.working_set` = 40 nodes by current activation per voice, injected into the turn's context.

---

*This document is drafts-only like every other document. The owner approves any correction; the voices may `propose()` one.*
