# 57 · Memory and storage: implementation spec

**Status:** DRAFT for review, Dec 17 2026. Written against `main` @ 4580d6b. It expands §K of the architecture working draft (https://claude.ai/artifact/H5iuxodzD3VU5DerNt5B3E) to implementation depth, and it is meant to sit beside docs 52 (architecture and communication), 55 (theory of the mind) and 56 (Beta 3 plan).
**Review (Dec 17).** An independent review from the cohesion thread was applied: a durable log (`synchronous=FULL`, `fullfsync`), appends from any process plus a transactional outbox, ids from the log's own key, yearly or size-based segments searched one at a time, an SQLite version check, forget that keeps acts (erased in place), a pure fold with recorded decisions, `cause` required except at roots, ideas with `about` and `may_act`, a live lane for `state.changed`, and a 50 events/s target. Doc 60 (`60_Cohesion_Ideas_Messages_Memory.md`, proposed) is the tie-breaker for the idea unit, kinds, lanes, durability and forget; where this doc and 60 differ, 60 wins once Ish accepts it. Of its two points for Ish, Ish ruled to build murmur, the scored scheduler, PPR and `related` now (§17); forget off the machine is still open. The stack study (Dec 17) then added `lucyd`, the `Bus` interface, sqlite-vec, managed model servers and profiles (§1 rule 8, §5, §10, §16).

**Owner's rulings it follows (Ish):**
- LucyTop is a universal control plane, and the mind serves control.
- LucyTop is light: open source and universal, with no servers, no new required dependencies, extras opt-in, local models tiered by detected hardware, and the default tier runs on any laptop.
- The log (the machine bus's durable lane) is long-term memory and the graph is its present (55).
- Two words, never a bare "bus" (Ish, Dec 17; glossary in doc 60 §1.1 and §0b below): the **machine bus** moves and keeps messages (the log plus the live lane); the **mental corpus** (short for corpus callosum) is the mind's pub/sub, where you and the voices talk and pass ideas. Code names (`Bus`, `bus.sock`, `bus-index`, `bus.append`) keep the word.
- Memory is the system; a memory is one item, and that item is an idea.
- Recall always returns the lowest level (raw log lines) and searches cheapest first.
- Every memory carries `related` and `source`.
- Seen once, known: recall comes before looking.
- No hard caps on behaviour: dials, not caps.

Marks: **(guess)** = my proposal or estimate, to be checked by measurement or by Ish.

---

## 0. Why this exists: what the code does today

| Today (`main`) | Problem |
|---|---|
| The machine bus is the `events` table in `state.sqlite3`, kept 2 days or 10,000 rows (`history.events_days`, `events_keep`). It is third in `store.evict_order`. | The mind's long-term memory is a rolling two-day buffer. |
| `memories`, `memory_links`, `lineage`, `journal` and `episodes` share `state.sqlite3` with `history` and `metrics`, under one 2 GB budget and one eviction order. | A busy collector can evict the mind's record. |
| There are 31 `sqlite3.connect` sites. Each opens fresh, sets WAL and a busy timeout, and re-runs the schema check. | Overhead on every read, nothing tuned, many writers contending. |
| JSON text payloads (`rows`, `payload`, `body`, `meta`). There is no index on `events.topic`, and `journal` is indexed only by time. | Every query by kind, cause or conversation is a scan. |
| Library chunk vectors persist in `knowledge.sqlite3` `vecs(hash, model, dim, vec)`. The search engine is a numpy matrix snapshotted whole to `knowledge-vectors*.npz`, and other item kinds (memories, nodes) live only in that snapshot. | Each save rewrites the whole snapshot, and some vectors have no durable row. |
| `mind.sqlite3` `nodes` holds machine entities, episodes, memories and ideas together. | The graph is meant to hold ideas only (Ish). |
| No backups (`audit.py` runs `integrity_check` only). | One bad disk loses everything. |

## 0b. Two words: the machine bus and the mental corpus (Ish, Dec 17)

The full glossary is doc 60 §1.1 (`/mnt/project-files/glossary/machine_bus_and_mental_corpus.md`). In short:

- **Machine bus**: how a message gets from one process to another and is kept. It has two lanes. **The log** is durable (this doc's §5): ordered, acknowledged once on disk, kept until forget. **The live lane** carries what crosses processes but is not kept (`state.changed`, `attend`, `pad.show`, `system.*`). Words: append, commit, segment, outbox, relay, fan-out, socket, lane, replay by id.
- **Mental corpus** (short for corpus callosum): the mind's pub/sub (§5b). You, Mike, Luke, Lucy and the librarian talk and pass ideas in conversations and mind topics, each participant hears, murmurs or speaks, and Mike picks one speaker per conversation. Words: hear, murmur, speak, subscribe, conversation, turn, inject, react.
- The mental corpus runs on the machine bus. Its durable messages are kept in the log. `exec.out`, `app.in`, control, plumbing and routine `state.changed` use the machine bus but are not part of the mental conversation.

**Where each kind of memory lives:**

| Memory | Kept in | Mental corpus | Machine bus | 55's level |
|---|---|---|---|---|
| Log lines | the log (`bus/` files, §5) | every line said or formed in it, verbatim; recall's lowest level returns them | its durable lane | lowest: available |
| The graph (ideas, links, open loops, conversations, episodes) | `mind.sqlite3`, the fold of the log (§6) | what it talks about; changes only through `idea.*` messages | folded from the log by `lucyd`; rebuildable | middle: accessible |
| Front of mind, working sets | activation in `lucyd`'s memory (§7) | what each participant attends to now; wake packets come from it | shown on the live lane as `attend`; never in the log | the graph's hottest part |
| The Stacks | git folder of Markdown pages (§8) | important things saved for later; reach voices in wake packets and cite their log lines | a write is a git commit announced on the machine bus; sources are in the log | top: kept |
| World record and index | `state.sqlite3`, `knowledge.sqlite3` (§9) | outside the mind; only a surprise or an act's outcome enters, as `observe` with refs | readings on the live lane; acts and results in the log (`exec.out`, `app.in`) | beside the levels |
| Know-how (tools, chains, skills, prompts) | the catalog (git), indexed in `knowledge.sqlite3` | a `know_how` idea points at it | a run is `tool.call` / `tool.result` in the log | beside the levels: procedural |

**The librarian's role (Ish, Dec 17).** The librarian is guided by Mike and by what is in the mental corpus. Those are its two inputs: Mike's guidance (what is front of mind, what a voice is about to need, what to keep) and the mental corpus itself, which it hears in full. Its job is to **move memories to where they need to be to be used, and fetch them when a voice needs them**:

- **Moving between levels:** fold log lines into the graph (§6); raise ideas into front of mind and the working sets Mike points at (§7); let unused ideas go dormant and rehydrate them when a conversation touches them (§6); consolidate and compose (§6, §12); promote what matters into the Stacks, on Mike's keep or the gist rule (§8).
- **Fetching for voices:** build each voice's wake packet before its turn (§5b), answer recall cheapest level first and always back to the raw log lines (§11), and murmur a relevant memory into a conversation (§5b).
- It never decides what a voice says or does. Every move is a message (`idea.*`, `rehydrate`, `dormant`, `stacks.page`, `recall.decided`, `memory.state`), so the system map and the memory-state blocks show where each memory went and why.

## 1. Design rules

1. **SQLite for everything, split by lifetime.** Each memory level gets its own file, its own writer, and its own retention and backup rule.
2. **One owner per file, except the log.** `mind`, `knowledge` and `state` each have one writer thread in the process that owns the file, and every other connection is read-only (`query_only=ON`). The log is different: any process may append under SQLite's own lock, so no single process is a point of failure and an act and its event can commit together (§5, write path).
3. **Every change to memory is a log message first.** The graph, front of mind and the indexes are folds or caches that can be rebuilt from the log, the Stacks and the files.
4. **Typed columns for what is queried; JSONB for the rest.** JSONB needs SQLite 3.45 and `STRICT` needs 3.37. The installer checks `sqlite3.sqlite_version` and falls back to JSON text and plain tables on an older library (a structure test runs both).
5. **Light.** The base install needs what `pyproject.toml` already requires (`numpy`, `onnxruntime`, `tokenizers`, `PyYAML`, `mcp`), the standard library's `sqlite3`, and one addition: `sqlite-vec` (about 13 MB, pinned). Everything else is an opt-in profile (§16): `local` (managed Ollama and the tier's models; no Python package), `ann` (usearch), `ingest` (Haystack converters, telemetry off), `team` (nats-py). A structure test enforces this (§15).
6. **Any machine.** Every path comes from `core/config.data_dir()` and the platform layer. Everything here runs on macOS and Linux, and Windows comes later.
7. **No hard caps on behaviour.** Pacing values (consolidation rate, ideas formed per window, recall breadth) are **dials** in `config/` with gauges on the deck. Only internal sanity bounds (bytes per message, hop limits) are fixed.
8. **One daemon, `lucyd`.** LucyTop runs exactly one server of its own, on OpenClaw's Gateway pattern (doc 52): a launchd/systemd user service with a Unix socket for the CLI and voices and a loopback WebSocket for the Tauri app, typed frames (`req`, `res`, `event`) and a pinned protocol version. It owns the machine bus fan-out and outbox relay, Mike's scheduler, model-server leases, the approvals queue and **only the rebuildable files' writers** (`mind`, `knowledge`, `state`). Any process (hooks, the CLI, MCP tools, Lazy, the voices) may append to the durable log under SQLite's lock or through the `state.sqlite3` outbox, **even while `lucyd` is down**; when it is back, `lucyd` relays the outbox and fans out what it missed by id (§5). So a daemon restart never loses an act or its event (doc 60 §3.11).

## 2. Layout on disk

```
<data_dir>/
  bus/
    bus-2026.sqlite3         # open segment (writable); rolls by year or size (dial)
    bus-2025.sqlite3         # closed segments (read-only, immutable)
    bus-index.sqlite3        # segment directory + forget generation
  mind.sqlite3               # the graph (fold of the log) + working-set snapshots
  state.sqlite3              # world record (collector) + actions, tasks, llm_calls, responses
  knowledge.sqlite3          # world index + library + fingerprints + all vectors
  stacks/                    # git repo: the Stacks (markdown, front matter)
  catalog/                   # git repo: tools, skills, prompts (know-how)
  config/ (overlay)          # settings, Laws, profiles (versioned)
  cache/                     # rebuildable only: ann/*.usearch (the [ann] profile); *.npz only when sqlite-vec can't load
  backups/YYYY-MM-DD/        # nightly snapshots (§13)
  bus.sock                   # live delivery (fallback dir only for path length)
```

**Irreplaceable:** `bus/`, `stacks/`, `catalog/`, `config/`, and the `actions` and `tasks` tables in `state.sqlite3`. **Rebuildable:** `mind.sqlite3`, `knowledge.sqlite3`, `cache/`.

## 3. The storage layer (`src/lucytop/storage/`)

New package. Every existing `connect()` delegates to it.

```python
storage.open(name, role="read"|"write") -> Connection   # pooled, per thread
storage.writer(name) -> Writer                          # the one writer for a file
Writer.submit(sql, params) / Writer.batch(fn)           # queued, committed in batches
Writer.flush(timeout)                                   # for tests and shutdown
storage.checkpoint(name) / storage.snapshot(name, dest) # VACUUM INTO
```

**PRAGMAs, applied once per connection:**

| PRAGMA | log (open) | log (closed) | mind | state | knowledge |
|---|---|---|---|---|---|
| `journal_mode` | WAL | (read-only, `immutable=1` URI) | WAL | WAL | WAL |
| `synchronous` | FULL (+ `fullfsync`, `checkpoint_fullfsync` on macOS) | n/a | NORMAL | NORMAL | NORMAL |
| `busy_timeout` | 5000 | 0 | 5000 | `collector.busy_timeout_ms` | 5000 |
| `cache_size` | -32768 (32 MB) | -8192 | -32768 | -16384 | -65536 |
| `mmap_size` | 268435456 | 268435456 | 268435456 | 134217728 | 268435456 |
| `temp_store` | MEMORY | MEMORY | MEMORY | MEMORY | MEMORY |
| `foreign_keys` | ON | n/a | ON | ON | ON |
| `wal_autocheckpoint` | 1000 | n/a | 1000 | 1000 | 1000 |
| `journal_size_limit` | 64 MB | n/a | 64 MB | 64 MB | 64 MB |
| readers | `query_only=ON` | | `query_only=ON` | `query_only=ON` | `query_only=ON` |

Sizes are tier-0 defaults and are dials in `config/` (guess: tune on the M0 harness). The log is the one irreplaceable store, so it runs `synchronous=FULL`, and on macOS also `fullfsync` and `checkpoint_fullfsync` (plain `fsync` there does not reach the platter). Traffic is about 0.1 events a second, so the cost is nil. The rebuildable files keep `NORMAL`, which with WAL can lose the last commits on power loss but never corrupts. The promise, and its test wording, is **nothing acknowledged is lost**.

**The writer thread** (for `mind`, `knowledge` and `state`; the log uses it only as an in-process batcher). It takes a queue of statements. It commits a batch when 50 ms have passed or 500 statements are queued, whichever comes first (both are dials). It retries `SQLITE_BUSY` with backoff, journals failures, and exposes queue depth as a gauge.

**Schema.** A `meta(key, value)` table holds `schema_version` in every file. Migrations are numbered functions that run once at `lucyd` start, inside one transaction per step. Readers never migrate. This replaces the per-open `_current/_migrate` in `plane/store.py`.

**Tables are `STRICT`** in every new table. Timestamps are `REAL` Unix seconds (as today). IDs are text ULIDs for items (sortable by time) and integers for log messages.

## 4. The envelope and ids

Every machine bus message uses the envelope from doc 52 §3. Typed columns hold the routing fields and the body is JSONB. Event ids are the log's own `INTEGER PRIMARY KEY`, so taking an id is part of the insert, not a second transaction. At a roll the new segment is seeded so its first id is the closed segment's last id plus one, which keeps one global order across segments. Item ids (ideas, Stacks pages, tools) are ULIDs.

## 5. Level 1: the log, the machine bus's durable lane (long-term memory)

**One interface, two backends.** All of this sits behind a `Bus` interface (`append`, `subscribe`, `replay`, `query`, `forget`), the shape Open Interpreter's message board uses. `sqlite` is the default and is what this section specifies. `nats` is the opt-in `team` profile: a NATS JetStream bridge that carries the same envelope between machines, with each machine's SQLite log kept as its durable local copy. The envelope, topics and delivery rules (§5b) do not change with the backend.

**Files.** `bus/bus-YYYY.sqlite3`, rolled by year or when the open file passes a size dial (default 4 GB; a second file in a year gets a suffix, `bus-2026-b`). At about 3.6 GB a year that means one or two files a year, far under SQLite's default limit of 10 attached databases, and queries search one segment at a time anyway (read path). Only the newest is writable. At a roll the old one is checkpointed, synced, set read-only (`chmod 0400`), and registered as closed.

**Schema (each segment):**

```sql
CREATE TABLE events(
  id INTEGER PRIMARY KEY,            -- global order; seeded at roll
  at REAL NOT NULL,
  kind TEXT NOT NULL,                -- say, response, idea, idea.rev, link, loop.changed, exec.out, app.in, recall.decided, ...
  src TEXT NOT NULL,                 -- component:function, e.g. session:mike, librarian:mind_loop, owner
  dst TEXT,                          -- component or topic
  cause INTEGER,                     -- id of the event that led to this one; NULL only for roots (kind say or observe), checked on append
  conversation TEXT, loop TEXT,
  intent TEXT,                       -- shell|lazy|plan|act|task|prompt|context|meta|internal|question|answer|discussion|other
  item TEXT,                         -- the idea/page/tool this event is about (ULID), if any
  rev INTEGER, prev INTEGER,         -- revision chain for malleable items
  confidence REAL,
  local_only INTEGER NOT NULL DEFAULT 0,
  body BLOB NOT NULL                 -- JSONB
) STRICT;
CREATE INDEX events_kind   ON events(kind, id);
CREATE INDEX events_cause  ON events(cause) WHERE cause IS NOT NULL;
CREATE INDEX events_conv   ON events(conversation, id) WHERE conversation IS NOT NULL;
CREATE INDEX events_src    ON events(src, id);
CREATE INDEX events_item   ON events(item, id) WHERE item IS NOT NULL;
CREATE TABLE refs(event INTEGER NOT NULL, target TEXT NOT NULL, role TEXT,   -- world-record refs, sources
  PRIMARY KEY(event, target)) STRICT, WITHOUT ROWID;
CREATE INDEX refs_target ON refs(target);
CREATE VIRTUAL TABLE events_fts USING fts5(text, content='', tokenize='porter unicode61');  -- contentless; rowid = id
CREATE TABLE tombstones(id INTEGER PRIMARY KEY, at REAL, by TEXT, reason TEXT) STRICT;
```

`bus-index.sqlite3`: `segments(name TEXT PRIMARY KEY, first_id INTEGER, last_id INTEGER, first_at REAL, last_at REAL, closed INTEGER, sha256 TEXT, bytes INTEGER)`, plus `generation(n INTEGER)`, bumped by every forget so open readers reopen their files.

**What goes on it:**
- Owner lines and voice lines.
- Thoughts, ideas and every revision, links, loop changes and commitments.
- Surprises, from the mind loop. Routine readings stay out.
- `exec.out` and `app.in` steps, actions and outcomes.
- Recall queries and decisions (`recall.decided`).
- Responses and every revision of them.
- `self.changed`, forget tombstones, and journal entries (`journal.*`).

**What stays off it:** routine `state.changed.<job>`. It is not kept in the log, but it still crosses the machine bus: it rides a **live lane** on `bus.sock` (delivered, never kept, no id) so the Tauri deck tiles update, and the data itself lives in the world record.

**Write path.** Any process may call `bus.append(envelope)` (`store.publish()` becomes a shim). It opens the open segment, takes SQLite's write lock (`BEGIN IMMEDIATE`), and:
1. masks secrets, as `publish` does today;
2. enforces the byte bound (`collector.event_bytes`; over it the event is refused, never cut);
3. checks `cause`/`src` (only roots may lack a cause);
4. inserts the event (the id comes from the insert), its `refs` and its FTS text;
5. commits, then notifies `bus.sock`, which fans out to subscribers.

**Acts and their events commit together.** When an act changes `state.sqlite3` (an action row, a task), the act and its event are written in **one transaction** to `state.sqlite3`'s `events` table, which stays as a **transactional outbox**. A relay in `lucyd` copies outbox rows to the log in order and marks them sent; a crash between the two re-sends, and the log ignores a duplicate outbox key. So an act is never on disk without its event, and no single writer process can stall the machine bus.

Target: p99 under 5 ms from append to commit, and 50 events a second sustained, about 500 times today's traffic (to measure on M0).

**Read path.**
- **Live:** `bus.sock` speaks the same JSON-lines protocol and resumes by `last_id` as today. A client that falls behind is served from the segments (by `segments.first_id`/`last_id` → `id > ?` in order).
- **Query:** `bus.query(kind=, src=, cause=, conversation=, item=, text=, since_id=, until_id=)` picks the segments whose id or time range fits, newest first, and searches **one segment at a time** (closed ones opened `?mode=ro&immutable=1`), merging results in Python and stopping at the limit. No `ATTACH` of many files.
- **Chains:** `WITH RECURSIVE` over `cause` inside a segment; a chain that crosses a roll continues in the previous segment.

**Retention.** None by age. The log is kept until the owner's forget.

**Forget.**
- Find the target ids and everything in their lineage: the `cause` descendants that are derived **ideas** (idea, idea.rev, link, composite, Stacks pages), plus the graph's lineage.
- **Ideas are deleted:** their rows go from `events`, `refs` and `events_fts`, and `tombstones` get a row.
- **Acts are kept and erased in place** (`erase.KEEP`): an `exec.out`, `app.in`, action or response descendant keeps its row, id, kind, src, cause and time, so the record of what Lucy did stays whole, but its body, refs and FTS text are blanked and a tombstone notes why.
- On a closed segment: copy it writable, apply the deletes, `VACUUM`, verify, swap atomically, re-hash, and update `segments.sha256`.
- On the open segment: `VACUUM` after the delete, scheduled on idle.
- Then bump `generation` and publish a `forget` event (no content) so folds and indexes drop the items and every open reader reopens its files.
- Backups: forget also runs against every snapshot in `backups/` that holds the rows. Otherwise forgotten words would survive in backups (§13). **Copies off the machine** (another disk that is not mounted, Time Machine, a cloud backup) cannot be reached. What forget promises there is the owner's decision (§17).

**Size (guess).** About 10k events a day at roughly 1 KB is 10 MB a day, or about 3.6 GB a year with FTS and indexes. Closed segments compress about 3–5× in backups (zstd, an optional extra; gzip from the standard library otherwise).

**Tests:**
- ids keep one order across a roll (the new segment's first id is the last one plus one);
- a resume from any id after a roll delivers each event exactly once;
- nothing acknowledged is lost: kill -9 any appender after `append` returns, and the event is there after restart; nothing corrupts;
- an act and its outbox event are both present or both absent after a crash, and the relay delivers each outbox row to the log once;
- `state.changed` reaches a socket client on the live lane and is not stored;
- forget removes the words of ideas from the segment and from snapshots (grep of the file bytes), keeps erased act rows with their chain intact, and bumps the generation;
- a closed segment's sha256 matches after reopen;
- an event over the byte bound is refused.

## 5b. The mental corpus: the conversational pub/sub (Ish, Dec 17), on top of the machine bus

Storage is light, but the mind is not "a log". The **mental corpus** (the corpus callosum) is the mind's **conversational pub/sub**, and it runs on the machine bus. Every voice and the librarian listen to it, react to it and inject into it. Conversations, ideas and tasks are topics that voices subscribe to and post into. The SQLite log is only how that is stored and replayed.

**Topics.** A topic is a name, not a separate store. Each event belongs to every topic its envelope fields imply, and each topic is an indexed query on the log.

| Topic | Comes from | Index |
|---|---|---|
| `conv/<id>` (a conversation thread) | `conversation` | `events_conv` |
| `idea/<id>` | `item`, and `refs` to the idea | `events_item`, `refs_target` |
| `task/<id>` (a loop, plan or session) | `loop` | (add) `events_loop` |
| `voice/<name>`, `owner` (direct address) | `dst` | (add) `events_dst` |
| `kind/<kind>` (e.g. `kind/exec.out`, `kind/recall.decided`) | `kind` | `events_kind` |
| `src/<component[:function]>` | `src` | `events_src` |
| `app/<bundle>` | `refs` to the app | `refs_target` |
| `world/<job>` (live machine readings, **not durable**) | the collector's in-process channel | n/a |

```sql
CREATE INDEX events_loop ON events(loop, id) WHERE loop IS NOT NULL;
CREATE INDEX events_dst  ON events(dst, id)  WHERE dst IS NOT NULL;
```

**Subscriptions** live in `bus-index.sqlite3`:

```sql
CREATE TABLE subscriptions(
  subscriber TEXT NOT NULL,        -- mike|lucy|luke|librarian|owner-ui|external:<name>|tool:<name>
  pattern TEXT NOT NULL,           -- topic pattern: conv/*, idea/01JF..., kind/exec.*, voice/lucy
  mode TEXT NOT NULL,              -- hear|murmur|speak
  filter BLOB,                     -- JSONB: optional predicates (local_only ok?, min confidence, intent in [...])
  since_id INTEGER, created REAL, by TEXT,   -- who subscribed it (owner, mike, self)
  PRIMARY KEY(subscriber, pattern)) STRICT;
CREATE TABLE cursors(subscriber TEXT PRIMARY KEY, last_id INTEGER NOT NULL, at REAL) STRICT;
```

Subscribing and unsubscribing are themselves mental corpus messages (`sub`, `unsub`, kept in the log), so the system map can show who is listening to what, and a replay rebuilds the subscriptions.

**Three ways to listen (55).** Only the third one costs usage.

| Mode | What happens on a matching event | Cost |
|---|---|---|
| **hear** | Raises activation in the subscriber's working set, scaled by lens relevance. Routine events are damped by habituation. | Arithmetic, microseconds |
| **murmur** | Above a relevance dial, arithmetic acts in the subscriber's name. It tags the event ("Luke cares"), proposes a link to an idea it holds, sets a loop's cue or nudges front of mind. Each act is a mental corpus message authored `<voice>:murmur`. | Arithmetic |
| **speak** | The subscriber becomes a *candidate* to speak. Mike's scheduler decides whether it gets a model turn. | Usage, if scheduled |

**Default subscriptions.** These are the starting self, and the owner can change them.
- **Mike:** hears everything; speaks on `owner`, `voice/mike`, every `conv/*` the owner is in, and approvals.
- **Lucy:** hears everything; speaks on `voice/lucy`, `task/*` she owns, `kind/exec.*` failures and internal directions.
- **Luke:** hears everything; speaks on `voice/luke`, `task/*` with commitment `planned`, and contradictions on ideas he holds.
- **The librarian:** hears and murmurs on everything; speaks only through scheduled wording jobs (consolidation).
- **The owner's UI:** speaks on everything, since the owner is never scheduled.
- **External perspectives** (55): hear only the topics granted, and their posts are fenced as outside input.

**A conversation is a topic.**
- `plane/chat.py` files a line into a conversation by meaning, time and people. That creates or reuses `conv/<id>`.
- Its participants are the `speak` subscribers.
- Joining (`@luke`, or Mike bringing Luke in) is a `sub` event. Leaving, or Luke's `done:` today, is an `unsub` plus `loop.changed`.
- Posting is any event with that `conversation`. Replies thread by `cause`, and the asker's single `response` (52 §10.1) is assembled per ask.
- One conversation can spawn ideas and tasks. Each is its own topic, linked back by `refs`.

**Delivery guarantees.**
- **Total order:** ids come from the log's primary key under SQLite's write lock, so every subscriber sees the same order.
- **At-least-once on the wire, exactly-once in effect:** a subscriber records `cursors.last_id` after it handles an event, and handlers are idempotent by event id. A reconnect resumes from `last_id`, as `bus.sock` does today.
- **Publish after commit:** nobody hears an event that could roll back.
- **Backpressure:** a slow socket subscriber is dropped to *catch-up mode* and reads from the segments until it is current. An appender never blocks on a reader.
- **Fan-out:** after a commit the appender pokes `bus.sock`; the daemon's fan-out reads new rows by id and delivers them to in-process subscribers (the librarian's hear and murmur, Mike's scheduler) and to socket clients (the Tauri app, the CLI, tools). A missed poke costs nothing, because the next read by id catches up.

**Replay for late joiners.**
- A new subscriber, or a voice brought into a conversation, starts from `since_id`, which defaults to the topic's first event.
- A long topic is not read raw into a model. The wake packet carries Mike's gist of the topic plus its last N events (a dial) and the open questions. The rest is reachable by recall, which always returns the raw lines.
- A process that restarts replays from its cursor.

**Mike as scheduler: who speaks.** This is code first, with a model only when unsure.
1. For each committed event, compute a score for each `speak` subscriber: *lens relevance × activation*, plus *addressed* (a `dst` or @mention), plus *cue fired* (a loop's cue), minus *just spoke* (recency).
2. Candidates above the ignition threshold (a dial that rises as the usage allowance falls) join the speak queue.
3. Mike orders the queue:
   - the owner's asks first, then whoever was addressed;
   - then the best lens fit, within the allowance split (the owner first, then Mike, then the voices by front of mind; 56 M5);
   - one turn token per conversation topic, so two voices never talk over each other in one thread, while others may murmur;
   - idle-time work waits for idle time.
4. **Refereeing:** Mike stops a back-and-forth when a dial-set number of turns adds no new idea or link. A real disagreement goes to the owner with both views.
5. Every decision is a `schedule` event (`{topic, chosen, candidates, scores, why}`), so "why did Luke speak?" has an answer on the map.

**Tests:**
- a conversation's subscribers get every post exactly once across a daemon restart;
- a late joiner's packet holds the gist, the last N events and the open questions;
- hear and murmur never call a model, which the gateway call count proves;
- one turn token per conversation;
- the scheduler's choice is reproducible from the replayed log;
- `sub` and `unsub` replay rebuilds the subscriptions.

## 6. Level 2: the graph (the present), `mind.sqlite3`

The graph holds ideas only (55). Machine entities become refs. "A memory" is an idea of any kind.

```sql
CREATE TABLE ideas(
  id TEXT PRIMARY KEY,                 -- ULID
  kind TEXT NOT NULL,                  -- the idea-kind list is doc 60 §3.1's (it reconciles 52, 55 and this list): thought|idea|note|hypothesis|loop|plan|composite|episode|conversation|model|snippet|prompt|context|question|reply|relation until 60 lands
  text TEXT NOT NULL,                  -- current wording
  rev INTEGER NOT NULL DEFAULT 1,
  author TEXT NOT NULL,                -- owner|lucy|luke|mike|librarian|external:<name>
  created REAL NOT NULL, updated REAL NOT NULL,
  acc_base REAL NOT NULL DEFAULT 0,    -- accessibility (ACT-R base level) at last_use
  last_use REAL,
  uses INTEGER NOT NULL DEFAULT 0,
  confidence REAL NOT NULL,
  valid_from REAL, valid_to REAL,
  commitment TEXT NOT NULL DEFAULT 'none',   -- none|tracked|planned|done|dropped
  cue BLOB,                            -- JSONB: what brings a loop back (time, stream, words)
  owner TEXT,                          -- who holds a loop
  pinned INTEGER NOT NULL DEFAULT 0,   -- only the owner pins
  state TEXT NOT NULL DEFAULT 'live',  -- live|dormant|superseded|stale (composites)
  local_only INTEGER NOT NULL DEFAULT 0,
  gist TEXT,                           -- short form for wake packets
  source BLOB,                         -- JSONB list: [{kind,url|path|app|person|conversation, where, how, at, fp}]
  about TEXT NOT NULL,                 -- what the idea is about: a ref (world record, file, app) or a link to another idea; checked on fold
  may_act INTEGER NOT NULL DEFAULT 0,  -- 1 only when the idea may lead to an act (a plan step, a task); acts check it
  bus_first INTEGER NOT NULL, bus_last INTEGER NOT NULL   -- log ids: lowest level
) STRICT;
CREATE INDEX ideas_state_acc ON ideas(state, acc_base DESC);
CREATE INDEX ideas_commit    ON ideas(commitment) WHERE commitment IN ('tracked','planned');
CREATE INDEX ideas_kind      ON ideas(kind, updated);
CREATE TABLE idea_revisions(idea TEXT NOT NULL, rev INTEGER NOT NULL, text TEXT NOT NULL, author TEXT NOT NULL,
  at REAL NOT NULL, bus_id INTEGER NOT NULL, PRIMARY KEY(idea, rev)) STRICT, WITHOUT ROWID;
CREATE TABLE links(
  src TEXT NOT NULL, dst TEXT NOT NULL,
  type TEXT NOT NULL,                  -- part_of|supports|contradicts|predicts|refines|about|similar|co_occurs|answers
  weight REAL NOT NULL, confidence REAL NOT NULL,
  valid_from REAL NOT NULL, valid_to REAL,
  author TEXT NOT NULL, bus_id INTEGER NOT NULL,
  PRIMARY KEY(src, dst, type, valid_from)) STRICT, WITHOUT ROWID;
CREATE UNIQUE INDEX links_open ON links(src, dst, type) WHERE valid_to IS NULL;
CREATE INDEX links_dst ON links(dst, type) WHERE valid_to IS NULL;
CREATE TABLE refs(idea TEXT NOT NULL, target TEXT NOT NULL,   -- world record: host/job/label, file path, app, episode, log id
  role TEXT, PRIMARY KEY(idea, target)) STRICT, WITHOUT ROWID;
CREATE INDEX refs_target ON refs(target);
CREATE TABLE related(idea TEXT NOT NULL, ctx TEXT NOT NULL,   -- context ids at encoding time (ideas, conversation, task)
  weight REAL NOT NULL, PRIMARY KEY(idea, ctx)) STRICT, WITHOUT ROWID;
-- related *embeddings* live in knowledge.sqlite3 item_vecs(space='related'), keyed by idea id (§10)
CREATE TABLE lineage(item TEXT NOT NULL, source TEXT NOT NULL, at REAL, PRIMARY KEY(item, source)) STRICT, WITHOUT ROWID;
CREATE INDEX lineage_source ON lineage(source);
CREATE TABLE activation(voice TEXT NOT NULL, idea TEXT NOT NULL, a REAL NOT NULL, t REAL NOT NULL,
  PRIMARY KEY(voice, idea)) STRICT, WITHOUT ROWID;      -- snapshot of RAM (§7)
CREATE TABLE fold(key TEXT PRIMARY KEY, value) ;         -- folded_to (last log id applied), checksum
```

**Write path (the fold).** The librarian's fold loop subscribes to the log. It applies `idea`, `idea.rev`, `link`, `link.end`, `loop.changed`, `commit`, `pin`, `dormant`, `rehydrate`, `supersede`, `forget` and `use` events in id order. One transaction per batch updates `fold.folded_to`. Nothing writes `mind.sqlite3` except the fold, so the graph always equals the replay of the log up to `folded_to`.

**Read path.** Readers use `query_only` connections. The walk runs on a RAM adjacency (§11), not on SQL.

**Accessibility (doc 51, mechanism 4).** Stored as `acc_base` and `last_use`. It is computed on read as `B = ln(Σ t_j^-d)`, approximated by the stored base decayed from `last_use` (as `memory.accessibility()` does today, `d ≈ 0.5`). Uses that helped raise it; a correction lowers confidence, not accessibility.

**Dormancy.** A sweep job (§12) marks `state='dormant'` when accessibility falls below the floor. The floor is measured from the owner's own use, using doc 45's need curve (a dial, not a cap). Owner ideas, pinned ideas and open loops are exempt. A dormant idea leaves the RAM adjacency and the engine's hot set. Its row and the log keep it.

**Rehydration.** Recall can reach dormant items through the log's FTS and the vector rungs (§11). On a hit, the librarian emits `rehydrate{idea}`, and the fold sets `state='live'` and refreshes `last_use`. If any newer live idea `contradicts` or `supersedes` it, the response carries `flag: contradicted`, and a voice re-checks before relying on it (Ish, Q12).

**Consolidation (idle; dials for pace).** Each step is a pipeline (§12) that emits `idea.*` messages into the mental corpus and never edits rows directly:
- **Merge duplicates:** vector similarity at or above a dial, with the same kind and no contradiction; the result is a `supersede` plus a `link refines`.
- **Composites from clusters:** a librarian `composite` with `part_of` links; a voice words it in an idle batch.
- **Ideas from finished episodes and conversations.**
- **Close superseded facts:** `valid_to`.
- **Mark composites stale** when a part revises.

**Tests:**
- replaying the log from 0 reproduces `mind.sqlite3` exactly, compared as a **canonical dump** (sorted rows, fixed float format), not raw file bytes. This needs the fold to be **pure**: it reads only events, never the clock, a model or a random number. Anything decided outside it (a merge, a composite's wording, a recall choice, a model's answer) is recorded as an event **with its inputs**, and the fold applies the recorded decision;
- the fold is idempotent if an event is applied twice;
- a dormant idea is found by recall and comes back with its old links;
- forget removes an idea, its revisions, links, refs, related rows, vectors and derived composites;
- no `nodes` of machine kinds remain after migration.

## 7. Level 3: front of mind and working sets

**RAM, owned by the librarian.**
- `activation[voice][idea] -> (a, t)`, a dict of small arrays updated by the mind loop. It is the same equation as recall (55).
- `front_of_mind`: the top ideas across all voices with hysteresis. It has no fixed size: a dial (lessen / hold / strengthen) sets how much stays in front, and gauges show how much is there and the switching cost (no hard caps; 55, 54 and the canvas agree). A composite counts as one.
- Loop cues are indexed by trigger: time-wheel, stream name, word set.

**Snapshot.** Every 30 s (dial) and at shutdown, to `mind.activation` and `fold(front_of_mind)`. After a crash, the snapshot is loaded and then the log is replayed from the snapshot's log id, so activation is rebuilt exactly.

**Read path.** The wake packet, the status strip and the task list read through the librarian's API (`recall.sock`), never the table.

**Tests:** a snapshot followed by replay equals the live state; hysteresis prevents flicker under a scripted stream; a loop's cue fires on time, stream and word.

## 8. Level 4: the Stacks (saved for later)

**Storage.** `stacks/` git repo, with markdown pages and authored commits (owner, lucy, luke, mike, librarian), as today (`knowledge/stacks.py`, `stackgit.py`).

**Front matter (new fields bolded):**

```yaml
id: 01JF...            # ULID, same id space as ideas
kind: project|person|reference|research|setup|life|idea|self|instructions|model
title: ...
gist: ...              # 1-3 lines, Mike's words
**related:**           # ids of ideas/pages it relates to, with weight and how
  - {id: 01JE..., w: 0.8, how: same-task}
**source:**            # provenance; a pointer, not a copy
  - {kind: web, url: https://en.wikipedia.org/wiki/..., where: "#History", how: "search 'x' by mike", at: 2026-12-17T02:10Z, fp: etag:"abc"}
**log:** [first_id, last_id]   # lowest level: the raw lines it came from
local_only: false
```

**Write path.**
- **Promotion:** the librarian proposes promotion when an item is asked to be kept, produced for the owner (research, plans, life admin), or passes doc 41's gist rule (used on 3 distinct days within 30). Promotion is a commit plus a `stacks.page` message on the machine bus.
- **Owner edits** are commits by the owner.
- **Voices** write drafts except in their own areas; `instructions/` is owner-only (unchanged).

**Index.** `knowledge.sqlite3` indexes pages: `docs` and `chunks` rows, FTS, vectors in `item_vecs` for the page gist and for related, and fingerprints by commit hash.

**Forget** cascades through `source` and `log` lineage. It rewrites the affected page, or deletes it, in a commit and leaves a tombstone. History rewrite of the Stacks repo is owner-only and explicit (guess: `git filter-repo` behind an owner door), because git keeps old blobs otherwise.

**Tests:** a page's `log` range resolves to raw lines; a `source` pointer re-fetch detects a changed fingerprint and flags the page; forget cascades into the page.

## 9. Level 5: world record and world index

**`state.sqlite3` (collector-owned).**
- Keeps `latest`, `history`, `changes`, `metrics`, `hosts`, `demand`, `heartbeat`, `cursors`, `versions`, `actions`, `tasks`, `task_results`, `llm_calls`.
- Adds `responses(id TEXT PRIMARY KEY, ask INTEGER, status TEXT, rev INTEGER, updated REAL, body BLOB)` for fast reload of the Reply (52 §10.1).
- Moves out: `events` (to the log), `journal` and `episodes` (to the log, with a derived view kept for readers), `memories`, `memory_links`, `memory_asks` and `lineage` (to the graph), and `documents` (to knowledge).
- Retention is today's `history.*` and `store.*` rules, now applied only to machine state. `actions` and `tasks` are never evicted while open, as today.
- The pragmas above apply.

**`knowledge.sqlite3` (librarian-owned).** Keeps `docs`, `chunks`, `fts` and `files`, and generalises vectors. Vectors become **sqlite-vec `vec0` tables**, one per space (§10). The rows below stay the durable record and the vec0 tables are their index, filled in the same transaction.

```sql
-- existing: vecs(hash, model, dim, vec) WITHOUT ROWID for chunk text  (kept; keyed by content hash, dedups)
CREATE TABLE item_vecs(item TEXT NOT NULL, space TEXT NOT NULL,   -- space: fast|qwen06|related|... (§10)
  model TEXT NOT NULL, digest TEXT NOT NULL, dim INTEGER NOT NULL,
  dtype TEXT NOT NULL DEFAULT 'f32',                              -- f32|i8 (scale in meta)
  vec BLOB NOT NULL, at REAL NOT NULL,
  PRIMARY KEY(item, space)) STRICT, WITHOUT ROWID;
CREATE TABLE fingerprints(                                         -- seen once, known
  key TEXT PRIMARY KEY,                -- path:/Users/x/a.pdf | url:https://... | app:com.apple.Mail@17.2#window | cmd:sha256(argv)
  kind TEXT NOT NULL, fp TEXT NOT NULL, -- size+mtime+sha256 | etag/last-modified | app version + AX tree hash | output hash
  seen_at REAL NOT NULL, seen_by TEXT NOT NULL, how TEXT,
  summary TEXT,                        -- the gist of what was seen
  item TEXT,                           -- idea/page made from it, if any
  bus_id INTEGER NOT NULL,             -- the app.in event: lowest level
  local_only INTEGER NOT NULL DEFAULT 1) STRICT;
CREATE INDEX fingerprints_item ON fingerprints(item);
CREATE INDEX fingerprints_seen ON fingerprints(kind, seen_at);
CREATE TABLE spaces(space TEXT PRIMARY KEY, model TEXT, digest TEXT, dim INTEGER, state TEXT, -- filling|active|retired
  created REAL, coverage REAL) STRICT;
-- one per active space, e.g. space fast (MiniLM, 384 dims), cosine distance:
CREATE VIRTUAL TABLE vec_fast USING vec0(item TEXT PRIMARY KEY, embedding float[384] distance_metric=cosine);
```

**Seen-once path.**
1. Before any look through `exec.out`, the tools host computes the cheap fingerprint key (a stat call, HEAD request or app version).
2. It runs `SELECT fp, summary, bus_id FROM fingerprints WHERE key=?`.
3. If the fingerprint matches, it returns the stored summary plus its log lines, with `origin: fingerprint`.
4. Otherwise it looks, files the result through `app.in` → librarian → `fingerprints` upsert, and indexes it.

Every saved look is counted in a gauge ("looks saved, tokens saved").

**Indexing the computer** happens in folders the owner allows. File-system events (FSEvents on macOS, inotify on Linux, through the platform layer) mark keys dirty. Spotlight or `locate` metadata is an optional cheap first source (guess). Secrets and keychains are never indexed. Retention: a fingerprint lives while its source exists; a vanished path keeps a tombstone fingerprint for a dial-set number of days.

**Tests:** an unchanged file is never re-read (the tool call count stays flat); a touched file is re-read once; a denied folder is never stat'ed; a secret-looking path is skipped.

## 10. Embeddings, `related` and `source`

- **Spaces.** A space is one embedder at one pinned digest (`spaces` table, `knowledge/spaces.py`). `fast` is MiniLM, 384 dims, tier 0 and the default. `qwen06` and `qwen4` are opt-in tiers. A new embedder always means a new space, filled in the background. Recall switches spaces only when coverage is 100% and the M0 evals say it is better. The old space is retired, not deleted, until the owner prunes it.
- **What gets a vector.** Library chunks (`vecs`, by content hash, unchanged); each idea's current text (`item_vecs`, space `fast`); each Stacks page gist; each fingerprint summary; and **related** context vectors (space `related`).
- **The `related` field.** At encoding time it is the mean of the vectors of what was in context (the conversation, the task and the front-of-mind ideas), stored as one vector per idea. The ids go in `mind.related`.
- **The `source` field.** Kept on the idea (`ideas.source`, JSONB) and on the page front matter. Each entry has `{kind, locator, where, how, at, fp}`.
- **Quantization.** `f32` by default. `i8` (per-vector scale) is a dial for big indexes, tested on the evals before use.
- **The engine: sqlite-vec.** Each active space has a `vec0` table in `knowledge.sqlite3`, written in the same transaction as its `item_vecs` or `vecs` row, so a vector is never only in a snapshot. KNN is exact, in SQL (`WHERE embedding MATCH ? AND k = ?`). Queries run in a **read-only worker process** (as OpenClaw does), so a slow scan never blocks `lucyd`; the worker retires when idle. The version is pinned (0.1.9, pre-1.0: its exact KNN is solid, its ANN is not used).
- **Fallbacks and growth.** If the extension can't load (some Python builds disable `enable_load_extension`; `--doctor` checks), `NumpyEngine` loads from the same rows and does exact search, with `cache/*.npz` as a fast start. Past about 250k vectors in one space (guess), and only with the `ann` profile, a usearch HNSW file in `cache/ann/` is used, rebuilt from rows when missing. Past about 5M, or for image and screen embeddings, the LanceDB plugin. SQLite's own `vec1` (IVF-PQ) is watched as the future ANN path.
- **Bigger embedders** (`qwen3-embedding` 0.6B/4B/8B through Ollama) are a new space after a `model` Decision (§16), never a dependency: embedding every log line must work with no server running.
- **Tests:**
  - each `vec0` table and its rows agree (count and checksum), and a rebuild from rows gives the same KNN results;
  - with the extension blocked, the numpy fallback returns the same top-k;
  - deleting the cache loses nothing;
  - a model digest change creates a new space instead of mixing;
  - `local_only` vectors never leave the machine (they are already never sent, since embedding is local).

## 11. Recall: the walk, rung by rung

**API.** `recall(query, voice=None, k=8, budget_ms=150, local_ok=True) -> Response{hits[], origin per hit, path, decided}`. Hits always carry the raw log lines (lowest level) plus the idea or page that pointed to them.

| Rung | Query plan | Stops when |
|---|---|---|
| 1. Exact | Id, path, URL or app key: `fingerprints` by `key`, `ideas` by id, `refs_target`, and the log's `events_item` / `refs_target` | An exact match exists |
| 2. Full text | `events_fts MATCH ?` over the open segment, then closed ones one at a time (newest first, `LIMIT 50` in all), and `knowledge.fts` | Strong BM25 hits (above the owner's own null distribution, as recall does today) |
| 3. Vectors | Engine search in the active space over ideas, pages, chunks and fingerprints (`k=50`), with the `local_only` mask applied when the asker is cloud-bound | Fused with rung 2 by reciprocal rank (as today) |
| 4. Graph walk | Seeds = the fused hits + front of mind + the voice's working set. Personalized PageRank on the RAM CSR adjacency of live links (types weighted, confidence-scaled, damped by hops ≤ 3 and fan-out), 20 power iterations in numpy, no scipy. Related vectors add seeds by similarity to the query context | The rank is stable |
| 5. Source pointer | For a hit whose detail is needed, follow `source` (re-fetch through `exec.out` one cheap fetch, check `fp`) | The detail is fetched |
| 6. Look at the machine | Through `exec.out` / `app.in`, only if no fingerprint matches | |
| 7. A model | Only by an asker that is a voice, never by the librarian's recall itself | |

- **Rerank** is optional: tier 1+ rerankers re-order the top 50 after rung 4.
- **Origin** is stamped on every hit: `{store, rung, idea|page|chunk, log ids, source}`.
- **`recall.decided`** goes in the log: `{query, rung, why, cost_ms, hit, n}`.
- **Dormant hits** come in through rungs 2 and 3 and trigger rehydration (§6).

**Targets:** exact under 2 ms; rungs 1 to 4 with 100k ideas and 500k chunks at p50 under 50 ms and p95 under 150 ms; walk under 30 ms (guess, to measure on M0).

**Tests:**
- the M0 eval set (hit rate at 5, MRR, "don't know" calibration) does not regress at each step of migration;
- the stopping rule is honoured (no vector search when exact hits);
- `local_only` never reaches a cloud asker;
- each hit resolves to log lines.

## 12. Jobs (librarian and collector), with pacing dials

| Job | Owner | Trigger | Pacing (dial) | Emits |
|---|---|---|---|---|
| fold | librarian | every log batch | none | none (writes mind) |
| mind loop (perceive, attend) | librarian | collector in-process channel | habituation dials | `observe`, `idea` (arithmetic) |
| fingerprint and index | librarian | `app.in`, FS events | indexing rate | `indexed` |
| dormancy sweep | librarian | hourly | floor from need curve | `dormant` |
| consolidate | librarian + one voice turn | idle | merges per idle hour | `supersede`, `composite`, `link` |
| dream (existing steps) | librarian | idle, nightly | as today | as today |
| re-embed into a new space | librarian | idle + on power | vectors per minute | `space.progress` |
| segment roll | daemon | new year, or the size dial | none | `bus.segment.closed` |
| checkpoint and optimize | storage | hourly, idle | none | none |
| retention (machine state) | collector | `store.prune_seconds` | as today | as today |
| backup | daemon | nightly, idle | none | `backup.done` |
| restore drill | audit | weekly | none | `backup.verified` |

All pipelines run on the in-house runner (`llm/chains.py` → typed steps). Each step's start and end goes in the log with `cause`, so the system map shows them.

## 13. Backup and restore

- **Nightly** (idle, on power): `VACUUM INTO backups/YYYY-MM-DD/<file>` for `mind`, `state`, `knowledge`, `bus-index` and the open log segment. Closed segments are copied once to `backups/bus/` and verified by sha256. Git repos get a `git bundle` each night.
- **Keep** 7 daily, 4 weekly and 12 monthly (dials), with closed segments forever.
- **Off the machine** is the owner's choice: point `backups/` at another disk, or leave it to Time Machine or another backup tool. An optional extra can replicate continuously (guess: Litestream) for the open log segment only.
- **Forget reaches backups:** the forget job rewrites the affected snapshots, so a forgotten line does not survive in any backup. This is the slowest part of forget and runs in the background, with its progress shown.
- **Restore order:**
  1. config
  2. Stacks and catalog (bundles)
  3. log segments + index
  4. `state` (actions and tasks)
  5. replay → `mind`
  6. rebuild `knowledge` (files, log, Stacks) and the vectors
- **Drill:** weekly, the audit restores the newest snapshot into a temp dir, runs `integrity_check`, replays the log into a fresh `mind`, compares the checksum with live `fold.folded_to`, and reports on the deck.
- **Tests:** a full wipe followed by restore equals the pre-wipe state, up to the last snapshot plus anything replicated; a forgotten line is absent from every snapshot.

## 14. Migration from today's tables

| Today | Target | Step (56) |
|---|---|---|
| 31 `connect` sites | `storage.open/writer` | M1b-1 |
| no backups | nightly + drill | M1b-2 |
| `state.events(id, at, topic, source, payload)` | log `events` (topic→kind, source→src, payload→body), seeded with what remains; the table stays as the transactional outbox for acts (§5) | M1b-3 (dual-write, then cut over) |
| `store.publish()` | shim → `bus.append` | M1b-3 |
| `plane/bus.py` tails `events` | tails log segments | M1b-3 |
| `journal`, `episodes` | log `journal.*`, `episode.*` messages + derived view | M3 |
| `memories` (text, form, hard, pinned, explicit, strength, half_life, uses, successes, failures, maturity, status, supersedes, sources, created, last_used, history, hints, confidence, valid_to) | `ideas` (kind from form; `acc_base`←strength; `last_use`←last_used; `uses`; confidence; valid_to; `pinned`; `state`←status; `source`←sources; revisions←history) | M3 |
| `memory_links(src, dst, kind, weight, at, roles)` | `links` | M3 |
| `lineage` | `mind.lineage` | M3 |
| `mind.nodes` of machine kinds | `refs` on the ideas that mention them; rows dropped | M3 |
| `mind.nodes` of idea, episode and memory kinds, `edges` | `ideas`, `links` (validity, confidence, created_by→author kept) | M3 |
| `mind.activation(voice, node, a, t, tag)` | RAM + `mind.activation(voice, idea, a, t)` | M3 |
| `knowledge-vectors*.npz` only rows (memories, nodes) | `item_vecs` + sqlite-vec `vec0` per space | M1b (sqlite-vec), M4 (spaces) |
| `documents` | `knowledge.docs` | M4 |
| no fingerprints | `fingerprints` | M4 |
| `memory_asks` | log `ask` messages + responses | M5 |

Every step is a numbered migration with a dry-run mode that writes the target to a temp dir and diffs recall results on the M0 eval set before switching. The old tables are kept read-only for one beta, then dropped by an owner-approved cleanup.

## 15. Tests (new suites)

- `tests/storage/`: pragmas applied (log `FULL`, `fullfsync` on macOS); one writer per file other than the log; readers can't write; batch commit timing; crash mid-batch (kill -9 in a subprocess) loses nothing acknowledged and `integrity_check` passes; the SQLite version check falls back to JSON text and plain tables below 3.45 / 3.37.
- `tests/bus/`: id sequence, segment roll, resume exactly once, chains, refusal over the byte bound, forget (bytes gone, also in snapshots).
- `tests/mind/`: replay = live (canonical dump), idempotent fold, dormancy and rehydration with the contradiction flag, consolidation emits events only.
- `tests/recall/`: rung stopping, origin on every hit, `local_only` mask, M0 evals do not regress.
- `tests/backup/`: wipe and restore, drill, forget in backups.
- `tests/structure/light.py`: the base install's required deps equal today's list; no required server; every path from the platform layer; runs on macOS and Linux CI.
- `tests/perf/` (M0 harness, not in the quick suite): targets in §11 and §5, reported as trends, not as fixed fails (no hard caps).

## 16. One daemon, managed model servers, opt-in profiles (stack study, Dec 17)

Ish's rule: if we need servers, we need servers, and we don't reinvent the wheel. The stack study (https://claude.ai/artifact/GrWTnDCEPQRdsjqrwiD1uS) read OpenClaw and Open Interpreter and measured the libraries. Its answer: LucyTop needs **one server of its own** (`lucyd`, §1 rule 8) and **manages model servers** instead of building inference. There are no containers in the base install.

| Layer | Default | Opt-in profile | Not picked |
|---|---|---|---|
| Process | `lucyd`: one supervised daemon on loopback (OpenClaw's Gateway pattern) | remote access over Tailscale or an SSH tunnel, with device pairing | microservices, containers |
| Machine bus and mental corpus | durable SQLite log + live lane + socket fan-out; the mental corpus on top (§5, §5b), behind the `Bus` interface | `team`: NATS JetStream bridge, same envelope | Redis, Kafka |
| Vectors | sqlite-vec `vec0` in `knowledge.sqlite3`, read-only worker (§10) | `ann`: usearch; LanceDB plugin past ~5M vectors | Qdrant, Chroma, Milvus servers |
| Search | SQLite FTS5 (BM25), fused with vectors by rank, plus MMR | none needed | Elasticsearch, OpenSearch, Meilisearch |
| Pipelines | LucyTop's chain runner (`llm/chains.py`) and the librarian's jobs, on Haystack's component contract (typed inputs and outputs, a YAML-serialisable graph) | `ingest`: Haystack converters for PDF, DOCX, HTML (telemetry forced off) | LangChain, LangGraph, LlamaIndex |
| Models | Ollama managed on demand with leases (llama.cpp server second; LM Studio or any OpenAI-compatible server adopted when found); MiniLM stays in-process | `local`: managed Ollama + the tier's model | inference inside LucyTop; vLLM by default |
| Shared store | SQLite | `team`: SQLite on each machine, kept in sync over NATS (Ish, Dec 17) | Postgres |

**Managing model servers (in `lucyd`).**
- **Server registry:** `config/data/servers.yaml` plus discovery (`models/jobs.py`). Each entry has id, kind, how to install (pinned URL + sha256, Homebrew, or "found"), start argv, health URL, owned or adopted, and dials for idle stop and keep-alive.
- **Lifecycle with leases:** absent → installed → stopped → starting → ready → busy → idle → stopping (+ unhealthy). A request takes a lease, the server starts if needed, and it stops after the idle dial once the last lease ends. LucyTop stops only what it started and can prove (`actions.proof`). Ollama is spoken to on its native `/api/chat`, never `/v1`.
- **Hardware probe → tier:** RAM (unified on Apple silicon), GPU memory and free disk give a tier (T0 none by default; T1 `qwen3.5:4b`, only when Ish asks (Ish, Dec 17); T2 `qwen3.5:9b`; T3 `qwen3.8:27b` or a MoE; T4 a q8 27B), shown with download size before anything is fetched. A tier is a starting point; gauges (free memory, tokens/s, queue wait) and dials decide, never a cap.
- **`lucytop.py --doctor`** explains what is missing (extension loading, servers, models) and offers each fix as a Decision.
- **Router:** the existing `llm.profiles` (role → provider → model → fallbacks), with local-first or Claude-first per task and local-only routes for the Stacks.
- **Switching:** a new model becomes a default only after `--evals` does not get worse and a real tool call works.
- **Machine bus messages:** `server.health`, `model.ready`, `model.pull` (progress, shown in the Reply), all on the machine bus (not the mental corpus); leases light the server's box on the system map.

**Who does what.**

| Act | Grade | Who decides |
|---|---|---|
| Install a server or a profile; pull or remove a model | heavy | Ish, through Mike (size, disk and memory shown) |
| Start, idle-stop or restart an owned server; load or unload a model that fits | light | Lucy or `lucyd`, journaled |
| Stop a server LucyTop didn't start | command | typed into the terminal for Ish |
| Change a profile's default model or an embedding space | draft / model Decision | Ish, after Luke's plan and an eval |
| Turn on the `team` profile | heavy | Ish |

Luke plans upgrades and swaps (pull, re-embed overnight, eval, switch). The librarian is the main consumer: it takes leases and never starts a heavy install.

**What would add a server beyond these:** more than one machine sharing one mind (`team`: NATS, with SQLite on each machine); one space past about 5M vectors or image and screen embeddings (LanceDB plugin); search over a very large shared corpus (a search plugin). Each sits behind the same interfaces (`Bus`, `engine.search`, `fts.query`); the base install never needs one.

## 17. Open questions

1. Should a closed log segment be compressed in place (smaller, slower to query) or only in backups? Lean: only in backups.
2. Forget in git history: is rewriting the Stacks history behind an owner door acceptable, or is a page-level tombstone enough?
3. Where is the default backup folder on Linux? Lean: `$XDG_STATE_HOME/lucytop/backups`.

4. **Forget and off-machine copies.** Forget reaches every snapshot in `backups/`, but not a disk that is not mounted, Time Machine or a cloud backup. Should forget only promise "gone from this machine" and list the outside copies it could not reach, or should LucyTop refuse to back up off the machine unless forget can follow? Lean: promise this machine, and show the list.

**Settled (Dec 17).** Front of mind has no fixed size: it is a dial with gauges, under the no-hard-caps rule (§7). M1b Storage foundation is in doc 56, which now has 12 milestones. Ish (Dec 17): on T1 (16 GB) machines a local model runs only when Ish asks. The `team` profile's shared store is SQLite on each machine kept in sync over NATS, not Postgres. Ish (Dec 17): the full conversational pub/sub and recall are built now and run on from the start: hear, murmur, speak, topics, replay, Mike's scored turn scheduler, the graph walk (PPR) and per-idea `related` vectors (not deferred to M0 evals; each keeps its dials and gauges).
