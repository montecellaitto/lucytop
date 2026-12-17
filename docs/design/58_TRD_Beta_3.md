# 58 · TRD: LucyTop Beta 3 (technical requirements)

**Status:** ADOPTED for Beta 3 work, Dec 17. **Owner:** Ish.
**Read with:** 57 (the PRD: users, goals, requirements, acceptance), 56 (the milestone plan), 56a (the kickoff prompt). The design detail is in 52 (architecture and contracts), 54 (interface), 55 (mind theory) and 59 (memory and storage, the full data plan). Where this TRD and those docs differ on a design point, they win; this TRD fixes the build: components, data, interfaces, constraints, the choices already made and what not to build.
**Code base:** `main` at 4580d6b (Beta 2 plus M0). Paths are under `src/lucytop/` unless they start with `config/`, `tests/`, `docs/`, `tools/` or `app/`.

## 1. Architecture in one picture

```
  owner ──► clients (Tauri app · terminal client · CLI)            owner doors live only here
               │  one typed protocol (Unix socket + loopback WebSocket)          (M6)
               ▼
  ┌──────────────────────────────── the daemon (login service) ────────────────────────────────┐
  │  collector ── state.changed ─┐                                                              │
  │  task runner (gateway) ──────┤                                                              │
  │  librarian (mind loop, ──────┤        THE BUS: conversational pub/sub                       │
  │    recall, dreaming)         ├──►  durable segments (SQLite) + live fan-out (bus.sock)  ◄──┤
  │  session host (Mike, Luke, ──┤     every participant publishes and subscribes by topic      │
  │    Lucy as claude -p)        │     and conversation                                         │
  │  tools host ─────────────────┘                                                              │
  └──────────────────────────────────────────────────────────────────────────────────────────────┘
        stores: world record (state.sqlite3) · bus segments · mind.sqlite3 (ideas) ·
                knowledge.sqlite3 (+ vectors as rows) · Stacks (git) · config + overlays
```

The daemon is a set of supervised processes that already exists in part (collector, task runner, librarian) plus two new ones (session host, tools host). Clients only read state and send requests; closing a client stops nothing.

## 2. Components

| Component | Process | Owns | Never does | Status |
|---|---|---|---|---|
| **Collector** (`plane/collector.py`, `jobs/`, `models/` jobs, `native/`) | Collector (login service) | Machine readings into the world record; `state.changed.<job>`; the bus server today | Call a model; write memories, ideas, Stacks or a stream | Exists |
| **Storage layer** (`storage/`, new) | Library in every process | Opening every SQLite file one tuned way; one writer thread per file; the bus log | Anything but storage | **New, M1b** |
| **Bus** (`plane/bus.py` over `storage/`) | Writer in the daemon; clients everywhere | The conversational pub/sub: durable append, topic and conversation subscriptions, resume by id | Lose, reorder or repeat a message within one segment | Exists (rolling buffer); **durable in M1b** |
| **Task runner** (`plane/tasks.py`, `llm/`) | Supervised child | Background model calls through the gateway, grants, chains | Use a shell; run while paused | Exists |
| **Librarian** (`knowledge/`) | Supervised child | Embedding, recall, the mind loop (perceive, attend, remember, recall, learn), dreaming, the fold of the bus into the idea graph; Mike's automatic mode | Read outside the guard; let a caller load a model | Exists; **split and extended M3, M4** |
| **Session host** (`plane/session.py`, new) | Supervised child | Mike, Luke and Lucy as headless `claude -p` sessions; their stdin and stdout; subscriptions per voice; the router; the Approvals queue; the response assembler; PTYs (M6) | Approve anything; write to a voice's stdin anything `local_only` bound for a cloud engine | **New, M5** |
| **Tools host** (`plane/toolhost.py`, new) | Library first (M1), supervised child when the daemon API lands (M6) | Running folder tools and chains in subprocesses with a timeout, a scratch folder and masked I/O | Run an unapproved hash; grade a screen, input or network tool below `heavy` | **New, M1** |
| **Daemon API** (`plane/api.py`, new) | In the daemon | One typed protocol for clients: requests and one event subscription | Accept an owner-door call from a non-owner client | **New, M6** |
| **Models manager** (`plane/models.py`, new) | In the daemon | Hardware tier detection, providers, profiles, load and unload as tools | Install or pull anything without the owner's yes | **New, M6** |
| **Clients** (`ui/` curses, `app/` Tauri) | Separate processes | Drawing, owner doors (keys, buttons), the Pad's sandboxed renderers | Collect on their own; call an owner command from a Pad frame | curses exists; **Tauri M7** |
| **Hands** (`tools/app.*`, `ax.*`, `browser.*`, `screen.*`; signed helper) | Tools host plus one signed helper | The route ladder; the macOS permissions | Send synthetic input into a door window; read or type a secret | **New, M9** |

## 3. The conversational pub/sub (core)

The owner's ruling (Dec 17): "it can be light but we need a conceptual pub sub, the conversational pub sub." The bus is the corpus callosum (55): the one place the participants meet. Build everything that passes between participants on it.

### 3.1 Concepts

| Concept | What it is | Where it lives |
|---|---|---|
| **Participant** | Anything that publishes or subscribes: `owner`, `mike`, `luke`, `lucy`, `librarian`, `collector`, `tools`, `pad`, a client | `from` / `to` in the envelope (`component:function`) |
| **Topic** | A dotted name for what a message is about (`say`, `idea`, `state.changed.storage`, `tool.result`, `loop.changed`) | `to` in the envelope for published messages; the segment's `topic` column; subscriptions match by `fnmatch` pattern, as today |
| **Conversation** | A thread of related lines (the owner's line, the voices' replies, handoffs, results). Today's `plane/chat.py` conversations become this field | `conversation` column (the first line's id, as today) |
| **Subscription** | A participant's standing interest: topic patterns, conversations it follows, and the ideas in its working set | Held by the subscriber; voices' sets are kept by the session host and shown on the system map |
| **Listen** | Receiving a message by subscription. Raises the listener's attention on what it touches. Costs no model turn | Librarian's `Mind.listen` for the arithmetic; the session host for delivery |
| **React** | Deciding whether to answer, from the listener's own perspective: relevance to its working set, its role and the response dials, in arithmetic first. A model turn runs only on ignition (a direct ask, a `wake`, or relevance above the voice's ignition threshold) | Session host (gate) plus the librarian's scores |
| **Inject** | Publishing a voice's own `thought`, `idea`, `observe`, `propose`, `result` or `reply` during its turn. The others hear it by subscription | The voice's stream-json output, mapped to bus messages by the session host |
| **Murmur** | A cheap, arithmetic-only note from a voice that heard something relevant but did not ignite (55, "hear, murmur, speak") | Bus topic `murmur`, attention only |

### 3.2 Rules

1. **Nothing between participants goes around the bus.** A direct request (recall, a tool call, a Pad show, a delivery into a voice's stdin) goes point to point for speed and is also appended to the bus with `from`, `to` and `cause`.
2. **Listening is free; speaking is gated.** Hearing raises attention only. Thoughts and ideas never wake anyone (invariant 3); only `wake` (attention, gated) or `deliver` (Mike routing an owner line) starts a turn.
3. **Every voice has its own perspective.** Its subscription set, working set, role and dials decide what it hears as relevant. Two voices hearing one line can react differently.
4. **The owner's line reaches the conversation's voices verbatim** (invariant 1). Mike adds a routing note beside it, never inside it.
5. **Durable and replayable.** Replaying the bus reproduces the graph (M3) and who heard what (the `deliveries` index, §4.3).
6. **F12 holds** `wake`, voice `deliver`, `handoff`, `tool.call` and running actions. Publishing and listening continue; the owner's `say` and `decide` still flow.
7. **Light.** One durable log in SQLite and fan-out over the existing local socket inside the daemon. No broker process.

### 3.3 Today, and what changes

Today the pieces exist but are split: `events` is a rolling two-day buffer, `plane/chat.py` delivers owner lines by `tmux send-keys`, voices hear each other through streams (`Mind.listen`), and handoffs, recall and MCP calls are not on the bus. M1b makes the log durable, M2 puts every inter-participant message in one envelope with `conversation`, M3 makes the graph a fold of it, and M5 moves delivery and voice output onto it through the session host. Keep `plane/chat.py`'s filing by meaning, time and people: it becomes the code router Mike stands on, and the fallback when Mike is down.

## 4. Data and storage

The full plan, with schemas, paths, jobs and the migration, is **59 (Memory and Storage)**, written from the architecture's §K. This section fixes the shape the code must reach.

### 4.1 Stores

| Store | Holds | Writer | Kind | Change |
|---|---|---|---|---|
| `state.sqlite3` (the world record) | Latest readings, history, changes, metric rollups, actions, tasks, LLM call accounting, the `responses` table (M5) | Collector for readings; each subsystem for its own tables | Exact, evictable by budget (machine state only) | M3 moves memories, memory links, journal, episodes, lineage and conversations out |
| `bus/bus-YYYY-MM.sqlite3` | Every message, one segment a month, closed months read-only | The bus writer (one per daemon) | Durable, kept until the owner's forget | **New, M1b** |
| `mind.sqlite3` | Ideas, idea revisions, links, refs into the world record, related embeddings' ids, activation per voice, `folded_to` | The librarian's fold loop | A fold of the bus, rebuildable by replay | M3 |
| `knowledge.sqlite3` | Library docs and chunks, FTS5, file map, fingerprints, **vectors as rows** | Librarian | Rebuildable | M4 (vectors from `.npz` to rows; `.npz` only a fast-start cache) |
| Stacks (git) | Markdown pages, the self pages (M5) | Owner, voices, librarian; one author per commit | Versioned | Self folder M5 |
| `backups/YYYY-MM-DD/` | `VACUUM INTO` snapshots of every file | Backup job | 7 daily, 4 weekly, 12 monthly; closed bus segments kept | **New, M1b** |

### 4.2 Storage layer rules (M1b)

- One module opens every SQLite file: WAL, `synchronous=NORMAL`, `temp_store=MEMORY`, `foreign_keys=ON`, sized `cache_size` and `mmap_size`, a busy timeout, STRICT tables for new tables, the schema checked once at process start (not per open).
- Connections stay open per process. One writer thread per file batches inserts (about every 50 ms) in one transaction. Readers never block it (WAL).
- The 31 current connect sites move to it with **no schema change** first, then the bus moves.
- Paths, sockets and the backup folder come from the platform layer; `bus.sock` lives in the data folder (a path-length link in `$TMPDIR` only when the AF_UNIX limit forces it, pointing at the same log).

### 4.3 The durable bus (M1b, M2)

- **Table `messages`** per segment: `id` (one global integer sequence across segments), `at`, `topic`, `src` (`from`), `dst` (`to`), `kind`, `cause`, `conversation`, `intent`, `rev`, `prev`, `local_only`, `body` (JSONB). Indexes on `topic`, `kind`, `cause`, `conversation`, `src`. FTS5 over body text. `refs` and `tombstones` tables.
- **Index `deliveries`**: which subscriber was handed which message id, so "who heard what" is replayable.
- **Migration:** `store.publish` becomes a shim that writes both the old `events` table and the bus; subscribers move to the log; the log is seeded from what `events` holds; then `events` stops being written. Same JSON-lines protocol on `bus.sock`, resume by id across segment boundaries.
- **Forget:** delete the rows and their lineage, leave a tombstone, rewrite that month's segment.
- **Routine readings stay in the world record.** A reading reaches the bus as `state.changed.<job>` (pointer and counts), not as a copy of the rows.

### 4.4 The idea graph (M3)

`mind.sqlite3` gets `ideas`, `idea_revisions`, `links` (typed: `part_of`, `predicts`, `supports`, `contradicts`, `similar`, `lineage`, `mentions`), `refs` (into the world record), `related` and `folded_to`. A fold loop applies bus events in id order; a crash replays from `folded_to` with nothing doubled. The walk runs on an adjacency held in RAM. Machine entity nodes leave the graph and become refs. Beta 2 memories migrate as ideas with lineage intact, behind a backup.

### 4.5 Vectors and models (M4, M6)

- Vectors are rows (`item`, `space`, `model`, `dim`, `vec`), one insert per embed, loaded into one in-RAM numpy matrix per space at start. Search stays exact.
- **Tier 0** (default, every machine): MiniLM over onnxruntime, no reranker, fusion by rank, no local LLM.
- **Tier 1** (about 16 GB, opt-in): Qwen3 0.6B embedder and reranker through Ollama as a new space. **Tier 2** (32 GB and up, opt-in): Qwen3 4B. A new space fills in the background when idle and recall switches to it only when it is complete and the evals say it helps on that machine. Never an overwrite. Profiles pin each model by digest.

### 4.6 Eval data must stay light

M0 freezes about 1.4 GB per recording. Keep the recorded day, but freeze only what the questions and replay need (the day's bus slice, the items the questions name, their links), and keep a full copy only behind an explicit flag. A full `--evals` run should finish in a few minutes on a laptop.

## 5. Interfaces

### 5.1 The message envelope (canonical: 52 §3.2)

```
{ id, at,
  from: component[:function], to: component | topic,
  kind, cause, conversation?, intent?, loop?, refs[],
  rev?, prev?, confidence?, local_only, body }
```

- `kind` values are listed in 52 §3.2. `murmur` (§3.1 here, from 55's "hear, murmur, speak") is proposed for M2 and needs the owner's yes like any envelope change. On the bus, `to` holds the topic for published messages and a participant for direct ones; the segment stores it in the `dst` column and keeps a separate `topic` column (the topic, or the kind for direct messages) so subscriptions match one column. Schemas: one JSON Schema per kind under `config/data/schemas/messages/` (M2). The final contracts are recorded in 52 §3, not in a new doc.
- **One response per ask:** `say`, `deliver`, `assign`, `handoff`, `recall.query` and `tool.call` each get exactly one `response` whose `cause` is the ask's id, revised in place (52 §3.2).
- **The eight invariants** (52 §3.3) are contract tests over recorded traffic (a real day plus doc 51's simulated day). Invariant 8's size and rate bounds are **transport limits on messages**, not limits on behaviour.

### 5.2 Transports

| Transport | Carries | Milestone |
|---|---|---|
| `bus.sock` (Unix socket, JSON lines) | Subscriptions and live fan-out, resume by id | Exists; durable log M1b |
| `recall.sock` | `recall.query` → hits with path, strength, origin, `local_only` (also put on the bus) | Exists; origin M4 |
| MCP stdio (`lucy/mcp.py`) | Catalog tools for each role (`ALLOWED` = `allowed("lucy")`) | Exists; folder tools M1 |
| Session host ↔ `claude -p` | stream-json on stdin and stdout; `--permission-prompt-tool` turns native tool requests into Decisions | M5 |
| Daemon API (Unix socket and loopback WebSocket) | Requests (`act`, `say`, `decide` from owner clients only) plus one event subscription | M6 |

### 5.3 Tool contract (M1)

`tools/<name>/tool.yaml`: `name`, `purpose` (one line), `inputs`, `outputs`, `grade` (`read`, `light`, `heavy`), `needs` (`screen`, `input`, `network`, `files`, platforms), `roles`, `timeout`. Code, README and a test beside it. Repo tools are built in; data-folder tools are the owner's and the voices'. The approval pins a hash of the whole folder. Any `screen`, `input` or `network` need floors the grade at `heavy` in code. The tool host journals every run with its inputs (masked), exit, duration and outputs under `<data>/artifacts/`.

### 5.4 CLI added in Beta 3

`--evals` (M0, done) · `--tool NAME …`, `--tools list|approve` (M1) · `--backup now|status|drill` (M1b) · `--bus tail [--conversation ID]` with the new tags (M2) · `--loops` (M3) · `--recall` with origins (M4) · `--say` through Mike (M5) · `--models status|tier` (M6).

## 6. Constraints

| Constraint | Rule | Checked by |
|---|---|---|
| **Light** | No servers. No new required dependency in the base install. Optional extras off by default | Stays-light structure test (M1b) |
| **Hardware tiers** | Tier 0 default; bigger tiers only on the owner's request; nothing installed or pulled without a yes | M6 test on an 8 GB profile |
| **Engine** | The owner's Claude Code subscription through headless `claude -p`; the unmodified binary, the owner's login; never the paid API, never `--bare` | `tests/test_guards.py` and the gateway guard |
| **Platforms** | macOS is the release target; Linux through the platform layer and fakes; Windows later | Storage and stays-light tests run on both |
| **Security in code** | The catalog and grades, owner doors, the confirm guard, masking, the indexer guard, F12, `local_only`; every new door, grade or never-touch rule gets a structure test | `tests/structure/` |
| **No hard caps on behaviour** | Gauges and response dials, never per-voice allowances. Numeric ranges only as internal sanity bounds and transport limits | Contract test M5: no voice behaviour limited by a numeric allowance |
| **Never touch the live session** | Scratch `LUCYTOP_SOCKET`, `HOME`, `PATH`, `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test` | CLAUDE.md rules |
| **Upgrade in place** | Every schema change has a migration run by `--upgrade`, a backup first, a test on a copy of real data | Migration tests |
| **Performance budgets** | Bus append p99 under 5 ms at 2,000 events a second (M1b); recall p50 under 50 ms and p95 under 150 ms at 100k ideas, a 2 to 3 hop walk under 30 ms (M4); UI frames never wait on the store (state plus deltas, M6, M7) | `slow` + `serial` tests |
| **Tests** | Tests first; the default suite while working, `LUCYTOP_FULL_TESTS=1` before calling a milestone done; evals no worse than M0 | 56a |

## 7. Tech choices already made

| Area | Choice | Instead of | Why |
|---|---|---|---|
| Every store | SQLite (WAL, tuned, one writer per file) | Postgres, DuckDB as primary, LMDB | Standard library, multi-process readers, FTS5 built in, one file per store to back up |
| The bus | Durable SQLite segments plus fan-out over `bus.sock` | NATS JetStream, Redis streams, Kafka | One user, one machine, every producer already in one daemon; the envelope keeps the door open |
| Vector search | Exact numpy cosine in RAM, vectors durable as rows | FAISS, hnswlib, Qdrant, Chroma, sqlite-vec | Fine to about 200k vectors (2.2 ms measured); an ANN index slots behind the engine interface later, optional |
| Embedder | MiniLM over onnxruntime (tier 0) | A hosted embedding API | Local, small, already pinned by sha256 |
| Bigger local models | Qwen3 embedder and reranker through Ollama, opt-in tiers | Bundling Ollama or a model in the base install | Light by default |
| Graph | Tables in `mind.sqlite3`, adjacency in RAM, personalized PageRank in numpy | Neo4j, NetworkX as a dependency | No server, no new dependency |
| Pipelines | An in-house typed pipeline runner grown from `llm/chains.py` (Haystack-shaped, every run on the bus) | LangChain, LlamaIndex, Haystack as dependencies | Light; the catalog and grades stay the one security list |
| Voices | Headless `claude -p` with stream-json, sessions resumed by id | The Agent SDK, the paid API | The owner's ruling; terms; cost |
| Tools to voices | MCP stdio from one catalog | Per-voice tool lists | One security list |
| Stacks and versioning | git through `stackgit` | A custom version store | Exists, audited, revertable |
| Message schemas | JSON Schema files | Protobuf, ad-hoc dicts | Readable, testable from Python without codegen |
| Desktop app | Tauri (Rust shell, system webview), xterm.js for terminals, per-window capabilities for doors | Electron, a native Swift app | Light, multi-window, smooth animation |
| System map layout | A layered layout engine such as ELK, wires routed around boxes | Force layout | Reads like the architecture |
| Computer control | Peekaboo behind LucyTop's own tool names; one signed helper; LucyTop's own browser profile | Writing our own helper first; Claude computer use (it does not run headless) | Borrow, build only where it falls short |
| Tests | pytest with xdist, the tool sandbox, `slow` and `serial` marks | — | Exists |

## 8. What not to build

Each item below is drift. If a milestone seems to need one, stop and ask the owner.

1. **No servers or brokers:** Postgres, Redis, NATS, Kafka, a vector database, a graph database, an HTTP backend besides the daemon's loopback API.
2. **No framework dependencies:** LangChain, LlamaIndex, Haystack, NetworkX, an ORM. Borrow their shapes, not their packages.
3. **No paid API, Agent SDK or `--bare`.** No new model provider beyond the registry.
4. **No hard caps on behaviour:** no actions per hour, tokens per day, step budgets or nudge quotas. Use gauges and dials. (Where an older text says "step budget" or "hourly budget", read it as a spend gauge with a dial.)
5. **No new curses features.** No new panes, F-keys, glyphs, text-cut rules or Mind window polish. Curses gets only what keeps it working as an API client (M6).
6. **No chat on the Pad, no owner doors on the Pad or for Mike, no "Generate idea" command.**
7. **No storing window frames, no screen content to Claude without the vision grant.**
8. **No rewriting a Beta 2 subsystem a milestone does not name.** No renames for taste, no reformatting, no moving modules the plan does not move.
9. **No ANN index, no reranker and no local LLM at tier 0.**
10. **No new design docs, doc renumbering or long doc rewrites.** Record rulings in 23 and milestone notes in 56 ("As built") and `docs/whats-new-beta-3.md`, a few lines each.
11. **No heavy evaluation machinery:** no full-store copies by default, no evals that take longer than the milestone's own tests, no measurement that is not in the PRD's metrics.
12. **No Windows support, multi-user, remote hosts or SSH fleets.**
13. **No own computer-control helper before Peekaboo is shown to fall short** (M9).
14. **No change to the Laws, `config/prompts/laws.md`, doc 48 or `instructions/`.** Draft only.
15. **No work ahead of the current milestone**, however related. Note it for the owner instead.

## 9. Milestone map

The order is fixed: **M0 ✓ → M1 → M1b → M2 → M3 → M4 → M5 → M6 → M7 → M8 → M9 → M10.** No milestone starts before the previous one has the owner's go. (Whether M1b goes before M1 is the owner's call, 57 §8; until they say so, keep this order.)

| M | Builds | Depends on | Key technical acceptance | Pub/sub part |
|---|---|---|---|---|
| M0 ✓ | `--evals`, replay engine in the package | — | Deterministic; baseline written once | — |
| M1 | `tools/`, `plane/toolhost.py`, catalog loader, `--tool`, `--tools` | M0 | Hash approval; grade floors; timeout kills and journals | Tool runs publish `tool.call` / `tool.result` |
| M1b | `storage/`, durable bus segments, backups and drill, stays-light test | M0 | Pull-the-plug, restore drill, bus p99 under 5 ms at 2k/s, resume across segments | The durable log and fan-out (P1, P6, P8) |
| M2 | Message schemas, contract tests, tags on recall, MCP, gateway, handoffs | M1b | Every message validates; cause chains end at an owner line, machine event or habit | Envelope with `conversation`; every inter-participant message on the bus (P1, P2, P7) |
| M3 | `knowledge/mind/` package, idea model, fold loop, migration | M2 | Replay rebuilds exactly; no machine nodes; no memory evicted by collector load | Listening raises attention over ideas (P3) |
| M4 | Recall walk, ladder, fingerprints, vectors as rows, tiers | M3 | Multi-hop beats M0; latency budgets; tier 0 with no Ollama | `recall.query` / `recall.hits` / `recall.decided` on the bus |
| M5 | Session host, usage meter, Mike, the Reply, the self | M4 | Mike can't approve; F12 contract; routing accuracy; one response per ask | Subscriptions per voice; react gate; inject from stream-json (P3 to P5) |
| M6 | Daemon API, PTYs, models manager, topology | M5 | Works with no tmux; PTY outlives client; tier 0 on 8 GB | Clients subscribe through the API |
| M7 | Tauri app, deck, Behaviour panel, Reply, overlay | M6 | Closing the app stops nothing; door capabilities per window | Conversations and topics visible live (P7) |
| M8 | Pad, catalogs | M7 | Sandboxed renderers; prompt edits are drafts | `pad.input` published and heard |
| M9 | Route ladder tools, grants, signed helper, Insight | M8 | Grant refusals; door windows refuse input; F12 mid-step | `exec.out` / `app.in` on the bus |
| M10 | Upgrade, audit, release notes | M9 | Clean Beta 2 upgrade; audit clean for a week; evals beat M0 | Audit reads who heard and did what |

## 10. Clarifications that settle older texts

- **Branching:** CLAUDE.md says to work on `main` unless told otherwise. For Beta 3 milestones the owner has told otherwise: one branch per milestone, `feature/b3-m<n>-<slug>` (56, 56a).
- **Schema path:** message schemas go under `config/data/schemas/messages/` and the contracts into 52 §3. An older draft's `config/schema/messages/` and a new `52_Communication_Contracts.md` are superseded.
- **Budgets and caps:** M9's "step budget" means a spend gauge with a dial. "Within Initiative and the hourly budget" means within the acts-on-its-own dial (55, Theory of self). 52 §3.3's "rate cap" is a transport bound on messages.
- **Where design wins:** a design point in 52 to 55 or 59 wins over this TRD; this TRD wins over CLAUDE.md on Beta 3 scope (what to build next and what not to); CLAUDE.md wins on repo mechanics (tests, the live-session rules, install rules, style).
