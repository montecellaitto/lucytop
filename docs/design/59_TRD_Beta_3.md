# 59 · TRD: LucyTop Beta 3 (technical requirements)

**Status:** PROPOSED, Dec 17; it governs Beta 3 work once the owner merges it. **Owner:** Ish.
**Read with:** 58 (the PRD: users, goals, requirements, acceptance), 56 (the milestone plan), 56a (the kickoff prompt). The design detail is in 52 (architecture and contracts), 54 (interface), 55 (mind theory), 57 (memory and storage, including the conversational pub/sub in §5b) and 60 (cohesion: the idea unit, the kind registry, the two lanes, durability, forget and failure modes; it breaks ties on those). Where this TRD and those docs differ on a design point, they win; this TRD fixes the build: components, data, interfaces, constraints, the choices already made and what not to build.
**Code base:** `main` at 4580d6b (Beta 2 plus M0). Paths are under `src/lucytop/` unless they start with `config/`, `tests/`, `docs/`, `tools/` or `app/`.

## 1. Architecture in one picture

```
  owner ──► clients (Tauri app · terminal client · CLI)            owner doors live only here
               │  one typed protocol (Unix socket + loopback WebSocket)          (M6)
               ▼
  ┌──────────────────────────────── the daemon (login service) ────────────────────────────────┐
  │  collector ── state.changed ─┐                                                              │
  │  task runner (gateway) ──────┤                                                              │
  │  librarian (mind loop, ──────┤        THE MENTAL CORPUS: conversational pub/sub             │
  │    recall, dreaming)         ├──►  runs on the MACHINE BUS: the log (SQLite) + live lane ◄──┤
  │  session host (Mike, Luke, ──┤     (fan-out over bus.sock); participants publish and        │
  │    Lucy as claude -p)        │     subscribe by topic and conversation                      │
  │  tools host ─────────────────┘                                                              │
  └──────────────────────────────────────────────────────────────────────────────────────────────┘
        stores: world record (state.sqlite3) · the log · mind.sqlite3 (ideas) ·
                knowledge.sqlite3 (+ vectors as rows) · Stacks (git) · config + overlays
```

The daemon is a set of supervised processes that already exists in part (collector, task runner, librarian) plus two new ones (session host, tools host). Clients only read state and send requests; closing a client stops nothing.

## 2. Components

| Component | Process | Owns | Never does | Status |
|---|---|---|---|---|
| **Collector** (`plane/collector.py`, `jobs/`, `models/` jobs, `native/`) | Collector (login service) | Machine readings into the world record; `state.changed.<job>` on the live lane; the `bus.sock` server today | Call a model; write memories, ideas, Stacks or a stream | Exists |
| **Storage layer** (`storage/`, new) | Library in every process | Opening every SQLite file one tuned way; appends to the log under the file's write lock from any process; batching writer threads only for high-rate files (world record); the outbox relay (60 §3.6) | Anything but storage | **New, M1b** |
| **Machine bus** (`plane/bus.py` over `storage/`, the `Bus` interface) | Appenders everywhere; fan-out in lucyd | The log and the live lane: durable append, delivery, topic and conversation subscriptions, resume by id; the mental corpus runs on it | Lose, reorder or repeat a message within one segment | Exists (rolling buffer); **durable in M1b** |
| **Task runner** (`plane/tasks.py`, `llm/`) | Supervised child | Background model calls through the gateway, grants, chains | Use a shell; run while paused | Exists |
| **Librarian** (`knowledge/`) | Supervised child | Embedding, recall, the mind loop (perceive, attend, remember, recall, learn), dreaming, the fold of the log into the idea graph; Mike's automatic mode. **Memory mover** (Ish, Dec 17): guided by Mike and by what the mental corpus is saying, it moves memories to where they will be used (promote, rehydrate, consolidate, file into the Stacks, let fade; stage into working sets) and fetches one into a voice's working set or wake packet when that voice needs it, every move a message on the log (58 R14b) | Read outside the guard; let a caller load a model | Exists; **split and extended M3, M4** |
| **Session host** (`plane/session.py`, new) | Supervised child | Mike, Luke and Lucy as headless `claude -p` sessions; their stdin and stdout; subscriptions per voice; the router; the Approvals queue; the response assembler; PTYs (M6) | Approve anything; write to a voice's stdin anything `local_only` bound for a cloud engine | **New, M5** |
| **Tools host** (`plane/toolhost.py`, new) | Library first (M1), supervised child when the daemon API lands (M6) | Running folder tools and chains in subprocesses with a timeout, a scratch folder and masked I/O | Run an unapproved hash; grade a screen, input or network tool below `heavy` | **New, M1** |
| **Daemon API** (`plane/api.py`, new) | In the daemon | One typed protocol for clients: requests and one event subscription | Accept an owner-door call from a non-owner client | **New, M6** |
| **Models manager** (`plane/models.py`, new) | In the daemon | Hardware tier detection, providers, profiles, load and unload as tools | Install or pull anything without the owner's yes | **New, M6** |
| **Clients** (`ui/` curses, `app/` Tauri) | Separate processes | Drawing, owner doors (keys, buttons), the Pad's sandboxed renderers | Collect on their own; call an owner command from a Pad frame | curses exists; **Tauri M7** |
| **Hands** (`tools/app.*`, `ax.*`, `browser.*`, `screen.*`; signed helper) | Tools host plus one signed helper | The route ladder; the macOS permissions | Send synthetic input into a door window; read or type a secret | **New, M9** |

## 3. The mental corpus: the conversational pub/sub (core)

The owner's ruling (Dec 17): "it can be light but we need a conceptual pub sub, the conversational pub sub." Ish named it **the mental corpus** (short for the corpus callosum, 55): the one place the participants meet, dealing in conversations, speakers and ideas. It runs on the **machine bus**, the computer side, which deals in envelopes, lanes and sockets: **the log** (durable, kept until forget, the mind's long-term memory) and **the live lane** (delivered, not kept). Glossary and where each memory lives: 60 §1.1. In this TRD "bus" alone appears only in code names. **The full model, schemas, defaults and tests are 57 §5b;** this section fixes what the code must do.

### 3.1 Concepts

| Concept | What it is | Where it lives (57) |
|---|---|---|
| **Participant** | Anything that publishes or subscribes: `owner`, `mike`, `luke`, `lucy`, `librarian`, `collector`, `tools`, the clients, external perspectives | `src` / `dst` (`component:function`) |
| **Topic** | A name, not a store: each event belongs to every topic its envelope fields imply, and each topic is an indexed query on the log. `conv/<id>`, `idea/<id>`, `task/<id>`, `voice/<name>`, `owner`, `kind/<kind>`, `src/<component>`, `app/<bundle>`; plus `world/<job>` for live machine readings, which is in-process and **not durable** | §5b topic table and indexes |
| **Conversation** | A topic (`conv/<id>`). `plane/chat.py` files a line into one by meaning, time and people; its participants are its `speak` subscribers; joining and leaving are `sub` / `unsub` events | §5b "A conversation is a topic" |
| **Subscription** | `(subscriber, pattern, mode, filter, since_id)` in `bus-index.sqlite3`, with a `cursors` row per subscriber. Subscribing is itself a message (`sub`) on the log, so replay rebuilds subscriptions | §5b `subscriptions`, `cursors` |
| **hear** | A matching event raises activation in the subscriber's working set, damped by habituation. Arithmetic only | §5b modes |
| **murmur** | Built in M5 with a relevance dial per voice, on from the start (Ish, Dec 17): above the dial, arithmetic acts in the subscriber's name (tag, propose a link, set a cue, nudge front of mind), authored `librarian:* for: <voice>`. No model | 57 §5b modes |
| **speak** | The subscriber becomes a candidate for a model turn; **Mike's scored scheduler** decides who speaks (built in M5, on from the start), one turn token per conversation; the code rules (owner's asks, then whoever was addressed) are a hard ordering above the score and the fallback when the scheduler is down; every decision a `schedule` event | §5b "Mike as scheduler" |
| **inject** | A voice's turn output (stream-json) is reply text plus an `ideas` block of deltas (new, revise, link, commit). The session host validates each against the anchored-idea bar, fills `author`, `cause` and `source`, and publishes one `idea.*` message per delta; the words go out as an `utterance` or `response` (60 §3.2) | 59 §5.2 (session host), 57 §5 write path |

### 3.2 Rules

1. **Nothing between participants goes around the mental corpus.** A direct request (recall, a tool call, a Pad show, a delivery into a voice's stdin) may go point to point for speed, and is also appended to the log with `src`, `dst` and `cause`.
2. **Listening is free; speaking is scheduled.** hear and murmur never call a model (the gateway call count proves it, 57 §5b tests). Thoughts and ideas never wake anyone (52 §3.3, invariant 3); only a `speak` slot granted by Mike's scheduler, a gated `wake` or Mike's `deliver` of an owner line starts a turn.
3. **Every voice has its own perspective.** Its subscriptions, lens, working set and dials decide what it hears as relevant. Two voices hearing one line can react differently.
4. **The owner's words travel verbatim** (invariant 1). The owner's UI speaks on everything and is never scheduled.
5. **Delivery guarantees** (57 §5b): total order by the log's own id; at-least-once on the wire, exactly-once in effect (idempotent handlers, cursor after handling); publish after commit; a slow socket subscriber drops to catch-up from the segments, and the writer never blocks on a reader.
6. **F12 holds** `wake`, voice `deliver`, `handoff`, `tool.call`, scheduled speak turns and running actions. hear, murmur and publishing continue; the owner's `say` and `decide` still flow.
7. **Light.** One durable log in SQLite, in-process fan-out for the daemon's own subscribers and `bus.sock` for the rest. No broker process.

### 3.3 Today, and what changes

Today the pieces exist but are split: `events` in `state.sqlite3` is a rolling two-day buffer, `plane/chat.py` delivers owner lines by `tmux send-keys`, voices hear each other through streams (`Mind.listen`), and handoffs, recall and MCP calls are not on the machine bus at all. M1b makes the log durable, M2 puts every inter-participant message in one envelope with `conversation`, M3 makes the graph a fold of it and hear/murmur run over ideas, and M5 adds subscriptions per voice, Mike's scheduler, and delivery and voice output through the session host. Keep `plane/chat.py`'s filing by meaning, time and people: it becomes the code router Mike stands on, and the fallback when Mike is down.

## 4. Data and storage

**The full plan is 57 (Memory and Storage):** layout on disk (§2), the storage layer (§3), the machine bus and the log (§5), the mental corpus (§5b), the graph (§6), front of mind (§7), the Stacks (§8), the world record and index (§9), embeddings with `related` and `source` (§10), recall (§11), jobs (§12), backup (§13), migration (§14) and tests (§15). This section is the summary the coder holds in mind; 57 wins on any detail.

### 4.0 Where each kind of memory lives (Ish, Dec 17; 60 §1.1)

| Memory | Kept in | Mental corpus | Machine bus | 55's level |
|---|---|---|---|---|
| Log lines | The log | Every line said or formed, verbatim; recall's lowest level returns these | Is the durable lane | Lowest: available |
| The graph (ideas, links, open loops, conversations, episodes) | `mind.sqlite3`, folded from the log | What the corpus talks about; changes only as `idea.*` messages | Folded by lucyd; rebuildable, no own backup | Middle: accessible |
| Front of mind, working sets | Activation in lucyd | What each participant attends to now; wake packets come from it | `attend` on the live lane, never on the log | Hottest part of the graph |
| The Stacks | Git pages with related embeddings and sources | Saved for later; reach voices as wake-packet items citing log lines | A write is a git commit announced on the machine bus; sources are on the log | Top: kept |
| World record and index | `state.sqlite3`, `knowledge.sqlite3` | Outside the mind; only surprises and outcomes enter, as `observe`; ideas point at rows via `about` | `state.changed` on the live lane; `exec.out` / `app.in` on the log; record backed up, index rebuildable | Beside the levels |
| Know-how (tools, chains, habits, skills, prompts) | The catalog (git), indexed in `knowledge.sqlite3` | `know_how` ideas point at it | `tool.call` / `tool.result` on the log | Beside: procedural |

### 4.1 Stores

| Store | Holds | Kind | Milestone |
|---|---|---|---|
| The mind's log (`bus/`) + `bus/bus-index.sqlite3` | Every durable message (60 §3.3: speech, mind, world `observe`/`exec.out`/`app.in`, control, durable plumbing). One log file rolled by year or size, never by month; ids are the log's own primary key, a new segment seeded from the last id; the index records segments after the fact, plus subscriptions and cursors (60 §3.6) | **Irreplaceable.** Kept until the owner's forget | M1b, M2, M5 |
| `state.sqlite3` (the world record) | Latest readings, history, changes, rollups (evictable machine state); `actions`, `tasks`, `llm_calls`, `responses` (irreplaceable) | Exact | M1b (layer), M3 (mind tables leave), M5 (`responses`) |
| `mind.sqlite3` | The graph: ideas, revisions, links, refs, related, `folded_to`, working-set snapshots | Rebuildable: a fold of the log | M3 |
| `knowledge.sqlite3` | World index, library, FTS5, fingerprints, **all vectors as rows** | Rebuildable | M4 |
| `stacks/`, `catalog/` (git) | Saved pages and the self; tools, skills and prompts | Irreplaceable, versioned | M5, M8 |
| `cache/` | `.npz` engine snapshots, optional ANN files | Rebuildable only | M4 |
| `backups/YYYY-MM-DD/` | Nightly snapshots; a weekly restore drill | Retention 7 daily, 4 weekly, 12 monthly | M1b |

### 4.2 What the code must reach

- **One storage layer** (`storage/`) opens every SQLite file one tuned way, keeps connections open and checks the schema once. The log is `synchronous=FULL` (plus `fullfsync`/`checkpoint_fullfsync` on macOS); rebuildable stores stay `NORMAL`. Any process appends under `BEGIN IMMEDIATE`; batching writer threads serve only high-rate files. The SQLite version is read at install: below 3.45 bodies are JSON text, below 3.37 tables aren't `STRICT` (60 §3.6). The 31 connect sites move to it with no schema change first (M1b).
- **The log's write path** (57 §5, as amended by 60 §3.6): mask, enforce the byte bound (refuse, never cut), insert event (id from the log), refs and FTS in one transaction, acknowledge only once on disk, then the socket owner tails by id and fans out. An act that changes the world record writes its event to the `outbox` in the same transaction (today's `events` table, retention shortened to relayed plus a day). Target: 50 durable messages a second, p99 commit under the batch window plus 10 ms (60 §3.10).
- **Routine readings stay off the log, not off the wire.** `state.changed.<job>` is a live-lane message: delivered across processes (the Tauri app's tiles, the librarian's perception) and dropped; its record is the world record. What perception judges worth remembering becomes an `observe` on the durable lane (60 §3.4).
- **Migration by shim:** `store.publish` dual-writes the old `events` table and the log, subscribers move to the log, the log is seeded from what `events` holds, then the old table stops being written (57 §14).
- **Forget** deletes rows and lineage, leaves tombstones, rewrites a closed segment atomically, and also cleans the backups that hold the rows (57 §5, §13).
- **The graph is a fold of the log** with `folded_to`, so a crash replays with nothing doubled; machine entities leave it and become refs (M3).
- **Vectors are rows,** loaded into one in-RAM matrix per space; search stays exact; `.npz` is only a fast-start cache (M4).
- **Tiers:** tier 0 is MiniLM over onnxruntime with no reranker and no local LLM, on every machine. Tier 1 (about 16 GB) and tier 2 (32 GB and up) add Qwen3 embedders and rerankers through Ollama as a new space, opt-in, filled when idle, used only when complete and better on that machine's evals, pinned by digest (M4, M6).

### 4.3 Eval data must stay light

M0 freezes about 1.4 GB per recording. Keep the recorded day, but freeze only what the questions and replay need (the day's slice of the log, the items the questions name, their links), and keep a full copy only behind an explicit flag. A full `--evals` run should finish in a few minutes on a laptop.

## 5. Interfaces

### 5.1 The message envelope (canonical: 52 §3.2)

```
{ id, at,
  from: component[:function], to: component | topic,
  kind, cause, conversation?, intent?, loop?, refs[],
  rev?, prev?, confidence?, local_only, body }
```

- `kind` values come from the one registry in 60 §3.3 (five families: speech, mind, world, control, plumbing; each durable or live; `response` replaces reply, result and `recall.hits`; retired names listed there). 52 §3.2 and 57 cite it. Every message carries a `lane`; every durable message has a `cause` except the roots `say` and `observe` (NOT NULL in the schema, 60 §3.5). On the log the envelope's fields are the typed columns of 57 §5 (`src`, `dst`, `kind`, `cause`, `conversation`, `loop`, `intent`, `item`, `rev`, `prev`, `confidence`, `local_only`, `body`); topics are derived from them, never stored separately. Schemas: one JSON Schema per kind under `config/data/schemas/messages/` (M2). The final contracts are recorded in 52 §3, not in a new doc.
- **One response per ask:** `say`, `deliver`, `assign`, `handoff`, `recall.query` and `tool.call` each get exactly one `response` whose `cause` is the ask's id, revised in place (52 §3.2).
- **The eight invariants** (52 §3.3) are contract tests over recorded traffic (a real day plus doc 51's simulated day). Invariant 8's size and rate bounds are **transport limits on messages**, not limits on behaviour.

### 5.2 Transports

| Transport | Carries | Milestone |
|---|---|---|
| `bus.sock` (Unix socket, JSON lines) | Subscriptions and live fan-out, resume by id | Exists; durable log M1b |
| `recall.sock` | `recall.query` → hits with path, strength, origin, `local_only` (also put on the log) | Exists; origin M4 |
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
| **Light** | No server in the base install but lucyd. The only new required dependency is `sqlite-vec`. Profiles `local`, `ann`, `ingest` and `team` are opt-in extras, off by default (§7) | Stays-light structure test (M1b) |
| **Hardware tiers** | Tier 0 default; bigger tiers only on the owner's request; nothing installed or pulled without a yes | M6 test on an 8 GB profile |
| **Engine** | The owner's Claude Code subscription through headless `claude -p`; the unmodified binary, the owner's login; never the paid API, never `--bare` | `tests/test_guards.py` and the gateway guard |
| **Platforms** | macOS is the release target; Linux through the platform layer and fakes; Windows later | Storage and stays-light tests run on both |
| **Security in code** | The catalog and grades, owner doors, the confirm guard, masking, the indexer guard, F12, `local_only`; every new door, grade or never-touch rule gets a structure test | `tests/structure/` |
| **No hard caps on behaviour** | Gauges and response dials, never per-voice allowances. Numeric ranges only as internal sanity bounds and transport limits | Contract test M5: the breakers trip on a scripted no-progress loop and not on an ordinary busy day (§6.2); no per-voice allowance remains once they ship |
| **Never touch the live session** | Scratch `LUCYTOP_SOCKET`, `HOME`, `PATH`, `LUCYTOP_COLLECTOR_LABEL=io.lucytop.collector.test` | CLAUDE.md rules |
| **Upgrade in place** | Every schema change has a migration run by `--upgrade`, a backup first, a test on a copy of real data | Migration tests |
| **Performance budgets** | 50 durable messages a second with p99 commit under the batch window plus 10 ms (M1b, 60 §3.10); recall p50 under 50 ms and p95 under 150 ms at 100k ideas, a 2 to 3 hop walk under 30 ms (M4); UI frames never wait on the store (state plus deltas, M6, M7) | `slow` + `serial` tests |
| **Tests** | Tests first; the default suite while working, `LUCYTOP_FULL_TESTS=1` before calling a milestone done; evals no worse than M0 | 56a |

### 6.1 Failure modes

Each component's failure degrades a feature and never breaks the owner's terminal, owner doors, F12 or publishing to the log. The table is 60 §5 (collector, librarian, session host, `bus.sock` owner, Mike, Claude offline, power loss, disk loss); every row is a test at the milestone that builds the component. Raise to the owner at once (60 §7): a non-owner door emitting `decide`, `forget`, `pause`, `initiative` or `laws`; a lost acknowledged message; `local_only` text reaching a cloud engine; a voice-to-voice loop adding no new idea past the owner's breaker; a migration that would drop old tables or rewrite git history.

### 6.2 Circuit breakers (Ish, Dec 17)

Runaway loops are stopped by circuit breakers, not caps. A breaker watches a chain of voice turns or acts (voice to voice, voice to tool, habit to act) and **trips** when the chain keeps going without adding anything new: no new idea, link or outcome (and no owner line) across its recent links (the same "nothing new" test as today's `chat.loops`). Tripping pauses only that chain, publishes a durable `breaker.tripped` message (control family) with the chain's ids and why, and shows it in the Reply and on the deck. The owner resumes it (owner door) or lets it close. A tripped breaker is a raise-immediately item (60 §7). Breakers never meter a voice's ordinary work and never count per hour or per day. How sensitive each one is is a dial with a gauge (trips and false trips), per 55's Theory of self. Message size bounds stay as transport bounds (60 §3.9). Today's safety budgets (`initiative.CAPS`, `chat.RELAY_BUDGET`, `ideas.per_hour`) stay until the breakers are built and tested (M5), then become their starting dials. Front-of-mind capacity is likewise a dial with gauges, no fixed number. The M5 test: a scripted voice-to-voice loop with no new ideas trips within its dial setting, and an ordinary busy day trips nothing.

## 7. Tech choices already made

> **The stack (the stack study (Dec 17, https://claude.ai/artifact/GrWTnDCEPQRdsjqrwiD1uS)).** One LucyTop server (lucyd), borrowed engines, no containers by default. The rows below are its picks; opt-in profiles are `local`, `ann`, `ingest` and `team`, each a pip extra plus a `servers.yaml` section, installed only after the owner's yes. Ish decided the two open questions (Dec 17): a 16 GB machine runs a local model only when he asks, and the team store is SQLite per machine synced over NATS, never Postgres. Where the study and 60 differ on the log's shape (the study repeats 57's monthly segments and global ids), 60 §3.6 wins.

| Area | Choice | Instead of | Why |
|---|---|---|---|
| Process and gateway | **lucyd**: one supervised daemon (launchd/systemd user service), Unix socket for the CLI and voices, loopback WebSocket for the Tauri app, typed JSON frames (req, res, event), pinned protocol version | Microservices, containers | One owner for the scheduler, leases, approvals and the rebuildable stores' writers (OpenClaw's Gateway shape). It does **not** own the durable log: any process appends while lucyd is down, and lucyd relays and fans out when it returns. The log rolls by year or size, ids come from the log itself, no `ATTACH` (60 §3.6, §3.11) |
| Every store | SQLite (WAL, tuned; the log `synchronous=FULL`, any process appends) behind a narrow storage interface | Postgres (also not for `team`: Ish, Dec 17), DuckDB as primary | Standard library, multi-process readers, FTS5 built in, one file per store to back up |
| The bus | A `Bus` interface with two backends: `sqlite` (default: the durable log of 60 §3.6 plus fan-out over `bus.sock`) and `nats` (opt-in `team` profile: NATS JetStream carrying the same envelope) | Redis, Kafka | Durability and replay are the point and SQLite gives them; Open Interpreter's message board has the same trait shape |
| Vector search | **sqlite-vec** `vec0` tables in `knowledge.sqlite3`, exact KNN in SQL from a read-only worker process; numpy exact search only as the fallback when the extension can't load; version pinned (pre-1.0) | Qdrant, Chroma, Milvus; LanceDB by default | 13 MB, vectors are transactional rows beside their text; opt-in `ann` (usearch HNSW) and a LanceDB plugin past about 5M vectors |
| Text search | SQLite **FTS5** (BM25, trigram for CJK) fused with vectors by reciprocal rank, plus MMR | Elasticsearch, OpenSearch, Meilisearch | What OpenClaw ships for every user |
| Embedder | MiniLM over onnxruntime (tier 0) | A hosted embedding API | Local, small, already pinned by sha256 |
| Model servers | **Managed Ollama** (native `/api/chat`, never `/v1`), llama.cpp server second, LM Studio or any OpenAI-compatible server adopted when found. A server registry (`config/data/servers.yaml` + discovery), lease lifecycle with idle stop as a dial, ownership proof (`actions.proof`), hardware probe and tiers (T0 8 GB: none by default; T1 16 GB: none by default, `qwen3.5:4b` only when Ish asks; T2: `qwen3.5:9b`; T3: `qwen3.8:27b`; T4: its q8), a real tool call and `--evals` before a model becomes a default, and `--doctor` | Embedding inference in-process for chat; vLLM by default | Never build inference; borrow the server and manage it |
| Graph | Tables in `mind.sqlite3`, adjacency in RAM, personalized PageRank in numpy (built now, Ish Dec 17; one or two hop spread kept as the eval baseline), per-idea `related` vectors from the start | Neo4j, NetworkX as a dependency | No server, no new dependency |
| Pipelines | LucyTop's chain runner (`llm/chains.py`) and the librarian's jobs, reshaped to **Haystack's component contract** (typed inputs and outputs, YAML-serializable graph, every run on the log). **Haystack** itself only as the opt-in `ingest` extra (PDF, DOCX, HTML converters and splitters), telemetry forced off before import | LangChain, LangGraph, LlamaIndex | Claude Code is the agent loop; the frameworks add 34 to 63 packages for wrappers; the catalog and grades stay the one security list |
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

1. **No servers or brokers in the base install** (§7): no Redis or Kafka at all; NATS only inside the opt-in `team` profile (never Postgres), LanceDB only inside `ann`; no vector or graph database server; no HTTP backend besides lucyd's loopback API; no containers outside the `team` profile's Compose file. Model servers are managed, never written.
2. **No framework dependencies in core** (§7): no LangChain, LangGraph, LlamaIndex, NetworkX or ORM. Haystack only inside the `ingest` extra; borrow its component contract, not the package, everywhere else.
3. **No paid API, Agent SDK or `--bare`.** No new model provider beyond the registry.
4. **No hard caps on behaviour:** no actions per hour, tokens per day, step budgets or nudge quotas. Use gauges and dials. Runaway loops are stopped by circuit breakers (§6.2); don't remove today's safety budgets before their breaker ships. (Where an older text says "step budget" or "hourly budget", read it as a spend gauge with a dial.)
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

The order is fixed: **M0 ✓ → M1 → M1b → M2 → M3 → M4 → M5 → M6 → M7 → M8 → M9 → M10.** No milestone starts before the previous one has the owner's go. (Whether M1b goes before M1 is the owner's call, 58 §8; until they say so, keep this order.)

| M | Builds | Depends on | Key technical acceptance | Pub/sub part |
|---|---|---|---|---|
| M0 ✓ | `--evals`, replay engine in the package | — | Deterministic; baseline written once | — |
| M1 | `tools/`, `plane/toolhost.py`, catalog loader, `--tool`, `--tools` | M0 | Hash approval; grade floors; timeout kills and journals | Tool runs publish `tool.call` / `tool.result` |
| M1b | `storage/`, the log and its index, backups and drill, stays-light test | M0 | Kill and power-cut lose nothing acknowledged; publish with the socket owner down; restore drill; 50 msg/s target; resume across segments; old-SQLite install | The durable log, cursors and fan-out (P1, P6, P8) |
| M2 | Message schemas, contract tests, tags on recall, MCP, gateway, handoffs | M1b | Every message validates; cause chains end at an owner line, machine event or habit | Envelope with `conversation`; every inter-participant message on the machine bus (P1, P2, P7) |
| M3 | `knowledge/mind/` package, idea model, fold loop, migration | M2 | Replay rebuilds exactly; no machine nodes; no memory evicted by collector load | Listening raises attention over ideas (P3) |
| M4 | Recall walk (PPR with damping, reach and weight dials, plus the per-idea `related` context vector in `item_vecs`), ladder, fingerprints, vectors in sqlite-vec, tiers | M3 | Multi-hop beats M0 and the one-or-two-hop baseline; latency budgets; tier 0 with no Ollama | `recall.query` / `recall.decided` on the log; hits return in the asker's `response` |
| M5 | Session host, usage meter, Mike, the Reply, the self | M4 | Mike can't approve; F12 contract; routing accuracy; one response per ask | Subscriptions per voice (hear, murmur, speak); murmur on; Mike's scored scheduler with the code rules as hard ordering and fallback; ideas blocks from stream-json; wake packet as ranked idea lines (P3 to P5, 60 §3.2) |
| M6 | Daemon API, PTYs, models manager, topology | M5 | Works with no tmux; PTY outlives client; tier 0 on 8 GB | Clients subscribe through the API |
| M7 | Tauri app, deck, Behaviour panel, Reply, overlay | M6 | Closing the app stops nothing; door capabilities per window | Conversations and topics visible live (P7) |
| M8 | Pad, catalogs | M7 | Sandboxed renderers; prompt edits are drafts | `pad.input` published and heard |
| M9 | Route ladder tools, grants, signed helper, Insight | M8 | Grant refusals; door windows refuse input; F12 mid-step | `exec.out` / `app.in` on the log |
| M10 | Upgrade, audit, release notes | M9 | Clean Beta 2 upgrade; audit clean for a week; evals beat M0 | Audit reads who heard and did what |

## 10. Clarifications that settle older texts

- **Branching:** CLAUDE.md says to work on `main` unless told otherwise. For Beta 3 milestones the owner has told otherwise: one branch per milestone, `feature/b3-m<n>-<slug>` (56, 56a).
- **Schema path:** message schemas go under `config/data/schemas/messages/` and the contracts into 52 §3. An older draft's `config/schema/messages/` and a new `52_Communication_Contracts.md` are superseded.
- **Budgets and caps:** M9's "step budget" means a spend gauge with a dial. "Within Initiative and the hourly budget" means within the acts-on-its-own dial (55, Theory of self). 52 §3.3's "rate cap" is a transport bound on messages.
- **Doc 60 breaks ties** on the idea unit, message kinds, lanes, durability and forget: where 52, 57, 58 or this TRD disagree with it there, 60 wins until the owner rules otherwise. 57's monthly segments, single log writer, `synchronous=NORMAL` for the log, ids from `bus-index.sqlite3` and "byte-for-byte" replay are superseded by 60 §3.6 and §3.8.
- **Built now, not deferred (Ish, Dec 17):** murmur, Mike's scored scheduler, the personalized PageRank walk and per-idea `related` vectors are built in their milestones with their dials on. Where 60 §3.10 says "grows into, when measured", the owner's ruling wins; the evals measure them against the simpler baselines but don't gate building them.
- **Where design wins:** a design point in 52 to 55, 57 or 60 wins over this TRD; this TRD wins over CLAUDE.md on Beta 3 scope (what to build next and what not to); CLAUDE.md wins on repo mechanics (tests, the live-session rules, install rules, style).
